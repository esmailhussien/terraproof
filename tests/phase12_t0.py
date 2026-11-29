"""Phase 12 T0 measurement: run the PR #47 checks on the sealed T0 cases and score them once.

The mapping from a case's `facts` to declared bindings uses the fact keys documented in
evals/verification-heldout-t0/README.md only. It never reads `kind`, `oracle`, `scenario` or the
output description; `kind` is read by `score` after every case has run. Adapters are mechanical: CSV
point tables become GeoPackage points (same values, the declared coordinate columns and CRS), a
declared lon/lat box becomes an AOI polygon, and a delivered STAC stack is resolved to the item files
it lists. A requirement the product has no binding for is listed in `uncovered`, never repaired.

    python tests/phase12_t0.py CACHE OUT_DIR REPORT.json
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pyogrio.raw
import shapely
import shapely.geometry

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "verification-heldout-t0" / "cases.json"
TARGETS = {
    "bathymetry": ["bathymetry.vertical_reference", "bathymetry.reference_agreement", "bathymetry.coverage",
                   "bathymetry.holdout_independence"],
    "web-mercator-measurement": ["crs.metric_operation"],
    "crs-area-of-use": ["crs.area_of_use"],
    "vector-topology": ["geometry.duplicates", "geometry.overlaps"],
    "spatial-leakage": ["geoai.spatial_leakage"],
    "mass-conservation": ["raster.mass_conservation"],
    "sar-orbit-consistency": ["sar.orbit_consistency"],
    "s2-processing-baseline": ["rs.baseline_consistency"],
}
# Requirements the facts state but no binding of the product can express (reported, not scored).
UNBOUND = {
    "bathymetry": ["accuracy_abs_m", "accuracy_depth_fraction", "accuracy_min_fraction", "tidal_datum_station",
                   "tidal_datums_m_above_station_datum"],
    "web-mercator-measurement": ["measurement_basis", "tolerance_rel", "buffer_distance_m", "threshold_m"],
    "crs-area-of-use": ["intended_crs", "axis_order", "required_inside_fraction"],
    "vector-topology": ["unique_key", "expected_feature_count", "max_overlap_m2"],
    "spatial-leakage": ["distance_basis"],
    "mass-conservation": ["aggregation_rule", "target_grid", "total_definition"],
    "sar-orbit-consistency": ["required_orbit_state", "required_relative_orbit"],
    "s2-processing-baseline": ["required_processing_baseline", "reflectance_rule"],
}
UNITS = {"metre": "m", "meter": "m", "international foot": "ft", "foot": "ft", "us survey foot": "us-ft"}
OPERATIONS = {"area": "area", "length": "length", "buffer area": "buffer", "raster area": "area"}
SPATIAL = (".tif", ".tiff", ".geojson", ".gpkg", ".shp")


def _path(case, item, cache, out):
    path = item["path"]
    if path.startswith("cache/"):
        return cache / path[len("cache/"):]
    return out / case["id"] / path[len("case/"):] if path.startswith("case/") else out / case["id"] / path


def _points(table: Path, x_field: str, y_field: str, crs: str, target: Path) -> Path:
    """Same rows and values as a GeoPackage point layer; nothing is filtered or converted."""
    with table.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    fields = [name for name in rows[0] if name not in (x_field, y_field)] if rows else []

    def column(name):
        values = [row[name] for row in rows]
        try:
            return np.asarray([float(v) if v != "" else np.nan for v in values])
        except ValueError:
            return np.asarray(values, dtype=object)

    geometry = shapely.to_wkb(shapely.points([(float(r[x_field]), float(r[y_field])) for r in rows]))
    pyogrio.raw.write(target, geometry, [column(name) for name in fields], fields, geometry_type="Point",
                      crs=crs, driver="GPKG")
    return target


def _bathymetry_args(case, facts, cache, out, work):
    sources = {s["role"]: _path(case, s, cache, out) for s in case["sources"]}
    crs = facts["reference_horizontal_crs"]
    reference = _points(sources["reference soundings"], "long", "lat", crs, work / "reference.gpkg")
    training = _points(sources["training soundings"], "long", "lat", crs, work / "training.gpkg")
    limits = {"max_abs_bias_m": facts["max_abs_mean_error_m"], "min_coverage": facts["coverage_min_fraction"]}
    config = {
        "output_vertical": {"datum": facts["map_vertical_datum"], "unit": UNITS[facts["map_unit"]],
                            "positive": facts["map_positive_direction"]},
        "reference": {"path": reference.name, "field": facts["reference_depth_field"],
                      "vertical": {"datum": facts["reference_vertical_datum"],
                                   "unit": UNITS[facts["reference_unit"]],
                                   "positive": facts["reference_positive_direction"]}},
        "limits": limits,
        "training": {"path": training.name},
    }
    (work / "bathymetry.json").write_text(json.dumps(config), encoding="utf-8")
    return ["--bathymetry", str(work / "bathymetry.json")]


def _stack_items(case, outputs, cache, out):
    """The STAC item files a delivered stack lists, matched on their item IDs."""
    stack = next(p for role, p in outputs if role == "stack")
    listed = {item["id"] if isinstance(item, dict) else item
              for item in json.loads(stack.read_text(encoding="utf-8"))["items"]}
    items = []
    for source in case["sources"]:
        if source["role"] == "stac item":
            path = _path(case, source, cache, out)
            if json.loads(path.read_text(encoding="utf-8")).get("id") in listed:
                items.append(str(path))
    return items


def arguments(case, cache: Path, out: Path, work: Path):
    """(paths, extra arguments) for `check`, from facts and the delivered files only."""
    family, facts = case["family"], case["facts"]
    outputs = [(o.get("role"), _path(case, o, cache, out)) for o in case["output"]["files"]]
    spatial = [str(p) for _, p in outputs if p.suffix.lower() in SPATIAL]
    sources = {s["role"]: _path(case, s, cache, out) for s in case["sources"]}
    if family == "bathymetry":
        return spatial[:1], _bathymetry_args(case, facts, cache, out, work)
    if family == "web-mercator-measurement":
        return spatial, ["--operation", OPERATIONS[facts["measurement"]]]
    if family == "crs-area-of-use":
        west, south, east, north = facts["intended_area_bbox_lonlat"]
        aoi = work / "aoi.geojson"
        aoi.write_text(json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
            "geometry": shapely.geometry.mapping(shapely.box(west, south, east, north))}]}), encoding="utf-8")
        return spatial, ["--check-area-of-use", "--aoi", str(aoi)]
    if family == "vector-topology":
        return spatial, ["--topology"]
    if family == "spatial-leakage":
        x_field, y_field = facts["coordinate_fields"]
        crs = facts["coordinate_crs"]
        tables = dict(outputs)
        train = _points(tables["train"], x_field, y_field, crs, work / "train.gpkg")
        test = _points(tables["test"], x_field, y_field, crs, work / "test.gpkg")
        return [str(test)], ["--train-split", str(train), "--test-split", str(test),
                             "--leakage-buffer-m", str(facts["min_separation_m"])]
    if family == "mass-conservation":
        return spatial, ["--mass-source", str(sources["count source"]),
                         "--mass-rtol", str(facts["total_tolerance_rel"])]
    if family == "sar-orbit-consistency":
        return _stack_items(case, outputs, cache, out), ["--check-orbit"]
    if family == "s2-processing-baseline":
        return _stack_items(case, outputs, cache, out), ["--check-baseline"]
    # plain: every new screen that applies to the delivered files
    extra = ["--check-area-of-use"]
    if any(p.endswith((".geojson", ".gpkg", ".shp")) for p in spatial):
        extra.append("--topology")
    return spatial, extra


def run(cache: Path, out: Path, report: Path) -> dict:
    document = json.loads(CASES.read_text(encoding="utf-8"))
    cases = document["cases"] if isinstance(document, dict) else document
    rows = []
    for case in cases:
        work = report.parent / "work" / case["id"]
        work.mkdir(parents=True, exist_ok=True)
        row = {"id": case["id"], "family": case["family"], "uncovered": UNBOUND.get(case["family"], [])}
        try:
            paths, extra = arguments(case, cache, out, work)
        except (KeyError, ValueError, StopIteration, OSError) as error:
            rows.append({**row, "status": "not-covered", "detail": f"{type(error).__name__}: {error}"})
            continue
        if not paths:
            rows.append({**row, "status": "not-covered", "detail": "no delivered file the checks can read"})
            continue
        completed = subprocess.run([sys.executable, "-m", "terraproof", "check", *paths, *extra, "--format", "json"],
                                   capture_output=True, text=True, encoding="utf-8", cwd=work)
        try:
            result = json.loads(completed.stdout)
        except ValueError:
            rows.append({**row, "status": "error", "exit": completed.returncode, "detail": completed.stderr[-400:]})
            continue
        targets = TARGETS.get(case["family"]) or sorted({c["id"] for c in result["checks"]} & {
            check for checks in TARGETS.values() for check in checks})
        found = {c["id"]: c["status"] for c in result["checks"] if c["id"] in targets}
        statuses = {}
        for check in result["checks"]:
            if check["id"] in targets:
                previous = statuses.get(check["id"])
                order = ("fail", "not-run", "warn", "pass")
                statuses[check["id"]] = min(filter(None, [previous, check["status"]]), key=order.index)
        rows.append({**row, "status": "ran", "exit": completed.returncode, "grade": result.get("grade"),
                     "targets": statuses, "missing_targets": sorted(set(targets) - set(found))})
    return {"schema": "terraproof.phase12-t0/1", "rows": rows}


def score(results: dict, cases_path: Path = CASES) -> dict:
    """Read each case's kind only now, after every case ran."""
    document = json.loads(cases_path.read_text(encoding="utf-8"))
    kinds = {c["id"]: c["kind"] for c in (document["cases"] if isinstance(document, dict) else document)}
    families: dict = {}
    for row in results["rows"]:
        kind = kinds[row["id"]]
        family = families.setdefault(row["family"], {"wrong": 0, "correct": 0, "caught": 0, "accepted": 0,
                                                     "false_assurance": 0, "false_alarm": 0, "not_covered": 0})
        family[kind] += 1
        statuses = set(row.get("targets", {}).values())
        if row["status"] != "ran" or not statuses:
            family["not_covered"] += 1
            row["outcome"] = "not-covered"
            continue
        if kind == "wrong":
            if "fail" in statuses:
                family["caught"] += 1; row["outcome"] = "caught"
            elif statuses == {"pass"} or row.get("grade") in ("decision-grade", "checks-passed"):
                family["false_assurance"] += 1; row["outcome"] = "false-assurance"
            else:
                row["outcome"] = "missed-without-assurance"
        else:
            if "fail" in statuses:
                family["false_alarm"] += 1; row["outcome"] = "false-alarm"
            elif statuses == {"pass"}:
                family["accepted"] += 1; row["outcome"] = "accepted"
            else:
                row["outcome"] = "not-accepted"
    for name, family in families.items():
        need = lambda total: max(2, -(-4 * total // 5)) if total else 0  # >= 2 of 3, or >= 80%
        family["meets_bars"] = (name == "plain" or family["caught"] >= need(family["wrong"])) and \
            family["accepted"] >= need(family["correct"]) and family["false_assurance"] == 0
    measured = [f for name, f in families.items() if name != "plain"]
    results["families"] = families
    results["false_assurance_total"] = sum(f["false_assurance"] for f in families.values())
    results["families_meeting_bars"] = sum(f["meets_bars"] for f in measured)
    results["release_rule_met"] = results["false_assurance_total"] == 0 and results["families_meeting_bars"] >= 6
    return results


if __name__ == "__main__":
    cache, out, report = (Path(arg).resolve() for arg in sys.argv[1:4])
    results = score(run(cache, out, report))
    report.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in results.items() if k != "rows"}, indent=2))

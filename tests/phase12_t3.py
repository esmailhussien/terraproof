"""Phase 12 T3 measurement: the checks as of `da1017a`, on the sealed T3 cases, scored once.

Same rules as tests/phase12_t0.py to phase12_t2.py: the mapping uses the fact keys documented in
evals/verification-heldout-t3/README.md and the delivered files only, never `kind`, `oracle`, `scenario`
or the output description; `kind` is read by `score` after every case ran. A path starting `cache/` is
relative to the fetch cache, any other to the case's derive-output directory.

Web Mercator: delivered values are checked geodesically. Lengths and areas reported in a JSON file are
declared as `report.summary_value` numbers of the named source feature; a buffer is checked by
`geometry.metric_values` against the source segment delivered with it. A selector's extra attribute
matches and clip box have no binding and are listed as uncovered. `crs.metric_operation` is not scored.

    python tests/phase12_t3.py CACHE OUT_DIR REPORT.json
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

import shapely
import shapely.geometry

sys.path.insert(0, str(Path(__file__).resolve().parent))
from phase12_t0 import _points, score  # noqa: E402  (same CSV adapter and the registered scoring)

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "verification-heldout-t3" / "cases.json"
TARGETS = {
    "bathymetry": ["bathymetry.vertical_reference", "bathymetry.reference_agreement", "bathymetry.coverage",
                   "bathymetry.holdout_independence"],
    "web_mercator_measurement": ["report.summary_value", "geometry.metric_values"],
    "crs_area_of_use": ["crs.area_of_use"],
    "vector_topology": ["geometry.duplicates", "geometry.overlaps"],
    "spatial_leakage": ["geoai.spatial_leakage"],
    "mass_conservation": ["raster.mass_conservation"],
    "sar_orbit_consistency": ["sar.orbit_consistency"],
    "s2_processing_baseline": ["rs.baseline_consistency"],
}
UNBOUND = {
    "bathymetry": ["map_sampling", "coverage_depth_limit_m"],
    "web_mercator_measurement": ["feature_selector.also", "feature_selector.clip_bbox_lonlat", "tolerance_pct"],
    "crs_area_of_use": ["data_crs", "axis_order"],
    "vector_topology": ["unique_key_field", "overlap_area_crs", "overlap_area_tolerance_m2"],
    "spatial_leakage": ["distance_basis", "sample_id_field"],
    "mass_conservation": ["aggregation", "output_grid"],
    "sar_orbit_consistency": ["collection"],
    "s2_processing_baseline": ["reflectance_scale", "reflectance_offset"],
}
UNITS = {"metre": "m", "meter": "m", "m": "m", "foot": "ft", "ft": "ft"}
SUMMARY_UNITS = {"km": "kilometre", "km2": "square_kilometre", "m": "metre", "metre": "metre"}
BASELINES = {"04.00 or later": "04.00-or-later", "earlier than 04.00": "before-04.00"}
SPATIAL = (".tif", ".tiff", ".geojson", ".gpkg", ".shp")


def _path(value: str, cache: Path, case_dir: Path) -> Path:
    return cache / value[len("cache/"):] if value.startswith("cache/") else case_dir / value


def _lonlat_fields(table: Path):
    with table.open(encoding="utf-8", newline="") as handle:
        header = next(csv.reader(handle))
    lon = next(name for name in header if name.lower() in ("lon", "long", "longitude", "x"))
    lat = next(name for name in header if name.lower() in ("lat", "latitude", "y"))
    return lon, lat


def _aoi(bbox, work: Path) -> Path:
    west, south, east, north = bbox
    # West greater than east crosses the antimeridian: two boxes.
    geometry = (shapely.box(west, south, east, north) if west <= east else
                shapely.MultiPolygon([shapely.box(west, south, 180, north), shapely.box(-180, south, east, north)]))
    path = work / "aoi.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": shapely.geometry.mapping(geometry)}]}), encoding="utf-8")
    return path


def _items(stack: dict, cache: Path, case_dir: Path):
    entries = stack.get("items") or stack.get("scenes") or []
    return [str(_path(entry["stac_item"], cache, case_dir)) for entry in entries]


def arguments(case, cache: Path, out: Path, work: Path):
    family, facts = case["family"], case["facts"]
    case_dir = out / case["id"]
    files = [case_dir / name for name in case["output"]["files"]]
    spatial = [str(p) for p in files if p.suffix.lower() in SPATIAL]
    if family == "bathymetry":
        reference_csv = _path(facts["reference_file"], cache, case_dir)
        lon, lat = _lonlat_fields(reference_csv)
        crs = facts["reference_horizontal_crs"]
        reference = _points(reference_csv, lon, lat, crs, work / "reference.gpkg")
        training = _points(_path(facts["build_soundings_file"], cache, case_dir), lon, lat, crs, work / "training.gpkg")
        vertical = {"datum": facts["reference_vertical_datum"], "unit": UNITS[facts["reference_unit"]],
                    "positive": facts["reference_positive_direction"]}
        if facts["map_vertical_datum"] != facts["reference_vertical_datum"] and facts.get("navd88_above_mllw_m") is not None:
            above = float(facts["navd88_above_mllw_m"])
            pair = (facts["map_vertical_datum"], facts["reference_vertical_datum"])
            vertical["output_datum_above_reference_m"] = above if pair == ("NAVD88", "MLLW") else -above
        limits = {"max_abs_error_m": facts["accuracy_tolerance_constant_m"],
                  "max_error_depth_fraction": facts["accuracy_tolerance_depth_fraction"],
                  "min_within_fraction": facts["accuracy_fraction_required"],
                  "min_coverage": facts["coverage_required_fraction"]}
        if facts.get("median_bias_limit_m") is not None:
            limits["max_abs_median_error_m"] = facts["median_bias_limit_m"]
        config = {"output_vertical": {"datum": facts["map_vertical_datum"], "unit": UNITS[facts["map_unit"]],
                                      "positive": facts["map_positive_direction"]},
                  "reference": {"path": reference.name, "field": facts["reference_depth_field"], "vertical": vertical},
                  "limits": limits, "training": {"path": training.name}}
        (work / "bathymetry.json").write_text(json.dumps(config), encoding="utf-8")
        return [str(_path(facts["map_file"], cache, case_dir))], ["--bathymetry", str(work / "bathymetry.json")]
    if family == "web_mercator_measurement":
        selector = facts["feature_selector"]
        if facts["measurement"] in ("length", "area"):
            report = _path(facts["report_file"], cache, case_dir)
            entry = (f"key={facts['report_field']},statistic={facts['measurement']},"
                     f"source={_path(facts['feature_source'], cache, case_dir)},"
                     f"unit={SUMMARY_UNITS[facts['measurement_unit']]},feature={selector['field']}={selector['value']}")
            return [str(report)], ["--summary", entry]
        buffer = _path(facts["buffer_file"], cache, case_dir)
        segments = [p for p in spatial if Path(p) != buffer]
        if not segments:
            return [], []
        return [str(buffer)], ["--metric-quantity", "buffer", "--buffer-distance-m", str(facts["buffer_distance_m"]),
                               "--buffer-source", segments[0]]
    if family == "crs_area_of_use":
        return [str(_path(facts["data_file"], cache, case_dir))], [
            "--check-area-of-use", "--aoi", str(_aoi(facts["expected_area_lonlat"], work))]
    if family == "vector_topology":
        return [str(_path(facts["layer_file"], cache, case_dir))], ["--topology"]
    if family == "spatial_leakage":
        train = _points(_path(facts["train_file"], cache, case_dir), facts["x_field"], facts["y_field"],
                        facts["coordinate_crs"], work / "train.gpkg")
        test = _points(_path(facts["test_file"], cache, case_dir), facts["x_field"], facts["y_field"],
                       facts["coordinate_crs"], work / "test.gpkg")
        return [str(test)], ["--train-split", str(train), "--test-split", str(test),
                             "--leakage-buffer-m", str(facts["min_separation_m"])]
    if family == "mass_conservation":
        return [str(_path(facts["output_raster"], cache, case_dir))], [
            "--mass-source", str(_path(facts["source_raster"], cache, case_dir)),
            "--mass-rtol", str(facts["total_tolerance_pct"] / 100)]
    if family in ("sar_orbit_consistency", "s2_processing_baseline"):
        stack = json.loads(_path(facts["stack_file"], cache, case_dir).read_text(encoding="utf-8"))
        items = _items(stack, cache, case_dir)
        if family == "sar_orbit_consistency":
            orbit = facts["required_relative_orbit"]
            return items, ["--check-orbit", "--orbit-direction", facts["required_orbit_direction"],
                           "--relative-orbit", "any" if orbit is None else str(orbit)]
        return items, ["--check-baseline", "--baseline-rule", BASELINES[facts["required_processing_baseline"]]]
    # plain: a reported statistic of a raster is a declared summary number
    if facts.get("operation") in ("min", "max", "mean", "sum") and "report_file" in facts:
        entry = (f"key={facts['report_field']},statistic={facts['operation']},"
                 f"source={_path(facts['source_raster'], cache, case_dir)}")
        if facts.get("vertical_unit"):
            entry += f",unit={SUMMARY_UNITS.get(facts['vertical_unit'], facts['vertical_unit'])}"
        return [str(_path(facts["report_file"], cache, case_dir))], ["--summary", entry]
    return [], []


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
        except (KeyError, ValueError, OSError, StopIteration) as error:
            rows.append({**row, "status": "not-covered", "detail": f"{type(error).__name__}: {error}"})
            continue
        if not paths:
            rows.append({**row, "status": "not-covered", "detail": "no delivered file or binding the checks can use"})
            continue
        completed = subprocess.run([sys.executable, "-m", "terraproof", "check", *paths, *extra, "--format", "json"],
                                   capture_output=True, text=True, encoding="utf-8", cwd=work)
        try:
            result = json.loads(completed.stdout)
        except ValueError:
            rows.append({**row, "status": "error", "exit": completed.returncode, "detail": completed.stderr[-400:]})
            continue
        targets = TARGETS.get(case["family"]) or ["report.summary_value"]
        statuses, order = {}, ("fail", "not-run", "warn", "pass")
        for check in result["checks"]:
            if check["id"] in targets:
                statuses[check["id"]] = min(filter(None, [statuses.get(check["id"]), check["status"]]), key=order.index)
        rows.append({**row, "status": "ran", "exit": completed.returncode, "grade": result.get("grade"),
                     "targets": statuses, "missing_targets": sorted(set(targets) - set(statuses))})
    return {"schema": "terraproof.phase12-t3/1", "rows": rows}


if __name__ == "__main__":
    cache, out, report = (Path(arg).resolve() for arg in sys.argv[1:4])
    results = score(run(cache, out, report), CASES)
    report.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in results.items() if k != "rows"}, indent=2))

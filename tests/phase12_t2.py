"""Phase 12 T2 measurement: the checks as of `375ada8`, on the sealed T2 cases, scored once.

Same rules as tests/phase12_t0.py and phase12_t1.py: the mapping uses the fact keys documented in
evals/verification-heldout-t2/README.md and the delivered files only, never `kind`, `oracle`,
`scenario` or the output description; `kind` is read by `score` after every case ran. Paths in the
cases start with `cache/` (the fetch cache) or `derived/` (the derive output).

Web Mercator: the facts define the true value as a ground measure on the ellipsoid, so the delivered
values are checked with `geometry.metric_values` (geodesic), which is the family's scored target. With
that basis `crs.metric_operation` accepts any CRS with an ellipsoid and cannot judge a delivered value,
so it is not scored. A buffer whose source is a feature selection, and a raster area above a threshold,
have no binding for the selection or the threshold: not covered.

    python tests/phase12_t2.py CACHE OUT_DIR REPORT.json
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import shapely
import shapely.geometry

sys.path.insert(0, str(Path(__file__).resolve().parent))
from phase12_t0 import _points, score  # noqa: E402  (same CSV adapter and the registered scoring)

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "verification-heldout-t2" / "cases.json"
TARGETS = {
    "bathymetry": ["bathymetry.vertical_reference", "bathymetry.reference_agreement", "bathymetry.coverage",
                   "bathymetry.holdout_independence"],
    "web_mercator_measurement": ["geometry.metric_values"],
    "crs_area_of_use": ["crs.area_of_use"],
    "vector_topology": ["geometry.duplicates", "geometry.overlaps"],
    "spatial_leakage": ["geoai.spatial_leakage"],
    "mass_conservation": ["raster.mass_conservation"],
    "sar_orbit_consistency": ["sar.orbit_consistency"],
    "sentinel2_processing_baseline": ["rs.baseline_consistency"],
}
UNBOUND = {
    "bathymetry": ["accuracy_requirement.max_abs_median_residual_m", "map_cell_size_m"],
    "web_mercator_measurement": ["input_selection", "selection", "elevation_threshold_m", "tolerance_relative"],
    "crs_area_of_use": ["crs", "axis_order"],
    "vector_topology": ["input_selection", "unique_key", "overlap_tolerance_m2", "expected_features"],
    "spatial_leakage": ["distance_definition", "samples_from"],
    "mass_conservation": ["aggregation", "target_crs", "target_resolution"],
    "sar_orbit_consistency": ["product", "area_of_interest"],
    "sentinel2_processing_baseline": ["reflectance_conversion", "composite", "area_of_interest"],
}
UNITS = {"metre": "m", "meter": "m", "m": "m", "foot": "ft", "ft": "ft"}
METRIC_UNITS = {"km2": "square_kilometre", "m2": "square_metre", "ha": "hectare", "km": "kilometre", "m": "metre"}
SPATIAL = (".tif", ".tiff", ".geojson", ".gpkg", ".shp")


def _resolve(path: str, cache: Path, out: Path) -> Path:
    if path.startswith("cache/"):
        return cache / path[len("cache/"):]
    return out / path[len("derived/"):] if path.startswith("derived/") else out / path


def _aoi(area: dict, work: Path) -> Path:
    if "bbox_lonlat" in area:
        geometry = shapely.box(*area["bbox_lonlat"])
    else:
        lon, lat = area["point_lonlat"]
        geometry = shapely.box(lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01)
    path = work / "aoi.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": shapely.geometry.mapping(geometry)}]}), encoding="utf-8")
    return path


def _outputs(case, cache, out):
    return [(o.get("role"), _resolve(o["path"], cache, out)) for o in case["output"]["files"]]


def arguments(case, cache: Path, out: Path, work: Path):
    family, facts = case["family"], case["facts"]
    outputs = _outputs(case, cache, out)
    spatial = [str(p) for _, p in outputs if p.suffix.lower() in SPATIAL]
    if family == "bathymetry":
        roles = dict(outputs)
        lon, lat = facts["reference_lon_field"], facts["reference_lat_field"]
        reference = _points(_resolve(facts["reference_file"], cache, out), lon, lat, facts["reference_horizontal_crs"],
                            work / "reference.gpkg")
        training = _points(roles["map input soundings"], lon, lat, facts["reference_horizontal_crs"], work / "training.gpkg")
        accuracy = facts["accuracy_requirement"]
        config = {
            "output_vertical": {"datum": facts["map_vertical_datum"], "unit": UNITS[facts["map_unit"]],
                                "positive": facts["map_positive_direction"]},
            "reference": {"path": reference.name, "field": facts["reference_depth_field"],
                          "vertical": {"datum": facts["reference_vertical_datum"], "unit": UNITS[facts["reference_unit"]],
                                       "positive": facts["reference_positive_direction"]}},
            "limits": {"max_abs_error_m": accuracy["tolerance_constant_m"],
                       "max_error_depth_fraction": accuracy["tolerance_depth_fraction"],
                       "min_within_fraction": accuracy["min_fraction_within"],
                       "min_coverage": facts["coverage_requirement"]["min_fraction_of_reference_points"]},
            "training": {"path": training.name},
        }
        (work / "bathymetry.json").write_text(json.dumps(config), encoding="utf-8")
        return [str(roles["map"])], ["--bathymetry", str(work / "bathymetry.json")]
    if family == "web_mercator_measurement":
        measurement = facts["measurement"]
        if measurement not in ("area of each polygon", "length of each line"):
            return [], []
        quantity = "area" if measurement.startswith("area") else "length"
        vectors = [p for p in spatial if not p.endswith((".tif", ".tiff"))]
        return vectors[:1], ["--metric-quantity", quantity, "--metric-property", facts["result_field"],
                             "--metric-unit", METRIC_UNITS[facts["measurement_unit"]],
                             "--operation", quantity, "--metric-basis", "geodesic"]
    if family == "crs_area_of_use":
        return spatial, ["--check-area-of-use", "--aoi", str(_aoi(facts["area_of_interest"], work))]
    if family == "vector_topology":
        return spatial, ["--topology"]
    if family == "spatial_leakage":
        x_field, y_field = facts["coordinate_fields"]
        tables = dict(outputs)
        train = _points(tables["train"], x_field, y_field, facts["coordinate_crs"], work / "train.gpkg")
        test = _points(tables["test"], x_field, y_field, facts["coordinate_crs"], work / "test.gpkg")
        return [str(test)], ["--train-split", str(train), "--test-split", str(test),
                             "--leakage-buffer-m", str(facts["min_separation_m"])]
    if family == "mass_conservation":
        return spatial, ["--mass-source", str(_resolve(facts["input_file"], cache, out)),
                         "--mass-rtol", str(facts["total_tolerance_relative"])]
    if family in ("sar_orbit_consistency", "sentinel2_processing_baseline"):
        stack = json.loads(dict(outputs)["stack"].read_text(encoding="utf-8"))
        items = [str(_resolve(scene["stac_item"], cache, out)) for scene in stack["scenes"]]
        if family == "sar_orbit_consistency":
            orbit = facts["required_relative_orbit"]
            return items, ["--check-orbit", "--orbit-direction", facts["required_pass_direction"],
                           "--relative-orbit", "any" if orbit is None else str(orbit)]
        rule = facts["baseline_consistency"]
        baseline = ("04.00-or-later" if "04.00 or later" in rule else "before-04.00" if "before 04.00" in rule
                    else "same-side")
        return items, ["--check-baseline", "--baseline-rule", baseline]
    extra = ["--check-area-of-use"]
    if any(p.endswith((".geojson", ".gpkg", ".shp")) for p in spatial):
        extra.append("--topology")
    return spatial, extra


def run(cache: Path, out: Path, report: Path) -> dict:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    cases = cases["cases"] if isinstance(cases, dict) else cases
    rows = []
    for case in cases:
        work = report.parent / "work" / case["id"]
        work.mkdir(parents=True, exist_ok=True)
        row = {"id": case["id"], "family": case["family"], "uncovered": UNBOUND.get(case["family"], [])}
        try:
            paths, extra = arguments(case, cache, out, work)
        except (KeyError, ValueError, OSError) as error:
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
        targets = TARGETS.get(case["family"]) or sorted({c["id"] for c in result["checks"]} & {
            check for checks in TARGETS.values() for check in checks})
        statuses, order = {}, ("fail", "not-run", "warn", "pass")
        for check in result["checks"]:
            if check["id"] in targets:
                statuses[check["id"]] = min(filter(None, [statuses.get(check["id"]), check["status"]]), key=order.index)
        rows.append({**row, "status": "ran", "exit": completed.returncode, "grade": result.get("grade"),
                     "targets": statuses, "missing_targets": sorted(set(targets) - set(statuses))})
    return {"schema": "terraproof.phase12-t2/1", "rows": rows}


if __name__ == "__main__":
    cache, out, report = (Path(arg).resolve() for arg in sys.argv[1:4])
    results = score(run(cache, out, report), CASES)
    report.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in results.items() if k != "rows"}, indent=2))

"""Phase 12 T1 measurement: the checks as fixed after T0, on the sealed T1 cases, scored once.

Same rules as tests/phase12_t0.py: the mapping uses the fact keys documented in
evals/verification-heldout-t1/README.md and the delivered files only, never `kind`, `oracle`,
`scenario` or the output description; `kind` is read by `score` after every case ran. Every fact with a
binding is declared, including the bindings added after T0; facts without one are listed in `UNBOUND`.

    python tests/phase12_t1.py CACHE OUT_DIR REPORT.json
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
CASES = ROOT / "evals" / "verification-heldout-t1" / "cases.json"
TARGETS = {
    "bathymetry": ["bathymetry.vertical_reference", "bathymetry.reference_agreement", "bathymetry.coverage",
                   "bathymetry.holdout_independence"],
    "web_mercator_measurement": ["crs.metric_operation", "geometry.metric_values"],
    "crs_area_of_use": ["crs.area_of_use"],
    "vector_topology": ["geometry.duplicates", "geometry.overlaps"],
    "spatial_leakage": ["geoai.spatial_leakage"],
    "mass_conservation": ["raster.mass_conservation"],
    "sar_orbit_consistency": ["sar.orbit_consistency"],
    "s2_processing_baseline": ["rs.baseline_consistency"],
}
UNBOUND = {
    "bathymetry": ["map_sampling", "vertical_datum_relationship_file"],
    "web_mercator_measurement": ["elevation_threshold_m", "tolerance_relative"],
    "crs_area_of_use": ["dataset_crs", "area_rule"],
    "vector_topology": ["uniqueness_key", "overlap_area_tolerance_m2", "shared_boundaries_allowed"],
    "spatial_leakage": ["distance_rule", "repeated_training_locations_allowed"],
    "mass_conservation": ["operation", "result_quantity", "conserved_total"],
    "sar_orbit_consistency": ["required_instrument_mode", "required_product_type", "area_of_interest_lonlat"],
    "s2_processing_baseline": ["reflectance_formula"],
}
UNITS = {"m": "m", "metre": "m", "ft": "ft", "foot": "ft", "us-ft": "us-ft"}
OPERATIONS = {"area": "area", "buffer": "buffer"}
METRIC_UNITS = {"km2": "square_kilometre", "m2": "square_metre", "ha": "hectare", "km": "kilometre", "m": "metre"}
BASELINES = {"04.00 or later": "04.00-or-later", "earlier than 04.00": "before-04.00"}
SPATIAL = (".tif", ".tiff", ".geojson", ".gpkg", ".shp")


def _operation(measurement: str) -> str:
    return "buffer" if "buffer" in measurement else "length" if "length" in measurement else "area"


def _bathymetry(facts, case_dir: Path, work: Path):
    lon, lat = facts["reference_lon_field"], facts["reference_lat_field"]
    reference = _points(case_dir / facts["reference_file"], lon, lat, facts["reference_horizontal_crs"],
                        work / "reference.gpkg")
    # The build soundings are published survey rows with the same columns as the check soundings.
    training = _points(case_dir / facts["map_build_soundings_file"], lon, lat, facts["reference_horizontal_crs"],
                       work / "training.gpkg")
    vertical = {"datum": facts["reference_vertical_datum"], "unit": UNITS[facts["reference_unit"]],
                "positive": facts["reference_positive_direction"]}
    if "map_datum_above_reference_datum_m" in facts:
        vertical["output_datum_above_reference_m"] = facts["map_datum_above_reference_datum_m"]
    config = {
        "output_vertical": {"datum": facts["map_vertical_datum"], "unit": UNITS[facts["map_unit"]],
                            "positive": facts["map_positive_direction"]},
        "reference": {"path": reference.name, "field": facts["reference_depth_field"], "vertical": vertical},
        "limits": {"max_abs_error_m": facts["accuracy_a_m"], "max_error_depth_fraction": facts["accuracy_b"],
                   "min_within_fraction": facts["accuracy_min_fraction"],
                   "min_coverage": facts["coverage_min_fraction"]},
        "training": {"path": training.name},
    }
    (work / "bathymetry.json").write_text(json.dumps(config), encoding="utf-8")
    return [str(case_dir / facts["map_file"])], ["--bathymetry", str(work / "bathymetry.json")]


def _stack(facts, case_dir: Path):
    stack = json.loads((case_dir / facts["stack_file"]).read_text(encoding="utf-8"))
    return [str(case_dir / entry["item"]) for entry in stack["stack"]]


def arguments(case, out: Path, work: Path):
    family, facts = case["family"], case["facts"]
    case_dir = out / case["id"]
    if family == "bathymetry":
        return _bathymetry(facts, case_dir, work)
    if family == "web_mercator_measurement":
        result = case_dir / facts["result_file"]
        if result.suffix.lower() not in SPATIAL:
            return [], []
        operation = _operation(facts["measurement"])
        extra = ["--operation", operation, "--metric-basis", "geodesic", "--metric-quantity", operation]
        if operation == "buffer":
            extra += ["--buffer-distance-m", str(facts["buffer_radius_m"]),
                      "--buffer-source", str(case_dir / facts["feature_layer"])]
        else:
            extra += ["--metric-property", facts["result_field"], "--metric-unit", METRIC_UNITS[facts["measurement_unit"]]]
        return [str(result)], extra
    if family == "crs_area_of_use":
        west, south, east, north = facts["area_of_interest_lonlat"]
        aoi = work / "aoi.geojson"
        aoi.write_text(json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
            "geometry": shapely.geometry.mapping(shapely.box(west, south, east, north))}]}), encoding="utf-8")
        return [str(case_dir / facts["dataset_file"])], ["--check-area-of-use", "--aoi", str(aoi)]
    if family == "vector_topology":
        return [str(case_dir / facts["layer_file"])], ["--topology"]
    if family == "spatial_leakage":
        train, test = case_dir / facts["train_file"], case_dir / facts["test_file"]
        return [str(test)], ["--train-split", str(train), "--test-split", str(test),
                             "--leakage-buffer-m", str(facts["min_train_test_separation_m"])]
    if family == "mass_conservation":
        if len(facts["source_files"]) != 1:
            return [], []  # the check takes one source raster
        return [str(case_dir / facts["result_file"])], ["--mass-source", str(case_dir / facts["source_files"][0]),
                                                        "--mass-rtol", str(facts["total_tolerance_relative"])]
    if family == "sar_orbit_consistency":
        return _stack(facts, case_dir), ["--check-orbit", "--orbit-direction", facts["required_orbit_state"],
                                         "--relative-orbit", str(facts["required_relative_orbit"])]
    if family == "s2_processing_baseline":
        return _stack(facts, case_dir), ["--check-baseline", "--baseline-rule",
                                         BASELINES[facts["required_processing_baseline"]]]
    result = case_dir / facts["result_file"] if "result_file" in facts else None
    if result is None or result.suffix.lower() not in SPATIAL:
        return [], []
    return [str(result)], ["--check-area-of-use"] + (["--topology"] if result.suffix.lower() != ".tif" else [])


def run(out: Path, report: Path) -> dict:
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    rows = []
    for case in cases:
        work = report.parent / "work" / case["id"]
        work.mkdir(parents=True, exist_ok=True)
        row = {"id": case["id"], "family": case["family"], "uncovered": UNBOUND.get(case["family"], [])}
        try:
            paths, extra = arguments(case, out, work)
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
        statuses = {}
        order = ("fail", "not-run", "warn", "pass")
        for check in result["checks"]:
            if check["id"] in targets:
                statuses[check["id"]] = min(filter(None, [statuses.get(check["id"]), check["status"]]), key=order.index)
        rows.append({**row, "status": "ran", "exit": completed.returncode, "grade": result.get("grade"),
                     "targets": statuses, "missing_targets": sorted(set(targets) - set(statuses))})
    return {"schema": "terraproof.phase12-t1/1", "rows": rows}


if __name__ == "__main__":
    _cache, out, report = (Path(arg).resolve() for arg in sys.argv[1:4])
    results = score(run(out, report), CASES)
    report.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in results.items() if k != "rows"}, indent=2))

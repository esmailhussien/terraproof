"""Regression controls for reference accuracy, coverage, vertical conventions, and repeat runs."""

import json
from pathlib import Path

import numpy as np
import pyogrio.raw
import pytest
import rasterio
import shapely
from pyproj import Transformer

from terraproof.cli import main


@pytest.fixture
def small_raster(make_raster):
    def write(name, data, **kwargs):
        return make_raster(name, data, overviews=False, **kwargs)
    return write


@pytest.fixture
def audit(tmp_path):
    vertical = {"datum": "EPSG:3855", "unit": "m", "positive": "down"}
    depths = np.array([[2, 7], [12, 17]], dtype="float32")
    centres = [(500005, 4999995), (500015, 4999995), (500005, 4999985), (500015, 4999985)]

    def write_points(name, points, z, groups):
        path = tmp_path / name
        transformer = Transformer.from_crs("EPSG:32636", "EPSG:4326", always_xy=True)
        xy = list(zip(*transformer.transform(*zip(*points))))
        wkb = shapely.to_wkb(shapely.points(xy))
        pyogrio.raw.write(path, wkb, [np.asarray(z, dtype=float), np.asarray(groups, dtype=object)],
                          ["depth", "track"], geometry_type="Point", crs="EPSG:4326", driver="GPKG")
        return name

    reference = write_points("holdout.gpkg", centres, depths.ravel(), ["test"] * 4)
    config = {"output_vertical": vertical.copy(),
              "reference": {"path": reference, "field": "depth", "vertical": vertical.copy()},
              "limits": {"max_rmse_m": 1, "max_abs_bias_m": 0.5, "min_coverage": 0.75, "min_band_coverage": 0.5}}
    path = tmp_path / "bathymetry.json"

    def run(raster, capsys, *args):
        path.write_text(json.dumps(config), encoding="utf-8")
        exit_code = main(["check", raster, "--bathymetry", str(path), *args])
        output = capsys.readouterr()
        assert output.out, output.err
        report = json.loads(output.out)
        return exit_code, {check["id"].split(".", 1)[1]: check for check in report["checks"]
                           if check["family"] == "bathymetry"}, report

    return config, path, depths, centres, write_points, run


def test_offset_and_selective_missingness_fail_independently(audit, small_raster, capsys):
    config, _, depths, _, _, run = audit
    baseline = small_raster("baseline.tif", depths)
    assert run(baseline, capsys)[0] == 0

    shifted = small_raster("plus_two_metres.tif", depths + 2)
    exit_code, checks, _ = run(shifted, capsys)
    assert exit_code == 3 and checks["reference_agreement"]["status"] == "fail"
    assert checks["reference_agreement"]["evidence"]["bias_m"] == 2
    assert checks["coverage"]["status"] == "pass"

    complete = small_raster("with_harder_cells.tif", [[2., 7.], [12.5, 17.5]])
    _, complete_checks, _ = run(complete, capsys)
    assert complete_checks["reference_agreement"]["evidence"]["rmse_m"] > 0
    config["mask"] = Path(small_raster("osw.tif", [[1, 1], [1, 0]], nodata=0)).name
    partial = small_raster("partial.tif", [[2., 7.], [-9999., -9999.]])
    exit_code, checks, _ = run(partial, capsys)
    assert exit_code == 3 and checks["coverage"]["status"] == "fail"
    coverage = checks["coverage"]["evidence"]
    assert coverage["coverage"] == 0.5
    assert coverage["mask_excluded_cells"] == coverage["unpredicted_inside_mask"] == 1
    assert checks["reference_agreement"]["status"] == "pass"
    assert checks["reference_agreement"]["evidence"]["rmse_m"] == 0
    assert coverage["depth_bands"][3]["coverage"] == 0


def test_vertical_conversion_and_conflicting_metadata(audit, small_raster, capsys):
    config, _, depths, _, _, run = audit
    raster = small_raster("encoded_elevations_ft.tif", -(depths / 0.3048 + 1), offset=1)
    config["output_vertical"].update(unit="ft", positive="up")
    _, checks, _ = run(raster, capsys)
    assert checks["vertical_reference"]["status"] == "pass"
    assert checks["reference_agreement"]["evidence"]["rmse_m"] < 1e-6
    config["reference"]["vertical"]["datum"] = "Local harbour datum"
    exit_code, checks, _ = run(raster, capsys)
    assert exit_code == 3 and checks["reference_agreement"]["status"] == "not-run"
    assert checks["vertical_reference"]["status"] == "fail"
    config["reference"]["vertical"]["datum"] = "EPSG:3855"
    with rasterio.open(raster, "r+") as dst:
        dst.set_band_unit(1, "metre")
    assert run(raster, capsys)[1]["vertical_reference"]["status"] == "fail"


def test_cell_medians_outside_grid_and_no_matching_predictions(audit, small_raster, capsys):
    config, _, depths, centres, write_points, run = audit
    config["reference"]["path"] = write_points("extra.gpkg", [*centres, centres[0], (500025, 4999995)],
                                               [*depths.ravel(), 4, 7], ["test"] * 6)
    raster = small_raster("with_median.tif", [[3., 7.], [12., 17.]])
    _, checks, _ = run(raster, capsys)
    coverage = checks["coverage"]["evidence"]
    assert coverage["coverage"] == 0.8 and coverage["outside_grid_cells"] == 1
    assert coverage["reference_cells"] == 5 and checks["reference_agreement"]["evidence"]["rmse_m"] == 0
    missing = small_raster("empty.tif", np.full((2, 2), -9999.0))
    _, checks, _ = run(missing, capsys)
    assert checks["coverage"]["status"] == "fail" and checks["reference_agreement"]["status"] == "not-run"


def test_repeatability_and_training_overlap(audit, small_raster, capsys):
    config, _, depths, centres, write_points, run = audit
    primary = small_raster("original.tif", depths)
    config["reference"]["group_field"] = "track"
    config["training"] = {"path": write_points("training.gpkg", [centres[0], (500025, 4999995)], [2, 7],
                                               ["train", "test"]), "group_field": "track"}
    repeat = small_raster("repeat.tif", [[2., 8.], [12., -9999.]])
    config["repeat"] = {"path": Path(repeat).name, "max_abs_delta_m": 0.5, "min_footprint_overlap": 0.8}
    _, checks, report = run(primary, capsys)
    holdout = checks["holdout_independence"]
    assert holdout["status"] == "fail"
    assert holdout["evidence"]["shared_cells"] == 1 and holdout["evidence"]["shared_groups"] == ["test"]
    result = checks["repeatability"]
    assert result["status"] == "fail" and result["evidence"]["footprint_overlap"] == 0.75
    assert result["evidence"]["max_abs_delta_m"] == 1.0
    assert {r["role"] for r in report["inputs"]} >= {"bathymetry-config", "bathymetry-repeat", "bathymetry-training"}
    config["repeat"]["path"] = Path(primary).name
    assert run(primary, capsys)[1]["repeatability"]["status"] == "not-run"


def test_without_limits_reports_values_for_review(audit, small_raster, capsys):
    config, _, depths, _, _, run = audit
    config.pop("limits")
    raster = small_raster("without_limits.tif", depths)
    exit_code, checks, _ = run(raster, capsys)
    assert exit_code == 2
    assert checks["coverage"]["status"] == checks["reference_agreement"]["status"] == "warn"


def test_bathymetry_cli_mcp_and_markdown_agree(audit, small_raster, capsys):
    pytest.importorskip("mcp")
    from test_mcp import call

    _, path, depths, _, _, run = audit
    raster = small_raster("report.tif", depths)
    _, _, cli = run(raster, capsys)
    payload = call("run_checks", {"paths": [raster], "bathymetry": str(path), "lang": "ar"}).structured_content
    assert payload["report"] == cli
    assert "نتائج الأعماق حسب العمق المرجعي" in payload["markdown"]
    assert "| [0, 5) | 1 / 1 | 100.0%" in payload["markdown"]


def test_project_file_declares_the_audit_and_reaches_its_goal(audit, small_raster, capsys, tmp_path):
    config, path, depths, _, _, _ = audit
    path.write_text(json.dumps(config), encoding="utf-8")
    raster = small_raster("depth.tif", depths)
    project = tmp_path / "terraproof.json"
    deliverable = {"name": "depth", "outputs": [raster], "goals": ["bathymetry-holdout"]}
    project.write_text(json.dumps({"schema": "terraproof.project/1", "deliverables": [deliverable]}), encoding="utf-8")
    assert main(["verify", str(project), "--plan", "--format", "json"]) == 3
    assert "bathymetry" in capsys.readouterr().out

    deliverable["bathymetry"] = path.name  # relative to the project file
    project.write_text(json.dumps({"schema": "terraproof.project/1", "deliverables": [deliverable]}), encoding="utf-8")
    assert main(["verify", str(project), "--plan"]) == 0
    capsys.readouterr()
    assert main(["verify", str(project), "--format", "json"]) == 0
    row = json.loads(capsys.readouterr().out)["deliverables"][0]
    assert (row["status"], row["grade"]) == ("verified", "decision-grade")


def test_soundings_withheld_from_a_dense_survey_share_cells_without_failing(audit, small_raster, capsys):
    # Held-out soundings a few metres from their training neighbours share every 10 m cell, but none is a training point.
    config, _, depths, centres, write_points, run = audit
    neighbours = [(x + 3, y - 2) for x, y in centres]
    config["training"] = {"path": write_points("dense_training.gpkg", neighbours, depths.ravel(), ["train"] * 4)}
    _, checks, _ = run(small_raster("dense.tif", depths), capsys)
    holdout = checks["holdout_independence"]
    assert holdout["status"] == "pass", holdout["message"]
    evidence = holdout["evidence"]
    assert evidence["duplicate_points"] == 0 and evidence["shared_cells"] == 4 and evidence["shared_cell_share"] == 1.0
    assert evidence["duplicate_tolerance_m"] == 0.01 and "shared cells alone" in holdout["message"]


def test_a_reference_point_copied_from_training_fails_but_a_new_value_there_does_not(audit, small_raster, capsys):
    config, _, depths, centres, write_points, run = audit
    raster = small_raster("copied.tif", depths)
    # Same location and same value: the reference sounding was used to build the map.
    config["training"] = {"path": write_points("copy.gpkg", [centres[1], (500025, 4999995)], [7, 9], ["a", "b"])}
    holdout = run(raster, capsys)[1]["holdout_independence"]
    assert holdout["status"] == "fail" and holdout["evidence"]["duplicate_points"] == 1
    assert holdout["evidence"]["duplicate_share"] == 0.25
    assert holdout["evidence"]["duplicate_rule"] == "same location within 0.01 m and same value"
    # A training point 5 cm away, or one at the same spot with another value, is not the same measurement.
    config["training"] = {"path": write_points("near.gpkg", [(500015.05, 4999995), centres[2]], [7, 12.4], ["a", "b"])}
    holdout = run(raster, capsys)[1]["holdout_independence"]
    assert holdout["status"] == "pass" and holdout["evidence"]["duplicate_points"] == 0


def test_training_points_without_a_depth_field_are_matched_by_location_alone(audit, small_raster, capsys, tmp_path):
    config, _, depths, centres, _, run = audit
    transformer = Transformer.from_crs("EPSG:32636", "EPSG:4326", always_xy=True)
    wkb = shapely.to_wkb(shapely.points([transformer.transform(*centres[3])]))
    pyogrio.raw.write(tmp_path / "no_depth.gpkg", wkb, [np.asarray(["line 4"], dtype=object)], ["track"],
                      geometry_type="Point", crs="EPSG:4326", driver="GPKG")
    config["training"] = {"path": "no_depth.gpkg"}
    holdout = run(small_raster("no_depth.tif", depths), capsys)[1]["holdout_independence"]
    assert holdout["status"] == "fail" and holdout["evidence"]["duplicate_points"] == 1
    assert "no training value field" in holdout["evidence"]["duplicate_rule"]


def test_a_declared_datum_offset_converts_reference_depths_with_the_right_sign(audit, small_raster, capsys):
    # NAVD88 lies 0.58 m above MLLW, so a point d m below MLLW is d + 0.58 m below NAVD88.
    config, _, depths, centres, write_points, run = audit
    navd88_depths = depths  # the map, in metres below NAVD88
    config["output_vertical"] = {"datum": "NAVD88", "unit": "m", "positive": "down"}
    config["reference"]["path"] = write_points("mllw.gpkg", centres, (navd88_depths - 0.58).ravel(), ["t"] * 4)
    config["reference"]["vertical"] = {"datum": "MLLW", "unit": "m", "positive": "down"}
    raster = small_raster("navd88_depth.tif", navd88_depths)
    exit_code, checks, _ = run(raster, capsys)
    assert checks["vertical_reference"]["status"] == "fail"  # datums differ and no offset is declared
    assert checks["reference_agreement"]["status"] == "not-run"

    config["reference"]["vertical"]["output_datum_above_reference_m"] = 0.58
    exit_code, checks, _ = run(raster, capsys)
    vertical = checks["vertical_reference"]
    assert exit_code == 0 and vertical["status"] == "pass"
    assert vertical["evidence"]["vertical_transform"]["output_datum_above_reference_m"] == 0.58
    assert abs(checks["reference_agreement"]["evidence"]["bias_m"]) < 1e-6

    # The opposite sign moves every reference depth the wrong way: a 1.16 m bias.
    config["reference"]["vertical"]["output_datum_above_reference_m"] = -0.58
    _, checks, _ = run(raster, capsys)
    assert checks["reference_agreement"]["status"] == "fail"
    assert abs(checks["reference_agreement"]["evidence"]["bias_m"] - 1.16) < 1e-6

    # Elevations (positive up) on both sides: NAVD88 elevation = MLLW elevation - 0.58.
    config["output_vertical"]["positive"] = "up"
    config["reference"]["path"] = write_points("mllw_up.gpkg", centres, (-(navd88_depths - 0.58)).ravel(), ["t"] * 4)
    config["reference"]["vertical"].update(positive="up", output_datum_above_reference_m=0.58)
    _, checks, _ = run(small_raster("navd88_elevation.tif", -navd88_depths), capsys)
    assert checks["vertical_reference"]["status"] == "pass"
    assert abs(checks["reference_agreement"]["evidence"]["bias_m"]) < 1e-6


def test_a_datum_offset_between_the_same_datum_fails(audit, small_raster, capsys):
    config, _, depths, _, _, run = audit
    config["reference"]["vertical"]["output_datum_above_reference_m"] = 0.3
    _, checks, _ = run(small_raster("same_datum.tif", depths), capsys)
    assert checks["vertical_reference"]["status"] == "fail" and "both datums are the same" in checks[
        "vertical_reference"]["message"]
    config["reference"]["vertical"]["output_datum_above_reference_m"] = 0
    assert run(small_raster("same_datum_zero.tif", depths), capsys)[1]["vertical_reference"]["status"] == "pass"


def test_per_point_vertical_accuracy_share_overall_and_by_depth_band(audit, small_raster, capsys):
    config, path, depths, _, _, run = audit
    # Errors 0.1, 0.3, 0.2 and 1.0 m at depths 2, 7, 12 and 17 m; a + b x depth allows 0.276, 0.341, 0.406, 0.471.
    raster = small_raster("errors.tif", depths + np.array([[0.1, 0.3], [0.2, 1.0]], dtype="float32"))
    config["limits"].update(max_abs_error_m=0.25, max_error_depth_fraction=0.013, min_within_fraction=0.8)
    exit_code, checks, _ = run(raster, capsys)
    agreement = checks["reference_agreement"]
    accuracy = agreement["evidence"]["vertical_accuracy"]
    assert exit_code == 3 and agreement["status"] == "fail"
    assert (accuracy["within_cells"], accuracy["matched_cells"], accuracy["within_fraction"]) == (3, 4, 0.75)
    assert [band["within_fraction"] for band in accuracy["depth_bands"]] == [1.0, 1.0, 1.0, 0.0, None]
    assert "below the declared minimum share" in agreement["message"]
    config["limits"]["min_within_fraction"] = 0.75
    assert run(raster, capsys)[1]["reference_agreement"]["status"] == "pass"

    # The rule's a and b alone report the share; only min_within_fraction judges it.
    for key in ("min_within_fraction", "max_rmse_m", "max_abs_bias_m"):
        config["limits"].pop(key)
    assert run(raster, capsys)[1]["reference_agreement"]["status"] == "warn"
    config["limits"] = {"min_within_fraction": 0.9}
    path.write_text(json.dumps(config), encoding="utf-8")
    assert main(["check", raster, "--bathymetry", str(path)]) == 1
    assert "min_within_fraction needs" in capsys.readouterr().err


def test_drying_soundings_above_the_datum_are_measurements_not_invalid_records(audit, small_raster, capsys):
    config, _, depths, centres, write_points, run = audit
    drying = depths.copy()
    drying[0, 0] = -0.6  # a sounding 0.6 m above the datum, as on a tidal flat
    config["reference"]["path"] = write_points("drying.gpkg", centres, drying.ravel(), ["test"] * 4)
    config["limits"].update(max_abs_error_m=0.5, max_error_depth_fraction=0.05, min_within_fraction=0.75)
    raster = small_raster("drying_map.tif", drying)
    exit_code, checks, _ = run(raster, capsys)
    coverage = checks["coverage"]
    assert coverage["evidence"]["invalid_reference_records"] == 0
    assert coverage["evidence"]["reference_cells"] == 4 and coverage["status"] == "pass"
    assert coverage["evidence"]["depth_bands"][0]["min_m"] == pytest.approx(-0.6)
    assert checks["reference_agreement"]["status"] == "pass"


def test_a_median_limit_catches_a_constant_datum_offset_that_a_wide_tolerance_accepts(audit, small_raster, capsys):
    config, path, depths, _, _, run = audit
    # A map on the wrong vertical datum: 0.96 m too deep at every cell, inside 1.0 m + 5 % x depth everywhere.
    raster = small_raster("wrong_datum.tif", depths + 0.96)
    config["limits"] = {"min_coverage": 0.75, "min_band_coverage": 0.5, "max_abs_error_m": 1.0,
                        "max_error_depth_fraction": 0.05, "min_within_fraction": 0.95}
    exit_code, checks, _ = run(raster, capsys)
    agreement = checks["reference_agreement"]
    assert exit_code == 0 and agreement["status"] == "pass"  # the gap: every point agrees
    assert agreement["evidence"]["vertical_accuracy"]["within_fraction"] == 1.0
    assert agreement["evidence"]["median_error_m"] == pytest.approx(0.96, abs=1e-5)
    assert [band["median_error_m"] for band in checks["coverage"]["evidence"]["depth_bands"]] == pytest.approx(
        [0.96, 0.96, 0.96, 0.96, None], abs=1e-5)

    config["limits"]["max_abs_median_error_m"] = 0.3
    exit_code, checks, _ = run(raster, capsys)
    agreement = checks["reference_agreement"]
    assert exit_code == 3 and agreement["status"] == "fail"
    assert agreement["evidence"]["limits"]["max_abs_median_error_m"] == 0.3
    assert "Median error +0.960 m exceeds the declared limit of 0.3 m" in agreement["message"]

    path.write_text(json.dumps(config), encoding="utf-8")
    main(["check", raster, "--bathymetry", str(path), "--format", "md"])
    markdown = capsys.readouterr().out
    assert "| MAE (m) | RMSE (m) | Bias (m) | Median (m) |" in markdown
    assert "| [0, 5) | 1 / 1 | 100.0% | 0.960 | 0.960 | 0.960 | 0.960 |" in markdown


def test_a_median_limit_passes_a_correct_map_with_a_few_large_outliers(audit, small_raster, capsys, tmp_path):
    config, _, _, _, write_points, run = audit
    depths = np.arange(1, 17, dtype="float32").reshape(4, 4)
    centres = [(500005 + 10 * col, 4999995 - 10 * row) for row in range(4) for col in range(4)]
    config["reference"]["path"] = write_points("dense.gpkg", centres, depths.ravel(), ["test"] * 16)
    errors = np.tile(np.array([0.1, -0.1], dtype="float32"), 8).reshape(4, 4)
    errors[0, 1] = errors[2, 2] = errors[3, 3] = 5.0  # three gross errors among sixteen cells
    raster = small_raster("outliers.tif", depths + errors)
    config["limits"] = {"min_coverage": 0.75, "min_band_coverage": 0.5, "max_abs_median_error_m": 0.3}
    exit_code, checks, _ = run(raster, capsys)
    agreement = checks["reference_agreement"]
    assert exit_code == 0 and agreement["status"] == "pass"  # a supplied median limit judges: no warning
    assert agreement["evidence"]["bias_m"] > 0.9  # the outliers move the mean
    assert abs(agreement["evidence"]["median_error_m"]) <= 0.1 + 1e-5
    assert "is within the declared limit of 0.3 m" in agreement["message"]
    config["limits"]["max_abs_bias_m"] = 0.3
    assert run(raster, capsys)[1]["reference_agreement"]["status"] == "fail"


@pytest.mark.parametrize("value", [-0.1, float("nan"), float("inf"), "0.3", True])
def test_an_invalid_median_limit_is_a_config_error(audit, small_raster, capsys, value):
    config, path, depths, _, _, _ = audit
    config["limits"]["max_abs_median_error_m"] = value
    path.write_text(json.dumps(config), encoding="utf-8")
    assert main(["check", small_raster("depth.tif", depths), "--bathymetry", str(path)]) == 1
    assert "limits.max_abs_median_error_m must be a finite number" in capsys.readouterr().err

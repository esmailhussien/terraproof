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

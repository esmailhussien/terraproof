"""Tests for deterministic SARIF 2.1.0 output across lint, check, audit, and plugin checks."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from terraproof import __version__
from terraproof.checks import CheckResult, check_plugin, clear_plugins
from terraproof.cli import main as cli_main
from terraproof.evidence.sarif import SARIF_SCHEMA, SARIF_VERSION


@pytest.fixture(autouse=True)
def _clean_plugins(monkeypatch):
    monkeypatch.setenv("TERRAPROOF_DISABLE_PLUGINS", "1")
    monkeypatch.delenv("TERRAPROOF_PLUGINS", raising=False)
    clear_plugins()
    yield
    clear_plugins()


def _write_raster(path: Path, *, clean: bool = True) -> Path:
    arr = np.array([[1.0, 2.0], [3.0, 4.0]], dtype=np.float32)
    kwargs = (
        {"nodata": -9999.0, "tiled": True, "blockxsize": 16, "blockysize": 16, "compress": "deflate"}
        if clean
        else {}
    )
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=2,
        width=2,
        count=1,
        dtype="float32",
        crs="EPSG:32636",
        transform=from_origin(500000.0, 3400000.0, 10.0, 10.0),
        **kwargs,
    ) as dst:
        dst.write(arr, 1)
    return path


def _assert_valid_sarif_envelope(doc: dict) -> dict:
    assert doc["$schema"] == SARIF_SCHEMA
    assert doc["version"] == SARIF_VERSION
    assert isinstance(doc["runs"], list) and len(doc["runs"]) == 1
    run = doc["runs"][0]
    driver = run["tool"]["driver"]
    assert driver["name"] == "Terraproof"
    assert driver["version"] == __version__
    rule_ids = {r["id"] for r in driver["rules"]}
    for res in run["results"]:
        assert res["ruleId"] in rule_ids
        assert res["level"] in ("error", "warning", "note")
        assert res["message"]["text"]
        assert res["partialFingerprints"]["primaryLocationLineHash"]
        for loc in res.get("locations", []):
            uri = loc["physicalLocation"]["artifactLocation"]["uri"]
            assert "\\" not in uri
            assert not uri.startswith("./")
    return run


def test_lint_sarif_for_script_and_notebook_is_deterministic(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    sub = tmp_path / "src"
    sub.mkdir()
    script = sub / "bad_crs.py"
    script.write_text(
        "import geopandas as gpd\n"
        "gdf = gpd.read_file('parcels.gpkg').to_crs('EPSG:4326')\n"
        "areas = gdf.geometry.area\n",
        encoding="utf-8",
    )
    nb = sub / "analysis.ipynb"
    nb.write_text(
        json.dumps(
            {
                "cells": [
                    {
                        "cell_type": "code",
                        "source": [
                            "import geopandas as gpd\n",
                            "g = gpd.read_file('a.gpkg').to_crs(3857)\n",
                            "b = g.buffer(100)\n",
                        ],
                    }
                ],
                "metadata": {},
                "nbformat": 4,
                "nbformat_minor": 5,
            }
        ),
        encoding="utf-8",
    )

    assert cli_main(["lint", "src", "--format", "sarif"]) == 3
    first_raw = capsys.readouterr().out
    assert cli_main(["lint", "src", "--format", "sarif"]) == 3
    second_raw = capsys.readouterr().out
    assert first_raw == second_raw

    doc = json.loads(first_raw)
    run = _assert_valid_sarif_envelope(doc)
    assert len(run["results"]) == 2
    by_uri = {r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]: r for r in run["results"]}
    assert "src/bad_crs.py" in by_uri
    assert by_uri["src/bad_crs.py"]["ruleId"] == "TP001"
    assert by_uri["src/bad_crs.py"]["level"] == "error"
    assert by_uri["src/bad_crs.py"]["locations"][0]["physicalLocation"]["region"]["startLine"] == 3

    assert "src/analysis.ipynb" in by_uri
    assert by_uri["src/analysis.ipynb"]["properties"]["notebookCell"] == 1


def test_check_sarif_omits_passes_and_includes_warnings_and_plugin_errors(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    clean_tif = _write_raster(tmp_path / "clean.tif", clean=True)
    warn_tif = _write_raster(tmp_path / "warn.tif", clean=False)

    # Clean raster has 0 SARIF alerts (passing checks do not generate alerts).
    assert cli_main(["check", "clean.tif", "--format", "sarif"]) == 0
    clean_doc = json.loads(capsys.readouterr().out)
    clean_run = _assert_valid_sarif_envelope(clean_doc)
    assert clean_run["results"] == []
    assert clean_run["properties"]["grade"] == "checks-passed"

    @check_plugin(
        "acme.fail_always",
        "Always fail for SARIF plugin verification.",
        applies_to=("raster",),
    )
    def _fail_always(inputs, params):
        return [
            CheckResult(
                id="acme.fail_always",
                family="acme",
                status="fail",
                message="Policy violated",
                evidence={"output": ds["path"]},
            )
            for ds in inputs
        ]

    assert cli_main(["check", "warn.tif", "--format", "sarif"]) == 3
    warn_doc = json.loads(capsys.readouterr().out)
    run = _assert_valid_sarif_envelope(warn_doc)
    by_rule = {r["ruleId"]: r for r in run["results"]}
    assert "crs.defined" not in by_rule  # passing check omitted
    assert by_rule["raster.nodata_declared"]["level"] == "warning"
    assert by_rule["acme.fail_always"]["level"] == "error"
    assert by_rule["acme.fail_always"]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "warn.tif"
    rules_by_id = {r["id"]: r for r in run["tool"]["driver"]["rules"]}
    assert "plugin" in rules_by_id["acme.fail_always"]["properties"]["tags"]


def test_audit_sarif_expands_embedded_python_lint_findings(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    _write_raster(tmp_path / "layer.tif", clean=False)
    (tmp_path / "pipeline.py").write_text(
        "import geopandas as gpd\n"
        "df = gpd.read_file('x.gpkg').to_crs(4326)\n"
        "buf = df.buffer(50)\n",
        encoding="utf-8",
    )

    assert cli_main(["audit", ".", "--format", "sarif"]) == 3
    doc = json.loads(capsys.readouterr().out)
    run = _assert_valid_sarif_envelope(doc)
    rule_ids = {r["ruleId"] for r in run["results"]}
    assert "TP001" in rule_ids
    assert "lint.static_analysis" not in rule_ids  # expanded to line-level TP001 alert
    assert "raster.nodata_declared" in rule_ids
    tp001 = next(r for r in run["results"] if r["ruleId"] == "TP001")
    assert tp001["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "pipeline.py"
    assert tp001["locations"][0]["physicalLocation"]["region"]["startLine"] == 3


def test_action_yml_supports_sarif_format():
    action_text = (Path(__file__).resolve().parents[2] / "action.yml").read_text(encoding="utf-8")
    assert '"sarif"' in action_text
    assert 'lint_fmt = fmt if fmt in {"json", "sarif"} else "md"' in action_text

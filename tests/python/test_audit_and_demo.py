"""`terraproof audit` (the checks that need no declaration, over discovered files) and `terraproof demo`."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pyogrio.raw
import shapely
from shapely.geometry import Point, box

from terraproof.audit import audit_paths
from terraproof.cli import main as cli_main
from terraproof.demo import generate_demo


def _write_vector(path: Path, geoms: list, crs: str) -> Path:
    pyogrio.raw.write(path, np.array([shapely.to_wkb(g) for g in geoms], dtype=object),
                      [np.arange(len(geoms), dtype=np.int64)], ["id"], geometry_type=geoms[0].geom_type, crs=crs,
                      driver="GeoJSON" if path.suffix.lower() == ".geojson" else "GPKG")
    return path


def _write_stac(path: Path, item_id: str, properties: dict, collection: str) -> Path:
    path.write_text(json.dumps({
        "type": "Feature", "stac_version": "1.0.0", "id": item_id, "collection": collection,
        "geometry": {"type": "Polygon",
                     "coordinates": [[[31.0, 30.0], [31.5, 30.0], [31.5, 30.5], [31.0, 30.5], [31.0, 30.0]]]},
        "bbox": [31.0, 30.0, 31.5, 30.5], "properties": {"proj:epsg": 32636, **properties},
        "assets": {"data": {"href": f"{item_id}.tif", "type": "image/tiff; application=geotiff"}}, "links": [],
    }), encoding="utf-8")
    return path


def test_a_clean_project_audits_to_checks_passed(tmp_path, capsys):
    _write_vector(tmp_path / "train_samples.gpkg", [Point(325000, 3320000), Point(325100, 3320100)], "EPSG:32636")
    _write_vector(tmp_path / "test_samples.gpkg", [Point(330000, 3325000), Point(330100, 3325100)], "EPSG:32636")
    (tmp_path / "clean_script.py").write_text("x = 1 + 2\n", encoding="utf-8")
    (tmp_path / "package.json").write_text('{"name": "demo-app", "version": "1.0.0"}\n', encoding="utf-8")

    code = cli_main(["audit", str(tmp_path), "--operation", "area", "--leakage-buffer-m", "500"])
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and report["grade"] == "checks-passed"  # never decision-grade: nothing was declared
    assert {"crs.area_of_use", "crs.metric_operation", "geoai.spatial_leakage", "lint.static_analysis"} <= {
        c["id"] for c in report["checks"]}
    roles = [r["role"] for r in report["inputs"]]
    assert roles.count("input") == 2 and roles.count("script") == 1  # package.json is not read as data
    assert len(report["parameters"]["audit"]["split_pairs"]) == 1
    assert "next_step" not in report


def test_unrelated_files_are_not_compared_with_each_other(tmp_path):
    _write_vector(tmp_path / "a.gpkg", [box(325000, 3320000, 326000, 3321000)], "EPSG:32636")
    _write_vector(tmp_path / "b.gpkg", [box(31.2, 30.0, 31.3, 30.1)], "EPSG:4326")
    report = audit_paths([tmp_path], lint=False)
    assert "crs.consistent" not in {c["id"] for c in report["checks"]}
    assert report["grade"] == "checks-passed"


def test_audit_catches_leakage_mixed_baselines_and_orbits_and_lint_findings(tmp_path):
    _write_vector(tmp_path / "train.geojson", [Point(31.2, 30.0)], "EPSG:4326")
    _write_vector(tmp_path / "test.geojson", [Point(31.2, 30.0)], "EPSG:4326")
    _write_stac(tmp_path / "s2_pre.json", "S2A_2021",
                {"datetime": "2021-06-01T08:30:00Z", "s2:processing_baseline": "03.01"}, "sentinel-2-l2a")
    _write_stac(tmp_path / "s2_post.json", "S2A_2022",
                {"datetime": "2022-06-01T08:30:00Z", "s2:processing_baseline": "04.00"}, "sentinel-2-l2a")
    _write_stac(tmp_path / "s1_asc.json", "S1A_ASC", {"datetime": "2024-01-01T04:00:00Z",
                "sat:orbit_state": "ascending", "sat:relative_orbit": 87}, "sentinel-1-grd")
    _write_stac(tmp_path / "s1_desc.json", "S1A_DESC", {"datetime": "2024-01-13T16:00:00Z",
                "sat:orbit_state": "descending", "sat:relative_orbit": 160}, "sentinel-1-grd")
    (tmp_path / "bad_gis.py").write_text('gdf = read_file("x.gpkg").to_crs("EPSG:3857")\nb = gdf.buffer(100)\n',
                                         encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "ignored.py").write_text('gdf.to_crs("EPSG:4326").buffer(1)\n', encoding="utf-8")

    out = tmp_path / "audit_ar.html"
    assert cli_main(["audit", str(tmp_path), "--format", "html", "--lang", "ar", "--out", str(out)]) == 3
    page = out.read_text(encoding="utf-8")
    assert '<html lang="ar" dir="rtl">' in page and "<svg " in page and "<circle " in page
    assert "http://" not in page and "https://" not in page

    report = audit_paths([tmp_path])
    statuses = {c["id"]: c["status"] for c in report["checks"]}
    for check_id in ("geoai.spatial_leakage", "rs.baseline_consistency", "sar.orbit_consistency",
                     "lint.static_analysis"):
        assert statuses[check_id] == "fail", check_id
    assert [r["path"] for r in report["inputs"] if r["role"] == "script"] == [str(tmp_path / "bad_gis.py")]


def test_the_aoi_is_not_audited_as_data_and_an_unreadable_file_fails(tmp_path):
    aoi = _write_vector(tmp_path / "aoi.gpkg", [box(31.0, 29.8, 31.5, 30.3)], "EPSG:4326")
    _write_vector(tmp_path / "cairo.gpkg", [box(31.2, 30.0, 31.3, 30.1)], "EPSG:4326")
    (tmp_path / "corrupt.tif").write_bytes(b"not a valid geotiff")
    report = audit_paths([tmp_path], aoi=aoi, lint=False)
    assert report["grade"] == "advisory-only"
    discovery = [c for c in report["checks"] if c["id"] == "audit.discovery"]
    assert [c["status"] for c in discovery] == ["fail"]
    area = [c for c in report["checks"] if c["id"] == "crs.area_of_use"]
    assert [c["status"] for c in area] == ["pass"] and area[0]["evidence"]["input"].endswith("cairo.gpkg")


def test_files_past_max_files_are_reported_not_run(tmp_path):
    for name in ("a", "b", "c"):
        _write_vector(tmp_path / f"{name}.gpkg", [box(325000, 3320000, 326000, 3321000)], "EPSG:32636")
    report = audit_paths([tmp_path], max_files=2, lint=False)
    [discovery] = [c for c in report["checks"] if c["id"] == "audit.discovery"]
    assert discovery["status"] == "not-run" and discovery["evidence"]["inputs"] == [str(tmp_path / "c.gpkg")]


def test_the_demo_catches_every_seeded_mistake_offline(tmp_path, capsys):
    demo = tmp_path / "showcase"
    assert cli_main(["demo", "--out-dir", str(demo)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["grade"] == "advisory-only"
    report = json.loads((demo / "audit_report.json").read_text(encoding="utf-8"))
    failed = {c["id"] for c in report["checks"] if c["status"] == "fail"}
    assert {"crs.metric_operation", "crs.area_of_use", "geoai.spatial_leakage", "rs.baseline_consistency",
            "sar.orbit_consistency", "raster.mass_conservation", "lint.static_analysis"} <= failed
    for lang, direction in (("en", "ltr"), ("ar", "rtl")):
        page = (demo / f"audit_{lang}.html").read_text(encoding="utf-8")
        assert f'<html lang="{lang}" dir="{direction}">' in page and "<circle " in page
        assert "http://" not in page and "https://" not in page
    again = generate_demo(tmp_path / "showcase2")
    assert again["failed_checks"] == summary["failed_checks"]

"""Opt-in screens (crs.area_of_use, geoai.spatial_leakage, raster.mass_conservation, sar.orbit_consistency,
rs.baseline_consistency) through the CLI, CLI/MCP parity, a contract that requires them, and the offline HTML report."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pyogrio.raw
import pytest
import rasterio
import shapely
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.warp import reproject
from shapely.geometry import Point, box

try:  # import before any capsys test binds sys.stderr
    import mcp  # noqa: F401
except ImportError:
    pass

from terraproof.cli import main as cli_main
from terraproof.evidence import render_html


def _write_vector(path: Path, geoms: list, crs: str | None) -> Path:
    pyogrio.raw.write(path, np.array([shapely.to_wkb(g) for g in geoms], dtype=object),
                      [np.arange(len(geoms), dtype=np.int64)], ["id"], geometry_type=geoms[0].geom_type, crs=crs,
                      driver="GeoJSON" if path.suffix.lower() == ".geojson" else "GPKG")
    return path


def _write_raster(path: Path, data, *, transform=None, crs: str = "EPSG:32636") -> Path:
    arr = np.asarray(data, dtype=np.float32)[np.newaxis]
    with rasterio.open(path, "w", driver="GTiff", height=arr.shape[1], width=arr.shape[2], count=1, dtype="float32",
                       crs=crs, transform=transform or from_origin(320000.0, 3330000.0, 10.0, 10.0),
                       nodata=-9999.0, tiled=True, blockxsize=256, blockysize=256) as dst:
        dst.write(arr)
    return path


def _write_stac(path: Path, item_id: str, properties: dict, collection: str = "sentinel-2-l2a") -> Path:
    path.write_text(json.dumps({
        "type": "Feature", "stac_version": "1.0.0", "id": item_id, "collection": collection,
        "geometry": {"type": "Polygon",
                     "coordinates": [[[31.0, 30.0], [31.5, 30.0], [31.5, 30.5], [31.0, 30.5], [31.0, 30.0]]]},
        "bbox": [31.0, 30.0, 31.5, 30.5], "properties": {"proj:epsg": 32636, **properties},
        "assets": {"data": {"href": f"{item_id}.tif", "type": "image/tiff; application=geotiff"}}, "links": [],
    }), encoding="utf-8")
    return path


def _run(argv: list[str], capsys) -> tuple[int, dict]:
    code = cli_main(argv)
    return code, json.loads(capsys.readouterr().out)


def _check(report: dict, check_id: str) -> dict:
    matches = [c for c in report["checks"] if c["id"] == check_id]
    assert len(matches) == 1, [c["id"] for c in report["checks"]]
    return matches[0]


def _contract(tmp_path: Path, paths: list[str], checks: list[str], parameters: dict) -> str:
    path = tmp_path / "contract.json"
    path.write_text(json.dumps({"schema": "terraproof.verification-contract/1",
                                "requirements": [{"paths": paths, "checks": checks, "parameters": parameters}]}),
                    encoding="utf-8")
    return str(path)


# --- geoai.spatial_leakage -----------------------------------------------------------------------------------

def test_separated_blocks_pass_and_a_contract_makes_the_split_decision_grade(tmp_path, capsys):
    train = _write_vector(tmp_path / "train.geojson",
                          [Point(31.20 + i * 0.001, 30.00 + j * 0.001) for i in range(4) for j in range(4)],
                          "EPSG:4326")
    test = _write_vector(tmp_path / "test.geojson",
                         [Point(31.26 + i * 0.001, 30.00 + j * 0.001) for i in range(4) for j in range(4)],
                         "EPSG:4326")
    argv = ["check", str(test), "--train-split", str(train), "--test-split", str(test), "--leakage-buffer-m", "500"]
    code, report = _run(argv, capsys)
    assert code == 0 and report["grade"] == "checks-passed"
    leakage = _check(report, "geoai.spatial_leakage")
    assert leakage["status"] == "pass" and leakage["evidence"]["metric_crs_mode"] == "local-aeqd"
    assert leakage["evidence"]["overlapping_or_colocated_count"] == 0
    assert leakage["evidence"]["min_distance_m"] > 4000.0
    assert {r["role"] for r in report["inputs"]} >= {"train-split", "test-split"}

    contract = _contract(tmp_path, [str(test)], ["geoai.spatial_leakage"],
                         {"train_split": str(train), "test_split": str(test), "leakage_buffer_m": 500.0})
    code, report = _run(argv + ["--contract", contract], capsys)
    assert code == 0 and report["grade"] == "decision-grade"
    assert report["verification"]["status"] == "verified"


def test_a_contract_without_the_split_bindings_is_incomplete(tmp_path, capsys):
    test = _write_vector(tmp_path / "test.geojson", [Point(31.2, 30.0)], "EPSG:4326")
    contract = _contract(tmp_path, [str(test)], ["geoai.spatial_leakage"], {})
    code, report = _run(["check", str(test), "--contract", contract], capsys)
    assert code == 3 and report["verification"]["status"] == "incomplete"
    assert report["verification"]["requirements"][0]["missing_bindings"] == ["train_split", "test_split"]


def test_colocated_and_buffer_violating_test_points_fail(tmp_path, capsys):
    train = _write_vector(tmp_path / "train.geojson", [Point(31.2000, 30.0), Point(31.2100, 30.0)], "EPSG:4326")
    test = _write_vector(tmp_path / "test.geojson", [Point(31.2000, 30.0), Point(31.2105, 30.0)], "EPSG:4326")
    code, report = _run(["check", str(test), "--train-split", str(train), "--test-split", str(test),
                         "--leakage-buffer-m", "200"], capsys)
    assert code == 3
    leakage = _check(report, "geoai.spatial_leakage")
    assert leakage["status"] == "fail"
    assert leakage["evidence"]["overlapping_or_colocated_count"] == 1
    assert leakage["evidence"]["within_buffer_count"] == 2
    assert len(leakage["evidence"]["leaked_points_wgs84"]) == 2


def test_an_interleaved_random_split_without_a_buffer_warns(tmp_path, capsys):
    train = _write_vector(tmp_path / "train.gpkg", [Point(320000 + i * 100, 3320000) for i in range(0, 100, 2)],
                          "EPSG:32636")
    test = _write_vector(tmp_path / "test.gpkg", [Point(320000 + i * 100, 3320000) for i in range(1, 100, 2)],
                         "EPSG:32636")
    code, report = _run(["check", str(test), "--train-split", str(train), "--test-split", str(test)], capsys)
    assert code == 2
    leakage = _check(report, "geoai.spatial_leakage")
    assert leakage["status"] == "warn" and leakage["evidence"]["metric_crs_mode"] == "native-projected"
    assert leakage["evidence"]["interleaved_split_suspected"] is True


def test_a_web_mercator_split_is_measured_in_local_metres(tmp_path, capsys):
    import pyproj
    to_merc = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    train = _write_vector(tmp_path / "train.gpkg", [Point(*to_merc.transform(31.2, 60.0))], "EPSG:3857")
    # 0.001 degrees of longitude at 60 N is about 56 m on the ground, but about 111 Web Mercator metres.
    test = _write_vector(tmp_path / "test.gpkg", [Point(*to_merc.transform(31.201, 60.0))], "EPSG:3857")
    code, report = _run(["check", str(test), "--train-split", str(train), "--test-split", str(test),
                         "--leakage-buffer-m", "80"], capsys)
    leakage = _check(report, "geoai.spatial_leakage")
    assert leakage["status"] == "fail" and leakage["evidence"]["metric_crs_mode"] == "local-aeqd"
    assert leakage["evidence"]["min_distance_m"] == pytest.approx(55.8, abs=1.0)


# --- crs.area_of_use -------------------------------------------------------------------------------------------

def test_area_of_use_passes_inside_the_zone_and_through_mcp(tmp_path, capsys):
    from terraproof.mcp.server import run_checks as mcp_run_checks

    cairo = _write_vector(tmp_path / "cairo.gpkg", [box(325000, 3320000, 335000, 3330000)], "EPSG:32636")
    code, report = _run(["check", str(cairo), "--check-area-of-use"], capsys)
    assert code == 0
    area = _check(report, "crs.area_of_use")
    assert area["status"] == "pass" and "wgs84_bounds" in area["evidence"] and "crs_area_of_use" in area["evidence"]
    assert mcp_run_checks(paths=[str(cairo)], check_area_of_use=True)["report"] == report


@pytest.mark.parametrize("name, geom, crs, flag", [
    ("null.geojson", Point(0.0, 0.0), "EPSG:4326", "null_island_suspected"),
    ("metres_as_degrees.gpkg", box(325000, 3320000, 335000, 3330000), "EPSG:4326", "invalid_geographic_bounds"),
    ("swapped.gpkg", Point(40.7, -74.0), "EPSG:4269", "swapped_axes_suspected"),  # New York as (lat, lon)
])
def test_area_of_use_fails_null_island_degree_ranges_and_swapped_axes(tmp_path, capsys, name, geom, crs, flag):
    path = _write_vector(tmp_path / name, [geom], crs)
    code, report = _run(["check", str(path), "--check-area-of-use"], capsys)
    area = _check(report, "crs.area_of_use")
    assert code == 3 and area["status"] == "fail" and area["evidence"][flag] is True


def test_data_extending_past_a_utm_zone_warns_rather_than_fails(tmp_path, capsys):
    # UTM 36N covers 30-36 E; a box from about 29.4 E to 31 E extends past its west edge.
    path = _write_vector(tmp_path / "past_zone.gpkg", [box(150000, 3320000, 300000, 3330000)], "EPSG:32636")
    code, report = _run(["check", str(path), "--check-area-of-use"], capsys)
    area = _check(report, "crs.area_of_use")
    assert code == 2 and area["status"] == "warn" and area["evidence"]["extends_past_area_of_use"] is True


def test_a_dataset_that_does_not_touch_the_aoi_fails(tmp_path, capsys):
    cairo = _write_vector(tmp_path / "cairo.gpkg", [box(31.2, 30.0, 31.3, 30.1)], "EPSG:4326")
    alexandria = _write_vector(tmp_path / "alex.gpkg", [box(29.8, 31.1, 30.0, 31.3)], "EPSG:4326")
    code, report = _run(["check", str(cairo), "--aoi", str(alexandria)], capsys)
    area = _check(report, "crs.area_of_use")
    assert code == 3 and area["status"] == "fail" and area["evidence"]["outside_aoi"] is True
    assert any(r["role"] == "aoi" for r in report["inputs"])


# --- raster.mass_conservation ---------------------------------------------------------------------------------

def test_mass_conservation_passes_an_area_weighted_transfer_and_fails_bilinear(tmp_path, capsys):
    source = np.full((12, 12), 9.0, dtype=np.float32)  # 120 m x 120 m at 10 m, 1296 in total
    src = _write_raster(tmp_path / "pop_10m.tif", source)
    grid_15m = from_origin(320000.0, 3330000.0, 15.0, 15.0)
    kept = _write_raster(tmp_path / "pop_15m_conserved.tif", np.full((8, 8), 20.25), transform=grid_15m)
    code, report = _run(["check", str(kept), "--mass-source", str(src)], capsys)
    mass = _check(report, "raster.mass_conservation")
    assert code == 0 and mass["status"] == "pass"
    assert mass["evidence"]["comparison_mode"] == "same-crs-footprint" and mass["evidence"]["relative_error"] < 1e-5

    bilinear = np.empty((8, 8), dtype=np.float32)
    reproject(source=source, destination=bilinear, src_transform=from_origin(320000.0, 3330000.0, 10.0, 10.0),
              src_crs="EPSG:32636", dst_transform=grid_15m, dst_crs="EPSG:32636", resampling=Resampling.bilinear)
    lost = _write_raster(tmp_path / "pop_15m_bilinear.tif", bilinear, transform=grid_15m)
    code, report = _run(["check", str(lost), "--mass-source", str(src)], capsys)
    mass = _check(report, "raster.mass_conservation")
    assert code == 3 and mass["status"] == "fail" and mass["evidence"]["relative_error"] > 0.5


# --- sar.orbit_consistency and rs.baseline_consistency --------------------------------------------------------

def test_orbit_consistency_passes_one_geometry_and_fails_mixed_passes(tmp_path, capsys):
    pre = _write_stac(tmp_path / "s1_pre.json", "S1A_PRE", {"datetime": "2024-01-10T04:00:00Z",
                      "sat:orbit_state": "ascending", "sat:relative_orbit": 87}, "sentinel-1-grd")
    same = _write_stac(tmp_path / "s1_same.json", "S1A_SAME", {"datetime": "2024-01-22T04:00:00Z",
                       "sat:orbit_state": "ascending", "sat:relative_orbit": 87}, "sentinel-1-grd")
    other = _write_stac(tmp_path / "s1_desc.json", "S1A_DESC", {"datetime": "2024-01-22T16:00:00Z",
                        "sat:orbit_state": "descending", "sat:relative_orbit": 160}, "sentinel-1-grd")
    unstated = _write_stac(tmp_path / "s1_unstated.json", "S1A_NONE", {"datetime": "2024-01-22T04:00:00Z",
                           "sat:orbit_state": "ascending"}, "sentinel-1-grd")
    code, report = _run(["check", str(pre), str(same), "--check-orbit"], capsys)
    assert code == 0 and _check(report, "sar.orbit_consistency")["status"] == "pass"
    code, report = _run(["check", str(pre), str(other), "--check-orbit"], capsys)
    orbit = _check(report, "sar.orbit_consistency")
    assert code == 3 and orbit["status"] == "fail" and orbit["evidence"]["orbit_states"] == ["ascending", "descending"]
    code, report = _run(["check", str(pre), str(unstated), "--check-orbit"], capsys)
    assert _check(report, "sar.orbit_consistency")["status"] == "not-run"  # one item states no relative orbit


def test_baseline_consistency_reads_stated_baselines_and_offsets_never_dates(tmp_path, capsys):
    early = _write_stac(tmp_path / "s2_2021.json", "S2A_MSIL2A_20210701",
                        {"datetime": "2021-07-01T08:30:00Z", "s2:processing_baseline": "03.01"})
    first = _write_stac(tmp_path / "s2_2022.json", "S2A_MSIL2A_20220701",
                        {"datetime": "2022-07-01T08:30:00Z", "s2:processing_baseline": "04.00"})
    later = _write_stac(tmp_path / "s2_2023.json", "S2B_MSIL2A_20230701",
                        {"datetime": "2023-07-01T08:30:00Z", "s2:processing_baseline": "05.09"})
    code, report = _run(["check", str(first), str(later), "--check-baseline"], capsys)
    assert code == 0 and _check(report, "rs.baseline_consistency")["status"] == "pass"
    code, report = _run(["check", str(early), str(first), "--check-baseline"], capsys)
    baseline = _check(report, "rs.baseline_consistency")
    assert code == 3 and baseline["status"] == "fail" and baseline["evidence"]["regimes"] == ["post-04.00", "pre-04.00"]

    # Dates alone do not decide: ESA reprocessing gives old acquisitions new baselines.
    undated = [_write_stac(tmp_path / f"s2_{year}_bare.json", f"S2A_{year}0501", {"datetime": f"{year}-05-01T08:30:00Z"})
               for year in (2021, 2022)]
    code, report = _run(["check", *map(str, undated), "--check-baseline"], capsys)
    assert code == 3 and _check(report, "rs.baseline_consistency")["status"] == "not-run"


# --- HTML report -----------------------------------------------------------------------------------------------

def test_html_report_is_offline_deterministic_rtl_and_states_its_depth(tmp_path, capsys):
    cairo = _write_vector(tmp_path / "cairo.gpkg", [box(325000, 3320000, 335000, 3330000)], "EPSG:32636")
    pages = {}
    for lang in ("en", "ar", "en"):
        out = tmp_path / f"report_{lang}_{len(pages)}.html"
        assert cli_main(["check", str(cairo), "--check-area-of-use", "--format", "html", "--lang", lang,
                         "--out", str(out)]) == 0
        pages.setdefault(lang, []).append(out.read_text(encoding="utf-8"))
    english, arabic = pages["en"][0], pages["ar"][0]
    assert pages["en"][0] == pages["en"][1]  # identical inputs, identical bytes
    for page in (english, arabic):
        assert "http://" not in page and "https://" not in page
        assert "<svg " in page and "<rect " in page
    assert '<html lang="en" dir="ltr">' in english and '<html lang="ar" dir="rtl">' in arabic
    assert "Output-only checks" in english and "فحوصات على المخرج وحده" in arabic
    assert "Checks passed (coverage not assessed)" in english

    src = _write_raster(tmp_path / "p10.tif", np.full((6, 6), 4.0))
    dst = _write_raster(tmp_path / "p20.tif", np.full((3, 3), 16.0), transform=from_origin(320000, 3330000, 20, 20))
    code, report = _run(["check", str(dst), "--mass-source", str(src)], capsys)
    assert code == 0 and "Derivation checked against declared sources" in render_html(report, lang="en")

    point = _write_vector(tmp_path / "tr.geojson", [Point(31.2, 30.0)], "EPSG:4326")
    code, report = _run(["check", str(point), "--train-split", str(point), "--test-split", str(point)], capsys)
    page = render_html(report, lang="en")
    assert code == 3 and "Action required" in page and "<circle " in page

    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"operation": "area"}), encoding="utf-8")
    out = tmp_path / "preflight.html"
    assert cli_main(["preflight", str(cairo), "--plan", str(plan), "--format", "html", "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")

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
from shapely.geometry import LineString, Point, box

try:  # import before any capsys test binds sys.stderr
    import mcp  # noqa: F401
    from terraproof.mcp.server import run_checks as mcp_run_checks
except ImportError:  # without the mcp extra, the CLI assertions still run; only MCP parity is skipped
    mcp_run_checks = None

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


def _write_stac(path: Path, item_id: str, properties: dict, collection: str = "sentinel-2-l2a",
                assets: dict | None = None) -> Path:
    path.write_text(json.dumps({
        "type": "Feature", "stac_version": "1.0.0", "id": item_id, "collection": collection,
        "geometry": {"type": "Polygon",
                     "coordinates": [[[31.0, 30.0], [31.5, 30.0], [31.5, 30.5], [31.0, 30.5], [31.0, 30.0]]]},
        "bbox": [31.0, 30.0, 31.5, 30.5], "properties": {"proj:epsg": 32636, **properties},
        "assets": assets or {"data": {"href": f"{item_id}.tif", "type": "image/tiff; application=geotiff"}},
        "links": [],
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

    cairo = _write_vector(tmp_path / "cairo.gpkg", [box(325000, 3320000, 335000, 3330000)], "EPSG:32636")
    code, report = _run(["check", str(cairo), "--check-area-of-use"], capsys)
    assert code == 0
    area = _check(report, "crs.area_of_use")
    assert area["status"] == "pass" and "wgs84_bounds" in area["evidence"] and "crs_area_of_use" in area["evidence"]
    if mcp_run_checks:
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


def _projected_box(crs: str, west: float, south: float, east: float, north: float):
    """A box in `crs` whose corners are these WGS 84 longitudes and latitudes."""
    from pyproj import Transformer

    xs, ys = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform([west, east, west, east],
                                                                              [south, south, north, north])
    return box(min(xs), min(ys), max(xs), max(ys))


def test_a_utm_zone_extended_within_three_degrees_passes_with_its_overflow(tmp_path, capsys):
    # UTM 36N covers 30-36 E; a box from about 29.4 E to 31 E extends about 0.6 degrees past its west edge.
    path = _write_vector(tmp_path / "past_zone.gpkg", [box(150000, 3320000, 300000, 3330000)], "EPSG:32636")
    code, report = _run(["check", str(path), "--check-area-of-use"], capsys)
    area = _check(report, "crs.area_of_use")
    assert code == 0 and area["status"] == "pass", area["message"]
    assert 0.5 < area["evidence"]["longitude_overflow_deg"] < 0.7
    assert area["evidence"]["transverse_mercator_margin_deg"] == 3.0 and "degrees of longitude past" in area["message"]
    # A national grid wholly east of its zone, within the margin (ETRS89 / UTM 32N covers 6-12 E).
    east = _write_vector(tmp_path / "east.gpkg", [_projected_box("EPSG:25832", 13.5, 55.0, 14.5, 55.3)], "EPSG:25832")
    area = _check(_run(["check", str(east), "--check-area-of-use"], capsys)[1], "crs.area_of_use")
    assert area["status"] == "pass" and 2.4 < area["evidence"]["longitude_overflow_deg"] < 2.6


def test_beyond_the_transverse_mercator_margin_and_other_projections_keep_the_old_rule(tmp_path, capsys):
    far = _write_vector(tmp_path / "far.gpkg", [_projected_box("EPSG:25832", 17.0, 55.0, 17.5, 55.3)], "EPSG:25832")
    code, report = _run(["check", str(far), "--check-area-of-use"], capsys)
    area = _check(report, "crs.area_of_use")  # about 5 degrees east of the zone, wholly outside
    assert code == 3 and area["status"] == "fail" and "longitude_overflow_deg" not in area["evidence"]
    code, report = _run(["check", str(far)], capsys)
    assert code == 2 and _check(report, "crs.area_of_use")["status"] == "warn"
    wide = _write_vector(tmp_path / "wide.gpkg", [_projected_box("EPSG:32636", 25.0, 30.0, 31.0, 30.5)], "EPSG:32636")
    area = _check(_run(["check", str(wide), "--check-area-of-use"], capsys)[1], "crs.area_of_use")
    assert area["status"] == "warn" and area["evidence"]["extends_past_area_of_use"] is True  # 5 degrees past
    # Lambert-93 is a conic projection: one degree past its area of use still warns.
    lambert = _write_vector(tmp_path / "lambert.gpkg", [_projected_box("EPSG:2154", 10.0, 46.0, 11.5, 46.5)],
                            "EPSG:2154")
    area = _check(_run(["check", str(lambert), "--check-area-of-use"], capsys)[1], "crs.area_of_use")
    assert area["status"] == "warn" and "longitude_overflow_deg" not in area["evidence"]
    code, report = _run(["check", str(lambert)], capsys)
    assert code == 0 and not any(check["id"] == "crs.area_of_use" for check in report["checks"])


def _cairo_points(count: int) -> list:
    return [Point(31.2 + 0.01 * i, 30.0 + 0.01 * i) for i in range(count)]


def test_vector_coordinates_at_null_island_fail_though_the_bounds_do_not_collapse(tmp_path, capsys):
    from pyproj import Transformer

    points = _write_vector(tmp_path / "zeroed.gpkg", [Point(0.0, 0.0)] * 3 + _cairo_points(5), "EPSG:4326")
    code, report = _run(["check", str(points), "--check-area-of-use"], capsys)
    area = _check(report, "crs.area_of_use")
    assert code == 3 and area["status"] == "fail" and area["evidence"]["null_island_suspected"] is True
    assert (area["evidence"]["null_island_coordinates"], area["evidence"]["coordinate_count"]) == (3, 8)
    assert area["evidence"]["null_island_share"] == 0.375 and "3 of 8 coordinates" in area["message"]
    # Coordinates are compared in WGS 84 after transforming from the layer CRS (here UTM 31N).
    to_utm = Transformer.from_crs("EPSG:4326", "EPSG:32631", always_xy=True)
    utm = [Point(*to_utm.transform(0.0, 0.0)), Point(*to_utm.transform(3.0, 10.0)), Point(*to_utm.transform(3.5, 12.0))]
    area = _check(_run(["check", str(_write_vector(tmp_path / "utm.gpkg", utm, "EPSG:32631")), "--check-area-of-use"],
                       capsys)[1], "crs.area_of_use")
    assert area["status"] == "fail" and area["evidence"]["null_island_coordinates"] == 1
    # A polygon vertex counts too.
    ring = shapely.Polygon([(0.0, 0.0), (31.0, 30.0), (31.5, 30.0)])
    area = _check(_run(["check", str(_write_vector(tmp_path / "vertex.gpkg", [ring], "EPSG:4326")),
                        "--check-area-of-use"], capsys)[1], "crs.area_of_use")
    assert area["status"] == "fail" and area["evidence"]["null_island_coordinates"] == 2  # first and closing vertex


def test_null_island_inside_the_declared_aoi_does_not_fail_and_rasters_keep_the_bounds_rule(tmp_path, capsys):
    points = _write_vector(tmp_path / "gulf.gpkg", [Point(0.0, 0.0)] + _cairo_points(3), "EPSG:4326")
    aoi = _write_vector(tmp_path / "aoi.gpkg", [box(-5.0, -5.0, 40.0, 35.0)], "EPSG:4326")
    code, report = _run(["check", str(points), "--aoi", str(aoi)], capsys)
    area = _check(report, "crs.area_of_use")
    assert code == 0 and area["status"] == "pass"
    assert area["evidence"]["aoi_contains_null_island"] is True and area["evidence"]["null_island_coordinates"] == 1
    # A raster spanning (0, 0) is judged by its bounds alone, which do not collapse there.
    raster = _write_raster(tmp_path / "gulf.tif", np.ones((4, 4)), transform=from_origin(-1.0, 1.0, 0.5, 0.5),
                           crs="EPSG:4326")
    area = _check(_run(["check", str(raster), "--check-area-of-use"], capsys)[1], "crs.area_of_use")
    assert area["status"] == "pass" and "null_island_coordinates" not in area["evidence"]


# --- crs.metric_operation measurement basis --------------------------------------------------------------------

def test_a_geodesic_measurement_passes_any_crs_with_an_ellipsoid(tmp_path, capsys):
    from terraproof.evidence.report import arabic_message

    degrees = _write_vector(tmp_path / "parcels_4326.gpkg", [box(31.2, 30.0, 31.3, 30.1)], "EPSG:4326")
    mercator = _write_vector(tmp_path / "parcels_3857.gpkg", [_projected_box("EPSG:3857", 31.2, 30.0, 31.3, 30.1)],
                             "EPSG:3857")
    for path in (degrees, mercator):
        code, report = _run(["check", str(path), "--operation", "area"], capsys)
        assert code == 3 and _check(report, "crs.metric_operation")["status"] == "fail"  # planar, the default
        code, report = _run(["check", str(path), "--operation", "area", "--metric-basis", "geodesic"], capsys)
        metric = _check(report, "crs.metric_operation")
        assert code == 0 and metric["status"] == "pass"
        assert metric["evidence"]["metric_basis"] == "geodesic" and metric["evidence"]["ellipsoid"] == "WGS 84"
        assert "does not check the measured values" in metric["message"]
        assert "الجيوديسي" in arabic_message(metric)
    if mcp_run_checks:
        assert mcp_run_checks(paths=[str(mercator)], operation="area", metric_basis="geodesic")["report"] == report
    code, report = _run(["check", str(degrees), "--operation", "area", "--metric-basis", "planar"], capsys)
    assert code == 3 and _check(report, "crs.metric_operation")["evidence"]["metric_basis"] == "planar"


def test_a_geodesic_measurement_without_an_ellipsoid_warns():
    from terraproof._common import crs_summary
    from terraproof.checks.crs import check_metric_operation

    local = crs_summary('ENGCRS["site grid",EDATUM["site"],CS[Cartesian,2],AXIS["x",east,LENGTHUNIT["metre",1]],'
                        'AXIS["y",north,LENGTHUNIT["metre",1]]]')
    [metric] = check_metric_operation([{"path": "site.gpkg", "crs": local, "bounds": None}], "length", "geodesic")
    assert metric.status == "warn" and "no ellipsoid" in metric.message
    [metric] = check_metric_operation([{"path": "site.gpkg", "crs": local, "bounds": None}], "length", "spherical")
    assert metric.status == "not-run"


def test_a_dataset_that_does_not_touch_the_aoi_fails(tmp_path, capsys):
    cairo = _write_vector(tmp_path / "cairo.gpkg", [box(31.2, 30.0, 31.3, 30.1)], "EPSG:4326")
    alexandria = _write_vector(tmp_path / "alex.gpkg", [box(29.8, 31.1, 30.0, 31.3)], "EPSG:4326")
    code, report = _run(["check", str(cairo), "--aoi", str(alexandria)], capsys)
    area = _check(report, "crs.area_of_use")
    assert code == 3 and area["status"] == "fail" and area["evidence"]["outside_aoi"] is True
    assert any(r["role"] == "aoi" for r in report["inputs"])


def _grid(lon0: float, lat0: float, n: int = 4, step: float = 0.5) -> list:
    return [(lon0 + i * step, lat0 + j * step) for i in range(n) for j in range(n)]


def test_points_with_latitude_written_as_x_fail_as_swapped_against_the_aoi(tmp_path, capsys):

    aoi = _write_vector(tmp_path / "germany.gpkg", [box(5.9, 47.3, 15.0, 55.1)], "EPSG:4326")
    places = _grid(8.0, 49.0)  # inside Germany as (lon, lat)
    correct = _write_vector(tmp_path / "correct.gpkg", [Point(x, y) for x, y in places], "EPSG:4326")
    swapped = _write_vector(tmp_path / "swapped.gpkg", [Point(y, x) for x, y in places], "EPSG:4326")

    code, report = _run(["check", str(correct), "--aoi", str(aoi)], capsys)
    area = _check(report, "crs.area_of_use")
    assert code == 0 and area["status"] == "pass" and "swapped_axes_suspected" not in area["evidence"]
    assert (area["evidence"]["aoi_coordinate_share"], area["evidence"]["coordinate_count"]) == (1.0, 16)

    code, report = _run(["check", str(swapped), "--aoi", str(aoi)], capsys)
    area = _check(report, "crs.area_of_use")
    assert code == 3 and area["status"] == "fail" and area["evidence"]["swapped_axes_suspected"] is True
    assert area["evidence"]["aoi_coordinate_share"] == 0.0 and area["evidence"]["swapped_aoi_coordinate_share"] == 1.0
    assert "0.0% of its 16 coordinates" in area["message"] and "latitude was written as x" in area["message"]
    if mcp_run_checks:
        assert mcp_run_checks(paths=[str(swapped)], aoi=str(aoi))["report"] == report

    # Without an AOI a swap inside valid degrees cannot be told from real data: unchanged (the documented limit).
    area = _check(_run(["check", str(swapped), "--check-area-of-use"], capsys)[1], "crs.area_of_use")
    assert area["status"] == "pass" and "swapped_axes_suspected" not in area["evidence"]


def test_a_swap_past_ninety_degrees_is_named_as_a_swap_with_an_aoi(tmp_path, capsys):
    aoi = _write_vector(tmp_path / "kansas.gpkg", [box(-102.1, 36.9, -94.6, 40.1)], "EPSG:4326")
    swapped = _write_vector(tmp_path / "swapped.gpkg", [Point(y, x) for x, y in _grid(-100.0, 37.5)], "EPSG:4326")
    area = _check(_run(["check", str(swapped), "--aoi", str(aoi)], capsys)[1], "crs.area_of_use")
    assert area["status"] == "fail" and area["evidence"]["swapped_axes_suspected"] is True
    assert "invalid_geographic_bounds" not in area["evidence"]
    # Without the AOI the same layer keeps the degree-range failure.
    area = _check(_run(["check", str(swapped), "--check-area-of-use"], capsys)[1], "crs.area_of_use")
    assert area["status"] == "fail" and area["evidence"]["invalid_geographic_bounds"] is True


def test_swap_shares_compare_the_layer_in_wgs84_with_the_aoi(tmp_path, capsys):
    # Third review: the shares compared a layer's own geographic coordinates with a WGS 84 AOI box. In NTF (Paris)
    # grads, French places read as latitude 52-55 against a box that ends at 51.1, so the swap went unseen.
    from pyproj import Transformer

    to_ntf = Transformer.from_crs("EPSG:4326", "EPSG:4807", always_xy=True)
    places = [to_ntf.transform(lon, lat) for lon, lat in _grid(0.5, 47.0, step=0.75)]
    aoi = _write_vector(tmp_path / "france.gpkg", [box(-5.2, 41.3, 9.6, 51.1)], "EPSG:4326")
    correct = _write_vector(tmp_path / "correct.gpkg", [Point(x, y) for x, y in places], "EPSG:4807")
    swapped = _write_vector(tmp_path / "swapped.gpkg", [Point(y, x) for x, y in places], "EPSG:4807")
    area = _check(_run(["check", str(correct), "--aoi", str(aoi)], capsys)[1], "crs.area_of_use")
    assert area["evidence"]["aoi_coordinate_share"] == 1.0 and "swapped_axes_suspected" not in area["evidence"]
    area = _check(_run(["check", str(swapped), "--aoi", str(aoi)], capsys)[1], "crs.area_of_use")
    assert area["status"] == "fail" and area["evidence"]["swapped_axes_suspected"] is True
    assert area["evidence"]["swapped_aoi_coordinate_share"] == 1.0


@pytest.mark.parametrize("geometry", [LineString, lambda xy: box(*xy[0], *xy[-1])])
def test_lines_and_polygons_are_not_judged_as_swapped(tmp_path, capsys, geometry):
    # Third review: Phase 18 measured point layers only, so lines and polygons keep the plain AOI check.
    aoi = _write_vector(tmp_path / "germany.gpkg", [box(5.9, 47.3, 15.0, 55.1)], "EPSG:4326")
    layer = _write_vector(tmp_path / "swapped.gpkg", [geometry([(y, x) for x, y in _grid(8.0, 49.0)])], "EPSG:4326")
    area = _check(_run(["check", str(layer), "--aoi", str(aoi)], capsys)[1], "crs.area_of_use")
    assert "swapped_axes_suspected" not in area["evidence"] and "swapped_aoi_coordinate_share" not in area["evidence"]
    assert area["status"] == "fail" and area["evidence"]["outside_aoi"] is True


@pytest.mark.parametrize("name, places", [
    # Near latitude = longitude a correct layer also lands inside when swapped: as read wins, no swap.
    ("diagonal.gpkg", _grid(29.0, 28.0, step=0.25)),
    # Half the points inside as read is not a swap, whatever the swapped share.
    ("half.gpkg", _grid(8.0, 49.0, n=2) + [(y, x) for x, y in _grid(8.0, 49.0, n=2)]),
])
def test_layers_mostly_inside_as_read_are_not_called_swapped(tmp_path, capsys, name, places):
    aoi = _write_vector(tmp_path / "aoi.gpkg", [box(5.9, 24.0, 35.0, 55.1)], "EPSG:4326")
    layer = _write_vector(tmp_path / name, [Point(x, y) for x, y in places], "EPSG:4326")
    area = _check(_run(["check", str(layer), "--aoi", str(aoi)], capsys)[1], "crs.area_of_use")
    assert "swapped_axes_suspected" not in area["evidence"]
    assert area["evidence"]["aoi_coordinate_share"] >= 0.5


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


def _daily_rasters(folder: Path, days: int = 31) -> list[Path]:
    """Daily precipitation on a 4 x 4 grid; day d rains d mm in every cell, 16 * 496 mm over 31 days."""
    folder.mkdir(exist_ok=True)
    return [_write_raster(folder / f"precip_{day:02d}.tif", np.full((4, 4), float(day))) for day in range(1, days + 1)]


def test_a_monthly_total_is_compared_with_the_sum_of_its_daily_sources(tmp_path, capsys):
    daily = _daily_rasters(tmp_path / "daily")
    total = _write_raster(tmp_path / "precip_month.tif", np.full((4, 4), 496.0))
    flags = [part for path in daily for part in ("--mass-source", str(path))]
    code, report = _run(["check", str(total), *flags], capsys)
    mass = _check(report, "raster.mass_conservation")
    assert code == 0 and mass["status"] == "pass", mass["message"]
    evidence = mass["evidence"]
    assert evidence["comparison_mode"] == "summed-sources-total" and evidence["mass_source"] == list(map(str, daily))
    assert evidence["source_totals"] == [{"path": str(path), "total": 16.0 * day} for day, path in enumerate(daily, 1)]
    assert evidence["source_total"] == evidence["expected_total"] == evidence["output_total"] == 16 * 496.0
    assert report["parameters"]["mass_source"] == list(map(str, daily))
    assert [r["path"] for r in report["inputs"] if r["role"] == "mass-source"] == list(map(str, daily))

    # A delivered daily mean instead of the monthly total keeps 1/31 of the mass.
    mean = _write_raster(tmp_path / "precip_month_mean.tif", np.full((4, 4), 496.0 / 31))
    code, report = _run(["check", str(mean), *flags], capsys)
    mass = _check(report, "raster.mass_conservation")
    assert code == 3 and mass["status"] == "fail" and mass["evidence"]["mass_ratio"] == round(1 / 31, 6)
    assert "not their mean" in mass["message"]
    from terraproof.evidence.report import arabic_message
    assert "متوسطها لا مجموعها" in arabic_message(mass) and "عدد المصادر المجموعة: 31" in arabic_message(mass)


def test_a_source_that_cannot_be_summed_makes_the_check_not_run_naming_it(tmp_path, capsys):
    daily = _daily_rasters(tmp_path / "daily", days=3)
    two_band = tmp_path / "daily" / "precip_04.tif"
    with rasterio.open(two_band, "w", driver="GTiff", height=4, width=4, count=2, dtype="float32", crs="EPSG:32636",
                       transform=from_origin(320000.0, 3330000.0, 10.0, 10.0)) as dst:
        dst.write(np.full((2, 4, 4), 4.0, dtype=np.float32))
    no_crs = _write_raster(tmp_path / "daily" / "precip_05.tif", np.full((4, 4), 5.0), crs=None)
    total = _write_raster(tmp_path / "precip_month.tif", np.full((4, 4), 15.0))
    for bad, reason in ((two_band, "is not single-band"), (no_crs, "declares no CRS")):
        flags = [part for path in (*daily, bad) for part in ("--mass-source", str(path))]
        code, report = _run(["check", str(total), *flags], capsys)
        mass = _check(report, "raster.mass_conservation")
        assert code == 3 and mass["status"] == "not-run"
        assert mass["message"] == f"Mass source {bad} {reason}.", mass["message"]


def test_one_mass_source_is_checked_bound_and_reported_as_before(tmp_path, capsys):
    from terraproof.inspect import inspect_dataset
    from terraproof.checks.raster_conservation import check_mass_conservation

    src = _write_raster(tmp_path / "pop_10m.tif", np.full((6, 6), 4.0))
    dst = _write_raster(tmp_path / "pop_20m.tif", np.full((3, 3), 16.0), transform=from_origin(320000, 3330000, 20, 20))
    code, report = _run(["check", str(dst), "--mass-source", str(src)], capsys)
    mass = _check(report, "raster.mass_conservation")
    assert code == 0 and report["parameters"]["mass_source"] == str(src)
    assert mass["evidence"]["comparison_mode"] == "same-crs-footprint" and mass["evidence"]["mass_source"] == str(src)
    assert "source_totals" not in mass["evidence"]
    output, source = inspect_dataset(str(dst)), inspect_dataset(str(src))
    assert check_mass_conservation(output, [source]) == check_mass_conservation(output, source)
    # A contract may declare the one source as a path or as a list of one.
    for declared in (src.name, [src.name]):
        contract = _contract(tmp_path, [dst.name], ["raster.mass_conservation"], {"mass_source": declared})
        code, report = _run(["check", str(dst), "--mass-source", str(src), "--contract", contract], capsys)
        assert code == 0 and report["verification"]["status"] == "verified", report["verification"]


def test_several_mass_sources_through_mcp_a_contract_and_a_project_file(tmp_path, capsys):

    daily = _daily_rasters(tmp_path / "daily", days=5)
    total = _write_raster(tmp_path / "precip_month.tif", np.full((4, 4), 15.0))
    flags = [part for path in daily for part in ("--mass-source", str(path))]
    code, report = _run(["check", str(total), *flags], capsys)
    assert code == 0
    if mcp_run_checks:
        assert mcp_run_checks(paths=[str(total)], mass_source=list(map(str, daily)))["report"] == report

    relative = [f"daily/{path.name}" for path in daily]
    contract = _contract(tmp_path, [total.name], ["raster.mass_conservation"], {"mass_source": relative})
    code, report = _run(["check", str(total), *flags, "--contract", contract], capsys)
    assert code == 0 and report["grade"] == "decision-grade" and report["verification"]["status"] == "verified"
    code, report = _run(["check", str(total), *flags[:-2], "--contract", contract], capsys)  # one day missing
    assert report["verification"]["requirements"][0]["parameter_mismatches"] == ["mass_source"]

    project = tmp_path / "terraproof.json"
    project.write_text(json.dumps({"schema": "terraproof.project/1", "deliverables": [
        {"name": "monthly", "outputs": [total.name], "checks": ["raster.mass_conservation"], "mass_source": relative},
        {"name": "one-day", "outputs": [relative[0]],
         "checks": ["raster.mass_conservation"], "mass_source": relative[0]}]}), encoding="utf-8")
    assert cli_main(["verify", str(project), "--plan", "--format", "json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert all(not row["missing_bindings"] for row in plan["deliverables"]), plan
    assert cli_main(["verify", str(project), "--format", "json"]) == 0
    rows = json.loads(capsys.readouterr().out)["deliverables"]
    assert [(row["name"], row["status"]) for row in rows] == [("monthly", "verified"), ("one-day", "verified")]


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


def _s1(tmp_path: Path, name: str, state: str | None, orbit: int | None) -> str:
    properties = {"datetime": "2024-01-10T04:00:00Z"}
    properties.update({key: value for key, value in (("sat:orbit_state", state), ("sat:relative_orbit", orbit))
                       if value is not None})
    return str(_write_stac(tmp_path / f"{name}.json", name, properties, "sentinel-1-grd"))


def test_a_declared_orbit_direction_and_relative_orbit_replace_the_shared_orbit_rule(tmp_path, capsys):

    asc_87, asc_160 = _s1(tmp_path, "asc_87", "ascending", 87), _s1(tmp_path, "asc_160", "ascending", 160)
    desc_87 = _s1(tmp_path, "desc_87", "descending", 87)

    def orbit(*argv):
        code, report = _run(["check", *argv], capsys)
        return code, _check(report, "sar.orbit_consistency"), report

    assert orbit(asc_87, asc_160, "--check-orbit")[1]["status"] == "fail"  # default: one relative orbit
    code, result, report = orbit(asc_87, asc_160, "--relative-orbit", "any")  # the binding enables the check
    assert code == 0 and result["status"] == "pass" and result["evidence"]["relative_orbit"] == "any"
    if mcp_run_checks:
        assert mcp_run_checks(paths=[asc_87, asc_160], relative_orbit="any")["report"] == report
    assert orbit(asc_87, asc_160, "--orbit-direction", "ascending")[1]["status"] == "fail"  # still one relative orbit
    assert orbit(asc_87, asc_160, "--orbit-direction", "ascending", "--relative-orbit", "any")[1]["status"] == "pass"
    code, result, _ = orbit(asc_87, asc_160, "--orbit-direction", "descending", "--relative-orbit", "any")
    assert code == 3 and result["status"] == "fail" and "descending is required" in result["message"]
    code, result, _ = orbit(asc_87, desc_87, "--relative-orbit", "87")
    assert result["status"] == "fail" and "mixed orbit directions" in result["message"]  # direction stays shared
    assert orbit(asc_87, asc_160, "--relative-orbit", "87")[1]["status"] == "fail"
    # A declared value can judge one item; with "any", an item need not state its relative orbit.
    assert orbit(asc_87, "--orbit-direction", "ascending", "--relative-orbit", "87")[1]["status"] == "pass"
    assert orbit(asc_87, "--check-orbit")[1]["status"] == "not-run"
    no_orbit = _s1(tmp_path, "asc_none", "ascending", None)
    assert orbit(asc_87, no_orbit, "--relative-orbit", "any")[1]["status"] == "pass"
    assert orbit(asc_87, _s1(tmp_path, "none", None, 87), "--relative-orbit", "any")[1]["status"] == "not-run"
    with pytest.raises(SystemExit):
        cli_main(["check", asc_87, "--relative-orbit", "0"])
    capsys.readouterr()
    if mcp_run_checks:
        bad = _check(mcp_run_checks(paths=[asc_87], orbit_direction="sideways")["report"], "sar.orbit_consistency")
        assert bad["status"] == "not-run" and "ascending or descending" in bad["message"]


def test_a_declared_baseline_rule_requires_every_item_on_its_side(tmp_path, capsys):

    def s2(year: int, baseline: str | None) -> str:
        properties = {"datetime": f"{year}-07-01T08:30:00Z"}
        if baseline is not None:
            properties["s2:processing_baseline"] = baseline
        return str(_write_stac(tmp_path / f"s2_{year}_{baseline}.json", f"S2A_{year}_{baseline}", properties))

    old, new, newer, unknown = s2(2021, "03.01"), s2(2022, "04.00"), s2(2023, "05.09"), s2(2023, None)

    def baseline(*argv):
        code, report = _run(["check", *argv], capsys)
        return code, _check(report, "rs.baseline_consistency"), report

    code, result, report = baseline(new, newer, "--baseline-rule", "04.00-or-later")
    assert code == 0 and result["status"] == "pass" and result["evidence"]["baseline_rule"] == "04.00-or-later"
    if mcp_run_checks:
        assert mcp_run_checks(paths=[new, newer], baseline_rule="04.00-or-later")["report"] == report
    code, result, _ = baseline(new, newer, "--baseline-rule", "before-04.00")
    assert code == 3 and result["status"] == "fail" and "2 STAC item(s) are not before baseline 04.00" in result["message"]
    assert baseline(old, "--baseline-rule", "before-04.00")[1]["status"] == "pass"  # one item, a declared side
    assert baseline(old, "--check-baseline")[1]["status"] == "not-run"
    assert baseline(new, unknown, "--baseline-rule", "04.00-or-later")[1]["status"] == "not-run"
    assert baseline(old, new, "--baseline-rule", "same-side")[1]["status"] == "fail"  # the default rule, declared
    assert baseline(new, newer, "--baseline-rule", "same-side")[1]["status"] == "pass"


def test_a_project_file_declares_the_orbit_baseline_and_metric_basis_bindings(tmp_path, capsys):
    asc_87, asc_160 = _s1(tmp_path, "asc_87", "ascending", 87), _s1(tmp_path, "asc_160", "ascending", 160)
    s2 = [str(_write_stac(tmp_path / f"s2_{n}.json", f"S2_{n}", {"datetime": "2023-07-01T08:30:00Z",
                                                                   "s2:processing_baseline": "05.09"}))
          for n in (1, 2)]
    parcels = _write_vector(tmp_path / "parcels.gpkg", [box(31.2, 30.0, 31.3, 30.1)], "EPSG:4326")
    project = tmp_path / "terraproof.json"
    project.write_text(json.dumps({"schema": "terraproof.project/1", "deliverables": [
        {"name": "sar", "outputs": [Path(asc_87).name, Path(asc_160).name], "checks": ["sar.orbit_consistency"],
         "orbit_direction": "ascending", "relative_orbit": "any"},
        {"name": "one-orbit", "outputs": [Path(asc_87).name], "checks": ["sar.orbit_consistency"],
         "relative_orbit": 87, "orbit_direction": "ascending"},
        {"name": "s2", "outputs": [Path(p).name for p in s2], "checks": ["rs.baseline_consistency"],
         "baseline_rule": "04.00-or-later"},
        {"name": "areas", "outputs": ["parcels.gpkg"], "checks": ["crs.metric_operation"], "operation": "area",
         "metric_basis": "geodesic"}]}), encoding="utf-8")
    assert cli_main(["verify", str(project), "--plan", "--format", "json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert all(not row["missing_bindings"] for row in plan["deliverables"]), plan
    assert cli_main(["verify", str(project), "--format", "json"]) == 0, parcels
    rows = json.loads(capsys.readouterr().out)["deliverables"]
    assert [(row["name"], row["status"]) for row in rows] == [
        ("sar", "verified"), ("one-orbit", "verified"), ("s2", "verified"), ("areas", "verified")]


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


def test_band_offsets_conflict_even_when_one_scale_is_stored_as_float32(tmp_path, capsys):
    # Third review: a band whose scale 0.0001 was stored as float32 dropped out, hiding its conflicting offset.
    f32 = float(np.float32(1e-4))

    def item(name: str, b08_offset: float) -> str:
        assets = {"B04": {"href": "B04.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.1}]},
                  "B08": {"href": "B08.tif", "raster:bands": [{"scale": f32, "offset": b08_offset}]}}
        return str(_write_stac(tmp_path / f"{name}.json", name, {"datetime": "2023-07-01T08:30:00Z",
                                                                 "s2:processing_baseline": "05.09"}, assets=assets))

    code, report = _run(["check", item("conflict", 0.0), item("agree", -0.1), "--check-baseline"], capsys)
    baseline = _check(report, "rs.baseline_consistency")
    assert code == 3 and baseline["status"] == "fail" and "mixed band offsets within an item: ['conflict']" in baseline["message"]
    code, report = _run(["check", item("one", -0.1), item("two", -0.1), "--check-baseline"], capsys)
    assert code == 0 and _check(report, "rs.baseline_consistency")["status"] == "pass"


def test_a_declared_side_is_the_stated_baseline_and_offsets_must_still_agree(tmp_path, capsys):
    # Fourth review: Earth Search serves 05.10 with the offset removed; 04.00-or-later tested the stored offset.
    def item(name: str, removed: bool) -> str:
        properties = {"datetime": "2024-07-14T08:30:00Z", "s2:processing_baseline": "05.10"}
        if removed:
            properties["earthsearch:boa_offset_applied"] = True
        return str(_write_stac(tmp_path / f"{name}.json", name, properties))

    es = [item("es_1", True), item("es_2", True)]
    code, report = _run(["check", *es, "--baseline-rule", "04.00-or-later"], capsys)
    baseline = _check(report, "rs.baseline_consistency")
    assert code == 0 and baseline["status"] == "pass"
    assert [r["side"] for r in baseline["evidence"]["items"]] == ["post-04.00", "post-04.00"]
    code, report = _run(["check", *es, "--baseline-rule", "before-04.00"], capsys)
    assert code == 3 and _check(report, "rs.baseline_consistency")["status"] == "fail"
    # Same side, different stored offsets: still a 0.1 step between them.
    code, report = _run(["check", es[0], item("pc", False), "--baseline-rule", "04.00-or-later"], capsys)
    baseline = _check(report, "rs.baseline_consistency")
    assert code == 3 and baseline["status"] == "fail" and "stored BOA offsets" in baseline["message"]


def test_a_known_offset_conflict_fails_beside_an_unknown_item(tmp_path, capsys):
    # Fifth review: under a declared side, one item without metadata turned a known conflict into not-run.
    def item(name: str, properties: dict) -> str:
        return str(_write_stac(tmp_path / f"{name}.json", name, {"datetime": "2024-07-14T08:30:00Z", **properties}))

    es = item("es", {"s2:processing_baseline": "05.10", "earthsearch:boa_offset_applied": True})
    pc = item("pc", {"s2:processing_baseline": "05.10"})
    bare = item("bare", {})
    code, report = _run(["check", es, pc, bare, "--baseline-rule", "04.00-or-later"], capsys)
    baseline = _check(report, "rs.baseline_consistency")
    assert code == 3 and baseline["status"] == "fail" and "stored BOA offsets" in baseline["message"]


def test_a_stored_offset_of_zero_does_not_place_an_item_before_04_00(tmp_path, capsys):
    # Fifth review: offset 0 may be a catalog's removal, so it does not prove a baseline before 04.00.
    removed = str(_write_stac(tmp_path / "removed.json", "removed", {"datetime": "2024-07-14T08:30:00Z",
                                                                     "earthsearch:boa_offset_applied": True}))
    code, report = _run(["check", removed, "--baseline-rule", "before-04.00"], capsys)
    baseline = _check(report, "rs.baseline_consistency")
    assert baseline["status"] == "not-run" and baseline["evidence"]["unsided_items"] == [removed]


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

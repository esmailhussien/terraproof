"""Tests for bathymetry bilinear sampling, coverage depth range, IHO S-44 quadrature,
per-band/p90 limits, and zipped vector (.zip) source support across inspect and checks."""

from __future__ import annotations

import json
from pathlib import Path
import zipfile

import numpy as np
import pyogrio.raw
from pyproj import Geod, Transformer
import pytest
import rasterio
from rasterio.transform import from_origin
import shapely
from shapely.geometry import Point, box

try:  # Import at module level before any capsys test binds sys.stderr
    import mcp  # noqa: F401
except ImportError:
    pass

from terraproof._common import InputError
from terraproof.cli import main as cli_main
from terraproof.inspect import inspect_dataset
try:  # optional [mcp] extra
    from terraproof.mcp.server import run_checks as mcp_run_checks
except ImportError:
    mcp_run_checks = None

needs_mcp = pytest.mark.skipif(mcp_run_checks is None, reason="the mcp extra is not installed")


def _write_raster(path: Path, data: np.ndarray, *, crs: str = "EPSG:32636", transform=None, nodata=-9999.0) -> Path:
    arr = np.asarray(data, dtype=np.float32)
    if arr.ndim == 2:
        arr = arr[np.newaxis, :, :]
    if transform is None:
        transform = from_origin(500000.0, 5000000.0, 10.0, 10.0)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=arr.shape[1],
        width=arr.shape[2],
        count=arr.shape[0],
        dtype="float32",
        crs=crs,
        transform=transform,
        nodata=nodata,
        tiled=True,
        blockxsize=256,
        blockysize=256,
    ) as dst:
        dst.write(arr)
    return path


def _write_points_gpkg(path: Path, xy_utm: list[tuple[float, float]], depths: list[float]) -> Path:
    wkb = np.asarray([shapely.to_wkb(Point(x, y)) for x, y in xy_utm], dtype=object)
    pyogrio.raw.write(
        path,
        wkb,
        [np.asarray(depths, dtype=float)],
        ["depth"],
        geometry_type="Point",
        crs="EPSG:32636",
        driver="GPKG",
    )
    return path


def _write_zipped_shapefile(
    zip_path: Path,
    geoms: list,
    names: list[str],
    *,
    crs: str = "EPSG:4269",
    subdir: str = "",
) -> Path:
    stem = zip_path.stem
    tmp_dir = zip_path.parent / f"_src_{stem}"
    tmp_dir.mkdir(exist_ok=True)
    shp = tmp_dir / f"{stem}.shp"
    pyogrio.raw.write(
        shp,
        np.asarray([shapely.to_wkb(g) for g in geoms], dtype=object),
        [np.asarray(names, dtype=object)],
        ["NAME"],
        geometry_type=geoms[0].geom_type,
        crs=crs,
        driver="ESRI Shapefile",
    )
    with zipfile.ZipFile(zip_path, "w") as archive:
        for member in sorted(tmp_dir.glob(f"{stem}.*")):
            arcname = f"{subdir}/{member.name}" if subdir else member.name
            archive.write(member, arcname)
    return zip_path


def _run_bathy(tmp_path: Path, raster: Path, config: dict, capsys) -> tuple[int, dict[str, dict], dict]:
    cfg_path = tmp_path / "bathy.json"
    cfg_path.write_text(json.dumps(config), encoding="utf-8")
    code = cli_main(["check", str(raster), "--bathymetry", str(cfg_path)])
    out = capsys.readouterr()
    assert out.out, out.err
    report = json.loads(out.out)
    bathy = {c["id"].split(".", 1)[1]: c for c in report["checks"] if c["family"] == "bathymetry"}
    return code, bathy, report


# ---------------------------------------------------------------------------
# 1. Bathymetry bilinear sampling
# ---------------------------------------------------------------------------


def test_bathymetry_bilinear_resolves_steep_slope_and_preserves_nodata_safety(tmp_path: Path, capsys):
    # Steep planar slope: depth(row, col) = 10 + 6*(col - 0.5) + 4*(row - 0.5)
    # Pixel centres are at (row=r+0.5, col=c+0.5), so cell (r, c) holds 10 + 6*c + 4*r.
    grid = np.array([[10 + 6 * c + 4 * r for c in range(4)] for r in range(4)], dtype=np.float32)
    raster = _write_raster(tmp_path / "slope.tif", grid)

    # Off-centre soundings (including two inside the SAME cell (1,1) at opposite edges)
    rc_pts = [
        (0.9, 0.9),   # inside (0,0) near (1,1)
        (1.1, 1.1),   # west-north side of (1,1)
        (1.9, 1.9),   # east-south side of (1,1)
        (2.2, 2.7),   # interior slope
        (0.2, 0.5),   # outer half-pixel rim inside (0,0): clamps to (0,0) = 10.0
    ]
    xy = [(500000.0 + c * 10.0, 5000000.0 - r * 10.0) for r, c in rc_pts]
    true_depths = [
        10.0 + 6.0 * (c - 0.5) + 4.0 * (r - 0.5) if r >= 0.5 else 10.0
        for r, c in rc_pts
    ]
    pts = _write_points_gpkg(tmp_path / "soundings.gpkg", xy, true_depths)
    vertical = {"datum": "EPSG:3855", "unit": "m", "positive": "down"}

    # Under default nearest sampling, steep off-centre slope errors fail strict tolerance
    cfg_nearest = {
        "output_vertical": vertical,
        "reference": {"path": pts.name, "field": "depth", "vertical": vertical},
        "limits": {"max_abs_error_m": 0.25, "max_error_depth_fraction": 0.01, "min_within_fraction": 0.95,
                   "min_coverage": 0.95},
    }
    code_n, checks_n, _ = _run_bathy(tmp_path, raster, cfg_nearest, capsys)
    assert code_n == 3
    assert checks_n["reference_agreement"]["status"] == "fail"
    assert checks_n["reference_agreement"]["evidence"]["sampling"] == "nearest"

    # Under bilinear sampling, every point matches exact planar interpolation
    cfg_bi = {**cfg_nearest, "sampling": "bilinear"}
    code_b, checks_b, _ = _run_bathy(tmp_path, raster, cfg_bi, capsys)
    assert code_b == 0
    assert checks_b["reference_agreement"]["status"] == "pass"
    assert checks_b["reference_agreement"]["evidence"]["sampling"] == "bilinear"
    assert checks_b["reference_agreement"]["evidence"]["rmse_m"] < 1e-5
    assert checks_b["reference_agreement"]["evidence"]["matched_cells"] == 5
    assert checks_b["coverage"]["status"] == "pass"

    # Strict NoData boundary safety: if (0, 1) is NoData, a point at (0.5, 0.8) between (0,0) and (0,1)
    # must NOT extrapolate across NoData, while exact centre (0.5, 0.5) still matches (weight on (0,1) is 0).
    grid_nd = grid.copy()
    grid_nd[0, 1] = -9999.0
    raster_nd = _write_raster(tmp_path / "slope_nd.tif", grid_nd)
    pts_nd = _write_points_gpkg(
        tmp_path / "nd_pts.gpkg",
        [(500005.0, 4999995.0), (500008.0, 4999995.0)],  # (0.5, 0.5) and (0.5, 0.8)
        [10.0, 11.8],
    )
    cfg_nd = {
        "output_vertical": vertical,
        "sampling": "bilinear",
        "reference": {"path": pts_nd.name, "field": "depth", "vertical": vertical},
        "limits": {"max_rmse_m": 0.1, "min_coverage": 0.5},
    }
    code_nd, checks_nd, _ = _run_bathy(tmp_path, raster_nd, cfg_nd, capsys)
    assert code_nd == 0
    assert checks_nd["coverage"]["evidence"]["matched_cells"] == 1
    assert checks_nd["coverage"]["evidence"]["coverage"] == pytest.approx(0.5)
    assert checks_nd["reference_agreement"]["evidence"]["rmse_m"] < 1e-5


# ---------------------------------------------------------------------------
# 2. Bathymetry coverage depth range (coverage_max_depth_m / coverage_min_depth_m)
# ---------------------------------------------------------------------------


def test_bathymetry_coverage_max_depth_scopes_coverage_without_hiding_deep_errors(tmp_path: Path, capsys):
    # Shallow cells (10, 50, 120 m) predicted; deep cell (220 m) is NoData
    raster_shallow = _write_raster(tmp_path / "sdb.tif", np.array([[10.0, 50.0], [120.0, -9999.0]], dtype=np.float32))
    centres = [(500005.0, 4999995.0), (500015.0, 4999995.0), (500005.0, 4999985.0), (500015.0, 4999985.0)]
    pts = _write_points_gpkg(tmp_path / "deep_ref.gpkg", centres, [10.0, 50.0, 120.0, 220.0])
    vertical = {"datum": "EPSG:3855", "unit": "m", "positive": "down"}

    base_cfg = {
        "output_vertical": vertical,
        "reference": {"path": pts.name, "field": "depth", "vertical": vertical},
        "depth_breaks_m": [50, 150],
        "limits": {"max_rmse_m": 1.0, "min_coverage": 0.95, "min_band_coverage": 0.9},
    }
    # Without coverage_max_depth_m, missing 220 m sounding fails coverage (75% < 95%)
    code_all, checks_all, _ = _run_bathy(tmp_path, raster_shallow, base_cfg, capsys)
    assert code_all == 3 and checks_all["coverage"]["status"] == "fail"

    # With coverage_max_depth_m=150, coverage passes (3/3 = 100%, 1 excluded)
    cfg_lim = {**base_cfg, "coverage_max_depth_m": 150}
    code_lim, checks_lim, _ = _run_bathy(tmp_path, raster_shallow, cfg_lim, capsys)
    assert code_lim == 0
    assert checks_lim["coverage"]["status"] == "pass"
    assert checks_lim["coverage"]["evidence"]["coverage"] == 1.0
    assert checks_lim["coverage"]["evidence"]["excluded_outside_coverage_depth"] == 1
    assert checks_lim["coverage"]["evidence"]["coverage_max_depth_m"] == 150.0

    # Zero false assurance: if the map predicts garbage (+50 m error) at the 220 m cell,
    # agreement STILL checks that prediction and FAILS!
    raster_bad_deep = _write_raster(tmp_path / "bad_deep.tif", np.array([[10.0, 50.0], [120.0, 270.0]], dtype=np.float32))
    code_bad, checks_bad, _ = _run_bathy(tmp_path, raster_bad_deep, cfg_lim, capsys)
    assert code_bad == 3
    assert checks_bad["coverage"]["status"] == "pass"
    assert checks_bad["reference_agreement"]["status"] == "fail"

    # If no soundings fall inside [coverage_min_depth_m, coverage_max_depth_m], coverage is not-run
    cfg_empty = {**base_cfg, "coverage_min_depth_m": 500, "coverage_max_depth_m": 600}
    _, checks_empty, _ = _run_bathy(tmp_path, raster_shallow, cfg_empty, capsys)
    assert checks_empty["coverage"]["status"] == "not-run"


@pytest.mark.parametrize("sampling", ["nearest", "bilinear"])
def test_bathymetry_coverage_depth_bounds_are_inclusive_at_exact_boundary(tmp_path: Path, capsys, sampling):
    # Four cells with reference depths: 4.999 m (below min=5), 5.0 m (exact min),
    # 150.0 m (exact max), and 150.001 m (above max=150).
    centres = [(500005.0, 4999995.0), (500015.0, 4999995.0), (500005.0, 4999985.0), (500015.0, 4999985.0)]
    pts = _write_points_gpkg(tmp_path / f"boundary_{sampling}.gpkg", centres, [4.999, 5.0, 150.0, 150.001])
    vertical = {"datum": "EPSG:3855", "unit": "m", "positive": "down"}

    # Raster predicts at exact boundaries (5.0 and 150.0) and is NoData outside them (4.999 and 150.001)
    raster_ok = _write_raster(
        tmp_path / f"boundary_ok_{sampling}.tif",
        np.array([[-9999.0, 5.0], [150.0, -9999.0]], dtype=np.float32),
    )
    cfg = {
        "output_vertical": vertical,
        "sampling": sampling,
        "coverage_min_depth_m": 5.0,
        "coverage_max_depth_m": 150.0,
        "reference": {"path": pts.name, "field": "depth", "vertical": vertical},
        "limits": {"max_rmse_m": 0.5, "min_coverage": 1.0},
    }
    code_ok, checks_ok, _ = _run_bathy(tmp_path, raster_ok, cfg, capsys)
    assert code_ok == 0
    cov = checks_ok["coverage"]["evidence"]
    assert cov["reference_cells"] == 2
    assert cov["matched_cells"] == 2
    assert cov["coverage"] == 1.0
    assert cov["excluded_outside_coverage_depth"] == 2

    # Dropping the exact-boundary 150.0 m sounding to NoData MUST drop coverage from 2/2 to 1/2 and FAIL,
    # proving depth == coverage_max_depth_m is included (<=), not excluded (<).
    raster_miss_exact_max = _write_raster(
        tmp_path / f"boundary_miss_{sampling}.tif",
        np.array([[-9999.0, 5.0], [-9999.0, -9999.0]], dtype=np.float32),
    )
    code_miss, checks_miss, _ = _run_bathy(tmp_path, raster_miss_exact_max, cfg, capsys)
    assert code_miss == 3
    assert checks_miss["coverage"]["status"] == "fail"
    assert checks_miss["coverage"]["evidence"]["reference_cells"] == 2
    assert checks_miss["coverage"]["evidence"]["matched_cells"] == 1
    assert checks_miss["coverage"]["evidence"]["coverage"] == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# 3. IHO S-44 Quadrature TVU + Per-band & P90 limits + config validation
# ---------------------------------------------------------------------------


def test_bathymetry_s44_quadrature_and_band_and_p90_limits(tmp_path: Path, capsys):
    # 4 cells at depth 20 m with 0.65 m error:
    # Linear (a=0.5, b=0.013): 0.5 + 0.26 = 0.76 m (passes)
    # S-44 quadrature: sqrt(0.5^2 + 0.26^2) = 0.5636 m (fails!)
    centres = [(500005.0, 4999995.0), (500015.0, 4999995.0), (500005.0, 4999985.0), (500015.0, 4999985.0)]
    pts = _write_points_gpkg(tmp_path / "s44.gpkg", centres, [20.0, 20.0, 20.0, 20.0])
    raster = _write_raster(tmp_path / "s44.tif", np.full((2, 2), 20.65, dtype=np.float32))
    vertical = {"datum": "EPSG:3855", "unit": "m", "positive": "down"}

    cfg_lin = {
        "output_vertical": vertical,
        "reference": {"path": pts.name, "field": "depth", "vertical": vertical},
        "limits": {"max_abs_error_m": 0.5, "max_error_depth_fraction": 0.013, "min_within_fraction": 0.95,
                   "min_coverage": 0.95},
    }
    assert _run_bathy(tmp_path, raster, cfg_lin, capsys)[1]["reference_agreement"]["status"] == "pass"

    cfg_quad = {**cfg_lin, "tvu_formula": "quadrature"}
    code_q, checks_q, _ = _run_bathy(tmp_path, raster, cfg_quad, capsys)
    assert code_q == 3
    agr = checks_q["reference_agreement"]
    assert agr["status"] == "fail"
    assert agr["evidence"]["vertical_accuracy"]["tvu_formula"] == "quadrature"
    assert agr["evidence"]["vertical_accuracy"]["within_fraction"] == 0.0

    # Per-band RMSE/bias + P90 catch deep-band collapse masked by dense shallow cells
    pts_band = _write_points_gpkg(tmp_path / "band.gpkg", centres, [2.0, 3.0, 4.0, 18.0])
    raster_band = _write_raster(tmp_path / "band.tif", np.array([[2.0, 3.0], [4.0, 20.0]], dtype=np.float32))
    cfg_band = {
        "output_vertical": vertical,
        "reference": {"path": pts_band.name, "field": "depth", "vertical": vertical},
        "limits": {"max_rmse_m": 1.1, "max_abs_bias_m": 0.6, "min_coverage": 0.95},
    }
    assert _run_bathy(tmp_path, raster_band, cfg_band, capsys)[1]["reference_agreement"]["status"] == "pass"

    cfg_band_strict = {**cfg_band, "limits": {**cfg_band["limits"], "max_band_rmse_m": 1.2, "max_band_abs_bias_m": 1.0}}
    _, checks_bs, _ = _run_bathy(tmp_path, raster_band, cfg_band_strict, capsys)
    assert checks_bs["reference_agreement"]["status"] == "fail"
    assert "failing_rmse_bands" in checks_bs["reference_agreement"]["evidence"]
    assert "failing_bias_bands" in checks_bs["reference_agreement"]["evidence"]

    cfg_p90 = {**cfg_band, "limits": {**cfg_band["limits"], "max_p90_abs_error_m": 1.0}}
    assert _run_bathy(tmp_path, raster_band, cfg_p90, capsys)[1]["reference_agreement"]["status"] == "fail"


@pytest.mark.parametrize("bad_patch", [
    {"sampling": "cubic"},
    {"tvu_formula": "cubic"},
    {"coverage_max_depth_m": 0},
    {"coverage_max_depth_m": -10},
    {"coverage_min_depth_m": 50, "coverage_max_depth_m": 20},
])
def test_bathymetry_invalid_new_config_fields_raise_usage_error(tmp_path: Path, capsys, bad_patch):
    raster = _write_raster(tmp_path / "d.tif", np.full((2, 2), 5.0, dtype=np.float32))
    pts = _write_points_gpkg(tmp_path / "p.gpkg", [(500005.0, 4999995.0)], [5.0])
    vertical = {"datum": "EPSG:3855", "unit": "m", "positive": "down"}
    cfg = {"output_vertical": vertical, "reference": {"path": pts.name, "field": "depth", "vertical": vertical}, **bad_patch}
    cfg_path = tmp_path / "bad.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    assert cli_main(["check", str(raster), "--bathymetry", str(cfg_path)]) == 1
    assert capsys.readouterr().err


# ---------------------------------------------------------------------------
# 4. Zipped Vector Sources (.zip): flat & nested Census shapefiles + summary_value
# ---------------------------------------------------------------------------


@needs_mcp
@pytest.mark.parametrize("subdir", ["", "tl_2023_us_county"])
def test_zipped_shapefile_works_with_inspect_summary_value_and_mcp_parity(tmp_path: Path, capsys, subdir):
    # County polygon around latitude ~40.5N (where EPSG:3857 area is ~73% too large!)
    poly_a = box(-74.0, 40.0, -73.0, 41.0)
    poly_b = box(-75.0, 40.0, -74.0, 41.0)
    zip_path = _write_zipped_shapefile(
        tmp_path / "us_counties.zip",
        [poly_a, poly_b],
        ["Kings", "Queens"],
        crs="EPSG:4269",
        subdir=subdir,
    )

    # 1. inspect_dataset preserves original .zip path and reads shapefile metadata
    profile = inspect_dataset(str(zip_path))
    assert profile["kind"] == "vector"
    assert profile["path"] == str(zip_path)
    assert profile["driver"] == "ESRI Shapefile"
    assert profile["feature_count"] == 2

    # 2. Compute true geodesic area vs distorted Web Mercator area (km^2)
    geod = Geod(ellps="GRS80")
    true_km2 = abs(geod.geometry_area_perimeter(poly_a)[0]) / 1e6
    tx = Transformer.from_crs("EPSG:4269", "EPSG:3857", always_xy=True)
    x0, y0 = tx.transform(-74.0, 40.0)
    x1, y1 = tx.transform(-73.0, 41.0)
    mercator_km2 = abs((x1 - x0) * (y1 - y0)) / 1e6
    assert mercator_km2 > true_km2 * 1.5

    # 3. report.summary_value PASSES true geodesic area from .zip and FAILS Web Mercator area from .zip
    good_report = tmp_path / "county_good.json"
    good_report.write_text(json.dumps({"area_km2": round(true_km2, 2)}), encoding="utf-8")
    code_ok = cli_main([
        "check", str(good_report),
        "--summary-key", "area_km2",
        "--summary-statistic", "area",
        "--summary-source", str(zip_path),
        "--summary-unit", "square_kilometre",
        "--summary-feature", "NAME=Kings",
    ])
    cli_rep = json.loads(capsys.readouterr().out)
    assert code_ok == 0
    assert cli_rep["checks"][0]["id"] == "report.summary_value"
    assert cli_rep["checks"][0]["status"] == "pass"

    # CLI/MCP exact parity on .zip source
    mcp_payload = mcp_run_checks(
        paths=[str(good_report)],
        summary_key="area_km2",
        summary_statistic="area",
        summary_source=str(zip_path),
        summary_unit="square_kilometre",
        summary_feature="NAME=Kings",
    )
    assert mcp_payload["report"] == cli_rep

    bad_report = tmp_path / "county_mercator.json"
    bad_report.write_text(json.dumps({"area_km2": round(mercator_km2, 2)}), encoding="utf-8")
    code_bad = cli_main([
        "check", str(bad_report),
        "--summary-key", "area_km2",
        "--summary-statistic", "area",
        "--summary-source", str(zip_path),
        "--summary-unit", "square_kilometre",
        "--summary-feature", "NAME=Kings",
    ])
    bad_rep = json.loads(capsys.readouterr().out)
    assert code_bad == 3
    assert bad_rep["checks"][0]["status"] == "fail"


def test_zipped_vector_works_in_crs_topology_leakage_and_rejects_bad_zips(tmp_path: Path, capsys):
    zip_train = _write_zipped_shapefile(tmp_path / "train_z.zip", [Point(-73.9, 40.7)], ["A"], crs="EPSG:4269")
    zip_test = _write_zipped_shapefile(tmp_path / "test_z.zip", [Point(-73.9, 40.7)], ["A"], crs="EPSG:4269")
    code = cli_main([
        "check", str(zip_train),
        "--check-area-of-use",
        "--topology",
        "--train-split", str(zip_train),
        "--test-split", str(zip_test),
    ])
    rep = json.loads(capsys.readouterr().out)
    assert code == 3
    by_id = {c["id"]: c["status"] for c in rep["checks"]}
    assert by_id["crs.area_of_use"] == "pass"
    assert by_id["geometry.duplicates"] == "pass"
    assert by_id["geoai.spatial_leakage"] == "fail"

    # Plain non-vector zip -> InputError
    plain_zip = tmp_path / "plain.zip"
    with zipfile.ZipFile(plain_zip, "w") as zf:
        zf.writestr("notes.txt", "not geospatial")
    with pytest.raises(InputError, match="no supported vector dataset"):
        inspect_dataset(str(plain_zip))

    # Path traversal zip -> InputError
    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.shp", b"bad")
    with pytest.raises(InputError, match="unsafe member path"):
        inspect_dataset(str(evil_zip))

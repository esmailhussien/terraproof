"""Synthetic tests for STAC-driven Sentinel-2 BOA offset decoding in rs.index_formula."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from terraproof import project
from terraproof.checks import run_checks
from terraproof.checks.index_formula import check_index_formula
from terraproof.cli import main as cli_main
from terraproof.inspect import inspect_dataset
try:  # optional [mcp] extra
    from terraproof.mcp.server import mcp
except ImportError:
    mcp = None

needs_mcp = pytest.mark.skipif(mcp is None, reason="the mcp extra is not installed")

GRID = from_origin(500000, 5000000, 10, 10)
OUT_NODATA = -9999.0


def _write_tif(
    path: Path,
    arr: np.ndarray,
    *,
    nodata=None,
    scale: float = 1.0,
    offset: float = 0.0,
    overviews: bool = True,
) -> Path:
    profile = {
        "driver": "GTiff",
        "height": arr.shape[0],
        "width": arr.shape[1],
        "count": 1,
        "dtype": str(arr.dtype),
        "crs": "EPSG:32636",
        "transform": GRID,
        "nodata": nodata,
        "tiled": True,
        "blockxsize": 16,
        "blockysize": 16,
        "compress": "deflate",
    }
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(arr, 1)
        if scale != 1.0 or offset != 0.0:
            dst.scales = (scale,)
            dst.offsets = (offset,)
        if overviews and min(arr.shape) >= 8:
            dst.build_overviews([2], rasterio.enums.Resampling.average)
    return path


def _write_item(path: Path, item: dict) -> Path:
    path.write_text(json.dumps(item), encoding="utf-8")
    return path


def _make_reflectance_pair(shape=(64, 64), seed=7) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    red_refl = rng.uniform(0.02, 0.12, size=shape).astype("float64")
    nir_refl = rng.uniform(0.25, 0.45, size=shape).astype("float64")
    return red_refl, nir_refl


def _ndvi(nir: np.ndarray, red: np.ndarray, valid: np.ndarray | None = None) -> np.ndarray:
    out = np.full(nir.shape, OUT_NODATA, dtype="float32")
    ok = np.ones(nir.shape, dtype=bool) if valid is None else valid
    den = nir + red
    ok = ok & (np.abs(den) > 1e-12)
    out[ok] = ((nir[ok] - red[ok]) / den[ok]).astype("float32")
    return out


def _pc_item(baseline: str = "05.10", assets: dict | None = None) -> dict:
    return {
        "type": "Feature",
        "stac_version": "1.0.0",
        "id": "S2B_MSIL2A_20240615T081609_R121_T36RUV_20240615T110000",
        "collection": "sentinel-2-l2a",
        "geometry": {"type": "Polygon", "coordinates": [[[30, 30], [31, 30], [31, 31], [30, 31], [30, 30]]]},
        "bbox": [30, 30, 31, 31],
        "properties": {"datetime": "2024-06-15T08:16:09Z", "s2:processing_baseline": baseline},
        "links": [],
        "assets": assets
        if assets is not None
        else {
            "B04": {"href": "B04.tif", "type": "image/tiff; application=geotiff"},
            "B08": {"href": "B08.tif", "type": "image/tiff; application=geotiff"},
        },
    }


def _c1_item(baseline: str = "05.11") -> dict:
    return {
        "type": "Feature",
        "stac_version": "1.0.0",
        "id": "S2B_T36RUV_20240615T081609_L2A",
        "collection": "sentinel-2-c1-l2a",
        "geometry": {"type": "Polygon", "coordinates": [[[30, 30], [31, 30], [31, 31], [30, 31], [30, 30]]]},
        "bbox": [30, 30, 31, 31],
        "properties": {"datetime": "2024-06-15T08:16:09Z", "s2:processing_baseline": baseline},
        "links": [
            {"rel": "collection", "href": "https://earth-search.aws.element84.com/v1/collections/sentinel-2-c1-l2a"},
        ],
        "assets": {
            "red": {
                "href": "B04.tif",
                "type": "image/tiff; application=geotiff",
                "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}],
            },
            "nir": {
                "href": "B08.tif",
                "type": "image/tiff; application=geotiff",
                "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}],
            },
        },
    }


def _es_v1_l2a_item(*, boa_applied: bool = True, baseline: str = "05.09") -> dict:
    return {
        "type": "Feature",
        "stac_version": "1.0.0",
        "id": "S2B_36RUV_20240615_0_L2A",
        "collection": "sentinel-2-l2a",
        "geometry": {"type": "Polygon", "coordinates": [[[30, 30], [31, 30], [31, 31], [30, 31], [30, 30]]]},
        "bbox": [30, 30, 31, 31],
        "properties": {
            "datetime": "2024-06-15T08:16:09Z",
            "s2:processing_baseline": baseline,
            "earthsearch:boa_offset_applied": boa_applied,
        },
        "links": [
            {"rel": "collection", "href": "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a"},
        ],
        "assets": {
            "red": {
                "href": "red.tif",
                "type": "image/tiff; application=geotiff",
                "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}],
            },
            "nir": {
                "href": "nir.tif",
                "type": "image/tiff; application=geotiff",
                "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}],
            },
        },
    }


def _run_index(out_path: Path, red_path: Path, nir_path: Path, item_path: Path | None, band_assets: dict | None = None):
    res = check_index_formula(
        inspect_dataset(str(out_path)),
        "ndvi",
        None,
        None,
        {"red": inspect_dataset(str(red_path)), "nir": inspect_dataset(str(nir_path))},
        stac_item=inspect_dataset(str(item_path)) if item_path else None,
        band_assets=band_assets,
    )
    assert len(res) == 1
    return res[0]


def test_planetary_computer_post04_fails_raw_dn_and_passes_correct_ndvi(tmp_path):
    red_refl, nir_refl = _make_reflectance_pair(shape=(200, 200), seed=42)
    red_dn = np.round(red_refl * 10000.0 + 1000.0).astype("uint16")
    nir_dn = np.round(nir_refl * 10000.0 + 1000.0).astype("uint16")
    red_dn[0, 0] = 0
    valid = (red_dn != 0) & (nir_dn != 0)

    red_phys = (red_dn.astype("float64") - 1000.0) / 10000.0
    nir_phys = (nir_dn.astype("float64") - 1000.0) / 10000.0

    red_p = _write_tif(tmp_path / "red.tif", red_dn, nodata=0)
    nir_p = _write_tif(tmp_path / "nir.tif", nir_dn, nodata=0)
    raw_out = _write_tif(tmp_path / "ndvi_rawdn.tif", _ndvi(nir_dn.astype("float64"), red_dn.astype("float64"), valid), nodata=OUT_NODATA)
    ok_out = _write_tif(tmp_path / "ndvi_correct.tif", _ndvi(nir_phys, red_phys, valid), nodata=OUT_NODATA)
    item_p = _write_item(tmp_path / "pc_item.json", _pc_item("05.10"))

    raw_res = _run_index(raw_out, red_p, nir_p, item_p)
    assert raw_res.status == "fail"
    assert raw_res.evidence.get("matches_raw_dn_index") is True
    assert "matches NDVI computed on DN that still carry the BOA offset" in raw_res.message
    assert raw_res.evidence["stac_assets"] == {"nir": "B08", "red": "B04"}

    ok_res = _run_index(ok_out, red_p, nir_p, item_p)
    assert ok_res.status == "pass"
    assert ok_res.evidence["source_decode_verified"] is True
    assert ok_res.evidence["stac_assets"] == {"nir": "B08", "red": "B04"}
    assert ok_res.evidence["source_decodes"]["red"]["source_decode"] == "stac-item"

    # Without --stac-item: the raw arithmetic matches, but its unverified decode requires review.
    no_stac_raw = _run_index(raw_out, red_p, nir_p, None)
    assert no_stac_raw.status == "warn"
    assert "calibrated" not in no_stac_raw.message.lower()
    assert "not verified" in no_stac_raw.message.lower()
    assert no_stac_raw.evidence["source_decode_verified"] is False

    no_stac_ok = _run_index(ok_out, red_p, nir_p, None)
    assert no_stac_ok.status == "warn"
    assert no_stac_ok.evidence["source_decode_verified"] is False
    assert no_stac_ok.evidence["mismatched_cells"] > 0


def test_earth_search_c1_l2a_post04_fails_raw_dn_and_passes_correct_ndvi(tmp_path):
    red_refl, nir_refl = _make_reflectance_pair()
    red_dn = np.round(red_refl * 10000.0 + 1000.0).astype("uint16")
    nir_dn = np.round(nir_refl * 10000.0 + 1000.0).astype("uint16")

    red_p = _write_tif(tmp_path / "red.tif", red_dn, nodata=0)
    nir_p = _write_tif(tmp_path / "nir.tif", nir_dn, nodata=0)
    raw_out = _write_tif(tmp_path / "ndvi_rawdn.tif", _ndvi(nir_dn.astype("float64"), red_dn.astype("float64")), nodata=OUT_NODATA)
    ok_out = _write_tif(
        tmp_path / "ndvi_ok.tif",
        _ndvi((nir_dn.astype("float64") - 1000.0) / 10000.0, (red_dn.astype("float64") - 1000.0) / 10000.0),
        nodata=OUT_NODATA,
    )
    item_p = _write_item(tmp_path / "c1_item.json", _c1_item("05.11"))

    raw_res = _run_index(raw_out, red_p, nir_p, item_p)
    assert raw_res.status == "fail"
    assert raw_res.evidence.get("matches_raw_dn_index") is True
    assert raw_res.evidence["stac_assets"] == {"nir": "nir", "red": "red"}

    ok_res = _run_index(ok_out, red_p, nir_p, item_p)
    assert ok_res.status == "pass"
    assert ok_res.evidence["stac_assets"] == {"nir": "nir", "red": "red"}


def test_pre04_baseline_passes_raw_dn_and_fails_offset_subtracted_ndvi(tmp_path):
    red_refl, nir_refl = _make_reflectance_pair()
    # Pre-04.00: no +1000 pedestal; DN = refl * 10000
    red_dn = np.round(red_refl * 10000.0).astype("uint16")
    nir_dn = np.round(nir_refl * 10000.0).astype("uint16")

    red_p = _write_tif(tmp_path / "red.tif", red_dn, nodata=0)
    nir_p = _write_tif(tmp_path / "nir.tif", nir_dn, nodata=0)
    raw_out = _write_tif(tmp_path / "ndvi_rawdn.tif", _ndvi(nir_dn.astype("float64"), red_dn.astype("float64")), nodata=OUT_NODATA)
    sub_out = _write_tif(
        tmp_path / "ndvi_sub1000.tif",
        _ndvi(nir_dn.astype("float64") - 1000.0, red_dn.astype("float64") - 1000.0),
        nodata=OUT_NODATA,
    )
    item_p = _write_item(tmp_path / "pre04_item.json", _pc_item("03.01"))

    assert _run_index(raw_out, red_p, nir_p, item_p).status == "pass"
    sub_res = _run_index(sub_out, red_p, nir_p, item_p)
    assert sub_res.status == "fail"
    assert sub_res.evidence.get("matches_offset_subtracted_index") is True
    assert "1000 DN" in sub_res.message


def test_earth_search_v1_boa_offset_applied_true_passes_raw_dn_ndvi(tmp_path):
    red_refl, nir_refl = _make_reflectance_pair()
    # Earth Search v1 sentinel-2-l2a already removed the +1000 offset from stored pixels.
    red_dn = np.round(red_refl * 10000.0).astype("uint16")
    nir_dn = np.round(nir_refl * 10000.0).astype("uint16")

    red_p = _write_tif(tmp_path / "red.tif", red_dn, nodata=0)
    nir_p = _write_tif(tmp_path / "nir.tif", nir_dn, nodata=0)
    raw_out = _write_tif(tmp_path / "ndvi_rawdn.tif", _ndvi(nir_dn.astype("float64"), red_dn.astype("float64")), nodata=OUT_NODATA)
    sub_out = _write_tif(
        tmp_path / "ndvi_sub1000.tif",
        _ndvi(nir_dn.astype("float64") - 1000.0, red_dn.astype("float64") - 1000.0),
        nodata=OUT_NODATA,
    )
    item_p = _write_item(tmp_path / "es_v1_item.json", _es_v1_l2a_item(boa_applied=True, baseline="05.09"))

    ok_res = _run_index(raw_out, red_p, nir_p, item_p)
    assert ok_res.status == "pass"
    assert ok_res.evidence["calibration"]["red"] == {"scale": 0.0001, "offset": 0.0}

    bad_res = _run_index(sub_out, red_p, nir_p, item_p)
    assert bad_res.status == "fail"
    assert bad_res.evidence.get("matches_offset_subtracted_index") is True


def test_float_reflectance_sources_are_taken_as_delivered(tmp_path):
    red_refl, nir_refl = _make_reflectance_pair()
    red_p = _write_tif(tmp_path / "red_refl.tif", red_refl.astype("float32"), nodata=-9999.0)
    nir_p = _write_tif(tmp_path / "nir_refl.tif", nir_refl.astype("float32"), nodata=-9999.0)
    ok_out = _write_tif(tmp_path / "ndvi.tif", _ndvi(nir_refl.astype("float32").astype("float64"), red_refl.astype("float32").astype("float64")), nodata=OUT_NODATA)
    item_p = _write_item(tmp_path / "pc_item.json", _pc_item("05.10"))

    res = _run_index(ok_out, red_p, nir_p, item_p)
    assert res.status == "pass"
    assert res.evidence["source_decodes"]["red"]["source_decode"] == "as-delivered"
    assert res.evidence["source_decodes"]["nir"]["source_decode"] == "as-delivered"


def test_integer_header_disagreeing_with_stac_is_not_run(tmp_path):
    red_refl, nir_refl = _make_reflectance_pair()
    red_dn = np.round(red_refl * 10000.0 + 1000.0).astype("uint16")
    nir_dn = np.round(nir_refl * 10000.0 + 1000.0).astype("uint16")

    # Header claims scale=0.0001, offset=0.0 while PC baseline 05.10 resolves to offset=-0.1 -> not-run
    red_p = _write_tif(tmp_path / "red.tif", red_dn, nodata=0, scale=0.0001, offset=0.0)
    nir_p = _write_tif(tmp_path / "nir.tif", nir_dn, nodata=0, scale=0.0001, offset=0.0)
    ok_out = _write_tif(tmp_path / "ndvi.tif", _ndvi(nir_refl, red_refl), nodata=OUT_NODATA)
    item_p = _write_item(tmp_path / "pc_item.json", _pc_item("05.10"))

    res = _run_index(ok_out, red_p, nir_p, item_p)
    assert res.status == "not-run"
    assert "Conflicting" in res.message


@pytest.mark.parametrize("case", ["missing_baseline", "conflicting_baseline_and_offset"])
def test_unresolvable_stac_item_returns_not_run(tmp_path, case):
    red_refl, nir_refl = _make_reflectance_pair()
    red_dn = np.round(red_refl * 10000.0 + 1000.0).astype("uint16")
    nir_dn = np.round(nir_refl * 10000.0 + 1000.0).astype("uint16")
    red_p = _write_tif(tmp_path / "red.tif", red_dn, nodata=0)
    nir_p = _write_tif(tmp_path / "nir.tif", nir_dn, nodata=0)
    out_p = _write_tif(tmp_path / "ndvi.tif", _ndvi(nir_refl, red_refl), nodata=OUT_NODATA)

    item = _pc_item("05.10")
    if case == "missing_baseline":
        item["properties"].pop("s2:processing_baseline")
    else:
        item["properties"]["s2:processing_baseline"] = "03.01"
        item["assets"]["B04"]["raster:bands"] = [{"scale": 0.0001, "offset": -0.1}]
        item["assets"]["B08"]["raster:bands"] = [{"scale": 0.0001, "offset": -0.1}]
    item_p = _write_item(tmp_path / f"{case}.json", item)

    res = _run_index(out_p, red_p, nir_p, item_p)
    assert res.status == "not-run"


def test_missing_or_ambiguous_asset_returns_not_run_naming_band_asset(tmp_path):
    red_refl, nir_refl = _make_reflectance_pair()
    red_dn = np.round(red_refl * 10000.0 + 1000.0).astype("uint16")
    nir_dn = np.round(nir_refl * 10000.0 + 1000.0).astype("uint16")
    red_p = _write_tif(tmp_path / "red.tif", red_dn, nodata=0)
    nir_p = _write_tif(tmp_path / "nir.tif", nir_dn, nodata=0)
    ok_out = _write_tif(
        tmp_path / "ndvi.tif",
        _ndvi((nir_dn.astype("float64") - 1000.0) / 10000.0, (red_dn.astype("float64") - 1000.0) / 10000.0),
        nodata=OUT_NODATA,
    )

    # Missing NIR asset (only B04 and B8A present, no B08/nir)
    missing_item = _write_item(
        tmp_path / "missing_nir.json",
        _pc_item(
            "05.10",
            assets={
                "B04": {"href": "B04.tif", "type": "image/tiff; application=geotiff"},
                "B8A": {"href": "B8A.tif", "type": "image/tiff; application=geotiff"},
            },
        ),
    )
    res_missing = _run_index(ok_out, red_p, nir_p, missing_item)
    assert res_missing.status == "not-run"
    assert "--band-asset" in res_missing.message

    # Explicit override nir=B8A resolves cleanly and passes!
    res_override = _run_index(ok_out, red_p, nir_p, missing_item, band_assets={"nir": "B8A"})
    assert res_override.status == "pass"
    assert res_override.evidence["stac_assets"] == {"red": "B04", "nir": "B8A"}

    # Explicit override pointing to a nonexistent asset -> not-run naming --band-asset
    res_bad_override = _run_index(ok_out, red_p, nir_p, missing_item, band_assets={"nir": "NOPE"})
    assert res_bad_override.status == "not-run"
    assert "--band-asset" in res_bad_override.message

    # Ambiguous item containing BOTH B04 and red -> not-run naming --band-asset
    ambig_item = _write_item(
        tmp_path / "ambig.json",
        _pc_item(
            "05.10",
            assets={
                "B04": {"href": "B04.tif", "type": "image/tiff; application=geotiff"},
                "red": {"href": "red.tif", "type": "image/tiff; application=geotiff"},
                "B08": {"href": "B08.tif", "type": "image/tiff; application=geotiff"},
            },
        ),
    )
    res_ambig = _run_index(ok_out, red_p, nir_p, ambig_item)
    assert res_ambig.status == "not-run"
    assert "--band-asset" in res_ambig.message

    # Disambiguating with band_assets={"red": "B04"} passes
    assert _run_index(ok_out, red_p, nir_p, ambig_item, band_assets={"red": "B04"}).status == "pass"


def test_dnbr_pre_and_post_roles_map_to_s2_assets(tmp_path):
    red_refl, nir_refl = _make_reflectance_pair(shape=(32, 32), seed=11)
    swir2_pre = np.clip(red_refl * 1.4, 0.02, 0.30)
    swir2_post = np.clip(red_refl * 2.2, 0.05, 0.45)
    nir_post = np.clip(nir_refl * 0.7, 0.10, 0.40)

    def _to_dn(r):
        return np.round(r * 10000.0 + 1000.0).astype("uint16")

    p_pre_nir = _write_tif(tmp_path / "pre_nir.tif", _to_dn(nir_refl), nodata=0)
    p_pre_swir2 = _write_tif(tmp_path / "pre_swir2.tif", _to_dn(swir2_pre), nodata=0)
    p_post_nir = _write_tif(tmp_path / "post_nir.tif", _to_dn(nir_post), nodata=0)
    p_post_swir2 = _write_tif(tmp_path / "post_swir2.tif", _to_dn(swir2_post), nodata=0)

    def _phys(p):
        with rasterio.open(p) as src:
            return (src.read(1).astype("float64") - 1000.0) / 10000.0

    pre_nbr = (_phys(p_pre_nir) - _phys(p_pre_swir2)) / (_phys(p_pre_nir) + _phys(p_pre_swir2))
    post_nbr = (_phys(p_post_nir) - _phys(p_post_swir2)) / (_phys(p_post_nir) + _phys(p_post_swir2))
    dnbr_out = _write_tif(tmp_path / "dnbr.tif", (pre_nbr - post_nbr).astype("float32"), nodata=OUT_NODATA)

    item_p = _write_item(
        tmp_path / "dnbr_item.json",
        _pc_item(
            "05.10",
            assets={
                "B08": {"href": "B08.tif", "type": "image/tiff; application=geotiff"},
                "B12": {"href": "B12.tif", "type": "image/tiff; application=geotiff"},
            },
        ),
    )
    results = run_checks(
        [inspect_dataset(str(dnbr_out))],
        index_formula="dnbr",
        index_bands={
            "pre_nir": inspect_dataset(str(p_pre_nir)),
            "pre_swir2": inspect_dataset(str(p_pre_swir2)),
            "post_nir": inspect_dataset(str(p_post_nir)),
            "post_swir2": inspect_dataset(str(p_post_swir2)),
        },
        stac_item=inspect_dataset(str(item_p)),
    )
    idx = next(c for c in results if c.id == "rs.index_formula")
    assert idx.status == "pass"
    assert idx.evidence["stac_assets"] == {
        "pre_nir": "B08",
        "pre_swir2": "B12",
        "post_nir": "B08",
        "post_swir2": "B12",
    }
    assert not any(c.id == "rs.scale_applied_once" for c in results)


@needs_mcp
def test_cli_mcp_and_project_plumbing_for_stac_item_and_band_assets(tmp_path, capsys):
    red_refl, nir_refl = _make_reflectance_pair(shape=(32, 32), seed=99)
    red_dn = np.round(red_refl * 10000.0 + 1000.0).astype("uint16")
    nir_dn = np.round(nir_refl * 10000.0 + 1000.0).astype("uint16")

    red_p = _write_tif(tmp_path / "red.tif", red_dn, nodata=0)
    nir_p = _write_tif(tmp_path / "nir.tif", nir_dn, nodata=0)
    ok_out = _write_tif(
        tmp_path / "ndvi.tif",
        _ndvi((nir_dn.astype("float64") - 1000.0) / 10000.0, (red_dn.astype("float64") - 1000.0) / 10000.0),
        nodata=OUT_NODATA,
    )
    item_p = _write_item(
        tmp_path / "pc_b8a.json",
        _pc_item(
            "05.10",
            assets={
                "B04": {"href": "B04.tif", "type": "image/tiff; application=geotiff"},
                "B8A": {"href": "B8A.tif", "type": "image/tiff; application=geotiff"},
            },
        ),
    )

    # 1. CLI
    rc = cli_main([
        "check", str(ok_out),
        "--index-formula", "ndvi",
        "--band", f"red={red_p}",
        "--band", f"nir={nir_p}",
        "--stac-item", str(item_p),
        "--band-asset", "nir=B8A",
        "--format", "json",
    ])
    assert rc == 0
    cli_rep = json.loads(capsys.readouterr().out)
    cli_check = next(c for c in cli_rep["checks"] if c["id"] == "rs.index_formula")
    assert cli_check["status"] == "pass"
    assert cli_check["evidence"]["stac_assets"] == {"red": "B04", "nir": "B8A"}
    assert cli_rep["parameters"]["band_assets"] == {"nir": "B8A"}
    assert not any(c["id"] == "rs.scale_applied_once" for c in cli_rep["checks"])

    # 2. MCP parity
    payload = asyncio.run(
        mcp.call_tool(
            "run_checks",
            {
                "paths": [str(ok_out)],
                "index_formula": "ndvi",
                "bands": {"red": str(red_p), "nir": str(nir_p)},
                "stac_item": str(item_p),
                "band_assets": {"nir": "B8A"},
            },
        )
    ).structured_content
    mcp_rep = payload["report"]
    mcp_check = next(c for c in mcp_rep["checks"] if c["id"] == "rs.index_formula")
    assert mcp_check["status"] == "pass"
    assert mcp_check["evidence"]["stac_assets"] == {"red": "B04", "nir": "B8A"}
    assert mcp_rep["parameters"]["band_assets"] == {"nir": "B8A"}

    # 3. terraproof.toml project verification with band_assets
    toml_path = tmp_path / "terraproof.toml"
    toml_path.write_text(
        'schema = "terraproof.project/1"\n\n'
        '[[deliverables]]\n'
        'name = "ndvi"\n'
        'outputs = ["ndvi.tif"]\n'
        'checks = ["rs.index_formula"]\n'
        'index_formula = "ndvi"\n'
        'stac_item = "pc_b8a.json"\n'
        'bands = { red = "red.tif", nir = "nir.tif" }\n'
        'band_assets = { nir = "B8A" }\n',
        encoding="utf-8",
    )
    verified = project.verify(str(toml_path))
    assert verified["exit_code"] == 0
    assert verified["deliverables"][0]["status"] == "verified"

"""Synthetic tests for STAC-driven Landsat Collection 2 Level-2 decoding in rs.index_formula."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from terraproof.checks import run_checks
from terraproof.checks.index_formula import check_index_formula
from terraproof.cli import main as cli_main
from terraproof.inspect import inspect_dataset

GRID = from_origin(500000, 5000000, 30, 30)
L2_SCALE = 2.75e-05
L2_OFFSET = -0.2


def _write_tif(
    path: Path,
    arr: np.ndarray,
    *,
    nodata=None,
    scale: float = 1.0,
    offset: float = 0.0,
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
        if min(arr.shape) >= 8:
            dst.build_overviews([2], rasterio.enums.Resampling.average)
    return path


def _write_item(path: Path, item: dict) -> Path:
    path.write_text(json.dumps(item), encoding="utf-8")
    return path


def _landsat_pc_item(
    *,
    item_id: str = "LC09_L2SP_176039_20240615_02_T1",
    collection: str | None = "landsat-c2-l2",
    drop_assets: tuple[str, ...] = (),
) -> dict:
    sr_rb = [{"scale": L2_SCALE, "offset": L2_OFFSET, "nodata": 0}]
    assets = {
        "red": {"href": "SR_B4.TIF", "type": "image/tiff; application=geotiff", "raster:bands": sr_rb},
        "nir08": {"href": "SR_B5.TIF", "type": "image/tiff; application=geotiff", "raster:bands": sr_rb},
        "green": {"href": "SR_B3.TIF", "type": "image/tiff; application=geotiff", "raster:bands": sr_rb},
        "blue": {"href": "SR_B2.TIF", "type": "image/tiff; application=geotiff", "raster:bands": sr_rb},
        "swir16": {"href": "SR_B6.TIF", "type": "image/tiff; application=geotiff", "raster:bands": sr_rb},
        "swir22": {"href": "SR_B7.TIF", "type": "image/tiff; application=geotiff", "raster:bands": sr_rb},
        "lwir11": {
            "href": "ST_B10.TIF",
            "type": "image/tiff; application=geotiff",
            "raster:bands": [{"scale": 0.00341802, "offset": 149.0, "nodata": 0}],
        },
        "qa_pixel": {"href": "QA_PIXEL.TIF", "type": "image/tiff; application=geotiff"},
    }
    for key in drop_assets:
        assets.pop(key, None)
    item: dict = {
        "type": "Feature",
        "stac_version": "1.0.0",
        "id": item_id,
        "geometry": {"type": "Polygon", "coordinates": [[[30, 30], [31, 30], [31, 31], [30, 31], [30, 30]]]},
        "bbox": [30, 30, 31, 31],
        "properties": {"datetime": "2024-06-15T08:30:00Z"},
        "links": [],
        "assets": assets,
    }
    if collection is not None:
        item["collection"] = collection
    return item


def _to_l2_dn(refl: np.ndarray, *, corner_zero: bool = True) -> np.ndarray:
    dn = np.round((refl + 0.2) / L2_SCALE).astype("uint16")
    if corner_zero:
        dn[:4, :4] = 0
    return dn


def _normalized_index(a: np.ndarray, b: np.ndarray, valid: np.ndarray) -> np.ndarray:
    out = np.full(a.shape, np.nan, dtype="float32")
    den = a + b
    ok = valid & (np.abs(den) > 1e-12)
    out[ok] = ((a[ok] - b[ok]) / den[ok]).astype("float32")
    return out


def _make_ndvi_fixture(tmp_path: Path):
    rng = np.random.default_rng(17)
    red_refl = rng.uniform(0.03, 0.14, size=(64, 64)).astype("float64")
    nir_refl = rng.uniform(0.24, 0.46, size=(64, 64)).astype("float64")
    red_dn = _to_l2_dn(red_refl, corner_zero=True)
    nir_dn = _to_l2_dn(nir_refl, corner_zero=True)
    valid = (red_dn != 0) & (nir_dn != 0)

    red_phys = red_dn.astype("float64") * L2_SCALE + L2_OFFSET
    nir_phys = nir_dn.astype("float64") * L2_SCALE + L2_OFFSET

    red_p = _write_tif(tmp_path / "red.tif", red_dn, nodata=0)
    nir_p = _write_tif(tmp_path / "nir.tif", nir_dn, nodata=0)
    ok_out = _write_tif(tmp_path / "ndvi_correct.tif", _normalized_index(nir_phys, red_phys, valid), nodata=np.nan)
    raw_out = _write_tif(
        tmp_path / "ndvi_rawdn.tif",
        _normalized_index(nir_dn.astype("float64"), red_dn.astype("float64"), valid),
        nodata=np.nan,
    )
    div10k_out = _write_tif(
        tmp_path / "ndvi_div10000.tif",
        _normalized_index(nir_dn.astype("float64") / 10000.0, red_dn.astype("float64") / 10000.0, valid),
        nodata=np.nan,
    )
    return red_p, nir_p, ok_out, raw_out, div10k_out


def _run(out_p: Path, bands: dict[str, Path], item_p: Path | None, *, formula: str = "ndvi", band_assets: dict | None = None):
    res = check_index_formula(
        inspect_dataset(str(out_p)),
        formula,
        None,
        None,
        {role: inspect_dataset(str(path)) for role, path in bands.items()},
        stac_item=inspect_dataset(str(item_p)) if item_p else None,
        band_assets=band_assets,
    )
    assert len(res) == 1
    return res[0]


def test_landsat_c2_l2_ndvi_correct_raw_div10000_and_without_item(tmp_path):
    red_p, nir_p, ok_out, raw_out, div10k_out = _make_ndvi_fixture(tmp_path)
    item_p = _write_item(tmp_path / "landsat_item.json", _landsat_pc_item())
    bands = {"red": red_p, "nir": nir_p}

    # 1. Correct NDVI with --stac-item, no --band-asset -> pass, stac_assets = {red: red, nir: nir08}
    ok_res = _run(ok_out, bands, item_p)
    assert ok_res.status == "pass"
    assert ok_res.evidence["stac_assets"] == {"red": "red", "nir": "nir08"}
    assert ok_res.evidence["source_decode_verified"] is True
    assert ok_res.evidence["calibration"]["red"] == {"scale": L2_SCALE, "offset": L2_OFFSET}
    assert ok_res.evidence["calibration"]["nir"] == {"scale": L2_SCALE, "offset": L2_OFFSET}

    # 2. Raw-DN NDVI with --stac-item, no --band-asset -> fail, matches_raw_dn_index=True, no "BOA offset"
    raw_res = _run(raw_out, bands, item_p)
    assert raw_res.status == "fail"
    assert raw_res.evidence.get("matches_raw_dn_index") is True
    assert "boa offset" not in raw_res.message.lower()
    assert "scale/offset" in raw_res.message.lower()
    assert raw_res.evidence["stac_assets"] == {"red": "red", "nir": "nir08"}

    # 3. NDVI from DN / 10000 (mathematically identical to raw DN) -> fail, no "BOA offset"
    div10k_res = _run(div10k_out, bands, item_p)
    assert div10k_res.status == "fail"
    assert div10k_res.evidence.get("matches_raw_dn_index") is True
    assert "boa offset" not in div10k_res.message.lower()

    # 4. Matching integer arithmetic without a verified decode requires review.
    no_stac_raw = _run(raw_out, bands, None)
    assert no_stac_raw.status == "warn"
    assert no_stac_raw.evidence["source_decode_verified"] is False
    assert "calibrated" not in no_stac_raw.message.lower()
    assert "not verified" in no_stac_raw.message.lower()

    no_stac_ok = _run(ok_out, bands, None)
    assert no_stac_ok.status == "warn"
    assert no_stac_ok.evidence["source_decode_verified"] is False
    assert no_stac_ok.evidence["mismatched_cells"] > 0


@pytest.mark.parametrize(
    "item_id",
    [
        "LC09_L2SP_176039_20240615_02_T1",
        "LC08_L2SP_176039_20230701_02_T1",
        "LE07_L2SP_176039_20150501_02_T1",
        "LT05_L2SR_176039_20100501_02_T1",
    ],
)
def test_landsat_identified_only_by_id_pattern_without_collection(tmp_path, item_id):
    red_p, nir_p, ok_out, raw_out, _ = _make_ndvi_fixture(tmp_path)
    item_p = _write_item(tmp_path / f"{item_id}.json", _landsat_pc_item(item_id=item_id, collection=None))
    bands = {"red": red_p, "nir": nir_p}

    ok_res = _run(ok_out, bands, item_p)
    assert ok_res.status == "pass"
    assert ok_res.evidence["stac_assets"] == {"red": "red", "nir": "nir08"}

    raw_res = _run(raw_out, bands, item_p)
    assert raw_res.status == "fail"
    assert raw_res.evidence.get("matches_raw_dn_index") is True
    assert "boa offset" not in raw_res.message.lower()


def test_landsat_missing_nir08_and_band_asset_override(tmp_path, capsys):
    red_p, nir_p, ok_out, _, _ = _make_ndvi_fixture(tmp_path)
    missing_item = _write_item(
        tmp_path / "landsat_no_nir08.json",
        _landsat_pc_item(drop_assets=("nir08",)),
    )
    bands = {"red": red_p, "nir": nir_p}

    # Missing nir08 -> not-run naming --band-asset
    missing_res = _run(ok_out, bands, missing_item)
    assert missing_res.status == "not-run"
    assert "--band-asset" in missing_res.message

    # --band-asset nir=swir16 override resolves nir to swir16 and passes (including via CLI)
    override_res = _run(ok_out, bands, missing_item, band_assets={"nir": "swir16"})
    assert override_res.status == "pass"
    assert override_res.evidence["stac_assets"] == {"red": "red", "nir": "swir16"}

    rc = cli_main([
        "check", str(ok_out),
        "--index-formula", "ndvi",
        "--band", f"red={red_p}",
        "--band", f"nir={nir_p}",
        "--stac-item", str(missing_item),
        "--band-asset", "nir=swir16",
        "--format", "json",
    ])
    assert rc == 0
    rep = json.loads(capsys.readouterr().out)
    chk = next(c for c in rep["checks"] if c["id"] == "rs.index_formula")
    assert chk["status"] == "pass"
    assert chk["evidence"]["stac_assets"] == {"red": "red", "nir": "swir16"}


def test_landsat_mndwi_ndwi_and_dnbr_role_mappings(tmp_path):
    rng = np.random.default_rng(29)
    green_dn = _to_l2_dn(rng.uniform(0.05, 0.18, size=(32, 32)))
    swir1_dn = _to_l2_dn(rng.uniform(0.10, 0.30, size=(32, 32)))
    nir_dn = _to_l2_dn(rng.uniform(0.22, 0.44, size=(32, 32)))
    swir2_dn = _to_l2_dn(rng.uniform(0.08, 0.25, size=(32, 32)))
    valid = (green_dn != 0) & (swir1_dn != 0) & (nir_dn != 0) & (swir2_dn != 0)

    green_p = _write_tif(tmp_path / "green.tif", green_dn, nodata=0)
    swir1_p = _write_tif(tmp_path / "swir1.tif", swir1_dn, nodata=0)
    nir_p = _write_tif(tmp_path / "nir.tif", nir_dn, nodata=0)
    swir2_p = _write_tif(tmp_path / "swir2.tif", swir2_dn, nodata=0)

    green_phys = green_dn.astype("float64") * L2_SCALE + L2_OFFSET
    swir1_phys = swir1_dn.astype("float64") * L2_SCALE + L2_OFFSET
    nir_phys = nir_dn.astype("float64") * L2_SCALE + L2_OFFSET
    swir2_phys = swir2_dn.astype("float64") * L2_SCALE + L2_OFFSET

    mndwi_out = _write_tif(tmp_path / "mndwi.tif", _normalized_index(green_phys, swir1_phys, valid), nodata=np.nan)
    ndwi_out = _write_tif(tmp_path / "ndwi.tif", _normalized_index(green_phys, nir_phys, valid), nodata=np.nan)
    pre_nbr = _normalized_index(nir_phys, swir2_phys, valid).astype("float64")
    post_nbr = _normalized_index(nir_phys * 0.75 + 0.0, swir2_phys * 1.15, valid).astype("float64")
    post_nir_dn = _to_l2_dn(np.clip(nir_phys * 0.75, 0.02, 0.6))
    post_swir2_dn = _to_l2_dn(np.clip(swir2_phys * 1.15, 0.02, 0.6))
    post_nir_p = _write_tif(tmp_path / "post_nir.tif", post_nir_dn, nodata=0)
    post_swir2_p = _write_tif(tmp_path / "post_swir2.tif", post_swir2_dn, nodata=0)
    post_valid = valid & (post_nir_dn != 0) & (post_swir2_dn != 0)
    post_nbr_exact = _normalized_index(
        post_nir_dn.astype("float64") * L2_SCALE + L2_OFFSET,
        post_swir2_dn.astype("float64") * L2_SCALE + L2_OFFSET,
        post_valid,
    ).astype("float64")
    dnbr_arr = np.where(post_valid, pre_nbr - post_nbr_exact, np.nan).astype("float32")
    dnbr_out = _write_tif(tmp_path / "dnbr.tif", dnbr_arr, nodata=np.nan)

    item_p = _write_item(tmp_path / "landsat.json", _landsat_pc_item())

    mndwi_res = _run(mndwi_out, {"green": green_p, "swir1": swir1_p}, item_p, formula="mndwi")
    assert mndwi_res.status == "pass"
    assert mndwi_res.evidence["stac_assets"] == {"green": "green", "swir1": "swir16"}

    ndwi_res = _run(ndwi_out, {"green": green_p, "nir": nir_p}, item_p, formula="ndwi")
    assert ndwi_res.status == "pass"
    assert ndwi_res.evidence["stac_assets"] == {"green": "green", "nir": "nir08"}

    dnbr_results = run_checks(
        [inspect_dataset(str(dnbr_out))],
        index_formula="dnbr",
        index_bands={
            "pre_nir": inspect_dataset(str(nir_p)),
            "pre_swir2": inspect_dataset(str(swir2_p)),
            "post_nir": inspect_dataset(str(post_nir_p)),
            "post_swir2": inspect_dataset(str(post_swir2_p)),
        },
        stac_item=inspect_dataset(str(item_p)),
    )
    dnbr_res = next(c for c in dnbr_results if c.id == "rs.index_formula")
    assert dnbr_res.status == "pass"
    assert dnbr_res.evidence["stac_assets"] == {
        "pre_nir": "nir08",
        "pre_swir2": "swir22",
        "post_nir": "nir08",
        "post_swir2": "swir22",
    }


@pytest.mark.parametrize("full_scan", [False, True])
def test_landsat_unmasked_fill_named_without_sentinel2_wording(tmp_path, full_scan):
    """DN 0 fill decoded to -0.2 (reflectance) or to NDVI 0 fails, and the message names the cause."""
    red_p, nir_p, _, _, _ = _make_ndvi_fixture(tmp_path)
    item_p = _write_item(tmp_path / "landsat_item.json", _landsat_pc_item())
    with rasterio.open(red_p) as src:
        red_dn = src.read(1)
    with rasterio.open(nir_p) as src:
        nir_dn = src.read(1)
    red_phys = red_dn.astype("float64") * L2_SCALE + L2_OFFSET
    nir_phys = nir_dn.astype("float64") * L2_SCALE + L2_OFFSET
    fill = (red_dn == 0) | (nir_dn == 0)
    fill_cells = int(fill.sum())

    # NDVI decoded correctly but with fill left unmasked (fill -> -0.2 in both bands -> NDVI 0).
    ndvi_unmasked = _normalized_index(nir_phys, red_phys, np.ones(red_dn.shape, dtype=bool))
    ndvi_p = _write_tif(tmp_path / "ndvi_fill.tif", ndvi_unmasked, nodata=np.nan)
    ndvi_res = _run(ndvi_p, {"red": red_p, "nir": nir_p}, item_p)
    assert ndvi_res.status == "fail"
    assert ndvi_res.evidence["mismatched_cells"] == 0
    assert ndvi_res.evidence["unsupported_output_cells"] == fill_cells
    # Third review: the fault is in the delivered output, and the message says so.
    assert f"the delivered NDVI holds values in {fill_cells} cell(s)" in ndvi_res.message
    assert "Those output cells must be nodata" in ndvi_res.message
    assert "matches calibrated" in ndvi_res.message
    assert "DN 0" in ndvi_res.message
    assert "matches_raw_dn_index" not in ndvi_res.evidence

    # Reflectance with fill decoded to -0.2.
    refl_p = _write_tif(tmp_path / f"red_refl_fill_{full_scan}.tif", red_phys.astype("float32"), nodata=np.nan)
    results = run_checks(
        [inspect_dataset(str(refl_p))],
        reference_input=inspect_dataset(str(red_p)),
        stac_item=inspect_dataset(str(item_p)),
        stac_asset="red",
        processing_full_scan=full_scan,
    )
    refl_res = next(c for c in results if c.id == "rs.scale_applied_once")
    assert refl_res.status == "fail"
    assert refl_res.evidence["unmasked_dn_zero_pixels"] == int((red_dn == 0).sum())
    assert "Sentinel-2" not in refl_res.message
    assert "DN 0" in refl_res.message


def test_unsupported_cells_alone_are_not_diagnosed_as_an_offset_mistake(tmp_path):
    # Fifth review: with every compared cell matching, a raw-DN hypothesis could still "match" (equal red and
    # NIR give NDVI 0 either way) and the message named an offset mistake that was not there.
    dn = np.full((64, 64), 12000, dtype="uint16")
    dn[0, 0] = 0  # fill
    red_p, nir_p = _write_tif(tmp_path / "red.tif", dn, nodata=0), _write_tif(tmp_path / "nir.tif", dn, nodata=0)
    out_p = _write_tif(tmp_path / "ndvi.tif", np.zeros((64, 64), dtype="float32"), nodata=np.nan)  # 0 on the fill too
    res = _run(out_p, {"red": red_p, "nir": nir_p}, _write_item(tmp_path / "landsat_item.json", _landsat_pc_item()))
    assert res.status == "fail" and res.evidence["mismatched_cells"] == 0
    assert "matches_raw_dn_index" not in res.evidence and "raw_dn_index_match_fraction" not in res.evidence
    assert "holds values in 1 cell(s) where a source band is nodata" in res.message


def test_landsat_float_sources_conflicting_header_and_unknown_item_unchanged(tmp_path):
    rng = np.random.default_rng(41)
    red_refl = rng.uniform(0.03, 0.14, size=(32, 32)).astype("float32")
    nir_refl = rng.uniform(0.24, 0.46, size=(32, 32)).astype("float32")
    valid = np.ones((32, 32), dtype=bool)
    item_p = _write_item(tmp_path / "landsat.json", _landsat_pc_item())

    # Float reflectance sources taken as delivered
    red_f = _write_tif(tmp_path / "red_f.tif", red_refl, nodata=np.nan)
    nir_f = _write_tif(tmp_path / "nir_f.tif", nir_refl, nodata=np.nan)
    out_f = _write_tif(tmp_path / "ndvi_f.tif", _normalized_index(nir_refl.astype("float64"), red_refl.astype("float64"), valid), nodata=np.nan)
    res_f = _run(out_f, {"red": red_f, "nir": nir_f}, item_p)
    assert res_f.status == "pass"
    assert res_f.evidence["source_decodes"]["red"]["source_decode"] == "as-delivered"
    assert res_f.evidence["source_decodes"]["nir"]["source_decode"] == "as-delivered"

    # Conflicting integer header -> not-run
    red_dn = _to_l2_dn(red_refl.astype("float64"))
    nir_dn = _to_l2_dn(nir_refl.astype("float64"))
    red_bad_hdr = _write_tif(tmp_path / "red_bad_hdr.tif", red_dn, nodata=0, scale=0.0001, offset=0.0)
    nir_bad_hdr = _write_tif(tmp_path / "nir_bad_hdr.tif", nir_dn, nodata=0, scale=0.0001, offset=0.0)
    res_hdr = _run(out_f, {"red": red_bad_hdr, "nir": nir_bad_hdr}, item_p)
    assert res_hdr.status == "not-run"
    assert "Conflicting" in res_hdr.message

    # Non-Landsat, non-Sentinel-2 Item with disagreeing asset scales still returns not-run without --band-asset
    other_item = _write_item(
        tmp_path / "generic_item.json",
        _landsat_pc_item(item_id="CUSTOM_SENSOR_20240615", collection="custom-optical"),
    )
    red_p, nir_p, ok_out, raw_out, _ = _make_ndvi_fixture(tmp_path)
    res_other = _run(ok_out, {"red": red_p, "nir": nir_p}, other_item)
    assert res_other.status == "not-run"
    assert "disagree on band scale" in res_other.message

    # And with explicit --band-asset on non-S2 Item, raw-DN fail still avoids "BOA offset"
    res_other_raw = _run(raw_out, {"red": red_p, "nir": nir_p}, other_item, band_assets={"red": "red", "nir": "nir08"})
    assert res_other_raw.status == "fail"
    assert res_other_raw.evidence.get("matches_raw_dn_index") is True
    assert "boa offset" not in res_other_raw.message.lower()

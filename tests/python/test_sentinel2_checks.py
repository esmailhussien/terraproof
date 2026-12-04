"""Synthetic tests for Sentinel-2 reflectance verification, SCL masking, and high-precision lint rules.

All fixtures are generated purely synthetically from Sentinel-2 L2A / STAC first principles.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from terraproof.cli import main as cli_main
from terraproof.inspect import inspect_dataset
from terraproof.lint import lint_notebook, lint_paths, lint_source, render_lint_markdown

try:  # optional [mcp] extra
    import anyio
    from mcp import Client

    from terraproof.mcp.server import mcp
except ImportError:
    mcp = None

needs_mcp = pytest.mark.skipif(mcp is None, reason="the mcp extra is not installed")

SIDE = 32
TRANSFORM = from_origin(500000.0, 3330000.0, 10.0, 10.0)


def _call_mcp(name: str, arguments: dict):
    async def _run():
        async with Client(mcp) as client:
            return await client.call_tool(name, arguments)

    return anyio.run(_run)


def _write_tif(path: Path, arr: np.ndarray, *, nodata=None, crs: str = "EPSG:32636", tiled: bool = False) -> Path:
    data = arr[np.newaxis, :, :] if arr.ndim == 2 else arr
    extra = {"tiled": True, "blockxsize": 256, "blockysize": 256} if tiled else {}
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=data.shape[1],
        width=data.shape[2],
        count=data.shape[0],
        dtype=str(data.dtype),
        crs=crs,
        transform=TRANSFORM,
        nodata=nodata,
        **extra,
    ) as dst:
        dst.write(data)
    return path


def _write_stac(path: Path, doc: dict) -> Path:
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return path


def _s2_stac_doc(
    *,
    item_id: str = "S2A_MSIL2A_20240601_TEST",
    collection: str = "sentinel-2-l2a",
    properties: dict | None = None,
    assets: dict | None = None,
    links: list[dict] | None = None,
    stac_version: str = "1.0.0",
) -> dict:
    return {
        "type": "Feature",
        "stac_version": stac_version,
        "id": item_id,
        "collection": collection,
        "bbox": [31.0, 30.0, 31.1, 30.1],
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[31.0, 30.0], [31.1, 30.0], [31.1, 30.1], [31.0, 30.1], [31.0, 30.0]]],
        },
        "properties": {"datetime": "2024-06-01T08:30:00Z", "proj:epsg": 32636, **(properties or {})},
        "assets": assets or {},
        "links": links or [],
    }


def _one(results, check_id: str):
    matches = [r for r in results if r.id == check_id]
    assert len(matches) == 1, f"expected 1 {check_id}, got {len(matches)}: {results}"
    return matches[0]


# ==============================================================================
# 1. STAC-driven Sentinel-2 reflectance verification (rs.scale_applied_once)
# ==============================================================================


@pytest.mark.parametrize("full_scan", [False, True])
def test_s2_earth_search_v1_real_shape_confirmed_by_pixels(tmp_path, evaluate, full_scan):
    """Real Earth Search v1 shape (earthsearch:boa_offset_applied=true + stale raster:bands offset=-0.1):
    boa_offset_applied=true is authoritative (expected offset 0), and >=1% valid DNs < 500 confirms removal."""
    dn = np.full((SIDE, SIDE), 2500, dtype="uint16")
    dn[:8, :] = 350   # 25% of pixels < 500 -> confirms +1000 offset was removed
    dn[8:12, :] = 750  # 12.5% in [500, 1000)
    dn[0, 0] = 0      # Sentinel-2 DN 0 nodata (excluded from valid DNs)
    raw_path = _write_tif(tmp_path / f"B04_es_confirmed_{full_scan}.tif", dn, nodata=0)

    item_path = _write_stac(
        tmp_path / f"es_v1_real_confirmed_{full_scan}.json",
        _s2_stac_doc(
            item_id="S2B_33UXP_20230115_0_L2A",
            collection="sentinel-2-l2a",
            properties={"s2:processing_baseline": "05.09", "earthsearch:boa_offset_applied": True},
            assets={"red": {"href": raw_path.name, "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}]}},
        ),
    )
    stac = inspect_dataset(str(item_path))
    ref = inspect_dataset(str(raw_path))

    # Correct: DN * 0.0001 with DN 0 masked -> PASS (with pixel confirmation stats recorded)
    good_arr = dn.astype("float32") * 0.0001
    good_arr[dn == 0] = np.nan
    good_out = _write_tif(tmp_path / f"es_good_{full_scan}.tif", good_arr, nodata=np.nan)
    res_good = _one(
        evaluate([str(good_out)], reference_input=ref, stac_item=stac, stac_asset="red", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    valid_n = SIDE * SIDE - 1
    below_500_n = 8 * SIDE - 1
    below_1000_n = 12 * SIDE - 1
    assert res_good.status == "pass"
    assert res_good.evidence["earthsearch_boa_offset_applied"] is True
    assert res_good.evidence["s2_processing_baseline"] == "05.09"
    assert res_good.evidence["stac_asset_offset"] == -0.1
    assert res_good.evidence["dn_valid_count"] == valid_n
    assert res_good.evidence["dn_below_500_count"] == below_500_n
    assert res_good.evidence["dn_below_500_fraction"] == pytest.approx(below_500_n / valid_n)
    assert res_good.evidence["dn_below_1000_count"] == below_1000_n
    assert res_good.evidence["dn_below_1000_fraction"] == pytest.approx(below_1000_n / valid_n)
    assert res_good.evidence["dn_median"] == 2500.0
    assert res_good.evidence["pixel_confirmed_offset_removed"] is True

    # Wrong: offset applied twice (-1000 DN subtracted again on real Earth Search v1 item) -> FAIL
    double_arr = (dn.astype("float32") - 1000.0) * 0.0001
    double_arr[dn == 0] = np.nan
    double_out = _write_tif(tmp_path / f"es_double_{full_scan}.tif", double_arr, nodata=np.nan)
    res_double = _one(
        evaluate([str(double_out)], reference_input=ref, stac_item=stac, stac_asset="red", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_double.status == "fail"
    assert "-0.1" in res_double.message
    assert res_double.evidence["matched_extra_boa_offset_fraction"] >= 0.99
    assert res_double.evidence["pixel_confirmed_offset_removed"] is True

    # Wrong: raw DN delivered undecoded -> FAIL
    raw_out = _write_tif(tmp_path / f"es_raw_{full_scan}.tif", dn.astype("float32"), nodata=0.0)
    res_raw = _one(
        evaluate([str(raw_out)], reference_input=ref, stac_item=stac, stac_asset="red", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_raw.status == "fail"
    assert res_raw.evidence["matched_raw_dn_fraction"] >= 0.99

    # Wrong: scale applied twice -> FAIL
    twice_arr = (dn.astype("float32") * 0.0001) * 0.0001
    twice_arr[dn == 0] = np.nan
    twice_out = _write_tif(tmp_path / f"es_twice_{full_scan}.tif", twice_arr, nodata=np.nan)
    res_twice = _one(
        evaluate([str(twice_out)], reference_input=ref, stac_item=stac, stac_asset="red", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_twice.status == "fail"
    assert res_twice.evidence["matched_twice_fraction"] >= 0.99


@pytest.mark.parametrize("full_scan", [False, True])
def test_s2_bright_desert_earth_search_v1_never_inverts_boa_flag(tmp_path, evaluate, full_scan):
    """Bright desert scene (all valid DNs >= 2000) with earthsearch:boa_offset_applied=true + stale
    raster:bands offset=-0.1: flag remains authoritative (expected offset 0), never inverted to -0.1."""
    rng = np.random.default_rng(42)
    dn = rng.integers(2000, 4600, size=(SIDE, SIDE), dtype=np.uint16)
    dn[0, 0] = 0  # DN 0 nodata
    raw_path = _write_tif(tmp_path / f"B04_desert_{full_scan}.tif", dn, nodata=0)

    item_path = _write_stac(
        tmp_path / f"es_v1_desert_{full_scan}.json",
        _s2_stac_doc(
            item_id="S2A_17TLJ_20190415_1_L2A",
            collection="sentinel-2-l2a",
            properties={
                "datetime": "2019-04-15T16:19:01Z",
                "s2:processing_baseline": "05.00",
                "earthsearch:boa_offset_applied": True,
            },
            assets={"red": {"href": raw_path.name, "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}]}},
        ),
    )
    stac = inspect_dataset(str(item_path))
    ref = inspect_dataset(str(raw_path))

    # Correct: DN * 0.0001 (expected offset 0 despite all DNs >= 2000) -> PASS
    good_arr = dn.astype("float32") * 0.0001
    good_arr[dn == 0] = np.nan
    good_out = _write_tif(tmp_path / f"desert_good_{full_scan}.tif", good_arr, nodata=np.nan)
    res_good = _one(
        evaluate([str(good_out)], reference_input=ref, stac_item=stac, stac_asset="red", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    expected_median = float(np.median(dn[dn != 0]))
    assert res_good.status == "pass"
    assert res_good.evidence["dn_valid_count"] == SIDE * SIDE - 1
    assert res_good.evidence["dn_below_500_fraction"] == 0.0
    assert res_good.evidence["dn_below_1000_fraction"] == 0.0
    assert res_good.evidence["dn_median"] == pytest.approx(expected_median)
    assert res_good.evidence["pixel_confirmed_offset_removed"] is False

    # Wrong: subtracting -1000 DN on bright desert Earth Search v1 item (double offset) -> FAIL
    double_arr = (dn.astype("float32") - 1000.0) * 0.0001
    double_arr[dn == 0] = np.nan
    double_out = _write_tif(tmp_path / f"desert_double_{full_scan}.tif", double_arr, nodata=np.nan)
    res_double = _one(
        evaluate([str(double_out)], reference_input=ref, stac_item=stac, stac_asset="red", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_double.status == "fail"
    assert "-0.1" in res_double.message
    assert res_double.evidence["matched_extra_boa_offset_fraction"] >= 0.99


@pytest.mark.parametrize("full_scan", [False, True])
def test_s2_dark_water_dn_700_to_999_without_boa_flag_keeps_minus_0_1_offset(tmp_path, evaluate, full_scan):
    """Dark water scene (DNs 700..999 from slight negative reflectance) with NO boa_offset_applied flag
    and baseline >= 04.00: offset -0.1 is STILL present in stored pixels and must be applied."""
    rng = np.random.default_rng(7)
    dn = rng.integers(700, 1000, size=(SIDE, SIDE), dtype=np.uint16)
    dn[0, 0] = 0  # DN 0 nodata
    raw_path = _write_tif(tmp_path / f"B04_water_{full_scan}.tif", dn, nodata=0)

    item_path = _write_stac(
        tmp_path / f"pc_water_{full_scan}.json",
        _s2_stac_doc(
            item_id="S2A_MSIL2A_20240601_WATER",
            collection="sentinel-2-l2a",
            properties={"s2:processing_baseline": "05.09"},
            assets={"B04": {"href": raw_path.name, "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}]}},
        ),
    )
    stac = inspect_dataset(str(item_path))
    ref = inspect_dataset(str(raw_path))

    # Correct: (DN - 1000) * 0.0001 -> PASS (negative water reflectance -0.03 .. -0.0001)
    good_arr = (dn.astype("float32") - 1000.0) * 0.0001
    good_arr[dn == 0] = np.nan
    good_out = _write_tif(tmp_path / f"water_good_{full_scan}.tif", good_arr, nodata=np.nan)
    res_good = _one(
        evaluate([str(good_out)], reference_input=ref, stac_item=stac, stac_asset="B04", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    expected_median = float(np.median(dn[dn != 0]))
    assert res_good.status == "pass"
    assert res_good.evidence["dn_below_500_fraction"] == 0.0
    assert res_good.evidence["dn_below_1000_fraction"] == 1.0
    assert res_good.evidence["dn_median"] == pytest.approx(expected_median)
    assert res_good.evidence["pixel_confirmed_offset_removed"] is False

    # Wrong: omitting -1000 offset (treating water DNs 700..999 as offset=0) -> FAIL
    omitted_arr = dn.astype("float32") * 0.0001
    omitted_arr[dn == 0] = np.nan
    omitted_out = _write_tif(tmp_path / f"water_omitted_{full_scan}.tif", omitted_arr, nodata=np.nan)
    res_omitted = _one(
        evaluate([str(omitted_out)], reference_input=ref, stac_item=stac, stac_asset="B04", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_omitted.status == "fail"
    assert "+0.1" in res_omitted.message
    assert res_omitted.evidence["matched_missing_boa_offset_fraction"] >= 0.99

    # Wrong: subtracting -1000 twice -> FAIL
    double_arr = (dn.astype("float32") - 2000.0) * 0.0001
    double_arr[dn == 0] = np.nan
    double_out = _write_tif(tmp_path / f"water_double_{full_scan}.tif", double_arr, nodata=np.nan)
    res_double = _one(
        evaluate([str(double_out)], reference_input=ref, stac_item=stac, stac_asset="B04", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_double.status == "fail"
    assert res_double.evidence["matched_extra_boa_offset_fraction"] >= 0.99


@pytest.mark.parametrize("full_scan", [False, True])
def test_s2_planetary_computer_post04_offset_required(tmp_path, evaluate, full_scan):
    """Planetary Computer post-04.00 scenes do NOT pre-apply BOA offset (-1000 DN / -0.1)."""
    dn = np.full((SIDE, SIDE), 3200, dtype="uint16")
    dn[2, 3] = 0
    raw_path = _write_tif(tmp_path / "B08.tif", dn, nodata=0)

    item_path = _write_stac(
        tmp_path / "pc_post04_item.json",
        _s2_stac_doc(
            collection="sentinel-2-l2a",
            properties={"s2:processing_baseline": "05.09"},
            assets={"B08": {"href": "B08.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}]}},
        ),
    )
    stac = inspect_dataset(str(item_path))
    ref = inspect_dataset(str(raw_path))

    # Correct: (DN - 1000) * 0.0001 -> PASS
    good_arr = (dn.astype("float32") - 1000.0) * 0.0001
    good_arr[dn == 0] = -9999.0
    good_out = _write_tif(tmp_path / f"pc_good_{full_scan}.tif", good_arr, nodata=-9999.0)
    res_good = _one(
        evaluate([str(good_out)], reference_input=ref, stac_item=stac, processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_good.status == "pass"

    # Wrong: forgot -1000 offset -> FAIL (missing baseline-04.00 BOA offset)
    missing_arr = dn.astype("float32") * 0.0001
    missing_arr[dn == 0] = -9999.0
    missing_out = _write_tif(tmp_path / f"pc_missing_{full_scan}.tif", missing_arr, nodata=-9999.0)
    res_missing = _one(
        evaluate([str(missing_out)], reference_input=ref, stac_item=stac, processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_missing.status == "fail"
    assert "+0.1" in res_missing.message
    assert res_missing.evidence["matched_missing_boa_offset_fraction"] >= 0.99

    # Wrong: subtracted -1000 twice -> FAIL
    double_arr = (dn.astype("float32") - 2000.0) * 0.0001
    double_arr[dn == 0] = -9999.0
    double_out = _write_tif(tmp_path / f"pc_double_{full_scan}.tif", double_arr, nodata=-9999.0)
    res_double = _one(
        evaluate([str(double_out)], reference_input=ref, stac_item=stac, processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_double.status == "fail"
    assert res_double.evidence["matched_extra_boa_offset_fraction"] >= 0.99


def test_s2_pre04_baseline_and_stac_1_1_bands(tmp_path, evaluate):
    """Pre-04.00 baseline expects offset 0; STAC 1.1 asset `bands` (raster:scale/raster:offset) works."""
    dn = np.full((SIDE, SIDE), 1800, dtype="uint16")
    raw_path = _write_tif(tmp_path / "B03.tif", dn, nodata=0)

    item_path = _write_stac(
        tmp_path / "pre04_stac11.json",
        _s2_stac_doc(
            stac_version="1.1.0",
            collection="sentinel-2-l2a",
            properties={"datetime": "2021-07-01T10:00:00Z", "s2:processing_baseline": "03.01"},
            assets={"green": {"href": "B03.tif", "bands": [{"raster:scale": 0.0001, "raster:offset": 0.0, "nodata": 0}]}},
        ),
    )
    stac = inspect_dataset(str(item_path))
    ref = inspect_dataset(str(raw_path))

    good_out = _write_tif(tmp_path / "pre04_good.tif", dn.astype("float32") * 0.0001, nodata=-9999.0)
    bad_out = _write_tif(tmp_path / "pre04_bad.tif", (dn.astype("float32") - 1000.0) * 0.0001, nodata=-9999.0)

    assert _one(evaluate([str(good_out)], reference_input=ref, stac_item=stac, stac_asset="green")[0], "rs.scale_applied_once").status == "pass"
    assert _one(evaluate([str(bad_out)], reference_input=ref, stac_item=stac, stac_asset="green")[0], "rs.scale_applied_once").status == "fail"


@pytest.mark.parametrize("full_scan", [False, True])
def test_s2_dn_zero_must_remain_nodata_even_without_tiff_nodata_tag(tmp_path, evaluate, full_scan):
    """DN 0 in Sentinel-2 uint16 bands must become nodata in output even if raw GeoTIFF omits nodata=0."""
    dn = np.full((SIDE, SIDE), 2500, dtype="uint16")
    dn[3, 5] = 0  # off-stride DN 0 pixel
    dn[0, 0] = 0  # on-stride DN 0 pixel
    # Deliberately omit nodata tag in raw GeoTIFF header!
    raw_path = _write_tif(tmp_path / f"B04_notag_{full_scan}.tif", dn, nodata=None)
    item_path = _write_stac(
        tmp_path / f"item_notag_{full_scan}.json",
        _s2_stac_doc(
            properties={"s2:processing_baseline": "05.09"},
            assets={"B04": {"href": raw_path.name, "raster:bands": [{"scale": 0.0001, "offset": -0.1}]}},
        ),
    )
    stac = inspect_dataset(str(item_path))
    ref = inspect_dataset(str(raw_path))

    # Bug: DN 0 decoded as -0.1 and left valid in output -> FAIL with unmasked_dn_zero_pixels == 2
    leaked = (dn.astype("float32") - 1000.0) * 0.0001
    leaked_out = _write_tif(tmp_path / f"out_leaked_{full_scan}.tif", leaked, nodata=-9999.0)
    res_fail = _one(
        evaluate([str(leaked_out)], reference_input=ref, stac_item=stac, processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_fail.status == "fail"
    assert res_fail.evidence["unmasked_dn_zero_pixels"] == 2
    assert "DN 0" in res_fail.message

    # Fixed: DN 0 properly masked as nodata -> PASS
    clean = leaked.copy()
    clean[dn == 0] = -9999.0
    clean_out = _write_tif(tmp_path / f"out_clean_{full_scan}.tif", clean, nodata=-9999.0)
    res_pass = _one(
        evaluate([str(clean_out)], reference_input=ref, stac_item=stac, processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_pass.status == "pass"


@pytest.mark.parametrize(
    "case_name,props,assets,extra_kwargs",
    [
        (
            "conflict_pre04_baseline_and_boa_true_negative_offset",
            {"s2:processing_baseline": "03.01", "earthsearch:boa_offset_applied": True},
            {"red": {"href": "B04.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.1}]}},
            {},
        ),
        (
            "conflict_boa_true_and_unexpected_offset",
            {"s2:processing_baseline": "05.11", "earthsearch:boa_offset_applied": True},
            {"red": {"href": "B04.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.5}]}},
            {},
        ),
        (
            "conflict_post04_baseline_and_zero_offset_without_boa_flag",
            {"s2:processing_baseline": "05.09"},
            {"red": {"href": "B04.tif", "raster:bands": [{"scale": 0.0001, "offset": 0.0}]}},
            {},
        ),
        (
            "conflict_pre04_baseline_and_negative_offset",
            {"s2:processing_baseline": "03.01"},
            {"red": {"href": "B04.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.1}]}},
            {},
        ),
        (
            "missing_metadata_never_guesses_from_2024_datetime",
            {"datetime": "2024-08-15T10:00:00Z"},
            {"red": {"href": "B04.tif", "raster:bands": [{"scale": 0.0001}]}},
            {},
        ),
        (
            "conflict_declared_decode_offset_vs_stac",
            {"s2:processing_baseline": "05.11", "earthsearch:boa_offset_applied": True},
            {"red": {"href": "B04.tif", "raster:bands": [{"scale": 0.0001, "offset": 0.0}]}},
            {"decode_offset": -0.1},
        ),
    ],
)
def test_s2_conflicting_or_missing_stac_metadata_is_not_run_never_pass(
    tmp_path, evaluate, case_name, props, assets, extra_kwargs
):
    """Conflicting or missing STAC metadata must return not-run (never pass, never guess from date)."""
    dn = np.full((SIDE, SIDE), 2500, dtype="uint16")
    raw_path = _write_tif(tmp_path / f"{case_name}_dn.tif", dn, nodata=0)
    out_path = _write_tif(tmp_path / f"{case_name}_out.tif", (dn.astype("float32") - 1000.0) * 0.0001, nodata=-9999.0)
    item_path = _write_stac(
        tmp_path / f"{case_name}_item.json",
        _s2_stac_doc(properties=props, assets=assets),
    )
    res = _one(
        evaluate(
            [str(out_path)],
            reference_input=inspect_dataset(str(raw_path)),
            stac_item=inspect_dataset(str(item_path)),
            stac_asset="red",
            **extra_kwargs,
        )[0],
        "rs.scale_applied_once",
    )
    assert res.status == "not-run"


@needs_mcp
def test_s2_stac_item_cli_and_mcp_exact_parity(tmp_path, capsys):
    """CLI --stac-item / --stac-asset and MCP run_checks produce identical evidence reports on real ES v1 shape."""
    dn = np.full((SIDE, SIDE), 2400, dtype="uint16")
    dn[:8, :] = 350  # 25% < 500 -> confirms offset already removed
    raw_path = _write_tif(tmp_path / "B04.tif", dn, nodata=0, tiled=True)
    out_path = _write_tif(tmp_path / "refl.tif", dn.astype("float32") * 0.0001, nodata=-9999.0, tiled=True)
    item_path = _write_stac(
        tmp_path / "item.json",
        _s2_stac_doc(
            item_id="S2B_33UXP_20230115_0_L2A",
            properties={"s2:processing_baseline": "05.09", "earthsearch:boa_offset_applied": True},
            assets={"red": {"href": "B04.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}]}},
        ),
    )
    rc = cli_main([
        "check", str(out_path),
        "--reference-input", str(raw_path),
        "--stac-item", str(item_path),
        "--stac-asset", "red",
        "--processing-full-scan",
    ])
    assert rc == 0
    cli_report = json.loads(capsys.readouterr().out)
    mcp_payload = _call_mcp("run_checks", {
        "paths": [str(out_path)],
        "reference_input": str(raw_path),
        "stac_item": str(item_path),
        "stac_asset": "red",
        "processing_full_scan": True,
    }).structured_content
    assert cli_report == mcp_payload["report"]
    check = next(c for c in cli_report["checks"] if c["id"] == "rs.scale_applied_once")
    assert check["status"] == "pass"
    assert check["evidence"]["dn_below_500_fraction"] == pytest.approx(0.25)
    assert check["evidence"]["dn_below_1000_fraction"] == pytest.approx(0.25)
    assert check["evidence"]["dn_median"] == 2400.0
    assert check["evidence"]["pixel_confirmed_offset_removed"] is True


def test_baseline_consistency_detects_earthsearch_vs_planetary_computer_mismatch(tmp_path, evaluate):
    """Real Earth Search v1 items (boa_offset_applied=true, stale offset=-0.1) share stored offset 0 and pass
    together, fail when mixed with Planetary Computer (offset -0.1), and fail-closed on pre-04.00 conflict."""
    es_real_1 = _write_stac(
        tmp_path / "es_real_1.json",
        _s2_stac_doc(
            item_id="S2A_17TLJ_20190415_1_L2A",
            properties={"s2:processing_baseline": "05.00", "earthsearch:boa_offset_applied": True},
            assets={"red": {"href": "red.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.1}]}},
        ),
    )
    es_real_2 = _write_stac(
        tmp_path / "es_real_2.json",
        _s2_stac_doc(
            item_id="S2B_33UXP_20230115_0_L2A",
            properties={"s2:processing_baseline": "05.09", "earthsearch:boa_offset_applied": True},
            assets={"red": {"href": "red.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.1}]}},
        ),
    )
    assert _one(evaluate([str(es_real_1), str(es_real_2)], check_baseline=True)[0], "rs.baseline_consistency").status == "pass"

    pc_item = _write_stac(
        tmp_path / "pc.json",
        _s2_stac_doc(
            item_id="PC_0509",
            properties={"s2:processing_baseline": "05.09"},
            assets={"B04": {"href": "B04.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.1}]}},
        ),
    )
    assert _one(evaluate([str(es_real_1), str(pc_item)], check_baseline=True)[0], "rs.baseline_consistency").status == "fail"

    # Genuine conflict: pre-04.00 baseline with boa_offset_applied=true and offset=-0.1 -> not-run, never pass
    bad_item = _write_stac(
        tmp_path / "conflict.json",
        _s2_stac_doc(
            item_id="CONFLICT_0301",
            properties={"s2:processing_baseline": "03.01", "earthsearch:boa_offset_applied": True},
            assets={"red": {"href": "red.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.1}]}},
        ),
    )
    res_conflict = _one(evaluate([str(es_real_1), str(bad_item)], check_baseline=True)[0], "rs.baseline_consistency")
    assert res_conflict.status == "not-run"

    # Unreliable Earth Search v1 sentinel-2-l2a false flag -> not-run in baseline_consistency
    es_false = _write_stac(
        tmp_path / "es_false.json",
        _s2_stac_doc(
            item_id="S2C_29SNA_20250311_0_L2A",
            properties={"s2:processing_baseline": "05.11", "earthsearch:boa_offset_applied": False},
            assets={"red": {"href": "red.tif", "raster:bands": [{"scale": 0.0001, "offset": -0.1}]}},
        ),
    )
    res_unreliable = _one(evaluate([str(es_real_1), str(es_false)], check_baseline=True)[0], "rs.baseline_consistency")
    assert res_unreliable.status == "not-run"


def _es_v1_assets(red_offset: float = -0.1, nir_offset: float = -0.1) -> dict:
    """Asset bands as Earth Search v1 serves them (S2B_35RQQ_20240714_0_L2A): reflectance at scale 0.0001,
    AOT and WVP at scale 0.001 with offset 0, SCL unscaled; every asset carries the role "reflectance"."""
    roles = ["data", "reflectance"]
    return {
        "red": {"href": "red.tif", "roles": roles, "raster:bands": [{"scale": 0.0001, "offset": red_offset}]},
        "nir": {"href": "nir.tif", "roles": roles, "raster:bands": [{"scale": 0.0001, "offset": nir_offset}]},
        "aot": {"href": "aot.tif", "roles": roles, "raster:bands": [{"scale": 0.001, "offset": 0}]},
        "wvp": {"href": "wvp.tif", "roles": roles, "raster:bands": [{"scale": 0.001, "offset": 0}]},
        "scl": {"href": "scl.tif", "roles": roles, "raster:bands": [{"nodata": 0}]},
    }


def test_baseline_consistency_ignores_aot_wvp_scale_on_real_earth_search_items(tmp_path, evaluate):
    """Two Earth Search v1 items of one tile and baseline 05.10 pass: AOT/WVP (scale 0.001, offset 0) are
    not reflectance bands and do not make an item "mixed". Reflectance bands that disagree still fail."""
    items = [
        _write_stac(tmp_path / f"{item_id}.json", _s2_stac_doc(
            item_id=item_id,
            properties={"s2:processing_baseline": "05.10", "earthsearch:boa_offset_applied": True},
            assets=_es_v1_assets(),
        ))
        for item_id in ("S2B_35RQQ_20240714_0_L2A", "S2B_35RQQ_20240704_0_L2A")
    ]
    res = _one(evaluate([str(p) for p in items], check_baseline=True)[0], "rs.baseline_consistency")
    assert res.status == "pass", res.message
    assert "mixed" not in res.message
    # 05.10 items with the offset removed are described by stored offset, not as "pre-04.00" scenes
    assert "stored offset 0 (before baseline 04.00, or removed by the catalog)" in res.message
    assert "pre-04.00" not in res.message

    mixed = _write_stac(tmp_path / "mixed.json", _s2_stac_doc(
        item_id="MIXED_REFLECTANCE", properties={}, assets=_es_v1_assets(nir_offset=0.0),
    ))
    res_mixed = _one(evaluate([str(items[0]), str(mixed)], check_baseline=True)[0], "rs.baseline_consistency")
    assert res_mixed.status == "fail"
    assert "mixed band offsets within an item: ['MIXED_REFLECTANCE']" in res_mixed.message


@pytest.mark.parametrize("full_scan", [False, True])
@pytest.mark.parametrize("flag_mode", ["false_prop", "missing_with_es_link", "missing_with_es_other_prop"])
def test_s2_earth_search_v1_false_or_missing_flag_overridden_by_confirming_pixels(
    tmp_path, evaluate, full_scan, flag_mode
):
    """Fix 1 table row 2: Earth Search v1 sentinel-2-l2a (baseline >= 04.00) with boa_offset_applied
    false or missing + pixels confirming removal (>=1% valid DN < 500) -> expected offset 0 with
    override evidence; correct DN*0.0001 passes and doubly-offset (DN-1000)*0.0001 fails."""
    dn = np.full((SIDE, SIDE), 1800, dtype="uint16")
    dn[:8, :] = 320  # 25% of pixels < 500 -> confirms +1000 BOA offset already removed
    dn[0, 0] = 0
    raw_path = _write_tif(tmp_path / f"B04_es_{flag_mode}_{full_scan}.tif", dn, nodata=0)

    props: dict = {"datetime": "2025-03-11T11:21:39Z", "s2:processing_baseline": "05.11"}
    links: list[dict] = []
    if flag_mode == "false_prop":
        props["earthsearch:boa_offset_applied"] = False
    elif flag_mode == "missing_with_es_link":
        links = [
            {
                "rel": "self",
                "href": "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/S2C_29SNA_20250311_0_L2A",
            },
            {
                "rel": "collection",
                "href": "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a",
            },
        ]
    else:
        props["earthsearch:payload_id"] = "roda-sentinel2/workflow-sentinel2-to-stac/test"

    item_path = _write_stac(
        tmp_path / f"es_{flag_mode}_{full_scan}.json",
        _s2_stac_doc(
            item_id="S2C_29SNA_20250311_0_L2A",
            collection="sentinel-2-l2a",
            properties=props,
            assets={"red": {"href": raw_path.name, "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}]}},
            links=links,
        ),
    )
    stac = inspect_dataset(str(item_path))
    ref = inspect_dataset(str(raw_path))

    # Correct: DN * 0.0001 -> PASS with boa_flag_overridden_by_pixels=True
    good_arr = dn.astype("float32") * 0.0001
    good_arr[dn == 0] = np.nan
    good_out = _write_tif(tmp_path / f"es_row2_good_{flag_mode}_{full_scan}.tif", good_arr, nodata=np.nan)
    res_good = _one(
        evaluate([str(good_out)], reference_input=ref, stac_item=stac, stac_asset="red", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_good.status == "pass"
    assert res_good.evidence["earthsearch_v1_s2_l2a"] is True
    assert res_good.evidence["boa_flag_overridden_by_pixels"] is True
    assert res_good.evidence["pixel_confirmed_offset_removed"] is True
    assert res_good.evidence["dn_below_500_fraction"] >= 0.01

    # Wrong: doubly-offset (DN - 1000) * 0.0001 -> FAIL (must NOT pass!)
    double_arr = (dn.astype("float32") - 1000.0) * 0.0001
    double_arr[dn == 0] = np.nan
    double_out = _write_tif(tmp_path / f"es_row2_double_{flag_mode}_{full_scan}.tif", double_arr, nodata=np.nan)
    res_double = _one(
        evaluate([str(double_out)], reference_input=ref, stac_item=stac, stac_asset="red", processing_full_scan=full_scan)[0],
        "rs.scale_applied_once",
    )
    assert res_double.status == "fail"
    assert res_double.evidence["boa_flag_overridden_by_pixels"] is True
    assert res_double.evidence["matched_extra_boa_offset_fraction"] >= 0.99


@pytest.mark.parametrize("flag_mode", ["false_prop", "missing_with_es_link"])
def test_s2_earth_search_v1_false_or_missing_flag_unconfirmed_pixels_is_not_run(tmp_path, evaluate, flag_mode):
    """Fix 1 table row 3: Earth Search v1 sentinel-2-l2a (baseline >= 04.00) with boa_offset_applied
    false or missing + pixels do NOT confirm removal (bright scene, all DN >= 2000) -> NOT_RUN
    (never pass, never fail assuming -0.1)."""
    rng = np.random.default_rng(99)
    dn = rng.integers(2200, 4800, size=(SIDE, SIDE), dtype=np.uint16)
    dn[0, 0] = 0
    raw_path = _write_tif(tmp_path / f"B04_bright_{flag_mode}.tif", dn, nodata=0)

    props: dict = {"datetime": "2025-03-11T09:00:00Z", "s2:processing_baseline": "05.11"}
    links: list[dict] = []
    if flag_mode == "false_prop":
        props["earthsearch:boa_offset_applied"] = False
    else:
        links = [
            {
                "rel": "collection",
                "href": "https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a",
            }
        ]
    item_path = _write_stac(
        tmp_path / f"es_bright_{flag_mode}.json",
        _s2_stac_doc(
            item_id="S2A_34RFT_20250311_0_L2A",
            collection="sentinel-2-l2a",
            properties=props,
            assets={"red": {"href": raw_path.name, "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}]}},
            links=links,
        ),
    )
    stac = inspect_dataset(str(item_path))
    ref = inspect_dataset(str(raw_path))

    # Neither DN*0.0001 nor (DN-1000)*0.0001 may pass or fail: BOTH must be not-run!
    out_zero_arr = dn.astype("float32") * 0.0001
    out_zero_arr[dn == 0] = np.nan
    out_zero = _write_tif(tmp_path / f"bright_zero_{flag_mode}.tif", out_zero_arr, nodata=np.nan)
    res_zero = _one(
        evaluate([str(out_zero)], reference_input=ref, stac_item=stac, stac_asset="red")[0],
        "rs.scale_applied_once",
    )
    assert res_zero.status == "not-run"
    assert res_zero.evidence["earthsearch_v1_s2_l2a"] is True
    assert res_zero.evidence["boa_flag_overridden_by_pixels"] is False
    assert res_zero.evidence["dn_below_500_fraction"] == 0.0

    out_minus_arr = (dn.astype("float32") - 1000.0) * 0.0001
    out_minus_arr[dn == 0] = np.nan
    out_minus = _write_tif(tmp_path / f"bright_minus_{flag_mode}.tif", out_minus_arr, nodata=np.nan)
    res_minus = _one(
        evaluate([str(out_minus)], reference_input=ref, stac_item=stac, stac_asset="red")[0],
        "rs.scale_applied_once",
    )
    assert res_minus.status == "not-run"


def test_s2_earth_search_v1_c1_l2a_keeps_standard_minus_0_1_logic(tmp_path, evaluate):
    """Earth Search v1 sentinel-2-c1-l2a keeps its standard -0.1 offset logic (unaffected by Fix 1)."""
    dn = np.full((SIDE, SIDE), 2600, dtype="uint16")
    dn[0, 0] = 0
    raw_path = _write_tif(tmp_path / "B04_c1.tif", dn, nodata=0)
    item_path = _write_stac(
        tmp_path / "es_c1_item.json",
        _s2_stac_doc(
            item_id="S2C_T29SNA_20250311T112034_L2A",
            collection="sentinel-2-c1-l2a",
            properties={"datetime": "2025-03-11T11:21:39Z", "s2:processing_baseline": "05.11"},
            assets={"red": {"href": raw_path.name, "raster:bands": [{"scale": 0.0001, "offset": -0.1, "nodata": 0}]}},
            links=[
                {
                    "rel": "collection",
                    "href": "https://earth-search.aws.element84.com/v1/collections/sentinel-2-c1-l2a",
                }
            ],
        ),
    )
    stac = inspect_dataset(str(item_path))
    ref = inspect_dataset(str(raw_path))

    good_arr = (dn.astype("float32") - 1000.0) * 0.0001
    good_arr[dn == 0] = np.nan
    good_out = _write_tif(tmp_path / "c1_good.tif", good_arr, nodata=np.nan)
    assert _one(evaluate([str(good_out)], reference_input=ref, stac_item=stac, stac_asset="red")[0], "rs.scale_applied_once").status == "pass"

    bad_arr = dn.astype("float32") * 0.0001
    bad_arr[dn == 0] = np.nan
    bad_out = _write_tif(tmp_path / "c1_bad.tif", bad_arr, nodata=np.nan)
    assert _one(evaluate([str(bad_out)], reference_input=ref, stac_item=stac, stac_asset="red")[0], "rs.scale_applied_once").status == "fail"


# ==============================================================================
# 2. SCL mask check extensions (rs.cloud_mask_applied with s2-scl + qa_keep_codes)
# ==============================================================================


def test_scl_keep_codes_catches_unmasked_rejected_classes_and_overmasked_valid_classes(tmp_path, evaluate):
    """s2-scl with declared qa_keep_codes catches rejected classes left valid AND valid classes wrongly masked."""
    scl = np.full((SIDE, SIDE), 4, dtype="uint8")  # 4 = vegetation (keep)
    scl[0:4, :] = 6   # 6 = water (keep)
    scl[4:8, :] = 3   # 3 = cloud_shadows (reject)
    scl[8:12, :] = 8  # 8 = cloud_medium_probability (reject)
    scl[12:14, :] = 0  # 0 = no_data (reject)
    scl_path = _write_tif(tmp_path / "SCL.tif", scl)

    src_dn = np.full((SIDE, SIDE), 2000, dtype="uint16")
    src_dn[1, 1] = 0  # genuine source DN 0 gap inside kept water class (6)
    src_path = _write_tif(tmp_path / "B04_src.tif", src_dn, nodata=None)

    keep_codes = [4, 5, 6, 11]

    # 1. Clean output: all kept classes valid (except genuine source DN 0 gap), all rejected classes masked -> PASS
    clean = np.full((SIDE, SIDE), 0.25, dtype="float32")
    clean[~np.isin(scl, keep_codes)] = np.nan
    clean[1, 1] = np.nan  # matches source DN 0 gap -> NOT over-masking when qa_source given
    clean_path = _write_tif(tmp_path / "scl_clean.tif", clean, nodata=np.nan)
    res_clean = _one(
        evaluate(
            [str(clean_path)],
            qa_path=str(scl_path),
            qa_kind="s2-scl",
            qa_keep_codes=keep_codes,
            qa_source=str(src_path),
        )[0],
        "rs.cloud_mask_applied",
    )
    assert res_clean.status == "pass"
    assert res_clean.evidence["over_masked_kept_pixels"] == 0

    # 2. Rejected classes (3 cloud_shadows and 0 no_data) left valid -> FAIL with per-class counts
    leaked = clean.copy()
    leaked[4, 0:5] = 0.15   # 5 pixels of SCL 3 left valid
    leaked[12, 0:2] = 0.0   # 2 pixels of SCL 0 left valid
    leaked_path = _write_tif(tmp_path / "scl_leaked.tif", leaked, nodata=np.nan)
    res_leaked = _one(
        evaluate(
            [str(leaked_path)],
            qa_path=str(scl_path),
            qa_kind="s2-scl",
            qa_keep_codes=keep_codes,
            qa_source=str(src_path),
        )[0],
        "rs.cloud_mask_applied",
    )
    assert res_leaked.status == "fail"
    assert res_leaked.evidence["unmasked_by_code"] == {"0": 2, "3": 5}
    assert "cloud_shadows" in res_leaked.message

    # 3. Valid/kept class (6 water) wrongly masked out -> FAIL with qa_source, WARN without qa_source
    overmasked = clean.copy()
    overmasked[0, 0:10] = np.nan  # wrongly masked 10 valid water pixels (source DN is 2000!)
    overmasked_path = _write_tif(tmp_path / "scl_overmasked.tif", overmasked, nodata=np.nan)
    res_over_fail = _one(
        evaluate(
            [str(overmasked_path)],
            qa_path=str(scl_path),
            qa_kind="s2-scl",
            qa_keep_codes=keep_codes,
            qa_source=str(src_path),
        )[0],
        "rs.cloud_mask_applied",
    )
    assert res_over_fail.status == "fail"
    assert res_over_fail.evidence["over_masked_by_code"] == {"6": 10}
    assert "water" in res_over_fail.message

    res_over_warn = _one(
        evaluate(
            [str(overmasked_path)],
            qa_path=str(scl_path),
            qa_kind="s2-scl",
            qa_keep_codes=keep_codes,
        )[0],
        "rs.cloud_mask_applied",
    )
    assert res_over_warn.status == "warn"
    assert res_over_warn.evidence["over_masked_by_code"] == {"6": 11}  # includes pixel (1,1) without qa_source

    # 4. Out-of-range SCL keep code -> NOT_RUN
    res_invalid = _one(
        evaluate([str(clean_path)], qa_path=str(scl_path), qa_kind="s2-scl", qa_keep_codes=[4, 99])[0],
        "rs.cloud_mask_applied",
    )
    assert res_invalid.status == "not-run"


# ==============================================================================
# 3. High-precision Sentinel-2 lint rules (TP006, TP007) and TP003 opt-in
#    (More negative examples than positive examples for every rule!)
# ==============================================================================


@pytest.mark.parametrize(
    "label,code",
    [
        (
            "es_v1_subtracts_1000_dn",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'collection = "sentinel-2-l2a"\n'
            "refl = (b04 - 1000) / 10000.0\n",
        ),
        (
            "es_v1_subtracts_0_1_reflectance",
            'api = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            "refl = b04 * 0.0001 - 0.1\n",
        ),
        (
            "es_v1_inplace_minus_1000",
            'api = "https://earth-search.aws.element84.com/v1"\n'
            "nir -= 1000\n"
            "nir = nir / 10000\n",
        ),
        (
            "es_v1_applies_raster_bands_offset_subscript",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            'band = item.assets["red"].extra_fields["raster:bands"][0]\n'
            'refl = b04 * band["scale"] + band["offset"]\n',
        ),
        (
            "es_v1_applies_raster_bands_get_offset_fallback",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            'band = item.assets["red"].extra_fields["raster:bands"][0]\n'
            'offset = band.get("offset", -0.1)\n'
            "refl = b04 * 0.0001 + offset\n",
        ),
        (
            "es_v1_applies_raster_bands_tuple_unpacking",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            'rb = item.assets["red"].extra_fields["raster:bands"][0]\n'
            'scale, offset = rb.get("scale", 0.0001), rb.get("offset", -0.1)\n'
            "refl = dn * scale + offset\n",
        ),
        (
            "es_v1_fallback_constant_offset_var",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            "boa_offset = -1000\n"
            "refl = (b04 + boa_offset) / 10000.0\n",
        ),
        (
            "es_v1_stackstac_rescale_true",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            "cube = stackstac.stack(items, rescale=True)\n",
        ),
        (
            "es_v1_stackstac_default_rescale",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            'cube = stackstac.stack(items, assets=["red", "nir"])\n',
        ),
        (
            "es_v1_stackstac_imported_alias_default_rescale",
            "from stackstac import stack as st_stack\n"
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            'cube = st_stack(items, assets=["red"])\n',
        ),
        (
            "es_v1_unrelated_col_in_df_if_does_not_silence",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            "for col in df.columns:\n"
            '    if col in ("a", "b"):\n'
            "        print(col)\n"
            "refl = (b04 - 1000) / 10000\n",
        ),
        (
            "es_v1_bug_outside_collection_branch_still_flags",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'if item.collection_id == "sentinel-2-l2a":\n'
            "    refl_ok = b04 / 10000.0\n"
            "else:\n"
            "    refl_other = (b04 - 1000) / 10000.0\n"
            "refl_bug = (b08 - 1000) / 10000.0\n",
        ),
        (
            "es_v1_unsafe_boa_offset_applied_guard_only",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            'if item.properties.get("earthsearch:boa_offset_applied") is not True:\n'
            '    if float(item.properties["s2:processing_baseline"]) >= 4.0:\n'
            "        b04 = b04 - 1000\n"
            "refl = b04 / 10000.0\n",
        ),
        (
            "es_v1_unsafe_boa_offset_applied_eq_true_else",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            'if item.properties.get("earthsearch:boa_offset_applied") == True:\n'
            "    refl = b04 / 10000.0\n"
            "else:\n"
            "    refl = (b04 - 1000) / 10000.0\n",
        ),
        (
            "pc_post04_omits_offset",
            "import planetary_computer as pc\n"
            'url = "https://planetarycomputer.microsoft.com/api/stac/v1"\n'
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2023-07-01/2023-07-31")\n'
            "refl = b04 / 10000.0\n",
        ),
        (
            "pc_post04_baseline_omits_offset",
            "import planetary_computer\n"
            'col = "sentinel-2-l2a"\n'
            'baseline = "05.09"\n'
            "red_refl = red * 0.0001\n",
        ),
        (
            "pc_relative_datetime_now_timedelta_omits_offset",
            "from datetime import datetime, timedelta\n"
            "import planetary_computer as pc\n"
            "end = datetime.now()\n"
            "start = end - timedelta(days=30)\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime=f"{start:%Y-%m-%d}/{end:%Y-%m-%d}")\n'
            "refl = b04 / 10000.0\n",
        ),
        (
            "pc_relative_date_today_relativedelta_omits_offset",
            "from datetime import date\n"
            "from dateutil.relativedelta import relativedelta\n"
            "import planetary_computer as pc\n"
            "start = date.today() - relativedelta(months=2)\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime=f"{start}/..")\n'
            "refl = b04 * 0.0001\n",
        ),
        (
            "pc_relative_pd_timestamp_now_omits_offset",
            "import pandas as pd\n"
            "import planetary_computer as pc\n"
            "now = pd.Timestamp.now()\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime=str(now.date()))\n'
            "refl = b04 / 10000.0\n",
        ),
        (
            "pc_relative_string_last_n_days_omits_offset",
            "import planetary_computer as pc\n"
            'window = "last 14 days"\n'
            'search = client.search(collections=["sentinel-2-l2a"])\n'
            "refl = b04 / 10000.0\n",
        ),
        (
            "es_v1_2024_range_stackstac_default_flags",
            "import pystac_client, stackstac\n"
            'cat = pystac_client.Client.open("https://earth-search.aws.element84.com/v1")\n'
            'items = cat.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-09-01").item_collection()\n'
            'cube = stackstac.stack(items, assets=["red", "nir"])\n',
        ),
        (
            "es_v1_relative_now_stackstac_default_flags",
            "from datetime import datetime, timedelta\n"
            "import pystac_client, stackstac\n"
            'cat = pystac_client.Client.open("https://earth-search.aws.element84.com/v1")\n'
            "end = datetime.now()\n"
            "start = end - timedelta(days=30)\n"
            'items = cat.search(collections=["sentinel-2-l2a"], datetime=f"{start:%Y-%m-%d}/{end:%Y-%m-%d}").item_collection()\n'
            'cube = stackstac.stack(items, assets=["red", "nir"])\n',
        ),
        (
            "es_v1_mixed_2020_and_2024_search_flags",
            "import pystac_client, stackstac\n"
            'cat = pystac_client.Client.open("https://earth-search.aws.element84.com/v1")\n'
            'old = cat.search(collections=["sentinel-2-l2a"], datetime="2020-06-01/2020-09-01").item_collection()\n'
            'new = cat.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-09-01").item_collection()\n'
            'cube = stackstac.stack(new, assets=["red", "nir"])\n',
        ),
        (
            "pc_raw_dn_ndvi_rioxarray_2024_flags",
            "import planetary_computer as pc, pystac_client, rioxarray\n"
            'cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)\n'
            'item = next(cat.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30").items())\n'
            'red = rioxarray.open_rasterio(item.assets["B04"].href, masked=True).astype("float32")\n'
            'nir = rioxarray.open_rasterio(item.assets["B08"].href, masked=True).astype("float32")\n'
            "ndvi = (nir - red) / (nir + red)\n",
        ),
        (
            "pc_raw_dn_ndvi_rasterio_2024_flags",
            "import planetary_computer as pc, pystac_client, rasterio\n"
            'cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)\n'
            'item = next(cat.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30").items())\n'
            'with rasterio.open(item.assets["B04"].href) as s4, rasterio.open(item.assets["B08"].href) as s8:\n'
            "    a = s8.read(1, masked=True).astype('float32')\n"
            "    b = s4.read(1, masked=True).astype('float32')\n"
            "idx = (a - b) / (a + b)\n",
        ),
        (
            "pc_raw_dn_ndvi_odc_stac_2024_flags",
            "import odc.stac, planetary_computer as pc, pystac_client\n"
            'cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)\n'
            'items = cat.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30").item_collection()\n'
            'x = odc.stac.load(items, bands=["B04", "B08"])\n'
            'a = x["B08"].astype("float32")\n'
            'b = x["B04"].astype("float32")\n'
            "ndvi = (a - b) / (a + b)\n",
        ),
        (
            "pc_raw_dn_ndvi_stackstac_sel_2024_flags",
            "import planetary_computer as pc, pystac_client, stackstac\n"
            'cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)\n'
            'items = cat.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30").item_collection()\n'
            'c = stackstac.stack(items, assets=["B04", "B08"])\n'
            'ndvi = (c.sel(band="B08") - c.sel(band="B04")) / (c.sel(band="B08") + c.sel(band="B04"))\n',
        ),
        (
            "pc_raw_dn_ndvi_with_epsilon_and_vars_2024_flags",
            "import planetary_computer as pc, pystac_client, rioxarray\n"
            'cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)\n'
            'item = next(cat.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30").items())\n'
            'r = rioxarray.open_rasterio(item.assets["B04"].href, masked=True)\n'
            'n = rioxarray.open_rasterio(item.assets["B08"].href, masked=True)\n'
            "num = n - r\n"
            "den = n + r + 1e-6\n"
            "ndvi = num / den\n",
        ),
        (
            "pc_scale_mul_1_div_10000_unparen",
            "import planetary_computer as pc\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30")\n'
            "refl = b04 * 1/10000\n",
        ),
        (
            "pc_scale_mul_1_div_10000_paren",
            "import planetary_computer as pc\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30")\n'
            "refl = b04 * (1 / 10000)\n",
        ),
        (
            "pc_scale_div_1e4",
            "import planetary_computer as pc\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30")\n'
            "refl = b04 / 1e4\n",
        ),
        (
            "pc_scale_mul_1e_minus_4",
            "import planetary_computer as pc\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30")\n'
            "refl = b04 * 1e-4\n",
        ),
        (
            "pc_scale_named_const_1e_minus_4",
            "import planetary_computer as pc\n"
            "REFL_SCALE = 1e-4\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30")\n'
            "refl = b04 * REFL_SCALE\n",
        ),
        (
            "pc_scale_named_const_10000",
            "import planetary_computer as pc\n"
            "BOA_QUANT = 10000\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30")\n'
            "refl = b04 / BOA_QUANT\n",
        ),
        (
            "pc_odc_stac_load_scale_div_1e4",
            "from odc.stac import load as stac_load\n"
            "import planetary_computer as pc\n"
            'items = client.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30").item_collection()\n'
            'x = stac_load(items, bands=["B04", "B08"])\n'
            'r = x["B04"] / 1e4\n',
        ),
        (
            "pc_stackstac_default_sel_scale_div_1e4",
            "import planetary_computer as pc, stackstac\n"
            'items = client.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30").item_collection()\n'
            'c = stackstac.stack(items, assets=["B04", "B08"])\n'
            'r = c.sel(band="B04") * 1e-4\n',
        ),
    ],
)
def test_tp006_positive_cases_flag(label, code):
    findings = lint_source(code, path=f"{label}.py")
    assert "TP006" in {f["rule_id"] for f in findings}, f"expected TP006 for {label}, got {findings}"


@pytest.mark.parametrize(
    "label,code",
    [
        (
            "es_v1_correct_no_offset_subtracted",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            "refl = b04 / 10000.0\n",
        ),
        (
            "es_v1_rescale_false_safe",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            "cube = stackstac.stack(items, rescale=False) / 10000.0\n",
        ),
        (
            "es_v1_open_rasterio_mask_and_scale_true_silent",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            'red = rioxarray.open_rasterio(items[0].assets["red"].href, mask_and_scale=True)\n'
            "refl = red / 10000\n",
        ),
        (
            "es_v1_open_rasterio_masked_only_safe",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-l2a"\n'
            'da = rioxarray.open_rasterio(item.assets["red"].href, masked=True, mask_and_scale=False)\n'
            "refl = da / 10000.0\n",
        ),
        (
            "es_v1_fixed_2020_range_stackstac_default_silent",
            "import pystac_client, stackstac\n"
            'cat = pystac_client.Client.open("https://earth-search.aws.element84.com/v1")\n'
            'items = cat.search(collections=["sentinel-2-l2a"], datetime="2020-06-01/2020-09-01").item_collection()\n'
            'cube = stackstac.stack(items, assets=["red", "nir"])\n',
        ),
        (
            "es_v1_fixed_pre20220125_var_metadata_offset_silent",
            "import pystac_client\n"
            'cat = pystac_client.Client.open("https://earth-search.aws.element84.com/v1")\n'
            'dr = "2021-01-01/2022-01-24"\n'
            'items = cat.search(collections=["sentinel-2-l2a"], datetime=dr).item_collection()\n'
            'rb = items[0].assets["red"].extra_fields["raster:bands"][0]\n'
            'refl = b04 * rb["scale"] + rb["offset"]\n',
        ),
        (
            "es_v1_fixed_2020_subtract_1000_silent",
            "import pystac_client\n"
            'cat = pystac_client.Client.open("https://earth-search.aws.element84.com/v1")\n'
            'items = cat.search(collections=["sentinel-2-l2a"], datetime="2020-06-01/2020-09-01").item_collection()\n'
            "refl = (b04 - 1000) / 10000.0\n",
        ),
        (
            "es_v1_raw_dn_ndvi_2024_silent",
            "import pystac_client, rioxarray\n"
            'cat = pystac_client.Client.open("https://earth-search.aws.element84.com/v1")\n'
            'item = next(cat.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30").items())\n'
            'red = rioxarray.open_rasterio(item.assets["red"].href, masked=True).astype("float32")\n'
            'nir = rioxarray.open_rasterio(item.assets["nir"].href, masked=True).astype("float32")\n'
            "ndvi = (nir - red) / (nir + red)\n",
        ),
        (
            "pc_ndvi_with_minus_1000_first_silent",
            "import planetary_computer as pc, pystac_client, rioxarray\n"
            'cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)\n'
            'item = next(cat.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30").items())\n'
            'red = rioxarray.open_rasterio(item.assets["B04"].href, masked=True).astype("float32") - 1000\n'
            'nir = rioxarray.open_rasterio(item.assets["B08"].href, masked=True).astype("float32") - 1000\n'
            "ndvi = (nir - red) / (nir + red)\n",
        ),
        (
            "pc_raw_dn_ndvi_2020_range_silent",
            "import planetary_computer as pc, pystac_client, rioxarray\n"
            'cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1", modifier=pc.sign_inplace)\n'
            'item = next(cat.search(collections=["sentinel-2-l2a"], datetime="2020-06-01/2020-09-01").items())\n'
            'red = rioxarray.open_rasterio(item.assets["B04"].href, masked=True).astype("float32")\n'
            'nir = rioxarray.open_rasterio(item.assets["B08"].href, masked=True).astype("float32")\n'
            "ndvi = (nir - red) / (nir + red)\n",
        ),
        (
            "unknown_catalog_raw_dn_ndvi_silent",
            "import rioxarray\n"
            'red = rioxarray.open_rasterio("S2A_MSIL2A_20240601_B04.tif", masked=True).astype("float32")\n'
            'nir = rioxarray.open_rasterio("S2A_MSIL2A_20240601_B08.tif", masked=True).astype("float32")\n'
            "ndvi = (nir - red) / (nir + red)\n",
        ),
        (
            "es_v1_c1_l2a_collection_keeps_offset",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-c1-l2a"\n'
            "refl = (b04 - 1000) / 10000.0\n",
        ),
        (
            "es_v1_c1_l2a_rescale_true_default_stackstac_and_metadata_offset_safe",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-c1-l2a"\n'
            "cube = stackstac.stack(items)\n"
            "cube2 = stackstac.stack(items, rescale=True)\n"
            'band = item.assets["red"].extra_fields["raster:bands"][0]\n'
            'refl = b04 * band["scale"] + band["offset"]\n',
        ),
        (
            "es_v1_c1_l2a_tuple_unpacking_offset_safe",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'col = "sentinel-2-c1-l2a"\n'
            'rb = item.assets["red"].extra_fields["raster:bands"][0]\n'
            'scale, offset = rb.get("scale", 0.0001), rb.get("offset", -0.1)\n'
            "refl = dn * scale + offset\n",
        ),
        (
            "es_v1_collection_branching_by_collection_id_silent",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'if item.collection_id == "sentinel-2-l2a":\n'
            "    refl = b04 / 10000.0\n"
            "else:\n"
            "    refl = (b04 - 1000) / 10000.0\n",
        ),
        (
            "es_v1_collection_branching_metadata_offset_silent",
            'url = "https://earth-search.aws.element84.com/v1"\n'
            'if collection == "sentinel-2-l2a":\n'
            "    cube = stackstac.stack(items, rescale=False) / 10000.0\n"
            "else:\n"
            "    cube = stackstac.stack(items, rescale=True)\n",
        ),
        (
            "pc_post04_correct_subtracts_1000",
            "import planetary_computer as pc\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2023-07-01/2023-07-31")\n'
            "refl = (b04 - 1000) / 10000.0\n",
        ),
        (
            "pc_post04_correct_subtracts_0_1",
            "import planetary_computer as pc\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2024-05-01/2024-05-15")\n'
            "refl = b04 * 0.0001 - 0.1\n",
        ),
        (
            "pc_relative_window_with_offset_handled",
            "from datetime import datetime, timedelta\n"
            "import planetary_computer as pc\n"
            "start = datetime.now() - timedelta(days=30)\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime=f"{start:%Y-%m-%d}/..")\n'
            "refl = (b04 - 1000) / 10000.0\n",
        ),
        (
            "pc_pre04_2020_scene_no_offset_needed",
            "import planetary_computer as pc\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2020-07-01/2020-07-31")\n'
            "refl = b04 / 10000.0\n",
        ),
        (
            "pc_pre04_fixed_datetime_plus_timedelta_silent",
            "from datetime import datetime, timedelta\n"
            "import planetary_computer as pc\n"
            "start = datetime(2020, 7, 1)\n"
            "end = start + timedelta(days=15)\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime=f"{start:%Y-%m-%d}/{end:%Y-%m-%d}")\n'
            "refl = b04 / 10000.0\n",
        ),
        (
            "pc_pre04_2020_scene_with_unrelated_datetime_now_log_silent",
            "import datetime\n"
            "import planetary_computer as pc\n"
            'items = cat.search(collections=["sentinel-2-l2a"], datetime="2020-06-01/2020-09-01").item_collection()\n'
            "refl = b04 / 10000\n"
            'log_name = f"run_{datetime.datetime.now():%Y%m%d}.log"\n',
        ),
        (
            "pc_unrelated_timedelta_not_passed_to_search_silent",
            "from datetime import timedelta\n"
            "import planetary_computer as pc\n"
            "cache_ttl = timedelta(hours=2)\n"
            'items = cat.search(collections=["sentinel-2-l2a"]).item_collection()\n'
            "refl = b04 / 10000\n",
        ),
        (
            "pc_no_date_or_baseline_ambiguous",
            "import planetary_computer as pc\n"
            'search = client.search(collections=["sentinel-2-l2a"])\n'
            "refl = b04 / 10000.0\n",
        ),
        (
            "pc_stackstac_rescale_true_handles_offset",
            "import planetary_computer as pc\n"
            'search = client.search(collections=["sentinel-2-l2a"], datetime="2024-06-01/2024-06-30")\n'
            "cube = stackstac.stack(items, rescale=True)\n"
            "scaled_check = b04 / 10000.0\n",
        ),
        (
            "unknown_catalog_local_file_never_flagged_with_offset",
            'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1, masked=True)\n"
            "refl = (b04 - 1000) / 10000.0\n",
        ),
        (
            "unknown_catalog_metadata_offset_and_mask_and_scale_silent",
            'band = item.assets["red"].extra_fields["raster:bands"][0]\n'
            'da = rioxarray.open_rasterio(item.assets["red"].href, mask_and_scale=True)\n'
            'refl = b04 * band["scale"] + band["offset"]\n',
        ),
        (
            "unknown_catalog_local_file_never_flagged_without_offset",
            'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1, masked=True)\n"
            "refl = b04 / 10000.0\n",
        ),
    ],
)
def test_tp006_negative_cases_do_not_flag(label, code):
    findings = lint_source(code, path=f"{label}.py")
    assert "TP006" not in {f["rule_id"] for f in findings}, f"unexpected TP006 for {label}: {findings}"


@pytest.mark.parametrize(
    "label,code",
    [
        (
            "rasterio_unmasked_mean",
            "import rasterio\n"
            'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1)\n"
            "m = b04.mean()\n",
        ),
        (
            "rasterio_unmasked_np_sum",
            "import numpy as np, rasterio\n"
            'with rasterio.open("T36RUV_20240601_B08_10m.jp2") as src:\n'
            "    nir = src.read(1)\n"
            "s = np.sum(nir)\n",
        ),
        (
            "derived_reflectance_unmasked_nanmean",
            "import numpy as np, rasterio\n"
            'with rasterio.open("S2B_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1).astype('float32')\n"
            "refl = (b04 - 1000.0) / 10000.0\n"
            "avg = np.nanmean(refl)\n",
        ),
        (
            "rioxarray_unmasked_mean",
            "import rioxarray\n"
            'da = rioxarray.open_rasterio("S2A_B04_10m.tif")\n'
            "m = da.mean()\n",
        ),
        (
            "stac_asset_href_unmasked_mean",
            'col = "sentinel-2-l2a"\n'
            'with rasterio.open(item.assets["B04"].href) as src:\n'
            "    red = src.read(1)\n"
            "m = red.mean()\n",
        ),
    ],
)
def test_tp007_positive_cases_flag(label, code):
    findings = lint_source(code, path=f"{label}.py")
    assert "TP007" in {f["rule_id"] for f in findings}, f"expected TP007 for {label}, got {findings}"


@pytest.mark.parametrize(
    "label,code",
    [
        (
            "rasterio_masked_true",
            "import rasterio\n"
            'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1, masked=True)\n"
            "m = b04.mean()\n",
        ),
        (
            "rioxarray_masked_true",
            "import rioxarray\n"
            'da = rioxarray.open_rasterio("S2A_B04_10m.tif", masked=True)\n'
            "m = da.mean()\n",
        ),
        (
            "np_where_zero_to_nan",
            "import numpy as np, rasterio\n"
            'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1).astype('float32')\n"
            "b04 = np.where(b04 == 0, np.nan, b04)\n"
            "m = np.nanmean(b04)\n",
        ),
        (
            "inplace_zero_mask_to_nan",
            "import numpy as np, rasterio\n"
            'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1).astype('float32')\n"
            "b04[b04 == 0] = np.nan\n"
            "m = np.nanmean(b04)\n",
        ),
        (
            "inline_positive_filter",
            "import rasterio\n"
            'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1)\n"
            "m = b04[b04 > 0].mean()\n",
        ),
        (
            "numpy_masked_equal_zero",
            "import numpy as np, rasterio\n"
            'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1)\n"
            "m = np.ma.masked_equal(b04, 0).mean()\n",
        ),
        (
            "numpy_mean_where_nonzero",
            "import numpy as np, rasterio\n"
            'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1)\n"
            "m = np.mean(b04, where=b04 != 0)\n",
        ),
        (
            "counting_nodata_pixels_boolean_sum",
            "import numpy as np, rasterio\n"
            'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n'
            "    b04 = src.read(1)\n"
            "nodata_count = (b04 == 0).sum()\n",
        ),
        (
            "non_s2_raster_dem",
            "import rasterio\n"
            'with rasterio.open("srtm_dem.tif") as src:\n'
            "    dem = src.read(1)\n"
            "m = dem.mean()\n",
        ),
        (
            "s2_scl_qa_band_not_reflectance",
            "import rasterio\n"
            'with rasterio.open("S2A_MSIL2A_20240601_SCL_20m.jp2") as src:\n'
            "    scl = src.read(1)\n"
            "s = scl.sum()\n",
        ),
        (
            "band_not_read_from_s2_file_in_same_file",
            "import numpy as np\n"
            "def summarize(b04):\n"
            "    return np.mean(b04)\n",
        ),
    ],
)
def test_tp007_negative_cases_do_not_flag(label, code):
    findings = lint_source(code, path=f"{label}.py")
    assert "TP007" not in {f["rule_id"] for f in findings}, f"unexpected TP007 for {label}: {findings}"


def test_tp006_and_tp007_work_across_notebook_cells(tmp_path):
    """Catalog and S2 band read state carry across Jupyter notebook code cells."""
    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {},
        "cells": [
            {"cell_type": "code", "metadata": {}, "source": 'STAC_URL = "https://earth-search.aws.element84.com/v1"\n'},
            {
                "cell_type": "code",
                "metadata": {},
                "source": 'with rasterio.open("S2A_MSIL2A_20240601_B04.tif") as src:\n    b04 = src.read(1)\n',
            },
            {
                "cell_type": "code",
                "metadata": {},
                "source": "refl = (b04 - 1000) / 10000.0\navg = refl.mean()\n",
            },
        ],
    }
    res = lint_notebook(nb, path="s2_nb.ipynb")
    by_rule = {f["rule_id"]: f for f in res["findings"]}
    assert {"TP006", "TP007"} <= set(by_rule)
    assert by_rule["TP006"]["cell"] == 3 and by_rule["TP006"]["line"] == 1
    assert by_rule["TP007"]["cell"] == 3 and by_rule["TP007"]["line"] == 2

    nb_path = tmp_path / "s2_nb.ipynb"
    nb_path.write_text(json.dumps(nb), encoding="utf-8")
    report = lint_paths([nb_path])
    md_ar = render_lint_markdown(report, lang="ar")
    assert "TP006" in md_ar and "TP007" in md_ar


def test_tp003_opt_in_and_narrowed_for_deliberate_crs_label_repairs(tmp_path, capsys):
    """TP003 is off by default; when enabled via --include-rule TP003, deliberate repairs do not flag."""
    naked = tmp_path / "naked_override.py"
    naked.write_text(
        "import geopandas as gpd\n"
        'gdf = gpd.read_file("parcels.gpkg")\n'
        'gdf = gdf.set_crs("EPSG:32636", allow_override=True)\n',
        encoding="utf-8",
    )
    # Off by default
    assert lint_paths([naked])["findings"] == []
    assert cli_main(["lint", str(naked)]) == 0
    assert json.loads(capsys.readouterr().out)["findings"] == []

    # Opt-in catches naked override
    assert cli_main(["lint", str(naked), "--include-rule", "TP003"]) == 2
    out = json.loads(capsys.readouterr().out)
    assert [f["rule_id"] for f in out["findings"]] == ["TP003"]

    # Deliberate repairs stay clean EVEN with --include-rule TP003:
    repair_cases = [
        # 1. Chained .to_crs()
        'gdf = gdf.set_crs("EPSG:4326", allow_override=True).to_crs("EPSG:32636")\n',
        # 2. Subsequent .to_crs() on same variable
        'gdf = gdf.set_crs("EPSG:4326", allow_override=True)\ngdf = gdf.to_crs("EPSG:32636")\n',
        # 3. Coordinate bounds / +/-180 diagnosis before repair
        "xmin, ymin, xmax, ymax = gdf.total_bounds\n"
        "if abs(xmax) > 180:\n"
        '    gdf = gdf.set_crs("EPSG:32636", allow_override=True)\n',
    ]
    for idx, snippet in enumerate(repair_cases):
        findings = lint_source(snippet, path=f"repair_{idx}.py", include_rules=["TP003"])
        assert findings == [], f"unexpected TP003 on deliberate repair #{idx}: {findings}"


def test_lint_skips_unparseable_file_and_lints_remaining_files(tmp_path, capsys):
    """One .py file with invalid syntax is recorded in files_skipped without aborting linting of remaining files."""
    broken = tmp_path / "A.py"
    broken.write_text("def broken(:\n    pass\n", encoding="utf-8")

    buggy = tmp_path / "B.py"
    buggy.write_text("avg = np.mean(sigma0_db)\n", encoding="utf-8")

    clean = tmp_path / "C.py"
    clean.write_text("x = 1 + 2\n", encoding="utf-8")

    # Multi-file CLI lint with a finding in B.py -> exit 3, A.py skipped, B.py linted
    assert cli_main(["lint", str(broken), str(buggy)]) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["exit_code"] == 3
    assert [f["rule_id"] for f in report["findings"]] == ["TP004"]
    assert report["findings"][0]["path"] == str(buggy)
    assert len(report["files_skipped"]) == 1
    assert report["files_skipped"][0]["path"] == str(broken)
    assert "SyntaxError" in report["files_skipped"][0]["reason"]

    md_en = render_lint_markdown(report, lang="en")
    assert "Unparseable files skipped: `1`" in md_en
    assert "## Skipped files" in md_en
    assert str(broken) in md_en

    md_ar = render_lint_markdown(report, lang="ar")
    assert "الملفات المتخطاة" in md_ar
    assert str(broken) in md_ar

    # Multi-file CLI lint where remaining file is clean -> exit 0, A.py still recorded in files_skipped
    assert cli_main(["lint", str(broken), str(clean)]) == 0
    clean_report = json.loads(capsys.readouterr().out)
    assert clean_report["findings"] == []
    assert len(clean_report["files_skipped"]) == 1
    assert clean_report["files_skipped"][0]["path"] == str(broken)

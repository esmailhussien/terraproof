"""Processing-level optical checks: rs.scale_applied_once, rs.cloud_mask_applied, rs.temporal_scope.

These compare an input with an output, so they need the raw pixels rather than the sampled
statistics the inspector keeps. Pixels are read at a fixed stride (no random sampling), the
first band only, and with raster scale/offset metadata *not* applied, because the point of
rs.scale_applied_once is to compare stored DN against the declared calibration.

Nothing here proves the processing chain is complete: each check measures one stated
relation between two files and says what it measured.
"""

from __future__ import annotations

import math
from pathlib import Path
import re

import numpy as np
import rasterio

from terraproof.checks.base import FAIL, NOT_RUN, PASS, result
from terraproof.checks.raster import GRID_TOLERANCE, optical_dn_zero
from terraproof.inspect.raster import inspect_raster

# One sample every STRIDE x STRIDE pixels (windowed, so large rasters stay cheap and the
# sample set is identical on every run).
STRIDE = 8

# A sampled pixel agrees with a hypothesis when |observed - expected| <= RTOL * |expected|
# + ATOL. These are generous enough for float32 storage of reflectance and tight enough that
# raw DN and twice-decoded values never fall inside the band around the correct one.
RTOL = 1e-4
ATOL = 1e-6

# The check passes when at least this share of samples agrees with the declared formula.
MIN_MATCH_FRACTION = 0.99

# When earthsearch:boa_offset_applied=true (the documented Earth Search v1 flag indicating the BOA
# offset was already removed from stored pixels, even when raster:bands still carries a stale -0.1
# offset), expected decode offset is always 0.0. Valid non-zero DNs are inspected strictly to
# confirm removal (never to invert to -0.1 on bright desert scenes): >= 1% of valid DNs < 500
# confirms that the +1000 pedestal is absent.
DN_BELOW_500_CONFIRM_FRACTION = 0.01

# Sentinel-2 L2A: (DN - 1000) / 10000, i.e. DN * 0.0001 with offset -0.1.
# Landsat 8/9 Collection 2 Level-2 surface reflectance: DN * 0.0000275 - 0.2.
# A declared unit change after decoding, as an additive constant.
UNIT_CONVERSIONS = {"kelvin-to-celsius": -273.15}

ENCODINGS = {
    "s2-l2a": {"scale": 0.0001, "offset": -0.1},
    "landsat-c2-l2": {"scale": 0.0000275, "offset": -0.2},
}
_LANDSAT_C2_L2_ID = re.compile(r"^L[COTE]0[4-9]_L2S[PR]_")


def _is_landsat_c2_l2_stac(item: dict) -> bool:
    collection = (item.get("collection") or "").strip().lower()
    return collection == "landsat-c2-l2" or bool(_LANDSAT_C2_L2_ID.match((item.get("id") or "").strip()))

# Sentinel-2 Scene Classification Layer classes that must not survive a cloud/shadow mask:
# 3 cloud shadow, 8 cloud medium probability, 9 cloud high probability, 10 thin cirrus.
SCL_CLOUD_CLASSES = (3, 8, 9, 10)
SCL_CLASS_NAMES = {
    0: "no_data",
    1: "saturated_defective",
    2: "dark_area_pixels",
    3: "cloud_shadows",
    4: "vegetation",
    5: "not_vegetated",
    6: "water",
    7: "unclassified",
    8: "cloud_medium_probability",
    9: "cloud_high_probability",
    10: "thin_cirrus",
    11: "snow_ice",
}

# Landsat 8/9 QA_PIXEL bits 1-4: dilated cloud, cirrus, cloud, cloud shadow.
LANDSAT_QA_MASK = 0b11110


def _grid_problems(reference: dict, other: dict) -> list[str]:
    """Reuse the raster.grid_alignment rule: same CRS, same pixel size, same pixel-grid origin."""
    problems = []
    reference_crs = reference["crs"]
    other_crs = other["crs"]
    if reference_crs is None or other_crs is None:
        if reference_crs is not other_crs:
            problems.append("one raster has no CRS")
    elif reference_crs["epsg"] != other_crs["epsg"] or reference_crs["wkt"] != other_crs["wkt"]:
        problems.append(f"CRS of {other['path']} differs from {reference['path']}")
    ref_transform = reference["transform"]
    other_transform = other["transform"]
    if (reference.get("width"), reference.get("height")) != (other.get("width"), other.get("height")):
        problems.append("raster shapes differ")
    if any(not math.isfinite(v) for v in (*ref_transform, *other_transform)):
        return problems + ["non-finite transform"]
    if any(t[i] != 0 for t in (ref_transform, other_transform) for i in (1, 3)):
        return problems + ["rotated or sheared grids are unsupported"]
    if any(abs(a - b) > GRID_TOLERANCE for a, b in zip(ref_transform, other_transform)):
        problems.append("pixel-wise comparison requires identical transforms")
    pixel_x, pixel_y = ref_transform[0], ref_transform[4]
    if pixel_x == 0 or pixel_y == 0:
        problems.append("a raster has no pixel size")
        return problems
    if (
        abs(other_transform[0] - pixel_x) > GRID_TOLERANCE * abs(pixel_x)
        or abs(other_transform[4] - pixel_y) > GRID_TOLERANCE * abs(pixel_y)
    ):
        problems.append(f"pixel size of {other['path']} differs from {reference['path']}")
    offset_x = (other_transform[2] - ref_transform[2]) / pixel_x
    offset_y = (other_transform[5] - ref_transform[5]) / pixel_y
    if abs(offset_x - round(offset_x)) > GRID_TOLERANCE or abs(offset_y - round(offset_y)) > GRID_TOLERANCE:
        problems.append(f"pixel-grid origin of {other['path']} is offset from {reference['path']}")
    return problems


def _raw_window(
    path: str,
    *,
    extra_nodata: float | None = None,
    extra_nodata_int_only: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (values, valid) for a fixed-stride sample of band 1, with no scale/offset applied."""
    with rasterio.open(path) as src:
        if src.crs is None:
            raise ValueError(f"no CRS: {path}")
        raw_dtype = np.dtype(src.dtypes[0])
        data = src.read(1, masked=True, out_shape=src.shape, resampling=rasterio.enums.Resampling.nearest)
    rows = np.arange(0, data.shape[0], STRIDE)
    cols = np.arange(0, data.shape[1], STRIDE)
    sample = data[np.ix_(rows, cols)]
    values = np.ma.getdata(sample).astype(np.float64)
    valid = ~np.ma.getmaskarray(sample)
    if extra_nodata is not None and (not extra_nodata_int_only or raw_dtype.kind in "iu"):
        valid = valid & (values != extra_nodata)
    return values, valid


def _match_fraction(observed: np.ndarray, expected: np.ndarray) -> float:
    if observed.size == 0:
        return 0.0
    with np.errstate(over="ignore", invalid="ignore"):
        within = np.isfinite(observed) & np.isfinite(expected) & (
            np.abs(observed - expected) <= RTOL * np.abs(expected) + ATOL
        )
    return float(np.count_nonzero(within) / observed.size)


def _finite_number(value) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def _parse_s2_baseline(stated) -> tuple[tuple[int, int] | None, str | None]:
    if stated is None:
        return None, None
    text = str(stated).strip()
    if not text:
        return None, f"unreadable s2:processing_baseline {stated!r}"
    major_s, _, minor_s = text.partition(".")
    try:
        return (int(major_s), int(minor_s or 0)), None
    except ValueError:
        return None, f"unreadable s2:processing_baseline {stated!r}"


def _is_sentinel2_stac(stac_item: dict, encoding: str | None) -> bool:
    collection = (stac_item.get("collection") or "").lower()
    item_id = (stac_item.get("id") or "").lower()
    return (
        encoding == "s2-l2a"
        or stac_item.get("s2_processing_baseline") is not None
        or stac_item.get("earthsearch_boa_offset_applied") is not None
        or bool(stac_item.get("earthsearch_properties"))
        or "sentinel-2" in collection
        or item_id.startswith(("s2a_", "s2b_", "s2c_"))
    )


def _is_earthsearch_v1_s2_l2a(stac_item: dict) -> bool:
    """Identify an Earth Search v1 `sentinel-2-l2a` Item from its `self`/`collection` link
    or `earthsearch:*` properties (never from date). Explicitly excludes `sentinel-2-c1-l2a`."""
    collection = (stac_item.get("collection") or "").strip().lower()
    if collection == "sentinel-2-c1-l2a":
        return False
    link_hrefs = [
        str(link.get("href") or "").lower()
        for link in (stac_item.get("links") or [])
        if isinstance(link, dict) and link.get("rel") in ("self", "collection")
    ]
    if any("earth-search.aws.element84.com/v1" in href and "/collections/sentinel-2-c1-l2a" in href for href in link_hrefs):
        return False
    if any("earth-search.aws.element84.com/v1" in href and "/collections/sentinel-2-l2a" in href for href in link_hrefs):
        return True
    has_es_v1_link = any("earth-search.aws.element84.com/v1" in href for href in link_hrefs)
    has_es_props = bool(stac_item.get("earthsearch_properties")) or (
        stac_item.get("earthsearch_boa_offset_applied") is not None
    )
    return collection == "sentinel-2-l2a" and (has_es_v1_link or has_es_props)


def _inspect_s2_dn_pixels(
    reference_input: dict | None,
    *,
    extra_nodata: float | None = None,
) -> dict:
    """Compute bounded-memory DN summary statistics on valid non-zero integer pixels of band 1.

    Used strictly as confirmatory evidence (never to invert an explicit STAC offset flag, because
    bright scenes like desert naturally have no low-DN pixels even after the +1000 offset is
    removed). Records valid count, counts/fractions below 500 and below 1000, exact median, and
    whether >= DN_BELOW_500_CONFIRM_FRACTION (1%) of valid DNs are < 500.
    """
    if not reference_input or reference_input.get("kind") != "raster" or not reference_input.get("path"):
        return {}
    try:
        valid_count = 0
        below_500_count = 0
        below_1000_count = 0
        hist = np.zeros(65536, dtype=np.int64)
        use_hist = True
        fallback_chunks: list[np.ndarray] = []
        with rasterio.open(reference_input["path"]) as src:
            raw_dtype = np.dtype(src.dtypes[0])
            if raw_dtype.kind not in "iu":
                return {}
            for row in range(0, src.height, 256):
                for col in range(0, src.width, 256):
                    window = rasterio.windows.Window(col, row, min(256, src.width - col), min(256, src.height - row))
                    raw = src.read(1, window=window, masked=True)
                    raw_arr = np.ma.getdata(raw)
                    valid = ~np.ma.getmaskarray(raw) & np.isfinite(raw_arr) & (raw_arr != 0)
                    if extra_nodata is not None and extra_nodata != 0.0:
                        valid = valid & (raw_arr != extra_nodata)
                    if not np.any(valid):
                        continue
                    vals = raw_arr[valid]
                    valid_count += int(vals.size)
                    below_500_count += int(np.count_nonzero(vals < 500))
                    below_1000_count += int(np.count_nonzero(vals < 1000))
                    if use_hist:
                        vmin = int(vals.min())
                        vmax = int(vals.max())
                        if 0 <= vmin and vmax < 65536:
                            hist += np.bincount(vals.astype(np.int64), minlength=65536)
                        else:
                            use_hist = False
                            fallback_chunks.append(vals.astype(np.float64))
                    else:
                        fallback_chunks.append(vals.astype(np.float64))
    except (OSError, ValueError, rasterio.errors.RasterioError):
        return {}

    if valid_count == 0:
        return {
            "dn_valid_count": 0,
            "dn_below_500_count": 0,
            "dn_below_500_fraction": None,
            "dn_below_1000_count": 0,
            "dn_below_1000_fraction": None,
            "dn_median": None,
            "pixel_confirmed_offset_removed": False,
        }

    if use_hist:
        cumsum = np.cumsum(hist)
        if valid_count % 2 == 1:
            dn_median = float(np.searchsorted(cumsum, valid_count // 2 + 1))
        else:
            lo = int(np.searchsorted(cumsum, valid_count // 2))
            hi = int(np.searchsorted(cumsum, valid_count // 2 + 1))
            dn_median = 0.5 * (lo + hi)
    else:
        # Combine any earlier histogram entries with out-of-range chunks for an exact median.
        parts = list(fallback_chunks)
        nonzero_idx = np.flatnonzero(hist)
        if nonzero_idx.size:
            parts.append(np.repeat(nonzero_idx.astype(np.float64), hist[nonzero_idx]))
        dn_median = float(np.median(np.concatenate(parts)))

    below_500_fraction = below_500_count / valid_count
    below_1000_fraction = below_1000_count / valid_count
    return {
        "dn_valid_count": valid_count,
        "dn_below_500_count": below_500_count,
        "dn_below_500_fraction": below_500_fraction,
        "dn_below_1000_count": below_1000_count,
        "dn_below_1000_fraction": below_1000_fraction,
        "dn_median": dn_median,
        "pixel_confirmed_offset_removed": below_500_fraction >= DN_BELOW_500_CONFIRM_FRACTION,
    }


def _resolve_stac_calibration(
    stac_item: dict,
    stac_asset: str | None,
    reference_input: dict | None,
    encoding: str | None,
    declared_scale: float | None,
    declared_offset: float | None,
) -> tuple[dict | None, str | None, dict]:
    """Resolve (scale, offset, source_nodata) strictly from real STAC metadata.

    Uses only explicit STAC fields: `s2:processing_baseline`, `earthsearch:boa_offset_applied`,
    asset `raster:bands` / STAC 1.1 `bands`, and `collection`. Acquisition dates are never used.
    Returns `(resolved, error_message, stac_evidence)`. Any missing or conflicting metadata yields
    `resolved=None` so the check reports `not-run` rather than guessing or passing.
    """
    if stac_item.get("kind") != "stac":
        return None, f"stac_item must be a local STAC Item JSON file, got {stac_item.get('kind')!r}.", {
            "stac_item": stac_item.get("path"),
        }

    collection = stac_item.get("collection")
    baseline_raw = stac_item.get("s2_processing_baseline")
    boa_applied = stac_item.get("earthsearch_boa_offset_applied")
    assets = stac_item.get("assets") or {}
    is_s2 = _is_sentinel2_stac(stac_item, encoding)

    meta = {
        "stac_item": stac_item.get("path"),
        "stac_item_id": stac_item.get("id"),
        "stac_collection": collection,
        "stac_asset": stac_asset,
        "s2_processing_baseline": baseline_raw,
        "earthsearch_boa_offset_applied": boa_applied,
    }

    if boa_applied is not None and not isinstance(boa_applied, bool):
        return None, f"STAC property earthsearch:boa_offset_applied must be boolean, got {boa_applied!r}.", meta

    baseline_ver, baseline_err = _parse_s2_baseline(baseline_raw)
    if baseline_err:
        return None, f"Cannot resolve calibration from STAC Item: {baseline_err}.", meta
    baseline_post04 = None if baseline_ver is None else (baseline_ver >= (4, 0))

    # Extract asset band scale/offset/nodata from explicit stac_asset, href filename match, or consistent reflectance assets.
    chosen_asset = stac_asset
    asset_bands: list[dict] = []
    if chosen_asset is not None:
        if chosen_asset not in assets:
            return None, f"STAC Item {stac_item.get('path')} has no asset {chosen_asset!r}.", meta
        asset_bands = assets[chosen_asset].get("bands") or []
    else:
        if reference_input and reference_input.get("path"):
            ref_name = Path(reference_input["path"]).name.lower()
            href_matches = [
                key for key, asset in assets.items()
                if isinstance(asset.get("href"), str)
                and Path(asset["href"].split("?", 1)[0]).name.lower() == ref_name
            ]
            if len(href_matches) == 1:
                chosen_asset = href_matches[0]
                asset_bands = assets[chosen_asset].get("bands") or []
        if chosen_asset is None:
            # Pool reflectance bands (scale != 1) across assets when unambiguous.
            for asset in assets.values():
                for b in asset.get("bands") or []:
                    sc = _finite_number(b.get("scale"))
                    if sc is not None and sc != 1.0:
                        asset_bands.append(b)
    meta["stac_asset"] = chosen_asset

    scales = {round(sc, 12) for b in asset_bands if (sc := _finite_number(b.get("scale"))) is not None and sc != 1.0}
    offsets = {round(of, 9) for b in asset_bands if (of := _finite_number(b.get("offset"))) is not None}
    nodatas = {nd for b in asset_bands if (nd := _finite_number(b.get("nodata"))) is not None}

    if len(scales) > 1:
        return None, (
            f"STAC Item assets disagree on band scale ({sorted(scales)}); declare stac_asset to select one band."
        ), meta
    if len(offsets) > 1:
        return None, (
            f"STAC Item assets disagree on band offset ({sorted(offsets)}); declare stac_asset to select one band."
        ), meta
    if len(nodatas) > 1:
        return None, (
            f"STAC Item assets disagree on band nodata ({sorted(nodatas)}); declare stac_asset to select one band."
        ), meta

    asset_scale = next(iter(scales), None)
    asset_offset = next(iter(offsets), None)
    asset_nodata = next(iter(nodatas), None)
    meta["stac_asset_scale"] = asset_scale
    meta["stac_asset_offset"] = asset_offset
    meta["stac_asset_nodata"] = asset_nodata

    # Check whether the raw DN file itself carries non-identity GDAL scale/offset that disagrees with STAC.
    ref_band = ((reference_input or {}).get("bands") or [{}])[0]
    ref_scale = _finite_number(ref_band.get("scale"))
    ref_offset = _finite_number(ref_band.get("offset"))
    if ref_scale == 1.0:
        ref_scale = None
    if ref_offset == 0.0:
        ref_offset = None

    # 1. Resolve scale.
    stac_scale = asset_scale if asset_scale is not None else (0.0001 if is_s2 else None)
    if stac_scale is None and declared_scale is None:
        return None, (
            "STAC Item declares no raster:bands scale and is not identified as Sentinel-2 L2A; "
            "declare decode_scale or stac_asset."
        ), meta
    if declared_scale is not None and stac_scale is not None and not math.isclose(declared_scale, stac_scale, rel_tol=1e-9, abs_tol=1e-12):
        return None, (
            f"Conflicting calibration metadata: declared decode_scale ({declared_scale:g}) contradicts "
            f"STAC scale ({stac_scale:g})."
        ), meta
    resolved_scale = declared_scale if declared_scale is not None else stac_scale
    if ref_scale is not None and not math.isclose(ref_scale, resolved_scale, rel_tol=1e-9, abs_tol=1e-12):
        return None, (
            f"Conflicting calibration metadata: input raster band scale ({ref_scale:g}) contradicts "
            f"STAC scale ({resolved_scale:g})."
        ), meta

    # 2. Resolve offset strictly from explicit metadata (NEVER from datetime).
    # For Sentinel-2 rasters, also record DN distribution stats (below 500, below 1000, median) as
    # confirmatory evidence; pixels NEVER invert earthsearch:boa_offset_applied=true (bright scenes
    # like desert naturally have no low DNs even when the offset was removed).
    pixel_ev = _inspect_s2_dn_pixels(reference_input, extra_nodata=asset_nodata) if is_s2 else {}
    if pixel_ev:
        meta.update(pixel_ev)

    stac_offset: float | None = None
    offset_reason: str | None = None
    is_es_v1_l2a = _is_earthsearch_v1_s2_l2a(stac_item)
    if is_es_v1_l2a:
        meta["earthsearch_v1_s2_l2a"] = True

    if boa_applied is True:
        if asset_offset is not None and math.isclose(asset_offset, -0.1, abs_tol=1e-9):
            if baseline_post04 is False:
                return None, (
                    f"Conflicting Sentinel-2 offset metadata: s2:processing_baseline={baseline_raw} (< 04.00) "
                    f"contradicts earthsearch:boa_offset_applied=true with asset raster:bands offset {asset_offset:g}."
                ), meta
            # Real Earth Search v1 sentinel-2-l2a items carry earthsearch:boa_offset_applied=true
            # alongside a stale raster:bands offset=-0.1. The boa_offset_applied flag is authoritative
            # (expected decode offset = 0.0); pixels only confirm removal (>= 1% valid DNs < 500),
            # never invert it.
            stac_offset = 0.0
            if pixel_ev.get("pixel_confirmed_offset_removed"):
                offset_reason = (
                    f"earthsearch:boa_offset_applied=true (expected offset 0; stale raster:bands offset -0.1 "
                    f"superseded; confirmed by pixels: {pixel_ev['dn_below_500_count']}/{pixel_ev['dn_valid_count']} "
                    f"({pixel_ev['dn_below_500_fraction']:.2%}) valid DNs < 500, median {pixel_ev['dn_median']:g})"
                )
            else:
                offset_reason = (
                    "earthsearch:boa_offset_applied=true (expected offset 0; stale raster:bands offset -0.1 "
                    "superseded by documented Earth Search v1 flag)"
                )
        elif asset_offset is not None and not math.isclose(asset_offset, 0.0, abs_tol=1e-9):
            return None, (
                f"Conflicting Sentinel-2 offset metadata: earthsearch:boa_offset_applied is true "
                f"but asset raster:bands declares offset {asset_offset:g}."
            ), meta
        else:
            stac_offset = 0.0
            if pixel_ev.get("pixel_confirmed_offset_removed"):
                offset_reason = (
                    f"earthsearch:boa_offset_applied=true (expected offset 0; confirmed by pixels: "
                    f"{pixel_ev['dn_below_500_count']}/{pixel_ev['dn_valid_count']} "
                    f"({pixel_ev['dn_below_500_fraction']:.2%}) valid DNs < 500, median {pixel_ev['dn_median']:g})"
                )
            else:
                offset_reason = "earthsearch:boa_offset_applied=true (BOA offset already applied to stored pixels)"
    elif is_es_v1_l2a and baseline_post04 is True:
        # Earth Search v1 sentinel-2-l2a Items with baseline >= 04.00 and earthsearch:boa_offset_applied
        # false or missing frequently still serve pixels with the +1000 BOA offset already removed
        # (even when raster:bands declares offset -0.1). Trust pixels only when they confirm removal
        # (>= 1% valid DN < 500); otherwise return not-run (never pass, never fail assuming -0.1).
        if asset_offset is not None and not (
            math.isclose(asset_offset, -0.1, abs_tol=1e-9) or math.isclose(asset_offset, 0.0, abs_tol=1e-9)
        ):
            return None, (
                f"Conflicting Sentinel-2 offset metadata: Earth Search v1 sentinel-2-l2a item declares "
                f"unexpected asset raster:bands offset {asset_offset:g}."
            ), meta
        if pixel_ev.get("pixel_confirmed_offset_removed"):
            stac_offset = 0.0
            meta["boa_flag_overridden_by_pixels"] = True
            flag_label = "false" if boa_applied is False else "missing"
            offset_reason = (
                f"earthsearch v1 sentinel-2-l2a: earthsearch:boa_offset_applied={flag_label} overridden by "
                f"pixels ({pixel_ev['dn_below_500_count']}/{pixel_ev['dn_valid_count']} "
                f"({pixel_ev['dn_below_500_fraction']:.2%}) valid DNs < 500, median {pixel_ev['dn_median']:g}; "
                "expected offset 0)"
            )
        else:
            meta["boa_flag_overridden_by_pixels"] = False
            flag_label = "false" if boa_applied is False else "missing"
            return None, (
                f"Unreliable Sentinel-2 offset metadata: Earth Search v1 sentinel-2-l2a item (baseline "
                f"{baseline_raw}) has earthsearch:boa_offset_applied={flag_label}, where stored pixels "
                "often already have the +1000 BOA offset removed despite raster:bands offset -0.1, and "
                "the reference DN pixels do not confirm removal (< 1% valid DNs < 500); offset cannot be decided."
            ), meta
    elif boa_applied is False:
        if baseline_post04 is True:
            if asset_offset is not None and not math.isclose(asset_offset, -0.1, abs_tol=1e-9):
                return None, (
                    f"Conflicting Sentinel-2 offset metadata: s2:processing_baseline={baseline_raw} (>= 04.00) with "
                    f"earthsearch:boa_offset_applied=false implies offset -0.1, but asset raster:bands declares {asset_offset:g}."
                ), meta
            stac_offset = -0.1
            offset_reason = f"s2:processing_baseline={baseline_raw} (>= 04.00) with earthsearch:boa_offset_applied=false"
        elif baseline_post04 is False:
            if asset_offset is not None and not math.isclose(asset_offset, 0.0, abs_tol=1e-9):
                return None, (
                    f"Conflicting Sentinel-2 offset metadata: s2:processing_baseline={baseline_raw} (< 04.00) "
                    f"implies offset 0, but asset raster:bands declares {asset_offset:g}."
                ), meta
            stac_offset = 0.0
            offset_reason = f"s2:processing_baseline={baseline_raw} (< 04.00) with earthsearch:boa_offset_applied=false"
        elif asset_offset is not None:
            stac_offset = asset_offset
            offset_reason = f"asset raster:bands offset {asset_offset:g}"
        else:
            return None, (
                "Missing Sentinel-2 offset metadata: earthsearch:boa_offset_applied is false, but neither "
                "s2:processing_baseline nor asset raster:bands offset is declared (acquisition dates are never used)."
            ), meta
    else:
        # earthsearch:boa_offset_applied not present (e.g. Planetary Computer, ESA CDSE, or generic STAC).
        if baseline_post04 is True:
            if asset_offset is not None and not math.isclose(asset_offset, -0.1, abs_tol=1e-9):
                return None, (
                    f"Conflicting Sentinel-2 offset metadata: s2:processing_baseline={baseline_raw} (>= 04.00) implies "
                    f"offset -0.1, but asset raster:bands declares {asset_offset:g} without earthsearch:boa_offset_applied=true."
                ), meta
            stac_offset = -0.1
            offset_reason = f"s2:processing_baseline={baseline_raw} (>= 04.00)"
        elif baseline_post04 is False:
            if asset_offset is not None and not math.isclose(asset_offset, 0.0, abs_tol=1e-9):
                return None, (
                    f"Conflicting Sentinel-2 offset metadata: s2:processing_baseline={baseline_raw} (< 04.00) implies "
                    f"offset 0, but asset raster:bands declares {asset_offset:g}."
                ), meta
            stac_offset = 0.0
            offset_reason = f"s2:processing_baseline={baseline_raw} (< 04.00)"
        elif asset_offset is not None:
            stac_offset = asset_offset
            offset_reason = f"asset raster:bands offset {asset_offset:g}"
        else:
            return None, (
                "Missing Sentinel-2 offset metadata: STAC Item states none of s2:processing_baseline, "
                "earthsearch:boa_offset_applied, or asset raster:bands offset (acquisition dates are never used)."
            ), meta

    if declared_offset is not None and not math.isclose(declared_offset, stac_offset, abs_tol=1e-9):
        return None, (
            f"Conflicting Sentinel-2 offset metadata: declared decode_offset ({declared_offset:g}) contradicts "
            f"STAC-resolved offset ({stac_offset:g} from {offset_reason})."
        ), meta
    resolved_offset = declared_offset if declared_offset is not None else stac_offset
    if ref_offset is not None and not math.isclose(ref_offset, resolved_offset, abs_tol=1e-9):
        return None, (
            f"Conflicting calibration metadata: input raster band offset ({ref_offset:g}) contradicts "
            f"STAC-resolved offset ({resolved_offset:g})."
        ), meta

    # 3. Resolve source nodata value (Sentinel-2 DN 0 is always NO_DATA by product specification).
    if asset_nodata is not None:
        extra_nodata: float | None = asset_nodata
        extra_nodata_int_only = False
    elif is_s2 or _is_landsat_c2_l2_stac(stac_item):
        extra_nodata = 0.0
        extra_nodata_int_only = True
    else:
        extra_nodata = None
        extra_nodata_int_only = False

    meta["offset_resolution"] = offset_reason
    meta["source_nodata_value"] = extra_nodata
    resolved = {
        "scale": resolved_scale,
        "offset": resolved_offset,
        "scale_source": f"STAC Item ({offset_reason})",
        "extra_nodata": extra_nodata,
        "extra_nodata_int_only": extra_nodata_int_only,
        "is_sentinel2": is_s2,
    }
    return resolved, None, meta


def check_scale_applied_once(
    output: dict,
    reference_input: dict | None,
    encoding: str | None = None,
    scale: float | None = None,
    offset: float | None = None,
    full_scan: bool = False,
    unit_conversion: str | None = None,
    *,
    stac_item: dict | None = None,
    stac_asset: str | None = None,
) -> list:
    """Compare output pixels with `reference_input` DN through one declared calibration.

    The expected value is DN * scale + offset, plus a declared `unit_conversion` (for example
    kelvin-to-celsius). `scale`/`offset` come from a local STAC Item (`stac_item` / `stac_asset`),
    the input's own raster metadata, caller-declared `decode_scale`/`decode_offset`, or `encoding`
    (s2-l2a, landsat-c2-l2). The output is compared against that formula once, against the raw DN
    (decoding not applied), against the formula applied twice, and (for Sentinel-2) against missing
    or doubly applied baseline-04.00 offsets (-0.1).

    The Sentinel-2 L2A offset is not a property of the product alone: ESA's DNs carry -0.1 only
    from processing baseline 04.00, and some distributions (Earth Search v1 sentinel-2-l2a) already
    applied it (`earthsearch:boa_offset_applied: true`). Supply `stac_item` so Terraproof resolves
    scale, offset, and DN 0 nodata strictly from real STAC metadata (never from acquisition date),
    or declare `decode_offset` explicitly. Conflicting or missing metadata yields `not-run`.
    """
    if stac_item is not None:
        resolved, error, stac_meta = _resolve_stac_calibration(
            stac_item, stac_asset, reference_input, encoding, scale, offset
        )
        if error is not None or resolved is None:
            return [result(
                "rs.scale_applied_once",
                NOT_RUN,
                error or "Cannot resolve calibration from STAC Item.",
                output=output.get("path"),
                reference_input=reference_input.get("path") if reference_input else None,
                encoding=encoding,
                **stac_meta,
            )]
        return _scale_applied_once(
            output,
            reference_input,
            None,
            resolved["scale"],
            resolved["offset"],
            full_scan,
            unit_conversion,
            scale_source_override=resolved["scale_source"],
            extra_nodata=resolved["extra_nodata"],
            extra_nodata_int_only=resolved["extra_nodata_int_only"],
            extra_evidence=stac_meta,
            is_sentinel2=resolved["is_sentinel2"],
        )

    if encoding == "s2-l2a":
        scale = ENCODINGS[encoding]["scale"] if scale is None else scale
        if offset is not None:
            return _scale_applied_once(
                output, reference_input, None, scale, offset, full_scan, unit_conversion,
                extra_nodata=0.0, extra_nodata_int_only=True, is_sentinel2=True,
            )
        trials = {candidate: _scale_applied_once(
            output, reference_input, None, scale, candidate, full_scan, unit_conversion,
            extra_nodata=0.0, extra_nodata_int_only=True, is_sentinel2=True,
        ) for candidate in (-0.1, 0.0)}
        matched = [candidate for candidate, found in trials.items() if any(r.status == PASS for r in found)]
        if not matched:
            return [result("rs.scale_applied_once", r.status, r.message, encoding=encoding,
                           **{k: v for k, v in r.evidence.items() if k != "encoding"}) for r in trials[-0.1]]
        evidence = {k: v for k, v in trials[matched[0]][0].evidence.items() if k != "encoding"}
        return [result("rs.scale_applied_once", NOT_RUN,
                       f"The output matches the s2-l2a decode with offset {matched[0]:g}, but the preset cannot tell "
                       "which offset is right: ESA's DNs carry -0.1 only from processing baseline 04.00, and some "
                       "distributions (Earth Search sentinel-2-l2a) already applied it. Declare decode_offset or supply stac_item.",
                       encoding=encoding, matched_offset=matched[0], missing_bindings=["decode_offset"], **evidence)]
    band = ((reference_input or {}).get("bands") or [{}])[0]
    dn_zero = encoding == "landsat-c2-l2" or optical_dn_zero(
        band.get("dtype", ""), band.get("scale", 1.0), band.get("offset", 0.0))
    return _scale_applied_once(output, reference_input, encoding, scale, offset, full_scan, unit_conversion,
                               extra_nodata=0.0 if dn_zero else None, extra_nodata_int_only=dn_zero)


def _scale_applied_once(
    output,
    reference_input,
    encoding,
    scale,
    offset,
    full_scan,
    unit_conversion,
    *,
    scale_source_override: str | None = None,
    extra_nodata: float | None = None,
    extra_nodata_int_only: bool = False,
    extra_evidence: dict | None = None,
    is_sentinel2: bool = False,
) -> list:
    if unit_conversion is not None and unit_conversion not in UNIT_CONVERSIONS:
        return [result("rs.scale_applied_once", NOT_RUN, f"Unknown unit_conversion '{unit_conversion}'. Known: "
                       f"{', '.join(UNIT_CONVERSIONS)}.", output=output["path"], unit_conversion=unit_conversion,
                       **(extra_evidence or {}))]
    add = UNIT_CONVERSIONS.get(unit_conversion, 0.0)
    if full_scan:
        from terraproof.checks.processing_full import calibration
        return calibration(
            output, reference_input, encoding, scale, offset, add=add, unit_conversion=unit_conversion,
            scale_source=scale_source_override, extra_nodata=extra_nodata,
            extra_nodata_int_only=extra_nodata_int_only, extra_evidence=extra_evidence,
            is_sentinel2=is_sentinel2,
        )
    if reference_input is None:
        return [
            result(
                "rs.scale_applied_once",
                NOT_RUN,
                f"No input DN dataset was given, so the scale and offset applied when writing "
                f"{output['path']} could not be compared with the input.",
                output=output["path"],
                reference_input=None,
                **(extra_evidence or {}),
            )
        ]

    if reference_input.get("kind") != "raster":
        return [
            result(
                "rs.scale_applied_once",
                NOT_RUN,
                f"Scale-applied-once needs a raster input DN dataset, but {reference_input.get('path')} "
                f"is a {reference_input.get('kind')} dataset.",
                output=output["path"],
                reference_input=reference_input.get("path"),
                **(extra_evidence or {}),
            )
        ]

    if encoding is not None and encoding not in ENCODINGS:
        return [
            result(
                "rs.scale_applied_once",
                NOT_RUN,
                f"Unknown encoding '{encoding}'. Known encodings: {', '.join(sorted(ENCODINGS))}.",
                output=output["path"],
                reference_input=reference_input["path"],
                encoding=encoding,
                **(extra_evidence or {}),
            )
        ]

    grid_problems = _grid_problems(reference_input, output)
    if grid_problems:
        return [
            result(
                "rs.scale_applied_once",
                NOT_RUN,
                f"Output {output['path']} and input {reference_input['path']} are not on the same grid "
                f"({'; '.join(grid_problems)}), so no pixel-wise comparison is possible.",
                output=output["path"],
                reference_input=reference_input["path"],
                problems=grid_problems,
                **(extra_evidence or {}),
            )
        ]

    if encoding is not None:
        scale, offset = ENCODINGS[encoding]["scale"], ENCODINGS[encoding]["offset"]
        scale_source = scale_source_override or f"encoding '{encoding}'"
    else:
        band = (reference_input.get("bands") or [{}])[0]
        declared = scale is not None or offset is not None
        scale = band.get("scale") if scale is None else scale
        offset = band.get("offset") if offset is None else offset
        scale_source = scale_source_override or ("declared calibration" if declared else "input raster metadata")

    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (scale, offset)):
        return [
            result(
                "rs.scale_applied_once",
                NOT_RUN,
                f"Calibration from {scale_source} is missing or not finite (scale={scale}, offset={offset}); "
                "the decoded expectation cannot be computed.",
                output=output["path"],
                reference_input=reference_input["path"],
                scale=scale,
                offset=offset,
                scale_source=scale_source,
                **(extra_evidence or {}),
            )
        ]

    try:
        dn, dn_valid = _raw_window(
            reference_input["path"], extra_nodata=extra_nodata, extra_nodata_int_only=extra_nodata_int_only
        )
        out, out_valid = _raw_window(output["path"])
        # Nodata preservation is exhaustive (including pixels off the numeric stride).
        # Read bounded windows; extra output masks from QA are deliberately allowed.
        lost_nodata = 0
        lost_dn_zero = 0
        with rasterio.open(reference_input["path"]) as src, rasterio.open(output["path"]) as dst:
            if src.shape != dst.shape or dn.shape != out.shape:
                raise ValueError("input and output shapes differ")
            raw_dtype = np.dtype(src.dtypes[0])
            apply_extra = extra_nodata is not None and (not extra_nodata_int_only or raw_dtype.kind in "iu")
            for row in range(0, src.height, 256):
                for col in range(0, src.width, 256):
                    window = rasterio.windows.Window(col, row, min(256, src.width - col), min(256, src.height - row))
                    raw = src.read(1, window=window, masked=True)
                    decoded = dst.read(1, window=window, masked=True)
                    raw_arr = np.ma.getdata(raw)
                    source_invalid = np.ma.getmaskarray(raw) | ~np.isfinite(raw_arr)
                    output_valid = ~np.ma.getmaskarray(decoded) & np.isfinite(np.ma.getdata(decoded))
                    if apply_extra:
                        extra_mask = raw_arr == extra_nodata
                        source_invalid = source_invalid | extra_mask
                        if extra_nodata == 0.0:
                            lost_dn_zero += int(np.count_nonzero(extra_mask & output_valid))
                    lost_nodata += int(np.count_nonzero(source_invalid & output_valid))
    except (ValueError, rasterio.errors.RasterioIOError) as error:
        return [
            result(
                "rs.scale_applied_once",
                NOT_RUN,
                f"Cannot read stored pixel values: {error}",
                output=output["path"],
                reference_input=reference_input["path"],
                **(extra_evidence or {}),
            )
        ]

    if lost_nodata:
        nodata_ev = {
            "output": output["path"],
            "reference_input": reference_input["path"],
            "scale": scale,
            "offset": offset,
            "scale_source": scale_source,
            "unmasked_source_nodata_pixels": lost_nodata,
            "mask_scope": "all band-1 pixels",
            **(extra_evidence or {}),
        }
        if lost_dn_zero:
            nodata_ev["unmasked_dn_zero_pixels"] = lost_dn_zero
            msg = (
                f"{lost_dn_zero} source DN 0 (nodata) pixel(s) became valid output pixels "
                f"({lost_nodata} total unmasked source nodata pixels); mask DN 0 before decoding or computing statistics."
            )
        else:
            msg = "Source nodata became valid output pixels; calibration must preserve the source mask."
        return [result("rs.scale_applied_once", FAIL, msg, **nodata_ev)]

    keep = dn_valid & out_valid & np.isfinite(dn) & np.isfinite(out)
    sampled = int(np.count_nonzero(keep))
    evidence = {
        "output": output["path"],
        "reference_input": reference_input["path"],
        "scale": scale,
        "offset": offset,
        "scale_source": scale_source,
        "encoding": encoding,
        "unit_conversion": unit_conversion,
        "stride": STRIDE,
        "tolerance": {"rtol": RTOL, "atol": ATOL},
        "min_match_fraction": MIN_MATCH_FRACTION,
        "sampled_pixels": sampled,
        **(extra_evidence or {}),
    }
    if sampled == 0:
        return [
            result(
                "rs.scale_applied_once",
                NOT_RUN,
                f"No pixel of {output['path']} is valid in both it and {reference_input['path']}; "
                "no pixel-wise comparison is possible.",
                **evidence,
            )
        ]

    dn_k, out_k = dn[keep], out[keep]
    with np.errstate(over="ignore", invalid="ignore"):
        decoded = dn_k * scale + offset
        once = decoded + add
        twice = decoded * scale + offset + add
    if not np.all(np.isfinite(once)):
        return [result(
            "rs.scale_applied_once", NOT_RUN,
            "Calibration produces non-finite expectations; no numeric comparison is possible.",
            **evidence,
        )]
    matched_once = _match_fraction(out_k, once)
    matched_twice = _match_fraction(out_k, twice)
    matched_raw = _match_fraction(out_k, dn_k)
    evidence.update(
        {
            "matched_once_fraction": matched_once,
            "matched_twice_fraction": matched_twice,
            "matched_raw_dn_fraction": matched_raw,
            "observed_min": float(out_k.min()),
            "observed_max": float(out_k.max()),
            "expected_min": float(once.min()),
            "expected_max": float(once.max()),
        }
    )
    if is_sentinel2:
        matched_extra_offset = _match_fraction(out_k, once - 0.1)
        matched_missing_offset = _match_fraction(out_k, once + 0.1)
        evidence["matched_extra_boa_offset_fraction"] = matched_extra_offset
        evidence["matched_missing_boa_offset_fraction"] = matched_missing_offset

    if matched_once >= MIN_MATCH_FRACTION:
        return [
            result(
                "rs.scale_applied_once",
                PASS,
                f"{matched_once:.4%} of {sampled} sampled pixels of {output['path']} equal "
                f"DN x {scale:g} + {offset:g} from {scale_source} within rel {RTOL:g} / abs {ATOL:g}. "
                "This compares stored pixels on a fixed stride; it does not verify any other processing step.",
                **evidence,
            )
        ]
    if matched_raw >= MIN_MATCH_FRACTION:
        relation = "equals the raw input DN (calibration not applied)"
    elif matched_twice >= MIN_MATCH_FRACTION:
        relation = "equals the calibration applied twice"
    elif is_sentinel2 and evidence.get("matched_extra_boa_offset_fraction", 0.0) >= MIN_MATCH_FRACTION:
        relation = (
            "is shifted by -0.1 reflectance (-1000 DN) relative to expected (baseline-04.00 BOA offset "
            "applied twice or subtracted from pixels whose catalog already removed it)"
        )
    elif is_sentinel2 and evidence.get("matched_missing_boa_offset_fraction", 0.0) >= MIN_MATCH_FRACTION:
        relation = (
            "is shifted by +0.1 reflectance (+1000 DN) relative to expected (baseline-04.00 BOA offset "
            "-1000 DN / -0.1 reflectance was omitted)"
        )
    else:
        relation = (
            f"matches neither the decoded values (DN x {scale:g} + {offset:g}) nor the raw DN nor the "
            "doubly decoded values; the observed relation to the input is unclassified"
        )
    return [
        result(
            "rs.scale_applied_once",
            FAIL,
            f"Only {matched_once:.4%} of {sampled} sampled pixels of {output['path']} equal "
            f"DN x {scale:g} + {offset:g} from {scale_source} (threshold {MIN_MATCH_FRACTION:.0%}); the output {relation}.",
            **evidence,
        )
    ]


def _flagged(qa_path: str, qa_kind: str) -> tuple[np.ndarray, np.ndarray]:
    """Return (values, flagged) on a fixed stride for an SCL or Landsat QA_PIXEL raster."""
    with rasterio.open(qa_path) as src:
        data = src.read(1, masked=True, out_shape=src.shape, resampling=rasterio.enums.Resampling.nearest)
    rows = np.arange(0, data.shape[0], STRIDE)
    cols = np.arange(0, data.shape[1], STRIDE)
    sample = np.ma.getdata(data)[np.ix_(rows, cols)].astype(np.float64)
    if qa_kind == "s2-scl":
        flagged = np.isin(np.rint(sample), SCL_CLOUD_CLASSES)
    elif qa_kind == "landsat-qa-pixel":
        flagged = (np.rint(sample).astype(np.int64) & LANDSAT_QA_MASK) != 0
    else:
        raise ValueError(f"unknown qa_kind: {qa_kind}")
    return sample, flagged


def check_cloud_mask_applied(output: dict, qa_path: str | None, qa_kind: str | None, *, full_scan: bool = False,
                             keep_codes: list | None = None, qa_source: str | None = None,
                             valid_value: float | None = None) -> list:
    """Every cloud/shadow-flagged pixel of the QA raster must be nodata in the output.

    Masked pixels are those that are nodata in the output, or NaN, or outside the declared
    scale/offset reading: the check cannot claim a pixel was masked when it holds a value.
    A declared validity mask (`valid_value`) is read in full: a pixel is unmasked only where it
    holds that value.
    """
    if full_scan or valid_value is not None or (qa_kind == "s2-scl" and keep_codes is not None):
        from terraproof.checks.processing_full import cloud_mask
        return cloud_mask(output, qa_path, qa_kind, keep_codes, qa_source, valid_value)
    if qa_kind == "keep-codes":
        return [result("rs.cloud_mask_applied", NOT_RUN, "Declared keep-codes QA rules are checked with "
                       "processing_full_scan.", output=output["path"], qa_path=qa_path, qa_kind=qa_kind)]
    if qa_path is None or qa_kind is None:
        return [
            result(
                "rs.cloud_mask_applied",
                NOT_RUN,
                "No QA raster given (qa_path and qa_kind are both required to check that cloud and shadow "
                "pixels were masked).",
                output=output["path"],
                qa_path=qa_path,
                qa_kind=qa_kind,
            )
        ]
    if qa_kind not in ("s2-scl", "landsat-qa-pixel"):
        return [
            result(
                "rs.cloud_mask_applied",
                NOT_RUN,
                f"Unknown QA kind '{qa_kind}'. Known kinds: s2-scl, landsat-qa-pixel.",
                output=output["path"],
                qa_path=qa_path,
                qa_kind=qa_kind,
            )
        ]

    try:
        qa_dataset = inspect_raster(qa_path)
    except Exception as error:  # a missing or unreadable QA raster is not a masking verdict
        return [
            result(
                "rs.cloud_mask_applied",
                NOT_RUN,
                f"Cannot inspect the QA raster {qa_path}: {error}",
                output=output["path"],
                qa_path=qa_path,
                qa_kind=qa_kind,
            )
        ]

    grid_problems = _grid_problems(qa_dataset, output)
    if grid_problems:
        return [
            result(
                "rs.cloud_mask_applied",
                NOT_RUN,
                f"QA raster {qa_path} and output {output['path']} are not aligned ({'; '.join(grid_problems)}), "
                "so QA pixels cannot be compared with output pixels.",
                output=output["path"],
                qa_path=qa_path,
                qa_kind=qa_kind,
                problems=grid_problems,
            )
        ]

    if qa_kind == "s2-scl":
        criteria = f"Sentinel-2 SCL classes {', '.join(str(c) for c in SCL_CLOUD_CLASSES)}"
    else:
        criteria = "Landsat QA_PIXEL bits 1-4 (dilated cloud, cirrus, cloud, cloud shadow)"
    evidence = {
        "output": output["path"],
        "qa_path": qa_path,
        "qa_kind": qa_kind,
        "flagged_criteria": criteria,
        "stride": STRIDE,
    }

    try:
        _, flagged = _flagged(qa_path, qa_kind)
        out, out_valid = _raw_window(output["path"])
    except Exception as error:
        return [
            result(
                "rs.cloud_mask_applied",
                NOT_RUN,
                f"Cannot read stored pixel values: {error}",
                **evidence,
            )
        ]
    if flagged.shape != out.shape:
        return [
            result(
                "rs.cloud_mask_applied",
                NOT_RUN,
                f"Sampled QA and output shapes differ ({flagged.shape} vs {out.shape}); the grids are not comparable.",
                **evidence,
            )
        ]

    flagged_pixels = int(np.count_nonzero(flagged))
    evidence["flagged_pixels"] = flagged_pixels
    if flagged_pixels == 0:
        return [
            result(
                "rs.cloud_mask_applied",
                NOT_RUN,
                f"The QA raster {qa_path} flags no pixels matching {criteria} on the sampled stride, so "
                "nothing can be confirmed about masking.",
                **evidence,
            )
        ]

    unmasked = flagged & out_valid & np.isfinite(out)
    unmasked_count = int(np.count_nonzero(unmasked))
    evidence["unmasked_flagged_pixels"] = unmasked_count
    evidence["unmasked_fraction"] = unmasked_count / flagged_pixels
    if unmasked_count == 0:
        return [
            result(
                "rs.cloud_mask_applied",
                PASS,
                f"All {flagged_pixels} sampled pixels flagged as {criteria} are nodata or NaN in "
                f"{output['path']}. This samples one pixel every {STRIDE}x{STRIDE}; it does not verify the "
                "cloud-detection method or the mask's spatial dilation.",
                **evidence,
            )
        ]
    return [
        result(
            "rs.cloud_mask_applied",
            FAIL,
            f"{unmasked_count} of {flagged_pixels} sampled pixels flagged as {criteria} "
            f"({unmasked_count / flagged_pixels:.2%}) still hold values in {output['path']}; the cloud/shadow "
            "mask was not applied to them.",
            **evidence,
        )
    ]


def _parse_time(value: str | None, field: str) -> tuple[float | None, str | None]:
    if value is None:
        return None, None
    from datetime import datetime

    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None, f"{field} '{value}' is not an ISO 8601 date-time"
    if parsed.tzinfo is None:
        from datetime import timezone

        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp(), None


def check_temporal_scope(items: list[dict], time_range: tuple[str, str] | list | None) -> list:
    """Every STAC item time must fall inside the declared range (inclusive).

    An item with start_datetime/end_datetime is in range only when its whole interval is.
    """
    if not time_range:
        return [
            result(
                "rs.temporal_scope",
                NOT_RUN,
                "No time_range given; the acquisition times of the STAC items were not compared with a "
                "declared range.",
                inputs=[item["path"] for item in items],
            )
        ]
    if len(time_range) != 2:
        return [
            result(
                "rs.temporal_scope",
                NOT_RUN,
                f"time_range must have exactly two ISO bounds (start, end); got {len(time_range)}.",
                inputs=[item["path"] for item in items],
            )
        ]
    start, start_error = _parse_time(time_range[0], "start")
    end, end_error = _parse_time(time_range[1], "end")
    if start_error or end_error:
        return [
            result(
                "rs.temporal_scope",
                NOT_RUN,
                f"Cannot compare times: {start_error or end_error}.",
                inputs=[item["path"] for item in items],
                time_range=list(time_range),
            )
        ]
    if start > end:
        return [
            result(
                "rs.temporal_scope",
                NOT_RUN,
                f"time_range start {time_range[0]} is after end {time_range[1]}; the range is empty.",
                inputs=[item["path"] for item in items],
                time_range=list(time_range),
            )
        ]

    inputs = [item["path"] for item in items]
    evidence_common = {"time_range": list(time_range), "inputs": inputs}
    if not items:
        return [
            result(
                "rs.temporal_scope",
                NOT_RUN,
                f"No STAC item given, so no acquisition time could be compared with {time_range[0]}..{time_range[1]}.",
                **evidence_common,
            )
        ]

    undated = []
    out_of_range = []
    inside = []
    for item in items:
        if item["datetime"] is not None:
            low, label_error = _parse_time(item["datetime"], "datetime")
            if label_error:
                undated.append({"item": item["path"], "reason": label_error})
                continue
            high = low
        elif item["start_datetime"] is not None and item["end_datetime"] is not None:
            low, low_error = _parse_time(item["start_datetime"], "start_datetime")
            high, high_error = _parse_time(item["end_datetime"], "end_datetime")
            if low_error or high_error:
                undated.append({"item": item["path"], "reason": low_error or high_error})
                continue
            if low > high:
                undated.append({"item": item["path"], "reason": "start_datetime is after end_datetime"})
                continue
        else:
            undated.append({"item": item["path"], "reason": "no datetime or start/end_datetime"})
            continue
        record = {
            "item": item["path"],
            "id": item["id"],
            "datetime": item["datetime"],
            "start_datetime": item["start_datetime"],
            "end_datetime": item["end_datetime"],
        }
        if low < start or high > end:
            out_of_range.append(record)
        else:
            inside.append(record)

    evidence = dict(evidence_common)
    evidence.update({"inside_range": inside, "out_of_range": out_of_range, "items_without_time": undated})
    if out_of_range:
        listed = ", ".join(
            f"{record['id'] or record['item']} ({record['datetime'] or record['start_datetime']})"
            for record in out_of_range
        )
        return [
            result(
                "rs.temporal_scope",
                FAIL,
                f"{len(out_of_range)} of {len(items)} STAC items fall outside {time_range[0]}..{time_range[1]}: {listed}.",
                **evidence,
            )
        ]
    if undated:
        listed = ", ".join(record["item"] for record in undated)
        return [
            result(
                "rs.temporal_scope",
                NOT_RUN,
                f"{len(inside)} items are inside {time_range[0]}..{time_range[1]}, but {len(undated)} items have "
                f"no usable acquisition time and could not be confirmed: {listed}.",
                **evidence,
            )
        ]
    return [
        result(
            "rs.temporal_scope",
            PASS,
            f"All {len(items)} STAC items lie inside {time_range[0]}..{time_range[1]}.",
            **evidence,
        )
    ]


def _baseline_regime(item: dict) -> tuple[str | None, str]:
    """An item's Sentinel-2 radiometric offset regime from explicit metadata only:
    `earthsearch:boa_offset_applied`, `s2:processing_baseline`, and the offsets of its asset
    bands at the L2A reflectance scale 0.0001, also when stored as float32 (AOT and WVP use 0.001 and
    carry no BOA offset).
    Acquisition dates are not used: ESA reprocessing gives older acquisitions newer baselines.
    Conflicting metadata returns None (not-run)."""
    boa_applied = item.get("earthsearch_boa_offset_applied")
    if boa_applied is not None and not isinstance(boa_applied, bool):
        return None, f"unreadable earthsearch:boa_offset_applied {boa_applied!r}"
    offsets = {round(float(band["offset"]), 6) for asset in (item.get("assets") or {}).values()
               for band in asset.get("bands") or []
               if isinstance(band.get("scale"), (int, float)) and math.isclose(band["scale"], 1e-4, rel_tol=1e-5)
               and isinstance(band.get("offset"), (int, float)) and math.isfinite(band["offset"])}
    if len(offsets) > 1:
        return "mixed", f"asset raster:bands offsets {sorted(offsets)}"
    asset_offset = next(iter(offsets), None)
    if boa_applied is True:
        if asset_offset is not None and math.isclose(asset_offset, -0.1, abs_tol=1e-6):
            stated = item.get("s2_processing_baseline")
            if stated is not None:
                version, err = _parse_s2_baseline(stated)
                if err or version is None:
                    return None, err or f"unreadable s2:processing_baseline {stated!r}"
                if version < (4, 0):
                    return None, (
                        f"conflicting s2:processing_baseline {stated} (< 04.00) and "
                        "earthsearch:boa_offset_applied=true with asset raster:bands offset -0.1"
                    )
            return "pre-04.00", "earthsearch:boa_offset_applied=true (stored offset 0; stale raster:bands offset -0.1)"
        if asset_offset is not None and not math.isclose(asset_offset, 0.0, abs_tol=1e-6):
            return None, (
                f"conflicting earthsearch:boa_offset_applied=true and asset raster:bands offset {asset_offset:g}"
            )
        return "pre-04.00", "earthsearch:boa_offset_applied=true (stored offset 0)"
    stated = item.get("s2_processing_baseline")
    if stated is not None:
        version, err = _parse_s2_baseline(stated)
        if err or version is None:
            return None, err or f"unreadable s2:processing_baseline {stated!r}"
        regime = "post-04.00" if version >= (4, 0) else "pre-04.00"
        if regime == "post-04.00" and _is_earthsearch_v1_s2_l2a(item):
            flag_label = "false" if boa_applied is False else "missing"
            return None, (
                f"unreliable earthsearch:boa_offset_applied={flag_label} on Earth Search v1 sentinel-2-l2a "
                f"(baseline {stated}); inspect pixels via rs.scale_applied_once"
            )
        expected_offset = -0.1 if regime == "post-04.00" else 0.0
        if asset_offset is not None and not math.isclose(asset_offset, expected_offset, abs_tol=1e-6):
            return None, (
                f"conflicting s2:processing_baseline {stated} (expects offset {expected_offset:g}) "
                f"and asset raster:bands offset {asset_offset:g}"
            )
        return regime, f"s2:processing_baseline {stated}"
    if offsets == {-0.1}:
        return "post-04.00", "asset raster:bands offset -0.1"
    if offsets == {0.0}:
        return "pre-04.00", "asset raster:bands offset 0"
    return None, "no s2:processing_baseline or reflectance band offset"


BASELINE_RULES = {"same-side": None, "04.00-or-later": "post-04.00", "before-04.00": "pre-04.00"}
# Messages describe a regime by its stored offset: Earth Search v1 serves 04.00+ scenes with the
# offset already removed, so they share the "pre-04.00" regime although their baseline is newer.
REGIME_LABELS = {
    "pre-04.00": "stored offset 0 (before baseline 04.00, or removed by the catalog)",
    "post-04.00": "stored offset -0.1 (baseline 04.00 or later)",
}
# A declared side rule names the processing baseline, so an item's side is its stated baseline. An item that
# states none is placed only by a stored offset of -0.1, which exists from 04.00 on; a stored offset of 0 may be
# a catalog's removal, so it places the item on neither side.
SIDE_LABELS = {"pre-04.00": "before baseline 04.00", "post-04.00": "baseline 04.00 or later"}


def _baseline_side(item: dict, regime: str | None) -> str | None:
    if regime is None:
        return None
    version, err = _parse_s2_baseline(item["s2_processing_baseline"]) if item.get("s2_processing_baseline") else (None, None)
    if err or version is None:
        return regime if regime in ("post-04.00", "mixed") else None
    return "post-04.00" if version >= (4, 0) else "pre-04.00"


def check_baseline_consistency(items: list[dict], baseline_rule: str | None = None) -> list:
    """Opt-in: multi-date Sentinel-2 STAC items do not mix processing baselines across 04.00.

    From baseline 04.00 (January 2022) L2A DNs carry BOA_ADD_OFFSET -1000 (-0.1 reflectance); before it they
    do not. Compositing or differencing across the change without harmonising the offset adds a 0.1 step.

    `baseline_rule` is `same-side` (the default: all items on one side of 04.00), `04.00-or-later` or
    `before-04.00` (every item on that side, by its stated s2:processing_baseline, or by its stored offset when
    it states none). A declared side still fails when the items' stored offsets differ."""
    evidence: dict = {"inputs": [item["path"] for item in items]}
    if baseline_rule is not None:
        evidence["baseline_rule"] = baseline_rule
        if baseline_rule not in BASELINE_RULES:
            return [result("rs.baseline_consistency", NOT_RUN, "baseline_rule must be one of "
                           f"{', '.join(BASELINE_RULES)}, not {baseline_rule!r}.", **evidence)]
    required = BASELINE_RULES.get(baseline_rule)
    if required is not None:
        if not items:
            return [result("rs.baseline_consistency", NOT_RUN,
                           "Supply at least one STAC item to check its Sentinel-2 processing baseline.", **evidence)]
    elif len(items) < 2:
        return [result("rs.baseline_consistency", NOT_RUN,
                       "Supply at least two STAC items to compare their Sentinel-2 processing baselines.", **evidence)]
    records = []
    for item in items:
        regime, source = _baseline_regime(item)
        records.append({"item": item["path"], "id": item.get("id"),
                        "s2:processing_baseline": item.get("s2_processing_baseline"), "regime": regime,
                        "side": _baseline_side(item, regime), "source": source})
    regimes = sorted({r["regime"] for r in records if r["regime"] is not None})
    unknown = [r["item"] for r in records if r["regime"] is None]
    evidence.update(items=records, regimes=regimes, unknown_items=unknown)
    if required is not None:
        breaking = [r["id"] or r["item"] for r in records if r["side"] not in (None, "mixed", required)]
        if breaking:
            return [result("rs.baseline_consistency", FAIL,
                           f"Baseline rule {baseline_rule}: {len(breaking)} STAC item(s) are not {SIDE_LABELS[required]} "
                           f"({breaking}). Use items from the declared side of the 04.00 offset change, or apply "
                           "each item's own offset.", **evidence)]
        known_conflict = "mixed" in regimes or len(regimes) > 1
        unsided = [r["item"] for r in records if r["side"] is None]
        if unsided and not known_conflict:
            return [result("rs.baseline_consistency", NOT_RUN,
                           f"Cannot check baseline rule {baseline_rule}: {len(unsided)} item(s) state no "
                           "s2:processing_baseline, and their stored offsets (0, which a catalog may have removed, "
                           "or none) do not tell their side.", unsided_items=unsided, **evidence)]
        if not known_conflict:
            return [result("rs.baseline_consistency", PASS,
                           f"All {len(items)} STAC items satisfy baseline rule {baseline_rule}: "
                           f"{SIDE_LABELS[required]}, {REGIME_LABELS[regimes[0]]}.", **evidence)]
    if "mixed" in regimes or {"pre-04.00", "post-04.00"} <= set(regimes):
        pre = [r["id"] or r["item"] for r in records if r["regime"] == "pre-04.00"]
        post = [r["id"] or r["item"] for r in records if r["regime"] == "post-04.00"]
        mixed = [r["id"] or r["item"] for r in records if r["regime"] == "mixed"]
        detail = f"{REGIME_LABELS['pre-04.00']}: {pre}; {REGIME_LABELS['post-04.00']}: {post}"
        if mixed:
            detail += f"; mixed band offsets within an item: {mixed}"
        return [result("rs.baseline_consistency", FAIL,
                       f"The STAC items mix Sentinel-2 stored BOA offsets across the 04.00 offset change ({detail}). "
                       "Apply each item's own offset before compositing or differencing them.", **evidence)]
    if unknown:
        return [result("rs.baseline_consistency", NOT_RUN,
                       f"Cannot compare processing baselines: {len(unknown)} item(s) state neither "
                       "s2:processing_baseline nor a reflectance band offset.", **evidence)]
    return [result("rs.baseline_consistency", PASS,
                   f"All {len(items)} STAC items share one BOA offset regime: {REGIME_LABELS[regimes[0]]}.", **evidence)]

"""Opt-in spectral-index verification against explicitly supplied source bands.

Read every cell in bounded windows. Without a STAC Item, source decoding comes only from each
source band's own GeoTIFF header scale/offset metadata; roles are declared by the caller, never
guessed from filenames. When a local STAC Item is supplied, Sentinel-2 L2A and Landsat
Collection 2 Level-2 integer DN bands (header scale 1, offset 0) are decoded using the same STAC
calibration resolver as ``rs.scale_applied_once`` (never from acquisition dates). Float
reflectance sources are taken as delivered. Additional output masking warns: its QA policy
cannot be verified from these inputs.

Formulas (physical reflectance in, the named index out):

- ``ndvi``  (NIR - red) / (NIR + red)
- ``nbr``   (NIR - SWIR2) / (NIR + SWIR2)
- ``dnbr``  NBR(pre) - NBR(post), pre-fire minus post-fire
- ``ndwi``  McFeeters NDWI, (green - NIR) / (green + NIR)
- ``mndwi`` (green - SWIR1) / (green + SWIR1)
- ``ndmi``  Gao's moisture index, (NIR - SWIR1) / (NIR + SWIR1)
- ``savi``  1.5 (NIR - red) / (NIR + red + 0.5)
- ``evi``   2.5 (NIR - red) / (NIR + 6 red - 7.5 blue + 1)

A cell is supported when every operand is valid and finite and the denominator is not
zero; an unsupported cell must be nodata in the output.
"""
from __future__ import annotations

from contextlib import ExitStack
import math

import numpy as np
import rasterio
from rasterio.windows import Window

from terraproof.checks.base import FAIL, NOT_RUN, PASS, WARN, result
from terraproof.checks.raster import optical_dn_zero
from terraproof.checks.rs_processing import (
    ENCODINGS, _grid_problems, _is_landsat_c2_l2_stac, _is_sentinel2_stac, _resolve_stac_calibration,
)

CHECK_ID = "rs.index_formula"
RTOL = 1e-5
ATOL = 1e-6
WINDOW_SIZE = 512
EPS = 1e-12
DIAGNOSIS_MATCH_FRACTION = 0.99
# Published integer reflectance decodes tried when a source's calibration is unverified.
PRODUCT_DECODES = (
    ("Sentinel-2 L2A (scale 0.0001, offset -0.1)", {"scale": 1e-4, "offset": -0.1}),
    ("Sentinel-2 L2A before baseline 04.00 (scale 0.0001)", {"scale": 1e-4, "offset": 0.0}),
    ("Landsat Collection 2 Level-2 (scale 0.0000275, offset -0.2)", {"scale": 2.75e-5, "offset": -0.2}),
)

# Default Sentinel-2 L2A STAC asset keys per index role (ESA/Planetary Computer vs Earth Search).
_S2_ROLE_ASSETS = {
    "red": ("B04", "red"),
    "green": ("B03", "green"),
    "blue": ("B02", "blue"),
    "nir": ("B08", "nir"),
    "swir1": ("B11", "swir16"),
    "swir2": ("B12", "swir22"),
}

# Default Landsat Collection 2 Level-2 STAC asset keys per index role.
_LANDSAT_C2_L2_ROLE_ASSETS = {
    "red": ("red",),
    "green": ("green",),
    "blue": ("blue",),
    "nir": ("nir08",),
    "swir1": ("swir16",),
    "swir2": ("swir22",),
}


def _base_role(role: str) -> str:
    for prefix in ("pre_", "post_"):
        if role.startswith(prefix):
            return role[len(prefix):]
    return role


def _is_identity_header(scale: float, offset: float) -> bool:
    return math.isclose(scale, 1.0, rel_tol=1e-9, abs_tol=1e-12) and math.isclose(offset, 0.0, rel_tol=1e-9, abs_tol=1e-12)


def _ratio(numerator, denominator):
    valid = np.isfinite(numerator) & np.isfinite(denominator) & (np.abs(denominator) > EPS)
    value = np.zeros(np.shape(denominator), dtype="float64")
    np.divide(numerator, denominator, out=value, where=valid)
    return value, valid


def _normalized(a, b):
    return _ratio(a - b, a + b)


def _dnbr(v):
    pre, pre_ok = _normalized(v["pre_nir"], v["pre_swir2"])
    post, post_ok = _normalized(v["post_nir"], v["post_swir2"])
    return pre - post, pre_ok & post_ok


# name -> (operand roles, label, function of {role: physical values} -> (index, supported))
FORMULAS = {
    "ndvi": (("nir", "red"), "(NIR-red)/(NIR+red)", lambda v: _normalized(v["nir"], v["red"])),
    "nbr": (("nir", "swir2"), "(NIR-SWIR2)/(NIR+SWIR2)", lambda v: _normalized(v["nir"], v["swir2"])),
    "dnbr": (("pre_nir", "pre_swir2", "post_nir", "post_swir2"), "NBR(pre)-NBR(post)", _dnbr),
    "ndwi": (("green", "nir"), "McFeeters (green-NIR)/(green+NIR)", lambda v: _normalized(v["green"], v["nir"])),
    "mndwi": (("green", "swir1"), "(green-SWIR1)/(green+SWIR1)", lambda v: _normalized(v["green"], v["swir1"])),
    "ndmi": (("nir", "swir1"), "Gao (NIR-SWIR1)/(NIR+SWIR1)", lambda v: _normalized(v["nir"], v["swir1"])),
    "savi": (("nir", "red"), "1.5(NIR-red)/(NIR+red+0.5)",
             lambda v: _ratio(1.5 * (v["nir"] - v["red"]), v["nir"] + v["red"] + 0.5)),
    "evi": (("blue", "red", "nir"), "2.5(NIR-red)/(NIR+6red-7.5blue+1)",
            lambda v: _ratio(2.5 * (v["nir"] - v["red"]), v["nir"] + 6 * v["red"] - 7.5 * v["blue"] + 1)),
}


def _operands(formula: str, nir: dict | None, red: dict | None, bands: dict | None) -> dict:
    """Role -> inspected dataset, with an optional 1-based ``band`` key for multi-band sources."""
    operands = dict(bands or {})
    if nir is not None:
        operands.setdefault("nir", nir)
    if red is not None:
        operands.setdefault("red", red)
    return operands


def _resolve_role_asset(
    stac_item: dict,
    role: str,
    band_assets: dict[str, str] | None,
    is_s2: bool,
    is_landsat_c2_l2: bool = False,
) -> tuple[str | None, str | None]:
    """Map an index role to its STAC asset key, or return an explanatory error naming ``--band-asset``."""
    assets = stac_item.get("assets") or {}
    item_path = stac_item.get("path")
    explicit = (band_assets or {}).get(role)
    if explicit is not None:
        if explicit not in assets:
            return None, (
                f"STAC Item {item_path} has no asset {explicit!r} for role {role!r}; "
                f"declare a valid asset key with --band-asset {role}=ASSET."
            )
        return explicit, None
    if is_s2:
        candidates = _S2_ROLE_ASSETS.get(_base_role(role), ())
        present = [key for key in candidates if key in assets]
        if len(present) == 1:
            return present[0], None
        if len(present) > 1:
            return None, (
                f"Ambiguous Sentinel-2 assets for role {role!r} in STAC Item {item_path} "
                f"(found both {', '.join(present)}); disambiguate with --band-asset {role}=ASSET."
            )
        expected = ", ".join(candidates) if candidates else "a matching band asset"
        return None, (
            f"STAC Item {item_path} has no Sentinel-2 asset for role {role!r} (expected one of {expected}); "
            f"declare it with --band-asset {role}=ASSET."
        )
    if is_landsat_c2_l2:
        candidates = _LANDSAT_C2_L2_ROLE_ASSETS.get(_base_role(role), ())
        present = [key for key in candidates if key in assets]
        if len(present) == 1:
            return present[0], None
        expected = ", ".join(candidates) if candidates else "a matching band asset"
        return None, (
            f"STAC Item {item_path} has no Landsat Collection 2 Level-2 asset for role {role!r} "
            f"(expected {expected}); declare it with --band-asset {role}=ASSET."
        )
    return None, None


def _match_hypothesis_fraction(
    dst,
    srcs: dict,
    band: dict[str, int],
    compute,
    out_cal: dict[str, float],
    alt_cal: dict[str, dict[str, float]],
    extra_nodata: dict[str, tuple[float | None, bool]],
) -> float:
    """Fraction of hypothesis-supported cells whose delivered output agrees with *alt_cal*."""
    supported_total = matched_total = 0
    for row in range(0, dst.height, WINDOW_SIZE):
        for col in range(0, dst.width, WINDOW_SIZE):
            window = Window(col, row, min(WINDOW_SIZE, dst.width - col), min(WINDOW_SIZE, dst.height - row))
            out = dst.read(1, window=window, masked=True).astype("float64")
            values, source_valid = {}, np.ones(out.shape, dtype=bool)
            for role, src in srcs.items():
                raw_dtype = np.dtype(src.dtypes[band[role] - 1])
                data = src.read(band[role], window=window, masked=True).astype("float64")
                raw = np.ma.getdata(data)
                nd_val, nd_int_only = extra_nodata.get(role, (None, False))
                valid_role = ~np.ma.getmaskarray(data)
                if nd_val is not None and (not nd_int_only or raw_dtype.kind in "iu"):
                    valid_role = valid_role & (raw != nd_val)
                values[role] = raw * alt_cal[role]["scale"] + alt_cal[role]["offset"]
                source_valid &= valid_role & np.isfinite(values[role])
            expected, supported = compute(values)
            source_valid &= supported & np.isfinite(expected)
            observed = np.ma.getdata(out) * out_cal["scale"] + out_cal["offset"]
            output_valid = ~np.ma.getmaskarray(out) & np.isfinite(observed)
            supported_total += int(np.count_nonzero(source_valid))
            matched_total += int(
                np.count_nonzero(source_valid & output_valid & np.isclose(observed, expected, rtol=RTOL, atol=ATOL))
            )
    if supported_total == 0:
        return 0.0
    return matched_total / supported_total


def check_index_formula(
    output: dict,
    formula: str | None,
    nir: dict | None,
    red: dict | None,
    bands: dict | None = None,
    *,
    stac_item: dict | None = None,
    band_assets: dict[str, str] | None = None,
    encoding: str | None = None,
    decode_scale: float | None = None,
    decode_offset: float | None = None,
) -> list:
    operands = _operands(formula or "", nir, red, bands)
    roles = FORMULAS[formula][0] if formula in FORMULAS else ()
    evidence: dict = {
        "output": output.get("path"),
        "formula": formula,
        **{role: operands[role].get("path") if operands.get(role) else None for role in roles or ("nir", "red")},
    }
    if stac_item is not None:
        evidence["stac_item"] = stac_item.get("path")
    if formula not in FORMULAS or any(operands.get(role) is None for role in roles):
        need = ", ".join(roles) if roles else "nir and red"
        return [result(CHECK_ID, NOT_RUN, f"Declare index_formula ({', '.join(sorted(FORMULAS))}) and supply its "
                       f"source rasters ({need}).", **evidence)]
    _, label, compute = FORMULAS[formula]
    name = formula.upper()
    sources = {role: operands[role] for role in roles}
    if any(ds.get("kind") != "raster" for ds in (output, *sources.values())):
        return [result(CHECK_ID, NOT_RUN, f"{name} verification requires raster datasets.", **evidence)]
    problems = [problem for ds in {id(ds): ds for ds in sources.values()}.values()
                for problem in _grid_problems(ds, output)]
    if problems:
        return [result(CHECK_ID, NOT_RUN, f"{name} and source bands must have identical supported grids.",
                       problems=problems, **evidence)]

    matches_raw_dn = False
    matches_offset_subtracted = False
    headers_only_unverified = False
    unverified_integer_roles = []
    is_s2_item = False

    try:
        with ExitStack() as stack:
            dst = stack.enter_context(rasterio.open(output["path"]))
            opened = {}
            for role, ds in sources.items():
                if ds["path"] not in opened:
                    opened[ds["path"]] = stack.enter_context(rasterio.open(ds["path"]))
            band = {role: int(ds.get("band") or 1) for role, ds in sources.items()}
            srcs = {role: opened[ds["path"]] for role, ds in sources.items()}
            if dst.count != 1 or any(src.crs is None for src in (dst, *srcs.values())):
                return [result(CHECK_ID, NOT_RUN, "Supply a single-band output and rasters with declared CRSs.",
                               **evidence)]
            if any(not 1 <= band[role] <= src.count or (src.count > 1 and not sources[role].get("band"))
                   for role, src in srcs.items()):
                return [result(CHECK_ID, NOT_RUN, "Name the band of every multi-band source; each band number "
                               "must exist.", **evidence)]
            if any(src.dtypes[band[role] - 1].startswith("complex") for role, src in srcs.items()) or \
                    dst.dtypes[0].startswith("complex"):
                return [result(CHECK_ID, NOT_RUN, f"Complex-valued bands are unsupported for {name}.", **evidence)]

            header_calibration = {
                role: {"scale": float(src.scales[band[role] - 1]), "offset": float(src.offsets[band[role] - 1])}
                for role, src in srcs.items()
            }
            output_calibration = {"scale": float(dst.scales[0]), "offset": float(dst.offsets[0])}
            if not all(
                math.isfinite(value)
                for params in (*header_calibration.values(), output_calibration)
                for value in params.values()
            ):
                return [result(CHECK_ID, NOT_RUN, "Raster scale/offset must be finite.", **evidence)]

            calibration: dict[str, dict[str, float]] = {role: dict(params) for role, params in header_calibration.items()}
            calibration["output"] = output_calibration
            extra_nodata: dict[str, tuple[float | None, bool]] = {role: (None, False) for role in roles}
            stac_applied_roles: dict[str, dict] = {}
            role_decode_info: dict[str, dict] = {}
            stac_assets_used: dict[str, str | None] = {}

            if stac_item is not None:
                if stac_item.get("kind") != "stac":
                    return [result(
                        CHECK_ID,
                        NOT_RUN,
                        f"stac_item must be a local STAC Item JSON file, got {stac_item.get('kind')!r}.",
                        **evidence,
                    )]
                is_s2 = _is_sentinel2_stac(stac_item, encoding)
                is_s2_item = is_s2
                is_landsat_c2_l2 = (not is_s2) and _is_landsat_c2_l2_stac(stac_item)
                for role in roles:
                    asset, asset_err = _resolve_role_asset(stac_item, role, band_assets, is_s2, is_landsat_c2_l2)
                    if asset_err is not None:
                        evidence["stac_assets"] = stac_assets_used
                        return [result(CHECK_ID, NOT_RUN, asset_err, **evidence)]
                    resolved, resolve_err, stac_meta = _resolve_stac_calibration(
                        stac_item, asset, sources[role], encoding, decode_scale, decode_offset
                    )
                    stac_assets_used[role] = stac_meta.get("stac_asset") if stac_meta else asset
                    if resolved is None:
                        evidence["stac_assets"] = stac_assets_used
                        evidence["stac_resolution_error_role"] = role
                        if stac_meta:
                            evidence["stac_metadata"] = stac_meta
                        return [result(CHECK_ID, NOT_RUN, resolve_err or "Cannot resolve STAC calibration.", **evidence)]

                    src_dtype = np.dtype(srcs[role].dtypes[band[role] - 1])
                    hdr_scale = header_calibration[role]["scale"]
                    hdr_offset = header_calibration[role]["offset"]

                    if src_dtype.kind == "f":
                        # Float reflectance sources are already decoded: take them as delivered.
                        role_decode_info[role] = {
                            "asset": stac_assets_used[role],
                            "source_decode": "as-delivered",
                            "dtype": str(src_dtype),
                        }
                    elif src_dtype.kind in "iu":
                        if _is_identity_header(hdr_scale, hdr_offset):
                            calibration[role] = {"scale": resolved["scale"], "offset": resolved["offset"]}
                            extra_nodata[role] = (resolved.get("extra_nodata"), bool(resolved.get("extra_nodata_int_only")))
                            stac_applied_roles[role] = resolved
                            role_decode_info[role] = {
                                "asset": stac_assets_used[role],
                                "source_decode": "stac-item",
                                "scale": resolved["scale"],
                                "offset": resolved["offset"],
                                "scale_source": resolved.get("scale_source"),
                            }
                        else:
                            if not (
                                math.isclose(hdr_scale, resolved["scale"], rel_tol=1e-9, abs_tol=1e-12)
                                and math.isclose(hdr_offset, resolved["offset"], rel_tol=1e-9, abs_tol=1e-12)
                            ):
                                evidence["stac_assets"] = stac_assets_used
                                return [result(
                                    CHECK_ID,
                                    NOT_RUN,
                                    f"Conflicting calibration metadata for role {role!r}: integer raster header "
                                    f"(scale {hdr_scale:g}, offset {hdr_offset:g}) disagrees with STAC-resolved decode "
                                    f"(scale {resolved['scale']:g}, offset {resolved['offset']:g}).",
                                    **evidence,
                                )]
                            calibration[role] = {"scale": resolved["scale"], "offset": resolved["offset"]}
                            extra_nodata[role] = (resolved.get("extra_nodata"), bool(resolved.get("extra_nodata_int_only")))
                            role_decode_info[role] = {
                                "asset": stac_assets_used[role],
                                "source_decode": "header-matches-stac",
                                "scale": resolved["scale"],
                                "offset": resolved["offset"],
                            }
                    else:
                        role_decode_info[role] = {
                            "asset": stac_assets_used[role],
                            "source_decode": "header",
                            "dtype": str(src_dtype),
                        }
                evidence["stac_assets"] = stac_assets_used
                evidence["source_decodes"] = role_decode_info
                evidence["source_decode_verified"] = True
            else:
                for role, src in srcs.items():
                    dtype = src.dtypes[band[role] - 1]
                    if np.dtype(dtype).kind not in "iu":
                        continue
                    header = header_calibration[role]
                    if encoding in ENCODINGS or optical_dn_zero(dtype, header["scale"], header["offset"]):
                        extra_nodata[role] = (0.0, True)
                    if not _is_identity_header(header["scale"], header["offset"]):
                        continue
                    scale = decode_scale if decode_scale is not None else ENCODINGS.get(encoding, {}).get("scale")
                    offset = (ENCODINGS["landsat-c2-l2"]["offset"]
                              if decode_offset is None and encoding == "landsat-c2-l2" else decode_offset)
                    if scale is None or offset is None or not all(math.isfinite(v) for v in (scale, offset)):
                        unverified_integer_roles.append(role)
                    else:
                        calibration[role] = {"scale": scale, "offset": offset}
                headers_only_unverified = bool(unverified_integer_roles) or all(
                    _is_identity_header(params["scale"], params["offset"])
                    for role, params in calibration.items() if role != "output")
                evidence["source_decode_verified"] = not headers_only_unverified
                if unverified_integer_roles:
                    evidence["unverified_integer_roles"] = unverified_integer_roles

            evidence.update(
                calibration=calibration,
                tolerance={"rtol": RTOL, "atol": ATOL},
                bands={role: band[role] for role in roles if srcs[role].count > 1},
            )

            compared = mismatched = unsupported = extra_masked = 0
            # unsupported = finite values without source support + NaN where the source is nodata (NaN not
            # declared) + NaN where every source is valid (a value missing from the output).
            value_unsupported = nan_unsupported = nan_supported = infinite_output = 0
            for row in range(0, dst.height, WINDOW_SIZE):
                for col in range(0, dst.width, WINDOW_SIZE):
                    window = Window(col, row, min(WINDOW_SIZE, dst.width - col), min(WINDOW_SIZE, dst.height - row))
                    out = dst.read(1, window=window, masked=True).astype("float64")
                    values, source_valid = {}, np.ones(out.shape, dtype=bool)
                    for role, src in srcs.items():
                        raw_dtype = np.dtype(src.dtypes[band[role] - 1])
                        data = src.read(band[role], window=window, masked=True).astype("float64")
                        raw = np.ma.getdata(data)
                        valid_role = ~np.ma.getmaskarray(data)
                        nd_val, nd_int_only = extra_nodata.get(role, (None, False))
                        if nd_val is not None and (not nd_int_only or raw_dtype.kind in "iu"):
                            valid_role = valid_role & (raw != nd_val)
                        values[role] = raw * calibration[role]["scale"] + calibration[role]["offset"]
                        source_valid &= valid_role & np.isfinite(values[role])
                    expected, supported = compute(values)
                    source_valid &= supported & np.isfinite(expected)
                    observed = np.ma.getdata(out) * calibration["output"]["scale"] + calibration["output"]["offset"]
                    output_unmasked = ~np.ma.getmaskarray(out)
                    output_valid = output_unmasked & np.isfinite(observed)
                    nonfinite = output_unmasked & ~np.isfinite(observed)
                    nan_output = output_unmasked & np.isnan(observed)
                    value_unsupported += int(np.count_nonzero(output_unmasked & ~source_valid & ~nonfinite))
                    nan_unsupported += int(np.count_nonzero(nan_output & ~source_valid))
                    nan_supported += int(np.count_nonzero(nan_output & source_valid))
                    infinite_output += int(np.count_nonzero(nonfinite & ~nan_output))
                    unsupported += int(np.count_nonzero(output_unmasked & (~source_valid | nonfinite)))
                    extra_masked += int(np.count_nonzero(source_valid & ~output_unmasked))
                    keep = source_valid & output_valid
                    compared += int(np.count_nonzero(keep))
                    mismatched += int(np.count_nonzero(keep & ~np.isclose(observed, expected, rtol=RTOL, atol=ATOL)))
            evidence.update(compared_cells=compared, mismatched_cells=mismatched,
                            unsupported_output_cells=unsupported, extra_masked_cells=extra_masked)
            if unsupported:
                evidence.update(unsupported_value_cells=value_unsupported,
                                undeclared_nan_cells=nan_unsupported, nan_with_valid_source_cells=nan_supported)
                if infinite_output:
                    evidence["infinite_output_cells"] = infinite_output

            # Unverified integer sources: the mismatch is put down to calibration only when the delivered values
            # match a published product decode. Anything else (swapped bands, a constant) is wrong under any decode.
            if mismatched and unverified_integer_roles:
                for decode_name, decode in PRODUCT_DECODES:
                    alt = {role: (dict(decode) if role in unverified_integer_roles else dict(calibration[role]))
                           for role in roles}
                    if _match_hypothesis_fraction(dst, srcs, band, compute, output_calibration, alt,
                                                  extra_nodata) >= DIAGNOSIS_MATCH_FRACTION:
                        evidence["matches_product_decode"] = decode_name
                        break

            # On mismatched cells with STAC-decoded integer bands, diagnose common BOA offset mistakes. When every
            # compared cell matches, an offset mistake cannot be the cause, so unsupported cells alone are not diagnosed.
            if mismatched and stac_applied_roles:
                has_nonzero_offset = any(
                    not math.isclose(res["offset"], 0.0, abs_tol=1e-9)
                    for res in stac_applied_roles.values()
                )
                has_zero_offset = any(
                    math.isclose(res["offset"], 0.0, abs_tol=1e-9)
                    for res in stac_applied_roles.values()
                )
                if has_nonzero_offset:
                    raw_frac = _match_hypothesis_fraction(
                        dst, srcs, band, compute, output_calibration, header_calibration, extra_nodata
                    )
                    evidence["raw_dn_index_match_fraction"] = round(raw_frac, 6)
                    if raw_frac >= DIAGNOSIS_MATCH_FRACTION:
                        matches_raw_dn = True
                        evidence["matches_raw_dn_index"] = True
                if is_s2_item and has_zero_offset and not matches_raw_dn:
                    sub_cal = {}
                    for role in roles:
                        if role in stac_applied_roles and math.isclose(stac_applied_roles[role]["offset"], 0.0, abs_tol=1e-9):
                            sc = stac_applied_roles[role]["scale"]
                            sub_cal[role] = {"scale": sc, "offset": -1000.0 * sc}
                        else:
                            sub_cal[role] = dict(calibration[role])
                    sub_frac = _match_hypothesis_fraction(
                        dst, srcs, band, compute, output_calibration, sub_cal, extra_nodata
                    )
                    evidence["offset_subtracted_index_match_fraction"] = round(sub_frac, 6)
                    if sub_frac >= DIAGNOSIS_MATCH_FRACTION:
                        matches_offset_subtracted = True
                        evidence["matches_offset_subtracted_index"] = True
    except (rasterio.errors.RasterioIOError, ValueError, OverflowError, TypeError) as error:
        return [result(CHECK_ID, NOT_RUN, f"Cannot compare raster values ({type(error).__name__}).", **evidence)]

    if mismatched or unsupported:
        if unverified_integer_roles and not unsupported and evidence.get("matches_product_decode"):
            return [result(CHECK_ID, WARN, f"Delivered {name} differs from {label} computed using file headers, "
                           f"but matches it under the {evidence['matches_product_decode']} decode. The integer "
                           "source calibration was not verified. Supply --stac-item or declare the source "
                           "calibration to judge the delivered values.", **evidence)]
        if matches_raw_dn:
            if is_s2_item:
                return [result(
                    CHECK_ID,
                    FAIL,
                    f"Delivered {name} disagrees with calibrated {label}: "
                    f"matches {name} computed on DN that still carry the BOA offset.",
                    **evidence,
                )]
            return [result(
                CHECK_ID,
                FAIL,
                f"Delivered {name} disagrees with calibrated {label}: "
                f"matches {name} computed on DN without the scale/offset the STAC Item states.",
                **evidence,
            )]
        if matches_offset_subtracted:
            return [result(
                CHECK_ID,
                FAIL,
                f"Delivered {name} disagrees with calibrated {label}: "
                f"matches {name} computed after subtracting 1000 DN from a scene whose resolved BOA offset is 0.",
                **evidence,
            )]
        if unsupported and not mismatched:
            reference = (
                f"{label} decoded from file headers only (source decoding was not verified)"
                if headers_only_unverified else f"calibrated {label}"
            )
            causes = []
            if value_unsupported:
                causes.append(f"holds values in {value_unsupported} cell(s) where a source band is nodata or {name} "
                              "is undefined. Those output cells must be nodata: write them as the output's nodata, "
                              f"for example by masking source fill such as DN 0 before computing {name}")
            if nan_unsupported:
                causes.append(f"holds NaN in {nan_unsupported} cell(s) where a source band is nodata or {name} is "
                              "undefined, but does not declare NaN as its nodata, so they count as data. Declare "
                              "nodata = NaN on the output")
            if nan_supported:
                causes.append(f"holds NaN in {nan_supported} cell(s) where every source band is valid and {name} is "
                              "defined. Those values are missing from the output: the sources are not at fault")
            if infinite_output:
                causes.append(f"holds infinity in {infinite_output} unmasked cell(s). Recompute supported values "
                              "and mask any cells without source support")
            return [result(
                CHECK_ID,
                FAIL,
                (f"Every compared {name} cell matches {reference}, but the delivered {name} " if compared
                 else f"No delivered {name} cell could be compared. The delivered {name} ")
                + "; it also ".join(causes) + ".",
                **evidence,
            )]
        if headers_only_unverified:
            return [result(
                CHECK_ID,
                FAIL,
                f"Delivered {name} disagrees with {label} decoded from file headers only "
                "(source decoding was not verified), or contains unmasked values without finite source support.",
                **evidence,
            )]
        return [result(CHECK_ID, FAIL, f"Delivered {name} disagrees with calibrated {label}, "
                       "or contains unmasked values without finite source support.", **evidence)]
    if not compared:
        return [result(CHECK_ID, NOT_RUN, "No valid delivered cell could be compared with source bands.", **evidence)]
    if extra_masked:
        if headers_only_unverified:
            return [result(
                CHECK_ID,
                WARN,
                f"Compared {name} values agree with {label} decoded from file headers only "
                "(source decoding was not verified); extra output masking needs a separate QA policy review.",
                **evidence,
            )]
        return [result(CHECK_ID, WARN, f"Compared {name} values agree; extra output masking needs a separate QA policy review.", **evidence)]
    if headers_only_unverified:
        return [result(
            CHECK_ID,
            WARN if unverified_integer_roles else PASS,
            f"Every delivered {name} cell and its source support match {label} decoded from file headers only "
            "(source decoding was not verified). For integer values supply --stac-item or declare the "
            "source calibration before treating this as a reflectance-based index.",
            **evidence,
        )]
    return [result(CHECK_ID, PASS, f"Every delivered {name} cell and its source support match calibrated {label}.", **evidence)]

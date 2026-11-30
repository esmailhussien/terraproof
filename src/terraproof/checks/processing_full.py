"""Opt-in exhaustive calibration/QA relations, bounded in memory across all bands.

These verify declared relations, not the scientific suitability of a workflow.
The legacy sampled checks remain available without processing_full_scan.
"""
from __future__ import annotations

import math
import numpy as np
import rasterio
from rasterio.windows import Window

from terraproof.checks.base import FAIL, NOT_RUN, PASS, WARN, result
from terraproof.checks.rs_processing import (
    ATOL, ENCODINGS, LANDSAT_QA_MASK, RTOL, SCL_CLASS_NAMES, SCL_CLOUD_CLASSES, _grid_problems,
)
from terraproof.inspect.raster import inspect_raster

WINDOW_SIZE = 256


def windows(dataset):
    for row in range(0, dataset.height, WINDOW_SIZE):
        for col in range(0, dataset.width, WINDOW_SIZE):
            yield Window(col, row, min(WINDOW_SIZE, dataset.width-col), min(WINDOW_SIZE, dataset.height-row))


def calibration(
    output,
    reference,
    encoding=None,
    scale=None,
    offset=None,
    add=0.0,
    unit_conversion=None,
    *,
    scale_source=None,
    extra_nodata=None,
    extra_nodata_int_only=False,
    extra_evidence=None,
    is_sentinel2=False,
):
    evidence = {"output": output.get("path"), "reference_input": reference.get("path") if reference else None,
                "encoding": encoding, "unit_conversion": unit_conversion, "processing_full_scan": True, "stride": 1,
                "scan_scope": "all corresponding bands and pixels", "window_size": WINDOW_SIZE,
                "tolerance": {"rtol": RTOL, "atol": ATOL}, "min_match_fraction": 1.0}
    if scale_source is not None:
        evidence["scale_source"] = scale_source
    if extra_evidence:
        evidence.update(extra_evidence)
    def answer(status, message):
        return [result("rs.scale_applied_once", status, message, **evidence)]
    if not reference or reference.get("kind") != "raster" or output.get("kind") != "raster":
        return answer(NOT_RUN, "Exhaustive calibration needs output and source rasters.")
    if encoding is not None and encoding not in ENCODINGS:
        return answer(NOT_RUN, "The declared calibration encoding is unknown.")
    if _grid_problems(reference, output) or not reference.get("crs"):
        return answer(NOT_RUN, "Exhaustive calibration requires identical declared grids and CRS.")
    try:
        with rasterio.open(reference["path"]) as src, rasterio.open(output["path"]) as dst:
            if src.count != dst.count:
                return answer(NOT_RUN, "Supply matching band counts; band selection cannot be inferred.")
            if any(np.dtype(dtype).kind not in "iuf" for dtype in (*src.dtypes, *dst.dtypes)):
                return answer(NOT_RUN, "Calibration requires real-valued raster bands.")
            if any(s != 1 or o != 0 for s, o in zip(dst.scales, dst.offsets)):
                return answer(FAIL, "Decoded output still carries a nonidentity scale/offset encoding.")
            factors = []
            for band in src.indexes:
                s = ENCODINGS[encoding]["scale"] if encoding else (src.scales[band-1] if scale is None else scale)
                o = ENCODINGS[encoding]["offset"] if encoding else (src.offsets[band-1] if offset is None else offset)
                if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (s, o)):
                    return answer(NOT_RUN, "Source calibration is missing or nonfinite.")
                factors.append({"band": band, "scale": s, "offset": o})
            evidence["band_calibration"] = factors
            matched = raw_matched = twice_matched = compared = unsupported = extra_masked = nonfinite = 0
            lost_dn_zero = extra_boa_matched = missing_boa_matched = 0
            observed_min = expected_min = math.inf
            observed_max = expected_max = -math.inf
            for item in factors:
                band, s, o = item["band"], item["scale"], item["offset"]
                raw_dtype = np.dtype(src.dtypes[band - 1])
                apply_extra = extra_nodata is not None and (not extra_nodata_int_only or raw_dtype.kind in "iu")
                for window in windows(src):
                    raw = src.read(band, window=window)
                    source_valid = (src.read_masks(band, window=window) > 0) & np.isfinite(raw)
                    if apply_extra:
                        extra_mask = raw == extra_nodata
                        source_valid = source_valid & ~extra_mask
                    else:
                        extra_mask = None
                    if raw.dtype.kind in "iu" and np.any(source_valid & (raw > 2**53)):
                        return answer(NOT_RUN, "Source integers exceed exact float64 arithmetic range.")
                    if raw.dtype.kind == "i" and np.any(source_valid & (raw < -2**53)):
                        return answer(NOT_RUN, "Source integers exceed exact float64 arithmetic range.")
                    stored = raw.astype("float64")
                    delivered = dst.read(band, window=window)
                    unmasked = dst.read_masks(band, window=window) > 0
                    if delivered.dtype.kind in "iu" and np.any(unmasked & (delivered > 2**53)):
                        return answer(NOT_RUN, "Output integers exceed exact float64 arithmetic range.")
                    if delivered.dtype.kind == "i" and np.any(unmasked & (delivered < -2**53)):
                        return answer(NOT_RUN, "Output integers exceed exact float64 arithmetic range.")
                    observed = delivered.astype("float64")
                    finite = np.isfinite(observed)
                    unsupported += int(np.count_nonzero(~source_valid & unmasked))
                    if extra_mask is not None and extra_nodata == 0.0:
                        lost_dn_zero += int(np.count_nonzero(extra_mask & unmasked & finite))
                    nonfinite += int(np.count_nonzero(unmasked & ~finite))
                    extra_masked += int(np.count_nonzero(source_valid & ~unmasked))
                    with np.errstate(over="ignore", invalid="ignore"):
                        decoded = stored*s+o
                        expected = decoded+add
                        twice = decoded*s+o+add
                    if np.any(source_valid & ~np.isfinite(expected)):
                        return answer(NOT_RUN, "Calibration overflow prevents reliable arithmetic.")
                    keep = source_valid & unmasked & finite
                    count = int(np.count_nonzero(keep))
                    compared += count
                    if count:
                        a, b = observed[keep], expected[keep]
                        matched += int(np.count_nonzero(np.isclose(a, b, rtol=RTOL, atol=ATOL)))
                        raw_matched += int(np.count_nonzero(np.isclose(a, stored[keep], rtol=RTOL, atol=ATOL)))
                        twice_matched += int(np.count_nonzero(np.isclose(a, twice[keep], rtol=RTOL, atol=ATOL)))
                        if is_sentinel2:
                            extra_boa_matched += int(np.count_nonzero(np.isclose(a, b - 0.1, rtol=RTOL, atol=ATOL)))
                            missing_boa_matched += int(np.count_nonzero(np.isclose(a, b + 0.1, rtol=RTOL, atol=ATOL)))
                        observed_min, observed_max = min(observed_min, float(a.min())), max(observed_max, float(a.max()))
                        expected_min, expected_max = min(expected_min, float(b.min())), max(expected_max, float(b.max()))
            evidence.update(compared_pixels=compared, sampled_pixels=compared, mismatched_pixels=compared-matched,
                unmasked_source_nodata_pixels=unsupported, nonfinite_output_pixels=nonfinite,
                extra_masked_source_pixels=extra_masked, bands=src.count,
                matched_once_fraction=matched/compared if compared else None,
                matched_raw_dn_fraction=raw_matched/compared if compared else None,
                matched_twice_fraction=twice_matched/compared if compared else None)
            if lost_dn_zero:
                evidence["unmasked_dn_zero_pixels"] = lost_dn_zero
            if is_sentinel2:
                evidence["matched_extra_boa_offset_fraction"] = extra_boa_matched / compared if compared else None
                evidence["matched_missing_boa_offset_fraction"] = missing_boa_matched / compared if compared else None
            if compared:
                evidence.update(observed_min=observed_min, observed_max=observed_max,
                                expected_min=expected_min, expected_max=expected_max)
    except (OSError, ValueError, OverflowError, rasterio.errors.RasterioError) as error:
        return answer(NOT_RUN, f"Cannot compare calibration ({type(error).__name__}).")
    if lost_dn_zero:
        return answer(
            FAIL,
            f"{lost_dn_zero} Sentinel-2 DN 0 (nodata) pixel(s) became valid output pixels; "
            "mask DN 0 before decoding or computing statistics.",
        )
    if unsupported or nonfinite or matched != compared:
        if is_sentinel2 and compared and extra_boa_matched == compared:
            return answer(
                FAIL,
                "Delivered pixels are shifted by -0.1 reflectance (-1000 DN) relative to expected "
                "(baseline-04.00 BOA offset applied twice or subtracted from pixels whose catalog already removed it).",
            )
        if is_sentinel2 and compared and missing_boa_matched == compared:
            return answer(
                FAIL,
                "Delivered pixels are shifted by +0.1 reflectance (+1000 DN) relative to expected "
                "(baseline-04.00 BOA offset -1000 DN / -0.1 reflectance was omitted).",
            )
        return answer(FAIL, "At least one delivered band pixel violates calibration, source validity or finite output values.")
    if not compared:
        return answer(NOT_RUN, "No finite, jointly valid delivered pixel could be compared.")
    return answer(PASS, "Every jointly valid delivered band pixel matches one calibration; source invalidity is preserved. "
                  "Additional output masks are counted but their scientific policy is not verified.")


def _format_code_counts(counts: dict[str, int], qa_kind: str) -> str:
    parts = []
    for key, count in counts.items():
        code = int(key)
        if qa_kind == "s2-scl" and code in SCL_CLASS_NAMES:
            parts.append(f"{code} ({SCL_CLASS_NAMES[code]}): {count}")
        else:
            parts.append(f"{code}: {count}")
    return ", ".join(parts)


def cloud_mask(output, qa_path, qa_kind, keep_codes=None, qa_source=None, valid_value=None):
    """Every flagged QA location must be invalid in every output band. With qa_kind "keep-codes" or
    "s2-scl" plus `keep_codes`, the caller declares the acceptable QA/SCL codes, and every other code
    is flagged; a kept code that is nodata in the output is over-masking. With the declared source band
    (`qa_source`) over-masking fails where the source holds a value; without it, it warns, because a
    source gap cannot be told apart."""
    use_keep_codes = qa_kind == "keep-codes" or (qa_kind == "s2-scl" and keep_codes is not None)
    evidence = {"output": output.get("path"), "qa_path": qa_path, "qa_kind": qa_kind, "qa_keep_codes": keep_codes,
                "qa_source": qa_source, "output_valid_value": valid_value,
                "processing_full_scan": True, "stride": 1, "scan_scope": "all output bands and QA pixels",
                "window_size": WINDOW_SIZE}
    def answer(status, message):
        return [result("rs.cloud_mask_applied", status, message, **evidence)]
    if not qa_path or qa_kind not in ("s2-scl", "landsat-qa-pixel", "keep-codes") or output.get("kind") != "raster":
        return answer(NOT_RUN, "Supply an output raster and known QA raster/kind.")
    if qa_kind == "keep-codes" and (not keep_codes or not all(type(code) is int and code >= 0 for code in keep_codes)):
        evidence["missing_bindings"] = ["qa_keep_codes"]
        return answer(NOT_RUN, "Declare qa_keep_codes, the QA codes your quality rule accepts; nothing is inferred.")
    if qa_kind == "s2-scl" and keep_codes is not None:
        if not keep_codes or not all(type(code) is int and 0 <= code <= 11 for code in keep_codes):
            return answer(NOT_RUN, "For qa_kind 's2-scl', qa_keep_codes must be a non-empty list of integer SCL classes in 0..11.")
    try:
        qa = inspect_raster(qa_path)
        if _grid_problems(qa, output) or not qa.get("crs"):
            return answer(NOT_RUN, "QA and output need identical declared grids and CRS.")
        if qa_source and use_keep_codes:
            src_info = inspect_raster(qa_source)
            if _grid_problems(src_info, output) or not src_info.get("crs"):
                return answer(NOT_RUN, "qa_source and output need identical declared grids and CRS.")
        with rasterio.open(qa_path) as src, rasterio.open(output["path"]) as dst:
            if src.count != 1 or np.dtype(src.dtypes[0]).kind not in "iu" or src.scales != (1.,) or src.offsets != (0.,):
                return answer(NOT_RUN, "QA must be one integer band of unscaled categorical/bit codes.")
            if any(np.dtype(dtype).kind not in "iuf" for dtype in dst.dtypes):
                return answer(NOT_RUN, "Cloud-mask verification needs real-valued output bands.")
            source = rasterio.open(qa_source) if qa_source and use_keep_codes else None
            source_is_s2_int = bool(source is not None and qa_kind == "s2-scl" and np.dtype(source.dtypes[0]).kind in "iu")
            # A declared mask may not call a cell valid where the QA records no observation: the QA file's
            # nodata under any rule, and SCL class 0 (no data) or QA_PIXEL bit 0 (fill) by those products'
            # own definitions.
            observed_only = valid_value is not None
            flagged_count = unmasked_count = band_count = unavailable = over_masked = unobserved_valid = 0
            unmasked_by_code_raw: dict[int, int] = {}
            over_masked_by_code_raw: dict[int, int] = {}
            for window in windows(src):
                codes = src.read(1, window=window)
                known = src.read_masks(1, window=window) > 0
                in_range = (codes >= 0) & (codes <= (11 if qa_kind == "s2-scl" else 65535))
                unobserved = ~known
                if qa_kind == "s2-scl":
                    unobserved |= codes == 0
                elif qa_kind == "landsat-qa-pixel":
                    unobserved |= (codes.astype("uint64") & 1) != 0
                known &= in_range
                if use_keep_codes:
                    flagged = known & ~np.isin(codes, keep_codes)
                else:
                    flagged = known & (np.isin(codes, SCL_CLOUD_CLASSES) if qa_kind == "s2-scl"
                                       else (codes.astype("uint64") & LANDSAT_QA_MASK) != 0)
                flagged_count += int(np.count_nonzero(flagged))
                any_band_unmasked = np.zeros(codes.shape, dtype=bool)
                any_band_valid = np.zeros(codes.shape, dtype=bool)
                for band in dst.indexes:
                    values = dst.read(band, window=window)
                    valid = (dst.read_masks(band, window=window) > 0) & ~np.isnan(values)
                    if valid_value is not None:  # a declared validity mask: only the valid value is valid
                        valid &= values == valid_value
                    bad = flagged & valid
                    band_count += int(np.count_nonzero(bad))
                    any_band_unmasked |= bad
                    any_band_valid |= valid
                unmasked_count += int(np.count_nonzero(any_band_unmasked))
                if qa_kind in ("s2-scl", "keep-codes") and np.any(any_band_unmasked):
                    vals, cnts = np.unique(codes[any_band_unmasked], return_counts=True)
                    for val, cnt in zip(vals.tolist(), cnts.tolist()):
                        unmasked_by_code_raw[int(val)] = unmasked_by_code_raw.get(int(val), 0) + int(cnt)
                if observed_only:
                    unobserved_valid += int(np.count_nonzero(unobserved & any_band_valid))
                    known |= unobserved  # judged above, not unverifiable
                # Missing QA is unverifiable only where the output still holds a value there.
                unavailable += int(np.count_nonzero(~known & any_band_valid))
                if use_keep_codes:
                    kept = known & np.isin(codes, keep_codes) & ~any_band_valid
                    if source is not None:
                        raw = source.read(1, window=window)
                        raw_f = raw.astype("float64")
                        src_valid = (source.read_masks(1, window=window) > 0) & np.isfinite(raw_f)
                        if source_is_s2_int:
                            src_valid &= raw != 0
                        kept &= src_valid
                    over_masked += int(np.count_nonzero(kept))
                    if np.any(kept):
                        vals, cnts = np.unique(codes[kept], return_counts=True)
                        for val, cnt in zip(vals.tolist(), cnts.tolist()):
                            over_masked_by_code_raw[int(val)] = over_masked_by_code_raw.get(int(val), 0) + int(cnt)
            if source is not None:
                source.close()
            unmasked_by_code = {str(k): unmasked_by_code_raw[k] for k in sorted(unmasked_by_code_raw)}
            over_masked_by_code = {str(k): over_masked_by_code_raw[k] for k in sorted(over_masked_by_code_raw)}
            evidence.update(over_masked_kept_pixels=over_masked if use_keep_codes else None,
                            valid_without_qa_observation=unobserved_valid if observed_only else None)
            if unmasked_by_code:
                evidence["unmasked_by_code"] = unmasked_by_code
            if over_masked_by_code:
                evidence["over_masked_by_code"] = over_masked_by_code
            evidence.update(flagged_pixels=flagged_count, unmasked_flagged_pixels=unmasked_count,
                unmasked_flagged_band_pixels=band_count, unavailable_qa_pixels=unavailable, bands=dst.count,
                unmasked_fraction=unmasked_count/flagged_count if flagged_count else None)
    except (OSError, ValueError, OverflowError, rasterio.errors.RasterioError) as error:
        return answer(NOT_RUN, f"Cannot compare QA ({type(error).__name__}).")
    if unmasked_count:
        detail = f" ({_format_code_counts(unmasked_by_code, qa_kind)})" if unmasked_by_code else ""
        return answer(FAIL, f"At least one QA-flagged location still has a value in an output band{detail}.")
    if unobserved_valid:
        return answer(FAIL, f"The mask marks {unobserved_valid} cells valid where the QA layer records no "
                      "observation (its nodata, SCL class 0 or the QA_PIXEL fill bit).")
    if over_masked and qa_source:
        detail = f" ({_format_code_counts(over_masked_by_code, qa_kind)})" if over_masked_by_code else ""
        return answer(FAIL, f"Locations whose QA code the declared rule keeps, and whose source holds a value, "
                      f"are nodata in the output: valid data was masked{detail}.")
    if unavailable:
        return answer(NOT_RUN, "Missing or unsupported QA codes leave part of the output unverifiable.")
    if over_masked and not flagged_count:
        detail = f" ({_format_code_counts(over_masked_by_code, qa_kind)})" if over_masked_by_code else ""
        return answer(WARN, f"QA flags no rejected locations, and some locations the declared rule keeps are nodata"
                      f"{detail}; declare qa_source to tell over-masking from source gaps.")
    if not flagged_count:
        return answer(NOT_RUN, "QA flags no cloud/shadow locations; masking cannot be confirmed.")
    if over_masked:
        detail = f" ({_format_code_counts(over_masked_by_code, qa_kind)})" if over_masked_by_code else ""
        return answer(WARN, f"Flagged locations are masked, but some locations the declared rule keeps are nodata"
                      f"{detail}; declare qa_source to tell over-masking from source gaps.")
    return answer(PASS, "Every QA-flagged location is invalid or NaN in every output band. "
                  "This does not validate cloud detection, dilation or additional output masking.")

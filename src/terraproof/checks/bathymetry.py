"""Validate a depth raster against held-out point measurements and optional run artifacts."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pyogrio
import rasterio
import shapely
from pyproj import CRS, Transformer
from rasterio.windows import Window

from terraproof._common import InputError, _horizontal_component, resolve_vector_source
from terraproof.checks.base import FAIL, NOT_RUN, PASS, WARN, result

VERTICAL = "bathymetry.vertical_reference"
AGREEMENT = "bathymetry.reference_agreement"
COVERAGE = "bathymetry.coverage"
HOLDOUT = "bathymetry.holdout_independence"
REPEAT = "bathymetry.repeatability"
UNIT_METRES = {"m": 1.0, "ft": 0.3048, "us-ft": 1200 / 3937}
UNIT_NAMES = {"metre": "m", "meter": "m", "foot": "ft", "feet": "ft", "us survey foot": "us-ft"}
SAMPLING_METHODS = ("nearest", "bilinear")
TVU_FORMULAS = ("linear", "quadrature")
# A reference point within this horizontal distance of a training point holding the same value is the same
# measurement: the reference was used to build the map.
DUPLICATE_TOLERANCE_M = 0.01
# Two stored depth values this close (in their own unit) are the same value, allowing for float rounding.
DUPLICATE_VALUE_TOLERANCE = 0.001
DATUM_OFFSET = "output_datum_above_reference_m"


def _fields(spec, label, required, optional=()):
    if not isinstance(spec, dict) or not set(required) <= spec.keys() or spec.keys() - set(required) - set(optional):
        raise InputError(f"{label} requires {list(required)} and accepts {list(optional)} as optional fields")


def _string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{label} must be a nonempty string")
    return value.strip()


def _number(value, label, maximum=math.inf):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
        raise InputError(f"{label} must be a finite number between 0 and {maximum:g}")
    return float(value)


def _vertical_spec(spec, label, optional=()):
    _fields(spec, label, ("datum", "unit", "positive"), optional)
    datum = _string(spec["datum"], f"{label}.datum")
    unit = _string(spec["unit"], f"{label}.unit")
    positive = _string(spec["positive"], f"{label}.positive")
    if unit not in UNIT_METRES or positive not in ("up", "down"):
        raise InputError(f"{label} requires a unit of m, ft or us-ft and positive of up or down")
    if datum.upper().startswith("EPSG:"):
        if not CRS.from_user_input(datum).is_vertical:
            raise InputError(f"{label}.datum must identify a vertical EPSG CRS")
        datum = datum.upper()
    vertical = {"datum": datum, "unit": unit, "positive": positive}
    if DATUM_OFFSET in spec:
        offset = spec[DATUM_OFFSET]
        if type(offset) not in (int, float) or not math.isfinite(offset):
            raise InputError(f"{label}.{DATUM_OFFSET} must be a finite number of metres")
        vertical[DATUM_OFFSET] = float(offset)
    return vertical


def load_config(path: str) -> dict:
    """Read a bathymetry audit JSON and resolve its data paths relative to the JSON file."""
    config_path = Path(path).resolve()
    with config_path.open(encoding="utf-8") as handle:
        config = json.load(handle)
    _fields(config, "bathymetry", ("output_vertical", "reference"),
            ("depth_breaks_m", "sampling", "coverage_min_depth_m", "coverage_max_depth_m",
             "tvu_formula", "limits", "mask", "training", "repeat"))
    config["output_vertical"] = _vertical_spec(config["output_vertical"], "output_vertical")

    sampling = config.get("sampling", "nearest")
    if sampling not in SAMPLING_METHODS:
        raise InputError(f"sampling must be one of {', '.join(SAMPLING_METHODS)}")
    config["sampling"] = sampling

    tvu_formula = config.get("tvu_formula", "linear")
    if tvu_formula not in TVU_FORMULAS:
        raise InputError(f"tvu_formula must be one of {', '.join(TVU_FORMULAS)}")
    config["tvu_formula"] = tvu_formula

    if "coverage_min_depth_m" in config:
        val = config["coverage_min_depth_m"]
        if type(val) not in (int, float) or not math.isfinite(val):
            raise InputError("coverage_min_depth_m must be a finite number of metres")
        config["coverage_min_depth_m"] = float(val)
    if "coverage_max_depth_m" in config:
        val = _number(config["coverage_max_depth_m"], "coverage_max_depth_m")
        if val <= 0:
            raise InputError("coverage_max_depth_m must be greater than 0")
        config["coverage_max_depth_m"] = val
    if ("coverage_min_depth_m" in config and "coverage_max_depth_m" in config
            and config["coverage_max_depth_m"] <= config["coverage_min_depth_m"]):
        raise InputError("coverage_max_depth_m must be greater than coverage_min_depth_m")

    def local_file(value, label):
        resolved = (config_path.parent / _string(value, label)).resolve()
        if not resolved.is_file():
            raise InputError(f"{label} is not a readable local file: {resolved}")
        return str(resolved)

    reference = config["reference"]
    _fields(reference, "reference", ("path", "field", "vertical"), ("layer", "group_field"))
    reference["vertical"] = _vertical_spec(reference["vertical"], "reference.vertical", (DATUM_OFFSET,))
    reference["path"] = local_file(reference["path"], "reference.path")
    for key in ("field", "layer", "group_field"):
        if key in reference:
            reference[key] = _string(reference[key], f"reference.{key}")

    if "mask" in config:
        config["mask"] = local_file(config["mask"], "mask")
    if "training" in config:
        training = config["training"]
        _fields(training, "training", ("path",), ("layer", "field", "group_field"))
        training["path"] = local_file(training["path"], "training.path")
        for key in ("layer", "field", "group_field"):
            if key in training:
                training[key] = _string(training[key], f"training.{key}")
        if ("group_field" in reference) != ("group_field" in training):
            raise InputError("Specify group_field for both reference and training, or omit both")
    if "repeat" in config:
        repeat = config["repeat"]
        _fields(repeat, "repeat", ("path",), ("max_abs_delta_m", "min_footprint_overlap"))
        repeat["path"] = local_file(repeat["path"], "repeat.path")
        for key, maximum in (("max_abs_delta_m", math.inf), ("min_footprint_overlap", 1.0)):
            if key in repeat:
                repeat[key] = _number(repeat[key], f"repeat.{key}", maximum)

    breaks = config.get("depth_breaks_m", [5, 10, 15, 20])
    if not isinstance(breaks, list):
        raise InputError("depth_breaks_m must be a list of increasing positive boundaries")
    breaks = [_number(value, "depth_breaks_m") for value in breaks]
    if any(right <= left for left, right in zip([0, *breaks], breaks)):
        raise InputError("depth_breaks_m must be strictly increasing and above zero")
    config["depth_breaks_m"] = breaks

    limits = config.setdefault("limits", {})
    limit_maxima = {"max_rmse_m": math.inf, "max_abs_bias_m": math.inf, "max_abs_median_error_m": math.inf,
                    "max_p90_abs_error_m": math.inf, "max_band_rmse_m": math.inf, "max_band_abs_bias_m": math.inf,
                    "min_coverage": 1.0, "min_band_coverage": 1.0,
                    "max_abs_error_m": math.inf, "max_error_depth_fraction": 1.0, "min_within_fraction": 1.0}
    _fields(limits, "limits", (), limit_maxima)
    for key, value in limits.items():
        limits[key] = _number(value, f"limits.{key}", limit_maxima[key])
    if "min_within_fraction" in limits and not {"max_abs_error_m", "max_error_depth_fraction"} & limits.keys():
        raise InputError("limits.min_within_fraction needs max_abs_error_m or max_error_depth_fraction")
    return config


def data_inputs(config):
    """List the operands that belong in the evidence report and provenance checks."""
    inputs = [(config["reference"]["path"], "bathymetry-reference", "vector")]
    for key, kind in (("mask", "raster"), ("training", "vector"), ("repeat", "raster")):
        if key in config:
            path = config[key] if key == "mask" else config[key]["path"]
            inputs.append((path, f"bathymetry-{key}", kind))
    return inputs


def _to_depth(values, convention):
    factor = UNIT_METRES[convention["unit"]]
    if convention["positive"] == "up":
        factor = -factor
    return np.asarray(values, dtype="float64") * factor


def _raster_vertical_conflicts(raster, convention):
    issues = []
    if raster.units[0]:
        unit = raster.units[0].strip().casefold()
        if UNIT_NAMES.get(unit, unit) != convention["unit"]:
            issues.append(f"Raster band unit {raster.units[0]!r} conflicts with the declared unit")
    crs = CRS.from_user_input(raster.crs)
    vertical = next((component for component in crs.sub_crs_list if component.is_vertical), None)
    if vertical is not None:
        declared = convention["datum"]
        if declared.upper().startswith("EPSG:"):
            same = vertical.equals(CRS.from_user_input(declared))
        else:
            same = vertical.name.casefold() == declared.casefold()
        if not same:
            issues.append(f"Raster vertical CRS {vertical.name!r} conflicts with the declared datum")
        axis = vertical.axis_info[0]
        if axis.direction in ("up", "down") and axis.direction != convention["positive"]:
            issues.append(f"Raster vertical CRS has a positive-{axis.direction} axis")
    return issues


def _point_cells(spec, raster):
    """Each point's raster cell and continuous (row, col) coordinate (None without a usable point),
    its attributes, and its x and y in the raster CRS."""
    fields = list(dict.fromkeys(spec[key] for key in ("field", "group_field") if key in spec))
    source, source_layer = resolve_vector_source(spec["path"], spec.get("layer"))
    if source_layer is None and len(pyogrio.list_layers(source)) != 1:
        raise InputError("Specify a layer for a point file with multiple layers")
    meta, _, wkb, columns = pyogrio.raw.read(source, layer=source_layer, columns=fields)
    attributes = dict(zip(meta["fields"], columns))
    if any(field not in attributes for field in fields):
        raise InputError("A requested depth or group field does not exist")
    if not meta["crs"] or wkb is None:
        raise InputError("Point data requires geometries and a declared horizontal CRS")
    geometry = shapely.from_wkb(wkb)
    point = (shapely.get_type_id(geometry) == 0) & ~shapely.is_empty(geometry)
    x = shapely.get_x(geometry)
    y = shapely.get_y(geometry)
    source_crs = _horizontal_component(CRS.from_user_input(meta["crs"]))
    target_crs = _horizontal_component(CRS.from_user_input(raster.crs))
    if source_crs != target_crs and len(x):
        x, y = Transformer.from_crs(source_crs, target_crs, always_xy=True).transform(x, y)
    inverse = ~raster.transform
    cols = inverse.a * x + inverse.b * y + inverse.c
    rows = inverse.d * x + inverse.e * y + inverse.f
    valid = point & np.isfinite(rows) & np.isfinite(cols)
    cells = [None if not ok else (math.floor(row), math.floor(col)) for row, col, ok in zip(rows, cols, valid)]
    coords = [None if not ok else (float(row), float(col)) for row, col, ok in zip(rows, cols, valid)]
    return cells, coords, attributes, (np.asarray(x, dtype="float64"), np.asarray(y, dtype="float64"))


def _read_values(raster, cells):
    # Group nearby points by small windows, so a long track doesn't read the whole raster or one window per point.
    values = np.full(len(cells), np.nan)
    groups = {}
    size = 256
    for i, (row, col) in enumerate(cells):
        if 0 <= row < raster.height and 0 <= col < raster.width:
            groups.setdefault((row // size * size, col // size * size), []).append(i)
    for (row, col), indices in groups.items():
        window = Window(col, row, min(size, raster.width - col), min(size, raster.height - row))
        tile = raster.read(1, window=window, masked=True).astype("float64")
        positions = np.asarray([cells[i] for i in indices])
        values[indices] = tile[positions[:, 0] - row, positions[:, 1] - col].filled(np.nan)
    return values


def _read_bilinear(raster, coords):
    """Bilinearly interpolate band 1 at continuous (row, col) coordinates using pixel-centre spacing.

    Points outside [0, height) x [0, width) return NaN. On the outer half-pixel rim inside the grid,
    indices clamp to the boundary pixel. Any contributing neighbour (weight > 0) that is masked or
    non-finite produces NaN so interpolation never crosses a NoData boundary.
    """
    values = np.full(len(coords), np.nan)
    groups = {}
    size = 256
    height, width = raster.height, raster.width
    for i, (row, col) in enumerate(coords):
        if not (0.0 <= row < height and 0.0 <= col < width):
            continue
        rr, cc = row - 0.5, col - 0.5
        r0_raw, c0_raw = math.floor(rr), math.floor(cc)
        dr, dc = rr - r0_raw, cc - c0_raw
        r0 = min(max(r0_raw, 0), height - 1)
        r1 = min(max(r0_raw + 1, 0), height - 1)
        c0 = min(max(c0_raw, 0), width - 1)
        c1 = min(max(c0_raw + 1, 0), width - 1)
        groups.setdefault((r0 // size * size, c0 // size * size), []).append((i, r0, r1, c0, c1, dr, dc))

    for (row_tile, col_tile), items in groups.items():
        window = Window(
            col_tile,
            row_tile,
            min(size + 1, width - col_tile),
            min(size + 1, height - row_tile),
        )
        tile = raster.read(1, window=window, masked=True).astype("float64").filled(np.nan)
        for i, r0, r1, c0, c1, dr, dc in items:
            corners = (
                ((1.0 - dr) * (1.0 - dc), tile[r0 - row_tile, c0 - col_tile]),
                ((1.0 - dr) * dc, tile[r0 - row_tile, c1 - col_tile]),
                (dr * (1.0 - dc), tile[r1 - row_tile, c0 - col_tile]),
                (dr * dc, tile[r1 - row_tile, c1 - col_tile]),
            )
            acc = 0.0
            ok = True
            for weight, val in corners:
                if weight > 0.0:
                    if not math.isfinite(val):
                        ok = False
                        break
                    acc += weight * val
            if ok:
                values[i] = acc
    return values


def _same_grid(first, second):
    return (second.crs is not None and first.shape == second.shape and first.transform == second.transform
            and _horizontal_component(CRS.from_user_input(first.crs)) == _horizontal_component(CRS.from_user_input(second.crs)))


def _metrics(residual):
    if not len(residual):
        return {"mae_m": None, "rmse_m": None, "bias_m": None, "median_error_m": None, "p90_absolute_error_m": None}
    absolute = np.abs(residual)
    return {"mae_m": float(absolute.mean()), "rmse_m": float(np.sqrt(np.square(residual).mean())),
            "bias_m": float(residual.mean()), "median_error_m": float(np.median(residual)),
            "p90_absolute_error_m": float(np.percentile(absolute, 90))}


def _within(residual, depths, limits, tvu_formula: str = "linear"):
    """Whether each error agrees with the per-point vertical accuracy rule.

    ``linear`` (default): |error| <= a + b x depth.
    ``quadrature`` (IHO S-44): |error| <= sqrt(a^2 + (b x depth)^2).
    A drying sounding above the datum (negative depth) gets the depth-independent part only."""
    a = limits.get("max_abs_error_m", 0.0)
    b_depth = limits.get("max_error_depth_fraction", 0.0) * np.maximum(depths, 0.0)
    tolerance = np.hypot(a, b_depth) if tvu_formula == "quadrature" else (a + b_depth)
    return np.abs(residual) <= tolerance


def _depth_bands(depths, matched, residual, breaks):
    bands = []
    membership = np.searchsorted(breaks, depths, side="right")
    # The first band also holds drying soundings, so it starts at the shallowest reference depth when below 0.
    start = min(0.0, float(depths.min())) if len(depths) else 0.0
    for index, (lower, upper) in enumerate(zip([start, *breaks], [*breaks, None])):
        group = membership == index
        usable = matched & group
        eligible = int(group.sum())
        count = int(usable.sum())
        bands.append({"min_m": lower, "max_m_exclusive": upper, "reference_cells": eligible,
                      "matched_cells": count, "coverage": count / eligible if eligible else None,
                      **_metrics(residual[usable])})
    return bands, membership


def _reference_results(raster, config, reference_cells, reference_coords, values, invalid, evidence):
    limits = config["limits"]
    sampling = config["sampling"]
    tvu_formula = config["tvu_formula"]
    cov_min = config.get("coverage_min_depth_m")
    cov_max = config.get("coverage_max_depth_m")

    if sampling == "nearest":
        by_cell = {}
        for cell, depth in zip(reference_cells, values):
            # A negative depth is a drying sounding above the datum: a measurement, not a malformed record.
            if cell is not None and np.isfinite(depth):
                by_cell.setdefault(cell, []).append(depth)
        if not by_cell:
            return [result(AGREEMENT, NOT_RUN, "No eligible reference depths with usable coordinates.", **evidence),
                    result(COVERAGE, NOT_RUN, "No eligible reference cells to measure coverage.", **evidence)]
        sample_cells = sorted(by_cell)
        depths = np.asarray([np.median(by_cell[cell]) for cell in sample_cells])
        inside = np.asarray([0 <= row < raster.height and 0 <= col < raster.width for row, col in sample_cells])
        observed = _read_values(raster, sample_cells) * raster.scales[0] + raster.offsets[0]
    else:
        kept = [
            (cell, coord, float(depth))
            for cell, coord, depth in zip(reference_cells, reference_coords, values)
            if cell is not None and coord is not None and np.isfinite(depth)
        ]
        if not kept:
            return [result(AGREEMENT, NOT_RUN, "No eligible reference depths with usable coordinates.", **evidence),
                    result(COVERAGE, NOT_RUN, "No eligible reference cells to measure coverage.", **evidence)]
        sample_cells = [item[0] for item in kept]
        sample_coords = [item[1] for item in kept]
        depths = np.asarray([item[2] for item in kept], dtype="float64")
        inside = np.asarray([0.0 <= row < raster.height and 0.0 <= col < raster.width for row, col in sample_coords])
        observed = _read_bilinear(raster, sample_coords) * raster.scales[0] + raster.offsets[0]

    predicted = _to_depth(observed, config["output_vertical"])
    matched = np.isfinite(predicted)
    residual = predicted - depths
    breaks = config["depth_breaks_m"]

    # Coverage depth range filter (optional): scopes coverage & depth-band coverage to declared depths.
    in_cov_depth = np.ones(len(depths), dtype=bool)
    if cov_min is not None:
        in_cov_depth &= depths >= cov_min
    if cov_max is not None:
        in_cov_depth &= depths <= cov_max
    excluded_depth = int((~in_cov_depth).sum())
    cov_depth_meta = {}
    if cov_min is not None:
        cov_depth_meta["coverage_min_depth_m"] = cov_min
    if cov_max is not None:
        cov_depth_meta["coverage_max_depth_m"] = cov_max
    if cov_depth_meta:
        cov_depth_meta["excluded_outside_coverage_depth"] = excluded_depth

    unit_label = "points" if sampling == "bilinear" else "cells"
    if not in_cov_depth.any():
        output = [result(
            COVERAGE, NOT_RUN,
            f"No eligible reference {unit_label} lie within the declared coverage depth range "
            f"({excluded_depth} excluded outside depth range).",
            **evidence, sampling=sampling, **cov_depth_meta,
        )]
    else:
        cov_depths = depths[in_cov_depth]
        cov_inside = inside[in_cov_depth]
        cov_matched = matched[in_cov_depth]
        cov_residual = residual[in_cov_depth]
        cov_cells = [cell for cell, ok in zip(sample_cells, in_cov_depth) if ok]
        coverage = float(cov_matched.mean())
        bands, _ = _depth_bands(cov_depths, cov_matched, cov_residual, breaks)

        mask_details = {}
        mask_issues = []
        if "mask" in config:
            try:
                with rasterio.open(config["mask"]) as mask:
                    if mask.count != 1 or not _same_grid(raster, mask):
                        raise InputError("Coverage mask must be single-band and match the depth grid")
                    # Zero is an exclusion even if the producer also declares it as NoData.
                    mask_values = _read_values(mask, cov_cells)
                    if np.any(np.isfinite(mask_values) & ~np.isin(mask_values, [0, 1])):
                        raise InputError("Coverage mask values must be 0, 1 or NoData at reference cells")
                    accepted = cov_inside & (mask_values == 1)
                    mask_details = {"mask": config["mask"], "mask_excluded_cells": int((cov_inside & ~accepted).sum()),
                                    "unpredicted_inside_mask": int((accepted & ~cov_matched).sum()),
                                    "predictions_outside_mask": int((cov_inside & ~accepted & cov_matched).sum())}
                    if mask_details["predictions_outside_mask"]:
                        mask_issues.append("some matched predictions lie outside the supplied mask")
            except (InputError, rasterio.errors.RasterioIOError) as exc:
                mask_issues.append(str(exc))

        coverage_failures = []
        if coverage < limits.get("min_coverage", 0):
            coverage_failures.append("overall coverage is below its limit")
        if any(band["coverage"] is not None and band["coverage"] < limits.get("min_band_coverage", 0) for band in bands):
            coverage_failures.append("coverage is below its limit in one or more populated depth bands")
        if not cov_matched.any():
            coverage_failures.append(f"no eligible reference {unit_label[:-1]} has a prediction")
        coverage_warnings = list(mask_issues)
        if invalid:
            coverage_warnings.append(f"{invalid} invalid reference record(s) were excluded")
        if not {"min_coverage", "min_band_coverage"} & limits.keys():
            coverage_warnings.append("no coverage limits were supplied")
        coverage_status = FAIL if coverage_failures else WARN if coverage_warnings else PASS
        coverage_message = (f"{int(cov_matched.sum())}/{len(cov_depths)} eligible reference {unit_label} "
                            f"have usable predictions ({coverage:.1%}).")
        if cov_depth_meta and excluded_depth:
            coverage_message += f" {excluded_depth} reference {unit_label} outside the declared coverage depth range were excluded."
        if mask_details:
            coverage_message += (f" Mask excludes {mask_details['mask_excluded_cells']} in-grid reference {unit_label}. "
                                 f"{mask_details['unpredicted_inside_mask']} {unit_label} inside the mask have no prediction.")
        if coverage_failures or coverage_warnings:
            coverage_message += " " + ". ".join(coverage_failures + coverage_warnings) + "."
        output = [result(COVERAGE, coverage_status, coverage_message, **evidence, sampling=sampling, coverage=coverage,
                         reference_cells=len(cov_depths), matched_cells=int(cov_matched.sum()),
                         outside_grid_cells=int((~cov_inside).sum()), unpredicted_inside_grid=int((cov_inside & ~cov_matched).sum()),
                         invalid_reference_records=invalid, depth_bands=bands,
                         limits={key: limits[key] for key in ("min_coverage", "min_band_coverage") if key in limits},
                         **cov_depth_meta, **mask_details)]

    if not matched.any():
        return output + [result(AGREEMENT, NOT_RUN, f"No matched reference {unit_label} to estimate depth errors.",
                                **evidence, sampling=sampling)]

    all_bands, all_membership = _depth_bands(depths, matched, residual, breaks)
    stats = _metrics(residual[matched])
    error_limit_keys = ("max_rmse_m", "max_abs_bias_m", "max_abs_median_error_m", "max_p90_abs_error_m",
                        "max_band_rmse_m", "max_band_abs_bias_m",
                        "max_abs_error_m", "max_error_depth_fraction", "min_within_fraction")
    error_limits = {key: limits[key] for key in error_limit_keys if key in limits}
    failed = (stats["rmse_m"] > limits.get("max_rmse_m", math.inf)
              or abs(stats["bias_m"]) > limits.get("max_abs_bias_m", math.inf)
              or stats["p90_absolute_error_m"] > limits.get("max_p90_abs_error_m", math.inf))
    subject = "Matched-point" if sampling == "bilinear" else "Matched-cell"
    message = (f"{subject} MAE {stats['mae_m']:.3f} m, RMSE {stats['rmse_m']:.3f} m and "
               f"bias {stats['bias_m']:+.3f} m (prediction minus reference; sampling={sampling}).")
    if "max_abs_median_error_m" in limits:
        # The median exposes a constant offset, such as a wrong vertical datum, that a per-point tolerance hides.
        median, limit = stats["median_error_m"], limits["max_abs_median_error_m"]
        message += f" Median error {median:+.3f} m"
        if abs(median) > limit:
            failed = True
            message += f" exceeds the declared limit of {limit:g} m in absolute value."
        else:
            message += f" is within the declared limit of {limit:g} m in absolute value."
    if "max_p90_abs_error_m" in limits:
        p90, p90_limit = stats["p90_absolute_error_m"], limits["max_p90_abs_error_m"]
        message += f" P90 absolute error {p90:.3f} m"
        message += (f" exceeds the declared limit of {p90_limit:g} m." if p90 > p90_limit
                    else f" is within the declared limit of {p90_limit:g} m.")

    band_extras = {}
    if "max_band_rmse_m" in limits:
        failing_rmse = [b for b in all_bands if b["rmse_m"] is not None and b["rmse_m"] > limits["max_band_rmse_m"]]
        if failing_rmse:
            failed = True
            band_extras["failing_rmse_bands"] = failing_rmse
            message += f" {len(failing_rmse)} depth band(s) exceed max_band_rmse_m ({limits['max_band_rmse_m']:g} m)."
    if "max_band_abs_bias_m" in limits:
        failing_bias = [b for b in all_bands if b["bias_m"] is not None and abs(b["bias_m"]) > limits["max_band_abs_bias_m"]]
        if failing_bias:
            failed = True
            band_extras["failing_bias_bands"] = failing_bias
            message += f" {len(failing_bias)} depth band(s) exceed max_band_abs_bias_m ({limits['max_band_abs_bias_m']:g} m)."

    accuracy = {}
    if {"max_abs_error_m", "max_error_depth_fraction"} & limits.keys():
        a, b = limits.get("max_abs_error_m", 0.0), limits.get("max_error_depth_fraction", 0.0)
        within = matched & _within(residual, depths, limits, tvu_formula)
        share = float(within.sum() / matched.sum())
        per_band = []
        for index, band in enumerate(all_bands):
            in_band = matched & (all_membership == index)
            per_band.append({"min_m": band["min_m"], "max_m_exclusive": band["max_m_exclusive"],
                             "matched_cells": int(in_band.sum()), "within_cells": int((within & in_band).sum()),
                             "within_fraction": float((within & in_band).sum() / in_band.sum()) if in_band.any()
                             else None})
        rule_text = (
            "|prediction - reference| <= sqrt(max_abs_error_m^2 + (max_error_depth_fraction x reference depth)^2)"
            if tvu_formula == "quadrature" else
            "|prediction - reference| <= max_abs_error_m + max_error_depth_fraction x reference depth"
        )
        accuracy = {"vertical_accuracy": {
            "rule": rule_text, "tvu_formula": tvu_formula,
            "max_abs_error_m": a, "max_error_depth_fraction": b,
            "min_within_fraction": limits.get("min_within_fraction"), "matched_cells": int(matched.sum()),
            "within_cells": int(within.sum()), "within_fraction": share, "depth_bands": per_band}}
        tol_label = f"sqrt({a:g}^2 + ({b:g} x depth)^2)" if tvu_formula == "quadrature" else f"{a:g} m + {b:g} x depth"
        message += (f" {int(within.sum())}/{int(matched.sum())} matched {unit_label} ({share:.1%}) agree within "
                    f"{tol_label}.")
        if share < limits.get("min_within_fraction", 0.0):
            failed = True
            message += f" That is below the declared minimum share of {limits['min_within_fraction']:.1%}."
    # The a and b of the accuracy rule are reported, but only min_within_fraction judges their share.
    judged = {"max_rmse_m", "max_abs_bias_m", "max_abs_median_error_m", "max_p90_abs_error_m",
              "max_band_rmse_m", "max_band_abs_bias_m", "min_within_fraction"} & limits.keys()
    status = FAIL if failed else PASS if judged else WARN
    if failed:
        message += " At least one declared depth error limit was exceeded."
    elif not judged:
        message += " No depth error limits were supplied."
    return output + [result(AGREEMENT, status, message, **evidence, sampling=sampling, matched_cells=int(matched.sum()),
                            predictions_above_datum=int((matched & (predicted < 0)).sum()),
                            limits=error_limits, **stats, **band_extras, **accuracy)]


def _metres_per_unit(raster):
    """Metres per horizontal unit of the raster CRS: its linear unit, or about one degree of latitude."""
    horizontal = _horizontal_component(CRS.from_user_input(raster.crs))
    axis = horizontal.axis_info[0] if horizontal is not None and horizontal.axis_info else None
    if horizontal is not None and horizontal.is_geographic:
        return 111_320.0
    return float(axis.unit_conversion_factor) if axis is not None and axis.unit_conversion_factor else 1.0


def _duplicates(raster, reference_xy, reference_values, train_xy, train_values):
    """Reference points with a training point within DUPLICATE_TOLERANCE_M and, when both values are known,
    the same value: the same measurement in both sets."""
    tolerance = DUPLICATE_TOLERANCE_M / _metres_per_unit(raster)
    reference_points = shapely.points(*reference_xy)
    train_points = shapely.points(*train_xy)
    usable = np.isfinite(train_xy[0]) & np.isfinite(train_xy[1])
    tree = shapely.STRtree(np.where(usable, train_points, None))
    pairs = tree.query(np.where(np.isfinite(reference_xy[0]) & np.isfinite(reference_xy[1]), reference_points, None),
                       predicate="dwithin", distance=tolerance)
    duplicated = set()
    for ref_index, train_index in zip(*pairs):
        if train_values is None or abs(reference_values[ref_index] - train_values[train_index]) <= DUPLICATE_VALUE_TOLERANCE:
            duplicated.add(int(ref_index))
    return len(duplicated)


def _numbers(values):
    return np.asarray([float(v) if isinstance(v, (int, float, np.number)) and not isinstance(v, bool) else np.nan
                       for v in values], dtype="float64")


def _holdout_result(raster, config, reference_cells, attributes, reference_xy, evidence):
    training = dict(config["training"])
    value_field = training.get("field")
    if value_field is None:
        # Compare values in the reference's depth field when the training points carry one of that name.
        try:
            train_source, train_layer = resolve_vector_source(training["path"], training.get("layer"))
            names = pyogrio.read_info(train_source, layer=train_layer)["fields"]
        except (InputError, pyogrio.errors.DataSourceError, pyogrio.errors.DataLayerError, ValueError) as exc:
            return result(HOLDOUT, NOT_RUN, f"Cannot read training points ({exc}).", **evidence,
                          training=training["path"])
        if config["reference"]["field"] in list(names):
            value_field = training["field"] = config["reference"]["field"]
    try:
        train_cells, _train_coords, train_attributes, train_xy = _point_cells(training, raster)
    except (InputError, pyogrio.errors.DataSourceError, pyogrio.errors.DataLayerError, ValueError) as exc:
        return result(HOLDOUT, NOT_RUN, f"Cannot read training points ({exc}).", **evidence, training=training["path"])
    reference_set = {cell for cell in reference_cells if cell is not None}
    train_set = {cell for cell in train_cells if cell is not None}
    if not reference_set or not train_set:
        return result(HOLDOUT, NOT_RUN, "Both point sets must contain usable locations.", **evidence, training=training["path"])
    shared = reference_set & train_set
    located = [cell is not None for cell in reference_cells]
    reference_values = _numbers(attributes[config["reference"]["field"]])
    train_values = _numbers(train_attributes[value_field]) if value_field is not None else None
    keep = np.asarray(located)
    duplicates = _duplicates(raster, (reference_xy[0][keep], reference_xy[1][keep]), reference_values[keep],
                             train_xy, train_values)
    duplicate_rule = (f"same location within {DUPLICATE_TOLERANCE_M:g} m and same value"
                      if value_field is not None else
                      f"same location within {DUPLICATE_TOLERANCE_M:g} m (no training value field to compare)")
    shared_groups = []
    missing_groups = 0
    if "group_field" in training:
        def groups(values):
            identifiers = []
            for value in values:
                if value is None or isinstance(value, (float, np.floating)) and not math.isfinite(value):
                    identifiers.append("")
                elif isinstance(value, (float, np.floating)) and value.is_integer():
                    identifiers.append(str(int(value)))
                else:
                    identifiers.append(str(value).strip())
            return identifiers

        reference_groups = groups(attributes[config["reference"]["group_field"]])
        train_groups = groups(train_attributes[training["group_field"]])
        shared_groups = sorted((set(reference_groups) & set(train_groups)) - {""})
        missing_groups = reference_groups.count("") + train_groups.count("")
    invalid_locations = reference_cells.count(None) + train_cells.count(None)
    status = FAIL if duplicates or shared_groups else WARN if missing_groups or invalid_locations else PASS
    message = (f"Found {duplicates} reference point(s) duplicating a training point ({duplicate_rule}): "
               + ("the reference was used to build the map." if duplicates else "none."))
    if "group_field" in training:
        message += f" Found {len(shared_groups)} shared declared groups."
    message += (f" {len(shared)} of {len(reference_set)} reference cells also hold training points; shared cells alone "
                "do not show the reference was used.")
    if invalid_locations or missing_groups:
        message += " Some point records lacked a usable location or declared group."
    return result(HOLDOUT, status, message, **evidence, training=training["path"],
                  duplicate_points=duplicates, duplicate_share=duplicates / int(keep.sum()),
                  duplicate_rule=duplicate_rule, duplicate_tolerance_m=DUPLICATE_TOLERANCE_M,
                  shared_cells=len(shared), shared_cell_share=len(shared) / len(reference_set),
                  groups_checked="group_field" in training, shared_groups=shared_groups, missing_groups=missing_groups,
                  invalid_locations=invalid_locations)


def _repeat_result(raster, config, evidence):
    spec = config["repeat"]
    path = spec["path"]
    try:
        if Path(raster.name).samefile(path):
            return result(REPEAT, NOT_RUN, "Supply a separate repeat raster file.", **evidence, repeat=path)
        with rasterio.open(path) as second:
            if second.count != 1 or not _same_grid(raster, second):
                return result(REPEAT, FAIL, "Repeat raster must use the same CRS, grid and single band.", **evidence, repeat=path)
            if not all(math.isfinite(v) for v in (second.scales[0], second.offsets[0])):
                return result(REPEAT, NOT_RUN, "Repeat raster needs finite scale and offset.", **evidence, repeat=path)
            if np.dtype(second.dtypes[0]).kind not in "iuf":
                return result(REPEAT, NOT_RUN, "Repeat raster needs real numeric samples.", **evidence, repeat=path)
            conflicts = _raster_vertical_conflicts(second, config["output_vertical"])
            if conflicts:
                return result(REPEAT, FAIL, ". ".join(conflicts), **evidence, repeat=path)

            both = union = primary_only = repeat_only = 0
            max_delta = sum_squares = 0.0
            size = 512
            for row in range(0, raster.height, size):
                for col in range(0, raster.width, size):
                    window = Window(col, row, min(size, raster.width - col), min(size, raster.height - row))
                    first, later = [dataset.read(1, window=window, masked=True).astype("float64").filled(np.nan)
                                    * dataset.scales[0] + dataset.offsets[0] for dataset in (raster, second)]
                    first_valid, later_valid = np.isfinite(first), np.isfinite(later)
                    shared = first_valid & later_valid
                    both += int(shared.sum())
                    union += int((first_valid | later_valid).sum())
                    primary_only += int((first_valid & ~later_valid).sum())
                    repeat_only += int((later_valid & ~first_valid).sum())
                    delta = _to_depth(later[shared] - first[shared], config["output_vertical"])
                    if delta.size:
                        max_delta = max(max_delta, float(np.abs(delta).max()))
                        sum_squares += float(np.square(delta).sum())
    except OSError as exc:
        return result(REPEAT, NOT_RUN, f"Cannot read repeat raster ({exc}).", **evidence, repeat=path)

    if not union:
        return result(REPEAT, NOT_RUN, "Neither raster has valid predictions.", **evidence, repeat=path)
    overlap = both / union
    failed = (overlap < spec.get("min_footprint_overlap", 0)
              or (both > 0 and max_delta > spec.get("max_abs_delta_m", math.inf)))
    status = FAIL if failed else NOT_RUN if not both else PASS if len(spec) > 1 else WARN
    message = f"Prediction footprint overlap (intersection / union) is {overlap:.1%}."
    if both:
        message += f" Maximum depth difference on shared cells is {max_delta:.3f} m."
    else:
        message += " No shared cells have predictions for comparing depths."
    if failed:
        message += " At least one declared repeatability limit was exceeded."
    elif len(spec) == 1:
        message += " No repeatability limits were supplied."
    return result(REPEAT, status, message, **evidence, repeat=path, footprint_overlap=overlap,
                  shared_cells=both, primary_only_cells=primary_only, repeat_only_cells=repeat_only,
                  max_abs_delta_m=max_delta if both else None,
                  rmse_delta_m=math.sqrt(sum_squares / both) if both else None)


def check_bathymetry(dataset, config):
    evidence = {"input": dataset["path"], "reference": config["reference"]["path"]}
    with rasterio.open(dataset["path"]) as raster:
        if raster.count != 1 or not raster.crs or not math.isfinite(raster.transform.determinant) or not raster.transform.determinant:
            return [result(VERTICAL, NOT_RUN, "Bathymetry requires a single band with a usable horizontal CRS and grid.", **evidence)]
        if np.dtype(raster.dtypes[0]).kind not in "iuf" or not all(math.isfinite(v) for v in tuple(raster.transform)[:6]):
            return [result(VERTICAL, NOT_RUN, "Bathymetry requires real samples and a finite grid transform.", **evidence)]
        if not all(math.isfinite(v) for v in (raster.scales[0], raster.offsets[0])):
            return [result(VERTICAL, NOT_RUN, "Bathymetry requires finite scale and offset.", **evidence)]
        output, reference = config["output_vertical"], config["reference"]["vertical"]
        conflicts = _raster_vertical_conflicts(raster, output)
        offset = reference.get(DATUM_OFFSET)
        same_datum = output["datum"].casefold() == reference["datum"].casefold()
        if not same_datum and offset is None:
            conflicts.append("Declared datums differ. Supply depths transformed to a common vertical datum, or "
                             f"declare reference.vertical.{DATUM_OFFSET}")
        if same_datum and offset:
            conflicts.append(f"reference.vertical.{DATUM_OFFSET} is {offset:g} m, but both datums are the same")
        conventions = {"output_vertical": output, "reference_vertical": reference}
        if conflicts:
            return [result(VERTICAL, FAIL, ". ".join(conflicts) + ".", **evidence, **conventions),
                    result(AGREEMENT, NOT_RUN, "Resolve the vertical reference conflict before grading depths.", **evidence),
                    result(COVERAGE, NOT_RUN, "Depth-band coverage requires a valid vertical comparison.", **evidence)]
        if same_datum:
            results = [result(VERTICAL, PASS, "Declared datum matches. Units and direction are normalized to metres "
                              "positive down.", **evidence, **conventions)]
        else:
            # The output datum lies `offset` metres above the reference datum, so a point `d` metres below the
            # reference datum is `d + offset` metres below the output datum.
            transform = {"from": reference["datum"], "to": output["datum"], DATUM_OFFSET: offset,
                         "rule": f"depth below {output['datum']} = depth below {reference['datum']} + {offset:g} m "
                                 "(metres, positive down)"}
            results = [result(VERTICAL, PASS, f"Declared datums differ; reference depths are converted to "
                              f"{output['datum']} with the declared offset ({output['datum']} lies {offset:g} m above "
                              f"{reference['datum']}: depth below {output['datum']} = depth below {reference['datum']} "
                              f"+ {offset:g} m). Units and direction are normalized to metres positive down.",
                              **evidence, **conventions, vertical_transform=transform)]
        try:
            cells, coords, attributes, reference_xy = _point_cells(config["reference"], raster)
            values = _to_depth(attributes[config["reference"]["field"]], reference) + (offset or 0.0)
        except (InputError, pyogrio.errors.DataSourceError, pyogrio.errors.DataLayerError, ValueError, TypeError) as exc:
            return results + [result(AGREEMENT, NOT_RUN, f"Cannot compare reference points ({exc}).", **evidence),
                              result(COVERAGE, NOT_RUN, "Readable reference points and numeric depths are required.", **evidence)]
        invalid = sum(cell is None or not np.isfinite(depth) for cell, depth in zip(cells, values))
        results.extend(_reference_results(raster, config, cells, coords, values, invalid, evidence))
        if "training" in config:
            results.append(_holdout_result(raster, config, cells, attributes, reference_xy, evidence))
        if "repeat" in config:
            results.append(_repeat_result(raster, config, evidence))
        return results

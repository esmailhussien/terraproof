"""Raster checks: raster.nodata_declared, raster.resampling, raster.grid_alignment, raster.cog_layout."""

from __future__ import annotations

import math

import numpy as np
import rasterio
from pyproj import CRS
from rasterio.enums import ColorInterp, MaskFlags
from rasterio.windows import Window

from terraproof.checks.base import FAIL, NOT_RUN, PASS, WARN, result

# Grid origin and pixel size must agree within this fraction of one pixel.
GRID_TOLERANCE = 1e-6
SAFE_CATEGORICAL_METHODS = frozenset({"nearest", "mode"})

# Conventional fill values beyond a dtype's own extremes (Phase 19 plan, fixed before measuring).
# 0 is never a candidate: it is too often real data.
CONVENTIONAL_FILLS = (-999, -9999, -99999, -999999, -32767, -32768)
# Colour interpretations of measurement bands; colour, palette and alpha bands are not scanned for fill.
DATA_COLOR_INTERP = frozenset({ColorInterp.gray, ColorInterp.undefined})
# Cells read per block when scanning a band for undeclared fill.
FILL_SCAN_CELLS = 4_000_000


def _fill_candidates(dtype: str) -> set:
    """Values a band of this dtype conventionally uses as fill: the dtype's extremes (not unsigned 0),
    the float32/float64 maxima of either sign, and the conventional nines where the dtype holds them.
    Integer dtypes give exact Python ints, so 64-bit extremes are not rounded through float64."""
    kind = np.dtype(dtype)
    if kind.kind in "iu":
        info = np.iinfo(kind)
        values = {info.max} | ({info.min, *CONVENTIONAL_FILLS} if kind.kind == "i" else set())
        values = {v for v in values if info.min <= v <= info.max}
    elif kind.kind == "f":
        values = {*CONVENTIONAL_FILLS}
        for big in (float(np.finfo(np.float32).max), float(np.finfo(np.float64).max)):
            values |= {big, -big}
        with np.errstate(over="ignore"):
            values = {v for v in values if float(kind.type(v)) == v}
    else:
        return set()
    return {(int(v) if kind.kind in "iu" else float(v)) for v in values if v != 0}


class _RunningMean:
    """Mean over blocks without summing raw values: each block is averaged scaled by its own largest magnitude,
    and blocks are combined by weight. It cannot overflow where the true mean is finite, and the fill's
    magnitude never scales the other values (only the blocks it shares)."""

    def __init__(self):
        self.count, self.mean = 0, None

    def add(self, values) -> None:
        if not values.size:
            return
        values = values.astype(np.float64, copy=False)
        scale = max(abs(float(values.min())), abs(float(values.max())))
        if scale == 0 or not math.isfinite(scale):
            block = float(np.mean(values))
        else:
            block = float(np.mean(values / scale)) * scale
        total = self.count + values.size
        self.mean = block if self.mean is None else self.mean * (self.count / total) + block * (values.size / total)
        self.count = total


def _strips(src):
    rows = max(1, FILL_SCAN_CELLS // max(1, src.width))
    for row in range(0, src.height, rows):
        yield Window(0, row, src.width, min(rows, src.height - row))


def _undeclared_fill(path: str, band: int, dtype: str) -> list[dict]:
    """Every conventional fill value the band holds beyond all its other values, by at least their range.

    Reads every cell block by block; NaN and cells masked by an internal mask or alpha band are left out.
    Only bands whose colour interpretation is gray or undefined are judged: in a colour (RGB) image 255 is
    white, in a palette band it is a class code, and an alpha band is a mask.
    A first pass finds the extremes; a second runs only when an extreme is a fill candidate."""
    candidates = _fill_candidates(dtype)
    if not candidates:
        return []
    with rasterio.open(path) as src:
        if src.colorinterp[band - 1] not in DATA_COLOR_INTERP:
            return []
        flags = src.mask_flag_enums[band - 1]
        masked = MaskFlags.per_dataset in flags or MaskFlags.alpha in flags

        def cells(window):  # integers stay in their own dtype: uint64/int64 extremes do not survive float64
            data = src.read(band, window=window)
            keep = src.read_masks(band, window=window) > 0 if masked else np.ones(data.shape, bool)
            if data.dtype.kind == "f":
                keep &= ~np.isnan(data)
                return data[keep].astype(np.float64)
            return data[keep]

        lo, hi = math.inf, -math.inf
        for window in _strips(src):
            values = cells(window)
            if values.size:
                lo, hi = min(lo, values.min().item()), max(hi, values.max().item())
        targets = [value for value in dict.fromkeys((lo, hi)) if value in candidates]
        if not targets:
            return []
        total, count = 0, dict.fromkeys(targets, 0)
        mean_all, mean_rest = _RunningMean(), {value: _RunningMean() for value in targets}
        above_lo, below_hi = math.inf, -math.inf
        for window in _strips(src):
            values = cells(window)
            total += values.size
            with np.errstate(over="ignore", invalid="ignore"):
                mean_all.add(values)
                for value in targets:
                    hit = values == value
                    count[value] += int(np.count_nonzero(hit))
                    mean_rest[value].add(values[~hit])
            rest = values[values != lo]
            if rest.size:
                above_lo = min(above_lo, rest.min().item())
            rest = values[values != hi]
            if rest.size:
                below_hi = max(below_hi, rest.max().item())
    found = []
    for value in targets:
        other_lo, other_hi = (above_lo, hi) if value == lo else (lo, below_hi)
        if other_lo > other_hi:  # the band holds only this value
            other_lo = other_hi = None
        elif other_lo == other_hi and np.dtype(dtype).kind == "u":  # an unsigned two-value band (a 0/255 mask)
            continue
        elif not (other_lo - value >= other_hi - other_lo if value == lo else value - other_hi >= other_hi - other_lo):
            continue
        rest = total - count[value]
        found.append({
            "band": band,
            "value": value if isinstance(value, int) or not value.is_integer() or abs(value) >= 2**53 else int(value),
            # Exact as text: JSON readers that hold numbers as doubles round 64-bit integers.
            "value_text": exact_value(value),
            "count": count[value],
            "share": round(count[value] / total, 6),
            "other_min": other_lo,
            "other_max": other_hi,
            "mean_with": mean_all.mean,
            "mean_without": mean_rest[value].mean if rest else None,
        })
    return found


def exact_value(value) -> str:
    """A fill value as it must be typed to declare it (gdal_edit.py -a_nodata): ints whole, floats round-tripping."""
    if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
        value = int(value)
    return str(value) if isinstance(value, int) else repr(float(value))


def _describe_fill(fill: dict) -> str:
    def num(value):
        return "n/a" if value is None else f"{value:.6g}"

    others = ("it holds no other value" if fill["other_min"] is None
              else f"far outside its other values [{num(fill['other_min'])}, {num(fill['other_max'])}]")
    return (f"band {fill['band']} holds {fill['count']} cells ({fill['share']:.1%}) of {fill['value_text']}, "
            f"a conventional fill value, {others}; its mean is {num(fill['mean_with'])} with those cells "
            f"and {num(fill['mean_without'])} without")


def _fill_advice(fills: list[dict], band_count: int) -> str:
    if band_count == 1:
        return (f"Declare the fill as nodata (gdal_edit.py -a_nodata {fills[0]['value_text']}) or mask it before "
                "computing statistics.")
    # A GeoTIFF holds one nodata value for all its bands: declaring it would also hide that value in other bands.
    return ("Mask the fill in the named band(s) before computing statistics. A GeoTIFF nodata value "
            "(gdal_edit.py -a_nodata) applies to every band, so declare it only if no other band holds that value as data.")


def check_nodata(dataset: dict, valid_value: float | None = None) -> list:
    """Every band declares nodata, unless the output is a declared validity mask (`valid_value`): its
    form already says how invalid cells are written, as every value but the valid one.

    A band without nodata is read in full: a conventional fill value (-9999, -32768, the dtype's extremes,
    ±3.40282e+38 ...) lying beyond all its other values by at least their range is undeclared fill, and
    fails, because every statistic would count it as data. Fill 0 and fill inside the data range are not
    detected, and neither is an unsigned integer band of two values only (a 0/255 or 0/65535 mask), whose
    other value gives no range to judge the gap by. Colour (RGB), palette and alpha bands are not read."""
    path = dataset["path"]
    if valid_value is not None:
        return [result("raster.nodata_declared", PASS, f"{path} is a declared validity mask: {valid_value:g} is "
                       "valid and every other value invalid, so it needs no nodata value.", input=path,
                       output_valid_value=valid_value)]
    missing = [band["index"] for band in dataset["bands"] if band["nodata"] is None]
    fills = []
    for band in dataset["bands"]:
        if band["nodata"] is None:
            try:
                fills += _undeclared_fill(path, band["index"], band["dtype"])
            except Exception:  # an unreadable band keeps the plain warning below
                pass
    if fills:
        return [
            result(
                "raster.nodata_declared",
                FAIL,
                f"{path} declares no nodata, but " + "; ".join(_describe_fill(fill) for fill in fills)
                + ". Those cells are counted as data. " + _fill_advice(fills, len(dataset["bands"])),
                input=path,
                band_count=len(dataset["bands"]),
                bands_without_nodata=missing,
                undeclared_fill=fills,
            )
        ]
    if missing:
        return [
            result(
                "raster.nodata_declared",
                WARN,
                f"No nodata value declared for band(s) {missing} of {path}.",
                input=path,
                bands_without_nodata=missing,
            )
        ]
    return [
        result(
            "raster.nodata_declared",
            PASS,
            f"Nodata declared for all {len(dataset['bands'])} bands of {path}.",
            input=path,
        )
    ]


def check_cog_layout(dataset: dict) -> list:
    """Heuristic layout screen for GeoTIFFs: tiling, internal overviews when needed, and lossy JPEG compression.

    Overviews are expected only when the raster is larger than one block in some dimension
    (in any band); a raster that fits in one block gets none from GDAL and is not warned about.
    JPEG in a GeoTIFF is always lossy, so it changes stored pixel values; it suits visual
    products, not analysis values. Lossy LERC or WebP settings are not detected.
    This is not Cloud Optimized GeoTIFF validation.
    """
    if dataset["driver"] != "GTiff":
        return []
    path = dataset["path"]
    tiled = dataset["tiled"]
    overview_counts = [band["overview_count"] for band in dataset["bands"]]
    has_overviews = all(count > 0 for count in overview_counts)
    one_block = all(
        dataset["width"] <= band["block_size"]["width"] and dataset["height"] <= band["block_size"]["height"]
        for band in dataset["bands"]
    )
    evidence = {
        "input": path,
        "tiled": tiled,
        "overview_counts": overview_counts,
        "fits_one_block": one_block,
        "block_sizes": [band["block_size"] for band in dataset["bands"]],
        "compression": dataset.get("compression"),
    }
    problems = []
    if not tiled:
        problems.append("not tiled (striped layout)")
    if not one_block and not has_overviews:
        problems.append("no internal overviews")
    if (dataset.get("compression") or "").lower() == "jpeg":
        problems.append("lossy JPEG compression changes pixel values (acceptable for visual products, not analysis values)")
    if problems:
        return [
            result(
                "raster.cog_layout",
                WARN,
                f"{path} layout: {'; '.join(problems)}. This is a heuristic layout screen, not Cloud Optimized "
                "GeoTIFF validation; full conformance needs a COG validator.",
                **evidence,
            )
        ]
    if one_block and not has_overviews:
        message = (
            f"{path} is tiled and fits in one block, so no internal overviews are expected. "
            "Layout screen only; not Cloud Optimized GeoTIFF validation."
        )
    else:
        message = f"{path} is tiled and has internal overviews. Layout screen only; not Cloud Optimized GeoTIFF validation."
    return [result("raster.cog_layout", PASS, message, **evidence)]


def _same_crs(first: dict, second: dict) -> bool:
    if first["crs"] is None or second["crs"] is None:
        return first["crs"] is None and second["crs"] is None
    return CRS.from_user_input(first["crs"]["wkt"]).equals(CRS.from_user_input(second["crs"]["wkt"]))


def check_grid_alignment(rasters: list[dict]) -> list:
    """Compare every raster with the first one: CRS, pixel size and orientation, and pixel-grid origin.

    All four basis terms of the affine transform are compared, so a rotated or sheared grid never
    passes as aligned with a north-up one. The origin offset is measured in the reference grid's own
    pixel coordinates, which is also correct for matching rotated grids.
    """
    reference = rasters[0]
    a, b, c, d, e, f = (float(value) for value in reference["transform"][:6])
    determinant = a * e - b * d
    scale = max(abs(a), abs(b), abs(d), abs(e))
    tolerance = GRID_TOLERANCE * scale
    inputs = [r["path"] for r in rasters]

    problems = []
    for other in rasters[1:]:
        oa, ob, oc, od, oe, of = (float(value) for value in other["transform"][:6])
        if not _same_crs(reference, other):
            problems.append(f"CRS of {other['path']} differs from {reference['path']}")
        if abs(oa - a) > tolerance or abs(oe - e) > tolerance:
            problems.append(f"pixel size of {other['path']} differs from {reference['path']}")
        if abs(ob - b) > tolerance or abs(od - d) > tolerance:
            problems.append(f"rotation or shear of {other['path']} differs from {reference['path']}")
        if determinant == 0:
            problems.append(f"the transform of {reference['path']} is degenerate")
            continue
        # Inverse affine: the other grid's origin expressed in the reference grid's pixel coordinates.
        dx, dy = oc - c, of - f
        column = (e * dx - b * dy) / determinant
        row = (-d * dx + a * dy) / determinant
        if abs(column - round(column)) > GRID_TOLERANCE or abs(row - round(row)) > GRID_TOLERANCE:
            problems.append(f"pixel-grid origin of {other['path']} is offset from {reference['path']}")

    if problems:
        return [
            result(
                "raster.grid_alignment",
                FAIL,
                "Raster grids are not aligned: " + "; ".join(problems) + ".",
                inputs=inputs,
                problems=problems,
            )
        ]
    return [
        result(
            "raster.grid_alignment",
            PASS,
            f"All {len(rasters)} rasters share CRS, pixel size and orientation, and pixel-grid origin.",
            inputs=inputs,
            problems=[],
        )
    ]


def check_resampling(rasters: list[dict], method: str) -> list:
    """Categorical rasters need nearest or mode resampling so category codes are not blended."""
    if not rasters:
        return [
            result(
                "raster.resampling",
                NOT_RUN,
                f"Resampling '{method}' declared for categorical data, but no raster input was given.",
                method=method,
            )
        ]
    inputs = [r["path"] for r in rasters]
    if method.lower() in SAFE_CATEGORICAL_METHODS:
        return [
            result(
                "raster.resampling",
                PASS,
                f"Resampling '{method}' is suitable for categorical rasters.",
                method=method,
                categorical=True,
                inputs=inputs,
            )
        ]
    return [
        result(
            "raster.resampling",
            FAIL,
            f"Resampling '{method}' blends category codes. Use 'nearest' or 'mode' for categorical rasters.",
            method=method,
            categorical=True,
            inputs=inputs,
        )
    ]

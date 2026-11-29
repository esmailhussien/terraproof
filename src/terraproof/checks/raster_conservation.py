"""Opt-in extensive-quantity check: raster.mass_conservation.

An extensive raster (population counts, emissions, volume per cell) moved to another grid must keep its
total; bilinear or nearest-neighbour resampling of counts silently creates or loses mass.

- Same CRS, both grids north-up: the expected total is the source mass, area-weighted by exact cell
  overlap, over the output's valid cells (`same-crs-footprint`), so a clipped output is compared with
  the part of the source it covers. Mass in cells the output masks is not counted.
- Otherwise: the output's total is compared with the whole source total (`cross-crs-total`).
- Several sources (a monthly total delivered from daily rasters): the output's total is compared with
  the sum of every source's total (`summed-sources-total`), on any grid.
"""

from __future__ import annotations

import math

import numpy as np
import rasterio
from rasterio.windows import Window

from terraproof.checks.base import FAIL, NOT_RUN, PASS, result

CHECK_ID = "raster.mass_conservation"
WINDOW_SIZE = 512
DEFAULT_RTOL = 0.01


def _window_sum(src: rasterio.DatasetReader) -> tuple[float, int, int]:
    """Return (valid_sum, valid_count, nonfinite_count) across band 1 in bounded windows."""
    total = 0.0
    valid_count = 0
    nonfinite_count = 0
    scale, offset = src.scales[0], src.offsets[0]
    for row0 in range(0, src.height, WINDOW_SIZE):
        h = min(WINDOW_SIZE, src.height - row0)
        for col0 in range(0, src.width, WINDOW_SIZE):
            w = min(WINDOW_SIZE, src.width - col0)
            window = Window(col0, row0, w, h)
            raw = src.read(1, window=window, masked=True).astype("float64")
            unmasked = ~np.ma.getmaskarray(raw)
            vals = np.ma.getdata(raw) * scale + offset
            finite = np.isfinite(vals)
            nonfinite_count += int(np.count_nonzero(unmasked & ~finite))
            keep = unmasked & finite
            cnt = int(np.count_nonzero(keep))
            if cnt:
                total += float(vals[keep].sum())
                valid_count += cnt
    return total, valid_count, nonfinite_count


def _exact_same_crs_expected(src: rasterio.DatasetReader, dst: rasterio.DatasetReader) -> tuple[float, float, int, int]:
    """Compute exact area-weighted expected mass over dst's valid cells for north-up same-CRS grids.

    Returns (expected_total, observed_total, compared_cells, nonfinite_output).
    """
    st = src.transform
    dt = dst.transform
    src_cell_area = abs(st.a * st.e)
    s_scale, s_offset = src.scales[0], src.offsets[0]
    d_scale, d_offset = dst.scales[0], dst.offsets[0]

    expected_total = 0.0
    observed_total = 0.0
    compared_cells = 0
    nonfinite_output = 0

    for row0 in range(0, dst.height, WINDOW_SIZE):
        h = min(WINDOW_SIZE, dst.height - row0)
        for col0 in range(0, dst.width, WINDOW_SIZE):
            w = min(WINDOW_SIZE, dst.width - col0)
            dwin = Window(col0, row0, w, h)
            d_raw = dst.read(1, window=dwin, masked=True).astype("float64")
            d_unmasked = ~np.ma.getmaskarray(d_raw)
            d_vals = np.ma.getdata(d_raw) * d_scale + d_offset
            d_finite = np.isfinite(d_vals)
            nonfinite_output += int(np.count_nonzero(d_unmasked & ~d_finite))
            d_valid = d_unmasked & d_finite
            valid_cnt = int(np.count_nonzero(d_valid))
            if not valid_cnt:
                continue
            compared_cells += valid_cnt
            observed_total += float(d_vals[d_valid].sum())

            # Target cell edges for this window (x increasing, y decreasing for north-up)
            tx = dt.c + (col0 + np.arange(w + 1, dtype=np.float64)) * dt.a
            ty = dt.f + (row0 + np.arange(h + 1, dtype=np.float64)) * dt.e  # e < 0 -> decreasing

            # Overlapping source col/row index bounds
            sc0 = max(0, int(math.floor((tx[0] - st.c) / st.a)))
            sc1 = min(src.width, int(math.ceil((tx[-1] - st.c) / st.a)))
            sr0 = max(0, int(math.floor((ty[0] - st.f) / st.e)))
            sr1 = min(src.height, int(math.ceil((ty[-1] - st.f) / st.e)))
            if sc1 <= sc0 or sr1 <= sr0:
                continue

            swin = Window(sc0, sr0, sc1 - sc0, sr1 - sr0)
            s_raw = src.read(1, window=swin, masked=True).astype("float64")
            s_unmasked = ~np.ma.getmaskarray(s_raw)
            s_vals = np.ma.getdata(s_raw) * s_scale + s_offset
            s_valid = s_unmasked & np.isfinite(s_vals)
            density = np.where(s_valid, s_vals / src_cell_area, 0.0)

            sx = st.c + (sc0 + np.arange(sc1 - sc0 + 1, dtype=np.float64)) * st.a
            sy = st.f + (sr0 + np.arange(sr1 - sr0 + 1, dtype=np.float64)) * st.e

            wx = np.maximum(0.0, np.minimum(tx[1:, None], sx[None, 1:]) - np.maximum(tx[:-1, None], sx[None, :-1]))
            wy = np.maximum(0.0, np.minimum(ty[:-1, None], sy[None, :-1]) - np.maximum(ty[1:, None], sy[None, 1:]))
            expected_block = wy @ density @ wx.T
            expected_total += float(expected_block[d_valid].sum())

    return expected_total, observed_total, compared_cells, nonfinite_output


# Each rule a raster must meet to carry a total: the message for a source/output pair, and the reason
# naming one raster of several sources.
RULES = (
    ("Supply single-band rasters for mass conservation verification.", "is not single-band"),
    ("Both source and output rasters must declare a CRS.", "declares no CRS"),
    ("Mass conservation requires real-valued raster bands.", "is not real-valued"),
    ("Raster transforms and calibration metadata must be finite.", "has a non-finite transform or calibration"),
    ("Raster transforms must be non-degenerate.", "has a degenerate transform"),
)


def _broken_rule(ds: rasterio.DatasetReader) -> int | None:
    """The index of the first rule in RULES that ``ds`` breaks, or None."""
    if ds.count != 1:
        return 0
    if ds.crs is None:
        return 1
    if np.dtype(ds.dtypes[0]).kind not in "iuf":
        return 2
    if not all(math.isfinite(v) for v in (*ds.transform, ds.scales[0], ds.offsets[0])):
        return 3
    if ds.transform.determinant == 0:
        return 4
    return None


def _summed_sources(output: dict, sources: list, evidence: dict) -> tuple | list:
    """(summed_total, output_total, compared_cells, nonfinite_output) for several sources, each total
    added to ``evidence``, or the not-run result naming the first raster that cannot be summed."""
    def not_run(message):
        return [result(CHECK_ID, NOT_RUN, message, **evidence)]

    for source in sources:
        if source.get("kind") != "raster":
            return not_run(f"Mass source {source.get('path')} is not a raster.")
    totals = []
    for source in sources:
        with rasterio.open(source["path"]) as src:
            rule = _broken_rule(src)
            if rule is not None:
                return not_run(f"Mass source {source['path']} {RULES[rule][1]}.")
            total, valid_cells, nonfinite = _window_sum(src)
        if nonfinite:
            return not_run(f"Mass source {source['path']} has {nonfinite} non-finite unmasked cells.")
        if valid_cells == 0:
            return not_run(f"Mass source {source['path']} has no valid cells to conserve.")
        totals.append((source["path"], total))
    with rasterio.open(output["path"]) as dst:
        rule = _broken_rule(dst)
        if rule is not None:
            return not_run(f"Output {output['path']} {RULES[rule][1]}.")
        output_total, compared_cells, out_nonfinite = _window_sum(dst)
    evidence["source_totals"] = [{"path": path, "total": round(total, 6)} for path, total in totals]
    return math.fsum(total for _, total in totals), output_total, compared_cells, out_nonfinite


def check_mass_conservation(
    output: dict,
    mass_source: dict | list | None,
    *,
    rtol: float | None = None,
) -> list:
    """Verify that total extensive mass/count is conserved between ``mass_source`` and ``output``.

    ``mass_source`` is one inspected raster or a list of them, whose totals add up; a list of one is
    that raster alone."""
    rtol = DEFAULT_RTOL if rtol is None else rtol
    if isinstance(mass_source, list) and len(mass_source) <= 1:
        mass_source = mass_source[0] if mass_source else None
    several = isinstance(mass_source, list)
    evidence: dict = {
        "output": output.get("path"),
        "mass_source": ([s.get("path") for s in mass_source] if several
                        else mass_source.get("path") if mass_source else None),
        "rtol": float(rtol),
    }
    if mass_source is None:
        return [result(CHECK_ID, NOT_RUN, "Supply mass_source raster to verify extensive mass conservation.", **evidence)]
    if output.get("kind") != "raster" or (not several and mass_source.get("kind") != "raster"):
        return [result(CHECK_ID, NOT_RUN, "Mass conservation verification requires two raster datasets.", **evidence)]
    if not isinstance(rtol, (int, float)) or not math.isfinite(rtol) or rtol < 0:
        return [result(CHECK_ID, NOT_RUN, "rtol must be a finite non-negative number.", **evidence)]

    try:
        if several:
            summed = _summed_sources(output, mass_source, evidence)
            if isinstance(summed, list):
                return summed
            src_total, output_total, compared_cells, out_nonfinite = summed
            expected_total = src_total
            mode = "summed-sources-total"
        else:
            with rasterio.open(mass_source["path"]) as src, rasterio.open(output["path"]) as dst:
                broken = [r for r in (_broken_rule(src), _broken_rule(dst)) if r is not None]
                if broken:
                    return [result(CHECK_ID, NOT_RUN, RULES[min(broken)][0], **evidence)]

                src_total, src_valid_cells, src_nonfinite = _window_sum(src)
                if src_nonfinite:
                    return [result(CHECK_ID, NOT_RUN, f"Source raster has {src_nonfinite} non-finite unmasked cells.", **evidence)]
                if src_valid_cells == 0:
                    return [result(CHECK_ID, NOT_RUN, "Source raster has no valid cells to conserve.", **evidence)]

                same_north_up = (
                    src.crs == dst.crs
                    and src.transform.b == 0 and src.transform.d == 0 and src.transform.a > 0 and src.transform.e < 0
                    and dst.transform.b == 0 and dst.transform.d == 0 and dst.transform.a > 0 and dst.transform.e < 0
                )
                if same_north_up:
                    expected_total, output_total, compared_cells, out_nonfinite = _exact_same_crs_expected(src, dst)
                    mode = "same-crs-footprint"
                else:
                    output_total, compared_cells, out_nonfinite = _window_sum(dst)
                    expected_total = src_total
                    mode = "cross-crs-total"
    except (rasterio.errors.RasterioIOError, ValueError, OverflowError) as error:
        return [result(CHECK_ID, NOT_RUN, f"Cannot compare raster totals ({type(error).__name__}).", **evidence)]

    evidence.update(
        comparison_mode=mode,
        source_total=round(src_total, 6),
        expected_total=round(expected_total, 6),
        output_total=round(output_total, 6),
        compared_cells=compared_cells,
        nonfinite_output_cells=out_nonfinite,
    )
    if out_nonfinite:
        return [result(CHECK_ID, FAIL, f"Output {output['path']} contains {out_nonfinite} non-finite unmasked cell(s).", **evidence)]
    if compared_cells == 0:
        return [result(CHECK_ID, NOT_RUN, "Output raster has no valid cells to compare.", **evidence)]

    abs_diff = abs(output_total - expected_total)
    denom = abs(expected_total)
    if denom <= 1e-12:
        rel_error = 0.0 if abs_diff <= 1e-9 else float("inf")
        mass_ratio = 1.0 if abs_diff <= 1e-9 else float("inf")
    else:
        rel_error = abs_diff / denom
        mass_ratio = output_total / expected_total

    evidence.update(
        absolute_error=round(abs_diff, 6),
        relative_error=round(rel_error, 6) if math.isfinite(rel_error) else "Infinity",
        mass_ratio=round(mass_ratio, 6) if math.isfinite(mass_ratio) else "Infinity",
    )

    if rel_error > rtol:
        pct = f"{rel_error:.2%}" if math.isfinite(rel_error) else "infinite"
        ratio_pct = f"{mass_ratio:.1%}" if math.isfinite(mass_ratio) else "undefined"
        return [
            result(
                CHECK_ID,
                FAIL,
                f"Extensive quantity is not conserved in {output['path']}: output total {output_total:.4g} vs "
                f"expected {expected_total:.4g} (retains {ratio_pct}, relative error {pct} > {rtol:.2%}). "
                + ("The expected total is the sum of every source's total: check that the output is their sum, "
                   "not their mean, and that no source is missing or counted twice." if several else
                   "Use area-weighted conservative aggregation (or density resampling) instead of bilinear/nearest on count rasters."),
                **evidence,
            )
        ]

    return [
        result(
            CHECK_ID,
            PASS,
            f"Extensive quantity conserved in {output['path']}: output total {output_total:.4g} matches "
            f"expected {expected_total:.4g} within {rtol:.2%} (relative error {rel_error:.4%}, {mode}).",
            **evidence,
        )
    ]

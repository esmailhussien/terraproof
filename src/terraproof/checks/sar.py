"""SAR checks: sar.value_domain and sar.geocoded.

sar.value_domain is a plausibility screen on the declared scale of the backscatter values.
It can tell that linear and decibel values have been confused; it cannot tell that the
calibration chain, speckle filtering, or terrain correction were done correctly.

sar.geocoded reads the geometry GDAL reports for the file: a GCP-only raster has neither a
CRS nor a real geotransform, so pixel coordinates are sensor- or slant-range coordinates.
"""

from __future__ import annotations

import warnings

import numpy as np
import rasterio
from rasterio.enums import Resampling

from terraproof.checks.base import FAIL, NOT_RUN, PASS, result

# One sample every STRIDE x STRIDE pixels, windowed so large SAR scenes stay cheap.
STRIDE = 8

# sigma0 in dB: p1 and p99 of a terrestrial surface scene sit well inside this window.
DB_MIN_P1 = -50.0
DB_MAX_P99 = 15.0

# sigma0 linear: non-negative, and a p99 at or below this catches a dB domain declared linear.
LINEAR_MIN = 0.0
LINEAR_MAX_P99 = 5.0

# A linear declaration with values entirely inside [0, 1] is the signature of dB data that
# was written without the log; a dB declaration with values entirely in [0, 1] is the
# signature of linear data (or of a fraction-like input).
UNIT_INTERVAL = (0.0, 1.0)

SAR_EXPECTS = ("sigma0-db", "sigma0-linear")


def _sampled_values(dataset: dict) -> tuple[np.ndarray, dict]:
    """Fixed-stride sample of band 1 with the raster's scale/offset applied."""
    with rasterio.open(dataset["path"]) as src:
        data = src.read(1, masked=True, out_shape=src.shape, resampling=Resampling.nearest)
    rows = np.arange(0, data.shape[0], STRIDE)
    cols = np.arange(0, data.shape[1], STRIDE)
    sample = data[np.ix_(rows, cols)]
    values = np.ma.compressed(sample).astype(np.float64)
    band = dataset["bands"][0]
    scale, offset = band["scale"], band["offset"]
    if scale != 1.0 or offset != 0.0:
        values = values * scale + offset
    info = {"stride": STRIDE, "scale": scale, "offset": offset, "sampled_pixels": int(values.size)}
    return values, info


def check_value_domain(rasters: list[dict], expect: str | None) -> list:
    """Screen sampled backscatter values against the domain declared by `expect`."""
    if expect not in SAR_EXPECTS:
        return [
            result(
                "sar.value_domain",
                NOT_RUN,
                f"No SAR scale declared (sar_expect must be one of {', '.join(SAR_EXPECTS)}); "
                "the value domain cannot be checked.",
                inputs=[dataset["path"] for dataset in rasters],
                sar_expect=expect,
            )
        ]
    if not rasters:
        return [
            result(
                "sar.value_domain",
                NOT_RUN,
                f"Scale '{expect}' declared, but no raster input was given.",
                sar_expect=expect,
            )
        ]

    results = []
    for dataset in rasters:
        values, info = _sampled_values(dataset)
        path = dataset["path"]
        evidence = {
            "input": path,
            "sar_expect": expect,
            "stride": STRIDE,
            "scale": info["scale"],
            "offset": info["offset"],
            "sampled_pixels": info["sampled_pixels"],
        }
        if values.size == 0:
            return_results = [
                result(
                    "sar.value_domain",
                    NOT_RUN,
                    f"No valid pixels were sampled in {path}; the value domain was not evaluated.",
                    **evidence,
                )
            ]
            results.extend(return_results)
            continue

        finite = values[np.isfinite(values)]
        if finite.size != values.size:
            results.append(
                result(
                    "sar.value_domain",
                    FAIL,
                    f"{values.size - finite.size} of {values.size} sampled pixels in {path} are NaN or infinite "
                    "after scale and offset were applied; this is a data error and is not passed.",
                    **evidence,
                )
            )
            continue
        p1, p99 = (float(x) for x in np.percentile(values, [1, 99]))
        vmin, vmax = float(values.min()), float(values.max())
        evidence.update({"min": vmin, "max": vmax, "p1": p1, "p99": p99})

        if expect == "sigma0-db":
            in_db_domain = DB_MIN_P1 <= p1 and p99 <= DB_MAX_P99
            looks_linear = UNIT_INTERVAL[0] <= vmin and vmax <= UNIT_INTERVAL[1]
            # A whole raster inside [0, 1] sits inside the decibel window too, so the unit-interval
            # signature has to be tested before the domain test or it would be a false pass.
            if looks_linear:
                results.append(
                    result(
                        "sar.value_domain",
                        FAIL,
                        f"sigma0 is declared as decibel but every sampled value in {path} lies inside [0, 1] "
                        f"(min={vmin:.4g}, max={vmax:.4g}). One possible cause is linear sigma0 written without "
                        "the log; a wrong calibration or a fraction-like input can give the same signature.",
                        **evidence,
                    )
                )
                continue
            if in_db_domain:
                results.append(
                    result(
                        "sar.value_domain",
                        PASS,
                        f"Sampled sigma0 values in {path} are in the decibel domain (p1={p1:.4g} dB, "
                        f"p99={p99:.4g} dB, expected within [{DB_MIN_P1:g}, {DB_MAX_P99:g}] dB). "
                        "This is a domain screen; it does not verify the calibration chain.",
                        **evidence,
                    )
                )
                continue
            results.append(
                result(
                    "sar.value_domain",
                    FAIL,
                    f"Sampled sigma0 values in {path} are outside the decibel domain (p1={p1:.4g} dB, "
                    f"p99={p99:.4g} dB, expected within [{DB_MIN_P1:g}, {DB_MAX_P99:g}] dB). One possible cause is "
                    "that linear values were labelled as decibel.",
                    **evidence,
                )
            )
            continue

        in_linear_domain = vmin >= LINEAR_MIN and p99 <= LINEAR_MAX_P99
        if in_linear_domain:
            results.append(
                result(
                    "sar.value_domain",
                    PASS,
                    f"Sampled sigma0 values in {path} are in the linear domain (min={vmin:.4g} >= "
                    f"{LINEAR_MIN:g}, p99={p99:.4g} <= {LINEAR_MAX_P99:g}). This is a domain screen; it does not "
                    "verify the calibration chain.",
                    **evidence,
                )
            )
            continue
        if vmin < LINEAR_MIN:
            results.append(
                result(
                    "sar.value_domain",
                    FAIL,
                    f"sigma0 is declared as linear but some sampled pixels in {path} are negative "
                    f"(min={vmin:.4g}). Linear backscatter cannot be negative; one possible cause is that "
                    "decibel values were written under a linear declaration.",
                    **evidence,
                )
            )
            continue
        results.append(
            result(
                "sar.value_domain",
                FAIL,
                f"Sampled sigma0 values in {path} exceed the linear domain (p99={p99:.4g} > "
                f"{LINEAR_MAX_P99:g}). One possible cause is that decibel values were written under a linear "
                "declaration.",
                **evidence,
            )
        )
    return results


def _is_identity(transform) -> bool:
    return tuple(transform) == (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)


def check_geocoded(rasters: list[dict]) -> list:
    """A raster is geocoded when it carries both a CRS and a real geotransform.

    GCP-only geometry (no CRS, no transform, ground control points instead) means the pixel
    coordinates are not map coordinates. An identity transform is pixel coordinates too.
    """
    if not rasters:
        return [
            result("sar.geocoded", NOT_RUN, "No raster input to check for geocoding.")
        ]

    results = []
    for dataset in rasters:
        path = dataset["path"]
        crs = dataset["crs"]
        transform = dataset["transform"]
        with rasterio.open(path) as src:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                gcps, gcp_crs = src.gcps
        gcp_count = len(list(gcps)) if gcps else 0
        evidence = {
            "input": path,
            "crs_defined": crs is not None,
            "epsg": crs["epsg"] if crs else None,
            "transform": list(transform),
            "identity_transform": _is_identity(transform),
            "gcp_count": gcp_count,
            "gcp_crs": gcp_crs.to_string() if gcp_crs else None,
        }
        if crs is None and gcp_count:
            results.append(
                result(
                    "sar.geocoded",
                    FAIL,
                    f"{path} is not geocoded: GCP-only geometry with {gcp_count} ground control points and no "
                    "CRS or geotransform. Pixel coordinates are sensor or slant-range coordinates, not map "
                    "coordinates; apply a terrain correction before spatial analysis.",
                    **evidence,
                )
            )
            continue
        if crs is None:
            results.append(
                result(
                    "sar.geocoded",
                    FAIL,
                    f"{path} is not geocoded: no CRS and no ground control points, so its pixels cannot be "
                    "placed on the Earth.",
                    **evidence,
                )
            )
            continue
        if _is_identity(transform):
            results.append(
                result(
                    "sar.geocoded",
                    FAIL,
                    f"{path} is not geocoded: the transform is the identity, so pixel indices are being read as "
                    "coordinates. Apply a terrain correction before spatial analysis.",
                    **evidence,
                )
            )
            continue
        results.append(
            result(
                "sar.geocoded",
                PASS,
                f"{path} carries a CRS ({evidence['epsg']}) and a non-identity geotransform, so its pixels are "
                "map coordinates.",
                **evidence,
            )
        )
    return results


ORBIT_DIRECTIONS = ("ascending", "descending")


def check_orbit_consistency(stac_items: list[dict], orbit_direction: str | None = None,
                            relative_orbit: int | str | None = None) -> list:
    """Opt-in: multi-date SAR STAC items share one relative orbit and one orbit direction.

    Differencing ascending against descending passes, or different relative orbits, maps the change in
    viewing geometry (foreshortening, layover, shadow) as surface change. Both `sat:orbit_state` and
    `sat:relative_orbit` must be stated on every item; a mismatch among the stated values fails.

    A declared `orbit_direction` (ascending or descending) requires every item to have that `sat:orbit_state`; a
    declared `relative_orbit` requires every item to have that relative orbit, or allows any with "any". Neither
    declared keeps the default rule: all items share one direction and one relative orbit."""
    evidence: dict = {"inputs": [item["path"] for item in stac_items]}
    if orbit_direction is not None:
        evidence["orbit_direction"] = orbit_direction
    if relative_orbit is not None:
        evidence["relative_orbit"] = relative_orbit
    if orbit_direction is not None and orbit_direction not in ORBIT_DIRECTIONS:
        return [result("sar.orbit_consistency", NOT_RUN, "orbit_direction must be ascending or descending, not "
                       f"{orbit_direction!r}.", **evidence)]
    if relative_orbit is not None and relative_orbit != "any" and (type(relative_orbit) is not int or relative_orbit < 1):
        return [result("sar.orbit_consistency", NOT_RUN, "relative_orbit must be a positive integer or 'any', not "
                       f"{relative_orbit!r}.", **evidence)]
    fixed = orbit_direction is not None or type(relative_orbit) is int  # a declared value can judge a single item
    if len(stac_items) < (1 if fixed else 2):
        return [result("sar.orbit_consistency", NOT_RUN, "Supply at least one SAR STAC item to check against the "
                       "declared orbit." if fixed else "Supply at least two SAR STAC items to compare their orbits.",
                       **evidence)]
    any_orbit = relative_orbit == "any"
    records = [{"item": item["path"], "id": item.get("id"), "sat:orbit_state": item.get("sat_orbit_state"),
                "sat:relative_orbit": item.get("sat_relative_orbit")} for item in stac_items]
    states = sorted({str(r["sat:orbit_state"]).strip().lower() for r in records if r["sat:orbit_state"] is not None})
    orbits = sorted({r["sat:relative_orbit"] for r in records if r["sat:relative_orbit"] is not None}, key=str)
    missing = [r["item"] for r in records
               if r["sat:orbit_state"] is None or (r["sat:relative_orbit"] is None and not any_orbit)]
    evidence.update(items=records, orbit_states=states, relative_orbits=orbits, missing_orbit_metadata=missing)
    geometry = "one" if orbit_direction is None and relative_orbit is None else "the declared"
    problems = []
    if orbit_direction is not None and set(states) - {orbit_direction}:
        problems.append(f"orbit directions {', '.join(states)} where {orbit_direction} is required")
    elif len(states) > 1:
        problems.append(f"mixed orbit directions ({', '.join(states)})")
    if type(relative_orbit) is int and {str(o).strip() for o in orbits} - {str(relative_orbit)}:
        problems.append(f"relative orbits {', '.join(map(str, orbits))} where {relative_orbit} is required")
    elif relative_orbit is None and len(orbits) > 1:
        problems.append(f"mixed relative orbits ({', '.join(map(str, orbits))})")
    if problems:
        return [result("sar.orbit_consistency", FAIL,
                       f"The SAR STAC items do not share {geometry} viewing geometry: {'; '.join(problems)}. "
                       "Differencing them maps viewing-geometry change as surface change.", **evidence)]
    if missing:
        needed = "sat:orbit_state" if any_orbit else "both sat:orbit_state and sat:relative_orbit"
        return [result("sar.orbit_consistency", NOT_RUN,
                       f"Cannot confirm {geometry} viewing geometry: {len(missing)} item(s) do not state {needed}.",
                       **evidence)]
    direction = (f"the required orbit direction {orbit_direction}" if orbit_direction is not None
                 else f"orbit direction {states[0]}")
    orbit = ("any relative orbit, as declared (" + ", ".join(map(str, orbits)) + ")" if any_orbit
             else f"the required relative orbit {relative_orbit}" if type(relative_orbit) is int
             else f"relative orbit {orbits[0]}")
    return [result("sar.orbit_consistency", PASS,
                   f"All {len(stac_items)} SAR STAC items share {direction} and {orbit}.", **evidence)]

"""Opt-in GeoAI check: geoai.spatial_leakage.

A random split of spatially autocorrelated samples puts test samples on, or right next to, training
samples, which inflates accuracy. The check measures every test feature's distance to its nearest
training feature in metres: in the training split's CRS when that is projected in metres (and not
Web Mercator), otherwise in a local azimuthal equidistant projection centred on both splits.
"""

from __future__ import annotations

import math

import numpy as np
import pyogrio.raw
import pyproj
import shapely

from terraproof._common import is_web_mercator, resolve_vector_source
from terraproof.checks.base import FAIL, NOT_RUN, PASS, WARN, result

CHECK_ID = "geoai.spatial_leakage"
SAMPLE_LIMIT = 10
POINT_LIMIT = 50
# Without a declared buffer, a median nearest-training distance below this share of the study extent's
# diagonal (with at least INTERLEAVE_MIN_TEST test features) reads as an interleaved random split.
INTERLEAVE_RATIO = 0.02
INTERLEAVE_MIN_TEST = 10


def _read(dataset: dict) -> tuple[list[int], list, pyproj.CRS]:
    if dataset.get("kind") != "vector":
        raise ValueError(f"{dataset.get('path')} is not a vector dataset")
    if dataset.get("crs") is None:
        raise ValueError(f"no CRS defined for {dataset['path']}")
    source, source_layer = resolve_vector_source(dataset["path"], dataset.get("layer"))
    _meta, _fids, raw, _fields = pyogrio.raw.read(source, layer=source_layer, columns=[])
    geoms = shapely.from_wkb(raw) if raw is not None else []
    indices = [i for i, g in enumerate(geoms) if g is not None and not shapely.is_empty(g)]
    return indices, [geoms[i] for i in indices], pyproj.CRS.from_wkt(dataset["crs"]["wkt"])


def _reproject(geoms: list, source: pyproj.CRS, target: pyproj.CRS) -> list:
    if source.equals(target) or not geoms:
        return list(geoms)
    transformer = pyproj.Transformer.from_crs(source, target, always_xy=True)
    return list(shapely.transform(np.asarray(geoms, dtype=object),
                                  lambda xy: np.column_stack(transformer.transform(xy[:, 0], xy[:, 1]))))


def _metric_native(crs_dict: dict) -> bool:
    units = (crs_dict.get("horizontal_axis_units") or "").lower()
    return (crs_dict.get("horizontal_kind") == "projected" and not is_web_mercator(crs_dict)
            and ("metre" in units or "meter" in units))


def _local_aeqd(geoms: list, crs: pyproj.CRS) -> pyproj.CRS:
    minx, miny, maxx, maxy = shapely.total_bounds(geoms)
    lon, lat = pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform((minx + maxx) / 2,
                                                                                       (miny + maxy) / 2)
    if not (math.isfinite(lon) and math.isfinite(lat)):
        raise ValueError("the splits have no finite WGS 84 centre")
    return pyproj.CRS.from_proj4(f"+proj=aeqd +lat_0={lat:.6f} +lon_0={lon:.6f} +datum=WGS84 +units=m +no_defs")


def check_spatial_leakage(train: dict | None, test: dict | None, *, min_buffer_m: float | None = None) -> list:
    """Fail when a test feature intersects a training feature or, with `min_buffer_m`, lies within that many
    metres of one; warn when, with no buffer declared, test samples are tightly interleaved with training
    samples; pass otherwise."""
    buffer_m = 0.0 if min_buffer_m is None else min_buffer_m
    evidence: dict = {"inputs": [d["path"] for d in (train, test) if d is not None],
                      "train_split": train.get("path") if train else None,
                      "test_split": test.get("path") if test else None, "min_buffer_m": buffer_m}
    if train is None or test is None:
        return [result(CHECK_ID, NOT_RUN, "Supply both train_split and test_split vectors to check spatial leakage.",
                       **evidence)]
    if not isinstance(buffer_m, (int, float)) or not math.isfinite(buffer_m) or buffer_m < 0:
        return [result(CHECK_ID, NOT_RUN, "leakage_buffer_m must be a finite number of metres, 0 or more.", **evidence)]
    try:
        _train_idx, train_geoms, train_crs = _read(train)
        test_idx, test_geoms, test_crs = _read(test)
        if not train_geoms or not test_geoms:
            return [result(CHECK_ID, NOT_RUN, "Both splits need at least one non-empty geometry.", **evidence)]
        test_geoms = _reproject(test_geoms, test_crs, train_crs)
        if _metric_native(train["crs"]):
            work_crs, mode = train_crs, "native-projected"
        else:
            work_crs, mode = _local_aeqd(train_geoms + test_geoms, train_crs), "local-aeqd"
            train_geoms = _reproject(train_geoms, train_crs, work_crs)
            test_geoms = _reproject(test_geoms, train_crs, work_crs)
    except Exception as error:
        return [result(CHECK_ID, NOT_RUN, f"Cannot measure the splits in metres: {error}", **evidence)]

    tree = shapely.STRtree(train_geoms)
    nearest = tree.nearest(test_geoms)
    distances = shapely.distance(np.asarray(test_geoms, dtype=object),
                                 np.asarray(train_geoms, dtype=object)[nearest]).astype("float64")
    intersecting = np.zeros(len(test_geoms), dtype=bool)
    hits, _ = tree.query(test_geoms, predicate="intersects")
    intersecting[hits] = True
    within = (distances <= buffer_m) if buffer_m > 0 else np.zeros(len(test_geoms), dtype=bool)
    leaked = intersecting | within
    minx, miny, maxx, maxy = shapely.total_bounds(train_geoms + test_geoms)
    diagonal = float(math.hypot(maxx - minx, maxy - miny))
    median = float(np.median(distances))
    points = []
    to_wgs = pyproj.Transformer.from_crs(work_crs, "EPSG:4326", always_xy=True)
    for i in np.flatnonzero(leaked)[:POINT_LIMIT].tolist():
        centroid = shapely.centroid(test_geoms[i])
        lon, lat = to_wgs.transform(centroid.x, centroid.y)
        if math.isfinite(lon) and math.isfinite(lat):
            points.append([round(float(lon), 6), round(float(lat), 6)])
    count, total = int(leaked.sum()), len(test_geoms)
    evidence.update(metric_crs_mode=mode, train_count=len(train_geoms), test_count=total,
                    overlapping_or_colocated_count=int(intersecting.sum()), within_buffer_count=int(within.sum()),
                    leaked_test_count=count, leaked_fraction=round(count / total, 6),
                    min_distance_m=round(float(distances.min()), 4),
                    p10_distance_m=round(float(np.percentile(distances, 10)), 4), median_distance_m=round(median, 4),
                    extent_diagonal_m=round(diagonal, 2),
                    sample_leaked_test_indices=[test_idx[i] for i in np.flatnonzero(leaked)[:SAMPLE_LIMIT].tolist()],
                    leaked_points_wgs84=points)
    if count:
        reason = f"{int(intersecting.sum())} intersecting or co-located"
        if buffer_m > 0:
            reason += f", {int(within.sum())} within {buffer_m:g} m"
        return [result(CHECK_ID, FAIL,
                       f"Spatial train/test leakage: {count} of {total} test features ({count / total:.1%}) touch the "
                       f"training split ({reason}; nearest {distances.min():.2f} m). Split by spatial blocks or "
                       "clusters instead of at random.", **evidence)]
    if buffer_m == 0 and total >= INTERLEAVE_MIN_TEST and diagonal > 0 and median / diagonal < INTERLEAVE_RATIO:
        evidence["interleaved_split_suspected"] = True
        return [result(CHECK_ID, WARN,
                       f"No test feature touches a training feature, but the splits are interleaved: the median "
                       f"nearest-training distance {median:.2f} m is {median / diagonal:.2%} of the {diagonal:.0f} m "
                       "extent. Declare the autocorrelation range as leakage_buffer_m to test it.", **evidence)]
    separation = f"at least {buffer_m:g} m from" if buffer_m > 0 else "clear of"
    return [result(CHECK_ID, PASS,
                   f"All {total} test features are {separation} the {len(train_geoms)} training features (nearest "
                   f"{distances.min():.2f} m, median {median:.2f} m).", **evidence)]

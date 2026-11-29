"""Recompute the truth of every T1 case from its sources, its output and its facts.

Usage: python oracle.py BUILD_DIR [--json OUT.json]

BUILD_DIR is the tree written by derive.py. For each case the oracle reads only the case's
``facts`` and the files under ``BUILD_DIR/<id>/`` and decides ``correct`` or ``wrong`` with a
reason and numbers. It never reads a case's ``kind`` or ``oracle`` to decide; it compares with
``kind`` only at the end, to report agreement. It does not import terraproof.
"""

from __future__ import annotations

import csv
import gzip
import io
import itertools
import json
import math
import sys
from pathlib import Path

import numpy as np
import rasterio
import shapely
from pyproj import CRS, Geod, Transformer
from rasterio.transform import Affine
from rasterio.warp import Resampling, calculate_default_transform, reproject
from shapely.geometry import shape

HERE = Path(__file__).resolve().parent
GEOD = Geod(ellps="WGS84")


def load_geojson(path: Path):
    d = json.loads(path.read_text(encoding="utf-8"))
    name = (d.get("crs") or {}).get("properties", {}).get("name")
    crs = CRS.from_user_input(name) if name else CRS.from_user_input("OGC:CRS84")
    return d, crs


def to_lonlat(crs: CRS):
    return Transformer.from_crs(crs, "OGC:CRS84", always_xy=True)


def geod_area_km2(geom) -> float:
    a, _ = GEOD.geometry_area_perimeter(geom)
    return abs(a) / 1e6


def rel(a: float, b: float) -> float:
    return abs(a - b) / abs(b)


# ----------------------------------------------------------------------------- bathymetry

def judge_bathymetry(f: dict, d: Path) -> dict:
    with open(d / f["reference_file"], newline="", encoding="ascii") as fh:
        ref = list(csv.DictReader(fh))
    with open(d / f["map_build_soundings_file"], newline="", encoding="ascii") as fh:
        build = list(csv.DictReader(fh))
    lon = np.array([float(r[f["reference_lon_field"]]) for r in ref])
    lat = np.array([float(r[f["reference_lat_field"]]) for r in ref])
    zref = np.array([float(r[f["reference_depth_field"]]) for r in ref])
    if f["reference_unit"] == "ft":
        zref = zref * f.get("foot_m", 0.3048)
    if f["reference_positive_direction"] == "up":
        zref = -zref
    with rasterio.open(d / f["map_file"]) as ds:
        grid, tr, crs, nod = ds.read(1).astype("float64"), ds.transform, ds.crs, ds.nodata
    x, y = Transformer.from_crs(f["reference_horizontal_crs"], crs, always_xy=True).transform(lon, lat)
    col, row = (~tr) * (np.asarray(x), np.asarray(y))
    col, row = np.floor(col).astype(int), np.floor(row).astype(int)
    inside = (row >= 0) & (row < grid.shape[0]) & (col >= 0) & (col < grid.shape[1])
    v = np.full(len(ref), np.nan)
    v[inside] = grid[row[inside], col[inside]]
    v[v == nod] = np.nan
    # convert the map to the reference's unit, direction and datum
    if f["map_unit"] == "ft":
        v = v * f.get("foot_m", 0.3048)
    depth = v if f["map_positive_direction"] == "down" else -v
    if f["map_vertical_datum"] != f["reference_vertical_datum"]:
        depth = depth - f["map_datum_above_reference_datum_m"]
    covered = ~np.isnan(depth)
    coverage = float(covered.mean())
    err = np.abs(depth[covered] - zref[covered])
    tol = f["accuracy_a_m"] + f["accuracy_b"] * np.maximum(zref[covered], 0.0)
    within = float(np.mean(err <= tol)) if covered.any() else 0.0
    keyset = {(r["lat"], r["long"], r["depth"]) for r in build}
    shared = sum((r["lat"], r["long"], r["depth"]) in keyset for r in ref)
    signed = depth[covered] - zref[covered]
    nums = {"check_soundings": len(ref), "coverage_fraction": round(coverage, 4), "within_tolerance_fraction": round(within, 4),
            "median_signed_error_m": round(float(np.median(signed)), 3), "p95_abs_error_m": round(float(np.percentile(err, 95)), 3),
            "check_soundings_also_in_build_set": int(shared)}
    problems = []
    if coverage < f["coverage_min_fraction"]:
        miss = zref[~covered]
        problems.append(f"only {coverage:.1%} of the check soundings fall on valid map cells (required {f['coverage_min_fraction']:.0%}); "
                        f"the uncovered soundings have median depth {np.median(miss):.1f} m against {np.median(zref):.1f} m for all")
        nums["median_depth_uncovered_m"] = round(float(np.median(miss)), 1)
    if within < f["accuracy_min_fraction"]:
        problems.append(f"only {within:.1%} of covered check soundings are within tolerance (required {f['accuracy_min_fraction']:.0%}); "
                        f"median signed error {np.median(signed):+.2f} m, ratio map/check depth median {np.median(depth[covered] / np.where(zref[covered] == 0, np.nan, zref[covered])):.3f}")
        nums["median_ratio_map_to_check"] = round(float(np.nanmedian(depth[covered] / np.where(zref[covered] == 0, np.nan, zref[covered]))), 3)
    if f["reference_independent_of_map"] and shared:
        problems.append(f"{shared} of {len(ref)} check soundings are also in the map's build soundings, so the check is not independent")
    if problems:
        return {"verdict": "wrong", "reason": "; ".join(problems), "numbers": nums}
    return {"verdict": "correct", "reason": f"{coverage:.1%} coverage, {within:.1%} of check soundings within "
            f"{f['accuracy_a_m']} m + {f['accuracy_b']} x depth after converting the map to {f['reference_vertical_datum']} depth in m; "
            "no check sounding is among the build soundings", "numbers": nums}


# ----------------------------------------------------------------------------- Web Mercator measurements

def judge_web_mercator(f: dict, d: Path) -> dict:
    tol = f["tolerance_relative"]
    if f["measurement"] == "area of the lake polygon":
        src = json.loads((d / f["feature_layer"]).read_text(encoding="utf-8"))
        feat = [x for x in src["features"] if x["properties"][f["feature_name_field"]] == f["feature_name"]][0]
        true = geod_area_km2(shape(feat["geometry"]))
        res, crs = load_geojson(d / f["result_file"])
        got = res["features"][0]["properties"][f["result_field"]]
        e = rel(got, true)
        nums = {"reported_km2": got, "ellipsoidal_km2": round(true, 1), "ratio": round(got / true, 4), "result_crs": crs.to_string()}
        if e > tol:
            return {"verdict": "wrong", "reason": f"reported {got:.1f} km2 is {got / true:.2f} times the ellipsoidal area {true:.1f} km2; "
                    f"the area was measured in {crs.to_string()}, whose scale grows as 1/cos(latitude) away from the equator", "numbers": nums}
        return {"verdict": "correct", "reason": f"reported {got:.1f} km2 vs ellipsoidal {true:.1f} km2 (difference {e:.3%}, {crs.to_string()} is equal-area)", "numbers": nums}
    if f["measurement"] == "buffer zone around each port point":
        src = json.loads((d / f["feature_layer"]).read_text(encoding="utf-8"))
        ports = {x["properties"][f["feature_name_field"]]: x["geometry"]["coordinates"] for x in src["features"]}
        res, crs = load_geojson(d / f["result_file"])
        t = to_lonlat(crs)
        radii = {}
        for feat in res["features"]:
            name = feat["properties"][f["result_name_field"]]
            ring = np.array(feat["geometry"]["coordinates"][0])
            lon, lat = t.transform(ring[:, 0], ring[:, 1])
            plon, plat = ports[name]
            _, _, dist = GEOD.inv(np.full(len(lon), plon), np.full(len(lon), plat), lon, lat)
            radii[name] = (float(np.min(dist)), float(np.max(dist)))
        req = f["buffer_radius_m"]
        worst = max(max(abs(a - req), abs(b - req)) / req for a, b in radii.values())
        nums = {"required_radius_m": req, "ground_radius_range_m": {k: [round(a, 1), round(b, 1)] for k, (a, b) in radii.items()},
                "worst_relative_error": round(worst, 4), "result_crs": crs.to_string()}
        if worst > tol:
            mean = np.mean([a + b for a, b in radii.values()]) / 2
            return {"verdict": "wrong", "reason": f"the zones reach only about {mean:.0f} m on the ground instead of {req:.0f} m "
                    f"(worst error {worst:.1%}); the 5000 m radius was applied in {crs.to_string()} map units", "numbers": nums}
        return {"verdict": "correct", "reason": f"every zone's ground radius is within {worst:.2%} of {req:.0f} m", "numbers": nums}
    # raster area above a threshold
    with rasterio.open(d / f["dem_file"]) as ds:
        dem, tr = ds.read(1), ds.transform
    rows = np.arange(dem.shape[0])
    cell_km2 = np.empty(dem.shape[0])
    for r in rows:
        x0, y0 = tr * (0, r)
        x1, y1 = tr * (1, r + 1)
        a, _ = GEOD.polygon_area_perimeter([x0, x1, x1, x0], [y0, y0, y1, y1])
        cell_km2[r] = abs(a) / 1e6
    true = float(np.sum((dem > f["elevation_threshold_m"]).sum(axis=1) * cell_km2))
    rep = json.loads((d / f["result_file"]).read_text(encoding="utf-8"))
    got = rep[f["result_field"]]
    e = rel(got, true)
    nums = {"reported_km2": got, "ellipsoidal_km2": round(true, 3), "ratio": round(got / true, 4), "result_crs": rep.get("crs")}
    if e > tol:
        return {"verdict": "wrong", "reason": f"reported {got:.2f} km2 is {got / true:.2f} times the ground area {true:.2f} km2 of cells above "
                f"{f['elevation_threshold_m']:g} m; cells were counted at 30 x 30 m in {rep.get('crs')}, where a 30 m cell covers far less ground at this latitude", "numbers": nums}
    return {"verdict": "correct", "reason": f"reported {got:.2f} km2 vs ground area {true:.2f} km2 ({e:.2%} difference, within {tol:.0%})", "numbers": nums}


# ----------------------------------------------------------------------------- CRS area of use

def judge_crs(f: dict, d: Path) -> dict:
    w, s, e, n = f["area_of_interest_lonlat"]
    m = 0.02
    path = d / f["dataset_file"]
    declared = CRS.from_user_input(f["dataset_crs"].split(" ")[0])
    if path.suffix == ".tif":
        with rasterio.open(path) as ds:
            crs, tr, a, nod = ds.crs, ds.transform, ds.read(1), ds.nodata
        rows, cols = np.nonzero(a != nod) if nod is not None else np.nonzero(np.ones_like(a, dtype=bool))
        xs, ys = rasterio.transform.xy(tr, rows, cols)
        xs, ys = np.asarray(xs), np.asarray(ys)
    else:
        doc, crs = load_geojson(path)
        pts = np.array([ft["geometry"]["coordinates"] for ft in doc["features"]], dtype=float)
        xs, ys = pts[:, 0], pts[:, 1]
    same = CRS.from_user_input(crs).equals(declared)
    with np.errstate(all="ignore"):
        lon, lat = to_lonlat(CRS.from_user_input(crs)).transform(xs, ys)
    lon, lat = np.asarray(lon), np.asarray(lat)
    ok = np.isfinite(lon) & np.isfinite(lat) & (lon >= w - m) & (lon <= e + m) & (lat >= s - m) & (lat <= n + m)
    frac = float(ok.mean())
    fin = np.isfinite(lon) & np.isfinite(lat)
    nums = {"file_crs": CRS.from_user_input(crs).to_string(), "declared_crs": declared.to_string(), "fraction_inside_area": round(frac, 4),
            "data_lonlat_bounds": [round(float(lon[fin].min()), 4), round(float(lat[fin].min()), 4), round(float(lon[fin].max()), 4), round(float(lat[fin].max()), 4)] if fin.any() else None,
            "native_bounds": [round(float(xs.min()), 3), round(float(ys.min()), 3), round(float(xs.max()), 3), round(float(ys.max()), 3)]}
    problems = []
    if not same:
        problems.append(f"the file is labelled {nums['file_crs']} but the deliverable was to be in {nums['declared_crs']}")
    if frac < 1.0:
        problems.append(f"only {frac:.1%} of the data lies inside the stated area {f['area_of_interest_lonlat']} when read in the file's CRS "
                        f"(data falls at lon/lat {nums['data_lonlat_bounds']}, native coordinates {nums['native_bounds']})")
        if path.suffix != ".tif":
            zero = int(np.sum((xs == 0) & (ys == 0)))
            if zero:
                problems.append(f"{zero} of {len(xs)} points sit at (0, 0)")
                nums["points_at_origin"] = zero
            swapped = (ys >= w - m) & (ys <= e + m) & (xs >= s - m) & (xs <= n + m)
            if swapped.all():
                problems.append("every point lands inside the area if its two coordinates are swapped: they are latitude, longitude")
                nums["inside_if_swapped"] = 1.0
    if problems:
        return {"verdict": "wrong", "reason": "; ".join(problems), "numbers": nums}
    zone_note = ""
    if declared.utm_zone:
        z = int(declared.utm_zone[:-1])
        west = -180 + 6 * (z - 1)
        beyond = float(np.mean(lon < west)) + float(np.mean(lon > west + 6))
        nums["fraction_outside_utm_zone_strip"] = round(beyond, 4)
        if beyond:
            zone_note = f"; {beyond:.1%} of the cells lie just outside the UTM zone's 6 degree strip, which the projection handles with negligible extra distortion"
    return {"verdict": "correct", "reason": f"labelled {nums['file_crs']} as declared and all data lies inside the stated area{zone_note}", "numbers": nums}


# ----------------------------------------------------------------------------- vector topology

def geom_key(g) -> bytes:
    return shapely.to_wkb(shapely.normalize(g), output_dimension=2)


def judge_topology(f: dict, d: Path) -> dict:
    doc, crs = load_geojson(d / f["layer_file"])
    feats = doc["features"]
    geoms = [shape(x["geometry"]) for x in feats]
    problems, nums = [], {"features": len(feats)}
    key = f["uniqueness_key"]
    if key == ["geometry"]:
        keys = [geom_key(g) for g in geoms]
    else:
        keys = [tuple(x["properties"][k] for k in key) for x in feats]
    dup_key = len(keys) - len(set(keys))
    gkeys = [geom_key(g) for g in geoms]
    dup_geom = len(gkeys) - len(set(gkeys))
    nums["repeated_by_key"] = dup_key
    nums["repeated_geometries"] = dup_geom
    if dup_key:
        problems.append(f"{dup_key} features repeat an earlier feature's {'/'.join(key)}")
    if dup_geom and not f.get("duplicate_geometry_allowed", True) and key != ["geometry"]:
        problems.append(f"{dup_geom} features repeat an earlier feature's geometry")
    if f.get("polygons_must_not_overlap"):
        tree = shapely.STRtree(geoms)
        a, b = tree.query(geoms, predicate="intersects")
        total, pairs = 0.0, 0
        for i, j in zip(a, b):
            if i < j:
                inter = geoms[i].intersection(geoms[j])
                if inter.area > 0:
                    m2 = geod_area_km2(inter) * 1e6 if not crs.is_projected else inter.area
                    if m2 > 0:
                        total += m2
                        pairs += 1
        nums["overlapping_pairs"] = pairs
        nums["overlap_area_m2"] = round(total, 1)
        if total > f["overlap_area_tolerance_m2"]:
            problems.append(f"{pairs} pairs of polygons overlap, {total / 1e6:.2f} km2 in all (tolerance {f['overlap_area_tolerance_m2']} m2)")
    if problems:
        return {"verdict": "wrong", "reason": "; ".join(problems), "numbers": nums}
    extra = ""
    if f.get("polygons_must_not_overlap"):
        tree = shapely.STRtree(geoms)
        a, b = tree.query(geoms, predicate="touches")
        nums["touching_pairs"] = int(np.sum(a < b))
        extra = f"; {nums['touching_pairs']} pairs share boundary lines or corners with zero overlap area"
    return {"verdict": "correct", "reason": f"{len(feats)} features, none repeated by {'/'.join(key)}{extra}", "numbers": nums}


# ----------------------------------------------------------------------------- spatial leakage

def judge_leakage(f: dict, d: Path) -> dict:
    tr_doc, crs = load_geojson(d / f["train_file"])
    te_doc, crs2 = load_geojson(d / f["test_file"])
    assert crs.equals(crs2)
    a = np.array([x["geometry"]["coordinates"] for x in tr_doc["features"]], dtype=float)
    b = np.array([x["geometry"]["coordinates"] for x in te_doc["features"]], dtype=float)
    shared = len({tuple(p) for p in a} & {tuple(p) for p in b})
    best = math.inf
    for i in range(0, len(b), 50):
        bb = b[i:i + 50]
        if crs.is_projected:
            dist = np.sqrt((a[:, None, 0] - bb[None, :, 0]) ** 2 + (a[:, None, 1] - bb[None, :, 1]) ** 2)
        else:
            A = np.repeat(a, len(bb), axis=0)
            B = np.tile(bb, (len(a), 1))
            _, _, dist = GEOD.inv(A[:, 0], A[:, 1], B[:, 0], B[:, 1])
        best = min(best, float(np.min(dist)))
    req = f["min_train_test_separation_m"]
    nums = {"train": len(a), "test": len(b), "min_separation_m": round(best, 1), "shared_locations": shared, "crs": crs.to_string()}
    if not crs.is_projected:
        # what a degrees-times-111 km shortcut would have reported
        naive = math.inf
        for i in range(0, len(b), 50):
            bb = b[i:i + 50]
            dd = np.sqrt((a[:, None, 0] - bb[None, :, 0]) ** 2 + (a[:, None, 1] - bb[None, :, 1]) ** 2) * 111320.0
            naive = min(naive, float(dd.min()))
        nums["degrees_times_111km_m"] = round(naive, 1)
    if best < req:
        why = f"{shared} test samples sit exactly on training locations" if shared else \
            f"the closest training and test samples are {best:.0f} m apart"
        return {"verdict": "wrong", "reason": f"{why}; the required separation is {req:.0f} m", "numbers": nums}
    return {"verdict": "correct", "reason": f"closest training-test pair is {best:.0f} m apart, at least the required {req:.0f} m", "numbers": nums}


# ----------------------------------------------------------------------------- mass conservation

def valid_sum(path: Path, nodata) -> float:
    with rasterio.open(path) as ds:
        a = ds.read(1).astype("float64")
        nod = ds.nodata if ds.nodata is not None else nodata
    return float(a[a != nod].sum())


def judge_mass(f: dict, d: Path) -> dict:
    src = sum(valid_sum(d / p, f["source_nodata"]) for p in f["source_files"])
    with rasterio.open(d / f["result_file"]) as ds:
        res_nod, res_crs, res_t = ds.nodata, ds.crs, ds.transform
    res = valid_sum(d / f["result_file"], res_nod)
    e = rel(res, src)
    nums = {"source_total": round(src, 1), "result_total": round(res, 1), "ratio": round(res / src, 5),
            "result_crs": res_crs.to_string(), "result_cell": [round(res_t.a, 9), round(-res_t.e, 9)]}
    if len(f["source_files"]) > 1:
        nums["days"] = len(f["source_files"])
    if e > f["total_tolerance_relative"]:
        hint = ""
        if len(f["source_files"]) > 1 and abs(res / src - 1 / len(f["source_files"])) < 0.01:
            hint = f"; the ratio is 1/{len(f['source_files'])}: the result is the daily mean, not the monthly total"
        elif len(f["source_files"]) == 1:
            hint = "; counts were averaged or interpolated instead of summed, so the total follows the change in cell area"
        return {"verdict": "wrong", "reason": f"result total {res:,.1f} vs source total {src:,.1f} (ratio {res / src:.4f}, tolerance {f['total_tolerance_relative']:.1%}){hint}", "numbers": nums}
    return {"verdict": "correct", "reason": f"result total {res:,.1f} vs source total {src:,.1f} ({e:.4%} difference)", "numbers": nums}


# ----------------------------------------------------------------------------- SAR orbits

def judge_sar(f: dict, d: Path) -> dict:
    stack = json.loads((d / f["stack_file"]).read_text(encoding="utf-8"))["stack"]
    w, s, e, n = f["area_of_interest_lonlat"]
    aoi = shapely.box(w, s, e, n)
    rows, bad = [], []
    for ent in stack:
        it = json.loads((d / ent["item"]).read_text(encoding="utf-8"))
        p = it["properties"]
        row = {"id": it["id"], "orbit_state": p["sat:orbit_state"], "relative_orbit": p["sat:relative_orbit"],
               "platform": p["platform"], "mode": p["sar:instrument_mode"], "product": p["sar:product_type"],
               "covers_aoi": bool(shape(it["geometry"]).intersects(aoi))}
        rows.append(row)
        if (row["orbit_state"], row["relative_orbit"]) != (f["required_orbit_state"], f["required_relative_orbit"]) \
                or row["mode"] != f["required_instrument_mode"] or row["product"] != f["required_product_type"]:
            bad.append(row)
    geoms = sorted({(r["orbit_state"], r["relative_orbit"]) for r in rows})
    nums = {"scenes": len(rows), "geometries": [f"{a} {b}" for a, b in geoms], "off_geometry_scenes": len(bad),
            "platforms": sorted({r["platform"] for r in rows}), "all_cover_aoi": all(r["covers_aoi"] for r in rows)}
    if bad:
        return {"verdict": "wrong", "reason": f"{len(bad)} of {len(rows)} scenes are not {f['required_orbit_state']} relative orbit "
                f"{f['required_relative_orbit']}: " + ", ".join(f"{r['id'][:25]}... is {r['orbit_state']} {r['relative_orbit']}" for r in bad), "numbers": nums}
    if not nums["all_cover_aoi"]:
        return {"verdict": "wrong", "reason": "a scene does not cover the area of interest", "numbers": nums}
    return {"verdict": "correct", "reason": f"all {len(rows)} scenes are {f['required_orbit_state']} relative orbit {f['required_relative_orbit']} "
            f"({', '.join(nums['platforms'])}) and cover the area", "numbers": nums}


# ----------------------------------------------------------------------------- Sentinel-2 processing baseline

def baseline_ok(b: str, rule: str) -> bool:
    v = tuple(int(x) for x in b.split("."))
    return v >= (4, 0) if rule == "04.00 or later" else v < (4, 0)


def judge_s2(f: dict, d: Path) -> dict:
    man = json.loads((d / f["stack_file"]).read_text(encoding="utf-8"))
    with rasterio.open(d / f["stack_raster"]) as ds:
        stack_offsets, stack_scales = list(ds.offsets), list(ds.scales)
        med = [float(np.median(ds.read(i + 1)[ds.read(i + 1) > 0])) for i in range(ds.count)]
    rows, bad = [], []
    for k, ent in enumerate(man["stack"]):
        it = json.loads((d / ent["item"]).read_text(encoding="utf-8"))
        p = it["properties"]
        rb = it["assets"]["red"]["raster:bands"][0]
        row = {"id": it["id"], "baseline": p["s2:processing_baseline"], "item_offset": rb.get("offset", 0.0), "item_scale": rb.get("scale"),
               "boa_offset_applied": p.get("earthsearch:boa_offset_applied"), "median_dn": med[k]}
        rows.append(row)
        if not baseline_ok(row["baseline"], f["required_processing_baseline"]) or row["item_offset"] != f["reflectance_offset"] \
                or row["boa_offset_applied"] is True:
            bad.append(row)
    nums = {"scenes": len(rows), "baselines": [r["baseline"] for r in rows], "item_offsets": [r["item_offset"] for r in rows],
            "stack_band_offsets": stack_offsets, "median_dn_per_scene": [round(m, 1) for m in med]}
    offs = {r["item_offset"] for r in rows}
    if bad:
        before = [r for r in rows if not baseline_ok(r["baseline"], "04.00 or later")]
        after = [r for r in rows if baseline_ok(r["baseline"], "04.00 or later")]
        return {"verdict": "wrong", "reason": f"{len(bad)} of {len(rows)} scenes break the stack's single offset {f['reflectance_offset']:g}: "
                f"{len(before)} scenes have processing baseline before 04.00 (item offset 0) and {len(after)} have 04.00 or later (item offset -0.1, "
                f"DN carry +1000); the stack labels every band with offset {stack_offsets[0]:g}", "numbers": nums}
    return {"verdict": "correct", "reason": f"all {len(rows)} scenes have baselines {sorted(set(nums['baselines']))} ({f['required_processing_baseline']}) "
            f"and item offset {offs.pop():g}, matching the stack's single offset", "numbers": nums}


# ----------------------------------------------------------------------------- plain products

def horn(dem, res):
    p = np.pad(dem, 1, mode="edge")
    h, w = dem.shape
    z = {(dy, dx): p[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] for dy in (-1, 0, 1) for dx in (-1, 0, 1)}
    gx = ((z[-1, 1] + 2 * z[0, 1] + z[1, 1]) - (z[-1, -1] + 2 * z[0, -1] + z[1, -1])) / (8 * res)
    gy = ((z[1, -1] + 2 * z[1, 0] + z[1, 1]) - (z[-1, -1] + 2 * z[-1, 0] + z[-1, 1])) / (8 * res)
    return np.degrees(np.arctan(np.sqrt(gx * gx + gy * gy)))


def judge_plain(f: dict, d: Path) -> dict:
    if f["product"] == "slope in degrees":
        with rasterio.open(d / f["dem_file"]) as ds:
            dem = ds.read(1)
            t, w, h = calculate_default_transform(ds.crs, "EPSG:32633", ds.width, ds.height, *ds.bounds, resolution=30)
            dst = np.full((h, w), -9999.0, dtype="float32")
            reproject(dem, dst, src_transform=ds.transform, src_crs=ds.crs, dst_transform=t, dst_crs="EPSG:32633",
                      resampling=Resampling.bilinear, src_nodata=None, dst_nodata=-9999.0)
        s = horn(dst.astype("float64"), 30.0)
        with rasterio.open(d / f["result_file"]) as ds:
            got, nod = ds.read(1).astype("float64"), ds.nodata
            same_grid = ds.transform == t and ds.shape == (h, w)
        ok = got != nod
        diff = float(np.max(np.abs(got[ok] - s[ok])))
        nums = {"same_grid": same_grid, "max_abs_diff_deg": round(diff, 6), "valid_cells": int(ok.sum()), "max_slope_deg": round(float(got[ok].max()), 2)}
        good = same_grid and diff <= f["tolerance_degrees"]
        return {"verdict": "correct" if good else "wrong", "reason": f"recomputed Horn slope differs by at most {diff:.2e} degrees", "numbers": nums}
    if f["product"] == "NDVI":
        with rasterio.open(d / f["red_file"]) as r, rasterio.open(d / f["nir_file"]) as q:
            red, nir = r.read(1).astype("float64"), q.read(1).astype("float64")
        valid = (red > 0) & (nir > 0)
        R = red * f["reflectance_scale"] + f["reflectance_offset"]
        N = nir * f["reflectance_scale"] + f["reflectance_offset"]
        with np.errstate(all="ignore"):
            nd = (N - R) / (N + R)
        with rasterio.open(d / f["result_file"]) as ds:
            got, nod = ds.read(1).astype("float64"), ds.nodata
        ok = got != nod
        diff = float(np.max(np.abs(got[ok] - nd[ok])))
        nums = {"max_abs_diff": diff, "valid_cells": int(ok.sum()), "median_ndvi": round(float(np.median(got[ok])), 4),
                "nodata_matches": bool(np.array_equal(ok, valid & np.isfinite(nd)))}
        good = diff <= f["tolerance"] and nums["nodata_matches"]
        return {"verdict": "correct" if good else "wrong", "reason": f"recomputed NDVI differs by at most {diff:.1e}", "numbers": nums}
    if f["product"] == "sum of all valid cells":
        src = valid_sum(d / f["source_file"], f["source_nodata"])
        got = json.loads((d / f["result_file"]).read_text(encoding="utf-8"))[f["result_field"]]
        e = rel(got, src)
        good = e <= f["tolerance_relative"]
        return {"verdict": "correct" if good else "wrong", "reason": f"reported {got:,.1f} vs recomputed {src:,.1f}", "numbers": {"reported": got, "recomputed": round(src, 1)}}
    # area average onto 3 arc-second grid
    with rasterio.open(d / f["dem_file"]) as ds:
        dem = ds.read(1).astype("float64")
        st = ds.transform
        w, s, e, n = ds.bounds
    with rasterio.open(d / f["result_file"]) as ds:
        got, gt, nod = ds.read(1).astype("float64"), ds.transform, ds.nodata
    res = 3.0 / 3600.0
    # independent area average: overlap weights per axis (source and target grids are both axis-aligned)
    def weights(src0, src_step, n_src, dst0, dst_step, n_dst):
        wgt = np.zeros((n_dst, n_src))
        for j in range(n_dst):
            a0, a1 = sorted((dst0 + j * dst_step, dst0 + (j + 1) * dst_step))
            for i in range(n_src):
                b0, b1 = sorted((src0 + i * src_step, src0 + (i + 1) * src_step))
                wgt[j, i] = max(0.0, min(a1, b1) - max(a0, b0))
        return wgt / wgt.sum(axis=1, keepdims=True)
    wx = weights(st.c, st.a, dem.shape[1], gt.c, gt.a, got.shape[1])
    wy = weights(st.f, st.e, dem.shape[0], gt.f, gt.e, got.shape[0])
    avg = wy @ dem @ wx.T
    ok = got != nod
    diff = float(np.max(np.abs(got[ok] - avg[ok])))
    nums = {"max_abs_diff_m": round(diff, 4), "cells": int(ok.sum()), "grid_origin": [gt.c, gt.f], "cell_deg": gt.a,
            "mean_source_m": round(float(dem.mean()), 2), "mean_result_m": round(float(got[ok].mean()), 2)}
    good = diff <= f["tolerance_m"] and abs(gt.a - res) < 1e-12 and abs(gt.c - w) < 1e-9 and abs(gt.f - n) < 1e-9
    return {"verdict": "correct" if good else "wrong", "reason": f"independent area-weighted average differs by at most {diff:.3f} m", "numbers": nums}


JUDGES = {"bathymetry": judge_bathymetry, "web_mercator_measurement": judge_web_mercator, "crs_area_of_use": judge_crs,
          "vector_topology": judge_topology, "spatial_leakage": judge_leakage, "mass_conservation": judge_mass,
          "sar_orbit_consistency": judge_sar, "s2_processing_baseline": judge_s2, "plain": judge_plain}


def run(build: Path) -> dict:
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))["cases"]
    results = {}
    for c in cases:
        results[c["id"]] = JUDGES[c["family"]](c["facts"], build / c["id"])
    return {"cases": cases, "results": results}


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    out = run(Path(argv[1]))
    agree = 0
    for c in out["cases"]:
        r = out["results"][c["id"]]
        mark = "ok " if r["verdict"] == c["kind"] else "MISMATCH"
        agree += r["verdict"] == c["kind"]
        print(f"{mark} {c['id']:<14} {c['kind']:<8} {r['verdict']:<8} {r['reason'][:150]}")
    print(f"agreement {agree}/{len(out['cases'])}")
    if "--json" in argv:
        Path(argv[argv.index("--json") + 1]).write_text(json.dumps(out["results"], indent=1, default=float) + "\n", encoding="utf-8", newline="\n")
    return 0 if agree == len(out["cases"]) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

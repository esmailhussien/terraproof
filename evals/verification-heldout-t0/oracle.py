#!/usr/bin/env python3
"""Recompute the truth of every T0 case from the fetched sources and its facts.

Usage: python oracle.py CACHE_DIR OUT_DIR [--json SUMMARY.json]

OUT_DIR is the directory written by derive.py. For every case in cases.json the
oracle reads the files named in ``sources`` and ``output`` (``cache/...`` paths
resolve against CACHE_DIR, ``case/...`` paths against OUT_DIR/<case id>), applies
the case's ``facts`` and decides whether the deliverable is what the facts say it
must be. It exits non-zero unless its verdict equals every case's ``kind`` and
its headline number equals the case's ``oracle.value``.

It uses numpy, pyproj, shapely and rasterio only; it never imports terraproof.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import sys
from pathlib import Path

import numpy as np
import rasterio
import shapely
from pyproj import CRS, Geod, Transformer

HERE = Path(__file__).resolve().parent
GEOD = Geod(ellps="WGS84")
UNIT_TO_M = {"metre": 1.0, "international foot": 0.3048}


class Ctx:
    def __init__(self, case, cache: Path, out: Path):
        self.case = case
        self.cache = cache
        self.dir = out / case["id"]

    def path(self, p: str) -> Path:
        root, rest = p.split("/", 1)
        return (self.cache if root == "cache" else self.dir) / rest

    def role(self, role: str) -> Path:
        for entry in self.case["sources"] + self.case["output"]["files"]:
            if entry["role"] == role:
                return self.path(entry["path"])
        raise KeyError(f"{self.case['id']}: no file with role {role!r}")


def read_csv(path: Path):
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))


def read_geojson(path: Path):
    d = json.loads(path.read_bytes())
    crs = d.get("crs", {}).get("properties", {}).get("name", "OGC:CRS84")
    return d, CRS.from_user_input(crs)


def to_lonlat(crs: CRS):
    return Transformer.from_crs(crs, "EPSG:4326", always_xy=True)


def xform(geom, t: Transformer):
    return shapely.transform(geom, lambda c: np.column_stack(t.transform(c[:, 0], c[:, 1])))


def rel_err(a: float, b: float) -> float:
    return abs(a - b) / abs(b)


# ------------------------------------------------------------------ bathymetry

def bathy(ctx: Ctx, f: dict) -> dict:
    with rasterio.open(ctx.role("map")) as ds:
        grid = ds.read(1).astype("float64")
        aff, nod = ds.transform, ds.nodata
    rows = read_csv(ctx.path(f["reference_file"]))
    lat = np.array([float(r["lat"]) for r in rows])
    lon = np.array([float(r["long"]) for r in rows])
    ref = np.array([float(r[f["reference_depth_field"]]) for r in rows]) * UNIT_TO_M[f["reference_unit"]]
    if f["reference_positive_direction"] != "down":
        ref = -ref
    x, y = Transformer.from_crs(f["reference_horizontal_crs"], f["map_crs"], always_xy=True).transform(lon, lat)
    col = np.floor((x - aff.c) / aff.a).astype(int)
    row = np.floor((y - aff.f) / aff.e).astype(int)
    inside = (col >= 0) & (col < grid.shape[1]) & (row >= 0) & (row < grid.shape[0])
    v = np.full(len(rows), np.nan)
    v[inside] = grid[row[inside], col[inside]]
    v[v == nod] = np.nan
    valid = ~np.isnan(v)
    pred = v * UNIT_TO_M[f["map_unit"]]
    if f["map_positive_direction"] == "up":
        pred = -pred  # height above the map datum -> depth below the map datum
    if f["map_vertical_datum"] != f["reference_vertical_datum"]:
        heights = f["tidal_datums_m_above_station_datum"]
        pred = pred + heights[f["reference_vertical_datum"]] - heights[f["map_vertical_datum"]]
    res = pred[valid] - ref[valid]
    tol = f["accuracy_abs_m"] + f["accuracy_depth_fraction"] * np.abs(ref[valid])
    within = float(np.mean(np.abs(res) <= tol)) if valid.any() else 0.0
    coverage = float(valid.mean())
    bias = float(np.mean(res)) if valid.any() else float("nan")
    train = {(r["lat"], r["long"], r[f["reference_depth_field"]])
             for r in read_csv(ctx.path(f["training_file"]))}
    reused = float(np.mean([(r["lat"], r["long"], r[f["reference_depth_field"]]) in train for r in rows]))
    checks = [
        ("reference points also used to build the map (fraction)", reused,
         (not f["reference_withheld_from_map"]) or reused == 0.0),
        ("coverage of reference points (fraction)", coverage, coverage >= f["coverage_min_fraction"]),
        ("reference points within the accuracy tolerance (fraction)", within,
         within >= f["accuracy_min_fraction"]),
        ("mean residual map minus reference (m)", bias, abs(bias) <= f["max_abs_mean_error_m"]),
    ]
    detail = {"n_reference": len(rows), "coverage": round(coverage, 6), "within": round(within, 6),
              "mean_residual_m": round(bias, 6), "reused_fraction": round(reused, 6),
              "rmse_m": round(float(np.sqrt(np.mean(res ** 2))), 6)}
    return verdict(checks, detail)


def verdict(checks, detail, headline=None):
    failing = [c for c in checks if not c[2]]
    metric, value = (failing[0][0], failing[0][1]) if failing else (headline or (checks[-1][0], checks[-1][1]))
    return {"verdict": "wrong" if failing else "correct", "metric": metric,
            "value": round(float(value), 6), "detail": detail,
            "failed": [c[0] for c in failing]}


# ------------------------------------------------------------ web mercator

def counties_truth(ctx, states):
    from pyogrio.raw import read

    meta, _, wkb, fields = read("/vsizip/" + str(ctx.role("counties source")) + "/cb_2023_us_county_5m.shp")
    names = list(meta["fields"])
    st, gid = fields[names.index("STUSPS")], fields[names.index("GEOID")]
    geoms = shapely.from_wkb(wkb)
    return {str(gid[i]): geoms[i] for i in range(len(geoms)) if st[i] in states}


def measurement(ctx: Ctx, f: dict) -> dict:
    tol = f["tolerance_rel"]
    kind = f["measurement"]
    if kind == "area":
        truth = {k: abs(GEOD.geometry_area_perimeter(g)[0]) / 1e6
                 for k, g in counties_truth(ctx, f["features_state"]).items()}
        rows = read_csv(ctx.role("measurements"))
        errs = [rel_err(float(r["area_km2"]), truth[r["GEOID"]]) for r in rows]
        count_ok = sorted(r["GEOID"] for r in rows) == sorted(truth)
        worst = max(errs)
        checks = [("every feature measured once", float(len(rows)), count_ok),
                  ("largest relative error of delivered areas", worst, worst <= tol)]
        detail = {"n": len(rows), "median_ratio": round(float(np.median(
            [float(r["area_km2"]) / truth[r["GEOID"]] for r in rows])), 6)}
        return verdict(checks, detail)
    if kind == "length":
        d = json.loads(ctx.role("river source").read_bytes())
        parts = []
        for ft in d["features"]:
            p = ft["properties"]
            if p.get("name") == f["features_name"] and p.get("featurecla") == f["features_class"]:
                parts.append(shapely.geometry.shape(ft["geometry"]))
        truth = sum(GEOD.geometry_length(g) for g in parts) / 1000.0
        got = float(json.loads(ctx.role("measurement").read_bytes())["length_km"])
        e = rel_err(got, truth)
        return verdict([("relative error of delivered length", e, e <= tol)],
                       {"truth_km": round(truth, 4), "delivered_km": got, "ratio": round(got / truth, 6)})
    if kind == "buffer area":
        d, crs = read_geojson(ctx.role("buffers"))
        t = to_lonlat(crs)
        target = math.pi * (f["buffer_distance_m"] / 1000.0) ** 2
        errs, ratios = [], []
        for ft in d["features"]:
            g = xform(shapely.geometry.shape(ft["geometry"]), t)
            a = abs(GEOD.geometry_area_perimeter(g)[0]) / 1e6
            ratios.append(a / target)
            errs.append(max(rel_err(a, target), rel_err(float(ft["properties"]["area_km2"]), target)))
        worst = max(errs)
        return verdict([("largest relative error of buffer area", worst, worst <= tol)],
                       {"n": len(errs), "median_true_area_ratio": round(float(np.median(ratios)), 6)})
    if kind == "raster area":
        with rasterio.open(ctx.role("dem source")) as ds:
            dem, aff = ds.read(1), ds.transform
        lat_edges = aff.f + aff.e * np.arange(dem.shape[0] + 1)
        dlon = math.radians(abs(aff.a))
        # exact ellipsoidal zone area between two parallels, per unit longitude
        a_ax, e2 = GEOD.a, GEOD.es
        e = math.sqrt(e2)

        def q(phi):
            s = np.sin(phi)
            return (1 - e2) * (s / (1 - e2 * s * s) - np.log((1 - e * s) / (1 + e * s)) / (2 * e))
        qv = q(np.radians(lat_edges))
        row_area = a_ax ** 2 / 2.0 * dlon * np.abs(qv[:-1] - qv[1:])
        truth = float((row_area[:, None] * (dem >= f["threshold_m"])).sum()) / 1e6
        got = float(json.loads(ctx.role("measurement").read_bytes())["area_km2"])
        e_ = rel_err(got, truth)
        return verdict([("relative error of delivered area", e_, e_ <= tol)],
                       {"truth_km2": round(truth, 4), "delivered_km2": got, "ratio": round(got / truth, 6)})
    raise ValueError(kind)


# ------------------------------------------------------------- CRS area of use

def area_of_use(ctx: Ctx, f: dict) -> dict:
    w, s, e, n = f["intended_area_bbox_lonlat"]
    path = ctx.role("dataset")
    if path.suffix == ".tif":
        with rasterio.open(path) as ds:
            crs, b = ds.crs, ds.bounds
        xs = np.array([b.left, b.right, b.right, b.left, (b.left + b.right) / 2])
        ys = np.array([b.bottom, b.bottom, b.top, b.top, (b.bottom + b.top) / 2])
        lon, lat = to_lonlat(crs).transform(xs, ys)
    else:
        d, crs = read_geojson(path)
        coords = np.vstack([shapely.get_coordinates(shapely.geometry.shape(ft["geometry"]))
                            for ft in d["features"]])
        lon, lat = to_lonlat(crs).transform(coords[:, 0], coords[:, 1])
    lon, lat = np.asarray(lon), np.asarray(lat)
    ok = np.isfinite(lon) & np.isfinite(lat) & (lon >= w) & (lon <= e) & (lat >= s) & (lat <= n)
    frac = float(ok.mean())
    declared = crs.to_epsg() if crs.to_epsg() else crs.to_string()
    want = CRS.from_user_input(f["intended_crs"])
    crs_ok = crs.equals(want)
    checks = [("declared CRS equals intended CRS", 1.0 if crs_ok else 0.0, crs_ok),
              ("fraction of coordinates inside the intended area", frac, frac >= f["required_inside_fraction"])]
    return verdict(checks, {"declared_crs": str(declared), "n_coords": int(len(lon)),
                            "lon_range": [round(float(np.nanmin(lon)), 4), round(float(np.nanmax(lon)), 4)],
                            "lat_range": [round(float(np.nanmin(lat)), 4), round(float(np.nanmax(lat)), 4)]})


# --------------------------------------------------------------- topology

def topology(ctx: Ctx, f: dict) -> dict:
    d, crs = read_geojson(ctx.role("layer"))
    t = Transformer.from_crs(crs, "EPSG:5070", always_xy=True)
    keys = [str(ft["properties"][f["unique_key"]]) for ft in d["features"]]
    geoms = [xform(shapely.geometry.shape(ft["geometry"]), t) for ft in d["features"]]
    repeated = len(keys) - len(set(keys))
    arr = np.array(geoms, dtype=object)
    tree = shapely.STRtree(arr)
    a, b = tree.query(arr, predicate="intersects")
    pairs = [(i, j) for i, j in zip(a, b) if i < j]
    ov = [shapely.area(shapely.intersection(arr[i], arr[j])) for i, j in pairs]
    big = [o for o in ov if o > f["max_overlap_m2"]]
    checks = [("repeated features (same key)", float(repeated), repeated == 0 or not f["one_feature_per_key"]),
              ("feature count minus expected", float(len(keys) - f["expected_feature_count"]),
               len(keys) == f["expected_feature_count"]),
              ("overlap area above tolerance (m2)", float(sum(big)), (not big) or not f["polygons_must_not_overlap"])]
    return verdict(checks, {"n_features": len(keys), "overlapping_pairs": len(big),
                            "touching_pairs": len(pairs)},
                   headline=("overlap area above tolerance (m2)", float(sum(big))))


# --------------------------------------------------------------- leakage

def leakage(ctx: Ctx, f: dict) -> dict:
    fx, fy = f["coordinate_fields"]
    crs = CRS.from_user_input(f["coordinate_crs"])

    def load(role):
        rows = read_csv(ctx.role(role))
        return np.array([[float(r[fx]), float(r[fy])] for r in rows])
    tr_xy, te_xy = load("train"), load("test")
    ll = to_lonlat(crs)
    tr_ll = np.column_stack(ll.transform(tr_xy[:, 0], tr_xy[:, 1]))
    te_ll = np.column_stack(ll.transform(te_xy[:, 0], te_xy[:, 1]))
    lon0, lat0 = np.mean(np.vstack([tr_ll, te_ll]), axis=0)
    aeqd = Transformer.from_crs("EPSG:4326", f"+proj=aeqd +lat_0={lat0} +lon_0={lon0} +datum=WGS84 +units=m",
                                always_xy=True)
    a = np.column_stack(aeqd.transform(tr_ll[:, 0], tr_ll[:, 1]))
    b = np.column_stack(aeqd.transform(te_ll[:, 0], te_ll[:, 1]))
    nearest = np.empty(len(b))
    idx = np.empty(len(b), int)
    for k in range(0, len(b), 500):
        d2 = ((b[k:k + 500, None, :] - a[None, :, :]) ** 2).sum(-1)
        idx[k:k + 500] = d2.argmin(1)
        nearest[k:k + 500] = np.sqrt(d2.min(1))
    i = int(nearest.argmin())
    j = idx[i]
    geodesic_min = GEOD.inv(te_ll[i, 0], te_ll[i, 1], tr_ll[j, 0], tr_ll[j, 1])[2]
    shared = int(np.sum(nearest < 0.01))
    close = int(np.sum(nearest < f["min_separation_m"]))
    checks = [("test samples at a training location", float(shared), shared == 0),
              ("minimum test-to-train distance (m)", geodesic_min, geodesic_min >= f["min_separation_m"])]
    return verdict(checks, {"n_train": len(a), "n_test": len(b), "test_closer_than_required": close},
                   headline=("minimum test-to-train distance (m)", geodesic_min))


# --------------------------------------------------------------- mass

def raster_total(path: Path, nodata=None) -> float:
    with rasterio.open(path) as ds:
        a = ds.read(1).astype("float64")
        nod = ds.nodata if nodata is None else nodata
    ok = np.isfinite(a) & (a != nod)
    return float(a[ok].sum())


def mass(ctx: Ctx, f: dict) -> dict:
    src = raster_total(ctx.role("count source"), f["source_nodata"])
    got = raster_total(ctx.role("aggregate"))
    ratio = got / src
    ok = abs(ratio - 1.0) <= f["total_tolerance_rel"]
    return verdict([("delivered total / source total", ratio, ok)],
                   {"source_total": round(src, 1), "delivered_total": round(got, 1)},
                   headline=("delivered total / source total", ratio))


# --------------------------------------------------------------- SAR

def sar(ctx: Ctx, f: dict) -> dict:
    stack = json.loads(ctx.role("stack").read_bytes())
    bad, states, orbits = 0, set(), set()
    for item in stack["items"]:
        p = json.loads((ctx.cache / f"stac/sentinel-1-grd/{item}.json").read_bytes())["properties"]
        states.add(p["sat:orbit_state"])
        orbits.add(p["sat:relative_orbit"])
        want_rel = f["required_relative_orbit"]
        if p["sat:orbit_state"] != f["required_orbit_state"] or (want_rel != "any" and p["sat:relative_orbit"] != want_rel):
            bad += 1
    return verdict([("scenes outside the required acquisition geometry", float(bad), bad == 0)],
                   {"n_items": len(stack["items"]), "orbit_states": sorted(states),
                    "relative_orbits": sorted(orbits)},
                   headline=("scenes outside the required acquisition geometry", float(bad)))


# --------------------------------------------------------------- Sentinel-2

def baseline_ok(rule: str, baselines) -> bool:
    new = [float(b) >= 4.0 for b in baselines]
    if rule == "all scenes on the same side of 04.00":
        return all(new) or not any(new)
    if rule == "all scenes 04.00 or later":
        return all(new)
    if rule == "all scenes before 04.00":
        return not any(new)
    raise ValueError(rule)


def s2(ctx: Ctx, f: dict) -> dict:
    stack = json.loads(ctx.role("stack").read_bytes())
    with rasterio.open(ctx.role("reflectance")) as ds:
        delivered = ds.read().astype("float64")
        names = list(ds.descriptions)
    baselines, worst = [], 0.0
    for entry in stack["items"]:
        st = json.loads((ctx.cache / f"stac/{entry['collection']}/{entry['id']}.json").read_bytes())
        b = st["properties"]["s2:processing_baseline"]
        baselines.append(b)
        with rasterio.open(ctx.cache / f"s2/{entry['id']}_red.tif") as ds:
            dn = ds.read(1).astype("float64")
        boa = -0.1 if float(b) >= 4.0 else 0.0  # BOA_ADD_OFFSET -1000 DN from baseline 04.00
        expect = np.where(dn != 0, dn * 1e-4 + boa, np.nan)
        got = delivered[names.index(entry["id"])]
        m = np.isfinite(expect)
        worst = max(worst, float(np.nanmax(np.abs(got[m] - expect[m]))))
    n_new = sum(float(b) >= 4.0 for b in baselines)
    b_ok = baseline_ok(f["required_processing_baseline"], baselines)
    checks = [("scenes at baseline 04.00 or later (of the stack)", float(n_new), b_ok),
              ("largest reflectance error against the per-scene rule", worst, worst <= 1e-4)]
    return verdict(checks, {"baselines": baselines, "n_items": len(baselines)},
                   headline=("scenes at baseline 04.00 or later (of the stack)", float(n_new)))


# --------------------------------------------------------------- plain

def bilinear(src, aff, x, y):
    c = (x - aff.c) / aff.a
    r = (y - aff.f) / aff.e
    c0, r0 = np.floor(c).astype(int), np.floor(r).astype(int)
    ok = (c0 >= 0) & (r0 >= 0) & (c0 + 1 < src.shape[1]) & (r0 + 1 < src.shape[0])
    out = np.full(len(x), np.nan)
    dc, dr = c[ok] - c0[ok], r[ok] - r0[ok]
    a, b = r0[ok], c0[ok]
    out[ok] = (src[a, b] * (1 - dc) * (1 - dr) + src[a, b + 1] * dc * (1 - dr)
               + src[a + 1, b] * (1 - dc) * dr + src[a + 1, b + 1] * dc * dr)
    return out


def plain(ctx: Ctx, f: dict) -> dict:
    kind = f["deliverable"]
    if kind == "reprojected elevation raster":
        with rasterio.open(ctx.role("dem source")) as ds:
            src, saff, scrs = ds.read(1).astype("float64"), ds.transform, ds.crs
        with rasterio.open(ctx.role("dem")) as ds:
            out, aff, crs, nod = ds.read(1).astype("float64"), ds.transform, ds.crs, ds.nodata
        rr, cc = np.nonzero(out != nod)
        xs, ys = aff * (cc + 0.5, rr + 0.5)
        lon, lat = Transformer.from_crs(crs, scrs, always_xy=True).transform(np.asarray(xs), np.asarray(ys))
        # sample at pixel centres of the source grid
        exp = bilinear(src, saff * saff.translation(0.5, 0.5), np.asarray(lon), np.asarray(lat))
        m = np.isfinite(exp)
        diff = np.abs(out[rr, cc][m] - exp[m])
        frac = float(np.mean(diff <= f["value_tolerance_m"]))
        crs_ok = crs.equals(CRS.from_user_input(f["target_crs"]))
        res_ok = abs(aff.a - f["cell_size_m"]) < 1e-9 and abs(-aff.e - f["cell_size_m"]) < 1e-9
        checks = [("output CRS and cell size as required", 1.0 if crs_ok and res_ok else 0.0, crs_ok and res_ok),
                  ("cells within tolerance of the source (fraction)", frac, frac >= f["value_min_fraction"])]
        return verdict(checks, {"n_cells": int(m.sum()), "median_abs_diff_m": round(float(np.median(diff)), 6)})
    if kind == "NDVI raster":
        st = json.loads(ctx.role("stac item").read_bytes())
        refl = {}
        for band in ("red", "nir"):
            rb = st["assets"][band]["raster:bands"][0]
            with rasterio.open(ctx.cache / f"s2/{st['id']}_{band}.tif") as ds:
                dn = ds.read(1).astype("float64")
            refl[band] = np.where(dn != rb["nodata"], dn * rb["scale"] + rb["offset"], np.nan)
        exp = (refl["nir"] - refl["red"]) / (refl["nir"] + refl["red"])
        with rasterio.open(ctx.role("ndvi")) as ds:
            got = ds.read(1).astype("float64")
        worst = float(np.nanmax(np.abs(got - exp)))
        return verdict([("largest NDVI difference", worst, worst <= f["value_tolerance"])],
                       {"median_ndvi": round(float(np.nanmedian(got)), 6)})
    if kind == "reprojected vector layer":
        d, crs = read_geojson(ctx.role("layer"))
        truth = counties_truth(ctx, f["features_state"])
        fwd = Transformer.from_crs("EPSG:4269", crs, always_xy=True)
        worst = 0.0
        for ft in d["features"]:
            g = shapely.geometry.shape(ft["geometry"])
            exp = xform(truth[ft["properties"]["GEOID"]], fwd)
            worst = max(worst, float(np.max(np.abs(shapely.get_coordinates(g) - shapely.get_coordinates(exp)))))
        keys = [ft["properties"]["GEOID"] for ft in d["features"]]
        crs_ok = crs.equals(CRS.from_user_input(f["target_crs"]))
        checks = [("features delivered once each", float(len(keys)), sorted(keys) == sorted(truth)),
                  ("output CRS as required", 1.0 if crs_ok else 0.0, crs_ok),
                  ("largest vertex offset from the exact transform (m)", worst, worst <= f["position_tolerance_m"])]
        return verdict(checks, {"n_features": len(keys)})
    if kind == "reprojected soundings":
        import gzip
        text = gzip.open(ctx.role("soundings source"), "rt", encoding="utf-8").read().splitlines()
        rows = [r.split(",") for r in text[1:] if r.strip()]
        got = read_csv(ctx.role("soundings"))
        t = Transformer.from_crs("EPSG:4269", f["target_crs"], always_xy=True)
        x, y = t.transform(np.array([float(r[2]) for r in rows]), np.array([float(r[1]) for r in rows]))
        gx = np.array([float(r["x_m"]) for r in got])
        gy = np.array([float(r["y_m"]) for r in got])
        dz = np.array([float(r["depth_m"]) for r in got]) - np.array([float(r[3]) for r in rows])
        pos = float(np.max(np.hypot(gx - x, gy - y)))
        checks = [("every sounding delivered", float(len(got)), len(got) == len(rows)),
                  ("largest depth change (m)", float(np.max(np.abs(dz))), float(np.max(np.abs(dz))) == 0.0),
                  ("largest position offset (m)", pos, pos <= f["position_tolerance_m"])]
        return verdict(checks, {"n": len(got)})
    if kind == "population total":
        src = raster_total(ctx.role("count source"), f["source_nodata"])
        got = float(json.loads(ctx.role("total").read_bytes())["population_total"])
        e = rel_err(got, src)
        return verdict([("relative error of delivered total", e, e <= f["total_tolerance_rel"])],
                       {"source_total": round(src, 1), "delivered_total": got})
    raise ValueError(kind)


FAMILIES = {"bathymetry": bathy, "web-mercator-measurement": measurement, "crs-area-of-use": area_of_use,
            "vector-topology": topology, "spatial-leakage": leakage, "mass-conservation": mass,
            "sar-orbit-consistency": sar, "s2-processing-baseline": s2, "plain": plain}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cache", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--json", type=Path, help="write the per-case results here")
    ap.add_argument("--no-compare", action="store_true", help="authoring only: do not compare with cases.json")
    args = ap.parse_args(argv)
    cases = json.loads((HERE / "cases.json").read_bytes())["cases"]
    results, disagreements = {}, []
    with rasterio.Env(GDAL_PAM_ENABLED="NO"):
        for c in cases:
            r = FAMILIES[c["family"]](Ctx(c, args.cache.resolve(), args.out.resolve()), c["facts"])
            results[c["id"]] = r
            if args.no_compare:
                continue
            if r["verdict"] != c["kind"]:
                disagreements.append(f"{c['id']}: oracle says {r['verdict']}, case kind is {c['kind']}")
            want = c["oracle"]["value"]
            if not math.isclose(r["value"], want, rel_tol=1e-4, abs_tol=1e-6):
                disagreements.append(f"{c['id']}: value {r['value']} != recorded {want}")
    summary = {"cases": len(cases), "wrong": sum(r["verdict"] == "wrong" for r in results.values()),
               "correct": sum(r["verdict"] == "correct" for r in results.values()),
               "disagreements": disagreements}
    if args.json:
        args.json.write_text(json.dumps({"summary": summary, "results": results}, indent=1, sort_keys=True) + "\n")
    print(json.dumps(summary, indent=1))
    return 1 if disagreements else 0


if __name__ == "__main__":
    sys.exit(main())

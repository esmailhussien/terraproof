"""Recompute the truth of every T3 case from the fetched sources, the derived files and `facts`.

Usage:
    python oracle.py --cache DIR --derived DIR [--cases cases.json] [--json OUT]

The oracle reads only `facts`, the case's files and the fetch cache. It does not use the recipes
in derive.py and never imports terraproof. For each case it computes a verdict (`correct` or
`wrong`), the metric that decides it and that metric's value, then checks the verdict against the
case's `kind` and the value against `oracle.value` in cases.json. It exits non-zero on any
disagreement.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

import numpy as np
import rasterio
from pyproj import CRS, Geod, Transformer
from shapely import STRtree, from_wkb
from shapely.geometry import LineString, MultiLineString, Point, Polygon, shape
from shapely.ops import transform as shp_transform

GEOD = Geod(ellps="WGS84")
HERE = Path(__file__).resolve().parent


class Ctx:
    def __init__(self, cache: Path, derived: Path, case: dict):
        self.cache, self.derived, self.case = cache, derived, case
        self.dir = derived / case["id"]

    def path(self, p: str) -> Path:
        return self.cache / p[len("cache/"):] if p.startswith("cache/") else self.dir / p


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# ---------------------------------------------------------------------------------------------
# Bathymetry

UNIT_M = {"metre": 1.0, "foot": 0.3048}


def datum_height_above(ctx: Ctx, f: dict, datum: str, base: str) -> float:
    """Height of `datum` above `base` (metres) from the CO-OPS datums file named in the facts."""
    if datum == base:
        return 0.0
    d = json.loads(ctx.path(f["datum_offset_source"]).read_bytes())
    assert d["units"] == "meters"
    v = {x["name"]: float(x["value"]) for x in d["datums"]}
    h = v[datum] - v[base]
    stated = f.get("navd88_above_mllw_m")
    if datum == "NAVD88" and base == "MLLW" and stated is not None:
        assert abs(stated - h) < 0.0015, (stated, h)
    return h


def to_depth(values, unit, positive, height_of_datum_above_base):
    """Convert values to metres of depth below the base datum (positive down)."""
    m = values * UNIT_M[unit]
    elev_local = m if positive == "up" else -m
    elev_base = elev_local + height_of_datum_above_base
    return -elev_base


def bilinear(arr, valid, tr, x, y):
    inv = ~tr
    col, row = inv * (x, y)
    fc, fr = np.asarray(col) - 0.5, np.asarray(row) - 0.5
    c0, r0 = np.floor(fc).astype(int), np.floor(fr).astype(int)
    dc, dr = fc - c0, fr - r0
    h, w = arr.shape
    inside = (c0 >= 0) & (c0 + 1 < w) & (r0 >= 0) & (r0 + 1 < h)
    out = np.full(np.shape(x), np.nan)
    cc, rr = c0[inside], r0[inside]
    ok4 = valid[rr, cc] & valid[rr, cc + 1] & valid[rr + 1, cc] & valid[rr + 1, cc + 1]
    a, b = arr[rr, cc], arr[rr, cc + 1]
    c, e = arr[rr + 1, cc], arr[rr + 1, cc + 1]
    v = a * (1 - dc[inside]) * (1 - dr[inside]) + b * dc[inside] * (1 - dr[inside]) + c * (1 - dc[inside]) * dr[inside] + e * dc[inside] * dr[inside]
    tmp = np.where(ok4, v, np.nan)
    out[inside] = tmp
    return out, inside


def eval_bathy(ctx: Ctx) -> dict:
    f = ctx.case["facts"]
    with rasterio.open(ctx.path(f["map_file"])) as s:
        arr = s.read(1).astype("float64")
        nod = s.nodata
        tr = s.transform
        assert CRS.from_user_input(f["map_horizontal_crs"]) == s.crs
    valid = ~np.isnan(arr) if nod is None else (arr != nod) & ~np.isnan(arr)
    base = f["reference_vertical_datum"]
    md = to_depth(arr, f["map_unit"], f["map_positive_direction"], datum_height_above(ctx, f, f["map_vertical_datum"], base))
    ref = read_csv(ctx.path(f["reference_file"]))
    rd = to_depth(np.array([float(r[f["reference_depth_field"]]) for r in ref]), f["reference_unit"], f["reference_positive_direction"], 0.0)
    lon = np.array([float(r["long"]) for r in ref])
    lat = np.array([float(r["lat"]) for r in ref])
    x, y = Transformer.from_crs(f["reference_horizontal_crs"], f["map_horizontal_crs"], always_xy=True).transform(lon, lat)
    v, inside = bilinear(md, valid, tr, np.asarray(x), np.asarray(y))
    lim = f.get("coverage_depth_limit_m")
    need = inside if lim is None else inside & (rd <= lim)
    covered = need & ~np.isnan(v)
    coverage = float(covered.sum() / max(need.sum(), 1))
    e = v[covered] - rd[covered]
    tol = f["accuracy_tolerance_constant_m"] + f["accuracy_tolerance_depth_fraction"] * np.abs(rd[covered])
    within = float(np.mean(np.abs(e) <= tol))
    med = float(np.median(e))
    build = read_csv(ctx.path(f["build_soundings_file"]))
    bk = {(r["lat"], r["long"]) for r in build}
    shared = sum((r["lat"], r["long"]) in bk for r in ref)
    fails = []
    if shared and f["reference_independent_of_build"]:
        fails.append(("check soundings also used to build the map", shared))
    if coverage < f["coverage_required_fraction"]:
        fails.append(("coverage of the check soundings", round(coverage, 4)))
    if abs(med) > f["median_bias_limit_m"]:
        fails.append(("median signed error (m)", round(med, 3)))
    if within < f["accuracy_fraction_required"]:
        fails.append(("fraction of check soundings within tolerance", round(within, 4)))
    detail = {"check_soundings": len(ref), "in_extent": int(inside.sum()), "covered": int(covered.sum()), "coverage": round(coverage, 4),
              "median_error_m": round(med, 3), "fraction_within": round(within, 4), "shared_with_build": shared,
              "max_check_depth_m": round(float(rd.max()), 2)}
    if fails:
        return {"verdict": "wrong", "metric": fails[0][0], "value": fails[0][1], "detail": detail}
    return {"verdict": "correct", "metric": "fraction of check soundings within tolerance", "value": round(within, 4), "detail": detail}


# ---------------------------------------------------------------------------------------------
# CRS area of use


def in_area(lon, lat, area, margin=0.02):
    w, s, e, n = area
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    ok_lat = (lat >= s - margin) & (lat <= n + margin)
    if w <= e:
        ok_lon = (lon >= w - margin) & (lon <= e + margin)
    else:  # area crosses the antimeridian
        ok_lon = (lon >= w - margin) | (lon <= e + margin)
    return np.isfinite(lon) & np.isfinite(lat) & ok_lat & ok_lon


def eval_crs(ctx: Ctx) -> dict:
    f = ctx.case["facts"]
    p = ctx.path(f["data_file"])
    t = Transformer.from_crs(f["data_crs"], "EPSG:4326", always_xy=True)
    if p.suffix == ".tif":
        with rasterio.open(p) as s:
            h, w, tr = s.height, s.width, s.transform
        cols = np.array([0.5, w - 0.5, 0.5, w - 0.5, w / 2])
        rows = np.array([0.5, 0.5, h - 0.5, h - 0.5, h / 2])
        xs, ys = tr * (cols, rows)
    else:
        d = json.loads(p.read_bytes())
        pts = [ft["geometry"]["coordinates"] for ft in d["features"]]
        xs = np.array([q[0] for q in pts], dtype=float)
        ys = np.array([q[1] for q in pts], dtype=float)
    with np.errstate(all="ignore"):
        lon, lat = t.transform(np.asarray(xs), np.asarray(ys), errcheck=False)
    ok = in_area(lon, lat, f["expected_area_lonlat"])
    frac = float(np.mean(ok))
    detail = {"points_checked": int(len(ok)), "lon_range": [round(float(np.nanmin(lon)), 4) if np.isfinite(lon).any() else None,
                                                             round(float(np.nanmax(lon)), 4) if np.isfinite(lon).any() else None],
              "lat_range": [round(float(np.nanmin(lat)), 4) if np.isfinite(lat).any() else None,
                            round(float(np.nanmax(lat)), 4) if np.isfinite(lat).any() else None]}
    verdict = "correct" if frac == 1.0 else "wrong"
    return {"verdict": verdict, "metric": "fraction of checked coordinates inside the stated area", "value": round(frac, 4), "detail": detail}


# ---------------------------------------------------------------------------------------------
# Vector topology


def eval_topo(ctx: Ctx) -> dict:
    f = ctx.case["facts"]
    d = json.loads(ctx.path(f["layer_file"]).read_bytes())
    key = f["unique_key_field"]
    keys = [ft["properties"][key] for ft in d["features"]]
    dup_keys = len(keys) - len(set(keys))
    t = Transformer.from_crs(f["layer_crs"], f["overlap_area_crs"], always_xy=True)
    geoms = [shp_transform(lambda x, y, z=None: t.transform(x, y), shape(ft["geometry"])) for ft in d["features"]]
    wkbs = [g.normalize().wkb for g in geoms]
    dup_geoms = len(wkbs) - len(set(wkbs))
    tree = STRtree(geoms)
    pairs = 0
    total = 0.0
    worst = 0.0
    for i, g in enumerate(geoms):
        for j in tree.query(g):
            j = int(j)
            if j <= i:
                continue
            a = g.intersection(geoms[j]).area
            if a > f["overlap_area_tolerance_m2"]:
                pairs += 1
                total += a
                worst = max(worst, a)
    detail = {"features": len(keys), "duplicate_keys": dup_keys, "duplicate_geometries": dup_geoms, "overlapping_pairs": pairs,
              "overlap_area_m2": round(total, 1), "largest_overlap_m2": round(worst, 1)}
    if dup_keys or dup_geoms:
        return {"verdict": "wrong", "metric": "repeated features (duplicate keys)", "value": dup_keys, "detail": detail}
    if pairs:
        return {"verdict": "wrong", "metric": "overlapping polygon pairs", "value": pairs, "detail": detail}
    return {"verdict": "correct", "metric": "overlapping polygon pairs", "value": 0, "detail": detail}


# ---------------------------------------------------------------------------------------------
# Spatial leakage


def eval_leak(ctx: Ctx) -> dict:
    f = ctx.case["facts"]
    tr_ = read_csv(ctx.path(f["train_file"]))
    te = read_csv(ctx.path(f["test_file"]))
    xf, yf = f["x_field"], f["y_field"]
    A = np.array([[float(r[xf]), float(r[yf])] for r in tr_])
    B = np.array([[float(r[xf]), float(r[yf])] for r in te])
    shared = len({(r[xf], r[yf]) for r in te} & {(r[xf], r[yf]) for r in tr_})
    if f["distance_basis"] == "planar":
        best = np.empty(len(B))
        for k in range(0, len(B), 512):
            dd = np.sqrt(((B[k:k + 512, None, :] - A[None, :, :]) ** 2).sum(-1))
            best[k:k + 512] = dd.min(1)
        dmin = float(best.min())
    else:
        lon1, lat1 = np.radians(A[:, 0]), np.radians(A[:, 1])
        cand = []
        for k in range(0, len(B), 256):
            lo, la = np.radians(B[k:k + 256, 0])[:, None], np.radians(B[k:k + 256, 1])[:, None]
            hav = np.sin((la - lat1) / 2) ** 2 + np.cos(la) * np.cos(lat1) * np.sin((lo - lon1) / 2) ** 2
            dd = 2 * 6371008.8 * np.arcsin(np.sqrt(np.clip(hav, 0, 1)))
            j = dd.argmin(1)
            for q in range(len(j)):
                cand.append((dd[q, j[q]], k + q, int(j[q])))
        cand.sort()
        dmin = math.inf
        for _, bi, ai in cand[:50]:
            _, _, g = GEOD.inv(B[bi, 0], B[bi, 1], A[ai, 0], A[ai, 1])
            dmin = min(dmin, g)
    detail = {"train": len(A), "test": len(B), "shared_locations": shared, "min_distance_m": round(dmin, 1)}
    if dmin < f["min_separation_m"]:
        return {"verdict": "wrong", "metric": "minimum train-test distance (m)", "value": round(dmin, 1), "detail": detail}
    return {"verdict": "correct", "metric": "minimum train-test distance (m)", "value": round(dmin, 1), "detail": detail}


# ---------------------------------------------------------------------------------------------
# Mass conservation


def raster_total(p: Path) -> float:
    with rasterio.open(p) as s:
        a = s.read(1).astype("float64")
        nod = s.nodata
    m = np.isfinite(a) if nod is None else (a != nod) & np.isfinite(a)
    return float(a[m].sum())


def eval_mass(ctx: Ctx) -> dict:
    f = ctx.case["facts"]
    src = raster_total(ctx.path(f["source_raster"]))
    out = raster_total(ctx.path(f["output_raster"]))
    rel = (out - src) / src * 100.0
    detail = {"source_total": round(src, 1), "output_total": round(out, 1), "difference_pct": round(rel, 3)}
    verdict = "correct" if abs(rel) <= f["total_tolerance_pct"] else "wrong"
    return {"verdict": verdict, "metric": "output total minus source total (% of source)", "value": round(rel, 3), "detail": detail}


# ---------------------------------------------------------------------------------------------
# Web Mercator measurements


def select_feature(ctx: Ctx, f: dict):
    sel = f["feature_selector"]
    p = ctx.path(f["feature_source"])
    if p.suffix == ".zip":
        import pyogrio
        meta, _fids, geoms, fields = pyogrio.raw.read("/vsizip/" + p.as_posix())
        cols = list(meta["fields"])
        j = cols.index(sel["field"])
        hits = [from_wkb(geoms[i]) for i in range(len(geoms)) if str(fields[j][i]) == sel["value"]]
        assert len(hits) == 1
        return hits[0]
    d = json.loads(p.read_bytes())
    parts = []
    for ft in d["features"]:
        pr = ft["properties"]
        if pr.get(sel["field"]) == sel["value"] and all(pr.get(k) == v for k, v in sel.get("also", {}).items()):
            g = shape(ft["geometry"])
            parts.extend(list(g.geoms) if isinstance(g, MultiLineString) else [g])
    g = MultiLineString(parts)
    if "clip_bbox_lonlat" in sel:
        g = g.intersection(Polygon.from_bounds(*sel["clip_bbox_lonlat"]))
    return g


def point_line_geodesic(lon, lat, line) -> float:
    aeqd = CRS.from_proj4(f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m +no_defs")
    t = Transformer.from_crs("EPSG:4326", aeqd, always_xy=True)
    pl = shp_transform(lambda x, y, z=None: t.transform(x, y), line)
    return pl.distance(Point(0, 0))


def eval_wm(ctx: Ctx) -> dict:
    f = ctx.case["facts"]
    g = select_feature(ctx, f)
    rep = json.loads(ctx.path(f["report_file"]).read_bytes()) if f.get("report_file") else None
    m = f["measurement"]
    if m == "length":
        true = GEOD.geometry_length(g) / 1000.0
        got = float(rep[f["report_field"]])
    elif m == "area":
        true = abs(GEOD.geometry_area_perimeter(g)[0]) / 1e6
        got = float(rep[f["report_field"]])
    elif m == "buffer":
        d = json.loads(ctx.path(f["buffer_file"]).read_bytes())
        poly = shape(d["features"][0]["geometry"])
        rings = [poly.exterior] if isinstance(poly, Polygon) else [q.exterior for q in poly.geoms]
        pts = [c for r in rings for c in list(r.coords)[::7]]
        dist = [point_line_geodesic(x, y, g) for x, y in pts]
        true = float(f["buffer_distance_m"])
        got = float(np.median(dist))
    else:
        raise ValueError(m)
    err = (got - true) / true * 100.0
    detail = {"true_value": round(true, 2), "delivered_value": round(got, 2), "error_pct": round(err, 2)}
    verdict = "correct" if abs(err) <= f["tolerance_pct"] else "wrong"
    return {"verdict": verdict, "metric": "delivered minus true (% of true)", "value": round(err, 2), "detail": detail}


# ---------------------------------------------------------------------------------------------
# Sentinel-1 orbit consistency


def eval_sar(ctx: Ctx) -> dict:
    f = ctx.case["facts"]
    st = json.loads(ctx.path(f["stack_file"]).read_bytes())
    bad = []
    for it in st["items"]:
        p = json.loads(ctx.path(it["stac_item"]).read_bytes())["properties"]
        if p["sat:orbit_state"] != f["required_orbit_direction"] or int(p["sat:relative_orbit"]) != int(f["required_relative_orbit"]):
            bad.append(it["id"])
    detail = {"items": len(st["items"]), "off_geometry": bad}
    verdict = "wrong" if bad else "correct"
    return {"verdict": verdict, "metric": "items outside the required orbit geometry", "value": len(bad), "detail": detail}


# ---------------------------------------------------------------------------------------------
# Sentinel-2 processing baseline / radiometric offset


def eval_s2(ctx: Ctx) -> dict:
    f = ctx.case["facts"]
    st = json.loads(ctx.path(f["stack_file"]).read_bytes())
    offsets = []
    detail = []
    for sc in st["scenes"]:
        item = json.loads(ctx.path(sc["stac_item"]).read_bytes())
        p = item["properties"]
        meta_off = float(item["assets"]["nir"]["raster:bands"][0]["offset"])
        base = p["s2:processing_baseline"]
        with rasterio.open(ctx.path(sc["nir_window"])) as s:
            dn = s.read(1)
        dn = dn[dn > 0]
        p01 = float(np.percentile(dn, 1))
        pix_off = -0.1 if p01 >= 900 else 0.0
        base_off = -0.1 if tuple(int(x) for x in base.split(".")) >= (4, 0) else 0.0
        assert meta_off == pix_off == base_off, (sc["id"], meta_off, pix_off, base_off)
        offsets.append(pix_off)
        detail.append({"id": sc["id"], "baseline": base, "offset": pix_off, "nir_dn_p01": round(p01, 1)})
    stated = float(f["reflectance_offset"])
    mism = sum(o != stated for o in offsets)
    distinct = sorted(set(offsets))
    verdict = "correct" if mism == 0 and len(distinct) == 1 else "wrong"
    return {"verdict": verdict, "metric": "scenes whose radiometric offset differs from the stated one", "value": mism,
            "detail": {"scenes": detail, "distinct_offsets": distinct}}


# ---------------------------------------------------------------------------------------------
# Plain


def eval_plain(ctx: Ctx) -> dict:
    f = ctx.case["facts"]
    rep = json.loads(ctx.path(f["report_file"]).read_bytes())
    op = f["operation"]
    if op in ("min", "max", "mean", "sum"):
        with rasterio.open(ctx.path(f["source_raster"])) as s:
            a = s.read(1).astype("float64")
            nod = s.nodata
        m = np.isfinite(a) if nod is None else (a != nod) & np.isfinite(a)
        true = float(getattr(np, op)(a[m]))
    elif op == "mean_ndvi":
        with rasterio.open(ctx.path(f["red_window"])) as s:
            red = s.read(1).astype("float64")
        with rasterio.open(ctx.path(f["nir_window"])) as s:
            nir = s.read(1).astype("float64")
        ok = (red > 0) & (nir > 0)
        sc, off = f["reflectance_scale"], f["reflectance_offset"]
        r, n = red[ok] * sc + off, nir[ok] * sc + off
        good = (n + r) != 0
        true = float(np.mean((n[good] - r[good]) / (n[good] + r[good])))
    else:
        raise ValueError(op)
    got = float(rep[f["report_field"]])
    diff = got - true
    verdict = "correct" if abs(diff) <= f["tolerance_abs"] else "wrong"
    return {"verdict": verdict, "metric": "delivered minus recomputed", "value": round(diff, 4),
            "detail": {"recomputed": round(true, 4), "delivered": got}}


EVAL = {"bathymetry": eval_bathy, "crs_area_of_use": eval_crs, "vector_topology": eval_topo, "spatial_leakage": eval_leak,
        "mass_conservation": eval_mass, "web_mercator_measurement": eval_wm, "sar_orbit_consistency": eval_sar,
        "s2_processing_baseline": eval_s2, "plain": eval_plain}


def close(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= max(1e-6, 1e-3 * max(abs(a), abs(b)))
    return a == b


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--derived", required=True)
    ap.add_argument("--cases", default=str(HERE / "cases.json"))
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    cases = json.loads(Path(a.cases).read_text(encoding="utf-8"))["cases"]
    results, problems = [], []
    for c in cases:
        r = EVAL[c["family"]](Ctx(Path(a.cache), Path(a.derived), c))
        r["id"], r["kind"] = c["id"], c["kind"]
        results.append(r)
        if r["verdict"] != c["kind"]:
            problems.append(f"{c['id']}: oracle says {r['verdict']}, case kind is {c['kind']}")
        exp = (c.get("oracle") or {}).get("value", None)
        if exp is not None and not close(exp, r["value"]):
            problems.append(f"{c['id']}: oracle value {r['value']} differs from cases.json {exp}")
        print(f"{c['id']:9s} {c['kind']:7s} -> {r['verdict']:7s} {r['metric']}: {r['value']}", flush=True)
    fams: dict = {}
    for c, r in zip(cases, results):
        k = fams.setdefault(c["family"], {"wrong": 0, "correct": 0, "agree": 0})
        k[c["kind"]] += 1
        k["agree"] += int(r["verdict"] == c["kind"])
    summary = {"cases": len(cases), "agree": sum(r["verdict"] == r["kind"] for r in results), "families": fams}
    print(json.dumps(summary, indent=1, sort_keys=True))
    if a.json:
        Path(a.json).write_text(json.dumps({"summary": summary, "results": results}, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    if problems:
        print("PROBLEMS:", *problems, sep="\n  ")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

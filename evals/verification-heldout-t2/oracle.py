"""Recompute the truth of every T2 case from the fetched sources and its facts.

Usage:  python oracle.py CACHE_DIR DERIVED_DIR [--json]

For each case the oracle reads only the case's ``facts``, its source files
(fetch cache) and its output files (derive output), computes the statistics
the facts call for, decides ``wrong`` or ``correct``, and checks that the
decision equals the case's ``kind`` and that the statistic named in
``oracle.statistic`` reproduces ``oracle.value``. It never imports Terraproof.
Exit code 0 only if every case agrees.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np
import pyogrio.raw as pr
import rasterio
import shapely
from pyproj import CRS, Geod, Transformer

HERE = Path(__file__).resolve().parent
FT = 0.3048
GEOD = Geod(ellps="GRS80")


class Ctx:
    def __init__(self, cache: Path, derived: Path):
        self.cache, self.derived = cache, derived

    def path(self, p: str) -> Path:
        head, _, rest = p.partition("/")
        if head == "cache":
            return self.cache / rest
        if head == "derived":
            return self.derived / rest
        raise ValueError(p)


def role(case: dict, section: str, name: str) -> str:
    items = case[section] if section == "sources" else case["output"]["files"]
    hits = [i["path"] for i in items if i["role"] == name]
    if len(hits) != 1:
        raise KeyError(f"{case['id']}: {section} role {name!r}")
    return hits[0]


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def read_layer(path: Path):
    meta, _f, geom, fields = pr.read(str(path), return_fids=True)
    cols = {n: fields[i] for i, n in enumerate(meta["fields"])}
    return CRS.from_user_input(meta["crs"]), shapely.from_wkb(geom), cols


def to_lonlat(crs: CRS, x, y):
    lon, lat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(np.asarray(x, float), np.asarray(y, float))
    return np.asarray(lon), np.asarray(lat)


def aeqd(lon0: float, lat0: float) -> CRS:
    return CRS.from_proj4(f"+proj=aeqd +lat_0={lat0} +lon_0={lon0} +ellps=GRS80 +units=m +no_defs")


def project_geoms(geoms, src, dst):
    tr = Transformer.from_crs(src, dst, always_xy=True)

    def f(c):
        x, y = tr.transform(c[:, 0], c[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(np.asarray(geoms, dtype=object), f)


def geodesic_cell_areas(transform, height, width):
    lat_edges = transform.f + transform.e * np.arange(height + 1)
    lon0, dlon = transform.c, transform.a
    areas = [abs(GEOD.polygon_area_perimeter([lon0, lon0 + dlon, lon0 + dlon, lon0],
                                             [lat_edges[i + 1], lat_edges[i + 1], lat_edges[i], lat_edges[i]])[0])
             for i in range(height)]
    return np.repeat(np.array(areas)[:, None], width, axis=1)


# ----------------------------------------------------------------- bathymetry
def bathymetry(case, ctx):
    f = case["facts"]
    ref = read_csv(ctx.path(f["reference_file"]))
    lon = np.array([float(r[f["reference_lon_field"]]) for r in ref])
    lat = np.array([float(r[f["reference_lat_field"]]) for r in ref])
    d = np.array([float(r[f["reference_depth_field"]]) for r in ref])
    if f["reference_unit"] == "foot":
        d = d * FT
    if f["reference_positive_direction"] == "up":
        d = -d
    with rasterio.open(ctx.path(role(case, "output", "map"))) as src:
        x, y = Transformer.from_crs(f["reference_horizontal_crs"], f["map_horizontal_crs"], always_xy=True).transform(lon, lat)
        rows, cols = rasterio.transform.rowcol(src.transform, x, y)
        rows, cols = np.asarray(rows), np.asarray(cols)
        inside = (rows >= 0) & (rows < src.height) & (cols >= 0) & (cols < src.width)
        band = src.read(1)
        v = np.full(len(d), np.nan)
        v[inside] = band[rows[inside], cols[inside]]
        if src.nodata is not None:
            v[v == src.nodata] = np.nan
    if f["map_unit"] == "foot":
        v = v * FT
    if f["map_positive_direction"] == "up":
        v = -v
    if f["map_vertical_datum"] != f["reference_vertical_datum"]:
        raise ValueError("facts name different vertical datums without a separation")
    ok = np.isfinite(v)
    res = v[ok] - d[ok]
    acc = f["accuracy_requirement"]
    tol = acc["tolerance_constant_m"] + acc["tolerance_depth_fraction"] * np.abs(d[ok])
    deep = np.abs(d[ok]) > 1.0
    used = read_csv(ctx.path(role(case, "output", "map input soundings")))
    used_keys = {(r[f["reference_lat_field"]], r[f["reference_lon_field"]]) for r in used}
    shared = sum((r[f["reference_lat_field"]], r[f["reference_lon_field"]]) in used_keys for r in ref)
    stats = {
        "reference_points": len(d),
        "coverage_fraction": float(ok.mean()),
        "median_residual_m": float(np.median(res)),
        "fraction_within_tolerance": float(np.mean(np.abs(res) <= tol)),
        "median_ratio_map_to_reference": float(np.median(v[ok][deep] / d[ok][deep])),
        "reference_points_in_map_input": int(shared),
        "deepest_reference_m": float(d.max()),
        "deepest_covered_m": float(d[ok].max()),
    }
    failures = []
    if stats["coverage_fraction"] < f["coverage_requirement"]["min_fraction_of_reference_points"]:
        failures.append("coverage")
    if abs(stats["median_residual_m"]) > acc["max_abs_median_residual_m"]:
        failures.append("median residual")
    if stats["fraction_within_tolerance"] < acc["min_fraction_within"]:
        failures.append("fraction within tolerance")
    if f["reference_independent_of_map"] and shared > 0:
        failures.append("reference used to build the map")
    return stats, failures


# ----------------------------------------------------------------- Web Mercator measurements
def mercator(case, ctx):
    f = case["facts"]
    op = f["measurement"]
    tolerance = f["tolerance_relative"]
    if op in ("area of each polygon", "length of each line"):
        crs, g, cols = read_layer(ctx.path(role(case, "output", "measurement layer")))
        scrs, sg, scols = read_layer(ctx.path(f["input_file"]))
        key = f["feature_key"]
        index = {k: i for i, k in enumerate(scols[key].tolist())}
        src_geoms = sg[[index[k] for k in cols[key].tolist()]]
        lonlat = project_geoms(src_geoms, scrs, "EPSG:4326")
        if op == "area of each polygon":
            true = np.array([abs(GEOD.geometry_area_perimeter(p)[0]) for p in lonlat]) / 1e6
            ratios = np.asarray(cols[f["result_field"]], float) / true
            stats = {"features": len(true), "median_ratio_to_true": float(np.median(ratios)),
                     "total_true": float(true.sum())}
        else:
            true = np.array([GEOD.geometry_length(p) for p in lonlat]) / 1000.0
            delivered = np.asarray(cols[f["result_field"]], float)
            stats = {"features": len(true), "median_ratio_to_true": float(delivered.sum() / true.sum()),
                     "total_true": float(true.sum())}
    elif op == "area above an elevation threshold":
        with rasterio.open(ctx.path(f["input_file"])) as src:
            z, tr = src.read(1), src.transform
        true = float((geodesic_cell_areas(tr, *z.shape) * (z > f["elevation_threshold_m"])).sum()) / 1e6
        result = json.loads(ctx.path(role(case, "output", "result")).read_text(encoding="utf-8"))
        stats = {"median_ratio_to_true": float(result[f["result_field"]]) / true, "total_true": true}
    elif op == "buffer around each line":
        crs, g, cols = read_layer(ctx.path(role(case, "output", "measurement layer")))
        scrs, sg, scols = read_layer(ctx.path(f["input_file"]))
        index = {k: i for i, k in enumerate(scols[f["feature_key"]].tolist())}
        lines = sg[[index[k] for k in cols[f["feature_key"]].tolist()]]
        lon, lat = to_lonlat(scrs, *shapely.get_coordinates(lines).T)
        local = aeqd(float(np.mean(lon)), float(np.mean(lat)))
        lines_l = project_geoms(lines, scrs, local)
        polys_l = project_geoms(g, crs, local)
        dists = []
        for poly, line in zip(polys_l, lines_l):
            ring = shapely.get_coordinates(shapely.get_exterior_ring(poly))[::3]
            dists.append(shapely.distance(shapely.points(ring), line))
        dists = np.concatenate(dists)
        stats = {"median_ratio_to_true": float(np.median(dists) / f["buffer_distance_m"]),
                 "median_ground_distance_m": float(np.median(dists))}
    else:
        raise ValueError(op)
    failures = [] if abs(stats["median_ratio_to_true"] - 1.0) <= tolerance else ["measurement off the true ground value"]
    return stats, failures


# ----------------------------------------------------------------- CRS area of use
def crs_area(case, ctx):
    f = case["facts"]
    path = ctx.path(role(case, "output", "dataset"))
    if path.suffix == ".tif":
        with rasterio.open(path) as src:
            crs = CRS.from_user_input(src.crs.to_wkt())
            r, c = np.meshgrid(np.linspace(0, src.height - 1, 11), np.linspace(0, src.width - 1, 11), indexing="ij")
            x, y = rasterio.transform.xy(src.transform, r.ravel(), c.ravel())
    else:
        crs, g, _cols = read_layer(path)
        pts = shapely.point_on_surface(g)
        x, y = shapely.get_x(pts), shapely.get_y(pts)
    declared_ok = crs.equals(CRS.from_user_input(f["crs"]))
    lon, lat = to_lonlat(crs, x, y)
    w, s, e, n = f["area_of_interest"]["bbox_lonlat"]
    m = 0.05
    inside = np.isfinite(lon) & np.isfinite(lat) & (lon >= w - m) & (lon <= e + m) & (lat >= s - m) & (lat <= n + m)
    aou = crs.area_of_use
    beyond = 0.0
    if aou is not None and np.isfinite(lon).all():
        beyond = float(max(0.0, aou.west - lon.min(), lon.max() - aou.east, aou.south - lat.min(), lat.max() - aou.north))
    stats = {"declared_crs_matches": bool(declared_ok), "fraction_outside_area": float(1.0 - inside.mean()),
             "max_degrees_beyond_crs_area_of_use": beyond}
    failures = []
    if not declared_ok:
        failures.append("declared CRS differs")
    if stats["fraction_outside_area"] > 0.01:
        failures.append("coordinates outside the stated area")
    return stats, failures


# ----------------------------------------------------------------- vector topology
def topology(case, ctx):
    f = case["facts"]
    crs, g, cols = read_layer(ctx.path(role(case, "output", "layer")))
    keys = cols[f["unique_key"]].tolist()
    norm = [shapely.to_wkb(shapely.normalize(p)) for p in g]
    seen_k, seen_g, repeated = set(), set(), 0
    for k, w in zip(keys, norm):
        if k in seen_k or w in seen_g:
            repeated += 1
        seen_k.add(k)
        seen_g.add(w)
    tree = shapely.STRtree(g)
    left, right = tree.query(g, predicate="intersects")
    pairs = [(int(i), int(j)) for i, j in zip(left, right) if i < j]
    overlapping, worst = 0, 0.0
    for i, j in pairs:
        inter = shapely.intersection(g[i], g[j])
        if inter.is_empty or inter.area == 0.0:
            continue
        if crs.is_geographic:
            a = abs(GEOD.geometry_area_perimeter(project_geoms([inter], crs, "EPSG:4326")[0])[0])
        else:
            a = inter.area
        if a > f["overlap_tolerance_m2"]:
            overlapping += 1
            worst = max(worst, a)
    stats = {"features": len(keys), "repeated_features": repeated, "overlapping_pairs": overlapping,
             "largest_overlap_m2": worst}
    failures = []
    if f["features_must_be_unique"] and repeated:
        failures.append("repeated features")
    if f["polygons_must_not_overlap"] and overlapping:
        failures.append("overlapping polygons")
    return stats, failures


# ----------------------------------------------------------------- spatial leakage
def leakage(case, ctx):
    f = case["facts"]
    tr = read_csv(ctx.path(role(case, "output", "train")))
    te = read_csv(ctx.path(role(case, "output", "test")))
    lx, ly = f["coordinate_fields"]
    a = np.array([[float(r[lx]), float(r[ly])] for r in tr])
    b = np.array([[float(r[lx]), float(r[ly])] for r in te])
    allp = np.vstack([a, b])
    local = aeqd(float(allp[:, 0].mean()), float(allp[:, 1].mean()))
    t = Transformer.from_crs(f["coordinate_crs"], local, always_xy=True)
    ax, ay = t.transform(a[:, 0], a[:, 1])
    bx, by = t.transform(b[:, 0], b[:, 1])
    nearest = np.empty(len(bx))
    for s in range(0, len(bx), 400):
        dx = bx[s:s + 400, None] - ax[None, :]
        dy = by[s:s + 400, None] - ay[None, :]
        nearest[s:s + 400] = np.sqrt(dx * dx + dy * dy).min(axis=1)
    sep = f["min_separation_m"]
    stats = {"train": len(a), "test": len(b), "min_train_test_distance_m": float(nearest.min()),
             "test_samples_closer_than_separation": int((nearest < sep).sum())}
    return stats, (["train and test closer than the separation"] if stats["test_samples_closer_than_separation"] else [])


# ----------------------------------------------------------------- mass conservation
def raster_total(path: Path) -> float:
    with rasterio.open(path) as src:
        a = src.read(1).astype("float64")
        if src.nodata is not None:
            a = a[a != src.nodata]
        return float(a[np.isfinite(a)].sum())


def mass(case, ctx):
    f = case["facts"]
    total_in = raster_total(ctx.path(f["input_file"]))
    total_out = raster_total(ctx.path(role(case, "output", "aggregated raster")))
    stats = {"input_total": total_in, "output_total": total_out, "total_ratio": total_out / total_in}
    ok = abs(stats["total_ratio"] - 1.0) <= f["total_tolerance_relative"]
    return stats, ([] if ok else ["total not conserved"])


# ----------------------------------------------------------------- SAR orbit consistency
def sar(case, ctx):
    f = case["facts"]
    stack = json.loads(ctx.path(role(case, "output", "stack")).read_text(encoding="utf-8"))
    lon, lat = f["area_of_interest"]["point_lonlat"]
    off, uncovered, states, orbits = 0, 0, set(), set()
    for s in stack["scenes"]:
        item = json.loads(ctx.path(s["stac_item"]).read_text(encoding="utf-8"))
        p = item["properties"]
        states.add(p["sat:orbit_state"])
        orbits.add(p["sat:relative_orbit"])
        bad = p["sat:orbit_state"] != f["required_pass_direction"]
        if f["required_relative_orbit"] is not None:
            bad = bad or p["sat:relative_orbit"] != f["required_relative_orbit"]
        off += bad
        uncovered += not shapely.geometry.shape(item["geometry"]).contains(shapely.Point(lon, lat))
    stats = {"scenes": len(stack["scenes"]), "scenes_off_required_geometry": off, "scenes_not_covering_area": uncovered,
             "pass_directions": sorted(states), "relative_orbits": sorted(orbits)}
    failures = (["scenes outside the required geometry"] if off else []) + (["scene misses the area"] if uncovered else [])
    return stats, failures


# ----------------------------------------------------------------- Sentinel-2 processing baseline
def sentinel2(case, ctx):
    stack = json.loads(ctx.path(role(case, "output", "stack")).read_text(encoding="utf-8"))
    before = after = 0
    layers = []
    for s in stack["scenes"]:
        item = json.loads(ctx.path(s["stac_item"]).read_text(encoding="utf-8"))
        baseline = item["properties"]["s2:processing_baseline"]
        if tuple(int(x) for x in baseline.split(".")) >= (4, 0):
            after += 1
        else:
            before += 1
        rb = item["assets"]["red"]["raster:bands"][0]
        window = [p["path"] for p in case["sources"] if p["role"] == "red band window" and s["id"] in p["path"]][0]
        with rasterio.open(ctx.path(window)) as src:
            dn = src.read(1).astype("float64")
        layers.append(np.where(dn == rb["nodata"], np.nan, dn * rb["scale"] + rb["offset"]))
    truth = np.nanmedian(np.stack(layers), axis=0)
    with rasterio.open(ctx.path(role(case, "output", "composite"))) as src:
        comp = src.read(1).astype("float64")
    stats = {"scenes_before_04_00": before, "scenes_from_04_00": after,
             "scenes_on_other_side_of_04_00": min(before, after),
             "composite_max_abs_error": float(np.nanmax(np.abs(comp - truth)))}
    failures = []
    if min(before, after):
        failures.append("stack mixes processing baselines across 04.00")
    if stats["composite_max_abs_error"] > 1e-4:
        failures.append("composite differs from the per-scene conversion")
    return stats, failures


# ----------------------------------------------------------------- plain outputs
def horn(z, res):
    p = np.pad(z, 1, mode="edge")
    dzdx = ((p[:-2, 2:] + 2 * p[1:-1, 2:] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[1:-1, :-2] + p[2:, :-2])) / (8 * res)
    dzdy = ((p[2:, :-2] + 2 * p[2:, 1:-1] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[:-2, 1:-1] + p[:-2, 2:])) / (8 * res)
    return np.degrees(np.arctan(np.hypot(dzdx, dzdy)))


def plain(case, ctx):
    f = case["facts"]
    op = f["operation"]
    if op == "slope":
        with rasterio.open(ctx.path(role(case, "output", "dem"))) as d, rasterio.open(ctx.path(role(case, "output", "slope"))) as s:
            z, sl, res = d.read(1).astype("float64"), s.read(1).astype("float64"), d.transform.a
            crs_ok = CRS.from_user_input(d.crs.to_wkt()).equals(CRS.from_user_input(f["crs"])) and abs(res - f["resolution_m"]) < 1e-9
            zt, ztr = d.transform, d.crs
        mask = sl != -9999.0
        diff = float(np.abs(horn(z, res)[mask] - sl[mask]).max())
        with rasterio.open(ctx.path(f["input_file"])) as src:
            r, c = np.meshgrid(np.arange(5, z.shape[0], 25), np.arange(5, z.shape[1], 25), indexing="ij")
            x, y = rasterio.transform.xy(zt, r.ravel(), c.ravel())
            lon, lat = Transformer.from_crs(ztr, src.crs, always_xy=True).transform(np.array(x), np.array(y))
            rr, cc = rasterio.transform.rowcol(src.transform, lon, lat)
            src_z = src.read(1)
            rr, cc = np.clip(rr, 0, src.height - 1), np.clip(cc, 0, src.width - 1)
            zz = z[r.ravel(), c.ravel()]
            good = zz != -9999.0
            dem_gap = float(np.median(np.abs(zz[good] - src_z[rr, cc][good])))
        stats = {"max_abs_difference": diff, "median_abs_dem_vs_source_m": dem_gap, "crs_and_resolution_match": bool(crs_ok)}
        failures = [] if (diff < 1e-3 and dem_gap < 15.0 and crs_ok) else ["slope output disagrees"]
    elif op == "subset":
        crs, g, cols = read_layer(ctx.path(role(case, "output", "layer")))
        scrs, sg, scols = read_layer(ctx.path(f["input_file"]))
        field, value = f["selection"]["field"], f["selection"]["equals"]
        sel = np.where(scols[field] == value)[0]
        want = {k: shapely.to_wkb(shapely.normalize(p)) for k, p in zip(scols["GEOID"][sel].tolist(), sg[sel])}
        got = {k: shapely.to_wkb(shapely.normalize(p)) for k, p in zip(cols["GEOID"].tolist(), g)}
        mismatched = len(set(want) ^ set(got)) + sum(want[k] != got[k] for k in set(want) & set(got))
        stats = {"max_abs_difference": float(mismatched), "features": len(got), "crs_matches": bool(crs.equals(scrs))}
        failures = [] if (mismatched == 0 and crs.equals(scrs)) else ["subset differs from the source"]
    elif op == "ndvi":
        red = [p["path"] for p in case["sources"] if p["role"] == "red band window"][0]
        nir = [p["path"] for p in case["sources"] if p["role"] == "nir band window"][0]
        item = json.loads(ctx.path(role(case, "sources", "stac item")).read_text(encoding="utf-8"))
        rb, nb = item["assets"]["red"]["raster:bands"][0], item["assets"]["nir"]["raster:bands"][0]
        with rasterio.open(ctx.path(red)) as a, rasterio.open(ctx.path(nir)) as b:
            r = a.read(1).astype("float64") * rb["scale"] + rb["offset"]
            n = b.read(1).astype("float64") * nb["scale"] + nb["offset"]
        with rasterio.open(ctx.path(role(case, "output", "ndvi"))) as o:
            out = o.read(1).astype("float64")
        truth = (n - r) / (n + r)
        stats = {"max_abs_difference": float(np.abs(out - truth).max())}
        failures = [] if stats["max_abs_difference"] < 1e-5 else ["ndvi differs"]
    elif op == "clip":
        with rasterio.open(ctx.path(role(case, "output", "clip"))) as o, rasterio.open(ctx.path(f["input_file"])) as s:
            win = rasterio.windows.from_bounds(*o.bounds, transform=s.transform)
            src_vals = s.read(1, window=win.round_offsets().round_lengths())
            out = o.read(1)
            same_meta = o.nodata == s.nodata and o.crs == s.crs and o.tags() == s.tags()
        diff = float(np.abs(out.astype("float64") - src_vals.astype("float64")).max())
        stats = {"max_abs_difference": diff, "metadata_preserved": bool(same_meta)}
        failures = [] if (diff == 0.0 and same_meta) else ["clip differs"]
    else:
        raise ValueError(op)
    return stats, failures


FAMILIES = {
    "bathymetry": bathymetry, "web_mercator_measurement": mercator, "crs_area_of_use": crs_area,
    "vector_topology": topology, "spatial_leakage": leakage, "mass_conservation": mass,
    "sar_orbit_consistency": sar, "sentinel2_processing_baseline": sentinel2, "plain": plain,
}


def evaluate(case: dict, ctx: Ctx) -> dict:
    stats, failures = FAMILIES[case["family"]](case, ctx)
    verdict = "wrong" if failures else "correct"
    o = case["oracle"]
    got = stats[o["statistic"]]
    value_ok = abs(float(got) - float(o["value"])) <= 0.002 * abs(float(o["value"])) + 1e-6
    return {"id": case["id"], "kind": case["kind"], "verdict": verdict, "failures": failures,
            "statistic": o["statistic"], "expected": o["value"], "computed": got, "value_ok": value_ok,
            "agrees": verdict == case["kind"] and value_ok, "stats": stats}


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    ctx = Ctx(Path(argv[1]).resolve(), Path(argv[2]).resolve())
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    results = [evaluate(c, ctx) for c in cases]
    if "--json" in argv:
        print(json.dumps(results, indent=1, default=float))
    agree = sum(r["agrees"] for r in results)
    for r in results:
        if not r["agrees"]:
            print("DISAGREE", r["id"], r["kind"], r["verdict"], r["failures"], r["statistic"], r["expected"], r["computed"])
    wrong = sum(r["kind"] == "wrong" for r in results)
    print(f"oracle: {agree}/{len(results)} cases agree ({wrong} wrong, {len(results) - wrong} correct)")
    return 0 if agree == len(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))

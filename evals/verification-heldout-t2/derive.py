"""Build every T2 case's derived sources and outputs from the fetch cache.

Usage:  python derive.py CACHE_DIR OUT_DIR

Deterministic: fixed seeds, sorted inputs and fixed GDAL options, so two runs on
the same machine write byte-identical files. Real sources are never rewritten:
files that come from a product stay in the cache with their metadata as found;
``OUT_DIR/shared`` holds plain subsets of real records (for example the held-out
soundings, with their original columns and values), and ``OUT_DIR/<case id>``
holds each case's deliverable, labelled as its practitioner labelled it.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pyogrio
import pyogrio.raw as pr
import rasterio
import shapely
from pyproj import Geod, Transformer
from rasterio.enums import Resampling
from rasterio.fill import fillnodata
from rasterio.transform import from_origin
from rasterio.warp import calculate_default_transform, reproject

FIXED_DATE = "2026-01-01T00:00:00.000Z"
pyogrio.set_gdal_config_options({"OGR_CURRENT_DATE": FIXED_DATE, "OGR_SQLITE_JOURNAL": "OFF"})
TIFF_OPTS = {"compress": "deflate", "tiled": False}
FT = 0.3048  # international foot

SURVEY_EPSG = {
    "H11269": 26910, "H11417": 26917, "H11565": 32619, "H11639": 26910,
    "H11750": 26910, "H11861": 26917, "H11972": 26910,
}


# ----------------------------------------------------------------- helpers
def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def write_json(path: Path, obj) -> None:
    write_text(path, json.dumps(obj, indent=1, sort_keys=True) + "\n")


def write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    write_text(path, buf.getvalue())


def write_tif(path: Path, arr: np.ndarray, transform, crs, nodata, *, tags=None, unit=None, description=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(arr)
    if arr.ndim == 2:
        arr = arr[None]
    profile = {"driver": "GTiff", "width": arr.shape[2], "height": arr.shape[1], "count": arr.shape[0],
               "dtype": arr.dtype.name, "crs": crs, "transform": transform, "nodata": nodata, **TIFF_OPTS}
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(arr)
        if tags:
            dst.update_tags(**tags)
        if unit:
            dst.set_band_unit(1, unit)
        if description:
            dst.set_band_description(1, description)


def read_vector(path: str, where: str | None = None):
    meta, _fids, geom, fields = pr.read(path, return_fids=True, where=where)
    names = list(meta["fields"])
    cols = {n: fields[i] for i, n in enumerate(names)}
    return meta, shapely.from_wkb(geom), cols


def write_vector(path: Path, geoms, cols: dict, crs: str, geometry_type: str, layer: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    names = list(cols)
    data = [np.asarray(cols[n]) for n in names]
    geoms = np.asarray(geoms, dtype=object)
    types = set(shapely.get_type_id(geoms).tolist())
    multi = {"Polygon": 6, "LineString": 5, "Point": 4}.get(geometry_type)
    if multi is not None and multi in types:  # some features are multipart: store the layer as multi
        geometry_type = "Multi" + geometry_type
    pr.write(str(path), shapely.to_wkb(geoms, output_dimension=2), data, names, driver="GPKG", layer=layer,
             crs=crs, geometry_type=geometry_type, promote_to_multi=geometry_type.startswith("Multi"))


def project(geoms, src: str, dst: str):
    tr = Transformer.from_crs(src, dst, always_xy=True)

    def f(coords):
        x, y = tr.transform(coords[:, 0], coords[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(np.asarray(geoms, dtype=object), f)


def tracts(cache: Path, state: str):
    return read_vector(f"/vsizip/{(cache / 'census' / f'cb_2023_{state}_tract_500k.zip').as_posix()}")


def order_by(cols: dict, key: str) -> np.ndarray:
    return np.argsort(np.asarray(cols[key]).astype(str), kind="stable")


def subset_cols(cols: dict, idx, names) -> dict:
    return {n: np.asarray(cols[n])[idx] for n in names}


# ----------------------------------------------------------------- bathymetry
def read_soundings(cache: Path, survey: str):
    text = gzip.open(cache / "nos" / f"{survey}.xyz.gz", "rt", encoding="utf-8").read()
    lines = text.splitlines()
    header = lines[0].split(",")
    rows = [ln.split(",") for ln in lines[1:]]
    valid = [r for r in rows if r[3] != "None" and r[1] != "None" and r[2] != "None" and r[5] == "1"]
    return header, valid


def split_soundings(cache: Path, out: Path, survey: str):
    """10 % of the sounding positions, drawn at random (seeded by the survey number), held out as reference.

    A few surveys repeat a position; every record at a held-out position goes to the reference, so no
    reference position is also used to build a map.
    """
    header, rows = read_soundings(cache, survey)
    keys = sorted({(r[1], r[2]) for r in rows})
    rng = np.random.default_rng(int(survey[1:]))
    chosen = {keys[i] for i in rng.choice(len(keys), len(keys) // 10, replace=False)}
    hold = np.array([(r[1], r[2]) in chosen for r in rows])
    ref = [r for r, h in zip(rows, hold) if h]
    train = [r for r, h in zip(rows, hold) if not h]
    write_csv(out / "shared" / "nos" / f"{survey}_reference.csv", header, ref)
    return header, rows, ref, train


def grid_depths(rows_all, rows_used, epsg: int, cell: float, fill_cells: int = 6):
    """Cell-mean gridding of soundings, gaps filled by GDAL inverse-distance fill."""
    a_all = np.array([[float(r[2]), float(r[1])] for r in rows_all])
    tr = Transformer.from_crs("EPSG:4269", f"EPSG:{epsg}", always_xy=True)
    xa, ya = tr.transform(a_all[:, 0], a_all[:, 1])
    x0 = np.floor(xa.min() / cell) * cell - cell
    y1 = np.ceil(ya.max() / cell) * cell + cell
    width = int(np.ceil((xa.max() - x0) / cell)) + 2
    height = int(np.ceil((y1 - ya.min()) / cell)) + 2
    u = np.array([[float(r[2]), float(r[1]), float(r[3])] for r in rows_used])
    x, y = tr.transform(u[:, 0], u[:, 1])
    c = ((x - x0) // cell).astype(int)
    r = ((y1 - y) // cell).astype(int)
    total = np.zeros((height, width))
    count = np.zeros((height, width))
    np.add.at(total, (r, c), u[:, 2])
    np.add.at(count, (r, c), 1)
    grid = np.where(count > 0, total / np.maximum(count, 1), -9999.0).astype("float32")
    filled = fillnodata(grid, mask=(count > 0).astype("uint8"), max_search_distance=fill_cells)
    filled = np.where(filled == -9999.0, np.nan, filled).astype("float32")
    return filled, from_origin(x0, y1, cell, cell)


BATHY = {
    # id: survey, cell size (m), map variant
    "bathy-c1": ("H11861", 25, "depth_m"),
    "bathy-c2": ("H11972", 50, "elevation_m"),
    "bathy-c3": ("H11269", 25, "depth_m"),
    "bathy-c4": ("H11639", 25, "depth_ft"),
    "bathy-c5": ("H11565", 25, "depth_m"),
    "bathy-w1": ("H11417", 50, "sign_flip"),
    "bathy-w2": ("H11861", 25, "navd88"),
    "bathy-w3": ("H11269", 25, "feet_as_m"),
    "bathy-w4": ("H11750", 25, "bias"),
    "bathy-w5": ("H11972", 50, "drop_deep"),
    "bathy-w6": ("H11565", 25, "leak"),
}
BIAS_M = 1.5
DROP_BELOW_M = 150.0


def navd88_above_mllw_m(cache: Path) -> float:
    d = json.loads((cache / "coops" / "8665530_datums.json").read_text(encoding="utf-8"))
    vals = {e["name"]: e["value"] for e in d["datums"]}
    assert d["units"] == "feet"
    return round((vals["NAVD88"] - vals["MLLW"]) * FT, 4)


def derive_bathymetry(cache: Path, out: Path) -> None:
    splits = {}
    for survey in sorted({v[0] for v in BATHY.values()}):
        splits[survey] = split_soundings(cache, out, survey)
    offset = navd88_above_mllw_m(cache)
    for cid, (survey, cell, variant) in BATHY.items():
        header, rows, ref, train = splits[survey]
        used = rows if variant == "leak" else train
        depth, transform = grid_depths(rows, used, SURVEY_EPSG[survey], cell)
        labels = {"quantity": "depth", "vertical_datum": "MLLW", "positive_direction": "down"}
        unit = "metre"
        if variant == "elevation_m":
            values = -depth
            labels = {"quantity": "elevation", "vertical_datum": "MLLW", "positive_direction": "up"}
        elif variant == "depth_ft":
            values = depth / FT
            unit = "foot"
        elif variant == "sign_flip":
            values = -depth
        elif variant == "navd88":
            values = depth + offset
        elif variant == "feet_as_m":
            values = depth / FT
        elif variant == "bias":
            values = depth + BIAS_M
        elif variant == "drop_deep":
            values = np.where(depth > DROP_BELOW_M, np.nan, depth)
        else:
            values = depth
        values = np.where(np.isfinite(values), values, -9999.0).astype("float32")
        labels["source_survey"] = survey
        write_tif(out / cid / "map.tif", values, transform, f"EPSG:{SURVEY_EPSG[survey]}", -9999.0,
                  tags=labels, unit=unit, description=labels["quantity"])
        write_csv(out / cid / "map_input_soundings.csv", header, used)


# ----------------------------------------------------------------- Web Mercator measurements
TRACT_FIELDS = ["GEOID", "NAMELSAD", "NAMELSADCO", "ALAND", "AWATER"]
PRIMARY_ROADS = ("S1100", "S1200")
BUFFER_M = 100.0


def roads(cache: Path, county: str):
    return read_vector(f"/vsizip/{(cache / 'census' / f'tl_2023_{county}_roads.zip').as_posix()}")


def area_layer(cache, out, cid, state, crs):
    meta, g, cols = tracts(cache, state)
    idx = order_by(cols, "GEOID")
    gp = project(g[idx], meta["crs"], crs)
    c = subset_cols(cols, idx, TRACT_FIELDS)
    c["area_km2"] = np.round(shapely.area(gp) / 1e6, 4)
    write_vector(out / cid / "tract_areas.gpkg", gp, c, crs, "Polygon", "tract_areas")


def length_layer(cache, out, cid, county, crs):
    meta, g, cols = roads(cache, county)
    idx = order_by(cols, "LINEARID")
    gp = project(g[idx], meta["crs"], crs)
    c = subset_cols(cols, idx, ["LINEARID", "FULLNAME", "MTFCC"])
    lengths = shapely.length(gp) / 1000.0
    c["length_km"] = np.round(lengths, 5)
    write_vector(out / cid / "road_lengths.gpkg", gp, c, crs, "LineString", "road_lengths")
    rows = []
    for m in sorted(set(c["MTFCC"].tolist())):
        sel = c["MTFCC"] == m
        rows.append([m, int(sel.sum()), f"{lengths[sel].sum():.3f}"])
    write_csv(out / cid / "length_by_class.csv", ["MTFCC", "segments", "total_length_km"], rows)


def buffer_layer(cache, out, cid, county, crs):
    meta, g, cols = roads(cache, county)
    sel = np.isin(cols["MTFCC"], PRIMARY_ROADS)
    idx = np.where(sel)[0]
    idx = idx[np.argsort(cols["LINEARID"][idx].astype(str), kind="stable")]
    gp = project(g[idx], meta["crs"], crs)
    buf = shapely.buffer(gp, BUFFER_M, quad_segs=8)
    c = subset_cols(cols, idx, ["LINEARID", "FULLNAME", "MTFCC"])
    c["buffer_m"] = np.full(len(idx), BUFFER_M)
    write_vector(out / cid / "road_buffers.gpkg", buf, c, crs, "Polygon", "road_buffers")


def read_window(cache: Path, name: str):
    with rasterio.open(cache / "glo30" / f"{name}_window.tif") as src:
        return src.read(1), src.transform, src.crs, src.profile


def to_crs_grid(arr, transform, crs, dst_crs, res, resampling=Resampling.bilinear):
    h, w = arr.shape
    bounds = rasterio.transform.array_bounds(h, w, transform)
    dt, dw, dh = calculate_default_transform(crs, dst_crs, w, h, *bounds, resolution=res)
    dst = np.full((dh, dw), -9999.0, dtype="float32")
    reproject(arr.astype("float32"), dst, src_transform=transform, src_crs=crs, dst_transform=dt, dst_crs=dst_crs,
              resampling=resampling, src_nodata=None, dst_nodata=-9999.0)
    return dst, dt


def geodesic_cell_areas(transform, height, width) -> np.ndarray:
    """Ellipsoidal area (m2) of each cell of a north-up geographic grid."""
    geod = Geod(ellps="WGS84")
    lat_edges = transform.f + transform.e * np.arange(height + 1)
    lon0, dlon = transform.c, transform.a
    rows = []
    for i in range(height):
        a, _ = geod.polygon_area_perimeter([lon0, lon0 + dlon, lon0 + dlon, lon0],
                                           [lat_edges[i + 1], lat_edges[i + 1], lat_edges[i], lat_edges[i]])
        rows.append(abs(a))
    return np.repeat(np.array(rows)[:, None], width, axis=1)


def raster_area_mercator(cache, out, cid, name, threshold):
    arr, tr, crs, _ = read_window(cache, name)
    dst, dt = to_crs_grid(arr, tr, crs, "EPSG:3857", 30.0)
    mask = ((dst > threshold) & (dst != -9999.0)).astype("uint8")
    cell = abs(dt.a * dt.e)
    write_tif(out / cid / "above_threshold.tif", mask, dt, "EPSG:3857", None,
              tags={"meaning": f"1 = elevation above {threshold:g} m"})
    write_json(out / cid / "result.json", {"threshold_m": threshold, "area_km2": round(float(mask.sum()) * cell / 1e6, 4),
                                           "cell_area_m2": round(cell, 4), "cells": int(mask.sum())})


def raster_area_geodesic(cache, out, cid, name, threshold):
    arr, tr, crs, _ = read_window(cache, name)
    mask = (arr > threshold).astype("uint8")
    area = float((geodesic_cell_areas(tr, *arr.shape) * mask).sum()) / 1e6
    write_tif(out / cid / "above_threshold.tif", mask, tr, crs, None,
              tags={"meaning": f"1 = elevation above {threshold:g} m"})
    write_json(out / cid / "result.json", {"threshold_m": threshold, "area_km2": round(area, 4),
                                           "cells": int(mask.sum()), "cell_area": "ellipsoidal area of each cell (WGS 84)"})


def derive_mercator(cache: Path, out: Path) -> None:
    area_layer(cache, out, "wm-w1", "30", "EPSG:3857")
    area_layer(cache, out, "wm-c1", "23", "EPSG:5070")
    length_layer(cache, out, "wm-w2", "30031", "EPSG:3857")
    length_layer(cache, out, "wm-c2", "23003", "EPSG:26919")
    raster_area_mercator(cache, out, "wm-w3", "N45_W110", 3000.0)
    raster_area_geodesic(cache, out, "wm-c3", "N39_W107", 3800.0)
    raster_area_mercator(cache, out, "wm-c4", "S02_W079", 5000.0)
    buffer_layer(cache, out, "wm-w4", "30031", "EPSG:3857")
    buffer_layer(cache, out, "wm-c5", "23003", "EPSG:26919")


# ----------------------------------------------------------------- CRS area of use
def county_idx(cols, county):
    idx = np.where(cols["COUNTYFP"] == county)[0]
    return idx[np.argsort(cols["GEOID"][idx].astype(str), kind="stable")]


def derive_crs(cache: Path, out: Path) -> None:
    meta, g, cols = tracts(cache, "23")
    idx = order_by(cols, "GEOID")
    # crs-w1: Maine tract points written (lat, lon) into an x, y layer.
    pts = shapely.point_on_surface(g[idx])
    swapped = shapely.points(np.column_stack([shapely.get_y(pts), shapely.get_x(pts)]))
    write_vector(out / "crs-w1" / "tract_points.gpkg", swapped, subset_cols(cols, idx, ["GEOID", "NAMELSAD"]),
                 "EPSG:4326", "Point", "tract_points")
    # crs-c3: Maine tracts in NAD83 / UTM 19N.
    write_vector(out / "crs-c3" / "tracts_utm19n.gpkg", project(g[idx], meta["crs"], "EPSG:26919"),
                 subset_cols(cols, idx, TRACT_FIELDS), "EPSG:26919", "Polygon", "tracts")

    meta, g, cols = tracts(cache, "30")
    # crs-w2: Missoula County tracts projected to zone 12, labelled zone 13.
    idx = county_idx(cols, "063")
    write_vector(out / "crs-w2" / "missoula_tracts.gpkg", project(g[idx], meta["crs"], "EPSG:26912"),
                 subset_cols(cols, idx, TRACT_FIELDS), "EPSG:26913", "Polygon", "tracts")
    # crs-w3: Gallatin County tract points; rows whose join failed were left at (0, 0).
    idx = county_idx(cols, "031")
    pts = project(shapely.point_on_surface(g[idx]), meta["crs"], "EPSG:4326")
    rng = np.random.default_rng(30031)
    lost = np.zeros(len(idx), bool)
    lost[rng.choice(len(idx), 8, replace=False)] = True
    pts = np.array([shapely.Point(0.0, 0.0) if lo else p for p, lo in zip(pts, lost)], dtype=object)
    write_vector(out / "crs-w3" / "tract_points.gpkg", pts, subset_cols(cols, idx, ["GEOID", "NAMELSAD"]),
                 "EPSG:4326", "Point", "tract_points")
    # crs-c1: Yellowstone County tracts in WGS 84 / UTM 12N (the county runs east of 108 W).
    idx = county_idx(cols, "111")
    write_vector(out / "crs-c1" / "yellowstone_tracts.gpkg", project(g[idx], meta["crs"], "EPSG:32612"),
                 subset_cols(cols, idx, TRACT_FIELDS), "EPSG:32612", "Polygon", "tracts")

    # crs-w4: Elk Mountains DEM window, geographic grid labelled UTM 13N.
    arr, tr, _crs, _ = read_window(cache, "N39_W107")
    write_tif(out / "crs-w4" / "dem.tif", arr, tr, "EPSG:32613", None, unit="metre", description="elevation")
    # crs-c2: Chimborazo DEM clip with CRS and tags as published.
    with rasterio.open(cache / "glo30" / "S02_W079_window.tif") as src:
        win = rasterio.windows.Window(50, 50, 200, 200)
        write_tif(out / "crs-c2" / "dem_clip.tif", src.read(1, window=win), src.window_transform(win), src.crs,
                  src.nodata, tags=src.tags())
        arr, tr, crs = src.read(1), src.transform, src.crs
    # crs-c4: the same window reprojected to WGS 84 / UTM 17S (southern hemisphere).
    dst, dt = to_crs_grid(arr, tr, crs, "EPSG:32717", 30.0)
    write_tif(out / "crs-c4" / "dem_utm17s.tif", dst, dt, "EPSG:32717", -9999.0, unit="metre", description="elevation")


# ----------------------------------------------------------------- vector topology
def county_dissolve(g, cols):
    out_g, out_c = [], {"STATEFP": [], "COUNTYFP": [], "NAMELSADCO": [], "tracts": []}
    for county in sorted(set(cols["COUNTYFP"].tolist())):
        sel = cols["COUNTYFP"] == county
        out_g.append(shapely.union_all(g[sel]))
        out_c["STATEFP"].append(cols["STATEFP"][sel][0])
        out_c["COUNTYFP"].append(county)
        out_c["NAMELSADCO"].append(cols["NAMELSADCO"][sel][0])
        out_c["tracts"].append(int(sel.sum()))
    return np.array(out_g, dtype=object), {k: np.asarray(v) for k, v in out_c.items()}


def derive_topology(cache: Path, out: Path) -> None:
    meta, g, cols = tracts(cache, "30")
    idx = order_by(cols, "GEOID")
    # top-c1: every Montana tract as published.
    write_vector(out / "top-c1" / "montana_tracts.gpkg", g[idx], subset_cols(cols, idx, TRACT_FIELDS),
                 meta["crs"], "Polygon", "tracts")
    # top-c3: counties dissolved from those tracts.
    cg, cc = county_dissolve(g[idx], subset_cols(cols, idx, ["STATEFP", "COUNTYFP", "NAMELSADCO"]))
    cg = np.array([shapely.MultiPolygon([p]) if p.geom_type == "Polygon" else p for p in cg], dtype=object)
    write_vector(out / "top-c3" / "montana_counties.gpkg", cg, cc, meta["crs"], "MultiPolygon", "counties")
    # top-w1: Gallatin and Park tracts merged from two exports; Gallatin went in twice.
    gal = county_idx(cols, "031")
    park = county_idx(cols, "067")
    merged = np.concatenate([gal, park, gal])
    write_vector(out / "top-w1" / "gallatin_park_tracts.gpkg", g[merged], subset_cols(cols, merged, TRACT_FIELDS),
                 meta["crs"], "Polygon", "tracts")
    # top-w3: Missoula tracts; three polygons pasted over a neighbour's record.
    mis = county_idx(cols, "063")
    mg = g[mis].copy()
    tree = shapely.STRtree(g[mis])
    used: set[int] = set()
    for i in (3, 11, 20):
        nbrs = sorted(int(j) for j in tree.query(g[mis][i], predicate="touches") if int(j) not in used and int(j) != i)
        j = nbrs[0]
        mg[j] = g[mis][i]
        used.update({i, j})
    write_vector(out / "top-w3" / "missoula_tracts.gpkg", mg, subset_cols(cols, mis, TRACT_FIELDS),
                 meta["crs"], "Polygon", "tracts")

    meta, g, cols = tracts(cache, "23")
    idx = order_by(cols, "GEOID")
    gu = project(g[idx], meta["crs"], "EPSG:26919")
    # top-c2: Maine tracts reprojected to UTM 19N.
    write_vector(out / "top-c2" / "maine_tracts_utm19n.gpkg", gu, subset_cols(cols, idx, TRACT_FIELDS),
                 "EPSG:26919", "Polygon", "tracts")
    # top-w2: the same tracts simplified one polygon at a time (150 m tolerance).
    gs = shapely.simplify(gu, 150.0, preserve_topology=True)
    write_vector(out / "top-w2" / "maine_tracts_simplified.gpkg", gs, subset_cols(cols, idx, TRACT_FIELDS),
                 "EPSG:26919", "Polygon", "tracts")


# ----------------------------------------------------------------- spatial leakage
def window_points(cache: Path, name: str, step: int):
    arr, tr, _crs, _ = read_window(cache, name)
    rows, cols = np.mgrid[step // 2:arr.shape[0]:step, step // 2:arr.shape[1]:step]
    lon = tr.c + (cols + 0.5) * tr.a
    lat = tr.f + (rows + 0.5) * tr.e
    return lon.ravel(), lat.ravel(), arr[rows, cols].ravel(), cols.ravel()


def sample_rows(prefix: str, lon, lat, val):
    return [[f"{prefix}{i:05d}", f"{x:.7f}", f"{y:.7f}", f"{v:.2f}"] for i, (x, y, v) in enumerate(zip(lon, lat, val))]


SAMPLE_HEADER = ["sample_id", "lon", "lat", "value"]


def write_split(out: Path, cid: str, train, test) -> None:
    write_csv(out / cid / "train.csv", SAMPLE_HEADER, train)
    write_csv(out / cid / "test.csv", SAMPLE_HEADER, test)


def derive_leakage(cache: Path, out: Path) -> None:
    _h, rows = read_soundings(cache, "H11750")
    lon = np.array([float(r[2]) for r in rows])
    lat = np.array([float(r[1]) for r in rows])
    dep = np.array([float(r[3]) for r in rows])
    # leak-w1: random 80/20 split of the soundings.
    rng = np.random.default_rng(11750)
    test = np.zeros(len(rows), bool)
    test[rng.choice(len(rows), len(rows) // 5, replace=False)] = True
    write_split(out, "leak-w1", sample_rows("tr", lon[~test], lat[~test], dep[~test]),
                sample_rows("te", lon[test], lat[test], dep[test]))
    # leak-c1: west / east split with a 1 km strip left out (UTM 10N eastings).
    x, _y = Transformer.from_crs("EPSG:4269", "EPSG:26910", always_xy=True).transform(lon, lat)
    x0 = float(np.round(np.median(x)))
    tr_m, te_m = x < x0 - 500.0, x > x0 + 500.0
    write_split(out, "leak-c1", sample_rows("tr", lon[tr_m], lat[tr_m], dep[tr_m]),
                sample_rows("te", lon[te_m], lat[te_m], dep[te_m]))

    # leak-w2: Beartooth DEM samples, west / east split, then 30 training samples copied into test.
    lon, lat, val, col = window_points(cache, "N45_W110", 6)
    tr_m, te_m = col < 135, col >= 165
    train = sample_rows("tr", lon[tr_m], lat[tr_m], val[tr_m])
    test_rows = sample_rows("te", lon[te_m], lat[te_m], val[te_m])
    rng = np.random.default_rng(45110)
    for k in sorted(rng.choice(len(train), 30, replace=False)):
        r = train[k]
        test_rows.append([f"te{len(test_rows):05d}", r[1], r[2], r[3]])
    write_split(out, "leak-w2", train, test_rows)
    # leak-c3: the same DEM samples in lon/lat, split at a longitude with a 0.005 degree gap.
    tr_m, te_m = col < 24 * 6, col >= 27 * 6
    write_split(out, "leak-c3", sample_rows("tr", lon[tr_m], lat[tr_m], val[tr_m]),
                sample_rows("te", lon[te_m], lat[te_m], val[te_m]))

    # leak-w3: Chimborazo samples, 1 km checkerboard blocks (UTM 17S), no gap.
    lon, lat, val, _ = window_points(cache, "S02_W079", 5)
    x, y = Transformer.from_crs("EPSG:4326", "EPSG:32717", always_xy=True).transform(lon, lat)
    parity = (np.floor(x / 1000.0) + np.floor(y / 1000.0)) % 2 == 0
    write_split(out, "leak-w3", sample_rows("tr", lon[parity], lat[parity], val[parity]),
                sample_rows("te", lon[~parity], lat[~parity], val[~parity]))
    # leak-c2: Elk Mountains samples, 2 km checkerboard blocks, test samples at least 600 m inside their block.
    lon, lat, val, _ = window_points(cache, "N39_W107", 5)
    x, y = Transformer.from_crs("EPSG:4326", "EPSG:32613", always_xy=True).transform(lon, lat)
    bx, by = np.floor(x / 2000.0), np.floor(y / 2000.0)
    parity = (bx + by) % 2 == 0
    inner = np.minimum.reduce([x - bx * 2000.0, (bx + 1) * 2000.0 - x, y - by * 2000.0, (by + 1) * 2000.0 - y]) >= 600.0
    te_m = ~parity & inner
    write_split(out, "leak-c2", sample_rows("tr", lon[parity], lat[parity], val[parity]),
                sample_rows("te", lon[te_m], lat[te_m], val[te_m]))


# ----------------------------------------------------------------- mass conservation
POP_TAGS = {"quantity": "population count", "units": "people per cell", "source": "WorldPop 2020 1 km unconstrained"}


def read_pop(cache: Path, iso: str):
    with rasterio.open(cache / "worldpop" / f"{iso}_ppp_2020_1km_Aggregated.tif") as src:
        return src.read(1), src.transform, src.crs, src.nodata


def block(arr, nodata, k, how):
    h, w = arr.shape
    H, W = -(-h // k), -(-w // k)
    pad = np.full((H * k, W * k), np.nan)
    pad[:h, :w] = np.where(arr == nodata, np.nan, arr)
    cube = pad.reshape(H, k, W, k).swapaxes(1, 2).reshape(H, W, k * k)
    valid = np.isfinite(cube).any(axis=2)
    with np.errstate(invalid="ignore"):
        agg = np.nansum(cube, axis=2) if how == "sum" else np.nanmean(np.where(valid[..., None], cube, 0.0), axis=2)
    return np.where(valid, agg, -99999.0).astype("float32")


def derive_mass(cache: Path, out: Path) -> None:
    arr, tr, crs, nd = read_pop(cache, "lso")
    coarse = tr * rasterio.Affine.scale(5)
    write_tif(out / "mass-w1" / "lso_pop_5km.tif", block(arr, nd, 5, "mean"), coarse, crs, -99999.0, tags=POP_TAGS)
    write_tif(out / "mass-c1" / "lso_pop_5km.tif", block(arr, nd, 5, "sum"), coarse, crs, -99999.0, tags=POP_TAGS)

    arr, tr, crs, nd = read_pop(cache, "gmb")
    write_tif(out / "mass-c3" / "gmb_pop_3km.tif", block(arr, nd, 3, "sum"), tr * rasterio.Affine.scale(3), crs,
              -99999.0, tags=POP_TAGS)
    h, w = arr.shape
    dst_tr = tr * rasterio.Affine.scale(3)
    dst = np.full((-(-h // 3), -(-w // 3)), -99999.0, dtype="float32")
    reproject(arr, dst, src_transform=tr, src_crs=crs, dst_transform=dst_tr, dst_crs=crs,
              resampling=Resampling.average, src_nodata=nd, dst_nodata=-99999.0)
    write_tif(out / "mass-w3" / "gmb_pop_3km.tif", dst, dst_tr, crs, -99999.0, tags=POP_TAGS)

    arr, tr, crs, nd = read_pop(cache, "btn")
    for cid, res, how in (("mass-w2", 250.0, Resampling.bilinear), ("mass-c2", 1000.0, Resampling.sum)):
        bounds = rasterio.transform.array_bounds(*arr.shape, tr)
        dt, dw, dh = calculate_default_transform(crs, "EPSG:32646", arr.shape[1], arr.shape[0], *bounds, resolution=res)
        dst = np.full((dh, dw), -99999.0, dtype="float32")
        reproject(arr, dst, src_transform=tr, src_crs=crs, dst_transform=dt, dst_crs="EPSG:32646",
                  resampling=how, src_nodata=nd, dst_nodata=-99999.0)
        write_tif(out / cid / f"btn_pop_utm46n_{int(res)}m.tif", dst, dt, "EPSG:32646", -99999.0, tags=POP_TAGS)


# ----------------------------------------------------------------- SAR orbit consistency
CAM_A161 = ["S1A_IW_GRDH_1SDV_20250702T173056_20250702T173121_059908_077106",
            "S1C_IW_GRDH_1SDV_20250708T173004_20250708T173029_003132_00659D",
            "S1A_IW_GRDH_1SDV_20250714T173056_20250714T173121_060083_077709",
            "S1C_IW_GRDH_1SDV_20250720T173004_20250720T173029_003307_006AB5",
            "S1A_IW_GRDH_1SDV_20250726T173055_20250726T173120_060258_077D0E",
            "S1C_IW_GRDH_1SDV_20250801T173005_20250801T173030_003482_006FD3"]
CAM_D139 = ["S1C_IW_GRDH_1SDV_20250719T054320_20250719T054345_003285_006A0B",
            "S1A_IW_GRDH_1SDV_20250725T054423_20250725T054448_060236_077C52"]
DAN_A160 = ["S1A_IW_GRDH_1SDV_20250702T155240_20250702T155305_059907_0770FD",
            "S1C_IW_GRDH_1SDV_20250708T155142_20250708T155207_003131_006597",
            "S1A_IW_GRDH_1SDV_20250714T155240_20250714T155305_060082_077700"]
DAN_A58 = ["S1C_IW_GRDH_1SDV_20250713T155952_20250713T160017_003204_0067A6",
           "S1A_IW_GRDH_1SDV_20250719T160106_20250719T160131_060155_077985"]
DAN_D138 = ["S1A_IW_GRDH_1SDV_20250701T040525_20250701T040550_059885_07703A",
            "S1C_IW_GRDH_1SDV_20250707T040419_20250707T040444_003109_0064EF",
            "S1A_IW_GRDH_1SDV_20250713T040525_20250713T040550_060060_07763C",
            "S1C_IW_GRDH_1SDV_20250719T040420_20250719T040445_003284_006A05"]
VAL_D8 = ["S1A_IW_GRDH_1SDV_20250704T061007_20250704T061032_059930_0771C6",
          "S1A_IW_GRDH_1SDV_20250716T061007_20250716T061032_060105_0777CA",
          "S1C_IW_GRDH_1SDV_20250722T060915_20250722T060940_003329_006B4F",
          "S1A_IW_GRDH_1SDV_20250728T061006_20250728T061031_060280_077DCB"]
VAL_D110 = ["S1C_IW_GRDH_1SDV_20250705T060059_20250705T060124_003081_00641D",
            "S1A_IW_GRDH_1SDV_20250711T060222_20250711T060247_060032_077547",
            "S1C_IW_GRDH_1SDV_20250717T060100_20250717T060125_003256_006930"]
VAL_A103 = ["S1C_IW_GRDH_1SDV_20250704T180153_20250704T180218_003074_0063F0",
            "S1A_IW_GRDH_1SDV_20250710T180246_20250710T180311_060025_077506"]
SAR = {
    "sar-w1": CAM_A161[:4] + CAM_D139,
    "sar-c1": CAM_A161,
    "sar-w2": DAN_A160 + DAN_A58,
    "sar-c2": DAN_D138,
    "sar-w3": [VAL_D8[0], VAL_D8[1], VAL_D8[3]] + VAL_D110,
    "sar-w4": VAL_D8 + VAL_A103,
    "sar-c3": VAL_D8,
    "sar-c4": [VAL_D8[0], VAL_D8[1]] + VAL_D110,
}


def stack_entry(cache: Path, collection: str, item_id: str) -> dict:
    item = json.loads((cache / "stac" / collection / f"{item_id}.json").read_text(encoding="utf-8"))
    return {"id": item_id, "collection": collection, "datetime": item["properties"]["datetime"],
            "stac_item": f"cache/stac/{collection}/{item_id}.json"}


def derive_sar(cache: Path, out: Path) -> None:
    for cid, ids in SAR.items():
        entries = sorted((stack_entry(cache, "sentinel-1-grd", i) for i in ids), key=lambda e: e["datetime"])
        write_json(out / cid / "stack.json", {"product": "Sentinel-1 IW GRDH, VV+VH", "scenes": entries})


# ----------------------------------------------------------------- Sentinel-2 processing baseline
L2A, C1 = "sentinel-2-l2a", "sentinel-2-c1-l2a"
S2 = {
    "s2-w1": [(L2A, "S2B_12TVR_20220110_0_L2A"), (L2A, "S2A_12TVR_20220204_0_L2A"), (L2A, "S2A_12TVR_20220214_0_L2A")],
    "s2-w2": [(L2A, "S2B_55HFB_20220104_0_L2A"), (L2A, "S2A_55HFB_20220109_0_L2A"),
              (L2A, "S2B_55HFB_20220203_0_L2A"), (L2A, "S2A_55HFB_20220208_0_L2A")],
    "s2-w3": [(L2A, "S2B_19LDC_20220101_0_L2A"), (L2A, "S2A_19LDC_20220205_0_L2A"), (L2A, "S2B_19LDC_20220220_0_L2A")],
    "s2-w4": [(C1, "S2A_T55HFB_20211220T000241_L2A"), (L2A, "S2B_55HFB_20220104_0_L2A"), (L2A, "S2A_55HFB_20220109_0_L2A")],
    "s2-c1": [(L2A, "S2A_12TVR_20220204_0_L2A"), (L2A, "S2A_12TVR_20220214_0_L2A"),
              (L2A, "S2B_12TVR_20220219_0_L2A"), (L2A, "S2A_12TVR_20220224_0_L2A")],
    "s2-c2": [(L2A, "S2A_55HFB_20211220_0_L2A"), (L2A, "S2A_55HFB_20211230_0_L2A"),
              (L2A, "S2B_55HFB_20220104_0_L2A"), (L2A, "S2A_55HFB_20220109_0_L2A")],
    "s2-c3": [(C1, "S2B_T55HFB_20211215T000603_L2A"), (C1, "S2A_T55HFB_20211220T000241_L2A"),
              (C1, "S2A_T55HFB_20211230T000242_L2A")],
    "s2-c4": [(L2A, "S2A_19LDC_20220205_0_L2A"), (L2A, "S2B_19LDC_20220210_0_L2A"), (L2A, "S2B_19LDC_20220220_0_L2A")],
}
S2_WRONG = {"s2-w1", "s2-w2", "s2-w3", "s2-w4"}


def s2_band(cache: Path, collection: str, item_id: str, band: str):
    item = json.loads((cache / "stac" / collection / f"{item_id}.json").read_text(encoding="utf-8"))
    rb = item["assets"][band]["raster:bands"][0]
    with rasterio.open(cache / "s2" / collection / f"{item_id}_{band}.tif") as src:
        return item, src.read(1), src.transform, src.crs, float(rb["scale"]), float(rb["offset"]), rb["nodata"]


def derive_s2(cache: Path, out: Path) -> None:
    for cid, members in S2.items():
        bands = [s2_band(cache, c, i, "red") for c, i in members]
        transforms = {tuple(b[2])[:6] for b in bands}
        assert len(transforms) == 1, cid
        newest = max(bands, key=lambda b: b[0]["properties"]["datetime"])
        layers = []
        for item, dn, _tr, _crs, scale, offset, nodata in bands:
            if cid in S2_WRONG:  # one conversion for the whole stack, read from the newest scene
                scale, offset = newest[4], newest[5]
            layers.append(np.where(dn == nodata, np.nan, dn * scale + offset))
        comp = np.nanmedian(np.stack(layers), axis=0)
        comp = np.where(np.isfinite(comp), comp, -9999.0).astype("float32")
        write_tif(out / cid / "red_median.tif", comp, bands[0][2], bands[0][3], -9999.0,
                  tags={"quantity": "surface reflectance", "band": "B04 (red)", "statistic": "median of the stack"},
                  description="B04 surface reflectance")
        entries = sorted((stack_entry(cache, c, i) for c, i in members), key=lambda e: e["datetime"])
        write_json(out / cid / "stack.json", {"product": "Sentinel-2 L2A, band B04", "scenes": entries})


# ----------------------------------------------------------------- plain outputs
def horn_slope_deg(z: np.ndarray, res: float) -> np.ndarray:
    p = np.pad(z, 1, mode="edge")
    a, b, c = p[:-2, :-2], p[:-2, 1:-1], p[:-2, 2:]
    d, f = p[1:-1, :-2], p[1:-1, 2:]
    g, h, i = p[2:, :-2], p[2:, 1:-1], p[2:, 2:]
    dzdx = ((c + 2 * f + i) - (a + 2 * d + g)) / (8 * res)
    dzdy = ((g + 2 * h + i) - (a + 2 * b + c)) / (8 * res)
    return np.degrees(np.arctan(np.hypot(dzdx, dzdy)))


def derive_plain(cache: Path, out: Path) -> None:
    # plain-1: slope of the Elk Mountains DEM in UTM 13N.
    arr, tr, crs, _ = read_window(cache, "N39_W107")
    dem, dt = to_crs_grid(arr, tr, crs, "EPSG:32613", 30.0)
    valid = dem != -9999.0
    interior = valid & np.pad(valid, 1, constant_values=False)[:-2, 1:-1] & np.pad(valid, 1, constant_values=False)[2:, 1:-1] \
        & np.pad(valid, 1, constant_values=False)[1:-1, :-2] & np.pad(valid, 1, constant_values=False)[1:-1, 2:]
    interior = interior & np.pad(valid, 1, constant_values=False)[:-2, :-2] & np.pad(valid, 1, constant_values=False)[:-2, 2:] \
        & np.pad(valid, 1, constant_values=False)[2:, :-2] & np.pad(valid, 1, constant_values=False)[2:, 2:]
    slope = np.where(interior, horn_slope_deg(dem.astype("float64"), 30.0), -9999.0).astype("float32")
    write_tif(out / "plain-1" / "dem_utm13n.tif", dem, dt, "EPSG:32613", -9999.0, unit="metre", description="elevation")
    write_tif(out / "plain-1" / "slope_deg.tif", slope, dt, "EPSG:32613", -9999.0, unit="degree", description="slope")
    # plain-2: Gallatin County tracts extracted unchanged.
    meta, g, cols = tracts(cache, "30")
    idx = county_idx(cols, "031")
    write_vector(out / "plain-2" / "gallatin_tracts.gpkg", g[idx], subset_cols(cols, idx, TRACT_FIELDS),
                 meta["crs"], "Polygon", "tracts")
    # plain-3: NDVI of one Bozeman scene.
    item, red, rtr, rcrs, rs, ro, rnd = s2_band(cache, L2A, "S2A_12TVR_20220214_0_L2A", "red")
    _i, nir, _t, _c, ns, no, nnd = s2_band(cache, L2A, "S2A_12TVR_20220214_0_L2A", "nir")
    r = red * rs + ro
    n = nir * ns + no
    ok = (red != rnd) & (nir != nnd) & ((n + r) != 0)
    ndvi = np.where(ok, (n - r) / np.where(ok, n + r, 1.0), -9999.0).astype("float32")
    write_tif(out / "plain-3" / "ndvi.tif", ndvi, rtr, rcrs, -9999.0, description="NDVI")
    # plain-4: Bhutan population clip, values and metadata unchanged.
    with rasterio.open(cache / "worldpop" / "btn_ppp_2020_1km_Aggregated.tif") as src:
        win = rasterio.windows.Window(100, 50, 200, 100)
        write_tif(out / "plain-4" / "btn_pop_clip.tif", src.read(1, window=win), src.window_transform(win), src.crs,
                  src.nodata, tags=src.tags())


# ----------------------------------------------------------------- main
def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    cache, out = Path(argv[1]).resolve(), Path(argv[2]).resolve()
    if not (cache / "manifest.json").exists():
        print("no fetch cache at", cache)
        return 2
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    derive_bathymetry(cache, out)
    derive_mercator(cache, out)
    derive_crs(cache, out)
    derive_topology(cache, out)
    derive_leakage(cache, out)
    derive_mass(cache, out)
    derive_sar(cache, out)
    derive_s2(cache, out)
    derive_plain(cache, out)
    files = sorted(p for p in out.rglob("*") if p.is_file())
    listing = "".join(f"{p.relative_to(out).as_posix()} {hashlib.sha256(p.read_bytes()).hexdigest()}\n"
                      for p in files)
    write_text(out / "derived_manifest.txt", listing)
    print(f"derived files: {len(files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

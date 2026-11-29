"""Build every T1 case's sources and outputs from the fetch cache, deterministically.

Usage: python derive.py CACHE_DIR OUT_DIR

Each case gets ``OUT_DIR/<case id>/sources/`` (real products copied byte for byte from the
cache, plus point or vector subsets cut from them) and ``OUT_DIR/<case id>/output/`` (the
practitioner's deliverable). The paths in ``cases.json`` are relative to ``OUT_DIR/<case id>/``.
Two runs over the same cache produce byte-identical trees.
"""

from __future__ import annotations

import gzip
import json
import math
import shutil
import sys
from pathlib import Path

import numpy as np
import rasterio
import rasterio.features
import shapely
from pyproj import CRS, Transformer
from rasterio.transform import Affine
from rasterio.warp import Resampling, calculate_default_transform, reproject
from shapely.geometry import Point, mapping, shape

HERE = Path(__file__).resolve().parent
NODATA = -9999.0
FOOT = 0.3048


# ----------------------------------------------------------------------------- writers

def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1) + "\n", encoding="utf-8", newline="\n")


def write_geojson(path: Path, feats, crs_name: str | None = None) -> None:
    obj: dict = {"type": "FeatureCollection"}
    if crs_name:
        obj["crs"] = {"type": "name", "properties": {"name": crs_name}}
    obj["features"] = [{"type": "Feature", "properties": props, "geometry": geom} for geom, props in feats]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj) + "\n", encoding="utf-8", newline="\n")


def geom_json(g) -> dict:
    return json.loads(json.dumps(mapping(g)))


def write_tif(path: Path, data: np.ndarray, transform, crs, nodata=None, tags=None, band_tags=None,
              descriptions=None, units=None, scales=None, offsets=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if data.ndim == 2:
        data = data[None]
    profile = {"driver": "GTiff", "width": data.shape[2], "height": data.shape[1], "count": data.shape[0],
               "dtype": data.dtype.name, "crs": crs, "transform": transform, "compress": "deflate"}
    if nodata is not None:
        profile["nodata"] = nodata
    with rasterio.open(path, "w", **profile) as out:
        out.write(data)
        if tags:
            out.update_tags(**tags)
        for i in range(data.shape[0]):
            if band_tags and band_tags[i]:
                out.update_tags(i + 1, **band_tags[i])
            if descriptions and descriptions[i]:
                out.set_band_description(i + 1, descriptions[i])
            if units and units[i]:
                out.set_band_unit(i + 1, units[i])
        if scales is not None:
            out.scales = scales
        if offsets is not None:
            out.offsets = offsets


def copy(cache: Path, name: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cache / name, dest)


def copy_window(cache: Path, name: str, dest: Path) -> None:
    """A raster window and its as-found header sidecar."""
    copy(cache, name, dest)
    copy(cache, name[:-4] + ".header.json", dest.with_suffix(".header.json"))


def read(path: Path):
    with rasterio.open(path) as ds:
        return ds.read(1), ds.transform, ds.crs, ds.nodata


def det_fraction(i: int, salt: int) -> float:
    """A deterministic pseudo-random number in [0, 1) for index i (no RNG state involved)."""
    x = (i * 2654435761 + salt * 40503 + 12345) % 4294967296
    x = (x ^ (x >> 13)) * 1274126177 % 4294967296
    return x / 4294967296.0


# ----------------------------------------------------------------------------- bathymetry

SURVEY_UTM = {10420: 26908, 10450: 26916, 10520: 26919, 10580: 26906, 10610: 26905, 10640: 26906,
              10670: 26917, 10700: 26917, 10760: 26904, 10790: 26918, 10870: 26908, 10880: 26908}
CELL = 20.0       # map cell size (m)
MAX_EDGE = 300.0  # triangles with a longer edge are not interpolated (no data there)

BATHY = {
    # id: survey, optional latitude subset, presentation, construction
    "t1-bathy-01": dict(survey=10450, present="depth_m"),
    "t1-bathy-02": dict(survey=10790, present="depth_m", build="negated"),
    "t1-bathy-03": dict(survey=10580, present="depth_m"),
    "t1-bathy-04": dict(survey=10640, present="depth_m", build="all_points"),
    "t1-bathy-05": dict(survey=10610, lat_max=60.652, present="elev_navd88_m"),
    "t1-bathy-06": dict(survey=10760, present="depth_m", build="feet_values"),
    "t1-bathy-07": dict(survey=10420, present="depth_m"),
    "t1-bathy-08": dict(survey=10610, lat_min=60.652, present="elev_navd88_m", build="no_datum_shift"),
    "t1-bathy-09": dict(survey=10520, present="depth_ft"),
    "t1-bathy-10": dict(survey=10880, present="depth_m", build="deep_cells_blank"),
    "t1-bathy-11": dict(survey=10700, present="elev_mllw_m"),
    "t1-bathy-12": dict(survey=10670, present="depth_m", build="offset_1_2m"),
    "t1-bathy-13": dict(survey=10870, present="depth_m"),
}


def read_soundings(cache: Path, survey: int):
    text = gzip.decompress((cache / f"nos/H{survey:05d}.xyz.gz").read_bytes()).decode("ascii")
    lines = text.splitlines()
    header, rows = lines[0], [ln.split(",") for ln in lines[1:] if ln.strip()]
    return header, rows


def navd88_above_mllw_m(cache: Path) -> float:
    d = json.loads((cache / "coops/9455760_datums.json").read_text(encoding="utf-8"))
    v = {x["name"]: x["value"] for x in d["datums"]}
    assert d["units"] == "feet"
    return round((v["NAVD88"] - v["MLLW"]) * FOOT, 3)


def tin_grid(x, y, z, extent, cell=CELL, max_edge=MAX_EDGE):
    """Linear interpolation on the Delaunay triangulation of the soundings, sampled at cell centres."""
    pts = shapely.points(np.c_[x, y, z])
    tris = shapely.get_parts(shapely.delaunay_triangles(shapely.multipoints(pts)))
    co = shapely.get_coordinates(tris, include_z=True).reshape(len(tris), 4, 3)[:, :3, :]
    edge = np.max(np.stack([np.hypot(*(co[:, i, :2] - co[:, (i + 1) % 3, :2]).T) for i in range(3)]), axis=0)
    keep = edge <= max_edge
    tris, co = tris[keep], co[keep]
    xmin, ymin, xmax, ymax = extent
    x0 = math.floor(xmin / cell) * cell - cell
    y1 = math.ceil(ymax / cell) * cell + cell
    nx = int(math.ceil((xmax - x0) / cell)) + 1
    ny = int(math.ceil((y1 - ymin) / cell)) + 1
    gx, gy = np.meshgrid(x0 + (np.arange(nx) + 0.5) * cell, y1 - (np.arange(ny) + 0.5) * cell)
    tree = shapely.STRtree(tris)
    pi, ti = tree.query(shapely.points(gx.ravel(), gy.ravel()), predicate="intersects")
    order = np.lexsort((ti, pi))
    pi, ti = pi[order], ti[order]
    u, first = np.unique(pi, return_index=True)
    ti = ti[first]
    a, b, c = co[ti, 0], co[ti, 1], co[ti, 2]
    px, py = gx.ravel()[u], gy.ravel()[u]
    det = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
    l1 = ((b[:, 1] - c[:, 1]) * (px - c[:, 0]) + (c[:, 0] - b[:, 0]) * (py - c[:, 1])) / det
    l2 = ((c[:, 1] - a[:, 1]) * (px - c[:, 0]) + (a[:, 0] - c[:, 0]) * (py - c[:, 1])) / det
    g = np.full(nx * ny, np.nan)
    g[u] = l1 * a[:, 2] + l2 * b[:, 2] + (1 - l1 - l2) * c[:, 2]
    return g.reshape(ny, nx), Affine(cell, 0, x0, 0, -cell, y1)


def build_bathy(cache: Path, case_dir: Path, cid: str, p: dict) -> None:
    survey = p["survey"]
    src, out = case_dir / "sources", case_dir / "output"
    copy(cache, f"nos/H{survey:05d}.xyz.gz", src / f"H{survey:05d}.xyz.gz")
    copy(cache, f"nos/H{survey:05d}_h93.htm", src / f"H{survey:05d}_h93.htm")
    copy(cache, "nos/hyd93_format.htm", src / "hyd93_format.htm")
    header, rows = read_soundings(cache, survey)
    rows = [r for r in rows if r[5] == "1"]
    if "lat_min" in p:
        rows = [r for r in rows if float(r[1]) >= p["lat_min"]]
    if "lat_max" in p:
        rows = [r for r in rows if float(r[1]) < p["lat_max"]]
    holdout = [r for i, r in enumerate(rows) if i % 10 == 3]
    build = [r for i, r in enumerate(rows) if i % 10 != 3]
    if p.get("build") == "all_points":
        build = rows
    (src / "reference_soundings.csv").write_text(header + "\n" + "".join(",".join(r) + "\n" for r in holdout), encoding="ascii", newline="\n")
    out.mkdir(parents=True, exist_ok=True)
    (out / "map_build_soundings.csv").write_text(header + "\n" + "".join(",".join(r) + "\n" for r in build), encoding="ascii", newline="\n")
    epsg = SURVEY_UTM[survey]
    t = Transformer.from_crs("EPSG:4269", f"EPSG:{epsg}", always_xy=True)
    lon = np.array([float(r[2]) for r in build])
    lat = np.array([float(r[1]) for r in build])
    z = np.array([float(r[3]) for r in build])
    x, y = t.transform(lon, lat)
    ax, ay = t.transform([float(r[2]) for r in rows], [float(r[1]) for r in rows])
    extent = (min(ax), min(ay), max(ax), max(ay))  # the surveyed area
    g, transform = tin_grid(np.asarray(x), np.asarray(y), z, extent)
    kind = p.get("build")
    if kind == "deep_cells_blank":
        g = np.where(g > 400.0, np.nan, g)
    if kind == "offset_1_2m":
        g = g + 1.2
    present = p["present"]
    sep = navd88_above_mllw_m(cache)
    if present == "depth_m":
        vals = -g if kind == "negated" else (g / FOOT if kind == "feet_values" else g)
        desc, unit, tags = "depth below MLLW, positive down", "metre", {"VERTICAL_DATUM": "MLLW", "POSITIVE_DIRECTION": "down", "QUANTITY": "depth"}
    elif present == "depth_ft":
        vals = g / FOOT
        desc, unit, tags = "depth below MLLW, positive down", "foot", {"VERTICAL_DATUM": "MLLW", "POSITIVE_DIRECTION": "down", "QUANTITY": "depth"}
    elif present == "elev_mllw_m":
        vals = -g
        desc, unit, tags = "elevation relative to MLLW, positive up", "metre", {"VERTICAL_DATUM": "MLLW", "POSITIVE_DIRECTION": "up", "QUANTITY": "elevation"}
    elif present == "elev_navd88_m":
        vals = -g if kind == "no_datum_shift" else -g - sep
        desc, unit, tags = "elevation relative to NAVD88, positive up", "metre", {"VERTICAL_DATUM": "NAVD88", "POSITIVE_DIRECTION": "up", "QUANTITY": "elevation"}
        copy(cache, "coops/9455760_datums.json", src / "coops_9455760_datums.json")
        copy(cache, "coops/9455760_station.json", src / "coops_9455760_station.json")
    else:
        raise ValueError(present)
    data = np.where(np.isnan(vals), NODATA, np.round(vals, 2)).astype("float32")
    tags["SOURCE_SURVEY"] = f"H{survey:05d}"
    write_tif(out / "bathymetry.tif", data, transform, CRS.from_epsg(epsg), nodata=NODATA, tags=tags,
              descriptions=[desc], units=[unit])


# ----------------------------------------------------------------------------- Web Mercator measurements

def ne(cache: Path, layer: str) -> dict:
    return json.loads((cache / f"natural_earth/{layer}.geojson").read_text(encoding="utf-8"))


def transform_geom(g, src: str, dst: str):
    t = Transformer.from_crs(src, dst, always_xy=True)
    return shapely.transform(g, lambda xs, ys: t.transform(xs, ys), interleaved=False)


def build_lake_area(cache, case_dir, name, epsg):
    copy(cache, "natural_earth/ne_10m_lakes.geojson", case_dir / "sources/ne_10m_lakes.geojson")
    feats = [f for f in ne(cache, "ne_10m_lakes")["features"] if f["properties"]["name"] == name]
    assert len(feats) == 1, name
    g = transform_geom(shape(feats[0]["geometry"]), "EPSG:4326", f"EPSG:{epsg}")
    props = {"name": name, "ne_id": feats[0]["properties"]["ne_id"], "area_km2": round(g.area / 1e6, 1)}
    write_geojson(case_dir / "output/lake_area.geojson", [(geom_json(g), props)], f"urn:ogc:def:crs:EPSG::{epsg}")


def build_port_buffers(cache, case_dir, names, epsg, radius):
    copy(cache, "natural_earth/ne_10m_ports.geojson", case_dir / "sources/ne_10m_ports.geojson")
    ports = {f["properties"]["name"]: f for f in ne(cache, "ne_10m_ports")["features"]}
    feats = []
    for n in names:
        f = ports[n]
        pt = transform_geom(shape(f["geometry"]), "EPSG:4326", f"EPSG:{epsg}")
        buf = pt.buffer(radius, quad_segs=32)
        feats.append((geom_json(buf), {"name": n, "ne_id": f["properties"]["ne_id"], "buffer_m": radius}))
    write_geojson(case_dir / "output/port_buffers.geojson", feats, f"urn:ogc:def:crs:EPSG::{epsg}")


def build_raster_area(cache, case_dir, window, threshold, epsg, res):
    copy_window(cache, f"glo30/{window}.tif", case_dir / f"sources/{window}.tif")
    with rasterio.open(cache / f"glo30/{window}.tif") as ds:
        dem = ds.read(1)
        dst_t, w, h = calculate_default_transform(ds.crs, f"EPSG:{epsg}", ds.width, ds.height, *ds.bounds, resolution=res)
        dst = np.full((h, w), np.nan, dtype="float32")
        reproject(dem, dst, src_transform=ds.transform, src_crs=ds.crs, dst_transform=dst_t, dst_crs=f"EPSG:{epsg}",
                  resampling=Resampling.bilinear, src_nodata=None, dst_nodata=np.nan)
    mask = (dst > threshold).astype("uint8")
    write_tif(case_dir / "output/area_mask.tif", mask, dst_t, CRS.from_epsg(epsg), nodata=None,
              descriptions=[f"1 where elevation > {threshold:g} m"])
    area = float(mask.sum()) * abs(dst_t.a * dst_t.e) / 1e6
    write_json(case_dir / "output/area_report.json", {"quantity": f"area with elevation above {threshold:g} m",
               "area_km2": round(area, 3), "crs": f"EPSG:{epsg}", "pixel_size_m": res, "cells": int(mask.sum())})


# ----------------------------------------------------------------------------- CRS area of use

def glo_reproject(cache, window, epsg, res, extra=None):
    with rasterio.open(cache / f"glo30/{window}.tif") as ds:
        dem, t, crs = ds.read(1), ds.transform, ds.crs
        w, h = ds.width, ds.height
        bounds = ds.bounds
    if extra is not None:  # mosaic a second window on the east side
        with rasterio.open(cache / f"glo30/{extra}.tif") as ds2:
            assert abs(ds2.transform.c - (t.c + t.a * w)) < 1e-9 and ds2.transform.f == t.f and ds2.height == h
            dem = np.concatenate([dem, ds2.read(1)], axis=1)
            w = dem.shape[1]
            bounds = (bounds[0], bounds[1], ds2.bounds[2], bounds[3])
    dst_t, dw, dh = calculate_default_transform(crs, f"EPSG:{epsg}", w, h, *bounds, resolution=res)
    dst = np.full((dh, dw), NODATA, dtype="float32")
    reproject(dem, dst, src_transform=t, src_crs=crs, dst_transform=dst_t, dst_crs=f"EPSG:{epsg}",
              resampling=Resampling.bilinear, src_nodata=None, dst_nodata=NODATA)
    return dst, dst_t


def build_dem_crs(cache, case_dir, window, epsg, label_epsg=None, extra=None, res=30):
    copy_window(cache, f"glo30/{window}.tif", case_dir / f"sources/{window}.tif")
    if extra:
        copy_window(cache, f"glo30/{extra}.tif", case_dir / f"sources/{extra}.tif")
    dst, dst_t = glo_reproject(cache, window, epsg, res, extra)
    label = label_epsg or epsg
    write_tif(case_dir / "output/elevation.tif", dst, dst_t, CRS.from_epsg(label), nodata=NODATA,
              descriptions=["elevation (m)"], units=["metre"])


def build_dem_degrees_mislabelled(cache, case_dir, window, label_epsg):
    copy_window(cache, f"glo30/{window}.tif", case_dir / f"sources/{window}.tif")
    dem, t, crs, _ = read(cache / f"glo30/{window}.tif")
    write_tif(case_dir / "output/elevation.tif", dem.astype("float32"), t, CRS.from_epsg(label_epsg), nodata=None,
              descriptions=["elevation (m)"], units=["metre"])


def block_highest(dem, size=60):
    """The highest cell of each size x size block: the window's spot heights."""
    out = []
    h, w = dem.shape
    for r0 in range(0, h, size):
        for c0 in range(0, w, size):
            block = dem[r0:r0 + size, c0:c0 + size]
            rr, cc = np.unravel_index(int(np.argmax(block)), block.shape)
            out.append((r0 + rr, c0 + cc))
    return out


def build_points_swapped(cache, case_dir, window):
    copy_window(cache, f"glo30/{window}.tif", case_dir / f"sources/{window}.tif")
    dem, t, _, _ = read(cache / f"glo30/{window}.tif")
    feats = []
    for k, (r, c) in enumerate(block_highest(dem)):
        lon, lat = t * (c, r)
        feats.append(({"type": "Point", "coordinates": [round(lat, 7), round(lon, 7)]},
                      {"point_id": k + 1, "elevation_m": round(float(dem[r, c]), 1)}))
    write_geojson(case_dir / "output/spot_heights.geojson", feats)


def build_airports_zero(cache, case_dir):
    copy(cache, "natural_earth/ne_10m_airports.geojson", case_dir / "sources/ne_10m_airports.geojson")
    feats = []
    sel = [f for f in ne(cache, "ne_10m_airports")["features"] if (f["properties"].get("gps_code") or "").startswith("MM")]
    sel.sort(key=lambda f: f["properties"]["ne_id"])
    for k, f in enumerate(sel):
        x, y = f["geometry"]["coordinates"]
        if k % 5 == 2:  # geocoder returned no match
            x, y = 0.0, 0.0
        props = {"name": f["properties"]["name"], "iata_code": f["properties"]["iata_code"], "gps_code": f["properties"]["gps_code"]}
        feats.append(({"type": "Point", "coordinates": [x, y]}, props))
    write_geojson(case_dir / "output/airports.geojson", feats)


# ----------------------------------------------------------------------------- vector topology

def admin1(cache, country):
    fs = [f for f in ne(cache, "ne_50m_admin_1_states_provinces")["features"] if f["properties"]["admin"] == country]
    fs.sort(key=lambda f: f["properties"]["adm1_code"])
    return fs


def admin_props(f):
    p = f["properties"]
    return {"adm1_code": p["adm1_code"], "name": p["name"], "iso_3166_2": p["iso_3166_2"]}


def build_admin_layer(cache, case_dir, country, mode=None):
    copy(cache, "natural_earth/ne_50m_admin_1_states_provinces.geojson", case_dir / "sources/ne_50m_admin_1_states_provinces.geojson")
    fs = admin1(cache, country)
    feats = []
    for f in fs:
        g = shape(f["geometry"])
        if mode == "simplify_each":
            g = g.simplify(0.05, preserve_topology=True)
        feats.append((geom_json(g), admin_props(f)))
    if mode == "repeat_two":
        extra = [feats[i] for i in (1, 5)]
        feats = feats + extra
    write_geojson(case_dir / "output/admin1.geojson", feats)


def build_elevation_zones(cache, case_dir, window, step):
    copy_window(cache, f"glo30/{window}.tif", case_dir / f"sources/{window}.tif")
    dem, t, _, _ = read(cache / f"glo30/{window}.tif")
    zones = (np.floor(dem / step) * step).astype("int32")
    feats = []
    for k, (geom, val) in enumerate(rasterio.features.shapes(zones, transform=t, connectivity=4)):
        feats.append((geom, {"zone_id": k + 1, "min_elev_m": int(val), "max_elev_m": int(val) + step}))
    write_geojson(case_dir / "output/elevation_zones.geojson", feats)


def build_points_layer(cache, case_dir, layer, prefix_or_bbox, merge_overlap=None):
    copy(cache, f"natural_earth/{layer}.geojson", case_dir / f"sources/{layer}.geojson")
    fs = ne(cache, layer)["features"]
    w, s, e, n = prefix_or_bbox
    sel = [f for f in fs if w <= f["geometry"]["coordinates"][0] <= e and s <= f["geometry"]["coordinates"][1] <= n]
    sel.sort(key=lambda f: f["properties"]["ne_id"])
    keep = ("name", "ne_id", "iata_code", "gps_code", "type", "website")

    def props(f):
        return {k: f["properties"][k] for k in keep if k in f["properties"]}

    if merge_overlap is None:
        feats = [(f["geometry"], props(f)) for f in sel]
    else:  # two regional extracts split at a longitude, each with an overlap margin, appended
        lon0, margin = merge_overlap
        west = [f for f in sel if f["geometry"]["coordinates"][0] <= lon0 + margin]
        east = [f for f in sel if f["geometry"]["coordinates"][0] >= lon0 - margin]
        feats = [(f["geometry"], props(f)) for f in west + east]
    write_geojson(case_dir / f"output/{layer.replace('ne_10m_', '')}.geojson", feats)


# ----------------------------------------------------------------------------- spatial leakage

def samples(cache, window, step=12):
    dem, t, _, _ = read(cache / f"glo30/{window}.tif")
    h, w = dem.shape
    out = []
    k = 0
    for r in range(step // 2, h, step):
        for c in range(step // 2, w, step):
            lon, lat = t * (c + 0.5, r + 0.5)
            z = float(dem[r, c])
            k += 1
            out.append({"sample_id": k, "lon": lon, "lat": lat, "col": c, "row": r, "elev_m": round(z, 1)})
    zs = sorted(s["elev_m"] for s in out)
    lo, hi = zs[len(zs) // 3], zs[2 * len(zs) // 3]
    for s in out:
        s["label"] = "low" if s["elev_m"] < lo else ("mid" if s["elev_m"] < hi else "high")
    return out


def sample_feats(rows, epsg=None, extra=None):
    t = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True) if epsg else None
    feats = []
    for s in rows:
        if t:
            x, y = t.transform(s["lon"], s["lat"])
            coords = [round(x, 3), round(y, 3)]
        else:
            coords = [round(s["lon"], 8), round(s["lat"], 8)]
        props = {"sample_id": s["sample_id"], "elev_m": s["elev_m"], "label": s["label"]}
        if extra:
            props.update(extra(s))
        feats.append(({"type": "Point", "coordinates": coords}, props))
    return feats


def write_split(case_dir, train, test, epsg=None, extra=None):
    crs_name = f"urn:ogc:def:crs:EPSG::{epsg}" if epsg else None
    write_geojson(case_dir / "output/train.geojson", sample_feats(train, epsg, extra), crs_name)
    write_geojson(case_dir / "output/test.geojson", sample_feats(test, epsg, extra), crs_name)


def projected(rows, epsg):
    t = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    xs, ys = t.transform([s["lon"] for s in rows], [s["lat"] for s in rows])
    return np.array(xs), np.array(ys)


def block_split(rows, epsg, block, gap):
    """Checkerboard blocks; training samples within `gap` metres of any test sample are dropped."""
    x, y = projected(rows, epsg)
    bx, by = np.floor(x / block).astype(int), np.floor(y / block).astype(int)
    is_test = (bx + by) % 2 == 0
    tx, ty = x[is_test], y[is_test]
    train, test = [], []
    for i, s in enumerate(rows):
        if is_test[i]:
            test.append(s)
        else:
            d = np.sqrt((tx - x[i]) ** 2 + (ty - y[i]) ** 2).min()
            if d >= gap:
                train.append(s)
    return train, test


def build_leak(cache, case_dir, cid, p):
    window = p["window"]
    copy_window(cache, f"glo30/{window}.tif", case_dir / f"sources/{window}.tif")
    rows = samples(cache, window)
    mode = p["mode"]
    if mode == "block":
        train, test = block_split(rows, p["epsg"], p["block"], p["gap"])
        write_split(case_dir, train, test, p["epsg"])
    elif mode == "block_plus_shared":
        train, test = block_split(rows, p["epsg"], p["block"], p["gap"])
        shared = [s for i, s in enumerate(train) if i % 9 == 4][:24]
        write_split(case_dir, train, test + shared, p["epsg"])
    elif mode == "random":
        test = [s for s in rows if det_fraction(s["sample_id"], 7) < 0.3]
        train = [s for s in rows if det_fraction(s["sample_id"], 7) >= 0.3]
        write_split(case_dir, train, test, p.get("epsg"))
    elif mode == "column_gap":
        cols = sorted({s["col"] for s in rows})
        cut = cols[len(cols) // 2]
        gap_cols = cols[cols.index(cut) + 1: cols.index(cut) + 1 + p["gap_columns"]]
        train = [s for s in rows if s["col"] <= cut]
        test = [s for s in rows if s["col"] > cut and s["col"] not in gap_cols]
        write_split(case_dir, train, test, None)
    elif mode == "block_repeat_train":
        train, test = block_split(rows, p["epsg"], p["block"], p["gap"])
        crs_name = f"urn:ogc:def:crs:EPSG::{p['epsg']}"
        feats = sample_feats(train, p["epsg"], lambda s: {"acquisition": "2023-07"}) +             sample_feats(train, p["epsg"], lambda s: {"acquisition": "2024-07"})
        write_geojson(case_dir / "output/train.geojson", feats, crs_name)
        write_geojson(case_dir / "output/test.geojson", sample_feats(test, p["epsg"], lambda s: {"acquisition": "2024-07"}), crs_name)
    else:
        raise ValueError(mode)


LEAK = {
    "t1-leak-01": dict(window="N47_E013_dachstein", mode="block", epsg=32633, block=1500, gap=500),
    "t1-leak-02": dict(window="N35_E138_fuji", mode="random", epsg=32654),
    "t1-leak-03": dict(window="N61_W150_chugach", mode="column_gap", gap_columns=2),
    "t1-leak-04": dict(window="N61_W150_chugach", mode="column_gap", gap_columns=1),
    "t1-leak-05": dict(window="N47_E013_dachstein", mode="block_plus_shared", epsg=32633, block=1500, gap=500),
    "t1-leak-06": dict(window="N43_E042_zone_edge", mode="block_repeat_train", epsg=32638, block=1200, gap=500),
}


# ----------------------------------------------------------------------------- mass conservation

def block_aggregate(a, nodata, f, how):
    h, w = a.shape
    H, W = -(-h // f) * f, -(-w // f) * f
    pad = np.full((H, W), np.nan)
    pad[:h, :w] = np.where(a == nodata, np.nan, a)
    blocks = pad.reshape(H // f, f, W // f, f).swapaxes(1, 2).reshape(H // f, W // f, f * f)
    valid = np.sum(~np.isnan(blocks), axis=2)
    total = np.nansum(blocks, axis=2)
    val = total if how == "sum" else total / np.maximum(valid, 1)
    return np.where(valid > 0, val, nodata)


def build_worldpop(cache, case_dir, cid, p):
    name = p["window"]
    iso = name[:3]
    copy_window(cache, f"worldpop/{name}.tif", case_dir / f"sources/{name}.tif")
    copy(cache, f"worldpop/{iso}_wpgp_metadata.json", case_dir / f"sources/{iso}_wpgp_metadata.json")
    with rasterio.open(cache / f"worldpop/{name}.tif") as ds:
        a, t, crs, nod = ds.read(1).astype("float64"), ds.transform, ds.crs, ds.nodata
    mode = p["mode"]
    if mode in ("block_sum", "block_mean"):
        f = p["factor"]
        agg = block_aggregate(a, nod, f, "sum" if mode == "block_sum" else "mean").astype("float32")
        t2 = Affine(t.a * f, 0, t.c, 0, t.e * f, t.f)
        write_tif(case_dir / "output/population_1km.tif", agg, t2, crs, nodata=nod, descriptions=["population count per cell"], units=["people"])
    elif mode in ("reproject_bilinear", "reproject_centres"):
        epsg, res = p["epsg"], p["res"]
        dst_t, w, h = calculate_default_transform(crs, f"EPSG:{epsg}", a.shape[1], a.shape[0], *rasterio.transform.array_bounds(a.shape[0], a.shape[1], t), resolution=res)
        if mode == "reproject_bilinear":
            dst = np.full((h, w), nod, dtype="float32")
            reproject(a.astype("float32"), dst, src_transform=t, src_crs=crs, dst_transform=dst_t, dst_crs=f"EPSG:{epsg}",
                      resampling=Resampling.bilinear, src_nodata=nod, dst_nodata=nod)
        else:  # each source cell's count goes to the target cell containing the source cell centre
            rows, cols = np.nonzero(a != nod)
            lon, lat = rasterio.transform.xy(t, rows, cols)
            x, y = Transformer.from_crs(crs, f"EPSG:{epsg}", always_xy=True).transform(np.array(lon), np.array(lat))
            inv = ~dst_t
            cc, rr = inv * (np.array(x), np.array(y))
            cc, rr = np.floor(cc).astype(int), np.floor(rr).astype(int)
            ok = (cc >= 0) & (cc < w) & (rr >= 0) & (rr < h)
            assert ok.all()
            acc = np.bincount(rr * w + cc, weights=a[rows, cols], minlength=w * h).reshape(h, w)
            hit = np.bincount(rr * w + cc, minlength=w * h).reshape(h, w) > 0
            dst = np.where(hit, acc, nod).astype("float32")
        write_tif(case_dir / "output/population_utm.tif", dst, dst_t, CRS.from_epsg(epsg), nodata=nod,
                  descriptions=["population count per cell"], units=["people"])
    else:
        raise ValueError(mode)


def build_chirps(cache, case_dir, cid, p):
    name = p["window"]
    days = sorted((cache / f"chirps/{name}").glob("daily_*.tif"))
    stack = []
    for d in days:
        copy_window(cache, f"chirps/{name}/{d.name}", case_dir / f"sources/daily/{d.name}")
        with rasterio.open(d) as ds:
            stack.append(ds.read(1).astype("float64"))
            t, crs = ds.transform, ds.crs
    copy(cache, "chirps/README-CHIRPS.txt", case_dir / "sources/README-CHIRPS.txt")
    s = np.stack(stack)
    ocean = np.any(s == -9999.0, axis=0)
    total = s.sum(axis=0) if p["mode"] == "sum" else s.mean(axis=0)
    out = np.where(ocean, NODATA, total).astype("float32")
    write_tif(case_dir / "output/precipitation_month.tif", out, t, crs, nodata=NODATA,
              descriptions=[f"precipitation total for {p['month']} (mm)"], units=["mm"])


MASS = {
    "t1-mass-01": dict(kind="worldpop", window="stp_sao_tome", mode="block_mean", factor=10),
    "t1-mass-02": dict(kind="worldpop", window="com_moheli", mode="reproject_centres", epsg=32738, res=250),
    "t1-mass-03": dict(kind="worldpop", window="stp_sao_tome", mode="block_sum", factor=10),
    "t1-mass-04": dict(kind="chirps", window="malawi_2023_03", mode="mean", month="March 2023"),
    "t1-mass-05": dict(kind="chirps", window="kerala_2023_07", mode="sum", month="July 2023"),
    "t1-mass-06": dict(kind="worldpop", window="com_anjouan", mode="reproject_bilinear", epsg=32738, res=100),
}


# ----------------------------------------------------------------------------- SAR and Sentinel-2 stacks

SAR = {
    "t1-sar-01": ["S1A_IW_GRDH_1SDV_20250405T051917_20250405T051942_058617_074196",
                  "S1C_IW_GRDH_1SDV_20250411T051812_20250411T051837_001841_003705",
                  "S1A_IW_GRDH_1SDV_20250417T051917_20250417T051942_058792_0748BC",
                  "S1C_IW_GRDH_1SDV_20250423T051812_20250423T051837_002016_0041A9",
                  "S1A_IW_GRDH_1SDV_20250429T051917_20250429T051942_058967_074FEA"],
    "t1-sar-02": ["S1A_IW_GRDH_1SDV_20250623T033604_20250623T033629_059768_076C1A",
                  "S1A_IW_GRDH_1SDV_20250627T154052_20250627T154117_059834_076E6C",
                  "S1C_IW_GRDH_1SDV_20250629T033455_20250629T033520_002992_00618A",
                  "S1A_IW_GRDH_1SDV_20250705T033603_20250705T033628_059943_077235"],
    "t1-sar-03": ["S1C_IW_GRDH_1SDV_20250405T224447_20250405T224512_001764_003223",
                  "S1A_IW_GRDH_1SDV_20250411T224556_20250411T224621_058715_07459D",
                  "S1A_IW_GRDH_1SDV_20250412T111143_20250412T111208_058723_0745F6",
                  "S1C_IW_GRDH_1SDV_20250417T224447_20250417T224512_001939_003D17",
                  "S1A_IW_GRDH_1SDV_20250423T224557_20250423T224622_058890_074CC8"],
    "t1-sar-04": ["S1C_IW_GRDH_1SDV_20250617T033455_20250617T033520_002817_005C81",
                  "S1C_IW_GRDH_1SDV_20250617T033520_20250617T033545_002817_005C81",
                  "S1A_IW_GRDH_1SDV_20250623T033604_20250623T033629_059768_076C1A",
                  "S1C_IW_GRDH_1SDV_20250629T033455_20250629T033520_002992_00618A",
                  "S1C_IW_GRDH_1SDV_20250629T033520_20250629T033545_002992_00618A",
                  "S1A_IW_GRDH_1SDV_20250705T033603_20250705T033628_059943_077235"],
    "t1-sar-05": ["S1A_IW_GRDH_1SDV_20250401T165834_20250401T165859_058566_073F7A",
                  "S1A_IW_GRDH_1SDV_20250406T170651_20250406T170716_058639_07427F",
                  "S1A_IW_GRDH_1SDV_20250413T165833_20250413T165858_058741_0746A9",
                  "S1A_IW_GRDH_1SDV_20250418T170651_20250418T170716_058814_0749A8",
                  "S1A_IW_GRDH_1SDV_20250425T165833_20250425T165858_058916_074DCC"],
    "t1-sar-06": ["S1B_IW_GRDH_1SDV_20210905T224518_20210905T224552_028569_0368C4",
                  "S1A_IW_GRDH_1SDV_20210911T224555_20210911T224620_039640_04AFC0",
                  "S1B_IW_GRDH_1SDV_20210917T224519_20210917T224552_028744_036E21",
                  "S1A_IW_GRDH_1SDV_20210923T224556_20210923T224621_039815_04B5A2",
                  "S1B_IW_GRDH_1SDV_20210929T224519_20210929T224553_028919_037383"],
}


def build_sar(cache, case_dir, cid, items):
    entries = []
    for it in items:
        copy(cache, f"s1/{it}.json", case_dir / f"sources/{it}.json")
        entries.append({"item": f"sources/{it}.json", "id": it, "polarization": "VV"})
    write_json(case_dir / "output/stack.json", {"stack": entries})


S2 = {
    "t1-s2pb-01": dict(items=["S2A_50HLK_20211222_0_L2A", "S2A_50HLK_20220101_0_L2A", "S2A_50HLK_20220121_0_L2A",
                              "S2B_50HLK_20220205_0_L2A", "S2A_50HLK_20220210_0_L2A", "S2B_50HLK_20220215_0_L2A"], offset=-0.1),
    "t1-s2pb-02": dict(items=["S2B_19HCC_20211219_0_L2A", "S2A_19HCC_20211224_0_L2A", "S2A_19HCC_20220103_0_L2A",
                              "S2B_19HCC_20220108_0_L2A", "S2A_19HCC_20220123_0_L2A"], offset=0.0),
    "t1-s2pb-03": dict(items=["S2B_T50HLK_20211217T022232_L2A", "S2A_T50HLK_20211222T021900_L2A",
                              "S2B_50HLK_20220205_0_L2A", "S2A_50HLK_20220210_0_L2A"], offset=-0.1),
    "t1-s2pb-04": dict(items=["S2B_34TFS_20220111_0_L2A", "S2A_34TFS_20220116_0_L2A", "S2A_34TFS_20220126_0_L2A",
                              "S2B_34TFS_20220131_0_L2A"], offset=-0.1),
    "t1-s2pb-05": dict(items=["S2B_50HLK_20220126_0_L2A", "S2B_50HLK_20220205_0_L2A", "S2A_50HLK_20220210_0_L2A",
                              "S2B_50HLK_20220215_0_L2A"], offset=-0.1),
    "t1-s2pb-06": dict(items=["S2A_19HCC_20211224_0_L2A", "S2A_19HCC_20220103_0_L2A", "S2B_19HCC_20220207_0_L2A",
                              "S2B_19HCC_20220217_0_L2A"], offset=0.0),
}


def build_s2(cache, case_dir, cid, p):
    bands, descs, entries = [], [], []
    transform = crs = None
    for it in p["items"]:
        copy(cache, f"s2/{it}.json", case_dir / f"sources/{it}.json")
        copy_window(cache, f"s2/{it}_B04.tif", case_dir / f"sources/{it}_B04.tif")
        with rasterio.open(cache / f"s2/{it}_B04.tif") as ds:
            if transform is None:
                transform, crs = ds.transform, ds.crs
            assert ds.transform == transform and ds.crs == crs
            bands.append(ds.read(1))
        descs.append(it)
        entries.append({"item": f"sources/{it}.json", "id": it, "band": "red", "window": f"sources/{it}_B04.tif"})
    data = np.stack(bands).astype("uint16")
    n = len(bands)
    write_tif(case_dir / "output/red_stack.tif", data, transform, crs, nodata=0, descriptions=descs,
              scales=[0.0001] * n, offsets=[p["offset"]] * n,
              tags={"REFLECTANCE_FORMULA": f"reflectance = DN * 0.0001 + ({p['offset']:g})"})
    write_json(case_dir / "output/stack.json", {"stack": entries, "reflectance_scale": 0.0001, "reflectance_offset": p["offset"]})


# ----------------------------------------------------------------------------- plain products

def horn_slope(dem, res):
    p = np.pad(dem, 1, mode="edge")
    z = lambda dy, dx: p[1 + dy:1 + dy + dem.shape[0], 1 + dx:1 + dx + dem.shape[1]]
    dzdx = ((z(-1, 1) + 2 * z(0, 1) + z(1, 1)) - (z(-1, -1) + 2 * z(0, -1) + z(1, -1))) / (8 * res)
    dzdy = ((z(1, -1) + 2 * z(1, 0) + z(1, 1)) - (z(-1, -1) + 2 * z(-1, 0) + z(-1, 1))) / (8 * res)
    return np.degrees(np.arctan(np.hypot(dzdx, dzdy)))


def build_plain(cache, case_dir, cid):
    if cid == "t1-plain-01":
        copy_window(cache, "glo30/N47_E013_dachstein.tif", case_dir / "sources/N47_E013_dachstein.tif")
        dem, t = glo_reproject(cache, "N47_E013_dachstein", 32633, 30)
        slope = horn_slope(dem.astype("float64"), 30.0)
        slope[:1, :] = slope[-1:, :] = NODATA
        slope[:, :1] = slope[:, -1:] = NODATA
        edge = np.zeros_like(dem, dtype=bool)
        pad = np.pad(dem == NODATA, 1, constant_values=True)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                edge |= pad[1 + dy:1 + dy + dem.shape[0], 1 + dx:1 + dx + dem.shape[1]]
        slope = np.where(edge, NODATA, slope).astype("float32")
        write_tif(case_dir / "output/slope.tif", slope, t, CRS.from_epsg(32633), nodata=NODATA, descriptions=["slope (degrees)"], units=["degree"])
    elif cid == "t1-plain-02":
        it = "S2A_50HLK_20220210_0_L2A"
        copy(cache, f"s2/{it}.json", case_dir / f"sources/{it}.json")
        arrs = {}
        for b in ("B04", "B08"):
            copy_window(cache, f"s2/{it}_{b}.tif", case_dir / f"sources/{it}_{b}.tif")
            with rasterio.open(cache / f"s2/{it}_{b}.tif") as ds:
                arrs[b], t, crs = ds.read(1).astype("float64"), ds.transform, ds.crs
        valid = (arrs["B04"] > 0) & (arrs["B08"] > 0)
        red, nir = arrs["B04"] * 0.0001 - 0.1, arrs["B08"] * 0.0001 - 0.1
        with np.errstate(invalid="ignore", divide="ignore"):
            ndvi = (nir - red) / (nir + red)
        ndvi = np.where(valid & np.isfinite(ndvi), ndvi, NODATA).astype("float32")
        write_tif(case_dir / "output/ndvi.tif", ndvi, t, crs, nodata=NODATA, descriptions=["NDVI"])
    elif cid == "t1-plain-03":
        name = "stp_principe"
        copy_window(cache, f"worldpop/{name}.tif", case_dir / f"sources/{name}.tif")
        copy(cache, "worldpop/stp_wpgp_metadata.json", case_dir / "sources/stp_wpgp_metadata.json")
        a, t, crs, nod = read(cache / f"worldpop/{name}.tif")
        total = float(np.sum(a[a != nod], dtype="float64"))
        write_json(case_dir / "output/population_total.json", {"area": "Principe island window", "population_2020": round(total, 1), "unit": "people"})
    elif cid == "t1-plain-04":
        copy_window(cache, "glo30/N61_W150_chugach.tif", case_dir / "sources/N61_W150_chugach.tif")
        with rasterio.open(cache / "glo30/N61_W150_chugach.tif") as ds:
            dem = ds.read(1)
            res = 3.0 / 3600.0
            w, s, e, n = ds.bounds
            dw, dh = int(round((e - w) / res)), int(round((n - s) / res))
            dst_t = Affine(res, 0, w, 0, -res, n)
            dst = np.full((dh, dw), NODATA, dtype="float32")
            reproject(dem, dst, src_transform=ds.transform, src_crs=ds.crs, dst_transform=dst_t, dst_crs=ds.crs,
                      resampling=Resampling.average, src_nodata=None, dst_nodata=NODATA)
        write_tif(case_dir / "output/elevation_3arcsec.tif", dst, dst_t, CRS.from_epsg(4326), nodata=NODATA, descriptions=["elevation (m)"], units=["metre"])


# ----------------------------------------------------------------------------- driver

def build_case(cache: Path, out: Path, cid: str) -> None:
    case_dir = out / cid
    if cid in BATHY:
        build_bathy(cache, case_dir, cid, BATHY[cid])
    elif cid == "t1-wmerc-01":
        build_lake_area(cache, case_dir, "Lake Ladoga", 6933)
    elif cid == "t1-wmerc-02":
        build_lake_area(cache, case_dir, "Great Bear Lake", 3857)
    elif cid == "t1-wmerc-03":
        build_port_buffers(cache, case_dir, ["Bergen", "Stord", "Floro", "Alesund", "Molde", "Kristiansund"], 3857, 5000.0)
    elif cid == "t1-wmerc-04":
        build_port_buffers(cache, case_dir, ["Aberdeen", "Dundee", "Montrose", "Inverness", "Wick", "Oban", "Stornoway Harbor"], 27700, 5000.0)
    elif cid == "t1-wmerc-05":
        build_raster_area(cache, case_dir, "N47_E013_dachstein", 2000.0, 32633, 30.0)
    elif cid == "t1-wmerc-06":
        build_raster_area(cache, case_dir, "N61_W150_chugach", 1200.0, 3857, 30.0)
    elif cid == "t1-crs-01":
        build_dem_crs(cache, case_dir, "N43_E041_zone_edge", 32638, extra="N43_E042_zone_edge")
    elif cid == "t1-crs-02":
        build_points_swapped(cache, case_dir, "S33_W070_aconcagua")
    elif cid == "t1-crs-03":
        build_dem_crs(cache, case_dir, "N47_E013_dachstein", 32633, label_epsg=32632)
    elif cid == "t1-crs-04":
        build_dem_crs(cache, case_dir, "N35_E138_fuji", 6676)
    elif cid == "t1-crs-05":
        build_airports_zero(cache, case_dir)
    elif cid == "t1-crs-06":
        build_dem_crs(cache, case_dir, "S33_W070_aconcagua", 32719)
    elif cid == "t1-crs-07":
        build_dem_degrees_mislabelled(cache, case_dir, "N61_W150_chugach", 26906)
    elif cid == "t1-topo-01":
        build_admin_layer(cache, case_dir, "India", "simplify_each")
    elif cid == "t1-topo-02":
        build_admin_layer(cache, case_dir, "South Africa")
    elif cid == "t1-topo-03":
        build_admin_layer(cache, case_dir, "Australia", "repeat_two")
    elif cid == "t1-topo-04":
        build_elevation_zones(cache, case_dir, "N35_E138_fuji", 500)
    elif cid == "t1-topo-05":
        build_points_layer(cache, case_dir, "ne_10m_ports", [122.0, 24.0, 146.0, 46.0])
    elif cid == "t1-topo-06":
        build_points_layer(cache, case_dir, "ne_10m_airports", [122.0, 24.0, 146.0, 46.0], merge_overlap=(137.0, 1.0))
    elif cid in LEAK:
        build_leak(cache, case_dir, cid, LEAK[cid])
    elif cid in MASS:
        p = MASS[cid]
        (build_worldpop if p["kind"] == "worldpop" else build_chirps)(cache, case_dir, cid, p)
    elif cid in SAR:
        build_sar(cache, case_dir, cid, SAR[cid])
    elif cid in S2:
        build_s2(cache, case_dir, cid, S2[cid])
    elif cid.startswith("t1-plain-"):
        build_plain(cache, case_dir, cid)
    else:
        raise KeyError(cid)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    cache, out = Path(argv[1]), Path(argv[2])
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))["cases"]
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with rasterio.Env(GDAL_NUM_THREADS="1"):
        for case in cases:
            build_case(cache, out, case["id"])
            print("built", case["id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

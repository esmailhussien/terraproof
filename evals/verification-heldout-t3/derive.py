"""Build every T3 case's derived sources and outputs from the fetch cache, deterministically.

Usage:
    python derive.py --cache DIR --out DIR

Each case gets a directory `<out>/<case id>/` holding the files the practitioner delivered (and
any small derived inputs, such as check-sounding extracts or train/test sample files). Paths in
`cases.json` that start with `cache/` are relative to the fetch cache; all others are relative to
the case directory. Fetched files are never modified. Running this twice on the same cache gives
byte-identical output trees (see `tree_digest`).
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import sys
import zipfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import Affine
from rasterio.warp import Resampling, calculate_default_transform, reproject
from pyproj import CRS, Geod, Transformer

from shapely.geometry import LineString, MultiLineString, Polygon, MultiPolygon, mapping, shape
from shapely.ops import transform as shp_transform, unary_union

GEOD = Geod(ellps="WGS84")
NODATA_DEPTH = -9999.0

# ---------------------------------------------------------------------------------------------
# small deterministic writers


def _num(v, nd):
    if isinstance(v, (list, tuple)):
        return [_num(x, nd) for x in v]
    return round(float(v), nd)


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def geom_json(g, nd):
    m = mapping(g)

    def rnd(c):
        if isinstance(c, (list, tuple)) and c and isinstance(c[0], (int, float)):
            return [round(float(x), nd) for x in c]
        return [rnd(x) for x in c]
    return {"type": m["type"], "coordinates": rnd(m["coordinates"])}


def write_geojson(path: Path, features: list[dict], nd: int = 7, crs: str | None = None, name: str | None = None) -> None:
    fc = {"type": "FeatureCollection", "features": []}
    if name:
        fc["name"] = name
    if crs:
        fc["crs"] = {"type": "name", "properties": {"name": crs}}
    for f in features:
        fc["features"].append({"type": "Feature", "properties": f["properties"], "geometry": geom_json(f["geometry"], nd)})
    write_json(path, fc)


def write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8", newline="\n")


def write_tif(path: Path, arr: np.ndarray, transform, crs, nodata, tags: dict | None = None, unit: str | None = None,
              desc: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if arr.ndim == 2:
        arr = arr[None]
    prof = {"driver": "GTiff", "width": arr.shape[2], "height": arr.shape[1], "count": arr.shape[0],
            "dtype": arr.dtype.name, "crs": crs, "transform": transform, "nodata": nodata,
            "compress": "deflate", "tiled": False}
    with rasterio.open(path, "w", **prof) as dst:
        dst.write(arr)
        if tags:
            dst.update_tags(**tags)
        if unit:
            dst.set_band_unit(1, unit)
        if desc:
            dst.set_band_description(1, desc)


def hsel(key: str, mod: int) -> int:
    return int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % mod


# ---------------------------------------------------------------------------------------------
# Bathymetry

UTM10 = "EPSG:26910"  # NAD83 / UTM zone 10N, matching the surveys' NAD83 positions


def read_xyz(cache: Path, survey: str) -> list[dict]:
    with gzip.open(cache / "nos" / f"{survey}.xyz.gz", "rt", encoding="ascii") as fh:
        rows = [r for r in csv.DictReader(fh) if r["active"] == "1"]
    return rows


def split_rows(rows: list[dict]):
    check = [r for r in rows if hsel(f'{r["survey_id"]},{r["lat"]},{r["long"]}', 10) == 0]
    build = [r for r in rows if hsel(f'{r["survey_id"]},{r["lat"]},{r["long"]}', 10) != 0]
    return build, check


def rows_xy(rows):
    lon = np.array([float(r["long"]) for r in rows])
    lat = np.array([float(r["lat"]) for r in rows])
    d = np.array([float(r["depth"]) for r in rows])
    x, y = Transformer.from_crs("EPSG:4269", UTM10, always_xy=True).transform(lon, lat)
    return np.asarray(x), np.asarray(y), d


def grid_depth(rows_all, rows_build, cell: float):
    xa, ya, _ = rows_xy(rows_all)
    x0 = math.floor(xa.min() / cell) * cell
    y1 = math.ceil(ya.max() / cell) * cell
    nx = int(math.ceil((xa.max() - x0) / cell)) + 1
    ny = int(math.ceil((y1 - ya.min()) / cell)) + 1
    x, y, d = rows_xy(rows_build)
    s = np.zeros((ny, nx))
    n = np.zeros((ny, nx))
    c = np.floor((x - x0) / cell).astype(int)
    r = np.floor((y1 - y) / cell).astype(int)
    ok = (c >= 0) & (c < nx) & (r >= 0) & (r < ny)
    np.add.at(s, (r[ok], c[ok]), d[ok])
    np.add.at(n, (r[ok], c[ok]), 1)
    g = np.where(n > 0, s / np.maximum(n, 1), np.nan)
    for _ in range(3):  # fill small gaps from at least three filled neighbours
        p = np.pad(g, 1, constant_values=np.nan)
        st = np.stack([p[i:i + ny, j:j + nx] for i in range(3) for j in range(3) if not (i == 1 and j == 1)])
        cnt = np.sum(~np.isnan(st), 0)
        m = np.nansum(st, 0) / np.maximum(cnt, 1)
        g = np.where(np.isnan(g) & (cnt >= 3), m, g)
    return g, Affine(cell, 0, x0, 0, -cell, y1)


def sounding_rows(rows):
    return [[r["survey_id"], r["lat"], r["long"], r["depth"]] for r in rows]


SOUNDING_HEADER = ["survey_id", "lat", "long", "depth"]

# id: survey, cell, transform kind, extra
BATHY = {
    "bathy-01": dict(survey="H11548", cell=40, mode="sign_flip"),
    "bathy-02": dict(survey="H12025", cell=40, mode="mllw_m"),
    "bathy-03": dict(survey="H11605", cell=40, mode="feet_labelled_m"),
    "bathy-04": dict(survey="H12216", cell=40, mode="feet"),
    "bathy-05": dict(survey="H12024", cell=40, mode="mlw_bias"),
    "bathy-06": dict(survey="H12024", cell=40, mode="navd88_up"),
    "bathy-07": dict(survey="H11190", cell=40, mode="navd88_up_wrong_sign"),
    "bathy-08": dict(survey="H11190", cell=40, mode="mllw_m"),
    "bathy-09": dict(survey="H11018", cell=50, mode="drop_deep", cut=200.0),
    "bathy-10": dict(survey="H11018", cell=50, mode="mllw_m"),
    "bathy-11": dict(survey="H11827", cell=40, mode="leak"),
    "bathy-12": dict(survey="H11548", cell=40, mode="drop_deep", cut=175.0),
}


def coops_offsets(cache: Path) -> dict:
    d = json.loads((cache / "coops" / "9447130_datums.json").read_bytes())
    v = {x["name"]: float(x["value"]) for x in d["datums"]}
    return {"navd88_minus_mllw": round(v["NAVD88"] - v["MLLW"], 3), "mlw_minus_mllw": round(v["MLW"] - v["MLLW"], 3)}


def build_bathy(cid: str, p: dict, cache: Path, out: Path) -> None:
    rows = read_xyz(cache, p["survey"])
    build, check = split_rows(rows)
    if p["mode"] == "leak":
        build = rows
    g, tr = grid_depth(rows, build, p["cell"])
    off = coops_offsets(cache)
    mode = p["mode"]
    datum, unit, positive = "MLLW", "metre", "down"
    if mode == "sign_flip":
        v = -g
    elif mode == "feet_labelled_m":
        v = g / 0.3048
    elif mode == "feet":
        v = g / 0.3048
        unit = "foot"
    elif mode == "mlw_bias":
        v = g - off["mlw_minus_mllw"]
    elif mode == "navd88_up":
        v = -g - off["navd88_minus_mllw"]
        datum, positive = "NAVD88", "up"
    elif mode == "navd88_up_wrong_sign":
        v = -g + off["navd88_minus_mllw"]
        datum, positive = "NAVD88", "up"
    elif mode == "drop_deep":
        v = np.where(g > p["cut"], np.nan, g)
    else:
        v = g
    arr = np.where(np.isnan(v), NODATA_DEPTH, np.round(v, 3)).astype("float32")
    word = "depth" if positive == "down" else "elevation"
    tags = {"VERTICAL_DATUM": datum, "VERTICAL_UNIT": unit, "POSITIVE_DIRECTION": positive,
            "QUANTITY": word, "SOURCE_SURVEY": p["survey"], "GRID_METHOD": f"cell mean of build soundings, {p['cell']} m cells, 3-pass neighbour fill"}
    write_tif(out / cid / "map.tif", arr, tr, UTM10, NODATA_DEPTH, tags, unit, f"{word} ({unit}, {datum}, positive {positive})")
    write_csv(out / cid / "build_soundings.csv", SOUNDING_HEADER, sounding_rows(build))
    write_csv(out / cid / "check_soundings.csv", SOUNDING_HEADER, sounding_rows(check))


# ---------------------------------------------------------------------------------------------
# GLO-30 helpers


def read_window(cache: Path, name: str):
    with rasterio.open(cache / "glo30" / f"{name}.tif") as s:
        return s.read(1), s.transform, s.crs


def merge_keahole(cache: Path):
    a, ta, crs = read_window(cache, "glo30_keahole_w")
    b, tb, _ = read_window(cache, "glo30_keahole_e")
    assert a.shape[0] == b.shape[0] and abs(ta.f - tb.f) < 1e-9
    return np.concatenate([a, b], axis=1), ta, crs


def warp_to(arr, tr, src_crs, dst_crs, res):
    h, w = arr.shape
    left, top = tr.c, tr.f
    right, bottom = left + tr.a * w, top + tr.e * h
    dtr, dw, dh = calculate_default_transform(src_crs, dst_crs, w, h, left, bottom, right, top, resolution=res)
    # snap the destination grid to whole multiples of the resolution
    x0 = math.floor(dtr.c / res) * res
    y0 = math.ceil(dtr.f / res) * res
    dtr = Affine(res, 0, x0, 0, -res, y0)
    dst = np.full((dh + 1, dw + 1), -32767.0, dtype="float32")
    reproject(arr.astype("float32"), dst, src_transform=tr, src_crs=src_crs, dst_transform=dtr, dst_crs=dst_crs,
              resampling=Resampling.bilinear, src_nodata=None, dst_nodata=-32767.0)
    return dst, dtr


DEM_TAGS = {"VERTICAL_DATUM": "EGM2008", "VERTICAL_UNIT": "metre", "SOURCE": "Copernicus DEM GLO-30"}


def build_crs(cid: str, cache: Path, out: Path) -> None:
    d = out / cid
    if cid == "crs-01":  # Peru populated places, GeoJSON
        places = json.loads((cache / "ne" / "ne_10m_populated_places_simple.geojson").read_bytes())
        feats = []
        for f in places["features"]:
            p = f["properties"]
            if p.get("adm0_a3") == "PER":
                lon, lat = f["geometry"]["coordinates"][:2]
                feats.append({"properties": {"name": p["name"], "pop_max": p.get("pop_max")},
                              "geometry": shape({"type": "Point", "coordinates": [lat, lon]})})
        feats.sort(key=lambda f: f["properties"]["name"])
        write_geojson(d / "peru_places.geojson", feats, 6, "urn:ogc:def:crs:OGC:1.3:CRS84", "peru_places")
    elif cid == "crs-02":  # Etna DEM, wrong zone
        a, tr, crs = read_window(cache, "glo30_etna")
        dst, dtr = warp_to(a, tr, crs, "EPSG:32634", 30.0)
        write_tif(d / "etna_dem_utm.tif", dst, dtr, "EPSG:32633", -32767.0, DEM_TAGS, "metre")
    elif cid == "crs-03":  # Everest DEM written without its geotransform
        a, tr, crs = read_window(cache, "glo30_everest")
        dst, dtr = warp_to(a, tr, crs, "EPSG:32645", 30.0)
        write_tif(d / "everest_dem_utm.tif", dst, Affine(1, 0, 0, 0, -1, 0), "EPSG:32645", -32767.0, DEM_TAGS, "metre")
    elif cid == "crs-04":  # Kibo DEM in degrees labelled UTM 37S
        a, tr, crs = read_window(cache, "glo30_kibo")
        write_tif(d / "kibo_dem_utm37s.tif", a.astype("float32"), tr, "EPSG:32737", -32767.0, DEM_TAGS, "metre")
    elif cid == "crs-05":  # Keahole Point DEM in UTM 5N, partly west of 156 W
        a, tr, crs = merge_keahole(cache)
        dst, dtr = warp_to(a, tr, crs, "EPSG:32605", 30.0)
        write_tif(d / "keahole_dem_utm5n.tif", dst, dtr, "EPSG:32605", -32767.0, DEM_TAGS, "metre")
    elif cid == "crs-06":  # Kibo DEM in UTM 37S, correct
        a, tr, crs = read_window(cache, "glo30_kibo")
        dst, dtr = warp_to(a, tr, crs, "EPSG:32737", 30.0)
        write_tif(d / "kibo_dem_utm37s.tif", dst, dtr, "EPSG:32737", -32767.0, DEM_TAGS, "metre")
    elif cid == "crs-07":  # Chukotka places across the antimeridian
        places = json.loads((cache / "ne" / "ne_10m_populated_places_simple.geojson").read_bytes())
        feats = []
        for f in places["features"]:
            p = f["properties"]
            if p.get("adm0_a3") == "RUS" and p.get("adm1name") == "Chukchi Autonomous Okrug":
                lon, lat = f["geometry"]["coordinates"][:2]
                feats.append({"properties": {"name": p["name"], "pop_max": p.get("pop_max")},
                              "geometry": shape({"type": "Point", "coordinates": [lon, lat]})})
        feats.sort(key=lambda f: f["properties"]["name"])
        write_geojson(d / "chukotka_places.geojson", feats, 6, "urn:ogc:def:crs:OGC:1.3:CRS84", "chukotka_places")
    elif cid == "crs-08":  # Aoraki DEM in NZTM2000
        a, tr, crs = read_window(cache, "glo30_aoraki")
        dst, dtr = warp_to(a, tr, crs, "EPSG:2193", 30.0)
        write_tif(d / "aoraki_dem_nztm.tif", dst, dtr, "EPSG:2193", -32767.0, DEM_TAGS, "metre")


# ---------------------------------------------------------------------------------------------
# Mass conservation (WorldPop 2020 people per 100 m cell)

WP_NODATA = -99999.0


def read_wp(cache: Path, iso: str):
    with rasterio.open(cache / "worldpop" / f"{iso.lower()}_ppp_2020.tif") as s:
        a = s.read(1).astype("float64")
        return np.where(a == s.nodata, np.nan, a), s.transform, s.crs


def block(a, k, how):
    h, w = a.shape
    H, W = -(-h // k) * k, -(-w // k) * k
    p = np.full((H, W), np.nan)
    p[:h, :w] = a
    b = p.reshape(H // k, k, W // k, k)
    allnan = np.all(np.isnan(b), axis=(1, 3))
    with np.errstate(invalid="ignore"):
        if how == "mean":
            cnt = np.sum(~np.isnan(b), axis=(1, 3))
            v = np.nansum(b, axis=(1, 3)) / np.maximum(cnt, 1)
        else:
            v = np.nansum(b, axis=(1, 3))
    return np.where(allnan, np.nan, v)


def wp_out(a):
    return np.where(np.isnan(a), WP_NODATA, a).astype("float32")


WP_TAGS = {"QUANTITY": "population count", "UNITS": "people per cell", "SOURCE": "WorldPop 2020 unconstrained (ppp)"}


def build_mass(cid: str, cache: Path, out: Path) -> None:
    d = out / cid
    if cid in ("mass-01", "mass-02"):
        iso, how = ("AND", "mean") if cid == "mass-01" else ("BRB", "sum")
        a, tr, crs = read_wp(cache, iso)
        v = block(a, 10, how)
        write_tif(d / f"{iso.lower()}_pop_1km.tif", wp_out(v), tr * Affine.scale(10), crs, WP_NODATA, WP_TAGS, "people")
    elif cid in ("mass-03", "mass-04"):
        if cid == "mass-03":
            iso, dst_crs, res, rs = "SGP", "EPSG:3414", 250.0, Resampling.bilinear
        else:
            iso, dst_crs, res, rs = "ABW", "EPSG:32619", 100.0, Resampling.sum
        a, tr, crs = read_wp(cache, iso)
        h, w = a.shape
        left, top = tr.c, tr.f
        right, bottom = left + tr.a * w, top + tr.e * h
        dtr, dw, dh = calculate_default_transform(crs, dst_crs, w, h, left, bottom, right, top, resolution=res)
        dtr = Affine(res, 0, math.floor(dtr.c / res) * res, 0, -res, math.ceil(dtr.f / res) * res)
        dst = np.full((dh + 1, dw + 1), WP_NODATA, dtype="float32")
        reproject(np.where(np.isnan(a), WP_NODATA, a).astype("float32"), dst, src_transform=tr, src_crs=crs, dst_transform=dtr,
                  dst_crs=dst_crs, resampling=rs, src_nodata=WP_NODATA, dst_nodata=WP_NODATA)
        write_tif(d / f"{iso.lower()}_pop_{int(res)}m.tif", dst, dtr, dst_crs, WP_NODATA, WP_TAGS, "people")
    elif cid in ("mass-05", "mass-06"):
        iso = "LIE" if cid == "mass-05" else "MLT"
        a, tr, crs = read_wp(cache, iso)
        v = np.repeat(np.repeat(a, 3, axis=0), 3, axis=1)
        if cid == "mass-06":
            v = v / 9.0
        write_tif(d / f"{iso.lower()}_pop_1arcsec.tif", wp_out(v), tr * Affine.scale(1 / 3), crs, WP_NODATA, WP_TAGS, "people")


# ---------------------------------------------------------------------------------------------
# Web Mercator measurements


def ne_river(cache: Path, name: str):
    d = json.loads((cache / "ne" / "ne_10m_rivers_lake_centerlines.geojson").read_bytes())
    parts = []
    for f in d["features"]:
        p = f["properties"]
        if p.get("name") == name and p.get("featurecla") == "River":
            g = shape(f["geometry"])
            parts.extend(list(g.geoms) if isinstance(g, MultiLineString) else [g])
    return MultiLineString(parts)


def read_layer(path: str):
    import pyogrio
    from shapely import from_wkb
    meta, _fids, geoms, fields = pyogrio.raw.read(path)
    cols = list(meta["fields"])
    recs = []
    for i, gb in enumerate(geoms):
        props = {}
        for j, c in enumerate(cols):
            v = fields[j][i]
            props[c] = v.item() if hasattr(v, "item") else v
        recs.append({"props": props, "geom": from_wkb(gb)})
    return recs, meta["crs"]


def counties(cache: Path):
    return read_layer("/vsizip/" + (cache / "tiger" / "cb_2023_us_county_20m.zip").as_posix())[0]


def to_crs(g, src, dst):
    t = Transformer.from_crs(src, dst, always_xy=True)
    return shp_transform(lambda x, y, z=None: t.transform(x, y), g)


def aeqd_for(g):
    c = g.centroid
    return CRS.from_proj4(f"+proj=aeqd +lat_0={c.y:.4f} +lon_0={c.x:.4f} +datum=WGS84 +units=m +no_defs")


def build_wm(cid: str, cache: Path, out: Path) -> None:
    d = out / cid
    if cid in ("wm-01", "wm-02"):
        name = "Lena" if cid == "wm-01" else "Kolyma"
        g = ne_river(cache, name)
        write_geojson(d / f"{name.lower()}_centerline.geojson", [{"properties": {"name": name}, "geometry": g}], 6)
        if cid == "wm-01":
            km = to_crs(g, "EPSG:4326", "EPSG:3857").length / 1000.0
            res = {"river": name, "length_km": round(km, 1), "crs": "EPSG:3857", "method": "planar length of the centreline in EPSG:3857"}
        else:
            km = GEOD.geometry_length(g) / 1000.0
            res = {"river": name, "length_km": round(km, 1), "crs": "EPSG:4326", "method": "geodesic length on the WGS84 ellipsoid (pyproj Geod)"}
        write_json(d / "river_length.json", res)
    elif cid in ("wm-03", "wm-04"):
        geoid = "41025" if cid == "wm-03" else "41035"
        rec = [r for r in counties(cache) if r["props"]["GEOID"] == geoid][0]
        write_geojson(d / f"county_{geoid}.geojson", [{"properties": {"GEOID": geoid, "NAME": rec["props"]["NAME"]}, "geometry": rec["geom"]}], 7,
                      "urn:ogc:def:crs:EPSG::4269")
        pc = "EPSG:3857" if cid == "wm-03" else "EPSG:5070"
        a = to_crs(rec["geom"], "EPSG:4269", pc).area / 1e6
        write_json(d / "county_area.json", {"county": rec["props"]["NAME"], "GEOID": geoid, "area_km2": round(a, 1), "crs": pc})
    elif cid in ("wm-05", "wm-06"):
        name, bbox = ("Mackenzie", (-130.0, 65.5, -126.0, 67.5)) if cid == "wm-05" else ("Pechora", (52.0, 66.0, 56.0, 68.0))
        seg = ne_river(cache, name).intersection(Polygon.from_bounds(*bbox))
        write_geojson(d / f"{name.lower()}_segment.geojson", [{"properties": {"name": name}, "geometry": seg}], 6)
        pc = "EPSG:3857" if cid == "wm-05" else aeqd_for(seg)
        buf = to_crs(to_crs(seg, "EPSG:4326", pc).buffer(5000.0, quad_segs=8), pc, "EPSG:4326")
        label = pc if isinstance(pc, str) else pc.to_proj4()
        write_geojson(d / f"{name.lower()}_buffer_5km.geojson",
                      [{"properties": {"name": name, "buffer_m": 5000, "computed_in": label}, "geometry": buf}], 6)


# ---------------------------------------------------------------------------------------------
# Vector topology

FOUR_CORNERS = ["04001", "08083", "35045", "49037"]


def tracts(cache: Path, vintage: str):
    name = "cb_2023_41_tract_500k.zip" if vintage == "2023" else "cb_2019_41_tract_500k.zip"
    return read_layer("/vsizip/" + (cache / "tiger" / name).as_posix())[0]


def feat(r, extra=None):
    p = {"GEOID": r["props"]["GEOID"], "NAME": r["props"]["NAME"]}
    if extra:
        p.update(extra)
    return {"properties": p, "geometry": r["geom"]}


def build_topo(cid: str, cache: Path, out: Path) -> None:
    d = out / cid
    crs = "urn:ogc:def:crs:EPSG::4269"
    if cid in ("topo-01", "topo-02", "topo-03"):
        cs = counties(cache)
        ut = sorted([r for r in cs if r["props"]["STATEFP"] == "49"], key=lambda r: r["props"]["GEOID"])
        fc = sorted([r for r in cs if r["props"]["GEOID"] in FOUR_CORNERS], key=lambda r: r["props"]["GEOID"])
        if cid == "topo-01":
            write_geojson(d / "utah_and_four_corners_counties.geojson", [feat(r, {"STATE": r["props"]["STUSPS"]}) for r in ut + fc], 7, crs)
        elif cid == "topo-02":
            write_geojson(d / "utah_counties.geojson", [feat(r, {"STATE": r["props"]["STUSPS"]}) for r in ut], 7, crs)
        else:
            write_geojson(d / "four_corners_counties.geojson", [feat(r, {"STATE": r["props"]["STUSPS"]}) for r in fc], 7, crs)
    elif cid in ("topo-04", "topo-06"):
        new = sorted([r for r in tracts(cache, "2023") if r["props"]["COUNTYFP"] == "051"], key=lambda r: r["props"]["GEOID"])
        if cid == "topo-06":
            fs = [feat(r, {"VINTAGE": "2020"}) for r in new]
        else:
            old = sorted([r for r in tracts(cache, "2019") if r["props"]["COUNTYFP"] == "051"], key=lambda r: r["props"]["GEOID"])
            fs = [feat(r, {"VINTAGE": "2020"}) for r in new if r["geom"].centroid.x <= -122.62]
            fs += [feat(r, {"VINTAGE": "2010"}) for r in old if r["geom"].centroid.x > -122.62]
        write_geojson(d / "multnomah_tracts.geojson", fs, 7, crs)
    elif cid == "topo-05":
        lane = sorted([r for r in tracts(cache, "2023") if r["props"]["COUNTYFP"] == "039"], key=lambda r: r["props"]["GEOID"])
        fs = []
        for r in lane:
            g = to_crs(to_crs(r["geom"], "EPSG:4269", "EPSG:5070").buffer(25.0, quad_segs=4), "EPSG:5070", "EPSG:4269")
            fs.append({"properties": {"GEOID": r["props"]["GEOID"], "NAME": r["props"]["NAME"]}, "geometry": g})
        write_geojson(d / "lane_tracts.geojson", fs, 7, crs)


# ---------------------------------------------------------------------------------------------
# Spatial leakage

SAMPLE_HEADER_LL = ["sample_id", "lon", "lat", "value"]


def dem_samples(cache: Path, name: str, stride: int):
    a, tr, _ = read_window(cache, name)
    out = []
    for r in range(stride // 2, a.shape[0], stride):
        for c in range(stride // 2, a.shape[1], stride):
            lon, lat = tr * (c + 0.5, r + 0.5)
            out.append((f"{name[6:]}-{r:03d}-{c:03d}", lon, lat, float(a[r, c])))
    return out


def ll_rows(samples, nd=2):
    return [[s[0], f"{s[1]:.6f}", f"{s[2]:.6f}", f"{s[3]:.{nd}f}"] for s in samples]


def build_leak(cid: str, cache: Path, out: Path) -> None:
    d = out / cid
    if cid in ("leak-01", "leak-02"):
        s = dem_samples(cache, "glo30_aoraki", 6)
        if cid == "leak-01":
            tr_, te = [x for x in s if hsel(x[0], 5) != 0], [x for x in s if hsel(x[0], 5) == 0]
        else:
            tr_, te = [x for x in s if x[1] < 170.1365], [x for x in s if x[1] > 170.1445]
        write_csv(d / "train.csv", SAMPLE_HEADER_LL, ll_rows(tr_))
        write_csv(d / "test.csv", SAMPLE_HEADER_LL, ll_rows(te))
    elif cid in ("leak-03", "leak-04"):
        a, tr, _ = read_wp(cache, "MLT")
        s = []
        for r in range(1, a.shape[0], 3):
            for c in range(1, a.shape[1], 3):
                if not np.isnan(a[r, c]) and a[r, c] > 0:
                    lon, lat = tr * (c + 0.5, r + 0.5)
                    s.append((f"mlt-{r:03d}-{c:03d}", lon, lat, float(a[r, c])))
        if cid == "leak-03":
            tr_ = [x for x in s if hsel(x[0], 5) != 0]
            te = [x for x in s if hsel(x[0], 5) == 0]
            dup = [x for x in tr_ if hsel("dup:" + x[0], 40) == 0][:25]
            te = te + [(x[0].replace("mlt-", "mlt-t-"), x[1], x[2], x[3]) for x in dup]
        else:
            gozo = [x for x in s if x[2] > 36.0 and x[1] < 14.36 and not (x[1] > 14.31 and x[2] < 36.03)]
            malta = [x for x in s if x[2] < 35.99 or x[1] > 14.36]
            tr_, te = malta, gozo
        write_csv(d / "train.csv", SAMPLE_HEADER_LL, ll_rows(tr_, 3))
        write_csv(d / "test.csv", SAMPLE_HEADER_LL, ll_rows(te, 3))
    elif cid == "leak-05":
        s = dem_samples(cache, "glo30_everest", 4)
        t = Transformer.from_crs("EPSG:4326", "EPSG:32645", always_xy=True)
        tr_, te = [], []
        for x in s:
            e, n = t.transform(x[1], x[2])
            (tr_ if (int(e // 2000) + int(n // 2000)) % 2 == 0 else te).append(x)
        write_csv(d / "train.csv", SAMPLE_HEADER_LL, ll_rows(tr_))
        write_csv(d / "test.csv", SAMPLE_HEADER_LL, ll_rows(te))
    elif cid == "leak-06":
        s = dem_samples(cache, "glo30_etna", 4)
        t = Transformer.from_crs("EPSG:4326", "EPSG:32633", always_xy=True)
        xy = [(x[0], *t.transform(x[1], x[2]), x[3]) for x in s]
        xm = round(float(np.median([p[1] for p in xy])))
        tr_ = [p for p in xy if p[1] < xm - 525]
        te = [p for p in xy if p[1] > xm + 525]
        hdr = ["sample_id", "x", "y", "value"]
        write_csv(d / "train.csv", hdr, [[p[0], f"{p[1]:.2f}", f"{p[2]:.2f}", f"{p[3]:.2f}"] for p in tr_])
        write_csv(d / "test.csv", hdr, [[p[0], f"{p[1]:.2f}", f"{p[2]:.2f}", f"{p[3]:.2f}"] for p in te])


# ---------------------------------------------------------------------------------------------
# Sentinel-1 stacks

SAR = {
    "sar-01": ["S1C_IW_GRDH_1SDV_20250504T025759_20250504T025824_002175_0049F0",
               "S1A_IW_GRDH_1SDV_20250510T025916_20250510T025945_059126_075606",
               "S1C_IW_GRDH_1SDV_20250516T025759_20250516T025824_002350_004F4E",
               "S1A_IW_GRDH_1SDV_20250517T025050_20250517T025119_059228_075983",
               "S1A_IW_GRDH_1SDV_20250522T025915_20250522T025944_059301_075C15",
               "S1A_IW_GRDH_1SDV_20250529T025050_20250529T025119_059403_075F9E"],
    "sar-02": ["S1C_IW_GRDH_1SDV_20250504T025759_20250504T025824_002175_0049F0",
               "S1A_IW_GRDH_1SDV_20250510T025916_20250510T025945_059126_075606",
               "S1C_IW_GRDH_1SDV_20250516T025759_20250516T025824_002350_004F4E",
               "S1A_IW_GRDH_1SDV_20250522T025915_20250522T025944_059301_075C15",
               "S1C_IW_GRDH_1SDV_20250528T025801_20250528T025826_002525_005422",
               "S1A_IW_GRDH_1SDV_20250603T025915_20250603T025944_059476_076227"],
    "sar-03": ["S1C_IW_GRDH_1SDV_20250504T172219_20250504T172244_002184_004A3B",
               "S1A_IW_GRDH_1SDV_20250510T172343_20250510T172408_059135_07564A",
               "S1A_IW_GRDH_1SDV_20250514T054336_20250514T054401_059186_075813",
               "S1C_IW_GRDH_1SDV_20250516T172219_20250516T172244_002359_004F85",
               "S1A_IW_GRDH_1SDV_20250522T172342_20250522T172407_059310_075C59",
               "S1A_IW_GRDH_1SDV_20250526T054336_20250526T054401_059361_075E24"],
    "sar-04": ["S1C_IW_GRDH_1SDV_20250504T172219_20250504T172244_002184_004A3B",
               "S1C_IW_GRDH_1SDV_20250504T172244_20250504T172309_002184_004A3B",
               "S1A_IW_GRDH_1SDV_20250510T172343_20250510T172408_059135_07564A",
               "S1C_IW_GRDH_1SDV_20250516T172219_20250516T172244_002359_004F85",
               "S1C_IW_GRDH_1SDV_20250516T172244_20250516T172309_002359_004F85",
               "S1A_IW_GRDH_1SDV_20250522T172342_20250522T172407_059310_075C59"],
    "sar-05": ["S1A_IW_GRDH_1SDV_20250502T235650_20250502T235715_059022_07520A",
               "S1A_IW_GRDH_1SDV_20250505T121219_20250505T121244_059059_075384",
               "S1A_IW_GRDH_1SDV_20250514T235650_20250514T235715_059197_075872",
               "S1A_IW_GRDH_1SDV_20250517T121218_20250517T121243_059234_0759B6",
               "S1A_IW_GRDH_1SDV_20250526T235649_20250526T235714_059372_075E87"],
    "sar-06": ["S1A_IW_GRDH_1SDV_20250502T235650_20250502T235715_059022_07520A",
               "S1A_IW_GRDH_1SDV_20250514T235650_20250514T235715_059197_075872",
               "S1A_IW_GRDH_1SDV_20250526T235649_20250526T235714_059372_075E87",
               "S1A_IW_GRDH_1SDV_20250607T235649_20250607T235714_059547_07648A"],
    "sar-07": ["S1C_IW_GRDH_1SDV_20250504T170418_20250504T170443_002183_004A3A",
               "S1C_IW_GRDH_1SDV_20250511T165612_20250511T165637_002285_004D6E",
               "S1C_IW_GRDH_1SDV_20250516T170419_20250516T170444_002358_004F84",
               "S1C_IW_GRDH_1SDV_20250528T170421_20250528T170446_002533_00545B",
               "S1C_IW_GRDH_1SDV_20250604T165615_20250604T165640_002635_005747"],
    "sar-08": ["S1C_IW_GRDH_1SDV_20250504T170418_20250504T170443_002183_004A3A",
               "S1C_IW_GRDH_1SDV_20250516T170419_20250516T170444_002358_004F84",
               "S1C_IW_GRDH_1SDV_20250528T170421_20250528T170446_002533_00545B",
               "S1C_IW_GRDH_1SDV_20250609T170421_20250609T170446_002708_005968"],
}

SAR_PRODUCT = {
    "sar-01": "VV backscatter time series over the Volga delta, May 2025",
    "sar-02": "VV backscatter time series over the Volga delta, May-June 2025",
    "sar-03": "VV/VH flood-mapping stack over the eastern shore of Lake Geneva, May 2025",
    "sar-04": "VV/VH flood-mapping stack over the eastern shore of Lake Geneva, May 2025",
    "sar-05": "VV backscatter change stack over the Sundarbans, May 2025",
    "sar-06": "VV backscatter change stack over the Sundarbans, May-June 2025",
    "sar-07": "VV backscatter time series over the Okavango delta, May-June 2025",
    "sar-08": "VV backscatter time series over the Okavango delta, May-June 2025",
}


def build_sar(cid: str, cache: Path, out: Path) -> None:
    items = []
    for i in SAR[cid]:
        it = json.loads((cache / "stac" / "sentinel-1-grd" / f"{i}.json").read_bytes())
        items.append({"id": i, "datetime": it["properties"]["datetime"], "stac_item": f"cache/stac/sentinel-1-grd/{i}.json"})
    write_json(out / cid / "stack.json", {"product": SAR_PRODUCT[cid], "collection": "sentinel-1-grd", "items": items})


# ---------------------------------------------------------------------------------------------
# Sentinel-2 stacks

S2 = {
    "s2-01": ("sentinel-2-l2a", ["S2B_33UXP_20211029_0_L2A", "S2A_33UXP_20211106_0_L2A", "S2A_33UXP_20211123_0_L2A",
                                 "S2B_33UXP_20220209_0_L2A", "S2A_33UXP_20220214_0_L2A", "S2B_33UXP_20220216_0_L2A"], -0.1),
    "s2-02": ("sentinel-2-l2a", ["S2B_18TWL_20211223_0_L2A", "S2A_18TWL_20220107_0_L2A", "S2B_18TWL_20220122_0_L2A",
                                 "S2B_18TWL_20220201_0_L2A", "S2A_18TWL_20220206_0_L2A", "S2A_18TWL_20220209_0_L2A"], 0.0),
    "s2-03": ("sentinel-2-l2a", ["S2A_54SUE_20211113_0_L2A", "S2A_54SUE_20211203_0_L2A", "S2A_54SUE_20220102_0_L2A",
                                 "S2A_54SUE_20220201_0_L2A", "S2A_54SUE_20220211_0_L2A", "S2A_54SUE_20220221_0_L2A"], -0.1),
    "s2-04": ("sentinel-2-c1-l2a", ["S2B_T33UXP_20211029T095255_L2A", "S2A_T33UXP_20211106T100409_L2A",
                                    "S2A_T33UXP_20211123T095358_L2A", "S2B_T33UXP_20211218T095349_L2A",
                                    "S2B_T33UXP_20220321T100422_L2A"], -0.1),
    "s2-05": ("sentinel-2-l2a", ["S2A_18TWL_20211019_0_L2A", "S2A_18TWL_20211101_0_L2A", "S2A_18TWL_20211118_0_L2A",
                                 "S2B_18TWL_20211223_0_L2A", "S2A_18TWL_20220107_0_L2A", "S2B_18TWL_20220122_0_L2A"], 0.0),
    "s2-06": ("sentinel-2-l2a", ["S2A_54SUE_20220201_0_L2A", "S2B_54SUE_20220206_0_L2A", "S2A_54SUE_20220211_0_L2A",
                                 "S2B_54SUE_20220216_0_L2A", "S2A_54SUE_20220221_0_L2A"], -0.1),
}
S2_PRODUCT = {
    "s2-01": "winter NIR reflectance series over the Danube at Vienna",
    "s2-02": "winter NIR reflectance series over Upper New York Bay",
    "s2-03": "winter NIR reflectance series over Tokyo Bay",
    "s2-04": "winter NIR reflectance series over the Danube at Vienna",
    "s2-05": "autumn-winter NIR reflectance series over Upper New York Bay",
    "s2-06": "February NIR reflectance series over Tokyo Bay",
}


def build_s2(cid: str, cache: Path, out: Path) -> None:
    coll, ids, offset = S2[cid]
    scenes = []
    for i in ids:
        with rasterio.open(cache / "s2" / coll / f"{i}_nir_window.tif") as s:
            dn = s.read(1).astype("float64")
        v = dn[dn > 0] * 0.0001 + offset
        scenes.append({"id": i, "stac_item": f"cache/stac/{coll}/{i}.json", "nir_window": f"cache/s2/{coll}/{i}_nir_window.tif",
                       "median_nir_reflectance": round(float(np.median(v)), 4)})
    write_json(out / cid / "stack.json", {"product": S2_PRODUCT[cid], "collection": coll,
                                          "reflectance_formula": {"scale": 0.0001, "offset": offset, "applied_to": "every scene"},
                                          "scenes": scenes})


# ---------------------------------------------------------------------------------------------
# Plain outputs


def build_plain(cid: str, cache: Path, out: Path) -> None:
    d = out / cid
    if cid == "plain-01":
        a, tr, _ = read_window(cache, "glo30_etna")
        write_json(d / "elevation_summary.json", {"area": "western flank and summit of Mount Etna (GLO-30 window)",
                                                  "min_m": round(float(a.min()), 2), "max_m": round(float(a.max()), 2),
                                                  "mean_m": round(float(a.mean()), 2), "cells": int(a.size), "vertical_datum": "EGM2008"})
    elif cid == "plain-02":
        coll, i = "sentinel-2-c1-l2a", "S2A_T33UXP_20211106T100409_L2A"
        with rasterio.open(cache / "s2" / coll / f"{i}_red_ndvi_window.tif") as s:
            red = s.read(1).astype("float64"); tr = s.transform; crs = s.crs
        with rasterio.open(cache / "s2" / coll / f"{i}_nir_ndvi_window.tif") as s:
            nir = s.read(1).astype("float64")
        ok = (red > 0) & (nir > 0)
        r = red * 0.0001 - 0.1
        n = nir * 0.0001 - 0.1
        with np.errstate(invalid="ignore", divide="ignore"):
            ndvi = np.where(ok & ((n + r) != 0), (n - r) / (n + r), np.nan)
        write_tif(d / "ndvi.tif", np.where(np.isnan(ndvi), -9999.0, np.round(ndvi, 4)).astype("float32"), tr, crs, -9999.0,
                  {"QUANTITY": "NDVI", "FORMULA": "(NIR - RED) / (NIR + RED), reflectance = DN * 0.0001 - 0.1"}, None, "NDVI")
        write_json(d / "ndvi_summary.json", {"scene": i, "mean_ndvi": round(float(np.nanmean(ndvi)), 4), "valid_cells": int(np.sum(~np.isnan(ndvi)))})
    elif cid == "plain-03":
        a, tr, _ = read_window(cache, "glo30_kibo")
        r, c = np.unravel_index(int(np.argmax(a)), a.shape)
        lon, lat = tr * (c + 0.5, r + 0.5)
        write_json(d / "summit.json", {"summit_elevation_m": round(float(a[r, c]), 2), "lon": round(lon, 6), "lat": round(lat, 6),
                                       "vertical_datum": "EGM2008"})
    elif cid == "plain-04":
        a, _, _ = read_wp(cache, "SGP")
        write_json(d / "population_total.json", {"country": "Singapore", "year": 2020, "total_population": round(float(np.nansum(a)), 0)})


# ---------------------------------------------------------------------------------------------

ALL_IDS = (list(BATHY) + [f"crs-0{i}" for i in range(1, 9)] + [f"mass-0{i}" for i in range(1, 7)] + [f"wm-0{i}" for i in range(1, 7)]
           + [f"topo-0{i}" for i in range(1, 7)] + [f"leak-0{i}" for i in range(1, 7)] + list(SAR) + list(S2)
           + [f"plain-0{i}" for i in range(1, 5)])


def build_case(cid: str, cache: Path, out: Path) -> None:
    fam = cid.split("-")[0]
    if fam == "bathy":
        build_bathy(cid, BATHY[cid], cache, out)
    elif fam == "crs":
        build_crs(cid, cache, out)
    elif fam == "mass":
        build_mass(cid, cache, out)
    elif fam == "wm":
        build_wm(cid, cache, out)
    elif fam == "topo":
        build_topo(cid, cache, out)
    elif fam == "leak":
        build_leak(cid, cache, out)
    elif fam == "sar":
        build_sar(cid, cache, out)
    elif fam == "s2":
        build_s2(cid, cache, out)
    elif fam == "plain":
        build_plain(cid, cache, out)
    else:
        raise ValueError(cid)


def tree_digest(out: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(x for x in out.rglob("*") if x.is_file()):
        rel = p.relative_to(out).as_posix()
        if rel == "derive_digest.json":
            continue
        h.update(rel.encode() + b"\0" + hashlib.sha256(p.read_bytes()).hexdigest().encode() + b"\n")
    return h.hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args(argv)
    cache, out = Path(a.cache), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for cid in (a.only or ALL_IDS):
        build_case(cid, cache, out)
        print("built", cid, flush=True)
    dig = tree_digest(out)
    write_json(out / "derive_digest.json", {"tree_sha256": dig})
    print("tree sha256", dig)
    return 0


if __name__ == "__main__":
    sys.exit(main())

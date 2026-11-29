#!/usr/bin/env python3
"""Build every T0 case's derived sources and outputs from the fetch cache.

Usage: python derive.py CACHE_DIR OUT_DIR

Writes OUT_DIR/<case id>/... for every case in cases.json. The build is
deterministic: no clocks, no randomness other than SHA-256 of fixed strings,
sorted iteration everywhere, and fixed number formatting. Fetched sources are
never modified; derived source subsets (soundings split into training and check
sets, sample tables, vector extracts) keep the values of the source exactly.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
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

HERE = Path(__file__).resolve().parent
BUILDERS: dict = {}


def case(cid):
    def deco(fn):
        BUILDERS[cid] = fn
        return fn
    return deco


# --------------------------------------------------------------------------- io

def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def write_json(path: Path, obj) -> None:
    write_text(path, json.dumps(obj, indent=1, sort_keys=True, ensure_ascii=False) + "\n")


def write_csv(path: Path, header: list[str], rows) -> None:
    lines = [",".join(header)] + [",".join(r) for r in rows]
    write_text(path, "\n".join(lines) + "\n")


def write_tif(path: Path, arrays, crs, transform, nodata, dtype="float32", tags=None,
              band_tags=None, units=None, descriptions=None, scales=None, offsets=None) -> None:
    arrays = [np.asarray(a, dtype=dtype) for a in (arrays if isinstance(arrays, list) else [arrays])]
    path.parent.mkdir(parents=True, exist_ok=True)
    profile = {"driver": "GTiff", "width": arrays[0].shape[1], "height": arrays[0].shape[0],
               "count": len(arrays), "dtype": dtype, "crs": crs, "transform": transform,
               "nodata": nodata}
    with rasterio.open(path, "w", **profile) as dst:
        if tags:
            dst.update_tags(**tags)
        for i, a in enumerate(arrays, start=1):
            if band_tags:
                dst.update_tags(i, **band_tags)
            dst.write(a, i)
        if units:
            dst.units = units
        if descriptions:
            dst.descriptions = descriptions
        if scales:
            dst.scales = scales
        if offsets:
            dst.offsets = offsets


def fmt(v: float, nd: int) -> str:
    s = f"{v:.{nd}f}"
    return "0." + "0" * nd if s in ("-0." + "0" * nd,) else s


def hfrac(key: str) -> float:
    """Deterministic pseudo-uniform number in [0, 1) from a string."""
    return int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:12], 16) / float(16 ** 12)


def geojson(features, crs_name: str | None) -> dict:
    fc = {"type": "FeatureCollection", "features": features}
    if crs_name:
        fc["crs"] = {"type": "name", "properties": {"name": crs_name}}
    return fc


def geom_to_json(geom, nd: int) -> dict:
    g = shapely.transform(geom, lambda c: np.round(c, nd))
    return json.loads(shapely.to_geojson(g))


def tr(src, dst):
    return Transformer.from_crs(src, dst, always_xy=True)


def project_geom(geom, t: Transformer):
    return shapely.transform(geom, lambda c: np.column_stack(t.transform(c[:, 0], c[:, 1])))


# ------------------------------------------------------------------ source readers

def read_geodas(cache: Path, survey: str):
    text = gzip.open(cache / f"nos/{survey}.xyz.gz", "rt", encoding="utf-8").read()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    header, rows = lines[0], lines[1:]
    lat = np.array([float(r.split(",")[1]) for r in rows])
    lon = np.array([float(r.split(",")[2]) for r in rows])
    depth = np.array([float(r.split(",")[3]) for r in rows])
    return header, rows, lat, lon, depth


def coops_datum(cache: Path, station: str, name: str) -> float:
    d = json.loads((cache / f"coops/{station}_datums.json").read_bytes())
    for row in d["datums"]:
        if row["name"] == name:
            return float(row["value"])
    raise KeyError(name)


def read_counties(cache: Path, states: list[str]):
    from pyogrio.raw import read

    meta, _, wkb, fields = read("/vsizip/" + str(cache / "census/cb_2023_us_county_5m.zip")
                                + "/cb_2023_us_county_5m.shp")
    names = list(meta["fields"])
    col = {n: fields[names.index(n)] for n in names}
    geoms = shapely.from_wkb(wkb)
    out = []
    for i in range(len(geoms)):
        if col["STUSPS"][i] in states:
            out.append({"GEOID": str(col["GEOID"][i]), "NAME": str(col["NAME"][i]),
                        "NAMELSAD": str(col["NAMELSAD"][i]), "STUSPS": str(col["STUSPS"][i]),
                        "ALAND": int(col["ALAND"][i]), "AWATER": int(col["AWATER"][i]),
                        "geometry": geoms[i]})
    out.sort(key=lambda r: r["GEOID"])
    return out


def read_places(cache: Path, country: str):
    d = json.loads((cache / "naturalearth/ne_10m_populated_places_simple.geojson").read_bytes())
    fs = [f for f in d["features"] if f["properties"].get("adm0name") == country]
    fs.sort(key=lambda f: (f["properties"]["name"], f["properties"]["ne_id"]))
    return fs


def read_river(cache: Path, name: str):
    d = json.loads((cache / "naturalearth/ne_10m_rivers_lake_centerlines.geojson").read_bytes())
    parts = []
    for f in d["features"]:
        p = f["properties"]
        if p.get("name") == name and p.get("featurecla") == "River":
            g = shapely.geometry.shape(f["geometry"])
            parts.extend(list(g.geoms) if hasattr(g, "geoms") else [g])
    return shapely.MultiLineString(parts)


def read_raster(path: Path):
    with rasterio.open(path) as ds:
        return ds.read(1), ds.profile.copy(), ds.tags()


# ------------------------------------------------------------------- bathymetry

BATHY = {
    "H12100": {"epsg": 26918, "cell": 100.0},
    "H12047": {"epsg": 26904, "cell": 30.0},
    "H11952": {"epsg": 26910, "cell": 50.0},
    "H10950": {"epsg": 26908, "cell": 50.0},
}
NODATA_MAP = -9999.0


def split_soundings(rows):
    check = np.array([hfrac("t0-check|" + r) < 0.1 for r in rows])
    return check


def grid_depth(x, y, d, cell, bounds):
    x0, y0, x1, y1 = bounds
    nc = int(round((x1 - x0) / cell))
    nr = int(round((y1 - y0) / cell))
    ci = np.floor((x - x0) / cell).astype(int)
    ri = np.floor((y1 - y) / cell).astype(int)
    ok = (ci >= 0) & (ci < nc) & (ri >= 0) & (ri < nr)
    s = np.zeros((nr, nc))
    n = np.zeros((nr, nc))
    np.add.at(s, (ri[ok], ci[ok]), d[ok])
    np.add.at(n, (ri[ok], ci[ok]), 1)
    g = np.where(n > 0, s / np.maximum(n, 1), np.nan)
    for _ in range(3):  # fill small gaps from at least three filled neighbours
        p = np.pad(g, 1, constant_values=np.nan)
        st = np.stack([p[1 + a:nr + 1 + a, 1 + b:nc + 1 + b]
                       for a in (-1, 0, 1) for b in (-1, 0, 1) if (a, b) != (0, 0)])
        cnt = np.sum(~np.isnan(st), axis=0)
        mean = np.where(cnt > 0, np.nansum(st, axis=0) / np.maximum(cnt, 1), np.nan)
        g = np.where(np.isnan(g) & (cnt >= 3), mean, g)
    return g, Affine(cell, 0, x0, 0, -cell, y1)


def bathy_build(cache, out, survey, *, transform_values, tags, unit, description,
                include_check_in_map=False, mask_deeper_than=None):
    header, rows, lat, lon, depth = read_geodas(cache, survey)
    cfg = BATHY[survey]
    is_check = split_soundings(rows)
    t = tr(4269, cfg["epsg"])
    x, y = t.transform(lon, lat)
    cell = cfg["cell"]
    bounds = (math.floor(x.min() / cell) * cell - cell, math.floor(y.min() / cell) * cell - cell,
              math.ceil(x.max() / cell) * cell + cell, math.ceil(y.max() / cell) * cell + cell)
    use = np.ones(len(rows), bool) if include_check_in_map else ~is_check
    g, aff = grid_depth(x[use], y[use], depth[use], cell, bounds)
    if mask_deeper_than is not None:
        g = np.where(g > mask_deeper_than, np.nan, g)
    vals = transform_values(g)
    arr = np.where(np.isnan(g), NODATA_MAP, vals).astype("float32")
    write_tif(out / "map.tif", arr, CRS.from_epsg(cfg["epsg"]), aff, NODATA_MAP, tags=tags,
              units=[unit], descriptions=[description])
    write_text(out / "check_soundings.csv",
               "\n".join([header] + [r for r, c in zip(rows, is_check) if c]) + "\n")
    train_rows = rows if include_check_in_map else [r for r, c in zip(rows, is_check) if not c]
    write_text(out / "training_soundings.csv", "\n".join([header] + train_rows) + "\n")


def _tags(quantity, positive, datum, unit):
    return {"QUANTITY": quantity, "POSITIVE_DIRECTION": positive, "VERTICAL_DATUM": datum,
            "UNIT": unit, "HORIZONTAL_DATUM": "NAD83"}


@case("t0-bathy-01")
def _(cache, out):
    bathy_build(cache, out, "H12100", transform_values=lambda g: g,
                tags=_tags("depth", "down", "MLLW", "metre"), unit="metre", description="depth")


@case("t0-bathy-02")
def _(cache, out):
    bathy_build(cache, out, "H11952", transform_values=lambda g: -g,
                tags=_tags("depth", "down", "MLLW", "metre"), unit="metre", description="depth")


@case("t0-bathy-03")
def _(cache, out):
    bathy_build(cache, out, "H10950", transform_values=lambda g: g,
                tags=_tags("depth", "down", "MLLW", "metre"), unit="metre", description="depth")


@case("t0-bathy-04")
def _(cache, out):
    bathy_build(cache, out, "H12047", transform_values=lambda g: g / 0.3048,
                tags=_tags("depth", "down", "MLLW", "metre"), unit="metre", description="depth")


@case("t0-bathy-05")
def _(cache, out):
    mllw_minus_navd = coops_datum(cache, "8632200", "MLLW") - coops_datum(cache, "8632200", "NAVD88")
    bathy_build(cache, out, "H12100", transform_values=lambda g: -g + mllw_minus_navd,
                tags=_tags("elevation", "up", "NAVD88", "metre"), unit="metre",
                description="elevation")


@case("t0-bathy-06")
def _(cache, out):
    bathy_build(cache, out, "H10950", transform_values=lambda g: g,
                tags=_tags("depth", "down", "MLLW", "metre"), unit="metre", description="depth",
                mask_deeper_than=200.0)


@case("t0-bathy-07")
def _(cache, out):
    msl_minus_mllw = coops_datum(cache, "9412110", "MSL") - coops_datum(cache, "9412110", "MLLW")
    bathy_build(cache, out, "H11952", transform_values=lambda g: g - msl_minus_mllw,
                tags=_tags("depth", "down", "MLLW", "metre"), unit="metre", description="depth")


@case("t0-bathy-08")
def _(cache, out):
    bathy_build(cache, out, "H12047", transform_values=lambda g: g / 0.3048,
                tags=_tags("depth", "down", "MLLW", "international foot"), unit="ft",
                description="depth")


@case("t0-bathy-09")
def _(cache, out):
    bathy_build(cache, out, "H12047", transform_values=lambda g: g,
                tags=_tags("depth", "down", "MLLW", "metre"), unit="metre", description="depth",
                include_check_in_map=True)


@case("t0-bathy-10")
def _(cache, out):
    bathy_build(cache, out, "H11952", transform_values=lambda g: -g,
                tags=_tags("elevation", "up", "MLLW", "metre"), unit="metre",
                description="elevation")


@case("t0-bathy-11")
def _(cache, out):
    mllw_minus_navd = coops_datum(cache, "8632200", "MLLW") - coops_datum(cache, "8632200", "NAVD88")
    bathy_build(cache, out, "H12100", transform_values=lambda g: -g - mllw_minus_navd,
                tags=_tags("elevation", "up", "NAVD88", "metre"), unit="metre",
                description="elevation")


# ------------------------------------------------------------- web mercator

def county_area_table(out, counties, crs_epsg):
    t = tr(4269, crs_epsg)
    rows = []
    for c in counties:
        a = shapely.area(project_geom(c["geometry"], t)) / 1e6
        rows.append([c["GEOID"], c["NAME"].replace(",", " "), fmt(a, 3)])
    write_csv(out / "county_areas.csv", ["GEOID", "NAME", "area_km2"], rows)
    write_json(out / "county_areas.json", {"crs": f"EPSG:{crs_epsg}", "measure": "area",
                                          "unit": "km2", "features": "Minnesota counties"})


@case("t0-wm-01")
def _(cache, out):
    county_area_table(out, read_counties(cache, ["MN"]), 5070)


@case("t0-wm-02")
def _(cache, out):
    county_area_table(out, read_counties(cache, ["MN"]), 3857)


def river_output(out, cache, name, length_km, crs_label):
    line = read_river(cache, name)
    merc = project_geom(line, tr(4326, 3857))
    write_json(out / "river.geojson", geojson(
        [{"type": "Feature", "properties": {"name": name},
          "geometry": geom_to_json(merc, 2)}], "urn:ogc:def:crs:EPSG::3857"))
    write_json(out / "river_length.json", {"river": name, "length_km": round(length_km, 3),
                                           "length_computed_in": crs_label})


@case("t0-wm-03")
def _(cache, out):
    line = read_river(cache, "Glomma")
    merc = project_geom(line, tr(4326, 3857))
    river_output(out, cache, "Glomma", shapely.length(merc) / 1000.0, "EPSG:3857")


@case("t0-wm-04")
def _(cache, out):
    line = read_river(cache, "Kemijoki")
    merc = project_geom(line, tr(4326, 3857))
    # the layer is held in Web Mercator; the length is taken on the ellipsoid
    back = project_geom(shapely.transform(merc, lambda c: np.round(c, 2)), tr(3857, 4326))
    geod = Geod(ellps="WGS84")
    river_output(out, cache, "Kemijoki", geod.geometry_length(back) / 1000.0,
                 "geodesic on WGS84 (inverse-projected from EPSG:3857)")


def buffers(out, cache, country, crs_for):
    feats = []
    for f in read_places(cache, country):
        lon, lat = f["geometry"]["coordinates"]
        epsg = crs_for(lon)
        t = tr(4326, epsg)
        x, y = t.transform(lon, lat)
        buf = shapely.buffer(shapely.Point(x, y), 10000.0, quad_segs=16)
        area = shapely.area(buf) / 1e6
        g = project_geom(buf, tr(epsg, 4326))
        feats.append({"type": "Feature",
                      "properties": {"name": f["properties"]["name"], "ne_id": f["properties"]["ne_id"],
                                     "buffer_m": 10000, "area_km2": round(area, 3),
                                     "buffered_in": f"EPSG:{epsg}"},
                      "geometry": geom_to_json(g, 7)})
    write_json(out / "buffers.geojson", geojson(feats, "urn:ogc:def:crs:OGC:1.3:CRS84"))


@case("t0-wm-05")
def _(cache, out):
    buffers(out, cache, "Sweden", lambda lon: 25800 + int((lon + 180) // 6) + 1)


@case("t0-wm-06")
def _(cache, out):
    buffers(out, cache, "Norway", lambda lon: 3857)


def cell_areas_geodesic(transform, height, width):
    geod = Geod(ellps="WGS84")
    a = np.empty(height)
    for r in range(height):
        x0, y0 = transform * (0, r)
        x1, y1 = transform * (1, r + 1)
        area, _ = geod.polygon_area_perimeter([x0, x1, x1, x0], [y0, y0, y1, y1])
        a[r] = abs(area)
    return np.repeat(a[:, None], width, axis=1)


@case("t0-wm-07")
def _(cache, out):
    dem, prof, _ = read_raster(cache / "glo30/N61E008_jotunheimen.tif")
    areas = cell_areas_geodesic(prof["transform"], *dem.shape)
    total = float(areas[dem >= 1800.0].sum()) / 1e6
    write_json(out / "area_above_1800m.json", {"threshold_m": 1800, "area_km2": round(total, 4),
                                               "computed_in": "geodesic cell areas on the EPSG:4326 grid"})


@case("t0-wm-08")
def _(cache, out):
    dem, prof, _ = read_raster(cache / "glo30/N61E008_jotunheimen.tif")
    with rasterio.open(cache / "glo30/N61E008_jotunheimen.tif") as ds:
        bounds = ds.bounds
    dt, w, h = calculate_default_transform(prof["crs"], "EPSG:3857", dem.shape[1], dem.shape[0],
                                           *bounds, resolution=30.0)
    dst = np.full((h, w), -32768.0, np.float32)
    reproject(dem, dst, src_transform=prof["transform"], src_crs=prof["crs"], dst_transform=dt,
              dst_crs="EPSG:3857", dst_nodata=-32768.0, resampling=Resampling.nearest)
    total = float(((dst >= 1800.0) & (dst != -32768.0)).sum()) * 30.0 * 30.0 / 1e6
    write_tif(out / "dem_3857.tif", dst, CRS.from_epsg(3857), dt, -32768.0)
    write_json(out / "area_above_1800m.json", {"threshold_m": 1800, "area_km2": round(total, 4),
                                               "computed_in": "EPSG:3857 pixel count x 30 m x 30 m"})


# ------------------------------------------------------------- CRS area of use

def places_layer(out, cache, country, swap=False, collapse=None):
    feats = []
    for f in read_places(cache, country):
        lon, lat = f["geometry"]["coordinates"]
        if collapse and collapse(f):
            lon, lat = 0.0, 0.0
        xy = [lat, lon] if swap else [lon, lat]
        feats.append({"type": "Feature",
                      "properties": {"name": f["properties"]["name"], "ne_id": f["properties"]["ne_id"]},
                      "geometry": {"type": "Point", "coordinates": xy}})
    write_json(out / "places.geojson", geojson(feats, "urn:ogc:def:crs:OGC:1.3:CRS84"))


@case("t0-crs-01")
def _(cache, out):
    places_layer(out, cache, "Chile", swap=True)


@case("t0-crs-08")
def _(cache, out):
    places_layer(out, cache, "Chile")


@case("t0-crs-04")
def _(cache, out):
    places_layer(out, cache, "Kenya")


@case("t0-crs-07")
def _(cache, out):
    places_layer(out, cache, "Kenya", collapse=lambda f: f["properties"]["scalerank"] >= 7)


def dem_to_utm(src_path: Path, dst_path: Path, compute_epsg: int, label_epsg: int, res=30.0):
    dem, prof, _ = read_raster(src_path)
    with rasterio.open(src_path) as ds:
        bounds = ds.bounds
    dt, w, h = calculate_default_transform(prof["crs"], f"EPSG:{compute_epsg}", dem.shape[1],
                                           dem.shape[0], *bounds, resolution=res)
    dt = Affine(dt.a, 0, math.floor(dt.c / res) * res, 0, dt.e, math.ceil(dt.f / res) * res)
    dst = np.full((h, w), -9999.0, np.float32)
    reproject(dem, dst, src_transform=prof["transform"], src_crs=prof["crs"], dst_transform=dt,
              dst_crs=f"EPSG:{compute_epsg}", dst_nodata=-9999.0, resampling=Resampling.bilinear)
    write_tif(dst_path, dst, CRS.from_epsg(label_epsg), dt, -9999.0, units=["metre"],
              descriptions=["elevation"])


@case("t0-crs-02")
def _(cache, out):
    dem_to_utm(cache / "glo30/N55E012_copenhagen.tif", out / "dem_utm.tif", 25832, 25832)


@case("t0-crs-03")
def _(cache, out):
    dem_to_utm(cache / "glo30/N64W022_reykjavik.tif", out / "dem_utm.tif", 32627, 32628)


def vermont_layer(out, cache, project: bool):
    feats = []
    t = tr(4269, 32618)
    for c in read_counties(cache, ["VT"]):
        g = project_geom(c["geometry"], t) if project else c["geometry"]
        feats.append({"type": "Feature", "properties": {"GEOID": c["GEOID"], "NAME": c["NAME"]},
                      "geometry": geom_to_json(g, 3 if project else 7)})
    write_json(out / "counties.geojson", geojson(feats, "urn:ogc:def:crs:EPSG::32618"))


@case("t0-crs-05")
def _(cache, out):
    vermont_layer(out, cache, project=False)


@case("t0-crs-06")
def _(cache, out):
    vermont_layer(out, cache, project=True)


# --------------------------------------------------------------- vector topology

def county_layer(path, counties, crs_name, nd=7, extra=None):
    feats = []
    for c in counties:
        props = {"GEOID": c["GEOID"], "NAME": c["NAME"], "STUSPS": c["STUSPS"]}
        if extra:
            props.update(extra(c))
        feats.append({"type": "Feature", "properties": props,
                      "geometry": geom_to_json(c["geometry"], nd)})
    write_json(path, geojson(feats, crs_name))


@case("t0-topo-01")
def _(cache, out):
    county_layer(out / "counties.geojson", read_counties(cache, ["IA"]), "urn:ogc:def:crs:EPSG::4269")


@case("t0-topo-02")
def _(cache, out):
    counties = read_counties(cache, ["IA"])
    west = shapely.box(-96.7, 40.3, -93.2, 43.6)
    east = shapely.box(-93.9, 40.3, -90.1, 43.6)
    tiles = [c for c in counties if shapely.intersects(c["geometry"], west)]
    tiles += [c for c in counties if shapely.intersects(c["geometry"], east)]
    county_layer(out / "counties.geojson", tiles, "urn:ogc:def:crs:EPSG::4269")


@case("t0-topo-03")
def _(cache, out):
    counties = read_counties(cache, ["VA"])
    for c in counties:
        c["geometry"] = shapely.simplify(c["geometry"], 0.005, preserve_topology=True)
    county_layer(out / "counties.geojson", counties, "urn:ogc:def:crs:EPSG::4269")


@case("t0-topo-04")
def _(cache, out):
    counties = read_counties(cache, ["VA"])
    t = tr(4269, 3968)
    for c in counties:
        c["geometry"] = project_geom(c["geometry"], t)
    county_layer(out / "counties.geojson", counties, "urn:ogc:def:crs:EPSG::3968", nd=3)


@case("t0-topo-05")
def _(cache, out):
    counties = read_counties(cache, ["MN"])
    rows = []
    for c in counties:
        for year in (2022, 2023):
            rows.append(dict(c, year=year))
    county_layer(out / "counties.geojson", rows, "urn:ogc:def:crs:EPSG::4269",
                 extra=lambda c: {"year": c["year"], "ALAND": c["ALAND"]})


@case("t0-topo-06")
def _(cache, out):
    county_layer(out / "counties.geojson", read_counties(cache, ["IA", "MN"]),
                 "urn:ogc:def:crs:EPSG::4269")


# ----------------------------------------------------------------- spatial leakage

def dem_samples(cache, step=6):
    dem, prof, _ = read_raster(cache / "glo30/N42E001_andorra.tif")
    t = prof["transform"]
    out = []
    for r in range(0, dem.shape[0], step):
        for c in range(0, dem.shape[1], step):
            lon, lat = t * (c, r)  # AREA_OR_POINT=Point: the grid point itself
            out.append((f"r{r:03d}c{c:03d}", lon, lat, float(dem[r, c])))
    return out


def sample_csv(path, rows):
    write_csv(path, ["sample_id", "lon", "lat", "elevation_m"],
              [[s, fmt(lo, 7), fmt(la, 7), fmt(v, 2)] for s, lo, la, v in rows])


@case("t0-leak-01")
def _(cache, out):
    s = dem_samples(cache)
    test = [r for r in s if hfrac("t0-leak-01|" + r[0]) < 0.2]
    train = [r for r in s if hfrac("t0-leak-01|" + r[0]) >= 0.2]
    sample_csv(out / "train.csv", train)
    sample_csv(out / "test.csv", test)


@case("t0-leak-02")
def _(cache, out):
    s = dem_samples(cache)
    lons = np.array([r[1] for r in s])
    mid = float(np.median(lons))
    lat0 = float(np.mean([r[2] for r in s]))
    half_gap_deg = 600.0 / (111320.0 * math.cos(math.radians(lat0)))
    sample_csv(out / "train.csv", [r for r in s if r[1] < mid - half_gap_deg])
    sample_csv(out / "test.csv", [r for r in s if r[1] > mid + half_gap_deg])


def pop_samples(cache):
    a, prof, _ = read_raster(cache / "worldpop/rwa_ppp_2020_1km_Aggregated.tif")
    t = prof["transform"]
    rows = []
    for r in range(a.shape[0]):
        for c in range(a.shape[1]):
            v = float(a[r, c])
            if v != prof["nodata"] and v > 0:
                lon, lat = t * (c + 0.5, r + 0.5)
                rows.append((f"r{r:03d}c{c:03d}", lon, lat, v))
    return rows, t


def pop_csv(path, rows):
    write_csv(path, ["sample_id", "lon", "lat", "population"],
              [[s, fmt(lo, 7), fmt(la, 7), fmt(v, 3)] for s, lo, la, v in rows])


RWA_AEQD = "+proj=aeqd +lat_0=-1.95 +lon_0=29.9 +datum=WGS84 +units=m +no_defs"


def far_from(xy_all, idx_candidates, xy_ref, min_dist):
    keep = np.zeros(len(xy_all), bool)
    for i in idx_candidates:
        d2 = np.min(np.sum((xy_ref - xy_all[i]) ** 2, axis=1))
        keep[i] = d2 >= min_dist ** 2
    return keep


@case("t0-leak-03")
def _(cache, out):
    rows, _ = pop_samples(cache)
    x, y = tr(4326, RWA_AEQD).transform(np.array([r[1] for r in rows]), np.array([r[2] for r in rows]))
    xy = np.column_stack([x, y])
    bx = np.floor((x + 120000.0) / 20000.0).astype(int)
    by = np.floor((y + 120000.0) / 20000.0).astype(int)
    is_test = (bx + 2 * by) % 5 == 0
    # training samples kept only if at least 5.05 km from every test sample ...
    keep = far_from(xy, np.nonzero(~is_test)[0], xy[is_test], 5050.0)
    train = [r for r, k in zip(rows, keep) if k]
    test = [r for r, t in zip(rows, is_test) if t]
    # ... then the rare dense-settlement class was oversampled with copies of training rows
    test += [(r[0] + "_aug", r[1], r[2], r[3]) for r in train if r[3] >= 5000.0]
    pop_csv(out / "train.csv", train)
    pop_csv(out / "test.csv", test)


@case("t0-leak-04")
def _(cache, out):
    rows, t = pop_samples(cache)
    split_lon = 29.80
    gap_cells = 6
    edge = split_lon + gap_cells * t.a
    pop_csv(out / "train.csv", [r for r in rows if r[1] < split_lon])
    pop_csv(out / "test.csv", [r for r in rows if r[1] > edge])


def ak_soundings(cache):
    header, rows, lat, lon, depth = read_geodas(cache, "H10950")
    x, y = tr(4269, 26908).transform(lon, lat)
    return [(f"s{i:05d}", float(x[i]), float(y[i]), float(depth[i])) for i in range(len(rows))]


def utm_csv(path, rows):
    write_csv(path, ["sounding_id", "x_m", "y_m", "depth_m"],
              [[s, fmt(x, 2), fmt(y, 2), fmt(d, 2)] for s, x, y, d in rows])


@case("t0-leak-05")
def _(cache, out):
    s = ak_soundings(cache)
    xy = np.array([[r[1], r[2]] for r in s])
    bx = np.floor((xy[:, 0] - 600000.0) / 2000.0).astype(int)
    by = np.floor((xy[:, 1] - 6220000.0) / 2000.0).astype(int)
    is_test = ((bx + 2 * by) % 7 == 0)
    keep = far_from(xy, np.nonzero(~is_test)[0], xy[is_test], 2000.05)
    utm_csv(out / "train.csv", [r for r, k in zip(s, keep) if k])
    utm_csv(out / "test.csv", [r for r, k in zip(s, is_test) if k])


@case("t0-leak-06")
def _(cache, out):
    s = ak_soundings(cache)
    test, train = [], []
    for r in s:
        bx = math.floor((r[1] - 600000.0) / 1000.0)
        by = math.floor((r[2] - 6220000.0) / 1000.0)
        (test if (bx + by) % 4 == 0 else train).append(r)
    utm_csv(out / "train.csv", train)
    utm_csv(out / "test.csv", test)


# ----------------------------------------------------------------- mass conservation

def worldpop(cache, iso):
    return read_raster(cache / f"worldpop/{iso}_ppp_2020_1km_Aggregated.tif")


POP_TAGS = {"QUANTITY": "population count", "UNIT": "persons per cell"}


def block_aggregate(a, nodata, k, how):
    h, w = a.shape
    H, W = -(-h // k) * k, -(-w // k) * k
    p = np.full((H, W), np.nan)
    p[:h, :w] = np.where(a == nodata, np.nan, a)
    b = p.reshape(H // k, k, W // k, k)
    valid = np.sum(~np.isnan(b), axis=(1, 3))
    total = np.nansum(b, axis=(1, 3))
    val = total if how == "sum" else total / np.maximum(valid, 1)
    return np.where(valid > 0, val, nodata)


@case("t0-mass-01")
def _(cache, out):
    a, prof, _ = worldpop(cache, "rwa")
    with rasterio.open(cache / "worldpop/rwa_ppp_2020_1km_Aggregated.tif") as ds:
        bounds = ds.bounds
    dt, w, h = calculate_default_transform(prof["crs"], "EPSG:32735", a.shape[1], a.shape[0],
                                           *bounds, resolution=2000.0)
    dst = np.full((h, w), -99999.0, np.float32)
    reproject(a, dst, src_transform=prof["transform"], src_crs=prof["crs"], src_nodata=prof["nodata"],
              dst_transform=dt, dst_crs="EPSG:32735", dst_nodata=-99999.0,
              resampling=Resampling.bilinear)
    write_tif(out / "population_2km.tif", dst, CRS.from_epsg(32735), dt, -99999.0, tags=POP_TAGS)


@case("t0-mass-02")
def _(cache, out):
    a, prof, _ = worldpop(cache, "rwa")
    t = prof["transform"]
    agg = block_aggregate(a, prof["nodata"], 5, "sum")
    write_tif(out / "population_5km.tif", agg, prof["crs"],
              Affine(t.a * 5, 0, t.c, 0, t.e * 5, t.f), prof["nodata"], tags=POP_TAGS)


@case("t0-mass-03")
def _(cache, out):
    a, prof, _ = worldpop(cache, "bdi")
    t = prof["transform"]
    agg = block_aggregate(a, prof["nodata"], 5, "mean")
    write_tif(out / "population_5km.tif", agg, prof["crs"],
              Affine(t.a * 5, 0, t.c, 0, t.e * 5, t.f), prof["nodata"], tags=POP_TAGS)


@case("t0-mass-04")
def _(cache, out):
    a, prof, _ = worldpop(cache, "bdi")
    with rasterio.open(cache / "worldpop/bdi_ppp_2020_1km_Aggregated.tif") as ds:
        bounds = ds.bounds
    dt, w, h = calculate_default_transform(prof["crs"], "EPSG:6933", a.shape[1], a.shape[0],
                                           *bounds, resolution=2000.0)
    dst = np.full((h, w), -99999.0, np.float32)
    reproject(a, dst, src_transform=prof["transform"], src_crs=prof["crs"], src_nodata=prof["nodata"],
              dst_transform=dt, dst_crs="EPSG:6933", dst_nodata=-99999.0, resampling=Resampling.sum)
    write_tif(out / "population_2km_ease.tif", dst, CRS.from_epsg(6933), dt, -99999.0, tags=POP_TAGS)


def upsample(cache, out, divide):
    a, prof, _ = worldpop(cache, "swz")
    t = prof["transform"]
    k = 4
    up = np.repeat(np.repeat(a, k, axis=0), k, axis=1).astype("float64")
    nod = prof["nodata"]
    up = np.where(up == nod, nod, up / (k * k) if divide else up)
    write_tif(out / "population_250m.tif", up, prof["crs"],
              Affine(t.a / k, 0, t.c, 0, t.e / k, t.f), nod, tags=POP_TAGS)


@case("t0-mass-05")
def _(cache, out):
    upsample(cache, out, divide=False)


@case("t0-mass-06")
def _(cache, out):
    upsample(cache, out, divide=True)


# ----------------------------------------------------------------- Sentinel-1 stacks

def s1_stack(out, name, items, described_as):
    write_json(out / "stack.json", {"stack": name, "items": items, "described_as": described_as,
                                    "collection": "sentinel-1-grd"})


def s1_ids(cache, orbit_state=None, rel=None, dates=None):
    ids = []
    for p in sorted((cache / "stac/sentinel-1-grd").glob("*.json")):
        it = json.loads(p.read_bytes())
        pr = it["properties"]
        if orbit_state and pr["sat:orbit_state"] != orbit_state:
            continue
        if rel and pr["sat:relative_orbit"] != rel:
            continue
        if dates and not (dates[0] <= pr["datetime"][:10] <= dates[1]):
            continue
        ids.append(it["id"])
    return sorted(ids, key=lambda i: i.split("_")[4])


@case("t0-sar-01")
def _(cache, out):
    items = s1_ids(cache, "descending", 51) + s1_ids(cache, "descending", 124, ("2025-06-12", "2025-06-24"))
    s1_stack(out, "Balaton coherence stack", sorted(items, key=lambda i: i.split("_")[4]),
             {"pass": "descending", "relative_orbit": 51})


@case("t0-sar-02")
def _(cache, out):
    s1_stack(out, "Balaton interferometric stack", s1_ids(cache, "descending", 51),
             {"pass": "descending", "relative_orbit": 51})


@case("t0-sar-03")
def _(cache, out):
    items = s1_ids(cache, "descending", 51) + s1_ids(cache, "ascending", 73, ("2025-06-14", "2025-06-26"))
    s1_stack(out, "Balaton descending backscatter composite", sorted(items, key=lambda i: i.split("_")[4]),
             {"pass": "descending"})


@case("t0-sar-04")
def _(cache, out):
    items = s1_ids(cache, "descending", 51) + s1_ids(cache, "descending", 124)
    s1_stack(out, "Balaton descending backscatter composite", sorted(items, key=lambda i: i.split("_")[4]),
             {"pass": "descending"})


@case("t0-sar-05")
def _(cache, out):
    s1_stack(out, "Dhaka ascending time series", s1_ids(cache, "ascending", 114),
             {"pass": "ascending", "relative_orbit": 114})


@case("t0-sar-06")
def _(cache, out):
    items = s1_ids(cache, "ascending", 114) + s1_ids(cache, "descending", 150, ("2025-03-27", "2025-04-20"))
    s1_stack(out, "Dhaka ascending time series", sorted(items, key=lambda i: i.split("_")[4]),
             {"pass": "ascending", "relative_orbit": 114})


# ----------------------------------------------------------------- Sentinel-2 stacks

def s2_item(cache, coll, item):
    return json.loads((cache / f"stac/{coll}/{item}.json").read_bytes())


def s2_stack(out, cache, name, members, apply_offsets: bool):
    """members: list of (collection, item id). Writes stack.json and reflectance_stack.tif."""
    bands, desc, listing = [], [], []
    prof = None
    for coll, item in sorted(members, key=lambda m: s2_item(cache, *m)["properties"]["datetime"]):
        st = s2_item(cache, coll, item)
        rb = st["assets"]["red"]["raster:bands"][0]
        with rasterio.open(cache / f"s2/{item}_red.tif") as ds:
            dn = ds.read(1).astype("float64")
            prof = ds.profile
        valid = dn != rb["nodata"]
        offset = float(rb.get("offset", 0.0)) if apply_offsets else 0.0
        refl = np.where(valid, dn * float(rb["scale"]) + offset, np.nan)
        bands.append(refl.astype("float32"))
        desc.append(item)
        listing.append({"collection": coll, "id": item, "datetime": st["properties"]["datetime"]})
    write_tif(out / "reflectance_stack.tif", bands, prof["crs"], prof["transform"], float("nan"),
              tags={"QUANTITY": "surface reflectance", "BAND": "B04 (red)"}, descriptions=desc)
    write_json(out / "stack.json", {"stack": name, "items": listing, "band": "red (B04)"})


DONANA_L2A = ["S2A_29SQB_20211117_0_L2A", "S2A_29SQB_20211207_0_L2A", "S2A_29SQB_20211217_0_L2A",
              "S2A_29SQB_20220106_0_L2A", "S2B_29SQB_20220121_0_L2A"]
DONANA_C1_2021 = ["S2A_T29SQB_20211117T111447_L2A", "S2A_T29SQB_20211207T111446_L2A",
                  "S2A_T29SQB_20211217T111454_L2A"]
DONANA_C1_2223 = ["S2B_T29SQB_20221227T111439_L2A", "S2B_T29SQB_20230106T111343_L2A",
                  "S2A_T29SQB_20230131T112016_L2A"]
NAIV_L2A = ["S2A_36MZE_20210128_0_L2A", "S2B_36MZE_20210202_0_L2A", "S2A_36MZE_20210217_0_L2A"]
NAIV_C1_23 = ["S2B_T36MZE_20230113T075436_L2A", "S2A_T36MZE_20230128T075439_L2A",
              "S2B_T36MZE_20230212T075436_L2A"]
NAIV_C1_24 = ["S2B_T36MZE_20240128T075432_L2A", "S2A_T36MZE_20240212T075431_L2A",
              "S2B_T36MZE_20240217T075437_L2A"]
L2A, C1 = "sentinel-2-l2a", "sentinel-2-c1-l2a"


@case("t0-s2-01")
def _(cache, out):
    s2_stack(out, cache, "Donana winter red reflectance, 2021-22 vs 2022-23",
             [(L2A, i) for i in DONANA_L2A[1:4]] + [(C1, i) for i in DONANA_C1_2223], False)


@case("t0-s2-02")
def _(cache, out):
    s2_stack(out, cache, "Donana winter red reflectance, 2021 vs 2022-23",
             [(C1, i) for i in DONANA_C1_2021 + DONANA_C1_2223], True)


@case("t0-s2-03")
def _(cache, out):
    s2_stack(out, cache, "Donana early-winter red reflectance 2021-22",
             [(C1, i) for i in DONANA_C1_2021] + [(L2A, i) for i in DONANA_L2A[3:5]], True)


@case("t0-s2-04")
def _(cache, out):
    s2_stack(out, cache, "Donana early-winter red reflectance 2021-22",
             [(L2A, i) for i in DONANA_L2A], True)


@case("t0-s2-05")
def _(cache, out):
    s2_stack(out, cache, "Lake Naivasha red reflectance, 2023 vs 2024",
             [(C1, i) for i in NAIV_C1_23 + NAIV_C1_24], True)


@case("t0-s2-06")
def _(cache, out):
    s2_stack(out, cache, "Lake Naivasha red reflectance, 2021 vs 2023",
             [(L2A, i) for i in NAIV_L2A] + [(C1, i) for i in NAIV_C1_23], False)


# ----------------------------------------------------------------- plain outputs

@case("t0-plain-01")
def _(cache, out):
    dem_to_utm(cache / "glo30/N42E001_andorra.tif", out / "dem_utm31.tif", 25831, 25831, res=20.0)


@case("t0-plain-02")
def _(cache, out):
    item = "S2A_T36MZE_20230128T075439_L2A"
    st = s2_item(cache, C1, item)
    refl = {}
    for band in ("red", "nir"):
        rb = st["assets"][band]["raster:bands"][0]
        with rasterio.open(cache / f"s2/{item}_{band}.tif") as ds:
            dn = ds.read(1).astype("float64")
            prof = ds.profile
        refl[band] = np.where(dn != rb["nodata"], dn * rb["scale"] + rb["offset"], np.nan)
    ndvi = (refl["nir"] - refl["red"]) / (refl["nir"] + refl["red"])
    write_tif(out / "ndvi.tif", ndvi, prof["crs"], prof["transform"], float("nan"),
              tags={"QUANTITY": "NDVI", "SOURCE_ITEM": item}, descriptions=["NDVI"])


@case("t0-plain-03")
def _(cache, out):
    counties = read_counties(cache, ["IA"])
    t = tr(4269, 26915)
    for c in counties:
        c["geometry"] = project_geom(c["geometry"], t)
    county_layer(out / "counties_utm15.geojson", counties, "urn:ogc:def:crs:EPSG::26915", nd=3)


@case("t0-plain-04")
def _(cache, out):
    header, rows, lat, lon, depth = read_geodas(cache, "H12100")
    x, y = tr(4269, 26918).transform(lon, lat)
    write_csv(out / "soundings_utm18.csv", ["survey_id", "x_m", "y_m", "depth_m"],
              [[r.split(",")[0], fmt(x[i], 3), fmt(y[i], 3), r.split(",")[3]]
               for i, r in enumerate(rows)])


@case("t0-plain-05")
def _(cache, out):
    a, prof, _ = worldpop(cache, "rwa")
    total = float(a[a != prof["nodata"]].astype("float64").sum())
    write_json(out / "population_total.json", {"country": "Rwanda", "year": 2020,
                                               "population_total": round(total, 1),
                                               "source": "rwa_ppp_2020_1km_Aggregated.tif"})


# ---------------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cache", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--case", action="append", help="build only these case ids")
    args = ap.parse_args(argv)
    cases = json.loads((HERE / "cases.json").read_bytes())["cases"] if (HERE / "cases.json").exists() else []
    ids = [c["id"] for c in cases] or sorted(BUILDERS)
    if args.case:
        ids = [i for i in ids if i in args.case]
    missing = [i for i in ids if i not in BUILDERS]
    if missing:
        print("no builder for:", missing, file=sys.stderr)
        return 1
    with rasterio.Env(GDAL_PAM_ENABLED="NO"):
        for cid in ids:
            BUILDERS[cid](args.cache.resolve(), args.out.resolve() / cid)
    print(f"built {len(ids)} cases into {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

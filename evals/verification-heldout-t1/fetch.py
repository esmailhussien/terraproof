"""Fetch the public source data for the T1 held-out set into a cache directory.

Usage: python fetch.py CACHE_DIR

Every URL below is fixed. No account, key, requester-pays bucket or signed URL is used.
Raster products are cut to small windows (at most a few hundred pixels per side) and written
to the cache with the product's own metadata copied as found (CRS, transform, nodata, tags,
band tags, scales, offsets, units, descriptions). Non-raster files (STAC item JSON, survey
headers, soundings, vector layers, station datums) are stored byte for byte as served.

The cache receives ``fetch_manifest.json`` with the SHA-256 of every fetched file. For a
raster window the manifest also records the SHA-256 of the window's raw pixel array (stable
across GDAL builds) and, where the whole remote file had to be downloaded to cut the window,
the SHA-256 of that remote file.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.io import MemoryFile
from rasterio.windows import Window, from_bounds

USER_AGENT = "terraproof-heldout-fetch/1"

NOS = "https://data.ngdc.noaa.gov/platforms/ocean/nos/coast"
GLO30 = "https://copernicus-dem-30m.s3.amazonaws.com"
NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson"
ES = "https://earth-search.aws.element84.com/v1/collections"
S2COG = "https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs"
S2C1 = "https://e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com/sentinel-2-c1-l2a"
WP = "https://data.worldpop.org/GIS/Population/Global_2000_2020/2020"
CHIRPS = "https://data.chc.ucsb.edu/products/CHIRPS/v2.0"
COOPS = "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations"

SURVEYS = [10420, 10450, 10520, 10580, 10610, 10640, 10670, 10700, 10760, 10790, 10870, 10880]

GLO30_WINDOWS = {
    # name: (tile, [west, south, east, north])
    "N47_E013_dachstein": ("N47_00_E013_00", [13.58, 47.44, 13.68, 47.54]),
    "N43_E041_zone_edge": ("N43_00_E041_00", [41.94, 43.25, 42.00, 43.35]),
    "N43_E042_zone_edge": ("N43_00_E042_00", [42.00, 43.25, 42.06, 43.35]),
    "S33_W070_aconcagua": ("S33_00_W070_00", [-70.00, -32.70, -69.90, -32.60]),
    "N35_E138_fuji": ("N35_00_E138_00", [138.68, 35.31, 138.78, 35.41]),
    "N61_W150_chugach": ("N61_00_W150_00", [-149.60, 61.15, -149.40, 61.25]),
}

# Sentinel-2 L2A items (Earth Search v1). (collection, item id, centre lon/lat of the window, bands)
S2_ITEMS = [
    ("sentinel-2-l2a", "S2A_50HLK_20211222_0_L2A", (115.95, -31.90), ["red"]),
    ("sentinel-2-l2a", "S2A_50HLK_20220101_0_L2A", (115.95, -31.90), ["red"]),
    ("sentinel-2-l2a", "S2A_50HLK_20220121_0_L2A", (115.95, -31.90), ["red"]),
    ("sentinel-2-l2a", "S2B_50HLK_20220126_0_L2A", (115.95, -31.90), ["red"]),
    ("sentinel-2-l2a", "S2B_50HLK_20220205_0_L2A", (115.95, -31.90), ["red"]),
    ("sentinel-2-l2a", "S2A_50HLK_20220210_0_L2A", (115.95, -31.90), ["red", "nir"]),
    ("sentinel-2-l2a", "S2B_50HLK_20220215_0_L2A", (115.95, -31.90), ["red"]),
    ("sentinel-2-c1-l2a", "S2B_T50HLK_20211217T022232_L2A", (115.95, -31.90), ["red"]),
    ("sentinel-2-c1-l2a", "S2A_T50HLK_20211222T021900_L2A", (115.95, -31.90), ["red"]),
    ("sentinel-2-l2a", "S2B_19HCC_20211219_0_L2A", (-70.65, -33.45), ["red"]),
    ("sentinel-2-l2a", "S2A_19HCC_20211224_0_L2A", (-70.65, -33.45), ["red"]),
    ("sentinel-2-l2a", "S2A_19HCC_20220103_0_L2A", (-70.65, -33.45), ["red"]),
    ("sentinel-2-l2a", "S2B_19HCC_20220108_0_L2A", (-70.65, -33.45), ["red"]),
    ("sentinel-2-l2a", "S2A_19HCC_20220123_0_L2A", (-70.65, -33.45), ["red"]),
    ("sentinel-2-l2a", "S2B_19HCC_20220207_0_L2A", (-70.65, -33.45), ["red"]),
    ("sentinel-2-l2a", "S2B_19HCC_20220217_0_L2A", (-70.65, -33.45), ["red"]),
    ("sentinel-2-l2a", "S2B_34TFS_20220111_0_L2A", (23.60, 46.80), ["red"]),
    ("sentinel-2-l2a", "S2A_34TFS_20220116_0_L2A", (23.60, 46.80), ["red"]),
    ("sentinel-2-l2a", "S2A_34TFS_20220126_0_L2A", (23.60, 46.80), ["red"]),
    ("sentinel-2-l2a", "S2B_34TFS_20220131_0_L2A", (23.60, 46.80), ["red"]),
]
S2_BAND_FILE = {"red": "B04", "nir": "B08"}
S2_WINDOW = 256

# Sentinel-1 GRD items (Earth Search v1): STAC item JSON only; the GRD assets are requester-pays and are not fetched.
S1_ITEMS = [
    # Dead Sea
    "S1C_IW_GRDH_1SDV_20250617T033455_20250617T033520_002817_005C81",
    "S1C_IW_GRDH_1SDV_20250617T033520_20250617T033545_002817_005C81",
    "S1A_IW_GRDH_1SDV_20250623T033604_20250623T033629_059768_076C1A",
    "S1A_IW_GRDH_1SDV_20250627T154052_20250627T154117_059834_076E6C",
    "S1C_IW_GRDH_1SDV_20250629T033455_20250629T033520_002992_00618A",
    "S1C_IW_GRDH_1SDV_20250629T033520_20250629T033545_002992_00618A",
    "S1A_IW_GRDH_1SDV_20250705T033603_20250705T033628_059943_077235",
    # Po delta
    "S1A_IW_GRDH_1SDV_20250401T165834_20250401T165859_058566_073F7A",
    "S1A_IW_GRDH_1SDV_20250405T051917_20250405T051942_058617_074196",
    "S1A_IW_GRDH_1SDV_20250406T170651_20250406T170716_058639_07427F",
    "S1C_IW_GRDH_1SDV_20250411T051812_20250411T051837_001841_003705",
    "S1A_IW_GRDH_1SDV_20250413T165833_20250413T165858_058741_0746A9",
    "S1A_IW_GRDH_1SDV_20250417T051917_20250417T051942_058792_0748BC",
    "S1A_IW_GRDH_1SDV_20250418T170651_20250418T170716_058814_0749A8",
    "S1C_IW_GRDH_1SDV_20250423T051812_20250423T051837_002016_0041A9",
    "S1A_IW_GRDH_1SDV_20250425T165833_20250425T165858_058916_074DCC",
    "S1A_IW_GRDH_1SDV_20250429T051917_20250429T051942_058967_074FEA",
    # Mekong delta
    "S1C_IW_GRDH_1SDV_20250405T224447_20250405T224512_001764_003223",
    "S1A_IW_GRDH_1SDV_20250411T224556_20250411T224621_058715_07459D",
    "S1A_IW_GRDH_1SDV_20250412T111143_20250412T111208_058723_0745F6",
    "S1C_IW_GRDH_1SDV_20250417T224447_20250417T224512_001939_003D17",
    "S1A_IW_GRDH_1SDV_20250423T224557_20250423T224622_058890_074CC8",
    "S1B_IW_GRDH_1SDV_20210905T224518_20210905T224552_028569_0368C4",
    "S1A_IW_GRDH_1SDV_20210911T224555_20210911T224620_039640_04AFC0",
    "S1B_IW_GRDH_1SDV_20210917T224519_20210917T224552_028744_036E21",
    "S1A_IW_GRDH_1SDV_20210923T224556_20210923T224621_039815_04B5A2",
    "S1B_IW_GRDH_1SDV_20210929T224519_20210929T224553_028919_037383",
]

WORLDPOP_WINDOWS = {
    # name: (iso3, [west, south, east, north])
    "stp_sao_tome": ("STP", [6.45, -0.0146, 6.77, 0.40]),
    "stp_principe": ("STP", [7.30, 1.52, 7.48, 1.71]),
    "com_anjouan": ("COM", [44.18, -12.40, 44.55, -12.05]),
    "com_moheli": ("COM", [43.60, -12.42, 43.90, -12.22]),
}

CHIRPS_WINDOWS = {
    # name: (year, month, days, [west, south, east, north])
    "malawi_2023_03": (2023, 3, 31, [34.0, -17.0, 36.0, -15.0]),
    "kerala_2023_07": (2023, 7, 31, [75.5, 8.5, 77.5, 10.5]),
}


def sources() -> list[dict]:
    out: list[dict] = []
    for n in SURVEYS:
        lo = ((n - 1) // 2000) * 2000 + 1
        base = f"{NOS}/H{lo:05d}-H{lo + 1999:05d}/H{n:05d}/GEODAS"
        out.append({"name": f"nos/H{n:05d}.xyz.gz", "url": f"{base}/H{n:05d}.xyz.gz", "kind": "file"})
        out.append({"name": f"nos/H{n:05d}_h93.htm", "url": f"{base}/H{n:05d}_h93.htm", "kind": "file"})
    out.append({"name": "nos/hyd93_format.htm", "url": "https://www.ngdc.noaa.gov/mgg/dat/geodas/docs/hyd93.htm", "kind": "file"})
    out.append({"name": "coops/9455760_datums.json", "url": f"{COOPS}/9455760/datums.json", "kind": "file"})
    out.append({"name": "coops/9455760_station.json", "url": f"{COOPS}/9455760.json", "kind": "file"})
    for name, (tile, bounds) in GLO30_WINDOWS.items():
        stem = f"Copernicus_DSM_COG_10_{tile}_DEM"
        out.append({"name": f"glo30/{name}.tif", "url": f"{GLO30}/{stem}/{stem}.tif", "kind": "cog_window", "bounds_lonlat": bounds})
    for coll, item_id, centre, bands in S2_ITEMS:
        out.append({"name": f"s2/{item_id}.json", "url": f"{ES}/{coll}/items/{item_id}", "kind": "file"})
        if coll == "sentinel-2-l2a":
            zone, lat_band, square = item_id.split("_")[1][:2], item_id.split("_")[1][2], item_id.split("_")[1][3:]
            date = item_id.split("_")[2]
        else:
            tile = item_id.split("_")[1][1:]
            zone, lat_band, square = tile[:2], tile[2], tile[3:]
            date = item_id.split("_")[2][:8]
        year, month = date[:4], str(int(date[4:6]))
        root = S2COG if coll == "sentinel-2-l2a" else S2C1
        for band in bands:
            href = f"{root}/{zone}/{lat_band}/{square}/{year}/{month}/{item_id}/{S2_BAND_FILE[band]}.tif"
            out.append({"name": f"s2/{item_id}_{S2_BAND_FILE[band]}.tif", "url": href, "kind": "cog_window", "centre_lonlat": list(centre), "size": S2_WINDOW})
    for item_id in S1_ITEMS:
        out.append({"name": f"s1/{item_id}.json", "url": f"{ES}/sentinel-1-grd/items/{item_id}", "kind": "file"})
    for iso3 in sorted({v[0] for v in WORLDPOP_WINDOWS.values()}):
        out.append({"name": f"worldpop/{iso3.lower()}_wpgp_metadata.json", "url": f"https://hub.worldpop.org/rest/data/pop/wpgp?iso3={iso3}", "kind": "file"})
    out.append({"name": "worldpop/licence.txt", "url": "https://hub.worldpop.org/data/licence.txt", "kind": "file"})
    for name, (iso3, bounds) in WORLDPOP_WINDOWS.items():
        url = f"{WP}/{iso3}/{iso3.lower()}_ppp_2020.tif"
        out.append({"name": f"worldpop/{name}.tif", "url": url, "kind": "file_window", "bounds_lonlat": bounds})
    for name, (year, month, days, bounds) in CHIRPS_WINDOWS.items():
        for day in range(1, days + 1):
            url = f"{CHIRPS}/global_daily/cogs/p05/{year}/chirps-v2.0.{year}.{month:02d}.{day:02d}.cog"
            out.append({"name": f"chirps/{name}/daily_{year}{month:02d}{day:02d}.tif", "url": url, "kind": "cog_window", "bounds_lonlat": bounds})
        url = f"{CHIRPS}/global_monthly/cogs/chirps-v2.0.{year}.{month:02d}.cog"
        out.append({"name": f"chirps/{name}/monthly_{year}{month:02d}.tif", "url": url, "kind": "cog_window", "bounds_lonlat": bounds})
    out.append({"name": "chirps/README-CHIRPS.txt", "url": f"{CHIRPS}/docs/README-CHIRPS.txt", "kind": "file"})
    for layer in ["ne_50m_admin_1_states_provinces", "ne_10m_lakes", "ne_10m_airports", "ne_10m_ports"]:
        out.append({"name": f"natural_earth/{layer}.geojson", "url": f"{NE}/{layer}.geojson", "kind": "file"})
    return out


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def download(url: str) -> bytes:
    last: Exception | None = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=180) as resp:
                return resp.read()
        except Exception as exc:  # network hiccup: retry
            last = exc
            time.sleep(2 + 3 * attempt)
    raise RuntimeError(f"download failed: {url}: {last}")


def header_of(ds) -> dict:
    """The product's metadata as found, for the sidecar written next to each window."""
    return {
        "driver": ds.driver,
        "width": ds.width,
        "height": ds.height,
        "count": ds.count,
        "dtypes": list(ds.dtypes),
        "crs_wkt": ds.crs.to_wkt() if ds.crs else None,
        "transform": list(ds.transform)[:6],
        "nodata": ds.nodata,
        "tags": ds.tags(),
        "band_tags": [ds.tags(i) for i in range(1, ds.count + 1)],
        "scales": list(ds.scales),
        "offsets": list(ds.offsets),
        "units": list(ds.units),
        "descriptions": list(ds.descriptions),
    }


def window_for(ds, entry: dict) -> Window:
    if "bounds_lonlat" in entry:
        w, s, e, n = entry["bounds_lonlat"]
        if ds.crs and not ds.crs.is_geographic:
            t = Transformer.from_crs("EPSG:4326", ds.crs, always_xy=True)
            xs, ys = t.transform([w, e, w, e], [s, s, n, n])
            w, s, e, n = min(xs), min(ys), max(xs), max(ys)
        win = from_bounds(w, s, e, n, ds.transform)
        win = win.round_offsets(op="floor").round_lengths(op="ceil")
    else:
        lon, lat = entry["centre_lonlat"]
        t = Transformer.from_crs("EPSG:4326", ds.crs, always_xy=True)
        x, y = t.transform(lon, lat)
        row, col = ds.index(x, y)
        half = entry["size"] // 2
        win = Window(col - half, row - half, entry["size"], entry["size"])
    full = Window(0, 0, ds.width, ds.height)
    return win.intersection(full)


def write_window(ds, entry: dict, path: Path) -> dict:
    win = window_for(ds, entry)
    data = ds.read(window=win)
    profile = {
        "driver": "GTiff",
        "width": int(win.width),
        "height": int(win.height),
        "count": ds.count,
        "dtype": ds.dtypes[0],
        "crs": ds.crs,
        "transform": ds.window_transform(win),
        "compress": "deflate",
    }
    if ds.nodata is not None:
        profile["nodata"] = ds.nodata
    with rasterio.open(path, "w", **profile) as out:
        out.write(data)
        out.update_tags(**ds.tags())
        for i in range(1, ds.count + 1):
            if ds.tags(i):
                out.update_tags(i, **ds.tags(i))
            if ds.descriptions[i - 1]:
                out.set_band_description(i, ds.descriptions[i - 1])
            if ds.units[i - 1]:
                out.set_band_unit(i, ds.units[i - 1])
        if any(s != 1.0 for s in ds.scales):
            out.scales = ds.scales
        if any(o != 0.0 for o in ds.offsets):
            out.offsets = ds.offsets
    header = header_of(ds)
    header["window"] = {"col_off": int(win.col_off), "row_off": int(win.row_off), "width": int(win.width), "height": int(win.height)}
    path.with_suffix(".header.json").write_text(json.dumps(header, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return {"window": header["window"], "array_sha256": sha256(np.ascontiguousarray(data).tobytes())}


def fetch(cache: Path) -> dict:
    cache.mkdir(parents=True, exist_ok=True)
    records = []
    env = rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.cog", GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="3")
    with env:
        for entry in sources():
            path = cache / entry["name"]
            path.parent.mkdir(parents=True, exist_ok=True)
            rec = {"name": entry["name"], "url": entry["url"], "kind": entry["kind"]}
            if path.exists() and (entry["kind"] == "file" or path.with_suffix(".header.json").exists()):
                print("cached", entry["name"])
            elif entry["kind"] == "file":
                path.write_bytes(download(entry["url"]))
                print("fetched", entry["name"])
            elif entry["kind"] == "cog_window":
                with rasterio.open(entry["url"]) as ds:
                    write_window(ds, entry, path)
                print("window", entry["name"])
            elif entry["kind"] == "file_window":
                raw = download(entry["url"])
                with MemoryFile(io.BytesIO(raw)) as mem, mem.open() as ds:
                    write_window(ds, entry, path)
                (path.parent / (path.stem + ".remote_sha256.txt")).write_text(sha256(raw) + "\n", encoding="utf-8", newline="\n")
                print("window", entry["name"])
            data = path.read_bytes()
            rec["sha256"] = sha256(data)
            rec["bytes"] = len(data)
            if entry["kind"] != "file":
                with rasterio.open(path) as ds:
                    rec["array_sha256"] = sha256(np.ascontiguousarray(ds.read()).tobytes())
                    rec["window"] = json.loads(path.with_suffix(".header.json").read_text(encoding="utf-8"))["window"]
                rec["header_sha256"] = sha256(path.with_suffix(".header.json").read_bytes())
                for key in ("bounds_lonlat", "centre_lonlat", "size"):
                    if key in entry:
                        rec[key] = entry[key]
            if entry["kind"] == "file_window":
                rec["remote_sha256"] = (path.parent / (path.stem + ".remote_sha256.txt")).read_text(encoding="utf-8").strip()
            records.append(rec)
    records.sort(key=lambda r: r["name"])
    manifest = {"files": records}
    text = json.dumps(manifest, indent=1, sort_keys=True) + "\n"
    (cache / "fetch_manifest.json").write_text(text, encoding="utf-8", newline="\n")
    return {"files": len(records), "manifest_sha256": sha256(text.encode("utf-8"))}


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    summary = fetch(Path(argv[1]))
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

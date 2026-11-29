#!/usr/bin/env python3
"""Fetch the public sources of the T0 held-out set into a cache directory.

Usage: python fetch.py CACHE_DIR

Every source is a fixed public URL that needs no account, key, requester-pays
bucket or signed URL. Whole files are downloaded as found. Raster sources are
read as small pixel windows from cloud-optimised GeoTIFFs and written to the
cache as GeoTIFFs that keep the source's CRS, nodata, tags, scale, offset and
unit fields; next to each window a ``.source.json`` records the full source
header as found.

The SHA-256 of every file written is recorded in ``CACHE_DIR/manifest.json``.
Whole files are checked against the pinned SHA-256 below. Window files are
checked against the pinned SHA-256 of their pixel bytes (``data_sha256``),
because the bytes of a GeoTIFF container may differ between GDAL builds; the
file SHA-256 of each window is still recorded in the manifest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

USER_AGENT = "terraproof-heldout-t0-fetch/1.0"
ES = "https://earth-search.aws.element84.com/v1/collections"
NOS = "https://data.ngdc.noaa.gov/platforms/ocean/nos/coast"
COOPS = "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations"
NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson"
WORLDPOP = "https://data.worldpop.org/GIS/Population/Global_2000_2020_1km/2020"
GLO30 = "https://copernicus-dem-30m.s3.amazonaws.com"

S1_ITEMS = [
    # Lake Balaton, Hungary (June-July 2025)
    "S1A_IW_GRDH_1SDV_20250601T045420_20250601T045445_059448_076126",
    "S1A_IW_GRDH_1SDV_20250602T164244_20250602T164309_059470_0761EC",
    "S1A_IW_GRDH_1SDV_20250606T050232_20250606T050257_059521_0763AB",
    "S1C_IW_GRDH_1SDV_20250607T045313_20250607T045338_002672_005852",
    "S1C_IW_GRDH_1SDV_20250608T164125_20250608T164150_002694_0058F8",
    "S1C_IW_GRDH_1SDV_20250612T050125_20250612T050150_002745_005A73",
    "S1A_IW_GRDH_1SDV_20250613T045420_20250613T045445_059623_076719",
    "S1A_IW_GRDH_1SDV_20250614T164244_20250614T164309_059645_0767E2",
    "S1A_IW_GRDH_1SDV_20250618T050231_20250618T050256_059696_0769A8",
    "S1C_IW_GRDH_1SDV_20250619T045314_20250619T045339_002847_005D5F",
    "S1C_IW_GRDH_1SDV_20250620T164125_20250620T164150_002869_005E08",
    "S1C_IW_GRDH_1SDV_20250624T050126_20250624T050151_002920_005F7A",
    "S1A_IW_GRDH_1SDV_20250625T045419_20250625T045444_059798_076D2C",
    "S1A_IW_GRDH_1SDV_20250626T164243_20250626T164308_059820_076DF5",
    "S1A_IW_GRDH_1SDV_20250630T050231_20250630T050256_059871_076FBE",
    "S1C_IW_GRDH_1SDV_20250701T045314_20250701T045339_003022_00626A",
    "S1C_IW_GRDH_1SDV_20250702T164126_20250702T164151_003044_00630E",
    "S1C_IW_GRDH_1SDV_20250706T050126_20250706T050151_003095_006481",
    "S1A_IW_GRDH_1SDV_20250707T045418_20250707T045443_059973_07733B",
    "S1A_IW_GRDH_1SDV_20250708T164242_20250708T164307_059995_077403",
    "S1A_IW_GRDH_1SDV_20250712T050230_20250712T050255_060046_0775C3",
    "S1C_IW_GRDH_1SDV_20250713T045315_20250713T045340_003197_006776",
    "S1C_IW_GRDH_1SDV_20250714T164127_20250714T164152_003219_006820",
    # Dhaka, Bangladesh (March-May 2025)
    "S1A_IW_GRDH_1SDV_20250301T120436_20250301T120501_058111_072D3D",
    "S1A_IW_GRDH_1SDV_20250303T235559_20250303T235624_058147_072EBE",
    "S1A_IW_GRDH_1SDV_20250313T120436_20250313T120501_058286_073457",
    "S1A_IW_GRDH_1SDV_20250325T120436_20250325T120501_058461_073B3A",
    "S1A_IW_GRDH_1SDV_20250327T235600_20250327T235625_058497_073CA4",
    "S1A_IW_GRDH_1SDV_20250406T120436_20250406T120501_058636_07425E",
    "S1A_IW_GRDH_1SDV_20250408T235600_20250408T235625_058672_0743D1",
    "S1A_IW_GRDH_1SDV_20250418T120436_20250418T120501_058811_074987",
    "S1A_IW_GRDH_1SDV_20250420T235600_20250420T235625_058847_074AF9",
    "S1A_IW_GRDH_1SDV_20250430T120434_20250430T120459_058986_0750A9",
    "S1A_IW_GRDH_1SDV_20250502T235600_20250502T235625_059022_07520A",
    "S1A_IW_GRDH_1SDV_20250512T120436_20250512T120501_059161_075733",
    "S1A_IW_GRDH_1SDV_20250514T235600_20250514T235625_059197_075872",
]

# Sentinel-2 L2A items: (collection, item id). Earth Search ``sentinel-2-l2a``
# items keep the ESA processing baseline of their first distribution;
# ``sentinel-2-c1-l2a`` items are the Collection-1 reprocessing.
S2_ITEMS = [
    # Donana, Spain (MGRS 29SQB)
    ("sentinel-2-l2a", "S2A_29SQB_20211117_0_L2A"),
    ("sentinel-2-l2a", "S2A_29SQB_20211207_0_L2A"),
    ("sentinel-2-l2a", "S2A_29SQB_20211217_0_L2A"),
    ("sentinel-2-l2a", "S2A_29SQB_20220106_0_L2A"),
    ("sentinel-2-l2a", "S2B_29SQB_20220121_0_L2A"),
    ("sentinel-2-c1-l2a", "S2A_T29SQB_20211117T111447_L2A"),
    ("sentinel-2-c1-l2a", "S2A_T29SQB_20211207T111446_L2A"),
    ("sentinel-2-c1-l2a", "S2A_T29SQB_20211217T111454_L2A"),
    ("sentinel-2-c1-l2a", "S2B_T29SQB_20221227T111439_L2A"),
    ("sentinel-2-c1-l2a", "S2B_T29SQB_20230106T111343_L2A"),
    ("sentinel-2-c1-l2a", "S2A_T29SQB_20230131T112016_L2A"),
    # Lake Naivasha, Kenya (MGRS 36MZE)
    ("sentinel-2-l2a", "S2A_36MZE_20210128_0_L2A"),
    ("sentinel-2-l2a", "S2B_36MZE_20210202_0_L2A"),
    ("sentinel-2-l2a", "S2A_36MZE_20210217_0_L2A"),
    ("sentinel-2-c1-l2a", "S2B_T36MZE_20230113T075436_L2A"),
    ("sentinel-2-c1-l2a", "S2A_T36MZE_20230128T075439_L2A"),
    ("sentinel-2-c1-l2a", "S2B_T36MZE_20230212T075436_L2A"),
    ("sentinel-2-c1-l2a", "S2B_T36MZE_20240128T075432_L2A"),
    ("sentinel-2-c1-l2a", "S2A_T36MZE_20240212T075431_L2A"),
    ("sentinel-2-c1-l2a", "S2B_T36MZE_20240217T075437_L2A"),
]
# Sentinel-2 pixel windows, in each tile's UTM CRS (100 x 100 pixels at 10 m).
S2_WINDOW_BOUNDS = {
    "29SQB": (736600.0, 4100500.0, 737600.0, 4101500.0),
    "36MZE": (866880.0, 9917570.0, 867880.0, 9918570.0),
}
S2_EXTRA_BANDS = {"S2A_T36MZE_20230128T075439_L2A": ["nir"]}

# Copernicus DEM GLO-30 windows: (cache name, tile, col_off, row_off, width, height)
GLO30_WINDOWS = [
    ("glo30/N64W022_reykjavik.tif", "N64_00_W022_00", 90, 2952, 300, 300),
    ("glo30/N55E012_copenhagen.tif", "N55_00_E012_00", 960, 900, 300, 300),
    ("glo30/N42E001_andorra.tif", "N42_00_E001_00", 1620, 1440, 300, 300),
    ("glo30/N61E008_jotunheimen.tif", "N61_00_E008_00", 360, 1080, 300, 300),
]


def _nos(survey: str) -> str:
    block = "H12001-H14000" if int(survey[1:]) > 12000 else "H10001-H12000"
    return f"{NOS}/{block}/{survey}/GEODAS/{survey}.xyz.gz"


def whole_files() -> list[tuple[str, str]]:
    files = []
    for survey in ("H12100", "H12047", "H11952", "H10950"):
        files.append((f"nos/{survey}.xyz.gz", _nos(survey)))
    files.append(("nos/H10950_h93.htm", f"{NOS}/H10001-H12000/H10950/GEODAS/H10950_h93.htm"))
    for station in ("8632200", "9412110"):
        files.append((f"coops/{station}_datums.json", f"{COOPS}/{station}/datums.json?units=metric"))
        files.append((f"coops/{station}_station.json", f"{COOPS}/{station}.json"))
    files.append(("census/cb_2023_us_county_5m.zip",
                  "https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_county_5m.zip"))
    files.append(("naturalearth/ne_10m_populated_places_simple.geojson",
                  f"{NE}/ne_10m_populated_places_simple.geojson"))
    files.append(("naturalearth/ne_10m_rivers_lake_centerlines.geojson",
                  f"{NE}/ne_10m_rivers_lake_centerlines.geojson"))
    for iso in ("RWA", "BDI", "SWZ"):
        low = iso.lower()
        files.append((f"worldpop/{low}_ppp_2020_1km_Aggregated.tif",
                      f"{WORLDPOP}/{iso}/{low}_ppp_2020_1km_Aggregated.tif"))
    for item in S1_ITEMS:
        files.append((f"stac/sentinel-1-grd/{item}.json", f"{ES}/sentinel-1-grd/items/{item}"))
    for coll, item in S2_ITEMS:
        files.append((f"stac/{coll}/{item}.json", f"{ES}/{coll}/items/{item}"))
    return files


def _get(url: str) -> bytes:
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.read()
        except Exception as exc:  # network errors are retried, then raised
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"could not fetch {url}: {last}")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _gdal_env():
    import rasterio

    return rasterio.Env(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
        GDAL_HTTP_MAX_RETRY="4",
        GDAL_HTTP_RETRY_DELAY="2",
        GDAL_HTTP_USERAGENT=USER_AGENT,
    )


def _window(dest: Path, url: str, window_spec) -> dict:
    """Read a pixel window of a COG and write it with the source's metadata."""
    import numpy as np
    import rasterio
    from rasterio.windows import Window, from_bounds

    with _gdal_env(), rasterio.open("/vsicurl/" + url) as src:
        if window_spec[0] == "bounds":
            win = from_bounds(*window_spec[1], transform=src.transform)
            win = Window(round(win.col_off), round(win.row_off), round(win.width), round(win.height))
        else:
            win = Window(*window_spec[1])
        data = src.read(1, window=win)
        header = {
            "url": url,
            "driver": src.driver,
            "width": src.width,
            "height": src.height,
            "count": src.count,
            "dtypes": list(src.dtypes),
            "crs_wkt": src.crs.to_wkt() if src.crs else None,
            "transform": list(src.transform)[:6],
            "nodata": src.nodata,
            "scales": list(src.scales),
            "offsets": list(src.offsets),
            "units": list(src.units),
            "descriptions": list(src.descriptions),
            "tags": {ns: src.tags(ns=ns) for ns in sorted(src.tag_namespaces())
                     if ns != "DERIVED_SUBDATASETS"},
            "band_tags": src.tags(1),
            "overviews": src.overviews(1),
            "window": {"col_off": int(win.col_off), "row_off": int(win.row_off),
                       "width": int(win.width), "height": int(win.height)},
        }
        header["tags"]["default"] = src.tags()
        profile = {
            "driver": "GTiff",
            "width": int(win.width),
            "height": int(win.height),
            "count": 1,
            "dtype": src.dtypes[0],
            "crs": src.crs,
            "transform": src.window_transform(win),
            "nodata": src.nodata,
        }
        dest.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(dest, "w", **profile) as dst:
            dst.update_tags(**src.tags())
            if src.tags(1):
                dst.update_tags(1, **src.tags(1))
            dst.scales = src.scales[:1]
            dst.offsets = src.offsets[:1]
            if src.units[0]:
                dst.units = src.units[:1]
            if src.descriptions[0]:
                dst.descriptions = src.descriptions[:1]
            dst.write(data, 1)
    side = dest.with_name(dest.name + ".source.json")
    side.write_bytes((json.dumps(header, indent=1, sort_keys=True) + "\n").encode())
    return {"data_sha256": _sha(np.ascontiguousarray(data).astype(data.dtype.newbyteorder("<")).tobytes())}


def _pixel_sha(path: Path) -> str | None:
    import numpy as np
    import rasterio

    if not path.exists() or not path.with_name(path.name + ".source.json").exists():
        return None
    with rasterio.open(path) as ds:
        data = ds.read(1)
    return _sha(np.ascontiguousarray(data).astype(data.dtype.newbyteorder("<")).tobytes())


def window_specs(cache: Path) -> list[tuple[str, str, tuple]]:
    specs = []
    for name, tile, col, row, w, h in GLO30_WINDOWS:
        stem = f"Copernicus_DSM_COG_10_{tile}_DEM"
        specs.append((name, f"{GLO30}/{stem}/{stem}.tif", ("pixels", (col, row, w, h))))
    for coll, item in S2_ITEMS:
        stac = json.loads((cache / f"stac/{coll}/{item}.json").read_bytes())
        tile = f"{stac['properties']['mgrs:utm_zone']}{stac['properties']['mgrs:latitude_band']}{stac['properties']['mgrs:grid_square']}"
        for band in ["red"] + S2_EXTRA_BANDS.get(item, []):
            href = stac["assets"][band]["href"]
            specs.append((f"s2/{item}_{band}.tif", href, ("bounds", S2_WINDOW_BOUNDS[tile])))
    return specs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cache", type=Path)
    ap.add_argument("--allow-unpinned", action="store_true",
                    help="authoring only: record hashes of sources that have no pin yet")
    ap.add_argument("--refresh", action="store_true",
                    help="download every source again even when the cached copy matches its pin")
    args = ap.parse_args(argv)
    cache: Path = args.cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict] = {}
    problems: list[str] = []

    for rel, url in whole_files():
        dest = cache / rel
        pin = PINNED.get(rel)
        if not args.refresh and dest.exists() and pin and _sha(dest.read_bytes()) == pin:
            data = dest.read_bytes()
        else:
            data = _get(url)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        digest = _sha(data)
        manifest[rel] = {"url": url, "sha256": digest, "bytes": len(data)}
        if pin is None and not args.allow_unpinned:
            problems.append(f"{rel}: no pinned sha256")
        elif pin is not None and pin != digest:
            problems.append(f"{rel}: sha256 {digest} != pinned {pin}")

    for rel, url, spec in window_specs(cache):
        dest = cache / rel
        pin = PINNED.get(rel)
        cached = _pixel_sha(dest) if pin and not args.refresh else None
        info = {"data_sha256": cached} if cached == pin and pin else _window(dest, url, spec)
        side = rel + ".source.json"
        manifest[rel] = {"url": url, "sha256": _sha(dest.read_bytes()),
                         "bytes": dest.stat().st_size, "data_sha256": info["data_sha256"]}
        side_bytes = (cache / side).read_bytes()
        manifest[side] = {"url": url, "sha256": _sha(side_bytes), "bytes": len(side_bytes)}
        if pin is None and not args.allow_unpinned:
            problems.append(f"{rel}: no pinned data sha256")
        elif pin is not None and pin != info["data_sha256"]:
            problems.append(f"{rel}: pixel sha256 {info['data_sha256']} != pinned {pin}")

    text = json.dumps({"files": manifest}, indent=1, sort_keys=True) + "\n"
    (cache / "manifest.json").write_bytes(text.encode())
    print(f"fetched {len(manifest)} files; manifest sha256 {_sha(text.encode())}")
    for p in problems:
        print("PROBLEM:", p, file=sys.stderr)
    return 1 if problems else 0


# Pinned SHA-256: whole files by file content, windows by pixel content.
PINNED: dict[str, str] = {
    "census/cb_2023_us_county_5m.zip":
        "13b2bcdd81fee8476220793dd1023c4f1d2887945b5f66eef52afa98c99d2485",
    "coops/8632200_datums.json":
        "6dccb27fb54745c2176810e903246910f7cb386eea85811bded21f151a2782be",
    "coops/8632200_station.json":
        "1f2f3e63d8bae3c22fa04fec27de1df90e4f9d61574bbb85cd03bad96ccf0148",
    "coops/9412110_datums.json":
        "a304bd20052be0c3b3de9da09d88b0be919b463f2c7afd90358d13a11e0403d8",
    "coops/9412110_station.json":
        "ce1575cdb42ca3e5c0df96a434a77bb6f5318df28c41d1e88930c0d0271a0ded",
    "glo30/N42E001_andorra.tif":
        "02bb7115e39f23d8d83f99535575643c079f3b4e4cad2fd3ee14d1d0fd8f5f02",
    "glo30/N55E012_copenhagen.tif":
        "1ce3cf5799b7bf9a3feccb162685f33c8e259d8dd579c7cc56f7f90be46e0471",
    "glo30/N61E008_jotunheimen.tif":
        "14b7ba5a184aa28f91f7d3e4c9e5cd0f7095b083aa2a9bd0d3977026be7ff098",
    "glo30/N64W022_reykjavik.tif":
        "732de049e4318a537d94f4b2c965446097a4a99458ab16377f315c2bcea9e648",
    "naturalearth/ne_10m_populated_places_simple.geojson":
        "fd3fa867a320cbd5c5b6bb5bc550afeec2939fb2cef688e508007282a55ac42f",
    "naturalearth/ne_10m_rivers_lake_centerlines.geojson":
        "bb854a900ecbd3b408df46d5e16e3e0f974ba55993f9d8b5c26e855273c0905a",
    "nos/H10950.xyz.gz":
        "5465212ba56c74b39b5667e241435a37e9cfeef765e1f5ba169399cb3ae647e6",
    "nos/H10950_h93.htm":
        "78fa0cffe4e687d383b54976fc0852a8fb988b8ac7aaaf632e30a8dfa2e24b65",
    "nos/H11952.xyz.gz":
        "ab9bba0f244e618a9d8a28ffa8d28aced70240aa46b320d20405489ab55ec332",
    "nos/H12047.xyz.gz":
        "b177a8cdecd8cde42dcd8a6f106593f3c79d29a89f4a50c23b7c7039d589e98d",
    "nos/H12100.xyz.gz":
        "fba299bfbdf1b536aca7707ac2ef2b27d967300eab2d39913c5d16b0468461f6",
    "s2/S2A_29SQB_20211117_0_L2A_red.tif":
        "f0a32c2236ee4c40c647ea16937301765510a3d0bdbc9024a9fb7a8c2eecef2f",
    "s2/S2A_29SQB_20211207_0_L2A_red.tif":
        "53a1d88f7f99b50aec57a111dcbd478e76f6f18fcfc5452d0c286d1caddf68fe",
    "s2/S2A_29SQB_20211217_0_L2A_red.tif":
        "ae0c8ff1f922501c44f71f2d8138498994b7ecce9a2e4384e451feaf41c066fe",
    "s2/S2A_29SQB_20220106_0_L2A_red.tif":
        "26b702c32b2eaca7696d9fa6941543bc32ca7ee555ae5752778a9bb33dafb1ae",
    "s2/S2A_36MZE_20210128_0_L2A_red.tif":
        "d0d4186293956c79c59e0e7a83759c7d4b614fd668016f6c875f6394da49af58",
    "s2/S2A_36MZE_20210217_0_L2A_red.tif":
        "5431dba2a1f86495bf9fb39a82eeb48e274ead0ed08fdf249e1222411c26ebb6",
    "s2/S2A_T29SQB_20211117T111447_L2A_red.tif":
        "16158e902f043da63663d75446fe3e6b9338631251a2d3f4b90b276c9e3c9de0",
    "s2/S2A_T29SQB_20211207T111446_L2A_red.tif":
        "ac3cdc1830ebfee7c8b0e3010904d628181c65bb77c345f1424c609f169bb39f",
    "s2/S2A_T29SQB_20211217T111454_L2A_red.tif":
        "9e916fb9a964dca87a3d51eca957e5bc591d7d6126e1491376dfe7bab0428474",
    "s2/S2A_T29SQB_20230131T112016_L2A_red.tif":
        "ed3706952412c325b64ba1618d24ef71a1a97697beaa43f7011058c6791418c3",
    "s2/S2A_T36MZE_20230128T075439_L2A_nir.tif":
        "953a48788e1aecca5a31fd7195fb2fb5943b9d6fb057397a16c5b5c055a77087",
    "s2/S2A_T36MZE_20230128T075439_L2A_red.tif":
        "41f4b66b1d78b00473770d1d79e259cd2c3c219f1437f30a93a16147bb731d37",
    "s2/S2A_T36MZE_20240212T075431_L2A_red.tif":
        "cebc016b1ac975f9aae9a12320a8c0181b831ca9ce40f2936cb18110cf5a1513",
    "s2/S2B_29SQB_20220121_0_L2A_red.tif":
        "9af29269107a97b7e033d08d9a65125de1db5a58e32308e9314265a50b11615c",
    "s2/S2B_36MZE_20210202_0_L2A_red.tif":
        "f7db21db36b0af8b07610d4ef97cfe1ab2c954fc84ad0d5b3446bad099627dcd",
    "s2/S2B_T29SQB_20221227T111439_L2A_red.tif":
        "8aca636fa9c68417c67196bdf597821c13ad4d743cd040b91531df37bad334ba",
    "s2/S2B_T29SQB_20230106T111343_L2A_red.tif":
        "bcc28ed6a4bd697695db595fc97596a241ac3f919f2b8377f874a123155babe0",
    "s2/S2B_T36MZE_20230113T075436_L2A_red.tif":
        "4b6f108ba16ecdef4223324237eb4096bc092b3f7bcd5cd461042fd2aa4a4a25",
    "s2/S2B_T36MZE_20230212T075436_L2A_red.tif":
        "cff0bfb899fb5525fd865acd71d9fd892f291a3ef611391660d81750829cbac2",
    "s2/S2B_T36MZE_20240128T075432_L2A_red.tif":
        "1c2126fb1be6499c871efdee372bcc4b3d32fc16ee32ff82d2928e64d6c80df6",
    "s2/S2B_T36MZE_20240217T075437_L2A_red.tif":
        "c33965f50f0809fbaff1a0ff06da09dccd1f1dd536f51cb6a2f5bddd780e7085",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250301T120436_20250301T120501_058111_072D3D.json":
        "45e315b42c8a14f718d1701b8c558f2f1e414ca44b3ce5224dacc8297463ebce",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250303T235559_20250303T235624_058147_072EBE.json":
        "9dc03c969635e8ec5e257e7e81158549a301d44ef66d4b3ddef146b1d868c801",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250313T120436_20250313T120501_058286_073457.json":
        "b547addc31b6e22b5ae79ca5850cff1a8d377031e9754d442eddc4e2ae9d3a7b",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250325T120436_20250325T120501_058461_073B3A.json":
        "45b44fc8ead67ac08509ce90b99202f1a0adeaf8f02c15d1d85df333a56415d3",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250327T235600_20250327T235625_058497_073CA4.json":
        "e45ca0100ae2bc20f4e82c5f5108835c46da4c934c0bc39e2b8b17895d501af1",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250406T120436_20250406T120501_058636_07425E.json":
        "d2708042e98adbb05a86284adfab23cb2bd0105ad369ae9df65ab7ac210fd217",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250408T235600_20250408T235625_058672_0743D1.json":
        "0f1a5f10905e5e61abf53587faaac70b1831b4f8e3184541ee286c082078c6ca",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250418T120436_20250418T120501_058811_074987.json":
        "6e605004d8fd7f381a1680c87dd295e8c1e4436d46c499daaa2decb15ae5742d",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250420T235600_20250420T235625_058847_074AF9.json":
        "1f3b1afce7c0a35744e45440e703275fd8b261c2b060c23e40a8e993826a95c5",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250430T120434_20250430T120459_058986_0750A9.json":
        "93b302ce116fc70a59c93e3a6bbba9a2d0c903bd2dc5adc13e837741c5e71dd6",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250502T235600_20250502T235625_059022_07520A.json":
        "0ad9a8e2a18a85633580d9f46ab368628b881aa2c5958a443ba816ab7748b390",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250512T120436_20250512T120501_059161_075733.json":
        "5dbc1223529a3f9b151fd8a07de85ff806f15fff64316ae8db9899fa229c987f",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250514T235600_20250514T235625_059197_075872.json":
        "ad3d2aabefa618ba916db57daaf3d5974c9f386420ed3abd3661121433cf8095",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250601T045420_20250601T045445_059448_076126.json":
        "f0e578c18fdc6f392a19b1946df4c786fdcbaff0af5dc5e08a5c30e5cef2aa76",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250602T164244_20250602T164309_059470_0761EC.json":
        "f25eeab0a43aa95062fc9e8e7b2119725cd4dd401b4558fdd743067d6cdfaad9",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250606T050232_20250606T050257_059521_0763AB.json":
        "6c8f41a8081077844f7004985a5c19c21bfd2f8d590cb0b6dac6ffa0802ef39c",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250613T045420_20250613T045445_059623_076719.json":
        "d2ea10d28df83580b3a91ab27a67577b3ac835448738a2a0b0a50889569c91ba",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250614T164244_20250614T164309_059645_0767E2.json":
        "c2b42f21c1b38495b02d5b8bc1ab93c1328cfe2a9bd263f7826ebe90b9fa399f",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250618T050231_20250618T050256_059696_0769A8.json":
        "831f02b129a748a02497b34113fe2d24199cab0f733b5a43a3925c543b6b890c",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250625T045419_20250625T045444_059798_076D2C.json":
        "020262d174af2c5e1193a413ba3749fab63cba77ba5b5e48d026c65c269998f2",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250626T164243_20250626T164308_059820_076DF5.json":
        "5a5d9480b0b865e14ac14e136272f8272d6ca55a95a49130dc51c8116ae3c56d",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250630T050231_20250630T050256_059871_076FBE.json":
        "3ac5734e38fda2a40de5d7fa4ca10dc4adadec987babc38394eb421896055ba0",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250707T045418_20250707T045443_059973_07733B.json":
        "7313956ea1d0f27c7c76c3c6c03ca7e2cb1046b39de3c8f541bbe2935bdf6f39",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250708T164242_20250708T164307_059995_077403.json":
        "ea770630c8c798f5a643ca30a89017930082c4d1526416a46782830b85544392",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250712T050230_20250712T050255_060046_0775C3.json":
        "9ff1d05b3af8acc339b93ae698a64f1ea166eeaf398b8a64397aa01f5056f449",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250607T045313_20250607T045338_002672_005852.json":
        "956c3cf215f39a07016176a2aae53a2bc14edc495eaa3e15b2839e862e86802e",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250608T164125_20250608T164150_002694_0058F8.json":
        "dea379effa1ba94930a4ee0a47de151d48cf919eb66014238469fc1c2936b994",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250612T050125_20250612T050150_002745_005A73.json":
        "dbbc962efea9765356717b36aaa1a2b4c6306fbd99107920b40cbe2b51548971",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250619T045314_20250619T045339_002847_005D5F.json":
        "0d3baa262ff86fb29f043e207072455391f86a19ed339d904d8fd17bdac2e685",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250620T164125_20250620T164150_002869_005E08.json":
        "4997dd64c1f12f01a47b9b928b5a5ce03a5fecd16e7711ef959684d9861cdf3c",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250624T050126_20250624T050151_002920_005F7A.json":
        "13a0d92388f79c55b4f380a9dd1804aa77249c7f76b143e1d5630b2241662079",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250701T045314_20250701T045339_003022_00626A.json":
        "79877abfaa2a01ef894757457127b5b11ae9bfc6191f25a6568f1bfd17e4f688",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250702T164126_20250702T164151_003044_00630E.json":
        "ecedcd1b676b859a1a613cb77c46ba0090938a508951cec509f622e9e5f4161a",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250706T050126_20250706T050151_003095_006481.json":
        "3e56a1db93b310b8136d8defadbbab5ace5c0bc2b9419f2ca04132e05b493d0a",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250713T045315_20250713T045340_003197_006776.json":
        "6a911138b57a8ac94f5eeb255bbaa63e65f9fe6b4bc41f3f197d765925dc71ef",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250714T164127_20250714T164152_003219_006820.json":
        "ee49f925ba53fb13936c5f9fe146b29a3223bf0e9d89399157471d09f155eed8",
    "stac/sentinel-2-c1-l2a/S2A_T29SQB_20211117T111447_L2A.json":
        "f0dd42d119f29b5b977a55e529be7625dc28261e070e30c5ec829b57f9345608",
    "stac/sentinel-2-c1-l2a/S2A_T29SQB_20211207T111446_L2A.json":
        "fcb72f9595a075e5638c480e9eb2916fd7911a2980807318d2e8c864bdb1aa46",
    "stac/sentinel-2-c1-l2a/S2A_T29SQB_20211217T111454_L2A.json":
        "37cb12b7746c911ae85ddade5def3747268e87c477601650db949c8fcbe582be",
    "stac/sentinel-2-c1-l2a/S2A_T29SQB_20230131T112016_L2A.json":
        "b4c64ece36624f92baa0874f7aaae6cfc5ec8bcbe16f4b62004b56d8f4165131",
    "stac/sentinel-2-c1-l2a/S2A_T36MZE_20230128T075439_L2A.json":
        "f3b53e72538ac51afd09393ba8913167f26160193f1d19343e3e2d1cfb07cf82",
    "stac/sentinel-2-c1-l2a/S2A_T36MZE_20240212T075431_L2A.json":
        "dc6dc89a012e7ce9a9ea1c5ec580a35878343be0f17189ad3147d0d3c8035f54",
    "stac/sentinel-2-c1-l2a/S2B_T29SQB_20221227T111439_L2A.json":
        "dcc7e36146b4673e2dc928edafce5f5d0337f807498fb558b894433f34670276",
    "stac/sentinel-2-c1-l2a/S2B_T29SQB_20230106T111343_L2A.json":
        "d0bdce3ec68c69020b1148599e8bb16eccc21dd5ca1a480404ad3426ca471401",
    "stac/sentinel-2-c1-l2a/S2B_T36MZE_20230113T075436_L2A.json":
        "f4b64fbd047dff6eeb0d5c7e6c8dbcdac51d5c87ce2c797614299dbdff4fd9be",
    "stac/sentinel-2-c1-l2a/S2B_T36MZE_20230212T075436_L2A.json":
        "75330127cbc27a108587effc065c47b64235e49e138c6f7321b23f6881a96e72",
    "stac/sentinel-2-c1-l2a/S2B_T36MZE_20240128T075432_L2A.json":
        "6b81b290788195bf818e8471706f8974695836807dfd0a2fc43f4384ddcf6629",
    "stac/sentinel-2-c1-l2a/S2B_T36MZE_20240217T075437_L2A.json":
        "541d4eb545b53aaeecfcdb4a6c344a1fe9d329c25c973be7239e13fa52cd00b1",
    "stac/sentinel-2-l2a/S2A_29SQB_20211117_0_L2A.json":
        "1b578f62bbff7c259a448f6fc2d1dcac8bbbb252b3e80182bd08c6d9d66be54a",
    "stac/sentinel-2-l2a/S2A_29SQB_20211207_0_L2A.json":
        "08ee209dec098fda86afdc3f197e39ff203dae6424ea8031443aab8dabb54c17",
    "stac/sentinel-2-l2a/S2A_29SQB_20211217_0_L2A.json":
        "de76f970f27bd4c2b38fb86c1b2fd30c847803815a9d20d44d93627763df7e49",
    "stac/sentinel-2-l2a/S2A_29SQB_20220106_0_L2A.json":
        "fe68e15dc010bd69d751ce856c625c5dbd827695bbba54629d6773ab818016c1",
    "stac/sentinel-2-l2a/S2A_36MZE_20210128_0_L2A.json":
        "df3c2e020f7732bc95cfe5a186f15c7f940589c7e17f797184776df469722ef1",
    "stac/sentinel-2-l2a/S2A_36MZE_20210217_0_L2A.json":
        "137a8a832e15b0dc0feb60ba6f4412f8941a7da2230983acfd3c2013bbab7126",
    "stac/sentinel-2-l2a/S2B_29SQB_20220121_0_L2A.json":
        "1ce1943c65ef0e41eade1f13fbeb97572a74c9f1c7be4a291e6dcceabe654bd1",
    "stac/sentinel-2-l2a/S2B_36MZE_20210202_0_L2A.json":
        "5b38c45638522c840c957dc1de9c038128aaacc02744955918369c31bc01e929",
    "worldpop/bdi_ppp_2020_1km_Aggregated.tif":
        "a01b0118db7b23d15ac213049fa5284f203d6f75dc0a18d7094f58fe8f710a65",
    "worldpop/rwa_ppp_2020_1km_Aggregated.tif":
        "4f1b45e97c2c47b41ee99082607cb90f28cf506660893d09aaf657b92576fb87",
    "worldpop/swz_ppp_2020_1km_Aggregated.tif":
        "da022f8def52dbc43d722a3f3d78804a8c265f4e7e350eb8ef7dbde6ecba3322",
}

if __name__ == "__main__":
    sys.exit(main())

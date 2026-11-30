"""Fetch every public source of the T3 held-out set into a cache directory.

Usage:
    python fetch.py --cache DIR [--offline]

Every source is a fixed public URL that needs no account, key, requester-pays bucket or signed
URL. Whole files are stored byte for byte. Cloud-optimised GeoTIFFs are read as small windows
(at most 300 pixels per side) and written to the cache as GeoTIFFs that carry the source's own
CRS, transform, nodata, tags, scale, offset and unit labels; the source's own sidecars (tile XML,
STAC item JSON) are stored byte for byte beside them.

The SHA-256 of every fetched file is pinned in EXPECTED below. For a window the pin is on the
pixel content (`data_sha256`: dtype, shape, transform, CRS and raw pixel bytes), which does not
depend on the GDAL version that wrote the file; the written file's own SHA-256 is recorded in
the manifest as well. Two kinds of source are live services whose responses can gain fields over
time (NOAA CO-OPS metadata and Earth Search STAC items); for those a mismatch of the raw hash is
accepted only when the hash of the fields the cases rely on (`stable_sha256`) still matches.

`manifest.json` in the cache lists every file, its URL and its hashes; its own SHA-256 is the
fetched-file manifest hash.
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

UA = "terraproof-heldout-fetch/1.0"

NOS = "https://data.ngdc.noaa.gov/platforms/ocean/nos/coast"
COOPS = "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations"
GLO = "https://copernicus-dem-30m.s3.amazonaws.com"
WP = "https://data.worldpop.org/GIS/Population/Global_2000_2020/2020"
TIGER = "https://www2.census.gov/geo/tiger"
NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson"
ES = "https://earth-search.aws.element84.com/v1/collections"

SURVEYS = ["H11018", "H11190", "H11548", "H11605", "H11827", "H12024", "H12025", "H12216"]


def _nos_dir(s: str) -> str:
    return ("H10001-H12000" if int(s[1:]) <= 12000 else "H12001-H14000") + "/" + s


# GLO-30 windows: (name, tile, west, south, east, north) in degrees.
GLO_WINDOWS = [
    ("glo30_etna", "N37_00_E014_00", 14.955, 37.711, 15.035, 37.791),
    ("glo30_everest", "N27_00_E086_00", 86.885, 27.920, 86.965, 28.000),
    ("glo30_kibo", "S04_00_E037_00", 37.315, -3.116, 37.395, -3.036),
    ("glo30_aoraki", "S44_00_E170_00", 170.100, -43.635, 170.180, -43.555),
    ("glo30_keahole_w", "N19_00_W157_00", -156.080, 19.700, -156.000, 19.780),
    ("glo30_keahole_e", "N19_00_W156_00", -156.000, 19.700, -155.920, 19.780),
]

WORLDPOP = ["AND", "BRB", "MLT", "SGP", "LIE", "ABW"]

S1_ITEMS = [
    # Volga delta
    "S1C_IW_GRDH_1SDV_20250504T025759_20250504T025824_002175_0049F0",
    "S1A_IW_GRDH_1SDV_20250510T025916_20250510T025945_059126_075606",
    "S1C_IW_GRDH_1SDV_20250516T025759_20250516T025824_002350_004F4E",
    "S1A_IW_GRDH_1SDV_20250517T025050_20250517T025119_059228_075983",
    "S1A_IW_GRDH_1SDV_20250522T025915_20250522T025944_059301_075C15",
    "S1C_IW_GRDH_1SDV_20250528T025801_20250528T025826_002525_005422",
    "S1A_IW_GRDH_1SDV_20250529T025050_20250529T025119_059403_075F9E",
    "S1A_IW_GRDH_1SDV_20250603T025915_20250603T025944_059476_076227",
    # Lake Geneva
    "S1C_IW_GRDH_1SDV_20250504T172219_20250504T172244_002184_004A3B",
    "S1C_IW_GRDH_1SDV_20250504T172244_20250504T172309_002184_004A3B",
    "S1A_IW_GRDH_1SDV_20250510T172343_20250510T172408_059135_07564A",
    "S1A_IW_GRDH_1SDV_20250514T054336_20250514T054401_059186_075813",
    "S1C_IW_GRDH_1SDV_20250516T172219_20250516T172244_002359_004F85",
    "S1C_IW_GRDH_1SDV_20250516T172244_20250516T172309_002359_004F85",
    "S1A_IW_GRDH_1SDV_20250522T172342_20250522T172407_059310_075C59",
    "S1A_IW_GRDH_1SDV_20250526T054336_20250526T054401_059361_075E24",
    # Sundarbans
    "S1A_IW_GRDH_1SDV_20250502T235650_20250502T235715_059022_07520A",
    "S1A_IW_GRDH_1SDV_20250505T121219_20250505T121244_059059_075384",
    "S1A_IW_GRDH_1SDV_20250514T235650_20250514T235715_059197_075872",
    "S1A_IW_GRDH_1SDV_20250517T121218_20250517T121243_059234_0759B6",
    "S1A_IW_GRDH_1SDV_20250526T235649_20250526T235714_059372_075E87",
    "S1A_IW_GRDH_1SDV_20250607T235649_20250607T235714_059547_07648A",
    # Okavango delta
    "S1C_IW_GRDH_1SDV_20250504T170418_20250504T170443_002183_004A3A",
    "S1C_IW_GRDH_1SDV_20250511T165612_20250511T165637_002285_004D6E",
    "S1C_IW_GRDH_1SDV_20250516T170419_20250516T170444_002358_004F84",
    "S1C_IW_GRDH_1SDV_20250528T170421_20250528T170446_002533_00545B",
    "S1C_IW_GRDH_1SDV_20250604T165615_20250604T165640_002635_005747",
    "S1C_IW_GRDH_1SDV_20250609T170421_20250609T170446_002708_005968",
]

# Sentinel-2 L2A items: (collection, item id, lon, lat of the 64 x 64 NIR window centre).
VIENNA = (16.420, 48.235)   # Danube, Vienna
NEWYORK = (-74.050, 40.660)  # Upper New York Bay
TOKYO = (139.900, 35.500)    # Tokyo Bay
S2_ITEMS = [
    ("sentinel-2-l2a", i, *VIENNA) for i in [
        "S2B_33UXP_20211029_0_L2A", "S2A_33UXP_20211106_0_L2A", "S2A_33UXP_20211123_0_L2A",
        "S2B_33UXP_20220209_0_L2A", "S2A_33UXP_20220214_0_L2A", "S2B_33UXP_20220216_0_L2A"]
] + [
    ("sentinel-2-c1-l2a", i, *VIENNA) for i in [
        "S2B_T33UXP_20211029T095255_L2A", "S2A_T33UXP_20211106T100409_L2A",
        "S2A_T33UXP_20211123T095358_L2A", "S2B_T33UXP_20211218T095349_L2A",
        "S2B_T33UXP_20220321T100422_L2A"]
] + [
    ("sentinel-2-l2a", i, *NEWYORK) for i in [
        "S2A_18TWL_20211019_0_L2A", "S2A_18TWL_20211101_0_L2A", "S2A_18TWL_20211118_0_L2A",
        "S2B_18TWL_20211223_0_L2A", "S2A_18TWL_20220107_0_L2A", "S2B_18TWL_20220122_0_L2A",
        "S2B_18TWL_20220201_0_L2A", "S2A_18TWL_20220206_0_L2A", "S2A_18TWL_20220209_0_L2A"]
] + [
    ("sentinel-2-l2a", i, *TOKYO) for i in [
        "S2A_54SUE_20211113_0_L2A", "S2A_54SUE_20211203_0_L2A", "S2A_54SUE_20220102_0_L2A",
        "S2A_54SUE_20220201_0_L2A", "S2B_54SUE_20220206_0_L2A", "S2A_54SUE_20220211_0_L2A",
        "S2B_54SUE_20220216_0_L2A", "S2A_54SUE_20220221_0_L2A"]
]
# Plain NDVI scene: red and NIR windows of 200 x 200 pixels (2 km) over the Prater, Vienna.
S2_NDVI = ("sentinel-2-c1-l2a", "S2A_T33UXP_20211106T100409_L2A", 16.400, 48.205, 200)


def files_plan() -> list[dict]:
    plan: list[dict] = []
    for s in SURVEYS:
        plan.append({"name": f"nos/{s}.xyz.gz", "url": f"{NOS}/{_nos_dir(s)}/GEODAS/{s}.xyz.gz"})
    plan.append({"name": "nos/H11190_h93.htm", "url": f"{NOS}/{_nos_dir('H11190')}/GEODAS/H11190_h93.htm"})
    plan.append({"name": "nos/hyd93_format.htm", "url": "https://www.ngdc.noaa.gov/mgg/dat/geodas/docs/hyd93.htm"})
    plan.append({"name": "coops/9447130_datums.json", "url": f"{COOPS}/9447130/datums.json?units=metric",
                 "stable": "coops_datums"})
    plan.append({"name": "coops/9447130_station.json", "url": f"{COOPS}/9447130.json", "stable": "coops_station"})
    tiles = sorted({w[1] for w in GLO_WINDOWS})
    for t in tiles:
        plan.append({"name": f"glo30/Copernicus_DSM_10_{t}.xml",
                     "url": f"{GLO}/Copernicus_DSM_COG_10_{t}_DEM/Copernicus_DSM_10_{t}.xml"})
    for iso in WORLDPOP:
        low = iso.lower()
        plan.append({"name": f"worldpop/{low}_ppp_2020.tif", "url": f"{WP}/{iso}/{low}_ppp_2020.tif"})
    plan.append({"name": "tiger/cb_2023_us_county_20m.zip", "url": f"{TIGER}/GENZ2023/shp/cb_2023_us_county_20m.zip"})
    plan.append({"name": "tiger/cb_2023_41_tract_500k.zip", "url": f"{TIGER}/GENZ2023/shp/cb_2023_41_tract_500k.zip"})
    plan.append({"name": "tiger/cb_2019_41_tract_500k.zip", "url": f"{TIGER}/GENZ2019/shp/cb_2019_41_tract_500k.zip"})
    plan.append({"name": "ne/ne_10m_rivers_lake_centerlines.geojson", "url": f"{NE}/ne_10m_rivers_lake_centerlines.geojson"})
    plan.append({"name": "ne/ne_10m_populated_places_simple.geojson", "url": f"{NE}/ne_10m_populated_places_simple.geojson"})
    for i in S1_ITEMS:
        plan.append({"name": f"stac/sentinel-1-grd/{i}.json", "url": f"{ES}/sentinel-1-grd/items/{i}", "stable": "stac"})
    for coll, i, _, _ in S2_ITEMS:
        plan.append({"name": f"stac/{coll}/{i}.json", "url": f"{ES}/{coll}/items/{i}", "stable": "stac"})
    return plan


def windows_plan() -> list[dict]:
    plan: list[dict] = []
    for name, tile, w, s, e, n in GLO_WINDOWS:
        plan.append({"name": f"glo30/{name}.tif", "url": f"{GLO}/Copernicus_DSM_COG_10_{tile}_DEM/Copernicus_DSM_COG_10_{tile}_DEM.tif",
                     "bounds": [w, s, e, n], "bounds_crs": "EPSG:4326"})
    for coll, i, lon, lat in S2_ITEMS:
        plan.append({"name": f"s2/{coll}/{i}_nir_window.tif", "item": f"stac/{coll}/{i}.json", "asset": "nir",
                     "center": [lon, lat], "half_m": 320})
    coll, i, lon, lat, size = S2_NDVI
    for band in ("red", "nir"):
        plan.append({"name": f"s2/{coll}/{i}_{band}_ndvi_window.tif", "item": f"stac/{coll}/{i}.json", "asset": band,
                     "center": [lon, lat], "half_m": size * 5})
    return plan


# ---------------------------------------------------------------------------------------------
# Pinned hashes (filled from the first fetch, 2026-11-30).
EXPECTED: dict[str, dict] = {
    "coops/9447130_datums.json": {"sha256": "1d8cd5624607384fb64dca8eaad378492147ebb381e1a66e532f1657327b48ba", "stable_sha256": "31083a4990b40647af40514f975be8b866e6b779c67f661e7932d886331c7885"},
    "coops/9447130_station.json": {"sha256": "dedd3ed6842fac96770bf4ec318ab495d1f3fdc7d0f93394966108739ced2131", "stable_sha256": "f9a9baa2ca66262d67a452875bb71af89f5b188db4f91122477b636d21665bd6"},
    "glo30/Copernicus_DSM_10_N19_00_W156_00.xml": {"sha256": "865c0fadb0be9ae76d5c4ab1934cf808d36fd1c64c049c130c7193d80d690169"},
    "glo30/Copernicus_DSM_10_N19_00_W157_00.xml": {"sha256": "e6c2b55efdd0503309c8802d1d77724b59679b4671491c2c3be20c2a42ae5f90"},
    "glo30/Copernicus_DSM_10_N27_00_E086_00.xml": {"sha256": "dde5f33704d412bc5a8e0e06e211024c097f9e5dbf3585040a29cf13f6475b2a"},
    "glo30/Copernicus_DSM_10_N37_00_E014_00.xml": {"sha256": "9e7fc143acd72010195474f40554a4a71a17dfc68566de50c477d520b6705373"},
    "glo30/Copernicus_DSM_10_S04_00_E037_00.xml": {"sha256": "9ff20be84e4415b34152b0a866a3a3961495c6b4c3252d8c9ebc79cf07176dbb"},
    "glo30/Copernicus_DSM_10_S44_00_E170_00.xml": {"sha256": "99cd45db26e6a8531069d65ba931857beeb79c0cfce9a11260d47c4a33b1539f"},
    "glo30/glo30_aoraki.tif": {"sha256": "ed9c3de2e1b90fbd2e9ac1d88c2c614b7e69d1698d4f5b9fe4ed99ca63e3a232", "data_sha256": "df4ea7f837798187279e51c87eb8c65ac4f7fe1b873d17c4c830ec0d547b4307"},
    "glo30/glo30_etna.tif": {"sha256": "6a30dfcdab7c85d598c1194912f6c985ffc1b7869c74808a640d7cff970dba91", "data_sha256": "91f897c8e67b246988f30285756ee63cb06188d02458332eb298ecd385acfe4c"},
    "glo30/glo30_everest.tif": {"sha256": "6b35274b782c10fee7af462ca38c18b3a6172a57df61bcbc499e1c59a1a942a9", "data_sha256": "ea52b6b306710ec50e2034e5be4cd5cdf118cbedd7b6b055d7f14b1b18cc9a00"},
    "glo30/glo30_keahole_e.tif": {"sha256": "859c152d747503a93552ea6c73063b95fd08d6b1342258032d465078b6f48b16", "data_sha256": "483156888a3e75407f65db0521f90d3a25621b92d14c9d87f5ebadf422e481ff"},
    "glo30/glo30_keahole_w.tif": {"sha256": "f613e46ec8db564b4e1b13fcaa8e02856d7a9044b2c2457c8cea7f49d067e939", "data_sha256": "1b98df4909299ae103c38813b2f9ce18ea4344d2e2785326ab23d690331b59c7"},
    "glo30/glo30_kibo.tif": {"sha256": "996e608ddae37e59ab08abf4e37bdbc310068d4706d8d59bc865dc696f90214a", "data_sha256": "dbe0664fd00eb735dc4a38524decd0b4544a1de8244a9f3291a7683c9474b83c"},
    "ne/ne_10m_populated_places_simple.geojson": {"sha256": "fd3fa867a320cbd5c5b6bb5bc550afeec2939fb2cef688e508007282a55ac42f"},
    "ne/ne_10m_rivers_lake_centerlines.geojson": {"sha256": "bb854a900ecbd3b408df46d5e16e3e0f974ba55993f9d8b5c26e855273c0905a"},
    "nos/H11018.xyz.gz": {"sha256": "c24484340606acad61694f43b00e2ce9e41f78e100ee0ce86b3187a2cc5796d0"},
    "nos/H11190.xyz.gz": {"sha256": "506c72f64cb4f844088b53d5ce4fb8b4e9b3dda6ffeb60374fc0ec554bc373fb"},
    "nos/H11190_h93.htm": {"sha256": "19ae61d08cfddebbc262b9ee5a49dc97a2e55efbb19e394434fe43d5e389fde2"},
    "nos/H11548.xyz.gz": {"sha256": "192ea4f3a93726907ed6050cc5b2cf32a2d08b010349af1b60d3f58b11ea29c3"},
    "nos/H11605.xyz.gz": {"sha256": "42809c595f877937f06e5fd0fac93e05a4578d68e9e730ad4b2456ff0a6a284b"},
    "nos/H11827.xyz.gz": {"sha256": "3a9cc8becf7c2be057cc39d05b859383093e1acae168f7034695f25ff757b987"},
    "nos/H12024.xyz.gz": {"sha256": "3f99176bc89443f41710de3a8189dd12b47dbb022de594c9b0acb48ff28b347c"},
    "nos/H12025.xyz.gz": {"sha256": "77fdc0dcaefc8094d8b3cc90461d7c8d0c4dd72835a07adf144916f0fa1265f4"},
    "nos/H12216.xyz.gz": {"sha256": "4a375326ec2b398090182138be98dea70fbc1789e5b698e1ef8b315e24192607"},
    "nos/hyd93_format.htm": {"sha256": "bda4c2cff5862a4818b67ce8cc37175aba32ea39aa289fe5eddcc953fbda846d"},
    "s2/sentinel-2-c1-l2a/S2A_T33UXP_20211106T100409_L2A_nir_ndvi_window.tif": {"sha256": "83f78da5e9df091d284224a551ccca163acd55aec77cf5c2d8c9278fe7f430a2", "data_sha256": "84fd291b25b8236900d5f8fc7e650917e84c6a60a31b0001ccd8f8fe0ccb56d5"},
    "s2/sentinel-2-c1-l2a/S2A_T33UXP_20211106T100409_L2A_nir_window.tif": {"sha256": "da11f5d833bd9e1f72229c1f2f2a9eee7e40902792fb7f6b278afcc8a4be5735", "data_sha256": "01229084e824858d4c746badd384340ef75f80aad2bab05d38390b46a1f651f2"},
    "s2/sentinel-2-c1-l2a/S2A_T33UXP_20211106T100409_L2A_red_ndvi_window.tif": {"sha256": "145976c9a2dec867eacbbef3d46eecc9cd1278313e8c0009fc4d39c53ef95e0a", "data_sha256": "39c262a34ed5128d46bb0a9b835b1d4e3ad85e60a2b282218f4a3fd004498194"},
    "s2/sentinel-2-c1-l2a/S2A_T33UXP_20211123T095358_L2A_nir_window.tif": {"sha256": "0ba7eecba39b4ca9f39dfde3ef17c029b26e14d22aa7613abdfccd3a20615d3b", "data_sha256": "441a97e86be6aaeadf9624d20b15dfa3757fe819fe5c6d89deb674265a70377b"},
    "s2/sentinel-2-c1-l2a/S2B_T33UXP_20211029T095255_L2A_nir_window.tif": {"sha256": "13452f8b83143fc2f4f9032dd0f7b7a127a5021fdfd4267ae064ff79f036ebbc", "data_sha256": "71480613fed412caf1538979bd5747e16d0a8a8d30435134084dc3a89fd754f5"},
    "s2/sentinel-2-c1-l2a/S2B_T33UXP_20211218T095349_L2A_nir_window.tif": {"sha256": "a6765400c0f30a5f31a775fe20255216b05bedaadadc75b9baa7e7d67ad5c078", "data_sha256": "b95f638852126e7fcffb01cd4a2dbdf6968e6182388180387590dae9b63dde78"},
    "s2/sentinel-2-c1-l2a/S2B_T33UXP_20220321T100422_L2A_nir_window.tif": {"sha256": "d7ee52fbf019da4dd60997119a4ded2edecbb6595bf6fff7ab3403ff23027d0e", "data_sha256": "562419b5560f4df6c6213abe3d7f23c2c4181d0aabe952aa70a142269393f254"},
    "s2/sentinel-2-l2a/S2A_18TWL_20211019_0_L2A_nir_window.tif": {"sha256": "b7acef1f6f25aee8604e0028c81f823f76d60221a18d20736efadab49693b1c5", "data_sha256": "39da8287bcd2eeb840e433acb8afbfee5874922d7f7679ebabaa69dcd3f8fbc5"},
    "s2/sentinel-2-l2a/S2A_18TWL_20211101_0_L2A_nir_window.tif": {"sha256": "3e80180f7a03ce16c6a4f77421cd8eede2b7dcfaa0743cd3fc97ef13ebb64e8f", "data_sha256": "9e3c78e970700e0cd38dd30c4a2c4d3c1fc4c3fb77986bcd63aeb8a614eb4adf"},
    "s2/sentinel-2-l2a/S2A_18TWL_20211118_0_L2A_nir_window.tif": {"sha256": "f4248f341da81096aa353cf77a20bd6d822a357999a88ba71418e1872fa370d0", "data_sha256": "458fc285114c835bef291266869ce1059506f86f3ff203a07af320057f36c4da"},
    "s2/sentinel-2-l2a/S2A_18TWL_20220107_0_L2A_nir_window.tif": {"sha256": "b668f0f4fbe8f055bc5c2a9fa47c8710f78ba8d9827a202bd4368ec1f020218f", "data_sha256": "9259aef6626de89802d82a8dd884d6fde3b366c1569c0478c2ef2e57b4d64d00"},
    "s2/sentinel-2-l2a/S2A_18TWL_20220206_0_L2A_nir_window.tif": {"sha256": "cea420cec007114cdc9349bf527b4545e03bf010fb52a5a86a9695d1899a5aea", "data_sha256": "b02545e2a35acffc4cb7c21aa2cc4a8638d1d47ea2aa1f5d46ca30d56ba0ba03"},
    "s2/sentinel-2-l2a/S2A_18TWL_20220209_0_L2A_nir_window.tif": {"sha256": "0b9c06e7d4939fa082717bd6eb519f08bb917c51dab96838e074b8aa628da2c5", "data_sha256": "cf36ecbf64e52e84deaa7dc450ed94a74517507003dafed0a8dc9ad6efd058a2"},
    "s2/sentinel-2-l2a/S2A_33UXP_20211106_0_L2A_nir_window.tif": {"sha256": "afa7d731667f29d5127bdf7275ac84a984c94a7ff16f8ca2e0fb31ab140d597e", "data_sha256": "eaacfb7a9fc7776518bdbaed3f0a1b41b0d3b8ec535487aa627aa2c72e59f9cf"},
    "s2/sentinel-2-l2a/S2A_33UXP_20211123_0_L2A_nir_window.tif": {"sha256": "c4a7f7886ceb0bedc0e9351e70063b6f8c82de8fd4fd8240926f2898eb166762", "data_sha256": "4705f5789aec259710ad417deb6e9009dc5ef157bd0545ad0a76d11904695515"},
    "s2/sentinel-2-l2a/S2A_33UXP_20220214_0_L2A_nir_window.tif": {"sha256": "7195188ce0db910842a1f546c3d194c5a7da4e515677d0092c21d49f9829db1a", "data_sha256": "32ef2d27d0ab4ff6ec68bb9ff211a4a55bba84172407bfa236d3be68bf34bc58"},
    "s2/sentinel-2-l2a/S2A_54SUE_20211113_0_L2A_nir_window.tif": {"sha256": "b133b9bcaae60e742a42908e0326536ff78d0ba8c4cc54a15ce4c3c2515ae521", "data_sha256": "b4770eb81d0e48e108ea179b9217141e0799b83bcb0feed6ea9994748202d339"},
    "s2/sentinel-2-l2a/S2A_54SUE_20211203_0_L2A_nir_window.tif": {"sha256": "d723dbb72e05f83f8404adeb68bf9831e494a8a7d39b863bf46f2176b971cc2d", "data_sha256": "e056aa051aeb70450953e318679ae6a6868fc73dab1405477418da9cbed02eb1"},
    "s2/sentinel-2-l2a/S2A_54SUE_20220102_0_L2A_nir_window.tif": {"sha256": "fb45587f9b40cc1a329ffaf7a231b2fa7cc4f69ac4c2b935d6e913aa9adf4859", "data_sha256": "90349f61b323e8ce1b0bc82904a6efcda37d1bd2c70c5e9fab2d1760a5090811"},
    "s2/sentinel-2-l2a/S2A_54SUE_20220201_0_L2A_nir_window.tif": {"sha256": "a4b8a0c599251dbebbe1e1f80a568a5ba89bf7f3e22e7ee8f2a758568dc4c296", "data_sha256": "5f22e101cd006ed0debf7efc8e620718bd0105787684d492762f8c2c01d2b1e8"},
    "s2/sentinel-2-l2a/S2A_54SUE_20220211_0_L2A_nir_window.tif": {"sha256": "a0351ac1f328037e5b625b33a9a4cef8d9f95a57320e7df269a74ffcebf8cf88", "data_sha256": "470163ad814df0e35870351cfc0001c714223795031504c67da526ef1fe39305"},
    "s2/sentinel-2-l2a/S2A_54SUE_20220221_0_L2A_nir_window.tif": {"sha256": "f9dfab6c087eb91be52a59441d6158b60b75232b67abd1db6ec76c460182cb39", "data_sha256": "6c048b607951c9ba3d47dd0e4b0bc8d7cef972a83405da065fc4bd5ea7603308"},
    "s2/sentinel-2-l2a/S2B_18TWL_20211223_0_L2A_nir_window.tif": {"sha256": "e0f72f7e17df023d7ca67d42a842d8172cf9b174fe7c1b6910a18de35dd01b20", "data_sha256": "19e66adc16c1ff45c5695caff943820489f35c555c07d38873d3b7e2e53a5d4f"},
    "s2/sentinel-2-l2a/S2B_18TWL_20220122_0_L2A_nir_window.tif": {"sha256": "1b0e0c8e0f3bfc5b75eacde97eaafcbaa12fe40552f61f24571349b128f977b6", "data_sha256": "0989ecce2a5738380073edf800a0ee42eca3dd45a8c7a2d0e52303ff9a2494cd"},
    "s2/sentinel-2-l2a/S2B_18TWL_20220201_0_L2A_nir_window.tif": {"sha256": "9e68f5e023e32eae36dfad35af802ad0e84e865250fda56d99ee0cc3bda34ae4", "data_sha256": "92491bf2eea394233a125aedd183af6cf3a879a4201a4cfd98840e0bd7966d87"},
    "s2/sentinel-2-l2a/S2B_33UXP_20211029_0_L2A_nir_window.tif": {"sha256": "a11e00d44e010c0f9090b8809dc3e47fc980ae0b3a3bf33d56c12fa4e2460454", "data_sha256": "b24420754d971d9d93327deaed8bc28e99bd88f0009b9ba2502ba26ead4867a7"},
    "s2/sentinel-2-l2a/S2B_33UXP_20220209_0_L2A_nir_window.tif": {"sha256": "b7cf94200a037cabf82417dc1563fee56348d98177e72664c8bec21b2e7eab93", "data_sha256": "94cc5ef19291aec52eceb59e7db7a56e5cf4a5bade85e1bf2886a2c6ebbc1319"},
    "s2/sentinel-2-l2a/S2B_33UXP_20220216_0_L2A_nir_window.tif": {"sha256": "e0997ea9c0da5c78c764b909f2bb9b9faaa545db1d5777313cf63fd610daed3e", "data_sha256": "33b54ef342d1da9fd207d8f8773383f2bd0195e88a626b2404cb8966106632a4"},
    "s2/sentinel-2-l2a/S2B_54SUE_20220206_0_L2A_nir_window.tif": {"sha256": "64956866bf2b065d0d4103eea74935d4e57151bd63b41b2a83f41729a9a143e8", "data_sha256": "5c1dfb28911f460bcc4826a67b721f8c61e672257d83a18507feaf865993da4c"},
    "s2/sentinel-2-l2a/S2B_54SUE_20220216_0_L2A_nir_window.tif": {"sha256": "1c6a6f29a7d607a82227fad2f65125e0de98b3fcd490459f1121db8e541a7e35", "data_sha256": "c45bb84c0aaf6367cc40ac28ea771d5ec7e0491b11d6b68538ee23fe57f81c66"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250502T235650_20250502T235715_059022_07520A.json": {"sha256": "882936a1f1833a524edcaf97ba330e846733e3bfad792c237235f7ab7efc939b", "stable_sha256": "a16b849fadf53be314afadc24cfdcc6fd98b0101f4f4f42adc067cab3859cd6d"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250505T121219_20250505T121244_059059_075384.json": {"sha256": "02bc6f30e79a807a51a949ca8b9a61e7e10020aca85bbee78c6f24c4db3004f7", "stable_sha256": "61efd208968918d79a448422627d561ba37cd5283826d8df9ff89e517b852798"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250510T025916_20250510T025945_059126_075606.json": {"sha256": "3394f959a3acaace167069003f8223ccae886928d1ab3b8844aef5937d43b80a", "stable_sha256": "e4b35b1a88c5593738610abfe1902d55b5b44e6a83d84d5fa5dae8ccbc609ae8"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250510T172343_20250510T172408_059135_07564A.json": {"sha256": "a44659b0fe91536598b367734816309cd432501d432b61395d0f375298149f5a", "stable_sha256": "2ca6d149118fa9036557226704feb69db856d7abdd96edc36e766bcff3778285"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250514T054336_20250514T054401_059186_075813.json": {"sha256": "2e2524157d447fc20138b444dadebf18b62a346adeddef31603689e81c3e49f2", "stable_sha256": "10a26370714317cdde173004a22b8f67e3122bc264448d63e887962c69e91f35"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250514T235650_20250514T235715_059197_075872.json": {"sha256": "5c5db141acbef0d9942a66a76103fdb04bcd14637aea443c866807628a2828a1", "stable_sha256": "b94210eeb0f8b0680717a81075a73a4402a87a503530fc5b6c772f636bad0d8f"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250517T025050_20250517T025119_059228_075983.json": {"sha256": "c8bce0dd71a3ecb462b232461fb545b7f3f1cae66e55f529b32d990592e1fe2b", "stable_sha256": "73a57861ce7f3a48caeda742f9c1dda2bce1b309d6ea901b4cb5bc0b8318856b"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250517T121218_20250517T121243_059234_0759B6.json": {"sha256": "8f9c2f605440f8a335846ae345f730f735aef2db842cd3cbc9d90cce64b7139c", "stable_sha256": "016b87979133adbf6eea45b0ce30eca2cd7a7a8f3c715a8fb7fc3e4904e3240d"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250522T025915_20250522T025944_059301_075C15.json": {"sha256": "f3331234e03a5c82b6b742a94d860e7d8c024d0f94e7fe1f1d82b72734ebef78", "stable_sha256": "f65cba90be839fb50796906935d74ff589569b936ff9cf393ae287e42c0601c1"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250522T172342_20250522T172407_059310_075C59.json": {"sha256": "66bd1166ee9f14dfa04096aa6e95c597c0d4b89bb573f31057c0e02ded03e75e", "stable_sha256": "7e0a92a6d9f317f83d7c61f7de087a9f0db4beab7f189bc32e286bdcf05fbcb7"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250526T054336_20250526T054401_059361_075E24.json": {"sha256": "3021540125d4a768bf20566fc68d0cea33b906b893bffead57f62f8791e82901", "stable_sha256": "124efde943257db27d959c6e7b6e5fafc541c4d40842e900aa55983508455cee"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250526T235649_20250526T235714_059372_075E87.json": {"sha256": "0e23ffd9f90f59e9d6ca464892dac3c6b11d8144bf4dd64489574b8c1c174524", "stable_sha256": "021aa245b7813b94122f3bbf95ad240785a78bf0f5be692007a47906ae03e1dd"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250529T025050_20250529T025119_059403_075F9E.json": {"sha256": "898600779c8dbbeb407c58cc91b044789996bf3a51a1b29aca2f5deee71e5342", "stable_sha256": "c1a03a68595a3d64152eb44d1d75cf6bf0d1bbfbe466b8224884f8042a09845a"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250603T025915_20250603T025944_059476_076227.json": {"sha256": "cabe59c33eaff7101336c3dce195d6073c2d91d6d9dfcc224d34476e5e605570", "stable_sha256": "185d8839728120ff3958ca61572b99ef7e8bbccc68b99c8e0b819e25fab33e64"},
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250607T235649_20250607T235714_059547_07648A.json": {"sha256": "077ab9bab2af7d3561b5c9c9b5fd103e6ef0becbfcc025791ac2b225e3f903ce", "stable_sha256": "83d170015f2173537060d209056cd8ab9cbb98e9de5864ac1798c6f8e40f53ed"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250504T025759_20250504T025824_002175_0049F0.json": {"sha256": "2097392fa35a348cdc155c5f4a81a4c28fe3876ca997be664acdf9b783c40f42", "stable_sha256": "c7e8e5d8975cfead3589cb9747191d4985be0ec9937398961e68addd9bba6a43"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250504T170418_20250504T170443_002183_004A3A.json": {"sha256": "fd3d139afd41f294dca7cbb44744ce5664450c75dbec2be289f30b99aba72a2a", "stable_sha256": "77864e95c3fb7d7aa7a9c7af41a1c090fc6c6c711fa9ebf4747b975ba94c2168"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250504T172219_20250504T172244_002184_004A3B.json": {"sha256": "9b42f3024c5f7ccb16da54f226a2b15b2e7bfb1b3e568d02ffefa093eb903e80", "stable_sha256": "640dd447acddc4f8fffd120af040011623cdebc29ffd67589203d9df9a39fb0a"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250504T172244_20250504T172309_002184_004A3B.json": {"sha256": "7723efd6d293c3c6f7724e719ce9c8b8388484f57981e68c18dd702e4941b4f0", "stable_sha256": "935ea9b50d439add94af283a20d047510694ad72fb783e79677615d288dc12a4"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250511T165612_20250511T165637_002285_004D6E.json": {"sha256": "cca37b14fd26adbd51f8b49802ad613e57667b5b9377f678f7a6e562253a54bf", "stable_sha256": "f149c45bdda89c8a49a19e990aa38018b8e6cf2e4544f326d046b476042445e6"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250516T025759_20250516T025824_002350_004F4E.json": {"sha256": "50f512d74fdc596ea2981edc7ec9852595e86b8081af695ee810fc5218e07819", "stable_sha256": "a1a6c7f6adda14cff095557309c868989d6cf8be0bd8e028b6de999ad3dbe719"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250516T170419_20250516T170444_002358_004F84.json": {"sha256": "badef2ae9183b134e009379be7f780cef95d2d25fe4c618212e4ddd45cbc813c", "stable_sha256": "6b061c638119850f352261212380202714033186be0c31254014ab27b5c2af1b"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250516T172219_20250516T172244_002359_004F85.json": {"sha256": "88c522a2fdd6bec75b063d00f53fbbfec2724ae2cefd9dc8d87ded2b8fa44fa2", "stable_sha256": "400c0df3d08d6b181e3004d1d6e66279905e082e652c5b060dc8456d96141546"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250516T172244_20250516T172309_002359_004F85.json": {"sha256": "9d70a23758fedc48d13bec828248297a32664603652cd8c1bc1ec20de704bf80", "stable_sha256": "13413c8b69c5591d9962c172bc4d483a8afc66373fa1ac519d6821dcd97f5713"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250528T025801_20250528T025826_002525_005422.json": {"sha256": "cd123eaa08a5913346aa5f9cd5abc8b2f5ed98123e1067d819c904c6dc5d3092", "stable_sha256": "d64460fbae4b5f3bbef84e109a9fc10e58ccc0ab297f684bb5257aca3701b6bd"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250528T170421_20250528T170446_002533_00545B.json": {"sha256": "2ed704a9fe49af9c9ff9c4786ddbf70a7b0e192d346561a8396f24385d1ddebb", "stable_sha256": "2af02f40c560e49a9ce842e1bd90a08d3df5fdd244d8924e1aa9d3ad9307bb00"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250604T165615_20250604T165640_002635_005747.json": {"sha256": "b177e016fccd6da67fc0943095734f6545d79846946cad139adf32a35004d175", "stable_sha256": "535e28b464e448c4cbc5887a6ebadd2ce0ec6cacfd311d062040a039c5ad6f4d"},
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250609T170421_20250609T170446_002708_005968.json": {"sha256": "795f7be512c30a2f903d7648f22c1780d0578e897bbc339cd8b6c341d9bd516c", "stable_sha256": "5965247b432b682dd59fe868ba9a8c1790a7593446633f35ccb4c8f4728c7259"},
    "stac/sentinel-2-c1-l2a/S2A_T33UXP_20211106T100409_L2A.json": {"sha256": "ceea0be32fc057136e8262722e48ef34cba078540da18ee63062d52ec8118ac9", "stable_sha256": "222c20c454ebc3b5b5d31ba37c6afd3e66534e0ebf0032fec6df0ebee785617d"},
    "stac/sentinel-2-c1-l2a/S2A_T33UXP_20211123T095358_L2A.json": {"sha256": "4810f07dcdb9d3a5b30f5d61e94a6d21a19749b9b731d050f553f4fafca3db01", "stable_sha256": "993391cfaffd00b3e2aaabdd0717d637bfe03745cbb1857a87bc365780a9edea"},
    "stac/sentinel-2-c1-l2a/S2B_T33UXP_20211029T095255_L2A.json": {"sha256": "65f3f7526d81906efae04b7f27946e4f96dcf25a23823fdd12effc096c2aab2b", "stable_sha256": "f9a4b0fb7c055f882e12e25c2ce8b51d750e04f2d5eac07dc58c7e42dc86cb26"},
    "stac/sentinel-2-c1-l2a/S2B_T33UXP_20211218T095349_L2A.json": {"sha256": "08f099188cac7abfb6fc2d091a97a124633609869bf6859741ac03fbdced6bc6", "stable_sha256": "273d9fc17916f3277fba41b945a0eb927ac05563e028deb2fa88ddb8c979e321"},
    "stac/sentinel-2-c1-l2a/S2B_T33UXP_20220321T100422_L2A.json": {"sha256": "8203148048ef80d41b4f01494bd40dccd4e09f9052adbfa8163b699a64da6bf0", "stable_sha256": "6350eaf93ef5db67e104f32b61cfc640fc831cef099b9d547792b3b6a36b4737"},
    "stac/sentinel-2-l2a/S2A_18TWL_20211019_0_L2A.json": {"sha256": "bfa44dfc85fcf07cc445728e3385ab6838681fd5d741f07e9ec07aca905d1c9e", "stable_sha256": "dab1b94f09ff4cbb7338713078bdb36094051359296ca9e99c6b32e4203ff691"},
    "stac/sentinel-2-l2a/S2A_18TWL_20211101_0_L2A.json": {"sha256": "4ca69c8800f19b8a25e5e02c6b688295a037f71402ff9e30d34614707a316468", "stable_sha256": "d48ef4150f2a7d9c44e48132231651a3f9e5d8010bfa54736913d75151d1f840"},
    "stac/sentinel-2-l2a/S2A_18TWL_20211118_0_L2A.json": {"sha256": "cc372b298ec38fe62f16aa335ff03ca2c55647bbcbab170c05c0f7a1727bd166", "stable_sha256": "82f28da478195af42a7071d3b1e941af5e6e46280801b0009f11ee2be9453def"},
    "stac/sentinel-2-l2a/S2A_18TWL_20220107_0_L2A.json": {"sha256": "e3a920e7600cf441b1f3b618116ffcf669fc85e2dc24fc89c707781b51290e98", "stable_sha256": "9b1a0b470066278408980d1f2bce8f48717f87ff28b8e1384bc7fd019c623e0e"},
    "stac/sentinel-2-l2a/S2A_18TWL_20220206_0_L2A.json": {"sha256": "66b46c9f33475caf3f1894d95d866ae54e70d2f04d49577ac8961eb27dac909e", "stable_sha256": "5ada81a06fff0ee277a756bfa50b1d38256976b2de2cf221dcd7d0209f845c1b"},
    "stac/sentinel-2-l2a/S2A_18TWL_20220209_0_L2A.json": {"sha256": "f65698cc286f465945405ed440654b46b2f76ee280cb2ad8e0098010aec1f4b3", "stable_sha256": "183c1eca85ad57677b843bff198806caf15ba764f4552cfc8153940e3f3a5055"},
    "stac/sentinel-2-l2a/S2A_33UXP_20211106_0_L2A.json": {"sha256": "68726329c8537ae71ae2caed672154855551e2cb16ef3d85bca456c23d3cdf4c", "stable_sha256": "b8b136bc59c9eb0a5faf939226ed36b498be9bd66c6368c1c21e2c0d86654ed7"},
    "stac/sentinel-2-l2a/S2A_33UXP_20211123_0_L2A.json": {"sha256": "6c64ec26f334383f8ae42f056194cfc23ee482c39174b19530e681d292782d07", "stable_sha256": "369fcebba5e18c379d4c7ae45c9395b708cea64d42d7abc1aa891d8f8282335c"},
    "stac/sentinel-2-l2a/S2A_33UXP_20220214_0_L2A.json": {"sha256": "89d37a72f61bd1d6649814e5d7078a8537358254a04dc89e9e53f1f9d74e5245", "stable_sha256": "d1dac81acb1d71abc0dacffceb8acde11aaf820ee63efdb6729ff1813cfcbb13"},
    "stac/sentinel-2-l2a/S2A_54SUE_20211113_0_L2A.json": {"sha256": "d604e9275579e3d7db62188578f64f5c04aa761b2c00d182df25c1dbfe674289", "stable_sha256": "048c6acd1c2c9bc0e328c881342c1be0f8a19a11abb5bf8a5ae18a8fae9c68a3"},
    "stac/sentinel-2-l2a/S2A_54SUE_20211203_0_L2A.json": {"sha256": "d8dfd2db77dcab549f316ff4adb88572908ae94c264f1c934f90f3aa75ed2718", "stable_sha256": "8aa2dfa8f26cc94b531503abda764ad696117ea3967968df3a9d5eaa7fd68221"},
    "stac/sentinel-2-l2a/S2A_54SUE_20220102_0_L2A.json": {"sha256": "c4ea81315250760f68f0a74ac8dc448fe790c26d0dbee88d8aed4e991c846034", "stable_sha256": "9f4a8d0411fd345c6143c7e1668c52ec5d73ed137997c987f0a518b8ee85bfe6"},
    "stac/sentinel-2-l2a/S2A_54SUE_20220201_0_L2A.json": {"sha256": "a90587125a13800f27ec8d34c7e31bd806b783f26c697ac1d3375252fe299b8d", "stable_sha256": "6f6d36896f87eeba34497418dca7033dd76aa6e2f5c23de77aa222dc53cc8076"},
    "stac/sentinel-2-l2a/S2A_54SUE_20220211_0_L2A.json": {"sha256": "5b3505b4801f678dbcfa1108abf116ad942dea99d0a2322e70c6e2e332ea60af", "stable_sha256": "396bf8b7e7ffa7b3c1241565a8c731eea050eaf9d91f1353817794f30c4868ae"},
    "stac/sentinel-2-l2a/S2A_54SUE_20220221_0_L2A.json": {"sha256": "0c5f88e912a089c50b5c81d515c3c1b1de0e8506fe40d4d4656b31794d6ac7b6", "stable_sha256": "6330ad69c893b63b46bee20cb29c113f39b731e6322266a69de98793e0c74a10"},
    "stac/sentinel-2-l2a/S2B_18TWL_20211223_0_L2A.json": {"sha256": "c00d1fbb915978a026c9b4d77efc653a43f248e3dc088728955cb0cc70d865e9", "stable_sha256": "209bff2a178fe75ed51703e181296ad0748ebfac9c545a7f02c9ecd6aea6b671"},
    "stac/sentinel-2-l2a/S2B_18TWL_20220122_0_L2A.json": {"sha256": "f96a955a0b19201d16067add0e6b560cc00e2eeb67626b36bd47e0ea03a01dbd", "stable_sha256": "a1d6abe18b10bb6e623b84451bf12ca0876f9c0261427649945a88e5a31fd3ba"},
    "stac/sentinel-2-l2a/S2B_18TWL_20220201_0_L2A.json": {"sha256": "fce1f93b9bb1b6c551b66ac22457babb50dc5c7c8971b0becdb224877e32e63d", "stable_sha256": "348554aabebdd5de290a7951ac43920c5e432268c76c3337345bfa1a1e4c0b03"},
    "stac/sentinel-2-l2a/S2B_33UXP_20211029_0_L2A.json": {"sha256": "2b3fa1fb7f197dad34e473ea7116e13893b27ae1412f3ed48a2986c44968285b", "stable_sha256": "bdf1f6ee885c9e7f7ecf9117d2484bfddf14c47c828987c06761d46758aa7554"},
    "stac/sentinel-2-l2a/S2B_33UXP_20220209_0_L2A.json": {"sha256": "1fcfba941a28e1588dc4be51d9fad9b789f02d33308c807a878cf3a1839ea9a9", "stable_sha256": "e33a62bca76651e0acd80c03840a59adb0c4637bac5ad05611a40dc055ee624f"},
    "stac/sentinel-2-l2a/S2B_33UXP_20220216_0_L2A.json": {"sha256": "6b99a16c872647a427d31682f8d0d26d751e22dce197b7bbb3485d29e646c669", "stable_sha256": "619d60eb42d09acc7ea7e9014ccdf1b524e069f409eef9af98aa5925380987f3"},
    "stac/sentinel-2-l2a/S2B_54SUE_20220206_0_L2A.json": {"sha256": "879054f55ffac0006c7dfb1e1ba3c542441ab5d6612d97e4434dc3c97f28aaab", "stable_sha256": "132f2809be0277416298d06ac8f5968f667c1cd6fb412dc37cee3ea827893065"},
    "stac/sentinel-2-l2a/S2B_54SUE_20220216_0_L2A.json": {"sha256": "96849925676c89818a58d9c934bbe1300aca0922f63d6ceb806c40d7db0b5afb", "stable_sha256": "b52865f5e358891667010bd0506a5f28f25a7b7af7dc44722978d3ac526316f0"},
    "tiger/cb_2019_41_tract_500k.zip": {"sha256": "f5fb2047f26191b5393ecd6abba22e82b879d270baeecb693a255f944c1c966c"},
    "tiger/cb_2023_41_tract_500k.zip": {"sha256": "366d526c6d2cbb6f11c53048cc1ed3f99ec227f029e9c1f8f3f64cd6996e7a34"},
    "tiger/cb_2023_us_county_20m.zip": {"sha256": "479956f6e3cb1573705c1ceb35d17ca7cd1b5179f3947ee6adbaa274b7e931e4"},
    "worldpop/abw_ppp_2020.tif": {"sha256": "404d250720a3815d32076b6e00cf9bccd887c3e322fde8aa267f8661d353210b"},
    "worldpop/and_ppp_2020.tif": {"sha256": "9f03e93a4abb704e983365e0ce79a50a58b4696625c1d916d6a32bed640a1958"},
    "worldpop/brb_ppp_2020.tif": {"sha256": "fd366d1c58ac50af0e9490e25c6c5fb604c9960b4c37ac69321c9b0b21272dcd"},
    "worldpop/lie_ppp_2020.tif": {"sha256": "540ee0ba203deb9ff528f8ddb6c551dbf2fc542c615e9cde9d328d2b3e50212b"},
    "worldpop/mlt_ppp_2020.tif": {"sha256": "4ab59063fe99cb12a6f24e87c3f9c7c539149b16d8656c9c358e90e48fe476b8"},
    "worldpop/sgp_ppp_2020.tif": {"sha256": "78d2b5e3676795f5cc7232001adc548e7ad45bf4ca28989065ad2fd4510bde6f"},
}
# ---------------------------------------------------------------------------------------------


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def http_get(url: str, tries: int = 4) -> bytes:
    last = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.read()
        except Exception as exc:  # network hiccups
            last = exc
            time.sleep(2 * (k + 1))
    raise RuntimeError(f"failed to fetch {url}: {last}")


def stable_view(kind: str, raw: bytes) -> bytes:
    d = json.loads(raw)
    if kind == "coops_datums":
        keep = {k: d.get(k) for k in ("units", "OrthometricDatum", "epoch", "accepted")}
        keep["datums"] = [{"name": x["name"], "value": x["value"]} for x in d.get("datums", [])]
        keep["NAVD88"] = [x["value"] for x in d.get("datums", []) if x["name"] == "NAVD88"]
    elif kind == "coops_station":
        st = d["stations"][0] if "stations" in d else d
        keep = {k: st.get(k) for k in ("id", "name", "lat", "lng", "state")}
    elif kind == "stac":
        p = d["properties"]
        keep = {"id": d["id"], "collection": d.get("collection"), "geometry": d.get("geometry"),
                "properties": {k: p.get(k) for k in sorted(p) if k.startswith(("sat:", "sar:", "s1:", "s2:", "proj:", "earthsearch:boa"))
                               or k in ("datetime", "platform", "eo:cloud_cover")},
                "assets": {k: {"href": v.get("href"), "raster:bands": v.get("raster:bands")} for k, v in sorted(d.get("assets", {}).items())}}
    else:
        raise ValueError(kind)
    return json.dumps(keep, sort_keys=True, separators=(",", ":")).encode()


def data_sha256(arr, transform, crs_wkt: str) -> str:
    h = hashlib.sha256()
    h.update(str(arr.dtype).encode())
    h.update(json.dumps(list(arr.shape)).encode())
    h.update(json.dumps([round(v, 12) for v in tuple(transform)[:6]]).encode())
    h.update(crs_wkt.encode())
    h.update(arr.tobytes())
    return h.hexdigest()


def fetch_window(spec: dict, cache: Path) -> dict:
    import numpy as np
    import rasterio
    from rasterio.windows import from_bounds
    from pyproj import Transformer

    out = cache / spec["name"]
    out.parent.mkdir(parents=True, exist_ok=True)
    if "item" in spec:
        item = json.loads((cache / spec["item"]).read_bytes())
        asset = item["assets"][spec["asset"]]
        url = asset["href"]
    else:
        url = spec["url"]
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    os.environ.setdefault("GDAL_HTTP_USERAGENT", UA)
    with rasterio.open(url) as src:
        if "bounds" in spec:
            w, s, e, n = spec["bounds"]
        else:
            lon, lat = spec["center"]
            x, y = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True).transform(lon, lat)
            hm = spec["half_m"]
            w, s, e, n = x - hm, y - hm, x + hm, y + hm
        win = from_bounds(w, s, e, n, src.transform).round_offsets().round_lengths()
        arr = src.read(window=win)
        transform = src.window_transform(win)
        prof = {"driver": "GTiff", "width": arr.shape[2], "height": arr.shape[1], "count": arr.shape[0],
                "dtype": arr.dtype.name, "crs": src.crs, "transform": transform, "nodata": src.nodata,
                "compress": "deflate", "tiled": False}
        tags = src.tags()
        btags = [src.tags(b) for b in range(1, src.count + 1)]
        scales, offsets, units, descs = src.scales, src.offsets, src.units, src.descriptions
        crs_wkt = src.crs.to_wkt()
        src_meta = {"source_url": url, "window": {"col_off": int(win.col_off), "row_off": int(win.row_off),
                                                  "width": int(win.width), "height": int(win.height)},
                    "source_width": src.width, "source_height": src.height, "crs": src.crs.to_string(),
                    "nodata": src.nodata, "dtypes": list(src.dtypes), "tags": tags, "band_tags": btags,
                    "scales": list(scales), "offsets": list(offsets), "units": list(units),
                    "descriptions": list(descs)}
    tmp = out.with_suffix(".tmp.tif")
    with rasterio.open(tmp, "w", **prof) as dst:
        dst.write(arr)
        dst.update_tags(**tags)
        for b in range(1, arr.shape[0] + 1):
            if btags[b - 1]:
                dst.update_tags(b, **btags[b - 1])
            if units[b - 1]:
                dst.set_band_unit(b, units[b - 1])
            if descs[b - 1]:
                dst.set_band_description(b, descs[b - 1])
        dst.scales = scales
        dst.offsets = offsets
    os.replace(tmp, out)
    side = out.with_suffix(".source.json")
    side.write_text(json.dumps(src_meta, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return {"name": spec["name"], "url": url, "sha256": sha256_bytes(out.read_bytes()),
            "data_sha256": data_sha256(arr, transform, crs_wkt), "bytes": out.stat().st_size,
            "window_sidecar": side.relative_to(cache).as_posix(),
            "window_sidecar_sha256": sha256_bytes(side.read_bytes())}


def check(entry: dict, raw: bytes | None, spec: dict) -> str:
    exp = EXPECTED.get(entry["name"])
    if not exp:
        return "unpinned"
    key = "data_sha256" if "data_sha256" in entry else "sha256"
    if entry[key] == exp[key]:
        return "ok"
    if raw is not None and spec.get("stable") and exp.get("stable_sha256") == entry.get("stable_sha256"):
        return "ok-stable"
    return "MISMATCH"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--offline", action="store_true", help="only verify files already in the cache")
    ap.add_argument("--refresh", action="store_true", help="re-download even when a cached file matches")
    a = ap.parse_args(argv)
    cache = Path(a.cache)
    cache.mkdir(parents=True, exist_ok=True)
    manifest: list[dict] = []
    bad: list[str] = []
    for spec in files_plan():
        path = cache / spec["name"]
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = path.read_bytes() if path.exists() else None
        exp = EXPECTED.get(spec["name"], {})
        good = raw is not None and (sha256_bytes(raw) == exp.get("sha256") or (
            spec.get("stable") and exp.get("stable_sha256") == sha256_bytes(stable_view(spec["stable"], raw))))
        if (raw is None or a.refresh or not good) and not a.offline:
            raw = http_get(spec["url"])
            path.write_bytes(raw)
        if raw is None:
            bad.append(spec["name"] + " (missing)")
            continue
        entry = {"name": spec["name"], "url": spec["url"], "sha256": sha256_bytes(raw), "bytes": len(raw)}
        if spec.get("stable"):
            entry["stable_sha256"] = sha256_bytes(stable_view(spec["stable"], raw))
        entry["status"] = check(entry, raw, spec)
        if entry["status"] == "MISMATCH":
            bad.append(spec["name"])
        manifest.append(entry)
        print(f"{entry['status']:10s} {spec['name']}", flush=True)
    for spec in windows_plan():
        path = cache / spec["name"]
        exp = EXPECTED.get(spec["name"], {})
        entry = None
        if path.exists() and not a.refresh:
            import rasterio
            with rasterio.open(path) as ds:
                arr = ds.read()
                entry = {"name": spec["name"], "url": json.loads(path.with_suffix(".source.json").read_text())["source_url"],
                         "sha256": sha256_bytes(path.read_bytes()), "data_sha256": data_sha256(arr, ds.transform, ds.crs.to_wkt()),
                         "bytes": path.stat().st_size, "window_sidecar": path.with_suffix(".source.json").relative_to(cache).as_posix(),
                         "window_sidecar_sha256": sha256_bytes(path.with_suffix(".source.json").read_bytes())}
            if exp and entry["data_sha256"] != exp.get("data_sha256") and not a.offline:
                entry = None
        if entry is None:
            if a.offline:
                bad.append(spec["name"] + " (missing)")
                continue
            entry = fetch_window(spec, cache)
        entry["status"] = check(entry, None, spec)
        if entry["status"] == "MISMATCH":
            bad.append(spec["name"])
        manifest.append(entry)
        print(f"{entry['status']:10s} {spec['name']}", flush=True)
    manifest.sort(key=lambda e: e["name"])
    pinned = []
    for e in manifest:
        keep = ("data_sha256",) if "data_sha256" in e else ("stable_sha256",) if "stable_sha256" in e else ("sha256",)
        pinned.append({"name": e["name"], "url": e["url"], **{k: e[k] for k in keep}})
    body = json.dumps({"set": "verification-heldout-t3", "files": pinned}, indent=1, sort_keys=True) + "\n"
    (cache / "manifest.json").write_text(body, encoding="utf-8", newline="\n")
    (cache / "fetch_status.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print("manifest sha256", sha256_bytes(body.encode()))
    if bad:
        print("PROBLEMS:", *bad, sep="\n  ")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

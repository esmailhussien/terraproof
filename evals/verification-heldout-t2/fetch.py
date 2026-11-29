"""Fetch the public sources of the T2 held-out set into a cache directory.

Usage:  python fetch.py CACHE_DIR [--record]

Every source is a fixed public URL that needs no account, key, requester-pays
bucket or signed URL. Whole files are stored byte for byte. Raster windows (a
few hundred pixels per side at most) are cut from public cloud-optimised
GeoTIFFs with every tag, nodata value, scale, offset and unit the source file
carries, and nothing else. ``CACHE_DIR/manifest.json`` records the SHA-256 of
every file written. For whole files the SHA-256 of the bytes is pinned below;
for windows the pinned value is a content hash (pixels plus georeferencing and
tags), because the bytes of a written GeoTIFF depend on the GDAL version.
A pinned value that no longer matches stops the fetch: the upstream file
changed and the sealed cases would no longer describe it.

``--record`` prints the hashes instead of checking them (used once, when the
set was authored).
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from rasterio.env import Env
from rasterio.windows import Window
from pyproj import Transformer

USER_AGENT = "heldout-fetch/1.0 (public data; python urllib)"

NOS = "https://data.ngdc.noaa.gov/platforms/ocean/nos/coast/H10001-H12000"
SURVEYS = ["H11269", "H11417", "H11565", "H11639", "H11750", "H11861", "H11972"]
CENSUS = "https://www2.census.gov/geo/tiger"
WORLDPOP = "https://data.worldpop.org/GIS/Population/Global_2000_2020_1km/2020"
EARTH_SEARCH = "https://earth-search.aws.element84.com/v1/collections"
GLO30 = "https://copernicus-dem-30m.s3.amazonaws.com"

FILES: list[tuple[str, str]] = []
for _s in SURVEYS:
    FILES.append((f"nos/{_s}.xyz.gz", f"{NOS}/{_s}/GEODAS/{_s}.xyz.gz"))
FILES += [
    ("nos/H11269_h93.htm", f"{NOS}/H11269/GEODAS/H11269_h93.htm"),
    ("nos/hyd93_format.htm", "https://www.ngdc.noaa.gov/mgg/dat/geodas/docs/hyd93.htm"),
    ("coops/8665530_datums.json", "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations/8665530/datums.json"),
    ("coops/8665530_station.json", "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations/8665530.json"),
    ("census/cb_2023_30_tract_500k.zip", f"{CENSUS}/GENZ2023/shp/cb_2023_30_tract_500k.zip"),
    ("census/cb_2023_23_tract_500k.zip", f"{CENSUS}/GENZ2023/shp/cb_2023_23_tract_500k.zip"),
    ("census/tl_2023_30031_roads.zip", f"{CENSUS}/TIGER2023/ROADS/tl_2023_30031_roads.zip"),
    ("census/tl_2023_23003_roads.zip", f"{CENSUS}/TIGER2023/ROADS/tl_2023_23003_roads.zip"),
]
for _iso in ["LSO", "BTN", "GMB"]:
    _l = _iso.lower()
    FILES.append((f"worldpop/{_l}_ppp_2020_1km_Aggregated.tif", f"{WORLDPOP}/{_iso}/{_l}_ppp_2020_1km_Aggregated.tif"))
    FILES.append((f"worldpop/{_l}_wpic1km_rest.json", f"https://hub.worldpop.org/rest/data/pop/wpic1km?iso3={_iso}"))

S2_ITEMS = {
    "sentinel-2-l2a": [
        "S2B_12TVR_20220110_0_L2A", "S2A_12TVR_20220204_0_L2A", "S2A_12TVR_20220214_0_L2A",
        "S2B_12TVR_20220219_0_L2A", "S2A_12TVR_20220224_0_L2A",
        "S2A_55HFB_20211220_0_L2A", "S2A_55HFB_20211230_0_L2A", "S2B_55HFB_20220104_0_L2A",
        "S2A_55HFB_20220109_0_L2A", "S2B_55HFB_20220203_0_L2A", "S2A_55HFB_20220208_0_L2A",
        "S2B_19LDC_20220101_0_L2A", "S2A_19LDC_20220205_0_L2A", "S2B_19LDC_20220210_0_L2A",
        "S2B_19LDC_20220220_0_L2A",
    ],
    "sentinel-2-c1-l2a": [
        "S2B_T55HFB_20211215T000603_L2A", "S2A_T55HFB_20211220T000241_L2A", "S2A_T55HFB_20211230T000242_L2A",
    ],
}
# Window centre (lon, lat) per MGRS tile; 100 x 100 pixels of the 10 m bands.
S2_CENTRES = {"12TVR": (-111.04, 45.68), "55HFB": (149.13, -35.28), "19LDC": (-69.75, -15.75)}
S2_WINDOW = 100
S2_NIR_FOR = {"S2A_12TVR_20220214_0_L2A"}

S1_ITEMS = [
    # Camargue (Rhone delta)
    "S1A_IW_GRDH_1SDV_20250702T173056_20250702T173121_059908_077106",
    "S1C_IW_GRDH_1SDV_20250708T173004_20250708T173029_003132_00659D",
    "S1A_IW_GRDH_1SDV_20250714T173056_20250714T173121_060083_077709",
    "S1C_IW_GRDH_1SDV_20250720T173004_20250720T173029_003307_006AB5",
    "S1A_IW_GRDH_1SDV_20250726T173055_20250726T173120_060258_077D0E",
    "S1C_IW_GRDH_1SDV_20250801T173005_20250801T173030_003482_006FD3",
    "S1C_IW_GRDH_1SDV_20250719T054320_20250719T054345_003285_006A0B",
    "S1A_IW_GRDH_1SDV_20250725T054423_20250725T054448_060236_077C52",
    # Danube delta
    "S1A_IW_GRDH_1SDV_20250702T155240_20250702T155305_059907_0770FD",
    "S1C_IW_GRDH_1SDV_20250708T155142_20250708T155207_003131_006597",
    "S1A_IW_GRDH_1SDV_20250714T155240_20250714T155305_060082_077700",
    "S1C_IW_GRDH_1SDV_20250713T155952_20250713T160017_003204_0067A6",
    "S1A_IW_GRDH_1SDV_20250719T160106_20250719T160131_060155_077985",
    "S1A_IW_GRDH_1SDV_20250701T040525_20250701T040550_059885_07703A",
    "S1C_IW_GRDH_1SDV_20250707T040419_20250707T040444_003109_0064EF",
    "S1A_IW_GRDH_1SDV_20250713T040525_20250713T040550_060060_07763C",
    "S1C_IW_GRDH_1SDV_20250719T040420_20250719T040445_003284_006A05",
    # Albufera de Valencia
    "S1A_IW_GRDH_1SDV_20250704T061007_20250704T061032_059930_0771C6",
    "S1A_IW_GRDH_1SDV_20250716T061007_20250716T061032_060105_0777CA",
    "S1C_IW_GRDH_1SDV_20250722T060915_20250722T060940_003329_006B4F",
    "S1A_IW_GRDH_1SDV_20250728T061006_20250728T061031_060280_077DCB",
    "S1C_IW_GRDH_1SDV_20250705T060059_20250705T060124_003081_00641D",
    "S1A_IW_GRDH_1SDV_20250711T060222_20250711T060247_060032_077547",
    "S1C_IW_GRDH_1SDV_20250717T060100_20250717T060125_003256_006930",
    "S1C_IW_GRDH_1SDV_20250704T180153_20250704T180218_003074_0063F0",
    "S1A_IW_GRDH_1SDV_20250710T180246_20250710T180311_060025_077506",
]

# GLO-30 windows: tile name, (row_off, col_off), 300 x 300 pixels.
GLO30_WINDOWS = {
    "N45_W110": ("Copernicus_DSM_COG_10_N45_00_W110_00_DEM", (3270, 1830)),
    "N39_W107": ("Copernicus_DSM_COG_10_N39_00_W107_00_DEM", (3200, 0)),
    "S02_W079": ("Copernicus_DSM_COG_10_S02_00_W079_00_DEM", (1540, 510)),
}
GLO30_SIZE = 300

PINS: dict[str, str] = {
    "census/cb_2023_23_tract_500k.zip": "de2ba32f026a0847df1ffd3ec4549ac467a79b6789876ca4358bcd8bfd7079ab",
    "census/cb_2023_30_tract_500k.zip": "cd6e93a98526520cfc3ce65e47a5ef45322c2c55157307a45a851b12899c110d",
    "census/tl_2023_23003_roads.zip": "999c8e8c4ffb65ab7b7f30dedb1b4a9e7ec8802cbb12fbc932294215e53d5dbb",
    "census/tl_2023_30031_roads.zip": "d95c205da757b2135f81bf21ceb431b44034b4fb3500bb3adac82aa4bcc83877",
    "coops/8665530_datums.json": "44f14e37202f3c9710175fe3cbac640a8601d33d9d76e9b149f06d6b4232196e",
    "coops/8665530_station.json": "1aef264c5ee457934645e290e46064cc977a620d9c18059a3d9e3284a4aa0956",
    "glo30/N39_W107_window.tif": "3e988bb73da8e800c74c53f520b2a385d9140eb3849d95eba322371f1eb03b00",
    "glo30/N45_W110_window.tif": "c9731af6caa094469c75f9b2f5bce91f9404378ded5e06e60c843999dfb8d680",
    "glo30/S02_W079_window.tif": "f2b67b7db3228cf3cbd8ac9c2f62d5f3f8be93625a0ea880c8c7c1d19f61f034",
    "nos/H11269.xyz.gz": "353c4efdf31bbaab9f9f3c2bef26f998eb6531643d5363be2f1b7023f2d9a4b5",
    "nos/H11269_h93.htm": "0aa2e3a60129715e374ac313f99b299190c5ce1798dd583c2606b2e6d5f02adb",
    "nos/H11417.xyz.gz": "872dc240125c934cf6e627543aae416370ce59d7c935bd398970426f39bfe421",
    "nos/H11565.xyz.gz": "fa43993ee928c5415c7486ff209fa701902536535231b60633f29e365b7886ca",
    "nos/H11639.xyz.gz": "5e8b338594d7c34f44596b17f04923f0b957856cf7622a70fc82ce83ed59054f",
    "nos/H11750.xyz.gz": "214d9f7eb0b20ac928cb27b4b451623c1c9fb64f3aab4a28fb8dcfc87177ad1b",
    "nos/H11861.xyz.gz": "e0fa08538f4a08afc10c057a09db414984d3bc24dd1f1a03bab9c74b8795ed42",
    "nos/H11972.xyz.gz": "39fb15271b9b60eb116ad597d7d5c06a96507c0fba4610ed00760102b8333d6a",
    "nos/hyd93_format.htm": "bda4c2cff5862a4818b67ce8cc37175aba32ea39aa289fe5eddcc953fbda846d",
    "s2/sentinel-2-c1-l2a/S2A_T55HFB_20211220T000241_L2A_red.tif": "7c78f7ae9cf30c2abb3a2333890828129ded755089438afd1657333b0a008a0a",
    "s2/sentinel-2-c1-l2a/S2A_T55HFB_20211230T000242_L2A_red.tif": "f1d9706facb21405e8abb41240e2ac6993e1c10f9d9065884617103e525be42e",
    "s2/sentinel-2-c1-l2a/S2B_T55HFB_20211215T000603_L2A_red.tif": "3523a78c454818a63dadae117480fd0287c9da1d3b991bc71636158dc21001cd",
    "s2/sentinel-2-l2a/S2A_12TVR_20220204_0_L2A_red.tif": "8feba29b0a5a122e84ad0106d555f4eaeb9fe0539eda038c3866c0c500dab27f",
    "s2/sentinel-2-l2a/S2A_12TVR_20220214_0_L2A_nir.tif": "411e24d69cb683eac6e67b2bc15823bb674dc924679df3df732a2f77c75da61c",
    "s2/sentinel-2-l2a/S2A_12TVR_20220214_0_L2A_red.tif": "342e6d7248bbb12db67b92f72fe298461b56b17a18b7da8bc6d6337d73ad5bcc",
    "s2/sentinel-2-l2a/S2A_12TVR_20220224_0_L2A_red.tif": "a2939e72867e1f572d79bf2b599a7aabc081c4e6c4b03435f0a9f1a723caa8f3",
    "s2/sentinel-2-l2a/S2A_19LDC_20220205_0_L2A_red.tif": "2c5566ae9c53616152be94e5537969c48cefecc02fbdad860cc5417c6133305e",
    "s2/sentinel-2-l2a/S2A_55HFB_20211220_0_L2A_red.tif": "22f5176c29f0774c5a7ac168d62d20783bcf00dbcb50594d8e03a6b63a524407",
    "s2/sentinel-2-l2a/S2A_55HFB_20211230_0_L2A_red.tif": "f4ed5deb263a7089b4c8ff04fd232852be7c59ba85f42fe7ea9006360a9e5934",
    "s2/sentinel-2-l2a/S2A_55HFB_20220109_0_L2A_red.tif": "875e7f93dfdac041dfa6d64ec784b6773579ffb8c956c9ce1b79c5ad18d46d5a",
    "s2/sentinel-2-l2a/S2A_55HFB_20220208_0_L2A_red.tif": "1a765440f608e0e3be2eee980c4f0e9cf319a1d2fed9c6b2041db7f6f14f0388",
    "s2/sentinel-2-l2a/S2B_12TVR_20220110_0_L2A_red.tif": "a2d1103ebc9a316d44c8c95bcb25fb21c30434be19cfde3d12ae260cc8ae68e4",
    "s2/sentinel-2-l2a/S2B_12TVR_20220219_0_L2A_red.tif": "5e9355f8a2c0ef8f31f2afabb9bb5f10455f9d6fd83eced36131c8b8354b2edc",
    "s2/sentinel-2-l2a/S2B_19LDC_20220101_0_L2A_red.tif": "991dcaab412111f8ca74b0c129550208bae3f00208188158ab3c6268ec082fb2",
    "s2/sentinel-2-l2a/S2B_19LDC_20220210_0_L2A_red.tif": "44f170e789cde808cf6f35813dd59c84492edfbce97e6d68d6e9bc5489e4a9e0",
    "s2/sentinel-2-l2a/S2B_19LDC_20220220_0_L2A_red.tif": "df08afa06114374b4f73fa468f1160d06039f8b763ed286359de4bae88d8f4e5",
    "s2/sentinel-2-l2a/S2B_55HFB_20220104_0_L2A_red.tif": "fe322aef55e3c411ebcbdaf38826d9a07fb630666dc617cdda86cad9156b0137",
    "s2/sentinel-2-l2a/S2B_55HFB_20220203_0_L2A_red.tif": "cee86a847085934dc68d511238758d596f2f88206976f6301489c36e59ccd27c",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250701T040525_20250701T040550_059885_07703A.json": "e71346f360571adf6521073718bd697927697e329736a908a1a242a3a5dda7c4",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250702T155240_20250702T155305_059907_0770FD.json": "70c60946a7b331e8982158e97f62898d63269aebfe73d96bd2ca3318e21607ef",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250702T173056_20250702T173121_059908_077106.json": "fe706c27ce15f63a447215a73474fe3f3b1740d262018091cde8bd2eb990d29b",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250704T061007_20250704T061032_059930_0771C6.json": "ed408cb00aa004d3b2bd28d9cca951377c061e181f9dbca74366c8f4204d67ee",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250710T180246_20250710T180311_060025_077506.json": "38d4d5b8a4fdf369aab3ca15799219821899ee5695f2fc6860764407d5e66219",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250711T060222_20250711T060247_060032_077547.json": "cd3705d76eca2182ca1814e1b0bff5e41bddccc7f28c3d60b2fab891199062f8",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250713T040525_20250713T040550_060060_07763C.json": "721f2cbe21bba4cf7c823c53d6aef6efdcc3c9512416959828c742e71e0892e8",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250714T155240_20250714T155305_060082_077700.json": "07a08582a91a0a24aeaceb3e2783bbf50540fb0ec0e46fecf93da34baf949f79",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250714T173056_20250714T173121_060083_077709.json": "6f7b752c6879b912e415f517c2db99b9f80661bed18fa298625967a7641e5e48",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250716T061007_20250716T061032_060105_0777CA.json": "217c3d96f15de38862f58da160ea41df3f5a8fad9cff15bef6c8601e52a21b44",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250719T160106_20250719T160131_060155_077985.json": "81ee4b9fc46d16fe91eb2b9d66ad2a121ffb027015806c104cb87a91e4505f83",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250725T054423_20250725T054448_060236_077C52.json": "4a5bfe4d6185b843aa55c6069128d39b39635d28c820f43d5cf3e00b4127e3a0",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250726T173055_20250726T173120_060258_077D0E.json": "45fbfc389dc5301df3ec58945dee8065bb1b081aeb0d8249e8a271372ed93eae",
    "stac/sentinel-1-grd/S1A_IW_GRDH_1SDV_20250728T061006_20250728T061031_060280_077DCB.json": "7c2fbeb68316c8afb154c685f72c7954ab95665af0708067488c7ac73db759d7",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250704T180153_20250704T180218_003074_0063F0.json": "85f6a918a1703f205ab5825bea9ed3fe7b080a67c00075e795a01cd587a4ad39",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250705T060059_20250705T060124_003081_00641D.json": "a47cd8febdee2fed924b643db23d56a353ae7521cefb766aedc9fe400495613b",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250707T040419_20250707T040444_003109_0064EF.json": "b3d7e1b5ea0c5ce74f5ab509a3dd6e55378626b8ae95e5459f6ef04783ccb850",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250708T155142_20250708T155207_003131_006597.json": "2f68f9d7c295c2b08852c07f873ab3f57fdc83d71a1e449ce150ea31c7897858",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250708T173004_20250708T173029_003132_00659D.json": "d2af53c1c8b0a7e248a283170d1dc0757c1412b5ac7761beee5bb93ef53d3070",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250713T155952_20250713T160017_003204_0067A6.json": "7087c7533f379ea57a7f6654c63c9130d578016937e63b424fda9e3128bca93d",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250717T060100_20250717T060125_003256_006930.json": "c59e4f57cd0c5080a401d5912409c85d5da476287342ef7a78f01933ca33cd5f",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250719T040420_20250719T040445_003284_006A05.json": "57bfa86d67fe68eee5eb42be137302854f43bd32d1fda64d91608e03d31e2287",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250719T054320_20250719T054345_003285_006A0B.json": "0081580ea757f146965208ada838e25a0858531158118f880c278e582fc2b07b",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250720T173004_20250720T173029_003307_006AB5.json": "8ced6e339ee6ab08e174c136c11358e0c4fe73dbcdb3f99134331a430b63666d",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250722T060915_20250722T060940_003329_006B4F.json": "e3e14698ed1541f7024205acb53063ab5222c9309e3d87f0f294ff86c6308145",
    "stac/sentinel-1-grd/S1C_IW_GRDH_1SDV_20250801T173005_20250801T173030_003482_006FD3.json": "4e5d9b75b10155ccd43aeceda6f790a4fed2a46703b03c6ebacfcee29f4c94e9",
    "stac/sentinel-2-c1-l2a/S2A_T55HFB_20211220T000241_L2A.json": "4586716e18baa9654c68fef972ff4cb2f9e214f3281a710e1fec266fc1c96654",
    "stac/sentinel-2-c1-l2a/S2A_T55HFB_20211230T000242_L2A.json": "b28c3e3e27baf2e0048cb197108896d91460249e7b2d8d36ab46a67ca94b1432",
    "stac/sentinel-2-c1-l2a/S2B_T55HFB_20211215T000603_L2A.json": "ed5ec16bf7db35d6a7435dfc20f4921538bab92a2d2a05cb18865b293c519512",
    "stac/sentinel-2-l2a/S2A_12TVR_20220204_0_L2A.json": "7b2c12215f1a82dccf24ffbda33c57a5f6df77c74993af9eb0ebf9b3c135ef62",
    "stac/sentinel-2-l2a/S2A_12TVR_20220214_0_L2A.json": "1f568612d62f37c5ffadb793f6d35775bbcb59b188a5f530ad3a39a42f552d05",
    "stac/sentinel-2-l2a/S2A_12TVR_20220224_0_L2A.json": "933b4fa027eafa59a981fc8a268d706aae6580e55da164e57ad05f5e94a5d565",
    "stac/sentinel-2-l2a/S2A_19LDC_20220205_0_L2A.json": "fadffceaa79a2c567a714d94c6d63148708cac80e292287c564e8a12788814d7",
    "stac/sentinel-2-l2a/S2A_55HFB_20211220_0_L2A.json": "5a63ae19f45f4005a64f532a2c71ee3a81fb4f82e0b6d38d87356ffd2dfa3f2b",
    "stac/sentinel-2-l2a/S2A_55HFB_20211230_0_L2A.json": "a3d3eaf2383c2874ad6151d831467397bc70bef1f3abf705d9f14d11bcda55d5",
    "stac/sentinel-2-l2a/S2A_55HFB_20220109_0_L2A.json": "b1efe72c5c9cfd124e6af24dcab246c2b7f4c8b2ad058692b029cf2e09d54639",
    "stac/sentinel-2-l2a/S2A_55HFB_20220208_0_L2A.json": "e20540994cc3905d7e37f8e77af355e7f2be4ada5827a0147fadbee9613c1f6d",
    "stac/sentinel-2-l2a/S2B_12TVR_20220110_0_L2A.json": "9e5e321618d84653862145c1a3e897f0896ebfb905705a56da757ac822914623",
    "stac/sentinel-2-l2a/S2B_12TVR_20220219_0_L2A.json": "b7e480002b449faf732e51042e90ce384051ede07e49095f56302df9c51b730d",
    "stac/sentinel-2-l2a/S2B_19LDC_20220101_0_L2A.json": "ca420bebe37d663f42e73bcf307b55b9ed52d3866793733b7e11de4a16b2c471",
    "stac/sentinel-2-l2a/S2B_19LDC_20220210_0_L2A.json": "d2fb798fb5374468ac1bcd65d82346b59485e16d7ba83dd58193cdaf449e364b",
    "stac/sentinel-2-l2a/S2B_19LDC_20220220_0_L2A.json": "8d0ff3512ed4aed4a718046bb6da6b2c23b40021ec5e4ade13c31aaf77a56338",
    "stac/sentinel-2-l2a/S2B_55HFB_20220104_0_L2A.json": "64b17faf6c3d3df3bac104446d783988244007f0caa16100c5417da5dca86ba1",
    "stac/sentinel-2-l2a/S2B_55HFB_20220203_0_L2A.json": "eb22af8b7370e138603c17592e3e435a582bd45fc131b4f44623031adda7c03d",
    "worldpop/btn_ppp_2020_1km_Aggregated.tif": "6df3e832340513c5a08dc757f2a8bfc5242afc7965cdbb15be0b661d954550b0",
    "worldpop/btn_wpic1km_rest.json": "0e22d14a0c8a7da806639b459b0637f1c2f47efc6754bee0ba6d8020387c3dc0",
    "worldpop/gmb_ppp_2020_1km_Aggregated.tif": "9875014d09cd7ce223a0b81a96bde1d61e64d0914d59f1f8910a1acd2e1dd323",
    "worldpop/gmb_wpic1km_rest.json": "02fb62dfcc4ed46179a6ce4fb33dffbc737cb3dd6a905ade74a8b25c83d2e5ae",
    "worldpop/lso_ppp_2020_1km_Aggregated.tif": "a57aaeeb3df2a063521aabf211ce7010a1941d6ec464218cd7bd1e1a540833b2",
    "worldpop/lso_wpic1km_rest.json": "ed3bc54bc783d0f5ad71087f1a63e01ce2c9f14b36a4378e23a901c09437db6f",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def download(url: str) -> bytes:
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=180) as resp:
                return resp.read()
        except Exception as exc:  # network hiccup: retry a few times
            last = exc
            time.sleep(2 + 3 * attempt)
    raise RuntimeError(f"download failed: {url}: {last}")


def content_hash(path: Path) -> str:
    with rasterio.open(path) as src:
        h = hashlib.sha256()
        meta = {
            "crs": src.crs.to_wkt() if src.crs else None,
            "transform": list(src.transform)[:6],
            "nodata": src.nodata,
            "dtype": src.dtypes[0],
            "shape": [src.count, src.height, src.width],
            "tags": src.tags(),
            "band_tags": [src.tags(i) for i in src.indexes],
            "scales": list(src.scales),
            "offsets": list(src.offsets),
            "units": list(src.units),
            "descriptions": list(src.descriptions),
        }
        h.update(json.dumps(meta, sort_keys=True).encode())
        h.update(np.ascontiguousarray(src.read()).tobytes())
        return h.hexdigest()


def cut_window(url: str, window: Window, out: Path) -> dict:
    """Copy a window with exactly the metadata the source file carries."""
    with Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="3"):
        with rasterio.open("/vsicurl/" + url) as src:
            data = src.read(window=window)
            profile = {
                "driver": "GTiff", "dtype": src.dtypes[0], "count": src.count,
                "width": int(window.width), "height": int(window.height),
                "crs": src.crs, "transform": src.window_transform(window),
                "nodata": src.nodata, "compress": "deflate", "tiled": False,
            }
            tags = src.tags()
            band_tags = [src.tags(i) for i in src.indexes]
            scales, offsets, units, descr = src.scales, src.offsets, src.units, src.descriptions
            source_info = {
                "url": url, "window": {"row_off": int(window.row_off), "col_off": int(window.col_off),
                                       "height": int(window.height), "width": int(window.width)},
                "source_width": src.width, "source_height": src.height,
                "source_transform": list(src.transform)[:6],
            }
    out.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(out, "w", **profile) as dst:
        dst.write(data)
        if tags:
            dst.update_tags(**tags)
        for i, bt in enumerate(band_tags, start=1):
            if bt:
                dst.update_tags(i, **bt)
            if scales[i - 1] != 1.0 or offsets[i - 1] != 0.0:
                dst.scales = scales
                dst.offsets = offsets
            if units[i - 1]:
                dst.set_band_unit(i, units[i - 1])
            if descr[i - 1]:
                dst.set_band_description(i, descr[i - 1])
    return source_info


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    cache = Path(argv[1]).resolve()
    record = "--record" in argv
    cache.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict] = {}
    problems: list[str] = []

    def check(rel: str, value: str, kind: str, url: str, extra: dict | None = None) -> None:
        path = cache / rel
        entry = {"url": url, "sha256": sha256_file(path), "bytes": path.stat().st_size, "pin_kind": kind}
        if kind == "content":
            entry["content_sha256"] = value
        if extra:
            entry["window"] = extra
        manifest[rel] = entry
        if not record:
            pinned = PINS.get(rel)
            if pinned is None:
                problems.append(f"no pin for {rel}")
            elif pinned != value:
                problems.append(f"hash mismatch for {rel}: pinned {pinned}, got {value}")

    # 1. Whole files.
    for rel, url in FILES:
        path = cache / rel
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(download(url))
        check(rel, sha256_file(path), "file", url)

    # 2. STAC items (JSON byte for byte).
    for coll, ids in S2_ITEMS.items():
        for item_id in ids:
            rel = f"stac/{coll}/{item_id}.json"
            url = f"{EARTH_SEARCH}/{coll}/items/{item_id}"
            path = cache / rel
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(download(url))
            check(rel, sha256_file(path), "file", url)
    for item_id in S1_ITEMS:
        rel = f"stac/sentinel-1-grd/{item_id}.json"
        url = f"{EARTH_SEARCH}/sentinel-1-grd/items/{item_id}"
        path = cache / rel
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(download(url))
        check(rel, sha256_file(path), "file", url)

    # 3. Sentinel-2 band windows, located from each item's own asset href and CRS.
    for coll, ids in S2_ITEMS.items():
        for item_id in ids:
            item = json.loads((cache / f"stac/{coll}/{item_id}.json").read_text(encoding="utf-8"))
            tile = item["properties"]["grid:code"].split("-")[1]
            lon, lat = S2_CENTRES[tile]
            bands = ["red"] + (["nir"] if item_id in S2_NIR_FOR else [])
            for band in bands:
                href = item["assets"][band]["href"]
                rel = f"s2/{coll}/{item_id}_{band}.tif"
                path = cache / rel
                if not path.exists():
                    with Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
                        with rasterio.open("/vsicurl/" + href) as src:
                            x, y = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True).transform(lon, lat)
                            row, col = src.index(x, y)
                    win = Window(col - S2_WINDOW // 2, row - S2_WINDOW // 2, S2_WINDOW, S2_WINDOW)
                    info = cut_window(href, win, path)
                    (cache / (rel + ".window.json")).write_text(json.dumps(info, indent=1, sort_keys=True), encoding="utf-8")
                info = json.loads((cache / (rel + ".window.json")).read_text(encoding="utf-8"))
                check(rel, content_hash(path), "content", href, info["window"])

    # 4. Copernicus DEM GLO-30 windows.
    for name, (stem, (row_off, col_off)) in GLO30_WINDOWS.items():
        url = f"{GLO30}/{stem}/{stem}.tif"
        rel = f"glo30/{name}_window.tif"
        path = cache / rel
        if not path.exists():
            info = cut_window(url, Window(col_off, row_off, GLO30_SIZE, GLO30_SIZE), path)
            (cache / (rel + ".window.json")).write_text(json.dumps(info, indent=1, sort_keys=True), encoding="utf-8")
        info = json.loads((cache / (rel + ".window.json")).read_text(encoding="utf-8"))
        check(rel, content_hash(path), "content", url, info["window"])

    manifest_text = json.dumps(manifest, indent=1, sort_keys=True) + "\n"
    (cache / "manifest.json").write_text(manifest_text, encoding="utf-8", newline="\n")
    listing = "".join(f"{rel} {manifest[rel].get('content_sha256', manifest[rel]['sha256'])}\n" for rel in sorted(manifest))
    print(f"files: {len(manifest)}")
    print(f"pinned-hash listing sha256: {sha256_bytes(listing.encode())}")
    if record:
        print("PINS = {")
        for rel in sorted(manifest):
            print(f'    "{rel}": "{manifest[rel].get("content_sha256", manifest[rel]["sha256"])}",')
        print("}")
        return 0
    if problems:
        for p in problems:
            print("ERROR:", p)
        return 1
    print("all pinned hashes match")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

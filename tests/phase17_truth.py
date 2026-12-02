"""Phase 17 truth: each Landsat scene's SR scale/offset from USGS's own MTL, and the two NDVI deliverables.

Independent of Terraproof (never imports it). For every scene in the frozen manifest
(docs/plans/Terraproof_Phase17_PLAN.md §5 and §8):

1. Scale/offset: read `REFLECTANCE_MULT_BAND_4/5` and `REFLECTANCE_ADD_BAND_4/5` from the Item's
   `mtl.json` (USGS metadata, not STAC). The MTL's `LANDSAT_PRODUCT_ID`, without its processing date,
   must equal the Item id. Anything missing, unparseable or other than 2.75e-05 / -0.2 leaves the scene
   `undetermined`.
2. Window: the same 512 x 512 window of `red` (SR_B4) and `nir08` (SR_B5), at the first of three fixed
   positions (centre, then the quarter and three-quarter points of the raster) with >= 50 000 jointly
   valid pixels (DN > 0 in both).
3. Deliverables: the two bands as served (dtype, nodata tag or its absence, scale/offset, georeferencing),
   and two NDVI files, float32, `nodata = NaN`, never carrying the bands' scale/offset, NaN where either
   DN is 0 or the denominator is 0:
   `ndvi_correct.tif` = NDVI of DN x MULT + ADD, `ndvi_raw.tif` = NDVI of DN.

    python tests/phase17_truth.py SCENES_DIR WORK_DIR TRUTH.json
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/landsateuwest/landsat-c2"
RETRY_CODES = {429, 500, 502, 503, 504}
SIZE = 512
MIN_VALID = 50_000
EXPECTED = (2.75e-05, -0.2)
GDAL_ENV = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "GDAL_HTTP_MAX_RETRY": "4", "GDAL_HTTP_RETRY_DELAY": "2"}


def _get(url: str) -> bytes:
    """GET with retries on rate limits and server errors (correction after the first run, plan §8)."""
    for attempt in range(6):
        request = urllib.request.Request(url, headers={"User-Agent": "terraproof-phase17"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code not in RETRY_CODES or attempt == 5:
                raise
            time.sleep(min(60, 5 * 2 ** attempt))
    raise RuntimeError("unreachable")


def _make_sign() -> callable:
    """One public anonymous collection token, used in memory only and never written (plan §8 correction)."""
    token = json.loads(_get(TOKEN))["token"]
    return lambda href: f"{href}?{token}"


def _xml_mtl(data: bytes) -> dict:
    """The USGS MTL in XML, as the same {section: {field: text}} mapping the JSON MTL gives."""
    root = ET.fromstring(data)
    if root.tag.rsplit("}", 1)[-1] != "LANDSAT_METADATA_FILE":
        return {}
    return {"LANDSAT_METADATA_FILE": {section.tag.rsplit("}", 1)[-1]: {field.tag.rsplit("}", 1)[-1]: (field.text or "").strip()
                                                                       for field in section}
                                      for section in root}}


def _read_mtl(assets: dict, sign, get) -> tuple[dict, str]:
    """`mtl.json`; when its blob is missing (HTTP 404), the same USGS MTL from `mtl.xml`."""
    try:
        return json.loads(get(sign(assets["mtl.json"]["href"]))), "mtl.json"
    except urllib.error.HTTPError as error:
        if error.code != 404 or "mtl.xml" not in assets:
            raise
    return _xml_mtl(get(sign(assets["mtl.xml"]["href"]))), "mtl.xml"


def decode_from_mtl(mtl: dict, item_id: str) -> dict:
    """{'mult': {...}, 'add': {...}} or {'reason': ...} from a USGS Collection 2 MTL (JSON)."""
    root = mtl.get("LANDSAT_METADATA_FILE") or {}
    product_id = (root.get("PRODUCT_CONTENTS") or {}).get("LANDSAT_PRODUCT_ID")
    parts = (product_id or "").split("_")
    if len(parts) != 7 or "_".join(parts[:4] + parts[5:]) != item_id:
        return {"reason": f"MTL LANDSAT_PRODUCT_ID {product_id!r} does not match the Item {item_id}"}
    params = root.get("LEVEL2_SURFACE_REFLECTANCE_PARAMETERS") or {}
    record = {"mtl_product_id": product_id}
    values = {}
    for band in ("4", "5"):
        try:
            values[band] = (float(params[f"REFLECTANCE_MULT_BAND_{band}"]), float(params[f"REFLECTANCE_ADD_BAND_{band}"]))
        except (KeyError, TypeError, ValueError):
            return {**record, "reason": f"MTL has no parseable REFLECTANCE_MULT/ADD for band {band}"}
        if not all(abs(v - e) <= 1e-12 for v, e in zip(values[band], EXPECTED)):
            return {**record, "reason": f"unexpected scale/offset for band {band}: {values[band]}"}
    return {**record, "mult": {b: v[0] for b, v in values.items()}, "add": {b: v[1] for b, v in values.items()}}


def ndvi(nir: np.ndarray, red: np.ndarray, invalid: np.ndarray) -> np.ndarray:
    nir, red = nir.astype("float64"), red.astype("float64")
    den = nir + red
    out = np.full(nir.shape, np.nan, dtype="float64")
    ok = ~invalid & (den != 0)
    out[ok] = (nir[ok] - red[ok]) / den[ok]
    return out.astype("float32")


def _open_window(href: str, position: tuple[int, int] | None):
    with rasterio.Env(**GDAL_ENV), rasterio.open(href) as src:
        if position is None:
            return src.width, src.height
        col, row = position
        window = Window(col, row, SIZE, SIZE)
        header = {"dtype": src.dtypes[0], "nodata": src.nodata, "crs": src.crs,
                  "transform": src.window_transform(window), "scale": src.scales[0], "offset": src.offsets[0]}
        return src.read(1, window=window), header


def _write(path: Path, array: np.ndarray, header: dict, dtype: str, nodata, keep_decode: bool) -> None:
    profile = {"driver": "GTiff", "width": SIZE, "height": SIZE, "count": 1, "dtype": dtype, "crs": header["crs"],
               "transform": header["transform"], "tiled": True, "blockxsize": 256, "blockysize": 256,
               "compress": "deflate"}
    if nodata is not None:
        profile["nodata"] = nodata
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(array.astype(dtype), 1)
        if keep_decode and (header.get("scale"), header.get("offset")) not in ((None, None), (1.0, 0.0)):
            dst.scales, dst.offsets = (header["scale"],), (header["offset"],)


def truth(item: dict, folder: Path, sign, get=_get) -> dict:
    assets = item["assets"]
    if not all(key in assets for key in ("red", "nir08", "mtl.json")):
        return {"state": "undetermined", "reason": "Item lacks red, nir08 or mtl.json"}
    mtl, mtl_source = _read_mtl(assets, sign, get)
    meta = {**decode_from_mtl(mtl, item["id"]), "mtl_source": mtl_source}
    if "mult" not in meta:
        return {"state": "undetermined", **meta}
    red_href, nir_href = sign(assets["red"]["href"]), sign(assets["nir08"]["href"])
    width, height = _open_window(red_href, None)
    positions = ((width // 2 - SIZE // 2, height // 2 - SIZE // 2),
                 (width // 4 - SIZE // 2, height // 4 - SIZE // 2),
                 (3 * width // 4 - SIZE // 2, 3 * height // 4 - SIZE // 2))
    for position in positions:
        red, red_header = _open_window(red_href, position)
        nir, nir_header = _open_window(nir_href, position)
        invalid = (red == 0) | (nir == 0)
        valid = int((~invalid).sum())
        if valid < MIN_VALID:
            continue
        folder.mkdir(parents=True, exist_ok=True)
        _write(folder / "B4.tif", red, red_header, red_header["dtype"], red_header["nodata"], keep_decode=True)
        _write(folder / "B5.tif", nir, nir_header, nir_header["dtype"], nir_header["nodata"], keep_decode=True)
        red_refl = red.astype("float64") * meta["mult"]["4"] + meta["add"]["4"]
        nir_refl = nir.astype("float64") * meta["mult"]["5"] + meta["add"]["5"]
        _write(folder / "ndvi_correct.tif", ndvi(nir_refl, red_refl, invalid), red_header, "float32", float("nan"),
               keep_decode=False)
        _write(folder / "ndvi_raw.tif", ndvi(nir, red, invalid), red_header, "float32", float("nan"), keep_decode=False)
        return {"state": "determined", **meta, "window": [*position, SIZE, SIZE], "valid": valid,
                "band_headers": {"B4": {"dtype": red_header["dtype"], "nodata": red_header["nodata"],
                                        "scale": red_header["scale"], "offset": red_header["offset"]},
                                 "B5": {"dtype": nir_header["dtype"], "nodata": nir_header["nodata"]}},
                "correct": "ndvi_correct", "wrong": "ndvi_raw"}
    return {"state": "undetermined", **meta, "reason": "no window with enough jointly valid pixels"}


def main(scenes: Path, work: Path, out: Path) -> None:
    manifest_bytes = (scenes / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    sign = _make_sign()
    rows = []
    for entry in manifest["picks"]:
        item_path = scenes / entry["item_file"]
        base = {"id": entry["id"], "platform": entry["platform"], "year": entry["year"],
                "item_file": entry["item_file"]}
        if hashlib.sha256(item_path.read_bytes()).hexdigest() != entry["item_sha256"]:
            rows.append({**base, "state": "undetermined", "reason": "item hash mismatch"})
            continue
        item = json.loads(item_path.read_text(encoding="utf-8"))
        try:
            row = truth(item, work / entry["id"], sign)
        except Exception as error:  # a network failure leaves the scene undetermined, never guessed
            row = {"state": "undetermined", "reason": f"read failed: {type(error).__name__}: {str(error)[:200]}"}
        rows.append({**base, **row})
        print(entry["id"], row["state"], row.get("reason", ""), flush=True)
    out.write_text(json.dumps({"schema": "terraproof.phase17-truth/1",
                               "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                               "work_dir": str(work), "rows": rows}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())

"""Phase 16 truth: the BOA offset of each scene, from ESA's own product metadata, and the two NDVI deliverables.

Independent of Terraproof (never imports it). For every scene in the frozen manifest
(docs/plans/Terraproof_Phase16_PLAN.md §5 and §8):

1. Offset: read the product metadata XML the Item links (Planetary Computer `product-metadata`,
   Earth Search c1 `product_metadata`). It must be a Level-2A product metadata document whose
   PRODUCT_URI (if stated) matches the Item's `s2:product_uri`. `BOA_ADD_OFFSET` for B04 (band_id 3)
   and B08 (band_id 7) is the offset; a Level-2A document with no `BOA_ADD_OFFSET` at all means 0.
   Anything else (unreadable, wrong document, conflicting or partial values, B04 and B08 different,
   or a value other than 0 / -1000) leaves the scene `undetermined`.
2. Window: the same 512 x 512 window of B04 and B08, at the first of three fixed positions (centre,
   then two quarter points) with >= 50 000 jointly valid pixels (DN > 0 in both).
3. Deliverables: the two bands as served (dtype, nodata tag or its absence, scale/offset, georeferencing),
   and two NDVI files, float32, `nodata = NaN` (§8), NaN where either DN is 0 or the denominator is 0:
   `ndvi_raw.tif` = NDVI of DN, `ndvi_minus1000.tif` = NDVI of DN - 1000.
   The correct one is `ndvi_minus1000` when the offset is -1000 and `ndvi_raw` when it is 0.

    python tests/phase16_truth.py SCENES_DIR WORK_DIR TRUTH.json [SETS, e.g. C]

NDVI files never carry the bands' scale/offset: their stored values are the NDVI (fixed after the first run, §8).
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

PC_TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel2l2a01/sentinel2-l2"
SIZE = 512
POSITIONS = ((10980 - SIZE) // 2, 2745 - SIZE // 2, 8235 - SIZE // 2)  # centre, then two quarter points
MIN_VALID = 50_000
BAND_ID = {"B04": "3", "B08": "7"}
ASSETS = {"P": {"B04": "B04", "B08": "B08", "xml": "product-metadata"},
          "C": {"B04": "red", "B08": "nir", "xml": "product_metadata"}}
GDAL_ENV = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "GDAL_HTTP_MAX_RETRY": "4", "GDAL_HTTP_RETRY_DELAY": "2"}


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "terraproof-phase16"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def offsets_from_xml(data: bytes, product_uri: str | None) -> dict:
    """{'offset': -1000 | 0, ...} or {'reason': ...} from a Level-2A product metadata document."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return {"reason": "metadata XML does not parse"}
    if _local(root.tag) != "Level-2A_User_Product":
        return {"reason": f"metadata XML root is {_local(root.tag)!r}, not Level-2A_User_Product"}
    stated_uri = next((el.text.strip() for el in root.iter() if _local(el.tag) == "PRODUCT_URI" and el.text), None)
    if stated_uri and product_uri and stated_uri.removesuffix(".SAFE") != product_uri.removesuffix(".SAFE"):
        return {"reason": f"metadata PRODUCT_URI {stated_uri} differs from the Item's {product_uri}"}
    baseline = next((el.text.strip() for el in root.iter() if _local(el.tag) == "PROCESSING_BASELINE" and el.text), None)
    values: dict[str, set] = {}
    for el in root.iter():
        if _local(el.tag) == "BOA_ADD_OFFSET":
            values.setdefault(el.get("band_id"), set()).add((el.text or "").strip())
    record = {"xml_product_uri": stated_uri, "xml_processing_baseline": baseline}
    if not values:
        return {**record, "offset": 0, "offset_source": "Level-2A metadata without BOA_ADD_OFFSET"}
    per_band = {}
    for band, band_id in BAND_ID.items():
        found = values.get(band_id, set())
        if len(found) != 1:
            return {**record, "reason": f"BOA_ADD_OFFSET for {band} (band_id {band_id}) is {sorted(found) or 'missing'}"}
        try:
            per_band[band] = int(float(found.pop()))
        except ValueError:
            return {**record, "reason": f"BOA_ADD_OFFSET for {band} does not parse"}
    if per_band["B04"] != per_band["B08"] or per_band["B04"] not in (0, -1000):
        return {**record, "reason": f"unexpected offsets {per_band}"}
    return {**record, "offset": per_band["B04"], "offset_source": "BOA_ADD_OFFSET", "offsets": per_band}


def ndvi(nir: np.ndarray, red: np.ndarray, invalid: np.ndarray) -> np.ndarray:
    nir, red = nir.astype("float64"), red.astype("float64")
    den = nir + red
    out = np.full(nir.shape, np.nan, dtype="float64")
    ok = ~invalid & (den != 0)
    out[ok] = (nir[ok] - red[ok]) / den[ok]
    return out.astype("float32")


def _read(href: str, col: int, row: int):
    with rasterio.Env(**GDAL_ENV), rasterio.open(href) as src:
        window = Window(col, row, SIZE, SIZE)
        header = {"dtype": src.dtypes[0], "nodata": src.nodata, "crs": src.crs,
                  "transform": src.window_transform(window), "scale": src.scales[0], "offset": src.offsets[0]}
        return src.read(1, window=window), header


def _write(path: Path, array: np.ndarray, header: dict, dtype: str, nodata, keep_decode: bool = True) -> None:
    """Write a window; only the band copies keep the served scale/offset (NDVI values are final)."""
    profile = {"driver": "GTiff", "width": SIZE, "height": SIZE, "count": 1, "dtype": dtype, "crs": header["crs"],
               "transform": header["transform"], "tiled": True, "blockxsize": 256, "blockysize": 256,
               "compress": "deflate"}
    if nodata is not None:
        profile["nodata"] = nodata
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(array.astype(dtype), 1)
        if keep_decode and (header.get("scale"), header.get("offset")) not in ((None, None), (1.0, 0.0)):
            dst.scales, dst.offsets = (header["scale"],), (header["offset"],)


def truth(entry: dict, item: dict, folder: Path, pc_token: str) -> dict:
    kind = "C" if entry["set"] == "C" else "P"
    sign = (lambda href: f"{href}?{pc_token}") if kind == "P" else (lambda href: href)
    assets = item["assets"]
    xml_asset = assets.get(ASSETS[kind]["xml"])
    if not xml_asset:
        return {"state": "undetermined", "reason": f"Item has no {ASSETS[kind]['xml']} asset"}
    meta = offsets_from_xml(_get(sign(xml_asset["href"])), item["properties"].get("s2:product_uri"))
    if "offset" not in meta:
        return {"state": "undetermined", **meta}
    red_href, nir_href = sign(assets[ASSETS[kind]["B04"]]["href"]), sign(assets[ASSETS[kind]["B08"]]["href"])
    for position in POSITIONS:
        red, red_header = _read(red_href, position, position)
        nir, nir_header = _read(nir_href, position, position)
        invalid = (red == 0) | (nir == 0)
        valid = int((~invalid).sum())
        if valid < MIN_VALID:
            continue
        folder.mkdir(parents=True, exist_ok=True)
        _write(folder / "B04.tif", red, red_header, red_header["dtype"], red_header["nodata"])
        _write(folder / "B08.tif", nir, nir_header, nir_header["dtype"], nir_header["nodata"])
        _write(folder / "ndvi_raw.tif", ndvi(nir, red, invalid), red_header, "float32", float("nan"), keep_decode=False)
        _write(folder / "ndvi_minus1000.tif", ndvi(nir.astype("int64") - 1000, red.astype("int64") - 1000, invalid),
               red_header, "float32", float("nan"), keep_decode=False)
        correct = "ndvi_minus1000" if meta["offset"] == -1000 else "ndvi_raw"
        wrong = "ndvi_raw" if correct == "ndvi_minus1000" else "ndvi_minus1000"
        return {"state": "determined", **meta, "window": [position, position, SIZE, SIZE], "valid": valid,
                "band_headers": {"B04": {"dtype": red_header["dtype"], "nodata": red_header["nodata"]},
                                 "B08": {"dtype": nir_header["dtype"], "nodata": nir_header["nodata"]}},
                "correct": correct, "wrong": wrong}
    return {"state": "undetermined", **meta, "reason": "no window with enough jointly valid pixels"}


def main(scenes: Path, work: Path, out: Path, only_sets: set[str] | None = None) -> None:
    manifest_bytes = (scenes / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    pc_token = json.loads(_get(PC_TOKEN))["token"]  # public anonymous token: used in memory only, never written
    rows = []
    for entry in manifest["picks"]:
        if only_sets and entry["set"] not in only_sets:
            continue
        item_path = scenes / entry["item_file"]
        base = {"id": entry["id"], "set": entry["set"], "year": entry["year"], "tile": entry["tile"],
                "baseline": entry.get("s2:processing_baseline"), "item_file": entry["item_file"]}
        if hashlib.sha256(item_path.read_bytes()).hexdigest() != entry["item_sha256"]:
            rows.append({**base, "state": "undetermined", "reason": "item hash mismatch"})
            continue
        item = json.loads(item_path.read_text(encoding="utf-8"))
        try:
            row = truth(entry, item, work / entry["id"], pc_token)
        except Exception as error:  # a network failure leaves the scene undetermined, never guessed
            row = {"state": "undetermined", "reason": f"read failed: {type(error).__name__}: {str(error)[:200]}"}
        rows.append({**base, **row})
        print(entry["id"], row["state"], row.get("offset"), row.get("reason", ""), flush=True)
    out.write_text(json.dumps({"schema": "terraproof.phase16-truth/1",
                               "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                               "work_dir": str(work), "rows": rows}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve(),
         set(sys.argv[4].split(",")) if len(sys.argv) > 4 else None)

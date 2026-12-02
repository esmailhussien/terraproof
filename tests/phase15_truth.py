"""Phase 15 truth: is the Earth Search v1 offset removed from, or present in, each scene's pixels?

Independent of Terraproof (never imports it). For every scene in the frozen manifest
(docs/plans/Terraproof_Phase15_PLAN.md §5):

1. Find the identical ESA product (same `s2:product_uri`) in Planetary Computer `sentinel-2-l2a`
   (ESA DN as published); if none, in Earth Search `sentinel-2-c1-l2a`, only with an identical product URI.
2. Read the same 256 x 256 B04 window from both copies, at the first of three fixed positions with
   >= 10 000 jointly valid (non-zero) pixels.
3. State: `removed` when >= 99 % of jointly valid v1 pixels equal other - 1000; `present` when >= 99 %
   equal other; otherwise `undetermined`. No identical product found -> `undetermined`.

    python tests/phase15_truth.py SCENES_DIR TRUTH.json
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

ES = "https://earth-search.aws.element84.com/v1"
PC = "https://planetarycomputer.microsoft.com/api/stac/v1"
PC_TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel2l2a01/sentinel2-l2"
SIZE = 256
POSITIONS = ((10980 - SIZE) // 2, 2745 - SIZE // 2, 8235 - SIZE // 2)  # centre, then two quarter points
MIN_VALID = 10_000
SHARE = 0.99
GDAL_ENV = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "GDAL_HTTP_MAX_RETRY": "4", "GDAL_HTTP_RETRY_DELAY": "2"}


def _json(url: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json",
                                                              "User-Agent": "terraproof-phase15"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def _uri_key(uri: str | None, same_generation: bool) -> tuple | None:
    """S2A_MSIL2A_<sensing>_N<baseline>_R<orbit>_T<tile>_<generation>.SAFE -> comparison key."""
    parts = (uri or "").removesuffix(".SAFE").split("_")
    if len(parts) != 7:
        return None
    return tuple(parts) if same_generation else tuple(parts[:6])  # drop the generation time


def _same_product(endpoint: str, collection: str, item: dict, same_generation: bool) -> dict | None:
    props = item["properties"]
    want = _uri_key(props.get("s2:product_uri"), same_generation)
    if want is None:
        return None
    day = props["datetime"][:10]
    body = {"collections": [collection], "datetime": f"{day}T00:00:00Z/{day}T23:59:59Z", "limit": 100,
            "bbox": item["bbox"]}
    for feature in _json(f"{endpoint}/search", body).get("features", []):
        if _uri_key(feature["properties"].get("s2:product_uri"), same_generation) == want:
            return feature
    return None


def _window(href: str, col: int, row: int) -> np.ndarray:
    with rasterio.Env(**GDAL_ENV), rasterio.open(href) as src:
        return src.read(1, window=Window(col, row, SIZE, SIZE)).astype(np.int64)


def decide(v1: np.ndarray, other: np.ndarray) -> dict:
    valid = (v1 > 0) & (other > 0)
    count = int(valid.sum())
    if count < MIN_VALID:
        return {"valid": count}
    a, b = v1[valid], other[valid]
    removed, present = float(np.mean(a == b - 1000)), float(np.mean(a == b))
    state = "removed" if removed >= SHARE else "present" if present >= SHARE else "undetermined"
    return {"valid": count, "share_minus_1000": removed, "share_equal": present, "state": state}


def truth(item: dict, pc_token: str) -> dict:
    record = {"id": item["id"], "product_uri": item["properties"].get("s2:product_uri")}
    pair = source = None
    for endpoint, collection, label, same_generation in (
            (PC, "sentinel-2-l2a", "planetary-computer", True),
            (ES, "sentinel-2-c1-l2a", "earth-search-c1", True),
            (PC, "sentinel-2-l2a", "planetary-computer-other-generation", False)):
        pair = _same_product(endpoint, collection, item, same_generation)
        if pair is not None:
            source = label
            break
    if pair is None:
        return {**record, "state": "undetermined", "reason": "no matching product found"}
    v1_href = item["assets"]["red"]["href"]
    other_href = pair["assets"]["B04" if source.startswith("planetary-computer") else "red"]["href"]
    if source.startswith("planetary-computer"):
        other_href = f"{other_href}?{pc_token}"
    for position in POSITIONS:
        result = decide(_window(v1_href, position, position), _window(other_href, position, position))
        if "state" in result:
            return {**record, "pair_source": source, "pair_id": pair["id"], "window": [position, position, SIZE, SIZE],
                    **result}
    return {**record, "pair_source": source, "pair_id": pair["id"], "state": "undetermined",
            "reason": "no window with enough jointly valid pixels"}


def main(scenes: Path, out: Path) -> None:
    manifest_bytes = (scenes / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    pc_token = _json(PC_TOKEN)["token"]  # public anonymous token: used in memory only, never written
    rows = []
    for set_name in ("set_a", "set_b"):
        for entry in manifest[set_name]:
            item_path = scenes / entry["item_file"]
            if hashlib.sha256(item_path.read_bytes()).hexdigest() != entry["item_sha256"]:
                rows.append({"id": entry["id"], "set": set_name, "state": "undetermined", "reason": "item hash mismatch"})
                continue
            item = json.loads(item_path.read_text(encoding="utf-8"))
            try:
                row = truth(item, pc_token)
            except Exception as error:  # a network failure leaves the scene undetermined, never guessed
                row = {"id": entry["id"], "state": "undetermined", "reason": f"read failed: {type(error).__name__}"}
            rows.append({**row, "set": set_name, "year": entry["datetime"][:4],
                         "flag": entry.get("earthsearch:boa_offset_applied"),
                         "baseline": entry.get("s2:processing_baseline"), "item_file": entry["item_file"]})
            print(row["id"], row["state"], flush=True)
    out.write_text(json.dumps({"schema": "terraproof.phase15-truth/1",
                               "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                               "rows": rows}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())

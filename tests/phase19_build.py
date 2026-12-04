"""Phase 19 material: seed-drawn Planetary Computer rasters whose files declare a numeric fill (plan §4).

Never imports terraproof. The truth is known by construction from the nodata value the producer wrote in each
served GeoTIFF: per drawn collection, (A) a window holding that fill with the value declared as nodata, (B) the
same window with the nodata tag removed, and (C) a window without the fill, tag removed.

    python tests/phase19_build.py OUT_DIR

OUT_DIR gets one folder per collection that yielded material, a `dry/` folder from the next eligible collection
outside the draw (for checking the run script), and `manifest.json`.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

SEED = 2026120319
DRAW = 30
PAGE = 50
SIDE = 512
FILL_SHARE_MIN = 0.01
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{}"
# centre, the four quarter points, then the four corners (plan §4)
POSITIONS = [(0.5, 0.5), (0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75), (0, 0), (1, 0), (0, 1), (1, 1)]
GDAL_ENV = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "GDAL_HTTP_MAX_RETRY": "3", "GDAL_HTTP_RETRY_DELAY": "2"}


def _get(url: str) -> dict:
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "phase19-build"}),
                                        timeout=60) as response:
                return json.load(response)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(5)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tiff_data(asset: dict) -> bool:
    return "image/tiff" in str(asset.get("type", "")) and "data" in asset.get("roles", ["data"])


def _usable(value) -> bool:
    return value is not None and value != 0 and not math.isnan(value)


class Signer:
    """One SAS token per collection, fetched once."""

    def __init__(self):
        self.tokens = {}

    def __call__(self, collection: str, href: str) -> str:
        if collection not in self.tokens:
            self.tokens[collection] = _get(TOKEN.format(collection)).get("token", "")
        return "/vsicurl/" + href + ("&" if "?" in href else "?") + self.tokens[collection]


def _first_fill_asset(collection: str, item: dict, sign: Signer):
    """The first GeoTIFF data asset (sorted key) whose file declares a band-1 nodata other than 0 and NaN."""
    for key in sorted(item.get("assets", {})):
        asset = item["assets"][key]
        if not _tiff_data(asset):
            continue
        try:
            with rasterio.open(sign(collection, asset["href"])) as src:
                if _usable(src.nodatavals[0]):
                    return key, asset
        except Exception:
            continue
    return None


def _eligible(collection: str, sign: Signer) -> bool:
    try:
        first = _get(f"{STAC}/collections/{collection}/items?limit=1").get("features", [])
        return bool(first) and _first_fill_asset(collection, first[0], sign) is not None
    except Exception:
        return False


def _windows(width: int, height: int):
    w, h = min(SIDE, width), min(SIDE, height)
    for fx, fy in POSITIONS:
        col = min(max(round(fx * width - w / 2), 0), width - w)
        row = min(max(round(fy * height - h / 2), 0), height - h)
        yield Window(col, row, w, h)


def _write(path: Path, src, window: Window, data: np.ndarray, nodata) -> str:
    profile = {"driver": "GTiff", "width": data.shape[1], "height": data.shape[0], "count": 1,
               "dtype": data.dtype.name, "crs": src.crs, "transform": src.window_transform(window),
               "nodata": nodata}
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data, 1)
    return _sha256(path)


def _material(collection: str, rng: random.Random, folder: Path, sign: Signer) -> dict:
    """Draw one Item, find its fill and clean windows, write A/B/C. Returns the record (with `skipped` if none)."""
    record = {"collection": collection}
    page = _get(f"{STAC}/collections/{collection}/items?limit={PAGE}")
    items = sorted(page.get("features", []), key=lambda item: item["id"])
    if not items:
        return {**record, "skipped": "no items on the first page"}
    item = rng.choice(items)
    record["item"] = item["id"]
    picked = _first_fill_asset(collection, item, sign)
    if picked is None:
        return {**record, "skipped": "the drawn Item has no GeoTIFF data asset declaring a usable nodata"}
    key, asset = picked
    record["asset"] = key
    with rasterio.open(sign(collection, asset["href"])) as src:
        fill = src.nodatavals[0]
        typed = np.dtype(src.dtypes[0]).type(fill)
        record.update(declared_nodata=typed.item(), dtype=src.dtypes[0], width=src.width, height=src.height)
        fill_window = clean_window = None
        for window in _windows(src.width, src.height):
            data = src.read(1, window=window)
            share = float(np.count_nonzero(data == typed)) / data.size
            if fill_window is None and share >= FILL_SHARE_MIN:
                fill_window = (window, data, share)
            if clean_window is None and share == 0 and np.unique(data).size > 1:
                clean_window = (window, data)
            if fill_window and clean_window:
                break
        if not fill_window and not clean_window:
            return {**record, "skipped": "no fill window and no clean window at the nine positions"}
        folder.mkdir(parents=True, exist_ok=False)
        files = {}
        if fill_window:
            window, data, share = fill_window
            record.update(fill_window=[window.col_off, window.row_off, window.width, window.height],
                          fill_share=round(share, 6))
            files["A_declared.tif"] = _write(folder / "A_declared.tif", src, window, data, typed.item())
            files["B_undeclared.tif"] = _write(folder / "B_undeclared.tif", src, window, data, None)
        else:
            record["no_fill_window"] = "no window at the nine positions holds >= 1% fill"
        if clean_window:
            window, data = clean_window
            record["clean_window"] = [window.col_off, window.row_off, window.width, window.height]
            files["C_clean.tif"] = _write(folder / "C_clean.tif", src, window, data, None)
        else:
            record["no_clean_window"] = "no window at the nine positions is fill-free with more than one value"
    record["sha256"] = files
    return record


def main(out_dir: Path) -> None:
    sign = Signer()
    with rasterio.Env(**GDAL_ENV):
        collections = sorted(c["id"] for c in _get(f"{STAC}/collections")["collections"])
        eligible = [c for c in collections if _eligible(c, sign)]
        print(f"eligible {len(eligible)} of {len(collections)}", flush=True)
        rng = random.Random(SEED)
        order = list(eligible)
        rng.shuffle(order)

        out_dir.mkdir(parents=True, exist_ok=False)
        picks, skipped, walked = [], [], 0
        for collection in order:
            if len(picks) == DRAW:
                break
            walked += 1
            try:
                record = _material(collection, rng, out_dir / collection, sign)
            except Exception as error:  # recorded, never retried by hand
                record = {"collection": collection, "skipped": f"{type(error).__name__}: {error}"[:300]}
            (skipped if "skipped" in record else picks).append(record)
            print(collection, "skipped: " + record["skipped"] if "skipped" in record else "ok", flush=True)

        dry = None
        for collection in order[walked:]:
            try:
                dry = _material(collection, random.Random(SEED + 1), out_dir / "dry", sign)
            except Exception as error:
                dry = {"collection": collection, "skipped": f"{type(error).__name__}: {error}"[:300]}
            if "skipped" not in dry:
                break

    manifest = {"seed": SEED, "draw": DRAW, "page": PAGE, "side": SIDE, "fill_share_min": FILL_SHARE_MIN,
                "stac": STAC, "collections_listed": len(collections), "eligible": eligible,
                "walked": walked, "picks": picks, "skipped": skipped, "dry": dry}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"eligible {len(eligible)} of {len(collections)}; walked {walked}; yielded {len(picks)}; "
          f"skipped {len(skipped)}; dry {dry and dry.get('collection')}; "
          f"manifest sha256 {_sha256(out_dir / 'manifest.json')}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

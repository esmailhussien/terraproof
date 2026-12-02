"""Phase 15 run: does `rs.scale_applied_once` answer the Earth Search offset question right (plan §2, §6)?

For every scene whose truth is `removed` or `present` (tests/phase15_truth.py), it does the following:
- writes the v1 B04 DN window (the truth's window), and two reflectance windows from it: DN / 10000
  (offset 0) and (DN - 1000) / 10000 (offset -0.1), with DN 0 as NaN;
- runs `terraproof check OUT --reference-input DN --stac-item ITEM --stac-asset red --processing-full-scan`
  on each.

The correct decode is offset 0 for `removed` and -0.1 for `present`. The truth is read only to score,
after both checks of a scene have run.

    python tests/phase15_run.py SCENES_DIR TRUTH.json WORK_DIR RESULT.json
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

GDAL_ENV = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "GDAL_HTTP_MAX_RETRY": "4", "GDAL_HTTP_RETRY_DELAY": "2"}
TARGET = "rs.scale_applied_once"


def _write_windows(href: str, window: list[int], folder: Path) -> dict[str, Path]:
    col, row, width, height = window
    folder.mkdir(parents=True, exist_ok=True)
    with rasterio.Env(**GDAL_ENV), rasterio.open(href) as src:
        win = Window(col, row, width, height)
        dn = src.read(1, window=win)
        profile = {"driver": "GTiff", "width": width, "height": height, "count": 1, "crs": src.crs,
                   "transform": src.window_transform(win)}
    paths = {"dn": folder / "dn.tif", "offset0": folder / "refl_offset0.tif", "offset01": folder / "refl_offset-0.1.tif"}
    with rasterio.open(paths["dn"], "w", dtype="uint16", nodata=0, **profile) as dst:
        dst.write(dn, 1)
    nodata = dn == 0
    for key, offset in (("offset0", 0.0), ("offset01", -1000.0)):
        refl = ((dn.astype("float64") + offset) / 10000.0).astype("float32")
        refl[nodata] = np.nan
        with rasterio.open(paths[key], "w", dtype="float32", nodata=float("nan"), **profile) as dst:
            dst.write(refl, 1)
    return paths


def _status(output: Path, dn: Path, item: Path) -> tuple[str, str]:
    completed = subprocess.run([sys.executable, "-m", "terraproof", "check", str(output), "--reference-input", str(dn),
                                "--stac-item", str(item), "--stac-asset", "red", "--processing-full-scan",
                                "--format", "json"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        checks = json.loads(completed.stdout).get("checks", [])
    except ValueError:
        return "error", (completed.stderr or completed.stdout)[-300:]
    found = next((c for c in checks if c["id"] == TARGET), None)
    return (found["status"], found["message"]) if found else ("absent", "")


def main(scenes: Path, truth_path: Path, work: Path, out: Path) -> None:
    truth = json.loads(truth_path.read_text(encoding="utf-8"))
    rows = []
    for row in truth["rows"]:
        if row.get("state") not in ("removed", "present"):
            rows.append({"id": row["id"], "set": row["set"], "year": row.get("year"), "flag": row.get("flag"),
                         "truth": row.get("state"), "scored": False})
            continue
        item_path = scenes / row["item_file"]
        item = json.loads(item_path.read_text(encoding="utf-8"))
        paths = _write_windows(item["assets"]["red"]["href"], row["window"], work / row["id"])
        result = {}
        for key in ("offset0", "offset01"):
            result[key] = _status(paths[key], paths["dn"], item_path)
        correct, wrong = ("offset0", "offset01") if row["state"] == "removed" else ("offset01", "offset0")
        rows.append({"id": row["id"], "set": row["set"], "year": row["year"], "flag": row["flag"],
                     "truth": row["state"], "scored": True,
                     "correct_decode": result[correct][0], "wrong_decode": result[wrong][0],
                     "answered": result[correct][0] == "pass" and result[wrong][0] == "fail",
                     "false_assurance": result[wrong][0] == "pass", "wrong_answer": result[correct][0] == "fail",
                     "messages": {key: value[1][:300] for key, value in result.items()}})
        print(row["id"], row["state"], result["offset0"][0], result["offset01"][0], flush=True)
    scored = [r for r in rows if r["scored"]]

    def rate(subset: list[dict]) -> dict:
        return {"scenes": len(subset), "answered": sum(r["answered"] for r in subset)}

    summary = {
        "false_assurance": sum(r["false_assurance"] for r in scored),
        "wrong_answers": sum(r["wrong_answer"] for r in scored),
        "removed": rate([r for r in scored if r["truth"] == "removed"]),
        "present": rate([r for r in scored if r["truth"] == "present"]),
        "set_a": rate([r for r in scored if r["set"] == "set_a"]),
        "by_year": {year: {"removed": sum(r["truth"] == "removed" for r in rows if r["year"] == year),
                           "present": sum(r["truth"] == "present" for r in rows if r["year"] == year),
                           "undetermined": sum(r["truth"] not in ("removed", "present") for r in rows if r["year"] == year),
                           "answered": sum(r.get("answered", False) for r in rows if r["year"] == year)}
                    for year in sorted({r["year"] for r in rows if r["year"]})},
    }
    out.write_text(json.dumps({"schema": "terraproof.phase15-run/1", "rows": rows, "summary": summary}, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(*(Path(arg).resolve() for arg in sys.argv[1:5]))

"""Phase 19 run: does `raster.nodata_declared` name undeclared fill in real rasters (plan §2, §5)?

For every collection drawn by tests/phase19_build.py it runs the pinned product, then the product before this
change, on each delivered file:

    terraproof check FILE.tif

All files of a collection are checked before the truth (the file name and manifest) is used for scoring (§5):
- false alarm, declared: `A_declared.tif` gets `fail` (bar 0);
- false alarm, clean: `C_clean.tif` gets `fail` (bar 0);
- answered, conventional: `B_undeclared.tif` whose declared nodata is a fill candidate for its dtype (plan §3.2,
  restated here without importing terraproof) gets `fail` naming that value (bar >= 90 %);
- answered, all: every `B_undeclared.tif` (reported, misses listed by fill value);
- before this change: how many `B_undeclared.tif` are named as fill (reported); seconds per file (reported).

    python tests/phase19_run.py PRODUCT_DIR BASELINE_DIR CASES_DIR RESULT.json [--dry]

With --dry it checks only the `dry/` collection outside the draw and writes nothing.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

PINNED = "18251aa"
BASELINE = "0550716"
TARGET = "raster.nodata_declared"
FILES = ("A_declared", "B_undeclared", "C_clean")
NINES = (-999, -9999, -99999, -999999, -32767, -32768)


def _candidate(value: float, dtype: str) -> bool:
    """Plan §3.2: the dtype's extremes (not unsigned 0), +-float32/float64 maxima for floats, and the
    conventional nines where the dtype holds them; never 0."""
    kind = np.dtype(dtype)
    if value == 0:
        return False
    if kind.kind in "iu":
        info = np.iinfo(kind)
        values = {info.max} | ({info.min, *NINES} if kind.kind == "i" else set())
        return value in {float(v) for v in values if info.min <= v <= info.max}
    if kind.kind == "f":
        bigs = [float(np.finfo(np.float32).max), float(np.finfo(np.float64).max)]
        values = {*NINES, *bigs, *(-b for b in bigs)}
        with np.errstate(over="ignore"):
            return value in {float(v) for v in values if float(kind.type(v)) == v}
    return False


def _checkout(product: Path, commit: str) -> dict:
    head = subprocess.run(["git", "-C", str(product), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(product), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True).stdout.strip()
    if not head.startswith(commit) or dirty:
        raise SystemExit(f"product at {product} is {head or '?'} (dirty={bool(dirty)}); the run needs a clean {commit}")
    env = {**os.environ, "PYTHONPATH": str(product / "src")}
    imported = subprocess.run([sys.executable, "-c", "import terraproof; print(terraproof.__file__)"],
                              capture_output=True, text=True, env=env).stdout.strip()
    if not Path(imported).resolve().is_relative_to((product / "src").resolve()):
        raise SystemExit(f"terraproof imports from {imported}, not from {product / 'src'}")
    return {"commit": head, "clean": True, "imported_from": imported}


def _check(product: Path, path: Path) -> dict:
    env = {**os.environ, "PYTHONPATH": str(product / "src")}
    start = time.perf_counter()
    proc = subprocess.run([sys.executable, "-m", "terraproof", "check", str(path)],
                          capture_output=True, text=True, env=env)
    seconds = time.perf_counter() - start
    report = json.loads(proc.stdout)
    [found] = [c for c in report["checks"] if c["id"] == TARGET]
    fills = found.get("evidence", {}).get("undeclared_fill") or []
    return {"exit": proc.returncode, "status": found["status"], "message": found["message"],
            "named_values": [f["value"] for f in fills], "seconds": round(seconds, 2)}


def _collection(product: Path, folder: Path) -> dict:
    return {name: _check(product, folder / f"{name}.tif") for name in FILES if (folder / f"{name}.tif").exists()}


def _named(check: dict | None, value: float) -> bool:
    return bool(check) and check["status"] == "fail" and any(
        math.isclose(float(v), float(value), rel_tol=1e-6) for v in check["named_values"])


def main(product: Path, baseline: Path, cases: Path, out: Path | None, dry: bool) -> None:
    record = {"product": _checkout(product, PINNED), "baseline": _checkout(baseline, BASELINE)}
    manifest = json.loads((cases / "manifest.json").read_text(encoding="utf-8"))
    if dry:
        folder = cases / "dry"
        print(json.dumps({"collection": manifest["dry"]["collection"], "declared_nodata":
                          manifest["dry"].get("declared_nodata"), "product": _collection(product, folder),
                          "baseline": _collection(baseline, folder)}, indent=2))
        return

    rows = []
    for pick in manifest["picks"]:
        folder = cases / pick["collection"]
        rows.append({**{k: pick.get(k) for k in ("collection", "item", "asset", "dtype", "declared_nodata")},
                     "product": _collection(product, folder), "baseline": _collection(baseline, folder)})

    def has(row, name):
        return name in row["product"]

    filled = [r for r in rows if has(r, "B_undeclared")]
    conventional = [r for r in filled if _candidate(float(r["declared_nodata"]), r["dtype"])]
    answered = lambda r: _named(r["product"]["B_undeclared"], r["declared_nodata"])  # noqa: E731
    seconds = [c["seconds"] for r in rows for c in r["product"].values()]
    score = {
        "collections": len(rows),
        "declared_files": sum(has(r, "A_declared") for r in rows),
        "clean_files": sum(has(r, "C_clean") for r in rows),
        "false_alarm_declared": sum(has(r, "A_declared") and r["product"]["A_declared"]["status"] == "fail"
                                    for r in rows),
        "false_alarm_clean": sum(has(r, "C_clean") and r["product"]["C_clean"]["status"] == "fail" for r in rows),
        "fill_files": len(filled),
        "conventional_fill_files": len(conventional),
        "answered_conventional": sum(answered(r) for r in conventional),
        "answered_all": sum(answered(r) for r in filled),
        "baseline_named": sum(_named(r["baseline"]["B_undeclared"], r["declared_nodata"]) for r in filled),
        "baseline_status_on_fill": sorted({r["baseline"]["B_undeclared"]["status"] for r in filled}),
        "missed": [{"collection": r["collection"], "dtype": r["dtype"], "declared_nodata": r["declared_nodata"],
                    "conventional": r in conventional, "status": r["product"]["B_undeclared"]["status"]}
                   for r in filled if not answered(r)],
        "false_alarms": [{"collection": r["collection"], "file": name, "message": r["product"][name]["message"]}
                         for r in rows for name in ("A_declared", "C_clean")
                         if has(r, name) and r["product"][name]["status"] == "fail"],
        "seconds_per_file": {"median": float(np.median(seconds)) if seconds else None,
                             "max": max(seconds) if seconds else None},
    }
    score["bars"] = {
        "false_alarm_declared_0": score["false_alarm_declared"] == 0,
        "false_alarm_clean_0": score["false_alarm_clean"] == 0,
        "answer_rate_conventional_90": bool(conventional) and score["answered_conventional"] >= 0.9 * len(conventional),
    }
    record.update(manifest_picks=len(rows), score=score, rows=rows)
    out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(score, indent=2))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--dry"]
    main(Path(args[0]), Path(args[1]), Path(args[2]), Path(args[3]) if len(args) > 3 else None, "--dry" in sys.argv)

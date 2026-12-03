"""Phase 18 run: does `crs.area_of_use` name swapped latitude/longitude in real point layers (plan §2, §5)?

For every drawn country (tests/phase18_build.py) it runs the pinned product on both layers against the
country's AOI, then the same on the product before this change:

    terraproof check LAYER.gpkg --aoi aoi.gpkg

Both layers of a country are checked before the truth (the file name) is used for scoring. Scoring (§5):
- false alarm: `correct.gpkg` gets `fail` (bar 0);
- wrong cause: `correct.gpkg` gets `swapped_axes_suspected` (bar 0);
- answered: `swapped.gpkg` gets `fail` with `swapped_axes_suspected` (bar >= 80 % of countries);
- before this change: how many swapped layers `fail` at all, and how many name the swap (reported).

    python tests/phase18_run.py PRODUCT_DIR BASELINE_DIR CASES_DIR RESULT.json [--dry]

With --dry it checks only the `dry/` country outside the draw and writes nothing.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PINNED = "6ff5d73"
BASELINE = "5353bcd"
TARGET = "crs.area_of_use"
LAYERS = ("correct", "swapped")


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


def _check(product: Path, layer: Path, aoi: Path) -> dict:
    env = {**os.environ, "PYTHONPATH": str(product / "src")}
    proc = subprocess.run([sys.executable, "-m", "terraproof", "check", str(layer), "--aoi", str(aoi)],
                          capture_output=True, text=True, env=env)
    report = json.loads(proc.stdout)
    [area] = [c for c in report["checks"] if c["id"] == TARGET]
    evidence = area.get("evidence", {})
    return {"exit": proc.returncode, "status": area["status"], "message": area["message"],
            "swapped_axes_suspected": evidence.get("swapped_axes_suspected") is True,
            "aoi_coordinate_share": evidence.get("aoi_coordinate_share"),
            "swapped_aoi_coordinate_share": evidence.get("swapped_aoi_coordinate_share")}


def _country(product: Path, folder: Path) -> dict:
    return {layer: _check(product, folder / f"{layer}.gpkg", folder / "aoi.gpkg") for layer in LAYERS}


def main(product: Path, baseline: Path, cases: Path, out: Path | None, dry: bool) -> None:
    record = {"product": _checkout(product, PINNED), "baseline": _checkout(baseline, BASELINE)}
    manifest = json.loads((cases / "manifest.json").read_text(encoding="utf-8"))
    if dry:
        folder = cases / "dry"
        print(json.dumps({"code": manifest["dry"]["code"], "product": _country(product, folder),
                          "baseline": _country(baseline, folder)}, indent=2))
        return

    rows = []
    for pick in manifest["picks"]:
        folder = cases / pick["code"]
        rows.append({"code": pick["code"], "name": pick["name"], "places": pick["places"],
                     "product": _country(product, folder), "baseline": _country(baseline, folder)})

    def count(side: str, layer: str, test) -> int:
        return sum(1 for r in rows if test(r[side][layer]))

    n = len(rows)
    score = {
        "countries": n,
        "false_alarm": count("product", "correct", lambda c: c["status"] == "fail"),
        "wrong_cause": count("product", "correct", lambda c: c["swapped_axes_suspected"]),
        "answered": count("product", "swapped", lambda c: c["status"] == "fail" and c["swapped_axes_suspected"]),
        "baseline_swapped_fail": count("baseline", "swapped", lambda c: c["status"] == "fail"),
        "baseline_swapped_named": count("baseline", "swapped",
                                        lambda c: c["status"] == "fail" and c["swapped_axes_suspected"]),
        "missed": [{"code": r["code"], "name": r["name"], "status": r["product"]["swapped"]["status"],
                    "aoi_coordinate_share": r["product"]["swapped"]["aoi_coordinate_share"],
                    "swapped_aoi_coordinate_share": r["product"]["swapped"]["swapped_aoi_coordinate_share"]}
                   for r in rows if not r["product"]["swapped"]["swapped_axes_suspected"]],
    }
    score["bars"] = {"false_alarm_0": score["false_alarm"] == 0, "wrong_cause_0": score["wrong_cause"] == 0,
                     "answer_rate_80": score["answered"] >= 0.8 * n}
    record.update(manifest_picks=n, score=score, rows=rows)
    out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(score, indent=2))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--dry"]
    main(Path(args[0]), Path(args[1]), Path(args[2]), Path(args[3]) if len(args) > 3 else None, "--dry" in sys.argv)

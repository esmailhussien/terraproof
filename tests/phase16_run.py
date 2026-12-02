"""Phase 16 run: does `rs.index_formula` certify the right NDVI on real Sentinel-2 scenes (plan §2, §6)?

For every scene the truth determined (tests/phase16_truth.py), it runs the pinned product on both NDVI
deliverables, with and without the scene's frozen STAC Item:

    terraproof check NDVI.tif --index-formula ndvi --band red=B04.tif --band nir=B08.tif [--stac-item ITEM.json]

Both deliverables of a scene are checked before its truth label is read. Scoring (§6):
- false assurance: the wrong NDVI gets `pass` with `--stac-item` (bar 0);
- wrong answer: the correct NDVI gets `fail` with `--stac-item` (bar 0);
- answered: correct `pass` and wrong `fail` with `--stac-item` (bar >= 80 % of determined scenes);
- without `--stac-item`: how many wrong NDVIs still pass (reported).

    python tests/phase16_run.py PRODUCT_DIR SCENES_DIR TRUTH.json RESULT.json
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PINNED = "3c48817"
TARGET = "rs.index_formula"
DELIVERABLES = ("ndvi_raw", "ndvi_minus1000")


def _product(product: Path) -> dict:
    head = subprocess.run(["git", "-C", str(product), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "-C", str(product), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True).stdout.strip()
    if not head.startswith(PINNED) or dirty:
        raise SystemExit(f"product at {product} is {head or '?'} (dirty={bool(dirty)}); the run needs a clean {PINNED}")
    env = {**os.environ, "PYTHONPATH": str(product / "src")}
    imported = subprocess.run([sys.executable, "-c", "import terraproof; print(terraproof.__file__)"],
                              capture_output=True, text=True, env=env).stdout.strip()
    if not Path(imported).resolve().is_relative_to((product / "src").resolve()):
        raise SystemExit(f"terraproof imports from {imported}, not from {product / 'src'}")
    return {"commit": head, "clean": True, "imported_from": imported}


def _check(product: Path, output: Path, red: Path, nir: Path, item: Path | None) -> dict:
    command = [sys.executable, "-m", "terraproof", "check", str(output), "--index-formula", "ndvi",
               "--band", f"red={red}", "--band", f"nir={nir}", "--format", "json"]
    if item is not None:
        command += ["--stac-item", str(item)]
    env = {**os.environ, "PYTHONPATH": str(product / "src")}
    env.pop("CI", None)
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    try:
        checks = json.loads(completed.stdout).get("checks", [])
    except ValueError:
        return {"status": "error", "message": (completed.stderr or completed.stdout)[-300:]}
    found = next((c for c in checks if c.get("id") == TARGET), None)
    if found is None:
        return {"status": "absent", "message": ""}
    evidence = found.get("evidence", found)
    return {"status": found["status"], "message": found.get("message", "")[:300],
            **{key: evidence.get(key) for key in ("matches_raw_dn_index", "matches_offset_subtracted_index",
                                                  "source_decode_verified", "stac_assets", "compared_cells",
                                                  "mismatched_cells", "unsupported_output_cells", "extra_masked_cells")
               if key in evidence}}


def main(product: Path, scenes: Path, truth_path: Path, out: Path) -> None:
    pinned = _product(product)
    truth = json.loads(truth_path.read_text(encoding="utf-8"))
    work = Path(truth["work_dir"])
    rows = []
    for row in truth["rows"]:
        base = {key: row.get(key) for key in ("id", "set", "year", "tile", "baseline", "offset")}
        if row.get("state") != "determined":
            rows.append({**base, "scored": False, "truth": "undetermined", "reason": row.get("reason")})
            continue
        folder, item = work / row["id"], scenes / row["item_file"]
        results = {}
        for name in DELIVERABLES:
            for mode, stac in (("stac", item), ("no_stac", None)):
                results[f"{name}|{mode}"] = _check(product, folder / f"{name}.tif", folder / "B04.tif",
                                                   folder / "B08.tif", stac)
        correct, wrong = row["correct"], row["wrong"]  # read only after both deliverables were checked
        c, w = results[f"{correct}|stac"]["status"], results[f"{wrong}|stac"]["status"]
        cn, wn = results[f"{correct}|no_stac"]["status"], results[f"{wrong}|no_stac"]["status"]
        rows.append({**base, "scored": True, "truth": correct, "correct_stac": c, "wrong_stac": w,
                     "correct_no_stac": cn, "wrong_no_stac": wn,
                     "answered": c == "pass" and w == "fail", "false_assurance": w == "pass", "wrong_answer": c == "fail",
                     "wrong_diagnosed": bool(results[f"{wrong}|stac"].get("matches_raw_dn_index")
                                             or results[f"{wrong}|stac"].get("matches_offset_subtracted_index")),
                     "results": results})
        print(row["id"], row["set"], row["offset"], "stac:", c, w, "no-stac:", cn, wn, flush=True)
    scored = [r for r in rows if r["scored"]]

    def rate(subset: list[dict]) -> dict:
        return {"scenes": len(subset), "answered": sum(r["answered"] for r in subset),
                "false_assurance": sum(r["false_assurance"] for r in subset),
                "wrong_answers": sum(r["wrong_answer"] for r in subset),
                "wrong_passes_without_stac": sum(r["wrong_no_stac"] == "pass" for r in subset)}

    answered = sum(r["answered"] for r in scored)
    summary = {
        "product": pinned,
        "manifest_sha256": truth["manifest_sha256"],
        "scenes": len(rows), "determined": len(scored), "undetermined": len(rows) - len(scored),
        "all": rate(scored),
        "by_set": {name: rate([r for r in scored if r["set"] == name]) for name in ("P-post", "P-pre", "C")},
        "by_offset": {str(value): rate([r for r in scored if r["offset"] == value]) for value in (-1000, 0)},
        "wrong_fails_diagnosed": sum(r["wrong_diagnosed"] for r in scored if r["wrong_stac"] == "fail"),
        "bars": {"false_assurance_zero": sum(r["false_assurance"] for r in scored) == 0,
                 "wrong_answers_zero": sum(r["wrong_answer"] for r in scored) == 0,
                 "answer_rate": (answered / len(scored)) if scored else None,
                 "answer_rate_at_least_80": bool(scored) and answered / len(scored) >= 0.8},
    }
    out.write_text(json.dumps({"schema": "terraproof.phase16-run/1", "rows": rows, "summary": summary}, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(*(Path(arg).resolve() for arg in sys.argv[1:5]))

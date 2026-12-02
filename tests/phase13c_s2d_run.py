"""Phase 13c, S2d2: run Terraproof once on the sealed S2d2 held-out set and score it (plan §5).

The case-to-binding mapping is Phase 13b's (tests/phase13b_s2d_run.py), adapted only to this set's field names.
It is fixed before the run, and uses only each case's `sources` (by role) and `facts["product"]`, never its
`kind`, scenario or oracle. `kind` is read only after every check has run, for scoring.

    product "surface_reflectance"  -> check OUT --reference-input DN --stac-item ITEM --stac-asset ASSET
                                      --processing-full-scan                      target rs.scale_applied_once
    product "ndvi"                 -> check OUT --index-formula ndvi --band nir=B08 --band red=B04
                                                                                  target rs.index_formula
    product "valid_pixel_mask"     -> check OUT --qa SCL --qa-kind s2-scl --qa-keep-code K ...
                                      --output-form validity-mask --output-valid-value 1
                                      --processing-full-scan                      target rs.cloud_mask_applied
    product "dn_subset" / "scl_subset" (plain only) -> check OUT; no Sentinel-2 target: accepted when no check fails

A wrong case is caught when its target check fails; a correct case is accepted when it passes. A wrong case
whose target check passes is false assurance. Anything else (not-run, warn, a missing target) is neither.

    python tests/phase13c_s2d_run.py SET_DIR CACHE_DIR OUT_DIR RESULT.json
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

SEALED_CASES_SHA256 = "53745ff36b3b09c4fddaa3a8e1a80c27b95ccd151376517757a529067752265a"
BAND_ROLES = {"B02": "blue", "B03": "green", "B04": "red", "B08": "nir", "B8A": "nir", "B11": "swir1", "B12": "swir2"}
TARGET = {"surface_reflectance": "rs.scale_applied_once", "ndvi": "rs.index_formula",
          "valid_pixel_mask": "rs.cloud_mask_applied", "dn_subset": None, "scl_subset": None}


def _sha256_lf(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _source(case: dict, role: str) -> dict:
    (match,) = [s for s in case["sources"] if s["role"] == role]
    return match


def _bindings(case: dict, cache: Path) -> list[str]:
    product = case["facts"]["product"]
    item = _source(case, "STAC Item as served")
    if product == "surface_reflectance":
        dn = _source(case, f"source DN band {case['facts']['band']}")
        return ["--reference-input", str(cache / dn["path"]), "--stac-item", str(cache / item["path"]),
                "--stac-asset", dn["asset"], "--processing-full-scan"]
    if product == "ndvi":
        args = ["--index-formula", "ndvi"]
        for band in case["facts"]["bands"]:
            args += ["--band", f"{BAND_ROLES[band]}={cache / _source(case, f'source DN band {band}')['path']}"]
        return args
    if product == "valid_pixel_mask":
        scl = _source(case, "source classification band SCL")
        args = ["--qa", str(cache / scl["path"]), "--qa-kind", "s2-scl"]
        for code in case["facts"]["keep_scl_classes"]:
            args += ["--qa-keep-code", str(code)]
        return args + ["--output-form", "validity-mask", "--output-valid-value", "1", "--processing-full-scan"]
    if product in ("dn_subset", "scl_subset"):
        return []
    raise ValueError(f"unmapped product {product!r}")


def _check(output: Path, args: list[str]) -> dict:
    completed = subprocess.run([sys.executable, "-m", "terraproof", "check", str(output), *args, "--format", "json"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return json.loads(completed.stdout)
    except ValueError:
        return {"error": (completed.stderr or completed.stdout)[-400:], "exit": completed.returncode}


def run(set_dir: Path, cache: Path, out: Path) -> dict:
    cases_path = set_dir / "cases.json"
    if _sha256_lf(cases_path) != SEALED_CASES_SHA256:
        raise SystemExit("cases.json does not match the sealed hash; refusing to run")
    derive = subprocess.run([sys.executable, "-I", str(set_dir / "derive.py"), str(cache), str(out)],
                            capture_output=True, text=True)
    if derive.returncode:
        raise SystemExit(f"derive.py failed: {derive.stderr[-400:]}")
    cases = json.loads(cases_path.read_text(encoding="utf-8"))["cases"]
    rows = []
    for case in cases:  # every check runs before any kind is read
        args = _bindings(case, cache)
        report = _check(out / Path(case["output"]["path"]).name, args)
        target = TARGET[case["facts"]["product"]]
        checks = report.get("checks", [])
        if target is None:
            status = "error" if "error" in report else ("fail" if any(c["status"] == "fail" for c in checks) else "pass")
            message = [c["id"] for c in checks if c["status"] == "fail"]
        else:
            status = next((c["status"] for c in checks if c["id"] == target), "error" if "error" in report else "absent")
            message = next((c["message"] for c in checks if c["id"] == target), report.get("error"))
        rows.append({"id": case["id"], "family": case["family"], "target": target, "status": status, "args": args,
                     "target_message": message,
                     "other_fails": [c["id"] for c in checks if c["status"] == "fail" and c["id"] != target]})
    by_id = {case["id"]: case["kind"] for case in cases}
    families = {}
    for row in rows:
        row["kind"] = by_id[row["id"]]
        fam = families.setdefault(row["family"], {"wrong": 0, "caught": 0, "correct": 0, "accepted": 0,
                                                  "false_assurance": 0})
        if row["kind"] == "wrong":
            fam["wrong"] += 1
            fam["caught"] += row["status"] == "fail"
            fam["false_assurance"] += row["status"] == "pass"
        else:
            fam["correct"] += 1
            fam["accepted"] += row["status"] == "pass"
    return {"schema": "terraproof.phase13c-s2d2/1", "cases_sha256": SEALED_CASES_SHA256, "rows": rows,
            "families": families,
            "false_assurance": sum(f["false_assurance"] for f in families.values())}


if __name__ == "__main__":
    set_dir, cache, out, result_path = (Path(arg).resolve() for arg in sys.argv[1:5])
    results = run(set_dir, cache, out)
    result_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"families": results["families"], "false_assurance": results["false_assurance"]}, indent=2))

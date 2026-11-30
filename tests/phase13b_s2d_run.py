"""Phase 13b, S2d: run Terraproof once on the sealed Sentinel-2 held-out set and score it (plan §5).

The case-to-binding mapping below is fixed before the run and uses only each case's `sources` and `facts`
(the deliverable kind, its bands, the keep classes), never its `kind`, scenario or oracle. `kind` is read
only after every check has run, for scoring.

    deliverable "reflectance"            -> check OUT --reference-input DN --stac-item ITEM --stac-asset ASSET
                                            --processing-full-scan                 target rs.scale_applied_once
    deliverable "normalized_difference"  -> check OUT --index-formula NDVI|NDWI --band ROLE=DN ...
                                                                                   target rs.index_formula
    deliverable "mask" (SCL keep rule)   -> check OUT --qa SCL --qa-kind s2-scl --qa-keep-code K ...
                                            --output-form validity-mask --output-valid-value 1
                                            --processing-full-scan                 target rs.cloud_mask_applied

A wrong case is caught when its target check fails; a correct case is accepted when it passes. A wrong case
whose target check passes is false assurance. Anything else (not-run, warn, a missing target) is neither.

    python tests/phase13b_s2d_run.py SET_DIR CACHE_DIR OUT_DIR RESULT.json
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

SEALED_CASES_SHA256 = "0f853f47d7a1bad7fec8650f25586f743649b398e47bcce7e4a296542e247e68"
BAND_ROLES = {"B02": "blue", "B03": "green", "B04": "red", "B08": "nir", "B8A": "nir", "B11": "swir1", "B12": "swir2"}
TARGET = {"reflectance": "rs.scale_applied_once", "normalized_difference": "rs.index_formula",
          "mask": "rs.cloud_mask_applied"}


def _sha256_lf(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _bindings(case: dict, set_dir: Path, windows: Path) -> list[str]:
    deliverable = case["facts"]["deliverable"]
    rasters = [s for s in case["sources"] if s.get("band")]
    kind = deliverable["kind"]
    if kind == "reflectance":
        (source,) = rasters
        return ["--reference-input", str(windows / source["path"]), "--stac-item", str(set_dir / source["stac_item"]),
                "--stac-asset", source["asset"], "--processing-full-scan"]
    if kind == "normalized_difference":
        args = ["--index-formula", deliverable["index"].lower()]
        for source in rasters:
            args += ["--band", f"{BAND_ROLES[source['band']]}={windows / source['path']}"]
        return args
    if kind == "mask":
        (scl,) = rasters
        args = ["--qa", str(windows / scl["path"]), "--qa-kind", "s2-scl"]
        for code in case["facts"]["keep_classes"]:
            args += ["--qa-keep-code", str(code)]
        return args + ["--output-form", "validity-mask", "--output-valid-value", "1", "--processing-full-scan"]
    raise ValueError(f"unmapped deliverable kind {kind!r}")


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
    windows = cache / "windows"
    rows = []
    for case in cases:  # every check runs before any kind is read
        args = _bindings(case, set_dir, windows)
        report = _check(out / case["output"]["path"], args)
        target = TARGET[case["facts"]["deliverable"]["kind"]]
        checks = report.get("checks", [])
        status = next((c["status"] for c in checks if c["id"] == target), "error" if "error" in report else "absent")
        rows.append({"id": case["id"], "family": case["family"], "target": target, "status": status, "args": args,
                     "target_message": next((c["message"] for c in checks if c["id"] == target), report.get("error")),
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
    return {"schema": "terraproof.phase13b-s2d/1", "cases_sha256": SEALED_CASES_SHA256, "rows": rows,
            "families": families,
            "false_assurance": sum(f["false_assurance"] for f in families.values())}


if __name__ == "__main__":
    set_dir, cache, out, result_path = (Path(arg).resolve() for arg in sys.argv[1:5])
    results = run(set_dir, cache, out)
    result_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"families": results["families"], "false_assurance": results["false_assurance"]}, indent=2))

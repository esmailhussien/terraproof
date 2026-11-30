"""Phase 13b, S2c: lint the frozen Sentinel-2 code corpus once and list every flag for review.

Reads the corpus manifest written by the selector (docs/plans/Terraproof_Phase13b_PLAN.md §3), checks every
stored file against its recorded SHA-256, and runs `terraproof lint` (static; nothing executes) on each project's
stored files. Notebooks are linted natively as `.ipynb`; their stored code-cell copy (`<notebook>.ipynb.py`) is
hash-checked but not linted, so no notebook is counted twice.

Only TP006 and TP007 are scored (§5); every other finding is kept for context. TP005 (credentials or signed links)
is out of scope: its findings are dropped before anything is written, and their content is never printed.

    python tests/phase13b_run.py CORPUS_DIR FLAGS.json
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

SCORED_RULES = {"TP006", "TP007"}
OUT_OF_SCOPE_RULES = {"TP005"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _lint(paths: list[str]) -> dict:
    completed = subprocess.run([sys.executable, "-m", "terraproof", "lint", *paths, "--format", "json"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return json.loads(completed.stdout)
    except ValueError:
        return {"error": (completed.stderr or completed.stdout)[-300:], "exit": completed.returncode}


def _stored(item: dict) -> list[tuple[str, str, bool]]:
    """(stored path, sha256, lint it) for every stored file; a notebook's code-cell copy is verified, not linted."""
    records = []
    for file in item["files"]:
        records.append((file["stored_path"], file["sha256"], True))
        if file.get("code_cells_py"):
            records.append((file["code_cells_py"]["stored_path"], file["code_cells_py"]["sha256"], False))
    return records


def run(corpus: Path) -> dict:
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for item in manifest["items"]:
        row = {"id": item["id"], "repository": item["full_name"],
               "source": f"{item['repository_url']}@{item['pinned_commit']}"}
        files = [(corpus / rel, sha, lint) for rel, sha, lint in _stored(item)]
        mismatched = [str(path) for path, sha, _ in files if not path.is_file() or _sha256(path) != sha]
        if mismatched:
            rows.append({**row, "status": "corpus-mismatch", "files": mismatched})
            continue
        targets = [path for path, _, lint in files if lint]
        report = _lint([str(path) for path in targets])
        if "error" in report:
            rows.append({**row, "status": "error", "detail": report["error"]})
            continue
        flags = [{"rule": f["rule_id"], "scored": f["rule_id"] in SCORED_RULES, "severity": f["severity"],
                  "path": Path(f["path"]).resolve().relative_to(corpus).as_posix(), "line": f["line"],
                  "message": f["message"]}
                 for f in report.get("findings", []) if f["rule_id"] not in OUT_OF_SCOPE_RULES]
        rows.append({**row, "status": "ran", "linted": [p.relative_to(corpus).as_posix() for p in targets],
                     "cells_skipped": report.get("cells_skipped"), "flags": flags})
    scored = [flag for row in rows for flag in row.get("flags", []) if flag["scored"]]
    return {"schema": "terraproof.phase13b-s2c-flags/1", "manifest_sha256": _sha256(corpus / "manifest.json"),
            "rows": rows,
            "summary": {"projects": len(rows), "ran": sum(r["status"] == "ran" for r in rows),
                        "scored_flags": len(scored),
                        "scored_by_rule": {rule: sum(f["rule"] == rule for f in scored) for rule in sorted(SCORED_RULES)},
                        "projects_with_scored_flag": sum(any(f["scored"] for f in r.get("flags", [])) for r in rows),
                        "other_flags": sum(len(r.get("flags", [])) for r in rows) - len(scored)}}


if __name__ == "__main__":
    corpus, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    results = run(corpus)
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(results["summary"], indent=2))

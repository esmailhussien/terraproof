"""Phase 13: run Terraproof once on the frozen real-world corpus and list every flag for review.

Reads the corpus manifest written by the selector (docs/plans/Terraproof_Phase13_PLAN.md §3), checks every
stored file against its recorded SHA-256, and runs:

- code strata (C, S2, AI): `terraproof lint` on each project's stored `.py` files (static; nothing executes);
- data stratum (D): `terraproof check --check-area-of-use --topology` on each dataset's files.

TP005 (credentials or signed links) is out of scope: its findings are dropped before anything is written, and
their content is never printed. The output lists flags only; the reviewer labels them (§4).

    python tests/phase13_run.py CORPUS_DIR FLAGS.json
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

OUT_OF_SCOPE_RULES = {"TP005"}
DATA_SUFFIXES = (".tif", ".tiff", ".geojson", ".json", ".gpkg", ".shp", ".zip", ".fgb")
# A flag is a check that says the data is wrong (`fail`). Warnings include advisory notes (layout, undeclared
# limits) that make no claim of an error, so they are counted separately and not reviewed as flags.
FLAG_STATUSES = {"fail"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _terraproof(*args: str) -> dict:
    completed = subprocess.run([sys.executable, "-m", "terraproof", *args, "--format", "json"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return json.loads(completed.stdout)
    except ValueError:
        return {"error": (completed.stderr or completed.stdout)[-300:], "exit": completed.returncode}


def _entries(manifest: dict):
    """(id, stratum, source, [(stored path, sha256)], must_tile) for every code item and dataset."""
    for item in manifest["code_items"]:
        stored = [(record["stored"], record["sha256"]) for file in item["files"] for record in file["stored"]]
        yield (item["repository_url"].rsplit("/", 2)[-2] + "/" + item["repository_url"].rsplit("/", 1)[-1],
               item["stratum"], f"{item['repository_url']}@{item['pinned_commit']}", stored, False)
    for dataset in manifest["datasets"]:
        yield (dataset["id"], "D", dataset["landing_url"], [(dataset["stored"], dataset["sha256"])],
               bool(dataset.get("must_tile")))


def run(corpus: Path) -> dict:
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for item_id, stratum, source, stored, must_tile in _entries(manifest):
        files = [(corpus / rel, sha) for rel, sha in stored]
        mismatched = [str(path) for path, sha in files if not path.is_file() or _sha256(path) != sha]
        row = {"id": item_id, "stratum": stratum, "source": source}
        if mismatched:
            rows.append({**row, "status": "corpus-mismatch", "files": mismatched})
            continue
        flags = []
        if stratum in ("C", "S2", "AI"):
            # The product under test lints .py files; notebooks are linted through their stored code-cell .py.
            scripts = [str(path) for path, _ in files if path.suffix == ".py"]
            report = _terraproof("lint", *scripts) if scripts else {"findings": []}
            if "error" in report:
                rows.append({**row, "status": "error", "detail": report["error"]})
                continue
            for finding in report.get("findings", []):
                if finding["rule_id"] in OUT_OF_SCOPE_RULES:
                    continue
                flags.append({"tool": "lint", "rule": finding["rule_id"], "severity": finding["severity"],
                              "path": str(Path(finding["path"]).resolve().relative_to(corpus)), "line": finding["line"],
                              "message": finding["message"]})
        else:
            for path, _ in files:
                if path.suffix.lower() not in DATA_SUFFIXES:
                    continue
                # Overlap and duplicate claims only mean an error for layers that must tile.
                extra = ["--check-area-of-use"] + (["--topology"] if must_tile else [])
                report = _terraproof("check", str(path), *extra)
                if "error" in report:
                    flags.append({"tool": "check", "rule": "unreadable", "path": str(path.relative_to(corpus)),
                                  "message": report["error"]})
                    continue
                for check in report.get("checks", []):
                    if check["status"] in FLAG_STATUSES:
                        flags.append({"tool": "check", "rule": check["id"], "severity": check["status"],
                                      "path": str(path.relative_to(corpus)), "message": check["message"]})
        rows.append({**row, "status": "ran", "flags": flags})
    return {"schema": "terraproof.phase13-flags/1", "manifest_sha256": _sha256(corpus / "manifest.json"),
            "rows": rows,
            "summary": {stratum: {"items": sum(r["stratum"] == stratum for r in rows),
                                  "flagged_items": sum(r["stratum"] == stratum and bool(r.get("flags")) for r in rows),
                                  "flags": sum(len(r.get("flags", [])) for r in rows if r["stratum"] == stratum)}
                        for stratum in ("C", "S2", "AI", "D")}}


if __name__ == "__main__":
    corpus, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    results = run(corpus)
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(results["summary"], indent=2))

"""Phase 19 correction check (plan §7): re-check the frozen files on the current src, compare with the recorded run.

    PYTHONPATH=src python tests/phase19_recheck.py
"""
import json
import os
from pathlib import Path
from terraproof.inspect import inspect_dataset
from terraproof.checks import run_checks

_env_root = os.environ.get("TERRAPROOF_EVIDENCE_ROOT")
_candidates = [
    Path(_env_root) / "phase19" if _env_root else None,
    Path(__file__).resolve().parents[1] / ".local-evidence" / "phase19",
    Path("D:/Terraproof/.local-evidence/phase19"),
    Path("D:/AgentLayer-evidence/phase19"),
]
root = str(next((p for p in _candidates if p and p.exists()), Path("D:/Terraproof/.local-evidence/phase19")))
rec = json.load(open(f"{root}/p19-result.json"))
same, diffs = 0, []
for row in rec["rows"]:
    for name, old in row["product"].items():
        results = run_checks([inspect_dataset(f"{root}/material/{row['collection']}/{name}.tif")])
        [r] = [c for c in results if c.id == "raster.nodata_declared"]
        named = [f["value"] for f in r.evidence.get("undeclared_fill") or []]
        if (r.status, named) == (old["status"], old["named_values"]):
            same += 1
        else:
            diffs.append((row["collection"], name, old["status"], r.status))
print("files", same + len(diffs), "unchanged", same, "changed", diffs)

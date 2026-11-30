"""Phase 12 T0 held-out set: fetch, derive twice, compare bytes, run the oracle.

The cases are measured once by the maintainer; this test only proves that the
bundle is reproducible and that its oracle agrees with every case's kind. It
needs the fetch cache or the network:

* ``TERRAPROOF_HELDOUT_T0_CACHE`` names the cache directory (default:
  ``.terracache/heldout-t0`` in the checkout, which is git-ignored);
* without a cache it fetches, unless the network is unreachable (skip);
* on CI (``CI`` set) it skips without a cache unless
  ``TERRAPROOF_HELDOUT_T0_FETCH=1``.

It never imports terraproof.checks, terraproof.evidence or terraproof.evals.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "evals" / "verification-heldout-t0"
SCRIPTS = ("fetch.py", "derive.py", "oracle.py")
MINIMUMS = {
    ("bathymetry", "wrong"): 5, ("bathymetry", "correct"): 5,
    ("web-mercator-measurement", "wrong"): 3, ("web-mercator-measurement", "correct"): 3,
    ("crs-area-of-use", "wrong"): 3, ("crs-area-of-use", "correct"): 3,
    ("vector-topology", "wrong"): 3, ("vector-topology", "correct"): 3,
    ("spatial-leakage", "wrong"): 3, ("spatial-leakage", "correct"): 3,
    ("mass-conservation", "wrong"): 3, ("mass-conservation", "correct"): 3,
    ("sar-orbit-consistency", "wrong"): 3, ("sar-orbit-consistency", "correct"): 3,
    ("s2-processing-baseline", "wrong"): 3, ("s2-processing-baseline", "correct"): 3,
    ("plain", "correct"): 4,
}


def _cases():
    return json.loads((BUNDLE / "cases.json").read_bytes())["cases"]


def test_case_set_shape():
    cases = _cases()
    assert len(cases) >= 54
    assert len({c["id"] for c in cases}) == len(cases)
    counts = Counter((c["family"], c["kind"]) for c in cases)
    for key, need in MINIMUMS.items():
        assert counts[key] >= need, key
    assert counts[("plain", "wrong")] == 0
    for c in cases:
        for field in ("scenario", "goal", "sources", "facts", "facts_in_metadata", "output", "oracle"):
            assert c[field], (c["id"], field)
        assert set(c["facts_in_metadata"]) == set(c["facts"]), c["id"]
        assert all(isinstance(v, bool) for v in c["facts_in_metadata"].values()), c["id"]
        stated = {k for k, v in c["facts_in_metadata"].items() if v}
        assert stated == set(c.get("facts_metadata_locations", {})), c["id"]
        assert ("reason" if c["kind"] == "wrong" else "evidence") in c["oracle"], c["id"]
        assert isinstance(c["oracle"]["value"], (int, float)), c["id"]


def test_scripts_do_not_import_terraproof():
    for name in SCRIPTS:
        text = (BUNDLE / name).read_text(encoding="utf-8")
        assert "import terraproof" not in text and "from terraproof" not in text, name


def _cache_dir() -> Path:
    env = os.environ.get("TERRAPROOF_HELDOUT_T0_CACHE")
    return Path(env) if env else ROOT / ".terracache" / "heldout-t0"


def _network() -> bool:
    try:
        req = urllib.request.Request("https://earth-search.aws.element84.com/v1",
                                     headers={"User-Agent": "terraproof-heldout-t0-test"})
        with urllib.request.urlopen(req, timeout=15):
            return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def cache() -> Path:
    for mod in ("numpy", "pyproj", "shapely", "pyogrio", "rasterio"):
        pytest.importorskip(mod)
    cache = _cache_dir()
    have = (cache / "manifest.json").exists()
    if not have:
        if os.environ.get("CI") and os.environ.get("TERRAPROOF_HELDOUT_T0_FETCH") != "1":
            pytest.skip("CI without a T0 cache (set TERRAPROOF_HELDOUT_T0_FETCH=1 to fetch)")
        if not _network():
            pytest.skip("no T0 cache and no network")
    try:
        run = subprocess.run([sys.executable, "-I", str(BUNDLE / "fetch.py"), str(cache)],
                             capture_output=True, text=True, timeout=3600)
    except subprocess.TimeoutExpired:
        if not have:
            pytest.skip("no T0 cache and fetch.py timed out")
        raise
    if run.returncode != 0:
        if not have:
            lines = (run.stderr or run.stdout).strip().splitlines()
            reason = lines[-1] if lines else f"exit {run.returncode}"
            pytest.skip(f"no T0 cache and fetch.py failed ({reason})")
        assert run.returncode == 0, run.stdout + run.stderr
    return cache


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_derive_is_deterministic_and_oracle_agrees(cache, tmp_path):
    outs = []
    for name in ("a", "b"):
        out = tmp_path / name
        run = subprocess.run([sys.executable, "-I", str(BUNDLE / "derive.py"), str(cache), str(out)],
                             capture_output=True, text=True, timeout=1800)
        assert run.returncode == 0, run.stdout + run.stderr
        outs.append(_tree(out))
    assert outs[0].keys() == outs[1].keys()
    differing = [k for k in outs[0] if outs[0][k] != outs[1][k]]
    assert not differing, differing
    assert {k.split("/")[0] for k in outs[0]} == {c["id"] for c in _cases()}

    summary = tmp_path / "oracle.json"
    run = subprocess.run([sys.executable, "-I", str(BUNDLE / "oracle.py"), str(cache), str(tmp_path / "a"),
                          "--json", str(summary)], capture_output=True, text=True, timeout=1800)
    assert run.returncode == 0, run.stdout + run.stderr
    result = json.loads(summary.read_bytes())
    assert result["summary"]["disagreements"] == []
    kinds = Counter(c["kind"] for c in _cases())
    assert result["summary"]["wrong"] == kinds["wrong"]
    assert result["summary"]["correct"] == kinds["correct"]

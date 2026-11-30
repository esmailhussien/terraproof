"""Phase 12 T3 held-out set: structure, fetch, determinism of derive, and oracle agreement.

The data-backed tests need the fetch cache or the network. Set TERRAPROOF_HELDOUT_T3_CACHE to an
existing cache directory to reuse it. Without a cache the tests fetch into a temporary directory
when the network is reachable and skip otherwise; on CI (CI set) they skip without a cache unless
TERRAPROOF_HELDOUT_T3_FETCH=1.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import urllib.request
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SET = ROOT / "evals" / "verification-heldout-t3"
CASES = json.loads((SET / "cases.json").read_text(encoding="utf-8"))["cases"]

MINIMUMS = {
    "bathymetry": (5, 5), "web_mercator_measurement": (3, 3), "crs_area_of_use": (3, 3), "vector_topology": (3, 3),
    "spatial_leakage": (3, 3), "mass_conservation": (3, 3), "sar_orbit_consistency": (3, 3), "s2_processing_baseline": (3, 3),
    "plain": (0, 4),
}


def test_case_structure():
    assert len(CASES) >= 54
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids))
    counts = Counter((c["family"], c["kind"]) for c in CASES)
    for fam, (w, k) in MINIMUMS.items():
        assert counts[(fam, "wrong")] >= w, fam
        assert counts[(fam, "correct")] >= k, fam
    for c in CASES:
        assert c["kind"] in ("wrong", "correct")
        for key in ("scenario", "goal", "sources", "facts", "facts_in_metadata", "output", "oracle"):
            assert c[key], (c["id"], key)
        assert set(c["facts"]) == set(c["facts_in_metadata"]), c["id"]
        assert all(isinstance(v, bool) for v in c["facts_in_metadata"].values()), c["id"]
        assert {k for k, v in c["facts_in_metadata"].items() if v} == set(c["facts_in_metadata_where"]), c["id"]
        assert ("reason" in c["oracle"]) == (c["kind"] == "wrong"), c["id"]
        assert c["oracle"]["value"] is not None, c["id"]


def test_scripts_do_not_import_terraproof():
    for name in ("fetch.py", "derive.py", "oracle.py"):
        text = (SET / name).read_text(encoding="utf-8")
        assert "import terraproof" not in text and "from terraproof" not in text, name


def _network_ok() -> bool:
    try:
        req = urllib.request.Request("https://data.worldpop.org/GIS/Population/Global_2000_2020/2020/LIE/lie_ppp_2020.tif",
                                     method="HEAD", headers={"User-Agent": "terraproof-heldout-test"})
        with urllib.request.urlopen(req, timeout=10):
            return True
    except Exception:
        return False


def _run(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(SET / script), *args], cwd=str(SET), capture_output=True, text=True, timeout=3600)


@pytest.fixture(scope="module")
def cache(tmp_path_factory) -> Path:
    given = os.environ.get("TERRAPROOF_HELDOUT_T3_CACHE")
    have = bool(given and Path(given).is_dir() and any(Path(given).iterdir()))
    if have:
        path = Path(given)
    else:
        if os.environ.get("CI") and os.environ.get("TERRAPROOF_HELDOUT_T3_FETCH") != "1":
            pytest.skip("CI without a T3 cache (set TERRAPROOF_HELDOUT_T3_FETCH=1 to fetch)")
        if not _network_ok():
            pytest.skip("no T3 cache and no network")
        path = Path(given) if given else tmp_path_factory.mktemp("t3cache")
    try:
        r = _run("fetch.py", "--cache", str(path))
    except subprocess.TimeoutExpired:
        if not have:
            pytest.skip("no T3 cache and fetch.py timed out")
        raise
    if r.returncode != 0:
        if not have:
            lines = (r.stderr or r.stdout).strip().splitlines()
            reason = lines[-1] if lines else f"exit {r.returncode}"
            pytest.skip(f"no T3 cache and fetch.py failed ({reason})")
        assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-4000:]
    return path


def _tree(path: Path) -> dict[str, str]:
    return {p.relative_to(path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(path.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def derived(cache, tmp_path_factory) -> Path:
    a = tmp_path_factory.mktemp("t3derive_a")
    b = tmp_path_factory.mktemp("t3derive_b")
    for out in (a, b):
        r = _run("derive.py", "--cache", str(cache), "--out", str(out))
        assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-4000:]
    ta, tb = _tree(a), _tree(b)
    assert ta == tb, "two derive runs differ"
    assert len(ta) > len(CASES)
    return a


def test_derive_is_deterministic(derived):
    assert (derived / "derive_digest.json").is_file()


def test_oracle_agrees_with_every_kind(cache, derived):
    r = _run("oracle.py", "--cache", str(cache), "--derived", str(derived))
    assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-4000:]

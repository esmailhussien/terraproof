"""T2 held-out verification cases from real public data: structure, fetch, deterministic derive, oracle.

The fetch/derive/oracle test needs the fetch cache (TERRAPROOF_HELDOUT_T2_CACHE) or the network. It skips when
neither is available; on CI (CI set) it skips without a cache unless TERRAPROOF_HELDOUT_T2_FETCH=1.
This module runs the bundle's own scripts in subprocesses and imports nothing from Terraproof.
"""

from __future__ import annotations

import filecmp
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

BUNDLE = Path(__file__).resolve().parents[2] / "evals" / "verification-heldout-t2"
SCRIPTS = ["fetch.py", "derive.py", "oracle.py"]
MINIMUM = {  # family: (wrong, correct)
    "bathymetry": (5, 5), "web_mercator_measurement": (3, 3), "crs_area_of_use": (3, 3),
    "vector_topology": (3, 3), "spatial_leakage": (3, 3), "mass_conservation": (3, 3),
    "sar_orbit_consistency": (3, 3), "sentinel2_processing_baseline": (3, 3), "plain": (0, 4),
}


def load_cases() -> list[dict]:
    return json.loads((BUNDLE / "cases.json").read_text(encoding="utf-8"))


def test_case_structure_and_counts():
    cases = load_cases()
    assert len(cases) >= 54
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    for c in cases:
        for key in ("id", "family", "kind", "scenario", "goal", "sources", "facts", "facts_in_metadata", "output", "oracle"):
            assert key in c, (c["id"], key)
        assert c["kind"] in ("wrong", "correct")
        assert c["oracle"]["verdict"] == c["kind"]
        assert ("reason" in c["oracle"]) == (c["kind"] == "wrong")
        assert set(c["facts_in_metadata"]) == set(c["facts"]), c["id"]
        for entry in c["facts_in_metadata"].values():
            assert isinstance(entry["stated"], bool)
            assert (entry["file"] is not None) == entry["stated"]
        for item in c["sources"] + c["output"]["files"]:
            assert item["path"].split("/")[0] in ("cache", "derived"), item
    for family, (wrong, correct) in MINIMUM.items():
        fam = [c for c in cases if c["family"] == family]
        assert sum(c["kind"] == "wrong" for c in fam) >= wrong, family
        assert sum(c["kind"] == "correct" for c in fam) >= correct, family
    assert {c["family"] for c in cases} == set(MINIMUM)


def test_bundle_never_imports_terraproof():
    for name in SCRIPTS:
        text = (BUNDLE / name).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(import|from)\s+terraproof", text, re.M), name
    own = Path(__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(import|from)\s+terraproof", own, re.M)


def network_available() -> bool:
    try:
        urllib.request.urlopen("https://earth-search.aws.element84.com/v1/", timeout=10).read(64)
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def cache_dir(tmp_path_factory) -> Path:
    given = os.environ.get("TERRAPROOF_HELDOUT_T2_CACHE")
    if given and (Path(given) / "manifest.json").exists():
        return Path(given)
    if os.environ.get("CI") and os.environ.get("TERRAPROOF_HELDOUT_T2_FETCH") != "1":
        pytest.skip("no T2 fetch cache on CI (set TERRAPROOF_HELDOUT_T2_FETCH=1 to fetch)")
    if not network_available():
        pytest.skip("no T2 fetch cache and no network")
    return Path(given) if given else tmp_path_factory.mktemp("t2-cache")


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", *args], cwd=BUNDLE, capture_output=True, text=True, timeout=3600)


def test_fetch_derive_twice_and_oracle(cache_dir, tmp_path):
    have_cache = (cache_dir / "manifest.json").exists()
    try:
        fetched = run("fetch.py", str(cache_dir))
    except subprocess.TimeoutExpired:
        if not have_cache:
            pytest.skip("no T2 fetch cache and fetch.py timed out")
        raise
    if fetched.returncode != 0:
        if not have_cache:
            lines = (fetched.stderr or fetched.stdout).strip().splitlines()
            reason = lines[-1] if lines else f"exit {fetched.returncode}"
            pytest.skip(f"no T2 fetch cache and fetch.py failed ({reason})")
        assert fetched.returncode == 0, fetched.stdout + fetched.stderr
    assert "all pinned hashes match" in fetched.stdout

    first, second = tmp_path / "derived-1", tmp_path / "derived-2"
    for out in (first, second):
        done = run("derive.py", str(cache_dir), str(out))
        assert done.returncode == 0, done.stdout + done.stderr
    files_1 = sorted(p.relative_to(first) for p in first.rglob("*") if p.is_file())
    files_2 = sorted(p.relative_to(second) for p in second.rglob("*") if p.is_file())
    assert files_1 == files_2
    differing = [str(p) for p in files_1 if not filecmp.cmp(first / p, second / p, shallow=False)]
    assert differing == [], differing

    for c in load_cases():
        for item in c["sources"] + c["output"]["files"]:
            head, _, rest = item["path"].partition("/")
            assert ((cache_dir if head == "cache" else first) / rest).exists(), item["path"]

    verdict = run("oracle.py", str(cache_dir), str(first))
    assert verdict.returncode == 0, verdict.stdout + verdict.stderr
    n = len(load_cases())
    assert f"oracle: {n}/{n} cases agree" in verdict.stdout

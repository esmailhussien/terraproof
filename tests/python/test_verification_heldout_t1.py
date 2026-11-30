"""Phase 12 T1 held-out set: fetch, derive twice (byte-identical), and the oracle agrees with every case's kind.

Needs a fetch cache or the network. Set TERRAPROOF_HELDOUT_T1_CACHE to an existing cache to reuse it.
On CI (CI set) the test skips without a cache unless TERRAPROOF_HELDOUT_T1_FETCH=1.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

SET = Path(__file__).resolve().parents[2] / "evals" / "verification-heldout-t1"


def _online() -> bool:
    try:
        socket.create_connection(("earth-search.aws.element84.com", 443), timeout=5).close()
        return True
    except OSError:
        return False


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=SET, capture_output=True, text=True, timeout=3600)


def _tree_digest(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def cache(tmp_path_factory) -> Path:
    given = os.environ.get("TERRAPROOF_HELDOUT_T1_CACHE")
    if given and (Path(given) / "fetch_manifest.json").exists():
        return Path(given)
    if os.environ.get("CI") and os.environ.get("TERRAPROOF_HELDOUT_T1_FETCH") != "1":
        pytest.skip("CI without a T1 cache; set TERRAPROOF_HELDOUT_T1_FETCH=1 to fetch")
    if not _online():
        pytest.skip("no T1 cache and no network")
    target = Path(given) if given else tmp_path_factory.mktemp("t1-cache")
    try:
        proc = _run("fetch.py", str(target))
    except subprocess.TimeoutExpired:
        pytest.skip("no T1 cache and fetch.py timed out")
    if proc.returncode != 0:
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        reason = lines[-1] if lines else f"exit {proc.returncode}"
        pytest.skip(f"no T1 cache and fetch.py failed ({reason})")
    return target


@pytest.fixture(scope="module")
def builds(cache, tmp_path_factory) -> tuple[Path, Path]:
    a = tmp_path_factory.mktemp("t1-a") / "build"
    b = tmp_path_factory.mktemp("t1-b") / "build"
    for out in (a, b):
        proc = _run("derive.py", str(cache), str(out))
        assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    return a, b


def test_manifest_lists_every_cached_file(cache):
    manifest = json.loads((cache / "fetch_manifest.json").read_text(encoding="utf-8"))["files"]
    assert manifest
    for rec in manifest:
        assert hashlib.sha256((cache / rec["name"]).read_bytes()).hexdigest() == rec["sha256"], rec["name"]


def test_derive_is_byte_identical(builds):
    a, b = builds
    da, db = _tree_digest(a), _tree_digest(b)
    assert da and da == db


def test_cases_reference_built_files(builds):
    build = builds[0]
    cases = json.loads((SET / "cases.json").read_text(encoding="utf-8"))["cases"]
    assert len(cases) >= 54
    for c in cases:
        assert c["kind"] in ("wrong", "correct")
        assert set(c["facts"]) == set(c["facts_in_metadata"]), c["id"]
        for entry in c["sources"] + c["output"]["files"]:
            assert (build / c["id"] / entry["path"]).is_file(), (c["id"], entry["path"])


def test_oracle_agrees_with_every_kind(builds, tmp_path):
    out = tmp_path / "oracle.json"
    proc = _run("oracle.py", str(builds[0]), "--json", str(out))
    assert proc.returncode == 0, proc.stdout[-4000:]
    results = json.loads(out.read_text(encoding="utf-8"))
    cases = json.loads((SET / "cases.json").read_text(encoding="utf-8"))["cases"]
    for c in cases:
        assert results[c["id"]]["verdict"] == c["kind"], c["id"]
        assert c["oracle"]["verdict"] == c["kind"], c["id"]


def test_no_terraproof_imports():
    import re

    pattern = re.compile(r"^\s*(import|from)\s+" + "terra" + r"proof\b", re.MULTILINE)
    for path in (SET / "fetch.py", SET / "derive.py", SET / "oracle.py", Path(__file__)):
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name

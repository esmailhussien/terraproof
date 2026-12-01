"""Shared fetch-error classification for Phase 12 held-out verification tests (t0..t3).

Imports nothing from terraproof so held-out test modules remain independent of the package.
"""

from __future__ import annotations

import re
import subprocess

import pytest

_INTEGRITY_ERROR_RE = re.compile(
    r"(?:sha-?256|hash|digest|checksum|pin(?:ned)?)\s*(?:mismatch|does not match|differ|check failed|error)"
    r"|mismatch(?:ed)?\s+(?:sha-?256|hash|digest|checksum|pin)"
    r"|\bMISMATCH\b"
    r"|!=\s*pinned"
    r"|\bno\s+pin(?:ned)?\b",
    re.IGNORECASE,
)

_NETWORK_ERROR_RE = re.compile(
    r"(?:\b(?:connect(?:ion|ed|ing)?|could not connect|failed to connect|"
    r"time(?:d)?\s*out|timeout|resolve(?:d|r|ing)?|getaddrinfo|gaierror|nodename|"
    r"curl|urlerror|remotedisconnected|connectionreseterror|connectionrefusederror|"
    r"connectionabortederror|network is unreachable|temporary failure in name resolution)\b"
    r"|HTTP(?:\s+Error)?\s*5\d\d\b"
    r"|TIFFFill(?:Tile|Strip):\s*Read error[^\n]*(?:got 0 bytes|got \d+ bytes,\s*expected \d+)"
    r"|/vsicurl/[^\n]*(?:read failed|read error|i/o error|failed to read))",
    re.IGNORECASE,
)


def is_network_fetch_error(output: str) -> bool:
    """Return True only when *output* indicates a network/upstream transport failure.

    Hash, digest, or pin mismatches always return False so integrity regressions fail loudly.
    """
    if not output or _INTEGRITY_ERROR_RE.search(output):
        return False
    return bool(_NETWORK_ERROR_RE.search(output))


def handle_fetch_result(label: str, proc: subprocess.CompletedProcess, *, have_cache: bool) -> None:
    """Skip only when uncached and fetch.py failed due to a network error; fail on all other errors."""
    if proc.returncode == 0:
        return
    combined = (proc.stderr or "") + ("\n" if proc.stderr and proc.stdout else "") + (proc.stdout or "")
    if not have_cache and is_network_fetch_error(combined):
        lines = (proc.stderr or proc.stdout or "").strip().splitlines()
        reason = lines[-1] if lines else f"exit {proc.returncode}"
        pytest.skip(f"no {label} cache and fetch.py failed due to network error ({reason})")
    assert proc.returncode == 0, (proc.stdout or "")[-4000:] + (proc.stderr or "")[-4000:]

"""Unit tests verifying held-out fetch.py skips ONLY on network failures and fails on hash/pin errors."""

from __future__ import annotations

import subprocess

import pytest

from _heldout_fetch import handle_fetch_result, is_network_fetch_error


@pytest.mark.parametrize("stderr", [
    "rasterio.errors.RasterioIOError: CURL error: Failed to connect to data.chc.ucsb.edu port 443",
    "urllib.error.URLError: <urlopen error [Errno 11001] getaddrinfo failed>",
    "TimeoutError: timed out waiting for server response",
    "ConnectionError: Could not resolve host: earth-search.aws.element84.com",
    "urllib.error.HTTPError: HTTP Error 503: Service Unavailable",
    "RuntimeError: upstream returned HTTP 502 Bad Gateway",
    "rasterio._err.CPLE_AppDefinedError: TIFFFillTile:Read error at row 4294967295, col 4294967295, tile 31; got 0 bytes, expected 1626619",
    "TIFFFillTile: Read error at row 4294967295, col 4294967295, tile 31; got 0 bytes, expected 1626619",
    "rasterio.errors.RasterioIOError: '/vsicurl/https://example.org/B04.tif' read failed",
])
def test_uncached_network_fetch_failure_skips(stderr: str):
    assert is_network_fetch_error(stderr) is True
    proc = subprocess.CompletedProcess(["fetch.py"], returncode=1, stdout="", stderr=stderr)
    with pytest.raises(pytest.skip.Exception, match="network error"):
        handle_fetch_result("T1", proc, have_cache=False)


@pytest.mark.parametrize("stderr", [
    "AssertionError: SHA256 hash mismatch for tile.tif: expected aaa, got bbb",
    "RuntimeError: pinned hash mismatch for https://connect.example.com/data.tif",
    "ValueError: pin check failed for dataset.gpkg",
    "AssertionError: digest mismatch on cached file",
    "RuntimeError: MISMATCH on scene.tif",
    "AssertionError: abc123 != pinned def456",
    "RuntimeError: no pin recorded for asset.tif",
    "RuntimeError: no pinned hash for asset.tif",
    "MISMATCH on tile.tif\nrasterio.errors.RasterioIOError: CURL error: Failed to connect to host",
    "SHA256 hash mismatch for B04.tif: expected aaa, got bbb\n"
    "TIFFFillTile:Read error at row 4294967295, col 4294967295, tile 31; got 0 bytes, expected 1626619",
    "KeyError: 'assets'",
    "urllib.error.HTTPError: HTTP Error 404: Not Found",
])
def test_hash_pin_or_non_network_fetch_failure_still_fails(stderr: str):
    assert is_network_fetch_error(stderr) is False
    proc = subprocess.CompletedProcess(["fetch.py"], returncode=1, stdout="", stderr=stderr)
    with pytest.raises(AssertionError):
        handle_fetch_result("T2", proc, have_cache=False)


def test_mixed_mismatch_and_curl_error_in_stdout_and_stderr_fails():
    proc = subprocess.CompletedProcess(
        ["fetch.py"],
        returncode=1,
        stdout="MISMATCH: expected pinned sha256 for item.tif\n",
        stderr="CURL error: Failed to connect to data.chc.ucsb.edu port 443\n",
    )
    with pytest.raises(AssertionError):
        handle_fetch_result("T1", proc, have_cache=False)


def test_cached_fetch_failure_fails_even_if_message_mentions_network():
    proc = subprocess.CompletedProcess(
        ["fetch.py"], returncode=1, stdout="", stderr="CURL error: Failed to connect"
    )
    with pytest.raises(AssertionError):
        handle_fetch_result("T0", proc, have_cache=True)


def test_successful_fetch_passes_silently():
    proc = subprocess.CompletedProcess(["fetch.py"], returncode=0, stdout="ok", stderr="")
    handle_fetch_result("T3", proc, have_cache=False)

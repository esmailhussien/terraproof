"""Tests for portable evidence bundles (schema/2 + --root), GitHub Action (action.yml), and pre-commit hooks."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from terraproof._common import InputError
from terraproof.cli import main as cli_main
from terraproof.evidence.bundle import PORTABLE_SCHEMA, SCHEMA, build_bundle, verify_bundle
from terraproof.evidence.contract import digest


REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_raster(path: Path, value: float = 0.4) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=4,
        width=4,
        count=1,
        dtype="float32",
        crs="EPSG:32636",
        transform=from_origin(500000, 3300000, 10, 10),
        nodata=-9999.0,
        tiled=True,
    ) as dst:
        dst.write(np.full((1, 4, 4), value, dtype="float32"))
    return path


def _make_project(root: Path, *, with_sidecar: bool = True) -> tuple[Path, Path, Path]:
    data = _write_raster(root / "outputs" / "ndvi.tif")
    if with_sidecar:
        (root / "outputs" / "ndvi.tif.msk").write_bytes(b"mask-bytes-v1")
    contract_path = root / "contract.json"
    contract_path.write_text(
        json.dumps(
            {
                "schema": "terraproof.verification-contract/1",
                "requirements": [
                    {
                        "paths": ["outputs/ndvi.tif"],
                        "checks": ["crs.defined", "raster.nodata_declared", "rs.index_range"],
                        "parameters": {"expect": "index"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    report_path = root / "report.json"
    old_cwd = os.getcwd()
    try:
        os.chdir(root)
        code = cli_main(
            [
                "check",
                "outputs/ndvi.tif",
                "--expect",
                "index",
                "--contract",
                "contract.json",
                "--format",
                "json",
                "--out",
                "report.json",
            ]
        )
    finally:
        os.chdir(old_cwd)
    assert code == 0
    return data, contract_path, report_path


def test_portable_bundle_verifies_after_relocation_with_zero_host_path_leakage(tmp_path, capsys):
    machine_a = tmp_path / "machine_a_secret_user" / "project"
    _, _, report_path = _make_project(machine_a, with_sidecar=True)
    bundle_path = machine_a / "bundle.json"

    assert (
        cli_main(
            [
                "evidence",
                "write",
                str(report_path),
                "--root",
                str(machine_a),
                "--portable",
                "--out",
                str(bundle_path),
            ]
        )
        == 0
    )
    written = json.loads(capsys.readouterr().out)
    assert written["schema"] == PORTABLE_SCHEMA

    bundle_text = bundle_path.read_text(encoding="utf-8")
    bundle = json.loads(bundle_text)
    assert bundle["schema"] == PORTABLE_SCHEMA
    assert bundle["path_mode"] == "relative"
    assert "root" not in bundle
    assert "machine_a_secret_user" not in bundle_text
    assert [f["path"] for f in bundle["files"]] == [
        "contract.json",
        "outputs/ndvi.tif",
        "outputs/ndvi.tif.msk",
    ]

    # Relocate the whole directory to a completely different path ("machine_b") and delete machine_a.
    machine_b = tmp_path / "machine_b_ci_runner" / "workspace"
    shutil.copytree(machine_a, machine_b)
    shutil.rmtree(machine_a)

    assert (
        cli_main(
            [
                "evidence",
                "verify",
                str(machine_b / "bundle.json"),
                "--root",
                str(machine_b),
                "--expected-report-sha256",
                written["report_sha256"],
            ]
        )
        == 0
    )
    verified = json.loads(capsys.readouterr().out)
    assert verified["status"] == "pass"
    assert verified["report_sha256"] == written["report_sha256"]


@pytest.mark.parametrize("mutation", ["data", "sidecar", "new-sidecar", "contract-file", "report", "wrong-digest"])
def test_portable_bundle_detects_tampering_after_relocation(tmp_path, mutation):
    machine_a = tmp_path / "src_host"
    _, _, report_path = _make_project(machine_a, with_sidecar=True)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    bundle = build_bundle(report, root=machine_a, portable=True)

    machine_b = tmp_path / "dst_host"
    shutil.copytree(machine_a, machine_b)
    shutil.rmtree(machine_a)

    expected_sha = bundle["report_sha256"]
    if mutation == "data":
        (machine_b / "outputs" / "ndvi.tif").write_bytes(b"tampered")
    elif mutation == "sidecar":
        (machine_b / "outputs" / "ndvi.tif.msk").write_bytes(b"tampered-mask")
    elif mutation == "new-sidecar":
        (machine_b / "outputs" / "ndvi.tif.ovr").write_bytes(b"extra-overview")
    elif mutation == "contract-file":
        (machine_b / "contract.json").write_text("{}", encoding="utf-8")
    elif mutation == "report":
        bundle = copy.deepcopy(bundle)
        bundle["report"]["checks"][0]["message"] = "forged"
    elif mutation == "wrong-digest":
        expected_sha = "0" * 64

    res = verify_bundle(bundle, expected_sha, root=machine_b)
    assert res["status"] == "fail"


def test_portable_bundle_rejects_files_outside_root(tmp_path):
    outside = _write_raster(tmp_path / "outside" / "ndvi.tif")
    root = tmp_path / "project"
    root.mkdir()
    report_path = root / "report.json"
    assert cli_main(["check", str(outside), "--expect", "index", "--format", "json", "--out", str(report_path)]) == 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    with pytest.raises(InputError, match="inside --root"):
        build_bundle(report, root=root, portable=True)


@pytest.mark.parametrize("bad_path", ["../secret.tif", "/etc/passwd", "C:/Windows/win.ini", r"outputs\ndvi.tif"])
def test_portable_bundle_rejects_traversal_and_absolute_paths_on_verify(tmp_path, bad_path):
    project = tmp_path / "proj"
    _, _, report_path = _make_project(project, with_sidecar=False)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    bundle = build_bundle(report, root=project, portable=True)
    forged = copy.deepcopy(bundle)
    forged["report"]["inputs"][0]["path"] = bad_path
    forged["report_sha256"] = digest(forged["report"])
    res = verify_bundle(forged, root=project)
    assert res["status"] == "fail"


def test_schema1_bundle_remains_backwards_compatible(tmp_path):
    project = tmp_path / "legacy_proj"
    _, _, report_path = _make_project(project, with_sidecar=False)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    bundle = build_bundle(report, root=project)
    assert bundle["schema"] == SCHEMA
    assert Path(bundle["root"]).is_absolute()
    assert verify_bundle(bundle)["status"] == "pass"
    relocated = verify_bundle(bundle, root=tmp_path / "other_dir")
    assert relocated["status"] == "fail" and "schema/2" in relocated["reason"]


def test_portable_bundle_scrubs_host_paths_from_absolute_check_messages_and_next_step(tmp_path):
    host_dir = tmp_path / "private_host_folder" / "proj"
    data = _write_raster(host_dir / "outputs" / "ndvi.tif")
    report_path = host_dir / "report.json"
    # Run check with an ABSOLUTE path (no contract -> emits next_step.command and absolute check messages).
    assert cli_main(["check", str(data), "--expect", "index", "--format", "json", "--out", str(report_path)]) == 0
    report = json.loads(report_path.read_text(encoding="utf-8"))
    bundle = build_bundle(report, root=host_dir, portable=True)
    serialized = json.dumps(bundle)
    assert "private_host_folder" not in serialized

    copy_dir = tmp_path / "clean_runner"
    shutil.copytree(host_dir, copy_dir)
    shutil.rmtree(host_dir)
    assert verify_bundle(bundle, bundle["report_sha256"], root=copy_dir)["status"] == "pass"


def _extract_action_runner_script() -> str:
    text = (REPO_ROOT / "action.yml").read_text(encoding="utf-8")
    matches = re.findall(r"python - <<'PY'\n(.*?)\n\s*PY", text, flags=re.DOTALL)
    assert len(matches) == 2
    script = matches[1]
    lines = script.splitlines()
    indent = min(len(line) - len(line.lstrip(" ")) for line in lines if line.strip())
    return "\n".join(line[indent:] if len(line) >= indent else line for line in lines)


def test_github_action_runner_supports_eudr_audit_lint_and_fail_on(tmp_path):
    runner = _extract_action_runner_script()
    aoi = tmp_path / "aoi.geojson"
    aoi.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {},
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[-8.6, 4.3], [-2.5, 4.3], [-2.5, 10.7], [-8.6, 10.7], [-8.6, 4.3]]],
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    plots = tmp_path / "plots.geojson"
    plots.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"Area": 1.5, "ProducerCountry": "CI"},
                        "geometry": {"type": "Point", "coordinates": [-5.123456, 7.123456]},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    gh_out = tmp_path / "gh_output.txt"
    report_html = tmp_path / "eudr.html"

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env.update(
        {
            "GITHUB_OUTPUT": str(gh_out),
            "INPUT_MODE": "eudr",
            "INPUT_PATHS": str(plots),
            "INPUT_AOI": str(aoi),
            "INPUT_FORMAT": "html",
            "INPUT_LANG": "en",
            "INPUT_REPORT_OUT": str(report_html),
            "INPUT_FAIL_ON": "fail",
        }
    )
    proc = subprocess.run([sys.executable, "-c", runner], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert report_html.is_file()
    out_text = gh_out.read_text(encoding="utf-8")
    assert "exit-code=0" in out_text
    assert f"report-path={report_html}" in out_text

    # Warn case: coarse EUDR coordinates return exit 2 -> allowed under fail-on=fail, blocked under fail-on=warn.
    coarse = tmp_path / "coarse.geojson"
    coarse.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"Area": 1.5, "ProducerCountry": "CI"},
                        "geometry": {"type": "Point", "coordinates": [-5.1, 7.1]},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    env["INPUT_PATHS"] = str(coarse)
    env["INPUT_REPORT_OUT"] = ""
    env["INPUT_FAIL_ON"] = "fail"
    assert subprocess.run([sys.executable, "-c", runner], cwd=tmp_path, env=env).returncode == 0

    env["INPUT_FAIL_ON"] = "warn"
    assert subprocess.run([sys.executable, "-c", runner], cwd=tmp_path, env=env).returncode == 2

    # verify mode with empty default format runs cleanly on a terraproof.json project file,
    # and rejects unsupported formats such as sarif/html explicitly instead of silently converting them.
    proj_file = tmp_path / "terraproof.json"
    proj_file.write_text(
        json.dumps(
            {
                "schema": "terraproof.project/1",
                "deliverables": [{"name": "plots", "outputs": ["plots.geojson"], "goals": ["eudr"], "aoi": "aoi.geojson"}],
            }
        ),
        encoding="utf-8",
    )
    verify_env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src"))
    verify_env.update({"INPUT_MODE": "verify", "INPUT_PATHS": ".", "INPUT_FORMAT": "", "INPUT_REPORT_OUT": "", "INPUT_FAIL_ON": "warn"})
    res_v = subprocess.run([sys.executable, "-c", runner], cwd=tmp_path, env=verify_env, capture_output=True, text=True)
    assert res_v.returncode == 0, res_v.stderr

    verify_bad_env = dict(verify_env, INPUT_FORMAT="sarif")
    res_v_bad = subprocess.run([sys.executable, "-c", runner], cwd=tmp_path, env=verify_bad_env, capture_output=True, text=True)
    assert res_v_bad.returncode != 0 and "verify mode only supports format" in res_v_bad.stderr

    # lint mode uses md by default, supports sarif, and rejects html explicitly.
    script = tmp_path / "clean_script.py"
    script.write_text("x = 1 + 1\n", encoding="utf-8")
    lint_md = tmp_path / "lint.md"
    lint_env = dict(os.environ, PYTHONPATH=str(REPO_ROOT / "src"))
    lint_env.update({"INPUT_MODE": "lint", "INPUT_PATHS": str(script), "INPUT_FORMAT": "", "INPUT_LANG": "en", "INPUT_REPORT_OUT": str(lint_md), "INPUT_FAIL_ON": "warn"})
    res_l = subprocess.run([sys.executable, "-c", runner], cwd=tmp_path, env=lint_env, capture_output=True, text=True)
    assert res_l.returncode == 0, res_l.stderr
    assert lint_md.is_file()

    lint_bad_env = dict(lint_env, INPUT_FORMAT="html")
    res_l_bad = subprocess.run([sys.executable, "-c", runner], cwd=tmp_path, env=lint_bad_env, capture_output=True, text=True)
    assert res_l_bad.returncode != 0 and "lint mode only supports format" in res_l_bad.stderr


def test_pre_commit_hooks_manifest_defines_expected_hooks():
    text = (REPO_ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
    for hook_id in ("terraproof-lint", "terraproof-eudr", "terraproof-verify"):
        assert f"- id: {hook_id}" in text
    assert "entry: terraproof lint" in text
    assert "entry: terraproof check --profile eudr" in text
    assert "entry: terraproof verify" in text
    assert r"files: \.geojson$" not in text
    assert "eudr" in text.split("- id: terraproof-eudr", 1)[1].split("- id:", 1)[0]

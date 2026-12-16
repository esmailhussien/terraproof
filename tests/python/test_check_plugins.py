"""Tests for the unified declarative check registry and custom check plugin API."""

from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path
import shutil

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
import shapely.geometry

from terraproof._common import InputError
from terraproof.checks import (
    CheckResult,
    CheckSpec,
    check_catalog,
    check_plugin,
    clear_plugins,
    load_plugin_module,
    register_check,
    registered_plugins,
    run_checks,
    unregister_check,
)
from terraproof.checks.base import FAIL, PASS
from terraproof.cli import main as cli_main
from terraproof.inspect import inspect_dataset


@pytest.fixture(autouse=True)
def _clean_plugins(monkeypatch):
    monkeypatch.setenv("TERRAPROOF_DISABLE_PLUGINS", "1")
    monkeypatch.delenv("TERRAPROOF_PLUGINS", raising=False)
    clear_plugins()
    yield
    clear_plugins()


def _write_raster(path: Path, values: np.ndarray, crs: str = "EPSG:32636") -> Path:
    arr = np.asarray(values, dtype=np.float32)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=arr.shape[0],
        width=arr.shape[1],
        count=1,
        dtype="float32",
        crs=crs,
        nodata=-9999.0,
        tiled=True,
        blockxsize=16,
        blockysize=16,
        compress="deflate",
        transform=from_origin(500000.0, 3400000.0, 10.0, 10.0),
    ) as dst:
        dst.write(arr, 1)
    return path


def _write_vector(path: Path) -> Path:
    import pyogrio

    geom = shapely.geometry.box(31.0, 30.0, 31.1, 30.1)
    geojson = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {"id": 1}, "geometry": shapely.geometry.mapping(geom)}],
    }
    path.write_text(json.dumps(geojson), encoding="utf-8")
    _ = pyogrio
    return path


def test_programmatic_registration_filtering_and_coverage_not_checked(tmp_path, capsys):
    tif = _write_raster(tmp_path / "scene.tif", np.array([[10.0, 20.0], [30.0, 40.0]]))
    vec = _write_vector(tmp_path / "aoi.geojson")

    @check_plugin(
        "acme.max_value",
        "Verify raster maximum stays at or below max_allowed.",
        applies_to=("raster",),
        enabled_by=("max_allowed",),
        required_bindings=("max_allowed",),
        parameters=("max_allowed",),
    )
    def _check_max(inputs, params):
        limit = float(params["max_allowed"])
        out = []
        for ds in inputs:
            with rasterio.open(ds["path"]) as src:
                peak = float(src.read(1).max())
            ok = peak <= limit
            out.append(
                CheckResult(
                    id="acme.max_value",
                    family="acme",
                    status=PASS if ok else FAIL,
                    message=f"Peak {peak} <= {limit}" if ok else f"Peak {peak} exceeds {limit}",
                    evidence={"output": ds["path"], "peak": peak, "max_allowed": limit},
                )
            )
        return out

    assert "acme.max_value" in registered_plugins()
    assert check_catalog()["acme.max_value"]["plugin"] is True

    # Opt-in plugin check does not run without its enabling parameter, and appears in coverage.not_checked.
    assert cli_main(["check", str(tif)]) == 0
    report_without = json.loads(capsys.readouterr().out)
    assert all(c["id"] != "acme.max_value" for c in report_without["checks"])
    not_checked_ids = {item["check"] for item in report_without["coverage"]["not_checked"]}
    assert "acme.max_value" in not_checked_ids

    # Does not run on vector-only inputs even when max_allowed is supplied.
    vec_results = run_checks([inspect_dataset(str(vec))], plugin_params={"max_allowed": 50.0})
    assert all(r.id != "acme.max_value" for r in vec_results)

    # Runs and passes/fails deterministically on rasters when enabled.
    pass_results = run_checks([inspect_dataset(str(tif))], plugin_params={"max_allowed": 50.0})
    matched = [r for r in pass_results if r.id == "acme.max_value"]
    assert len(matched) == 1 and matched[0].status == PASS

    fail_results = run_checks([inspect_dataset(str(tif))], plugin_params={"max_allowed": 25.0})
    matched_fail = [r for r in fail_results if r.id == "acme.max_value"]
    assert len(matched_fail) == 1 and matched_fail[0].status == FAIL

    assert unregister_check("acme.max_value") is True
    assert unregister_check("acme.max_value") is False
    assert "acme.max_value" not in check_catalog()


def test_registry_rejects_builtin_shadowing_invalid_specs_and_mismatched_results(tmp_path):
    tif = _write_raster(tmp_path / "scene.tif", np.ones((2, 2)))

    with pytest.raises(InputError, match="cannot override a built-in check"):
        register_check(CheckSpec(id="crs.defined", description="Shadow attempt.", fn=lambda i, p: []))

    with pytest.raises(InputError, match="invalid check id"):
        register_check(CheckSpec(id="BadID", description="No dot or uppercase.", fn=lambda i, p: []))

    with pytest.raises(InputError, match="single-line"):
        register_check(CheckSpec(id="acme.multiline", description="Line 1\nLine 2", fn=lambda i, p: []))

    with pytest.raises(InputError, match="reserved parameter"):
        register_check(CheckSpec(id="acme.reserved", description="Bad param.", fn=lambda i, p: [], parameters=("paths",)))

    with pytest.raises(InputError, match="built-in non-file parameter"):
        register_check(
            CheckSpec(
                id="acme.bad_file",
                description="Redefines operation as file.",
                fn=lambda i, p: [],
                file_parameters=("operation",),
            )
        )

    register_check(
        CheckSpec(
            id="acme.wrong_emit",
            description="Emits another id.",
            fn=lambda inputs, params: [
                CheckResult(id="acme.other", family="acme", status=PASS, message="bad", evidence={"input": inputs[0]["path"]})
            ],
        )
    )
    with pytest.raises(InputError, match="mismatched check id"):
        run_checks([inspect_dataset(str(tif))])


def test_entry_point_and_env_discovery_and_disable_flag(tmp_path, monkeypatch):
    plugin_file = tmp_path / "env_plugin.py"
    plugin_file.write_text(
        "from terraproof.checks import CheckResult, check_plugin\n"
        "@check_plugin('envpkg.always_pass', 'Env-loaded check.', applies_to=('raster',))\n"
        "def _run(inputs, params):\n"
        "    return [CheckResult('envpkg.always_pass', 'envpkg', 'pass', 'ok', {'input': d['path']}) for d in inputs]\n",
        encoding="utf-8",
    )

    ep_spec = CheckSpec(
        id="ep.sample_check",
        description="Entry-point check.",
        fn=lambda inputs, params: [
            CheckResult("ep.sample_check", "ep", "pass", "ok", {"input": d["path"]}) for d in inputs
        ],
        applies_to=("raster",),
    )

    class _FakeEP:
        name = "sample"
        value = "fake_pkg:ep_spec"

        def load(self):
            return ep_spec

    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda group=None: [_FakeEP()] if group == "terraproof.checks" else [],
    )
    monkeypatch.setenv("TERRAPROOF_PLUGINS", str(plugin_file))

    # Disabled when TERRAPROOF_DISABLE_PLUGINS=1.
    monkeypatch.setenv("TERRAPROOF_DISABLE_PLUGINS", "1")
    clear_plugins()
    assert "ep.sample_check" not in check_catalog()
    assert "envpkg.always_pass" not in check_catalog()

    # Discovered automatically when enabled.
    monkeypatch.delenv("TERRAPROOF_DISABLE_PLUGINS", raising=False)
    clear_plugins()
    catalog = check_catalog()
    assert "ep.sample_check" in catalog
    assert "envpkg.always_pass" in catalog


def test_cli_project_contract_and_portable_bundle_with_plugin_file_parameter(tmp_path, capsys):
    workspace = tmp_path / "proj"
    workspace.mkdir()
    plugin_py = workspace / "company_checks.py"
    plugin_py.write_text(
        "import json\n"
        "import rasterio\n"
        "from terraproof.checks import CheckResult, check_plugin\n\n"
        "@check_plugin(\n"
        "    'acme.threshold_policy',\n"
        "    'Verify raster pixels against a JSON threshold policy file and strict flag.',\n"
        "    applies_to=('raster',),\n"
        "    enabled_by=('policy_file',),\n"
        "    required_bindings=('policy_file', 'max_ceiling'),\n"
        "    parameters=('max_ceiling', 'allow_negative'),\n"
        "    file_parameters=('policy_file',),\n"
        ")\n"
        "def check_policy(inputs, params):\n"
        "    policy = json.loads(open(params['policy_file'], encoding='utf-8').read())\n"
        "    ceiling = min(float(policy['ceiling']), float(params['max_ceiling']))\n"
        "    allow_neg = params.get('allow_negative', True)\n"
        "    results = []\n"
        "    for ds in inputs:\n"
        "        with rasterio.open(ds['path']) as src:\n"
        "            arr = src.read(1)\n"
        "        hi = float(arr.max())\n"
        "        lo = float(arr.min())\n"
        "        ok = hi <= ceiling and (allow_neg or lo >= 0.0)\n"
        "        results.append(CheckResult(\n"
        "            id='acme.threshold_policy',\n"
        "            family='acme',\n"
        "            status='pass' if ok else 'fail',\n"
        "            message=f'bounds [{lo}, {hi}] within policy {ceiling}',\n"
        "            evidence={'output': ds['path'], 'max': hi, 'min': lo, 'ceiling': ceiling},\n"
        "        ))\n"
        "    return results\n",
        encoding="utf-8",
    )

    scene = _write_raster(workspace / "output.tif", np.array([[5.0, 12.0], [8.0, 15.0]]))
    policy = workspace / "policy.json"
    policy.write_text(json.dumps({"ceiling": 20.0}), encoding="utf-8")

    # 1. `terraproof checks --plugin ... --format json` lists the plugin check.
    assert cli_main(["checks", "--plugin", str(plugin_py), "--format", "json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["plugin_count"] == 1
    assert "acme.threshold_policy" in listed["checks"]

    # 2. `terraproof.toml` plan detects missing required_bindings, then verifies to decision-grade.
    clear_plugins()
    incomplete_toml = workspace / "incomplete.toml"
    incomplete_toml.write_text(
        'schema = "terraproof.project/1"\n'
        'plugins = ["company_checks.py"]\n\n'
        "[[deliverables]]\n"
        'name = "scene"\n'
        'outputs = ["output.tif"]\n'
        'checks = ["acme.threshold_policy"]\n'
        'policy_file = "policy.json"\n',
        encoding="utf-8",
    )
    assert cli_main(["verify", str(incomplete_toml), "--plan", "--format", "json"]) == 3
    incomplete_plan = json.loads(capsys.readouterr().out)
    assert incomplete_plan["deliverables"][0]["missing_bindings"] == ["max_ceiling"]

    clear_plugins()
    project_toml = workspace / "terraproof.toml"
    project_toml.write_text(
        'schema = "terraproof.project/1"\n'
        'plugins = ["company_checks.py"]\n\n'
        "[[deliverables]]\n"
        'name = "scene"\n'
        'outputs = ["output.tif"]\n'
        'checks = ["acme.threshold_policy"]\n'
        'policy_file = "policy.json"\n'
        "max_ceiling = 18.0\n"
        "allow_negative = false\n",
        encoding="utf-8",
    )
    assert cli_main(["verify", str(project_toml), "--plan", "--format", "json"]) == 0
    ready_plan = json.loads(capsys.readouterr().out)
    assert ready_plan["deliverables"][0]["ready"] is True

    reports_dir = tmp_path / "reports"
    assert cli_main(["verify", str(project_toml), "--reports", str(reports_dir), "--format", "json"]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["deliverables"][0]["grade"] == "decision-grade"
    assert verified["deliverables"][0]["status"] == "verified"

    report_path = reports_dir / "scene.json"
    saved_report = json.loads(report_path.read_text(encoding="utf-8"))
    roles = {rec["role"] for rec in saved_report["inputs"]}
    assert "plugin-input" in roles
    assert saved_report["parameters"]["allow_negative"] is False

    # 3. Portable evidence bundle (schema/2) relativizes plugin file_parameters and verifies in a relocated directory.
    bundle_path = tmp_path / "portable_bundle.json"
    assert (
        cli_main(
            [
                "evidence",
                "write",
                str(report_path),
                "--root",
                str(workspace),
                "--portable",
                "--plugin",
                str(plugin_py),
                "--out",
                str(bundle_path),
            ]
        )
        == 0
    )
    capsys.readouterr()
    bundle_raw = bundle_path.read_text(encoding="utf-8")
    assert str(workspace) not in bundle_raw
    assert workspace.as_posix() not in bundle_raw
    bundle_obj = json.loads(bundle_raw)
    assert bundle_obj["report"]["parameters"]["policy_file"] == "policy.json"

    relocated = tmp_path / "relocated_copy"
    shutil.copytree(workspace, relocated)
    clear_plugins()
    assert (
        cli_main(
            [
                "evidence",
                "verify",
                str(bundle_path),
                "--root",
                str(relocated),
                "--plugin",
                str(relocated / "company_checks.py"),
            ]
        )
        == 0
    )
    verify_out = json.loads(capsys.readouterr().out)
    assert verify_out["status"] == "pass"

    # Tampering with the plugin input file invalidates the bundle.
    (relocated / "policy.json").write_text(json.dumps({"ceiling": 999.0}), encoding="utf-8")
    assert (
        cli_main(
            [
                "evidence",
                "verify",
                str(bundle_path),
                "--root",
                str(relocated),
                "--plugin",
                str(relocated / "company_checks.py"),
            ]
        )
        == 3
    )
    capsys.readouterr()


def test_mcp_run_checks_supports_plugin_params_and_blocks_builtin_shadowing(tmp_path):
    mcp_server = pytest.importorskip("terraproof.mcp.server")

    tif = _write_raster(tmp_path / "scene.tif", np.array([[2.0, 4.0], [6.0, 8.0]]))
    ref = tmp_path / "limit.json"
    ref.write_text(json.dumps({"limit": 10.0}), encoding="utf-8")

    @check_plugin(
        "acme.mcp_limit",
        "MCP plugin check with file parameter.",
        applies_to=("raster",),
        enabled_by=("limit_file",),
        required_bindings=("limit_file",),
        file_parameters=("limit_file",),
    )
    def _mcp_limit(inputs, params):
        limit = float(json.loads(Path(params["limit_file"]).read_text(encoding="utf-8"))["limit"])
        out = []
        for ds in inputs:
            with rasterio.open(ds["path"]) as src:
                hi = float(src.read(1).max())
            out.append(
                CheckResult(
                    id="acme.mcp_limit",
                    family="acme",
                    status=PASS if hi <= limit else FAIL,
                    message=f"max {hi} <= {limit}",
                    evidence={"output": ds["path"], "max": hi},
                )
            )
        return out

    contract = {
        "schema": "terraproof.verification-contract/1",
        "requirements": [
            {
                "paths": [str(tif)],
                "checks": ["crs.defined", "acme.mcp_limit"],
                "parameters": {"limit_file": str(ref)},
            }
        ],
    }
    res = mcp_server.run_checks(
        paths=[str(tif)],
        contract=contract,
        plugin_params={"limit_file": str(ref)},
    )
    assert res["grade"] == "decision-grade"
    assert any(rec["role"] == "plugin-input" for rec in res["report"]["inputs"])

    with pytest.raises(Exception, match="unknown or built-in parameter in plugin_params"):
        mcp_server.run_checks(paths=[str(tif)], plugin_params={"operation": "area"})


def test_cli_check_contract_failure_and_audit_always_on_plugin(tmp_path, capsys):
    plugin_py = tmp_path / "audit_checks.py"
    plugin_py.write_text(
        "import rasterio\n"
        "from terraproof.checks import CheckResult, check_plugin\n\n"
        "@check_plugin(\n"
        "    'acme.non_negative',\n"
        "    'Always-on check requiring non-negative raster cells.',\n"
        "    applies_to=('raster',),\n"
        ")\n"
        "def check_non_neg(inputs, params):\n"
        "    out = []\n"
        "    for ds in inputs:\n"
        "        with rasterio.open(ds['path']) as src:\n"
        "            lo = float(src.read(1).min())\n"
        "        out.append(CheckResult(\n"
        "            id='acme.non_negative',\n"
        "            family='acme',\n"
        "            status='pass' if lo >= 0.0 else 'fail',\n"
        "            message=f'min={lo}',\n"
        "            evidence={'input': ds['path'], 'min': lo},\n"
        "        ))\n"
        "    return out\n",
        encoding="utf-8",
    )

    bad_tif = _write_raster(tmp_path / "bad.tif", np.array([[-3.0, 2.0], [1.0, 4.0]]))
    contract_file = tmp_path / "contract.json"
    contract_file.write_text(
        json.dumps(
            {
                "schema": "terraproof.verification-contract/1",
                "requirements": [
                    {
                        "paths": ["bad.tif"],
                        "checks": ["acme.non_negative"],
                        "parameters": {},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    assert cli_main(["check", str(bad_tif), "--plugin", str(plugin_py), "--contract", str(contract_file)]) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["grade"] == "advisory-only"
    assert report["verification"]["status"] == "failed"

    clear_plugins()
    audit_dir = tmp_path / "audit_ws"
    audit_dir.mkdir()
    _write_raster(audit_dir / "ok.tif", np.array([[1.0, 2.0], [3.0, 4.0]]))
    assert cli_main(["audit", str(audit_dir), "--plugin", str(plugin_py)]) == 0
    audit_report = json.loads(capsys.readouterr().out)
    assert any(c["id"] == "acme.non_negative" and c["status"] == "pass" for c in audit_report["checks"])


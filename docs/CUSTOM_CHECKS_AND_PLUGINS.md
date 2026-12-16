# Custom Checks & Plugin API

Terraproof lets teams extend its 58 built-in deterministic checks with domain- or organization-specific checks — without forking Terraproof — while participating in the same verification contracts, `terraproof.toml` project declarations, `coverage.not_checked` reporting, and portable evidence bundles.

---

## 1. Write a custom check

A custom check is a Python function decorated with `@check_plugin` (or registered via `register_check(CheckSpec(...))`) that receives the applicable inspected datasets (`inputs`) and merged verification parameters (`params`), and returns `CheckResult` items:

```python
# company_checks.py
import rasterio
from terraproof.checks import CheckResult, check_plugin


@check_plugin(
    "acme.cloud_ceiling",
    "Verify cloud-probability rasters stay at or below max_cloud_pct.",
    applies_to=("raster",),
    enabled_by=("max_cloud_pct",),
    required_bindings=("max_cloud_pct",),
    parameters=("max_cloud_pct",),
)
def check_cloud_ceiling(inputs, params):
    ceiling = float(params["max_cloud_pct"])
    results = []
    for dataset in inputs:
        with rasterio.open(dataset["path"]) as src:
            peak = float(src.read(1).max())
        ok = peak <= ceiling
        results.append(
            CheckResult(
                id="acme.cloud_ceiling",
                family="acme",
                status="pass" if ok else "fail",
                message=f"Peak cloud probability {peak:.1f}% <= {ceiling:.1f}%"
                if ok
                else f"Peak cloud probability {peak:.1f}% exceeds {ceiling:.1f}%",
                evidence={"output": dataset["path"], "peak": peak, "max_cloud_pct": ceiling},
            )
        )
    return results
```

### Key rules enforced by the registry

- **Namespace safety:** Check IDs must be `<family>.<name>` in lowercase ASCII (`^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$`) and **cannot override any built-in check** in `routing/checks.json`.
- **Evidence binding:** Include `"input": dataset["path"]` or `"output": dataset["path"]` inside `evidence` so verification contracts bind each finding to the exact deliverable path.
- **Opt-in vs. always-on:**
  - When `enabled_by` is empty (`()`), the check runs automatically on every matching dataset (including during `terraproof audit --plugin ...`).
  - When `enabled_by` names one or more parameters, the check runs only when at least one enabling parameter is supplied; otherwise it is listed in `report.coverage.not_checked`.
- **File parameters (`file_parameters`):** Any custom parameter listed in `file_parameters` is automatically resolved relative to `terraproof.toml` or `CONTRACT.json`, hashed into `report.inputs` (`role: "plugin-input"`), checked by `--manifest`, and relativized inside portable `terraproof.evidence-bundle/2` bundles.

---

## 2. Run from the CLI

List all built-in and active plugin checks:

```bash
terraproof checks --plugin ./company_checks.py
terraproof checks --plugin ./company_checks.py --format json
```

Run a check with custom parameters via `--param KEY=VALUE` (values parse as JSON numbers/booleans/lists/objects, falling back to plain strings; `file_parameters` stay literal paths):

```bash
terraproof check cloud_prob.tif \
  --plugin ./company_checks.py \
  --param max_cloud_pct=15.0
```

---

## 3. Require custom checks in `terraproof.toml` and contracts

Add top-level `plugins = [...]` (module names or relative `.py` paths) in `terraproof.toml` and bind custom parameters directly on each deliverable:

```toml
schema = "terraproof.project/1"
plugins = ["./company_checks.py"]

[[deliverables]]
name = "cloud-probability"
outputs = ["outputs/cloud_prob.tif"]
checks = ["crs.defined", "raster.nodata_declared", "acme.cloud_ceiling"]
max_cloud_pct = 15.0
```

```bash
terraproof verify --plan                  # checks required_bindings before outputs exist
terraproof verify --reports reports/      # grades deliverables (exit 0 when decision-grade)
```

If a plugin uses `file_parameters`, portable evidence bundles preserve content-binding across machines:

```bash
terraproof evidence write reports/cloud-probability.json --root . --portable \
  --plugin ./company_checks.py --out evidence.json

terraproof evidence verify evidence.json --root /copied/workspace \
  --plugin /copied/workspace/company_checks.py
```

---

## 4. Package as an installable Python plugin

Third-party Python packages can register checks automatically via standard `terraproof.checks` entry points in `pyproject.toml`:

```toml
[project.entry-points."terraproof.checks"]
acme = "acme_terraproof_checks"
```

An entry point may target:
- a module whose top-level `@check_plugin` decorators register checks on import (or defines `terraproof_register(register_check)`),
- a `CheckSpec` object, or
- a factory function returning a `CheckSpec` (or iterable of `CheckSpec`s) or taking `register_check`.

Environment controls:
- `TERRAPROOF_PLUGINS="pkg_a.checks,./local_checks.py"` loads additional plugin modules automatically.
- `TERRAPROOF_DISABLE_PLUGINS=1` disables automatic entry-point and `TERRAPROOF_PLUGINS` discovery for hermetic runs.

---

## 5. Security boundary

Verification contracts (`CONTRACT.json`), evidence bundles (`evidence.json`), and MCP `run_checks` tool calls are **pure data** and never execute or import arbitrary module paths. Plugins are loaded only from installed Python `entry_points`, `TERRAPROOF_PLUGINS`, local `terraproof.toml` project configurations, programmatic `register_check()` calls, or explicit CLI `--plugin` arguments. Over MCP, agents can pass values to already-loaded plugins via `plugin_params={...}` without being able to load arbitrary Python code.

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

Because `plugins = [...]` executes Python code, Terraproof **refuses project-declared plugins by default**. Pass `--trust-project-plugins` explicitly when verifying a trusted project file (or pass explicit `--plugin ./company_checks.py` for `--plan`):

```bash
terraproof verify --plan --plugin ./company_checks.py     # --plan never executes terraproof.toml plugins
terraproof verify --trust-project-plugins --reports reports/
```

Any report or evidence bundle that includes a custom check:
- Sets `custom_checks_used: true` and `verification.trust_scope: "custom-plugins"`.
- Records each plugin's `id`, `source`, `version`/`package`, and file `sha256` under `report.plugins` (and hashes local plugin `.py` files into portable `terraproof.evidence-bundle/2` bundles).
- Displays a qualified grade label — **`Decision-grade (with custom checks)`** (`جاهز للقرار (بفحوصات مخصصة)`) — so reviewers always know custom code participated in the verdict.

If a plugin uses `file_parameters`, portable evidence bundles preserve content-binding across machines (for both the plugin `.py` file and its input files):

```bash
terraproof evidence write reports/cloud-probability.json --root . --portable \
  --plugin ./company_checks.py --out evidence.json

terraproof evidence verify evidence.json --root /copied/workspace \
  --plugin /copied/workspace/company_checks.py
```

---

## 4. Package as an installable Python plugin

Third-party Python packages can register checks via standard `terraproof.checks` entry points in `pyproject.toml`:

```toml
[project.entry-points."terraproof.checks"]
acme = "acme_terraproof_checks"
```

An entry point may target:
- a module whose top-level `@check_plugin` decorators register checks on import (or defines `terraproof_register(register_check)`),
- a `CheckSpec` object, or
- a factory function returning a `CheckSpec` (or iterable of `CheckSpec`s) or taking `register_check`.

**Opt-in environment controls (automatic discovery is OFF by default):**
- `TERRAPROOF_ENABLE_PLUGINS=1` enables discovery of installed `terraproof.checks` entry points and `TERRAPROOF_PLUGINS`.
- `TERRAPROOF_PLUGINS="pkg_a.checks,./local_checks.py"` names additional modules to load when `TERRAPROOF_ENABLE_PLUGINS=1` is set.
- `TERRAPROOF_DISABLE_PLUGINS=1` overrides `TERRAPROOF_ENABLE_PLUGINS` and disables all automatic discovery.

---

## 5. Security boundary

Terraproof's trust guarantee requires that the party being audited cannot secretly rewrite the checks that grade its own output:

- Verification contracts (`CONTRACT.json`), evidence bundles (`evidence.json`), and `terraproof verify --plan` **never** execute plugin code declared in files.
- `terraproof.toml` `plugins = [...]` are **disabled by default** and require explicit operator consent (`--trust-project-plugins` or `TERRAPROOF_TRUST_PROJECT_PLUGINS=1`).
- **MCP (`verify_project`, `run_checks`) and `.terraproof/verify_hook.py` Stop hooks never execute project-declared `terraproof.toml` plugins**, and installed entry points stay off unless the human operator explicitly launches the process with `TERRAPROOF_ENABLE_PLUGINS=1` (Stop hooks always force `TERRAPROOF_DISABLE_PLUGINS=1`).
- Reports and evidence bundles always record `custom_checks_used: true` and SHA-256 plugin provenance, and `evidence verify` rejects any report where plugin provenance was stripped or a bundled plugin `.py` file was modified.

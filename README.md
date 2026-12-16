# Terraproof

> Deterministic verification and evidence grading for geospatial and remote-sensing outputs — whether produced by a human, a pipeline, or an AI agent. *By [Geova](https://www.geova.net).*

[![PyPI](https://img.shields.io/pypi/v/terraproof)](https://pypi.org/project/terraproof/) [![CI](https://github.com/esmailhussien/terraproof/actions/workflows/ci.yml/badge.svg)](https://github.com/esmailhussien/terraproof/actions/workflows/ci.yml) [![npm](https://img.shields.io/npm/v/terraproof)](https://www.npmjs.com/package/terraproof) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Terraproof inspects real local vector, raster, STAC Item, and Python files **read-only and offline**, checks them against explicit geospatial rules and contracts, and assigns an honest **evidence grade** — listing both what passed and every applicable check that did **not** run.

Terraproof is the open verification engine behind [Geova](https://www.geova.net). No model API key and no network access are required for inspection, checks, static linting, or reporting.

**Status:** beta / experimental (`v0.18.1`). See [Evaluation status](docs/EVALUATION_STATUS.md) for all 19 registered measurement phases, including negative and partial results.

---

## Quick start

Install from PyPI (Python 3.10+):

```bash
pip install terraproof          # CLI + deterministic checks
pip install "terraproof[mcp]"   # also installs the read-only MCP server
```

Try it in 10 seconds on a built-in workspace of deliberate geospatial mistakes, or run it on your own files:

```bash
# 1. Create a small sample workspace with deliberate errors, audit it, and save EN/AR reports
terraproof demo

# 2. Screen an EUDR GeoJSON geolocation file before upload (with optional AOI axis-swap check)
terraproof check plots.geojson --profile eudr --aoi region_aoi.geojson

# 3. Check a raster or vector output and write an English or Arabic Markdown/HTML report
terraproof check ndvi.tif --expect index --format md
terraproof check outputs/clip.gpkg --compare-to data/parcels.gpkg --format md --lang ar --out report_ar.md
```

The exit code is the grade: `0` decision-grade or checks passed, `2` review required, `3` advisory only, `1` usage error. Without a declared contract or profile, a clean run is **checks passed**, not **decision-grade**: read the report's coverage section for what was not checked.

| Grade | Arabic label | Exit code | Meaning |
|---|---|---:|---|
| Decision-grade | جاهز للقرار | `0` | A declared verification contract was fully verified, and every check that ran passed. |
| Checks passed | الفحوصات نجحت (التغطية غير مُقيَّمة) | `0` | Every check that ran passed, but no contract was declared, so coverage was not assessed. The report lists applicable checks that did not run and what enables them. |
| Review required | يحتاج مراجعة | `2` | At least one check warned; none failed or could not run. |
| Advisory only | استرشادي فقط | `3` | At least one check failed or could not run, or no check ran. |

The grade describes the data path and the checks that ran. It is not a certification of survey, engineering, legal, or safety fitness.

---

## EUDR geolocation screening

Validate a GeoJSON geolocation file against the EU Deforestation Regulation (EUDR) Information System import specification before submission:

```bash
terraproof check plots.geojson --profile eudr --aoi region_aoi.geojson --format html --out eudr_report.html
```

Checks WGS 84 RFC 7946 coordinates, closed hole-free rings, six-decimal-place truncation stability, the non-cattle `> 4 ha` polygon rule, UTF-8 BOM handling, property casing, the 25 MB limit, and (with `--aoi`) swapped latitude/longitude points or out-of-region plots. See the [EUDR geolocation screening guide](docs/EUDR_SCREENING.md) for full rules and explicit scope limits.

---

## Commands and checks

`terraproof` (or `python -m terraproof`) reads local vector, raster, STAC Item, and Python files and makes no network calls.

| Command | What it does |
|---|---|
| `check PATHS` | Run the applicable checks and write a JSON, Markdown, or offline HTML evidence report (English or Arabic). |
| `verify [terraproof.toml]` | Check every deliverable a project file declares, in one run with one exit code (`--plan` checks the declarations only). |
| `audit [PATHS]` | Find the datasets and Python scripts under `PATHS` and run the checks that need no declaration. |
| `lint PATHS` | Scan Python scripts and Jupyter notebooks (`.ipynb`) statically (never executed) for silent geospatial mistakes (`TP001`–`TP008`). |
| `inspect PATH` | Profile one dataset: CRS and units, schema or bands, dtype, nodata, extent, counts (`--layer` for GeoPackage). |
| `preflight PATHS --plan plan.json` | Check a declared processing plan against the real inputs before running it. |
| `manifest write` / `manifest verify` | Record and verify a deterministic run manifest (inputs, outputs, parameters). |
| `evidence write` / `evidence verify` | Bind a JSON report and its files/companions into a local (`schema/1`) or portable (`--portable`, `schema/2`) evidence bundle and verify it anywhere with `--root`. |
| `propose --profile NAME` | Draft a verification contract from explicit file or STAC metadata and list what still needs declaration. |
| `route "TASK" [--data PATH]` | Retrieve relevant skill sections deterministically in English or Arabic using task text and dataset profiles. |
| `demo` | Write a small workspace of deliberate mistakes, audit it, and save the reports. |

Checks cover 58 deterministic checks across 18 families: CRS and units, swapped lat/lon against an AOI, geometry validity and topology, raster nodata and undeclared fill, masks, grids, Sentinel-2 / Landsat calibration and spectral indices, composites, slope and lossless raster delivery, SAR, STAC, bathymetry, and EUDR geolocation. See [checks, audit and lint](docs/FRONTIER_CHECKS_AND_AUDIT.md), [Sentinel-2 checks](docs/SENTINEL2_CHECKS.md), and [verification contracts and evidence bundles](docs/VERIFICATION_CONTRACTS.md).

### Verify a whole pipeline from one project file

Declare what each deliverable is meant to be once, in `terraproof.toml` next to your pipeline, and check them all with one command locally or in CI:

```toml
schema = "terraproof.project/1"

[[deliverables]]
name = "usable-pixel mask"
outputs = ["out/mask.tif"]
goals = ["qa-masked"]
qa_path = "data/SCL_20m.tif"
qa_kind = "keep-codes"
qa_keep_codes = [4, 5, 6, 7, 11]
output_form = "validity-mask"

[[deliverables]]
name = "slope"
outputs = ["out/slope_utm.tif"]
goals = ["slope-from-dem"]
dem = "data/dem.tif"
dem_vertical_unit = "metre"
slope_unit = "percent"
```

```bash
terraproof verify            # every deliverable; exit 0, 2 or 3 as for check
terraproof verify --plan     # before outputs exist: what each declaration still lacks
```

Each deliverable is graded on its declaration, so a correct one is **decision-grade** and a wrong one fails with its finding. Bindings use the same names as `run_checks`, and paths are relative to the file. See [project verification](docs/PROJECT_VERIFICATION.md) for every field and a GitHub Actions example.

### Verify a spectral index against its source bands

```bash
terraproof check outputs/ndvi.tif --index-formula ndvi --nir inputs/nir.tif --red inputs/red.tif
```

Compares every output cell against `(NIR - red) / (NIR + red)` using each raster's own scale/offset metadata (and `--stac-item` for Sentinel-2 L2A BOA offsets and Landsat Collection 2 Level-2 scaling). Also covers NBR, dNBR, McFeeters NDWI, MNDWI, Gao's NDMI, SAVI, and EVI. See [the full contract and limits](docs/INDEX_FORMULA.md).

### Verify a composite, slope, lossless delivery, or bathymetry

```bash
# Weighted sum / median / count / mean-power-db / ols-slope against an input stack
terraproof check outputs/storm_total.tif --stack-reduction weighted-sum \
    --stack inputs/rate1.tif --stack-weight 1 --stack inputs/rate2.tif --stack-weight 4.5

# Explicit slope consistency and lossless raster identity
terraproof check outputs/result.tif --dem inputs/elevation.tif --slope-method central-difference
terraproof check outputs/delivery.tif --compare-to inputs/analysis.tif --raster-identity

# Bathymetry against held-out reference soundings (experimental)
terraproof check outputs/depth.tif --bathymetry bathymetry.json --format md
```

See [raster contracts](docs/RASTER_CONTRACTS.md), [processing full scan](docs/PROCESSING_FULL_SCAN.md), and [bathymetry](docs/BATHYMETRY.md).

### Use in GitHub Actions, pre-commit, and portable bundles

Add Terraproof to a GitHub Actions workflow using the repository's composite action ([`action.yml`](action.yml)):

```yaml
- id: terraproof
  uses: esmailhussien/terraproof@v0.18.1
  with:
    mode: audit          # or: verify, check, eudr, lint
    paths: .
    format: sarif        # html, md, json, sarif, or text
    report-out: terraproof.sarif
    fail-on: fail        # 'fail' allows exit 0/2; 'warn' requires exit 0

- if: always() && steps.terraproof.outputs.report-path != ''
  uses: github/codeql-action/upload-sarif@v3
  with:
    sarif_file: ${{ steps.terraproof.outputs.report-path }}
```

Or run locally on staged files with [`pre-commit`](https://pre-commit.com) ([`.pre-commit-hooks.yaml`](.pre-commit-hooks.yaml)):

```yaml
repos:
  - repo: https://github.com/esmailhussien/terraproof
    rev: v0.18.1
    hooks:
      - id: terraproof-lint      # static AST lint for .py and .ipynb
      - id: terraproof-eudr      # EUDR geolocation check (matches eudr*.geojson; override `files:` if needed)
      # - id: terraproof-verify  # verify deliverables declared in terraproof.toml
```

Write a portable evidence bundle (no host paths, POSIX relative paths) and verify it on another machine or CI runner:

```bash
terraproof evidence write report.json --root . --portable --out evidence.json
terraproof evidence verify evidence.json --root /path/to/copied/project
```

---

## Use Terraproof as a neutral verifier for AI agents

Terraproof can also run as a read-only, offline MCP verification gate for coding agents, alongside optional domain skills and routing.

### MCP server

```bash
python -m terraproof.mcp      # stdio server; requires `pip install "terraproof[mcp]"`
```

Exposes eight read-only offline tools (`preflight`, `inspect_dataset`, `run_checks`, `propose_contract`, `verify_project`, `list_skills`, `load_section`, and `find_guidance`) returning the same reports as the CLI.

### Install into an agent workspace

```bash
python -m terraproof.install --agent claude --task "NDVI change for 2020-2024" --target DIR --with-mcp
python -m terraproof.install --agent cursor --skills gdal,crs-and-units --target DIR --dry-run
```

| `--agent` | Skills are written to | MCP config (`--with-mcp`) |
|---|---|---|
| `antigravity` | `.agents/skills/<skill>/` and `AGENTS.md` | `.agents/mcp_config.json` |
| `claude` | `.claude/skills/<skill>/` | `.mcp.json` |
| `codex` | `.agents/skills/<skill>/` and `AGENTS.md` | `.codex/config.toml` |
| `cursor` | `.cursor/rules/terraproof-<skill>.mdc` | `.cursor/mcp.json` |
| `gemini` | `GEMINI.md` | `.gemini/settings.json` |
| `copilot` | `.github/instructions/terraproof-<skill>.instructions.md` | `.vscode/mcp.json` |
| `opencode` | `AGENTS.md` | `opencode.json` |

`--with-hooks` also writes `.terraproof/verify_hook.py` (wired as a `Stop` hook for `claude`). Writing files does not prove an agent loaded or followed them.

### Skills and Node CLI router (optional)

Terraproof ships 24 modular skills in `skills/` (mapping/GIS, remote sensing, data access, analysis, process) and a deterministic Node.js CLI (`npx terraproof route|bundle|apply|validate`). Details: [`router/README.md`](router/README.md) and [`routing/ROUTER_DESIGN.md`](routing/ROUTER_DESIGN.md).

> **Evidence note on skills:** Skills are **unmeasured** — no study has separated their effect from the MCP checks, and in the Phase 5 Claude Code runs no skill file was read. The verified value of Terraproof is in the deterministic checks and evidence contracts.

---

## Measured track record (summary)

Terraproof registers measurement bars before collecting data and publishes misses alongside passes:

| Area | Headline result | Notes |
|---|---|---|
| **Deterministic checks (real data, Phases 8–17)** | **0 false assurances on final measured sets** after recorded fixes | Phase 8 `s2-l2a` preset and Phase 10 first run certified wrong outputs before being fixed; 40/40 Sentinel-2 and 40/40 Landsat C2 L2 NDVI answered with `--stac-item`; bathymetry stays experimental (rejected 5/6 correct maps). |
| **Swapped lat/lon (Phase 18 + v0.17.0)** | **39/40** in Phase 18 (**41/41** on frozen replay after v0.17.0 polygon AOI fix) | 0/40 false alarms; Egypt box miss fixed in v0.17.0. |
| **Undeclared fill (Phase 19)** | **8/9** conventional fill values named, 0/30 false alarms | Missed its registered 90% bar by 1 file; limits documented. |
| **Static lint (`TP006`/`TP007`)** | **80%** precision on decided flags, **3/16** consequential errors caught | Narrow by design; silence is not a clean bill. |
| **Agent lift (Phase 5)** | 27/27 with vs 21/27 without (`p = 0.125`) | Not statistically significant; **no agent lift claimed**. |
| **Router (v5 frozen set, 160 items)** | EN recall **0.97**, AR recall **0.96** | Bilingual English/Arabic; earlier v3/v4 misses remain on record. |

Full phase-by-phase details, blind spots, and scientific workflow status: [Evaluation status](docs/EVALUATION_STATUS.md).

---

## Repository

| Path | Contents |
|---|---|
| `src/terraproof/` | Python package: inspectors, 58 checks, evidence reports/bundles, router, MCP server, installers, evals |
| `routing/` | Generated skill registry, check catalog, profiles, rules, and collections |
| `skills/` | The 24 modular skills |
| `router/` | TypeScript router and CLI (the npm package) |
| `evals/` | Eval task specs, held-out suites, and routing sets |
| `tests/` | Python, router, package, and release-validation tests |
| `docs/` | [EUDR guide](docs/EUDR_SCREENING.md), [Custom checks & plugins](docs/CUSTOM_CHECKS_AND_PLUGINS.md), [Evaluation status](docs/EVALUATION_STATUS.md), [Release checklist](docs/RELEASE_CHECKLIST.md), and [design plans](docs/plans/) |
| `instructions/` | Universal engineering rules shipped with the skills |
| `sources/`, `third_party/` | Upstream attribution and licenses |

To contribute, see [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md). To report a security issue privately, see [`SECURITY.md`](SECURITY.md). Citation metadata is in [`CITATION.cff`](CITATION.cff), and release history is in [`CHANGELOG.md`](CHANGELOG.md).

## License

[MIT](LICENSE). Vendored and adapted components keep their upstream licenses (MIT, Apache-2.0, 3-clause BSD), documented in `third_party/` and [`sources/SOURCES.md`](sources/SOURCES.md).

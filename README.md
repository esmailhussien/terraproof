# Terraproof

> Evidence-graded skills, tools, and checks for mapping and remote-sensing AI agents. *By Geova.*

[![npm](https://img.shields.io/npm/v/terraproof)](https://www.npmjs.com/package/terraproof) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Terraproof helps AI coding agents do geospatial work they can prove. It gives an agent three things:

- **Skills.** 24 focused guides (GDAL, CRS and units, satellite preprocessing, SAR, spectral indices, time series, accuracy assessment, and more), split into sections an agent can load one at a time.
- **A router.** It picks the smallest useful set of skills for a task, in English or Arabic, and explains why.
- **Checks with an evidence grade.** They inspect the real datasets an agent produced (CRS, nodata, value ranges, geometry, COG layout, provenance) and grade the result as decision-grade (only against a declared verification contract), checks passed, review required, or advisory only. Every report lists the applicable checks that did not run.

Routing, local inspection and checks run offline. No model API key is needed.

**Status:** experimental (v0.16.0). See [Evaluation status](#evaluation-status) for what has and has not been measured.

**Scientific workflow core (experimental):** [scientific workflows](docs/SCIENTIFIC_WORKFLOWS.md)
adds a Landsat surface-temperature route from reviewed intent through local processing,
verification, repair and map/report outputs, plus optional [public source discovery/acquisition](docs/SCIENTIFIC_SOURCE_RECOVERY.md)
that accesses the network only when invoked. [Separate-context acceptance](docs/SCIENTIFIC_WORKFLOW_INDEPENDENT_ACCEPTANCE_2026-11-03.md)
passed three prior targets across five fixed variants; human scientific suitability and absolute accuracy
remain unestablished.

---

## Quick start

Route a task with the published CLI (Node.js 20+):

```bash
npx terraproof route "Reproject a GeoTIFF to EPSG:3857 and build a COG with GDAL"
npx terraproof route "Download Sentinel-2 from a STAC catalog, compute NDVI, and map the change with MapLibre" --format json
```

Then check the data the work produced with the Python package (Python 3.10+). Since 0.8.0 it installs from PyPI with `pip`:

```bash
pip install "terraproof[mcp]"
```

Until then, install it from a clone:

```bash
git clone https://github.com/esmailhussien/terraproof.git
cd terraproof
python -m venv .venv
.venv/bin/python -m pip install -e ".[mcp]"      # Windows: .venv\Scripts\python -m pip install -e ".[mcp]"

python -m terraproof check ndvi.tif --expect index --format md
python -m terraproof check outputs/clip.gpkg --compare-to data/parcels.gpkg --format md --lang ar --out report_ar.md
```

The exit code is the grade: `0` decision-grade or checks passed, `2` review required, `3` advisory only, `1` usage error. Without a contract, a clean run is **checks passed**, not decision-grade: read the report's coverage section for what was not checked.

---

## Python checks

`python -m terraproof` reads local vector, raster, STAC Item and Python files and makes no network calls.

| Command | What it does |
|---|---|
| `inspect PATH` | Profile one dataset: CRS and units, schema or bands, dtype, nodata, extent, counts (`--layer` for a GeoPackage layer). |
| `check PATHS` | Run the applicable checks and write a JSON, Markdown or offline HTML evidence report (English or Arabic). |
| `verify [terraproof.toml]` | Check every deliverable a project file declares, in one run with one exit code (`--plan` checks the declarations only). |
| `preflight PATHS --plan plan.json` | Check a declared processing plan against the real inputs before running it. |
| `manifest write` / `manifest verify` | Record and verify a deterministic run manifest (inputs, outputs, parameters). |
| `route "TASK" [--data PATH]` | Retrieve the skill sections worth reading, using the task text and inspected datasets. |
| `audit [PATHS]` | Find the datasets and Python scripts under PATHS and run the checks that need no declaration. |
| `lint PATHS` | Scan Python scripts and Jupyter notebooks (`.ipynb`) statically (never run) for silent geospatial mistakes (`--include-rule` for opt-in rules). |
| `demo` | Write a small workspace of deliberate mistakes, audit it, and save the reports. |

Checks cover CRS and units (Web Mercator fails metric operations), geometry validity and GeoJSON winding, record counts, raster nodata and valid support, vertical units, resampling, grid alignment and COG layout, reflectance and index ranges, scale/offset applied once (including STAC-driven Sentinel-2 baseline-04.00 / catalog BOA offset and DN 0 nodata checks), cloud/SCL class masking, temporal scope, SAR domain, area-adjusted accuracy, and STAC provenance. A check that does not apply is left out; one that applies but cannot run is reported as `not-run`. Opt-in screens check bounds against the CRS area of use, vector topology, extensive-quantity totals, SAR orbits and Sentinel-2 processing baselines across STAC Items, and train/test spatial leakage; see [opt-in screens, `audit`, `lint` and HTML reports](docs/FRONTIER_CHECKS_AND_AUDIT.md) and [Sentinel-2 checks and lint rules](docs/SENTINEL2_CHECKS.md).

| Grade | Arabic label | Meaning |
|---|---|---|
| Decision-grade | جاهز للقرار | A declared verification contract was fully verified, and every check that ran passed. |
| Checks passed | الفحوصات نجحت (التغطية غير مُقيَّمة) | Every check that ran passed, but no contract was declared, so coverage was not assessed. The report lists applicable checks that did not run and what enables them. |
| Review required | يحتاج مراجعة | At least one check warned; none failed or could not run. |
| Advisory only | استرشادي فقط | At least one check failed or could not run, or no check ran. |

The grade describes the data path and the checks that ran. It is not a certification of survey, engineering, legal, or safety fitness.

For explicit task requirements, add `--contract contract.json` (MCP: `contract`).
The contract's outcome becomes the report's grade: it is decision-grade only when every
required check on every required output ran and passed with its declared sources and
parameters, and any other failure or warning still counts. `propose --profile NAME`
(MCP: `propose_contract`) drafts such a contract, filling bindings only from explicit
file or STAC metadata and listing what you still need to declare. See
[verification contracts, diagnostics and unsigned evidence bundles](docs/VERIFICATION_CONTRACTS.md).

### Verify a whole pipeline from one project file

Declare what each deliverable is meant to be once, in `terraproof.toml` next to your pipeline, and check
them all with one command, locally or in CI:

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
python -m terraproof verify            # every deliverable; exit 0, 2 or 3 as for check
python -m terraproof verify --plan     # before outputs exist: what each declaration still lacks
```

Each deliverable is graded on its declaration, so a correct one is decision-grade and a wrong one fails
with its finding. Bindings use the same names as `run_checks`, and paths are relative to the file. See
[project verification](docs/PROJECT_VERIFICATION.md) for every field and a GitHub Actions example.

### Verify a spectral index against its source bands

```bash
python -m terraproof check outputs/ndvi.tif --index-formula ndvi --nir inputs/nir.tif --red inputs/red.tif
```

This opt-in check compares every output cell with `(NIR-red)/(NIR+red)`, using each
raster's own scale/offset metadata. Supply single-band rasters on the same grid;
source-band roles and calibration must be declared correctly. Missing source data
and a zero denominator cannot become valid output values. Extra output masking
warns because its QA policy is not verified here. Source files are included in the
evidence report and must be covered when a provenance manifest is supplied.
See [the full contract and limits](docs/INDEX_FORMULA.md).

The same check covers NBR, dNBR (pre minus post), McFeeters NDWI, MNDWI, Gao's NDMI, SAVI
and EVI. Name each source band by its role; a multi-band source also needs its band number:

```bash
python -m terraproof check outputs/evi.tif --index-formula evi --band blue=inputs/bands.tif --band-number blue=1 \
    --band red=inputs/bands.tif --band-number red=2 --band nir=inputs/bands.tif --band-number nir=3
```

### Verify a composite, an accumulation or a trend against its input stack

```bash
python -m terraproof check outputs/storm_total.tif --stack-reduction weighted-sum \
    --stack inputs/rate1.tif --stack-weight 1 --stack inputs/rate2.tif --stack-weight 4.5
```

`--stack-reduction` is `median`, `count`, `weighted-sum` (for example rate x hours),
`mean-power-db` (dB averaged in linear power) or `ols-slope` (against `--stack-weight`
times, with `--stack-min-count`). Every output cell is compared with that reduction of the
ordered layers; a cell without enough valid inputs must be nodata. The check does not
verify how the input layers were made, so pair it with the calibration and QA checks.

### Verify slope and lossless raster delivery

```bash
python -m terraproof check outputs/result.tif --dem inputs/elevation.tif --slope-method central-difference
python -m terraproof check outputs/delivery.tif --compare-to inputs/analysis.tif --raster-identity
```

The explicit slope method checks all required values, flat cells, stencil masks
and nodata edges. Raster identity checks every band's valid samples, complete
validity masks and grid/band metadata against the declared source. Full COG
conformance remains separate from this data comparison and the existing layout
screen. See [supported contracts and limits](docs/RASTER_CONTRACTS.md).
For final calibration/QA audits, `--processing-full-scan` checks every corresponding
band and pixel in bounded windows; see [scope, examples and measured controls](docs/PROCESSING_FULL_SCAN.md).

### Verify bathymetry against reference depths

```bash
python -m terraproof check outputs/depth.tif --bathymetry bathymetry.json --format md
```

The audit checks declared vertical conventions, depth error and coverage by reference depth.
Optional operands check the shallow-water mask, training and holdout overlap, and repeat-run stability.
See the [configuration and evidence contract](docs/BATHYMETRY.md).


---

## Use it from your agent

### MCP server

```bash
python -m terraproof.mcp      # stdio server; needs the `mcp` extra
```

It is read-only and offline, with eight tools: `preflight`, `inspect_dataset`, `run_checks`, `propose_contract`, `verify_project`, `list_skills`, `load_section`, and `find_guidance`. CLI and MCP return the same reports.

### Install into a project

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

`--with-hooks` also writes `.terraproof/verify_hook.py`, which runs `verify` on the project file in the target (for `claude`, as a Stop hook in `.claude/settings.json` that blocks stopping when a deliverable failed or is incomplete, or the file is invalid; review-required does not block). The installer only writes inside `--target`, merges existing configs, and is idempotent. Some hosts need you to approve or trust the project before its MCP server connects (Claude Code shows it as "Pending approval"; Codex and Gemini load project config only in trusted folders). Writing the files does not prove the agent loaded or followed them.

### Route and export with the Node CLI

```bash
npx terraproof route "Design a PostGIS schema for GPS tracks" --collection gis --dry-run
npx terraproof bundle "TASK" --out context.md                       # one reviewable context file
npx terraproof apply "TASK" --target ./demo/.agents/skills --dry-run   # export skill folders
npx terraproof validate
```

`apply` and `bundle --out` overwrite files without asking, so start in a disposable folder. Routing is deterministic keyword and section scoring, not semantic understanding; review the selection before you use it. Details: [`router/README.md`](router/README.md) and [`routing/ROUTER_DESIGN.md`](routing/ROUTER_DESIGN.md).

---

## Skills

| Area | Skills |
|---|---|
| Process | `brainstorming`, `writing-plans`, `systematic-debugging`, `verification` |
| Mapping and GIS | `gdal`, `crs-and-units`, `raster-processing`, `vector-quality`, `geopandas`, `design-postgis-tables`, `geoparquet-validation`, `geospatial-frontend`, `networkx` |
| Remote sensing | `satellite-preprocessing`, `spectral-indices`, `sar-basics`, `time-series-and-change`, `accuracy-assessment`, `geomaster`, `geozarr` |
| Data access | `geospatial-data-discovery`, `stac-and-cloud-access` |
| Analysis and figures | `statistical-analysis`, `scientific-visualization` |

Skills are **unmeasured**: no study has separated their effect from the MCP checks, and in the Phase 5 Claude Code runs no skill file was read. Their content is frozen during Phase 6 (factual fixes only, no new skills) until the skills decision in the [Phase 6 plan](docs/plans/Terraproof_Phase6_PLAN.md).

Each skill lives in `skills/<name>/` with a `SKILL.md`, references, and a `skill.json` routing manifest. Preset collections (`gis`, `remote-sensing`, `data-analysis`, `production`) are in [`routing/collections.json`](routing/collections.json).

---

## Evaluation status

- **Checks:** 33 executable eval tasks with independent oracles pass with 0 false passes. The benchmark runs from a clone; the Python package does not include it. Of 50 seeded wrong outputs, production checks reject 25; the other 25 are caught only by the independent oracle (declared blind spots). Passing the benchmark does not mean the production checks catch every wrong output. See [`evals/README.md`](evals/README.md).
- **Routing:** an independent, frozen 160-item set (v5) passed once in both languages: English recall 0.97 with 3.75 wrong picks per 100, Arabic recall 0.96 with 2.5. Earlier independent sets (v3, v4) failed and stay on record. The v5 set was written by an AI agent, not reviewed by an expert.
- **Agent lift:** in a 54-run Claude Code comparison on 9 tasks, runs with Terraproof passed 27/27 and runs without it 21/27. The pre-specified test is **not significant** (p = 0.125), and five tasks passed either way, so no lift is claimed. The clearest single result is Landsat QA masking (3/3 with, 0/3 without). See [`docs/plans/Terraproof_Phase5_PLAN.md`](docs/plans/Terraproof_Phase5_PLAN.md).
- **Harder cohort:** a one-repeat Claude Code screen passed all six tasks both with and without Terraproof. That small screen shows no observed benefit and is separate from the original nine-task study. API pilots are exploratory and do not establish lift.
- **Real data (Phase 8):** on 34 sealed cases built from public Sentinel-2, Copernicus DEM, 3DEP and Natural Earth data, declared checks caught 7 of 7 covered wrong outputs with no false assurance and no false alarm. 20 of the 34 deliverables (validity masks, slope in percent, JSON reports) are forms no check covers yet. Contracts proposed from metadata alone did not meet acceptance. In a 10-run agent measurement, the agent rarely declared a goal, and the `s2-l2a` preset certified two wrong decodes; that preset now requires `--decode-offset`. See [`docs/plans/Terraproof_Phase8_PLAN.md`](docs/plans/Terraproof_Phase8_PLAN.md).
- **Real deliverables (Phase 9):** validity masks, slopes in percent and JSON summaries are now checkable. On 36 fresh sealed real-data cases, 33 deliverables got a declared requirement, and declared checks caught 12 of 15 wrong outputs with no false assurance or false alarm. In a 10-run agent measurement, 8 runs declared their goal (every offered `next_step` was followed), all 10 deliverables were correct, and no wrong output was certified. There was no comparison run, so no lift is claimed.
- **QA masks and reprojected slopes (Phase 10):** a declared validity mask is checked against the QA layer's own no-data, a slope on another grid than its DEM is checked after resampling (in ground metres on projections such as Web Mercator), and every number of a JSON report can be declared. A first measurement certified one wrong Web Mercator slope, and that was fixed. On 45 fresh sealed real-data cases, declared checks then caught every wrong mask (5 of 5) and 5 of 6 wrong reprojected slopes, verified all 6 correct ones, and certified no wrong output. Multi-value reports did not meet their bar: 4 of 6 wrong reports failed, and the other two held only numbers the check cannot express (NDVI, joint band selections), so they were not certified either. No agent run was measured for this release.
- **New screens and bathymetry (Phase 12):** four sealed real-data sets from independent authors measured the checks added after 0.12.0, each set fixing what the previous one found. On the last (62 cases), no wrong output was certified, and CRS area of use, topology, spatial leakage, mass conservation, SAR orbit and Sentinel-2 baseline each caught every wrong case and accepted every correct one. Bathymetry caught every wrong map but rejected 5 of 6 correct ones, so it stays experimental. See [`docs/plans/Terraproof_Phase12_PLAN.md`](docs/plans/Terraproof_Phase12_PLAN.md).
- **Sentinel-2 (Phases 13–16):**
  - **Data checks:** on 45 fresh sealed cases from real public Sentinel-2 Items, no wrong output passed, and every family met its 80 % bar.
  - **Earth Search v1 Items users reported:** the offset check never passed a wrong decode. It answered for 15 of 24 offset-removed scenes.
  - **NDVI on Planetary Computer and Earth Search c1:** with `--stac-item`, `rs.index_formula` answered all 40 real scenes drawn by seed. 0 wrong NDVIs passed and 0 correct ones failed. Without the Item, NDVI on raw Planetary Computer DN still passes.
- **Landsat Collection 2 Level-2 (Phase 17):** with `--stac-item`, `rs.index_formula` answered all 40 real Planetary Computer Landsat 8/9 scenes drawn by seed. 0 raw-DN NDVIs passed and 0 correct ones failed. Without the Item, NDVI on raw Landsat DN still passes.
- **Swapped latitude/longitude (Phase 18):** with `--aoi`, `crs.area_of_use` named the swap in 39 of 40 seed-drawn countries' point layers, and flagged 0 of 40 correct layers.
- **Undeclared fill (Phase 19):** on real files from 24 Planetary Computer collections with the nodata tag removed, `raster.nodata_declared` named 8 of 9 conventional fill values, below its registered 90 % bar. It raised 0 false alarms on 30 declared or fill-free windows. Fill close to the data and fill values not on its list are not named.
  - **Lint rules `TP006`/`TP007`:** on 80 fresh public projects, 80 % of decided flags were real, but they found only 3 of 16 consequential errors. They are narrow, and silence is not a clean bill.
  - See [Sentinel-2 checks](docs/SENTINEL2_CHECKS.md) and [Earth Search v1 offset state](docs/SENTINEL2_OFFSET_STATE.md).
- **Real hosts:** tool use through MCP has been verified with Codex, Claude Code, Antigravity (Gemini) and OpenCode (Phase 8 P4, ten runs with real tool calls). Cursor and Copilot are unit-tested against their documented layouts only.

---

## Repository

| Path | Contents |
|---|---|
| `skills/` | The 24 skills |
| `routing/` | Generated skill registry, check catalog, rules, and collections |
| `router/` | TypeScript router and CLI (the npm package) |
| `src/terraproof/` | Python package: inspectors, checks, reports, router, MCP server, installers, evals |
| `evals/` | Eval task specs and routing sets |
| `tests/` | Router, Python, package, and release-validation tests |
| `instructions/` | Universal engineering rules shipped with the skills |
| `docs/` | [Release checklist](docs/RELEASE_CHECKLIST.md) and [design plans](docs/plans/) |
| `sources/`, `third_party/` | Upstream attribution and licenses |

To contribute, see [`CONTRIBUTING.md`](CONTRIBUTING.md). Changes are listed in [`CHANGELOG.md`](CHANGELOG.md).

## License

[MIT](LICENSE). Vendored and adapted components keep their upstream licenses (MIT, Apache-2.0, 3-clause BSD), documented in `third_party/` and [`sources/SOURCES.md`](sources/SOURCES.md).

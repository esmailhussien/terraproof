# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

## [0.18.1] — 2026-12-16

Security and trust-boundary patch release hardening the custom check plugin API introduced in `v0.18.0`, and fixing six small documentation and CI-action issues identified in an independent review. No new features and no new measurement.

- **Plugin execution is now opt-in only (closed by default in MCP, hooks, `--plan`, and `terraproof.toml`):**
  - `terraproof.toml` / `terraproof.json` `plugins = [...]` are refused by default unless the operator passes `--trust-project-plugins` (or `TERRAPROOF_TRUST_PROJECT_PLUGINS=1`), and are **never** executed during `verify --plan`, MCP `verify_project`, or `.terraproof/verify_hook.py` Stop hooks.
  - Installed `terraproof.checks` entry points and `TERRAPROOF_PLUGINS` no longer auto-load unless the operator explicitly opts in with `TERRAPROOF_ENABLE_PLUGINS=1` (`TERRAPROOF_DISABLE_PLUGINS=1` always overrides and disables auto-discovery).
- **Plugin provenance and qualified grades:**
  - Any report or evidence bundle that includes a custom check now sets `custom_checks_used: true`, records `verification.trust_scope: "custom-plugins"`, logs each plugin's `id`, `source`, `version`/`package`, and file `sha256` under `report.plugins`, binds local plugin `.py` files into portable `terraproof.evidence-bundle/2` bundles (rejecting tampering with plugin code or stripped provenance), and qualifies the rendered grade as `Decision-grade (with custom checks)` (`جاهز للقرار (بفحوصات مخصصة)`).
- **CI action, pre-commit, and documentation accuracy:**
  - Updated `SECURITY.md` (`0.18.x` + exact plugin execution boundaries), `docs/CUSTOM_CHECKS_AND_PLUGINS.md`, and `README.md` (pinned `@v0.18.1` action/pre-commit examples, current version status, and precise "0 false assurances on final measured sets after recorded fixes" wording).
  - Hardened `action.yml` (default `terraproof-version: "0.18.1"`, accurate `report-out` description, explicit errors when an unsupported `format` is requested in `verify` or `lint` modes instead of silent conversion).
  - Narrowed `.pre-commit-hooks.yaml` `terraproof-eudr` from all `\.geojson$` files to `(^|/)eudr[^/]*\.(geo)?json$` so unrelated GeoJSON files are not failed.

## [0.18.0] — 2026-12-16

Minor release adding portable evidence bundles, a custom check plugin API on a unified parameter registry, deterministic SARIF 2.1.0 output for GitHub Code Scanning, a composite GitHub Action, and pre-commit hooks (#57 merge `a0f2b43`, #58 merge `0250273`, #59 merge `63036a9`). No new measurement.

- Added deterministic SARIF 2.1.0 output (`--format sarif`) for `lint`, `check`, `audit`, and `preflight` (`src/terraproof/evidence/sarif.py`), expanding embedded `audit` Python lint findings into line-level `TP00x` alerts with repo-relative POSIX URIs and stable fingerprints, and wired `format: sarif` into `action.yml` for GitHub Code Scanning (`github/codeql-action/upload-sarif`). Added `pip` and `npm` caching to `.github/workflows/ci.yml`.
- Unified the verification check and parameter registry (`src/terraproof/checks/registry.py`) so `run_checks`, verification contracts, `terraproof.toml` project files, CLI flags, and MCP `run_checks` derive from one synchronized parameter surface (enforced in CI by `test_parameter_surfaces_stay_synchronized`).
- Added a custom check plugin API (`CheckSpec`, `@check_plugin`, `register_check`, `terraproof.checks` Python `entry_points`, `TERRAPROOF_PLUGINS`, and `TERRAPROOF_DISABLE_PLUGINS=1`), CLI `--plugin MODULE` / `--param KEY=VALUE` and `terraproof checks` catalog command, top-level `plugins = [...]` support in `terraproof.toml`, MCP `plugin_params`, and portable `evidence-bundle/2` content-binding for plugin `file_parameters`. Documented in [docs/CUSTOM_CHECKS_AND_PLUGINS.md](docs/CUSTOM_CHECKS_AND_PLUGINS.md).
- Added portable evidence bundles (`terraproof.evidence-bundle/2`, `path_mode: "relative"`) via `terraproof evidence write --portable` / `build_bundle(..., portable=True)` and relocatable verification via `terraproof evidence verify --root DIR` / `verify_bundle(..., root=DIR)`. Portable bundles store POSIX relative paths with zero host root leakage and reject path traversal, absolute paths, and symlinks; existing `evidence-bundle/1` bundles remain supported.
- Added a cross-platform composite GitHub Action (`action.yml`) supporting `audit`, `verify`, `check`, `eudr`, and `lint` modes with `fail-on` thresholds and safe env-based argument handling, plus `.pre-commit-hooks.yaml` (`terraproof-lint`, `terraproof-eudr`, `terraproof-verify`).

## [0.17.1] — 2026-12-16

Patch release shipping post-0.17.0 EUDR/AOI and Python 3.10 TOML fixes alongside verification-first documentation and repository governance (#55, merge `b2907a7`). No new measurement.

- The `eudr` profile no longer ignores `--aoi` or `--check-area-of-use`: a submission the geolocation screen does not fail is also checked by `crs.area_of_use` (without running generic vector geometry checks that would warn on valid mixed point-and-polygon or clockwise EUDR files, and without running `eudr.geolocation` twice).
- Added `tomli>=2` conditional dependency on Python `< 3.11` so `terraproof.toml` project files and TOML validation run on Python 3.10 as well as 3.11–3.13.
- Reframed `README.md` and package metadata around deterministic verification and evidence grading (`pip install terraproof` first), added a dedicated [EUDR geolocation screening guide](docs/EUDR_SCREENING.md), and moved the full measurement log to [docs/EVALUATION_STATUS.md](docs/EVALUATION_STATUS.md) (including the v0.17.0 Egypt AOI polygon replay note).
- Added `SECURITY.md` (with private GitHub Security Advisories channel), `CITATION.cff`, and `CODE_OF_CONDUCT.md`; removed dangling `$schema` references from `routing/*.json`; updated `routing/ROUTER_DESIGN.md`; documented upstream T2 Census drift in `evals/verification-heldout-t2/README.md`; and expanded `.github/workflows/ci.yml` to cover Python 3.10, 3.12, and macOS core tests.

## [0.17.0] — 2026-12-10

Corrections from an audit of v0.16.0, with fixes from an independent review of those corrections. No new measurement; the frozen Phase 18 material is unchanged (41 of 41 swaps named, 0 false) and 47 of 48 Phase 19 files are unchanged (the 3DEP 255 case now warns instead of failing). Details: [audit fixes plan](docs/plans/Terraproof_V016_AUDIT_FIXES.md).

- Default checks flag impossible geographic bounds, warn about Web Mercator measurement distortion and ambiguous unsigned raster extrema, and compare delivered attributes with declared units such as `area_m2`.
- Geographic point checks compare both axis orders to an available AOI polygon. Shapefiles with non-ASCII attributes and no code page warn.
- Unmasked conventional fill is screened even with a conflicting nodata tag. Identified integer Sentinel-2 L2A and Landsat Collection 2 Level-2 bands treat DN 0 as fill. Spectral-index comparisons on uncalibrated integer bands require review when the output matches a published Sentinel-2 or Landsat decode; other mismatches fail.
- Declared validity masks can use `--reference-input` to check the full grid and pixel-level validity.
- Added the `eudr` geolocation import profile, lint rule `TP008` for authority-order WGS 84 geometry callbacks, and the Python CLI `--version` flag.
- Saved project reports include declaration failures. `check`, `audit`, `preflight` and `verify --reports` protect input files and reject colliding report destinations. Project JSON requires unique field names, and proposed bindings preserve explicit zeros.
- Summaries exclude masked-out cells and require finite comparisons. Per-feature measurements with incomplete coverage require review.
- Unit-named measurement fields are checked by default only on polygons (area) and lines (length), allow the rounding of the written value, and stay silent when they cannot be checked. Local CRSs no longer stop or fail a plain check. QA-derived masks are not held to the reference's data support. The EUDR profile accepts dropped trailing zeros, a byte-order mark and ring heights.

## [0.16.0] — 2026-12-04

Phase 18: points with latitude written as x are named as swapped when checked against an AOI. Phase 19: fill values a raster holds but does not declare as nodata are named.

- **Measured (Phase 19):** `raster.nodata_declared` on windows of real files from 24 Planetary Computer collections, each declaring a non-zero fill in its own nodata tag.
  - With the tag removed, 8 of 9 conventional fills fail with the value, count and mean with and without it. Before, all 9 only warned.
  - 0 false alarms: 18 of 18 declared windows pass, and 12 of 12 fill-free windows warn.
  - The registered bar was 90 %, and 8 of 9 missed it. The miss is NOAA OISST's -999, which sits 180 below its data, closer than the data's range. Fill values not on the list (-1, 9999, 15 and others) are not named, 9 of 9. The table is in [Opt-in screens](docs/FRONTIER_CHECKS_AND_AUDIT.md#undeclared-fill-values).
- **Undeclared fill in `raster.nodata_declared`:** a band without nodata is now read in full. A conventional fill value lying beyond all the band's other values by at least their range fails, with `undeclared_fill` in the evidence. Conventional fills are the dtype's extremes, ±3.40282e+38, -999, -9999, -99999, -999999, -32767 and -32768. Integer bands are compared in their own dtype, so 64-bit extremes are exact. Bands that declare nodata are not read, and their verdicts are unchanged. An unsigned integer band of two values only (a 0/255 or 0/65535 mask) is not judged, and neither are colour (RGB), palette or alpha bands, where 255 is white, a class code or opacity: such files keep the plain warning. Only gray or undefined bands are read. The message gives the fill value exactly, and the evidence carries it as text too (`value_text`), since JSON readers that hold numbers as doubles round 64-bit integers. A single-band file is told to declare it with `gdal_edit.py -a_nodata VALUE`. A multi-band file is told to mask the fill instead, because a GeoTIFF nodata value applies to every band and could hide valid cells of that value elsewhere. The Arabic report gives the same advice. Both were found by independent reviews after the run, and the 48 measured files are unchanged by it. Arabic reports translate the failure with its numbers.

- **Measured (Phase 18):** `crs.area_of_use` with `--aoi` on Natural Earth populated places of 40 seed-drawn countries, each against its own polygon, as delivered and with x and y exchanged.
  - 39 of 40 swapped layers fail with the swap named; before, 37 failed without naming it and 3 passed. 0 of 40 correct layers fail.
  - The miss is Egypt, near latitude = longitude, where 61.9 % of the swapped places still fall inside its box. The table is in [Opt-in screens](docs/FRONTIER_CHECKS_AND_AUDIT.md#swapped-latitude-and-longitude).
- **Swapped axes in `crs.area_of_use`:** for a point layer in a geographic CRS with `--aoi`, the check counts coordinates inside the AOI box as read and with latitude and longitude exchanged. It fails as swapped when at least 90 % land inside only when exchanged and at most 50 % do as read. The evidence carries `swapped_axes_suspected`, `aoi_coordinate_share` and `swapped_aoi_coordinate_share`. Both readings are transformed from the layer's CRS to WGS 84 before they meet the AOI box. Lines and polygons are not judged, since only point layers were measured. Without `--aoi` nothing changes.
- **Unmasked fill messages name the cause:**
  - `rs.scale_applied_once` no longer calls a Landsat DN 0 fill pixel "Sentinel-2".
  - When every compared cell matches but fill cells still hold values, `rs.index_formula` now names each cause with its count: values where a source is nodata (they must be nodata), NaN on such cells without NaN declared as nodata, or NaN where every source is valid (a value missing from the output). The BOA offset diagnosis runs only when compared cells disagree. This replaces the generic "disagrees … or contains unmasked values" message.
  - Verdicts are unchanged. A probe on one Landsat scene is recorded in [Sentinel-2 checks](docs/SENTINEL2_CHECKS.md#landsat-collection-2-level-2-landsat-c2-l2).
- **`rs.baseline_consistency` no longer fails consistent Earth Search items:**
  - Earth Search v1 Items declare AOT and WVP at scale 0.001 with offset 0, beside reflectance at scale 0.0001 with offset −0.1. The check read every scaled asset as reflectance, so it called each Item "mixed" and failed any set of them.
  - Seen on two real items of one tile and baseline 05.10 (`S2B_35RQQ_20240714_0_L2A`, `S2B_35RQQ_20240704_0_L2A`), which failed before and now pass.
  - Only bands at the L2A reflectance scale 0.0001 are read now, including a scale stored as float32 (1.0000000475e-4). Reflectance bands that disagree within an Item still fail.
  - Messages name each side by its stored offset: "stored offset 0 (before baseline 04.00, or removed by the catalog)" or "stored offset -0.1 (baseline 04.00 or later)". Before, Earth Search 05.10 items were reported as "pre-04.00". Evidence keys (`regime`, `regimes`) and `--baseline-rule` values are unchanged.
  - `--baseline-rule 04.00-or-later` and `before-04.00` place each Item by its stated `s2:processing_baseline`, or by its stored offset when it states none (evidence `side`). Earth Search 05.10 Items, served with the offset removed, now satisfy `04.00-or-later`. A declared side still fails when the Items' stored offsets differ, even beside an Item whose side is unknown. A stored offset of 0 without a stated baseline places an Item on neither side (a catalog may have removed it), so such an Item gives `not-run`.
- **Tests without the `mcp` extra:** `pip install -e ".[dev]"` alone now runs the whole Python suite. The tests that need the MCP server skip without it, and four test files no longer import it at load.
- **Arabic summaries for `rs.baseline_consistency`** name the stored offset, as the English messages do.

## [0.15.0] — 2026-12-02

Phase 17: the NDVI check no longer certifies NDVI computed on raw Landsat Collection 2 Level-2 DN when given the scene's STAC Item.

- **Measured (Phase 17):** `rs.index_formula` with `--stac-item` on 40 real Planetary Computer `landsat-c2-l2` T1 scenes drawn by seed (20 Landsat 8, 20 Landsat 9). Each scene had a correct NDVI (scale/offset from USGS's own MTL) and one on raw DN.
  - Answered all 40: 0 raw-DN NDVIs passed and 0 correct ones failed. Every failure named its cause.
  - Without `--stac-item`, all 40 raw-DN NDVIs still pass. This limit is documented in [Sentinel-2 checks](docs/SENTINEL2_CHECKS.md).
- **Landsat Collection 2 Level-2 in `rs.index_formula`:**
  - **Recognising the Item:** from metadata only, i.e. `collection == "landsat-c2-l2"` or a USGS Level-2 product ID.
  - **Default assets:** roles map to the Item's assets by default (`nir` → `nir08`, `swir1` → `swir16`, `swir2` → `swir22`, …). `--band-asset` overrides them.
  - **Decode:** each surface-reflectance band is decoded with its own `raster:bands` scale/offset. Before, the thermal and QA assets made the Item `not-run`.
  - **Messages:** a raw-DN failure on a non-Sentinel-2 Item names the missing scale/offset instead of a Sentinel-2 "BOA offset". Sentinel-2 messages are unchanged.

## [0.14.0] — 2026-12-02

Phases 13–16: Sentinel-2 data checks and lint rules, measured on real public code and data, plus a measured answer to the Earth Search v1 offset question. The NDVI check no longer certifies NDVI computed on Planetary Computer DN that still carry the offset.

- **Measured (Phase 16):** `rs.index_formula` with `--stac-item` on 40 real scenes drawn by seed. Each scene had a correct NDVI (offset from ESA's own metadata) and one with the opposite offset mistake.
  - Answered all 40: 0 wrong NDVIs passed and 0 correct ones failed.
  - Planetary Computer: 24 of 24 at baseline ≥ 04.00 and 8 of 8 before. Every failure named its cause.
  - Earth Search c1: 8 of 8.
  - Without `--stac-item`, all 24 raw-DN NDVIs on Planetary Computer ≥ 04.00 still pass. This limit is documented in [Sentinel-2 checks](docs/SENTINEL2_CHECKS.md).

- **Measured (Phase 13c):** the data checks on 45 sealed cases from real public Sentinel-2 Items. No wrong output passed, and every family caught ≥ 80 % of its wrong cases and accepted ≥ 80 % of its correct ones.
- **Measured (Phase 13d):** `TP006`/`TP007` on 80 fresh public projects that name their catalogue.
  - Precision: 4 of 5 decided flags were real (80 %).
  - Recall: 3 of the 16 consequential errors the reviewer found (19 %).
  - So the rules ship as narrow, high-precision rules, with no recall claim.
- **Measured (Phase 15):** on Earth Search v1 Items users reported, the processing baseline, not `earthsearch:boa_offset_applied`, predicted whether the offset is in the pixels.
  - Baseline 05.xx: offset removed in 24 of 24, even with the flag `false`.
  - Baseline 04.00: offset present.
  - The offset check never passed a wrong decode and answered for 15 of 24 offset-removed scenes.
  - See [Earth Search v1 offset state](docs/SENTINEL2_OFFSET_STATE.md).
- **Working method:** `AGENTS.md` rules 18–22. Work starts from a documented problem and gets one registered measurement, then ships its truth.

### Sentinel-2 data checks and high-precision lint rules

- **STAC-driven Sentinel-2 reflectance verification (`rs.scale_applied_once`).** Added `--stac-item`
  and `--stac-asset` (matching `stac_item` / `stac_asset` in MCP `run_checks`, contracts, and
  `terraproof.toml`) so reflectance calibration resolves scale, baseline-04.00 / catalog BOA offset
  (`earthsearch:boa_offset_applied`, `s2:processing_baseline`, STAC 1.0 `raster:bands` and STAC 1.1
  `bands`, `collection`), and DN `0` nodata strictly from real metadata — never from acquisition
  dates. For real Earth Search v1 items carrying `earthsearch:boa_offset_applied: true` alongside a
  stale `raster:bands.offset: -0.1` (baseline `>= 04.00`), the documented `boa_offset_applied: true`
  flag is authoritative (expected offset `0.0`); valid non-zero DN pixels are inspected strictly to
  confirm removal (`>= 1%` `< 500`, never to invert on bright desert scenes) and record
  `dn_below_500_fraction`, `dn_below_1000_fraction`, and `dn_median` in `evidence`. Missing or
  genuinely conflicting metadata returns `not-run` (never `pass`). Sentinel-2 DN `0` pixels must
  remain nodata in delivered outputs even when the raw GeoTIFF header omits `nodata=0`.
- **STAC-driven Sentinel-2 spectral index verification (`rs.index_formula`).**
  - **Decode:** with `--stac-item`, integer Sentinel-2 L2A DN sources whose GeoTIFF header declares scale `1` / offset `0` are decoded with the same STAC resolver as `rs.scale_applied_once`, never from dates. Float sources are taken as delivered.
  - **Assets:** roles map to the Item's assets by default (`red` → `B04`/`red`, `nir` → `B08`/`nir`, …). `--band-asset ROLE=ASSET` (`band_assets` in MCP, contracts and `terraproof.toml`) picks another asset.
  - **No guessing:** an unresolvable Item or asset gives `not-run`.
  - **Diagnosis:** a `fail` that matches the index on raw DN, or on DN − 1000 for a scene without the offset, says so (`matches_raw_dn_index` / `matches_offset_subtracted_index`).
  - **Without `--stac-item`:** sources with header 1/0 record `source_decode_verified: false`, and the message no longer says "calibrated".
  - **Other check:** `rs.scale_applied_once` is no longer emitted when `--stac-item` comes only with an index request.
- **Cross-catalog baseline consistency (`rs.baseline_consistency`).** Respects
  `earthsearch:boa_offset_applied` and flags conflicting baseline/offset metadata as `not-run`.
- **SCL class mask verification (`rs.cloud_mask_applied`).** `--qa-kind s2-scl` now supports
  declared `--qa-keep-code` lists with `--qa-source` (ignoring Sentinel-2 source DN `0` gaps) in a
  bounded full-grid scan, reporting per-class counts (`unmasked_by_code`, `over_masked_by_code`)
  with ESA SCL class names when rejected classes survive or valid classes are wrongly masked.
- **High-precision Sentinel-2 static lint rules (`TP006`, `TP007`).** `TP006` flags Sentinel-2
  baseline-04.00 BOA offset mismatches only when the catalog is explicitly identified.
  - Earth Search v1 `sentinel-2-l2a`: a double offset from subtracting it, from metadata offsets, or from `stackstac`'s default rescale. Silent for fixed pre-2022-01-25 searches.
  - Planetary Computer post-04.00: an omitted offset in scaling or in normalized indices on raw DN.
  - Silent when ambiguous.
  - Earth Search v1 Items whose `boa_offset_applied` is `false` or missing are decided from the pixels (`not-run` when the pixels cannot tell).
  - One unparseable file no longer aborts `lint`. It is listed in `files_skipped`. `TP007` flags `mean`/`sum` on Sentinel-2 reflectance bands read in the same file or
  notebook without DN `0` / nodata masking.
- **`TP003` moved to opt-in (`--include-rule TP003`).** Removed `TP003` (`set_crs(..., allow_override=True)`)
  from the default lint rule set after Phase 13 found 4/4 flags in real public code were intentional
  CRS label repairs (0% precision); even when opted in, deliberate repairs (followed by `to_crs()`
  or accompanied by bounds/±180 checks) are suppressed.
- **Jupyter notebook (`.ipynb`) linting and held-out fetch skip.** `terraproof lint` scans `.ipynb`
  code cells in order with `cell N, line M` locations and records unparseable cells in `cells_skipped`.
  Documented in [`docs/SENTINEL2_CHECKS.md`](docs/SENTINEL2_CHECKS.md).

## [0.13.0] — 2026-11-30

Phase 11 and 12: project files, scientific workflows, bathymetry and new opt-in screens, measured on sealed real data.

- **Project verification.** `terraproof verify` checks every deliverable a project file declares; a declaration its own sources' metadata contradicts fails (MCP `verify_project`).
- **New checks.** Bathymetry against held-out soundings, Web Mercator rejection for metric operations, `crs.area_of_use`, `geometry.duplicates`/`overlaps`, `geoai.spatial_leakage`, `raster.mass_conservation`, `sar.orbit_consistency` and `rs.baseline_consistency`; `audit`, `lint`, `demo`, HTML reports and an opt-in verification hook.
- **Measured (Phase 12).** Four sealed real-data sets from independent authors. The last (T3, 62 cases) had no false assurance, and 6 of 8 families met their bars: CRS area of use, topology, spatial leakage, mass conservation, SAR orbit and Sentinel-2 baseline.
- **Experimental.** Bathymetry caught every wrong map in T3 but rejected 5 of 6 correct ones (bilinear sampling and depth-limited coverage have no binding yet): trust its failures, review its rejections. Web Mercator values reported from a zipped source cannot be declared. The Landsat scientific workflow is numerical acceptance only; human scientific suitability and absolute accuracy are not established.
- **No agent run** was measured for this release; Phase 11's agent trials did not meet their value bar.

Details are in [the Phase 12 plan](docs/plans/Terraproof_Phase12_PLAN.md).

Released 2026-11-30: tag `v0.13.0` on merge `6b0ee91`; PyPI wheel `f287f0f1…`, sdist `e3a7272a…`; npm shasum `e25b6dd3…`.

### Fixes from the sealed Phase 12 measurement

- `crs.area_of_use` reads a vector layer's points and vertices in chunks and fails when any lies at
  Null Island (0, 0) in WGS 84, with the count and share, unless the AOI contains (0, 0). Before, a
  layer with most points at (0, 0) passed when its other points kept the bounds inside the AOI.
  Rasters keep the bounds rule.
- `crs.area_of_use` passes a transverse Mercator CRS (UTM, national grids) up to 3 degrees of
  longitude past its area of use, with the overflow in the evidence. Such data warned or failed before.
- `sar.orbit_consistency` takes `orbit_direction` (`--orbit-direction ascending|descending`) and
  `relative_orbit` (`--relative-orbit N|any`); `rs.baseline_consistency` takes `baseline_rule`
  (`--baseline-rule same-side|04.00-or-later|before-04.00`). Each enables its check. Without them the
  rules are unchanged.
- `crs.metric_operation` takes `metric_basis` (`--metric-basis planar|geodesic`). With `geodesic`, any
  CRS with an ellipsoid passes, Web Mercator included; the measured values are not checked.
- Bathymetry: `bathymetry.holdout_independence` fails on reference points that duplicate training
  points (within 0.01 m, same value; optional `training.field`) or on shared groups. Cells shared alone
  are reported and no longer fail. `reference.vertical.output_datum_above_reference_m` declares the
  offset between two datums, which then pass with the transform in the evidence. Optional
  `max_abs_error_m`, `max_error_depth_fraction` and `min_within_fraction` limits report and judge the
  share of matched cells within a + b x depth, overall and by depth band.
- Bathymetry: `bathymetry.reference_agreement` reports `median_error_m` (prediction minus reference),
  as `bathymetry.coverage` does by depth band, and an optional `limits.max_abs_median_error_m` fails the check when the
  absolute median exceeds it. Before, a map off by a constant (a wrong vertical datum) passed when
  a + b x depth was wider than the offset. Without the limit the outcome is unchanged; the Markdown
  depth-band table gains a median column.
- `raster.mass_conservation` takes several sources: `mass_source` is one path or a list, and
  `--mass-source` repeats. A monthly total delivered from daily rasters is compared with the sum of
  their totals (`summed-sources-total`), with each source's total in `source_totals`; a source that
  cannot be summed makes the check not-run and is named. One source is checked, bound and reported
  as before.
- The new bindings work in `check`, `propose`, MCP `run_checks`, contracts and project files.

### Native Landsat scientific workflow core

- Add `terraproof workflow` and an importable core for native Landsat 8/9 Collection 2 Level-2 surface temperature: intent, native QA/uncertainty preflight, explicit approval, windowed processing, source-relative verification, map/report output and one bounded regeneration preserving prior evidence.
- Require full AOI acquisition by default, using QA nonfill support rather than raster bounds. Apply minimum usable/acquired coverage before approval with or without an optional uncertainty cutoff; partial delivery requires an explicit intent choice.
- Report uncertainty by default without automatic exclusion. An explicit maximum enters the reviewed digest and separates known-above-limit and missing-uncertainty exclusions.
- Add optional bounded Planetary Computer discovery and explicit native acquisition. It produces an unapproved local workflow, with no automatic source fallback, QA relaxation or model API.
- Record separate AI-context acceptance on three new scenes/five variants, with two numerically verified outputs and three correct preapproval refusals. Archive the criteria, checkers, evidence and correction history outside product distributions. This is bounded engineering evidence; field accuracy and human scientific suitability are not established. See [the acceptance report](docs/SCIENTIFIC_WORKFLOW_INDEPENDENT_ACCEPTANCE_2026-11-03.md).

### Project verification

- `terraproof verify` checks every deliverable a project file (`terraproof.toml`, or
  `terraproof.json`) declares, in one run.
  - **Each deliverable** names its outputs, its goal profiles or check ids, and its bindings, under
    the names `run_checks` uses. Paths are relative to the file.
  - **The result** is graded on that declaration as its contract, with one exit code for CI: the
    worst deliverable's.
  - **`--plan`** runs nothing and lists what each declaration still lacks, so the file can be
    written before outputs exist. Before the file exists, it returns the guide to writing one:
    each goal with its checks and required bindings, every binding's meaning, and a template.
  - **Other options:** `--only` (one deliverable), `--format json`, and `--reports DIR` (full
    reports).
- **A declaration its own sources contradict fails.**
  - `verify` and `--plan` compare declared bindings with explicit metadata: a DEM's vertical unit, the decode scale and offset, vertical source units, and support fills.
  - The metadata is read from the source file, and from local STAC Items whose asset `href` points at it.
  - A contradiction is a `project.declaration` failure. A check alone would agree with a declaration that repeats the output's mistake.
- **Hints:** the plan and `verify` name a declared source whose metadata states a scale or offset that no declared check applies. This is advisory and never changes a status.
- Without a source, `check` / `run_checks` returns `next_step.derivation_checked = false`. This makes clear that passing form checks did not verify how the output was derived.
- `propose` / `propose_contract` also read a fill from a STAC asset's `classification:classes` entry marked `nodata`.
- New MCP tool `verify_project` (eight tools), matching `verify`. The server instructions ask agents to
  write the project file before producing deliverables.
- See [project verification](docs/PROJECT_VERIFICATION.md).

### Opt-in screens, `audit`, `lint`, and HTML reports

- **Web Mercator fails metric operations.** `crs.metric_operation` and `preflight.metric_crs` now fail
  EPSG:3857 (and other Pseudo-Mercator CRSs) for distance, area, length and buffer operations, which they
  passed before as a projected metre CRS. The evidence gives the distance and area error at the data's
  latitude. `terrain.slope_consistent` keeps measuring a Web Mercator slope in resampled ground metres.
- **New opt-in checks**, each enabled by its own argument on `check`, MCP `run_checks`, contracts and
  project files: `crs.area_of_use` (`check_area_of_use`, `aoi`), `geometry.duplicates` and
  `geometry.overlaps` (`topology`), `raster.mass_conservation` (`mass_source`, `mass_rtol`),
  `sar.orbit_consistency` (`check_orbit`), `rs.baseline_consistency` (`check_baseline`, read from stated
  baselines or band offsets, never from dates) and `geoai.spatial_leakage` (`train_split`, `test_split`,
  `leakage_buffer_m`). A contract that requires one without its argument is incomplete.
- **`audit`** finds the datasets and Python scripts under some paths and runs the checks that need no
  declaration, file by file; files are compared only when they say they belong together (Sentinel-2 or
  SAR Item sets, `train`/`test` vector pairs). Its report is never decision-grade.
- **`lint`** scans Python scripts with `ast`, never running them, for five heuristic rules (`TP001`-`TP005`).
- **`--format html`** on `check`, `preflight` and `audit`: one self-contained offline file in English or
  Arabic (right-to-left). Arabic Markdown and HTML reports now translate check messages with their numbers.
- **`inspect --layer`** (MCP `inspect_dataset` `layer`) selects a GeoPackage layer; vector inspection lists
  `layers` and reads features in chunks.
- **`install --with-hooks`** writes `.terraproof/verify_hook.py`, which runs `verify` on the project file;
  for Claude Code it is a Stop hook that blocks stopping (exit 2) when verify reports a failed, incomplete or
  missing deliverable or an invalid project file, lets review-required through with its summary, and never
  blocks twice in a row (`stop_hook_active`).
- **`demo`** writes a small synthetic workspace of deliberate mistakes, audits it and saves the reports.
- See [opt-in screens, `audit`, `lint` and HTML reports](docs/FRONTIER_CHECKS_AND_AUDIT.md) and the CI
  template [`docs/ci-audit-workflow.yml`](docs/ci-audit-workflow.yml).

## [0.12.0] — 2026-11-02

Released 2026-11-02: merge `0467d44` (#44), tag `v0.12.0`, PyPI through `publish-python.yml`,
npm `terraproof@0.12.0` (shasum `3375dc18…`), and GitHub release *Terraproof v0.12.0*.

Phase 10: QA masks, reprojected slopes and multi-value reports.

- **First measurement (S4.1).** On 42 sealed real-data cases (S0), it certified one wrong Web Mercator slope and met no direction's acceptance. The gaps it found were fixed.
- **Second measurement (S5).** On 45 fresh sealed cases (S0b), the declared checks:
  - caught all 5 wrong masks, with 3 of 5 correct masks `decision-grade`;
  - caught 5 of 6 wrong reprojected slopes and verified all 6 correct ones;
  - certified no wrong output in any configuration, with no false alarm.
- **Reports did not meet their bar.** 4 of 6 wrong reports failed. The other two hold only numbers the check cannot express (NDVI, a selection joint across bands, a decode), so they stayed `advisory-only`.
- **Known misses that warn rather than fail:**
  - horizontal spacing read as feet;
  - degrees and percent confused on a same-grid slope.
- **No agent run** was measured for this release.

Details are in [the Phase 10 plan](docs/plans/Terraproof_Phase10_PLAN.md).

### Masks, reprojected slopes and multi-value reports (Phase 10 S1-S3)

- A declared validity mask now fails `rs.cloud_mask_applied` where it marks a cell valid that the QA
  records as no observation (the QA file's nodata under any QA kind, SCL class 0, the QA_PIXEL fill
  bit), instead of leaving it unverifiable. Data outputs are unchanged.
- `terrain.slope_consistent` compares a slope on another grid than its DEM after resampling instead of
  returning `not-run` (`comparison: resampled`). It passes only when a common way of making it (slope
  then warp or warp then slope; nearest, bilinear, cubic or average; central differences or Horn)
  reproduces it cell by cell. It fails when one reproduces a named mistake (now including degrees and
  percent confused), or for a gross mistake outside the area-mean envelope correct resampling stays
  inside; otherwise it warns. On synthetic terrain (1,536 correct and 3,456 wrong slopes, set before
  any held-out case was read), no correct slope failed and no wrong slope passed.
- Slopes on projected grids whose scale factor strays more than 1% from 1 (Web Mercator, polar
  stereographic) are measured in ground metres, and projected units taken as ground lengths is a
  named mistake; UTM keeps nominal spacing. Heights converted to feet over metre spacing is a named
  mistake. Found by the Phase 10 S4.1 measurement, where a Web Mercator slope was certified.
- A declared validity mask passes `raster.nodata_declared`.
- Summaries on a raster source accept `codes`, `mask_codes`, `scale` and `offset`: class-restricted
  statistics, a QA layer as the mask, and a declared calibration when the file states none.
- `--summary key=…,statistic=…,source=…` (repeatable; MCP `summaries`) declares every number of a
  JSON report, one `report.summary_value` result each. Keys may index lists (`bands.0.mean`). New
  statistic `fraction` (share of valid cells, or of the mask's 1s) in `fraction` or `percent`.
  Numbers match within rounding to the decimals they are written with. Undeclared numbers are listed
  in `coverage.unchecked_numbers`, never judged, and a warning names them, so the report needs
  review instead of being decision-grade.

## [0.11.0] — 2026-11-02

Released 2026-11-02: merge `9e69f54` (#43), tag `v0.11.0`, PyPI through `publish-python.yml`,
npm `terraproof@0.11.0` (shasum `734c442d…`), and GitHub release *Terraproof v0.11.0*.

Phase 9: real deliverables. Validity masks, slopes in percent and JSON summaries are now checkable,
and reports guide undeclared checks toward a declared goal. Measured once on 36 fresh sealed
real-data cases (Phase 9 Q5.1): 33 of 36 deliverables got a requirement (Phase 8: 14 of 34), and
declared checks caught 12 of 15 wrong outputs with no false assurance or false alarm. Proposals
were judged correctly in both Sentinel-2 distributions. A 10-run agent measurement (Q5.2): 8 runs
declared their goal, every offered `next_step` was followed, 10 of 10 deliverables were correct,
and no wrong output was certified (Phase 8 P4: 2). No lift is claimed. Details are in
[the Phase 9 plan](docs/plans/Terraproof_Phase9_PLAN.md).

### Real deliverable forms and the next step (Phase 9 Q1-Q4)

- `--output-form validity-mask` (`--output-valid-value`, default 1): 1/0 mask outputs for
  `rs.cloud_mask_applied` and `raster.nodata_support`.
- `--slope-unit degrees|percent` for `terrain.slope_consistent` and `terrain.slope_formula`.
- New opt-in check `report.summary_value` and profile `summary-value`: one declared statistic in a
  JSON report, recomputed from a declared raster or vector source. Plain JSON objects are now
  inspected as reports instead of being rejected.
- Reports without a contract carry `next_step` when the caller's arguments ran every check of a
  goal profile, naming the `propose` / `propose_contract` call that would require them. Advisory;
  the grade is unchanged. The MCP instructions state the two-step pattern.
- `terrain.slope_consistent` on geographic DEMs compares with a 1% relative tolerance (0.1% stays for
  projected DEMs). WGS84, mean-sphere and 111 320 m-per-degree spacing differ by at most 0.674%,
  while latitude-ignored spacing is off by 13% or more above 28 degrees. Correct geographic slopes
  that used to warn now pass, and latitude-ignored ones now fail.
- A `qa-masked` requirement on a declared validity mask no longer needs `processing_full_scan`,
  because a declared mask is always read in full.
- A declared validity mask with no QA layer and no support source gets a `next_step` that names
  the missing bindings (`qa_path`, `qa_kind`, or `support_sources`, `support_rule`), never which file.

## [0.10.0] — 2026-11-01

Released 2026-11-01: merge `a2205a2` (#42), tag `v0.10.0`, PyPI through `publish-python.yml`,
npm `terraproof@0.10.0` (shasum `0e52555f…`), and GitHub release *Terraproof v0.10.0*.

Phase 8: easier declarations, measured on real data and with a real agent. New
`propose` / `propose_contract` drafts a contract from explicit metadata; three opt-in checks
close remaining gaps. **Changed:** `--encoding s2-l2a` needs `--decode-offset`, and
`geometry.winding` warns instead of failing. Measured once on 34 sealed real-data cases (Phase 8
P3): declared checks caught 7 of 7 covered wrong outputs with no false assurance or false alarm.
Proposals from metadata alone did not meet acceptance (fixed, not re-measured), and 20 of the 34
real deliverables are forms no check covers yet. A 10-run agent measurement (P4) found the
`s2-l2a` preset certifying two wrong decodes (fixed, not re-measured). Details are in
[the Phase 8 plan](docs/plans/Terraproof_Phase8_PLAN.md).

### Contract proposals from metadata (Phase 8 P1)

- `python -m terraproof propose OUTPUT... --profile NAME` and the MCP tool
  `propose_contract` draft a verification contract for goal profiles. They take the
  same bindings as `check` and fill the missing ones only from explicit metadata: a
  single-band source's unit label or nodata, or `raster:bands` scale, offset, nodata
  or unit of a local STAC Item asset tied to the file with `--stac FILE=ITEM#ASSET`.
  Each filled binding records its evidence. Unstated, undeclarable, conflicting and
  unusable bindings are listed, never guessed, and a proposal is never applied for you.
  `--contract-out` saves the contract, and the proposal gives the `check` command
  that runs it.
- A STAC `raster:bands` offset is reported as a conflict, not proposed, when the same item
  says the offset is already in the stored values (`earthsearch:boa_offset_applied`). Earth
  Search Sentinel-2 L2A items state both, and copying the offset decoded correct
  reflectance as wrong in the Phase 8 P3 measurement.
- The MCP server now has seven tools.

### The `s2-l2a` preset no longer certifies an offset it cannot know (Phase 8 P4)

- **Changed:** `--encoding s2-l2a` needs `--decode-offset` (0 or -0.1). The Sentinel-2 L2A offset
  depends on the processing baseline (-0.1 from 04.00) and on the distributor; Earth Search
  `sentinel-2-l2a` COGs already include it. Without a declared offset, an output matching either
  offset is `not-run` (naming the match), and only an output matching neither fails. In the
  Phase 8 P4 agent run, the preset had graded two doubly offset decodes `decision-grade`.

### Three opt-in checks and a winding change (Phase 8 P2)

- `raster.categorical_codes` (`--categorical-source`): every output class code must
  occur in the class raster it came from, so blended codes from bilinear, cubic or
  average resampling fail.
- `sar.filter_domain` (`--sar-filter boxcar`, `--sar-filter-size`,
  `--sar-filter-source`, with `--sar-expect`): a declared boxcar speckle filter is
  recomputed in linear power; one averaged in dB fails.
- `rs.stack_window` (`--stack-window`, `--stack-time`): a stack output's time label
  must hold every layer's interval without overlap; an accumulation must also cover
  it without gaps, with weights equal to layer hours.
- **Changed:** `geometry.winding` now warns instead of failing. RFC 7946 tells parsers
  not to reject such rings, and orientation changes no geometry. A clockwise GeoJSON
  now grades `review-required` (exit 2) instead of `advisory-only` (exit 3), and
  still never `decision-grade`.

## [0.9.0] — 2026-10-28

Released 2026-11-01: merge `b6aca7e` (#41), tag `v0.9.0`, PyPI through `publish-python.yml`,
npm `terraproof@0.9.0` (shasum `6ddb3b79…`), and GitHub release *Terraproof v0.9.0*.

Phase 7: a report no longer implies more verification than happened. **Breaking:** without a
verification contract, passing checks grade `checks-passed` (exit 0), never `decision-grade`;
reports move to `terraproof.evidence/0.2`. Measured once on 48 independently written, sealed
held-out cases (Phase 7 V4b): with declared inputs, 17 of 20 wrong outputs failed a required
check, no wrong output was graded `decision-grade` (13 correct ones were), and no correct output
raised a confirmed false alarm. Details and limits are in
[the Phase 7 plan](docs/plans/Terraproof_Phase7_PLAN.md). It also ships the Phase 6 work after 0.8.0:
source-aware checks, verification contracts and evidence bundles, contract templates, and the
readiness and screening records (Phase 6 stopped at E5; no lift is claimed).

### Goal profiles and two declared-source checks (Phase 7 V2/V3)

- `raster.vertical_units`: a height output against its sources' declared vertical
  units (`--vertical-operation convert|difference`, `--vertical-source`,
  `--vertical-source-unit`, `--vertical-unit`), plus contradicting unit labels.
- `raster.nodata_support`: the output must be valid exactly where its declared
  sources are (`--support-source`, `--support-source-nodata`, `--support-rule all|any`).
- `raster.vertical_units` also checks `depth-below-level` against a declared
  `--vertical-level`.
- `rs.cloud_mask_applied`: `--qa-kind keep-codes` with declared `--qa-keep-code`s,
  and a full scan no longer reports QA nodata as unverifiable where the output is
  already nodata.
- `rs.scale_applied_once`: declared `--decode-scale`/`--decode-offset` and
  `--unit-conversion kelvin-to-celsius`; correct outputs of products whose
  calibration lives only in STAC, or that change unit, no longer fail.
- `terrain.slope_consistent` supports geographic DEMs with a declared vertical unit,
  and `--dem-vertical-unit` declares it when the file has no label.
- New `geometry.metric_values` (profile `metric-values`): delivered area/length
  properties and buffer ground distances are verified geodesically in any CRS.
- Keep-codes QA rules detect over-masking (fail with `--qa-source`, warn without).
- Vertical operations `minus-level` and `depth-to-elevation`; `fathom` unit.
- Goal profiles (`routing/profiles.json`) expand to required checks in a
  contract (`profiles`), or from `--profile NAME` / MCP `profiles`. A binding a
  profile needs but the caller did not give leaves the requirement incomplete.

### Breaking: decision-grade needs declared coverage (Phase 7 V1)

- Passing checks without a verification contract now grade `checks-passed`
  (exit 0), not `decision-grade`. `decision-grade` means a declared contract was
  fully verified. In Phase 6, wrong outputs passed the three generic checks that
  ran and were graded decision-grade; the grade described the checks, not the output.
- Reports move to `terraproof.evidence/0.2`. Every report has a `coverage` block:
  `assessed`, and `not_checked`, the catalogue checks that apply to the checked
  inputs but did not run, with the parameters that enable them. With a contract,
  the report's `grade` is the contract grade.
- `routing/checks.json` records `applies_to` and `enabled_by` for parameter-enabled checks.
- Evidence bundles from 0.1 reports still verify under their original grading.
- Migration: a pipeline that treated exit 0 as "verified" should declare a contract
  (see `docs/CONTRACT_TEMPLATES.md`) and read `grade == "decision-grade"`.

### Phase 6 readiness (Amendment 3) and contract templates

- Tested contract templates for four workflows (vector area, categorical raster grid,
  NDVI from named bands, median stack) and an ordinary CI example; see
  `docs/CONTRACT_TEMPLATES.md`.
- MCP admission's production fingerprint reads CRLF as LF in text files, so one
  commit admits on Windows and Unix checkouts alike.
- Lift harness: an agent with its own interpreter no longer inherits an activated
  driver venv on `PATH` or in `VIRTUAL_ENV`. `tests/runtime_readiness.py` records
  the candidate runtime (R1) and what each condition's interpreter can read (R2).

### E2 runtime correction and verification contracts

- Explicit isolated MCP interpreter registration and real-host admission against
  the candidate product code/assets; reject harness/evaluator exposure before
  starting the registered server. This is package separation, not host filesystem containment.
- Remove stale private evaluator modules/assets from reused wheel build directories,
  with bounded-output/source-directory guards. Developer tests include the build backend.
- Optional per-output verification contracts in Python, CLI and MCP, with required
  check coverage, source/parameter binding, separate effective grade and structured
  next-step diagnostics. Legacy reports without contracts remain unchanged.
- Unsigned local evidence bundles bind reports/contracts to recorded file hashes
  and known companions, with an optional externally trusted report digest.
- Record the 96-run E2 development result, contamination and the distinction between
  accepted artifacts and unresolved completion review. Future API reports include
  fixed unresolved check/context labels without loosening completion rules.

### Added (Phase 6 C: source-aware checks)

- `rs.index_formula` now also verifies NBR, dNBR (pre-fire minus post-fire), McFeeters NDWI,
  MNDWI, Gao's NDMI, SAVI and EVI, besides NDVI. Source bands are named by role (CLI
  `--band ROLE=PATH`, `--band-number ROLE=N` for a multi-band source; Python and MCP `bands`
  and `band_numbers`), and each band's own scale/offset is applied. NDVI keeps its `--nir`
  and `--red` arguments, messages and evidence.
- New opt-in `rs.stack_reduction` (CLI `--stack`, `--stack-reduction`, `--stack-weight`,
  `--stack-min-count`; Python and MCP `stack`, `stack_reduction`, `stack_weights`,
  `stack_min_count`). It compares every output cell with a declared reduction of an ordered
  input stack: `median`, `count`, `weighted-sum` (rate x hours), `mean-power-db` or `ols-slope`
  against declared times. Cells without enough valid inputs must be nodata.
- Source-aware scorecard (`tests/checker_scorecard.py`, section `source_aware`). It regenerates
  the frozen task fixtures and runs these checks with the inputs a user would have. It is
  reported apart from the frozen benchmark, which is unchanged (33/33, 0 false passes,
  25 rejections, 25 blind spots).
  - **14 of the 25 frozen blind spots are rejected:** the 6 index seeds and 8 time and stack
    seeds.
  - **12 correct outputs pass** and there are **0 false passes**.
  - Three recipes now also write the source layers that a user would have (water and burn
    bands, per-date NDVI). Their frozen invocations, oracles and seeds are unchanged.

### Added (Phase 6 E1: headroom cohort)

- **Phase 6 E1: headroom-screened task cohort.** 36 offline candidate tasks in nine trap
  families (QA/SCL masking, scale/offset and baselines, nodata stored as zero, dtype overflow,
  categorical resampling, metric work in a geographic CRS, vertical units, dB vs linear,
  temporal scope). Prompts state the goal, not the method, and each trap is discoverable from
  the inputs' metadata. Each task has an array recipe, a separate scalar oracle that reads
  every delivered cell and mask, and at least one seeded wrong output per trap (64 in all);
  all 36 pass the calibration gate. A seeded split (seed 20261027, stratified by family),
  fixed before authoring, gives the `headroom-development` (12) and `headroom-confirmation`
  (24) lift cohorts. Specs live in `evals/headroom/`, so the frozen benchmark is unchanged
  (33/33, 0 false passes, 25 blind spots). No model was called.

### Fixed (before E2)

- `terraproof install --task ... --with-mcp` no longer fails when the router ranks no skill for
  the task; it installs the checks and the MCP server with no skills and says so. Without
  `--with-mcp` it still stops, now suggesting `--with-mcp`. Three of the twelve Phase 6
  development tasks are worded like this ("How much did the ground surface change between
  the 2015 and 2023 surveys?"), so a real user asking that way got an error instead of the
  checks. The lift preflight still requires the MCP server in "with" and records the routed
  skill count.
- The lift driver's Python/IO preflight probe reads the task's first raster input, not
  whichever input comes first (some tasks list a STAC catalog first).

## [0.8.0] — 2026-10-27

### Release record

- v0.8.0 shipped on 2026-10-27: tag `v0.8.0` on `9dabd84` (merge `a4ddda6`), PyPI through
  `publish-python.yml` after review, npm `terraproof@0.8.0` (shasum `27910c5e…`, identical to
  the tag), and GitHub release *Terraproof v0.8.0* with the npm tarball, wheel and sdist.

### Phase 6 (in progress; see the [Phase 6 plan](docs/plans/Terraproof_Phase6_PLAN.md))

- **Product-only Python distributions.** The wheel and sdist leave out `terraproof.evals`
  (recipes, oracles, fixtures, the lift harness) and the task specs. The benchmark and lift
  harness run from a checkout, and an installed product can no longer import the oracles.
  `tests/package/python_smoke.py` now fails a wheel that contains them.
- **Clean-install CI.** A new job builds the wheel and installs it with the `mcp` extra into
  a fresh venv outside the checkout on Ubuntu, Windows and macOS (Python 3.11 and 3.13),
  then runs `inspect`, runs `check` on a generated raster, lists the six MCP tools through the
  official client and confirms `terraproof.evals` is absent
  (`tests/package/clean_install_smoke.py`).
- **PyPI publish workflow.** `.github/workflows/publish-python.yml` publishes a `v*` tag to
  TestPyPI and then PyPI with Trusted Publishing, verifying a clean install from each index.
  The one-time setup is done (pending trusted publishers on PyPI and TestPyPI, and GitHub
  environments `testpypi` and `pypi` with a required reviewer); the `v0.8.0` tag is its first run.
- **Lift driver `--agent-python-with`.** The "with" agent can get its own interpreter: a venv
  holding only the product wheel. Its preflight fails unless that interpreter is set, can
  import Terraproof and cannot import `terraproof.evals`. This closes the Antigravity
  finding that "with" agents read the oracles.
- **Docs.** Phase 5 is closed, with sections 18–19 as a frozen exploratory log and a post-hoc
  note on the ceiling arithmetic. The README shows the PyPI install for 0.8.0 onwards and
  labels skills as unmeasured; skill content is frozen during Phase 6.

### Added

- Lift driver host `--agent-host opencode` for the OpenCode CLI (checked against opencode-ai
  1.19.4), the one new host Phase 6 Amendment 1 allows. It runs `opencode run --format json
  --pure --auto --model <provider/model> --dir <project>` with the condition in the workspace
  (`AGENTS.md` and `opencode.json` from `--agent opencode`). Skills from `.claude`/`.agents`,
  Claude Code prompt files, external plugins and self-update are disabled. Preflight fails a
  run if OpenCode's global config, rules, skills, agents, commands or plugins, or any config
  above the run project, mention Terraproof. `opencode models` (no inference) confirms the model
  is configured. The trace keeps fixed labels from `tool_use` and `step_finish` events, with MCP
  tools named `terraproof_<tool>`. No USD cap; the approved run count and timeout are the limits.
  Tested offline with fake streams; no OpenCode model call was made.
- Phase 6 Amendment 1: E is measured on open and lower-cost models (OpenCode with an open model,
  Antigravity with Gemini, or GPT-4o), with one primary host and model fixed at E3. Claude Code
  is not used for E.
- Opt-in `--processing-full-scan` (Python and MCP `processing_full_scan=True`) for the
  calibration and cloud/QA relations: every corresponding band and pixel is checked in
  bounded windows instead of the sampled band-1 screen, which stays the default. A separate
  offline scorecard (`tests/checker_scorecard.py`) shows it rejecting single-pixel and
  other-band errors the sampled screen misses, without changing the frozen benchmark
  invocations or counts. See `docs/PROCESSING_FULL_SCAN.md`. Taken from PR #31 without its
  runtime-isolation and Docker harness parts, which the Phase 6 harness freeze leaves out.
- Installer format `--agent antigravity`: workspace skills in `.agents/skills/<skill>/`, an
  `AGENTS.md` block, and with `--with-mcp` a `mcpServers` entry in `.agents/mcp_config.json`
  (the workspace locations in Antigravity's skills, rules and MCP docs). Unit-tested only.
- Lift driver host `--agent-host antigravity` for the Antigravity CLI (`agy`, checked against
  1.3.0 and 1.4.7): headless `--print` with `stream-json` output, an explicit `--antigravity-model`
  (confirmed by the no-inference `agy models` listing, which also confirms cached sign-in)
  and optional `--antigravity-effort`. Each run's workspace carries its own condition: the
  "with" project gets the installer's skills, `AGENTS.md` and workspace MCP config, the
  "without" project none. Preflight refuses runs when Terraproof is visible to every
  workspace through agy's global MCP config, global skills, global rules or plugins, and the
  trace flags Terraproof tools offered in "without" and a host workspace other than the run
  project. Like Codex, agy reports no spend, so the approved run count and timeout are the
  only hard limits. Tests use fake streams in the documented shape; no agy model call was made.
  The no-model preflight on a real install (agy 1.4.7) passed every check in both conditions.

### Fixed

- Antigravity host: agy routes every MCP call through one built-in tool, `call_mcp_tool`, with
  `ServerName`, `ToolName` and `Arguments` in its arguments. The trace now labels those steps
  from `ServerName`/`ToolName` (`terraproof.<tool>` for Terraproof's tools, `mcp:other`
  otherwise; parameters or args, object or JSON string, also when they arrive on a later
  update). A Terraproof call in "without" is contamination. `init` lists only the generic
  tool, so `terraproof-tools-not-listed` now fires only when neither it nor Terraproof is
  listed. Found in the first approved pilot (2026-10-26, agy 1.4.7, `gemini-3.8-flash-high`,
  `terrain-slope-map`, one pair). Both conditions were accepted, but the report counted 0
  Terraproof calls where the "with" run made 7 (6 `run_checks`, 1 `inspect_dataset`), and it
  raised the diagnostic falsely. The verdicts did not depend on these labels.

- Lift driver isolation, from the Antigravity harder-cohort run: every host preflight left
  `preflight_probe.py` beside the run project, with an output probe named
  `.terraproof-preflight`. Two "without" agents read it, then searched the machine and the
  web for Terraproof. A shared `unsandboxed_probe` now removes the script before any agent
  starts (the Codex sandbox probe too), and both probe names are neutral.
- `python-introspection` contamination now requires the introspection to reach harness or
  oracle code (`evals`, oracles, recipes, specs or fixtures in the same call). Reading
  Terraproof's own product modules with `inspect.getsource`, which seven "with" runs did, is
  no longer contamination. Reading `terraproof.evals` stays contamination through
  `harness-source`/`oracle-source` too. This applies to future runs only; recorded reports
  keep their labels and their prespecified results.

### Results

- Antigravity harder-cohort measurement (2026-10-26, agy 1.4.7, `gemini-3.8-flash-high`,
  6 tasks x 3 runs, 36 runs in 2 h 52 min, about 7.4 M input and 0.8 M output tokens, no
  errors). All 36 deliverables passed the oracle, the checks and the contract.
  - Prespecified (contamination rule as frozen): with 7/18, without 16/18. Primary task-level
    sign-flip p = 0.125 (not significant); secondary, anti-conservative McNemar p = 0.012.
  - Post-hoc, labelled as such: product-only introspection not counted, giving 14/18 vs 16/18
    (primary sign-flip p = 0.75; McNemar p = 0.63).
  - Actual verdicts: 18/18 in both conditions. The cohort is at ceiling for this model, so
    there is no lift evidence either way; see Phase 5 plan section 19.

### Known limits

- agy's built-in tool names are matched by keyword; MCP calls are labelled from
  `call_mcp_tool` arguments as seen in agy 1.4.7. The `init` payload's exact shape is still
  unconfirmed beyond its tool listing. agy runs with
  `--dangerously-skip-permissions` and without `--sandbox`, so commands are not sandboxed (as
  for Claude Code), and agy may keep conversation history under `~/.gemini`; conditions
  alternate order to counterbalance this. agy updates itself (1.3.0 became 1.4.7 during this
  work); every report records the version the probe saw.

## [0.7.3] — 2026-10-25

### Added

- Opt-in `terrain.slope_formula`: explicit `--slope-method central-difference`
  with `--dem` verifies every calibrated slope value, complete four-neighbour
  support and nodata edges, including flat cells, using bounded window halos.
- Opt-in `raster.source_identity`: `--raster-identity --compare-to SOURCE`
  compares every band's valid samples and full validity masks plus exact grid
  and band metadata. CLI, Python, MCP and provenance use the same source context.
- Bundled slope and COG plans now require these stronger checks. Offline
  regressions reject the missing slope cell and altered COG pixel that their
  original screens could pass. English [contract](docs/RASTER_CONTRACTS.md) and
  [host-policy](docs/OUTPUT_VERIFICATION.md) guides explain support and limits.

### Compatibility and limits

- The original `--dem` heuristic and default vector `--compare-to` behaviour
  remain unchanged. Historical tasks, recipes, oracles, invocations and frozen
  experiments are preserved. New opt-in checks do not retroactively change the
  benchmark's declared blind-spot count. No routing trigger or skill was added.
- Source identity is decoded valid-data identity, not file-byte identity or full
  COG conformance. The explicit slope method assumes declared source units and
  its stated stencil/edge policy. No paid inference or new agent-lift claim.

### Verification

- Local final Python suite: 1483 passed, 1 skipped, three expected raster warnings.
  Router 87/87, packed npm install 8/8 and real CLI/installer/MCP stdio 20/20 pass.
  Candidate-wheel tests outside the checkout exercise both new contracts plus
  all skills/sections, bilingual routing, installer and the unchanged 33-task
  benchmark. No paid model request was made for this release batch.

## [0.7.2] — 2026-10-25

### Added

- Source-checkout API agents accept an opt-in required-output verification plan.
  Every declared deliverable needs explicit checks; only current matching MCP
  evidence can yield `verified`. Missing/stale evidence stays `unverified`, while
  current failures/warnings require review and prevent strict host completion.
  Whole data-tree content snapshots include masks and preserve original inputs.
  Existing session limits and the observed-failure guard remain active. The
  without condition receives no policy and stays unverified; independent artifact
  acceptance is unchanged. See [the policy guide](docs/OUTPUT_VERIFICATION.md).

### Verification and limits

- Offline Python verification: 1398 passed, 1 skipped. Local missing/stale/current
  evidence controls passed with real MCP and a scripted provider. In one fresh,
  prospectively frozen, directed GPT-4o session, an initial failed source check
  was followed by model repair, a current pass and independent acceptance with
  zero value/mask errors. Five requests cost approximately USD 0.058643 using
  cache-aware usage (USD 0.084723 uncached), below the approved USD 1 ceiling.
  No completion-review prompts were needed in the live session. This single
  engineering trial establishes no general repair reliability or agent lift;
  historical negative results and scientific checker limitations remain unchanged.

## [0.7.1] — 2026-10-25

### Fixed

- The API agent host reviews final answers when actual MCP checks have reported
  failures on declared deliverables. Up to two reminders allow repair and explicit
  rechecking within the existing per-session limits; unresolved failures prevent
  successful host completion. Input-only audit failures are excluded, warnings or
  unrelated passes cannot erase failures, and agent write attempts invalidate
  earlier resolutions. No checker or repair is run automatically. Reports keep
  this guard separate from independent artifact acceptance.
- The API agent host now forwards the configured MCP server's negotiated instructions
  in the treatment's system context and refuses missing, malformed or oversized
  instructions before a model request. Preflight checks both tool availability and
  instructions. Reports record delivery, character count and SHA-256, separately from
  actual tool calls; prompt reservations include the added text.
- Both API conditions receive the same final-output verification guidance. MCP
  guidance explains source-aware checks, calibrated NDVI, valid-data masks and
  unresolved check statuses. Instruction delivery alone does not enforce compliance or establish
  improved task performance; historical experiments and benchmarks remain unchanged.

### Verification and limits

- Offline completion regressions cover successful repair/recheck, unresolved
  termination, input-only audits, stale checks and original request limits.
  A directed live GPT-4o test exercised two review prompts and correctly stopped
  unresolved after three failing output checks; the model did not repair the mask.
  This is bounded-blocker acceptance, not a claim of reliable automatic repair or
  statistically demonstrated agent lift. Earlier exploratory results are retained.

## [0.7.0] — 2026-10-25

### Fixed

- API lift host: reserve a conservative complete-request allowance before each call,
  constrain requested output to remaining token/USD allowance, validate usage and
  reject over-limit terminal replies before any tool executes. Failed attempts and
  unknown usage retain their reservations. Reports and plans describe local limits
  rather than a guaranteed provider-side invoice cap. Non-finite budgets/prices
  are refused.
- Current evaluation documentation now records 33 tasks, 25 checker rejections and
  25 blind spots, and distinguishes real exploratory API pilots from offline tests.

### Added

- Opt-in `rs.index_formula`: `check OUTPUT --index-formula ndvi --nir NIR --red RED`
  (also Python/MCP) verifies every cell against calibrated source bands on the same
  grid, rejects unsupported valid output, and warns on extra masking. Source roles
  and calibration are supplied by the user. Provenance coverage includes both
  operands. Historical task invocations and benchmark scores remain unchanged.

### Changed

- CI runs on pull requests to main, pushes to main and manual dispatch. Feature-branch
  pushes no longer start a duplicate matrix before the pull-request matrix. All OS,
  Node and Python test combinations and the existing cancellation policy are retained.

## [0.6.0] — 2026-10-25

### Added

- Six harder agent-lift tasks, authored independently by Codex (a different model family): `landcover-summary-grid`, `terrain-slope-map`, `population-grid-transfer`, `vegetation-change-rate`, `storm-total-rainfall` and `three-band-vegetation-index`. Each has a spec, recipe, independent scalar oracle reading every cell and mask of the delivered file, and two seeded wrong outputs (see `docs/HARDER_TASKS.md`). The benchmark grows to 33 tasks with 0 false passes and 27 checker blind spots (the 15 existing plus 12 new oracle-only seeds). Their difficulty is not yet measured.
- API agent hosts for the lift driver: `--agent-host openai|groq` runs a small tool-calling agent (`tests/api_agent.py`) against any OpenAI-compatible chat API. It has project-confined file tools, a Python runner with a timeout, Terraproof's MCP tools in "with" only, keys only from `OPENAI_API_KEY` / `GROQ_API_KEY`, and per-run caps on model calls, tokens and USD at user-supplied prices. HTTP 429 rate limits (honouring `Retry-After`; `--rate-limit-retries`, `--max-retry-wait`) and Groq `tool_use_failed` are retried within the caps, and errors are recorded as short codes, never body text. Tested offline with a fake model; the small paid pilots run with it were smoke tests of the host, not lift measurements (see Phase 5 plan §18).
- `terrain.slope_consistent` check (`terraproof check SLOPE.tif --dem DEM.tif`, MCP `run_checks(dem=...)`): compares a slope-in-degrees raster with central differences on its DEM using the DEM's declared vertical unit (m, ft, US survey ft; none means horizontal units) and its real, possibly non-square, pixel spacing. It fails only when the slope instead matches a named mistake (vertical units ignored, square pixels assumed), warns when it matches neither (e.g. another stencil), and is not-run for geographic, unaligned or unknown-unit DEMs. It does not check the slope's mask or edge policy. The `terrain-slope-map` recipe now runs it, so its two seeded mistakes are rejected by the checks: 33/33 tasks, 0 false passes, 25 checker rejections, 25 checker blind spots, 31 exercised check IDs. Found by the API-host pilots, where GPT-4o (both conditions) and Qwen wrote slopes with the feet elevations read as metres and passed every check.
- Lift cohorts: `ORIGINAL_LIFT_TASKS` (the nine of the first run) and `HARDER_LIFT_TASKS` (the six above) are separate experiments. `run_lift`, `python -m terraproof.evals lift` and `tests/agent_lift.py` take `--cohort original|harder`, default `original`, and refuse `--task` together with `--cohort`; reports record the cohort. Calibration and the grader probe still cover all fifteen tasks.

### Fixed

- `geomaster` skill: the terrain snippet (`SKILL.md` "Terrain Analysis", and example 68 in `references/code-examples.md`) computed slope with `np.gradient(dem)` and no spacing, assuming 1-unit square pixels and equal vertical and horizontal units, and its hillshade swapped the sine and cosine of the slope. `terrain_metrics()` now uses the signed pixel size from the transform, converts the band's vertical unit to metres (or a given `z_factor`), refuses geographic, non-metre, rotated or sheared grids, masks nodata, and uses the standard hillshade. Found by the independent review; documented in `skills/geomaster/UPSTREAM.md` and `sources/SOURCES.md`. `tests/python/test_skill_snippets.py` runs the snippet from the skill text on synthetic DEMs (6 tests; all fail on the upstream snippet), and the router's snapshot test pins the snapshot-era text of the two edited files.

### Changed

- `tests/agent_lift.py`: the Claude total USD cap now defaults to the planned runs × `--max-usd-per-run` instead of a fixed $54, so a cohort's budget always covers its planned runs.

## [0.5.1] — 2026-10-24

### Fixed

Fixes for all eight findings of an independent review of v0.5.0 (Codex, 2026-10-24), each with a regression test in `tests/python/test_review_regressions.py`:

- Agent-lift grading: the `raster-nodata-dtype-windowing` oracle now reads every value and the mask from the delivered file (an all-zero answer with the right mask was accepted), and `score_outputs` enforces the deliverable contract (CRS, transform, shape, bands, dtype, nodata) against the task's own reference, so right values on the wrong grid are rejected (`contract_ok`, `contract_failures`, `caught_by: contract`).
- `raster.grid_alignment` compares rotation and shear terms and measures the origin offset in the reference grid's pixel coordinates; a sheared grid no longer passes as aligned, and matching rotated grids now align.
- Accuracy checks: a mapped class with positive area and no samples fails `accuracy.sample_design` and withholds area estimates; negative, non-finite or non-numeric class areas and a zero total are rejected; a reference class that is never mapped gets producer's accuracy 0 instead of a crash.
- `rs.temporal_scope` reports a STAC item whose start is after its end as unusable instead of inside the window.
- `mcnemar_mde` searches only feasible differences (≤ the discordance) and returns `None` when none reaches the power; the Phase 5 plan's MDE table and the main-run MDE (0.243 → none) are corrected.

### Evaluation

- All 72 saved Phase 5 main-run deliverables (54 runs) were re-graded offline with the fixed grader: 0 verdicts changed (with 27/27; without 24/27 on files, 21/27 with the contamination rule). The sign-flip p, bootstrap CI and McNemar p are unchanged.
- A generic probe found two more under-graded deliverables, now fixed: `sr_nir.tif` in `satellite-s2-baseline-offset-mask` was not graded, and a row-flipped `composite_counts.tif` in `satellite-seasonal-harmonized-composite` was accepted. Both oracles now grade every pixel and the mask from the delivered file, and a parametrized regression rejects zeroed, +1 and row-flipped versions of every deliverable of all nine lift tasks. Every saved historical output for both files matches the reference exactly, and re-grading the 72 main-run deliverables again changed 0 verdicts.

## [0.5.0] — 2026-10-24

### Added

- Phase 5 agent-lift harness (`python -m terraproof.evals lift`, `terraproof.evals.lift`) with its plan in `docs/plans/Terraproof_Phase5_PLAN.md`. Nine artifact-producing benchmark tasks run in paired without/with projects. The "with" project gets Terraproof through its own installer: router-selected skills plus the MCP server. Agents see only the task prompt, the input files and a format-only deliverable contract.
- The agent's deliverables are scored by substitution: they are copied into the existing recipe's correct-control slot, so the unmodified Phase 4 checks and independent oracles grade them. A calibration gate must pass first: inputs regenerate byte-identically, the reference is accepted, every seeded-wrong output and an echoed input are rejected, and a missing file is reported. All nine tasks pass it.
- Deterministic paired statistics: the primary analysis is an exact task-level sign-flip test with a seeded task-cluster bootstrap CI; exact McNemar is a secondary analysis; a Connor (1987) minimum-detectable-effect estimate is included. Reports are stable JSON.
- Offline `scripted` and `replay` adapters only; neither CI nor the tests call a model. The opt-in real-host driver `tests/agent_lift.py` (Codex or Claude Code) prints the plan and call count unless `--approve-model-calls N` matches it exactly. It reuses the release-validation isolation, auth probes and process-tree containment, and enforces per-run timeouts, a hard run count and Claude per-run/total USD caps. Traces are sanitised to counts and labels and include contamination labels.

- Pilot 1 follow-up:
  - Codex lift runs keep Codex's own execution features at their defaults instead of disabling `unified_exec`, and set `mcp_servers` explicitly in both conditions.
  - `--codex-executable` pins a native runtime.
  - A no-model preflight runs before every run. It probes the sandboxed shell, Python/rasterio, input reads and output writes, MCP registration and its six served tools, and checks that skills and AGENTS.md are visible only in "with". A failure starts no agent, and `--preflight-only` runs the preflight alone.
  - The trace now holds per-call tool label, category, status, exit code and duration, plus a turn status, reason and error-type labels. Codex `error` items no longer count as calls.
  - Runs that finish without a deliverable or any shell/edit call are reported as `no-attempt`, and "with" runs record `treatment_used`.
- Pilot 2 follow-up:
  - Codex built-in MCP resource tools (`list_mcp_resources`, `list_mcp_resource_templates`, `read_mcp_resource` on server `codex`) are labelled `mcp:codex-resource`, never as Terraproof calls or as attempts.
  - The Codex preflight reads `codex debug models` and refuses to start while every listed model is `code_mode_only`, because shell exposure cannot be shown without a model turn.
  - The Claude adapter passes an explicit MCP config copied from the installer entry, since project `.mcp.json` servers wait for approval in Claude Code.
  - The Claude preflight resolves `python` on the agent's PATH.
- Pilot 3 follow-up:
  - `--claude-executable` selects the native `claude.exe`; npm's `claude.cmd` wrapper is refused.
  - The lift summary reports each task's `baseline_pass_rate` and a descriptive `ceiling` flag, plus `ceiling_tasks` and `tasks_with_headroom`. The primary analysis is unchanged.
- Main-run follow-up (isolation for future runs):
  - Run projects use opaque `runs/NNN/project` paths under a neutral `paired-run-*` work directory.
  - `--agent-python-without` supplies a dependency-only interpreter, and `PYTHONPATH` is dropped in "without". The preflight requires that interpreter, that it cannot import Terraproof, and that paths are neutral.
  - Contamination now has sub-labels for real use (`import`, `module-or-cli`, `mcp`, `package-query`, `skill`, `mention`), separate from the path-only diagnostic `terraproof-path-text`.
  - Forced rejections keep `accepted_before_contamination`, and the summary adds a labelled, not-pre-specified `sensitivity_contamination_ignored`.
- `geometry.winding`: GeoJSON polygon rings must follow the RFC 7946 right-hand rule (counterclockwise exteriors, clockwise holes). It fails a non-conforming export, passes a conforming one, and does not run on other drivers. The vector inspection profile records `geometry.winding` for GeoJSON layers.

### Changed

- Repository layout: the design plans moved to `docs/plans/` and the release checklist to `docs/RELEASE_CHECKLIST.md`. `README.md` is rewritten as a shorter, current front page with an explicit evaluation status.
- `raster.cog_layout` now warns when a GeoTIFF uses JPEG compression, which is always lossy and changes stored pixel values. That is fine for visual products but not for analysis values. Lossy LERC (`MAX_Z_ERROR`) and WebP settings are not detected.

### Evaluation

- Pilot 1 (2 approved Codex 0.160.1 invocations) produced no `ndvi.tif` in either condition, with zero Terraproof use. It is diagnosed in `docs/plans/Terraproof_Phase5_PLAN.md` §13 as a harness failure, most likely from the disabled execution tools, and is excluded from any analysis. Pilot 2 (2 approved invocations on the Codex 0.163.0-alpha.11.2 app runtime) again made no shell call; its only calls were two built-in resource listings per condition (§14). Codex is blocked by preflight on this machine. Claude Code pilot 3 (2 approved invocations, $0.52 reported) passed the gate: both conditions produced an accepted, decision-grade `ndvi.tif`, and the "with" run used Terraproof (2 `inspect_dataset`, 2 `run_checks`, 1 skill read). This is the first end-to-end harness run. It shows a 0.0 difference on a ceiling task, not a lift estimate (§15). Main run (54 approved Claude Code invocations, $8.71 reported):
  - **Pre-specified result:** pass rate 1.0 with vs 0.778 without, mean task difference 0.222 (95% CI 0.037–0.444). **The primary exact sign-flip test gives p = 0.125, not significant, and no lift claim is made.** McNemar's secondary p = 0.031 is anti-conservative.
  - **Ceiling:** five of nine tasks are at ceiling.
  - **Contamination flags:** three of six "without" rejections came only from a `terraproof-in-without` flag that matched absolute `Read`-tool paths under the old `terraproof-lift-host-*` prefix. Whether those runs also used Terraproof for real cannot be determined from the sanitised trace.
  - **Sensitivity (not pre-specified):** without 0.889, difference 0.111, sign-flip p = 1.0.
  - **Robust exploratory finding:** Landsat QA, 3/3 with vs 0/3 without (§16).
- Deterministic evals: **27/27 tasks, 0 false passes, 15 checker blind spots** (down from 17), 23 checks rejected (up from 21), 30 exercised check IDs. Newly rejected by the checks: `raster-cog-delivery` / `lossy-jpeg-cog` (`raster.cog_layout` warns) and `vector-join-scope-and-geojson` / `clockwise-geojson-winding` (`geometry.winding` fails). No task spec, oracle assertion or seeded wrong output was changed; only the recipes' descriptive notes were updated. CLI/MCP parity tests cover both controls.
- The 15 remaining blind spots stay declared because the checker has no legitimate evidence for them in the invocation the spec defines. `docs/RELEASE_CHECKLIST.md` and `evals/README.md` give the reason for each.


## [0.4.1] — 2026-10-24

### Fixed

- Python routing no longer sends ordinary non-technical requests (writing, budgets, travel, general programming, maths concepts) to geospatial skills. A positive domain gate requires geospatial, remote-sensing or scientific-analysis wording; homonyms such as network, map, projection, layer and satellite count only without an everyday context, and phrases like "vector graphics" or "buffer overflow" are vetoed.
- Arabic routing recognises sound plurals and duals, transliterated tool names (جيوبانداز، ليفليت، ستاك…), Gulf and Egyptian phrasing, and more workflow phrases. Symptom wording now reaches the right skill for CRS mismatches, geometry defects, network connectivity, significance tests, multi-year change, validation samples and partial cloud reads. A descriptive "do not" ("the layers do not overlap") no longer truncates the request.
- GDAL is selected only with command, format or raster wording, and a strong wording penalty removes a skill that only matched a bare trigger.

### Evaluation

- New independent frozen set `evals/routing/heldout_v5.jsonl` (SHA-256 `5cc76cff…5ea891889`), written by a separate agent without access to the router or earlier sets and measured once: **EN recall 0.971, 3.75 forbidden per 100; AR recall 0.9625, 2.5 forbidden per 100; both pass** the per-language gate (recall ≥ 0.90, ≤ 5 forbidden per 100). It is agent-authored, not expert-adjudicated; earlier v3/v4 failures remain recorded in `docs/RELEASE_CHECKLIST.md`.
- Development routing set grew to 947 items (501 new, 200 of them negatives); 40 new Python routing scenarios.
- Review follow-up: exclusions in the middle of a clause ("I don't want SAR", "never include Sentinel-1") apply again. The Arabic comma now separates clauses. Location tasks in a business setting (nearest store per address, counts per district on a map) are no longer vetoed, and broad words such as scene, regression, pixel, elevation and geo- names now need domain context. The dev set has 962 items, and 15 more scenarios cover each fixed case. A v5 re-run after these fixes (EN 0.983 / 3.75, AR 0.9625 / 2.5 forbidden per 100) is a non-regression check on an already-measured set, not a new independent result.

## [0.4.0] — 2026-10-23

### Added

- Phase4 preflight plans and CLI/MCP parity for CRS/reprojection, grid alignment, categorical resampling, decode/encoding, temporal scope, index inputs, and measurement units.
- Provenance manifest write/verify integration with coverage checks for primary, compare, reference, QA, sample, and area inputs, plus optional `--require-provenance`.
- Four registered skills: `time-series-and-change`, `sar-basics`, `accuracy-assessment`, and `stac-and-cloud-access`.
- Executable deterministic eval harness for 27 task specs with independent oracles and a separate seven-case preflight control group.
- Router candidate mode with deterministic default cap 8 and optional offline semantic retrieval that falls back to lexical scoring.

### Fixed

- Python routing now distinguishes ordinary software/copy homonyms from explicit domain work, preserves inspected-dataset evidence for mixed tasks, and recognizes additional Arabic workflow phrases, named GDAL commands and web-map engines. The exposed 160-item internal audit is registered as development coverage without relabelling; a separate frozen 100-item same-agent release audit meets the original per-language numerical targets. Independent/generalisation limits remain explicitly reported.

- Corrected the time-series NDVI example so undefined observations cannot satisfy the minimum count; made SAR log-ratio/dB units explicit, qualified systematic-sample variance formulas, and updated the four Phase4 skills to the implemented CLI options.

- Python wheels now include the existing skills, routing/check catalogs, evaluation task specs, instructions and upstream attribution/license assets. Runtime asset lookup works outside the source checkout, and eval fixtures use the working project's cache instead of writing beside installed assets. CI builds and smoke-tests the wheel in the Python matrix.
- The Python build helper is importable from the `src` package layout, so isolated editable installs, wheel builds and sdist rebuilds use the same asset-packaging path.
- Native Codex release validation keeps its required host transport, approves only the two allowed read-only MCP tools per invocation, and retains the existing strict call/result and process-cleanup gates.
- Registered Unicode section anchors, including the SAR calibration heading containing `β⁰`, `σ⁰` and `γ⁰`, load through the skill API; path separators and control characters remain rejected.
- Registered the 40 bilingual intent development cases in the public Python scenarios, with a coverage/label consistency regression. Repository link validation ignores generated `.terracache` fixtures while still checking source documents.
- Provenance schema 0.1 now rejects malformed manifests and extra hashed-core fields (including creation timestamps with recomputed hashes) as check failures. Credential-bearing URLs in STAC metadata, nested parameters and command arguments are rejected by the writer without echoing secrets; verification also checks recorded local JSON run records. Use stable unsigned hrefs; ordinary acquisition/search time parameters remain allowed.
- `rs.scale_applied_once` checks source-nodata preservation over all first-band pixels in bounded windows, permits extra QA masking, and reports incompatible grids/shapes/rotation/shear or unavailable calibration as `not-run`. Numeric calibration remains stride-sampled, with the existing full-band numeric read unchanged.
- Optical/STAC eval recipes supply raw reference/calibration and recorded JSON manifests where needed. Same 27 tasks and 38 wrong controls: checker rejections increased from 15 to 21, oracle-only blind spots decreased from 23 to 17, with zero false passes and 29 exercised IDs. Production API and CLI/MCP parity regressions cover the six targeted controls; task specs and independent numeric oracles are unchanged.

### Known limits

- Eval reports measure deterministic checks and independent fixture oracles only; they do not measure agent lift, hosted CI, live MCP hosts, network/cloud behavior, or held-out routing performance. Oracle-only rejection is reported as a checker blind spot, not as checker rejection.

---

## [0.3.0] — Unreleased

### Added

- Python skill router (`src/terraproof/router/`, `python -m terraproof route "TASK" [--data PATH ...] [--top-k N] [--format json|md]`): deterministic, offline retrieval of skill sections by BM25 over the `SKILL.md` and reference sections (best section plus a quarter of the second), exact `skill.json` triggers, and explained data-aware boosts and penalties computed from inspected local datasets. Arabic and Egyptian-dialect normalization (diacritics and tatweel removal, NFKC, alef/ya/ta-marbuta folding, attached articles, conjunctions and prepositions) with a curated Arabic-to-English lexicon. Process and verification skills are returned separately in `process`, and every score carries its reasons.
- Router evaluator (`python -m terraproof.router.evaluate FILE [--top-k N] [--min-recall R]`): prints mean recall@k, per-language recall, `must_not` violations, and the failing items as JSON; exits 1 when recall is below the threshold or a prohibited skill is ranked.
- Routing evaluation sets (`evals/routing/`): `dev.jsonl` (115 items, for tuning and regression), the independent `heldout.jsonl` (80 items: 40 English, 40 Arabic), and a README with the schema, the metric, and the held-out policy. A second, fresh held-out set `heldout_v2.jsonl` (100 items: 50 English, 50 Arabic) gives the current honest estimate; see Known limits. The dev set has grown to 169 items.
- MCP server (`src/terraproof/mcp/`, `python -m terraproof.mcp`): a stdio server with five read-only tools (`inspect_dataset`, `run_checks`, `list_skills`, `load_section`, `find_guidance`) that return the same results as the command line. It writes no files and makes no network calls.
- Optional `mcp` extra (`pip install -e ".[mcp]"`, MCP Python SDK 2.x, `mcp>=2.3,<3`); the base install stays dependency-light.
- Native agent installers (`src/terraproof/install/`, `python -m terraproof.install --agent {claude,cursor,codex,gemini,copilot,opencode} --skills a,b | --task "..." --target DIR [--with-mcp] [--dry-run]`): writes the selected skills in each agent's own project format, merges existing JSON and TOML configs instead of replacing them, replaces only the agent-scoped Markdown block, and produces identical bytes on a rerun.
- CI `python` job installs `.[dev,mcp]`, so the router, MCP server, and installer tests run on Ubuntu and Windows with Python 3.11 and 3.13.

### Fixed

- Agent installer Markdown markers are now agent-scoped (`<!-- terraproof:<agent>:begin -->` / `<!-- terraproof:<agent>:end -->`), so `codex` and `opencode` can coexist in the same `AGENTS.md` and each rerun is idempotent for that agent. Legacy unscoped markers are migrated automatically.

### Known limits

- The router is lexical retrieval (BM25 plus hand-written rules), not semantic understanding, and it can over-select related skills. `heldout.jsonl` must not be used to tune it.
- Router generalization is below target: on the fresh independent `heldout_v2.jsonl` (100 items) mean recall@5 is 0.845 (English 0.890, Arabic 0.800) with 18 `must_not` violations. On `heldout.jsonl` (v1, already used once for category feedback) it is 0.913 with 0 violations. A relative cutoff (0.5) and intent guards reduced over-selection (v2 violations 25 → 18, mean ranked skills about 1.9) at a cost of about 4 points of v2 recall.
- Real-host MCP verification: Claude Code 2.1.292 lists `terraproof` from `.mcp.json` but keeps it pending approval; Codex CLI 0.160.1 parses `.codex/config.toml` only for trusted projects (verified via isolated `CODEX_HOME`); Gemini CLI 0.62.0 reads `.gemini/settings.json` but suppresses servers in untrusted folders. `cursor`, `copilot`, and `opencode` are unit-tested only.

---

## [0.2.0] — Unreleased

### Changed
- Renamed the project to **Terraproof**: evidence-graded skills, tools, and checks for mapping and remote-sensing AI agents (see [`docs/plans/Terraproof_v1_PLAN.md`](docs/plans/Terraproof_v1_PLAN.md)). The package is now `terraproof` v0.2.0, the CLI is `terraproof` (`bin/terraproof.js`), and the CLI banner, help, and generated manifest or bundle text say Terraproof. The GitHub repository is renamed to `esmailhussien/terraproof`, and the license and package author are now "Terraproof Contributors".
- `apply` manifest no longer claims that Codex, Antigravity, Claude Code, or Cursor load `.agents/skills/` automatically; it says the skills must be referenced from the agent's instruction file.
- Registry narrowed to 15 skills across process, GIS, remote-sensing, and spatial-analysis work.
- Preset collections reduced to 3: `gis`, `data-analysis`, `production`.
- `verification` skill frontmatter `name` changed from `verification-before-completion` to `verification` to match its directory.
- Router test suite trimmed to 28 scenarios (14 core, 14 real-world), all passing.
- CLI argument parsing is strict: unknown options, options missing a value, `--format` other than `json` or `table`, unknown `--collection`, and unknown `--include` or `--exclude` skills exit with status 1 and a message. Unknown commands, extra positional arguments, and options passed to `validate` are rejected too.
- `--yes` / `-y` removed from the CLI (there was no confirmation prompt, so it is now an unknown option).
- Routing data: `data-analysis` collection description no longer mentions network analysis; removed skill names are dropped from `routing/rules.json` (`intentRules`, `riskBoundaries`, `verificationRules`). Routing results are unchanged.
- Ported the Quick Start (README), the contributing guide (`CONTRIBUTING.md`, including Python setup and checks), and the bug report and feature request issue forms to Terraproof.

### Fixed
- The published package failed to run: `npx agentlayer` ended with `ERR_UNSUPPORTED_NODE_MODULES_TYPE_STRIPPING` because raw `.ts` router sources shipped inside `node_modules`. The router is now compiled to `dist/router/*.js` by `npm run build` (run automatically by `prepack`), and the CLI runs on Node 20 or newer. The package root is found by walking up from the module to the directory holding `package.json` and `routing/registry.json`.
- CI pytest on fresh checkouts: `tests/python/conftest.py` now creates the parent of the `--basetemp` directory (`.pytest_cache/basetemp`, set in `pyproject.toml`), which pytest does not create itself.
- Check false passes: `crs.metric_operation` now passes only projected horizontal CRSs in metre or foot units (geocentric CRSs fail, unconfirmable units warn); `rs.reflectance_range` and `rs.index_range` fail on non-finite scale, offset, or decoded values; `raster.cog_layout` is a layout heuristic with neutral wording that no longer warns about missing overviews for rasters that fit in one block.

### Added
- Experimental Python core (Phase 1, `pyproject.toml`, `src/terraproof/`): `python -m terraproof inspect` (vector, raster, and local STAC Item inspection, read-only, no network) and `python -m terraproof check` (checks for CRS and units, geometry, record counts, raster integrity, remote-sensing value ranges, and STAC provenance). Each run yields an evidence grade (Decision-grade, Review required, Advisory only) in a JSON or Markdown report; the Markdown report has English and Arabic (`--lang ar`) output. Exit codes: 0, 2, 3 for the grades and 1 for usage errors or unreadable inputs. Tests in `tests/python/` generate fixtures at test time.
- CI job `python` runs `pytest -q tests/python` on Ubuntu and Windows with Python 3.11 and 3.13.
- `tests/router/cli.test.ts`: CLI argument validation tests, wired into `npm run test:router`.
- `npm run test:package` (`tests/package/smoke.mjs`): packs the package, installs the tarball into a fresh project, and checks `--version`, `route --format json`, `validate`, and unknown-collection rejection.
- CI job `package-smoke` runs the package smoke test on Ubuntu, Windows, and macOS with Node 20, 22, and 24.
- Per-skill `skill.json` manifests in `skills/<name>/` (schema in `routing/SKILL_MANIFEST.md`), replacing hand-edited registry entries.
- Generated registry: `npm run registry:build` writes `routing/registry.json` from the manifests, and `npm run registry:check` verifies it. `npm run test:router` runs the same check.
- `routing/checks.json` check catalog, kept in sync with the Python check ids by `tests/python/test_check_catalog.py`.
- Data-driven explanations: each skill's routed explanation comes from its manifest.
- Five new skills: `crs-and-units`, `vector-quality`, `raster-processing`, `satellite-preprocessing`, and `spectral-indices`.
- 15 benchmark task specs in `evals/` (5 skills, 3 tasks each). These are specifications only; the harness is planned, not implemented.
- `remote-sensing` preset collection: `geospatial-data-discovery`, `satellite-preprocessing`, `spectral-indices`, `raster-processing`, and `verification`.
- 27 router scenarios (`scenario-30` to `scenario-56`) for the new skills, including precision cases where a new skill must not be selected; every trigger in the new manifests appears in at least one scenario prompt. Core suite: 41 scenarios; total with the real-world suite: 55.

### Removed
- Off-scope skills: `frontend-design`, `react-best-practices`, `codebase-architecture`, `supabase`, `supabase-postgres-best-practices`, `security-review`, `api-discovery`, `api-integration`, `ai-sdk`, `unit-testing`, `integration-testing`, `browser-testing`, `test-driven-development`, `exploratory-data-analysis`.
- Collections: `web-app`, `api-integration`, `supabase-app`, `ai-app`.
- Upstream fixtures for removed skills under `tests/upstream/`, and `third_party/` folders no longer used by any remaining skill (`arjunprabhulal-agent-skills`, `vercel-agent-skills`, `vercel-open-agents`, `mblode-agent-skills`, `supabase-agent-skills`, `github-awesome-copilot`, `vercel-ai`).
- Router scenarios that only exercised removed domains (20 core, 16 real-world).

### Attribution
- Attribution for removed material is kept in `sources/SOURCES.md` under "Removed in 0.2.0" (source repository, commit SHA, and license).

---

## [0.1.0] — 2026-08-26

### Added

**Smart Skill Router & Skills CLI**
- Deterministic, offline router with classify → score → resolve → explain pipeline
- 29 registered production skills across 5 layers (process, domain, implementation, risk, verification)
- 7 preset skill collections: `web-app`, `gis`, `data-analysis`, `api-integration`, `supabase-app`, `production`, `ai-app`
- Evidence-based confidence scoring with over-selection guardrails
- CLI with `route`, `apply`, `bundle`, `validate` commands and `--dry-run`, `--include`, `--exclude`, `--collection`, `--format`, `--target`, `--out`, `--version` flags
- `apply` command to copy selected skills and universal instructions into target projects (`.agents/skills/`) with automated `AGENTS.md` manifest generation
- `bundle` command to compile a single prompt context payload with layer grouping and universal instructions
- Clean export filtering (excludes internal provenance `UPSTREAM.md` from client projects)

**Skills — Process & Planning**
- `brainstorming` — Explore intent, requirements, and design options (from [obra/superpowers](https://github.com/obra/superpowers))
- `writing-plans` — Executable task-by-task engineering plans (from [obra/superpowers](https://github.com/obra/superpowers))
- `systematic-debugging` — 4-phase structured root-cause investigation (from [obra/superpowers](https://github.com/obra/superpowers))
- `verification` — Validate completeness and truthfulness before declaring done (from [obra/superpowers](https://github.com/obra/superpowers))

**Skills — Quality Assurance & Testing**
- `unit-testing` — Isolated unit test design and edge-case enumeration (from [arjunprabhulal/agent-skills](https://github.com/arjunprabhulal/agent-skills))
- `integration-testing` — Boundary verification against databases and dependencies (from [arjunprabhulal/agent-skills](https://github.com/arjunprabhulal/agent-skills))
- `browser-testing` — End-to-end browser user journeys (from [arjunprabhulal/agent-skills](https://github.com/arjunprabhulal/agent-skills))
- `test-driven-development` — Red-green-refactor TDD methodology (from [arjunprabhulal/agent-skills](https://github.com/arjunprabhulal/agent-skills))

**Skills — Frontend**
- `frontend-design` — Visual direction and aesthetic design quality (from [vercel-labs/open-agents](https://github.com/vercel-labs/open-agents))
- `react-best-practices` — React & Next.js performance optimization with 70 rules (from [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills))

**Skills — Architecture & Database**
- `codebase-architecture` — TypeScript codebase design, domain-informed deepening (from [mblode/agent-skills](https://github.com/mblode/agent-skills))
- `supabase` — Supabase platform integration: Auth, SSR, Realtime, Storage (from [supabase/agent-skills](https://github.com/supabase/agent-skills))
- `supabase-postgres-best-practices` — Postgres schema design, indexing, RLS (from [supabase/agent-skills](https://github.com/supabase/agent-skills))

**Skills — Security**
- `security-review` — Vulnerability scanning, secret detection, CVE audits (from [github/awesome-copilot](https://github.com/github/awesome-copilot))

**Skills — Geospatial Domain Pack**
- `gdal` — Raster/vector CLI operations, COGs, reprojection (from [isaaccorley/geospatial-skills](https://github.com/isaaccorley/geospatial-skills))
- `geopandas` — Vector spatial data, joins, overlays, CRS transforms (from [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills))
- `geomaster` — Earth observation, remote sensing, spatial ML (from [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills))
- `design-postgis-tables` — PostGIS table architecture and spatial indexing (from [timescale/pg-aiguide](https://github.com/timescale/pg-aiguide))
- `geoparquet-validation` — GeoParquet metadata and cloud-native distribution (from [isaaccorley/geospatial-skills](https://github.com/isaaccorley/geospatial-skills))
- `geozarr` — Multidimensional geospatial raster arrays (from [isaaccorley/geospatial-skills](https://github.com/isaaccorley/geospatial-skills))
- `geospatial-frontend` — MapLibre GL and geospatial visualization (from [isaaccorley/geospatial-skills](https://github.com/isaaccorley/geospatial-skills))
- `geospatial-data-discovery` — Open geospatial data acquisition: STAC, OSM, Sentinel (AgentLayer Native)

**Skills — Data & Analytics Domain Pack**
- `exploratory-data-analysis` — Tabular profiling, missingness audits, EDA scaffolds (from [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills))
- `statistical-analysis` — Hypothesis testing, ANOVA, effect sizes, APA reporting (from [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills))
- `scientific-visualization` — Publication-ready figures, colorblind-safe palettes (from [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills))
- `networkx` — Graph analysis, centrality, community detection (from [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills))

**Skills — APIs & Open Data**
- `api-discovery` — Public API discovery and documentation verification (AgentLayer Native)
- `api-integration` — Resilient HTTP clients with backoff and rate limits (AgentLayer Native)

**Skills — AI Foundations**
- `ai-sdk` — Unified AI SDK for streaming, structured output, tool loops, RAG (from [vercel/ai](https://github.com/vercel/ai))

**Infrastructure**
- GitHub Actions CI with repository validation and router scenario testing
- Complete source attribution in `sources/SOURCES.md` with upstream commit SHAs
- 11 third-party license directories covering all vendored material
- 3 universal instruction files: engineering, simplicity, security
- 64 automated test scenarios (34 core + 30 real-world) with 100% pass rate and determinism verification

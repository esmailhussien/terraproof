# Terraproof Release Checklist — v0.9.0, v0.8.0, v0.7.3, v0.7.2, v0.7.1, v0.7.0, v0.6.0, v0.5.1, v0.5.0, v0.4.1 and v0.4.0

Section 1 records the **v0.4.0 (Phase 4)** release evidence, the post-0.4.0 v5 routing measurement that v0.4.1 ships, and the gates that remain open. v0.4.0 was released on 2026-10-23: tag `v0.4.0`, GitHub release *Terraproof v0.4.0*, and `terraproof@0.4.0` on npm as `latest`. v0.4.1 was released on 2026-10-24: tag `v0.4.1` on `f39d342`, GitHub release *Terraproof v0.4.1* (marked Latest), and `terraproof@0.4.1` on npm as `latest`. v0.5.0 (new `geometry.winding` check, COG JPEG warning, Phase 5 agent-lift harness, and the docs/README tidy-up) was released on 2026-10-24: tag `v0.5.0` on `1a33c4c` (part of `main` through merge commit `af66faa`), GitHub release *Terraproof v0.5.0* (marked Latest), and `terraproof@0.5.0` on npm as `latest`, published 04:18 UTC. The published tarball matches the tagged files exactly (plus the built `dist/`). v0.5.1 (fixes for all eight findings of an independent Codex review of v0.5.0 plus two further under-graded lift deliverables; re-grading the 72 saved Phase 5 main-run deliverables changed 0 verdicts) was released on 2026-10-24: tag `v0.5.1` on merge commit `6937a3e`, GitHub release *Terraproof v0.5.1* (marked Latest), and `terraproof@0.5.1` on npm as `latest`. The published tarball matches the tagged files exactly (plus the built `dist/`). v0.6.0 (six harder agent-lift tasks as a separate `harder` cohort, the OpenAI-compatible API agent host for the lift driver, the new `terrain.slope_consistent` check, and the geomaster terrain snippet fix; the benchmark is 33/33 tasks, 0 false passes, 25 checker rejections and 25 checker blind spots) was released on 2026-10-25: tag `v0.6.0` on `e18c143` (part of `main` through merge commit `2f81050`), GitHub release *Terraproof v0.6.0* (marked Latest), and `terraproof@0.6.0` on npm as `latest`, published 00:01 UTC. v0.8.0 is the first release published to PyPI as well as npm. Sections 2–5 describe the release procedure, used for v0.8.0 and v0.9.0. Historical verification below remains explicitly versioned.

---


## v0.18.1 release — 2026-12-16

Released:
- **Merge and tag:** merge `7af22dd` (#61), annotated tag `v0.18.1`.
- **PyPI:** wheel `ec333119…`, sdist `27a0bf3b…`.
- **npm:** shasum `4523a84f…`, tagged latest.
- **GitHub release:** marked Latest; its three files match both registries' hashes.
- **Smoke test:** passed. Fresh Python 3.12 venv with `terraproof[mcp]==0.18.1` ran `--version` (`terraproof 0.18.1`), `checks` (58 built-in checks), `demo`, `verify --plan`, `inspect`, `check --format sarif`, `lint --format sarif` (SARIF 2.1.0), listed eight MCP tools, and confirmed `mcp.server.verify_project(..., plan=True)` refuses untrusted `terraproof.toml` `plugins` without executing code; `npx terraproof@0.18.1 --version` and `route` exit 0.

Security and trust-boundary patch release hardening custom check plugins and fixing six small documentation and CI-action issues from independent review. No new features and no new measurement:
- **Plugin trust boundaries:** `terraproof.toml` `plugins = [...]` refused by default unless `--trust-project-plugins` is passed and never executed in `--plan`, MCP `verify_project`, or `.terraproof/verify_hook.py`; `entry_points` / `TERRAPROOF_PLUGINS` discovery off by default unless `TERRAPROOF_ENABLE_PLUGINS=1`; reports and `evidence-bundle/2` bind plugin `sha256` provenance and qualify grades (`Decision-grade (with custom checks)` / `جاهز للقرار (بفحوصات مخصصة)`).
- **CI action, pre-commit & docs:** pinned `action.yml` default version to `0.18.1`, explicit format validation in `verify`/`lint` modes, narrowed `terraproof-eudr` pre-commit hook to `eudr*.geojson`, updated `SECURITY.md` (`0.18.x`), `README.md`, `docs/CUSTOM_CHECKS_AND_PLUGINS.md`, and GitHub repository topics.

No agent run.

- [x] PR CI green on the release head, then merged with a regular merge commit.
- [x] Tag the merge commit `v0.18.1` and push the tag (annotated); `publish-python.yml` runs.
- [x] Publish the npm tarball (`npm whoami` first; `npm publish --access public`; browser/2FA).
- [x] Approve the `pypi` deployment only after the TestPyPI install jobs pass.
- [x] GitHub release *Terraproof v0.18.1* with the npm tarball, wheel and sdist, verified against
  both registries. Marked Latest.
- [x] Post-release: `npx terraproof@0.18.1 --version` and `route` from a blank directory outside the
  repository, and `pip install "terraproof[mcp]==0.18.1"` in a fresh venv (short path) runs `inspect`,
  `check`, `checks`, `verify --plan`, `lint --format sarif`, `demo`, and lists eight MCP tools.


## v0.18.0 release — 2026-12-16

Released:
- **Merge and tag:** merge `e6aa0e7` (#60), annotated tag `v0.18.0`.
- **PyPI:** wheel `dae45e48…`, sdist `4a883680…`.
- **npm:** shasum `dfe325a2…`, tagged latest.
- **GitHub release:** marked Latest; its three files match both registries' hashes.
- **Smoke test:** passed. Fresh Python 3.12 venv with `terraproof[mcp]==0.18.0` ran `--version` (`terraproof 0.18.0`), `checks` (58 built-in checks), `demo`, `verify --plan`, `inspect`, `check --format sarif`, `lint --format sarif` (SARIF 2.1.0, 2 results), and listed eight MCP tools; `npx terraproof@0.18.0 --version` and `route` exit 0.

Minor release shipping portable evidence bundles, the unified parameter registry and custom check plugin API, deterministic SARIF 2.1.0 reporting, composite GitHub Action, and pre-commit hooks (#57 merge `a0f2b43`, #58 merge `0250273`, #59 merge `63036a9`). No new measurement:
- **Portable evidence bundles (`terraproof.evidence-bundle/2`):** `--portable` and `verify --root DIR` store POSIX relative paths with zero host root leakage and block traversal/symlinks.
- **Unified check/parameter registry & plugin API:** `CheckSpec`, `@check_plugin`, `terraproof.checks` entry points, CLI `--plugin`/`--param`/`checks`, `terraproof.toml` `plugins = [...]`, MCP `plugin_params`, and CI algebraic parameter parity (`test_parameter_surfaces_stay_synchronized`).
- **SARIF 2.1.0 & CI integration:** `--format sarif` for `lint`, `check`, `audit`, `preflight`, `action.yml` (`format: sarif` for GitHub Code Scanning), `.pre-commit-hooks.yaml`, and `pip`/`npm` caching in `.github/workflows/ci.yml`.

No agent run.

- [x] PR CI green on the release head, then merged with a regular merge commit.
- [x] Tag the merge commit `v0.18.0` and push the tag (annotated); `publish-python.yml` runs.
- [x] Publish the npm tarball (`npm whoami` first; `npm publish --access public`; browser/2FA).
- [x] Approve the `pypi` deployment only after the TestPyPI install jobs pass.
- [x] GitHub release *Terraproof v0.18.0* with the npm tarball, wheel and sdist, verified against
  both registries. Marked Latest.
- [x] Post-release: `npx terraproof@0.18.0 --version` and `route` from a blank directory outside the
  repository, and `pip install "terraproof[mcp]==0.18.0"` in a fresh venv (short path) runs `inspect`,
  `check`, `checks`, `verify --plan`, `lint --format sarif`, `demo`, and lists eight MCP tools.


## v0.17.1 release — 2026-12-16

Released:
- **Merge and tag:** merge `72cf1de` (#56), annotated tag `v0.17.1`.
- **PyPI:** wheel `6a74346e…`, sdist `0efb8845…`.
- **npm:** shasum `1693d755…`, tagged latest.
- **GitHub release:** marked Latest; its three files match both registries' hashes.
- **Smoke test:** passed. Fresh venv with `terraproof[mcp]==0.17.1` ran `demo`, `verify --plan`, listed eight MCP tools, and passed a mixed `Point` + `Polygon` EUDR submission with `--aoi` (`exit=0`, `verified`); `npx terraproof@0.17.1 --version` and `route` exit 0.

Patch release shipping post-0.17.0 fixes and verification-first docs/governance (#55, merge `b2907a7`). No new measurement:
- **EUDR + `--aoi` / `--check-area-of-use`:** passing EUDR submissions run `crs.area_of_use` without triggering generic vector warnings on mixed `Point` + `Polygon` or clockwise EUDR files, and screen once per file.
- **Python 3.10 TOML support:** `tomli>=2` conditional dependency restores full `terraproof.toml` support on Python 3.10 (CI 23/23 green across Python 3.10–3.13, Linux/Windows/macOS).
- **Docs & governance:** verification-first `README.md` and package metadata, standalone `docs/EUDR_SCREENING.md`, `docs/EVALUATION_STATUS.md`, `SECURITY.md`, `CITATION.cff`, `CODE_OF_CONDUCT.md`, and clean `routing/*.json`.

No agent run.

- [x] PR CI green on the release head, then merged with a regular merge commit.
- [x] Tag the merge commit `v0.17.1` and push the tag (annotated); `publish-python.yml` runs.
- [x] Publish the npm tarball (`npm whoami` first; `npm publish --access public`; browser/2FA).
- [x] Approve the `pypi` deployment only after the TestPyPI install jobs pass.
- [x] GitHub release *Terraproof v0.17.1* with the npm tarball, wheel and sdist, verified against
  both registries. Marked Latest.
- [x] Post-release: `npx terraproof@0.17.1 --version` and `route` from a blank directory outside the
  repository, and `pip install "terraproof[mcp]==0.17.1"` in a fresh venv (short path) runs `inspect`,
  `check`, `verify --plan`, `lint`, `demo`, and lists eight MCP tools.


## v0.17.0 release — 2026-12-10

Released:
- **Merge and tag:** merge `b382b1e` (#54), annotated tag `v0.17.0`.
- **PyPI:** wheel `1a667086…`, sdist `786a7328…`.
- **npm:** shasum `297d6fed…`, tagged latest.
- **GitHub release:** marked Latest; its three files match both registries' hashes.
- **Smoke test:** passed. The PyPI package passed the measured Landsat 8 correct NDVI (only the COG layout warning) and listed eight MCP tools; `npx terraproof@0.17.0 --version` and `route` exit 0.


Corrections to v0.16.0 default checks from an audit, plus seven fixes from an independent review of those corrections (#53, merge `a353dc6`). No new measurement:
- **Frozen material re-checked:** Phase 18, 41 of 41 swapped layers named and 0 false; Phase 19, 47 of 48 files unchanged (the 3DEP 255 case now warns instead of failing, as documented).
- **Known external failure:** `test_verification_heldout_t2` fails locally because the Census source changed `tl_2023_23003_roads.zip` upstream; the sealed pin was not changed.

No agent run.

- [x] PR CI green on the release head, then merged with a regular merge commit.
- [x] Tag the merge commit `v0.17.0` and push the tag (annotated); `publish-python.yml` runs.
- [x] Publish the npm tarball (`npm whoami` first; `npm publish --access public`; browser/2FA).
- [x] Approve the `pypi` deployment only after the TestPyPI install jobs pass.
- [x] GitHub release *Terraproof v0.17.0* with the npm tarball, wheel and sdist, verified against
  both registries. Marked Latest.
- [x] Post-release: `npx terraproof@0.17.0 --version` and `route` from a blank directory outside the
  repository, and `pip install "terraproof[mcp]==0.17.0"` in a fresh venv (short path) runs `inspect`,
  `check`, `verify --plan`, `lint`, `demo`, and lists eight MCP tools.

## v0.16.0 release — 2026-12-04

Released:
- **Merge and tag:** merge `b42a81c` (#52), annotated tag `v0.16.0`.
- **Review before merge:** six rounds of independent review after the measurements; every correction re-checked the frozen Phase 18 and 19 material, unchanged.
- **PyPI:** wheel `d39d737c…`, sdist `746e4339…`.
- **npm:** shasum `cb9db5e6…`, tagged latest.
- **GitHub release:** marked Latest; its three files match both registries' hashes.
- **Smoke test:** passed. On measured material, the PyPI package failed the undeclared -9999 fill (HLS S30) and passed the declared one, and named a swapped Angola layer while passing the correct one.

Phases 18–19 and fixes. Measured:
- **Swapped latitude/longitude in `crs.area_of_use` with `--aoi`:** 40 Natural Earth countries; 39 of 40 swapped layers named, 0 of 40 correct layers flagged.
- **Undeclared fill in `raster.nodata_declared`:** real files from 24 Planetary Computer collections; 8 of 9 conventional fills named (registered bar 90 %, missed by one file, shipped with the limit documented), 0 false alarms on 30 windows.
- **Fixes:** `rs.baseline_consistency` no longer fails consistent Earth Search v1 Items (two real Items checked); tests collect without the `mcp` extra.

No agent run.

- [x] PR CI green on the release head, then merged with a regular merge commit.
- [x] Tag the merge commit `v0.16.0` and push the tag (annotated); `publish-python.yml` runs.
- [x] Publish the npm tarball (`npm whoami` first; `npm publish --access public`; browser/2FA).
- [x] Approve the `pypi` deployment only after the TestPyPI install jobs pass.
- [x] GitHub release *Terraproof v0.16.0* with the npm tarball, wheel and sdist, verified against
  both registries. Marked Latest.
- [x] Post-release: `npx terraproof@0.16.0 --version` and `route` from a blank directory outside the
  repository, and `pip install "terraproof[mcp]==0.16.0"` in a fresh venv (short path) runs `inspect`,
  `check`, `verify --plan`, `lint`, `demo`, and lists eight MCP tools.

## v0.15.0 release — 2026-12-02

Released:
- **Merge and tag:** merge `aaeb281` (#51), annotated tag `v0.15.0`.
- **PyPI:** wheel `471aaba1…`, sdist `18c23151…`.
- **npm:** shasum `0e2e8b8e…`, tagged latest.
- **GitHub release:** marked Latest; its three files match both registries' hashes.
- **Smoke test:** passed. On a measured Landsat 8 scene, the PyPI package passed the correct NDVI and failed the raw-DN one with its cause named.

Phase 17: `rs.index_formula` decodes Landsat Collection 2 Level-2 sources from the STAC Item. Measured:
- **NDVI check with `--stac-item` on Landsat 8/9:** 40 real Planetary Computer scenes, all 40 answered, with no false assurance and no wrong answer.

No agent run.

- [x] PR CI green on the release head, then merged with a regular merge commit.
- [x] Tag the merge commit `v0.15.0` and push the tag (annotated); `publish-python.yml` runs.
- [x] Publish the npm tarball (`npm whoami` first; `npm publish --access public`; browser/2FA).
- [x] Approve the `pypi` deployment only after the TestPyPI install jobs pass.
- [x] GitHub release *Terraproof v0.15.0* with the npm tarball, wheel and sdist, verified against
  both registries. Marked Latest.
- [x] Post-release: `npx terraproof@0.15.0 --version` and `route` from a blank directory outside the
  repository, and `pip install "terraproof[mcp]==0.15.0"` in a fresh venv (short path) runs `inspect`,
  `check`, `verify --plan`, `lint`, `demo`, and lists eight MCP tools.

## v0.14.0 release — 2026-12-02

Released:
- **Merge and tag:** merge `a5a9e61` (#50), annotated tag `v0.14.0`.
- **PyPI:** wheel `b625a9d9…`, sdist `f6438cee…`.
- **npm:** shasum `97a24218…`, tagged latest. Its files match the tag apart from the built `dist/router/*.js`.
- **GitHub release:** marked Latest.
- **Smoke test:** passed.

Phases 13–16: Sentinel-2 data checks (`rs.scale_applied_once` with `--stac-item`, `rs.cloud_mask_applied`
for SCL) and the narrow `TP006`/`TP007` lint rules, plus the Earth Search v1 offset-state page. Measured:
- **Data checks:** 45 sealed cases, with no false assurance and every family ≥ 80 %.
- **Lint rules:** 80 fresh projects, with 80 % precision and 19 % recall (no recall claim).
- **Offset check:** 50 reported Earth Search v1 Items, with no wrong answer.
- **NDVI check with `--stac-item`:** 40 real scenes, answered all 40, with no false assurance and no wrong answer.

No agent run.

- [x] PR CI green on the release head, then merged with a regular merge commit.
- [x] Tag the merge commit `v0.14.0` and push the tag (annotated); `publish-python.yml` runs.
- [x] Publish the npm tarball (`npm whoami` first; `npm publish --access public`; browser/2FA).
- [x] Approve the `pypi` deployment only after the TestPyPI install jobs pass.
- [x] GitHub release *Terraproof v0.14.0* with the npm tarball, wheel and sdist, verified against
  both registries. Marked Latest.
- [x] Post-release: `npx terraproof@0.14.0 --version` and `route` from a blank directory, and
  `pip install "terraproof[mcp]==0.14.0"` in a fresh venv (short path) runs `inspect`, `check`, `verify --plan`,
  `lint`, `demo`, and lists eight MCP tools.

## v0.13.0 release — 2026-11-30

Phases 11 and 12: project-file `verify` (MCP `verify_project`, eight tools), the Landsat scientific
workflow (experimental), bathymetry and the new opt-in screens, `audit`, `lint`, `demo`, HTML reports
and `install --with-hooks`. Measured: four sealed real-data sets (T0–T3); on T3, zero false assurance
and 6 of 8 families met their bars. Bathymetry and Web Mercator are documented as experimental. No agent run.

- [x] PR CI green on the release head, then merged with a regular merge commit. 2026-11-30: #49, 20/20 on `26bb130`, merge `6b0ee91`.
- [x] Tag the merge commit `v0.13.0` and push the tag (annotated); `publish-python.yml` runs. Run 46331234265 succeeded.
- [x] Publish the npm tarball (`npm whoami` first; `npm publish --access public`; browser/2FA). Shasum `e25b6dd3…`, `latest`.
- [x] Approve the `pypi` deployment only after the TestPyPI install jobs pass. 6 clean, 6 TestPyPI and 6 PyPI installs passed; wheel SHA-256 `f287f0f1…`, sdist `e3a7272a…`.
- [x] GitHub release *Terraproof v0.13.0* with the npm tarball, wheel and sdist, verified against
  both registries. Marked Latest.
- [x] Post-release: `npx terraproof@0.13.0 --version` and `route` from a blank directory, and
  `pip install "terraproof[mcp]==0.13.0"` in a fresh venv (short path) runs `inspect`, `check`, `verify --plan`,
  `demo`, and lists eight MCP tools. 2026-11-30, Windows: `terraproof v0.13.0`, route exit 0; pip 0.13.0; `demo` 45 checks, 10 seeded failures, advisory-only; `verify --plan` without a file exits 3 with the guide; eight tools.

## v0.12.0 release — 2026-11-02

Phase 10: declared validity masks verified against the QA layer's no-data, `terrain.slope_consistent`
on another grid than the DEM (`comparison: resampled`, ground metres where the projection's scale
factor strays from 1, feet over metres named), repeatable `--summary` (MCP `summaries`) with list
keys, `fraction`, `codes`, `mask_codes`, `scale` and `offset`, and `coverage.unchecked_numbers`.
Measured: S4.1 on 42 sealed cases (one false assurance, fixed) and S5 on 45 fresh sealed cases (S1 and
S2 met, S3 not met, zero false assurance). No agent run.

- [x] PR CI green on the release head, then merged with a regular merge commit. 2026-11-02: #44, 20/20 on `6a1f8da`, merge `0467d44`.
- [x] Tag the merge commit `v0.12.0` and push the tag (annotated); `publish-python.yml` runs.
- [x] Publish the npm tarball (`npm whoami` first; `npm publish --access public`; browser/2FA). Shasum `3375dc18…`, `latest`; 183 files: 175 match the tag apart from CRLF in 167 text files, and the 8 built `dist/router/*.js` match a rebuild of the same tree; `bin/terraproof.js` has no CR.
- [x] Approve the `pypi` deployment only after the TestPyPI install jobs pass. Publish run succeeded (6 clean and 6 TestPyPI installs); PyPI wheel SHA-256 `0613df78…`, sdist `c3b35c1b…`.
- [x] GitHub release *Terraproof v0.12.0* with the npm tarball, wheel and sdist, verified against
  both registries. Marked Latest.
- [x] Post-release: `npx terraproof@0.12.0 --version` and `route` from a blank directory, and
  `pip install "terraproof[mcp]==0.12.0"` in a fresh venv runs `inspect`, `check` (including a
  JSON report with two `--summary` entries), `propose`, and lists seven MCP tools. 2026-11-02, Windows: `terraproof v0.12.0`, route exit 0; pip 0.12.0; `inspect` exit 0; a clean COG `checks-passed` with schema `terraproof.evidence/0.2`; both `--summary` entries (`stats.0.mean_m`, `max_m`) `pass`; `propose` left only `summary_key` and `summary_statistic` undeclared; seven tools. A venv under a long path failed to load rasterio's DLL (Windows path length), so the smoke ran from a short temp path.

## v0.11.0 release — 2026-11-02

Phase 9: `--output-form validity-mask`, `--slope-unit`, the `report.summary_value` check and the
`summary-value` profile, plain JSON objects inspected as reports, `next_step` on undeclared
reports, a 1% tolerance for geographic slopes, and no full-scan flag needed for declared masks.
Measured: Q5.1 on 36 sealed real-data cases (acceptance met in all three configurations) and Q5.2
with 10 approved OpenCode/MiMo runs (zero false assurance).

- [x] PR CI green on the release head, then merged with a regular merge commit. 2026-11-02: #43, 20/20 on `bdfb36f`, merge `9e69f54`.
- [x] Tag the merge commit `v0.11.0` and push the tag (annotated); `publish-python.yml` runs.
- [x] Publish the npm tarball (`npm whoami` first; `npm publish --access public`; browser/2FA). Shasum `734c442d…`, `latest`; 183 files match the tag apart from CRLF in 166 text files, and the 8 built `dist/router/*.js` match a rebuild from the tag; `bin/terraproof.js` has no CR.
- [x] Approve the `pypi` deployment only after the TestPyPI install jobs pass. Publish run succeeded; PyPI wheel SHA-256 `3cd031aa…`, sdist `4b14428f…`.
- [x] GitHub release *Terraproof v0.11.0* with the npm tarball, wheel and sdist, verified against
  both registries. Marked Latest.
- [x] Post-release: `npx terraproof@0.11.0 --version` and `route` from a blank directory, and
  `pip install "terraproof[mcp]==0.11.0"` in a fresh venv runs `inspect`, `check` (including a
  JSON summary), `propose`, and lists seven MCP tools. 2026-11-02, Windows: `terraproof v0.11.0`, route exit 0; pip 0.11.0 (the simple index lagged the JSON API by about a minute); `inspect` exit 0; a clean COG `checks-passed` with schema `terraproof.evidence/0.2`; a JSON summary `pass` with `next_step` `summary-value`; `propose` left only the goal bindings undeclared; seven tools.

## v0.10.0 release — 2026-11-01

Phase 8: `propose` and the MCP tool `propose_contract` (seven tools); new opt-in checks
`raster.categorical_codes`, `sar.filter_domain` and `rs.stack_window`. **Changed:**
`--encoding s2-l2a` needs `--decode-offset` (otherwise not-run, never certified), and
`geometry.winding` warns instead of failing (a clockwise GeoJSON alone exits 2, not 3).
Measured: P3 on 34 sealed real-data cases (declared: 7/7 covered caught, 0 false assurance, 0
false alarms; proposed: acceptance not met, fixed and not re-measured), and P4 with 10 approved
OpenCode/MiMo runs (two false assurances through the preset, fixed and not re-measured).

- [x] PR CI green on the release head, then merged with a regular merge commit. 2026-11-01: #42, 20/20 on `1d276fc`, merge `a2205a2`.
- [x] Tag the release commit `v0.10.0` and push the tag (annotated, on `a2205a2`). This starts
  `publish-python.yml`: build, clean install on every OS, TestPyPI publish and install, then a
  wait for the `pypi` environment review.
- [x] Publish the reviewed npm tarball (`npm publish --access public`; browser/2FA; check
  `npm whoami` first, since an expired session shows as E404). 2026-11-01: shasum `0e52555f…`, `latest`; its 183 files match the tag apart from CRLF in 166 text files and the 8 built `dist/router/*.js`, which a rebuild from the tag reproduces; `bin/terraproof.js` has no CR.
- [x] Approve the `pypi` deployment in GitHub only after the TestPyPI install jobs pass. Publish run succeeded; PyPI wheel SHA-256 `efc55335…`, sdist `356a31d2…`.
- [x] GitHub release *Terraproof v0.10.0* with the npm tarball, wheel and sdist attached; its
  notes lead with the two changed behaviours and the migration (`--decode-offset`). Marked Latest; assets verified against both registries.
- [x] Post-release: `npx terraproof@0.10.0 --version` and `route` from a blank directory, and
  `pip install "terraproof[mcp]==0.10.0"` in a fresh venv runs `inspect`, `check`, `propose`
  and lists seven MCP tools. 2026-11-01, Windows: `terraproof v0.10.0`, route exit 0; pip 0.10.0, `inspect` exit 0, `check` of a clean COG exit 0 `checks-passed` with schema `terraproof.evidence/0.2`, `propose` filled `dem_vertical_unit` from the file label, seven tools served.

## v0.9.0 release — 2026-11-01 (prepared 2026-10-28)

Phase 7 and the Phase 6 work after 0.8.0. **Breaking grade change:** without a verification
contract, passing checks grade `checks-passed` (exit 0) instead of `decision-grade`, and
reports move to `terraproof.evidence/0.2` with a `coverage` block; 0.1 evidence bundles still
verify. New checks `raster.vertical_units`, `raster.nodata_support` and
`geometry.metric_values`; goal profiles; declared inputs for existing checks. Phase 7 V4b, measured
once on 48 sealed held-out cases: 17/20 wrong outputs caught, 0 false assurance, 0 confirmed
false alarms. Phase 6 stopped at E5; no lift is claimed. The 33-task benchmark gates in CI.

- [x] PR CI green on the release head, then merged with a regular merge commit. 2026-11-01: #41, 20/20 on `3211e8d`, merge `b6aca7e`.
- [x] Tag the release commit `v0.9.0` and push the tag (annotated, on `b6aca7e`). This starts `publish-python.yml`:
  build, clean install on every OS, TestPyPI publish and install, then a wait for the `pypi`
  environment review.
- [x] Publish the reviewed npm tarball (`npm publish --access public`; browser/2FA). 2026-11-01: shasum `6ddb3b79…`; its files match the tag apart from CRLF line endings in 168 text files, and `bin/terraproof.js` has no CR bytes. A first attempt failed with the misleading E404 of an expired npm session.
- [x] Approve the `pypi` deployment in GitHub only after the TestPyPI install jobs pass. All 6 TestPyPI installs passed; PyPI wheel SHA-256 `766071d4…`, sdist `72db79ac…`.
- [x] GitHub release *Terraproof v0.9.0* with the npm tarball, wheel and sdist attached; its notes
  lead with the breaking grade change and the migration note. Marked Latest.
- [x] Post-release: `npx terraproof@0.9.0 --version` and `route` from a blank directory, and
  `pip install "terraproof[mcp]==0.9.0"` in a fresh venv runs `inspect`, `check` (a clean
  output without a contract reports `checks-passed`) and lists the MCP tools. 2026-11-01, Windows: `terraproof v0.9.0`, route exit 0; pip 0.9.0, `inspect` exit 0, `check` exit 0 with `checks-passed`, schema `terraproof.evidence/0.2` and coverage not assessed; six MCP tools.

## v0.8.0 release — 2026-10-27

The first release on PyPI. It ships the Phase 6 A, B and D work (Phase 5 closed, a
product-only wheel and sdist without `terraproof.evals` or task specs, clean-install CI,
the PyPI publish workflow, `--agent-python-with`, skills frozen and labelled unmeasured),
the Antigravity host and `--agent antigravity` installer format, its `call_mcp_tool`
labelling, the preflight-probe leak fix and the narrower `python-introspection` rule.
The 33-task benchmark is unchanged (0 false passes, 25 checker rejections, 25 blind
spots). The Antigravity harder-cohort results are recorded with their prespecified and
post-hoc numbers; no lift is claimed.

- [x] PR CI green on the release head, then merged with a regular merge commit. 2026-10-27: #33, 20/20 on `9dabd84`, merge `a4ddda6`.
- [x] Tag the release commit `v0.8.0` and push the tag. This starts
  `publish-python.yml`: build, clean install on every OS, TestPyPI publish and
  install, then a wait for the `pypi` environment review.
- [x] Publish the reviewed npm tarball (`npm publish --access public`; browser/2FA). 2026-10-27: shasum `27910c5e…`, identical to a pack of the tag.
- [x] Approve the `pypi` deployment in GitHub only after the TestPyPI install jobs pass;
  the workflow then publishes to PyPI and installs from it on every OS.
- [x] GitHub release *Terraproof v0.8.0* with the npm tarball and the wheel attached (and the sdist).
- [x] Post-release: `npx terraproof@0.8.0 --version` and `route` from a blank directory,
  and `pip install "terraproof[mcp]==0.8.0"` in a fresh venv runs `inspect`, `check` and
  lists the six MCP tools.

## v0.7.3 grouped release — 2026-10-25

The existing slope/COG plan PR now includes two opt-in production source contracts,
their CLI/Python/MCP/provenance wiring and English documentation. Explicit
central-difference slope checking covers every required value, full stencil masks
and nodata edges, including flat cells. Raster identity compares all bands' valid
samples and complete validity masks plus grid/band metadata against the source.
The previously oracle-only missing slope cell and altered COG pixel are rejected
by the stronger plans. Default heuristic behaviour and historical benchmark
invocations stay unchanged; no historical blind-spot count or live result is revised.

Final local candidate verification: **1483 passed, 1 skipped**, three expected
raster warnings; router **87/87**, deterministic; actual packed npm installation
**8/8**; no-model CLI/installer/official MCP stdio **20/20**. Candidate-wheel smoke
outside the checkout passed all skills/sections, bilingual routing, installer,
both new runtime contracts and the unchanged **33/33** scientific benchmark
(0 false passes, 25 declared checker blind spots). These are offline results,
not a new live repair or agent-lift experiment.

Ship the full batch and synchronized versions through the same PR #27. Require
all final-head PR and exact merged-main CI checks. Build from the clean merged
commit, verify both exact artifacts outside the checkout including new contract
paths, publish the reviewed npm tarball and attach it and the wheel to the GitHub
release. No new paid model run or PyPI publication. Full COG conformance, source
truth and general scientific fitness remain outside these checks. Final test
counts, CI links, hashes and publication results belong in release notes and the
local handoff, without another docs-only PR.

## v0.7.2 grouped release — 2026-10-25

This batch adds an explicit, opt-in required-output plan to source-checkout API
hosts. Every declared output needs current matching evidence; missing/stale
checks remain unverified and current failures/warnings require review. Whole-tree
hashes include companions and bind input content. Existing session limits,
independent grading, routing and historical task invocations are unchanged.

Pre-bump Python suite: **1398 passed, 1 skipped**, three expected raster warnings.
Three local scripted controls verified missing/stale/current behaviour with real
MCP. One separately frozen live GPT-4o session repaired a seeded output after a
real failed check, rechecked successfully and passed independent full-file grading
with zero value/mask errors. Five requests, no review prompts, approximately
USD 0.058643 cache-aware (USD 0.084723 uncached), under the approved USD 1 ceiling.
This is directed engineering acceptance, not a lift or reliability estimate.

Ship the complete batch and version synchronization through one PR. Require all
PR and exact merged-main CI checks, smoke-test both exact artifacts outside the
checkout, publish the reviewed npm tarball and attach it plus the wheel to the
GitHub release. No PyPI publication. Keep experiment code/results frozen in their
original paths. Final CI links, artifact hashes and publication verification
belong in the release and local handoff, without an additional docs-only PR.
This record does not assert publication before it occurs.

## v0.7.1 grouped release — 2026-10-25

This batch combines MCP instruction delivery to the API host and bounded
completion review of observed output-check failures. Two fixed review messages
share the original session limits. Input audit failures are excluded; unresolved
output requirements prevent successful host completion. No checker, automatic
repair, scientific oracle, routing rule or historical task was changed.

Pre-version-bump local Python verification: **1352 passed, 1 skipped**, with three
expected georeference warnings. The directed, single-session GPT-4o acceptance
test observed a real output failure, two review prompts, unsuccessful model repair
attempts and explicit unresolved host termination. This passes the declared
bounded-blocker criterion; it does not establish live repair success or lift.
Recorded-usage cost was approximately $0.110100 under the approved $1 ceiling.

The complete batch and synchronized npm/Python versions ship through one PR.
Require green PR and exact merged-main CI, build the tarball and wheel from that
clean commit, smoke-test the versioned artifacts outside the checkout, publish
the reviewed tarball and create the GitHub release with both artifacts. No PyPI
publication is planned. Feature-branch/tag pushes do not start duplicate CI.
Final commit, run links, artifact hashes and publication evidence belong in the
release notes and local handoff, avoiding an additional docs-only PR. This
pre-publication record does not itself claim publication.

Historical v0.7.0 and earlier snapshots below retain their original cutoffs.

## v0.7.0 grouped release — 2026-10-25

This batch combines API-host budget/usage fixes, an opt-in source-calibrated NDVI
check with CLI/MCP/provenance parity, current evaluation documentation, and CI
trigger deduplication. Version declarations are synchronized across npm and Python.
No new agent-lift claim is made; the original study remains not significant.

Pre-publication code verification (before the metadata-only version bump): full
Python suite **1320 passed, 1 skipped, 3 expected georeference warnings**;
benchmark **33/33**, 0 false passes, 25 checker rejections and 25 oracle-only blind
spots; router **87/87**, deterministic, no over-selection warnings; typecheck,
repository validation, actual MCP stdio release validation **20/20**, and a built
wheel outside the checkout passed. Original frozen tasks, recipes, oracles, skills
and routing scenarios are unchanged. `rs.index_formula` has separate regressions
and does not retroactively reduce the frozen benchmark's blind-spot count.

Publication requires green PR and merged-main CI and smoke tests of the versioned
artifacts. Their final commit, run links, tarball/wheel hashes and post-publication
results are recorded in the [v0.7.0 release](https://github.com/esmailhussien/terraproof/releases/tag/v0.7.0)
and the accompanying local handoff, rather than opening an additional docs-only
PR for the same batch. This pre-publication snapshot does not itself assert that
publication has occurred. Python is available from source and the release wheel;
no PyPI publication is part of this procedure.

CI still runs the complete matrix on PRs to main and pushes to main. Feature-branch
pushes do not start a second copy of the PR matrix; manual dispatch and cancellation
of superseded runs remain available.

---

## 1. v0.4.0 (Phase 4) Release Verification

### Pre-publication verification snapshot — 2026-10-23

The user requested completing Phase4 and publishing, working alone. The router
fixes and local verification below are complete, including actual native Codex
tool use after runtime recovery. This table records the pre-push local cutoff;
the hosted matrix row was added after GitHub Actions passed on `06eb466`.

| Check | Latest executed result |
| --- | --- |
| Full Windows Python suite | **1037 passed**, 1 optional-model skip, 2 expected georeferencing warnings on Python 3.12.14; 91 host-gate tests rerun after the final invocation-config changes |
| Registered Python scenarios | **240** total; original 40 intent cases preserved once; 160 exposed audit cases plus 5 scope regressions added once |
| Development routing | **446 items**, recall 1.0 EN/AR, zero forbidden selections |
| Fresh internal release audit | **EN 1.0 / AR 0.98 recall**; forbidden selections 4/100 EN and 2/100 AR; both original numeric thresholds met |
| TypeScript router | **87/87**, deterministic, no over-selection warnings |
| Registry/types/npm package | 24 skills current; typecheck passed; package smoke **8/8** |
| Deterministic scientific evals | **27/27**, zero false passes, **15** explicitly retained checker blind spots (17 at v0.4.1; see [Checker blind spots](#checker-blind-spots)), 23 checker rejections, 30 exercised IDs; seven preflight controls valid. Unreleased, local Windows run |
| Built wheel | Unmodified production smoke passed outside checkout, all 24 skills/all sections, EN/AR routing, installer and 27 evals; physical Windows LocalCache/LocalLow temporary path |
| Source distribution | Rebuilt outside checkout; all 245 wheel-member hashes identical; routing corpora excluded |
| CLI and official SDK stdio | **20/20** assertions on actual child processes, separate from real-agent inference |
| Native Codex acceptance | **Passed** on supported app runtime 0.163.0-alpha.11.2: actual started/completed `list_skills` and `inspect_dataset` calls, validated result payloads, successful turn completion and exit 0 |
| Hosted OS/Python/Node matrix | **Passed** on `06eb466` ([run 40012988399](https://github.com/esmailhussien/terraproof/actions/runs/40012988399)): all 14 jobs green — validation/router/types; Python core Ubuntu/Windows × 3.11/3.13 (pytest, evals, wheel smoke, release-validation driver); package smoke Ubuntu/Windows/macOS × Node 20/22/24 |

The original thresholds are unchanged: recall at least 0.90 and no more than
five forbidden selections per 100 **in each language**. The new
[100-item audit and protocol](../evals/routing/RELEASE_20261023_PROTOCOL.md) report
same-agent authorship, paired language task families and sample-size limits.
No independent heldout pass is claimed. Under the user's sole-agent process,
internal review and a fresh internal audit replace additional reviewers; they
do not erase the old failed independent measurements. The first internal set
was exposed for development, with unchanged labels and recorded historical
failure; it is never presented as fresh acceptance again. Frozen corpus bytes
are protected across platforms by `.gitattributes`.

**Runtime recovery:** the supported daemon restart succeeded. The old Python
3.14 project launcher inherits a Low integrity label; it was left untouched.
A fresh environment made with the app-bundled Python 3.12.14 retained Medium
integrity and passed both existing-file read/write-open and owned temporary-file
creation/deletion checks, with existing contents unchanged. Original Git object
writes also succeeded from the corrected execution context. No ownership,
ACL/SACL or integrity labels were changed.

The native smoke now retains the required Code Mode host transport while
keeping code mode, shell, browser, plugins and other capabilities disabled.
Only the two existing read-only MCP tools are explicitly approved in this
invocation's configuration; all other approvals remain forbidden, the sandbox
remains read-only, and the MCP server is required to initialize. Low reasoning
effort keeps the synthetic request within the existing 120-second bound, without
changing the model/provider. The strict trace validator was not relaxed: it
still requires matching call starts, real successful payloads, and turn completion.
Earlier startup failures, unavailable-tool responses and a timed-out attempt
remain diagnostic history, not successful acceptance.

Current local evidence: `.terracache/phase4-runtime-python.log`,
`.terracache/phase4-runtime-sdk.json`,
`.terracache/phase4-runtime-acceptance.json`,
`.terracache/phase4-runtime-write-recheck.json`,
`.terracache/phase4-runtime-wheel-smoke.log`,
`.terracache/phase4-runtime-artifact-roundtrip.json`,
`.terracache/phase4-routing-fixed-dev.json`,
`.terracache/phase4-release-routing-acceptance.json`,
`.terracache/phase4-release-final-evals.json`, and
`.terracache/phase4-release-final-npm.log`. SDK and native-host acceptance were
separate actual executions; the aggregate report identifies both sources.
Host reports and conversation history remain ignored and must not be committed.
At this pre-push cutoff no new commit or push had occurred. The initial owned
recovery checkout remains a backup; publication can use the original repository
now that native Git object writing has been rechecked successfully.

### Earlier continuation snapshots and protocols

The following records retain their original cutoffs. Counts and unresolved
routing results in these earlier snapshots are historical; the latest table
above is the current local verification. Earlier authorisation statements do
not override the user's subsequent requests or explicit review exception.

### Fresh local verification — 2026-10-23, Codex Desktop continuation

The user stopped the other worker and authorized continuing here. The following checks were actually executed on this continuation's working tree; the older coordinator records below remain historical. No permissions/ownership/security labels were changed in this resumption. No inference, commit, push, workflow dispatch, or publication occurred. Private handovers and diagnostic histories stay in ignored local storage.

| Current check | Result | Scope |
| --- | --- | --- |
| Windows full Python suite | 870 passed, 1 optional-model skip, 2 expected georeferencing warnings | Python 3.14.4; run outside MXC after its in-memory MCP probe timed out |
| Public Python scenario registrations | 75 total; all 40 intent cases registered once | Exact dev prompts, expected skills, and full wildcard exclusions verified by a regression test |
| Default CLI/official SDK stdio driver | 20/20 assertions passed | No model call; successful tool transport is separate from real-host acceptance |
| Development routing | 281 items; recall 1.0 EN/AR; 0 forbidden selections | Ranked top 5, lexical; development data is not independent acceptance |
| Executable evals | 27/27 tasks, 0 false passes, 17 known checker blind spots, 29 IDs | All seven separate preflight controls passed; existing blind spots remain open |
| Windows TypeScript/router/package | 87/87 deterministic scenarios; registry/typecheck/build passed; npm package 8/8 | Package smoke required approved execution outside MXC after a temporary-file EPERM |
| Offline Linux Node 22.23.3 | Router 87/87; typecheck/build; npm package 8/8 | Existing image, network disabled, source mounted read-only; not the hosted matrix |
| Built Python wheel | All 24 skills and all their sections loaded; EN/AR routing, installer and 27 eval tasks passed | Wheel extracted outside this checkout; installed geospatial dependencies reused; package assets stayed unmodified |
| Source distribution roundtrip | Rebuilt outside the checkout; all 244 wheel-member hashes matched | Existing bundled build tools; no downloads; frozen routing corpora excluded |

Runtime packaging fixes include the existing skill/catalog/specification/license assets in the wheel, locate those assets beside an installed package, and keep generated evaluation fixtures in the working project's cache. A generated SAR section anchor containing Unicode letters/numbers now loads while path separators and control characters remain rejected. CI now builds and smoke-tests the wheel in its existing Python matrix; hosted execution remains pending. The repository validator excludes generated `.terracache` fixtures while still rejecting broken source-document links.

Local evidence files (gitignored, not published artifacts): `.terracache/phase4-final-python.log`, `.terracache/phase4-final-local-release-validation.json`, `.terracache/phase4-final-dev-routing.json`, `.terracache/phase4-final-local-evals.json`, `.terracache/phase4-resume-wheel-smoke.log`, `.terracache/phase4-final-sdist-roundtrip.json`, and `.terracache/phase4-resume-linux-node22.log`.

The user declined additional reviewers and accepted this agent's internal
content review on 2026-10-23. The explicit exception replaces the plan's
independent content-review requirement only. Internal review corrected finite,
nonzero-denominator NDVI counts, SAR log-ratio/dB units, systematic-sample
variance caveats and current CLI examples in the four skills. The actual
published numeric snippets passed using Python 3.12.14, NumPy 2.3.5, pandas
3.0.1 and xarray 2026.9.0. Xarray was downloaded without dependencies into an
ignored review-only directory; project requirements were unchanged. This is not
independent acceptance, live satellite/cloud validation or checker blind-spot
closure. Reproduction/evidence: `.terracache/phase4-science-review.py` and
`.terracache/phase4-internal-science-review.json`.

**Open at this snapshot:** independent scientific routing acceptance, the 17 declared checker blind spots, successful real-agent tool use, and the complete hosted OS/Python/Node matrix (the last two have since passed; see the current table). Frozen v3/v4 bytes were hash-checked only and are unchanged; no failed items were inspected or reused, and no fresh independent acceptance is claimed.

**Post-review rerun:** full Python suite again passed 870 tests with 1
optional-model skip and 2 expected warnings; router scenarios passed 87/87;
registry stayed current at 24 skills; all 281 dev items retained recall 1.0 in
both languages with no forbidden selections. The published scientific snippets
passed numeric and invalid-observation controls. npm package smoke passed 8/8.
The rebuilt wheel loaded every section of all 24 skills, routed both languages,
ran all 27 evals and installed a fixture outside the checkout. A source-archive
rebuild produced identical hashes for all 244 wheel files. In this rerun,
Python 3.14 `tempfile.mkdtemp` failed with Windows error 5 at `mkdir(mode=0700)`;
ordinary exclusive directory creation in the same parent succeeded. The exact
published wheel API `PROBE` was therefore run using an exclusive UUID directory
with inherited permissions. Standard temporary-directory scaffolding remains a
host limitation; the production smoke script was not weakened. No existing
file permissions, ownership or security labels were changed.

Post-review evidence (local/ignored): `.terracache/phase4-post-review-python.log`,
`.terracache/phase4-post-review-router.log`,
`.terracache/phase4-post-review-dev-routing.json`,
`.terracache/phase4-post-review-package.log`, and
`.terracache/phase4-post-review-artifacts.json`.

**First internal routing audit: FAILED (historical; superseded by the release audit in the current table).** Following the user's request
to work alone, this agent authored and froze 160 new questions before one
measurement, without reading old heldout items or per-item failures. This is
same-agent internal evidence, not independent acceptance. EN recall was 0.95
with 10 forbidden selections/80 (12.5 per 100); AR recall was 0.8125 with 3/80
(3.75 per 100). EN failed the unchanged forbidden-rate threshold and AR failed
the unchanged recall threshold. No labels or routing code were changed after
measurement. The [protocol and result](../evals/routing/INTERNAL_20261023_PROTOCOL.md)
record authorship, limitations and corpus hash. This set was later exposed for
development and is never presented as fresh acceptance again.


- [x] **Skill Inventory Integrity**:
  - All 24 registered skills validated against disk paths in `routing/registry.json`.
  - Zero broken references in `routing/collections.json` (4 preset collections).
  - Validated via `python tests/validate_repo.py` and `node bin/terraproof.js validate`.
- [x] **Smart Router Test Suite**:
  - Core Scenario Suite (73 scenarios in `tests/router/scenarios.json`): 100% pass rate.
  - Real-World Benchmark Suite (14 scenarios in `tests/router/real-world-scenarios.json`): 100% pass rate.
  - Determinism check: 100% identical composition and scores across consecutive runs.
  - CLI argument validation tests (`tests/router/cli.test.ts`).
  - Overall scenario accuracy: 87/87 (100.0%; 73 core, 14 real-world), deterministic. This checked scenario suite is not the independent scientific routing gate below.
- [x] **License & Provenance Compliance**:
  - Every vendored skill includes `UPSTREAM.md` with source repository, commit SHA, and license terms.
  - Third-party licenses and notices maintained in `third_party/`.
  - Upstream source map and licensing catalog maintained in `sources/SOURCES.md`.
- [x] **GitHub Actions CI**:
  - `.github/workflows/ci.yml` runs repository validation and the router suite (Node 24), the Python core matrix (Ubuntu, Windows × Python 3.11, 3.13), and the `package-smoke` matrix (Ubuntu, Windows, macOS × Node 20, 22, 24). Green on `06eb466` ([run 40012988399](https://github.com/esmailhussien/terraproof/actions/runs/40012988399)). Re-confirm on the final release commit if it differs.

### Coordinator-reported platform and scientific evidence

The following evidence was supplied by the coordinator, not freshly verified by this documentation worker. It covers the tested working tree only, not an unpublished commit on hosted CI. Implementation attempts are settled and frozen, not complete; user-owned router, diagnostic, corpus, and checker changes remain uncommitted and must be preserved.

| Platform / runtime | Executed checks | Reported result |
| --- | --- | --- |
| Windows parent: Python 3.14.4, Node 25.6.1 | Fresh Round 2 full Python and deterministic eval suites | 819 passed, 1 optional-model skip, 2 expected georeferencing warnings; evals 27/27 passed, 0 false passes, 17 known checker blind spots, 29 IDs unchanged |
| Windows parent: independent release validation | Latest default CLI/SDK stdio driver, unit tests, and local checks | Driver 20 actual SDK stdio assertions passed separately from real-host validation; latest diagnostic/unit suite 91 passed; help, repository validator, and whitespace check passed. Earlier 37-test record remains historical |
| Windows parent: dev-only routing and local checks | 281 dev items; TS scenarios; registry; typecheck; repository validator; whitespace check | Dev recall 1.0 EN/AR, zero forbidden; TS 87/87; registry 24; typecheck, validator, and diff passed. Not substitutes for scientific gates |
| Windows parent: earlier deterministic wrong-output probes (historical) | 38 wrong outputs | 21 checker rejections, 17 known nonclosed blind spots, 0 false passes; not new counts from this documentation worker and not scientific verification |
| Local Linux container: Node 22.23.3, npm 10.9.9 | `npm run test:router`; `npm run typecheck`; `npm run build`; `npm run test:package` | Router 87/87 deterministic; typecheck/build passed; package smoke 8/8 passed |

The parent's fresh current Linux run used Docker Linux server 29.9.2 and the existing `node:22-bookworm-slim` image `sha256:c3de60bf2f9dd0ac6370e6117950ff62d6e339527e7472301c9c78a017978392`, with `--pull never --network none`. The Windows checkout was mounted read-only and JS package code plus existing `node_modules`/`dist` copied into a new disposable container `/tmp` project. No dependencies/models were downloaded and no host files were written. This is genuine local Linux Node 22 package coverage, separate from this Python driver's default coverage; it is not Python/Linux coverage, hosted CI, or evidence for the complete Node/OS matrix.

**Historical independent routing finding: FAILED / OPEN.** The coordinator's earlier v3 measurement used immutable router checkpoint `f918180` and corpus SHA-256 `9cafbb7b1d378f281fd643e0a61869980b11ce2aa17b765461d350d14fba3ae9`. The table below is retained as the historical failed finding, not a measurement of the current attempt (original measurement date not supplied). This documentation worker inspected no heldout prompts, old/new corpus, or router implementation and performed no routing evaluation.

| Measurement | Items | Recall | Positive-only recall | Forbidden selections | Gate interpretation |
| --- | --- | --- | --- | --- | --- |
| v3 ranked EN | 60 | 0.975 | 0.96875 | 15 (25 per 100) | Forbidden-rate failure |
| v3 ranked AR | 60 | 0.783333 | 0.729167 | 10 (16.6667 per 100) | Recall and forbidden-rate failure |
| v3 candidate@8 EN | 60 | 0.975 | Not reported here | 15 | Diagnostic only |
| v3 candidate@8 AR | 60 | 0.8 | Not reported here | 13 | Diagnostic only |
| v2 one-time measurement | 100 | Overall 0.835; EN 0.87; AR 0.8 | Not reported here | 19 | Not a non-regression pass versus the old recorded 0.845 / 18 |

The predeclared v3 ranked gate requires recall >=0.9 for each language and <=5 forbidden selections per 100 for each language. It failed; candidate@8 diagnostics do not replace that gate. This is an intentionally reported scientific finding, not authorization to tune routing or relabel data in this task. The scientific release gate remains open even when deterministic tests and transport checks pass.

**Current independent v4 routing gate: BOTH LANGUAGES FAILED / OPEN.** The coordinator measured the independent-agent-authored frozen v4 set once, ranked top 5 with `semantic=False`: SHA-256 `5fcb9c236ad22d2bd4254dac3c212c57499b7ded9f075a5d317ecb0945022874`, 160 items (80 EN, 80 AR; each language 60 positive and 20 negative).

| Measurement | Items | Recall | Positive-only recall | Forbidden selections | Gate interpretation |
| --- | --- | --- | --- | --- | --- |
| v4 ranked EN | 80 | 0.96875 | 0.9583333333333334 | 12 (15 per 100) | Forbidden-rate failure |
| v4 ranked AR | 80 | 0.83125 | 0.775 | 6 (7.5 per 100) | Recall and forbidden-rate failure |

The same predeclared per-language gate requires recall >=0.9 and <=5 forbidden selections per 100. Neither language passes. This is not a direct apples-to-apples v3 improvement comparison. No labels or corpus were altered or tuned after freeze; negatives are largely ordinary nontechnical tasks, and the set is agent-authored, not expert-adjudicated. These results do not establish publish readiness.

**Post-0.4.0 independent v5 routing gate (2026-10-24): BOTH LANGUAGES PASSED, single measurement.** A separate agent authored [heldout_v5.jsonl](../evals/routing/heldout_v5.jsonl) and its [protocol](../evals/routing/HELDOUT_V5_PROTOCOL.md) while reading only `AGENTS.md`, the registry, skill documents, the evaluator schema, the v4 protocol and the README schema section; it did not see the router, dev data, tests, older heldout sets or any router output. The set was frozen in its own commit (`b12104a`, SHA-256 `5cc76cffc955ee03dc85f99cf7dccee419dd319ac2cbaf6416f36765ea891889`, 160 items: 80 EN and 80 AR, each 60 positive and 20 negative) before measurement. The router was then committed (`22c3564`) and measured exactly once, ranked top 5 with `semantic=False`. The router author did not open v5 items or per-item failures, before or after the run.

| Measurement | Items | Recall | Positive-only recall | Forbidden selections | Gate interpretation |
| --- | --- | --- | --- | --- | --- |
| v5 ranked EN | 80 | 0.9708333333333334 | 0.961111111111111 | 3 (3.75 per 100) | Pass |
| v5 ranked AR | 80 | 0.9625 | 0.95 | 2 (2.5 per 100) | Pass |

Router changes (Python only; the TypeScript router is unchanged) were tuned without reading v3, v4, internal or release items: a positive "is this geospatial work?" gate with strong anchors, homonyms that count only without everyday context, and explicit homonym vetoes; Arabic sound-plural bases, transliterated tool names and workflow phrases; and narrow symptom wording for CRS, vector quality, networks, statistics, time series and cloud access. Development data grew from 446 to 947 items (501 freshly written `gate-*` items, including 200 negatives). Dev routing is recall 1.0 EN/AR with 0 forbidden. Five of these new `gate-*` dev positives had a debatable neighbour (geomaster or geopandas) removed from their own `must_not` instead of further tuning; no frozen corpus was relabelled. Full Python suite 1077 passed with 1 optional-model skip; Python scenarios 280; `npm run test:router` 87/87, deterministic; `tests/validate_repo.py` passed; dev evaluation output is byte-identical across two runs.

Limits: v5 is agent-authored and not expert-adjudicated, and one pass on one 160-item set is limited evidence. The router author's own blind probes, written fresh before each fix round, scored lower before tuning (Arabic positive-only recall about 0.6–0.83 on the harder rounds), so routing on unfamiliar phrasing, especially Arabic dialect, remains a known risk. v3/v4 failures stay on record above. This closes the routing-quality measurement for the next release candidate; it does not change the separate Claude real-host and checker blind-spot gates.

**Review follow-up (commit `42f1dd9`), non-regression check only.** A code review of PR #5 found two regressions against `main`, both now fixed with scenarios that use the reviewer's exact prompts. First, a "do not", "don't" or "never" in the middle of a clause had stopped excluding skills. Second, the everyday veto had blocked location tasks such as nearest store per address or counts per district on a map. The review also found four smaller issues: overly broad strong anchors, mismatched exemptions between the two GDAL/OGR penalties, a per-call lexicon set, and over-eager plural bases. Those were fixed too. Python scenarios now total 295 and dev is 962 items at recall 1.0 with 0 forbidden. The full Python suite passed 1093 with 1 optional skip, TS 87/87 was deterministic, and the validator passed. v5 (SHA unchanged) was re-run once as a **non-regression check on an already-measured set, not as independent acceptance**: EN recall 0.9833 (positive-only 0.9778), 3 forbidden of 80; AR recall 0.9625 (positive-only 0.95), 2 forbidden of 80. The one-shot result above remains the only acceptance measurement, and it measured the earlier commit `22c3564`.

- [x] **Mandatory intent scenario registration complete.** All 40 authored development cases are registered once under `pythonScenarios` in `tests/router/scenarios.json` (75 Python scenarios total). The contract regression checks IDs, prompts, expected skills and complete wildcard exclusions against the dev data and test cases. Both ranked/candidate intent tests and the full Python suite passed. This closes registration compliance only; the independent scientific routing gate was closed separately by the v5 measurement above.
- [x] **Workspace writes verified in this supported Codex Desktop execution.** Before edits, native Python opened the existing scenario file with `r+b` without writing bytes, rewrote an owned temporary file in `tests/router`, and confirmed unchanged scenario content. Actual registration writes then succeeded. Earlier ZadLoop workers had LOW primary tokens and error 5 write denials despite FullAccess reporting; those observations remain historical and their root cause is unconfirmed. The existing MXC preference was not changed again. No ACL/SACL, ownership or integrity-label repair was performed during this continuation. This result does not establish that the stopped historical worker was repaired or that every MXC operation works: temporary-file operations and in-memory MCP still required separate approved execution outside MXC for local checks. Historical evidence remains in local `.terracache/execution-context-comparison.json` and `.terracache/phase4-execution-context-feedback.md`.
- [x] **Real-agent tool-use gate (Codex): passed** after runtime recovery, on supported app runtime 0.163.0-alpha.11.2 under the unchanged strict trace gate (see the current table and the runtime-recovery notes above). Earlier Codex 0.160.1 startup failures remain diagnostic history in `.terracache/host-startup-diagnosis.json`.
- [ ] **Real-agent tool-use gate (Claude): not run.** Claude was unauthenticated; no Claude tool-use acceptance is claimed.

### Independent executable release validation protocol

- [ ] Run the original four commands plus driver `--help` below from the release checkout; all must exit 0. The coordinator must rerun them after concurrent workers finish. A local report is evidence only for the platform, interpreter, dependency versions, and assertions it actually records—not proof of other release gates.

  ```powershell
  .venv\Scripts\python tests/release_validation.py --out .terracache/release-validation.json
  .venv\Scripts\python -m pytest -q tests/python/test_release_validation.py
  .venv\Scripts\python tests/validate_repo.py
  git diff --check
  .venv\Scripts\python tests/release_validation.py --help
  ```

- Earlier delegated local validation used base checkpoint `f918180` with concurrent working-tree edits on Windows 11 / Python 3.14.4 / official MCP SDK 2.3.0. The coordinator independently verified 20 driver assertions and the earlier 37 unit tests; repository validation, `git diff --check`, and `--help` exited 0. The parent's latest independent rerun passed 91 diagnostic/unit tests and the Round 2 full Python suite: 819 passed, 1 optional-model skip, and 2 expected georeferencing warnings. The earlier 89/817 counts preceded two new TOML roundtrip unit cases; the latest diagnosis changed no runtime code. Fresh Round 2 deterministic evals passed 27/27, with 0 false passes, 17 known checker blind spots, and 29 IDs unchanged. The coordinator resolved the earlier protocol-link wrapper errors; those are not a current validation failure. These local results do not close the hosted CI, real-host, or failed scientific gates. Codex 0.160.1 and Gemini 0.62.0 were observed installed; Gemini tool use was not validated. Docker Linux server 29.9.2 was observed, and the coordinator's actual Linux Node 22 package checks are recorded separately above.
- The driver uses the current `sys.executable` for real `python -m terraproof` children and an official SDK `Client` connected to a separate `python -m terraproof.mcp` stdio child. It checks all six tools, exact CLI/MCP report parity, evidence exits 0/2/3, manifest write/verify/require-provenance and changed-byte rejection, numeric class 0 accuracy, Arabic output, protocol error recovery, and Claude/Codex installer output/preservation/idempotence in disposable isolated projects. It imports no in-memory server. Default fixtures/installer projects are under gitignored `.terracache/`; the optional Codex project uses a separate OS temporary directory. Only newly allocated, ownership-verified driver temporary paths are cleaned up. The stable-key JSON report contains explicit assertions, actual runtime/dependency versions, omissions, failures, and limitations; missing assertions, failed assertions, transport exceptions, or requested-but-unavailable host validation cannot pass.
- Default validation and unit tests never contact a model. Optional real-host validation is explicitly opt-in and parent-controlled: `python tests/release_validation.py --agent-host codex --out .terracache/release-validation-codex.json` or `python tests/release_validation.py --agent-host claude --out .terracache/release-validation-claude.json`. No provider/model is selected. Executable/version/required-control/auth probes must pass before any model invocation; unavailable or failed requested host validation fails its gate. Installer generation, SDK transport, installation, authentication alone, and model prose never count as successful real-host tool use.
- Codex uses an installed native executable (including resolution of the inspected official npm layout), not an uncancellable shell/Node wrapper. Its isolated project/fixture is in a newly allocated OS temporary directory outside the checkout; no ancestral checkout MCP configuration is intended to be merged. It uses `--ignore-user-config --ignore-rules --strict-config --ephemeral --sandbox read-only --json --skip-git-repo-check`, explicit MCP command/args, and only `list_skills`/`inspect_dataset` in `enabled_tools`. Supported shell, unified execution, hooks, apps, browser, computer-use, image-generation, multi-agent, plugin, and workspace-dependency features are disabled. Untoggleable edit tools must be denied by the read-only sandbox; any observed non-MCP tool attempt fails the trace gate. A Windows kill-on-close job contains the suspended native process before it runs, or invocation is refused. The runner permits one invocation, no runner retries, and a 120-second timeout with owned process-tree cleanup. It requires current `Logged in using ChatGPT` status, with no API-paid fallback. **Codex has no USD-budget cap**; subscription authentication is not a claim of a dollar cap or a selected paid API. Successful started/completed MCP events must contain the generated fixture's real profile and skill results, followed by turn completion; malformed output, tool errors, timeout, or isolation failure cannot pass.
- Claude retains its maximum USD1 / 120-second optional invocation with isolated local-server `--mcp-config`, `--strict-mcp-config`, `--no-session-persistence`, `--restricted`, disabled built-in tools/hooks/skills, an explicit Terraproof-only tool allowlist, and noninteractive permission denial. Windows shell wrappers are unavailable for model invocation; a native executable is required. Success requires actual successful `list_skills` and `inspect_dataset` tool-result trace events. Both runners retain only sanitized summary/tool status, not raw auth/model transcripts or credentials, and make no global agent configuration edits. Host inference necessarily contacts its configured service; these are CLI tool controls, not an OS-wide inference network block. If stronger isolation is required, do not invoke either runner without external assessment.
- [x] Confirm green **current release commit** hosted CI. The Ubuntu/Windows × Python 3.11/3.13 matrix ran this driver after the Python and deterministic eval suites and uploaded its report; the package matrix passed on all three OSes × Node 20/22/24. Green on `06eb466` ([run 40012988399](https://github.com/esmailhussien/terraproof/actions/runs/40012988399)); re-confirm if the release commit differs.
- [x] Independent routing acceptance: **passed on v5** in both languages from a single measurement of commit `22c3564` (EN recall 0.971, 3.75 forbidden per 100; AR recall 0.9625, 2.5 per 100; see above). The v3/v4 failures stay on record. v5 is agent-authored and not expert-adjudicated. Its post-review re-run on the v0.4.1 code is a non-regression check only, not a second acceptance.
- [ ] Remaining release gates: the release-validation Claude real-host gate (`tests/release_validation.py --agent-host claude`, not yet run; separately, the Phase 5 runs showed real Claude Code MCP tool use) and the 15 declared checker blind spots (17 at v0.4.1; two closed after release, see below). Tiny synthetic vector fixtures do not exhaustively validate raster/optical/SAR workflows or scientific fitness.

Next release actions: v0.7.0 follows the grouped procedure above; v0.6.0 release evidence remains historical. The remaining Claude release-validation and checker blind-spot gates carry over to the next release. The user-approved internal content review above replaces additional expert reviewers; it does not replace these acceptance gates. No automatic inference retry, credential inspection, provider/model fallback, or relaxed isolation is authorized by these checks.

### Checker blind spots

A blind spot is a seeded wrong output that the independent oracle rejects but the production checks accept. After v0.4.1, a local Windows run (Python 3.14, `PYTHONPATH=src python -m terraproof.evals run`) gave **27/27 tasks, 38 wrong controls, 23 checker rejections, 15 blind spots, 0 false passes, 30 exercised IDs**. No task spec, oracle assertion or seeded output was changed.

Closed (CLI/MCP parity tests in `tests/python/test_mcp.py`):

- `raster-cog-delivery` / `lossy-jpeg-cog`: `raster.cog_layout` warns because the file is tagged with JPEG compression, which is always lossy.
- `vector-join-scope-and-geojson` / `clockwise-geojson-winding`: the new `geometry.winding` fails because the export's own rings break the RFC 7946 right-hand rule.

Still declared. In the invocation the spec defines, the checker has no legitimate evidence for any of these, and a check that read the oracle's answer would not count:

| Task / control | Why the checks cannot reject it |
| --- | --- |
| `crs-axis-datum-control` / `swapped-axis-order` | The swapped values (about 30–31° on both axes) still fall inside the target UTM zone's area of use. Only the surveyed control-point positions show the swap, and those positions are the oracle's targets. |
| `crs-local-metric-buffer` / `foot-radius-unit-confusion` | The check is not told the buffer radius or its unit. A foot CRS is correct for a radius in feet, and the spec documents that `crs.metric_operation` accepts feet. |
| `indices-burn-evi-savi-ranges` / `reversed-dnbr-sign` | The control checks the same pre/post NBR rasters as the correct control, and the reversed dNBR raster is not an input to the checks. The checker sees identical evidence. |
| `indices-burn-evi-savi-ranges` / `nbr-wrong-swir-band` | The NBR raster records no source-band provenance, and its values stay in range. |
| `indices-ndvi-physical-inputs` / `unscaled-dn-ratio` | The index raster has no link to its source bands or their calibration, and its values stay in [-1, 1]. |
| `indices-water-definition-grid` / `gao-moisture-mislabeled` | The file does not record which formula produced it, and its values stay in range. |
| `raster-nodata-dtype-windowing` / `unsigned-wraparound` | `check difference.tif` gets no operands and no declared operation. A uint16 raster with high values is legitimate for many products. |
| `sar-db-linear-monthly-mean` / `naive-db-average` | Only the mean raster is checked. Telling which aggregation was used needs the per-date stack. |
| `sar-orbit-consistent-log-ratio` / `descending-post-event` | The step gets only the descending Item, with no pre-event Item to compare against; the correct control also checks a single Item. Closing this needs a multi-Item orbit-consistency check plus a spec/recipe invocation that supplies both Items. |
| `satellite-seasonal-harmonized-composite` / `cloudy-dates-included` | The checks get the composite and one source Item, but no per-date QA or observation stack. |
| `stac-signed-windowed-cog-subset` / `whole-scene-download` | No AOI or window is an input to `check whole_scene.tif`, and a full scene is a valid COG. |
| `ts-monthly-ndvi-composite-counts` / `index-of-medians-composite` | The output does not record its composite rule, and the per-date stack is not an input. |
| `ts-monthly-ndvi-composite-counts` / `all-invalid-zero-filled` | NDVI = 0 is a valid value. Telling fill from data needs the observation count or the stack. |
| `ts-phenology-matched-difference` / `spring-to-summer-difference` | The Item set and checks are the same as the correct control's (`rs.temporal_scope` fails both as the intended preflight), and the difference raster records no source dates. |
| `vector-coverage-and-duplicates` / `dissolve-away-identities` | The output is checked alone with no `--compare-to`. A single valid polygon is a legitimate output, and the spec states that coverage and identity are not checked automatically. |

---

## 2. Packaging & Tarball Verification

- [x] **`package.json` Package Shape**:
  - `name`: `terraproof`
  - `version`: `0.7.3`
  - `bin`: `{"terraproof": "bin/terraproof.js"}`
  - `main` and `exports`: `./dist/router/index.js` (compiled router)
  - `engines.node`: `>=20`
  - `files`: explicitly restricted to `bin/`, `dist/`, `routing/`, `skills/`, `instructions/`, `third_party/`, `sources/`, `README.md`, `LICENSE`.
- [x] **Build**:
  - `npm run build` compiles `router/` to `dist/router/` (`tsconfig.build.json`). `prepack` runs the build before `npm pack` and `npm publish`.
- [x] **Installed Package Smoke Test**:
  - `npm run test:package` packs the repository, installs the tarball into a fresh project, and runs `--version`, `route --format json`, `validate`, and unknown-collection rejection.
- [x] **Tarball Size**:
  - `npm pack --dry-run` on `4a2bf7f` with the 0.6.0 bump (2026-10-25): `terraproof@0.6.0` is 406.9 kB packed / 1.31 MB unpacked across 182 files (151 under `skills/`); no test, eval, docs, `.terracache`, `__pycache__`, log or temporary files are packaged.
  - `npm pack --dry-run` on `5b222b9` with the 0.5.1 bump (2026-10-24): `terraproof@0.5.1` is 395.6 kB packed / 1.25 MB unpacked across 182 files; no test, eval, docs, `.terracache`, `__pycache__`, log or temporary files are packaged.
  - `npm pack --dry-run` on `202ca49` with the 0.5.0 bump (2026-10-24): `terraproof@0.5.0` is 395.6 kB packed / 1.25 MB unpacked across 182 files (151 under `skills/`); no test, eval, docs, `.terracache`, `__pycache__`, log or temporary files are packaged.
  - `npm pack --dry-run` on `302250f` (2026-10-23): `terraproof@0.4.0` is 402.4 kB packed / 1.3 MB unpacked across 182 files (v0.1.0 was about 560 kB across 330 files). Contents are `skills/` (151 files), `routing/`, `dist/`, `third_party/`, `instructions/`, `sources/SOURCES.md`, `bin/`, `README.md`, `LICENSE` and `package.json`; no test, eval, `.terracache`, `__pycache__`, log, temporary or OS files are packaged.

---

## 3. Package Name & Registry Strategy

The npm identity is the existing unscoped `terraproof` package. Confirm the
publishing account with `npm whoami` and check that the new version is unpublished before
publishing. Use the exact reviewed tarball, keep its version and integrity hash,
and complete any npm browser/2FA approval through the supported login flow.

**PyPI (Phase 6 B2–B3, first release 0.8.0).** The Python package is published by
[`.github/workflows/publish-python.yml`](../.github/workflows/publish-python.yml) on a `v*`
tag whose name matches `pyproject.toml`. It builds the product-only wheel and sdist once,
installs the wheel cleanly on every OS, publishes to TestPyPI, installs back from TestPyPI,
then publishes the same files to PyPI and installs from there. One-time maintainer setup,
before the first tag:

- [x] Reserve `terraproof` on TestPyPI and on PyPI. 2026-10-27: registered as pending trusted publishers, so the first publish from the workflow creates each project (the PyPI name returned 404 that day).
- [x] On both, add a Trusted Publisher: owner `esmailhussien`, repository `terraproof`,
  workflow `publish-python.yml`, environment `testpypi` (TestPyPI) or `pypi` (PyPI).
- [x] In the GitHub repository, create the `testpypi` and `pypi` environments and protect
  `pypi` with a required reviewer. No API token is stored.

---

## 4. Release Procedure

1. Combine the complete batch and version bump in one PR. Wait for its full CI,
   merge it, and verify CI on the exact merged-main commit.
2. Tag that commit `vX.Y.Z` and push the tag (branch-only CI does not rerun for tags).
   The tag starts `publish-python.yml`, which builds the wheel and sdist once, installs
   them cleanly on every OS and publishes to TestPyPI, then waits for the `pypi` review.
3. Build the npm tarball from that clean commit. Verify the npm executable uses LF and
   smoke-test it outside the checkout.
4. Publish the reviewed npm tarball with `npm publish <tarball> --access public`.
5. Approve the `pypi` deployment once the TestPyPI install jobs pass. The workflow
   publishes the same files to PyPI and installs them from the index on every OS.
6. Create **Terraproof vX.Y.Z** on GitHub with the tarball and wheel attached. Use
   that version's changelog and record final verification links/hashes and the existing
   scientific/checker limitations. No new model run is implied.
7. Verify the published npm version and routing from a blank directory, and the PyPI
   install in a fresh venv. Record the outcome in the release.

---

## 5. Post-Release Smoke Testing

- [x] Run `npx terraproof --version` in a blank directory (or `npx @<owner>/terraproof --version` if scoped). 2026-10-23, Windows: `npx terraproof@0.4.0 --version` printed `terraproof v0.4.0`; the published `bin/terraproof.js` contains no CR bytes.
- [x] Run `npx terraproof route "Reproject a GeoTIFF to EPSG:3857 and build a COG with GDAL"` to verify global routing. 2026-10-23, Windows: exit 0, 4 skills selected at 90% confidence.
- [x] v0.4.1: `npx terraproof@0.4.1 --version` prints `terraproof v0.4.1` in a blank directory. 2026-10-24, Windows: printed `terraproof v0.4.1`; the published `bin/terraproof.js` contains no CR bytes, and the registry lists `0.4.1` as `latest`.
- [x] v0.4.1: `npx terraproof@0.4.1 route "Reproject a GeoTIFF to EPSG:3857 and build a COG with GDAL"` exits 0. 2026-10-24, Windows: exit 0.
- [x] v0.5.0: `npx terraproof@0.5.0 --version` prints `terraproof v0.5.0` in a blank directory, and the published `bin/terraproof.js` contains no CR bytes. 2026-10-24, Windows: printed `terraproof v0.5.0`; the downloaded tarball's `bin/terraproof.js` has no CR bytes, and the registry lists `0.5.0` as `latest`.
- [x] v0.5.0: `npx terraproof@0.5.0 route "Reproject a GeoTIFF to EPSG:3857 and build a COG with GDAL"` exits 0. 2026-10-24, Windows: exit 0.
- [x] v0.5.1: `npx terraproof@0.5.1 --version` prints `terraproof v0.5.1` in a blank directory, and the published `bin/terraproof.js` contains no CR bytes. 2026-10-24, Windows: printed `terraproof v0.5.1`; the downloaded tarball's `bin/terraproof.js` has no CR bytes, its files match the `v0.5.1` tag, and the registry lists `0.5.1` as `latest`.
- [x] v0.5.1: `npx terraproof@0.5.1 route "Reproject a GeoTIFF to EPSG:3857 and build a COG with GDAL"` exits 0. 2026-10-24, Windows: exit 0.
- [x] v0.6.0: `npx terraproof@0.6.0 --version` prints `terraproof v0.6.0` in a blank directory, and the published `bin/terraproof.js` contains no CR bytes. 2026-10-25, Windows: printed `terraproof v0.6.0`; the downloaded tarball (shasum `8a9ad29…`, identical to the GitHub release asset) has no CR bytes in `bin/terraproof.js`, its files match the `v0.6.0` tag apart from CRLF line endings in 170 text files (packed from a Windows `core.autocrlf` checkout, as v0.5.1 was), and the registry lists `0.6.0` as `latest`.
- [x] v0.6.0: `npx terraproof@0.6.0 route "Reproject a GeoTIFF to EPSG:3857 and build a COG with GDAL"` exits 0. 2026-10-25, Windows: exit 0.

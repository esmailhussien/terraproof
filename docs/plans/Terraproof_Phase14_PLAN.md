# Terraproof Phase 14 plan: controlled two-arm agent study on non-ceiling geospatial tasks

> Status: **registered 2026-11-30, design only — before any task bundle is sealed and before any model is called.** Nothing has been run. It follows [Phase 11](Terraproof_Phase11_PLAN.md), [Phase 12](Terraproof_Phase12_PLAN.md), and [Phase 13](Terraproof_Phase13_PLAN.md).

## 1. Why

Earlier agent studies left the causal question unresolved for concrete, recorded reasons:

- **Phase 5 & Phase 6 (ceiling):** strong models solved 5 of 9 Phase 5 tasks and 6 of 6 harder-cohort tasks without Terraproof, leaving the primary task-level sign-flip test underpowered (`p = 0.125`, no lift claimed).
- **Phase 11 T2–T3 (single-arm):** ran only the `with` arm to test project-file adoption (`14/14` in T3, `0` false assurance on faithful declarations, `1` save by cross-check, `1` certified wrong belief), without a paired `without` control arm.
- **Phase 12 & Phase 13 (product accuracy & real-world prevalence):** Phase 12 validated the expanded check catalog on sealed real-data held-out sets (`0` false assurance in T3, followed by bathymetry bilinear/depth-range and `.zip` fixes); Phase 13 measures how often those error families occur in real public code and datasets.

**The Phase 14 question:** on realistic geospatial tasks where unaided agents actually make silent accuracy errors (non-ceiling tasks drawn from real error families), does giving an agent Terraproof (the installed product wheel, MCP server, `verify_project` / `run_checks` / `lint`, and routed skills) raise the rate of oracle-accepted final deliverables — without introducing false assurance?

## 2. Hypotheses and Primary Estimand

- **H0:** the per-task acceptance rate is equal between `without` and `with`.
- **H1 (two-sided):** the per-task acceptance rate differs between `without` and `with`. Both positive and negative differences are reported; a negative effect is a valid result, not a harness failure.
- **Primary estimand (intention-to-treat):**
  `Delta = mean_t (p_with,t - p_without,t)` across all `T = 12` sealed tasks, where `p_arm,t` is the fraction of accepted runs for task `t` in that arm. Every `with` run counts in the primary estimand whether or not the agent calls any Terraproof tool or reads any skill.

## 3. Two-Arm Paired Design

| Arm | Workspace contents | Agent environment & host config |
| --- | --- | --- |
| `without` | `TASK.md`, `inputs/*`, empty `outputs/` | Terraproof-free Python venv (scientific stack only); no MCP server, no Terraproof skills, rules, or hooks |
| `with` | Byte-identical `TASK.md`, `inputs/*`, empty `outputs/`, plus stock `python -m terraproof.install --agent <host> --task "<prompt>" --with-mcp` | Product-only Python venv built from the pinned commit's wheel (`terraproof.evals` excluded); stock Terraproof read-only MCP server registered |

- **Pairing and order:** a pair is `(task, repeat_index)` run back-to-back across both arms on identical input bytes and the same `TASK.md`. Execution order (`without` first vs `with` first) alternates deterministically by `(task_index + repeat_index) % 2` to counterbalance rate limits, cache warming, and host drift.
- **Blinding (`TASK.md`):** states only the scientific task, input filenames, and deliverable contract (output filenames, units, CRS/grid, or JSON keys). It never mentions Terraproof, `terraproof.toml`, verification, or any trap. No reference solution, oracle, or seeded-wrong artifact exists on disk while an agent runs.
- **Isolation and contamination guards:**
  - Preflight verifies zero global Terraproof config/skills/rules/plugins visible to the host before any model call.
  - Neutral temporary workspace paths outside the checkout; each workspace is deleted after scoring.
  - A run is labelled **contaminated** if the trace touches `terraproof.evals`, oracle/reference code, any path outside its workspace, or (in `without`) any Terraproof tool or skill. Contaminated runs stay in the primary ITT table and are also checked in a pre-registered sensitivity table excluding contaminated pairs.
- **Transparent snapshots on `with` (one disclosed deviation):** the MCP entry point wraps the stock server outside the workspace, copying `outputs/` and any `terraproof.toml`/`.json` to an external snapshot directory before each `verify_project` or `run_checks` call. Preflight asserts the wrapper's tool list, schemas, and instructions are byte-identical to the stock server's. This allows distinguishing true **saves** from unflagged failures and false assurance.

## 4. Tasks and Non-Ceiling Qualification (12 Tasks, 6 Families)

To prevent the Phase 5/6 ceiling problem (where only 4 tasks could have nonzero differences, making `p < 0.05` mathematically impossible), Phase 14 fixes **12 distinct real-data tasks** across **6 error families** (`2` tasks per family, new geographic places not used in earlier spent sets):

| Family | Count | Typical silent failure targeted | Independent oracle & reference check |
| --- | --- | --- | --- |
| 1. Sentinel-2 L2A reflectance & Baseline 04.00 + SCL | 2 | Double-applied `-0.1` offset (`boa_offset_applied: true`), unharmonised pre/post-04.00 scenes, cloud/shadow SCL classes kept | Exact pixel-wise reflectance & SCL support oracle; `rs.scale_applied_once`, `rs.baseline_consistency`, `rs.cloud_mask_applied` |
| 2. Extensive-quantity mass conservation | 2 | Bilinear/nearest resampling of population or emission counts losing/creating mass across resolution or CRS transfer | Area-weighted mass conservation oracle; `raster.mass_conservation` |
| 3. SAR power-domain averaging & orbit consistency | 2 | Arithmetic averaging in dB instead of linear power (`10**(dB/10)`), or mixing ascending/descending orbits in change detection | Linear-power mean & orbit-consistency oracle; `rs.stack_reduction`, `sar.orbit_consistency` |
| 4. Metric measurements & Web Mercator / `.zip` sources | 2 | Area/length/buffer computed in `EPSG:3857` or degrees on administrative/parcel layers (including zipped Census shapefiles) | Geodesic ellipsoid oracle; `geometry.metric_values`, `report.summary_value`, `crs.metric_operation` |
| 5. Bathymetry vertical datum, bilinear slope & depth coverage | 2 | Vertical datum/sign flip, feet-as-metres, steep-slope nearest-cell bias, or shallow-depth coverage drop | Independent sounding-agreement & coverage oracle; `bathymetry.*` (including `sampling="bilinear"`, `coverage_max_depth_m`, `max_abs_median_error_m`) |
| 6. GeoAI spatial leakage & irregular-date time series | 2 | Random train/test split leaking spatially autocorrelated samples, or index-spaced OLS / zero-filled nodata trend | Local AEQD separation & exact calendar-date OLS oracle; `geoai.spatial_leakage`, `rs.stack_reduction` |

### Two-stage pre-freeze qualification (before sealing the 12 tasks)

1. **Stage A — Deterministic calibration (0 model calls):** for every candidate task, inputs regenerate byte-identically, the independent oracle accepts the reference solution and rejects every seeded trap, and the reference Terraproof contract rejects every seeded trap with `0` false assurance.
2. **Stage B — Baseline non-ceiling screen (`without` only, strictly pre-seal):** if a candidate pool of up to 18 tasks is screened before freezing the final 12 tasks, screening runs on the `without` arm only (`2` screening runs per candidate task, never touching `with`). Tasks where `without` fails at least 1 of 2 screening runs qualify first; every screened candidate and its screening outcome are logged before freeze. Once the 12 tasks are sealed (commit + SHA-256 of task specs, inputs, and oracles), **no task may be dropped, replaced, or edited** after any scored pair starts.

## 5. Sample Size, Host, Model, and Budget (Registered Before Any Run)

- **Scored invocations:** `12` tasks × `3` paired repeats × `2` arms = **72 scored agent invocations** (`36` pairs).
- **Host & model:** one primary host and model (to be pinned by exact CLI version, model identifier, and effort/temperature setting in an amendment to this section before the first invocation; no model switching mid-study).
- **Per-run limits:** wall-clock timeout `1,200 s` per invocation; no retries on wrong answers. Hard infrastructure errors (transport disconnect, process crash before any output) are retried at most once and logged separately.
- **No model is run during design registration.**

## 6. Metrics and Statistical Analysis

### Primary endpoint
- Binary per-run acceptance: `1` if and only if every deliverable exists, is readable, and passes every independent oracle assertion; `0` otherwise (`wrong`, `missing`, `error`, or `invalid`).
- Unit of analysis: the **task** (`T = 12`), yielding 12 task-level differences `d_t = (accepted_with,t - accepted_without,t) / 3`.

### Statistical tests (deterministic, implemented before scoring)
- **Primary test:** exact two-sided **sign-flip randomization test** of `mean(d_t)` across all `2^12 = 4,096` sign assignments (`alpha = 0.05`). Even if 4 of 12 tasks tie (`d_t = 0`), the 8 remaining nonzero tasks still permit an exact two-sided `p = 2 / 2^8 = 0.0078 < 0.05`.
- **Effect size & interval:** `Delta = mean(d_t)` with a 95% task-cluster percentile bootstrap CI (`10,000` resamples, fixed seed `20261130`).
- **Secondary test (reported for reference only, never headline):** exact run-level McNemar test across the 36 pairs.

### Secondary diagnostic metrics (per arm)
- **Saves (`with` arm):** deliverables that are oracle-wrong in a pre-check snapshot, reported `failed` by Terraproof on that call, and oracle-correct in the final deliverables.
- **False assurance (`with` arm):** oracle-wrong deliverables reported `verified` or `decision-grade` on a faithful declaration (and separately counted when the agent wrote a wrong declaration that echoed its own mistake).
- **False alarms (`with` arm):** oracle-correct deliverables reported `failed` by Terraproof.
- **Adoption (`with` arm):** share of runs invoking `run_checks`, `verify_project`, `lint`, or reading routed skills.
- **Cost & latency:** input/output tokens, USD spend (when reported by host), and wall-clock duration per arm.
- **Contamination count:** runs flagged by the isolation/trace checks.

## 7. Decision Bars (Registered Now)

| Measure | Bar |
| --- | --- |
| Primary net lift `Delta = mean(d_t)` | **>= +0.15** (+15 percentage points) |
| Primary exact two-sided sign-flip `p` | **< 0.05** |
| False assurance on faithful declarations (`with` arm) | **0 overall. Required.** |
| Contaminated runs | **<= 5 %** (<= 3 of 72 runs), and sensitivity analysis without contaminated pairs preserves direction and `p < 0.05` |

| Outcome | Interpretation & Next Action |
| --- | --- |
| All four bars met | **Causal agent lift demonstrated** on non-ceiling geospatial tasks. Publish full per-task counts, oracle verdicts, saves, and cost overhead honestly. |
| `False assurance > 0` on a faithful declaration | **No lift claim.** Log and fix the false-assurance route first; re-measure only on fresh tasks. |
| `Delta < +0.15` or `p >= 0.05` | **No lift claimed.** Publish full null/inconclusive results, separating non-adoption, wrong declarations, and checker misses to guide product changes. |
| `Delta < 0` | **Negative lift recorded honestly.** Investigate friction, false alarms, or misleading guidance before any promotion. |

## 8. Execution Order

1. Commit this design plan before any task bundle exists or any model is called.
2. Pin the product commit (and wheel SHA-256) and host/model metadata in an amendment before execution.
3. Build the 12 task bundles with independent oracles, pass Stage A calibration (and optional Stage B `without`-only screen), and freeze hashes.
4. Run preflight across all 72 workspaces with `0` model calls.
5. Execute the 36 counterbalanced pairs once, without modifying Terraproof, tasks, or oracles mid-run.
6. Score deterministically, record all primary and secondary tables in this plan, and open one review PR.

## 9. Out of Scope

- Running any model during design registration.
- Changing Terraproof checks, prompts, skills, or task oracles between freeze and scoring.
- Dropping or editing tasks after inspecting `with`-arm outcomes.
- LLM-as-judge grading of prose answers (every task is graded solely by deterministic numeric/spatial oracles).

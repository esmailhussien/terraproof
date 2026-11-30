# Terraproof Phase 14 plan: controlled two-arm agent study on non-ceiling geospatial tasks

> Status: **registered 2026-11-30, design only — before Phase 13 results are in, before any task bundle is built, and before any model is called.** Nothing has been run. It follows [Phase 11](Terraproof_Phase11_PLAN.md), [Phase 12](Terraproof_Phase12_PLAN.md), and [Phase 13](Terraproof_Phase13_PLAN.md).

## 1. Why

Earlier agent studies left the causal question unresolved for concrete, recorded reasons:

- **Phase 5 & Phase 6 (ceiling):** strong models solved 5 of 9 Phase 5 tasks and 6 of 6 harder-cohort tasks without Terraproof, leaving the primary task-level sign-flip test underpowered (`p = 0.125`, no lift claimed).
- **Phase 11 T2–T3 (single-arm):** ran only the `with` arm to test project-file adoption (`14/14` in T3, `0` false assurance on faithful declarations, `1` save by cross-check, `1` certified wrong belief), without a paired `without` control arm.
- **Phase 12 & Phase 13 (product accuracy & real-world prevalence):** Phase 12 validated the check catalog on sealed real-data held-out sets (`0` false assurance in T3); Phase 13 measures which error families actually occur, and matter, in real public geospatial code and datasets.

**The Phase 14 question:** on realistic geospatial tasks drawn from real error families observed in Phase 13 — specifically tasks where unaided agents actually make mistakes on their own — does giving an agent Terraproof (the installed product wheel, MCP server, `verify_project` / `run_checks` / `lint`, and routed skills) raise the rate of oracle-accepted final deliverables without introducing false assurance?

## 2. Hypotheses and Conditional Primary Estimand

- **H0:** the per-task acceptance rate is equal between `without` and `with`.
- **H1 (two-sided):** the per-task acceptance rate differs between `without` and `with`. Both positive and negative differences are reported; a negative effect is a valid result, not a harness failure.
- **Conditional primary estimand (intention-to-treat on non-ceiling tasks):**
  `Delta = mean_t (p_with,t - p_without,t)` across all `T = 12` sealed tasks, **conditional on the non-ceiling task population** — that is, tasks drawn from Phase 13's real error families where unaided baseline agents demonstrably make mistakes on their own (screened on `without` only before freeze, §4). This estimand measures causal lift on mistake-prone geospatial tasks; it does **not** claim unconditional lift across easy tasks where unaided agents are already at ceiling, and any report must state that scope explicitly.
- Every `with` run counts in `Delta` whether or not the agent invokes any Terraproof tool or reads any skill (intention-to-treat).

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

## 4. Error Families, Independent Author, and Qualification (12 Tasks)

### 4.1 Error families come from Phase 13 results
- **No error family is pre-selected here.** The error families for Phase 14 are determined **after Phase 13 is scored**, strictly from the real, consequential error families observed in Phase 13's public code and dataset strata.
- Once Phase 13 closes, an amendment records the chosen families (target: `12` distinct real-data tasks distributed evenly across the top observed consequential families, using new public places and datasets not present in earlier spent sets) **before any Phase 14 task is authored**.

### 4.2 Independent task & oracle author
- Every task brief, `fetch.py`, reference builder, and independent `oracle.py` is written by an **independent author** who:
  - receives only the Phase 14 task-authoring brief and the list of error families from Phase 13;
  - **never reads `src/terraproof/`, `evals/`, `skills/`, or earlier plans**;
  - **never runs Terraproof** during task or oracle authoring.
- Oracles use only standard scientific libraries (`numpy`, `pyproj`, `shapely`, `pyogrio`, `rasterio`, stdlib) and never import `terraproof`.

### 4.3 Two-stage pre-freeze qualification (no selection on Terraproof)
- **No task's inclusion may depend on whether Terraproof catches its errors.** Filtering tasks by whether Terraproof detects the mistake would bias the study toward Terraproof; whether Terraproof flags an agent's mistake is part of what the experiment measures.
1. **Stage A — Deterministic oracle calibration (0 model calls):** for every candidate task, (a) inputs regenerate byte-identically across two runs, (b) the independent oracle accepts the author's reference deliverables, and (c) the independent oracle rejects the author's seeded-wrong deliverables and echoed inputs. Nothing in Stage A runs Terraproof.
2. **Stage B — Baseline non-ceiling screen (`without` arm only, strictly pre-seal):** to ensure the conditional estimand is measured on tasks where unaided agents actually err, a candidate pool of up to `18` calibrated tasks may be screened on the `without` arm only (`2` runs per candidate task, never touching `with`). Tasks where `without` fails at least `1` of `2` screening runs qualify first for the `12`-task sealed set; every screened candidate and its screening verdict are logged in an amendment before freeze. Once the `12` tasks are sealed (commit + SHA-256 of task specs, scripts, inputs, and oracles), **no task may be dropped, replaced, or edited** after any scored pair starts.

## 5. Sample Size, Host, Model, and Mandatory Cost Approval

- **Scored invocations:** `12` tasks × `3` paired repeats × `2` arms = **72 scored agent invocations** (`36` pairs).
- **Optional pre-seal baseline screen (Stage B):** at most `18` candidate tasks × `2` runs (`without` only) = up to `36` screening invocations.
- **Host & model:** one primary host and model, pinned by exact CLI version, model identifier, and effort/temperature setting in an amendment before any run; no model switching mid-study.
- **Per-run limits:** wall-clock timeout `1,200 s` per invocation; no retries on wrong answers. Hard infrastructure errors (transport disconnect, host crash before any output) are retried at most once and logged separately.
- **Mandatory cost approval gate (before any model call):** before Stage B screening OR the 72 scored invocations start, an amendment must record the expected and worst-case token and USD budget (host unit pricing × invocation count × per-run token cap) and obtain **explicit maintainer approval**. Execution aborts cleanly if cumulative spend reaches the approved cap.
- **No model is run during design registration.**

## 6. Metrics and Statistical Analysis

### Primary endpoint
- Binary per-run acceptance: `1` if and only if every deliverable exists, is readable, and passes every independent oracle assertion; `0` otherwise (`wrong`, `missing`, `error`, or `invalid`).
- Unit of analysis: the **task** (`T = 12`), yielding 12 task-level differences `d_t = (accepted_with,t - accepted_without,t) / 3`.

### Statistical tests (deterministic, fixed before scoring)
- **Primary test:** exact two-sided **sign-flip randomization test** of `mean(d_t)` across all `2^12 = 4,096` sign assignments (`alpha = 0.05`). Even if 4 of 12 tasks tie (`d_t = 0`), the 8 remaining nonzero tasks still permit an exact two-sided `p = 2 / 2^8 = 0.0078 < 0.05`.
- **Effect size & interval:** `Delta = mean(d_t)` (conditional on non-ceiling tasks) with a 95% task-cluster percentile bootstrap CI (`10,000` resamples, fixed seed `20261130`).
- **Secondary test (reference only, never headline):** exact run-level McNemar test across the 36 pairs.

### Secondary diagnostic metrics (per arm)
- **Saves (`with` arm):** deliverables that are oracle-wrong in a pre-check snapshot, reported `failed` by Terraproof on that call, and oracle-correct in the final deliverables.
- **Checker coverage on real agent mistakes:** share of `without` and snapshot `with` oracle-wrong deliverables that Terraproof's own checks can flag (reported, never used to filter tasks).
- **False assurance (`with` arm):** oracle-wrong deliverables reported `verified` or `decision-grade` on a faithful declaration (and separately counted when the agent wrote a wrong declaration echoing its own mistake).
- **False alarms (`with` arm):** oracle-correct deliverables reported `failed` by Terraproof.
- **Adoption (`with` arm):** share of runs invoking `run_checks`, `verify_project`, `lint`, or reading routed skills.
- **Cost & latency:** input/output tokens, USD spend (when reported by host), and wall-clock duration per arm.
- **Contamination count:** runs flagged by the isolation/trace checks.

## 7. Decision Bars (Registered Now)

| Measure | Bar |
| --- | --- |
| Conditional net lift `Delta = mean(d_t)` on non-ceiling tasks | **>= +0.15** (+15 percentage points) |
| Primary exact two-sided sign-flip `p` | **< 0.05** |
| False assurance on faithful declarations (`with` arm) | **0 overall. Required.** |
| Contaminated runs | **<= 5 %** (<= 3 of 72 runs), and sensitivity analysis without contaminated pairs preserves direction and `p < 0.05` |

| Outcome | Interpretation & Next Action |
| --- | --- |
| All four bars met | **Causal agent lift demonstrated on mistake-prone tasks.** Publish full per-task counts, baseline failure rates, oracle verdicts, saves, cost overhead, and explicit scope (conditional on non-ceiling tasks). |
| `False assurance > 0` on a faithful declaration | **No lift claim.** Log and fix the false-assurance route first; re-measure only on fresh tasks. |
| `Delta < +0.15` or `p >= 0.05` | **No lift claimed.** Publish full null/inconclusive results, separating non-adoption, wrong declarations, and checker misses to guide product changes. |
| `Delta < 0` | **Negative lift recorded honestly.** Investigate friction, false alarms, or misleading guidance before any promotion. |

## 8. Execution Order

1. Commit this design plan before Phase 13 finishes and before any model is called.
2. After Phase 13 is scored, amend §4.1 with the observed consequential error families, pin the product commit (and wheel SHA-256), pin host/model, and obtain explicit maintainer approval for the cost cap (§5).
3. Independent author builds candidate task bundles and oracles without reading `src/` or running Terraproof; Stage A verifies deterministic regeneration and oracle calibration only (no Terraproof check filter).
4. Optional Stage B `without`-only screen selects the 12 non-ceiling tasks; freeze all 12 tasks and record hashes before any `with` run starts.
5. Run preflight across all 72 workspaces with `0` model calls.
6. Execute the 36 counterbalanced pairs once, without modifying Terraproof, tasks, or oracles mid-run.
7. Score deterministically, record all primary and secondary tables in this plan, and open one review PR.

## 9. Out of Scope

- Running any model during design registration or before explicit cost approval.
- Selecting or filtering tasks based on whether Terraproof catches their mistakes.
- Changing Terraproof checks, prompts, skills, or task oracles between freeze and scoring.
- Dropping or editing tasks after inspecting `with`-arm outcomes.
- LLM-as-judge grading of prose answers (every task is graded solely by deterministic numeric/spatial oracles).

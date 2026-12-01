# Terraproof Phase 13d plan: do the corrected Sentinel-2 code rules hold on fresh code?

> Status: **registered 2026-12-01, before any project is collected.** Nothing selected, nothing run. The product is pinned in §6 before the corpus freeze. It follows [Phase 13c](Terraproof_Phase13c_PLAN.md).

## 1. Why

Phase 13c split. The data checks met their bars on a fresh sealed set. The code rules did not: `TP006` had 60 % precision (bar 70 %) and 33 % recall (bar 50 %), and one unparseable file aborted `lint` for its project.

Round 4 on `geova/s2-checks-v2` changes only `lint.py`:
- Earth Search v1 rules go silent for fixed pre-04.00 search ranges.
- Planetary Computer normalized indices computed straight from post-04.00 DN are flagged.
- More scaling forms are recognised, and `odc.stac` / `stackstac` arrays are tracked.
- An unparseable file is skipped, not fatal.

These changes come from principles, without the Phase 13c corpus. The data checks are unchanged and are not re-measured here; their Phase 13c result stands for `0222bf6`'s check code. If round 4 touches anything outside `lint.py`, this plan is amended before the run.

**The question:** on fresh catalogue-named Sentinel-2 code, are `TP006`/`TP007` flags mostly right, and do they catch at least half of the real target-family errors?

## 2. Corpus, fixed before any run

- **Size:** 80 fresh public Python projects or notebooks that read Sentinel-2 L2A from an explicitly named catalogue.
- **Selection:** Phase 13c's criteria and draw method, with a new seed.
- **Selector:** an agent that never runs Terraproof and does not read `src/terraproof/`.
- **Exclusions:** every repository in the Phase 13 (`07e86c98…b703`), Phase 13b (`bd6fe1fd…ee0c`) and Phase 13c (`f636db16…d059`) manifests, following renames.
- **Freeze:** the manifest is frozen and hashed before any run.
- **Reviewer:** an independent agent, as in Phase 13c.
  - It labels every flag from its location only, without Terraproof's messages.
  - It checks every project for the target families, whether flagged or not.
  - Its brief states the same catalogue facts as Phase 13c's.

## 3. Product under test

`geova/s2-checks-v2` at the round-4 commit whose full suite passes, run without `CI` on a clean worktree. It is recorded in §6 before the corpus freeze, and nothing changes until scoring.

## 4. Bars, registered now

| Measure | Bar |
| --- | --- |
| **Precision:** real / decided flags of `TP006` and `TP007` | **≥ 70 %. Required.** |
| **Recall:** share of the consequential target-family errors found by the reviewer that Terraproof flagged | **≥ 50 %. Required** if the reviewer finds at least 4 such errors; otherwise *not decided*, and no recall claim is made. |
| **Robustness:** every project with at least one parseable file is linted | **All. Required.** |
| **Value:** share of projects with a flagged consequential error | reported |

| Outcome | Next |
| --- | --- |
| All required bars met, recall decided | **The Sentinel-2 checks are shown on real work**: the data checks by Phase 13c, the code rules here. Merge and release them. Any claim is limited to catalogue-named code and the measured catalogues. |
| All required bars met, recall not decided | Merge and release the data checks and the code rules, with no recall claim for the rules. |
| Precision or robustness not met | Ship the data checks only; `TP006`/`TP007` become opt-in with no claim. |
| Recall decided and not met, precision met | Ship the data checks and the rules as high-precision, narrow rules. Record the missed patterns; no recall claim. |

## 5. Order

1. Commit this plan before any project is selected.
2. Pass the full suite on the product and record its commit.
3. Freeze the corpus.
4. Run `tests/phase13b_run.py` once (unchanged).
5. Review every flag and project.
6. Score against §4 and record the result here. Then make one PR carrying Phases 13b–13d, `geova/s2-checks-v2`, and whatever §4 allows.

## 6. Product, corpus and run record

- **Product (2026-12-01):** `geova/s2-checks-v2` at `4d4a806`. Round 4 changes only `lint.py`, its tests and `docs/SENTINEL2_CHECKS.md`, so §1 needs no amendment.
- **Full suite:** run without `CI` on a clean worktree at `4d4a806`.
  - **Result:** 2362 passed, 4 skipped, 1 failed, 1 error.
  - **The error:** `coops/9412110_station.json`, the same upstream NOAA hash drift seen in Phase 13c.
  - **The failure:** `test_global_and_ancestor_checks`, caused by the environment, not the product.
    - Python on this machine could no longer write outside the session folder, so the temporary folder had to sit inside the Terraproof checkout. The test then sees a Terraproof configuration above its project.
    - `0222bf6` fails this test the same way with the same temporary folder.
  - **Probes:** the 12 earlier review probes give unchanged results. 7 new precision traps stay silent and 4 new recall cases flag.
- **Corpus frozen (2026-12-01):**
  - **Manifest:** SHA-256 `5273da06…a359b`, seed 2026120131. Every stored file was re-hashed and matched.
  - **Size:** 80 projects (`S2d-01`…`S2d-80`), 102 files: 37 notebooks and 65 Python files.
  - **Catalogue split by file:** Planetary Computer only 59, Earth Search only 35, both 8.
  - **Exclusions:** 10 repositories (Phase 13), 16 (13b) and 80 (13c) were removed from 1 767 hit repositories.
  - **Selector disclosures:** single draw, no retries; 4 weak matches; `esmailhussien/terraproof` skipped as related.
  - **Order disclosure:** the selector froze the manifest while the suite was still running.
    - The product commit was fixed before selection started and did not change.
    - Had the suite shown a product defect, a new corpus would have been drawn.
- **Run (2026-12-01, once, `tests/phase13b_run.py` unchanged, product `4d4a806`):**
  - **Robustness: 80 / 80 projects linted. Met.** Three notebook cells with invalid syntax were skipped and recorded; no project aborted.
  - **Flags:** 9 scored flags (8 `TP006`, 1 `TP007`) in 7 projects.
  - **Files:** `D:\AgentLayer-evidence\phase13d\s2c\` (`flags.json`, `flags_for_review.json`, `flag_rules.json`, `review.json`) and the corpus copy `D:\AgentLayer-p13d-corpus`.
- **Review (independent agent, Phase 13c brief with paths changed only):**

  | Flag label | Count | Flags |
  | --- | --- | --- |
  | real-consequential | 3 | F02, F03, F04 (Planetary Computer, DN / 10000 without the offset) |
  | real-harmless | 1 | F06 (`TP007`, statistics printed before masking in a teaching notebook) |
  | false-alarm | 1 | F05 (`stackstac` default `rescale=True` with `dtype="uint16"`, which raises instead of rescaling) |
  | undecidable | 4 | F01, F07, F08, F09 (Earth Search v1 2024–2025 scenes with the Item's `raster:bands` offset applied) |

- **Precision: 4 / 5 decided = 80 %. Required ≥ 70 %: met.**
  - Under the registered brief, the reviewer could not determine the state of the 4 undecidable flags.
  - Phase 15 later found every determined baseline-05.xx Earth Search v1 scene offset-removed, which suggests these flags are real. They are not counted: the scoring stays as registered.
- **Recall: 3 / 16 = 19 % (decided: 16 consequential errors in 14 projects). Required ≥ 50 %: not met.**
- **Value:** 2 of 80 projects (2.5 %) have a flagged consequential error.
  - Prevalence: 14 of 80 projects (17.5 %) have one. 13 of them involve the BOA offset and 1 involves statistics over DN 0.
- **Missed patterns (13 errors), recorded as required by §4. No fix round follows (AGENTS.md rule 21):**
  - **9 Planetary Computer normalized indices computed straight from raw DN** (S2d-19, 24, 39, 43, 44, 61 ×2, 66), plus 1 on Earth Search `sentinel-2-c1-l2a` (S2d-67). Round 4 added this pattern, yet it caught none of them here. The arrays come through helpers, loops and composites that the rule does not follow.
  - **2 Planetary Computer scalings without the offset** that the rule did not reach: a named `DN_SCALE` with `rescale=False` (S2d-25), and `/ 10000` after a time median (S2d-53).
  - **1 offset applied to pre-04.00 scenes** (S2d-08: an Earth Search v1 2016–2020 search with a mission switch setting `band_offset = -0.1`).
  - **1 percentile normalisation over DN 0** (S2d-16).
- **Outcome (§4): recall decided and not met, precision and robustness met.**
  - Ship the data checks, and `TP006` / `TP007` as high-precision, narrow rules: what they flag is mostly right, and they miss most errors.
  - No recall claim. The Sentinel-2 page states these measured limits.
  - This was the last measurement of these rules.

## 7. Out of scope

- Executing project code.
- Contacting owners.
- Agent runs.
- Any change to Terraproof between the corpus freeze and scoring.

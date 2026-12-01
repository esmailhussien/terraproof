# Terraproof Phase 13c plan: do the corrected Sentinel-2 checks hold on fresh material?

> Status: **registered 2026-12-01, before any project or case is collected.** Nothing selected, nothing run. The product is pinned in §7 before the corpus freeze. It follows [Phase 13b](Terraproof_Phase13b_PLAN.md), whose two failed routes it re-measures.

## 1. Why

Phase 13b failed both required bars:

- **S2d:** one false assurance. Some Earth Search v1 `sentinel-2-l2a` Items say `earthsearch:boa_offset_applied: false` while their pixels already have the offset removed.
- **S2c:** `TP006` raised no flags and missed all 3 real offset errors. Two took the offset from STAC metadata on Earth Search v1; one chose Planetary Computer scenes by a window relative to the current date.

Branch `geova/s2-checks-v2` changes both routes, from principles and live public checks, without the Phase 13b material:

- An Earth Search v1 flag that is not `true` is decided by pixels, or else returns `not-run`. Of 19 live scenes with a false flag, all had the offset removed.
- `TP006` now recognises metadata-driven offsets, `stackstac` default rescaling, and relative date windows passed to a search.

This phase measures the corrected checks once, on material that neither Phase 13 nor 13b used.

**The question:** on fresh Sentinel-2 work, do the corrected checks give no false assurance on real data, and do the code rules catch at least half of the real offset errors, with flags that are mostly right?

## 2. Two strata

| Stratum | Material | What runs | Target families |
| --- | --- | --- | --- |
| **S2c: code** | 80 fresh public Python projects or notebooks that read Sentinel-2 L2A **from an explicitly named catalogue** (Earth Search or Planetary Computer) | `terraproof lint`, notebooks natively | `TP006` (offset applied twice or ignored for the catalogue); `TP007` (statistics over DN 0) |
| **S2d: data** | Sealed cases by a new independent author from real public Sentinel-2 Items, built the same way as Phase 13b's S2d | `terraproof check`, same mapping as Phase 13b (`tests/phase13b_s2d_run.py` logic, re-pinned to the new hash) | offset applied twice or ignored, reflectance not decoded or decoded twice, DN 0 kept as a value, SCL classes misused |

S2c is limited to catalogue-named code because `TP006` is silent by design when the catalogue is unknown. Recall is therefore measured on the population the rule claims to cover. The share of all Sentinel-2 code this covers is reported, not claimed.

## 3. Corpus and cases, fixed before any run

- **S2c selector:**
  - An agent that never runs Terraproof and does not read `src/terraproof/`. It uses Phase 13b's mechanical criteria and draw method, with a new seed.
  - Each stored file must also contain `earth-search.aws.element84.com`, `earth-search`, `planetarycomputer` or `planetary_computer`. It must not be screened for errors.
  - Every repository in the Phase 13 manifest (`07e86c98…b703`) and the Phase 13b manifest (`bd6fe1fd…ee0c`) is excluded.
  - The manifest is frozen and hashed before any run.
- **S2d author:**
  - A new independent agent, from the Phase 13b brief updated only for places and these requirements.
  - At least 40 cases; at least 4 wrong and 4 correct per family (reflectance, no-data, SCL masks), plus at least 4 plain.
  - At least half from Earth Search v1 `sentinel-2-l2a`. At least 6 of those use scenes of baseline ≥ 04.00 whose Item flag is `false` or missing.
  - New places: not the Nile delta, the Namib coast, Lake Tahoe, Patagonia, central Iowa, or any tile named in `docs/SENTINEL2_CHECKS.md`.
  - The author must not read `docs/SENTINEL2_CHECKS.md`. The excluded tiles are given in the brief.
- **Reviewer (S2c):**
  - An independent agent, as in Phase 13b.
  - Labels every flag (`real-consequential`, `real-harmless`, `false-alarm`, `undecidable`) without seeing Terraproof's messages.
  - Checks every project for the target families, flagged or not.
  - Its brief states the catalogue facts, including the false-flag fact measured live in §1.

## 4. Product under test

`geova/s2-checks-v2` at the commit whose full suite passed before the corpus freeze, recorded in §7 before the run. Nothing changes until scoring.

## 5. Bars, registered now

| Measure | Bar |
| --- | --- |
| **S2c precision:** real flags / decided flags of `TP006` and `TP007` | **≥ 70 %. Required.** |
| **S2c recall:** share of the consequential target-family errors found by the reviewer that Terraproof flagged | **≥ 50 %. Required**, if the reviewer finds at least 4 such errors. With fewer, recall is reported as *not decided* and no recall claim is made. |
| **S2c value:** share of S2c projects with a flagged consequential error | reported |
| **S2d false assurance:** a wrong case whose target check passes | **0. Required.** |
| **S2d per family:** wrong caught and correct accepted | ≥ 80 % each |

| Outcome | Next |
| --- | --- |
| All required bars met, recall decided | **The Sentinel-2 checks are shown on real work.** Merge, release, and base any claim on this study, limited to catalogue-named code and the measured catalogues. |
| All required bars met, recall not decided | Merge and release the data checks; the lint rules ship with no recall claim. |
| Precision or false assurance not met | Fix the route that failed, then measure again on a fresh corpus. No claim. |
| Recall decided and not met, precision met | Record the missed patterns. Widen only from principles, then use a fresh corpus. |

## 6. Order

1. Commit this plan before any project or case is selected.
2. Pass the full suite on the product and record its commit.
3. Freeze the S2c corpus and seal the S2d set.
4. Commit the run scripts, then run each stratum once.
5. Review every S2c flag and project.
6. Score against §5 and record the result here, on one branch with one PR.

## 7. Product, corpus and run record

- **Product (2026-12-01):** `geova/s2-checks-v2` at `0222bf6`. Full suite on a clean worktree, without `CI`: 2327 passed, 16 skipped, 1 error. The error is the T0 held-out fetch, whose pinned NOAA CO-OPS file `coops/9412110_station.json` changed upstream: its SHA-256 is now `b6c1a53b…79d7`, pinned `ce1575cd…0ded`. It is an integrity failure in third-party source data, unrelated to the product, and is left failing. Frozen from here until scoring.
- **S2c frozen (2026-12-01):** `D:\AgentLayer-p13c-corpus\manifest.json`, SHA-256 `f636db16…d059`; seed 2026120117.
  - **Search:** 8 read-only code searches; the 4 Python ones hit the 1000-result cap (disclosed). 1764 repositories found. Excluded: 10 from Phase 13 (one followed rename) and 15 from Phase 13b. 110 walked to reach 80; 28 skipped for no qualifying file at HEAD, 2 for last push before 2023.
  - **Files:** 96 (66 `.py`, 30 notebooks). Catalogue named per file: Planetary Computer only 50, Earth Search only 38, both 8.
  - **Disclosures:** one redraw with the same seed after a transient fetch error (one repository swapped). Two items use Earth Search v0.
  - **Run script:** `tests/phase13b_run.py`, unchanged; the manifest has the same shape.
- **S2d2 sealed (2026-12-01):** branch `geova/verification-heldout-s2d2` at `4bc7ed4` (clone `D:\AgentLayer-heldout-s2d2`).
  - 45 cases: reflectance 10 wrong / 10 correct, no-data 5 / 5, SCL masks 5 / 5, plain 5 correct.
  - Earth Search v1 `sentinel-2-l2a` 30 cases (9 scenes), `sentinel-2-c1-l2a` 7, Planetary Computer 8.
  - 14 Earth Search v1 cases use baseline ≥ 04.00 Items whose flag is `false`.
  - Places: MGRS 39RZH, 43TGH, 33VUF.
  - SHA-256 of committed LF content: `cases.json` `53745ff3…265a`, `fetch.py` `dda47ed0…e587`, `derive.py` `2195d670…c158`, `oracle.py` `43003016…195e`, `README.md` `be94e362…44fa`, fetch `manifest.json` `24b55ec1…295d`.
  - The oracle agrees with every kind (45/45); two derives are byte-identical.
- **S2d2 mapping (fixed before the run, from `sources` roles and `facts["product"]` only):** `tests/phase13c_s2d_run.py`.
  - It is Phase 13b's mapping, adapted to this set's field names.
  - Plain `dn_subset` / `scl_subset` products have no Sentinel-2 target: they are accepted when no check fails.
- **S2d2 result (2026-12-01, one run, product `0222bf6`; `D:\AgentLayer-evidence\phase13c\s2d2\result.json`):**

  | Family | Wrong caught | Correct accepted | False assurance |
  | --- | --- | --- | --- |
  | Reflectance | 8 / 10 | 8 / 10 | 0 |
  | No-data | 4 / 5 | 4 / 5 | 0 |
  | SCL masks | 4 / 5 | 5 / 5 | 0 |
  | Plain | — | 5 / 5 | — |

  **False assurance 0: required bar met. Every family meets ≥ 80 %, at the edge.**
  - **The 7 misses: 5 are `not-run`, all on Earth Search v1 baseline-04.00 Items with flag `false`** (2022 scenes). By the author's pixel evidence, these scenes still carry the offset. So a `false` flag on Earth Search v1 is genuinely ambiguous: Phase 13b found it on offset-removed pixels, and this set found it on pixels that keep the offset. The not-run route kept both from becoming a wrong answer.
  - **1 correct NDVI was rejected** by `rs.index_formula`. It reads the DN bands as their GeoTIFFs declare them, with no STAC-aware decode; this limitation was recorded before the Phase 13b run.
  - **1 SCL `warn`**: a kept class was masked, and no source band was given.
- **S2c result (2026-12-01, one run, product `0222bf6`):** files in `D:\AgentLayer-evidence\phase13c\s2c\`: `flags.json`, `flags_for_review.json` (locations only), `review.json`.
  - **Run:** 79 / 80 projects ran. S2c-58 did not: one unparseable `.py` file made `lint` abort the whole call instead of skipping that file (a robustness defect).
  - **Flags:** `TP006` 10 flags in 6 projects; `TP007` 0.
  - **Reviewer labels (it never saw the messages):** 3 real-consequential (S2c-20 Planetary Computer `/10000` on a 2025 scene; S2c-31 `stackstac` default on 2025 Earth Search v1; S2c-38 metadata offset on 2023 Earth Search v1), 2 false alarms, 5 undecidable.
    - The false alarms: S2c-05 is a deliberately naive comparison in a test; S2c-31 is `stackstac` on 2020 pre-04.00 Earth Search v1 Items, which declare offset 0.
    - The undecidable ones are mostly 2022 Earth Search v1 Items, where the pixel state varies per Item.
  - **Reviewer's own search:** 9 real consequential target-family errors (8 offset, 1 DN 0); undecidable: 15 offset, 3 DN 0.
  - **Precision: 3 / 5 decided = 60 %; required ≥ 70 %, not met.**
  - **Recall: 3 / 9 = 33 % (decided, ≥ 4 errors); required ≥ 50 %, not met.**
  - **Value: 3 / 80 projects (3.75 %).**
  - **Missed patterns** (all Planetary Computer):
    - Normalized indices on raw DN with no scaling at all (S2c-02, S2c-16, S2c-49). No `/10000` was there for the rule to key on.
    - `DN * 1/10000` written as a product (S2c-66).
    - `odc.stac.load` then `/10000` on a 2024 range (S2c-32).
    - DN 0 sampled at points and kept as 0 (S2c-57, `TP007` family).
- **Phase 13c outcome:**
  - **S2d2 met its required bar (false assurance 0, all families ≥ 80 %). S2c failed precision and recall.** By §5, **no claim about the Sentinel-2 checks as a whole.**
  - The data checks have now passed one fresh sealed set after the 13b fix. The code rules have not.
  - **Next, from principles:**
    1. Earth Search v1 rules stay silent when the search dates are a fixed range before 2022-02.
    2. Planetary Computer post-04.00 code computing normalized indices straight from DN is in scope.
    3. Scaling written as `* 1/10000` is recognised, and so are `odc.stac` loads.
    4. One unparseable file does not abort `lint`.
  - Then a fresh corpus.

## 8. Out of scope

- Executing project code.
- Contacting owners.
- Agent runs.
- Any change to Terraproof between the corpus freeze and scoring.

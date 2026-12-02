# Terraproof Phase 13b plan: do the Sentinel-2 checks find real errors in fresh public work?

> Status: **registered 2026-11-30, before any project or case is collected; product pinned at `5ecea4c`.** Nothing selected, nothing run. It follows [Phase 13](Terraproof_Phase13_PLAN.md), whose finding it tests.

## 1. Why

Phase 13 found consequential Sentinel-2 errors in 6 of 30 public Sentinel-2 projects (20 %) and Terraproof flagged none of them. The branch `geova/s2-checks` adds checks aimed at exactly those families: the baseline-04.00 offset decided per catalogue (`rs.scale_applied_once` with a STAC Item), DN 0 kept as no-data, SCL keep-code masks (`rs.cloud_mask_applied`), and two static rules (`TP006` catalogue/offset mismatch, `TP007` statistics over undecoded DN 0). They were built from principles and synthetic tests, without the Phase 13 corpus. This phase measures them once on material nobody built for us, before any claim.

**The question:** on fresh public Sentinel-2 work, how often do the new checks flag an error, how often is a flag right, and how many of the real Sentinel-2 errors present do they catch?

## 2. Two strata

| Stratum | Material | What runs | Target families |
| --- | --- | --- | --- |
| **S2c: code** | 60 fresh public Python projects or notebooks that read Sentinel-2 L1C/L2A | `terraproof lint` (static; nothing executes), notebooks natively | offset applied twice or ignored for the catalogue (`TP006`); statistics over DN 0 (`TP007`) |
| **S2d: data** | Sealed cases built by an independent author from real public Sentinel-2 items of several catalogues (Earth Search v1 `sentinel-2-l2a` and `sentinel-2-c1-l2a`, Planetary Computer, Copernicus Data Space where anonymous), each a delivered reflectance or mask product with its source DN band and STAC Item | `terraproof check` with `--reference-input` and `--stac-item` (and SCL keep codes for masks) | offset applied twice or ignored, reflectance not decoded or decoded twice, DN 0 kept as a value, SCL classes misused |

## 3. Corpus and cases, fixed before any run

- **S2c selector:** an agent that never runs Terraproof and does not read `src/terraproof/`, following Phase 13 §3's Sentinel-2 criteria with a new seed. Every repository in the Phase 13 manifest (`07e86c98…b703`) is excluded. The manifest (queries, seed, pinned commits, file hashes) is frozen and hashed before any run.
- **S2d author:** an independent agent from a brief, as for the Phase 12 sets: no `src/`, `evals/`, `docs/plans/` or `skills/`, no Terraproof runs, new places, metadata kept as found, `fetch.py`/`derive.py`/`oracle.py`. At least 4 wrong and 4 correct cases per family, at least half of them from Earth Search v1, whose items carry `earthsearch:boa_offset_applied: true` with a stale `raster:bands` offset of −0.1.
- **Reviewer (S2c):** an independent agent, as in Phase 13 §4, labels every flag (`real-consequential`, `real-harmless`, `false-alarm`, `undecidable`) without seeing Terraproof's messages, and checks every S2c project for the target families whether flagged or not.

## 4. Product under test

`geova/s2-checks` at the commit whose full suite passed before the corpus freeze, recorded in §7 before the run. Nothing changes until scoring.

## 5. Bars, registered now

| Measure | Bar |
| --- | --- |
| **S2c precision:** real / decided flags of `TP006` and `TP007` | **≥ 70 %. Required.** |
| **S2c recall:** consequential target-family errors the reviewer finds that Terraproof flagged | **≥ 50 %. Required.** |
| **S2c value:** share of S2c projects with a flagged consequential error | ≥ 5 %; reported against the Phase 13 prevalence (20 %) |
| **S2d false assurance:** a wrong case whose target check passes | **0. Required.** |
| **S2d per family:** wrong caught and correct accepted | ≥ 80 % each |

| Outcome | Next |
| --- | --- |
| All required bars met | **The Sentinel-2 checks are shown on real work.** Merge, release them, and use this study as the basis of any claim about them. |
| Precision or false assurance not met | Fix the route that failed; measure again on a fresh corpus. No claim. |
| Recall not met, precision met | The rules are right but narrow. Record the missed patterns; widen only from principles, then a fresh corpus. |

## 6. Order

1. This plan, committed before any project or case is selected.
2. Full suite on the product; its commit recorded.
3. S2c corpus frozen; S2d set sealed.
4. Run scripts committed; one run each.
5. Review of every S2c flag and project.
6. Scoring against §5 and the record here; one branch and one PR.

## 7. Product, corpus and run record

- **Product (2026-11-30):** `geova/s2-checks` at `5ecea4c`; full suite 2290 passed, 16 skipped, 0 failed. Frozen from here until scoring.
- **S2d sealed (2026-11-30):** branch `geova/verification-heldout-s2d` at `57bada9` (clone `D:\AgentLayer-heldout-s2d`), 44 cases: reflectance 10 wrong / 10 correct, no-data 5 / 5, SCL masks 5 / 5, plain 4 correct. Earth Search v1 `sentinel-2-l2a` 27, Earth Search `sentinel-2-c1-l2a` 7, Planetary Computer 10; baselines 03.00–05.11. Copernicus Data Space not used (needs an account). SHA-256 of committed LF content: `cases.json` `0f853f47…7e68`, `fetch.py` `9d371f52…01e6`, `derive.py` `b8e7c83f…040c`, `oracle.py` `d53b3a54…6579`, `README.md` `43874933…3e97`, `fetch_manifest.json` `5df4ef25…238b`. Oracle agrees with every kind (44/44); two fetches and two derives byte-identical.
- **S2c frozen (2026-11-30):** `D:\AgentLayer-p13b-corpus\manifest.json`, SHA-256 `bd6fe1fd…ee0c`; seed 2026113013; 216 read-only code searches; pool 14,472 repositories, 49 Phase 13 repositories removed; 121 examined in draw order to reach 60 (54 skipped for no qualifying file at the pinned commit, 7 for last push before 2023). 100 files: 73 `.py`, 27 notebooks (linted as `.ipynb`; their code-cell copies hash-checked only). 7 projects qualify only through short terms (L2A, SCL, B04, B08) and are disclosed in the manifest. Run script `tests/phase13b_run.py`, committed before the run.
- **S2c result (2026-11-30, one run, product `5ecea4c`; `D:\AgentLayer-evidence\phase13b\s2c\flags.json`, review `review.json`):** 60 / 60 projects ran; **`TP006` and `TP007` raised 0 flags**. The independent reviewer, reading every project without any tool output, found 3 projects with a real consequential error, all offset errors: S2c-24 (Earth Search v1; the offset is read from the Item's stale `raster:bands` −0.1 and applied, so it is subtracted twice), S2c-31 (Planetary Computer, scenes from a relative "last 180 days" window, offset never subtracted), S2c-57 (Earth Search v1; subtracts 1000 when `earthsearch:boa_offset_applied` is not `true` and baseline ≥ 04.00, the S2d anomaly). No real consequential DN 0 statistics error; undecidable: 9 offset, 7 DN 0. Note: the reviewer's brief stated the S2d anomaly as a catalogue fact, so S2c-57 depends on it; without it, 2 errors.
  - **Precision:** not measurable (0 flags). **Recall: 0 / 3 (0 / 2 without S2c-57); required bar ≥ 50 % not met.** **Value:** 0 % of projects (bar 5 %); prevalence of consequential offset errors 3 / 60 (5 %).
  - Why the rule is silent: `TP006` looks for literal `- 1000` / `- 0.1` (Earth Search v1) and literal post-04.00 dates (Planetary Computer). The real errors take the offset from metadata (S2c-24, S2c-57) or choose scenes by a relative window (S2c-31).
- **Phase 13b outcome:** required bars not met in both strata (S2d false assurance 1; S2c recall 0 %). **No claim about the Sentinel-2 checks.** Next, from principles and not from these sets: on Earth Search v1 `sentinel-2-l2a`, a `false` or missing `boa_offset_applied` cannot decide the offset alone (S2d, S2c-57); `TP006` must recognise metadata-driven offset application on Earth Search v1 and relative recent-date windows on Planetary Computer. Then a fresh corpus and a fresh sealed set.
- **S2d mapping (fixed before the run, from `sources` and `facts` only):** `tests/phase13b_s2d_run.py`. Reflectance → `rs.scale_applied_once` with the source DN band, the STAC Item and its asset; normalized difference → `rs.index_formula` with the DN bands by role (the product has no STAC-aware index decode, so this check sees the bands as their GeoTIFFs declare them; recorded now, not tuned); SCL mask → `rs.cloud_mask_applied` with the keep classes and `--output-form validity-mask`. Families are scored on their target check.
- **S2d result (2026-11-30, one run, product `5ecea4c`; output `D:\AgentLayer-evidence\phase13b\s2d\result.json`):**

  | Family | Wrong caught | Correct accepted | False assurance |
  | --- | --- | --- | --- |
  | Reflectance | 9 / 10 | 9 / 10 | **1** |
  | No-data | 5 / 5 | 5 / 5 | 0 |
  | SCL masks | 4 / 5 | 5 / 5 | 0 |
  | Plain | — | 4 / 4 | — |

  **False assurance 1: required bar not met.** Per-family bars (≥ 80 %) are all met. Both reflectance misses come from one Earth Search v1 `sentinel-2-l2a` scene, `S2C_33KVQ_20250207_0_L2A` (baseline 05.11), whose Item says `earthsearch:boa_offset_applied: false` with `raster:bands` offset −0.1, while its pixels already have the offset removed: on the same 10 000 B12 pixels, `sentinel-2-c1-l2a` serves exactly 1000 DN more for every one. The check trusts the flag, so it expects −0.1: it rejects the correct product (offset 0) and passes the wrong one (offset applied to pixels that no longer carry it). The SCL miss is a `warn` (kept class masked; no source band to tell over-masking from a gap). **Outcome (§5): no claim; fix the route that failed (a `false` flag on Earth Search v1 cannot be trusted alone), then measure again on a fresh set.**

## 8. Out of scope

Executing project code, contacting owners, agent runs, and any change to Terraproof between the corpus freeze and scoring.

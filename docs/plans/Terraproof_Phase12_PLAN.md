# Terraproof Phase 12 plan: measure the checks added in PR #47 on sealed real data

> Status: **registered 2026-11-29, before any case exists. Set sealed (62 cases, `3d6d887`); mapping committed before the run.** It follows [Phase 11](Terraproof_Phase11_PLAN.md) and PR #47 (merge `ea491f7`).

## 1. Why

PR #47 added bathymetry checks and seven opt-in screens. Each is tested on synthetic fixtures only. Every release so far shipped on a sealed real-data measurement; these checks have none. This phase measures them once, on fresh cases an independent author builds from public data, before any release that includes them.

## 2. What is measured

| Family | Check(s) under test | What a wrong case gets wrong (examples, not a list for the author) |
| --- | --- | --- |
| Bathymetry | `bathymetry.vertical_reference`, `.reference_agreement`, `.coverage`, `.holdout_independence` | sign or datum flip, feet as metres, a constant bias, a map that drops the hard depths, holdout soundings reused from training |
| Web Mercator metric operations | `crs.metric_operation` | lengths, areas or buffers measured in EPSG:3857 away from the equator |
| CRS area of use | `crs.area_of_use` | swapped axes, the wrong UTM zone label, data at (0, 0), degrees labelled as a projected CRS |
| Vector topology | `geometry.duplicates`, `geometry.overlaps` | repeated features, polygons that overlap where they must tile |
| Spatial leakage | `geoai.spatial_leakage` | train and test samples that share locations or lie closer than the declared separation |
| Mass conservation | `raster.mass_conservation` | a count raster resampled with an averaging method, a mean taken where a sum was required |
| SAR orbit consistency | `sar.orbit_consistency` | a Sentinel-1 stack mixing ascending and descending passes, or relative orbits |
| Sentinel-2 baseline consistency | `rs.baseline_consistency` | a stack mixing scenes before and after processing baseline 04.00 without harmonising the offset |
| Plain | all of the above that apply | real outputs with no trap |

`audit`, `lint`, the HTML report, `demo` and the Stop hook are not measured here; they have no deliverable to grade. `audit` is run once over the sealed set as a smoke test only, and its result is reported, not thresholded.

## 3. Cases

- **Author.** An independent agent, from `T0_REAL_DATA_CASES_BRIEF.md`, kept uncommitted at the worktree root as earlier briefs were. It does not read `src/`, `evals/`, `docs/plans/` or earlier held-out tests, and does not run Terraproof.
- **Size.** At least 3 wrong and 3 correct cases per family (5 and 5 for bathymetry), plus 4 plain: at least 54 cases.
- **Data.** Public, no account or key, new places, metadata kept as found, no rasters committed (`fetch.py` with hashes, deterministic `derive.py`, an `oracle.py` that never imports Terraproof).
- **Sealing.** I record the hashes of `cases.json`, `fetch.py`, `derive.py`, `oracle.py` and `README.md` without reading scenarios, outputs or oracle reasons.

## 4. Mapping, written before any run

Each case's `facts` are mapped to declared bindings by one fixed function written from the README's fact keys only, before the measurement runs. The mapping never reads `oracle`, `output` or `kind`. If a fact a check needs is missing, the case is counted as **not covered**, never repaired.

## 5. Bars, registered now

Per family, on covered cases:

| Measure | Bar |
| --- | --- |
| False assurance: a wrong output graded `verified`, `decision-grade` or `checks-passed`, or its target check `pass` | **0 overall. Required.** |
| Wrong outputs caught (target check `fail`) | ≥ 2 of 3, or ≥ 80% of the family's wrong cases, whichever is larger |
| Correct outputs accepted (target check `pass`, no `fail`) | ≥ 2 of 3, or ≥ 80% |
| False alarms (a correct output's target check `fail`) | reported per family |

| Outcome | Next |
| --- | --- |
| 0 false assurance and ≥ 6 of 8 families meet both bars | **Prepare 0.13.0** in the phase PR. |
| Any false assurance | Fix that check's route first, then a fresh set (the spent one is not reused). No release. |
| Fewer than 6 families meet the bars | Record the failing families; fix them or mark them experimental in the docs. No release until a fresh set meets the rule. |

## 6. Sealed set and mapping

- **Set:** `evals/verification-heldout-t0/`, commit `3d6d887` on `geova/verification-heldout-t0`, merged unchanged. 62 cases: bathymetry 6 wrong / 5 correct; Web Mercator 4/4; CRS area of use 4/4; topology 3/3; spatial leakage 3/3; mass conservation 3/3; SAR orbit 3/3; Sentinel-2 baseline 3/3; plain 5. SHA-256 (committed LF content): `cases.json` `f3d200bc…b7b9`, `fetch.py` `bee1ecd1…6a56`, `derive.py` `e930a46d…7271`, `oracle.py` `a09938bf…6b14`, `README.md` `6ed53349…999c`. The author's oracle agrees with every kind.
- **Mapping:** [`tests/phase12_t0.py`](../../tests/phase12_t0.py), written from the README's fact keys and the delivered file roles. Facts with no binding are listed per family in `UNBOUND`; they are reported, not repaired. Known before the run: the orbit and baseline screens test consistency inside a stack, not a required pass direction, orbit or baseline; the bathymetry audit has no per-point accuracy rule and no tidal datum transform; the area-of-use AOI must only be touched, not contained.

## 7. Order

1. This plan and the brief, committed before the author starts.
2. The sealed set on its own branch, hashes recorded.
3. The mapping, committed before the run.
4. One run, the score, the reading against §5.
5. One branch (`geova/phase12-measurement`) and one PR.

## 8. Out of scope

Agent runs, model calls, and any change to a check between sealing and scoring.

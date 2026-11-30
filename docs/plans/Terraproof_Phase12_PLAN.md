# Terraproof Phase 12 plan: measure the checks added in PR #47 on sealed real data

> Status: **registered 2026-11-29, before any case exists. Measured once (2026-11-29): 1 false assurance, 4 of 8 families met their bars; the release rule is not met. No release. The routes it exposed are fixed (§8); T1 measured once (2026-11-29): 0 false assurance, 0 false alarms, 5 of 8 families met their bars (6 needed); the release rule is not met. No release (§10). T2 measured once (2026-11-30): 6 of 8 families met their bars, but 1 false assurance (bathymetry), since fixed; the release rule is not met. No release (§12). T3 measured once (2026-11-30): 0 false assurance, 6 of 8 families met their bars; **the release rule is met** (§14).** It follows [Phase 11](Terraproof_Phase11_PLAN.md) and PR #47 (merge `ea491f7`).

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

## 7. Result (one run, 2026-11-29)

The first run crashed in the mapping on a stack that lists its STAC items as bare IDs, before any score; that adapter was fixed (`tests/phase12_t0.py`) and the run made once. Report: `D:\AgentLayer-t0-run
eport.json` (local).

| Family | Wrong caught | Correct accepted | False assurance | False alarm | Not covered | Bars |
| --- | --- | --- | --- | --- | --- | --- |
| Bathymetry | 6 / 6 | 0 / 5 | 0 | 5 | 0 | not met |
| Web Mercator | 3 / 4 | 0 / 4 | 0 | 2 | 3 | not met |
| CRS area of use | 3 / 4 | 2 / 4 | **1** | 1 | 0 | not met |
| Vector topology | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Spatial leakage | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Mass conservation | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| SAR orbit | 3 / 3 | 2 / 3 | 0 | 1 | 0 | not met |
| Sentinel-2 baseline | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Plain | — | 2 / 5 | 0 | 0 | 2 | — |

**Reading (§5): any false assurance → fix that route first, then a fresh set. No release.**

What each miss shows (read after scoring; the set is now spent):

- **False assurance, `crs.area_of_use`:** a layer with 26 of 36 points written at exactly (0, 0) passed, because the remaining points put the bounds inside the AOI. Points at Null Island are only caught when the bounds collapse there.
- **Bathymetry holdout:** `bathymetry.holdout_independence` failed every case, wrong and correct. Soundings withheld one in ten from a dense survey share 100 m cells with the training soundings, and the check fails on any shared cell. Its one right catch (check soundings copied from the training file) is not separated from ordinary spatial proximity.
- **Bathymetry datums:** a correct map converted to NAVD88 with the stated tidal datums failed `bathymetry.vertical_reference`, which requires the same datum label and has no declared transform. A wrong map whose datum shift went the wrong way failed the same way, so that catch does not distinguish right from wrong. Five of the six wrong maps were caught for their own mistake.
- **CRS area of use, UTM edges:** a grid in EPSG:25832 east of 12 E (Denmark's national convention) failed, and Vermont counties half a degree beyond zone 18N warned.
- **SAR orbit:** a stack allowed any relative orbit but one pass direction failed, because the check requires one relative orbit as well and has no binding for a required direction.
- **Web Mercator:** the check grades the CRS a delivered layer is stored in, not the CRS a measurement was made in. Two correct deliveries stored in EPSG:3857 or degrees, measured geodesically or per UTM zone, failed; three deliveries had no spatial file to check.

## 8. Fixes after T0 (2026-11-29)

Each fix follows a stated principle and is tested on synthetic fixtures only; the spent T0 set was not used to shape them. Commits `4998036` and `90ed5f2`.

- **`crs.area_of_use`, Null Island:** a vector layer fails when any point or vertex lies at (0, 0) in WGS 84, unless the declared AOI contains (0, 0). This closes the false assurance.
- **`crs.area_of_use`, transverse Mercator:** bounds up to 3 degrees of longitude past a UTM or TM area of use pass, with the overflow reported; beyond it the earlier rules apply.
- **`sar.orbit_consistency`:** optional `orbit_direction` and `relative_orbit` (a number or `any`) state what the stack must hold.
- **`rs.baseline_consistency`:** optional `baseline_rule` (`same-side`, `04.00-or-later`, `before-04.00`).
- **Bathymetry:** holdout independence fails on reference soundings that duplicate training soundings or share declared groups, not on shared cells; an optional `output_datum_above_reference_m` converts reference depths between datums; optional `max_abs_error_m`, `max_error_depth_fraction` and `min_within_fraction` grade a + b x depth agreement.
- **`crs.metric_operation`:** optional `metric_basis: geodesic` accepts any CRS with an ellipsoid; the values themselves stay unchecked by this check.

Verification: full suite 2187 passed, 6 skipped; router 0 scenarios failed; registry and repository validation pass. Per §5, these fixes are measured only on a fresh set.

## 9. T1, registered 2026-11-29 before any case exists

- **Same design as T0:** the same eight families and plain cases, the same minimum counts, the same bars and reading (§5), from an independent author who reads no `src/`, `evals/` (T0 included), `docs/plans/` or `skills/`, and runs no Terraproof. New places only; every T0 place and product is excluded.
- **Mapping:** written from the T1 README's fact keys and committed before the run, as in §4. It maps facts to the bindings added in §8 where the facts state them (required pass direction or orbit, baseline side, a datum offset from stated tidal datums, an a + b x depth rule, a geodesic measurement basis); anything without a binding stays listed as uncovered.
- **Product:** the checks as of commit `357908d`, unchanged between sealing and scoring.
- **Sealed (2026-11-29):** commit `4e48882` on `geova/verification-heldout-t1`, merged unchanged. 60 cases: bathymetry 6 wrong / 7 correct; Web Mercator 3/3; CRS area of use 4/3; topology 3/3; leakage 3/3; mass 3/3; SAR orbit 3/3; Sentinel-2 baseline 3/3; plain 4. SHA-256: `cases.json` `e5f9f08b…4f95`, `fetch.py` `63fa375a…e853`, `derive.py` `65f59255…5290`, `oracle.py` `f48b669b…9ec7`, `README.md` `747600d0…9935`. The author's oracle agrees with every kind.
- **Mapping committed before the run:** [`tests/phase12_t1.py`](../../tests/phase12_t1.py). T1's facts name each Web Mercator result file and field, so that family also declares `geometry.metric_values` (an existing check that verifies delivered areas and buffers geodesically) and scores both checks; the measurement basis maps to `metric_basis: geodesic`. A mass case built from several source rasters is not covered: the check takes one source.

## 10. T1 result (one run, 2026-11-29)

Report: `D:\AgentLayer-t1-run
eport.json` (local). Product as of `357908d`; mapping `efb7338`.

| Family | Wrong caught | Correct accepted | False assurance | False alarm | Not covered | Bars |
| --- | --- | --- | --- | --- | --- | --- |
| Bathymetry | 6 / 6 | 4 / 7 | 0 | 0 | 0 | not met |
| Web Mercator | 2 / 3 | 2 / 3 | 0 | 0 | 2 | not met |
| CRS area of use | 4 / 4 | 3 / 3 | 0 | 0 | 0 | met |
| Vector topology | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Spatial leakage | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Mass conservation | 2 / 3 | 2 / 3 | 0 | 0 | 2 | not met |
| SAR orbit | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Sentinel-2 baseline | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Plain | — | 3 / 4 | 0 | 0 | 1 | — |

**Reading (§5): no false assurance, but fewer than 6 families met the bars. No release.** Every fix after T0 held on fresh data: the Null Island and zone-edge rules, the declared orbit and baseline, the datum offset, the duplicate-sounding rule and the geodesic basis all behaved as designed, with no false alarm.

What each miss shows (read after scoring; T1 is now spent):

- **Bathymetry:** three correct maps warned on coverage because their check soundings include drying soundings above MLLW (negative depths), which the audit counted as invalid records. Fixed after the run: a negative depth is a measurement, falls in the first band and gets only the `a` term of the accuracy rule (`e99112d`). Not yet measured on a fresh set.
- **Web Mercator and plain:** a terrain area and a population total delivered only as JSON numbers have no spatial file for these checks. `report.summary_value` could cover the population total; the mapping did not declare it.
- **Mass conservation:** a monthly total made from 31 daily rasters cannot be declared: the check takes one source raster. Open: a list of sources whose totals add up.

## 11. T2, registered 2026-11-30 before any case exists

- **Same design as T0 and T1:** the same families, counts, bars and reading (§5), from an independent author who reads no `src/`, `evals/` (T0 and T1 included), `docs/plans/` or `skills/` and runs no Terraproof; every T0 and T1 place and product is excluded.
- **Product before sealing:** the drying-sounding fix (`e99112d`) and one more, written by an implementation agent and reviewed before T2 is sealed: `raster.mass_conservation` takes several source rasters whose totals add up (a monthly total from daily rasters), done in `375ada8` and reviewed. The product is then frozen until T2 is scored.
- **Mapping:** written from the T2 README's fact keys and committed before the run. It declares every fact that has a binding, including `report.summary_value` for numbers delivered only in a JSON report, whose source and statistic the facts state.

- **Sealed (2026-11-30):** commit `5f8a827` on `geova/verification-heldout-t2`, merged unchanged. 66 cases: bathymetry 6 wrong / 5 correct; Web Mercator 4/5; CRS area of use 4/4; topology 3/3; leakage 3/3; mass 3/3; SAR orbit 4/4; Sentinel-2 baseline 4/4; plain 4. SHA-256: `cases.json` `f91d7393…da4f`, `fetch.py` `26bb99e4…2f3d`, `derive.py` `96ccd2c7…d699`, `oracle.py` `ae1d3c87…855b`, `README.md` `13453239…96f9`. The author's oracle agrees with every kind. The author's case IDs encode the kind (`-w`/`-c`); the mapping works per family and never reads an ID.
- **Mapping committed before the run:** [`tests/phase12_t2.py`](../../tests/phase12_t2.py). For Web Mercator the scored target is `geometry.metric_values` alone: with the ground-measure basis the facts state, `crs.metric_operation` accepts any CRS with an ellipsoid and cannot judge a delivered value. Buffers built from a feature selection and raster areas above a threshold have no binding for the selection or threshold and are not covered.

## 12. T2 result (one run, 2026-11-30)

Report: `D:\AgentLayer-t2-run
eport.json` (local). Product `375ada8`; mapping `e8f2591`.

| Family | Wrong caught | Correct accepted | False assurance | False alarm | Not covered | Bars |
| --- | --- | --- | --- | --- | --- | --- |
| Bathymetry | 5 / 6 | 5 / 5 | **1** | 0 | 0 | not met |
| Web Mercator | 2 / 4 | 2 / 5 | 0 | 0 | 5 | not met |
| CRS area of use | 4 / 4 | 4 / 4 | 0 | 0 | 0 | met |
| Vector topology | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Spatial leakage | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Mass conservation | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| SAR orbit | 4 / 4 | 4 / 4 | 0 | 0 | 0 | met |
| Sentinel-2 baseline | 4 / 4 | 4 / 4 | 0 | 0 | 0 | met |
| Plain | — | 4 / 4 | 0 | 0 | 0 | — |

**Reading (§5): any false assurance → fix that route first, then a fresh set. No release.** Six families met their bars and there was no false alarm; the multi-source mass check and the drying-sounding fix held.

- **False assurance, bathymetry:** a map referenced to NAVD88 but delivered as MLLW was 0.96 m too deep everywhere. Every point stayed within the stated a + b x depth tolerance (1.0 m + 5 %), so every target check passed (the report grade stayed `review-required`). The facts also required the median residual within 0.3 m; the audit has no median limit, and the mapping did not substitute the mean-bias limit for it. Fixed after the run (`b452165`): an optional `max_abs_median_error_m` limit fails a map whose median residual exceeds it. Per §5 it is measured only on a fresh set (T3).
- **Web Mercator:** areas and lengths in vector layers were judged correctly by `geometry.metric_values`; buffers built from a selected subset of features and areas of raster cells above a threshold could not be declared (5 cases not covered).

## 13. T3, registered 2026-11-30 before any case exists

- **Same design as T0–T2:** the same families, counts, bars and reading (§5), from an independent author who reads no `src/`, `evals/` (all earlier sets included), `docs/plans/` or `skills/` and runs no Terraproof; every place and product of T0, T1 and T2 is excluded.
- **Product:** frozen at `da1017a` (the median-residual limit `b452165` included) until T3 is scored.
- **Mapping:** written from the T3 README's fact keys and committed before the run, with the same rules as T2's (`tests/phase12_t2.py`): every fact with a binding is declared, a median-residual requirement maps to `max_abs_median_error_m`, and Web Mercator values are scored by `geometry.metric_values`.

- **Sealed (2026-11-30):** commit `8e50a35` on `geova/verification-heldout-t3`, merged unchanged; neutral case IDs. 62 cases: bathymetry 6 wrong / 6 correct; Web Mercator 3/3; CRS area of use 4/4; topology 3/3; leakage 3/3; mass 3/3; SAR orbit 4/4; Sentinel-2 baseline 3/3; plain 4. SHA-256: `cases.json` `3a778d5e…5a64`, `fetch.py` `a7ccb61f…07f9`, `derive.py` `2c41d66c…7387`, `oracle.py` `0397a33e…481b`, `README.md` `70ad61f9…4c2f`. The author's oracle agrees with every kind.
- **Mapping committed before the run:** [`tests/phase12_t3.py`](../../tests/phase12_t3.py). Web Mercator lengths and areas delivered as JSON numbers are declared as `report.summary_value` numbers of the selected source feature, and buffers are checked by `geometry.metric_values` against the source segment delivered with them; those two checks are the family's targets. A selector's extra attributes and clip box have no binding. The median bias limit maps to `max_abs_median_error_m`, and a stated NAVD88-above-MLLW height to `output_datum_above_reference_m`.

## 14. T3 result (one run, 2026-11-30)

Report: `D:\AgentLayer-t3-runeport.json` (local). Product `da1017a`; mapping `7337a68`.

| Family | Wrong caught | Correct accepted | False assurance | False alarm | Not covered | Bars |
| --- | --- | --- | --- | --- | --- | --- |
| Bathymetry | 6 / 6 | 1 / 6 | 0 | 5 | 0 | not met |
| Web Mercator | 2 / 3 | 2 / 3 | 0 | 0 | 2 | not met |
| CRS area of use | 4 / 4 | 4 / 4 | 0 | 0 | 0 | met |
| Vector topology | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Spatial leakage | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Mass conservation | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| SAR orbit | 4 / 4 | 4 / 4 | 0 | 0 | 0 | met |
| Sentinel-2 baseline | 3 / 3 | 3 / 3 | 0 | 0 | 0 | met |
| Plain | — | 0 / 4 | 0 | 0 | 1 | — |

**Reading (§5): 0 false assurance and 6 of 8 families meeting their bars — prepare 0.13.0.** Every wrong bathymetry map was caught, including through the median limit added after T2.

What the misses show (read after scoring; T3 is now spent):

- **Bathymetry false alarms (5):** four correct maps are read with bilinear interpolation between the four surrounding cells, as their facts state, but the audit samples the containing cell; on steep slopes that alone drops agreement from the required 95 % to about 92 %. The fifth limits coverage to soundings shallower than 150 m; the audit has no depth limit on coverage. Neither sampling rule nor depth limit has a binding. Until both exist, bathymetry stays documented as experimental: its catches are reliable, its rejections of correct maps are not.
- **Web Mercator:** two county areas name a zipped Census shapefile as the source; `report.summary_value` cannot read a `.zip`.
- **Plain:** three reported statistics were judged `warn`, not `pass`; the reports hold other numbers no summary declares, which keeps them at review.

## 15. Order

1. This plan and the brief, committed before the author starts.
2. The sealed set on its own branch, hashes recorded.
3. The mapping, committed before the run.
4. One run, the score, the reading against §5.
5. One branch (`geova/phase12-measurement`) and one PR.

## 16. Out of scope

Agent runs, model calls, and any change to a check between sealing and scoring.

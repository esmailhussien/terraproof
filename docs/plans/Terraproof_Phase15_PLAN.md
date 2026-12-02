# Terraproof Phase 15 plan: does Terraproof answer the Earth Search offset question users keep asking?

> Status: **registered 2026-12-01, before any scene is collected.** Nothing selected, nothing run. This is the first phase under the "Choosing and Measuring Work" rules in [AGENTS.md](../../AGENTS.md) (18–22).

## 1. The documented problem (rule 18)

Three issues are open on [Element84/earth-search](https://github.com/Element84/earth-search). All three report that the `earthsearch:boa_offset_applied` flag of `sentinel-2-l2a` Items does not match the pixels.

| Issue | Opened | Report |
| --- | --- | --- |
| [#9](https://github.com/Element84/earth-search/issues/9) | 2023-07-25 | The metadata says the offset was not applied but it seems to have been, causing negative values. |
| [#66](https://github.com/Element84/earth-search/issues/66) | 2025-03-19 | Baseline 04.00, flag `false`, offset applied; seen around 2022 data, needed for model training. |
| [#71](https://github.com/Element84/earth-search/issues/71) | 2025-09-29 | 2025 scenes where applying −0.1 drives half of vegetation reflectance below 0. Example: `S2B_10SGF_20250808_0_L2A`. |

Terraproof's own measurements agree:

- Phase 13b found a flag-`false` scene whose pixels were already offset-removed.
- Phase 13c's sealed set found flag-`false` 2022 scenes whose pixels still carry the offset.
- Offset errors appeared in 5 % (13b) and 11 % (13c) of real public Sentinel-2 projects.

The linked `cirrus-geo/cirrus-earth-search#26` cannot be read: issues are disabled on that repository.

## 2. The use (rule 19)

**Who:** someone who reads Earth Search v1 `sentinel-2-l2a` and has decoded a band to reflectance, either with offset 0 or with −0.1.

**What they run:** no new code is involved.
```
terraproof check MY_REFLECTANCE.tif --reference-input BAND_DN.tif --stac-item ITEM.json --stac-asset red --processing-full-scan
```

**The answer they get:** `rs.scale_applied_once` says one of three things:
- `pass`: your decode matches the pixels;
- `fail`: your decode is off by the offset, and in which direction;
- `not-run`: these pixels cannot tell.

**What is known in advance:** the product, by design, answers only when the pixels show the offset was removed. When the flag is `false` or missing and the pixels still carry the offset, it says `not-run`. This phase measures how often that happens on the scenes users actually report.

## 3. Product (rule 20)

`geova/s2-checks-v2` at `0222bf6`: the data-check code measured in Phase 13c. Round 4 on that branch changes only `lint.py`. Nothing is built for this phase.

## 4. Scenes, fixed before any run

A collector agent gathers the scenes. It never runs Terraproof and does not read `src/terraproof/`.

- **Set A, named by users:**
  - Every Earth Search v1 `sentinel-2-l2a` Item named in issues #9, #66 and #71 (bodies and comments), whether by Item ID or by an unambiguous tile + date.
  - Each issue's JSON is saved with its SHA-256 on the collection date.
- **Set B, sampled:**
  - 32 Earth Search v1 `sentinel-2-l2a` Items with `s2:processing_baseline` ≥ 04.00 and `earthsearch:boa_offset_applied` `false` or missing: 8 each from 2022, 2023, 2024 and 2025.
  - Drawn with a seed written before the search, from one tile per draw, avoiding:
    - the 15 tiles named in `docs/SENTINEL2_CHECKS.md`;
    - the S2d / S2d2 tiles (33KVQ, 11SKD, 15TVG, 39RZH, 43TGH, 33VUF);
    - any tile over Lake Manzala.
- **Manifest:** Item IDs, Item JSON SHA-256 and the reason for each skip are frozen and hashed before any run.

## 5. Truth (independent of the product)

`tests/phase15_truth.py` is committed before the run and never imports `terraproof`. For each scene it works as follows.

1. **Find the same ESA product elsewhere:** the identical `s2:product_uri` in Planetary Computer `sentinel-2-l2a`, which keeps ESA's DN. If there is none, use Earth Search `sentinel-2-c1-l2a`, but only when its `s2:product_uri` is identical.
2. **Read the same 256 × 256 red-band (B04) window** from both. Use the first of three fixed window positions (centre, then two quarter points) with ≥ 10 000 jointly valid pixels.
3. **Decide the state of the Earth Search v1 pixels:**

| v1 pixels compared with the other copy | State |
| --- | --- |
| ≥ 99 % of jointly valid pixels equal `other − 1000` | `removed` |
| ≥ 99 % equal `other` | `present` |
| otherwise, or no identical product found | `undetermined`: excluded from the bars, counted |

The run script then writes two reflectance windows per scene from the v1 DN: `DN / 10000` (offset 0) and `(DN − 1000) / 10000` (offset −0.1). DN 0 becomes NaN in both. One of the two is the correct decode by the truth.

## 6. Bars, registered now

| Measure | Bar |
| --- | --- |
| **False assurance:** the wrong decode gets `pass` | **0. Required.** |
| **Wrong answers when it answers:** the correct decode gets `fail` | **0. Required.** |
| **Answer rate, `removed` scenes:** both decodes decided (correct `pass`, wrong `fail`) | reported, per year and for Set A |
| **Answer rate, `present` scenes** | reported; expected near 0 by design (§2) |
| **Share of flag-`false` scenes in each state, per year** | reported: this is the fact users are asking for |

| Outcome | Next (rule 22) |
| --- | --- |
| Required bars met | Publish `docs/SENTINEL2_OFFSET_STATE.md` with the measured table: which years and flags are which state, and what Terraproof answers. Draft a reply for issue #71 with the table and the one command, for the maintainer to post. It ships in the next release. |
| A required bar missed | Write down the failing scenes in the same page, and narrow the documented use to the cases that held. Draft the reply with the table only. There is no fix-and-remeasure round for this problem (rule 21). |

If the `present` answer rate is near 0, as expected, the page says so plainly: for those scenes, Terraproof cannot yet tell, and the table is the answer.

## 7. Order

1. Commit this plan before any scene is collected.
2. Collect the scenes and freeze the manifest.
3. Commit `tests/phase15_truth.py` and `tests/phase15_run.py`, then run once on `0222bf6`.
4. Score against §6 and record the result here.
5. Write the page and the reply draft. They go with the Phase 13b–13d PR.

## 8. Product, scenes and run record

- **Amendment to §5 step 1 (2026-12-01; before any truth or Terraproof run on a sampled scene):**
  - Planetary Computer serves a different generation of most products: same sensing time, baseline, orbit and tile, but a different production time. So an identical `s2:product_uri` there is rare.
  - The pair is searched in this order:
    1. identical URI in Planetary Computer;
    2. identical URI in Earth Search c1;
    3. Planetary Computer with the same URI apart from the production time.
  - The ≥ 99 % exact relation stays the guard. When two generations differ in value, the scene is `undetermined`, never assigned a state.
  - **Checked on four scenes outside both sets:**
    - 30SUG 2023 and 35TQM 2022: `removed`, via c1, 100 % at −1000.
    - 39RZH 2022: `present`, via the other Planetary Computer generation, 100 % equal. Terraproof gave `not-run` on both decodes, as §2 expects.
    - 43TGH 2022: `undetermined`; the generations differ.
- **Scenes frozen (2026-12-01):** `D:\AgentLayer-p15-scenes\manifest.json`, SHA-256 `86faf40e…fa7d`; seed 20261201; 420 grid candidate tiles.
  - **Set A: 18 Items named in #66 and #71.** 12 have the flag `false` and 6 `true`; #9 names none. #71's headline example `S2B_10SGF_20250808_0_L2A` is now served with the flag `true`.
  - **Set B: 32 Items, 8 per year from 2022 to 2025.** Every one has the flag `false` or missing.
  - **Disclosure:** one interrupted draw, restarted with the same seed. Run 2 reproduced run 1's 15 earlier picks exactly.
- **Result (2026-12-01, one run, product `0222bf6`):** files `D:\AgentLayer-evidence\phase15\truth.json`, `result.json`.
  - **Truth:** 25 of 50 scenes were determined, 24 `removed` and 1 `present`. The other 25 are `undetermined`:
    - 8 had no window with 10 000 jointly valid pixels;
    - 9 had a pair whose values do not match either relation, mostly another Planetary Computer generation;
    - 4 had no pair;
    - 4 failed to read.
  - **Required bars: met. False assurance 0, and 0 wrong answers.**
  - **Answer rate:**
    - `removed` scenes: 15 / 24 (62 %). The other 9 got `not-run`: fewer than 1 % of their DN are below 500, so the pixels cannot confirm.
    - `present` scenes: 0 / 1, as expected by design.
    - Set A: 10 / 12 scored.
  - **The state follows the processing baseline, not the flag** (determined scenes):

    | Baseline | Flag | Removed | Present |
    | --- | --- | --- | --- |
    | 05.09–05.11 | `true` | 4 | 0 |
    | 05.10–05.11 | `false` | 20 | 0 |
    | 04.00 (2022, Item version `_0_`) | `false` | 0 | 1 |

    - 2022 Items re-processed by Earth Search (version `_1_`, baseline 05.10) are offset-removed, whatever the flag says.
    - Baseline-04.00 Items are the ones that still carry the offset. This rests on 1 determined scene here, plus 1 in the §8 check (39RZH, outside both sets), plus the Phase 13c sealed set's 2022 scenes, so it is a small sample.
    - 2023 Items with the flag missing could not be determined: no pair, or the read failed.
  - **Outcome (§6):** publish the page and draft the reply.
  - **Flag counts across all search results** (a fact on its own): flag `true` is the norm, and `false` or missing is rare.
    - 2022: 63 / 471
    - 2023: 20 / 5 960
    - 2024: 13 / 876
    - 2025: 49 / 538

# Terraproof Phase 16 plan: stop certifying NDVI computed on Sentinel-2 DN that still carry the BOA offset

> Status: **registered 2026-12-02, before any product change or scene collection.** Nothing built, selected or run. It follows the "Choosing and Measuring Work" rules in [AGENTS.md](../../AGENTS.md) (18–22).

## 1. The documented problem (rule 18)

Since processing baseline 04.00 (January 2022), Sentinel-2 L2A DN carry `BOA_ADD_OFFSET = -1000`. Planetary Computer `sentinel-2-l2a` and Earth Search `sentinel-2-c1-l2a` serve them unchanged, so every user must remove the offset before computing an index. An NDVI on raw DN is biased low, because the offsets cancel in the numerator but add 2000 to the denominator.

| Evidence | What it shows |
| --- | --- |
| [microsoft/PlanetaryComputer#134](https://github.com/microsoft/PlanetaryComputer/issues/134) | **Opened 2022-11-23, still open, 14 comments; last asked 2026-08-10.** Users must apply the offset themselves. A maintainer wrote that the step should live in a library rather than be copied from script to script, and the official example's harmonisation code had a bug (an unassigned `clip`). |
| [microsoft/PlanetaryComputer#349](https://github.com/microsoft/PlanetaryComputer/issues/349) | NDVI from Planetary Computer differed from Sentinel Hub. A commenter pointed to the offset; the issue was closed for inactivity. |
| [Phase 13d](Terraproof_Phase13d_PLAN.md) | **9 of the 16 consequential errors** in 80 fresh public projects were normalized indices computed straight on raw Planetary Computer DN, plus 1 on `sentinel-2-c1-l2a`. |
| **Terraproof itself (probe, 2026-12-02)** | **`rs.index_formula` certifies the wrong NDVI.** Synthetic 200 × 200 `B04`/`B08` with the offset in the pixels (`uint16`, header scale 1, offset 0, `nodata=0`): <br>• NDVI on raw DN (mean 0.449): **`pass`**; <br>• correct NDVI (mean 0.668): **`fail`**. <br>The check decodes sources only from GeoTIFF header scale/offset, so it recomputes the user's own mistake. |

This is not another round of the `TP006` lint rule (rule 21). It is a different product, a data check, and it fixes a false assurance in Terraproof that the cited issues document.

## 2. The use (rule 19)

**Who:** someone who computed NDVI from Sentinel-2 L2A bands of Planetary Computer `sentinel-2-l2a` or Earth Search `sentinel-2-c1-l2a`.

**What they run:**
```
terraproof check NDVI.tif --index-formula ndvi --band red=B04.tif --band nir=B08.tif --stac-item ITEM.json
```

**The answer they get:** `rs.index_formula` says one of three things:
- `pass`: the NDVI matches reflectance decoded with the Item's offset;
- `fail`: it does not, and the message says when it matches raw DN instead (offset not removed) or DN − 1000 on a scene without the offset;
- `not-run`: the Item identifies Sentinel-2 L2A but its offset cannot be resolved.

**Without `--stac-item`:** the check behaves as before, from GeoTIFF headers only. Its message must say that the source decode was not verified. It must no longer say "calibrated" when the sources carry no scale/offset. This limit is documented, not fixed.

## 3. Product (rule 20): the smallest change

1. **Pass `stac_item` through:** `run_checks` already receives it; it now also goes to `check_index_formula`.
2. **Resolve the offset:** when the Item identifies Sentinel-2 L2A, `rs.index_formula` resolves the reflectance offset with **the same resolver `rs.scale_applied_once` already uses**. No new offset logic; acquisition dates are never used.
3. **Decode before recomputing:** a source with header scale 1 and offset 0 is decoded as `(DN + offset_DN) × scale` before the index is recomputed.
   - When the Item identifies Sentinel-2 L2A and the offset cannot be resolved, the result is `not-run`, never `pass`.
4. **Explain the failure:** a `fail` that matches the raw-DN index on ≥ 99 % of supported cells says so in the message and evidence.
5. **Leave the rest alone:** `--index-formula` without `--stac-item` keeps its arithmetic. Only the message changes (§2).

**Build:**
- An implementation agent builds this from a brief that does not cite this plan's scenes.
- I review it with probes, then run the full suite without `CI` on a clean worktree.
- The commit is pinned in §8 before any scene is collected.

## 4. Scenes, fixed before any run

A selector agent gathers the scenes. It never runs Terraproof and does not read `src/terraproof/`.

- **Set P, 32 Planetary Computer `sentinel-2-l2a` Items:**
  - 24 with `s2:processing_baseline` ≥ 04.00: 6 each from 2022, 2023, 2024 and 2025;
  - 8 before 04.00: from 2019–2021, with baseline < 04.00.
- **Set C, 8 Earth Search `sentinel-2-c1-l2a` Items:** from 2023–2025, baseline ≥ 04.00.
- **Draw:** one tile per draw, with a seed written before the search, cloud cover ≤ 30 %. These tiles are avoided:
  - the tiles named in `docs/SENTINEL2_CHECKS.md`;
  - the S2d / S2d2 tiles;
  - every tile in the Phase 15 manifest.
- **Manifest:** Item IDs, Item JSON SHA-256 and the reason for each skip are frozen and hashed before any run.

## 5. Truth (independent of the product)

`tests/phase16_truth.py` is committed before the run and never imports `terraproof`. For each scene:

1. **Read the offset from ESA's own metadata:** `BOA_ADD_OFFSET` for `B04` and `B08`, from the product metadata XML (`MTD_MSIL2A.xml`) linked by the Item.
   - When the XML has no `BOA_ADD_OFFSET`, the offset is 0; this is the case before 04.00.
   - When the XML cannot be read, the scene is `undetermined`: it is counted and excluded from the bars.
2. **Read the window:** the same 512 × 512 window of `B04` and `B08`, at the first of three fixed positions with ≥ 50 000 jointly valid pixels (DN > 0 in both).
3. **Write the deliverables** (DN 0 becomes NaN in every one):

| Deliverable | Formula | Correct when |
| --- | --- | --- |
| `correct` | NDVI of `DN + BOA_ADD_OFFSET` | always |
| `raw` | NDVI of `DN` | only when the offset is 0 (then identical to `correct`, not scored twice) |
| `minus1000` | NDVI of `DN − 1000` | only when the offset is −1000 (then identical to `correct`, not scored twice) |

Each scene therefore has one correct and one wrong deliverable:
- with offset −1000, `raw` is wrong;
- with offset 0, `minus1000` is wrong.

Bands keep their served header (including a missing `nodata` tag) and georeferencing.

## 6. Bars, registered now

| Measure | Bar |
| --- | --- |
| **False assurance:** a wrong NDVI gets `pass` with `--stac-item` | **0. Required.** |
| **Wrong answers:** a correct NDVI gets `fail` with `--stac-item` | **0. Required.** |
| **Answer rate:** scenes where both deliverables are decided (correct `pass`, wrong `fail`) with `--stac-item` | **≥ 80 %. Required.** Reported per set and per baseline side. |
| **Without `--stac-item`:** the same deliverables, product unchanged in arithmetic | reported: how many wrong NDVIs still pass. This is the documented limit. |

| Outcome | Next (rule 22) |
| --- | --- |
| All required bars met | Release it. Add the command and the measured table to `docs/SENTINEL2_CHECKS.md`. Draft a reply for microsoft/PlanetaryComputer#134 with the table and the one command, for the maintainer to post. |
| A required bar missed | Write down the failing scenes in the same page, narrow the documented use to the cases that held, and draft the reply with the table only. No fix-and-remeasure round for this problem (rule 21). |

**Claims stay narrow:**
- The claim covers NDVI only, on the two measured collections. The change also reaches the other formulas, but they are not measured here.
- Earth Search v1 `sentinel-2-l2a` is out of scope. Its offset state is covered by [Phase 15](Terraproof_Phase15_PLAN.md).

## 7. Order

1. Commit this plan before any product change or scene collection.
2. Build the change from a brief, review it with probes, pass the full suite, and record the commit in §8.
3. Collect the scenes and freeze the manifest.
4. Commit `tests/phase16_truth.py` and `tests/phase16_run.py`, then run once.
5. Score against §6 and record the result here.
6. Write the page section and the reply draft, then make one PR with the release.

## 8. Product, scenes and run record

### Product (pinned 2026-12-02, before any scene is collected)

**Commit `3c48817`** on `geova/index-offset`, branched from `4d4a806`. An implementation agent built it from a brief that does not cite this plan or its scenes. It changes 10 files; `rs_processing.py` and `lint.py` are unchanged.

**Review probes:** real CLI on synthetic 300 × 300 scenes with a DN-0 corner, before (`4d4a806`) and after (`3c48817`). The deliverables declare `nodata = NaN`.

| Case | Before | After |
| --- | --- | --- |
| Planetary Computer 05.10, raw-DN NDVI, with Item (nodata tag present or missing) | `pass` | **`fail`**, `matches_raw_dn_index: true` |
| Planetary Computer 05.10, correct NDVI, with Item | `fail` | **`pass`** |
| `sentinel-2-c1-l2a` 05.11 (`raster:bands` offset −0.1), raw / correct | `pass` / `fail` | **`fail`** (`matches_raw_dn_index`) / **`pass`** |
| Pre-04.00 (03.01), raw (correct here) / DN − 1000 | `pass` / `fail` | `pass` / `fail`, `matches_offset_subtracted_index: true` |
| Offset removed from NIR only | `fail` | `fail`, no diagnosis |
| Item without baseline; Item with both `B04` and `red` | `fail` | `not-run` |
| Raw-DN NDVI, no `--stac-item` | `pass` ("calibrated") | `pass`, "decoded from file headers only … not verified", `source_decode_verified: false` |

**Two side effects, accepted:**
- `rs.scale_applied_once` is no longer emitted when `--stac-item` comes only with an index request. Before, it was a spurious `not-run` on an index output.
- A non-Sentinel-2 Item now reaches the same resolver by href match. A Landsat probe gives `pass` for the correct NDVI and `fail` for raw DN. This is not measured here and is not claimed. The `fail` message still says "BOA offset" for Landsat.

**Known rule that affects the measurement:** the check's existing contract says an unsupported cell must be nodata in the output.
- A correct NDVI that writes NaN on DN-0 cells **without** a nodata tag therefore gets `fail`. Probe: 0 mismatched cells, and all of the `fail` comes from unsupported cells.
- This rule predates this phase and is not part of this problem.
- So the truth script's deliverables declare `nodata = NaN`. This is written here before any scene is collected.

**Full Python suite, without `CI`, on a clean worktree at `3c48817`:** 2374 passed, 4 skipped, 1 failed.
- **Failure:** `test_global_and_ancestor_checks`, the environment failure already recorded for `4d4a806` (the temporary folder must sit inside the checkout on this machine).
- **Skips:**
  - `test_phase11_t2_agent` (local Q0/S0b caches);
  - `test_product_build` ×2 (no `setuptools`);
  - `test_router` semantic model (not downloaded).
- The implementation agent's own run, in its environment: 2363 passed, 16 skipped, 0 failed.

### Scenes

**Draw rule, written 2026-12-02 before any search:**
- **Seed:** `20261202` (`seed.json`, SHA-256 `b0075957…8b9f`).
- **Candidates:** 390 MGRS tiles (`candidates.json`, SHA-256 `8cac7337…5823`).
  - They come from the Phase 15 grid (420 tiles, which already omits the `SENTINEL2_CHECKS` tiles, the S2d/S2d2 tiles and the Phase 15 Set A tiles).
  - Every tile in the Phase 15 manifest is then removed.
- **Procedure:**
  1. Create `rng = random.Random(seed)` once.
  2. Visit the slots in this fixed order:
     - Planetary Computer `sentinel-2-l2a`: 2022, 2023, 2024 and 2025, 6 each, baseline ≥ 04.00;
     - Planetary Computer: 2019 ×3, 2020 ×3, 2021 ×2, baseline < 04.00;
     - Earth Search `sentinel-2-c1-l2a`: 2023 ×3, 2024 ×3, 2025 ×2, baseline ≥ 04.00.
  3. For each year, shuffle the candidates not yet used by any earlier pick (`rng.shuffle`).
  4. Search each tile in turn: that calendar year, `eo:cloud_cover` ≤ 30, all pages.
  5. A tile is eligible when it has an Item with:
     - the tile code matching;
     - a parseable baseline on the right side of 04.00;
     - assets for B04 and B08;
     - `s2:nodata_pixel_percentage` ≤ 50, when the property is present.
  6. Pick `rng.choice(sorted eligible IDs)`. Each tile is used at most once across all sets.
- **Saved per pick:** the Item JSON as served by the API's Item endpoint, with its SHA-256.

**Scenes frozen (2026-12-02):** `D:\AgentLayer-p16-scenes\manifest.json`, SHA-256 `611fde68…2a88`.
- **Who drew them:** a selector agent. It never read `src/terraproof/`, never ran Terraproof and downloaded only STAC JSON. The draw ran once, with no network retries.
- **Picks:** 40 of 40.
  - P-post: 24, all 6 per year, baselines 04.00–05.11.
  - P-pre: 8, baselines 02.12 (7) and 03.00 (1).
  - C: 8, baselines 05.09–05.11.
- **Walk:** 87 tile tries: 40 picked, 41 with no Items and 6 with none eligible. In all 6, the nodata filter removed Items.
- **My check:**
  - Replaying the seeded walk order against the draw log reproduces all 87 tries.
  - Each of the 40 Items matches its hash, its collection, the year, the side of 04.00, cloud ≤ 30, nodata ≤ 50 and its B04/B08 assets.
  - The 40 tiles are all distinct.
- **Tile codes:**
  - Planetary Computer `s2:mgrs_tile` is zero-padded.
  - Earth Search c1 `grid:code` appears in both forms. Both were searched and merged by ID. This affected two walked tiles, and both returned nothing.
- **Product metadata link:** the c1 Items link their product metadata as `product_metadata.xml`, not by the name `MTD_MSIL2A.xml`.
  - The truth script must therefore confirm that the XML is a Level-2A product metadata document.
  - It may read the offset as 0 only from such a document with no `BOA_ADD_OFFSET`. Anything else is `undetermined`.

### Scripts (committed before the run)

- **`tests/phase16_truth.py`:**
  - Reads `BOA_ADD_OFFSET` for B04/B08 from the Item's product metadata XML.
  - Checks that the document is `Level-2A_User_Product` and that its `PRODUCT_URI` matches the Item's.
  - Writes the 512 × 512 band windows as served, plus `ndvi_raw.tif` and `ndvi_minus1000.tif` (float32, `nodata = NaN`).
- **`tests/phase16_run.py`:**
  - Refuses to run unless the product is a clean `3c48817` and `terraproof` imports from it.
  - Checks both deliverables with and without `--stac-item` before reading the truth label.
  - Scores against §6.
- **Checked before committing, on nothing from the frozen set:**
  - **The XML parser** was tried on three Items from tile 36RUV, which is excluded from the draw: Planetary Computer 05.10 gave −1000, Planetary Computer 02.12 gave 0, and Earth Search c1 05.10 (`product_metadata.xml`) gave −1000.
  - **Both scripts** ran end to end on the synthetic probe scene.

### Run (2026-12-02, once)

**Setup:** scripts `47f4fa4`, product `3c48817` (clean, imported from the pinned worktree), manifest `611fde68…2a88`. Evidence is in `D:\AgentLayer-evidence\phase16\`:
- `p16-result.json` (SHA-256 `6adfcbb5…b4c9`);
- `p16-truth.json` (`9867c543…4a0d`);
- `p16-run.log`;
- `work/`, the deliverables.

**Truth:** 40 of 40 scenes determined, none undetermined.
- The offset is −1000 on all 24 P-post and all 8 C scenes.
- It is 0 on all 8 P-pre scenes (no `BOA_ADD_OFFSET` in the Level-2A metadata).

| Set | Scenes | Answered with `--stac-item` | False assurance | Wrong answers | Wrong NDVI that passes without `--stac-item` |
| --- | --- | --- | --- | --- | --- |
| P-post (Planetary Computer, ≥ 04.00) | 24 | **24** | 0 | 0 | **24** |
| P-pre (Planetary Computer, < 04.00) | 8 | **8** | 0 | 0 | 0 |
| C (Earth Search c1) | 8 | 0 | 0 | **8** (invalid deliverable, see below) | 0 |
| **All** | 40 | 32 (80 %) | **0** | 8 | 24 |

**Planetary Computer, 32 of 32 answered:**
- Every wrong NDVI failed with the right diagnosis: `matches_raw_dn_index` on P-post and `matches_offset_subtracted_index` on P-pre.
- Without `--stac-item`, the product still passes all 24 raw-DN NDVIs on P-post. This is the documented limit, now measured.

**C, 8 wrong answers, from a defect in the truth script, not in the product:**
- **What c1 serves:** Earth Search c1 bands declare scale 0.0001 / offset −0.1 in their GeoTIFF header. Before the run, this plan said they declare 1/0.
- **What the script did:** `tests/phase16_truth.py` copied each band's header scale/offset onto both NDVI files. So the "correct" C deliverable declared NDVI × 0.0001 − 0.1, which is not the correct NDVI.
- **Terraproof was right** to `fail` both C deliverables, with or without the Item. It decoded the bands from their own headers (`source_decode_verified: true` even without the Item).
- **Planetary Computer was unaffected:** its bands declare 1/0, so its NDVI files carry 1/0, as checked.
- **What C does tell us:** a c1 user whose loader keeps the header decode already gets the offset removed. On c1, the false assurance this phase targets needs a loader that drops the header scale/offset.

**Bars (§6):**

| Bar | Result |
| --- | --- |
| False assurance 0 | **met** (0 of 40) |
| Wrong answers 0 | **missed as scored** (8, all C, all from the deliverable defect above) |
| Answer rate ≥ 80 % | 32 of 40 = 80 %, met as scored; 32 of 32 on Planetary Computer |

By §6, a missed required bar narrows the documented use to the cases that held: **Planetary Computer `sentinel-2-l2a`, both sides of 04.00**. Whether to re-check the C set with the deliverable defect fixed and the product unchanged is a decision recorded below, not taken here.

### Correction of the measuring tool (decided by the maintainer, 2026-12-02, before the re-check)

The maintainer chose to re-check set C once, with the truth-script defect fixed.

**Fixed:** `tests/phase16_truth.py` no longer copies band scale/offset onto NDVI files. The band copies still keep their served header. A synthetic test with c1's header confirms both.

**Unchanged:**
- the product (`3c48817`);
- the frozen scenes and manifest;
- `tests/phase16_run.py`;
- the bars.

**Scope:**
- The re-check covers only the 8 C scenes. The truth script runs with `SETS = C`, into a separate work folder.
- The Planetary Computer results above stand as measured, and are not rerun.

**Rules for the re-check:**
- It is the only re-check. Whatever it shows is recorded, with the first C result kept above.
- This corrects the measuring tool, not the product. It is therefore not a fix-and-remeasure round in the sense of `AGENTS.md` rule 21.

### C re-check (2026-12-02, once)

**Setup:** scripts `678c846`, product `3c48817`. Evidence in `D:\AgentLayer-evidence\phase16\`:
- `p16c-result.json` (SHA-256 `87e6e56d…3894`);
- `p16c-truth.json` (`a229a594…138a`);
- `p16c-run.log`;
- `work-c-recheck/`.

**Truth:** all 8 C scenes determined, offset −1000.

| Set | Scenes | Answered with `--stac-item` | False assurance | Wrong answers | Wrong NDVI that passes without `--stac-item` |
| --- | --- | --- | --- | --- | --- |
| C (Earth Search c1), re-check | 8 | **8** | 0 | 0 | 0 |

**Diagnosis:** the 8 wrong C NDVIs fail with the generic message, with no `matches_raw_dn_index`. The c1 bands declare the decode in their header, so the product takes the header path (`header-matches-stac`), and the raw-DN diagnosis runs only for bands it decoded from the Item.

**Without `--stac-item`:** on c1, the product decodes from the band headers and answers all 8 correctly (`source_decode_verified: true`).

### Outcome (§6)

Planetary Computer as first measured, plus C from the re-check:

| Bar | Result |
| --- | --- |
| False assurance 0 | **met**: 0 of 40 (and 0 in the invalid first C pass) |
| Wrong answers 0 | **met**: 0 of 40 |
| Answer rate ≥ 80 % | **met**: 40 of 40 (P-post 24/24, P-pre 8/8, C 8/8) |

**Documented limit, measured:** without `--stac-item`, all 24 raw-DN NDVIs on Planetary Computer ≥ 04.00 still `pass`. On c1, the band headers carry the decode, so the wrong NDVI fails even without the Item.

**What to tell users (narrow):**
- **NDVI from Planetary Computer `sentinel-2-l2a`:** pass `--stac-item`. Measured on 32 scenes on both sides of 04.00, with no false assurance, no wrong answer and the cause named on every failure.
- **Earth Search c1:** files that keep their header decode are checked correctly with or without the Item (8 scenes).
- **Not claimed:** other indices, other collections, and loaders that write bands without their header.

**Next (rule 22):**
- the measured table and command in `docs/SENTINEL2_CHECKS.md`;
- a reply draft for microsoft/PlanetaryComputer#134;
- the product merged into the release PR.

## 9. Out of scope

- The `nodata=0` tag missing from Planetary Computer files ([microsoft/PlanetaryComputer#513](https://github.com/microsoft/PlanetaryComputer/issues/513)). The scenes keep their served header, so the result covers both header states; this phase makes no separate claim about it.
- Indices other than NDVI, the `TP006` lint rule, and agent runs.

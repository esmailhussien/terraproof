# Terraproof Phase 17 plan: stop certifying NDVI computed on raw Landsat Collection 2 Level-2 DN

> Status: **registered 2026-12-02, before any product change or scene collection.** Nothing built, selected or run. It follows the "Choosing and Measuring Work" rules in [AGENTS.md](../../AGENTS.md) (18–22).

## 1. The documented problem (rule 18)

Landsat Collection 2 Level-2 surface reflectance is stored as integer DN with reflectance = DN × 0.0000275 − 0.2. An NDVI computed straight on the DN is biased, because the −0.2 offset does not cancel. No error is raised.

| Evidence | What it shows |
| --- | --- |
| [microsoft/PlanetaryComputerExamples#310](https://github.com/microsoft/PlanetaryComputerExamples/issues/310) | **Open since 2025-11-13, no answer.** Planetary Computer's own `landsat-c2-example` notebook computes NDVI from `red` and `nir08` as loaded by `odc.stac`, on raw DN. |
| [opendatacube/odc-stac#55](https://github.com/opendatacube/odc-stac/issues/55) | Open since 2022-04, 13 comments: the `raster:bands` scale/offset is not applied on load, so users get DN. |
| GIS StackExchange, 2024–2026 | At least 6 questions from different users about this scaling, including 483256 (2024, 1 065 views), 488300, 493644, 501051 and 501477 (2026). The mistakes: dividing by 10 000 (the Collection 1 habit, which leaves NDVI the same as on raw DN), leaving out the offset, or not masking fill 0. |
| **Terraproof itself (probe, 2026-12-02, real scene `LC08_L2SP_176039_20240326_02_T1`, 512 × 512 centre window)** | **`rs.index_formula` certifies the wrong NDVI.** <br>• Without `--stac-item`: raw-DN NDVI (mean 0.074) **`pass`**; correct NDVI (mean 0.120) **`fail`**. <br>• With `--stac-item`: **`not-run`** for both ("STAC Item assets disagree on band scale"), because no Landsat role is mapped to an asset. <br>• With `--band-asset red=red --band-asset nir=nir08` added: correct `pass`, raw `fail`, but the message wrongly blames a Sentinel-2 "BOA offset". |

This is not another round of Phase 16 (rule 21). It is a different collection, with its own documented problem.

## 2. The use (rule 19)

**Who:** someone who computed NDVI from Planetary Computer `landsat-c2-l2` Landsat 8 or 9 surface reflectance.

**What they run:**
```
terraproof check NDVI.tif --index-formula ndvi --band red=SR_B4.tif --band nir=SR_B5.tif --stac-item ITEM.json
```

**The answer they get:** `rs.index_formula` says one of three things.
- **`pass`:** the NDVI matches reflectance decoded with the Item's scale and offset.
- **`fail`:** the NDVI does not match. When it matches NDVI on raw DN instead, the message says so in Landsat terms, without mentioning a Sentinel-2 BOA offset.
- **`not-run`:** the Item cannot be resolved.

**Without `--stac-item`:** the check behaves as now, and its message already says that the decode was not verified. This limit is documented, not fixed.

## 3. Product (rule 20): the smallest change

1. **Default assets:** when the Item is a Landsat Collection 2 Level-2 Item (from its `collection` or `platform`, never from file names or values), index roles map to its assets by default:
   - `red` → `red`;
   - `green` → `green`;
   - `blue` → `blue`;
   - `nir` → `nir08`;
   - `swir1` → `swir16`;
   - `swir2` → `swir22`;
   - `pre_*` / `post_*` the same.

   `--band-asset` still overrides.
2. **Decode:** the existing resolver and decode rule (Phase 16), with the asset's `raster:bands` scale/offset. No new decode logic.
3. **Message:** a `fail` that matches the raw-DN index names "DN without the scale/offset the STAC Item states". It mentions the Sentinel-2 BOA offset only for Sentinel-2 Items.
4. **Leave the rest alone:** Sentinel-2 behaviour and every other check stay unchanged.

**Build:**
- An implementation agent builds this from a brief that does not cite this plan's scenes.
- I review it with probes, run the full suite without `CI` on a clean worktree, and pin the commit in §8 before any scene is collected.

## 4. Scenes, fixed before any run

A selector agent gathers the scenes. It never runs Terraproof and does not read `src/terraproof/`.

- **40 Planetary Computer `landsat-c2-l2` Items, collection category T1:**
  - **Landsat 8:** 4 each from 2021, 2022, 2023, 2024 and 2025.
  - **Landsat 9:** 5 each from 2022, 2023, 2024 and 2025.
- **Draw:**
  - One WRS-2 path/row per pick, from the Phase 15 latitude/longitude grid points (an Item must contain the point), with `eo:cloud_cover` ≤ 30.
  - The seed is written before the search.
  - Path/row 176/039 (the probe scene) is excluded.
- **Manifest:** Item IDs, Item JSON SHA-256 and the reason for each skip, frozen and hashed before any run.

## 5. Truth (independent of the product)

`tests/phase17_truth.py` is committed before the run and never imports `terraproof`. For each scene:

1. **Scale and offset:** read `REFLECTANCE_MULT_BAND_4/5` and `REFLECTANCE_ADD_BAND_4/5` from the Item's USGS `MTL.json`, not from STAC.
   - A missing, unparseable or unexpected value (anything but 2.75e-05 / −0.2) leaves the scene `undetermined`.
   - An MTL whose `LANDSAT_PRODUCT_ID` differs from the Item's also leaves it `undetermined`.
2. **Window:** the same 512 × 512 window of `SR_B4` and `SR_B5`, at the first of three fixed positions (centre, then two quarter points of the raster) with ≥ 50 000 jointly valid pixels (DN > 0 in both).
3. **Deliverables:**
   - the two band windows as served (header, nodata tag, georeferencing);
   - `ndvi_correct.tif`, the NDVI of DN × MULT + ADD;
   - `ndvi_raw.tif`, the NDVI of DN.

   Both NDVI files are float32, declare `nodata = NaN`, and never inherit the band scale/offset (the Phase 16 lesson). DN 0 becomes NaN.
4. **Before the run:** the parser and writer are checked on scenes outside the drawn set (such as the probe scene).

## 6. Bars, registered now

| Measure | Bar |
| --- | --- |
| **False assurance:** raw-DN NDVI gets `pass` with `--stac-item` | **0. Required.** |
| **Wrong answers:** correct NDVI gets `fail` with `--stac-item` | **0. Required.** |
| **Answer rate:** scenes with correct `pass` and raw `fail`, with `--stac-item` and no `--band-asset` | **≥ 80 %. Required.** Reported per platform. |
| **Without `--stac-item`:** the same deliverables | Reported: how many raw-DN NDVIs still pass. This is the documented limit. |

| Outcome | Next (rule 22) |
| --- | --- |
| All required bars met | Release it. Add the command and the measured table to `docs/SENTINEL2_CHECKS.md` (or a Landsat section beside it). Draft a reply for microsoft/PlanetaryComputerExamples#310 with the table and the one command, for the maintainer to post. |
| A required bar missed | Write down the failing scenes, narrow the documented use to the cases that held, and draft the reply with the table only. No fix-and-remeasure round for this problem (rule 21). Only a defect in the measuring tool itself may be corrected, once, with the product unchanged and the correction recorded here before the re-check. |

**Claims stay narrow:**
- NDVI only.
- Planetary Computer `landsat-c2-l2`, Landsat 8 and 9, category T1.
- Not claimed: Landsat 4–7, surface temperature, Earth Search's Landsat collection, other indices, and fill (DN 0) that is left unmasked.

## 7. Order

1. Commit this plan before any product change or scene collection.
2. Build the change from a brief, review it with probes, pass the full suite, and record the commit in §8.
3. Collect the scenes and freeze the manifest.
4. Commit `tests/phase17_truth.py` and `tests/phase17_run.py`, check them on scenes outside the drawn set, then run once.
5. Score against §6 and record the result here.
6. Write the page section and the reply draft, then make one PR with the release.

## 8. Product, scenes and run record

### Product (pinned 2026-12-02, before any scene is collected)

**Commit `d8e39ec`** on `geova/landsat-index`, branched from `a5a9e61`. An implementation agent built it from a brief that does not cite this plan. Only `index_formula.py`, tests and docs change; Sentinel-2 messages are unchanged.

**Real-scene probe:** `LC08_L2SP_176039_20240326_02_T1` (the probe scene, excluded from the draw).

| Case | v0.14.0 | `d8e39ec` |
| --- | --- | --- |
| Raw-DN NDVI, `--stac-item` only | `not-run` | **`fail`**, `matches_raw_dn_index`, Landsat wording, assets `red`/`nir08` |
| Correct NDVI, `--stac-item` only | `not-run` | **`pass`** |
| Without `--stac-item` (raw / correct) | `pass` / `fail` | `pass` / `fail` (documented limit) |

**Full Python suite, without `CI`, on a clean worktree at `d8e39ec`:** 2381 passed, 4 skipped, 1 failed, 1 error.
- **The error:** the known upstream NOAA hash drift (`coops/9412110_station.json`).
- **The failure:** the environment-caused `test_global_and_ancestor_checks`.
- **The implementation agent's own run:** 2371 passed, 16 skipped, 0 failed.

### Scenes

**Draw rule, written 2026-12-02 before any search:**
- **Seed:** `2026120217` (`seed.json`, SHA-256 `97f30233…5331`).
- **Candidates:** the 420 points of the Phase 15 grid (`candidates.json`, SHA-256 `cef5cbe9…f2bb`), as `[lon, lat]`, latitude-major. Points over the ocean return no Items.
- **Procedure:**
  1. Create `rng = random.Random(seed)` once.
  2. Visit the slots in this fixed order:
     - Landsat 8: 2021, 2022, 2023, 2024, 2025, 4 picks each;
     - then Landsat 9: 2022, 2023, 2024, 2025, 5 picks each.
  3. For each slot year, shuffle the points not yet used (`rng.shuffle`).
  4. Search each point in turn on Planetary Computer `landsat-c2-l2`:
     - Items that contain the point (`intersects`);
     - that calendar year;
     - `platform` equal to the slot's;
     - `landsat:collection_category` T1;
     - `eo:cloud_cover` ≤ 30;
     - all pages.
  5. An Item is eligible when all of these hold:
     - it has the `red`, `nir08` and `mtl.json` assets;
     - its WRS-2 path/row is not 176/039;
     - its path/row was not already picked.
  6. Pick `rng.choice(sorted eligible IDs)`, then mark the point and the path/row as used.
- **Saved per pick:** the Item JSON as served by the Item endpoint, with its SHA-256.

**Scenes frozen (2026-12-02):** `D:\AgentLayer-p17-scenes\manifest.json`, SHA-256 `d4f6683f…0fbf`.
- **Who drew them:** a selector agent. It never read `src/terraproof/`, never ran Terraproof and downloaded only STAC JSON. The draw ran once, with no network retries.
- **Before the draw, one look at pagination:** a single `limit: 2` search, with no `rng` use and nothing saved.
- **Picks:** 40 of 40.
  - Landsat 8: 2021–2025, 4 each.
  - Landsat 9: 2022–2025, 5 each.
  - 87 points walked: 40 picked and 47 with no Items (ocean); no point had Items but none eligible.
- **My check:**
  - Replaying the seeded walk against the draw log reproduces all 87 tries.
  - All 40 Items match their hash, platform, T1, cloud ≤ 30, year and the `red`/`nir08`/`mtl.json` assets.
  - All 40 path/rows are distinct, and 176/039 is absent.
- **Two picks are unusual but inside the rule:**
  - `LC08_L2SR_080098_20231001_02_T1` is a surface-reflectance-only product.
  - `LC09_L2SP_226237_20230704_02_T1` is an ascending-pass row near 75° N.

### Scripts (committed before the run)

- **`tests/phase17_truth.py`:**
  - Reads REFLECTANCE_MULT/ADD for bands 4 and 5 from the Item's USGS `mtl.json`.
  - Checks that the MTL product ID, without its processing date, matches the Item.
  - Writes the 512 × 512 band windows as served, plus `ndvi_correct.tif` and `ndvi_raw.tif` (float32, `nodata = NaN`, no inherited scale/offset).
- **`tests/phase17_run.py`:**
  - Refuses to run unless the product is a clean `d8e39ec` and `terraproof` imports from it.
  - Checks both deliverables with and without `--stac-item` (never `--band-asset`) before reading the truth label.
  - Scores against §6, per platform.
- **Checked before committing, on nothing from the frozen set:**
  - **End to end on the probe scene `LC08_L2SP_176039_20240326_02_T1`:**
    - **MTL:** read 2.75e-05 / −0.2, and the product ID matched.
    - **Window:** the centre window had 262 144 valid pixels.
    - **Headers:** the bands keep uint16 / nodata 0 / 1·0; the NDVI files are float32 / NaN / 1·0.
    - **Product:** `pass` for correct and `fail` (diagnosed) for raw with the Item; `fail`/`pass` without it.
  - **The parser** refuses a mismatched product ID and an unexpected offset.

### Run (2026-12-02, once): the measuring tool failed

**Setup:** scripts `4ca5df0`, product `d8e39ec`, manifest `d4f6683f…0fbf`. Evidence in `D:\AgentLayer-evidence\phase17\`:
- `p17-result.json` (SHA-256 `358bd0a4…79c8`);
- `p17-truth.json` (`f9d806a8…9892`);
- `p17-run.log`.

**Truth:** 1 of 40 determined; **39 undetermined**, all from network reads in the truth script.
- **32 scenes:** HTTP 429 "Too Many Requests" from Planetary Computer's signing API. The script signs three hrefs per scene with no retry or pause, and the limit was reached after the eighth scene.
- **7 scenes:** HTTP 404 "BlobNotFound" on `mtl.json`.
  - Checked afterwards for `LC08_L2SP_022049_20211224_02_T1`: the Item's `mtl.json` blob does not exist, while its `mtl.xml`, `mtl.txt`, `red` and `nir08` do. The live Item links the same missing file.
  - So for some Items, Planetary Computer serves no `mtl.json`.

**The one determined scene** (`LC08_L2SP_126036_20221017_02_T1`): with `--stac-item`, the correct NDVI got `pass` and the raw-DN NDVI `fail` (diagnosed). Without the Item: `fail` / `pass`.

**Bars:** not scorable. One determined scene measures nothing, so no outcome is drawn from this run.

**Correction (§6 allows one, of the measuring tool only, with the product unchanged, recorded before the re-check):**
1. Sign with one anonymous collection token (`/api/sas/v1/token/landsateuwest/landsat-c2`) instead of one call per href. Retry 429 and 5xx with backoff.
2. Read the USGS MTL from `mtl.json`. When that blob is missing, fall back to `mtl.xml`, the same USGS file in XML, with the same fields and the same product-ID check.

Nothing else changes: the product, scenes, run script and bars stay as they are. The re-check covers all 40 scenes once and is recorded below, with this failed run kept above.

## 9. Out of scope

- Unmasked fill (DN 0 decoded to −0.2): a separate mistake, reported in GIS.SE 501051. This phase makes no claim about it.
- The MODIS `scale_factor = 10000` convention, zonal statistics over nodata, PROJ ballpark transforms. They are candidates found in the same search, recorded for later.

**Correction tested before the re-check, on the probe scene only (outside the drawn set):** token signing worked end to end. `mtl.xml` gives the same 2.75e-05 / -0.2 and product ID as `mtl.json`, and the fallback reads `mtl.xml` when `mtl.json` returns 404.

### Re-check (2026-12-02, once)

**Setup:** scripts `4a2f2ed`, product `d8e39ec`, manifest `d4f6683f…0fbf`. Evidence in `D:\AgentLayer-evidence\phase17\`:
- `p17b-result.json` (SHA-256 `f740acd3…b627`);
- `p17b-truth.json` (`2173bc69…6b99`);
- `p17b-run.log`;
- `work-recheck/`.

**Truth:** 40 of 40 determined, all with MULT 2.75e-05 / ADD −0.2 and a matching product ID.
- The MTL came from `mtl.json` for 23 scenes.
- For the other 17, the Item's `mtl.json` blob is missing on Planetary Computer, and `mtl.xml` was read instead.

| Platform | Scenes | Answered with `--stac-item` (correct `pass`, raw `fail`) | False assurance | Wrong answers | Raw-DN NDVI that passes without `--stac-item` |
| --- | --- | --- | --- | --- | --- |
| Landsat 8 | 20 | **20** | 0 | 0 | **20** |
| Landsat 9 | 20 | **20** | 0 | 0 | **20** |
| **All** | 40 | **40** | **0** | **0** | 40 |

All 40 raw-DN failures carry `matches_raw_dn_index` and the Landsat wording.

### Outcome (§6)

| Bar | Result |
| --- | --- |
| False assurance 0 | **met** (0 of 40) |
| Wrong answers 0 | **met** (0 of 40) |
| Answer rate ≥ 80 % | **met** (40 of 40) |

**Documented limit, measured:** without `--stac-item`, all 40 raw-DN NDVIs still `pass`. The band files declare scale 1 / offset 0, so only the Item carries the decode.

**What to tell users (narrow):** for NDVI from Planetary Computer `landsat-c2-l2`, Landsat 8 or 9, category T1, pass `--stac-item`. The run gave no false assurance and no wrong answer on 40 scenes, and every failure named the cause. No other Landsat missions, products or indices are claimed.

**Found on the way:**
- **Missing `mtl.json`:** 17 of 40 drawn Items link an `mtl.json` that does not exist on Planetary Computer, while `mtl.xml` and `mtl.txt` do. This was seen across both platforms and several years, and could be reported to Planetary Computer separately.

**Next (rule 22):**
- the measured table and command in the docs;
- a reply draft for microsoft/PlanetaryComputerExamples#310;
- the product in the release PR.

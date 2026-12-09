# Sentinel-2 checks and high-precision lint rules

Sentinel-2 Level-2A reflectance workflows fail silently in four recurring ways (measured in
[Phase 13](plans/Terraproof_Phase13_PLAN.md), where 6 of 30 public Sentinel-2 projects had a
consequential error):

1. **Baseline-04.00 BOA offset mismatch** (`-1000` DN / `-0.1` reflectance applied twice on catalogs
   that already shifted stored pixels, or omitted on catalogs that did not).
2. **Reflectance not decoded** (raw integer DNs delivered, or scale applied twice).
3. **DN `0` (NO_DATA) leaking into outputs or statistics** (especially when a raw band GeoTIFF omits
   the GDAL `nodata=0` tag or is read without `masked=True`).
4. **Scene Classification Layer (SCL) masking errors** (rejected SCL classes left valid, or declared
   valid classes wrongly masked).

Terraproof addresses these by extending its existing data checks (`rs.scale_applied_once`,
`rs.baseline_consistency`, `rs.cloud_mask_applied`) — without creating parallel duplicate systems —
and adding two high-precision static lint rules (`TP006`, `TP007`).

## Measured on real work

Each row is one registered measurement on material that nobody tuned against.

| What | Material | Result |
| --- | --- | --- |
| **Data checks** (`rs.scale_applied_once`, `rs.cloud_mask_applied`) | 45 sealed cases from real public Sentinel-2 Items, built by an independent author ([Phase 13c](plans/Terraproof_Phase13c_PLAN.md)) | No wrong output passed. Every family caught ≥ 80 % of its wrong cases and accepted ≥ 80 % of its correct ones. |
| **Offset check on scenes users reported** | 50 Earth Search v1 Items, 25 of them with a known state ([Phase 15](plans/Terraproof_Phase15_PLAN.md)) | It never passed a wrong decode and never failed a correct one. It answered for 15 of 24 offset-removed scenes, and 0 of 1 offset-present scene. |
| **`TP006` / `TP007` lint rules** | 80 fresh public projects that name their catalogue ([Phase 13d](plans/Terraproof_Phase13d_PLAN.md)) | 4 of 5 decided flags were real (80 %). They found 3 of the 16 consequential errors the reviewer found (19 %). |
| **NDVI check with `--stac-item`** (`rs.index_formula`) | 40 real scenes drawn by seed: 32 Planetary Computer `sentinel-2-l2a` (24 at baseline ≥ 04.00, 8 before) and 8 Earth Search `sentinel-2-c1-l2a` ([Phase 16](plans/Terraproof_Phase16_PLAN.md)) | Answered all 40: every correct NDVI passed and every wrong one failed. On Planetary Computer, every failure named its cause. |
| **Landsat NDVI check with `--stac-item`** (`rs.index_formula`) | 40 real Planetary Computer `landsat-c2-l2` T1 scenes drawn by seed, 20 Landsat 8 and 20 Landsat 9 ([Phase 17](plans/Terraproof_Phase17_PLAN.md)) | Answered all 40: every correct NDVI passed and every raw-DN NDVI failed, with its cause named. |

**What this means for the lint rules:** a `TP006` / `TP007` flag is usually right, but **silence is not a clean bill**.
- In that corpus, 14 of 80 projects had a consequential Sentinel-2 error, and 13 of them involved the BOA offset.
- Most of the misses compute NDVI-style indices on raw Planetary Computer DN, through helpers, loops or composites that the rules do not follow.
- For that error, check the output rather than the code: [`rs.index_formula` with `--stac-item`](#stac-driven-spectral-index-check-rsindex_formula).

---

## Catalog comparison: how BOA offset behaves

The Sentinel-2 Level-2A `BOA_ADD_OFFSET` (`-1000` DN = `-0.1` reflectance) introduced in ESA
processing baseline `04.00` (January 2022) is **not** uniform across distributors, and ESA
reprocessing assigns newer baselines to older acquisitions. Terraproof **never guesses the offset
from acquisition dates**.

| Catalog / distributor | Collection | Stored DNs (`baseline >= 04.00`) | STAC metadata signals | Required pixel decode |
|---|---|---|---|---|
| **Element 84 Earth Search v1** | `sentinel-2-l2a` | Offset **already removed** from stored pixels (stale `raster:bands.offset: -0.1` left un-updated) | `s2:processing_baseline >= "04.00"`, `earthsearch:boa_offset_applied: true`, `raster:bands.offset: -0.1` | `DN * 0.0001` (offset `0.0`; `boa_offset_applied: true` is authoritative, pixels only confirm when `>= 1%` `< 500`) |
| **Element 84 Earth Search v1** | `sentinel-2-c1-l2a` | Raw ESA Collection 1 DNs (**offset NOT removed**) | `s2:processing_baseline >= "04.00"`, `raster:bands.offset: -0.1` | `(DN - 1000) * 0.0001` (offset `-0.1`) |
| **Microsoft Planetary Computer** | `sentinel-2-l2a` | Raw ESA DNs (**offset NOT removed**) | `s2:processing_baseline >= "04.00"`, no `earthsearch:boa_offset_applied` | `(DN - 1000) * 0.0001` (offset `-0.1`) |
| **ESA CDSE / SAFE (post-04.00)** | `sentinel-2-l2a` | Raw ESA DNs (**offset NOT removed**) | `s2:processing_baseline >= "04.00"`, `raster:bands.offset: -0.1` | `(DN - 1000) * 0.0001` (offset `-0.1`) |
| **Any catalog (pre-04.00)** | `sentinel-2-l2a` | Pre-04.00 DNs (no BOA offset) | `s2:processing_baseline < "04.00"`, `raster:bands.offset: 0` | `DN * 0.0001` (offset `0.0`) |

**Exception on Earth Search v1:** Items still at baseline `04.00` (2022, Item version `_0_`) were measured with the offset **still in the pixels**. For that, and for what the `earthsearch:boa_offset_applied` flag does and does not tell you, see [Earth Search v1 offset state](SENTINEL2_OFFSET_STATE.md).

---

## 1. STAC-driven reflectance check (`rs.scale_applied_once`)

Pass the delivered reflectance raster, the raw DN band (`--reference-input`), and the local STAC
Item JSON (`--stac-item`, plus optional `--stac-asset` when assets disagree or to name the band):

```bash
# Earth Search v1 sentinel-2-l2a (earthsearch:boa_offset_applied=true -> expects offset 0.0)
python -m terraproof check out/red_refl.tif \
    --reference-input raw/B04.tif \
    --stac-item raw/es_v1_item.json \
    --stac-asset red \
    --processing-full-scan

# Planetary Computer post-04.00 (s2:processing_baseline="05.09" -> expects offset -0.1)
python -m terraproof check out/nir_refl.tif \
    --reference-input raw/B08.tif \
    --stac-item raw/pc_item.json \
    --stac-asset B08 \
    --processing-full-scan
```

The same bindings (`stac_item`, `stac_asset`) work identically in MCP `run_checks`, verification
contracts, and `terraproof.toml`:

```toml
schema = "terraproof.project/1"

[[deliverables]]
name = "b04-reflectance"
outputs = ["out/red_refl.tif"]
goals = ["scaled-reflectance"]
expect = "reflectance"
reference_input = "raw/B04.tif"
stac_item = "raw/es_v1_item.json"
stac_asset = "red"
processing_full_scan = true
```

### What `rs.scale_applied_once` verifies with `--stac-item`

- **Scale applied exactly once:** reads STAC 1.0 `raster:bands` (`scale`, `offset`, `nodata`) or
  STAC 1.1 `bands` (`raster:scale`, `raster:offset`, `nodata`), defaulting scale to `0.0001` only
  when the item is explicitly Sentinel-2. Raw DN and doubly scaled outputs fail.
- **Offset resolved strictly from metadata:** uses `earthsearch:boa_offset_applied`,
  `s2:processing_baseline`, `raster:bands`/`bands` offset, and `collection`. Acquisition dates are
  never used. When pixels are shifted by `-0.1` (double BOA offset) or `+0.1` (omitted BOA offset),
  the failure message and evidence diagnose the shift directly (`matched_extra_boa_offset_fraction`,
  `matched_missing_boa_offset_fraction`).
- **DN `0` (NO_DATA) preserved:** every pixel with `DN == 0` in an integer Sentinel-2 source band
  (or the STAC band's declared `nodata`) must be nodata/NaN in the delivered output, **even when the
  raw GeoTIFF header omits `nodata=0`**. Leaking DN `0` pixels fail with `unmasked_dn_zero_pixels`.
- **Earth Search v1 `sentinel-2-l2a` (`baseline >= 04.00`)**:
  identified strictly from the Item's `self`/`collection` links (`earth-search.aws.element84.com/v1`)
  or `earthsearch:*` properties (never from acquisition date; explicitly excludes `sentinel-2-c1-l2a`).
  Real Earth Search v1 `sentinel-2-l2a` Items carry a stale `raster:bands.offset: -0.1` alongside
  `earthsearch:boa_offset_applied: true` — and in some Items, `earthsearch:boa_offset_applied` is
  `false` or missing even though the stored pixels **still have the `+1000` BOA offset removed**
  (see [Live public check](#live-public-check-earth-search-v1-boa_offset_applied-false) below).
  Terraproof therefore applies this exact decision table for Earth Search v1 `sentinel-2-l2a` with
  `baseline >= 04.00`:

  | `earthsearch:boa_offset_applied` | `--reference-input` valid DN pixels (`!= 0`) | Expected offset |
  |---|---|---|
  | `true` | anything (including bright desert `>= 2000`; pixels only confirm when `>= 1%` `< 500`, never invert) | **`0.0`** |
  | `false` or missing | confirm removal (`>= 1%` of valid DN `< 500`) | **`0.0`**, with `boa_flag_overridden_by_pixels: true` in `evidence` |
  | `false` or missing | do not confirm (`< 1%` `< 500`, e.g. bright desert) | **`not-run`** (never `pass`, never `fail` assuming `-0.1`) |

  Evidence always records `dn_valid_count`, `dn_below_500_fraction`, `dn_below_1000_fraction`,
  `dn_median`, and `pixel_confirmed_offset_removed`. Other catalogs (`sentinel-2-c1-l2a`, Planetary
  Computer, ESA CDSE/SAFE) keep their standard metadata rules (`-0.1` for `baseline >= 04.00`,
  including Planetary Computer dark water with DNs `700..999`).
- **Fail-closed on missing or conflicting metadata:** if `s2:processing_baseline < 04.00` declares
  `raster:bands.offset = -0.1`, if `s2:processing_baseline >= 04.00` declares
  `raster:bands.offset = 0` without `boa_offset_applied=true`, if `decode_offset` contradicts STAC,
  or if all offset metadata is absent (even with a 2024 `datetime`), the check returns
  **`not-run`** — never `pass`.

### Live public check: Earth Search v1 `boa_offset_applied: false`

Verified on live public data from `https://earth-search.aws.element84.com/v1/search` (2026-11-30)
by comparing `red` band `128×128` windows (16,384 valid pixels each) between `sentinel-2-l2a` Items
having `s2:processing_baseline >= 04.00` and `earthsearch:boa_offset_applied: false` (all carrying
`raster:bands[0].offset = -0.1`) against the exact same scene in `sentinel-2-c1-l2a`:

| Year | Region | Tile | `sentinel-2-l2a` Item | Baseline | `l2a` median / min (`% < 500`) | `c1 - l2a` (`diff == 1000`) |
|---|---|---|---|---|---|---|
| 2025 | Europe | `29SNA` | `S2C_29SNA_20250311_0_L2A` | `05.11` | `160` / `111` (`99.95%`) | `1000` (`100.00%`) |
| 2025 | East Africa | `36MYD` | `S2C_36MYD_20250311_0_L2A` | `05.11` | `996.5` / `366` (`0.39%`) | `1000` (`100.00%`) |
| 2025 | East Africa | `37MBU` | `S2B_37MBU_20250303_0_L2A` | `05.11` | `1038` / `221` (`9.92%`) | `1000` (`100.00%`) |
| 2025 | India | `43PEP` | `S2B_43PEP_20250311_0_L2A` | `05.11` | `347` / `159` (`86.90%`) | `1000` (`100.00%`) |
| 2025 | East Asia | `50QLK` | `S2C_50QLK_20250311_0_L2A` | `05.11` | `181` / `1` (`82.15%`) | `1000` (`100.00%`) |
| 2024 | Europe | `31SCV` | `S2C_31SCV_20241219_1_L2A` | `05.11` | `1992` / `446` (`0.11%`) | `1000` (`100.00%`) |
| 2024 | Europe | `33TUG` | `S2C_33TUG_20241031_1_L2A` | `05.11` | `448` / `1` (`58.72%`) | `1000` (`99.32%`; remaining `0.68%` clamped `max(1, c1-1000)`) |
| 2024 | East Africa | `36NTF` | `S2C_36NTF_20241217_1_L2A` | `05.11` | `406` / `130` (`79.03%`) | `1000` (`100.00%`) |
| 2024 | India | `43RGM` | `S2C_43RGM_20241030_1_L2A` | `05.11` | `1422` / `450` (`0.03%`) | `1000` (`100.00%`) |
| 2024 | India | `45RVP` | `S2C_45RVP_20241217_1_L2A` | `05.11` | `2426` / `1278` (`0.00%`) | `1000` (`100.00%`) |
| 2024 | East Asia | `52SCC` | `S2C_52SCC_20241219_1_L2A` | `05.11` | `84` / `54` (`100.00%`) | `1000` (`100.00%`) |
| 2023 | Europe | `30SUG` | `S2A_30SUG_20230322_0_L2A` | `05.09` | `1660` / `225` (`0.31%`) | `1000` (`100.00%`) |
| 2023 | East Africa | `36NVF` | `S2A_36NVF_20230524_0_L2A` | `05.09` | `732` / `186` (`31.68%`) | `1000` (`100.00%`) |
| 2023 | East Asia | `52SEA` | `S2B_52SEA_20230710_0_L2A` | `05.09` | `370` / `239` (`99.09%`) | `1000` (`100.00%`) |
| 2023 | North Africa | `34RFT` | `S2A_34RFT_20230711_0_L2A` | `05.09` | `5208` / `4912` (`0.00%`) | `1000` (`100.00%`) |

**Counts:** **15 / 15** paired `sentinel-2-l2a` vs `sentinel-2-c1-l2a` scenes had the `+1000` DN
offset already removed in `sentinel-2-l2a` (**14 / 15** exact `diff == 1000` on 100% of valid
pixels; **1 / 15** `diff == 1000` on 99.32% and `max(1, c1 - 1000)` clamping on 0.68%); **0 / 15**
still carried the offset. Four additional 2022 `boa_offset_applied: false` scenes
(`S2B_35TQM_20221228_0_L2A` PB `05.09`, `S2A_32TMN_20221117_0_L2A`, `S2A_32TMP_20221117_0_L2A`,
`S2B_34SCE_20221117_0_L2A`, all PB `04.00`) also showed `74%–100%` of valid DNs `< 500` (min `1..142`).

### Multi-scene offset consistency (`rs.baseline_consistency`)

`rs.baseline_consistency` (`--check-baseline`) also accounts for `earthsearch:boa_offset_applied`.
Mixing an Earth Search v1 scene (`earthsearch:boa_offset_applied: true`, stored offset `0`) with a
Planetary Computer post-04.00 scene (stored offset `-0.1`) fails; Earth Search v1 `sentinel-2-l2a`
post-04.00 items with `boa_offset_applied` `false`/missing or contradictory baseline/offset metadata
return `not-run`.

### STAC-driven spectral index check (`rs.index_formula`)

Pass `--stac-item` alongside `--index-formula` and `--band` so integer Sentinel-2 L2A DN sources
(whose GeoTIFF headers declare scale `1`, offset `0`) are decoded with the same STAC BOA-offset
resolver as `rs.scale_applied_once` (never from acquisition dates):

```bash
terraproof check out/ndvi.tif \
    --index-formula ndvi \
    --band red=raw/B04.tif --band nir=raw/B08.tif \
    --stac-item raw/item.json
```

`item.json` is the scene's STAC Item, saved as the catalog serves it.

**Measured ([Phase 16](plans/Terraproof_Phase16_PLAN.md)):** 40 real scenes drawn by seed, each with two NDVI files made from the same 512 × 512 window. One is correct (the offset taken from ESA's own product metadata); the other has the opposite offset mistake.

| Collection | Scenes | Correct NDVI passes, wrong one fails (with `--stac-item`) | Wrong NDVI that passes without `--stac-item` |
| --- | --- | --- | --- |
| Planetary Computer `sentinel-2-l2a`, baseline ≥ 04.00 | 24 | **24** (each failure says the NDVI matches DN that still carry the offset) | **24** |
| Planetary Computer `sentinel-2-l2a`, before 04.00 | 8 | **8** (each failure says 1000 DN was subtracted from a scene without the offset) | 0 |
| Earth Search `sentinel-2-c1-l2a` | 8 | **8** | 0 |

- **On Planetary Computer, pass `--stac-item`.** Its band files declare scale 1 / offset 0. The historical passes in the table now warn when the source bands are integer DNs without verified calibration.
- **On Earth Search c1,** the band files declare scale 0.0001 / offset −0.1 in their GeoTIFF header. A file that keeps that header is checked correctly with or without the Item. The failure message is generic there, because the raw-DN diagnosis runs only for bands decoded from the Item.
- **Not claimed:** indices other than NDVI, other collections, and band files written without their served header. The measurement used the first of three fixed windows with ≥ 50 000 valid pixels per scene, and NDVI files that declare `nodata = NaN`. An NDVI that leaves NaN undeclared on no-data cells fails by the existing rule that unsupported cells must be nodata.

- **Role-to-asset mapping:** for Sentinel-2 Items, each index role maps automatically to its
  standard asset key (`red` → `B04`/`red`, `green` → `B03`/`green`, `blue` → `B02`/`blue`,
  `nir` → `B08`/`nir`, `swir1` → `B11`/`swir16`, `swir2` → `B12`/`swir22`, including `pre_*` /
  `post_*` roles). Use repeatable `--band-asset ROLE=ASSET` (or `band_assets` in MCP, contracts, and
  `terraproof.toml`) to select another asset (such as `nir=B8A`) or disambiguate when both keys
  exist; unresolvable or missing assets return `not-run`.
- **Decode rule:** the resolved STAC `(scale, offset)` is applied only to integer DN bands whose
  GeoTIFF header has scale `1` and offset `0`. Float reflectance sources are taken as delivered
  (`source_decode: "as-delivered"`), and integer headers that disagree with STAC return `not-run`.
  When a `fail` matches the index recomputed on raw DN (`matches_raw_dn_index: true`) or after
  subtracting `1000` DN on a zero-offset scene (`matches_offset_subtracted_index: true`) on `>= 99%`
  of supported cells, the message diagnoses the BOA offset error directly.
- **Limit without `--stac-item`:** `rs.index_formula` never guesses Sentinel-2 from filenames, pixel
  values, or dtype. When integer source bands have only identity headers (`1` / `0`) and no supplied
  calibration, a comparison based on the headers alone returns `warn` with `source_decode_verified: false`.
  A delivered index that differs from the header arithmetic warns only when it matches a published decode
  (Sentinel-2 L2A with or without the -0.1 offset, or Landsat Collection 2 Level-2), named in
  `matches_product_decode`. Any other mismatch, such as swapped bands or a constant, fails. Output support
  errors can still fail.

#### Landsat Collection 2 Level-2 (`landsat-c2-l2`)

`rs.index_formula` applies the same STAC-driven decode rule to Landsat Collection 2 Level-2 Items
(identified strictly from `collection == "landsat-c2-l2"` or a USGS Level-2 product ID matching
`^L[COTE]0[4-9]_L2S[PR]_` — never from filenames, pixel values, or dtype):

```bash
terraproof check out/ndvi.tif \
    --index-formula ndvi \
    --band red=raw/SR_B4.TIF --band nir=raw/SR_B5.TIF \
    --stac-item raw/item.json
```

- **Default role-to-asset mapping:** `red` → `red`, `green` → `green`, `blue` → `blue`,
  `nir` → `nir08`, `swir1` → `swir16`, `swir2` → `swir22` (including `pre_*` / `post_*` roles).
  Missing assets return `not-run` naming `--band-asset`; `--band-asset ROLE=ASSET` overrides any role.
- **Decode & failure message:** integer DN bands with header scale `1` / offset `0` use each
  asset's `raster:bands` scale/offset/nodata (for example `scale: 2.75e-05, offset: -0.2, nodata: 0`
  on Planetary Computer), avoiding conflicts with thermal (`lwir11`) or QA assets. Float reflectance
  sources are taken as delivered (`source_decode: "as-delivered"`). When a failure matches the index
  computed on raw DN (`matches_raw_dn_index: true`), the message states that it matches the index
  computed on DN without the scale/offset the STAC Item states.
- **Limit without `--stac-item`:** Planetary Computer Landsat C2 L2 COGs declare GeoTIFF header
  scale `1` / offset `0`. Matching raw DN without a declared calibration returns `warn` with
  `source_decode_verified: false` and a notice that the file-header arithmetic is unverified.

**Measured ([Phase 17](plans/Terraproof_Phase17_PLAN.md)):** 40 real Planetary Computer `landsat-c2-l2` T1 scenes drawn by seed, checked with `--stac-item` and no `--band-asset`. Each scene had two NDVI files made from the same 512 × 512 window: the correct one, using the scale/offset from USGS's own MTL, and one on raw DN.

| Platform | Scenes | Correct NDVI passes, raw-DN NDVI fails (with `--stac-item`) | Raw-DN NDVI that passes without `--stac-item` |
| --- | --- | --- | --- |
| Landsat 8 | 20 | **20** (each failure names the missing scale/offset) | **20** |
| Landsat 9 | 20 | **20** | **20** |

- **Pass `--stac-item`.** The audit replay confirmed that all 40 historical raw-DN passes in the table now return `warn` without the Item or another calibration declaration.
- **Not claimed:** Landsat 4–7, other indices, and other catalogues.
- **Unmasked fill (DN 0), probed but not measured:** on one scene outside the drawn set (`LC08_L2SP_176039_20240326_02_T1`, a 512 × 512 edge window with 128,613 fill cells), fill decoded to −0.2 failed in every run. That covers NDVI and reflectance, with or without a declared nodata, and with or without the Item. `rs.index_formula` names the cell count (`unsupported_output_cells`), and `rs.scale_applied_once` names the DN 0 pixels (`unmasked_dn_zero_pixels`). This is one probe, not a measurement.
- **A Planetary Computer gap found along the way:** 17 of the 40 Items link an `mtl.json` file that does not exist, though their `mtl.xml` does. The check does not read the MTL, so this does not affect it.

---

## 2. SCL class mask check (`rs.cloud_mask_applied`)

Declare the Sentinel-2 SCL classes your workflow accepts with `--qa-kind s2-scl` and repeatable
`--qa-keep-code` (plus `--qa-source` to separate genuine source gaps from over-masking):

```bash
python -m terraproof check out/red_masked.tif \
    --qa raw/SCL_20m_aligned.tif \
    --qa-kind s2-scl \
    --qa-keep-code 4 --qa-keep-code 5 --qa-keep-code 6 --qa-keep-code 11 \
    --qa-source raw/B04.tif
```

- Runs a bounded full-grid scan across all output bands and SCL pixels.
- **Rejected SCL classes left valid** (any class not in `qa_keep_codes`, including SCL `0` no-data,
  `1` saturated/defective, `2` dark area, `3` cloud shadows, `7` unclassified, `8`/`9` clouds,
  `10` cirrus) → **`fail`**, reporting `unmasked_by_code` with exact pixel counts and ESA class
  names.
- **Valid/kept SCL classes wrongly masked out** → **`fail`** when `--qa-source` shows the source
  pixel holds valid data (ignoring Sentinel-2 source `DN == 0` gaps), or **`warn`** when
  `--qa-source` is omitted, reporting `over_masked_by_code` with exact counts and class names.
- Out-of-range SCL codes (outside `0..11`) return `not-run`.

---

## 3. High-precision Sentinel-2 static lint rules (`terraproof lint`)

`terraproof lint` scans `.py` scripts and `.ipynb` notebooks via `ast` without executing code.
Both new Sentinel-2 rules are designed for **high precision**: when context is ambiguous, they stay
silent rather than raising false alarms. As measured above, they are narrow: most real offset errors pass
without a flag.

### `TP006` (error) — Catalog-aware BOA offset mismatch

Flags **only** when the script or notebook explicitly identifies the catalog:

- **Earth Search v1 (`earth-search.aws.element84.com/v1`, `sentinel-2-l2a`)**:
  - flags subtracting `1000` or `0.1` on Sentinel-2 bands/reflectance — **including** when the code's
    only guard is `earthsearch:boa_offset_applied is True` / `== True` or `s2:processing_baseline`
    (unsafe because Earth Search v1 `sentinel-2-l2a` sets `boa_offset_applied: false` on scenes
    whose pixels already have the offset removed);
  - flags applying STAC metadata offsets (`raster:bands[...]["offset"]`, `.get("offset", ...)`,
    tuple-unpacked `scale, offset = ...`, fallback `-0.1`/`-1000`) to pixels;
  - flags `stackstac.stack(...)` with explicit `rescale=True` **or** omitted `rescale=` (default
    `rescale: bool = True` in `stackstac` 0.5.0/0.5.1 applies STAC `raster:bands` offsets; pass
    `rescale=False` or switch to `sentinel-2-c1-l2a`).
  - **Silent** on `mask_and_scale=True` (xarray/rioxarray read GeoTIFF headers, which are `scale=1`,
    `offset=0` on Earth Search v1 COGs, so `mask_and_scale=True` only masks DN `0` nodata), on
    `sentinel-2-c1-l2a`, inside `if`/ternary blocks that branch on a collection ID string
    (`"sentinel-2-l2a"` / `"sentinel-2-c1-l2a"`) or `.collection_id` (scoped to that branch, not
    the whole file), and when **every** STAC search `datetime=` in the file is a fixed range ending
    strictly before `2022-01-25` (pre-04.00 Items declare `raster:bands` offset `0`).
- **Planetary Computer (`planetarycomputer.microsoft.com` / `planetary_computer` + `sentinel-2-l2a`)**:
  flags **both** un-offset scaling (`/ 10000`, `/ 1e4`, `* 0.0001`, `* 1e-4`, `* 1/10000`,
  `* (1 / 10000)`, or named scale constants equal to `1e-4` or `10000`) **and** normalized
  differences (`(a - b) / (a + b)`) computed directly on raw Sentinel-2 band arrays (read from
  `rasterio`, `rioxarray`, `odc.stac.load`, `stackstac.stack`, or `.sel(band=...)` / band selections
  of those — where the `+1000` DN offsets cancel in the numerator but add `+2000` DN to the
  denominator) **only** when post-04.00 evidence is present — either an explicit date `>= 2022-01-25`
  / baseline `04.xx`/`05.xx`, **or** a relative recent-scene window reaching `search(..., datetime=...)`
  (`datetime.now()`, `date.today()`, `pd.Timestamp.now()`, `timedelta`, `relativedelta`, or strings
  such as `"last 30 days"`) — and no offset handling (`- 1000`, `- 0.1`, explicit `rescale=True`, or
  metadata check) exists.
  **Silent** on old fixed pre-04.00 ranges even when `datetime.now()` or `timedelta` appears
  elsewhere in the file (e.g. log filenames or cache TTLs), when operands are already offset-corrected,
  and when no date/window is given.
- **Unknown or ambiguous catalog** (local GeoTIFFs, custom STAC URLs, multi-catalog wrappers):
  **never flagged**.

### Unparseable files in `terraproof lint`

When linting multiple Python files (or a directory), a `.py` file with invalid syntax does not abort
the run: `terraproof lint` skips that file, records its path and parse reason in `files_skipped`
(included in both JSON and Markdown reports, alongside `cells_skipped` for notebooks), lints the
remaining files, and keeps the finding-based exit codes unchanged.

### `TP007` (error) — Unmasked Sentinel-2 DN `0` in statistics

Flags `mean` / `nanmean` / `sum` / `nansum` **only** when:

1. The variable was read from a Sentinel-2 reflectance raster file or STAC reflectance asset in the
   **same file or notebook** (excluding `SCL`/`QA`/`mask` bands and non-Sentinel-2 rasters), and
2. No nodata/zero masking was applied at read time (`masked=True`, `mask_and_scale=True`) or before
   the statistic (`np.where`, `.where()`, `arr[arr == 0] = ...`, `arr[arr > 0]`, `np.ma.masked_equal`,
   `where=...`), and
3. The expression is not a boolean count such as `(b04 == 0).sum()`.

### Why `TP003` (`set_crs(..., allow_override=True)`) is now opt-in

In Phase 13, 4 of 4 `TP003` flags in real public geospatial repositories (0% precision) were
intentional CRS label repairs (fixing missing or corrupted CRS metadata before reprojection or
after inspecting coordinates). `TP003` is therefore removed from the default lint rule set.

To opt in explicitly:

```bash
python -m terraproof lint scripts/ --include-rule TP003
```

Even when `--include-rule TP003` is enabled, deliberate label-repair patterns — chaining or
following with `.to_crs()`, or inspecting `.bounds` / `.total_bounds` / `±180` / `±90` coordinate
extents — are not flagged.

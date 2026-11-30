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
- **Earth Search v1 (`earthsearch:boa_offset_applied: true` + stale `raster:bands.offset: -0.1`)**:
  real Earth Search v1 `sentinel-2-l2a` items (for example `S2A_17TLJ_20190415_1_L2A` and
  `S2B_33UXP_20230115_0_L2A`) carry `earthsearch:boa_offset_applied: true` alongside an un-updated
  `raster:bands.offset: -0.1`. Because `earthsearch:boa_offset_applied: true` is the documented
  Earth Search v1 flag, expected decode offset is **`0.0`**. Valid non-zero DN pixels of
  `--reference-input` are scanned solely for confirmatory evidence — **never to invert the flag to
  `-0.1`**, because bright scenes such as deserts naturally have all DNs `>= 2000` even after the
  offset is removed. The evidence records `dn_valid_count`, `dn_below_500_fraction`,
  `dn_below_1000_fraction`, `dn_median`, and `pixel_confirmed_offset_removed` (`true` when `>= 1%`
  of valid DNs are `< 500`). Conversely, when `earthsearch:boa_offset_applied` is absent on a
  `baseline >= 04.00` scene (e.g. Planetary Computer dark water with DNs `700..999`), expected offset
  remains `-0.1`.
- **Fail-closed on missing or conflicting metadata:** if `s2:processing_baseline < 04.00` declares
  `raster:bands.offset = -0.1`, if `s2:processing_baseline >= 04.00` declares
  `raster:bands.offset = 0` without `boa_offset_applied=true`, if `decode_offset` contradicts STAC,
  or if all offset metadata is absent (even with a 2024 `datetime`), the check returns
  **`not-run`** — never `pass`.

### Multi-scene offset consistency (`rs.baseline_consistency`)

`rs.baseline_consistency` (`--check-baseline`) also accounts for `earthsearch:boa_offset_applied`.
Mixing an Earth Search v1 scene (`earthsearch:boa_offset_applied: true`, stored offset `0`) with a
Planetary Computer post-04.00 scene (stored offset `-0.1`) fails, and items with contradictory
baseline/offset metadata return `not-run`.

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
silent rather than raising false alarms.

### `TP006` (error) — Catalog-aware BOA offset mismatch

Flags **only** when the script or notebook explicitly identifies the catalog:

- **Earth Search v1 (`earth-search.aws.element84.com/v1`, `sentinel-2-l2a`)**: flags unconditional
  `- 1000` or `- 0.1` offset subtraction on Sentinel-2 bands/reflectance unless the code guards on
  `earthsearch:boa_offset_applied`, `s2:processing_baseline`, `raster:bands`, or `boa_add_offset`.
  Does **not** flag `sentinel-2-c1-l2a` (which does not pre-apply the offset).
- **Planetary Computer (`planetarycomputer.microsoft.com` / `planetary_computer` + `sentinel-2-l2a`)**:
  flags `/ 10000` or `* 0.0001` scaling **only** when explicit post-04.00 evidence is present
  (dates `>= 2022-02` or baseline `04.xx`/`05.xx`) and no offset handling (`- 1000`, `- 0.1`,
  `rescale=True`, `mask_and_scale=True`, `odc.stac`, or metadata check) exists.
- **Unknown or ambiguous catalog** (local GeoTIFFs, custom STAC URLs, multi-catalog wrappers, or
  Planetary Computer without post-04.00 date/baseline): **never flagged**.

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

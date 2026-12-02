# Earth Search v1 Sentinel-2 L2A: is the BOA offset in the pixels?

Since processing baseline 04.00 (January 2022), ESA's Sentinel-2 Level-2A DN carry `BOA_ADD_OFFSET = -1000`, so reflectance = (DN − 1000) / 10000. Element 84's Earth Search v1 `sentinel-2-l2a` collection removes that offset for most scenes and stores reflectance = DN / 10000. Each Item says which it did in `earthsearch:boa_offset_applied`.

Users have reported that this flag does not always match the pixels: [#9](https://github.com/Element84/earth-search/issues/9), [#66](https://github.com/Element84/earth-search/issues/66), [#71](https://github.com/Element84/earth-search/issues/71). This page gives what we measured and what to do. The study is [Phase 15](plans/Terraproof_Phase15_PLAN.md).

## What we measured (2026-12-01)

**Scenes:** 50 Earth Search v1 `sentinel-2-l2a` Items.
- 18 are every Item named in issues #66 and #71.
- 32 were drawn at random, 8 per year from 2022 to 2025, all with the flag `false` or missing.

**Method:** for each Item, we found the same ESA product in Planetary Computer or Earth Search Collection 1, both of which keep ESA's DN. We compared the same 256 × 256 red-band window pixel by pixel:
- v1 = other − 1000 on ≥ 99 % of pixels means **removed**;
- v1 = other on ≥ 99 % means **present**;
- anything else is **undetermined**.

25 scenes were determined:

| Processing baseline | Flag | Offset removed | Offset present |
| --- | --- | --- | --- |
| 05.09–05.11 | `true` | 4 | 0 |
| 05.10–05.11 | `false` | **20** | 0 |
| 04.00 (2022) | `false` | 0 | 1 |

**In short:** for these scenes, the processing baseline predicts the pixels and the flag does not.

- **Baseline 05.xx: the offset is removed, even when the flag says `false`.** This includes 2022 scenes that Earth Search re-processed (Item IDs ending `_1_L2A`, baseline 05.10).
- **Baseline 04.00: the offset is still in the pixels**, here and in an earlier sealed set of 2022 scenes. This rests on few scenes, so check your own scene before relying on it (see below).
- **2023 Items with the flag missing could not be determined.** We found no matching product to compare against.

These are counts from one sample, not a guarantee for every Item. Element 84 can change Items at any time: #71's example `S2B_10SGF_20250808_0_L2A` is now served with the flag `true`.

## What to do

1. **Do not decide the offset from `earthsearch:boa_offset_applied` alone,** and do not apply the Item's `raster:bands` offset (−0.1) blindly. That includes `stackstac.stack(..., rescale=True)`, which is its default.
2. **Use the baseline (`s2:processing_baseline`) as the first guide:**
   - 05.xx: reflectance = DN / 10000;
   - 04.00: reflectance = (DN − 1000) / 10000.
3. **Check your own scene,** because the sample is small. Either of these works:
   - **Compare a window against the same product elsewhere.** Use Planetary Computer, or Earth Search `sentinel-2-c1-l2a`, which both keep the offset. A constant difference of 1000 DN means Earth Search v1 removed it.
   - **Run Terraproof on your decoded band:**
     ```
     terraproof check MY_REFLECTANCE.tif --reference-input BAND_DN.tif --stac-item ITEM.json --stac-asset red --processing-full-scan
     ```
     | Result | Meaning |
     | --- | --- |
     | `pass` | your decode matches the pixels |
     | `fail` | it is off by the offset, and the message says in which direction |
     | `not-run` | these pixels cannot tell |

## How far Terraproof's check goes

Measured on the same 50 scenes:

- **It never passed a wrong decode, and never failed a correct one.**
- **It answered for 15 of 24 offset-removed scenes (62 %).** It needs at least 1 % of valid DN below 500, which dark surfaces such as water provide. Over bright land it says `not-run`.
- **It does not yet answer for scenes where the offset is still present:** 0 of 1, by design. For those, the baseline guide and the cross-catalogue comparison above are the answer.

## Data and licences

Contains modified Copernicus Sentinel data 2022–2025. STAC metadata from Element 84 Earth Search and Microsoft Planetary Computer. Scene lists, hashes and per-scene results are kept outside this repository, as described in the Phase 15 plan.

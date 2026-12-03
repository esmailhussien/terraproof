# Terraproof Phase 19 plan: name fill values a raster holds but does not declare as nodata

> Status: **registered 2026-12-03, before any product change or data collection.** Nothing built, drawn or run. It follows the "Choosing and Measuring Work" rules in [AGENTS.md](../../AGENTS.md) (18–22).

## 1. The documented problem (rule 18)

A raster can carry fill cells (-9999, -32767, -3.40282e+38, 65535 …) without declaring that value as nodata, because the tag was never written or was lost on a later write. Every mean, zonal statistic or normalization then counts the fill as data. No error is raised.

| Evidence | What it shows |
| --- | --- |
| [GIS SE 432729](https://gis.stackexchange.com/questions/432729) (2022, 1 328 views) | A GeoTIFF whose -32767 cells "are supposed to represent NODATA", while `gdalinfo` shows no nodata value defined. |
| [GIS SE 334073](https://gis.stackexchange.com/questions/334073) (2019, 3 981 views) | DEMs whose -3.40282e+38 cells "are supposed to be the NoData values" and are not recognized as such. |
| [GIS SE 184342](https://gis.stackexchange.com/questions/184342) (2016) | DEM tiles whose fill is not recognized when merged, "giving me erroneous values where the two files overlap". |
| [opendatacube/odc-stac#162](https://github.com/opendatacube/odc-stac/issues/162) | When the raster extension does not set `nodata`, users "get a partial Dataset without warning". |
| [opendatacube/odc-stac#196](https://github.com/opendatacube/odc-stac/issues/196) | A custom fill (MODIS -3000) that tools must be told about. |
| [GDAL ticket #5463](https://trac.osgeo.org/gdal/ticket/5463) | Statistics whose minimum was the fill value (-999), because nodata was not set when they were computed. |
| **Terraproof itself** (outside GeoAI review, 2026-12-03) | A DEM with -9999 cells and the nodata tag removed: a stats tool reported a mean of −2221.7 instead of 0.41, and Terraproof gave only the generic `raster.nodata_declared` warning, without saying that 22 % of the cells were fill. |

## 2. The use (rule 19)

**Who:** anyone handed a raster to compute statistics from, or a pipeline or agent that wrote one.

**What they run:** nothing extra.
```
terraproof check dem.tif
```

**The answer they get:** `raster.nodata_declared` `fail`s and names the band, the fill value, its cell count and share, and the band mean with and without those cells. Otherwise it behaves as today: `warn` when no nodata is declared, `pass` when it is.

## 3. Product (rule 20): the smallest change

1. **Where:** inside `raster.nodata_declared`, which already runs on every checked raster. It does not run on a declared validity mask (`valid_value`), which stays as it is.
2. **Candidate fill values, fixed now, per band dtype (0 is never a candidate):**
   - the dtype's own extremes: the minimum of a signed integer type, the maximum of any integer type, and ±the float32 and float64 maxima for float types;
   - for signed integer and float types: -999, -9999, -99999, -999999, -32767 and -32768, where the dtype can hold them.
3. **Cells read:** every cell of each band that declares no nodata, block by block; a band that declares nodata is not read and passes as today. NaN and cells masked by an internal mask or alpha band are left out. (Narrowed before any build or draw, 2026-12-03: the first wording also read declared bands, which the use in §2 does not need.)
4. **Rule, fixed now:** a candidate `v` that occurs is undeclared fill when it lies outside the range `[lo, hi]` of all the other cells and is separated from it by at least that range's width: `lo − v ≥ hi − lo` below, or `v − hi ≥ hi − lo` above. A band holding only `v` counts too.
5. **Verdict:** `fail` naming each such band and value, with `undeclared_fill` in the evidence (band, value, count, share, mean with and without).
6. **Leave the rest alone:** no other check changes. Not claimed: fill value 0, fills that are not candidates (such as MODIS -3000), and fill inside the data range.

## 4. Material, fixed before any run

- **Source:** Planetary Computer STAC. Each collection's metadata is read; no product run.
- **Eligible collections:** those whose first Item (items endpoint, `limit=1`) has a GeoTIFF data asset whose served file declares a band-1 nodata that is a number other than 0 and not NaN.
- **Draw:** `rng = random.Random(2026120319)`, shuffle the sorted eligible IDs, then walk them until 30 collections have yielded material or the list ends. For each collection, `rng.choice` picks among the sorted IDs of the first search page (up to 50 Items), and the first asset (sorted key) whose served file declares such a nodata is used, band 1.
- **Amended before any draw, 2026-12-03:** the registered wording took the nodata from STAC `raster:bands`. Only 6 of the 138 collections declare it in `item_assets`, and 11 counting their first Item, too few for the 30 registered. The truth is now the nodata the producer wrote in the served file itself, which is the declaration a user's tools read.
- **Windows:** 512 × 512, or the whole raster if smaller. The positions are tried in a fixed order: centre, the four quarter points, then the four corners.
  - **Fill window:** the first window where ≥ 1 % of cells equal the declared nodata.
  - **Clean window:** the first window with no such cell and more than one distinct value.
- **Deliverables per collection, written as served (dtype, georeferencing) and never through Terraproof:**
  - (A) the fill window with its nodata declared;
  - (B) the fill window with the nodata tag removed;
  - (C) the clean window with the nodata tag removed.

  A window type that cannot be found leaves its deliverables out, with the reason recorded.
- **Truth:** by construction, from the nodata declared in the served file. The builder never imports `terraproof`.
- **Dry file:** the next eligible collection after the walk, drawn with `random.Random(2026120320)`, for checking the run script only.
- **Manifest:** collection, Item and asset IDs, declared nodata, dtype, window offsets and file SHA-256, frozen and hashed before any run.

## 5. Bars, registered now

| Measure | Bar |
| --- | --- |
| **False alarm, declared:** (A) gets `fail` from `raster.nodata_declared` | **0. Required.** |
| **False alarm, clean data:** (C) gets `fail` | **0. Required.** |
| **Answer rate, conventional fill:** (B) whose declared nodata is a candidate for its dtype gets `fail` naming that value | **≥ 90 %. Required.** |
| **Answer rate, all fill:** every (B) | Reported, with each miss listed by its fill value. This is the scope limit. |
| **Before this change:** the same files on `0550716` | Reported: how many (B) were named as fill (expected 0; the old check only warns). |
| **Time:** seconds per file | Reported. |

| Outcome | Next (rule 22) |
| --- | --- |
| All required bars met | Ship in the open post-0.15.0 PR, with the command and the measured table in the docs. |
| A required bar missed | List the failing files, narrow the documented use to what held, and ship that. No fix-and-remeasure round (rule 21). Only a defect in the measuring scripts may be corrected, once, with the product unchanged, recorded here before the re-check. |

## 6. Order

1. Commit this plan before any product change or download.
2. Build the change with synthetic tests only, pass the full suite, and pin the commit in §7.
3. Draw and freeze the material with `tests/phase19_build.py`.
4. Commit `tests/phase19_run.py`, check it on a file outside the drawn set, then run once.
5. Score against §5 and record the result in §7.

## 7. Product, material and run record

_Empty until each step is done._

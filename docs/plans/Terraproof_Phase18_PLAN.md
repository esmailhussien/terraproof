# Terraproof Phase 18 plan: name swapped latitude/longitude in points checked against an AOI

> Status: **registered 2026-12-03, before any product change or data collection.** Nothing built, drawn or run. It follows the "Choosing and Measuring Work" rules in [AGENTS.md](../../AGENTS.md) (18–22).

## 1. The documented problem (rule 18)

Since GDAL 3 and PROJ 6, `EPSG:4326` follows the EPSG axis order, which is latitude first. Code that hands or receives coordinates in the other order writes latitude as x and longitude as y, under a CRS that says x is longitude. No error is raised: a swapped point usually still lands somewhere valid on Earth.

| Evidence | What it shows |
| --- | --- |
| [Toblerity/Fiona#919](https://github.com/Toblerity/Fiona/issues/919) | Open since 2020-07: `fiona.transform.transform` returns coordinates in a different order depending on the GDAL version. |
| [NCAR/ncl#176](https://github.com/NCAR/ncl/issues/176) | "Swapped X and Y coordinates when reading shapefiles", with a follow-up on [ncl-talk 2021-01](https://mailman.ucar.edu/pipermail/ncl-talk/2021-January/017774.html). |
| [Django ticket #31695](https://code.djangoproject.com/ticket/31695) | Under GDAL 3, GeoDjango saves geometry as (latitude, longitude) where (longitude, latitude) is expected, and calculations on it come out wrong. |
| gdal-dev mailing list | Users with points in the wrong place after a transform: "WGS84 -> WGS84 transform flips axes" ([2020-02](https://lists.osgeo.org/pipermail/gdal-dev/2020-February/051646.html)), "OGR GeoJSON transformation woes" ([2020-05](https://lists.osgeo.org/pipermail/gdal-dev/2020-May/052110.html)), "Problem with coordinate transformation" ([2022-10](https://lists.osgeo.org/pipermail/gdal-dev/2022-October/056311.html)), polygons between EPSG:5556 and EPSG:4326 ([2026-04](https://lists.osgeo.org/pipermail/gdal-dev/2026-April/061474.html)). |
| Other tools | [ArchGDAL (Julia Discourse)](https://discourse.julialang.org/t/archgdal-transforming-crs-incorrectly-probably-wrong-long-lat-order/90098) "probably wrong long/lat order"; [rasdaman #2325](https://rasdaman.org/trac/ticket/2325) "gdal version 3 flipped axes orders". |
| **Terraproof itself** (outside hands-on review, 2026-12-03) | Egyptian populated places with longitude and latitude swapped: `terraproof check places.gpkg --check-area-of-use` gives `checks-passed`. `EPSG:4326`'s area of use is the whole world, so nothing is out of range. |

Without a reference location, a swap that stays inside valid degrees cannot be told from real data. So this phase needs the user to declare an AOI.

## 2. The use (rule 19)

**Who:** someone with a point layer in a geographic CRS who knows where the data should be (a country, a study area).

**What they run:**
```
terraproof check places.gpkg --check-area-of-use --aoi aoi.gpkg
```

**The answer they get:** `crs.area_of_use` either `fail`s and says the axes are swapped, with the share of coordinates inside the AOI as read and as swapped, or it behaves exactly as today.

**Without `--aoi`:** unchanged. This is a documented limit.

## 3. Product (rule 20): the smallest change

1. **Where:** inside `crs.area_of_use`, only for a vector layer whose CRS is geographic, only when `--aoi` is given.
2. **Rule, fixed now:** read every coordinate (x = longitude, y = latitude, as the CRS declares). Let `a` be the share inside the AOI's WGS 84 box as read, and `s` the share inside it with x and y exchanged. The check `fail`s with the swap named when **`s ≥ 0.9` and `a ≤ 0.5`**. The test runs before the degree-range test, so a swap that puts latitude past ±90 is named as a swap too.
3. **Evidence:** `swapped_axes_suspected`, `coordinate_count`, `aoi_coordinate_share`, `swapped_aoi_coordinate_share`.
4. **Leave the rest alone:** every other path of `crs.area_of_use` and every other check stays as it is. No land mask, no country lookup, no rasters, no projected CRSs.

## 4. Material, fixed before any run

- **Source:** Natural Earth 1:10m `admin_0_countries` and `populated_places_simple` (public domain), downloaded fresh from `naciscdn.org` for this phase. The copies inside sealed held-out caches are not used.
- **Eligible countries:** those with at least 5 populated places that lie inside the country's own polygon.
- **Draw:** `rng = random.Random(2026120318)`, then `rng.sample(sorted eligible ADM0_A3 codes, 40)`.
- **Per country:**
  - `aoi.gpkg`: the country polygon, `EPSG:4326`;
  - `correct.gpkg`: its places as points, x = longitude, `EPSG:4326`;
  - `swapped.gpkg`: the same points with x and y exchanged, same CRS.
- **Truth:** known by construction. The builder script never imports `terraproof`.
- **Manifest:** codes, place counts and file SHA-256, frozen and hashed before any run.

## 5. Bars, registered now

| Measure | Bar |
| --- | --- |
| **False alarm:** a correct layer gets `fail` from `crs.area_of_use` | **0. Required.** |
| **Wrong cause:** a correct layer gets `swapped_axes_suspected` | **0. Required.** |
| **Answer rate:** a swapped layer gets `fail` with `swapped_axes_suspected` | **≥ 80 %. Required.** |
| **Before this change:** the same layers on `5353bcd` | Reported: how many swapped layers `fail` at all, and how many name the swap. |

**Expected limit, stated now:** countries close to the line latitude = longitude (for example Egypt, Libya, Chad, Sudan) map largely onto themselves when swapped, and countries whose box crosses the antimeridian span all longitudes. Swaps there can be missed. Every missed country is listed with its shares.

| Outcome | Next (rule 22) |
| --- | --- |
| All required bars met | Ship in the open post-0.15.0 PR. Add the command and the measured table to the docs. |
| A required bar missed | List the failing countries, narrow the documented use to what held, and ship that. No fix-and-remeasure round (rule 21). Only a defect in the measuring scripts may be corrected, once, with the product unchanged, recorded here before the re-check. |

**Claims stay narrow:** point layers in a geographic CRS, with an AOI. Not claimed: lines or polygons, projected CRSs, rasters, swaps without an AOI.

## 6. Order

1. Commit this plan before any product change or download.
2. Build the change with synthetic tests only, pass the full suite, and pin the commit in §7.
3. Download, draw and freeze the manifest with `tests/phase18_build.py`.
4. Commit `tests/phase18_run.py`, check it on layers outside the drawn set, then run once.
5. Score against §5 and record the result in §7.

## 7. Product, material and run record

### Product (pinned 2026-12-03, before any download)

**Commit `6ff5d73`** on `geova/post-0.15.0`. Only `checks/crs.py` and `tests/python/test_frontier_and_html.py` change.
- **Synthetic tests only:** a swapped grid in Germany, a swap past ±90° in Kansas, a correct grid near the diagonal, and a half-inside layer. The two swap tests fail on `5353bcd`.
- **Full Python suite:** 2382 passed, 10 skipped, the 2 known environment tests deselected. The 4 skips beyond the last run are held-out tests whose network fetch failed (`test_verification_heldout_t1`, `RasterioIOError`), unrelated to this change.

### Material (frozen 2026-12-03)

- **Natural Earth zips from `naciscdn.org`:**
  - `ne_10m_admin_0_countries.zip`, SHA-256 `ce1ac703…a7f6`;
  - `ne_10m_populated_places_simple.zip`, SHA-256 `2963ee08…b251`.
- **Built by `tests/phase18_build.py`:** 258 countries, no duplicate codes, 154 eligible (≥ 5 places inside the polygon).
- **Drawn (seed `2026120318`, 40):** BFA KAZ ZAF SDS DZA BGR SAU ARM SEN FIN GEO AGO MWI PRK ETH GAB EGY MLI ERI AUT HND UKR HUN LVA JOR SDN CUB NOR JPN MAR GBR COL VNM ARE TKM HTI USA CHN SWZ PNG.
- **Manifest:** `.tp-suite/p18/cases/manifest.json`, SHA-256 `1d9d0e0d…fff7`.
- **Outside the draw, for checking the run script:** `AFG`. Product: correct `pass`, swapped `fail` with the swap named (0 % → 100 %). Baseline `5353bcd`: correct `pass`, swapped `fail` "does not touch the AOI", with no swap named.

### Run (2026-12-03, once)

**Setup:** scripts `235fe9f`, product `6ff5d73`, baseline `5353bcd`, manifest `1d9d0e0d…fff7`. Evidence in `D:\AgentLayer-evidence\phase18\`:
- `p18-result.json` (SHA-256 `40dd4808…c283`);
- `p18-run.log` (`9427f6e1…ff1f`);
- `manifest.json`.

| Layer | Countries | Product `6ff5d73` | Before (`5353bcd`) |
| --- | --- | --- | --- |
| Correct | 40 | 40 `pass`; 0 with a swap suspected | 40 `pass` |
| Swapped | 40 | **39 `fail` with the swap named**; 1 `pass` (Egypt) | 37 `fail`, **none naming the swap** (31 "does not touch the AOI", 6 degree range); 3 `pass` (Kazakhstan, Georgia, Egypt) |

- Every answered swap had 100 % of its coordinates inside the AOI box when exchanged, and at most 42.9 % as read.
- Every correct layer had 100 % inside as read.

### Outcome (§5)

| Bar | Result |
| --- | --- |
| False alarm 0 | **met** (0 of 40) |
| Wrong cause 0 | **met** (0 of 40) |
| Answer rate ≥ 80 % | **met** (39 of 40) |

**The miss, as predicted in §5:** Egypt. Its swapped places put 61.9 % of coordinates inside Egypt's own box (longitude 25–37, latitude 22–32 map largely onto each other), above the 50 % cut, so the layer `pass`es. Countries near latitude = longitude stay a limit: a swap there cannot be told from real data by a box alone.

**What to tell users (narrow):** for a point layer in a geographic CRS, pass `--aoi`. On 40 seed-drawn countries the check named every swap except Egypt's, and raised no alarm on correct layers. Not claimed: lines or polygons, projected CRSs, rasters, and swaps without an AOI.

**Next (rule 22):** the command and this table in the docs, shipped in the open post-0.15.0 PR.

### Correction after independent review (2026-12-04)

- **Found by the review:** the product judged every geographic vector layer, but only point layers were measured (§5). A line or polygon layer could be failed as swapped with no measurement behind it.
- **The change:** the swap rule now runs only on layers whose geometries are all `Point` or `MultiPoint`. Lines and polygons keep the plain AOI and area-of-use checks. This only removes verdicts outside the measured scope.
- **Also found:** the shares compared a layer's own geographic coordinates with the WGS 84 AOI box. In a CRS such as NTF (Paris) grads they disagree by degrees. Both readings are now transformed to WGS 84 first. For `EPSG:4326` layers, as in the measurement, this changes nothing.
- **Not a new measurement:** the 82 frozen layers (40 drawn countries plus `AFG`, correct and swapped) were re-checked on the new code. The swap was named in 40 of 41 swapped layers (the 39 of 40 above, plus `AFG`), with no swap named on a correct layer, and Egypt is still the miss. The table above stands.

# verification-heldout-t1

Phase 12 second real-data held-out set (T1): 60 cases in nine families, built from public
data with its real metadata. The set measures Terraproof's checks once; it was written without
reading the checks, earlier held-out sets or their tests.

## Files

| File | Purpose |
| --- | --- |
| `fetch.py CACHE` | Downloads the public sources (fixed URLs, small raster windows) into `CACHE` and writes `CACHE/fetch_manifest.json` with the SHA-256 of every fetched file. |
| `derive.py CACHE OUT` | Builds every case's `sources/` and `output/` under `OUT/<id>/`, deterministically. |
| `oracle.py OUT [--json FILE]` | Recomputes each case's truth from its files and `facts` alone and reports agreement with `kind`. Never imports `terraproof`. |
| `cases.json` | The cases. Paths are relative to `OUT/<id>/`. |

Run: `python fetch.py CACHE && python derive.py CACHE OUT && python oracle.py OUT`.
The test `tests/python/test_verification_heldout_t1.py` does the same (skips without a cache
or network; on CI it skips unless `TERRAPROOF_HELDOUT_T1_CACHE` points to a cache or
`TERRAPROOF_HELDOUT_T1_FETCH=1`), and checks that two `derive.py` runs are byte-identical.

No raster binary is committed. Raster windows are at most a few hundred pixels per side; each
window keeps the product's metadata as found (CRS, transform, nodata, tags, band tags, scales,
offsets, units, descriptions) and has a `.header.json` sidecar with the remote file's header.
WorldPop serves no HTTP ranges, so its small country files are downloaded whole, windowed, and
the remote file's SHA-256 is recorded too. STAC items, survey headers, soundings, vector layers
and station datums are stored byte for byte as served.

## Case fields

- `id`, `family`, `kind` (`wrong` or `correct`), `scenario` (the practitioner's account), `goal` (the task in plain words).
- `sources`: input files with their roles (real products, their sidecars, and subsets cut from them).
- `facts`: what the deliverable is meant to be. In a wrong case they are what was asked for or claimed; the mistake is only in the output and in `oracle.reason`.
- `facts_in_metadata`: for every fact key, `{"stated": true, "file", "field"}` when the source's own metadata states that exact fact, else `{"stated": false}`. Requirements and facts about derived outputs are never marked as stated.
- `output`: the deliverable's files and a short description.
- `oracle`: for wrong cases `verdict`, `reason` and `number` (the measured numbers); for correct cases `verdict`, `evidence` and `numbers`.

## Fact keys

The same key means the same fact in every case.

### Common

| Key | Meaning |
| --- | --- |
| `area_of_interest_lonlat` | `[west, south, east, north]` in WGS 84 degrees: the area the data or stack must cover. |
| `measurement_basis` | What "true" means for a measurement: ground measure on the WGS 84 ellipsoid. |
| `tolerance_relative` | Allowed relative difference between delivered and true value. |
| `result_file`, `result_field` | The delivered file and the attribute or JSON key holding the result. |
| `dem_file`, `dem_unit` | Source elevation window and its elevation unit. |
| `product`, `method` | For plain cases: the product and how it is defined. |

### Bathymetry

| Key | Meaning |
| --- | --- |
| `map_file` | The delivered surface. |
| `map_quantity` | `depth` or `elevation`. |
| `map_positive_direction` | `down` (depth) or `up` (elevation). |
| `map_unit` | `m` or `ft`; `foot_m` gives the foot used (0.3048 m). |
| `map_vertical_datum` | `MLLW` or `NAVD88`. |
| `map_horizontal_crs` | The surface's horizontal CRS. |
| `map_build_soundings_file` | The soundings the surface was built from. |
| `map_datum_above_reference_datum_m` | When the map and check datums differ: height of the map datum above the check datum (m). |
| `vertical_datum_relationship_file` | Where that relationship comes from (CO-OPS station datums, values in feet relative to station datum). |
| `reference_file`, `reference_depth_field`, `reference_lon_field`, `reference_lat_field` | The check soundings and their columns. |
| `reference_horizontal_crs`, `reference_vertical_datum`, `reference_unit`, `reference_positive_direction` | The check soundings' horizontal CRS, vertical datum, unit and sign convention. |
| `reference_independent_of_map` | The check soundings must not be among the build soundings. |
| `map_sampling` | How the map is read at a check sounding (the containing cell). |
| `accuracy_rule`, `accuracy_a_m`, `accuracy_b`, `accuracy_min_fraction` | At least `accuracy_min_fraction` of covered check soundings must satisfy `|map - check| <= a + b * max(check depth, 0)` after converting the map to the check soundings' unit, datum and direction. |
| `coverage_min_fraction` | Minimum share of check soundings that must fall on valid (not nodata) map cells. |

### Web Mercator measurements

| Key | Meaning |
| --- | --- |
| `measurement` | What is measured: a lake polygon's area, a buffer zone around each port, or the ground area of terrain above a threshold. |
| `measurement_unit` | `km2` or `m`. |
| `feature_layer`, `feature_name_field`, `feature_name` | The source layer and the feature selected by name. |
| `result_name_field` | The attribute linking each delivered buffer to its port. |
| `buffer_radius_m` | Required ground radius of each zone. |
| `elevation_threshold_m` | Terrain above this elevation is counted. |

### CRS area of use

| Key | Meaning |
| --- | --- |
| `dataset_file` | The delivered dataset. |
| `dataset_crs` | The CRS the deliverable is meant to be in (and labelled with). `OGC:CRS84` means longitude, latitude order. |
| `area_rule` | Every feature, or the raster's data footprint, must lie inside `area_of_interest_lonlat` (0.02 degree margin) when read in the file's CRS. |

### Vector topology

| Key | Meaning |
| --- | --- |
| `layer_file`, `layer_crs` | The delivered layer and its CRS. |
| `features_must_be_unique`, `uniqueness_key` | Each feature must appear once; the key is a list of attributes, or `["geometry"]`. |
| `duplicate_geometry_allowed` | Whether two features may share an identical geometry. |
| `polygons_must_not_overlap`, `overlap_area_tolerance_m2` | Polygons must not overlap by more than this total ground area. |
| `shared_boundaries_allowed` | Neighbours may share boundary lines and corners exactly. |

### Spatial leakage

| Key | Meaning |
| --- | --- |
| `train_file`, `test_file` | The sample sets. |
| `min_train_test_separation_m` | Required minimum distance between any training and any test sample. |
| `distance_rule` | Ellipsoidal (WGS 84) distance for longitude/latitude files, planar metres for projected files. |
| `repeated_training_locations_allowed` | A training location may appear more than once (repeat visits) within the training set. |

### Mass conservation

| Key | Meaning |
| --- | --- |
| `source_files` | The count or total rasters the result is made from. |
| `quantity`, `quantity_unit` | What a source cell holds. |
| `source_nodata` | The source's nodata (or sentinel) value. |
| `operation` | The required aggregation or reprojection. |
| `result_quantity` | What a result cell must hold. |
| `conserved_total`, `total_tolerance_relative` | The total that must be kept and its allowed relative difference. |

### SAR orbit consistency

| Key | Meaning |
| --- | --- |
| `stack_file` | Stack manifest listing each scene's STAC item. |
| `single_acquisition_geometry_required` | All scenes must share one geometry. |
| `required_orbit_state`, `required_relative_orbit` | The pass direction and relative orbit every scene must have. |
| `required_instrument_mode`, `required_product_type` | `IW`, `GRD`. |

### Sentinel-2 processing baseline

| Key | Meaning |
| --- | --- |
| `stack_file`, `stack_raster`, `band` | Manifest, stacked band raster (one band per scene) and the band. |
| `single_radiometric_offset_required` | One offset must hold for every scene. |
| `reflectance_scale`, `reflectance_offset`, `reflectance_formula` | The conversion applied to every scene. |
| `required_processing_baseline` | `04.00 or later` (scenes carry the -1000 DN BOA offset) or `earlier than 04.00` (no offset). |

### Plain

`dem_file`, `red_file`, `nir_file`, `item_file`, `source_file`, `result_file`, `result_field`,
`product`, `method`, `reflectance_scale`, `reflectance_offset`, `quantity`, `source_nodata`,
`dem_unit`, and a tolerance (`tolerance_degrees`, `tolerance`, `tolerance_relative`, `tolerance_m`).

## Data and licences

Sources and attribution are recorded in `sources/SOURCES.md` (section "Phase 12 T1"):
NOAA NCEI NOS hydrographic surveys and GEODAS documentation, NOAA CO-OPS tidal datums,
Copernicus DEM GLO-30, Sentinel-1 and Sentinel-2 STAC items and Sentinel-2 COG windows
(Earth Search, Element 84), WorldPop 2020 population counts, CHIRPS v2.0 precipitation and
Natural Earth v5.1.2.

Notes on real metadata kept as found:

- GLO-30 windows state no nodata, no unit and no vertical datum.
- CHIRPS windows state no nodata and no unit; -9999 marks sea cells.
- Earth Search `sentinel-2-l2a` items state `s2:processing_baseline`, `earthsearch:boa_offset_applied`
  and per-asset `raster:bands` scale and offset; `sentinel-2-c1-l2a` items state the baseline and
  scale/offset but no `boa_offset_applied`.
- NOS survey headers state the vertical datum (MLLW), original sounding units and horizontal
  datum (NAD83); the GEODAS CSV header names its columns but gives no units.

# T2 held-out verification cases (real public data)

Sixty-six cases in nine families, each built from real public data with its real
metadata. The set measures a verifier once; it was written without reference to
how any verifier's checks work.

| Family (`family`) | Wrong | Correct |
| --- | --- | --- |
| `bathymetry` | 6 | 5 |
| `web_mercator_measurement` | 4 | 5 |
| `crs_area_of_use` | 4 | 4 |
| `vector_topology` | 3 | 3 |
| `spatial_leakage` | 3 | 3 |
| `mass_conservation` | 3 | 3 |
| `sar_orbit_consistency` | 4 | 4 |
| `sentinel2_processing_baseline` | 4 | 4 |
| `plain` | 0 | 4 |

No raster binary is committed. Licences and attribution: `sources/SOURCES.md`,
section "Phase 12 T2".

## Running

```
python fetch.py  CACHE_DIR            # downloads public files, checks pinned SHA-256, writes CACHE_DIR/manifest.json
python derive.py CACHE_DIR OUT_DIR    # deterministic: builds shared subsets and every case's output
python oracle.py CACHE_DIR OUT_DIR    # recomputes the truth; exit 0 only if all cases agree
```

`fetch.py` stores whole files byte for byte and pins the SHA-256 of their bytes.
Raster windows (at most 300 x 300 pixels) are cut from public cloud-optimised
GeoTIFFs with exactly the tags, nodata, scale, offset and units the source file
carries; for them the pinned value is a content hash (pixels, georeferencing and
tags), since written GeoTIFF bytes depend on the GDAL version. Each window has a
`.window.json` beside it recording its URL and pixel window (fetch provenance,
not product metadata). A changed upstream file stops the fetch.

`derive.py` writes byte-identical files on repeated runs on one machine (fixed
seeds, sorted inputs, fixed GeoPackage timestamp). Real records are never
edited: `OUT_DIR/shared/nos/<survey>_reference.csv` holds held-out soundings
with their original columns and values.

The test `tests/python/test_verification_heldout_t2.py` checks the case
structure always, and runs fetch, two derives (compared byte for byte) and the
oracle when `TERRAPROOF_HELDOUT_T2_CACHE` names a filled cache or the network is
reachable. On CI (`CI` set) it skips without a cache unless
`TERRAPROOF_HELDOUT_T2_FETCH=1`.

**Upstream drift (found while preparing v0.17.0):** the Census Bureau has since replaced
`census/tl_2023_23003_roads.zip` (pinned `999c8e8c…`, now served as `acfb1307…`).
A fresh fetch therefore fails on that hash, by design: a pin mismatch is never
skipped. The pins are not changed, because the cases were measured on the pinned
file. Run the test against a cache filled before the change, which still matches
every pin, by setting `TERRAPROOF_HELDOUT_T2_CACHE`.

## Paths

Every path in `cases.json` starts with `cache/` (the fetch cache directory) or
`derived/` (the derive output directory).

## Case fields

- `id`, `family`, `kind` (`wrong` or `correct`), `scenario` (one practitioner
  paragraph), `goal` (the task in plain words).
- `sources`: `{path, role}` for every input, STAC item and sidecar.
- `facts`: what the deliverable is meant to be, as a careful user would state
  it. Facts state the intended computation, never a mistake.
- `facts_in_metadata`: for every fact key, `{stated, file, field}`; `stated` is
  `true` only when the real metadata of a source states that exact fact, naming
  the file and field; otherwise `{stated: false, file: null, field: null}`.
- `output`: `{files: [{path, role}], description}`: the deliverable, labelled as
  its practitioner labelled it.
- `oracle`: `{verdict, statistic, value}` plus `reason` (wrong cases) or
  `evidence` (correct cases). `oracle.py` recomputes `statistic` and requires it
  to reproduce `value` (relative 0.2%) and the verdict to equal `kind`.

### Source and output roles

`survey soundings`, `reference soundings`, `survey header`, `format specification`,
`tidal datums`, `tide station record`, `input`, `window provenance`,
`product metadata`, `stac item`, `red band window`, `nir band window`;
outputs `map`, `map input soundings`, `measurement layer`, `summary`, `mask`,
`result`, `dataset`, `layer`, `train`, `test`, `aggregated raster`, `stack`,
`composite`, `dem`, `slope`, `ndvi`, `clip`.

## Fact keys

The same key means the same fact in every case.

General
- `input_file` - the source the deliverable is computed from.
- `input_selection` / `selection` - which source features are used (text, or `{field, equals}`).
- `crs` - the CRS the deliverable is meant to be in.
- `area_of_interest` - `{name, bbox_lonlat: [west, south, east, north]}` or `{name, point_lonlat: [lon, lat]}` the data must cover or lie in.
- `product` - the source product and band.
- `operation` - for plain cases: `slope`, `subset`, `ndvi` or `clip`.

Bathymetry
- `map_quantity` (`depth` or `elevation`), `map_unit` (`metre` or `foot`, international foot),
  `map_positive_direction` (`down` or `up`), `map_vertical_datum`, `map_horizontal_crs`, `map_cell_size_m`.
- `reference_file`, `reference_lat_field`, `reference_lon_field`, `reference_depth_field`,
  `reference_horizontal_crs`, `reference_unit`, `reference_positive_direction`, `reference_vertical_datum`.
- `reference_independent_of_map` - no reference sounding may be among the soundings the map was built from.
- `accuracy_requirement` - `{tolerance_constant_m, tolerance_depth_fraction, min_fraction_within, max_abs_median_residual_m}`:
  at least `min_fraction_within` of reference points have |map - reference| <= constant + fraction x depth, and the
  median residual is within `max_abs_median_residual_m`.
- `coverage_requirement` - `{min_fraction_of_reference_points}` that must fall on a map cell with a value.

Measurements
- `measurement` (`area of each polygon`, `length of each line`, `area above an elevation threshold`,
  `buffer around each line`), `measurement_unit`, `feature_key`, `result_field`, `elevation_threshold_m`,
  `buffer_distance_m`, `area_definition` / `length_definition` / `buffer_definition` (what "true" means),
  `tolerance_relative` (allowed relative difference from the true ground value).

CRS area of use
- `crs`, `area_of_interest`, `axis_order`.

Vector topology
- `unique_key`, `features_must_be_unique`, `polygons_must_not_overlap`, `overlap_tolerance_m2`, `expected_features`.

Spatial leakage
- `coordinate_fields`, `coordinate_crs`, `min_separation_m`, `distance_definition`, `samples_from`.

Mass conservation
- `quantity`, `aggregation`, `target_crs`, `target_resolution`, `total_tolerance_relative`.

SAR orbit consistency
- `required_pass_direction`, `required_relative_orbit` (`null` when any relative orbit is allowed).

Sentinel-2 processing baseline
- `baseline_consistency`, `reflectance_conversion`, `composite`.

Plain
- `resolution_m`, `resampling`, `slope_algorithm`, `index_definition`, `clip_window`, `values`.

## Oracle statistics

`fraction_within_tolerance`, `median_residual_m`, `median_ratio_map_to_reference`,
`coverage_fraction`, `reference_points_in_map_input` (bathymetry);
`median_ratio_to_true` (measurements); `fraction_outside_area` (CRS);
`repeated_features`, `overlapping_pairs` (topology);
`test_samples_closer_than_separation` (leakage); `total_ratio` (mass);
`scenes_off_required_geometry` (SAR); `scenes_on_other_side_of_04_00` (Sentinel-2);
`max_abs_difference` (plain).

Distances use a local azimuthal equidistant projection on GRS80; true areas and
lengths use geodesics on GRS80 (NAD83 sources) or WGS 84 cell areas (DEM grids).

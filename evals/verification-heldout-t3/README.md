# verification-heldout-t3

Phase 12 fourth real-data held-out set (T3): 62 cases in nine families, built from public data
with its metadata as published. Authored without reading Terraproof's checks, its earlier
held-out sets or their results, and never run through Terraproof.

| Family (`family`) | Cases |
| --- | --- |
| `bathymetry` | 12 |
| `web_mercator_measurement` | 6 |
| `crs_area_of_use` | 8 |
| `vector_topology` | 6 |
| `spatial_leakage` | 6 |
| `mass_conservation` | 6 |
| `sar_orbit_consistency` | 8 |
| `s2_processing_baseline` | 6 |
| `plain` | 4 |

## Files

- `fetch.py --cache DIR` downloads every source into `DIR` from fixed public URLs (no account,
  key, requester-pays bucket or signed URL), checks each file against the SHA-256 pinned in the
  script and writes `DIR/manifest.json` (its own SHA-256 is the manifest hash). Cloud-optimised
  GeoTIFFs are read as windows of at most 300 pixels per side; a window keeps the source's CRS,
  transform, nodata, tags, scale, offset and units, and a `.source.json` sidecar records the
  source URL, the pixel window and the source's metadata. Window pins are on pixel content
  (`data_sha256`), which does not depend on the GDAL version. NOAA CO-OPS and Earth Search STAC
  responses come from live services; for those a raw-hash change is accepted only if the hash of
  the fields the cases use (`stable_sha256`) is unchanged.
- `derive.py --cache DIR --out OUT` builds every case directory `OUT/<id>/` (the practitioner's
  delivered files and small derived inputs such as check-sounding or train/test extracts)
  deterministically from the cache. Fetched files are never modified. `OUT/derive_digest.json`
  holds a digest of the whole tree.
- `oracle.py --cache DIR --derived OUT` recomputes every case's truth from the sources, the
  case files and `facts` only, and checks it against `kind` and `oracle.value`. It does not use
  the recipes in `derive.py` and does not import `terraproof`.
- `cases.json` holds the cases. `tests/python/test_verification_heldout_t3.py` runs fetch,
  derive (twice, byte-compared) and the oracle when a cache or the network is available.

## Path convention

In `sources`, `facts` and `output`, a path starting with `cache/` is relative to the fetch
cache; any other path is relative to the case's directory in the derive output. Each source
entry also carries `base` (`cache` or `case`) and a `role`.

## Case fields

- `id`, `family`, `kind` (`wrong` or `correct`), `scenario` (one practitioner paragraph),
  `goal` (the task in plain words).
- `sources`: the inputs with their roles, including STAC items, tile XML, window sidecars and
  survey headers.
- `facts`: what the deliverable is meant to be. Facts state the intended computation, never a
  mistake; in a case of kind `wrong` the facts are what the practitioner claimed or was asked to
  deliver.
- `facts_in_metadata`: for every fact key, `true` only when the sources' own published metadata
  states that exact fact; `facts_in_metadata_where` names the file and field for each `true`.
  The rule depends only on the fact, never on the case's kind: requirements (tolerances,
  separations, required orbits or offsets, coverage) and anything about the derived deliverable
  are always `false`; descriptive facts about a source (its CRS, datum, unit, depth field,
  nodata, scale) are `true` when that source's metadata states them.
- `output`: the delivered files and how they are labelled.
- `oracle`: `metric` and `value` computed by `oracle.py`; `reason` (kind `wrong`) or `evidence`
  (kind `correct`).

## Fact keys

The same key always means the same fact.

**Bathymetry.** `map_file`; `map_horizontal_crs`; `map_vertical_datum` (`MLLW`, `NAVD88`);
`map_unit` (`metre`, `foot` = 0.3048 m); `map_positive_direction` (`down` = depth, `up` =
elevation); `map_sampling` (how the map is read at a point); `reference_file` (check soundings);
`reference_source` (the survey they come from); `reference_depth_field`;
`reference_vertical_datum`; `reference_unit`; `reference_positive_direction`;
`reference_horizontal_crs`; `build_soundings_file` (the soundings the map was built from);
`reference_independent_of_build` (no check sounding may be among the build soundings);
`accuracy_tolerance_constant_m` and `accuracy_tolerance_depth_fraction` (tolerance
`a + b * depth`); `accuracy_fraction_required` (share of covered check soundings that must be
within tolerance); `median_bias_limit_m` (largest allowed absolute median signed error,
map minus reference, in metres of depth); `coverage_required_fraction` (share of check
soundings inside the map extent that must fall on valid cells); `coverage_depth_limit_m`
(`null`, or coverage and accuracy apply only to check soundings shallower than this);
`datum_offset_source` and `navd88_above_mllw_m` (tidal datum relation used to convert between
datums).

**CRS area of use.** `data_file`; `data_crs` (the CRS the coordinates are in); `axis_order`;
`expected_area_name`; `expected_area_lonlat` (`[west, south, east, north]` in degrees; west
greater than east means the area crosses the antimeridian).

**Vector topology.** `layer_file`; `layer_crs`; `unique_key_field`; `features_must_be_unique`;
`polygons_must_not_overlap`; `overlap_area_crs` (CRS in which overlap area is measured);
`overlap_area_tolerance_m2`.

**Spatial leakage.** `train_file`; `test_file`; `sample_id_field`; `x_field`; `y_field`;
`coordinate_crs`; `min_separation_m` (every test sample at least this far from every training
sample); `distance_basis` (`geodesic` on WGS84, or `planar` in `coordinate_crs`).

**Mass conservation.** `source_raster`; `source_quantity`; `source_nodata`; `output_raster`;
`output_quantity`; `output_grid`; `aggregation` (the required count-preserving operation);
`total_tolerance_pct` (output total within this percentage of the source total).

**Web Mercator measurements.** `feature_source`; `feature_selector` (`field` = `value`, plus
`also` attribute matches and an optional `clip_bbox_lonlat`); `feature_crs`; `measurement`
(`length`, `area`, `buffer`); `measurement_basis`; `measurement_unit`; `report_file`;
`report_field`; `buffer_distance_m`; `buffer_file`; `tolerance_pct`.

**SAR orbit consistency.** `stack_file`; `collection`; `required_orbit_direction`;
`required_relative_orbit`.

**Sentinel-2 processing baseline.** `stack_file`; `collection`; `band`; `reflectance_scale`;
`reflectance_offset` (reflectance = DN x scale + offset for every scene);
`required_processing_baseline` (`04.00 or later`, which carries the +1000 BOA offset, or
`earlier than 04.00`); `radiometric_offset_must_be_consistent`.

**Plain.** `source_raster`, `red_window`, `nir_window`, `stac_item`; `vertical_datum`;
`vertical_unit`; `source_nodata`; `reflectance_scale`; `reflectance_offset`; `operation`
(`min`, `max`, `mean`, `sum`, `mean_ndvi`); `report_file`; `report_field`; `tolerance_abs`.

## How the oracle decides

- Bathymetry: map and check soundings are both converted to metres of depth below the
  reference datum (unit, direction, and the CO-OPS datum difference read from the station
  file); the map is read bilinearly at each check sounding; a sounding is covered only when all
  four surrounding cells are valid. A case is correct only if no check sounding is in the build
  list, coverage, the within-tolerance fraction and the median signed error all meet the facts.
- CRS: raster corners and centre, or every vector point, are transformed from `data_crs` to
  longitude and latitude; correct only if all fall in `expected_area_lonlat` (0.02 degree margin).
- Topology: duplicate key values, duplicate geometries, and polygon pairs whose intersection
  area in `overlap_area_crs` exceeds the tolerance.
- Leakage: the minimum distance from any test sample to any training sample (geodesic on WGS84,
  or planar), against `min_separation_m`.
- Mass: total of the output raster against the total of the source raster (nodata excluded).
- Web Mercator: geodesic length or ellipsoidal area of the feature selected from the source
  file, or the median geodesic distance from the buffer boundary to the centreline, against the
  delivered value.
- SAR: `sat:orbit_state` and `sat:relative_orbit` of every listed STAC item.
- Sentinel-2: each scene's radiometric offset is established three ways and must agree: the
  item's `s2:processing_baseline` (04.00 or later carries the +1000 offset), the nir asset's
  `raster:bands` offset, and the pixels (1st percentile of valid nir DN over a water window at
  or above 900 means the DN carry the offset). Correct only if every scene's offset equals
  `reflectance_offset`. Items whose Earth Search `earthsearch:boa_offset_applied` flag
  contradicts their pixels were not used.
- Plain: the delivered value against the value recomputed from the source.

## Limits

- The bathymetric maps are gridded for the cases from the same NOS survey as their check
  soundings; independence comes from a fixed hash holdout of 10% of soundings, not from a
  separate survey. Overlapping surveys of different years disagreed by several metres in steep
  areas and were not used as references.
- Only one survey header (H11190) states its vertical and horizontal datum; for the other
  surveys those facts come from the practitioner, not from metadata.
- The Etna GLO-30 window stops at the tile edge (15 E), so it covers the summit and western
  flank only.
- CO-OPS and STAC responses are live; see `stable_sha256` above.

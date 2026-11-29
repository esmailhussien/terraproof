# T0 held-out verification cases (real public data)

A sealed set of 62 cases for one end-of-phase measurement. Every case is a
deliverable a practitioner could hand over, built from real public data with
its metadata as found, plus the facts a careful user would state about what
the deliverable is meant to be. Wrong cases contain one realistic mistake;
correct cases are correct for a stated reason, including the edge cases real
data brings.

The cases were written without reading the checks they will measure.

## Files

| File | Purpose |
| --- | --- |
| `fetch.py` | Downloads every source from fixed public URLs into a cache directory and verifies pinned SHA-256 values. |
| `derive.py` | Deterministically builds every case's derived sources and outputs from the cache. |
| `oracle.py` | Recomputes the truth of every case from the sources and its facts; must agree with every `kind`. |
| `cases.json` | The cases. |
| `README.md` | This file. |

The test `tests/python/test_verification_heldout_t0.py` runs the three scripts.

## Running

```
python fetch.py  CACHE_DIR            # ~20 MB, a few minutes; writes CACHE_DIR/manifest.json
python derive.py CACHE_DIR OUT_DIR    # builds OUT_DIR/<case id>/...
python oracle.py CACHE_DIR OUT_DIR    # exits 0 only if every verdict equals its case's kind
```

Requirements: Python 3.10+, numpy, pyproj, shapely 2, pyogrio and rasterio.
No account, API key, requester-pays bucket or signed URL is used, and nothing
calls a model API.

* **Whole files** (survey soundings, tide-station datums, Census and Natural
  Earth vectors, WorldPop rasters, STAC item JSON) are stored byte for byte as
  served and checked against their pinned SHA-256.
* **Raster windows** (Copernicus DEM GLO-30 and Sentinel-2 bands) are read from
  the public cloud-optimised GeoTIFFs with GDAL and written as small GeoTIFFs
  (at most 300 x 300 pixels) that keep the source's CRS, nodata, tags, scale,
  offset, unit and description fields unchanged. Next to each window,
  `<name>.source.json` records the full source header as found (size,
  transform, CRS WKT, nodata, scales, offsets, units, tag namespaces,
  overviews). Windows are pinned on the SHA-256 of their pixel bytes, because a
  different GDAL build may write a different (equivalent) TIFF container; the
  file SHA-256 of each window is still recorded in the manifest.
* `manifest.json` lists every cached file with URL, size and SHA-256.
* `--refresh` downloads everything again; a provider-side change to a pinned
  file makes `fetch.py` exit non-zero rather than silently drift.

`derive.py` uses no clock and no random generator: splits use SHA-256 of fixed
strings, iteration is sorted, and number formats are fixed. Two runs on the
same environment are byte-identical (the test checks this).

## Case format

Each entry of `cases.json` has:

* `id`, `family`, `kind` (`wrong` or `correct`) and a practitioner `scenario`.
* `goal` - the task in plain words.
* `sources` - `{path, role, note?}`. Paths starting `cache/` are relative to the
  fetch cache (fetched as found); paths starting `case/` are relative to
  `OUT_DIR/<id>/` (derived sources such as a split of survey soundings, whose
  values are copied unchanged from the fetched file).
* `facts` - what the deliverable is meant to be (keys below). Facts state the
  intended computation, never the mistake.
* `facts_in_metadata` - for each fact key, `true` only if the real metadata of a
  fetched source states that exact fact explicitly; `facts_metadata_locations`
  gives the file and field for every `true`. Derived outputs are the
  practitioner's own files and never count as source metadata.
* `output` - the delivered files (`{path, role}`) and a short description.
* `oracle` - for wrong cases `reason`, for correct cases `evidence`, plus the
  `metric` and `value` that `oracle.py` recomputes.

## Fact keys

The same key means the same thing in every case.

### Bathymetry

| Key | Meaning |
| --- | --- |
| `survey_area` | The area the map covers (the survey's extent). |
| `map_quantity` | `depth` or `elevation` in the delivered raster. |
| `map_positive_direction` | `down` (depth) or `up` (elevation). |
| `map_unit` | `metre` or `international foot` (0.3048 m). |
| `map_vertical_datum` | `MLLW` or `NAVD88`. |
| `map_crs` | Horizontal CRS of the raster grid. |
| `reference_file` | The independent check soundings. |
| `reference_depth_field` | Column holding the reference value. |
| `reference_quantity`, `reference_positive_direction`, `reference_unit`, `reference_vertical_datum` | Meaning of the reference values. |
| `reference_horizontal_crs` | CRS of the reference `lat`/`long` columns. |
| `training_file` | The soundings the map was built from. |
| `reference_withheld_from_map` | The reference soundings must not be among those used to build the map. |
| `accuracy_abs_m`, `accuracy_depth_fraction` | A reference point agrees when the map, read with its own conventions, is within `accuracy_abs_m + accuracy_depth_fraction x depth`. |
| `accuracy_min_fraction` | Minimum fraction of covered reference points that must agree. |
| `max_abs_mean_error_m` | Largest allowed mean residual (map minus reference, as depth in metres). |
| `coverage_min_fraction` | Minimum fraction of reference points that must fall on a valid map cell. |
| `tidal_datum_station` | Tide station whose datums relate MLLW and NAVD88 (only where the map and reference datums differ). |
| `tidal_datums_m_above_station_datum` | Heights of MLLW and NAVD88 above that station's datum, in metres. |

### Web Mercator measurements

| Key | Meaning |
| --- | --- |
| `measurement` | `area`, `length`, `buffer area` or `raster area`. |
| `measurement_basis` | What "true" means (size on the named ellipsoid). |
| `measurement_unit` | `km2` or `km`. |
| `features` | Which features are measured. |
| `features_state` | Census `STUSPS` values selecting counties. |
| `features_name`, `features_class` | Natural Earth river `name` and `featurecla`. |
| `buffer_distance_m` | Ground radius of each buffer. |
| `threshold_m` | Elevation threshold for the raster area. |
| `source_crs` | CRS of the source data. |
| `tolerance_rel` | Largest allowed relative error of every delivered number. |

### CRS area of use

| Key | Meaning |
| --- | --- |
| `intended_area_name`, `intended_area_bbox_lonlat` | Where the data must lie (`[west, south, east, north]`, degrees). |
| `intended_crs` | The CRS the dataset must be in and declare. |
| `axis_order` | Coordinate order expected in that CRS. |
| `required_inside_fraction` | Fraction of coordinates (vector vertices, or raster footprint corners and centre) that must lie in the intended area. |

### Vector topology

| Key | Meaning |
| --- | --- |
| `features` | Which features the layer must hold. |
| `unique_key`, `one_feature_per_key` | Field identifying a feature; each value must occur once. |
| `expected_feature_count` | Number of features the layer must hold. |
| `polygons_must_not_overlap`, `max_overlap_m2` | Polygons must tile: no pair may overlap by more than this area. |

### Spatial leakage

| Key | Meaning |
| --- | --- |
| `model` | What the samples train. |
| `min_separation_m` | Every test sample must be at least this far from every training sample. |
| `distance_basis` | How the distance is measured. |
| `coordinate_crs`, `coordinate_fields` | CRS and columns of the sample coordinates in both tables. |

### Mass conservation

| Key | Meaning |
| --- | --- |
| `quantity` | What the cell values count. |
| `aggregation_rule` | How counts must be combined. |
| `target_grid` | The required output grid. |
| `source_nodata` | Nodata value of the source counts. |
| `total_definition` | The total that must be preserved. |
| `total_tolerance_rel` | Largest allowed relative difference of the delivered total. |

### SAR orbit consistency

| Key | Meaning |
| --- | --- |
| `stack_area`, `stack_period`, `stack_collection` | Where, when and from which catalogue the stack is drawn. |
| `required_orbit_state` | Pass direction every scene must have. |
| `required_relative_orbit` | Relative orbit every scene must have, or `any`. |

### Sentinel-2 processing baseline

| Key | Meaning |
| --- | --- |
| `stack_area`, `band` | Window and band of the stack. |
| `required_processing_baseline` | `all scenes on the same side of 04.00`, `all scenes 04.00 or later` or `all scenes before 04.00`. |
| `reflectance_rule` | How each scene's DN must become reflectance. |

### Plain

| Key | Meaning |
| --- | --- |
| `deliverable` | What kind of output it is. |
| `target_crs`, `cell_size_m`, `resampling`, `height_unit`, `vertical_datum` | Required output grid and meaning (reprojected DEM). |
| `value_tolerance_m`, `value_min_fraction` | Agreement required with an independent interpolation of the source. |
| `stac_item`, `ndvi_rule`, `value_tolerance` | NDVI source scene, formula and tolerance. |
| `features_state`, `position_tolerance_m` | Reprojected layer contents and positional tolerance. |
| `source_horizontal_crs`, `depth_rule` | Reprojected soundings. |
| `source_nodata`, `total_tolerance_rel` | Reported population total. |

## What could not be made real, public or independent

* **Sentinel-1 pixels.** Earth Search's Sentinel-1 GRD assets are in a
  requester-pays bucket, so the SAR cases use the real public STAC items only;
  no Sentinel-1 pixel is fetched.
* **Survey metadata.** NCEI's ISO metadata records for the NOS surveys were
  refused (HTTP 403) without a browser session, so only survey H10950 carries a
  header sidecar (GEODAS HYD93 page). For the other surveys the vertical datum,
  unit and sign of the soundings are not stated by any fetched file and are
  marked `false` in `facts_in_metadata`.
* **Bathymetric maps.** The depth grids are gridded by this set's author from
  the NOS survey soundings; the check soundings are withheld soundings of the
  same survey (independent measurements, but the same survey and datum
  reduction), not a second agency's survey.
* **Sentinel-2 offsets.** In Earth Search's original `sentinel-2-l2a`
  collection, baseline 04.00+ items mix `earthsearch:boa_offset_applied` values
  with STAC offsets that do not match their pixel values. Those items are not
  used: scenes before 04.00 come from that collection and scenes from 04.00 come
  from the Collection-1 reprocessing (`sentinel-2-c1-l2a`), whose STAC offset,
  GeoTIFF offset and pixels agree.
* **WorldPop Malawi** was planned but its server refuses HTTP range requests,
  so Eswatini (a smaller whole file) is used instead.
* **Provider updates.** STAC items and NOAA CO-OPS datums can be revised by
  their providers (CO-OPS datums are on the 1983-2001 tidal epoch); the pins
  make such a change fail loudly instead of changing a case.

Licences and attribution for every source are recorded in `sources/SOURCES.md`.

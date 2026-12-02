# Verify a depth raster against independent soundings

Supply a single-band depth raster and a local JSON audit file. `run_checks` on MCP accepts the
same JSON file path as its `bathymetry` argument. Data paths inside the JSON are relative to
the JSON file. Point references and optional training points can use GeoJSON or GeoPackage.
Use `layer` to name the target layer of a multi-layer file.

```bash
python -m terraproof check outputs/depth.tif --bathymetry bathymetry.json --format md
```

```json
{
  "output_vertical": {"datum": "EPSG:3855", "unit": "m", "positive": "up"},
  "reference": {
    "path": "inputs/holdout.gpkg",
    "layer": "soundings",
    "field": "depth_m",
    "group_field": "survey_line",
    "vertical": {"datum": "EPSG:3855", "unit": "m", "positive": "down"}
  },
  "depth_breaks_m": [5, 10, 15, 20],
  "sampling": "bilinear",
  "coverage_max_depth_m": 150,
  "tvu_formula": "quadrature",
  "limits": {
    "max_rmse_m": 1.2,
    "max_abs_bias_m": 0.5,
    "max_abs_median_error_m": 0.3,
    "max_p90_abs_error_m": 1.5,
    "max_band_rmse_m": 1.8,
    "max_band_abs_bias_m": 0.7,
    "min_coverage": 0.6,
    "min_band_coverage": 0.3,
    "max_abs_error_m": 0.25,
    "max_error_depth_fraction": 0.013,
    "min_within_fraction": 0.95
  },
  "mask": "outputs/shallow_water.tif",
  "training": {"path": "inputs/training.gpkg", "field": "depth_m", "group_field": "survey_line"},
  "repeat": {
    "path": "outputs/repeat_depth.tif",
    "max_abs_delta_m": 0.5,
    "min_footprint_overlap": 0.98
  }
}
```

In a [project file](PROJECT_VERIFICATION.md), declare the audit file as the `bathymetry` binding of a
deliverable with the `bathymetry-holdout` goal. Its path is relative to the project file:

```toml
[[deliverables]]
name = "depth"
outputs = ["outputs/depth.tif"]
goals = ["bathymetry-holdout"]
bathymetry = "bathymetry.json"
```

Only `output_vertical` and `reference` are required. `mask`, `training` and `repeat`
are optional. Error and coverage limits in the example are illustrative. Fractions use `0` to `1`.
With no limits for a measured category, its check reports the observations with a warning.
Supplying a manifest requires it to cover the audit file and all supplied operands.

## What the audit checks

- **Vertical reference.** Use the same vertical EPSG identifier or local datum name for both datasets,
  or declare the known offset between them (below). Units can be `m`, `ft` or `us-ft`. Set `positive`
  to `up` for elevations or `down` for depths. Values are normalized to metres positive down. The audit
  checks the declaration against raster band units and the embedded vertical CRS when present. A shared
  text label is a declaration from the caller about the vertical reference.

  When the datums differ, add `output_datum_above_reference_m` to `reference.vertical`: the height of the
  output's vertical datum above the reference's datum, in metres. For example, where NAVD88 lies 0.58 m
  above MLLW, a NAVD88 map checked against MLLW soundings declares `0.58`. Reference depths are then
  converted to the output datum, `depth below output datum = depth below reference datum + h` (metres,
  positive down; an elevation therefore drops by `h`), and the transform is in the evidence. Datums that
  differ without it still fail. Declaring a nonzero offset between datums with the same name fails.

  ```json
  "vertical": {"datum": "MLLW", "unit": "m", "positive": "down", "output_datum_above_reference_m": 0.58}
  ```
- **Agreement.** Points are transformed horizontally onto the raster grid. By default (`"sampling": "nearest"`),
  Terraproof samples the containing pixel, applies band scale and offset, and uses the median reference depth
  when several valid measurements occupy one cell. Declare `"sampling": "bilinear"` to evaluate each valid
  reference point at its exact continuous raster position using bilinear interpolation across the four
  surrounding pixel centres (any contributing NoData neighbour leaves the point unmatched rather than
  extrapolating across NoData). Errors are prediction minus reference. The JSON report contains
  MAE, RMSE, bias (mean error), median error and the 90th percentile absolute error overall and by
  depth band (the bands are in the coverage evidence). `max_rmse_m`, `max_abs_bias_m`,
  `max_abs_median_error_m`, `max_p90_abs_error_m`, `max_band_rmse_m` and `max_band_abs_bias_m` fail
  the check when overall RMSE, |bias|, |median error|, P90 absolute error, or any populated depth band's
  RMSE or |bias| exceeds them.
  The median resists outliers and exposes a constant offset, such as a map on the wrong vertical datum,
  that a wide per-point tolerance below would accept at every cell.
  The optional per-point vertical accuracy rule, as in IHO S-44 total vertical uncertainty, takes
  `max_abs_error_m` (a) and `max_error_depth_fraction` (b): by default (`"tvu_formula": "linear"`),
  a matched observation agrees when `|error| <= a + b x depth`. Declare `"tvu_formula": "quadrature"`
  to enforce the stricter IHO S-44 formula `|error| <= sqrt(a^2 + (b x depth)^2)`.
  `vertical_accuracy` in the agreement evidence gives the share that agree, overall and
  by depth band, and `min_within_fraction` (which needs a or b) fails the check below that share.
- **Coverage.** Every cell (or point under `"sampling": "bilinear"`) represented by a valid reference depth
  counts, including those outside the raster and cells with NoData. Declare optional `coverage_max_depth_m`
  (and/or `coverage_min_depth_m`) to restrict the coverage denominator and depth bands to reference soundings
  within that depth range (for example, `coverage_max_depth_m: 150` for shallow-water coverage limits).
  Both bounds are **inclusive**: a reference sounding with `depth == coverage_max_depth_m` (or
  `depth == coverage_min_depth_m`) is included in the coverage denominator; soundings strictly deeper than
  `coverage_max_depth_m` (`depth > coverage_max_depth_m`) or strictly shallower than `coverage_min_depth_m`
  (`depth < coverage_min_depth_m`) are excluded.
  Excluded deeper/shallower reference records are reported in the evidence, while `bathymetry.reference_agreement`
  still grades every matched prediction the raster delivers. A negative depth is a drying sounding above the
  datum: it counts, falls in the first depth band, and gets only the depth-independent part `a` of the accuracy rule. Records without
  a usable location or a finite depth are counted separately. Depth intervals are lower-inclusive and
  upper-exclusive with a final open-ended band. Optional coverage
  masks must share the horizontal grid and use `1` for included and `0` or NoData for excluded.
  Mask evidence is evaluated at reference cells. Coverage is a fraction of the reference sample.
- **Holdout independence.** Independence means the reference measurements were not used to build the
  map. A reference point fails it when a training point lies within 0.01 m of it (in metres in the raster
  CRS; a geographic CRS uses 111,320 m per degree) and holds the same value (within 0.001 of the stored
  unit). The value comes from `training.field`, or by default the training field named like the
  reference `field`; with neither, location alone decides, and the evidence says so. When both point
  datasets declare `group_field`, shared scalar group IDs such as survey lines or lidar tracks also fail.
  Reference and training soundings that only share a raster cell, as soundings withheld from a dense
  survey always do, are reported (count and share) but do not fail. A pass describes the supplied points
  and groups. Use a spatially designed holdout for broader inference.
- **Repeatability.** Provide a repeat raster with the same grid and vertical convention. The audit scans
  each valid mask, reports intersection divided by union and measures depth differences in the shared
  footprint. Record the inputs, settings and seeds separately if the repeat is intended as a reproducibility test.

Use matched-cell errors and coverage together. A map that drops the hard-to-predict portion of the
reference can show lower RMSE and still fail the coverage requirement. The audit measures agreement with
the supplied reference. Survey fitness also depends on the reference quality, coverage and intended use.

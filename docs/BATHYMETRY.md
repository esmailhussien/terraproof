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
  "limits": {
    "max_rmse_m": 1.2,
    "max_abs_bias_m": 0.5,
    "min_coverage": 0.6,
    "min_band_coverage": 0.3
  },
  "mask": "outputs/shallow_water.tif",
  "training": {"path": "inputs/training.gpkg", "group_field": "survey_line"},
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

- **Vertical reference.** Use the same vertical EPSG identifier or local datum name for both datasets.
  Units can be `m`, `ft` or `us-ft`. Set `positive` to `up` for elevations or `down` for depths.
  Values are normalized to metres positive down. The audit checks the declaration against raster
  band units and the embedded vertical CRS when present. Supply data already transformed to a common
  datum. A shared text label is a declaration from the caller about the vertical reference.
- **Agreement.** Points are transformed horizontally onto the raster grid. Terraproof samples the
  containing pixel, applies band scale and offset, and uses the median reference depth when several
  valid measurements occupy one cell. Errors are prediction minus reference. The JSON report contains
  MAE, RMSE, bias and the 90th percentile absolute error overall and by depth band.
- **Coverage.** Every cell represented by a valid, nonnegative reference depth counts, including cells
  outside the raster and cells with NoData. Malformed reference records are counted separately. Depth
  intervals are lower-inclusive and upper-exclusive with a final open-ended band. Optional coverage
  masks must share the horizontal grid and use `1` for included and `0` or NoData for excluded.
  Mask evidence is evaluated at reference cells. Coverage is a fraction of the reference sample.
- **Holdout independence.** Optional training points are checked for shared raster cells and, when
  both point datasets declare `group_field`, shared scalar group IDs such as survey lines or lidar tracks.
  A pass describes the supplied cells and groups. Use a spatially designed holdout for broader inference.
- **Repeatability.** Provide a repeat raster with the same grid and vertical convention. The audit scans
  each valid mask, reports intersection divided by union and measures depth differences in the shared
  footprint. Record the inputs, settings and seeds separately if the repeat is intended as a reproducibility test.

Use matched-cell errors and coverage together. A map that drops the hard-to-predict portion of the
reference can show lower RMSE and still fail the coverage requirement. The audit measures agreement with
the supplied reference. Survey fitness also depends on the reference quality, coverage and intended use.

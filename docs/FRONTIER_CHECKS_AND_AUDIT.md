# Data checks, `audit`, `lint`, and HTML reports

These commands and checks need no source to compare an output with. They screen what a file says
about itself (its CRS, bounds, topology, STAC metadata) or what several files say together. They do
not verify how an output was derived; for that, declare its sources and goal (see
[project verification](PROJECT_VERIFICATION.md)).

## Default checks

A plain `terraproof check FILE` flags impossible coordinates in a geographic CRS and warns when the estimated bounds lie
entirely outside the CRS's area of use. A local or engineering CRS has no WGS 84 position, so this screen skips it.
A plain check of a Web Mercator vector gives a planar measurement warning with an estimated distortion
at its latitude. A declared `--metric-quantity` checks the delivered measurement on the ground.
Fields named `area_m2`, `area_ha` or `area_km2` on a polygon layer, and `length_m` or `length_km` on a line layer,
are compared with the geometry's geodesic measurement. A value agrees within 1% or within half a unit of its last
written decimal (`area_ha: 0.1` covers 0.05–0.15 ha). Without a declaration the check reports only a pass or a
mismatch; it stays silent on points, empty values or a CRS without a datum. CRS alone does not establish whether a
measurement was made or which units a buffer was meant to use.
Shapefiles with non-ASCII attributes and no non-empty `.cpg` warn about the encoding fallback.

Use a declared source to check a validity mask. Valid pixels default to value 1, and the check compares the CRS,
dimensions, transform and pixel-by-pixel support. A multi-band reference needs at least one finite, unmasked data
band at each valid pixel. An alpha band contributes to the dataset mask. A mask derived from a QA band (`--qa`)
rightly excludes valid data such as cloud, so it is not compared with the reference's data support.

```bash
terraproof check mask.tif --output-form validity-mask --reference-input image.tif
```

## Additional checks with declared bindings

These arguments add the checks below to `check` and to the MCP tool `run_checks` (same argument names, with
underscores). In a project file or contract, the argument is the binding.

| Check | Argument | Fails on |
|---|---|---|
| `crs.metric_operation` | `--operation` (`--metric-basis`) | A geographic or geocentric CRS, and Web Mercator (`EPSG:3857`): its metre units hide a scale of sec(latitude), so the evidence gives the distance and area error at the data's latitude. This grades the CRS the data is stored in, for a planar measurement (`--metric-basis planar`, the default). With `--metric-basis geodesic` the length or area is measured on the ellipsoid, which does not depend on the storage CRS: any CRS that defines an ellipsoid passes (geographic, projected, Web Mercator), one without warns, and the measured values themselves are not checked (`--metric-quantity` checks delivered values). |
| `crs.area_of_use` | `--check-area-of-use`, or `--aoi FILE` | Bounds collapsed at Null Island (0, 0), degree bounds outside [-180, 180] x [-90, 90], bounds wholly outside the CRS's declared area of use (with a hint when swapped latitude and longitude land inside it), or bounds that do not touch the AOI. With `--aoi`, a point layer in a geographic CRS also fails as swapped when at least 90 % of its coordinates fall inside the AOI box only with latitude and longitude exchanged and at most 50 % do as read (see [Swapped latitude and longitude](#swapped-latitude-and-longitude)). Bounds that only extend past the area of use warn. A vector layer also fails when any of its points or vertices, transformed to WGS 84, lies within 0.01 degrees of (0, 0), with the count and share in the evidence, unless the AOI contains (0, 0); the layer is read in chunks, and rasters keep the bounds rule. A transverse Mercator CRS (a UTM zone, a national grid) passes bounds up to 3 degrees of longitude past its area of use (inside its latitude range), with the overflow in the evidence, since national grids extend zones; past that margin the rule above applies. |
| `geometry.duplicates`, `geometry.overlaps` | `--topology` | Two topologically equal features (whatever their vertex order), and two polygons sharing a positive area. Shared edges pass; a layer without polygons gets no overlap check. |
| `raster.mass_conservation` | `--mass-source FILE`, repeated for several sources (`--mass-rtol`, default 0.01) | An extensive raster (counts, emissions, volume per cell) whose total differs from its source's: area-weighted over the output's valid cells on the same north-up CRS, the whole source total otherwise. With several sources (a monthly total from daily rasters), the expected total is the sum of their totals on any grid (`summed-sources-total`), each source's total in `source_totals`; a source that is not a single-band real-valued raster with a CRS and valid cells makes the check not-run and is named. In a contract or project file, `mass_source` is one path or a list; a list of one is that path. |
| `sar.orbit_consistency` | `--check-orbit`, `--orbit-direction`, `--relative-orbit` | STAC Items with different `sat:orbit_state` or `sat:relative_orbit`. `--orbit-direction ascending\|descending` requires every Item to have that direction instead, and `--relative-orbit N\|any` that relative orbit, or any; each also enables the check, and a declared value can judge a single Item. An Item that does not state what the rule needs is not-run. |
| `rs.baseline_consistency` | `--check-baseline`, `--baseline-rule` | Sentinel-2 STAC Items on both sides of processing baseline 04.00 (the `-0.1` BOA_ADD_OFFSET), read from `s2:processing_baseline` or the offsets of reflectance bands (scale `0.0001`; AOT and WVP at `0.001` are not read). Dates are never used: reprocessing gives old acquisitions new baselines. `--baseline-rule` is `same-side` (that rule, the default), `04.00-or-later` or `before-04.00` (every Item on that side by its stated `s2:processing_baseline`, or by its stored offset when it states none; the stored offsets must still agree); it also enables the check. |
| `geoai.spatial_leakage` | `--train-split FILE --test-split FILE` (`--leakage-buffer-m`) | A test feature that intersects a training feature or lies within the buffer, measured in metres (a local azimuthal equidistant projection unless the training CRS is projected in metres). With no buffer, tightly interleaved splits warn. |

```bash
python -m terraproof check parcels_3857.gpkg --operation area
python -m terraproof check stations.gpkg --check-area-of-use --aoi study_area.gpkg
python -m terraproof check test.gpkg --train-split train.gpkg --test-split test.gpkg --leakage-buffer-m 500
python -m terraproof check pop_100m.tif --mass-source pop_10m.tif
python -m terraproof check precip_2024-01.tif --mass-source precip_2024-01-01.tif --mass-source precip_2024-01-02.tif
python -m terraproof check s1_2024-01-10.json s1_2024-01-22.json --check-orbit
python -m terraproof check s1_*.json --orbit-direction descending --relative-orbit any
python -m terraproof check parcels_3857.gpkg --operation area --metric-basis geodesic
```

### Swapped latitude and longitude

Since GDAL 3 and PROJ 6, `EPSG:4326` follows the EPSG axis order, latitude first, and code that mixes the two
orders writes latitude as x. A swapped point usually still lands somewhere valid, so only a declared AOI can show it:

```bash
python -m terraproof check places.gpkg --aoi country.gpkg
```

`crs.area_of_use` reports shares as read and as swapped. With a valid AOI polygon, it uses the actual boundary
and also names a swap when all swapped points land inside and at least 40% of points as read land outside.
Without an AOI, the default check can name a likely swap when exchanging the axes makes an impossible latitude
valid. When both orders are geographically plausible, an independent location reference is needed.

**Measured once (Phase 18, [plan](plans/Terraproof_Phase18_PLAN.md)):** Natural Earth populated places of 40
seed-drawn countries, each checked against its own country polygon, as delivered and with x and y exchanged.

| Layer | Countries | Now | Before |
| --- | --- | --- | --- |
| Correct | 40 | 40 `pass`, no swap suspected | 40 `pass` |
| Swapped | 40 | 39 `fail` naming the swap; Egypt `pass` | 37 `fail` without naming the swap; 3 `pass` |

**Correction after the v0.16.0 audit:** The historical results above used bounding boxes. The Egypt regression
has 24 of 42 swapped points in the country polygon as delivered and all 42 inside with the axes corrected.
The polygon check detects the swap with `--aoi`. Its scope is geographic point layers.

### Undeclared fill values

This runs by default. A raster can hold fill cells (-9999, -32768, ±3.40282e+38 …) whose value was
never declared as nodata, or whose tag was lost on a later write. Every mean or zonal statistic then counts them as data.

```bash
python -m terraproof check dem.tif
```

For eligible gray or undefined bands, `raster.nodata_declared` screens unmasked pixels even when a signed or float
band has a nodata tag. An isolated conventional negative fill fails and shows its count and exact value.
An unsigned maximum such as 255 or 65535 may be a valid class or a saturated observation and is reported as ambiguous,
without a suggestion to mask it. For identified Sentinel-2 L2A or Landsat Collection 2 Level-2 integer science data,
DN 0 is fill. Identification uses a declared encoding or the matching uint16 scale and offset. If another nodata
value is already declared, the correction must preserve existing invalid cells.

An index check on matching integer bands with no verified calibration returns review-required. Supply the STAC Item
or the applicable scale and offset for those inputs to verify that the operation used physical reflectance.

**Conventional fill values:**
- the dtype's own extremes (never unsigned 0);
- ±3.40282e+38 and ±1.79769e+308 for floats;
- -999, -9999, -99999, -999999, -32767 and -32768, where the dtype holds them.

### Historical fill measurement

**Measured once (Phase 19, [plan](plans/Terraproof_Phase19_PLAN.md)):** windows of real files from 24 Planetary Computer
collections, each declaring a non-zero fill. The fill came from the file's own nodata tag. Each window was checked as
served, with the tag removed, and (where one exists) as a fill-free window with the tag removed.

| File | Files | v0.16.0 rule | Before Phase 19 |
| --- | --- | --- | --- |
| Fill, nodata declared | 18 | 18 `pass` | 18 `pass` |
| Fill-free, no nodata | 12 | 12 `warn`, none `fail` | 12 `warn` |
| Fill, tag removed, conventional value | 9 | 8 `fail` naming the value; 1 `warn` | 9 `warn` |
| Fill, tag removed, other value | 9 | 9 `warn` | 9 `warn` |

**Limits, measured:**
- **Fill close to the data:** NOAA OISST's -999 sits 180 below its data (-819 … 769), closer than the data's own range,
  and is not named. The registered bar was 90 % of conventional fills, and 8 of 9 is 88.9 %, so this check is shipped
  with that limit.
- **Fill values that are not on the list:** -1 (MRMS), 9999 (3DEP intensity), 15 (Chesapeake), 2147483648, the int32
  maximum in a uint32 band, and -3.4e+38 / -3.4028231e+38. These are the ArcGIS-style near-minimum float values.
- **Scope:** general fill inside the data range is not detected. Display colour, palette and alpha bands are skipped
  for conventional fill. The post-audit rule warns for isolated unsigned maxima unless independently identified
  product fill applies. The historical table includes the previously failed 255 case.
- **Time:** 0.96 s median per file, 3.0 s at most, CLI start-up included. A full 10980 × 10980 uint16 band takes about 3 s.

`inspect FILE --layer NAME` (MCP: `layer`) selects a layer of a GeoPackage; the report lists every
layer in `layers`. Vector layers are read in chunks.

## EUDR geolocation profile

```bash
terraproof check plots.geojson --profile eudr
```

The MCP equivalent uses `run_checks(paths=[...], profiles=["eudr"])`. The profile screens WGS 84 GeoJSON
for the EUDR Information System import, including coordinate bounds, open or invalid rings, holes, rounding
collisions, and the requirement to represent non-cattle plots over four hectares with a polygon. Point
`Area` is supplied in hectares. Missing area, or a feature none of whose coordinates has six decimal places, is sent
for review. Writers drop trailing zeros, so a single shorter coordinate is not a precision problem. A UTF-8
byte-order mark is accepted, and a ring closes on its horizontal position.
With `--aoi` (or `--check-area-of-use`), a file the screen does not fail is also checked by `crs.area_of_use`, so points whose latitude and longitude are swapped (or coordinates outside the AOI or at Null Island) are named without running the generic vector geometry checks that would flag valid mixed point-and-polygon EUDR files.
The profile only covers the geolocation file and does not assess supply-chain evidence or deforestation.
See the [Commission's import specification](https://acceptance.eudr.webcloud.ec.europa.eu/tracesnt/help/eudr-documentation/operator/geojson-description.html)
and [Article 2(28)](https://eur-lex.europa.eu/eli/reg/2023/1115/2026-09-18/eng).

## `audit`

```bash
python -m terraproof audit outputs/ --operation area --format html --out audit.html
```

`audit` finds rasters, vectors, STAC Items and Python scripts under the paths, in a fixed order, and
skips environments, caches and VCS folders. A plain `.json` file is taken only when it is a STAC Item
or named explicitly. Each dataset gets the checks that apply to it alone, with `crs.area_of_use`;
files are compared only when they say they belong together:

- two or more Sentinel-2 Items: `rs.baseline_consistency`;
- two or more Sentinel-1 or SAR Items: `sar.orbit_consistency`;
- vectors in one folder whose names differ only by `train` and `test`: `geoai.spatial_leakage`;
- Python scripts: the `lint` scan, reported as `lint.static_analysis` (`--no-lint` skips it).

An unreadable file fails `audit.discovery`; files past `--max-files` (default 200) are not-run. The
report is the usual evidence report, so it is never decision-grade: nothing was declared.

## `lint`

```bash
python -m terraproof lint scripts/ --format md
```

`lint` parses Python files and Jupyter notebooks (`.ipynb`) with `ast`; it never imports or runs
them. Its rules are heuristics on names and literals, so a finding is a line to review, and a clean
scan does not show a script is correct. Exit 0 clean, 2 warnings, 3 errors.

| Rule | Severity | Default | Flags |
|---|---|---|---|
| `TP001` | error | yes | `.area`, `.length`, `.buffer()` or `.distance()` on data set to EPSG:4326 or EPSG:3857 |
| `TP002` | error | yes | Bilinear, cubic, average or Lanczos resampling of data named as classes, QA or masks |
| `TP003` | warning | opt-in (`--include-rule TP003`) | Unexplained `set_crs(..., allow_override=True)` (removed from defaults after Phase 13: 4/4 flags were deliberate CRS label repairs; ignores repairs followed by `to_crs()` or bounds/±180 checks) |
| `TP004` | error | yes | `mean()` of data named as decibels |
| `TP005` | error | yes | A URL literal with a signature, token or key in its query, or with credentials |
| `TP006` | error | yes | Sentinel-2 BOA offset mismatch on an explicitly identified catalog (Earth Search v1 `sentinel-2-l2a` double offset, or Planetary Computer post-04.00 omitted offset); silent when catalog is ambiguous |
| `TP007` | error | yes | `mean()`/`sum()` on a Sentinel-2 reflectance band read in the same file/notebook without masking DN `0` / nodata |
| `TP008` | error | yes | An authority-order WGS 84 `Transformer.from_crs` passed as a Shapely x/y geometry callback without `always_xy=True` (names are tracked per file, not per function) |

See [Sentinel-2 checks and lint rules](SENTINEL2_CHECKS.md) for catalog examples and precision boundaries.

## HTML reports

`check`, `preflight` and `audit` take `--format html` (with `--lang en` or `--lang ar`). The file
is self-contained: it loads nothing from the network, and identical reports give identical bytes.
It shows the grade, the depth of what was checked (derivation checked against declared sources,
output-only checks, or action required), the coverage, a map of the WGS 84 bounds and leaked test
points the checks report, a filterable check table with each check's evidence, the hashed inputs
and tool versions. Arabic Markdown and HTML reports translate check messages and keep their numbers;
the JSON report keeps the full English message.

## Demo and CI

`python -m terraproof demo --out-dir terraproof-demo` writes a small synthetic workspace with one
mistake per file, audits it, and saves `audit_report.json`, `audit_en.html` and `audit_ar.html`.
Nothing is downloaded.

[`ci-audit-workflow.yml`](ci-audit-workflow.yml) is a GitHub Actions template that lints and audits
a repository on every pull request and uploads the HTML report.

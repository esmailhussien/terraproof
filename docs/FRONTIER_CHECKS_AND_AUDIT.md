# Opt-in screens, `audit`, `lint`, and HTML reports

These commands and checks need no source to compare an output with. They screen what a file says
about itself (its CRS, bounds, topology, STAC metadata) or what several files say together. They do
not verify how an output was derived; for that, declare its sources and goal (see
[project verification](PROJECT_VERIFICATION.md)).

## Opt-in checks

Each check runs only when its argument is given, on `check` and on the MCP tool `run_checks`
(same argument names, with underscores). In a project file or contract, the argument is the
binding.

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

`crs.area_of_use` then fails with the share of coordinates inside the AOI box as read and as swapped, and
`swapped_axes_suspected: true`. Without `--aoi` nothing changes.

**Measured once (Phase 18, [plan](plans/Terraproof_Phase18_PLAN.md)):** Natural Earth populated places of 40
seed-drawn countries, each checked against its own country polygon, as delivered and with x and y exchanged.

| Layer | Countries | Now | Before |
| --- | --- | --- | --- |
| Correct | 40 | 40 `pass`, no swap suspected | 40 `pass` |
| Swapped | 40 | 39 `fail` naming the swap; Egypt `pass` | 37 `fail` without naming the swap; 3 `pass` |

**Limit:** countries close to latitude = longitude (Egypt here: 61.9 % of its swapped places still fall inside its own
box) can pass. Points only, geographic CRSs only; lines, polygons, projected CRSs and rasters are not claimed.

### Undeclared fill values

This one runs by default, not opt-in. A raster can hold fill cells (-9999, -32768, ±3.40282e+38 …) whose value was
never declared as nodata, or whose tag was lost on a later write. Every mean or zonal statistic then counts them as data.

```bash
python -m terraproof check dem.tif
```

For each band with no nodata, `raster.nodata_declared` reads every cell. It fails when a conventional fill value lies
beyond all the band's other values by at least their range. The message names the band, the value, its count and share,
and the band mean with and without it (`undeclared_fill` in the evidence). Otherwise it still warns that nodata is
missing. Bands that declare nodata are not read.

**Conventional fill values:**
- the dtype's own extremes (never unsigned 0);
- ±3.40282e+38 and ±1.79769e+308 for floats;
- -999, -9999, -99999, -999999, -32767 and -32768, where the dtype holds them.

**Measured once (Phase 19, [plan](plans/Terraproof_Phase19_PLAN.md)):** windows of real files from 24 Planetary Computer
collections, each declaring a non-zero fill. The fill came from the file's own nodata tag. Each window was checked as
served, with the tag removed, and (where one exists) as a fill-free window with the tag removed.

| File | Files | Now | Before |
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
- **Not detected by design:** fill 0, fill inside the data range, an unsigned integer band of two values only (a 0/255 or 0/65535 mask), and colour (RGB), palette or alpha bands: only bands interpreted as gray or undefined are read. A band holding only a fill value, such as a constant 255, still fails.
- **Time:** 0.96 s median per file, 3.0 s at most, CLI start-up included. A full 10980 × 10980 uint16 band takes about 3 s.

`inspect FILE --layer NAME` (MCP: `layer`) selects a layer of a GeoPackage; the report lists every
layer in `layers`. Vector layers are read in chunks.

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

# EUDR Geolocation File Screening

Screen a GeoJSON geolocation file offline before uploading it to the EU Deforestation Regulation (EUDR) Information System.

## One-command check

```bash
pip install terraproof

# Screen the GeoJSON import rules (WGS 84, rings, holes, precision, >4 ha polygon rule, 25 MB limit)
terraproof check plots.geojson --profile eudr

# Also check coordinates against your country or sourcing-region AOI (catches swapped lat/lon and out-of-area plots)
terraproof check plots.geojson --profile eudr --aoi region_aoi.geojson

# Save a shareable HTML or Arabic Markdown report
terraproof check plots.geojson --profile eudr --aoi region_aoi.geojson --format html --out eudr_report.html
terraproof check plots.geojson --profile eudr --aoi region_aoi.geojson --format md --lang ar --out eudr_report_ar.md
```

Exit codes:

- `0` — Every check that ran passed (`decision-grade` under `--profile eudr`, or with `--aoi` when coordinates also pass `crs.area_of_use`).
- `2` — `review-required` (warning: e.g. missing point `Area`, or no coordinate in a feature carries six decimal places).
- `3` — `advisory-only` (failure: the file violates an import rule, has swapped axes, or falls outside the AOI).
- `1` — Usage or input error (missing file, unreadable path, invalid CLI arguments).

## What is checked

Terraproof reads the raw GeoJSON file as written (before GDAL or a GIS reader silently closes rings or alters precision):

- **Encoding and size:** UTF-8 (BOM accepted), `FeatureCollection` with at least one `Feature`, file size <= 25 MB.
- **Coordinate system:** RFC 7946 WGS 84 longitude/latitude only (legacy `crs` members on collection, feature, or geometry fail; coordinates must stay within `[-180, 180] x [-90, 90]`).
- **Geometry types:** `Point`, `MultiPoint`, `Polygon`, or `MultiPolygon`. Mixing points and polygons in one submission is accepted.
- **Polygons:** Exterior ring only (no interior holes), closed exactly on horizontal position (heights allowed), >= 4 positions, non-empty, valid, non-self-intersecting, and still valid with non-zero area after truncating coordinates to six decimal places.
- **Six-place precision:** Duplicate vertices created by truncation to six decimal places fail; a feature where no coordinate has six decimal places warns (dropped trailing zeros on individual coordinates are tolerated).
- **Non-cattle 4-hectare rule (`Area` in hectares):** Points with `Area > 4` fail; non-positive or non-numeric `Area` fails; missing `Area` on points warns (the importer defaults to 4 ha).
- **Property name casing:** Case mismatches for `ProducerName`, `ProductionPlace`, `ProducerCountry`, and `Area` fail; `ProducerCountry` must be a two-letter uppercase ISO code (`[A-Z]{2}`).
- **With `--aoi` (or `--check-area-of-use`):** When the geolocation screen does not fail, `crs.area_of_use` compares the submission against the AOI (and Null Island) to catch swapped latitude/longitude points or out-of-region plots, without triggering generic vector warnings on valid mixed point-and-polygon EUDR files.

## What is NOT checked

This profile screens **only** the geolocation GeoJSON file against the Commission's import specification:

- It does **not** verify deforestation-free status, legal compliance, supply-chain traceability, or due-diligence statements.
- It targets non-cattle plot geolocation (`Point` allowed up to 4 ha; `Polygon` required above 4 ha).
- Without `--aoi`, coordinates that are valid numbers inside `[-180, 180] x [-90, 90]` but swapped (for example `(7.12, -5.12)` instead of `(-5.12, 7.12)`) are not flagged; pass `--aoi` whenever you know the sourcing country or region.

## Use in CI or a project file

In `terraproof.toml`:

```toml
schema = "terraproof.project/1"

[[deliverables]]
name = "cocoa-plots-eudr"
outputs = ["submissions/plots.geojson"]
goals = ["eudr"]
aoi = "reference/cote_divoire_aoi.geojson"
```

Then run:

```bash
terraproof verify
```

## References

- [European Commission TRACES NT GeoJSON import description](https://acceptance.eudr.webcloud.ec.europa.eu/tracesnt/help/eudr-documentation/operator/geojson-description.html)
- [Regulation (EU) 2023/1115, Article 2(28)](https://eur-lex.europa.eu/eli/reg/2023/1115/2026-09-18/eng)
- [Frontier checks, audit, and lint reference](FRONTIER_CHECKS_AND_AUDIT.md)

# v0.16.0 audit corrections

## Evidence and intended use

The maintainer's 131 paired v0.15.0/v0.16.0 trials reported six remaining false passes, a stopped repository run, and new false alarms on valid unsigned extrema. This is the motivating audit, not a held-out corpus available in this checkout. The following release corrections are judged on targeted reproductions and the existing tests. Preserve the registered Phase 18 and 19 tables as historical results.

| User problem | Command and answer |
| --- | --- |
| Invalid geographic coordinates and unsafe metric measurements pass a plain check | `terraproof check layer` flags impossible degree bounds and flags planar measurement risk for Web Mercator. A field with an explicit metric unit, such as `area_m2`, can be compared to the actual geometry without flags. A valid degree CRS alone does not prove a distance was measured in degrees. |
| Egypt point locations survive a bounding-box test | `terraproof check points --aoi country` compares both orders to the polygon and reports a swap when all swapped points land inside and at least 40% of the delivered points lie outside. In the existing Phase 18 EGY case the polygon contains 42/42 correct and 24/42 swapped points. Preserve the existing bounding-box diagnosis and use this stronger contrast only with a valid polygon reference. Without an AOI, name swaps when there is independent evidence such as impossible latitudes rectified by swapping. |
| Unmasked fill and valid unsigned extrema are confused | `terraproof check raster` names isolated conventional negative fill even when the header declares a different value. Unsigned maxima without product evidence are a warning because saturation and category codes are valid. For identified Sentinel-2 L2A and Landsat C2 L2 integer science bands, unmasked DN 0 is fill. Never apply that rule to arbitrary rasters or decoded floating-point values. |
| NDVI on undocumented raw DNs gets a pass | `terraproof check ndvi --index-formula ndvi --red red --nir nir` warns when the pixel arithmetic agrees but one or more source integer bands have only identity scale/offset and no verified decode. Existing STAC-based calibration still decides known products. |
| A validity mask is inverted or has the wrong grid | `terraproof check mask --output-form validity-mask --reference-input image` checks both the grid and pixel-by-pixel source validity using the existing support comparison. A mask cannot be evaluated for alignment or polarity without a reference or a declared rule. |
| Non-ASCII Shapefile text has an ambiguous encoding | `terraproof check parcels.shp` warns on non-ASCII attribute text without a usable `.cpg` sidecar. The warning reports ambiguity and does not assume the original encoding. |
| EUDR plot GeoJSON can be rejected by the import system | `terraproof check plots.geojson --profile eudr` checks the submitted geolocation file against the Commission's GeoJSON import rules and the declared point-area requirement. This precheck covers geolocation, not origin, land use, deforestation or the due diligence decision. |
| Lint misses axis swaps when the transformer uses its authority order | `terraproof lint workflow.py` flags the composition of a WGS84 `Transformer.from_crs` without `always_xy` and its use as an XY geometry callback. Explicit authority-order scalar transforms remain valid. |
| The Python CLI does not identify its version | `terraproof --version` and `python -m terraproof --version` report the installed Python package version. |

## Sources and acceptance

- [GDAL Shapefile encoding](https://gdal.org/en/stable/drivers/vector/shapefile.html#encoding) describes the DBF fallback and its limitations.
- [Copernicus Sentinel-2 products](https://sentiwiki.copernicus.eu/web/s2-products) and [USGS Landsat collection fill and scale](https://www.usgs.gov/faqs/why-are-fill-values-and-scaling-factors-landsat-collection-2-level-2-products-different-those) identify DN 0 for their respective products.
- [Fiona #919](https://github.com/Toblerity/Fiona/issues/919) and [Django #31695](https://code.djangoproject.com/ticket/31695) document real axis-order failures. The Phase 18 plans and preserved Egypt material provide the local reproduction.
- [EUDR Information System GeoJSON specification](https://acceptance.eudr.webcloud.ec.europa.eu/tracesnt/help/eudr-documentation/operator/geojson-description.html#common-geojson-file-errors) documents unsupported geometry, open rings, holes, out-of-range coordinates, precision loss, and property errors. [Consolidated Regulation (EU) 2023/1115](https://eur-lex.europa.eu/eli/reg/2023/1115/2026-09-18/eng) Article 2(28) governs plot geolocation and the >4 ha polygon rule for non-cattle commodities. Point tests use the submitted `Area` property in hectares. A point with undisclosed area requires review of the area from independent records.
- Pass-path controls cover geodesic and projected data, valid raster maxima, real zeros in generic rasters, aligned masks, correctly ordered Egypt points, non-ASCII text with a code page, valid GeoJSON polygons and explicit XY transformers. Reject an issue only when the report has enough evidence. Make unknown inputs visible rather than inferring their origin or intent from filenames alone.
- Verify expected outcomes in the normal CLI and MCP entry points and run the router and repo validators. Reproduce the suite failure on the released commit if its environment can be identified. The release tag and published version are not modified by this work.

## Regression results on frozen material

- Phase 18, the same 40 scored countries. All 40 swapped layers are named, all 40 correct layers avoid failure,
  and the Egypt polygon comparison gives 24/42 inside as read versus 42/42 with the axes exchanged.
- Phase 19, the same 48 files. One verdict changes. `3dep-lidar-returns/B_undeclared` warns about its ambiguous
  unsigned 255 instead of declaring it fill. The other 47 statuses and named fill values match the historical run.
- The release-audit EUDR regression uses six constructed invalid inputs and a valid point/polygon control.
  These checks are distinct from the maintainer's 131 paired trials.

## Review of the existing reference-mask check

The audit reported validity masks that could mark unsupported pixels as valid. The correction above
kept multi-band reference images, including GeoTIFFs with an opacity band. The reference check still
counted an opaque alpha sample as finite data when every colour band held NaN. A two-by-two RGBA
reproduction passed the mask that marked that pixel valid and failed the mask that excluded it.
`terraproof check mask.tif --output-form validity-mask --reference-input image.tif` must require a
finite, unmasked data band at each supported pixel and respect the reference's dataset mask.

The Phase 12 replay also found that `wm-c1`, a correct area deliverable, acquired a review-required
grade. All 29,218 vertices lie inside the CRS's published extent. The corners of the projected
envelope extend outside it after transformation. Default `check` should warn about an area-of-use
mismatch when the estimated bounds are entirely outside. `--check-area-of-use` still reports
partially intersecting bounds.

An explicit ground-measurement check on a geodesic area stored in Web Mercator also reproduced an
unrelated default planar-use warning. `terraproof check` with a declared metric quantity checks
the delivered value or buffer. An explicit `--operation` continues to assess the CRS for future
measurement.

The index replay reproduced the historical false rejection of `s2d2-35` and the same outcome on all
40 correct Landsat outputs when their integer bands were supplied without calibration. Comparing
those outputs to raw-DN arithmetic only establishes agreement or disagreement with the headers.
`terraproof check` with `--index-formula ndvi` should require review if the unverified decode is the
only reason for a mismatch. A comparison against declared calibration and a demonstrated output
support error still fail when the corresponding rule is broken.

## Foundation regression replay

The replay used the existing cases, their cached inputs and their recorded labels. For Phases 7–10,
12 and the sealed Phase 13 data, the comparison is against a source export of the `v0.16.0` tag.
The original measurements and their acceptance bars remain historical records.

| Phase | Existing material | Replay result |
| --- | --- | --- |
| 7 | 88 cases across V0 and V0b | The declared verdicts match the tag. Four incorrect geometry outputs now fail even without a declaration. The three earlier false alarms in V0 stay recorded. |
| 8–10 | 157 cases across P3, Q0, S0 and S0b | Selected check outcomes and evidence grades match the tag in the declared, proposed and undeclared configurations. |
| 12 | 250 cases across T0–T3 | Target statuses, exit codes and grades match the tag after correcting `wm-c1`. T2 still omits the median limit in its historical runner. Supplying the case's recorded 0.3 m limit rejects `bathy-w2` with a +0.957 m median error. |
| 13 | 370 corpus entries, plus 89 sealed data outputs | All corpus entries run. The sealed replay changes seven uncalibrated arithmetic passes and the known wrong rejection of `s2d2-35` to review. Ambiguous Earth Search offsets still require evidence. |
| 15 | 25 determined Earth Search scenes | Both decode outcomes match the historical run. Fifteen correct/wrong pairs are decided, and ten remain not-run. |
| 16–17 | 40 Sentinel-2 and 40 Landsat scenes including the corrected historical artifacts | With the source calibration, all correct outputs pass and all wrong outputs fail. Without it, an arithmetic-only comparison of unverified integer inputs requires review. |
| 18–19 | 40 drawn countries plus the control, and 48 frozen rasters | All 41 swapped layers are named, with zero alarms on the correct layers. The existing unsigned-255 warning is the one change among the 48 raster results. |

Local automated tests cover routing, check dispatch, preflight, project planning and verification,
evidence and provenance, packaging, and recorded host workflows. The Phase 14 plan describes a future
live agent study. The replay uses local artifacts and the original measurement labels.

The final Windows test runs passed in both environments. With MCP, 2,455 tests passed and one
optional semantic-model test was skipped. Without MCP, 2,346 passed and 64 were skipped. All 33
deterministic evaluation tasks passed, with 26 wrong controls rejected only by the independent
oracle, as on the tag. The Node router passed 87 of 87 scenarios, the wheel and npm tarball passed
their package tests, and all 20 release smoke assertions passed over the real local entry points.
Nine additional CLI/MCP comparisons matched across report grades and exit codes for the mask,
area, uncalibrated index, EUDR and multi-deliverable project cases.

## Expanded verification audit

The audit reuses the Phase 11 mixed-unit declaration, the Phase 9/10 mask and summary paths, and the
declared per-feature measurement contract. The following probes reproduced failures in existing paths
before the corrections.

| Reproduction | Existing invocation and expected answer |
| --- | --- |
| The Phase 11 project fails a declaration that says a survey in feet uses metres, while its exported report says `decision-grade`. | `terraproof verify PROJECT --reports DIR` applies the same declaration failure to the exported evidence and terminal result. |
| A project JSON declaration with two `outputs` fields reports a ready plan for only the latter field. | `terraproof verify PROJECT --plan` rejects duplicate project fields before using the declaration. |
| A report destination names a checked deliverable, audited raster or preflight plan, or two deliverable names map to the same report filename. The old write can replace the data, plan or another report. | `verify --reports` and `check`, `audit` or `preflight` with `--out` reject an output collision before writing the evidence. |
| The valid code `0` in a checked mask is dropped by both the next-step proposal and the contract builder. Zero likewise matters for offsets and reference levels in existing checks. | `terraproof check MASK --output-form validity-mask --output-valid-value 0 --reference-input IMAGE` preserves the code through proposal and recheck. |
| A matching mask code is also marked nodata. The old summary accepted a mean of 5 instead of the expected 9. A second report accepted a zero sum when the recomputed total overflowed to infinity. | `terraproof check REPORT --profile summary-value --summary …` excludes masked cells and requires a finite comparison. |
| `metric-values` accepted a two-feature layer with one correct area and one missing area. | `terraproof check LAYER --profile metric-values --metric-quantity area --metric-property area_m2 --metric-unit m2` reports partial coverage and requires review. |
| Importing `terraproof.project` or `terraproof.evidence` first now fails after the EUDR integration adds a circular import. | Import the public helpers directly from a fresh Python process without importing the CLI first. |

The expanded replay reproduced the prior grades and verdicts on 495 existing cases across Phases
7–10 and 12. Five local CLI/stdio comparisons agreed on project conflicts, mask nodata in summaries,
overflowed totals, partially populated measurements, and the round trip of a zero-valued argument
through proposal and verification. Bundling the failed project report preserved its failure grade.

The full Windows suites passed with 2,467 tests and one optional skip in the MCP environment, and
2,358 tests and 64 skips in the core environment. Both exercised direct and hard-link destination
collisions. The 33 deterministic evaluation tasks, 87 router scenarios, Python and npm package
smokes, and 20 release assertions passed. The built wheel also passed a fresh-process import of
the project and evidence APIs before importing the CLI.

## Pre-release review of the corrections

An independent review of the uncommitted corrections compared them with a source export of `v0.16.0` and
reproduced the following. Each has a regression test in `tests/python/test_v016_audit.py`.

| Reproduction | Correction |
| --- | --- |
| A swapped-band or constant NDVI on raw integer bands warned instead of failing, because any mismatch on unverified integer sources was sent for review. | Review is required only when the output matches a published decode (Sentinel-2 L2A with and without the -0.1 offset, Landsat Collection 2 Level-2). Other mismatches fail as in `v0.16.0`. |
| A plain `check` of a Shapefile in a `LOCAL_CS` CRS with an `area_m2` field stopped with an error; once that was fixed, the default bounds screen failed it because the bounds do not transform to WGS 84. | A CRS without a geodetic datum is not measured, and the default bounds screen skips CRSs it cannot place. |
| Points with `area_m2`, or a layer whose area values were all empty, became advisory-only on a plain check. | Unrequested measurement checks run only on polygons (area) and lines (length) and report only a pass or a mismatch. |
| `area_ha: 0.1` for a 0.0963 ha parcel failed the 1% tolerance. | A value also agrees within half a unit of its last written decimal, as in the summary check. |
| A correct cloud mask (`--qa`) with `--reference-input` failed because it was held to the image's data support. | The reference's data support is compared only for masks not derived from a QA band. |
| An EUDR polygon written by a tool that drops trailing zeros warned for coarse precision; a UTF-8 byte-order mark or ring heights that differ at the closing position failed. | Precision is flagged only when no coordinate of a feature has six decimals; the BOM is accepted, and closure compares horizontal positions. |
| An explicit `--support-source` on rasters without a CRS returned not-run where `v0.16.0` compared them. | The CRS guard was removed; grids are compared as before. |

Known limit, not changed: `TP008` tracks transformer names per file rather than per function, so a reused name
in another function can be flagged or missed.

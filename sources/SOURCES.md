# Curated Sources & Attribution Registry

This file tracks upstream repositories, specifications, and references evaluated during the curation of AgentLayer (now being refocused as Terraproof; see the removals in `## Removed in 0.2.0` below).

---

## Sources

### Scientific workflow core: native Landsat surface temperature

New implementation authored for Terraproof under MIT; no upstream processing code is vendored. The experimental local workflow uses the existing checks and evidence formats. Product interpretation references:

- [USGS Landsat Collection 2 Surface Temperature](https://www.usgs.gov/landsat-missions/landsat-collection-2-surface-temperature): existing retrieval and temperature conversion, not a new atmospheric-correction method.
- [USGS Landsat Collection 2 Quality Assessment Bands](https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands): QA_PIXEL flag meanings and ST_QA interpretation. Quality exclusions remain an explicitly reviewed user policy.
- [USGS Landsat 8–9 Collection 2 Level-2 Data Format Control Book, version 7](https://d9-wret.s3.us-west-2.amazonaws.com/assets/palladium/production/s3fs-public/media/files/LSDS-1328_Landsat8-9_OLI-TIRS-C2-L2_DFCB-v7.pdf): MTL asset field names, native data types, fill and ST_QA scaling.
- [USGS missing Surface Temperature data](https://www.usgs.gov/faqs/why-does-my-landsat-collection-2-surface-temperature-product-have-missing-data): missing upstream emissivity can leave missing ST; the route does not fill it invisibly.

Reviewed 2026-11-03. These references support the adapter's product semantics, not a guarantee of absolute physical accuracy. See [Scientific workflows](../docs/SCIENTIFIC_WORKFLOWS.md).

Real-scene engineering validation on 2026-11-03 used native USGS Landsat 9 product `LC09_L2SP_175042_20230731_20230802_02_T1` (MTL TXT, ST_B10, QA_PIXEL, ST_QA), acquired 2023-07-31 near Luxor, Egypt. Attribution: USGS Landsat Collection 2 Level-2 Surface Temperature; Microsoft Planetary Computer provided the catalog and public distribution. Original metadata, bytes and source URLs are retained externally; no raster data are vendored in this repository. The derived map is attributed to that USGS product. See the [experiment record](../docs/SCIENTIFIC_WORKFLOW_REAL_SCENE_2026-11-03.md), [catalog item](https://planetarycomputer.microsoft.com/api/stac/v1/collections/landsat-c2-l2/items/LC09_L2SP_175042_20230731_02_T1), [Planetary Computer documentation](https://planetarycomputer.microsoft.com/docs/) and [official SDK access implementation](https://github.com/microsoft/planetary-computer-sdk-for-python). Anonymous access tokens are transient and not part of retained evidence.

The additional 2026-11-03 boundary batch used USGS Landsat 8 product `LC08_L2SP_199023_20230715_20230724_02_T1`, acquired 2023-07-15, intersecting the Netherlands AOI. The same four original asset types, USGS attribution and public Planetary Computer distribution apply; 127,455,522 bytes are retained outside the repository. Dataset citation: Earth Resources Observation and Science (EROS) Center (2020), Landsat 8-9 OLI/TIRS Level-2, Collection 2, U.S. Geological Survey, [doi:10.5066/P9OGBGM6](https://doi.org/10.5066/P9OGBGM6). The [boundary review](../docs/SCIENTIFIC_WORKFLOW_BOUNDARY_REVIEW_2026-11-03.md) also consulted [USGS Collection 2 known issues](https://www.usgs.gov/landsat-missions/landsat-collection-2-known-issues) for emissivity/blockiness limitations; no claim is made that Terraproof corrected those upstream issues.

The experimental [source-selection extension](../docs/SCIENTIFIC_SOURCE_RECOVERY.md) is authored for Terraproof under MIT; it vendors no SDK processing code. Its one-provider public metadata and transient container-token access flow follows the [Planetary Computer STAC documentation](https://planetarycomputer.microsoft.com/docs/quickstarts/reading-stac/) and [official SDK SAS implementation](https://github.com/microsoft/planetary-computer-sdk-for-python/blob/main/planetary_computer/sas.py), reviewed 2026-11-03. STAC footprints/cloud percentages are proposals, not independent thermal or AOI-quality validation.

The [source-recovery demonstration](../docs/SCIENTIFIC_SOURCE_RECOVERY_RESULT_2026-11-03.md) acquired USGS Landsat 8 product `LC08_L2SP_198024_20230708_20230718_02_T1` (2023-07-08, Netherlands AOI), native MTL TXT/ST_B10/QA_PIXEL/ST_QA, 120,640,169 bytes, from the same public distribution. Original assets/hashes remain external; no raster data are vendored. Attribution: USGS Landsat Collection 2 Level-2, EROS Center dataset [doi:10.5066/P9OGBGM6](https://doi.org/10.5066/P9OGBGM6); Microsoft Planetary Computer catalog/access service. It is a different acquisition from the earlier July 15 scene, not a correction of that observation.

The reviewer-driven [acquisition/uncertainty correction](../docs/SCIENTIFIC_ACQUISITION_UNCERTAINTY.md) reuses those original assets. It distinguishes QA_PIXEL bit-0 nonfill support from raster bounds, following the [USGS QA band definitions](https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands) and native DFCB v7 cited above (QA fill and signed ST_QA hundredths of kelvin). No new raster sources or upstream processing code are introduced. Diagnostic cutoffs are explicit caller choices, not USGS recommendations or accuracy guarantees.

### Existing source registry

| Source | Area | Status |
|---|---|---|
| Agent Skills specification | Skill format | Research |
| Terraproof Native | CRS/units, vector quality, raster processing, satellite preprocessing, spectral indices | Authored for Terraproof by Geova, MIT; no upstream source: [crs-and-units](../skills/crs-and-units/SKILL.md), [vector-quality](../skills/vector-quality/SKILL.md), [raster-processing](../skills/raster-processing/SKILL.md), [satellite-preprocessing](../skills/satellite-preprocessing/SKILL.md), [spectral-indices](../skills/spectral-indices/SKILL.md). Primary references are documented in each skill; no upstream material is vendored. |
| Terraproof Native (Phase 4) | Time series and change, SAR basics, accuracy assessment, STAC and cloud access | Authored for Terraproof by Geova, MIT; no upstream source: [time-series-and-change](../skills/time-series-and-change/SKILL.md), [sar-basics](../skills/sar-basics/SKILL.md), [accuracy-assessment](../skills/accuracy-assessment/SKILL.md), [stac-and-cloud-access](../skills/stac-and-cloud-access/SKILL.md). Primary references (ESA Sentinel-1 documentation, STAC specifications, GDAL and library documentation, peer-reviewed methods papers) are cited in each skill's `## Sources`; no upstream material is vendored. |
| [obra/superpowers](https://github.com/obra/superpowers) | Planning, debugging, verification | Imported (`systematic-debugging`, `verification` (upstream name `verification-before-completion`), `brainstorming`, `writing-plans`) |
| [arjunprabhulal/agent-skills](https://github.com/arjunprabhulal/agent-skills) | Quality Assurance, Testing, TDD | Imported then removed in 0.2.0 (off-scope): `unit-testing`, `integration-testing`, `browser-testing`, `test-driven-development` |
| [vercel-labs/open-agents](https://github.com/vercel-labs/open-agents) | Frontend Design & UI Quality | Imported then removed in 0.2.0 (off-scope): `frontend-design` |
| [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills) | React & Next.js Performance | Imported then removed in 0.2.0 (off-scope): `react-best-practices` |
| [mblode/agent-skills](https://github.com/mblode/agent-skills) | Codebase Architecture & Wayfinding | Imported then removed in 0.2.0 (off-scope): `codebase-architecture` |
| [supabase/agent-skills](https://github.com/supabase/agent-skills) | Database, Postgres, Supabase Platform | Imported then removed in 0.2.0 (off-scope): `supabase`, `supabase-postgres-best-practices` |
| [github/awesome-copilot](https://github.com/github/awesome-copilot) | Codebase Security Review & Vulnerability Audit | Imported then removed in 0.2.0 (off-scope): `security-review` |
| [isaaccorley/geospatial-skills](https://github.com/isaaccorley/geospatial-skills) | GIS, GDAL, GeoParquet, GeoZarr, MapLibre | Imported (`gdal`, `geoparquet-validation`, `geozarr`, `geospatial-frontend`) |
| [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) | Geospatial, Data Science, Statistics, Viz, Graphs | Imported (`geopandas`, `geomaster`, `statistical-analysis`, `scientific-visualization`, `networkx`); `exploratory-data-analysis` imported then removed in 0.2.0 (off-scope) |
| [timescale/pg-aiguide](https://github.com/timescale/pg-aiguide) | Spatial Database Design (PostGIS) | Imported (`design-postgis-tables`) |
| [jaakla/open-gis](https://github.com/jaakla/open-gis) | Open GIS Reference Stack | Rejected — license (no upstream license declared) |
| [JPeetz/agent-skills](https://github.com/JPeetz/agent-skills) | General Data Analysis | Rejected — overlap (K-Dense EDA/statistics/viz provide modular coverage) |
| [public-apis/public-apis](https://github.com/public-apis/public-apis) | Public & Free API Catalog Index | Research catalog reference for `api-discovery` (removed in 0.2.0) |
| AgentLayer Native | Public APIs & Open Data Orchestration | Created (`geospatial-data-discovery`); `api-discovery` and `api-integration` created, then removed in 0.2.0 (off-scope) |
| [vercel/ai](https://github.com/vercel/ai) | AI SDK (Chat, streaming, structured output, agents, tools, RAG) | Imported then removed in 0.2.0 (off-scope): `ai-sdk` |
| [openai/skills](https://github.com/openai/skills) | OpenAI Developer Docs & Codex manual | Research reference — not imported due to runtime/MCP tool coupling |
| [openai/plugins](https://github.com/openai/plugins) | Cloudflare Agents SDK & Integrations | Research reference — evaluated for agentic patterns |

---

## Imported Material Details

### systematic-debugging

- **Source Repository:** `https://github.com/obra/superpowers`
- **Upstream Path:** `skills/systematic-debugging/`
- **License:** MIT (see [third_party/superpowers/LICENSE](../third_party/superpowers/LICENSE))
- **Imported Commit SHA:** `b36e0829c6d0140e93cfef2ca599b1b07d4a7797`
- **Import Date:** 2026-08-24
- **Local AgentLayer Paths:**
  - Production Skill: [skills/systematic-debugging/](../skills/systematic-debugging/) (`SKILL.md`, `condition-based-waiting.md`, `condition-based-waiting-example.ts`, `defense-in-depth.md`, `find-polluter.sh`, `root-cause-tracing.md`, `UPSTREAM.md`)
  - Test Scenarios: [tests/upstream/superpowers/systematic-debugging/](../tests/upstream/superpowers/systematic-debugging/) (`test-academic.md`, `test-pressure-1.md`, `test-pressure-2.md`, `test-pressure-3.md`, `README.md`)
  - License/Notice: [third_party/superpowers/](../third_party/superpowers/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:**
  - Implementation files: Unchanged (faithful vendoring).
  - Test files: Updated skill reference path to AgentLayer directory structure (`skills/systematic-debugging`).

### verification (upstream: verification-before-completion)

- **Source Repository:** `https://github.com/obra/superpowers`
- **Upstream Path:** `skills/verification-before-completion/`
- **License:** MIT (see [third_party/superpowers/LICENSE](../third_party/superpowers/LICENSE))
- **Imported Commit SHA:** `b36e0829c6d0140e93cfef2ca599b1b07d4a7797`
- **Import Date:** 2026-08-24
- **Local AgentLayer Paths:**
  - Production Skill: [skills/verification/](../skills/verification/) (`SKILL.md`, `UPSTREAM.md`)
  - License/Notice: [third_party/superpowers/](../third_party/superpowers/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:**
  - Implementation file: Byte-for-byte faithful vendoring at import. In 0.2.0 only the frontmatter `name` was changed from `verification-before-completion` to `verification` so it matches the directory name; the rest of the file is unchanged.

### brainstorming

- **Source Repository:** `https://github.com/obra/superpowers`
- **Upstream Path:** `skills/brainstorming/`
- **License:** MIT (see [third_party/superpowers/LICENSE](../third_party/superpowers/LICENSE))
- **Imported Commit SHA:** `b36e0829c6d0140e93cfef2ca599b1b07d4a7797`
- **Import Date:** 2026-08-24
- **Local AgentLayer Paths:**
  - Production Skill: [skills/brainstorming/](../skills/brainstorming/) (`SKILL.md`, `visual-companion.md`, `spec-document-reviewer-prompt.md`, `scripts/`, `UPSTREAM.md`)
  - Test Suites: [tests/upstream/superpowers/brainstorming/](../tests/upstream/superpowers/brainstorming/) (`brainstorm-server/`, `README.md`)
  - License/Notice: [third_party/superpowers/](../third_party/superpowers/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:**
  - Implementation files: Unchanged (faithful vendoring).
  - Test files: Unchanged (vendored from upstream `tests/brainstorm-server/`).

### writing-plans

- **Source Repository:** `https://github.com/obra/superpowers`
- **Upstream Path:** `skills/writing-plans/`
- **License:** MIT (see [third_party/superpowers/LICENSE](../third_party/superpowers/LICENSE))
- **Imported Commit SHA:** `b36e0829c6d0140e93cfef2ca599b1b07d4a7797`
- **Import Date:** 2026-08-24
- **Local AgentLayer Paths:**
  - Production Skill: [skills/writing-plans/](../skills/writing-plans/) (`SKILL.md`, `plan-document-reviewer-prompt.md`, `UPSTREAM.md`)
  - License/Notice: [third_party/superpowers/](../third_party/superpowers/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:**
  - Implementation files: Unchanged (faithful vendoring).

### gdal

- **Source Repository:** `https://github.com/isaaccorley/geospatial-skills`
- **Upstream Path:** `skills/gdal/`
- **License:** Apache-2.0 (see [third_party/isaaccorley-geospatial-skills/LICENSE](../third_party/isaaccorley-geospatial-skills/LICENSE))
- **Imported Commit SHA:** `a203446cb997cd1dbf054918b1021a6040b69824`
- **Import Date:** 2026-08-25
- **Local AgentLayer Paths:**
  - Production Skill: [skills/gdal/](../skills/gdal/) (`SKILL.md`, `references/`, `UPSTREAM.md`)
  - License/Notice: [third_party/isaaccorley-geospatial-skills/](../third_party/isaaccorley-geospatial-skills/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### geoparquet-validation

- **Source Repository:** `https://github.com/isaaccorley/geospatial-skills`
- **Upstream Path:** `skills/geoparquet-validation/`
- **License:** Apache-2.0 (see [third_party/isaaccorley-geospatial-skills/LICENSE](../third_party/isaaccorley-geospatial-skills/LICENSE))
- **Imported Commit SHA:** `a203446cb997cd1dbf054918b1021a6040b69824`
- **Import Date:** 2026-08-25
- **Local AgentLayer Paths:**
  - Production Skill: [skills/geoparquet-validation/](../skills/geoparquet-validation/) (`SKILL.md`, `references/`, `UPSTREAM.md`)
  - License/Notice: [third_party/isaaccorley-geospatial-skills/](../third_party/isaaccorley-geospatial-skills/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### geozarr

- **Source Repository:** `https://github.com/isaaccorley/geospatial-skills`
- **Upstream Path:** `skills/geozarr/`
- **License:** Apache-2.0 (see [third_party/isaaccorley-geospatial-skills/LICENSE](../third_party/isaaccorley-geospatial-skills/LICENSE))
- **Imported Commit SHA:** `a203446cb997cd1dbf054918b1021a6040b69824`
- **Import Date:** 2026-08-25
- **Local AgentLayer Paths:**
  - Production Skill: [skills/geozarr/](../skills/geozarr/) (`SKILL.md`, `UPSTREAM.md`)
  - License/Notice: [third_party/isaaccorley-geospatial-skills/](../third_party/isaaccorley-geospatial-skills/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### geospatial-frontend

- **Source Repository:** `https://github.com/isaaccorley/geospatial-skills`
- **Upstream Path:** `skills/geospatial-frontend/`
- **License:** Apache-2.0 (see [third_party/isaaccorley-geospatial-skills/LICENSE](../third_party/isaaccorley-geospatial-skills/LICENSE))
- **Imported Commit SHA:** `a203446cb997cd1dbf054918b1021a6040b69824`
- **Import Date:** 2026-08-25
- **Local AgentLayer Paths:**
  - Production Skill: [skills/geospatial-frontend/](../skills/geospatial-frontend/) (`SKILL.md`, `references/`, `UPSTREAM.md`)
  - License/Notice: [third_party/isaaccorley-geospatial-skills/](../third_party/isaaccorley-geospatial-skills/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### geopandas

- **Source Repository:** `https://github.com/K-Dense-AI/scientific-agent-skills`
- **Upstream Path:** `skills/geopandas/`
- **License:** MIT (see [third_party/kdense-scientific-agent-skills/LICENSE](../third_party/kdense-scientific-agent-skills/LICENSE))
- **Imported Commit SHA:** `390f5146bf3c1877cf15636a3dd7b775e4f0f185`
- **Import Date:** 2026-08-25
- **Local AgentLayer Paths:**
  - Production Skill: [skills/geopandas/](../skills/geopandas/) (`SKILL.md`, `UPSTREAM.md`)
  - Upstream Evals: [tests/upstream/kdense-scientific-agent-skills/geopandas/](../tests/upstream/kdense-scientific-agent-skills/geopandas/)
  - License/Notice: [third_party/kdense-scientific-agent-skills/](../third_party/kdense-scientific-agent-skills/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### geomaster

- **Source Repository:** `https://github.com/K-Dense-AI/scientific-agent-skills`
- **Upstream Path:** `skills/geomaster/`
- **License:** MIT (see [third_party/kdense-scientific-agent-skills/LICENSE](../third_party/kdense-scientific-agent-skills/LICENSE))
- **Imported Commit SHA:** `390f5146bf3c1877cf15636a3dd7b775e4f0f185`
- **Import Date:** 2026-08-25
- **Local AgentLayer Paths:**
  - Production Skill: [skills/geomaster/](../skills/geomaster/) (`SKILL.md`, `UPSTREAM.md`)
  - License/Notice: [third_party/kdense-scientific-agent-skills/](../third_party/kdense-scientific-agent-skills/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:** Modified locally (2026-10-24): the `SKILL.md` "Terrain Analysis" snippet and `references/code-examples.md` example 68 are corrected to use real pixel spacing and vertical units (see [skills/geomaster/UPSTREAM.md](../skills/geomaster/UPSTREAM.md)). Everything else is unchanged from upstream.

### design-postgis-tables

- **Source Repository:** `https://github.com/timescale/pg-aiguide`
- **Upstream Path:** `skills/design-postgis-tables/`
- **License:** Apache-2.0 (see [third_party/timescale-pg-aiguide/LICENSE](../third_party/timescale-pg-aiguide/LICENSE))
- **Imported Commit SHA:** `b4f11a45907af3abda0f79e784aff9a6d5eef468`
- **Import Date:** 2026-08-25
- **Local AgentLayer Paths:**
  - Production Skill: [skills/design-postgis-tables/](../skills/design-postgis-tables/) (`SKILL.md`, `UPSTREAM.md`)
  - License/Notice: [third_party/timescale-pg-aiguide/](../third_party/timescale-pg-aiguide/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### statistical-analysis

- **Source Repository:** `https://github.com/K-Dense-AI/scientific-agent-skills`
- **Upstream Path:** `skills/statistical-analysis/`
- **License:** MIT (see [third_party/kdense-scientific-agent-skills/LICENSE](../third_party/kdense-scientific-agent-skills/LICENSE))
- **Imported Commit SHA:** `390f5146bf3c1877cf15636a3dd7b775e4f0f185`
- **Import Date:** 2026-08-25
- **Local AgentLayer Paths:**
  - Production Skill: [skills/statistical-analysis/](../skills/statistical-analysis/) (`SKILL.md`, `references/`, `scripts/`, `UPSTREAM.md`)
  - Upstream Evals: [tests/upstream/kdense-scientific-agent-skills/statistical-analysis/](../tests/upstream/kdense-scientific-agent-skills/statistical-analysis/)
  - License/Notice: [third_party/kdense-scientific-agent-skills/](../third_party/kdense-scientific-agent-skills/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### scientific-visualization

- **Source Repository:** `https://github.com/K-Dense-AI/scientific-agent-skills`
- **Upstream Path:** `skills/scientific-visualization/`
- **License:** MIT (see [third_party/kdense-scientific-agent-skills/LICENSE](../third_party/kdense-scientific-agent-skills/LICENSE))
- **Imported Commit SHA:** `390f5146bf3c1877cf15636a3dd7b775e4f0f185`
- **Import Date:** 2026-08-25
- **Local AgentLayer Paths:**
  - Production Skill: [skills/scientific-visualization/](../skills/scientific-visualization/) (`SKILL.md`, `assets/`, `references/`, `scripts/`, `UPSTREAM.md`)
  - Upstream Evals: [tests/upstream/kdense-scientific-agent-skills/scientific-visualization/](../tests/upstream/kdense-scientific-agent-skills/scientific-visualization/)
  - License/Notice: [third_party/kdense-scientific-agent-skills/](../third_party/kdense-scientific-agent-skills/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### networkx

- **Source Repository:** `https://github.com/K-Dense-AI/scientific-agent-skills`
- **Upstream Path:** `skills/networkx/`
- **License:** 3-clause BSD (see [third_party/kdense-scientific-agent-skills/LICENSE](../third_party/kdense-scientific-agent-skills/LICENSE))
- **Imported Commit SHA:** `390f5146bf3c1877cf15636a3dd7b775e4f0f185`
- **Import Date:** 2026-08-25
- **Local AgentLayer Paths:**
  - Production Skill: [skills/networkx/](../skills/networkx/) (`SKILL.md`, `references/`, `UPSTREAM.md`)
  - License/Notice: [third_party/kdense-scientific-agent-skills/](../third_party/kdense-scientific-agent-skills/) (`LICENSE`, `NOTICE.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### geospatial-data-discovery (AgentLayer Native)

- **Author:** AgentLayer Team
- **License:** MIT
- **Local AgentLayer Path:** [skills/geospatial-data-discovery/](../skills/geospatial-data-discovery/) (`SKILL.md`, `UPSTREAM.md`)
- **References:** OGC STAC/COG, OpenStreetMap (ODbL), Overture Maps, Copernicus Open Access

### time-series-and-change, sar-basics, accuracy-assessment, stac-and-cloud-access (Terraproof Native, Phase 4)

- **Author:** Geova (Terraproof)
- **License:** MIT (see [LICENSE](../LICENSE))
- **Local Paths:** [skills/time-series-and-change/](../skills/time-series-and-change/), [skills/sar-basics/](../skills/sar-basics/), [skills/accuracy-assessment/](../skills/accuracy-assessment/), [skills/stac-and-cloud-access/](../skills/stac-and-cloud-access/) (each `SKILL.md`, `references/`, `UPSTREAM.md`); benchmark specs in [evals/tasks/](../evals/tasks/)
- **Upstream:** none; no third-party text or code copied.
- **Primary references:** ESA SentiWiki Sentinel-1 pages and ESA-EOPG-CSCOP-TN-0002 (radiometric calibration); STAC Item, Item Search, Query/Filter and extension specifications; GDAL, rasterio, pystac-client, odc-stac, stackstac, xarray and Planetary Computer SDK documentation/source; Olofsson et al. 2014 and 2013, Stehman 2014, Stehman & Czaplewski 1998, Stehman & Foody 2019, FAO 2016; Verbesselt et al. 2010, Zhu & Woodcock 2014, Kennedy et al. 2010, Zhu 2017, Singh 1989; Small 2011, Lee 1980; ASF HyP3 RTC product guide. The `mapaccuracy` R package (by H. Costa) was consulted only to cross-check formulas; none of its code is included.
- **Internal review, 2026-10-23:** Olofsson et al. (2014), sections 2.1.3 and 4.3–4.4, support the systematic-sample variance caveat; the ASF guide supports the factor of ten between a plain log-power ratio and a dB difference. The NDVI example now counts only finite pairs with defined per-date NDVI. Corrections and CLI examples were authored locally; no upstream text or code was copied.

---

> [!IMPORTANT]
> Material must not be copied into AgentLayer until its license and attribution requirements have been reviewed.

---

## Removed in 0.2.0

In 0.2.0 the project was refocused as Terraproof and these off-scope skills were removed from `skills/`, together with their `third_party/` license folders and `tests/upstream/` fixtures. The entries below are kept as plain text for attribution. Local paths and `third_party/` references are no longer links because those files are no longer in the working tree. The `LICENSE` and `NOTICE.md` files and the imported material remain in git history at commit `69b395a24e2428c3b6226f5382a02a365ce9f9e0`.

### unit-testing

- **Source Repository:** `https://github.com/arjunprabhulal/agent-skills`
- **Upstream Path:** `skills/qa/unit-testing/`
- **License:** MIT — Copyright (c) 2026 Arjun Prabhulal (`third_party/arjunprabhulal-agent-skills/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `42dd24080fce6d731d00e2a1134f398c3da4171b`
- **Import Date:** 2026-08-24
- **Former Local Paths:** `skills/unit-testing/` (`SKILL.md`, `UPSTREAM.md`); upstream evals `tests/upstream/arjunprabhulal-agent-skills/unit-testing/`
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### integration-testing

- **Source Repository:** `https://github.com/arjunprabhulal/agent-skills`
- **Upstream Path:** `skills/qa/integration-testing/`
- **License:** MIT — Copyright (c) 2026 Arjun Prabhulal (`third_party/arjunprabhulal-agent-skills/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `42dd24080fce6d731d00e2a1134f398c3da4171b`
- **Import Date:** 2026-08-24
- **Former Local Paths:** `skills/integration-testing/` (`SKILL.md`, `UPSTREAM.md`); upstream evals `tests/upstream/arjunprabhulal-agent-skills/integration-testing/`
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### browser-testing

- **Source Repository:** `https://github.com/arjunprabhulal/agent-skills`
- **Upstream Path:** `skills/qa/browser-testing/`
- **License:** MIT — Copyright (c) 2026 Arjun Prabhulal (`third_party/arjunprabhulal-agent-skills/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `42dd24080fce6d731d00e2a1134f398c3da4171b`
- **Import Date:** 2026-08-24
- **Former Local Paths:** `skills/browser-testing/` (`SKILL.md`, `UPSTREAM.md`); upstream evals `tests/upstream/arjunprabhulal-agent-skills/browser-testing/`
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### test-driven-development

- **Source Repository:** `https://github.com/arjunprabhulal/agent-skills`
- **Upstream Path:** `skills/qa/test-driven-development/`
- **License:** MIT — Copyright (c) 2026 Arjun Prabhulal (`third_party/arjunprabhulal-agent-skills/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `42dd24080fce6d731d00e2a1134f398c3da4171b`
- **Import Date:** 2026-08-24
- **Former Local Paths:** `skills/test-driven-development/` (`SKILL.md`, `UPSTREAM.md`); upstream evals `tests/upstream/arjunprabhulal-agent-skills/test-driven-development/`
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### frontend-design

- **Source Repository:** `https://github.com/vercel-labs/open-agents`
- **Upstream Path:** `.agents/skills/frontend-design/`
- **License:** MIT — Copyright (c) 2026 Vercel, Inc. (`third_party/vercel-open-agents/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `cf865e94de7729751c747171785b6ce57e7b178c`
- **Import Date:** 2026-08-24
- **Former Local Paths:** `skills/frontend-design/` (`SKILL.md`, `UPSTREAM.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### react-best-practices

- **Source Repository:** `https://github.com/vercel-labs/agent-skills`
- **Upstream Path:** `skills/react-best-practices/`
- **License:** MIT — Copyright (c) 2026 Vercel, Inc. (`third_party/vercel-agent-skills/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `dd089a8c752c966dee8bf0f27cb625ba193ffd9e`
- **Import Date:** 2026-08-24
- **Former Local Paths:** `skills/react-best-practices/` (`SKILL.md`, `AGENTS.md`, `metadata.json`, `README.md`, `rules/`, `UPSTREAM.md`); upstream evals `tests/upstream/vercel/react-best-practices/`
- **Modification Status:** Unchanged (faithful vendoring).

### codebase-architecture

- **Source Repository:** `https://github.com/mblode/agent-skills`
- **Upstream Path:** `skills/codebase-architecture/`
- **License:** MIT — Copyright (c) 2026 Matthew Blode (`third_party/mblode-agent-skills/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `e97a3b383f5944f90d41eb92b24b4fb3b917a7f9`
- **Import Date:** 2026-08-24
- **Former Local Paths:** `skills/codebase-architecture/` (`SKILL.md`, `references/`, `UPSTREAM.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### supabase

- **Source Repository:** `https://github.com/supabase/agent-skills`
- **Upstream Path:** `skills/supabase/`
- **License:** MIT — Copyright (c) 2026 Supabase (`third_party/supabase-agent-skills/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `8331f910845103c08d51f6ca1d86ebb7d1f745e3`
- **Import Date:** 2026-08-24
- **Former Local Paths:** `skills/supabase/` (`SKILL.md`, `CHANGELOG.md`, `assets/`, `references/`, `UPSTREAM.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### supabase-postgres-best-practices

- **Source Repository:** `https://github.com/supabase/agent-skills`
- **Upstream Path:** `skills/supabase-postgres-best-practices/`
- **License:** MIT — Copyright (c) 2026 Supabase (`third_party/supabase-agent-skills/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `8331f910845103c08d51f6ca1d86ebb7d1f745e3`
- **Import Date:** 2026-08-24
- **Former Local Paths:** `skills/supabase-postgres-best-practices/` (`SKILL.md`, `CHANGELOG.md`, `references/`, `UPSTREAM.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### security-review

- **Source Repository:** `https://github.com/github/awesome-copilot`
- **Upstream Path:** `skills/security-review/`
- **License:** MIT — Copyright GitHub, Inc. (`third_party/github-awesome-copilot/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `8e03e6abebad103ad0b27fe66d8ec368264a7a22`
- **Import Date:** 2026-08-24
- **Former Local Paths:** `skills/security-review/` (`SKILL.md`, `references/`, `UPSTREAM.md`)
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### exploratory-data-analysis

- **Source Repository:** `https://github.com/K-Dense-AI/scientific-agent-skills`
- **Upstream Path:** `skills/exploratory-data-analysis/`
- **License:** MIT (see the K-Dense LICENSE, which is still kept at `third_party/kdense-scientific-agent-skills/LICENSE`)
- **Imported Commit SHA:** `390f5146bf3c1877cf15636a3dd7b775e4f0f185`
- **Import Date:** 2026-08-25
- **Former Local Paths:** `skills/exploratory-data-analysis/` (`SKILL.md`, `references/`, `scripts/`, `UPSTREAM.md`); upstream evals `tests/upstream/kdense-scientific-agent-skills/exploratory-data-analysis/`
- **Modification Status:** Unchanged (byte-for-byte faithful vendoring).

### api-discovery (AgentLayer Native, removed)

- **Author:** AgentLayer Team
- **License:** MIT
- **Former Local Path:** `skills/api-discovery/` (`SKILL.md`, `references/source-catalogs.md`, `UPSTREAM.md`)
- **References:** `public-apis/public-apis`, `public-api-lists/public-api-lists` (both MIT)

### api-integration (AgentLayer Native, removed)

- **Author:** AgentLayer Team
- **License:** MIT
- **Former Local Path:** `skills/api-integration/` (`SKILL.md`, `references/integration-patterns.md`, `UPSTREAM.md`)
- **References:** RFC 9110 HTTP Semantics, IETF RateLimit Headers, OpenAPI 3.1

### ai-sdk

- **Source Repository:** `https://github.com/vercel/ai`
- **Upstream Path:** `skills/use-ai-sdk/SKILL.md`
- **License:** Apache-2.0 — Copyright (c) 2023 Vercel, Inc. (`third_party/vercel-ai/LICENSE`, `NOTICE.md`)
- **Imported Commit SHA:** `d354a4260d930759d9a45e5bcde260c13825a42a`
- **Import Date:** 2026-08-26
- **Former Local Paths:** `skills/ai-sdk/` (`SKILL.md`, `UPSTREAM.md`)
- **Modification Status:** Faithful vendoring of the official Vercel AI SDK skill.


## Native raster source-contract references

The `terrain.slope_formula` and `raster.source_identity` implementations are
original Terraproof/Geova code under this repository's MIT license. No upstream
implementation or prose is vendored. Technical references for reader semantics
and COG scope are the [Rasterio nodata-mask documentation](https://rasterio.readthedocs.io/en/stable/topics/masks.html)
and [GDAL COG driver documentation](https://gdal.org/en/stable/drivers/raster/cog.html).
The [versioned contract guide](https://github.com/esmailhussien/terraproof/blob/v0.7.3/docs/RASTER_CONTRACTS.md) describes the implemented
mathematics, tolerances, validity policy and limits.

## Exhaustive processing checks

The full calibration/QA checks (`src/terraproof/checks/processing_full.py`) and the offline
checker scorecard (`tests/checker_scorecard.py`) are original Terraproof/Geova MIT code. No
external implementation is vendored. Raster validity follows the
[Rasterio mask API](https://rasterio.readthedocs.io/en/stable/topics/masks.html).

## Verification contracts and runtime admission

Verification contracts, structured diagnostics, unsigned evidence bundles and the
study runtime-admission helper are original Terraproof/Geova code under this
repository's MIT license. No external implementation or data is vendored.
Existing product skills, sources and third-party attribution remain included in
candidate wheels. Evidence bundles are local integrity records, not signatures
or scientific certification.

---

## Real-data held-out verification cases (Phase 8 and Phase 9)

The bundles `evals/verification-heldout-real/` (Phase 8) and
`evals/verification-heldout-q0/` (Phase 9) fetch the following public sources
with fixed URLs (no account, API key, requester-pays bucket or expiring signed
URL) into local, git-ignored caches; binaries are never committed. The SHA-256
of every fetched file is recorded in each bundle's cache manifest.

### Sentinel-2 L2A (Copernicus, via Earth Search)

- **Data (Phase 8 and Phase 9, distribution `sentinel-2-l2a`):** scene
  `S2B_32TMS_20250831_0_L2A` (MGRS tile 32TMS, 2025-08-31, Bernese Oberland,
  Switzerland), served as COGs by element84's Earth Search STAC API v1
  (`https://earth-search.aws.element84.com/v1`) with companion tileinfo JSON
  and granule metadata XML.
- **Data (Phase 9 only, distribution `sentinel-2-c1-l2a`):** scene
  `S2B_T32TMS_20230928T102123_L2A` (same MGRS tile, 2023-09-28, Collection 1
  reprocessing), served as COGs from element84's
  `e84-earth-search-sentinel-data` bucket with `tileInfo.json` and
  `product_metadata.xml` sidecars.
- **Licence:** ESA Copernicus Sentinel data, free of charge under the ESA
  Sentinel use conditions.
- **Required attribution:** *"Contains modified Copernicus Sentinel data
  2025"* (Sentinel-2 scenes; the c1 scene contains modified Copernicus
  Sentinel data 2023).

### Copernicus DEM GLO-30

- **Data:** small windows of tiles `N28 E084` (Nepal) and `N78 E016`
  (Svalbard), 30 m elevation rasters (EPSG:4326), from the public
  Copernicus DEM S3 bucket on AWS Open Data
  (`copernicus-dem-30m.s3.amazonaws.com`).
- **Licence:** Copernicus Digital Elevation Model — © DLR 2025, made available
  by ESA/DLR for the Copernicus programme for free use with attribution.
- **Required attribution:** *"Contains Copernicus DEM data"*/*"© DLR"*.

### USGS 3DEP 1/3 arc-second

- **Data:** windows of tiles `n31w091` (Mississippi delta) and `n22w159`
  (Kauai) with their FGDC metadata sidecars, from the public USGS
  (`prd-tnm.s3.amazonaws.com`) staged elevation products (resolution 13).
- **Licence:** public domain — the sidecar itself states *"All 3DEP products
  are public domain."*

### Natural Earth 110m admin-0 countries

- **Data:** `ne_110m_admin_0_countries.geojson` pinned at tag v5.1.2 of
  `https://github.com/nvkelso/natural-earth-vector` (published via GitHub raw).
- **Licence:** public domain (no restrictions, no attribution required).

---

## Real-data held-out verification cases (Phase 8)

The bundle `evals/verification-heldout-real/` fetches the following public
sources with fixed URLs (no account, API key, requester-pays bucket or expiring
signed URL) into a local, git-ignored cache; binaries are never committed. The
SHA-256 of every fetched file is recorded in the bundle's cache manifest.

### Sentinel-2 L2A (Copernicus, via Earth Search)

- **Data:** single scene `S2B_32TMS_20250831_0_L2A` (MGRS tile 32TMS, acquired
  2025-08-31, Bernese Oberland, Switzerland), served as stage-1 COGs by
  element84's Earth Search STAC API v1
  (`https://earth-search.aws.element84.com/v1`) with companion tileinfo JSON
  and granule metadata XML.
- **Licence:** ESA Copernicus Sentinel data, free of charge under the ESA
  Sentinel use conditions.
- **Required attribution:** *"Contains modified Copernicus Sentinel data
  2025."*

### Copernicus DEM GLO-30

- **Data:** small windows of tiles `N28 E084` (Nepal) and `N78 E016`
  (Svalbard), 30 m elevation rasters (EPSG:4326), from the public
  Copernicus DEM S3 bucket on AWS Open Data
  (`copernicus-dem-30m.s3.amazonaws.com`).
- **Licence:** Copernicus Digital Elevation Model — © DLR 2025, made available
  by ESA/DLR for the Copernicus programme for free use with attribution.
- **Required attribution:** *"Contains Copernicus DEM data"*/*"© DLR"*.

### USGS 3DEP 1/3 arc-second

- **Data:** windows of tiles `n31w091` (Mississippi delta) and `n22w159`
  (Kauai) with their FGDC metadata sidecars, from the public USGS
  (`prd-tnm.s3.amazonaws.com`) staged elevation products (resolution 13).
- **Licence:** public domain — the sidecar itself states *"All 3DEP products
  are public domain."*

### Natural Earth 110m admin-0 countries

- **Data:** `ne_110m_admin_0_countries.geojson` pinned at tag v5.1.2 of
  `https://github.com/nvkelso/natural-earth-vector` (published via GitHub raw).
- **Licence:** public domain (no restrictions, no attribution required).

---

## Phase 10 (verification-heldout-s0) data sources

- **Sentinel-2 L2A** — scene `S2B_32TMS_20250831_0_L2A` (Earth Search
  `sentinel-2-l2a` COGs with SCL classification layer), same ESA licence and
  attribution as above: *"Contains modified Copernicus Sentinel data 2025"*.
- **Copernicus DEM GLO-30** — tiles N28 E084, N46 E008 and N78 E016 from the
  public AWS Open Data bucket; © DLR, attribution *"Contains Copernicus DEM
  data"*.
- **USGS 3DEP 1/3 arc-second** — tiles `n31w091` and `n22w159` with FGDC
  sidecars; public domain (sidecar statement).
- **Natural Earth 110m admin-0 countries** — GeoJSON at tag v5.1.2; public
  domain.
- **Landsat Collection 2 Level-2 QA_PIXEL** was **not** used: its COGs live
  in the requester-pays `usgs-landsat` bucket (403 without credentials), and
  no credential-free mirror was found; the bundle stays on Sentinel-2 as the
  brief allows.

## Phase 10 S0b (verification-heldout-s0b) data sources

- **Sentinel-2 L2A** - scene `S2C_33WXT_20250915_0_L2A` (MGRS tile 33WXT,
  acquired 2025-09-15, Tromso area, lat ~69-70 N; Earth Search
  `sentinel-2-l2a` COGs with SCL classification layer), ESA Copernicus
  Sentinel data; attribution *"Contains modified Copernicus Sentinel data
  2025."*
- **Copernicus DEM GLO-30** - tiles N69 E019 (Lyngen, Norway) and N46 E007
  (Matterhorn/Zermatt region) from the public AWS Open Data bucket; © DLR,
  attribution *"Contains Copernicus DEM data"*.
- **USGS 3DEP 1/3 arc-second** - tile `n33w118` (Los Angeles coast) with its
  FGDC sidecar; public domain (sidecar statement).
- **Natural Earth 110m admin-0 countries** - GeoJSON at tag v5.1.2; public
  domain.

## Phase 12 T0 (verification-heldout-t0) data sources

The bundle `evals/verification-heldout-t0/` fetches the following public
sources with fixed URLs (no account, API key, requester-pays bucket or
expiring signed URL) into a local cache outside the repository; binaries are
never committed. The SHA-256 of every fetched file is pinned in `fetch.py` and
recorded in the cache manifest.

- **NOAA NOS hydrographic surveys (NCEI)** - GEODAS digital soundings of
  surveys H12100 (Virginia inner shelf), H12047 (approaches to Honolulu),
  H11952 (Point Conception, California) and H10950 (northern Clarence Strait,
  Alaska), plus the HYD93 header page of H10950, from
  `data.ngdc.noaa.gov/platforms/ocean/nos/coast/`. Licence: US Government work,
  public domain. Attribution (requested citation): *"NOAA National Centers for
  Environmental Information, NOS Hydrographic Survey Data."*
- **NOAA CO-OPS tidal datums** - datums and station records of stations
  8632200 (Kiptopeke, VA) and 9412110 (Port San Luis, CA) from the CO-OPS
  metadata API (`api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/`). Licence:
  US Government work, public domain; attribution *"NOAA/NOS/CO-OPS"*.
- **US Census Bureau cartographic boundary file** - `cb_2023_us_county_5m.zip`
  (counties, 1:5,000,000) with its ISO metadata, from `www2.census.gov`.
  Licence: US Government work, public domain; attribution *"Source: U.S.
  Census Bureau, 2023 Cartographic Boundary Files"*.
- **Natural Earth 10m populated places (simple) and 10m rivers and lake
  centerlines** - GeoJSON pinned at tag v5.1.2 of
  `https://github.com/nvkelso/natural-earth-vector`. Licence: public domain (no
  attribution required; *"Made with Natural Earth"* given as courtesy).
- **WorldPop 2020 1 km unconstrained population counts** - Rwanda, Burundi and
  Eswatini (`*_ppp_2020_1km_Aggregated.tif`) from `data.worldpop.org`.
  Licence: CC BY 4.0. Required attribution: *"WorldPop (www.worldpop.org -
  School of Geography and Environmental Science, University of Southampton;
  Department of Geography and Geosciences, University of Louisville; Departement
  de Geographie, Universite de Namur) and Center for International Earth Science
  Information Network (CIESIN), Columbia University (2018). Global
  High Resolution Population Denominators Project - Funded by The Bill and
  Melinda Gates Foundation (OPP1134076). https://dx.doi.org/10.5258/SOTON/WP00671"*.
- **Copernicus DEM GLO-30** - 300 x 300 pixel windows of tiles N64 W022
  (Reykjavik), N55 E012 (Copenhagen), N42 E001 (Andorra) and N61 E008
  (Jotunheimen) from the AWS Open Data bucket `copernicus-dem-30m`. Licence:
  Copernicus DEM licence (free use with attribution). Required attribution:
  *"(c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018
  provided under COPERNICUS by the European Union and ESA; all rights
  reserved."*
- **Sentinel-1 GRD STAC items (Earth Search)** - 36 items over Lake Balaton
  (June-July 2025) and Dhaka (March-May 2025) from element84's Earth Search
  STAC API v1, collection `sentinel-1-grd` (item JSON only; the pixel assets are
  requester-pays and are not fetched). Licence: Copernicus Sentinel data terms
  (Sentinel Data Legal Notice), free of charge. Required attribution:
  *"Contains modified Copernicus Sentinel data 2025."*
- **Sentinel-2 L2A (Earth Search)** - 20 STAC items and 100 x 100 pixel B04
  windows (plus one B08 window) over the Donana marshes (MGRS 29SQB, 2021-2023)
  and Lake Naivasha (MGRS 36MZE, 2021-2024), from collections `sentinel-2-l2a`
  and `sentinel-2-c1-l2a` (public `sentinel-cogs` and
  `e84-earth-search-sentinel-data` buckets). Licence: Copernicus Sentinel data
  terms, free of charge. Required attribution: *"Contains modified Copernicus
  Sentinel data 2021-2024."*
- **Not used:** WorldPop Malawi (its server refuses HTTP range requests and
  the whole file exceeds the window limit) and NCEI's ISO survey metadata
  records (HTTP 403 for automated clients).

## Phase 12 T1 (verification-heldout-t1) data sources

All fetched by `evals/verification-heldout-t1/fetch.py` from fixed public URLs (no account,
key, requester-pays bucket or signed URL); no raster binary is committed.

- **NOAA NCEI NOS hydrographic surveys** - GEODAS CSV soundings and HYD93 headers for surveys
  H10420, H10450, H10520, H10580, H10610, H10640, H10670, H10700, H10760, H10790, H10870 and
  H10880 (`data.ngdc.noaa.gov/platforms/ocean/nos/coast/`), plus the GEODAS HYD93 format
  specification (`www.ngdc.noaa.gov/mgg/dat/geodas/docs/hyd93.htm`). Licence: U.S. Government
  work, public domain. Attribution (requested): *"NOAA National Centers for Environmental
  Information, NOS Hydrographic Survey Data."*
- **NOAA CO-OPS tidal datums** - station 9455760 Nikiski, AK, datums and station record from
  the CO-OPS Metadata API (`api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations/`).
  Licence: U.S. Government work, public domain. Attribution (requested): *"NOAA Center for
  Operational Oceanographic Products and Services."*
- **Copernicus DEM GLO-30** - windows of tiles N47 E013 (Dachstein), N43 E041 and N43 E042
  (western Caucasus, across 42 E), S33 W070 (Aconcagua), N35 E138 (Mount Fuji) and N61 W150
  (Chugach Mountains) from the public AWS Open Data bucket
  (`copernicus-dem-30m.s3.amazonaws.com`). Licence: free use with attribution under the
  Copernicus DEM licence; *"© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018
  provided under COPERNICUS by the European Union and ESA; all rights reserved."*
  Attribution: *"Contains Copernicus DEM data"*.
- **Sentinel-2 L2A** - Earth Search v1 (`earth-search.aws.element84.com/v1`) STAC items and B04/B08
  COG windows of MGRS tiles 50HLK (Perth, Dec 2021 - Feb 2022, collections `sentinel-2-l2a` and
  `sentinel-2-c1-l2a`), 19HCC (Santiago, Dec 2021 - Feb 2022) and 34TFS (Cluj-Napoca, Jan 2022),
  COGs from the public `sentinel-cogs` and `e84-earth-search-sentinel-data` buckets. Licence:
  Copernicus Sentinel data terms (free, full and open); attribution *"Contains modified
  Copernicus Sentinel data 2021-2022."* STAC metadata by Element 84 (Earth Search).
- **Sentinel-1 GRD** - Earth Search v1 `sentinel-1-grd` STAC items only (the GRD assets are
  requester-pays and were not fetched) over the Dead Sea (June-July 2025), the Po delta
  (April 2025) and the Mekong delta at Can Tho (September 2021 and April 2025). Licence:
  Copernicus Sentinel data terms; attribution *"Contains modified Copernicus Sentinel data
  2021-2025."*
- **WorldPop 2020 population counts** - unconstrained 100 m `ppp` rasters for São Tomé and
  Príncipe (STP) and Comoros (COM) (`data.worldpop.org/GIS/Population/Global_2000_2020/2020/`),
  downloaded whole and cut to island windows, with the WorldPop REST metadata
  (`hub.worldpop.org/rest/data/pop/wpgp?iso3=...`) and licence text
  (`hub.worldpop.org/data/licence.txt`). Licence: Creative Commons Attribution 4.0
  International. Attribution: *"WorldPop (www.worldpop.org - School of Geography and
  Environmental Science, University of Southampton; Department of Geography and Geosciences,
  University of Louisville; Departement de Geographie, Universite de Namur) and Center for
  International Earth Science Information Network (CIESIN), Columbia University (2018). Global
  High Resolution Population Denominators Project - Funded by The Bill and Melinda Gates
  Foundation (OPP1134076)."* DOI 10.5258/SOTON/WP00645 (STP and COM entries as served).
- **CHIRPS v2.0** - daily and monthly COG windows for southern Malawi (March 2023) and central
  Kerala (July 2023), and the README (`data.chc.ucsb.edu/products/CHIRPS/v2.0/`). Licence:
  public domain - the CHC data page states that copyright and related rights have been waived
  and *"CHIRPS data is in the public domain as registered with Creative Commons."* Citation
  (requested): Funk, C. et al. (2015), *The climate hazards infrared precipitation with
  stations*, Scientific Data 2, 150066.
- **Natural Earth v5.1.2** - `ne_50m_admin_1_states_provinces`, `ne_10m_lakes`,
  `ne_10m_airports` and `ne_10m_ports` GeoJSON pinned at tag v5.1.2 of
  `https://github.com/nvkelso/natural-earth-vector`. Licence: public domain (no attribution
  required); *"Made with Natural Earth."*

## Phase 12 T2 (verification-heldout-t2) data sources

All fetched by `evals/verification-heldout-t2/fetch.py` from fixed public URLs (no account, key,
requester-pays bucket or signed URL); no raster binary is committed.

- **NOAA NCEI NOS hydrographic surveys** - GEODAS CSV soundings of surveys H11269 (Rosario Strait,
  WA), H11417 (St. Simons Sound approaches, GA), H11565 (southwest Puerto Rico), H11639 (central San
  Francisco Bay, CA), H11750 (Strait of Juan de Fuca off Port Angeles, WA), H11861 (Charleston
  Harbor, SC) and H11972 (off Shelter Cove, CA), the HYD93 header page of H11269
  (`data.ngdc.noaa.gov/platforms/ocean/nos/coast/H10001-H12000/`) and the GEODAS HYD93 format
  specification (`www.ngdc.noaa.gov/mgg/dat/geodas/docs/hyd93.htm`). Licence: U.S. Government work,
  public domain. Attribution (requested): *"NOAA National Centers for Environmental Information, NOS
  Hydrographic Survey Data."*
- **NOAA CO-OPS tidal datums** - station 8665530 Charleston, Cooper River Entrance, SC: datums and
  station record from the CO-OPS Metadata API
  (`api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations/8665530`). Licence: U.S. Government
  work, public domain. Attribution (requested): *"NOAA Center for Operational Oceanographic Products
  and Services."*
- **U.S. Census Bureau** - 2023 cartographic boundary census tracts of Montana and Maine
  (`cb_2023_30_tract_500k.zip`, `cb_2023_23_tract_500k.zip`, `www2.census.gov/geo/tiger/GENZ2023/shp/`)
  and 2023 TIGER/Line roads of Gallatin County, MT and Aroostook County, ME
  (`tl_2023_30031_roads.zip`, `tl_2023_23003_roads.zip`, `www2.census.gov/geo/tiger/TIGER2023/ROADS/`),
  each with its ISO metadata inside the zip. Licence: U.S. Government work, public domain.
  Attribution: *"Source: U.S. Census Bureau, 2023 Cartographic Boundary Files and 2023 TIGER/Line
  Shapefiles."*
- **WorldPop 2020 1 km unconstrained population counts** - Lesotho (LSO), Bhutan (BTN) and The
  Gambia (GMB) `*_ppp_2020_1km_Aggregated.tif`
  (`data.worldpop.org/GIS/Population/Global_2000_2020_1km/2020/`), with the WorldPop REST metadata
  (`hub.worldpop.org/rest/data/pop/wpic1km?iso3=...`). Licence: Creative Commons Attribution 4.0
  International. Attribution: *"WorldPop (www.worldpop.org - School of Geography and Environmental
  Science, University of Southampton; Department of Geography and Geosciences, University of
  Louisville; Departement de Geographie, Universite de Namur) and Center for International Earth
  Science Information Network (CIESIN), Columbia University (2018). Global High Resolution
  Population Denominators Project - Funded by The Bill and Melinda Gates Foundation (OPP1134076)."*
  DOI 10.5258/SOTON/WP00670 (as served for these entries).
- **Copernicus DEM GLO-30** - 300 x 300 pixel windows of tiles N45 W110 (Beartooth Plateau, MT),
  N39 W107 (Elk Mountains, CO) and S02 W079 (Chimborazo, Ecuador) from the public AWS Open Data
  bucket (`copernicus-dem-30m.s3.amazonaws.com`). Licence: free use with attribution under the
  Copernicus DEM licence; *"© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018
  provided under COPERNICUS by the European Union and ESA; all rights reserved."*
- **Sentinel-2 L2A** - Earth Search v1 (`earth-search.aws.element84.com/v1`) STAC items and
  100 x 100 pixel B04 windows (one B08 window) of MGRS tiles 12TVR (Bozeman, MT), 55HFB (Canberra)
  and 19LDC (Lake Titicaca near Puno), December 2021 - February 2022, collections `sentinel-2-l2a`
  and `sentinel-2-c1-l2a` (COGs in the public `sentinel-cogs` and `e84-earth-search-sentinel-data`
  buckets). Licence: Copernicus Sentinel data terms (free, full and open); attribution *"Contains
  modified Copernicus Sentinel data 2021-2022."* STAC metadata by Element 84 (Earth Search).
- **Sentinel-1 GRD** - Earth Search v1 `sentinel-1-grd` STAC items only (the GRD assets are
  requester-pays and were not fetched) over the Camargue (Rhône delta), the Danube delta and the
  Albufera de Valencia, July-August 2025. Licence: Copernicus Sentinel data terms; attribution
  *"Contains modified Copernicus Sentinel data 2025."*

## Phase 12 T3 (verification-heldout-t3) data sources

All fetched by `evals/verification-heldout-t3/fetch.py` from fixed public URLs (no account,
key, requester-pays bucket or signed URL); no raster binary is committed. Reviewed 2026-11-30.

- **NOAA NCEI NOS hydrographic surveys** - GEODAS CSV soundings of surveys H11018, H11190,
  H11548, H11605, H11827, H12024, H12025 and H12216 (Puget Sound, Washington), the HYD93 header
  of H11190 (`data.ngdc.noaa.gov/platforms/ocean/nos/coast/`) and the GEODAS HYD93 format
  specification (`www.ngdc.noaa.gov/mgg/dat/geodas/docs/hyd93.htm`). Licence: U.S. Government
  work, public domain. Attribution (requested): *"NOAA National Centers for Environmental
  Information, NOS Hydrographic Survey Data."*
- **NOAA CO-OPS tidal datums** - station 9447130 Seattle, WA, metric datums and station record
  from the CO-OPS Metadata API (`api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations/`).
  Licence: U.S. Government work, public domain. Attribution (requested): *"NOAA Center for
  Operational Oceanographic Products and Services."*
- **Copernicus DEM GLO-30** - windows (at most 288 x 288 pixels) of tiles N37 E014 (Etna),
  N27 E086 (Everest), S04 E037 (Kilimanjaro), S44 E170 (Aoraki / Mount Cook), N19 W157 and
  N19 W156 (Keahole Point, Hawai'i) and each tile's metadata XML, from the public AWS Open Data
  bucket (`copernicus-dem-30m.s3.amazonaws.com`). Licence: free use with attribution under the
  Copernicus DEM licence; *"(c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH
  2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved."*
  Attribution: *"Contains Copernicus DEM data"*.
- **WorldPop 2020 unconstrained population counts (ppp, 3 arc-second)** - Andorra, Barbados,
  Malta, Singapore, Liechtenstein and Aruba (`data.worldpop.org/GIS/Population/Global_2000_2020/2020/`).
  Licence: Creative Commons Attribution 4.0 International. Citation: *WorldPop
  (www.worldpop.org - School of Geography and Environmental Science, University of Southampton;
  Department of Geography and Geosciences, University of Louisville; Departement de Geographie,
  Universite de Namur) and Center for International Earth Science Information Network (CIESIN),
  Columbia University (2018). Global High Resolution Population Denominators Project - Funded
  by The Bill and Melinda Gates Foundation (OPP1134076).
  https://dx.doi.org/10.5258/SOTON/WP00645*
- **US Census Bureau cartographic boundary files** - `cb_2023_us_county_20m`,
  `cb_2023_41_tract_500k` and `cb_2019_41_tract_500k` (`www2.census.gov/geo/tiger/`). Licence:
  U.S. Government work, public domain. Attribution (requested): *"Source: U.S. Census Bureau,
  Cartographic Boundary Files."*
- **Natural Earth v5.1.2** - `ne_10m_rivers_lake_centerlines` and
  `ne_10m_populated_places_simple` GeoJSON pinned at tag v5.1.2 of
  `https://github.com/nvkelso/natural-earth-vector`. Licence: public domain (no attribution
  required); *"Made with Natural Earth."*
- **Sentinel-1 GRD STAC items** - 28 Earth Search v1 (`earth-search.aws.element84.com/v1`)
  `sentinel-1-grd` items of May-June 2025 over the Volga delta, Lake Geneva, the Sundarbans and
  the Okavango delta (metadata only; no SAR pixels are fetched).
- **Sentinel-2 L2A STAC items and COG windows** - 28 Earth Search v1 items of MGRS tiles 33UXP
  (Vienna), 18TWL (New York) and 54SUE (Tokyo), October 2021 - March 2022, from collections
  `sentinel-2-l2a` and `sentinel-2-c1-l2a`, with 64 x 64 windows of their B08 (nir) COGs and
  200 x 200 B04/B08 windows of one Collection 1 scene (`sentinel-cogs` and
  `e84-earth-search-sentinel-data` public buckets).
  Sentinel data licence: free and open under the Legal Notice on the use of Copernicus Sentinel
  Data and Service Information. Attribution: *"Contains modified Copernicus Sentinel data
  2021-2025."* STAC metadata and COG conversion by Element 84 (Earth Search).

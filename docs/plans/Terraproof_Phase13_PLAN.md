# Terraproof Phase 13 plan: does Terraproof find real errors in real public work?

> Status: **measured once (2026-11-30): precision met for data (78 %) but not for code (0 %); value not met (2.5 % of datasets, 0 % of code). Promote nothing (§8).** Nothing selected, nothing run. It follows [Phase 12](Terraproof_Phase12_PLAN.md) and release 0.13.0.

## 1. Why

Every measurement so far used cases whose mistakes were made on purpose. They show Terraproof catches those mistakes and rarely certifies a wrong output. They do not show that the mistakes occur in practice, or that Terraproof's flags on other people's work are worth reading. Without that, neither claim — "it helps AI agents" or "it finds errors in geospatial work" — can be promoted honestly. This phase measures it on work nobody built for us.

**The question:** in public geospatial projects and datasets, how often does Terraproof flag something, how often is a flag a real error, and how often does a real error change a result?

## 2. Two strata

| Stratum | Material | What Terraproof runs | Error families in scope |
| --- | --- | --- | --- |
| **C: code** | Public Python files and notebooks that process geospatial data | `terraproof lint` (static only, never executes the code) | TP001 metric operation in EPSG:4326 or 3857; TP002 continuous resampling of a categorical or QA layer; TP003 `set_crs(allow_override=True)` used as a reprojection; TP004 arithmetic mean of SAR dB values |
| **D: data** | Public released vector and raster datasets | `terraproof check` with `--check-area-of-use`, `--topology` and the default checks (CRS, nodata, value ranges, geometry validity) | wrong or missing CRS, data outside its CRS area of use or at (0, 0), duplicate or overlapping features where a layer must tile, invalid geometry, undeclared or inconsistent nodata |

| **S2: Sentinel-2 code** | Public Python files and notebooks that read Sentinel-2 L1C or L2A data | `terraproof lint`, as for C | TP002 on SCL or QA bands, TP001 on S2-derived areas, plus the Sentinel-2 families below, reviewed for every project |

**Sentinel-2 families.** Sentinel-2 is the most used optical source and its mistakes are well known. In every S2 project the reviewer looks for each of these, whether or not Terraproof flags anything. Terraproof's static `lint` covers only some of them today, so this stratum measures how often each occurs in real code (prevalence) as well as what Terraproof catches:
- reflectance not decoded (raw DN used as reflectance) or decoded twice;
- the processing-baseline 04.00 offset (−1000 DN, `BOA_ADD_OFFSET`) ignored for scenes acquired from 25 January 2022, or applied to earlier scenes;
- SCL classes used wrongly: clouds, shadows or no-data kept as valid, or a valid class rejected;
- SCL or another categorical band resampled with a continuous method (TP002);
- no-data (DN 0) included in statistics or indices;
- an index computed in integer arithmetic, or bands of different resolutions combined without resampling.

**Out of scope:** TP005 (credentials or signed links in code). Finding secrets in other people's repositories means handling credentials; the study neither collects nor records them, and the rule is disabled for this run.

## 3. Corpus, fixed before any Terraproof run

- **Selector:** an agent that never runs Terraproof and does not read `src/terraproof/`. It follows only this section.
- **Code (C), 60 projects:**
  - Repositories found through GitHub search for Python files importing `geopandas`, `rasterio`, `shapely` or `xarray` together with an operation in scope (`.area`, `.length`, `.buffer(`, `reproject`, `resample`, `to_crs`, `set_crs`, dB means).
  - Pushed in 2023–2026, not forks, not archived, not tutorials of Terraproof itself.
  - At most 3 files per repository, so one project cannot dominate.
  - Notebooks are converted to plain `.py` by taking their code cells in order, with nothing changed.
  - Drawn from the search results with a fixed seed. The seed, queries, result counts and the chosen repository URLs with commit SHAs are frozen and hashed before any lint run.
  - **Sentinel-2 code (S2), 30 projects,** selected the same way from files that also reference Sentinel-2 (`sentinel-2`, `sentinel2`, `S2A_`/`S2B_`/`S2C_`, `L2A`, `SCL`, `B04`/`B08`, `earth-search`, `planetary-computer`, `sentinelhub`), and disjoint from C.
- A second, labelled sub-stratum of up to 20 projects whose README or commits state the code was AI-generated (for example "generated with ChatGPT", "written by Claude", "Copilot"). It is reported separately and is not counted in the main bars.
- **Data (D), 40 datasets:**
  - Open data portals and catalogues that need no account: national and municipal open-data portals, Natural Earth, OpenStreetMap extracts, Zenodo and figshare geospatial releases, and STAC catalogues.
  - Vector layers of administrative units, parcels, land cover and zoning (which must tile), and rasters of elevation, land cover and population.
  - At most 2 datasets per publisher. Files are capped at 200 MB each.
  - Chosen with a fixed seed from a listing frozen before any check runs. URLs, versions and SHA-256 of what was downloaded are recorded.
- **Nothing is redistributed.** The study keeps URLs, commit SHAs, file hashes, line numbers and findings. Sources are not committed, no issue is opened on any project, and no owner is contacted without a separate decision by the maintainer.

## 4. Confirming every flag (the reviewer)

- A separate reviewer agent gets each flag: its file and line (or dataset and feature), and the claim in plain words. It does not get Terraproof's message text or check ids.
- **Code:** it reads the code around the flag, follows the data flow (what CRS the data is really in at that line), and reruns the computation the correct way on public sample data when the error's size matters.
- **Data:** it recomputes the claim with its own code (pyproj, shapely, rasterio; never `terraproof`).
- Each flag gets one label:
  - **real, consequential:** the error changes a reported or derived result by more than 1 % (or produces a visibly wrong map or class);
  - **real, harmless:** the error exists but does not change the result, for example a buffer computed in degrees on a value never used;
  - **false alarm:** there is no error (for example, the data was already in a metric CRS at that line);
  - **undecidable:** the reviewer cannot tell from the public material. Listed, and excluded from the rates.
- **Misses (recall sample):** the reviewer also inspects 20 unflagged code projects and 10 unflagged datasets, chosen at random, for errors of the in-scope families. Each one found is a miss.

## 5. Bars, registered now

| Measure | Bar |
| --- | --- |
| **Precision:** real (consequential + harmless) / decided flags, per stratum | **≥ 70 %. Required.** |
| **Value:** share of projects (C, S2) and of datasets (D) with at least one real, consequential error that Terraproof flagged | **≥ 10 % in at least one stratum. Required.** |
| Misses found in the recall sample | Reported, not thresholded |
| Sentinel-2 family prevalence: share of S2 projects with each family, and the share of those Terraproof flagged | Reported, not thresholded; it decides which Sentinel-2 rules to build next |
| The AI-generated sub-stratum | Reported separately, not thresholded |

| Outcome | Next |
| --- | --- |
| Both bars met | **Value shown on real work.** Publish the study (counts, rates, anonymised examples) as the basis of any promotion, and choose the next checks from the most frequent real errors. |
| Precision met, value not met | The errors are real but rare in this material. Rethink the problem before promoting; record which families were absent. |
| Precision not met | The noisy rules come first: fix or narrow them, then a fresh corpus. Promote nothing. |

## 6. Product under test

Terraproof at commit `2a9e871`: release 0.13.0 plus the reviewed bathymetry and zipped-source branch (`7fe68b9`, merged before the corpus was frozen), so zipped open-data vectors can be read. Nothing changes until scoring.

## 7. Frozen corpus and run script

- **Corpus:** `D:\AgentLayer-p13-corpus\manifest.json`, SHA-256 `07e86c98dba4ad27df42268ff1aa8f73775fb913b2a781c3a1b6b26e0a91b703`, frozen 2026-11-30 with seed 20261130. C 60, S2 30, AI 20 (code: 110 projects, 184 files), D 40 (10 layers that must tile, 10 described as Sentinel-2-derived, 20 other rasters). Pools: C 6,325, S2 5,565, AI 1,124 repositories; 33,598 data candidates.
- **Selector disclosures:** before the freeze the AI rule was tightened to statements about the code (the first rule also caught "AI-generated images"), and AI and C were redrawn with the same seed; two AI qualifiers are weak and flagged in the manifest. Data labels come from the source query, not the file (two "Sentinel-2-derived" items are Landsat products).
- **Run script, committed before the run:** [`tests/phase13_run.py`](../../tests/phase13_run.py). Code is linted through its stored `.py` files (notebooks through their code cells); data runs `check --check-area-of-use`, and `--topology` only for layers that must tile, where overlaps and duplicates are an error claim. A flag is a lint finding or a failed check; TP005 is dropped unread.

## 8. Result (one run, 2026-11-30)

Flags: `D:\AgentLayer-p13-runlags.json`; independent labels: `D:\AgentLayer-p13-runeview\` (local). Product `2a9e871`; corpus `07e86c98…b703`; run script `fd06ad1`.

| Stratum | Items | Flags | Real, consequential | Real, harmless | False alarm | Precision | Items with a flagged consequential error |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C: code | 60 | 3 | 0 | 0 | 3 | **0 %** | 0 / 60 |
| S2: Sentinel-2 code | 30 | 0 | — | — | — | — | 0 / 30 |
| AI (reported separately) | 20 | 1 | 0 | 0 | 1 | 0 % | 0 / 20 |
| D: data | 40 | 18 | 2 | 12 | 4 | **78 %** | **1 / 40 (2.5 %)** |

10 code files (7 in scope) could not be linted: notebooks with IPython magics, which the product under test does not parse.

**Reading (§5): precision is met for data but not for code; value is met in no stratum. Promote nothing.**

What it shows:

- **Code rules are the wrong ones.** All four lint flags were `set_crs(allow_override=True)` used deliberately to repair a wrong label — the opposite of the mistake the rule assumes. The recall sample of 20 unflagged projects found no missed error of the four code families: these families are rare in public code.
- **The real errors are Sentinel-2's.** 6 of 30 Sentinel-2 projects (20 %) have a consequential error of a Sentinel-2 family, and Terraproof flagged none: the baseline-04.00 offset applied twice or ignored (4 projects, depending on the catalogue), reflectance not decoded (1), SCL or Fmask classes misused (1, weak), DN 0 counted in statistics (2). One more S2 project averages SAR dB arithmetically (unflagged; size undecidable).
- **Data checks find real but mostly harmless defects.** 14 of 18 data flags were real (slivers, self-touching rings, a duplicate facility, a UTM-north label on southern data), but only one dataset had an error that changes results: an Adams County zoning layer with 29 footprints carrying two zone codes and 1.79 % of excess area. False alarms came from stacked condo parcels, a long-format multi-year layer, a Mars CRS and a non-georeferenced heightmap.
- **Notebook support matters:** 7 of 150 items in scope were lost to unparsed notebooks (fixed on `geova/after-phase13`, not under test here).

**Next, from §5 and these findings:** narrow or drop TP003 (four of four false alarms); build Sentinel-2 rules for the offset, decoding, SCL and nodata families (the most frequent consequential errors seen); then measure on a fresh corpus. No promotion claim follows from this phase.

## 9. Order

1. This plan, committed before any project is selected.
2. Corpus selection and freeze (hashes), by the selector agent.
3. The Terraproof run, once, on the frozen corpus, by a script committed before the run.
4. Review of every flag and of the recall sample, by the reviewer agent.
5. Scoring against §5, and the record in this plan.
6. One branch and one PR, with no corpus files committed.

## 10. Out of scope

Executing any project's code, contacting project owners, filing issues, agent-lift runs, and any change to Terraproof between the corpus freeze and the scoring.

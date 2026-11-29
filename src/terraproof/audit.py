"""`terraproof audit`: the checks that need no declaration, over every dataset and script found under some paths.

Files are found in a fixed order (folders sorted by name; environments, caches and VCS folders skipped).
Every raster, vector and STAC Item gets the checks that apply to it on its own, with `crs.area_of_use`;
nothing is compared across files unless the files say they belong together: two or more Sentinel-2
STAC Items get `rs.baseline_consistency`, two or more Sentinel-1 / SAR Items `sar.orbit_consistency`, and
vectors in one folder whose names differ only by `train` and `test` get `geoai.spatial_leakage`. Python
scripts get the static `lint` scan. A plain `.json` file is taken only when it is a STAC Item or named
explicitly, so project configs are never read as data. The report is the usual evidence report; it is
never decision-grade, because nothing was declared.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from pathlib import Path

from terraproof._common import InputError
from terraproof.checks import geoai, rs_processing, run_checks, sar
from terraproof.checks.base import FAIL, NOT_RUN, PASS, WARN, CheckResult, result
from terraproof.evidence import build_report, input_record
from terraproof.inspect import RASTER_SUFFIXES, _is_stac_item, inspect_dataset
from terraproof.lint import SKIPPED_DIRS, lint_paths

VECTOR_SUFFIXES = frozenset({".gpkg", ".geojson", ".shp", ".fgb", ".parquet"})
DEFAULT_MAX_FILES = 200
SKIPPED = SKIPPED_DIRS | {".terracache", ".terraproof"}


def _discover(targets: list, *, lint: bool, max_files: int) -> tuple[list[Path], list[Path], list[str]]:
    """(datasets, scripts, paths left out past max_files), each in a fixed order."""
    if max_files < 1:
        raise InputError("max_files must be at least 1")
    found: list[tuple[Path, bool]] = []
    for raw in targets:
        path = Path(raw)
        if path.is_file():
            found.append((path, True))
        elif path.is_dir():
            for folder, dirs, files in os.walk(path):
                dirs[:] = sorted((d for d in dirs if d not in SKIPPED), key=str.lower)
                found += [(Path(folder) / name, False) for name in sorted(files, key=str.lower)]
        else:
            raise InputError(f"path not found: {raw}")
    datasets, scripts, seen = [], [], set()
    for path, explicit in found:
        suffix = path.suffix.lower()
        taken = (scripts if lint and suffix == ".py" else
                 datasets if suffix in RASTER_SUFFIXES or suffix in VECTOR_SUFFIXES
                 or (suffix == ".json" and (explicit or _is_stac_item(str(path)))) else None)
        if taken is not None and path.resolve() not in seen:
            seen.add(path.resolve())
            taken.append(path)
    kept = set((datasets + scripts)[:max_files])
    left_out = [str(p) for p in datasets + scripts if p not in kept]
    return [p for p in datasets if p in kept], [p for p in scripts if p in kept], left_out


def _split_key(stem: str, word: str) -> str | None:
    """The name with its one `train` or `test` token blanked, when it has exactly that token."""
    tokens = re.split(r"([^a-z0-9]+)", stem.lower())
    if tokens.count(word) != 1 or ({"train", "test"} - {word}) & set(tokens):
        return None
    return "".join("*" if token == word else token for token in tokens)


def _split_pairs(vectors: list[dict]) -> list[tuple[dict, dict]]:
    """Vectors in one folder whose names differ only by a `train` / `test` token."""
    folders: dict[Path, list[dict]] = defaultdict(list)
    for dataset in vectors:
        folders[Path(dataset["path"]).resolve().parent].append(dataset)
    pairs = []
    for folder in sorted(folders):
        train, test = {}, {}
        for dataset in sorted(folders[folder], key=lambda d: d["path"].lower()):
            stem = Path(dataset["path"]).stem
            for word, group in (("train", train), ("test", test)):
                key = _split_key(stem, word)
                if key is not None:
                    group.setdefault(key, dataset)
        pairs += [(train[key], test[key]) for key in sorted(set(train) & set(test))]
    return pairs


def _sentinel2(item: dict) -> bool:
    return (item.get("s2_processing_baseline") is not None or "sentinel-2" in (item.get("collection") or "").lower()
            or (item.get("id") or "").lower().startswith(("s2a_", "s2b_", "s2c_")))


def _sar(item: dict) -> bool:
    return (item.get("sat_orbit_state") is not None or item.get("sat_relative_orbit") is not None
            or "sentinel-1" in (item.get("collection") or "").lower()
            or (item.get("id") or "").lower().startswith(("s1a_", "s1b_", "s1c_")))


def _lint_results(scripts: list[Path]) -> list[CheckResult]:
    findings = lint_paths(scripts)["findings"] if scripts else []
    by_file = defaultdict(list)
    for finding in findings:
        by_file[finding["path"]].append(finding)
    results = []
    for script in scripts:
        mine = by_file.get(str(script), [])
        errors = sum(f["severity"] == "error" for f in mine)
        if not mine:
            results.append(result("lint.static_analysis", PASS, f"The static scan found nothing in {script}.",
                                  input=str(script), error_count=0, warning_count=0, findings=[]))
            continue
        rules = sorted({f["rule_id"] for f in mine})
        results.append(result("lint.static_analysis", FAIL if errors else WARN,
                              f"The static scan flagged {len(mine)} line(s) in {script} (rules {', '.join(rules)}; "
                              f"{errors} error(s), {len(mine) - errors} warning(s)).",
                              input=str(script), rules=rules, error_count=errors, warning_count=len(mine) - errors,
                              findings=mine))
    return results


def audit_paths(paths: list | None = None, *, operation: str | None = None, aoi=None, topology: bool = False,
                leakage_buffer_m: float | None = None, lint: bool = True, max_files: int = DEFAULT_MAX_FILES) -> dict:
    """The evidence report of an audit of `paths` (default: the current folder)."""
    targets = [str(p) for p in (paths or ["."])]
    dataset_paths, scripts, left_out = _discover(targets, lint=lint, max_files=max_files)
    if not dataset_paths and not scripts:
        raise InputError("no dataset or Python script found under: " + ", ".join(targets))
    aoi_dataset = inspect_dataset(str(aoi)) if aoi is not None else None
    aoi_path = Path(aoi).resolve() if aoi is not None else None

    inputs, results, inspected = [], [], []
    for path in dataset_paths:
        if aoi_path is not None and path.resolve() == aoi_path:
            continue
        try:
            dataset = inspect_dataset(str(path))
        except Exception as error:  # an unreadable file is a finding of the audit, not a crash
            inputs.append(input_record(str(path), "input", "unreadable"))
            results.append(result("audit.discovery", FAIL, f"Cannot inspect {path}: {error}", input=str(path)))
            continue
        inspected.append(dataset)
        inputs.append(input_record(str(path), "input", dataset["kind"]))
        georeferenced = dataset["kind"] in ("raster", "vector")
        results += run_checks([dataset], operation=operation if georeferenced else None,
                              check_area_of_use=georeferenced, aoi=aoi_dataset if georeferenced else None,
                              topology=topology)
    if left_out:
        results.append(result("audit.discovery", NOT_RUN,
                              f"{len(left_out)} file(s) past max_files={max_files} were not inspected; audit fewer "
                              "paths or raise --max-files.", inputs=left_out))
    if aoi_dataset is not None:
        inputs.append(input_record(str(aoi), "aoi", aoi_dataset["kind"]))
    inputs += [input_record(str(script), "script", "python") for script in scripts]

    stac = [d for d in inspected if d["kind"] == "stac"]
    sentinel2, radar = [d for d in stac if _sentinel2(d)], [d for d in stac if _sar(d)]
    if len(sentinel2) >= 2:
        results += rs_processing.check_baseline_consistency(sentinel2)
    if len(radar) >= 2:
        results += sar.check_orbit_consistency(radar)
    pairs = _split_pairs([d for d in inspected if d["kind"] == "vector"])
    for train, test in pairs:
        results += geoai.check_spatial_leakage(train, test, min_buffer_m=leakage_buffer_m)
    results += _lint_results(scripts)

    parameters = {"operation": operation, "aoi": str(aoi) if aoi is not None else None, "topology": topology,
                  "leakage_buffer_m": leakage_buffer_m,
                  "audit": {"targets": targets, "lint": lint, "max_files": max_files, "left_out": left_out,
                            "split_pairs": [[train["path"], test["path"]] for train, test in pairs],
                            "baseline_items": len(sentinel2) if len(sentinel2) >= 2 else 0,
                            "orbit_items": len(radar) if len(radar) >= 2 else 0}}
    report = build_report(inputs=inputs, results=results, parameters=parameters)
    # The checks ran file by file without a declaration, so no single propose call reproduces them.
    report.pop("next_step", None)
    return report

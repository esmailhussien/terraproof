"""SARIF 2.1.0 serialization for Terraproof static lint and deterministic evidence reports.

Produces deterministic, timestamp-free SARIF 2.1.0 JSON suitable for GitHub Code Scanning
(`github/codeql-action/upload-sarif`) and other SARIF-compatible tools.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

from terraproof import __version__
from terraproof._common import jsonable
from terraproof.checks.registry import check_catalog

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_VERSION = "2.1.0"
TOOL_NAME = "Terraproof"
TOOL_URI = "https://github.com/esmailhussien/terraproof"

LINT_RULE_DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "TP001": (
        "Metric operation on geographic or Web Mercator CRS",
        "error",
    ),
    "TP002": (
        "Continuous resampling applied to categorical, QA, or mask data",
        "error",
    ),
    "TP003": (
        "CRS relabelled with allow_override=True without coordinate transformation",
        "warning",
    ),
    "TP004": (
        "Arithmetic mean computed directly on decibel (dB) SAR backscatter",
        "error",
    ),
    "TP005": (
        "Credential-bearing or signed URL query parameters embedded in source code",
        "error",
    ),
    "TP006": (
        "Sentinel-2 baseline-04.00 BOA offset mismatch for identified STAC catalog",
        "error",
    ),
    "TP007": (
        "Summary statistic computed on Sentinel-2 band without masking DN 0 / nodata",
        "error",
    ),
    "TP008": (
        "Authority-order WGS 84 transformer passed to Shapely x/y geometry transform",
        "error",
    ),
}

_STATUS_TO_LEVEL = {
    "fail": "error",
    "warn": "warning",
    "not-run": "note",
}


def _sarif_uri(raw_path: str, base: Path) -> str:
    """Convert a local path into a forward-slash, repo-relative RFC 3986 URI reference when inside base."""
    candidate = Path(raw_path)
    resolved = candidate.resolve() if candidate.is_absolute() else (base / candidate).resolve()
    base_resolved = base.resolve()
    try:
        rel = resolved.relative_to(base_resolved).as_posix()
    except ValueError:
        rel = resolved.as_posix()
    return quote(rel, safe="/:@-._~!$&'()*+,;=")


def _fingerprint(*parts: Any) -> str:
    joined = "|".join(str(p) for p in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:32]


def _lint_rule_descriptor(rule_id: str) -> dict[str, Any]:
    desc, level = LINT_RULE_DESCRIPTIONS.get(rule_id, (f"Terraproof static lint rule {rule_id}", "warning"))
    return {
        "id": rule_id,
        "name": rule_id,
        "shortDescription": {"text": desc},
        "defaultConfiguration": {"level": level},
        "properties": {"tags": ["geospatial", "static-analysis", "terraproof"]},
    }


def _check_rule_descriptor(check_id: str, catalog: dict[str, dict[str, Any]]) -> dict[str, Any]:
    entry = catalog.get(check_id) or {}
    desc = entry.get("description") or f"Terraproof deterministic verification check {check_id}"
    family = entry.get("family") or check_id.split(".", 1)[0]
    tags = ["geospatial", "verification", "terraproof", family]
    if entry.get("plugin"):
        tags.append("plugin")
    return {
        "id": check_id,
        "name": check_id,
        "shortDescription": {"text": desc},
        "defaultConfiguration": {"level": "error"},
        "properties": {"tags": tags},
    }


def _lint_finding_to_result(finding: dict[str, Any], base: Path) -> dict[str, Any]:
    rule_id = str(finding["rule_id"])
    level = "error" if finding.get("severity") == "error" else "warning"
    uri = _sarif_uri(str(finding["path"]), base)
    line = max(1, int(finding.get("line", 1)))
    text = str(finding.get("message", ""))
    cell = finding.get("cell")
    if cell is not None and f"cell {cell}" not in text.lower():
        text = f"[cell {cell}] {text}"
    item: dict[str, Any] = {
        "ruleId": rule_id,
        "level": level,
        "message": {"text": text},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": uri},
                    "region": {"startLine": line},
                }
            }
        ],
        "partialFingerprints": {
            "primaryLocationLineHash": _fingerprint("lint", rule_id, uri, cell if cell is not None else "", line),
        },
    }
    if cell is not None:
        item["properties"] = {"notebookCell": cell}
    return item


def lint_to_sarif(report: dict[str, Any], *, base: Path | str | None = None) -> dict[str, Any]:
    """Convert a Terraproof `lint_paths` report dictionary into a SARIF 2.1.0 document."""
    root = Path.cwd() if base is None else Path(base)
    findings = report.get("findings") or []
    results = [_lint_finding_to_result(f, root) for f in findings]
    rule_ids = sorted({r["ruleId"] for r in results})
    rules = [_lint_rule_descriptor(rid) for rid in rule_ids]
    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": TOOL_NAME,
                        "informationUri": TOOL_URI,
                        "version": __version__,
                        "rules": rules,
                    }
                },
                "results": results,
                "properties": {
                    "schemaVersion": report.get("schema_version"),
                    "filesScanned": report.get("files_scanned", 0),
                    "errorCount": report.get("error_count", 0),
                    "warningCount": report.get("warning_count", 0),
                    "exitCode": report.get("exit_code", 0),
                },
            }
        ],
    }


def _check_artifact_path(check: dict[str, Any], report: dict[str, Any]) -> str | None:
    evidence = check.get("evidence") or {}
    for key in ("output", "input"):
        val = evidence.get(key)
        if isinstance(val, str) and val:
            return val
    inputs_list = evidence.get("inputs")
    if isinstance(inputs_list, list):
        for val in inputs_list:
            if isinstance(val, str) and val:
                return val
    for rec in report.get("inputs") or []:
        if rec.get("role") == "input" and isinstance(rec.get("path"), str) and rec["path"]:
            return rec["path"]
    return None


def report_to_sarif(report: dict[str, Any], *, base: Path | str | None = None) -> dict[str, Any]:
    """Convert a Terraproof evidence report (`check`, `audit`, `preflight`) into a SARIF 2.1.0 document.

    Only non-passing findings (`fail`, `warn`, `not-run`) emit SARIF results. Embedded Python lint findings
    from `audit` (`lint.static_analysis`) are expanded into line-level SARIF results with their `TP00x` rule IDs.
    """
    root = Path.cwd() if base is None else Path(base)
    catalog = check_catalog()
    results: list[dict[str, Any]] = []
    used_lint_rules: set[str] = set()
    used_check_rules: set[str] = set()

    for check in report.get("checks") or []:
        status = check.get("status")
        if status not in _STATUS_TO_LEVEL:
            continue
        check_id = str(check["id"])
        evidence = check.get("evidence") or {}
        if check_id == "lint.static_analysis" and isinstance(evidence.get("findings"), list) and evidence["findings"]:
            for finding in evidence["findings"]:
                sarif_item = _lint_finding_to_result(finding, root)
                used_lint_rules.add(sarif_item["ruleId"])
                results.append(sarif_item)
            continue

        used_check_rules.add(check_id)
        level = _STATUS_TO_LEVEL[status]
        artifact = _check_artifact_path(check, report)
        uri = _sarif_uri(artifact, root) if artifact else None
        sarif_item: dict[str, Any] = {
            "ruleId": check_id,
            "level": level,
            "message": {"text": str(check.get("message", ""))},
            "partialFingerprints": {
                "primaryLocationLineHash": _fingerprint("check", check_id, status, uri or "", check.get("message", "")),
            },
            "properties": {"checkStatus": status, "family": check.get("family")},
        }
        if uri is not None:
            sarif_item["locations"] = [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": uri},
                    }
                }
            ]
        results.append(sarif_item)

    rules = [
        *(_lint_rule_descriptor(rid) for rid in sorted(used_lint_rules)),
        *(_check_rule_descriptor(cid, catalog) for cid in sorted(used_check_rules)),
    ]
    run_props: dict[str, Any] = {
        "schemaVersion": report.get("schema_version"),
        "grade": report.get("grade"),
    }
    if "verification" in report and isinstance(report["verification"], dict):
        run_props["verificationStatus"] = report["verification"].get("status")
    if report.get("custom_checks_used"):
        run_props["customChecksUsed"] = True
        run_props["plugins"] = report.get("plugins") or []
    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": TOOL_NAME,
                        "informationUri": TOOL_URI,
                        "version": __version__,
                        "rules": rules,
                    }
                },
                "results": results,
                "properties": run_props,
            }
        ],
    }


def to_sarif_json(document: dict[str, Any]) -> str:
    """Serialize a SARIF 2.1.0 document as deterministic UTF-8 JSON."""
    return json.dumps(jsonable(document), sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"

"""Command-line interface for dataset inspection, evidence checks, contract proposals, preflight, project audits,
static linting, manifests, and skill routing."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from terraproof import __version__
from terraproof._common import InputError, jsonable
from terraproof._run_helpers import load_accuracy_samples, load_class_areas, verify_manifest_coverage
from terraproof.checks import run_checks
from terraproof.checks.eudr import inspect_submission, requested_paths as eudr_paths
from terraproof.checks.bathymetry import data_inputs as bathymetry_inputs, load_config as load_bathymetry
from terraproof.checks.index_formula import FORMULAS
from terraproof.checks.stack_reduction import REDUCTIONS as STACK_REDUCTIONS
from terraproof.checks.vertical_units import OPERATIONS as VERTICAL_OPERATIONS
from terraproof.checks.rs_processing import UNIT_CONVERSIONS
from terraproof.checks.base import FAIL, result
from terraproof.checks.registry import (
    builtin_parameters,
    check_catalog,
    load_plugin_module,
    plugin_file_parameters,
    plugin_parameters,
)
from terraproof.evidence import (
    EXIT_CODES,
    build_report,
    input_record,
    lint_to_sarif,
    render_html,
    render_markdown,
    report_to_sarif,
    to_json,
    to_sarif_json,
)
from terraproof.evidence.contract import profile_contract
from terraproof.evidence.report import report_exit_code
from terraproof.inspect import inspect_dataset
from terraproof.preflight import run_preflight

EXIT_USAGE = 1


class _Parser(argparse.ArgumentParser):
    """Exit with status 1 on usage errors, as the Terraproof CLI contract requires."""

    def error(self, message: str):  # type: ignore[override]
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="terraproof", description="Inspect geospatial datasets and run evidence-graded checks.")
    parser.add_argument("--version", action="version", version=f"terraproof {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True, parser_class=_Parser, metavar="COMMAND")

    inspect_parser = subparsers.add_parser("inspect", help="inspect one dataset and print JSON")
    inspect_parser.add_argument("path", metavar="PATH", help="vector, raster, or local STAC Item file")
    inspect_parser.add_argument("--layer", metavar="NAME",
                                help="layer of a multi-layer vector file such as a GeoPackage (default: the first)")

    # The bindings check takes; propose takes the same, so whatever the caller knows is declared once.
    bindings = _Parser(add_help=False)
    bindings.add_argument(
        "--operation", choices=["buffer", "distance", "area", "length"],
        help="metric operation the data will be used for",
    )
    bindings.add_argument("--metric-basis", choices=["planar", "geodesic"],
                          help="how --operation measures: planar in the stored CRS (default) or geodesic on the "
                               "ellipsoid, which any CRS with an ellipsoid suits")
    bindings.add_argument("--compare-to", metavar="PATH", help="source for vector record counts or explicit --raster-identity")
    bindings.add_argument("--resampling", metavar="METHOD", help="resampling method declared for the rasters")
    bindings.add_argument("--categorical", action="store_true", help="rasters hold categorical codes")
    bindings.add_argument("--categorical-source", metavar="PATH",
                          help="class raster the output was resampled from; every output code must occur in it")
    bindings.add_argument(
        "--expect", choices=["reflectance", "index"], help="expected value range of the raster bands"
    )
    # Phase 4 processing-level check wiring.
    bindings.add_argument("--reference-input", metavar="PATH", help="raw DN raster to compare against an output")
    bindings.add_argument(
        "--encoding", choices=["s2-l2a", "landsat-c2-l2"],
        help="known product encoding for scale/offset checks; s2-l2a also needs --decode-offset (0 or -0.1)"
    )
    bindings.add_argument("--decode-scale", type=float, metavar="S",
                              help="declared scale of --reference-input DN (for example from a STAC item)")
    bindings.add_argument("--decode-offset", type=float, metavar="O",
                              help="declared offset of --reference-input DN")
    bindings.add_argument("--stac-item", metavar="PATH",
                              help="local STAC Item JSON for --reference-input; resolves scale, baseline-04.00 / "
                                   "catalog BOA offset, and DN 0 nodata strictly from STAC metadata (never dates)")
    bindings.add_argument("--stac-asset", metavar="KEY",
                              help="asset key inside --stac-item matching --reference-input (for example B04 or red)")
    bindings.add_argument("--unit-conversion", choices=sorted(UNIT_CONVERSIONS),
                              help="declared unit change after decoding, for the scale check")
    bindings.add_argument("--index-formula", choices=sorted(FORMULAS),
                              help="verify a spectral index from explicitly supplied calibrated source bands")
    bindings.add_argument("--band", action="append", default=[], metavar="ROLE=PATH",
                              help="index source band by role (nir, red, green, blue, swir1, swir2, pre_nir, ...); repeatable")
    bindings.add_argument("--stack", action="append", default=[], metavar="PATH",
                              help="ordered input layer for --stack-reduction; repeatable")
    bindings.add_argument("--stack-reduction", choices=sorted(STACK_REDUCTIONS),
                              help="verify every output cell against this reduction of the --stack layers")
    bindings.add_argument("--stack-weight", action="append", type=float, default=[], metavar="W",
                              help="one per --stack layer: hours for weighted-sum, decimal times for ols-slope")
    bindings.add_argument("--stack-min-count", type=int, metavar="N",
                              help="minimum valid layers for a supported cell (default 1)")
    bindings.add_argument("--stack-time", action="append", default=[], metavar="START/END",
                          help="ISO 8601 interval each --stack layer covers, in order; repeatable")
    bindings.add_argument("--stack-window", nargs=2, metavar=("START", "END"),
                          help="time window the output is labelled with; checked against --stack-time")
    bindings.add_argument("--band-number", action="append", default=[], metavar="ROLE=N",
                              help="1-based band of a multi-band --band source; repeatable")
    bindings.add_argument("--band-asset", action="append", default=[], metavar="ROLE=ASSET",
                              help="STAC asset key inside --stac-item for an index --band role (for example nir=B8A); repeatable")
    bindings.add_argument("--nir", metavar="PATH", help="single-band NIR source; calibration comes from its scale/offset metadata")
    bindings.add_argument("--red", metavar="PATH", help="single-band red source; calibration comes from its scale/offset metadata")
    bindings.add_argument("--processing-full-scan", action="store_true",
                              help="verify every corresponding band/pixel for supplied calibration and QA relations")
    bindings.add_argument("--dem", metavar="PATH", help="DEM a slope-in-degrees raster was derived from")
    bindings.add_argument("--dem-vertical-unit", metavar="UNIT",
                              help="declared vertical unit of --dem when its file has no label (metre, foot, ...)")
    bindings.add_argument("--metric-quantity", choices=["area", "length", "buffer"],
                              help="verify delivered vector measurements geodesically, in any CRS")
    bindings.add_argument("--metric-property", metavar="FIELD", help="feature property holding the area or length")
    bindings.add_argument("--metric-unit", metavar="UNIT",
                              help="unit of --metric-property (square_metre, hectare, square_kilometre, metre, kilometre)")
    bindings.add_argument("--buffer-distance-m", type=float, metavar="METRES", help="declared ground buffer distance")
    bindings.add_argument("--buffer-source", metavar="PATH", help="vector the output buffers")
    bindings.add_argument("--slope-method", choices=["central-difference"],
                              help="verify every slope value and complete stencil/edge mask from --dem")
    bindings.add_argument("--raster-identity", action="store_true",
                              help="compare all valid raster samples, masks and grid metadata with --compare-to")
    bindings.add_argument("--vertical-operation", choices=sorted(VERTICAL_OPERATIONS),
                              help="how the height output was made from --vertical-source: convert (one), difference (first minus second) "
                                   "or depth-below-level (one, with --vertical-level)")
    bindings.add_argument("--vertical-source", action="append", default=[], metavar="PATH",
                              help="ordered source surface for --vertical-operation; repeatable")
    bindings.add_argument("--vertical-source-unit", action="append", default=[], metavar="UNIT",
                              help="declared vertical unit of each --vertical-source (metre, foot, us-survey-foot); repeatable")
    bindings.add_argument("--vertical-unit", metavar="UNIT", help="declared vertical unit of the output")
    bindings.add_argument("--vertical-level", type=float, metavar="LEVEL",
                              help="level in the output unit for --vertical-operation depth-below-level")
    bindings.add_argument("--support-source", action="append", default=[], metavar="PATH",
                              help="source raster whose valid cells define the output's support; repeatable")
    bindings.add_argument("--support-source-nodata", action="append", default=[], metavar="VALUE",
                              help="declared fill value of each --support-source, or 'file' to use its own mask; repeatable")
    bindings.add_argument("--support-rule", choices=["all", "any"],
                              help="output valid where all (or any) --support-source cells are valid")
    bindings.add_argument("--qa", metavar="PATH", dest="qa_path", help="QA raster (SCL or Landsat QA_PIXEL)")
    bindings.add_argument(
        "--qa-kind", choices=["s2-scl", "landsat-qa-pixel", "keep-codes"], help="kind of QA raster supplied with --qa"
    )
    bindings.add_argument("--qa-source", metavar="PATH",
                              help="source band the QA rule masks; tells over-masking from source gaps for keep-codes or s2-scl with --qa-keep-code")
    bindings.add_argument("--qa-keep-code", action="append", type=int, default=[], metavar="CODE",
                              help="QA or SCL class code your quality rule accepts (every other code must be nodata; "
                                   "repeatable; for --qa-kind keep-codes needs --processing-full-scan, for s2-scl runs full scan)")
    bindings.add_argument("--time-range", nargs=2, metavar=("START", "END"), help="ISO 8601 bounds for STAC items")
    bindings.add_argument(
        "--sar-expect", choices=["sigma0-db", "sigma0-linear"], help="declared SAR backscatter scale"
    )
    bindings.add_argument("--output-form", choices=["validity-mask"],
                          help="the outputs are validity masks: only --output-valid-value counts as valid")
    bindings.add_argument("--output-valid-value", type=float, metavar="V",
                          help="value meaning valid in a validity-mask output (default 1)")
    bindings.add_argument("--slope-unit", choices=["degrees", "percent"],
                          help="unit of a slope output checked with --dem (default degrees)")
    bindings.add_argument("--summary-key", metavar="KEY", help="JSON key (dots for nesting) holding a delivered number")
    bindings.add_argument("--summary-statistic",
                          choices=["mean", "count", "sum", "min", "max", "fraction", "area", "length"],
                          help="statistic the --summary-key number reports, recomputed from --summary-source")
    bindings.add_argument("--summary-source", metavar="PATH", help="raster or vector the summary was computed from")
    bindings.add_argument("--summary-unit", metavar="UNIT",
                          help="unit of a fraction (fraction, percent), area or length summary "
                               "(square_kilometre, hectare, metre, kilometre, ...)")
    bindings.add_argument("--summary-feature", metavar="FIELD=VALUE", help="vector features the summary covers")
    bindings.add_argument("--summary-mask", metavar="PATH",
                          help="validity mask (1 = include) on the raster source's grid")
    bindings.add_argument("--bathymetry", metavar="FILE",
                          help="JSON audit for one depth raster and held-out reference points")
    bindings.add_argument("--summary", action="append", default=[],
                          metavar="key=K,statistic=S,source=PATH[,unit=U][,codes=C;C][,mask=PATH,...]",
                          help="one declared report number; repeat for each number a report holds")
    bindings.add_argument("--sar-filter", choices=["boxcar"],
                          help="speckle filter applied to --sar-filter-source; recomputed in linear power")
    bindings.add_argument("--sar-filter-size", type=int, metavar="N", help="odd window size of --sar-filter")
    bindings.add_argument("--sar-filter-source", metavar="PATH",
                          help="unfiltered backscatter, in the --sar-expect domain, on the output's grid")
    bindings.add_argument("--check-area-of-use", action="store_true",
                          help="check that bounds lie inside the CRS area of use, not at Null Island or beyond degree ranges")
    bindings.add_argument("--aoi", metavar="PATH", help="area of interest every dataset's bounds must touch (crs.area_of_use)")
    bindings.add_argument("--topology", action="store_true",
                          help="check vector layers for topologically duplicate features and overlapping polygons")
    bindings.add_argument("--mass-source", action="append", metavar="PATH",
                          help="extensive raster (counts, mass) the output was regridded from; its total must be kept. "
                               "Repeat for several sources (daily rasters of a monthly total): their totals add up")
    bindings.add_argument("--mass-rtol", type=float, metavar="RTOL",
                          help="relative tolerance of the --mass-source total (default 0.01)")
    bindings.add_argument("--check-orbit", action="store_true",
                          help="check that SAR STAC items share one orbit direction and relative orbit")
    bindings.add_argument("--orbit-direction", choices=["ascending", "descending"],
                          help="sar.orbit_consistency: every SAR STAC item must have this sat:orbit_state")
    bindings.add_argument("--relative-orbit", type=_relative_orbit, metavar="N|any",
                          help="sar.orbit_consistency: every SAR STAC item must have this relative orbit, or any")
    bindings.add_argument("--check-baseline", action="store_true",
                          help="check that Sentinel-2 STAC items do not mix processing baselines across 04.00")
    bindings.add_argument("--baseline-rule", choices=["same-side", "04.00-or-later", "before-04.00"],
                          help="rs.baseline_consistency: all items on one side of 04.00 (same-side, the default), "
                               "or every item on the named side")
    bindings.add_argument("--train-split", metavar="PATH", help="training-split vector for geoai.spatial_leakage")
    bindings.add_argument("--test-split", metavar="PATH", help="test-split vector for geoai.spatial_leakage")
    bindings.add_argument("--leakage-buffer-m", type=float, metavar="METRES",
                          help="minimum train/test separation in metres for geoai.spatial_leakage (default 0)")
    bindings.add_argument(
        "--accuracy-samples", metavar="JSON", help="JSON file of reference samples (map_class, ref_class, optional stratum_weight)"
    )
    bindings.add_argument(
        "--class-areas", metavar="JSON", help="JSON object mapping map class to area for area-adjusted estimates"
    )
    bindings.add_argument("--min-per-class", type=int, metavar="N", help="minimum reference samples per map class")
    bindings.add_argument(
        "--estimates-requested", action="store_true", help="request area-adjusted class-area estimates"
    )
    # Phase 4 provenance wiring.
    bindings.add_argument("--manifest", metavar="PATH", help="verify a run manifest and append provenance.reproducible")
    bindings.add_argument(
        "--require-provenance", action="store_true", help="Decision-grade requires a verified manifest"
    )
    bindings.add_argument(
        "--plugin", action="append", default=[], metavar="MODULE",
        help="load a custom check plugin module or .py file; repeatable",
    )
    bindings.add_argument(
        "--param", action="append", default=[], metavar="KEY=VALUE",
        help="pass a custom plugin parameter (JSON scalar/list/object or string); repeatable",
    )
    check_parser = subparsers.add_parser(
        "check", parents=[bindings],
        help=("run checks and write an evidence report (exit 0 decision-grade or checks-passed, 2 review, "
              "3 advisory; decision-grade needs a verification contract)"),
    )
    check_parser.add_argument("paths", nargs="+", metavar="PATH", help="input datasets")
    check_parser.add_argument("--format", choices=["json", "md", "html", "sarif"], default="json",
                              help="report format (html: offline report; sarif: SARIF 2.1.0 for GitHub Code Scanning)")
    check_parser.add_argument("--lang", choices=["en", "ar"], default="en", help="language of the Markdown or HTML report")
    check_parser.add_argument("--out", metavar="FILE", help="write the report to FILE instead of stdout")
    check_parser.add_argument("--contract", metavar="FILE", help="explicit required checks, output paths and source/parameter bindings")
    check_parser.add_argument("--profile", action="append", default=[], metavar="NAME",
                              help="declared goal profile for every PATH, from routing/profiles.json; builds a contract "
                                   "from the arguments given (not with --contract); repeatable")

    propose_parser = subparsers.add_parser(
        "propose", parents=[bindings],
        help="draft a verification contract for goal profiles from the bindings given and explicit metadata",
    )
    propose_parser.add_argument("paths", nargs="+", metavar="PATH", help="outputs the contract covers")
    propose_parser.add_argument("--profile", action="append", required=True, metavar="NAME",
                                help="declared goal profile, from routing/profiles.json; repeatable")
    propose_parser.add_argument("--stac", action="append", default=[], metavar="FILE=ITEM#ASSET",
                                help="ties a source FILE to ASSET of a local STAC Item, whose raster:bands scale, "
                                     "offset, nodata and unit then count as that file's metadata; repeatable")
    propose_parser.add_argument("--out", metavar="FILE", help="write the proposal to FILE instead of stdout")
    propose_parser.add_argument("--contract-out", metavar="FILE",
                                help="also write the draft contract alone, ready for check --contract")

    preflight_parser = subparsers.add_parser(
        "preflight",
        help="check a declared plan against real inputs before running it",
    )
    preflight_parser.add_argument("paths", nargs="+", metavar="PATH", help="input datasets the plan will use")
    preflight_parser.add_argument("--plan", required=True, metavar="FILE", help="JSON plan file")
    preflight_parser.add_argument("--format", choices=["json", "md", "html", "sarif"], default="json", help="report format")
    preflight_parser.add_argument("--lang", choices=["en", "ar"], default="en",
                                  help="language of the Markdown or HTML report")
    preflight_parser.add_argument("--out", metavar="FILE", help="write the report to FILE instead of stdout")

    route_parser = subparsers.add_parser("route", help="retrieve skill sections using task and dataset metadata")
    route_parser.add_argument("task", metavar="TASK", help="English or Arabic task description")
    route_parser.add_argument("--data", nargs="+", action="extend", default=[], metavar="PATH", help="local datasets to inspect")
    route_parser.add_argument("--top-k", type=int, default=5, metavar="N", help="maximum ranked skills")
    route_parser.add_argument("--mode", choices=["ranked", "candidates"], default="ranked", help="retrieval mode")
    route_parser.add_argument("--semantic", action="store_true", help="enable the optional local semantic retrieval pass")
    route_parser.add_argument("--format", choices=["json", "md"], default="json", help="guidance format")

    manifest_parser = subparsers.add_parser(
        "manifest", help="write or verify deterministic run manifests"
    )
    manifest_parser.add_argument(
        "args", nargs=argparse.REMAINDER, help="manifest subcommand and options (write or verify)"
    )

    evidence_parser = subparsers.add_parser('evidence', help='write or verify an unsigned evidence bundle')
    evidence_parser.add_argument('args', nargs=argparse.REMAINDER)

    workflow_parser = subparsers.add_parser('workflow', help='plan, run and verify a scientific workflow')
    workflow_parser.add_argument('args', nargs=argparse.REMAINDER)

    verify_parser = subparsers.add_parser(
        "verify",
        help=("check every deliverable a project file (terraproof.toml or terraproof.json) declares; exit is the "
              "worst deliverable's (0 verified or checks passed, 2 review, 3 advisory)"),
    )
    verify_parser.add_argument("project", nargs="?", metavar="FILE",
                               help="project file (default: terraproof.toml, then terraproof.json, in this folder)")
    verify_parser.add_argument("--plan", action="store_true",
                               help="run no check: list each declaration's required checks and missing bindings")
    verify_parser.add_argument("--only", action="append", default=[], metavar="NAME",
                               help="verify only the named deliverable; repeatable")
    verify_parser.add_argument("--format", choices=["text", "json"], default="text", help="summary format")
    verify_parser.add_argument("--reports", metavar="DIR", help="also write each deliverable's full JSON report to DIR")
    verify_parser.add_argument("--plugin", action="append", default=[], metavar="MODULE",
                               help="load a custom check plugin module or .py file; repeatable")
    verify_parser.add_argument("--trust-project-plugins", action="store_true",
                               help="explicitly execute `plugins = [...]` declared inside the project file "
                                    "(disabled by default and never allowed with --plan)")

    audit_parser = subparsers.add_parser(
        "audit",
        help=("discover the datasets and Python scripts under PATHs and run the checks that need no declaration "
              "(exit 0 checks passed, 2 review, 3 advisory)"),
    )
    audit_parser.add_argument("paths", nargs="*", default=["."], metavar="PATH",
                              help="files or folders to audit (default: the current folder)")
    audit_parser.add_argument("--operation", choices=["buffer", "distance", "area", "length"],
                              help="metric operation the datasets will be used for")
    audit_parser.add_argument("--aoi", metavar="PATH", help="area of interest every dataset's bounds must touch")
    audit_parser.add_argument("--topology", action="store_true", help="also check vector topology")
    audit_parser.add_argument("--leakage-buffer-m", type=float, metavar="METRES",
                              help="minimum separation for train/test vector pairs found by name (default 0)")
    audit_parser.add_argument("--no-lint", action="store_true", help="do not lint the Python scripts found")
    audit_parser.add_argument("--max-files", type=int, default=200, metavar="N",
                              help="most files to take (default 200); the report says when more were found")
    audit_parser.add_argument("--format", choices=["json", "md", "html", "sarif"], default="json", help="report format")
    audit_parser.add_argument("--lang", choices=["en", "ar"], default="en", help="language of the Markdown or HTML report")
    audit_parser.add_argument("--out", metavar="FILE", help="write the report to FILE instead of stdout")
    audit_parser.add_argument("--plugin", action="append", default=[], metavar="MODULE",
                              help="load a custom check plugin module or .py file; repeatable")

    lint_parser = subparsers.add_parser(
        "lint", help=("statically scan Python scripts and Jupyter notebooks (.ipynb) for silent geospatial "
                      "mistakes; they are parsed, never run (exit 0 clean, 2 warnings, 3 errors)"))
    lint_parser.add_argument("paths", nargs="+", metavar="PATH", help="Python files, notebooks (.ipynb), or folders")
    lint_parser.add_argument("--include-rule", action="append", default=[], metavar="RULE",
                             help="also enable an opt-in lint rule (for example TP003); repeatable")
    lint_parser.add_argument("--format", choices=["json", "md", "sarif"], default="json", help="report format")
    lint_parser.add_argument("--lang", choices=["en", "ar"], default="en", help="language of the Markdown report")
    lint_parser.add_argument("--out", metavar="FILE", help="write the report to FILE instead of stdout")

    demo_parser = subparsers.add_parser(
        "demo", help="write a small workspace of deliberate geospatial mistakes, audit it, and save the reports")
    demo_parser.add_argument("--out-dir", default="terraproof-demo", metavar="DIR",
                             help="folder for the demo data and reports (default: terraproof-demo)")

    checks_parser = subparsers.add_parser(
        "checks", help="list built-in and active plugin verification checks",
    )
    checks_parser.add_argument("--plugin", action="append", default=[], metavar="MODULE",
                               help="load a custom check plugin module or .py file before listing; repeatable")
    checks_parser.add_argument("--format", choices=["text", "json"], default="text", help="catalog output format")

    return parser


def _load_json_plan(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        plan = json.load(handle)
    if not isinstance(plan, dict):
        raise InputError(f"plan file must contain a JSON object: {path}")
    return plan


def _relative_orbit(value: str) -> int | str:
    if value == "any":
        return value
    try:
        number = int(value)
    except ValueError:
        number = 0
    if number < 1:
        raise argparse.ArgumentTypeError(f"expected a positive integer or 'any', got {value!r}")
    return number


def _inspect_if_exists(path: str | None) -> dict | None:
    return inspect_dataset(path) if path else None


def _record_input(inputs: list, path: str | None, role: str, kind: str) -> None:
    if path and Path(path).is_file():
        inputs.append(input_record(path, role, kind))


def _cmd_inspect(args: argparse.Namespace) -> int:
    description = inspect_dataset(args.path, layer=args.layer)
    sys.stdout.write(json.dumps(jsonable(description), sort_keys=True, indent=2, ensure_ascii=False) + "\n")
    return 0


def _role_pairs(values: list[str], flag: str) -> dict[str, str]:
    pairs = {}
    for value in values:
        role, sep, item = value.partition("=")
        if not sep or not role or not item:
            raise SystemExit(f"terraproof check: {flag} expects ROLE=VALUE, got {value!r}")
        pairs[role.strip()] = item
    return pairs


def _float_arg(value: str, flag: str) -> float:
    try:
        return float(value)
    except ValueError:
        raise SystemExit(f"terraproof check: {flag} expects a number or 'file', got {value!r}") from None


SUMMARY_SYNTAX = ("key=K,statistic=S,source=PATH[,unit=U][,feature=FIELD=VALUE][,mask=PATH][,codes=C;C]"
                  "[,mask_codes=C;C][,scale=X][,offset=X]")


def _summary_entries(values: list[str]) -> list[dict]:
    """One declared summary per --summary; code lists are separated by semicolons."""
    from terraproof.evidence.contract import SUMMARY_FIELDS
    entries = []
    for value in values:
        entry = {}
        for part in value.split(","):
            name, sep, item = part.partition("=")
            name = name.strip()
            if not sep or name not in SUMMARY_FIELDS or not item or name in entry:
                raise SystemExit(f"terraproof: --summary expects {SUMMARY_SYNTAX}, got {value!r}")
            try:
                entry[name] = ([int(code) for code in item.split(";")] if name in ("codes", "mask_codes")
                               else float(item) if name in ("scale", "offset") else item)
            except ValueError:
                raise SystemExit(f"terraproof: --summary {name} must be numeric, got {item!r}") from None
        entries.append(entry)
    return entries


def _load_cli_plugins(args: argparse.Namespace) -> None:
    for target in getattr(args, "plugin", None) or []:
        load_plugin_module(target)


def _parse_plugin_params(values: list[str]) -> dict:
    if not values:
        return {}
    builtins = builtin_parameters()
    allowed = plugin_parameters() - set(builtins)
    file_params = plugin_file_parameters()
    parsed: dict = {}
    for raw in values:
        key, sep, item = raw.partition("=")
        key = key.strip()
        if not sep or not key:
            raise InputError(f"--param expects KEY=VALUE, got {raw!r}")
        if key in builtins:
            from terraproof.evidence.propose import flag
            raise InputError(f"{key!r} is a built-in parameter; pass {flag(key)} instead of --param")
        if key not in allowed:
            raise InputError(f"unknown plugin parameter {key!r}")
        if key in file_params:
            parsed[key] = item
        else:
            try:
                parsed[key] = json.loads(item)
            except ValueError:
                parsed[key] = item
    return parsed


def _plugin_input_kind(path: str) -> str:
    try:
        return inspect_dataset(path)["kind"]
    except Exception:
        return "plugin-file"


def _binding_parameters(args: argparse.Namespace) -> dict:
    """The declared bindings, keyed as verification-contract parameters."""
    _load_cli_plugins(args)
    extra_plugin_params = _parse_plugin_params(getattr(args, "param", None) or [])
    band_paths = _role_pairs(args.band, "--band")
    band_numbers = {role: int(value) for role, value in _role_pairs(args.band_number, "--band-number").items()}
    band_assets = _role_pairs(args.band_asset, "--band-asset") or None
    support_nodata = [None if value == "file" else _float_arg(value, "--support-source-nodata")
                      for value in args.support_source_nodata] or None
    time_range = tuple(args.time_range) if args.time_range else None
    return {
        "operation": args.operation,
        "metric_basis": args.metric_basis,
        "compare_to": args.compare_to,
        "resampling": args.resampling,
        "categorical": args.categorical,
        "expect": args.expect,
        "reference_input": args.reference_input,
        "encoding": args.encoding,
        "decode_scale": args.decode_scale,
        "decode_offset": args.decode_offset,
        "stac_item": args.stac_item,
        "stac_asset": args.stac_asset,
        "unit_conversion": args.unit_conversion,
        "dem": args.dem,
        "dem_vertical_unit": args.dem_vertical_unit,
        "slope_method": args.slope_method,
        "raster_identity": args.raster_identity,
        "index_formula": args.index_formula,
        "index_bands": {role: [path, band_numbers.get(role)] for role, path in band_paths.items()} or None,
        "band_assets": band_assets,
        "stack": args.stack or None,
        "stack_reduction": args.stack_reduction,
        "stack_weights": args.stack_weight or None,
        "stack_min_count": args.stack_min_count,
        "nir": args.nir,
        "red": args.red,
        "processing_full_scan": args.processing_full_scan,
        "qa_path": args.qa_path,
        "qa_kind": args.qa_kind,
        "qa_keep_codes": args.qa_keep_code or None,
        "qa_source": args.qa_source,
        "time_range": time_range,
        "sar_expect": args.sar_expect,
        "accuracy_samples": args.accuracy_samples,
        "class_areas": args.class_areas,
        "min_per_class": args.min_per_class,
        "estimates_requested": args.estimates_requested,
        "manifest": args.manifest,
        "require_provenance": args.require_provenance,
        "vertical_operation": args.vertical_operation,
        "vertical_sources": args.vertical_source or None,
        "vertical_source_units": args.vertical_source_unit or None,
        "vertical_unit": args.vertical_unit,
        "vertical_level": args.vertical_level,
        "support_sources": args.support_source or None,
        "support_source_nodata": support_nodata,
        "support_rule": args.support_rule,
        "metric_quantity": args.metric_quantity,
        "metric_property": args.metric_property,
        "metric_unit": args.metric_unit,
        "buffer_distance_m": args.buffer_distance_m,
        "buffer_source": args.buffer_source,
        "categorical_source": args.categorical_source,
        "sar_filter": args.sar_filter,
        "sar_filter_size": args.sar_filter_size,
        "sar_filter_source": args.sar_filter_source,
        "stack_times": args.stack_time or None,
        "stack_window": args.stack_window,
        "output_form": args.output_form,
        "output_valid_value": args.output_valid_value,
        "slope_unit": args.slope_unit,
        "summary_key": args.summary_key,
        "summary_statistic": args.summary_statistic,
        "summary_source": args.summary_source,
        "summary_unit": args.summary_unit,
        "summary_feature": args.summary_feature,
        "summary_mask": args.summary_mask,
        "summaries": _summary_entries(args.summary) or None,
        "bathymetry": args.bathymetry,
        "check_area_of_use": args.check_area_of_use,
        "aoi": args.aoi,
        "topology": args.topology,
        # One source binds its path, as before several could be given; several bind the ordered list.
        "mass_source": args.mass_source[0] if args.mass_source and len(args.mass_source) == 1 else args.mass_source,
        "mass_rtol": args.mass_rtol,
        "check_orbit": args.check_orbit,
        "orbit_direction": args.orbit_direction,
        "relative_orbit": args.relative_orbit,
        "check_baseline": args.check_baseline,
        "baseline_rule": args.baseline_rule,
        "train_split": args.train_split,
        "test_split": args.test_split,
        "leakage_buffer_m": args.leakage_buffer_m,
        **extra_plugin_params,
    }


def check_report(args: argparse.Namespace, *, additional_checks=()) -> dict:
    """The evidence report for parsed `check` arguments; `args.contract` may be a path or a contract object."""
    if args.profile and args.contract:
        raise SystemExit("terraproof check: give --profile or --contract, not both")
    _load_cli_plugins(args)
    plugin_params = _parse_plugin_params(getattr(args, "param", None) or [])
    submissions = eudr_paths(args.paths, args.profile, args.contract)
    inspections = [inspect_submission(path) if path in submissions else inspect_dataset(path) for path in args.paths]
    compare = _inspect_if_exists(args.compare_to)
    reference_input = _inspect_if_exists(args.reference_input)
    stac_item = _inspect_if_exists(args.stac_item)
    dem = _inspect_if_exists(args.dem)
    nir = _inspect_if_exists(args.nir)
    red = _inspect_if_exists(args.red)
    band_paths = _role_pairs(args.band, "--band")
    band_numbers = {role: int(value) for role, value in _role_pairs(args.band_number, "--band-number").items()}
    band_assets = _role_pairs(args.band_asset, "--band-asset") or None
    index_bands = {role: dict(inspect_dataset(path), band=band_numbers.get(role)) for role, path in band_paths.items()}
    stack = [inspect_dataset(path) for path in args.stack]
    vertical_sources = [inspect_dataset(path) for path in args.vertical_source]
    support_sources = [inspect_dataset(path) for path in args.support_source]
    buffer_source = _inspect_if_exists(args.buffer_source)
    categorical_source = _inspect_if_exists(args.categorical_source)
    sar_filter_source = _inspect_if_exists(args.sar_filter_source)
    aoi = _inspect_if_exists(args.aoi)
    mass_sources = [inspect_dataset(path) for path in args.mass_source or []]
    train_split = _inspect_if_exists(args.train_split)
    test_split = _inspect_if_exists(args.test_split)
    summary_source = _inspect_if_exists(args.summary_source)
    summary_mask = _inspect_if_exists(args.summary_mask)
    summary_entries = _summary_entries(args.summary)
    summaries = [dict(entry, source=_inspect_if_exists(entry.get("source")), mask=_inspect_if_exists(entry.get("mask")))
                 for entry in summary_entries]
    support_nodata = [None if value == "file" else _float_arg(value, "--support-source-nodata")
                      for value in args.support_source_nodata] or None

    inputs: list[dict] = [input_record(path, "input", ds["kind"]) for path, ds in zip(args.paths, inspections)]
    _record_input(inputs, args.compare_to, "compare-to", compare["kind"] if compare else "unknown")
    _record_input(inputs, args.reference_input, "reference-input", reference_input["kind"] if reference_input else "unknown")
    _record_input(inputs, args.stac_item, "stac-item", stac_item["kind"] if stac_item else "unknown")
    _record_input(inputs, args.dem, "dem", dem["kind"] if dem else "unknown")
    _record_input(inputs, args.nir, "nir", nir["kind"] if nir else "unknown")
    _record_input(inputs, args.red, "red", red["kind"] if red else "unknown")
    for role, path in band_paths.items():
        _record_input(inputs, path, "index-band", index_bands[role]["kind"])
    for path, layer in zip(args.stack, stack):
        _record_input(inputs, path, "stack-layer", layer["kind"])
    for path, layer in zip(args.vertical_source, vertical_sources):
        _record_input(inputs, path, "vertical-source", layer["kind"])
    for path, layer in zip(args.support_source, support_sources):
        _record_input(inputs, path, "support-source", layer["kind"])
    _record_input(inputs, args.qa_path, "qa", "raster")
    _record_input(inputs, args.qa_source, "qa-source", "raster")
    _record_input(inputs, args.buffer_source, "buffer-source", buffer_source["kind"] if buffer_source else "unknown")
    _record_input(inputs, args.categorical_source, "categorical-source",
                  categorical_source["kind"] if categorical_source else "unknown")
    _record_input(inputs, args.sar_filter_source, "sar-filter-source",
                  sar_filter_source["kind"] if sar_filter_source else "unknown")
    _record_input(inputs, args.aoi, "aoi", aoi["kind"] if aoi else "unknown")
    for path, layer in zip(args.mass_source or [], mass_sources):
        _record_input(inputs, path, "mass-source", layer["kind"])
    _record_input(inputs, args.train_split, "train-split", train_split["kind"] if train_split else "unknown")
    _record_input(inputs, args.test_split, "test-split", test_split["kind"] if test_split else "unknown")
    _record_input(inputs, args.summary_source, "summary-source", summary_source["kind"] if summary_source else "unknown")
    _record_input(inputs, args.summary_mask, "summary-mask", summary_mask["kind"] if summary_mask else "unknown")
    for declared, entry in zip(summary_entries, summaries):
        for field, role in (("source", "summary-source"), ("mask", "summary-mask")):
            if entry[field] is not None and not any(r["path"] == declared[field] and r["role"] == role for r in inputs):
                _record_input(inputs, declared[field], role, entry[field]["kind"])
    _record_input(inputs, args.accuracy_samples, "accuracy-samples", "accuracy-samples")
    _record_input(inputs, args.class_areas, "class-areas", "class-areas")
    _record_input(inputs, args.manifest, "manifest", "manifest")
    plugin_files = sorted(plugin_file_parameters() & set(plugin_params))
    for key in plugin_files:
        value = plugin_params[key]
        if isinstance(value, str) and value:
            _record_input(inputs, value, "plugin-input", _plugin_input_kind(value))

    accuracy_samples = load_accuracy_samples(args.accuracy_samples) if args.accuracy_samples else None
    class_areas = load_class_areas(args.class_areas) if args.class_areas else None
    time_range = tuple(args.time_range) if args.time_range else None
    bathymetry = load_bathymetry(args.bathymetry) if args.bathymetry else None
    bathymetry_files = bathymetry_inputs(bathymetry) if bathymetry else []
    if bathymetry is not None:
        inputs.append(input_record(args.bathymetry, "bathymetry-config", "config"))
    for path, role, kind in bathymetry_files:
        inputs.append(input_record(path, role, kind))

    results = run_checks(
        inspections,
        compare_to=compare,
        operation=args.operation,
        resampling=args.resampling,
        categorical=args.categorical,
        expect=args.expect,
        reference_input=reference_input,
        encoding=args.encoding,
        decode_scale=args.decode_scale,
        decode_offset=args.decode_offset,
        stac_item=stac_item,
        stac_asset=args.stac_asset,
        unit_conversion=args.unit_conversion,
        qa_path=args.qa_path,
        qa_kind=args.qa_kind,
        qa_keep_codes=args.qa_keep_code or None,
        qa_source=args.qa_source,
        time_range=time_range,
        sar_expect=args.sar_expect,
        accuracy_samples=accuracy_samples,
        class_areas=class_areas,
        min_per_class=args.min_per_class,
        estimates_requested=args.estimates_requested,
        dem=dem,
        dem_vertical_unit=args.dem_vertical_unit,
        slope_method=args.slope_method,
        raster_identity=args.raster_identity,
        index_formula=args.index_formula,
        index_bands=index_bands or None,
        band_assets=band_assets,
        stack=stack or None,
        stack_reduction=args.stack_reduction,
        stack_weights=args.stack_weight or None,
        stack_min_count=args.stack_min_count,
        nir=nir,
        red=red,
        processing_full_scan=args.processing_full_scan,
        bathymetry=bathymetry,
        vertical_operation=args.vertical_operation,
        vertical_sources=vertical_sources or None,
        vertical_source_units=args.vertical_source_unit or None,
        vertical_unit=args.vertical_unit,
        vertical_level=args.vertical_level,
        support_sources=support_sources or None,
        support_source_nodata=support_nodata,
        support_rule=args.support_rule,
        metric_quantity=args.metric_quantity,
        metric_property=args.metric_property,
        metric_unit=args.metric_unit,
        buffer_distance_m=args.buffer_distance_m,
        buffer_source=buffer_source,
        categorical_source=categorical_source,
        sar_filter=args.sar_filter,
        sar_filter_size=args.sar_filter_size,
        sar_filter_source=sar_filter_source,
        stack_times=args.stack_time or None,
        stack_window=args.stack_window,
        output_form=args.output_form,
        output_valid_value=args.output_valid_value,
        slope_unit=args.slope_unit,
        summary_key=args.summary_key,
        summary_statistic=args.summary_statistic,
        summary_source=summary_source,
        summary_unit=args.summary_unit,
        summary_feature=args.summary_feature,
        summary_mask=summary_mask,
        summaries=summaries or None,
        check_area_of_use=args.check_area_of_use,
        aoi=aoi,
        topology=args.topology,
        mass_source=(mass_sources[0] if len(mass_sources) == 1 else mass_sources) or None,
        mass_rtol=args.mass_rtol,
        check_orbit=args.check_orbit,
        orbit_direction=args.orbit_direction,
        relative_orbit=args.relative_orbit,
        check_baseline=args.check_baseline,
        baseline_rule=args.baseline_rule,
        metric_basis=args.metric_basis,
        train_split=train_split,
        test_split=test_split,
        leakage_buffer_m=args.leakage_buffer_m,
        plugin_params=plugin_params or None,
    )

    checked_paths = list(args.paths) + [e[f] for e in summary_entries for f in ("source", "mask") if e.get(f)]
    if bathymetry is not None:
        checked_paths.extend([args.bathymetry, *(path for path, _, _ in bathymetry_files)])
    for path in (args.compare_to, args.reference_input, args.stac_item, args.dem, args.nir, args.red, *band_paths.values(), *args.stack,
                 *args.vertical_source, *args.support_source, args.qa_source, args.buffer_source,
                 args.categorical_source, args.sar_filter_source, args.summary_source, args.summary_mask,
                 args.aoi, *(args.mass_source or []), args.train_split, args.test_split,
                 args.qa_path, args.accuracy_samples, args.class_areas,
                 *(plugin_params[k] for k in plugin_files if isinstance(plugin_params.get(k), str))):
        if path:
            checked_paths.append(path)

    if args.manifest:
        manifest_check = verify_manifest_coverage(args.manifest, checked_paths)
        results.append(manifest_check)
    elif args.require_provenance:
        results.append(
            result(
                "provenance.reproducible",
                FAIL,
                "Decision-grade requires a verified manifest, but none was supplied.",
                manifest=None,
            )
        )

    parameters = _binding_parameters(args)
    contract = profile_contract(args.paths, args.profile, parameters) if args.profile else args.contract
    results.extend(additional_checks)
    return build_report(inputs=inputs, results=results, parameters=parameters, contract=contract)


def _render(report: dict, fmt: str, lang: str) -> str:
    if fmt == "json":
        return to_json(report)
    if fmt == "sarif":
        return to_sarif_json(report_to_sarif(report))
    return render_html(report, lang=lang) if fmt == "html" else render_markdown(report, lang=lang)


def _write(text: str, out: str | None) -> None:
    if out:
        Path(out).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)


def _write_report(report: dict, args: argparse.Namespace, extra_inputs=()) -> None:
    if args.out:
        from terraproof.evidence.bundle import guard_report_destinations

        inputs = [record["path"] for record in report["inputs"]]
        guard_report_destinations([args.out], [*inputs, *extra_inputs])
    _write(_render(report, args.format, args.lang), args.out)


def _cmd_check(args: argparse.Namespace) -> int:
    report = check_report(args)
    _write_report(report, args)
    return report_exit_code(report)


def _cmd_verify(args: argparse.Namespace) -> int:
    from terraproof import project

    if args.plan and args.trust_project_plugins:
        raise InputError("--plan never executes project-declared plugins; pass explicit --plugin or omit --plan")
    summary = (project.plan(args.project, args.only, plugins=args.plugin) if args.plan
               else project.verify(
                   args.project,
                   args.only,
                   args.reports,
                   plugins=args.plugin,
                   trust_project_plugins=True if args.trust_project_plugins else None,
               ))
    sys.stdout.write(json.dumps(jsonable(summary), sort_keys=True, indent=2, ensure_ascii=False) + "\n"
                     if args.format == "json" else project.render(summary))
    return summary["exit_code"]


def _cmd_propose(args: argparse.Namespace) -> int:
    from terraproof.evidence.propose import check_command, propose_contract

    proposal = propose_contract(args.paths, args.profile, _binding_parameters(args), args.stac)
    if args.contract_out:
        Path(args.contract_out).write_text(json.dumps(proposal["contract"], sort_keys=True, indent=2) + "\n",
                                           encoding="utf-8", newline="\n")
        proposal["check_command"] = check_command(proposal["check_arguments"], str(Path(args.contract_out).resolve()))
    text = json.dumps(jsonable(proposal), sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 0


def _cmd_preflight(args: argparse.Namespace) -> int:
    inspections = [inspect_dataset(path) for path in args.paths]
    plan = _load_json_plan(args.plan)

    inputs = [input_record(path, "input", ds["kind"]) for path, ds in zip(args.paths, inspections)]
    inputs.append(input_record(args.plan, "plan", "plan"))

    results = run_preflight(inspections, plan)
    parameters = {"plan": args.plan, "plan_content": plan}
    report = build_report(inputs=inputs, results=results, parameters=parameters)
    _write_report(report, args)
    return EXIT_CODES[report["grade"]]


def _cmd_audit(args: argparse.Namespace) -> int:
    from terraproof.audit import audit_paths

    _load_cli_plugins(args)
    report = audit_paths(args.paths, operation=args.operation, aoi=args.aoi, topology=args.topology,
                         leakage_buffer_m=args.leakage_buffer_m, lint=not args.no_lint, max_files=args.max_files)
    _write_report(report, args, report["parameters"]["audit"]["left_out"])
    return report_exit_code(report)


def _cmd_checks(args: argparse.Namespace) -> int:
    _load_cli_plugins(args)
    catalog = check_catalog()
    if args.format == "json":
        payload = {
            "checks": dict(sorted(catalog.items())),
            "count": len(catalog),
            "plugin_count": sum(bool(entry.get("plugin")) for entry in catalog.values()),
        }
        sys.stdout.write(json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n")
        return 0
    width = max((len(cid) for cid in catalog), default=10)
    for cid, entry in sorted(catalog.items()):
        source = "plugin" if entry.get("plugin") else "builtin"
        applies = ",".join(entry.get("applies_to") or []) or "-"
        sys.stdout.write(f"{cid:<{width}}  {source:<7}  {applies:<16}  {entry['description']}\n")
    return 0


def _cmd_lint(args: argparse.Namespace) -> int:
    from terraproof.lint import lint_paths, render_lint_markdown, to_lint_json

    report = lint_paths(args.paths, include_rules=args.include_rule or None)
    rendered = (
        to_lint_json(report)
        if args.format == "json"
        else to_sarif_json(lint_to_sarif(report))
        if args.format == "sarif"
        else render_lint_markdown(report, lang=args.lang)
    )
    _write(rendered, args.out)
    return report["exit_code"]


def _cmd_route(args: argparse.Namespace) -> int:
    from terraproof.router import find_guidance, render_markdown as render_guidance

    result = find_guidance(
        args.task,
        data_paths=args.data,
        top_k=args.top_k,
        mode=args.mode,
        semantic=args.semantic,
    )
    text = (json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
            if args.format == "json" else render_guidance(result))
    sys.stdout.write(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "inspect":
            return _cmd_inspect(args)
        if args.command == 'workflow':
            from terraproof.workflows.__main__ import main as workflow_main
            return workflow_main(args.args)
        if args.command == "route":
            return _cmd_route(args)
        if args.command == "preflight":
            return _cmd_preflight(args)
        if args.command == "propose":
            return _cmd_propose(args)
        if args.command == "manifest":
            from terraproof.provenance.__main__ import _run as _provenance_run
            return _provenance_run(args.args)
        if args.command == "evidence":
            from terraproof.evidence.bundle import main as evidence_main
            return evidence_main(args.args)
        if args.command == "verify":
            return _cmd_verify(args)
        if args.command == "audit":
            return _cmd_audit(args)
        if args.command == "lint":
            return _cmd_lint(args)
        if args.command == "demo":
            from terraproof.demo import main as demo_main
            return demo_main(["--out-dir", args.out_dir])
        if args.command == "checks":
            return _cmd_checks(args)
        return _cmd_check(args)
    except Exception as exc:  # CLI boundary: unreadable or unsupported input is a usage-level failure
        print(f"terraproof: error: {exc}", file=sys.stderr)
        return EXIT_USAGE

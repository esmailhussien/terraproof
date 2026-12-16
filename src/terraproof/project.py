"""Project verification: declare every deliverable of a pipeline once, in a file, and check them all in one run.

A project file (`terraproof.toml` or `terraproof.json`) lists deliverables. Each names its `outputs`, the goal
profiles (`goals`) or check ids (`checks`) they must meet, and its bindings under the names `run_checks` and
verification contracts use. Relative paths resolve against the file's folder. `verify` runs each deliverable
through `check` with its declaration as the contract, so each is graded on declared coverage. `plan` runs
nothing: it reports what each declaration still lacks, so the file can be written before any output exists.
Before the file exists, `plan` returns the guide to writing it: every goal with its checks and required
bindings, every binding's meaning (from the `check` command's own help), and a template.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

from terraproof._common import InputError
from terraproof.checks.registry import all_file_parameters, all_parameters, load_plugin_module
from terraproof.evidence.contract import (FILE_PARAMETERS, LIST_FILE_PARAMETERS, PARAMETERS, SCHEMA as CONTRACT_SCHEMA,
                                          _missing_bindings, _unique, load_contract, profiles)
from terraproof.evidence.grade import ADVISORY, EXIT_CODES

SCHEMA = "terraproof.project/1"
FILENAMES = ("terraproof.toml", "terraproof.json")
RESERVED = ("name", "outputs", "goals", "checks")
BINDINGS = PARAMETERS | {"bands", "band_numbers"}
LABELS = {"verified": "PASS", "failed": "FAIL", "review-required": "REVIEW", "incomplete": "INCOMPLETE",
          "missing-output": "MISSING", "error": "ERROR"}
MESSAGE_LENGTH = 240
DECLARATION = "project.declaration"  # the finding a declaration contradicted by its sources' metadata gets


def find(path=None) -> Path:
    """The project file given, or the first of FILENAMES in the current folder."""
    if path:
        return Path(path)
    for name in FILENAMES:
        if Path(name).is_file():
            return Path(name)
    raise InputError("no project file: give its path or create " + " or ".join(FILENAMES)
                     + " (the plan describes the format before the file exists)")


def _read(path: Path) -> dict:
    raw = path.read_bytes()
    if path.suffix == ".toml":
        try:
            import tomllib
        except ModuleNotFoundError:
            try:
                import tomli as tomllib
            except ModuleNotFoundError:
                raise InputError("reading TOML needs Python 3.11+ or tomli; use terraproof.json") from None
        return tomllib.loads(raw.decode("utf-8"))
    return json.loads(raw, object_pairs_hook=lambda pairs: _unique(pairs, "project file"))


def _absolute(value, base: Path):
    return str((base / value).resolve()) if isinstance(value, str) and value else value


def _resolve(bindings: dict, base: Path) -> dict:
    """Bindings with every file path made absolute against the project folder."""
    out = dict(bindings)
    if isinstance(out.get("index_bands"), dict):
        pairs = out.pop("index_bands")
        out["bands"] = {role: pair[0] for role, pair in pairs.items() if isinstance(pair, list) and pair}
        out["band_numbers"] = {role: pair[1] for role, pair in pairs.items()
                               if isinstance(pair, list) and len(pair) == 2 and pair[1] is not None}
    for key in all_file_parameters() & set(out):
        out[key] = _absolute(out[key], base)
    for key in (*LIST_FILE_PARAMETERS, "mass_source"):  # mass_source is one path or a list
        if isinstance(out.get(key), list):
            out[key] = [_absolute(p, base) for p in out[key]]
    if isinstance(out.get("bands"), dict):
        out["bands"] = {role: _absolute(p, base) for role, p in out["bands"].items()}
    if isinstance(out.get("summaries"), list):
        out["summaries"] = [{k: (_absolute(v, base) if k in ("source", "mask") else v) for k, v in e.items()}
                            if isinstance(e, dict) else e for e in out["summaries"]]
    return out


def _strings(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def _arguments(name: str, outputs: list[str], bindings: dict, plugins: list[str] | tuple[str, ...] = ()):
    """Parsed `check` arguments for a declaration, so its values are typed exactly as the CLI types them."""
    from terraproof.cli import build_parser
    from terraproof.evidence.propose import command_flags

    plugin_flags = [part for target in plugins for part in ("--plugin", target)]
    argv = ["check", *outputs, *plugin_flags, *command_flags(bindings)]
    try:
        return build_parser().parse_args(argv)
    except SystemExit:
        raise InputError(f"{name}: a binding has an invalid value (see the usage above)") from None


def _conflicts(bound: dict, base: Path) -> list[str]:
    """Each declared binding that explicit metadata about its own source contradicts, as a message.

    Metadata is the source file's band unit, scale, offset and nodata, and local STAC Items beside the project
    file or its sources whose asset `href` points at the source."""
    from terraproof.evidence.propose import declaration_conflicts, local_stac_links

    file_params = all_file_parameters()
    sources = [v for k, v in bound.items() if k in file_params and isinstance(v, str)]
    sources += [p for k in LIST_FILE_PARAMETERS for p in bound.get(k) or [] if isinstance(p, str)]
    stac = local_stac_links([base, *(Path(p).parent for p in sources)])
    messages = []
    for c in declaration_conflicts(bound, stac):
        stated = "; ".join(f"{_relative(s['file'], base)} {s['field']} = {s['value']}" for s in c["statements"])
        declared = "no fill" if c["declared"] is None else f"{c['declared']}"
        messages.append(f"{c['parameter']} for {_relative(c['source'], base)} is declared {declared}, "
                        f"but its metadata states {stated}")
    return messages


def _hints(bound: dict, base: Path, checks) -> list[str]:
    """Advisory notes on a declaration: each declared source whose stated decode no declared check applies."""
    from terraproof.evidence.propose import local_stac_links, undeclared_decodes

    file_params = all_file_parameters()
    sources = [v for k, v in bound.items() if k in file_params and isinstance(v, str)]
    sources += [p for k in LIST_FILE_PARAMETERS for p in bound.get(k) or [] if isinstance(p, str)]
    stac = local_stac_links([base, *(Path(p).parent for p in sources)])
    return [f"{_relative(h['source'], base)} states "
            + " and ".join(f"{fact} {h[fact]}" for fact in ("scale", "offset") if fact in h)
            + "; if the output holds its decoded values, declare rs.scale_applied_once with it as reference_input"
            for h in undeclared_decodes(bound, stac, checks)]


def _resolve_plugin_target(target: str, base: Path) -> str:
    raw = target.strip()
    if raw.endswith(".py") or "/" in raw or "\\" in raw or raw.startswith("."):
        candidate = Path(raw)
        return str((candidate if candidate.is_absolute() else base / candidate).resolve())
    return raw


def load_project(path=None, *, plugins=(), trust_project_plugins: bool | None = None) -> tuple[Path, list[dict]]:
    """The project file and its deliverables, each with its parsed arguments and verification contract.

    Project-declared `plugins = [...]` are NOT executed by default so untrusted project files, `--plan`,
    MCP `verify_project`, and Stop hooks cannot execute arbitrary Python code. Pass
    `trust_project_plugins=True` (CLI `--trust-project-plugins`) to opt in explicitly.
    """
    from terraproof.cli import _binding_parameters

    path = find(path).resolve()
    try:
        document = _read(path)
    except (OSError, ValueError, UnicodeDecodeError) as error:
        raise InputError(f"cannot read project file {path} ({error})") from error
    if (
        not isinstance(document, dict)
        or document.get("schema") != SCHEMA
        or set(document) - {"schema", "deliverables", "plugins"}
    ):
        raise InputError(f'a project file holds schema = "{SCHEMA}" and a list of deliverables')
    raw_plugins = document.get("plugins", [])
    if not isinstance(raw_plugins, list) or not all(isinstance(v, str) and v.strip() for v in raw_plugins):
        raise InputError("plugins must be a list of module names or .py paths")
    entries = document.get("deliverables")
    if not isinstance(entries, list) or not entries:
        raise InputError("a project file lists at least one deliverable")
    base = path.parent
    allow_project = (
        trust_project_plugins
        if trust_project_plugins is not None
        else (os.environ.get("TERRAPROOF_TRUST_PROJECT_PLUGINS") == "1"
              and os.environ.get("TERRAPROOF_DISABLE_PLUGINS") != "1")
    )
    if raw_plugins and not allow_project:
        raise InputError(
            "project file declares plugins ("
            + ", ".join(raw_plugins)
            + "); refusing to execute project-declared code without --trust-project-plugins "
            "(project plugins are disabled in --plan, MCP verify_project, and verification hooks)"
        )
    active_plugins: list[str] = []
    for target in raw_plugins:
        resolved_target = _resolve_plugin_target(target, base)
        load_plugin_module(resolved_target, base=base)
        active_plugins.append(resolved_target)
    for target in plugins or ():
        resolved_target = _resolve_plugin_target(target, Path.cwd())
        load_plugin_module(resolved_target)
        active_plugins.append(resolved_target)
    known_goals = profiles()
    valid_parameters = all_parameters()
    allowed_bindings = valid_parameters | {"bands", "band_numbers"}
    deliverables, names = [], set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise InputError(f"deliverables[{index}] is not a table")
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise InputError(f"deliverables[{index}] needs a name no other deliverable has")
        names.add(name)
        if not _strings(entry.get("outputs")) or not entry["outputs"]:
            raise InputError(f"{name}: list its outputs (paths)")
        goals, checks = entry.get("goals", []), entry.get("checks", [])
        if not isinstance(goals, list) or not isinstance(checks, list) or not (goals or checks):
            raise InputError(f"{name}: declare goals (goal profiles) or checks (check ids)")
        unknown = sorted(set(map(str, goals)) - set(known_goals))
        if unknown:
            raise InputError(f"{name}: unknown goal {', '.join(unknown)}; goals are {', '.join(sorted(known_goals))}")
        bindings = {k: v for k, v in entry.items() if k not in RESERVED}
        unknown = sorted(set(bindings) - allowed_bindings)
        if unknown:
            raise InputError(f"{name}: unknown binding {', '.join(unknown)}")
        outputs = [_absolute(p, base) for p in entry["outputs"]]
        args = _arguments(name, outputs, _resolve(bindings, base), active_plugins)
        # The contract binds what the CLI parsed, as `check --profile` does, so declared and actual values agree.
        bound = {k: v for k, v in _binding_parameters(args).items() if v is not None and k in valid_parameters}
        requirement = {"paths": outputs, "parameters": bound}
        if goals:
            requirement["profiles"] = sorted(set(goals))
        if checks:
            requirement["checks"] = sorted(set(checks))
        try:
            contract = load_contract({"schema": CONTRACT_SCHEMA, "requirements": [requirement]})
        except InputError as error:
            raise InputError(f"{name}: {error}") from None
        group = contract["requirements"][0]
        args.contract = contract
        deliverables.append({"name": name, "outputs": outputs, "goals": sorted(set(goals)), "checks": group["checks"],
                             "missing_bindings": sorted({b for c in group["checks"]
                                                         for b in _missing_bindings(c, group["parameters"])}),
                             "conflicts": _conflicts(bound, base), "hints": _hints(bound, base, group["checks"]),
                             "args": args, "contract": contract})
    return path, deliverables


def _select(deliverables: list[dict], only) -> list[dict]:
    if not only:
        return deliverables
    unknown = sorted(set(only) - {d["name"] for d in deliverables})
    if unknown:
        raise InputError("no deliverable named " + ", ".join(unknown))
    return [d for d in deliverables if d["name"] in only]


def _relative(path: str, base: Path) -> str:
    try:
        return Path(os.path.relpath(path, base)).as_posix()
    except ValueError:  # another drive
        return path


def _paths(deliverable: dict) -> list[str]:
    """Every absolute path a deliverable names, longest first, so messages can show them relative."""
    found = list(deliverable["outputs"])

    def walk(value):
        if isinstance(value, str) and os.path.isabs(value):
            found.append(value)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)

    walk(vars(deliverable["args"]))
    return sorted(set(found), key=len, reverse=True)


def _short(message: str, base: Path, paths=()) -> str:
    for path in paths:
        relative = _relative(path, base)
        message = message.replace(path, relative).replace(os.path.normcase(path), relative)
    message = message.replace(str(base) + os.sep, "")
    return message if len(message) <= MESSAGE_LENGTH else message[:MESSAGE_LENGTH - 1] + "…"


TEMPLATE = f'''schema = "{SCHEMA}"

[[deliverables]]
name = "parcel-areas"
outputs = ["outputs/parcels.gpkg"]
goals = ["metric-values"]
metric_quantity = "area"
metric_property = "area_ha"
metric_unit = "hectare"

[[deliverables]]
name = "report"
outputs = ["outputs/report.json"]
goals = ["summary-value"]
summaries = [{{key = "parcel_count", statistic = "count", source = "outputs/parcels.gpkg"}}]
'''


def _value(action) -> str:
    if action.nargs == 0:
        return "true"
    kind = {float: "number", int: "integer"}.get(action.type, "string")
    return f"list of {kind}s" if type(action).__name__ == "_AppendAction" else kind


def guide() -> dict:
    """How to write a project file: each goal's checks and required bindings, and every binding's meaning."""
    from terraproof.cli import build_parser
    from terraproof.evidence.contract import SUMMARY_FIELDS
    from terraproof.evidence.propose import flag

    parser = build_parser()
    check = next(a for a in parser._subparsers._group_actions if a.choices).choices["check"]
    options = {s: a for a in check._actions for s in a.option_strings}
    special = {"bands": "--band", "band_numbers": "--band-number", "band_assets": "--band-asset", "summaries": "--summary"}
    flags = {name: special.get(name, flag(name)) for name in BINDINGS if special.get(name, flag(name)) in options}
    names = {f: name for name, f in flags.items()}

    def text(help_text: str) -> str:  # the check command's help, with its flags named as project-file bindings
        return re.sub(r"--[a-z0-9-]+", lambda m: names.get(m.group(0), m.group(0)), help_text or "")

    bindings = {}
    for name, f in sorted(flags.items()):
        action = options[f]
        entry = {"value": _value(action), "meaning": text(action.help)}
        if action.choices:
            entry["choices"] = list(action.choices)
        bindings[name] = entry
    bindings["bands"]["value"] = "table of role = path"
    bindings["band_numbers"]["value"] = "table of role = band number"
    bindings["band_assets"]["value"] = "table of role = STAC asset key"
    bindings["summaries"]["value"] = "list of tables with " + ", ".join(SUMMARY_FIELDS)
    bindings["mass_source"]["value"] = "string, or list of strings for several sources"
    bindings["index_bands"] = {"value": "table of role = [path, band number]",
                               "meaning": "bands and band_numbers in one table"}
    goals = {name: {"description": entry.get("description", ""), "checks": entry["checks"],
                    "required_bindings": sorted({b for c in entry["checks"] for b in _missing_bindings(c, {})})}
             for name, entry in sorted(profiles().items())}
    return {"project": None, "mode": "guide", "deliverables": [], "exit_code": EXIT_CODES[ADVISORY],
            "files": list(FILENAMES), "schema": SCHEMA,
            "deliverable_keys": {"name": "unique name", "outputs": "list of output paths, relative to the file",
                                 "goals": "goal names (below)", "checks": "check ids, instead of or with goals"},
            "goals": goals, "bindings": bindings, "template": TEMPLATE,
            "json": "terraproof.json holds the same keys as one JSON object (needed on Python 3.10)",
            "next": "write the file, then plan again: it lists each declaration's still-missing bindings"}


def plan(path=None, only=None, *, plugins=()) -> dict:
    """What each declaration requires and still lacks; no check runs and no project plugin code executes."""
    try:
        if not find(path).is_file():
            return guide()
    except InputError:
        return guide()
    project, deliverables = load_project(path, plugins=plugins, trust_project_plugins=False)
    base = project.parent
    rows = [{"name": d["name"], "outputs": [_relative(p, base) for p in d["outputs"]],
             "outputs_present": [Path(p).exists() for p in d["outputs"]], "goals": d["goals"], "checks": d["checks"],
             "missing_bindings": d["missing_bindings"], "conflicts": d["conflicts"], "hints": d["hints"],
             "ready": not d["missing_bindings"] and not d["conflicts"]}
            for d in _select(deliverables, only)]
    return {"project": str(project), "mode": "plan", "deliverables": rows,
            "exit_code": 0 if all(r["ready"] for r in rows) else EXIT_CODES[ADVISORY]}


def _contradicted(row: dict, deliverable: dict) -> dict:
    """A deliverable whose declaration its own sources' metadata contradicts fails, whatever its checks found:
    they were run against the declared values."""
    if deliverable["conflicts"]:
        row["findings"] = [{"check": DECLARATION, "status": "fail", "message": m} for m in deliverable["conflicts"]]             + row["findings"]
        if row["status"] not in ("missing-output", "error"):
            row.update(status="failed", grade=ADVISORY, exit_code=max(row["exit_code"], EXIT_CODES[ADVISORY]))
    return row


def verify(path=None, only=None, reports_dir=None, *, plugins=(), trust_project_plugins: bool | None = None) -> dict:
    """Check every deliverable against its declaration; the exit code is the worst deliverable's."""
    from terraproof.checks.base import FAIL, result
    from terraproof.cli import check_report
    from terraproof.evidence import to_json
    from terraproof.evidence.bundle import guard_report_destinations
    from terraproof.evidence.report import report_exit_code

    project, deliverables = load_project(path, plugins=plugins, trust_project_plugins=trust_project_plugins)
    base = project.parent
    rows = []
    reports = []
    for d in _select(deliverables, only):
        row = {"name": d["name"], "outputs": [_relative(p, base) for p in d["outputs"]], "goals": d["goals"],
               "checks": d["checks"], "missing_bindings": d["missing_bindings"], "hints": d["hints"], "findings": []}
        absent = [p for p in d["outputs"] if not Path(p).exists()]
        if absent:
            row.update(status="missing-output", grade=ADVISORY, exit_code=EXIT_CODES[ADVISORY],
                       findings=[{"check": None, "status": "missing", "message": "output not found: " + _relative(p, base)}
                                 for p in absent])
            rows.append(_contradicted(row, d))
            continue
        try:
            conflicts = [result(DECLARATION, FAIL, message, input=str(project)) for message in d["conflicts"]]
            report = check_report(d["args"], additional_checks=conflicts)
        except Exception as error:  # one unreadable deliverable is a finding, not the end of the run
            row.update(status="error", grade=ADVISORY, exit_code=EXIT_CODES[ADVISORY],
                       findings=[{"check": None, "status": "error", "message": _short(str(error), base, _paths(d))}])
            rows.append(_contradicted(row, d))
            continue
        row.update(status=report["verification"]["status"], grade=report["grade"], exit_code=report_exit_code(report),
                   findings=[{"check": c["id"], "status": c["status"], "message": _short(c["message"], base, _paths(d))}
                             for c in report["checks"] if c["status"] != "pass" and c["id"] != DECLARATION])
        if report.get("custom_checks_used"):
            row["custom_checks_used"] = True
            row["plugins"] = report.get("plugins") or []
        if reports_dir:
            target = Path(reports_dir)
            out = target / ("".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in d["name"]) + ".json")
            reports.append((out, report))
            row["report"] = str(out)
        rows.append(_contradicted(row, d))
    if reports:
        protected = [project, *(p for d in deliverables for p in _paths(d)),
                     *(record["path"] for _, report in reports for record in report["inputs"])]
        guard_report_destinations([out for out, _ in reports], protected)
        Path(reports_dir).mkdir(parents=True, exist_ok=True)
        for out, report in reports:
            out.write_text(to_json(report), encoding="utf-8", newline="\n")
    return {"project": str(project), "mode": "verify", "deliverables": rows,
            "exit_code": max(r["exit_code"] for r in rows)}


def render(summary: dict) -> str:
    """A short plain-text table for terminals and CI logs."""
    if summary["mode"] == "guide":
        lines = [f"terraproof verify --plan: no project file yet; write {' or '.join(summary['files'])}",
                 "goals (required bindings):"]
        lines += [f"  {name:<19} {', '.join(g['required_bindings'])}" for name, g in summary["goals"].items()]
        lines += ["every binding, with its meaning: --format json", "template:", summary["template"].rstrip()]
        return "\n".join(lines) + "\n"
    rows = summary["deliverables"]
    lines = [f"terraproof {summary['mode']}: {summary['project']} ({len(rows)} deliverable{'s' * (len(rows) != 1)})"]
    width = max(len(r["name"]) for r in rows)
    for r in rows:
        if summary["mode"] == "plan":
            label = "READY" if r["ready"] else "CONFLICT" if r["conflicts"] else "INCOMPLETE"
            present = sum(r["outputs_present"])
            lines.append(f"  {label:<10}  {r['name']:<{width}}  {', '.join(r['checks'])}"
                         f"  ({present}/{len(r['outputs'])} outputs present)")
        else:
            grade_str = f"{r['grade']} (custom)" if r.get("custom_checks_used") else r["grade"]
            lines.append(f"  {LABELS.get(r['status'], r['status'].upper()):<10}  {grade_str:<15}  "
                         f"{r['name']:<{width}}  {', '.join(r['outputs'])}")
            for f in r["findings"]:
                lines.append(f"              {(f['check'] or '') + ' ' if f['check'] else ''}{f['status']}: {f['message']}")
        if r["missing_bindings"]:
            lines.append(f"              missing bindings: {', '.join(r['missing_bindings'])}")
        if summary["mode"] == "plan":
            lines += [f"              conflict: {m}" for m in r["conflicts"]]
        lines += [f"              hint: {m}" for m in r.get("hints", [])]
    if summary["mode"] == "plan":
        ready = sum(r["ready"] for r in rows)
        lines.append(f"{ready} of {len(rows)} declarations complete")
    else:
        counts = {}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        lines.append(", ".join(f"{n} {status}" for status, n in sorted(counts.items())) + f"; exit {summary['exit_code']}")
    return "\n".join(lines) + "\n"

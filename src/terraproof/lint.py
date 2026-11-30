"""Static linter for common silent geospatial mistakes in Python scripts and Jupyter notebooks.

Scripts and ``.ipynb`` notebook code cells are parsed with ``ast`` (JSON-decoded for notebooks)
and never imported, compiled to bytecode or run. The rules are name and literal heuristics, so a
finding is a prompt to review the line, not proof of a bug, and a clean scan does not show the
code is correct.

- ``TP001`` (error): metric operation (buffer/area/length/distance) on EPSG:4326 or EPSG:3857 data.
- ``TP002`` (error): continuous resampling (bilinear/cubic/average/lanczos) on categorical/QA/mask data.
- ``TP003`` (warning): ``set_crs(..., allow_override=True)`` relabels metadata without transforming coordinates.
- ``TP004`` (error): arithmetic ``mean`` directly on dB backscatter arrays/variables.
- ``TP005`` (error): credential-bearing or signed URL query strings embedded in source literals.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from terraproof._common import InputError

SCHEMA_VERSION = "terraproof.lint/0.1"
# Folders a directory scan never enters (environments, caches, VCS metadata, build output).
SKIPPED_DIRS = frozenset({".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
                          ".mypy_cache", ".ruff_cache", ".ipynb_checkpoints", "dist", "build"})
PYTHON_CELL_MAGICS = frozenset({"time", "timeit", "capture", "prun", "debug", "python", "python3"})

UNSAFE_METRIC_CRS = frozenset({"4326", "epsg:4326", "crs84", "ogc:crs84", "3857", "epsg:3857", "900913", "epsg:900913"})
METRIC_METHODS = frozenset({"buffer", "distance"})
METRIC_ATTRS = frozenset({"area", "length"})

CONTINUOUS_RESAMPLING = frozenset({"bilinear", "cubic", "cubic_spline", "lanczos", "average", "gauss"})
CATEGORICAL_HINTS = ("scl", "qa", "qa_pixel", "mask", "landcover", "lulc", "class", "classes", "category", "categorical")
DB_HINTS = ("_db", "db_", "decibel", "sigma0_db", "gamma0_db", "beta0_db", "backscatter_db")

CREDENTIAL_KEYS = frozenset({
    "sig", "signature", "token", "access_token", "api_key", "apikey", "credential", "awsaccesskeyid",
})
URL_PATTERN = re.compile(r"(?:https?|s3)://[^\s\"'<>]+", flags=re.IGNORECASE)

RULE_MESSAGES_AR = {
    "TP001": "عملية قياس مترية على نظام إحداثيات غير مناسب (EPSG:4326 أو Web Mercator EPSG:3857)؛ أعد الإسقاط إلى نظام متري محلي أو متساوي المساحات أولاً.",
    "TP002": "إعادة تشكيل مستمرة (bilinear/cubic/average) على طبقة فئوية أو قناع سحب/جودة؛ استخدم nearest أو mode.",
    "TP003": "استخدام set_crs(..., allow_override=True) يغيّر تعريف الإحداثيات فقط دون تحويل القيم؛ استخدم to_crs() لإعادة الإسقاط.",
    "TP004": "حساب متوسط حسابي مباشر على قيم SAR بالديسيبل (dB)؛ حوّل إلى القدرة الخطية 10**(dB/10) قبل المتوسط ثم أعد التحويل إلى dB.",
    "TP005": "رابط موقّع أو يحتوي بيانات اعتماد/توكن مكتوب مباشرة داخل الكود؛ استخدم رابطاً غير موقّع ووقّعه وقت القراءة فقط.",
}


def _normalise_crs_literal(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant):
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return str(node.value)
        if isinstance(node.value, str):
            return node.value.strip().lower()
    return None


def _crs_arg_from_call(call: ast.Call) -> str | None:
    if call.args:
        val = _normalise_crs_literal(call.args[0])
        if val is not None:
            return val
    for kw in call.keywords:
        if kw.arg in ("crs", "epsg"):
            val = _normalise_crs_literal(kw.value)
            if val is not None:
                return val
    return None


def _name_of(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and node.attr == "geometry":
        return _name_of(node.value)
    return None


def _names_in(node: ast.AST) -> list[str]:
    names: list[str] = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.append(sub.id.lower())
        elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            names.append(sub.value.lower())
    return names


def _has_hint(texts: list[str], hints: tuple[str, ...]) -> bool:
    for text in texts:
        tokens = re.split(r"[^a-z0-9]+", text)
        for hint in hints:
            if "_" in hint:
                if hint in text:
                    return True
            elif hint in tokens:
                return True
    return False


def _has_db_hint(texts: list[str]) -> bool:
    for text in texts:
        if any(hint in text for hint in DB_HINTS):
            return True
        if text == "db":
            return True
    return False


def _resampling_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute):
        return node.attr.lower()
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.strip().lower()
    return None


def _has_credential_url(text: str) -> bool:
    for url in URL_PATTERN.findall(text):
        try:
            parts = urlsplit(url)
            keys = {key.lower() for key, _ in parse_qsl(parts.query, keep_blank_values=True)}
            if parts.username is not None or parts.password is not None or any(
                key in CREDENTIAL_KEYS or key.startswith(("x-amz-", "x-goog-")) for key in keys
            ):
                return True
        except ValueError:
            continue
    return False


class _GeoVisitor(ast.NodeVisitor):
    def __init__(self, path: str, *, cell: int | None = None) -> None:
        self.path = path
        self.cell = cell
        self.findings: list[dict[str, Any]] = []
        self.unsafe_crs_vars: dict[str, str] = {}

    def _add(self, rule_id: str, severity: str, lineno: int, message: str) -> None:
        finding: dict[str, Any] = {
            "rule_id": rule_id,
            "severity": severity,
            "path": self.path,
            "line": lineno,
            "message": message,
        }
        if self.cell is not None:
            finding["cell"] = self.cell
            finding["location"] = f"cell {self.cell}, line {lineno}"
        self.findings.append(finding)

    def _record_crs_assignment(self, target_name: str, value: ast.AST) -> None:
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute):
            method = value.func.attr
            if method in ("to_crs", "set_crs"):
                crs_val = _crs_arg_from_call(value)
                if crs_val in UNSAFE_METRIC_CRS:
                    self.unsafe_crs_vars[target_name] = crs_val.upper()
                elif crs_val is not None:
                    self.unsafe_crs_vars.pop(target_name, None)
                return
            if method in ("GeoDataFrame",):
                crs_val = _crs_arg_from_call(value)
                if crs_val in UNSAFE_METRIC_CRS:
                    self.unsafe_crs_vars[target_name] = crs_val.upper()
                return
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "GeoDataFrame":
            crs_val = _crs_arg_from_call(value)
            if crs_val in UNSAFE_METRIC_CRS:
                self.unsafe_crs_vars[target_name] = crs_val.upper()

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Name):
                self._record_crs_assignment(target.id, node.value)
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in METRIC_ATTRS:
            var = _name_of(node.value)
            if var and var in self.unsafe_crs_vars:
                crs_label = self.unsafe_crs_vars[var]
                self._add(
                    "TP001",
                    "error",
                    node.lineno,
                    f"Metric attribute '.{node.attr}' accessed on '{var}' in unsafe CRS {crs_label}; "
                    "reproject to a local projected or equal-area CRS first.",
                )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Attribute):
            method = func.attr

            # TP001: metric method on unsafe CRS var or chained .to_crs(3857/4326).buffer(...)
            if method in METRIC_METHODS:
                var = _name_of(func.value)
                if var and var in self.unsafe_crs_vars:
                    crs_label = self.unsafe_crs_vars[var]
                    self._add(
                        "TP001",
                        "error",
                        node.lineno,
                        f"Metric method '.{method}()' called on '{var}' in unsafe CRS {crs_label}; "
                        "reproject to a local projected or equal-area CRS first.",
                    )
                elif (
                    isinstance(func.value, ast.Call)
                    and isinstance(func.value.func, ast.Attribute)
                    and func.value.func.attr in ("to_crs", "set_crs")
                ):
                    chained = _crs_arg_from_call(func.value)
                    if chained in UNSAFE_METRIC_CRS:
                        self._add(
                            "TP001",
                            "error",
                            node.lineno,
                            f"Metric method '.{method}()' chained on unsafe CRS {chained.upper()}; "
                            "reproject to a local projected or equal-area CRS first.",
                        )

            # TP003: set_crs(..., allow_override=True)
            if method == "set_crs":
                for kw in node.keywords:
                    if kw.arg == "allow_override" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        self._add(
                            "TP003",
                            "warning",
                            node.lineno,
                            "set_crs(..., allow_override=True) relabels CRS metadata without transforming coordinates; "
                            "use to_crs() to reproject.",
                        )

            # TP004: arithmetic mean directly on dB SAR variables
            if method in ("mean", "nanmean"):
                targets: list[str] = []
                if isinstance(func.value, ast.Name) and func.value.id in ("np", "numpy"):
                    if node.args:
                        targets = _names_in(node.args[0])
                else:
                    targets = _names_in(func.value)
                if targets and _has_db_hint(targets):
                    self._add(
                        "TP004",
                        "error",
                        node.lineno,
                        f"Arithmetic '.{method}()' called directly on decibel SAR data; convert to linear power "
                        "(10**(dB/10)), average, then convert back to dB.",
                    )

        # TP002: continuous resampling on categorical/QA/mask data
        resampling_method: str | None = None
        for kw in node.keywords:
            if kw.arg == "resampling":
                resampling_method = _resampling_name(kw.value)
        if resampling_method in CONTINUOUS_RESAMPLING:
            arg_names = _names_in(node)
            if _has_hint(arg_names, CATEGORICAL_HINTS):
                self._add(
                    "TP002",
                    "error",
                    node.lineno,
                    f"Continuous resampling '{resampling_method}' used on categorical/QA/mask data; "
                    "use 'nearest' or 'mode' so class codes or bitmasks are not blended.",
                )

        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and _has_credential_url(node.value):
            self._add(
                "TP005",
                "error",
                node.lineno,
                "Credential-bearing or signed URL literal found in source code; store an unsigned URL and sign at read time.",
            )


_HELP_QUERY_RE = re.compile(r"^(?:\?{1,2}\s*[A-Za-z_][A-Za-z0-9_.]*|[A-Za-z_][A-Za-z0-9_.]*\?{1,2})$")


def _advance_line_state(
    line: str,
    paren_depth: int,
    multiline_quote: str | None,
) -> tuple[int, str | None, bool]:
    """Track open brackets, triple-quoted strings, and trailing line-continuation backslash."""
    i = 0
    n = len(line)
    in_single: str | None = None
    saw_comment = False

    while i < n:
        ch = line[i]
        if multiline_quote is not None:
            if ch == "\\":
                i += 2
                continue
            if line.startswith(multiline_quote, i):
                multiline_quote = None
                i += 3
                continue
            i += 1
            continue

        if in_single is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == in_single:
                in_single = None
            i += 1
            continue

        if ch == "#":
            saw_comment = True
            break
        if line.startswith('"""', i) or line.startswith("'''", i):
            multiline_quote = line[i:i + 3]
            i += 3
            continue
        if ch in ('"', "'"):
            in_single = ch
            i += 1
            continue
        if ch in "([{":
            paren_depth += 1
        elif ch in ")]}":
            paren_depth = max(0, paren_depth - 1)
        i += 1

    if multiline_quote is not None or saw_comment:
        line_continued = False
    else:
        trimmed = line.rstrip(" \t\r")
        trailing_slashes = 0
        for ch in reversed(trimmed):
            if ch == "\\":
                trailing_slashes += 1
            else:
                break
        line_continued = (trailing_slashes % 2) == 1

    return paren_depth, multiline_quote, line_continued


def _is_ipython_statement(stripped: str) -> bool:
    """Whether *stripped* (known to be at statement start) is an IPython magic, shell escape, or help query."""
    if not stripped or stripped.startswith("#"):
        return False
    if stripped.startswith("%"):
        return True
    if stripped.startswith("!") and not stripped.startswith("!="):
        return True
    return bool(_HELP_QUERY_RE.match(stripped))


def _sanitise_notebook_cell(source: str) -> str | None:
    """Strip IPython magics/shell escapes only at statement boundaries, preserving exact 1-based line numbers.

    Continuation lines (inside open brackets/parens, after a trailing backslash, or inside a
    triple-quoted string) are never stripped. Non-Python cell magics (e.g. ``%%bash``) return ``None``.
    """
    raw_lines = source.splitlines()
    if not raw_lines:
        return ""
    first_nonempty = next((idx for idx, line in enumerate(raw_lines) if line.strip()), None)
    if first_nonempty is None:
        return ""
    header = raw_lines[first_nonempty].strip()
    if header.startswith("%%"):
        magic_name = header[2:].split()[0].lower() if header[2:].strip() else ""
        if magic_name not in PYTHON_CELL_MAGICS:
            return None
        raw_lines[first_nonempty] = ""

    cleaned: list[str] = []
    paren_depth = 0
    multiline_quote: str | None = None
    line_continued = False

    for line in raw_lines:
        at_statement_start = multiline_quote is None and paren_depth == 0 and not line_continued
        stripped = line.lstrip()
        if at_statement_start and _is_ipython_statement(stripped):
            indent = line[:len(line) - len(stripped)]
            cleaned.append(f"{indent}pass" if indent else "")
            line_continued = False
            continue
        cleaned.append(line)
        paren_depth, multiline_quote, line_continued = _advance_line_state(
            line, paren_depth, multiline_quote
        )
    return "\n".join(cleaned) + ("\n" if source.endswith("\n") else "")


def lint_source(source: str, path: str = "<string>") -> list[dict[str, Any]]:
    """Lint Python source text and return sorted findings."""
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        raise InputError(f"cannot parse {path}: {exc}") from exc
    visitor = _GeoVisitor(path)
    visitor.visit(tree)
    return sorted(visitor.findings, key=lambda item: (item["path"], item["line"], item["rule_id"], item["message"]))


def lint_notebook(source: str | dict[str, Any], path: str = "<notebook>") -> dict[str, Any]:
    """Lint code cells of a Jupyter notebook (.ipynb) in order without executing any code.

    Returns ``{"findings": [...], "cells_skipped": [...]}``.
    ``cell`` is the 1-based index in ``notebook["cells"]`` and ``line`` is the 1-based line
    number inside that cell; findings also include ``location`` formatted as ``cell N, line M``.
    A code cell that fails to parse is recorded in ``cells_skipped`` (with cell number and reason)
    and linting continues with the remaining cells. CRS variable assignments carry across cells.
    """
    if isinstance(source, str):
        try:
            doc = json.loads(source)
        except json.JSONDecodeError as exc:
            raise InputError(f"cannot parse notebook JSON {path}: {exc}") from exc
    else:
        doc = source
    if not isinstance(doc, dict) or not isinstance(doc.get("cells"), list):
        raise InputError(f"invalid notebook structure (expected JSON object with 'cells' list): {path}")

    visitor = _GeoVisitor(path)
    cells_skipped: list[dict[str, Any]] = []
    for cell_no, cell in enumerate(doc["cells"], start=1):
        if not isinstance(cell, dict) or cell.get("cell_type") != "code":
            continue
        raw_source = cell.get("source", "")
        if isinstance(raw_source, list):
            if not all(isinstance(part, str) for part in raw_source):
                cells_skipped.append({"cell": cell_no, "reason": "invalid code cell source list"})
                continue
            cell_text = "".join(raw_source)
        elif isinstance(raw_source, str):
            cell_text = raw_source
        else:
            cells_skipped.append({"cell": cell_no, "reason": "invalid code cell source type"})
            continue

        sanitised = _sanitise_notebook_cell(cell_text)
        if sanitised is None or not sanitised.strip():
            continue
        try:
            tree = ast.parse(sanitised, filename=f"{path} (cell {cell_no})")
        except SyntaxError as exc:
            cells_skipped.append({"cell": cell_no, "reason": f"SyntaxError: {exc.msg} (line {exc.lineno})"})
            continue
        visitor.cell = cell_no
        visitor.visit(tree)

    findings = sorted(
        visitor.findings,
        key=lambda item: (item["path"], item.get("cell", 0), item["line"], item["rule_id"], item["message"]),
    )
    return {"findings": findings, "cells_skipped": cells_skipped}


def lint_paths(paths: list[str | Path]) -> dict[str, Any]:
    """Lint one or more Python scripts, Jupyter notebooks (.ipynb), or directories recursively."""
    files: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            raise InputError(f"file or directory not found: {raw}")
        if p.is_dir():
            discovered = [
                f for pattern in ("*.py", "*.ipynb") for f in p.rglob(pattern)
                if not SKIPPED_DIRS.intersection(f.relative_to(p).parts[:-1])
            ]
            files.extend(sorted(discovered, key=lambda f: f.as_posix()))
        elif p.is_file():
            files.append(p)
        else:
            raise InputError(f"unsupported path: {raw}")

    findings: list[dict[str, Any]] = []
    cells_skipped: list[dict[str, Any]] = []
    for file_path in files:
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise InputError(f"cannot read {file_path} as UTF-8 text: {exc}") from exc
        if file_path.suffix.lower() == ".ipynb":
            nb_res = lint_notebook(text, path=str(file_path))
            findings.extend(nb_res["findings"])
            for skipped in nb_res["cells_skipped"]:
                cells_skipped.append({"path": str(file_path), **skipped})
        else:
            findings.extend(lint_source(text, path=str(file_path)))

    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings = sum(1 for f in findings if f["severity"] == "warning")
    exit_code = 3 if errors else (2 if warnings else 0)
    return {
        "schema_version": SCHEMA_VERSION,
        "files_scanned": len(files),
        "error_count": errors,
        "warning_count": warnings,
        "exit_code": exit_code,
        "findings": findings,
        "cells_skipped": cells_skipped,
    }


def _format_line(item: dict[str, Any], *, lang: str) -> str:
    if "cell" in item:
        if lang == "ar":
            return f"خلية {item['cell']}، سطر {item['line']}"
        return f"cell {item['cell']}, line {item['line']}"
    return str(item["line"])


def render_lint_markdown(report: dict[str, Any], *, lang: str = "en") -> str:
    if lang not in ("en", "ar"):
        raise InputError(f"unsupported language: {lang!r}")
    skipped = report.get("cells_skipped") or []
    if lang == "ar":
        lines = [
            "# تقرير فحص الكود الجغرافي Terraproof",
            "",
            f"- الملفات المفحوصة: `{report['files_scanned']}`",
            f"- الأخطاء: `{report['error_count']}` | التحذيرات: `{report['warning_count']}`",
        ]
        if skipped:
            lines.append(f"- الخلايا المتخطاة لخطأ في التحليل النحوي: `{len(skipped)}`")
        lines.append("")
        if not report["findings"]:
            lines.append("لم يتم العثور على مشاكل جغرافية ساكنة.")
        else:
            lines += ["| القاعدة | الخطورة | الملف | السطر | الرسالة |", "|---|---|---|---|---|"]
            sev_ar = {"error": "خطأ", "warning": "تحذير"}
            for item in report["findings"]:
                msg = RULE_MESSAGES_AR.get(item["rule_id"], item["message"])
                lines.append(
                    f"| `{item['rule_id']}` | {sev_ar.get(item['severity'], item['severity'])} "
                    f"| `{item['path']}` | {_format_line(item, lang='ar')} | {msg} |"
                )
        if skipped:
            lines += ["", "## الخلايا المتخطاة", ""]
            for entry in skipped:
                lines.append(f"- `{entry['path']}` (خلية {entry['cell']}): {entry['reason']}")
        return "\n".join(lines) + "\n"

    lines = [
        "# Terraproof geospatial code lint report",
        "",
        f"- Files scanned: `{report['files_scanned']}`",
        f"- Errors: `{report['error_count']}` | Warnings: `{report['warning_count']}`",
    ]
    if skipped:
        lines.append(f"- Unparseable notebook cells skipped: `{len(skipped)}`")
    lines.append("")
    if not report["findings"]:
        lines.append("No geospatial static lint issues found.")
    else:
        lines += ["| Rule | Severity | File | Line | Message |", "|---|---|---|---|---|"]
        for item in report["findings"]:
            lines.append(
                f"| `{item['rule_id']}` | {item['severity']} | `{item['path']}` | {_format_line(item, lang='en')} | {item['message']} |"
            )
    if skipped:
        lines += ["", "## Skipped cells", ""]
        for entry in skipped:
            lines.append(f"- `{entry['path']}` (cell {entry['cell']}): {entry['reason']}")
    return "\n".join(lines) + "\n"


def to_lint_json(report: dict[str, Any]) -> str:
    return json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n"

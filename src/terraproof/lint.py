"""Static linter for common silent geospatial mistakes in Python scripts and Jupyter notebooks.

Scripts and ``.ipynb`` notebook code cells are parsed with ``ast`` (JSON-decoded for notebooks)
and never imported, compiled to bytecode or run. The rules are name and literal heuristics, so a
finding is a prompt to review the line, not proof of a bug, and a clean scan does not show the
code is correct.

Default rules:
- ``TP001`` (error): metric operation (buffer/area/length/distance) on EPSG:4326 or EPSG:3857 data.
- ``TP002`` (error): continuous resampling (bilinear/cubic/average/lanczos) on categorical/QA/mask data.
- ``TP004`` (error): arithmetic ``mean`` directly on dB backscatter arrays/variables.
- ``TP005`` (error): credential-bearing or signed URL query strings embedded in source literals.
- ``TP006`` (error): Sentinel-2 baseline-04.00 BOA offset mismatch for an explicitly identified catalog
  (subtracting 1000 / 0.1, applying STAC ``raster:bands`` offset, ``rescale=True`` or default
  ``stackstac.stack(...)``, or relying on an unsafe ``boa_offset_applied`` guard on Earth Search v1
  ``sentinel-2-l2a``; or omitting the offset when scaling or computing raw-DN normalized indices on
  Planetary Computer post-04.00 / relative recent-window searches). Silent for ``mask_and_scale=True``
  (GeoTIFF header only), ``sentinel-2-c1-l2a``, collection-branched blocks, fixed pre-2022-01-25 search
  ranges, or when the catalog/period is unknown or ambiguous.
- ``TP007`` (error): ``mean``/``sum`` statistics on a Sentinel-2 band read in the same file/notebook
  without masking DN 0 / nodata.
- ``TP008`` (error): authority-order WGS 84 transformer used as a Shapely x/y geometry callback.

Opt-in rules (enable with ``--include-rule``):
- ``TP003`` (warning): ``set_crs(..., allow_override=True)`` relabels metadata without transforming
  coordinates. Removed from the default rule set after Phase 13 (4/4 flags in real public code were
  deliberate CRS label repairs, 0% precision); even when enabled, intentional repairs (coordinate
  bounds / +/-180 checks or a subsequent ``to_crs()``) are not flagged.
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
DEFAULT_RULES = frozenset({"TP001", "TP002", "TP004", "TP005", "TP006", "TP007", "TP008"})
OPT_IN_RULES = frozenset({"TP003"})
ALL_RULES = DEFAULT_RULES | OPT_IN_RULES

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

# Sentinel-2 catalog, band, and date patterns (used only for high-precision TP006 / TP007).
_ES_V1_RE = re.compile(r"earth-search\.aws\.element84\.com/v1\b", flags=re.IGNORECASE)
_ES_C1_L2A_RE = re.compile(r"\bsentinel-2-c1-l2a\b", flags=re.IGNORECASE)
_PC_CATALOG_RE = re.compile(r"planetarycomputer\.microsoft\.com|planetary_computer", flags=re.IGNORECASE)
_S2_L2A_COLLECTION_RE = re.compile(r"\bsentinel-2-l2a\b", flags=re.IGNORECASE)
_POST04_DATE_RE = re.compile(
    r"(?:202[3-9]-\d{2}(?:-\d{2})?"
    r"|2022-(?:0[2-9]|1[0-2])(?:-\d{2})?"
    r"|2022-01-(?:2[5-9]|3[01])"
    r"|S2[ABC]_MSIL2A_202[3-9]\d{4}"
    r"|S2[ABC]_MSIL2A_2022(?:0[2-9]|1[0-2])\d{2}"
    r"|S2[ABC]_MSIL2A_202201(?:2[5-9]|3[01])"
    r"|\b0[45]\.\d{2}\b)",
    flags=re.IGNORECASE,
)
_PRE04_DATE_RE = re.compile(
    r"(?:201[5-9]-\d{2}(?:-\d{2})?"
    r"|202[01]-\d{2}(?:-\d{2})?"
    r"|2022-01-(?:0[1-9]|1\d|2[0-4])"
    r"|S2[ABC]_MSIL2A_20(?:1[5-9]|2[01])\d{4}"
    r"|S2[ABC]_MSIL2A_202201(?:0[1-9]|1\d|2[0-4])"
    r"|\b0[123]\.\d{2}\b)",
    flags=re.IGNORECASE,
)
_PRE04_YEAR_ONLY_RE = re.compile(
    r"^\s*(?:201[5-9]|202[01])(?:\s*/\s*(?:201[5-9]|202[01]))?\s*$"
)
_OPEN_ENDED_RANGE_RE = re.compile(r"/\s*(?:\.\.)?\s*$")
_RELATIVE_RECENT_RE = re.compile(
    r"\b(?:last|past)\s+(?:\d+\s+)?(?:day|days|week|weeks|month|months|year|years)\b",
    flags=re.IGNORECASE,
)
_OFFSET_GUARD_TOKENS = (
    "boa_offset_applied",
    "boa_add_offset",
    "processing_baseline",
    "raster:bands",
)
_OFFSET_META_KEYS = frozenset({"offset", "raster:offset", "boa_add_offset"})
_NOW_TODAY_METHODS = frozenset({"now", "utcnow", "today"})
_NOW_TODAY_RECEIVERS = frozenset({"datetime", "date", "dt", "timestamp", "pd", "pandas", "pendulum", "arrow"})
_TIMEDELTA_NAMES = frozenset({"timedelta", "relativedelta"})
_S2_NON_REFLECTANCE_RE = re.compile(
    r"(?:^|[^a-z0-9])(?:scl|qa|qa_pixel|mask|aot|wvp|tci|clm|cld|snw|visual|preview|thumbnail)(?:[^a-z0-9]|$)",
    flags=re.IGNORECASE,
)
_S2_RASTER_FILE_RE = re.compile(
    r"(?:(?:^|[/\\])S2[ABC]_[A-Za-z0-9_.-]+|sentinel[-_]?2|(?:^|[/\\_.-])B(?:0[1-9]|1[0-2]|8A)(?:_(?:10|20|60)m)?)\.(?:tif|tiff|jp2|img|vrt)$",
    flags=re.IGNORECASE,
)
_S2_REFLECTANCE_ASSET_KEYS = frozenset({
    "b01", "b02", "b03", "b04", "b05", "b06", "b07", "b08", "b8a", "b09", "b11", "b12",
    "coastal", "blue", "green", "red", "rededge1", "rededge2", "rededge3", "nir", "nir08", "nir09", "swir16", "swir22",
})
_S2_VAR_HINTS = (
    "b01", "b02", "b03", "b04", "b05", "b06", "b07", "b08", "b8a", "b09", "b11", "b12",
    "red", "green", "blue", "nir", "swir", "band", "bands", "refl", "reflectance", "dn", "s2", "sentinel",
    "cube", "stack", "data", "arr", "img", "scene", "ds", "da",
)
_STAT_METHODS = frozenset({"mean", "nanmean", "sum", "nansum"})

RULE_MESSAGES_AR = {
    "TP001": "عملية قياس مترية على نظام إحداثيات غير مناسب (EPSG:4326 أو Web Mercator EPSG:3857)؛ أعد الإسقاط إلى نظام متري محلي أو متساوي المساحات أولاً.",
    "TP002": "إعادة تشكيل مستمرة (bilinear/cubic/average) على طبقة فئوية أو قناع سحب/جودة؛ استخدم nearest أو mode.",
    "TP003": "استخدام set_crs(..., allow_override=True) يغيّر تعريف الإحداثيات فقط دون تحويل القيم؛ استخدم to_crs() لإعادة الإسقاط.",
    "TP004": "حساب متوسط حسابي مباشر على قيم SAR بالديسيبل (dB)؛ حوّل إلى القدرة الخطية 10**(dB/10) قبل المتوسط ثم أعد التحويل إلى dB.",
    "TP005": "رابط موقّع أو يحتوي بيانات اعتماد/توكن مكتوب مباشرة داخل الكود؛ استخدم رابطاً غير موقّع ووقّعه وقت القراءة فقط.",
    "TP006": "تعارض في تطبيق إزاحة Sentinel-2 baseline 04.00 (−1000 DN / −0.1): إما أنها طُبّقت على بيانات Earth Search v1 التي أزالت الإزاحة مسبقاً، أو أُهملت مع مشاهد Planetary Computer بعد 04.00.",
    "TP007": "حساب إحصاء (mean/sum) على نطاق Sentinel-2 مقروء في نفس الملف دون قناع لقيم DN 0 (nodata)؛ احجب القيمة 0 أو اقرأ بـ masked=True قبل الحساب.",
    "TP008": "تحويل WGS 84 مستخدم على هندسة بترتيب x/y دون always_xy=True؛ اضبط ترتيب المحاور قبل تحويل الهندسة.",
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


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted_name(node.value)}.{node.attr}"
    return ""


def _authority_order_transformer(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return False
    if node.func.attr != "from_crs" or _dotted_name(node.func.value) not in ("Transformer", "pyproj.Transformer"):
        return False
    keywords = {kw.arg: kw.value for kw in node.keywords}
    if None in keywords:  # unknown **kwargs may set always_xy
        return False
    xy_order = keywords.get("always_xy", node.args[2] if len(node.args) > 2 else ast.Constant(False))
    if not isinstance(xy_order, ast.Constant) or xy_order.value is not False:
        return False
    endpoints = [*node.args[:2], keywords.get("crs_from"), keywords.get("crs_to")]
    return any(_normalise_crs_literal(value) in ("4326", "epsg:4326") for value in endpoints)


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


def _normalise_rules(include_rules: set[str] | list[str] | tuple[str, ...] | None) -> frozenset[str]:
    if not include_rules:
        return DEFAULT_RULES
    requested = {str(r).strip().upper() for r in include_rules if str(r).strip()}
    unknown = sorted(requested - ALL_RULES)
    if unknown:
        raise InputError(f"unknown lint rule(s): {', '.join(unknown)}; known: {', '.join(sorted(ALL_RULES))}")
    return DEFAULT_RULES | frozenset(requested)


def _numeric_value(node: ast.AST) -> float | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        inner = _numeric_value(node.operand)
        if inner is not None:
            return -inner if isinstance(node.op, ast.USub) else inner
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Mult, ast.Pow)):
        left = _numeric_value(node.left)
        right = _numeric_value(node.right)
        if left is not None and right is not None:
            if isinstance(node.op, ast.Div):
                return (left / right) if right != 0.0 else None
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Pow) and abs(left) <= 1e6 and abs(right) <= 12:
                return float(left ** right)
    return None


def _is_close(value: float | None, target: float, tol: float = 1e-9) -> bool:
    return value is not None and abs(value - target) <= tol * max(1.0, abs(target))


def _has_true_kwarg(call: ast.Call, names: tuple[str, ...]) -> bool:
    for kw in call.keywords:
        if kw.arg in names and isinstance(kw.value, ast.Constant) and kw.value.value is True:
            return True
    return False


def _is_s2_reflectance_path(text: str) -> bool:
    if not text or _S2_NON_REFLECTANCE_RE.search(text):
        return False
    return bool(_S2_RASTER_FILE_RE.search(text))


def _is_s2_scale_binop(node: ast.BinOp) -> bool:
    if isinstance(node.op, ast.Div):
        return _is_close(_numeric_value(node.right), 10000.0)
    if isinstance(node.op, ast.Mult):
        return _is_close(_numeric_value(node.right), 0.0001) or _is_close(_numeric_value(node.left), 0.0001)
    return False


def _is_offset_binop(node: ast.BinOp, magnitude: float) -> bool:
    if isinstance(node.op, ast.Sub):
        return _is_close(_numeric_value(node.right), magnitude)
    if isinstance(node.op, ast.Add):
        return _is_close(_numeric_value(node.right), -magnitude) or _is_close(_numeric_value(node.left), -magnitude)
    return False


def _is_offset_augassign(node: ast.AugAssign, magnitude: float) -> bool:
    if isinstance(node.op, ast.Sub):
        return _is_close(_numeric_value(node.value), magnitude)
    if isinstance(node.op, ast.Add):
        return _is_close(_numeric_value(node.value), -magnitude)
    return False


def _is_scale_augassign(node: ast.AugAssign) -> bool:
    if isinstance(node.op, ast.Div):
        return _is_close(_numeric_value(node.value), 10000.0)
    if isinstance(node.op, ast.Mult):
        return _is_close(_numeric_value(node.value), 0.0001)
    return False


def _expr_has_s2_scale(node: ast.AST) -> bool:
    return any(isinstance(sub, ast.BinOp) and _is_s2_scale_binop(sub) for sub in ast.walk(node))


def _expr_has_s2_hint(node: ast.AST, tracked_vars: set[str]) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            if sub.id in tracked_vars:
                return True
            if _has_hint([sub.id.lower()], _S2_VAR_HINTS):
                return True
        elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            low = sub.value.lower()
            if low in _S2_REFLECTANCE_ASSET_KEYS or _is_s2_reflectance_path(sub.value):
                return True
    return False


def _is_plain_index(slice_node: ast.AST) -> bool:
    """True for numeric/slice/ellipsis/string-band indexing (e.g. arr[0], arr[:, :]), False for boolean masks."""
    if isinstance(slice_node, (ast.Slice, ast.Constant)):
        return True
    if isinstance(slice_node, ast.UnaryOp) and isinstance(slice_node.op, (ast.UAdd, ast.USub)):
        return isinstance(slice_node.operand, ast.Constant)
    if isinstance(slice_node, ast.Tuple):
        return all(_is_plain_index(elt) for elt in slice_node.elts)
    return False


def _expr_masks_nodata(node: ast.AST) -> bool:
    """Return True if *node* applies masking or zero/nodata filtering."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            func = sub.func
            attr = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")
            if attr in (
                "where", "masked_equal", "masked_values", "masked_where", "masked_less_equal",
                "masked_less", "masked_invalid", "masked_inside", "masked_outside", "mask", "notnull", "dropna",
            ):
                return True
            if attr == "array" and any(kw.arg == "mask" for kw in sub.keywords):
                return True
            if attr in ("read", "open_rasterio") and _has_true_kwarg(sub, ("masked", "mask_and_scale")):
                return True
        elif isinstance(sub, ast.Subscript) and not _is_plain_index(sub.slice):
            return True
    return False


def _is_boolean_expr(node: ast.AST) -> bool:
    if isinstance(node, (ast.Compare, ast.BoolOp)):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.Invert)):
        return True
    return False


def _is_s2_open_arg(node: ast.AST, s2_path_vars: set[str], has_s2_context: bool) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return _is_s2_reflectance_path(node.value)
    if isinstance(node, ast.Name):
        return node.id in s2_path_vars
    if isinstance(node, ast.Call):
        # Path("S2A_B04.tif") / os.path.join(...) / str(...)
        if any(_is_s2_open_arg(arg, s2_path_vars, has_s2_context) for arg in node.args):
            return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        # base_dir / "S2A_B04.tif"
        return _is_s2_open_arg(node.right, s2_path_vars, has_s2_context) or _is_s2_open_arg(
            node.left, s2_path_vars, has_s2_context
        )
    if isinstance(node, ast.JoinedStr):
        joined = "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
        if _is_s2_reflectance_path(joined):
            return True
    # STAC item.assets["B04"].href, item.assets.get("B04").href, or item.assets[band].href
    if has_s2_context and isinstance(node, ast.Attribute) and node.attr == "href":
        base = node.value
        if isinstance(base, ast.Name) and base.id in s2_path_vars:
            return True
        if isinstance(base, ast.Subscript):
            if isinstance(base.slice, ast.Constant) and isinstance(base.slice.value, str):
                key = base.slice.value.strip().lower()
                if key in _S2_REFLECTANCE_ASSET_KEYS and not _S2_NON_REFLECTANCE_RE.search(key):
                    return True
            elif isinstance(base.value, ast.Attribute) and base.value.attr == "assets":
                return True
        elif isinstance(base, ast.Call) and isinstance(base.func, ast.Attribute) and base.func.attr == "get":
            if base.args and isinstance(base.args[0], ast.Constant) and isinstance(base.args[0].value, str):
                key = base.args[0].value.strip().lower()
                if key in _S2_REFLECTANCE_ASSET_KEYS and not _S2_NON_REFLECTANCE_RE.search(key):
                    return True
    # STAC asset lookup itself: asset = item.assets["B04"]
    if has_s2_context and isinstance(node, ast.Subscript):
        if isinstance(node.value, ast.Attribute) and node.value.attr == "assets":
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                key = node.slice.value.strip().lower()
                if key in _S2_REFLECTANCE_ASSET_KEYS and not _S2_NON_REFLECTANCE_RE.search(key):
                    return True
    return False


def _is_collection_branch_test(test: ast.AST) -> bool:
    """Return True ONLY if an `if` / ternary condition branches on a Sentinel-2 collection ID
    string (e.g. 'sentinel-2-l2a', 'sentinel-2-c1-l2a') or `.collection_id`."""
    for sub in ast.walk(test):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            low = sub.value.lower()
            if "sentinel-2-c1-l2a" in low or "sentinel-2-l2a" in low or "c1-l2a" in low:
                return True
        elif isinstance(sub, ast.Attribute) and sub.attr.lower() == "collection_id":
            return True
    return False


def _is_stackstac_stack_call(
    call: ast.Call,
    stackstac_aliases: set[str],
    stack_fn_aliases: set[str],
) -> bool:
    """Return True if *call* invokes `stackstac.stack(...)` (including imported aliases)."""
    func = call.func
    if isinstance(func, ast.Attribute) and func.attr == "stack":
        if isinstance(func.value, ast.Name) and func.value.id in stackstac_aliases:
            return True
    if isinstance(func, ast.Name) and func.id in stack_fn_aliases:
        return True
    return False


def _stackstac_uses_rescale(call: ast.Call) -> bool:
    """`stackstac.stack` defaults to `rescale=True` (verified on stackstac 0.5.0/0.5.1).

    Return True if `rescale=` is omitted or explicitly `True`; return False for `rescale=False`
    or a dynamic variable expression.
    """
    for kw in call.keywords:
        if kw.arg == "rescale":
            return isinstance(kw.value, ast.Constant) and kw.value.value is True
    return True


def _is_odc_stac_load_call(
    call: ast.Call,
    odc_root_aliases: set[str],
    odc_stac_aliases: set[str],
    odc_load_fn_aliases: set[str],
) -> bool:
    """Return True if *call* invokes `odc.stac.load(...)` (including imported aliases)."""
    func = call.func
    if isinstance(func, ast.Attribute) and func.attr == "load":
        recv = func.value
        if isinstance(recv, ast.Name) and recv.id in odc_stac_aliases:
            return True
        if isinstance(recv, ast.Attribute) and recv.attr == "stac":
            if isinstance(recv.value, ast.Name) and recv.value.id in odc_root_aliases:
                return True
    if isinstance(func, ast.Name) and func.id in odc_load_fn_aliases:
        return True
    return False


def _expr_has_now_or_today(node: ast.AST) -> bool:
    return any(isinstance(sub, ast.Call) and _is_now_or_today_call(sub) for sub in ast.walk(node))


def _expr_has_timedelta(node: ast.AST) -> bool:
    return any(isinstance(sub, ast.Call) and _is_timedelta_call(sub) for sub in ast.walk(node))


def _expr_has_pre04(node: ast.AST, fixed_pre04_vars: set[str]) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            if _PRE04_DATE_RE.search(sub.value) or _PRE04_YEAR_ONLY_RE.match(sub.value):
                return True
        if isinstance(sub, ast.Call) and _is_pre04_date_constructor(sub):
            return True
        if isinstance(sub, ast.Name) and sub.id in fixed_pre04_vars:
            return True
    return False


def _expr_has_post04(node: ast.AST, fixed_post04_vars: set[str]) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and _POST04_DATE_RE.search(sub.value):
            return True
        if isinstance(sub, ast.Call) and _is_post04_date_constructor(sub):
            return True
        if isinstance(sub, ast.Name) and sub.id in fixed_post04_vars:
            return True
    return False


def _expr_is_open_ended(node: ast.AST, open_ended_vars: set[str]) -> bool:
    if isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) == 2:
        end = node.elts[1]
        if isinstance(end, ast.Constant) and (end.value is None or str(end.value).strip() in ("", "..")):
            return True
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and _OPEN_ENDED_RANGE_RE.search(sub.value):
            return True
        if isinstance(sub, ast.Name) and sub.id in open_ended_vars:
            return True
    return False


def _expr_has_relative_recent_str(node: ast.AST) -> bool:
    return any(
        isinstance(sub, ast.Constant) and isinstance(sub.value, str) and _RELATIVE_RECENT_RE.search(sub.value)
        for sub in ast.walk(node)
    )


def _expr_references_any(node: ast.AST, names: set[str]) -> bool:
    return bool(names) and any(isinstance(sub, ast.Name) and sub.id in names for sub in ast.walk(node))


_STAC_SEARCH_KWARGS = frozenset({"collections", "bbox", "intersects", "ids", "max_items", "query", "filter", "datetime"})


def _search_datetime_nodes(tree: ast.AST) -> tuple[list[ast.AST], bool]:
    """Extract `datetime=` expressions from STAC `search(...)` calls and STAC search dicts.

    Also returns *has_unbounded* = True if any STAC search call omits `datetime=`.
    """
    nodes: list[ast.AST] = []
    has_unbounded = False
    for sub in ast.walk(tree):
        if isinstance(sub, ast.Call):
            func = sub.func
            is_re_search = (
                isinstance(func, ast.Attribute)
                and func.attr == "search"
                and isinstance(func.value, ast.Name)
                and func.value.id == "re"
            )
            is_search = not is_re_search and (
                (isinstance(func, ast.Attribute) and func.attr == "search")
                or (isinstance(func, ast.Name) and func.id == "search")
            )
            if is_search:
                dt_val: ast.AST | None = None
                kw_names = {kw.arg for kw in sub.keywords if kw.arg}
                for kw in sub.keywords:
                    if kw.arg == "datetime":
                        dt_val = kw.value
                if dt_val is not None:
                    nodes.append(dt_val)
                elif kw_names & _STAC_SEARCH_KWARGS:
                    has_unbounded = True
        elif isinstance(sub, ast.Dict):
            keys = [
                k.value.lower() if isinstance(k, ast.Constant) and isinstance(k.value, str) else None
                for k in sub.keys
            ]
            if "collections" in keys:
                if "datetime" in keys:
                    dt_idx = keys.index("datetime")
                    if dt_idx < len(sub.values):
                        nodes.append(sub.values[dt_idx])
                else:
                    has_unbounded = True
    return nodes, has_unbounded


def _is_offset_meta_expr(node: ast.AST) -> bool:
    """Return True if *node* reads an offset from STAC/band metadata (e.g. band['offset'], .get('offset', ...))
    or uses a fallback constant of -0.1 / -1000."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Subscript) and isinstance(sub.slice, ast.Constant) and isinstance(sub.slice.value, str):
            if sub.slice.value.strip().lower() in _OFFSET_META_KEYS:
                return True
        elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "get":
            if sub.args and isinstance(sub.args[0], ast.Constant) and isinstance(sub.args[0].value, str):
                if sub.args[0].value.strip().lower() in _OFFSET_META_KEYS:
                    return True
    return False


def _is_offset_fallback_constant(node: ast.AST) -> bool:
    """Return True if *node* evaluates to or falls back to +/-0.1 or +/-1000 (BOA offset constants)."""
    val = _numeric_value(node)
    if val is not None and (_is_close(abs(val), 0.1) or _is_close(abs(val), 1000.0)):
        return True
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
        return any(_is_offset_fallback_constant(v) for v in node.values)
    if isinstance(node, ast.IfExp):
        return _is_offset_fallback_constant(node.body) or _is_offset_fallback_constant(node.orelse)
    return False


def _is_now_or_today_call(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Attribute) and func.attr in _NOW_TODAY_METHODS:
        recv = func.value
        if isinstance(recv, ast.Name) and recv.id.lower() in _NOW_TODAY_RECEIVERS:
            return True
        if isinstance(recv, ast.Attribute) and recv.attr.lower() in _NOW_TODAY_RECEIVERS:
            return True
    return False


def _is_timedelta_call(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Name) and func.id.lower() in _TIMEDELTA_NAMES:
        return True
    if isinstance(func, ast.Attribute) and func.attr.lower() in _TIMEDELTA_NAMES:
        return True
    return False


def _is_pre04_date_constructor(call: ast.Call) -> bool:
    """Return True for explicit pre-04.00 date/datetime constructor calls strictly before 2022-01-25."""
    func = call.func
    name = func.attr.lower() if isinstance(func, ast.Attribute) else (func.id.lower() if isinstance(func, ast.Name) else "")
    if name not in ("date", "datetime", "timestamp") or not call.args:
        return False
    year = _numeric_value(call.args[0])
    if year is None or not (2015 <= year <= 2022):
        return False
    if year < 2022:
        return True
    month = _numeric_value(call.args[1]) if len(call.args) >= 2 else None
    day = _numeric_value(call.args[2]) if len(call.args) >= 3 else None
    return month == 1.0 and day is not None and 1.0 <= day <= 24.0


def _is_post04_date_constructor(call: ast.Call) -> bool:
    """Return True for explicit post-04.00 date/datetime constructor calls on or after 2022-01-25."""
    func = call.func
    name = func.attr.lower() if isinstance(func, ast.Attribute) else (func.id.lower() if isinstance(func, ast.Name) else "")
    if name not in ("date", "datetime", "timestamp") or not call.args:
        return False
    year = _numeric_value(call.args[0])
    if year is None or not (2022 <= year <= 2039):
        return False
    if year > 2022:
        return True
    month = _numeric_value(call.args[1]) if len(call.args) >= 2 else None
    if month is None:
        return False
    if month >= 2.0:
        return True
    day = _numeric_value(call.args[2]) if len(call.args) >= 3 else None
    return month == 1.0 and day is not None and day >= 25.0


def _collect_doc_context(parsed_cells: list[tuple[int, ast.AST]]) -> dict[str, Any]:
    """Single pre-pass across a script or all code cells of a notebook to collect catalog and repair context."""
    has_es_v1_url = False
    has_es_c1_l2a = False
    has_pc_marker = False
    has_s2_l2a_collection = False
    has_s2_any = False
    has_post04_literal = False
    has_relative_recent_str = False
    has_offset_guard = False
    has_offset_arith = False
    has_auto_rescale = False
    has_bounds_repair_check = False
    to_crs_max_pos: dict[str, tuple[int, int]] = {}
    stackstac_aliases: set[str] = {"stackstac"}
    stack_fn_aliases: set[str] = set()
    odc_root_aliases: set[str] = {"odc"}
    odc_stac_aliases: set[str] = set()
    odc_load_fn_aliases: set[str] = set()

    # Pass 1a: collect imports first so stackstac and odc.stac aliases are known everywhere.
    for _, tree in parsed_cells:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "stackstac":
                        stackstac_aliases.add(alias.asname or "stackstac")
                    elif alias.name == "odc":
                        odc_root_aliases.add(alias.asname or "odc")
                    elif alias.name == "odc.stac":
                        if alias.asname:
                            odc_stac_aliases.add(alias.asname)
                        else:
                            odc_root_aliases.add("odc")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod == "stackstac":
                    for alias in node.names:
                        if alias.name == "stack":
                            stack_fn_aliases.add(alias.asname or "stack")
                elif mod == "odc":
                    for alias in node.names:
                        if alias.name == "stac":
                            odc_stac_aliases.add(alias.asname or "stac")
                elif mod == "odc.stac":
                    for alias in node.names:
                        if alias.name == "load":
                            odc_load_fn_aliases.add(alias.asname or "load")

    # Track time-window variable dataflow in source order so now()/today()/timedelta count as
    # post-04.00 evidence ONLY when they reach a STAC search's `datetime=` range, and so fixed
    # pre-2022-01-25 searches are recognised for both Earth Search v1 and Planetary Computer.
    relative_time_vars: set[str] = set()
    timedelta_vars: set[str] = set()
    fixed_pre04_vars: set[str] = set()
    fixed_post04_vars: set[str] = set()
    open_ended_time_vars: set[str] = set()
    search_has_relative_recent = False
    search_has_fixed_pre04 = False
    search_dt_count = 0
    search_all_fixed_pre04 = True
    search_has_unbounded = False

    def _track_time_assignment(name: str, rhs: ast.AST) -> None:
        is_rel = (
            _expr_has_now_or_today(rhs)
            or _expr_has_relative_recent_str(rhs)
            or _expr_references_any(rhs, relative_time_vars)
        )
        is_open = _expr_is_open_ended(rhs, open_ended_time_vars)
        is_post = _expr_has_post04(rhs, fixed_post04_vars)
        is_pre = _expr_has_pre04(rhs, fixed_pre04_vars) and not is_post and not is_rel and not is_open
        is_td = _expr_has_timedelta(rhs) and not is_pre and not is_rel
        if is_rel:
            relative_time_vars.add(name)
            fixed_pre04_vars.discard(name)
            timedelta_vars.discard(name)
        elif is_pre:
            fixed_pre04_vars.add(name)
            relative_time_vars.discard(name)
            timedelta_vars.discard(name)
        elif is_td:
            timedelta_vars.add(name)
            fixed_pre04_vars.discard(name)
        else:
            relative_time_vars.discard(name)
            timedelta_vars.discard(name)
            fixed_pre04_vars.discard(name)
        if is_post:
            fixed_post04_vars.add(name)
        else:
            fixed_post04_vars.discard(name)
        if is_open:
            open_ended_time_vars.add(name)
        else:
            open_ended_time_vars.discard(name)

    def _track_time_target(tgt: ast.AST, rhs: ast.AST) -> None:
        if isinstance(tgt, ast.Name):
            _track_time_assignment(tgt.id, rhs)
        elif isinstance(tgt, (ast.Tuple, ast.List)) and isinstance(rhs, (ast.Tuple, ast.List)):
            if len(tgt.elts) == len(rhs.elts):
                for t_elt, v_elt in zip(tgt.elts, rhs.elts):
                    _track_time_target(t_elt, v_elt)

    def _walk_preorder(root: ast.AST) -> list[ast.AST]:
        ordered: list[ast.AST] = []
        stack: list[ast.AST] = [root]
        while stack:
            cur = stack.pop()
            ordered.append(cur)
            children = list(ast.iter_child_nodes(cur))
            for child in reversed(children):
                stack.append(child)
        return ordered

    for cell_idx, tree in parsed_cells:
        # Walk statements in source (pre-order) order for time-variable tracking.
        for stmt in _walk_preorder(tree):
            if isinstance(stmt, ast.Assign):
                for tgt in stmt.targets:
                    _track_time_target(tgt, stmt.value)
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
                _track_time_assignment(stmt.target.id, stmt.value)

        dt_nodes, cell_has_unbounded = _search_datetime_nodes(tree)
        if cell_has_unbounded:
            search_has_unbounded = True
        for dt_node in dt_nodes:
            search_dt_count += 1
            reaches_rel = (
                _expr_has_now_or_today(dt_node)
                or _expr_has_relative_recent_str(dt_node)
                or _expr_references_any(dt_node, relative_time_vars)
                or (
                    (_expr_has_timedelta(dt_node) or _expr_references_any(dt_node, timedelta_vars))
                    and not _expr_has_pre04(dt_node, fixed_pre04_vars)
                )
            )
            reaches_post = _expr_has_post04(dt_node, fixed_post04_vars)
            reaches_open = _expr_is_open_ended(dt_node, open_ended_time_vars)
            reaches_pre = (
                _expr_has_pre04(dt_node, fixed_pre04_vars)
                and not reaches_post
                and not reaches_rel
                and not reaches_open
            )
            if reaches_rel:
                search_has_relative_recent = True
            if reaches_pre:
                search_has_fixed_pre04 = True
            else:
                search_all_fixed_pre04 = False

        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value
                low = text.lower()
                if _ES_V1_RE.search(text):
                    has_es_v1_url = True
                if _ES_C1_L2A_RE.search(text):
                    has_es_c1_l2a = True
                if _PC_CATALOG_RE.search(text):
                    has_pc_marker = True
                if _S2_L2A_COLLECTION_RE.search(text):
                    has_s2_l2a_collection = True
                    has_s2_any = True
                if "sentinel-2" in low or "sentinel_2" in low or re.search(r"\bs2[abc]_", low):
                    has_s2_any = True
                if _POST04_DATE_RE.search(text):
                    has_post04_literal = True
                if _RELATIVE_RECENT_RE.search(text):
                    has_relative_recent_str = True
                if any(tok in low for tok in _OFFSET_GUARD_TOKENS):
                    has_offset_guard = True
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                mod = (node.module or "").lower() if isinstance(node, ast.ImportFrom) else ""
                names = [alias.name.lower() for alias in node.names]
                if "planetary_computer" in mod or any("planetary_computer" in n for n in names):
                    has_pc_marker = True
            elif isinstance(node, ast.Name):
                low = node.id.lower()
                if "planetary_computer" in low:
                    has_pc_marker = True
                if any(tok in low for tok in _OFFSET_GUARD_TOKENS) or low in ("boa_offset", "add_offset", "offset"):
                    if any(tok in low for tok in _OFFSET_GUARD_TOKENS):
                        has_offset_guard = True
                    else:
                        has_offset_arith = True
            elif isinstance(node, ast.Attribute):
                if node.attr in ("total_bounds", "bounds"):
                    has_bounds_repair_check = True
                if node.attr == "sign" and isinstance(node.value, ast.Name) and node.value.id.lower() in (
                    "pc", "planetary_computer"
                ):
                    has_pc_marker = True
            elif isinstance(node, ast.Compare):
                nums = [_numeric_value(c) for c in (node.left, *node.comparators)]
                if any(v is not None and abs(v) in (90.0, 180.0) for v in nums):
                    has_bounds_repair_check = True
            elif isinstance(node, ast.Call):
                if _has_true_kwarg(node, ("rescale",)):
                    has_auto_rescale = True
                if _is_post04_date_constructor(node):
                    has_post04_literal = True
                if isinstance(node.func, ast.Attribute) and node.func.attr == "to_crs":
                    var = _name_of(node.func.value)
                    if var:
                        pos = (cell_idx, getattr(node, "lineno", 0))
                        if pos > to_crs_max_pos.get(var, (-1, -1)):
                            to_crs_max_pos[var] = pos
            elif isinstance(node, ast.BinOp):
                if _is_offset_binop(node, 1000.0) or _is_offset_binop(node, 0.1):
                    has_offset_arith = True
            elif isinstance(node, ast.AugAssign):
                if _is_offset_augassign(node, 1000.0) or _is_offset_augassign(node, 0.1):
                    has_offset_arith = True

    es_v1_harmonised = has_es_v1_url and not has_es_c1_l2a
    pc_s2 = has_pc_marker and has_s2_l2a_collection
    if es_v1_harmonised and not pc_s2:
        catalog: str | None = "earth-search-v1"
    elif pc_s2 and not es_v1_harmonised:
        catalog = "planetary-computer"
    else:
        catalog = None

    all_search_fixed_pre04 = (
        search_dt_count > 0
        and search_all_fixed_pre04
        and not search_has_unbounded
        and not search_has_relative_recent
    )

    has_post04_evidence = (
        has_post04_literal
        or search_has_relative_recent
        or (not search_has_fixed_pre04 and has_relative_recent_str)
    )

    return {
        "catalog": catalog,
        "has_s2_context": has_s2_any or catalog is not None,
        "has_post04_evidence": has_post04_evidence,
        "all_search_fixed_pre04": all_search_fixed_pre04,
        "has_offset_guard": has_offset_guard,
        "has_pc_offset_handling": has_offset_guard or has_offset_arith or has_auto_rescale,
        "has_bounds_repair_check": has_bounds_repair_check,
        "to_crs_max_pos": to_crs_max_pos,
        "stackstac_aliases": stackstac_aliases,
        "stack_fn_aliases": stack_fn_aliases,
        "odc_root_aliases": odc_root_aliases,
        "odc_stac_aliases": odc_stac_aliases,
        "odc_load_fn_aliases": odc_load_fn_aliases,
    }


class _GeoVisitor(ast.NodeVisitor):
    def __init__(
        self,
        path: str,
        *,
        cell: int | None = None,
        enabled_rules: frozenset[str] = DEFAULT_RULES,
        doc_context: dict[str, Any] | None = None,
    ) -> None:
        self.path = path
        self.cell = cell
        self.enabled_rules = enabled_rules
        self.doc_context = doc_context or {}
        self.findings: list[dict[str, Any]] = []
        self._seen_keys: set[tuple[str, int | None, int]] = set()
        self.unsafe_crs_vars: dict[str, str] = {}
        self.authority_order_transformers: set[str] = set()
        self.shapely_transform_arguments = {"shapely.ops.transform": (0, "func"),
                                            "shapely.transform": (1, "transformation")}
        self.s2_path_vars: set[str] = set()
        self.s2_handles: set[str] = set()
        self.unmasked_s2_vars: set[str] = set()
        self.s2_band_vars: set[str] = set()
        self.s2_raw_dn_vars: set[str] = set()
        self.s2_scaled_vars: set[str] = set()
        self.s2_offset_vars: set[str] = set()
        self.s2_scale_vars: set[str] = set()
        self.s2_scale_div_vars: set[str] = set()
        self.s2_scale_mul_vars: set[str] = set()
        self.s2_diff_vars: dict[str, tuple[str, str]] = {}
        self.s2_sum_vars: dict[str, frozenset[str]] = {}
        self._in_collection_branch: int = 0

    def _add(self, rule_id: str, severity: str, lineno: int, message: str) -> None:
        if rule_id not in self.enabled_rules:
            return
        dedup_key = (rule_id, self.cell, lineno)
        if dedup_key in self._seen_keys:
            return
        self._seen_keys.add(dedup_key)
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

    def _is_s2_raster_open_call(self, call: ast.Call) -> tuple[bool, bool]:
        """Return (is_s2_open, is_masked_read) for rasterio.open / rioxarray.open_rasterio."""
        func = call.func
        attr = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")
        has_s2_ctx = bool(self.doc_context.get("has_s2_context"))
        if attr == "open" and isinstance(func, ast.Attribute):
            mod = func.value.id.lower() if isinstance(func.value, ast.Name) else ""
            if mod in ("rasterio", "rio") and call.args and _is_s2_open_arg(call.args[0], self.s2_path_vars, has_s2_ctx):
                return True, False
        if attr == "open_rasterio" and call.args and _is_s2_open_arg(call.args[0], self.s2_path_vars, has_s2_ctx):
            return True, _has_true_kwarg(call, ("masked", "mask_and_scale"))
        return False, False

    def _is_unmasked_s2_read(self, value: ast.AST) -> bool:
        if isinstance(value, ast.Attribute) and value.attr in ("values", "data"):
            return self._is_unmasked_s2_read(value.value)
        if isinstance(value, ast.Subscript) and _is_plain_index(value.slice):
            return self._is_unmasked_s2_read(value.value)
        if isinstance(value, ast.Call):
            is_open, is_masked = self._is_s2_raster_open_call(value)
            if is_open:
                func = value.func
                attr = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")
                if attr == "open_rasterio":
                    return not is_masked
                return False
            if isinstance(value.func, ast.Attribute):
                attr = value.func.attr
                if attr == "read":
                    if _has_true_kwarg(value, ("masked",)):
                        return False
                    recv = value.func.value
                    if isinstance(recv, ast.Name) and recv.id in self.s2_handles:
                        return True
                    if isinstance(recv, ast.Call):
                        opened, _ = self._is_s2_raster_open_call(recv)
                        if opened:
                            return True
                if attr in ("astype", "squeeze", "copy", "to_numpy", "compute", "load", "isel", "sel"):
                    return self._is_unmasked_s2_read(value.func.value)
                if attr in ("array", "asarray", "float32", "float64") and value.args and not any(
                    kw.arg == "mask" for kw in value.keywords
                ):
                    return self._is_unmasked_s2_read(value.args[0])
        return False

    def _references_unmasked_s2(self, node: ast.AST) -> bool:
        if not self.unmasked_s2_vars or _is_boolean_expr(node) or _expr_masks_nodata(node):
            return False
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and sub.id in self.unmasked_s2_vars:
                return True
        return False

    def _is_non_reflectance_selector(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            return bool(_S2_NON_REFLECTANCE_RE.search(node.slice.value))
        if isinstance(node, ast.Attribute):
            return bool(_S2_NON_REFLECTANCE_RE.search(node.attr))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "sel":
            for kw in node.keywords:
                if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    if _S2_NON_REFLECTANCE_RE.search(kw.value.value):
                        return True
        return False

    def _is_s2_loader_call(self, call: ast.Call) -> bool:
        """True for rasterio.read / rioxarray.open_rasterio / odc.stac.load / stackstac.stack on S2."""
        is_open, _ = self._is_s2_raster_open_call(call)
        if is_open:
            func = call.func
            attr = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")
            if attr == "open_rasterio":
                return True
        if isinstance(call.func, ast.Attribute) and call.func.attr == "read":
            recv = call.func.value
            if isinstance(recv, ast.Name) and recv.id in self.s2_handles:
                return True
            if isinstance(recv, ast.Call):
                opened, _ = self._is_s2_raster_open_call(recv)
                if opened:
                    return True
        if self.doc_context.get("has_s2_context"):
            if _is_odc_stac_load_call(
                call,
                self.doc_context.get("odc_root_aliases") or {"odc"},
                self.doc_context.get("odc_stac_aliases") or set(),
                self.doc_context.get("odc_load_fn_aliases") or set(),
            ):
                return True
            if _is_stackstac_stack_call(
                call,
                self.doc_context.get("stackstac_aliases") or {"stackstac"},
                self.doc_context.get("stack_fn_aliases") or set(),
            ):
                return True
        return False

    def _expr_has_offset_adjustment(self, node: ast.AST) -> bool:
        for sub in ast.walk(node):
            if isinstance(sub, ast.BinOp):
                if _is_offset_binop(sub, 1000.0) or _is_offset_binop(sub, 0.1):
                    return True
                if isinstance(sub.op, (ast.Add, ast.Sub)) and (
                    self._is_tracked_offset_expr(sub.left) or self._is_tracked_offset_expr(sub.right)
                ):
                    return True
        return False

    def _is_s2_scale_binop_with_vars(self, node: ast.BinOp) -> ast.AST | None:
        """Return the band operand if *node* scales by 10000 / 1e4 / 1e-4 / (1/10000) or a tracked scale constant."""
        if isinstance(node.op, ast.Div):
            if _is_close(_numeric_value(node.right), 10000.0):
                return node.left
            if isinstance(node.right, ast.Name) and node.right.id in self.s2_scale_div_vars:
                return node.left
            return None
        if isinstance(node.op, ast.Mult):
            if _is_close(_numeric_value(node.right), 0.0001) or (
                isinstance(node.right, ast.Name) and node.right.id in self.s2_scale_mul_vars
            ):
                return node.left
            if _is_close(_numeric_value(node.left), 0.0001) or (
                isinstance(node.left, ast.Name) and node.left.id in self.s2_scale_mul_vars
            ):
                return node.right
        return None

    def _is_s2_scale_augassign_with_vars(self, node: ast.AugAssign) -> bool:
        if _is_scale_augassign(node):
            return True
        if isinstance(node.op, ast.Div) and isinstance(node.value, ast.Name) and node.value.id in self.s2_scale_div_vars:
            return True
        if isinstance(node.op, ast.Mult) and isinstance(node.value, ast.Name) and node.value.id in self.s2_scale_mul_vars:
            return True
        return False

    def _is_s2_band_expr(self, node: ast.AST, *, raw_only: bool = False) -> bool:
        if _is_boolean_expr(node):
            return False
        if raw_only and (
            self._expr_has_offset_adjustment(node)
            or _expr_has_s2_scale(node)
            or (isinstance(node, ast.BinOp) and self._is_s2_scale_binop_with_vars(node) is not None)
        ):
            return False
        var_pool = self.s2_raw_dn_vars if raw_only else self.s2_band_vars
        if isinstance(node, ast.Name):
            return node.id in var_pool
        if isinstance(node, ast.Subscript):
            if self._is_non_reflectance_selector(node):
                return False
            return self._is_s2_band_expr(node.value, raw_only=raw_only)
        if isinstance(node, ast.Attribute):
            if self._is_non_reflectance_selector(node):
                return False
            if node.attr in ("values", "data", "T", "rio") or node.attr.lower() in _S2_REFLECTANCE_ASSET_KEYS:
                return self._is_s2_band_expr(node.value, raw_only=raw_only)
            return False
        if isinstance(node, ast.Call):
            if self._is_s2_loader_call(node):
                if raw_only and _has_true_kwarg(node, ("rescale",)):
                    return False
                return True
            if self._is_non_reflectance_selector(node):
                return False
            if isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                if attr in (
                    "sel", "isel", "astype", "squeeze", "copy", "to_numpy", "compute", "load", "persist",
                    "where", "clip", "median", "mean", "min", "max", "mosaic", "fillna", "dropna",
                    "reproject", "reproject_match", "interp", "interp_like", "rio",
                    "to_array", "chunk", "transpose",
                ):
                    return self._is_s2_band_expr(node.func.value, raw_only=raw_only)
                if attr in ("array", "asarray", "float32", "float64", "nan_to_num") and node.args:
                    return self._is_s2_band_expr(node.args[0], raw_only=raw_only)
                if attr == "where" and len(node.args) >= 2:
                    return self._is_s2_band_expr(node.args[1], raw_only=raw_only) or (
                        len(node.args) >= 3 and self._is_s2_band_expr(node.args[2], raw_only=raw_only)
                    )
            elif isinstance(node.func, ast.Name) and node.func.id in ("float",) and node.args:
                return self._is_s2_band_expr(node.args[0], raw_only=raw_only)
        return False

    def _strip_array_cast(self, node: ast.AST) -> ast.AST:
        cur = node
        while True:
            if isinstance(cur, ast.Attribute) and cur.attr in ("values", "data"):
                cur = cur.value
                continue
            if isinstance(cur, ast.Call):
                if isinstance(cur.func, ast.Attribute):
                    if cur.func.attr in ("astype", "copy", "squeeze"):
                        cur = cur.func.value
                        continue
                    if cur.func.attr in ("array", "asarray", "float32", "float64") and cur.args:
                        cur = cur.args[0]
                        continue
                elif isinstance(cur.func, ast.Name) and cur.func.id == "float" and cur.args:
                    cur = cur.args[0]
                    continue
            return cur

    def _band_expr_key(self, node: ast.AST) -> str:
        return ast.dump(self._strip_array_cast(node), include_attributes=False)

    def _is_epsilon_expr(self, node: ast.AST) -> bool:
        val = _numeric_value(node)
        if val is not None and 0.0 < abs(val) < 1.0:
            return True
        if isinstance(node, ast.Name) and node.id.lower() in ("eps", "epsilon", "tiny"):
            return True
        return False

    def _extract_raw_s2_diff(self, node: ast.AST) -> tuple[str, str] | None:
        stripped = self._strip_array_cast(node)
        if isinstance(stripped, ast.Name) and stripped.id in self.s2_diff_vars:
            return self.s2_diff_vars[stripped.id]
        if isinstance(stripped, ast.BinOp) and isinstance(stripped.op, ast.Sub):
            if self._is_s2_band_expr(stripped.left, raw_only=True) and self._is_s2_band_expr(
                stripped.right, raw_only=True
            ):
                ka = self._band_expr_key(stripped.left)
                kb = self._band_expr_key(stripped.right)
                if ka != kb:
                    return (ka, kb)
        return None

    def _extract_raw_s2_sum(self, node: ast.AST) -> frozenset[str] | None:
        stripped = self._strip_array_cast(node)
        if isinstance(stripped, ast.Name) and stripped.id in self.s2_sum_vars:
            return self.s2_sum_vars[stripped.id]
        if isinstance(stripped, ast.BinOp) and isinstance(stripped.op, ast.Add):
            # Allow (a + b) + eps or eps + (a + b)
            if self._is_epsilon_expr(stripped.right):
                return self._extract_raw_s2_sum(stripped.left)
            if self._is_epsilon_expr(stripped.left):
                return self._extract_raw_s2_sum(stripped.right)
            if self._is_s2_band_expr(stripped.left, raw_only=True) and self._is_s2_band_expr(
                stripped.right, raw_only=True
            ):
                ka = self._band_expr_key(stripped.left)
                kb = self._band_expr_key(stripped.right)
                if ka != kb:
                    return frozenset({ka, kb})
        return None

    def _is_raw_s2_normalized_diff(self, num: ast.AST, den: ast.AST) -> bool:
        diff_pair = self._extract_raw_s2_diff(num)
        if diff_pair is None:
            return False
        sum_pair = self._extract_raw_s2_sum(den)
        return sum_pair is not None and sum_pair == frozenset(diff_pair)

    def _update_s2_var_tracking(self, target_name: str, value: ast.AST) -> None:
        has_s2_ctx = bool(self.doc_context.get("has_s2_context"))
        if _is_s2_open_arg(value, self.s2_path_vars, has_s2_ctx):
            self.s2_path_vars.add(target_name)
        else:
            self.s2_path_vars.discard(target_name)

        if isinstance(value, ast.Call):
            is_open, _ = self._is_s2_raster_open_call(value)
            func = value.func
            attr = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")
            if is_open and attr == "open":
                self.s2_handles.add(target_name)
                return

        if _expr_has_s2_scale(value) or (
            isinstance(value, ast.BinOp) and self._is_s2_scale_binop_with_vars(value) is not None
        ):
            self.s2_scaled_vars.add(target_name)
        else:
            # Also track expressions multiplied/divided by a tracked STAC scale variable.
            if self.s2_scale_vars and isinstance(value, ast.BinOp) and isinstance(value.op, (ast.Mult, ast.Div)):
                if any(isinstance(sub, ast.Name) and sub.id in self.s2_scale_vars for sub in ast.walk(value)):
                    self.s2_scaled_vars.add(target_name)

        low_name = target_name.lower()
        if self._in_collection_branch == 0 and (
            _is_offset_meta_expr(value)
            or (("offset" in low_name or "boa" in low_name) and _is_offset_fallback_constant(value))
        ):
            self.s2_offset_vars.add(target_name)
        else:
            self.s2_offset_vars.discard(target_name)

        num_val = _numeric_value(value)
        is_scale_meta = any(
            isinstance(sub, ast.Constant) and isinstance(sub.value, str)
            and sub.value.strip().lower() in ("scale", "raster:scale")
            for sub in ast.walk(value)
        )
        if _is_close(num_val, 10000.0):
            self.s2_scale_div_vars.add(target_name)
        else:
            self.s2_scale_div_vars.discard(target_name)
        if _is_close(num_val, 0.0001):
            self.s2_scale_mul_vars.add(target_name)
        else:
            self.s2_scale_mul_vars.discard(target_name)

        if (
            _is_close(num_val, 0.0001)
            or _is_close(num_val, 10000.0)
            or is_scale_meta
        ):
            self.s2_scale_vars.add(target_name)
        else:
            self.s2_scale_vars.discard(target_name)

        if self._is_s2_band_expr(value, raw_only=False):
            self.s2_band_vars.add(target_name)
        else:
            self.s2_band_vars.discard(target_name)

        if self._is_s2_band_expr(value, raw_only=True):
            self.s2_raw_dn_vars.add(target_name)
        else:
            self.s2_raw_dn_vars.discard(target_name)

        diff_pair = self._extract_raw_s2_diff(value)
        if diff_pair is not None:
            self.s2_diff_vars[target_name] = diff_pair
        else:
            self.s2_diff_vars.pop(target_name, None)

        sum_pair = self._extract_raw_s2_sum(value)
        if sum_pair is not None:
            self.s2_sum_vars[target_name] = sum_pair
        else:
            self.s2_sum_vars.pop(target_name, None)

        if self._is_unmasked_s2_read(value):
            self.unmasked_s2_vars.add(target_name)
        elif _expr_masks_nodata(value):
            self.unmasked_s2_vars.discard(target_name)
        elif self._references_unmasked_s2(value):
            self.unmasked_s2_vars.add(target_name)
        else:
            self.unmasked_s2_vars.discard(target_name)

    def _tp003_is_deliberate_repair(self, call: ast.Call, assigned_target: str | None = None) -> bool:
        if self.doc_context.get("has_bounds_repair_check"):
            return True
        to_crs_max_pos = self.doc_context.get("to_crs_max_pos") or {}
        cur_pos = (self.cell or 0, getattr(call, "lineno", 0))
        if assigned_target and to_crs_max_pos.get(assigned_target, (-1, -1)) > cur_pos:
            return True
        if isinstance(call.func, ast.Attribute):
            recv_var = _name_of(call.func.value)
            if recv_var and to_crs_max_pos.get(recv_var, (-1, -1)) > cur_pos:
                return True
        return False

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            if isinstance(item.context_expr, ast.Call) and isinstance(item.optional_vars, ast.Name):
                is_open, _ = self._is_s2_raster_open_call(item.context_expr)
                if is_open:
                    self.s2_handles.add(item.optional_vars.id)
        self.generic_visit(node)

    def _track_assign_target(self, target: ast.AST, value: ast.AST) -> str | None:
        if isinstance(target, ast.Name):
            if _authority_order_transformer(value):
                self.authority_order_transformers.add(target.id)
            else:
                self.authority_order_transformers.discard(target.id)
            self._record_crs_assignment(target.id, value)
            self._update_s2_var_tracking(target.id, value)
            return target.id
        if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
            if len(target.elts) == len(value.elts):
                for tgt_elt, val_elt in zip(target.elts, value.elts):
                    self._track_assign_target(tgt_elt, val_elt)
            return None
        if isinstance(target, ast.Subscript):
            base = _name_of(target.value)
            if not _is_plain_index(target.slice):
                # In-place masking such as b04[b04 == 0] = np.nan or b04[mask] = np.nan
                if base:
                    self.unmasked_s2_vars.discard(base)
                # Dict population such as bands[name] = src.read(1)
                if base and isinstance(target.slice, ast.Name) and self._is_s2_band_expr(value, raw_only=False):
                    self.s2_band_vars.add(base)
                    if self._is_s2_band_expr(value, raw_only=True):
                        self.s2_raw_dn_vars.add(base)
            elif base and self._is_s2_band_expr(value, raw_only=False):
                # Dict population such as bands["B04"] = src.read(1)
                self.s2_band_vars.add(base)
                if self._is_s2_band_expr(value, raw_only=True):
                    self.s2_raw_dn_vars.add(base)
        return None

    def visit_Assign(self, node: ast.Assign) -> None:
        assigned_name: str | None = None
        for target in node.targets:
            name = self._track_assign_target(target, node.value)
            if name is not None:
                assigned_name = name
        # Check TP003 with awareness of assigned target variable when needed.
        if (
            isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr == "set_crs"
            and assigned_name is not None
        ):
            self._check_tp003(node.value, assigned_target=assigned_name)
            # Visit children except re-triggering TP003 on the same line (dedup guards it anyway).
        self.generic_visit(node)

    def _is_tracked_offset_expr(self, node: ast.AST) -> bool:
        if _is_offset_meta_expr(node):
            return True
        if isinstance(node, ast.Name) and node.id in self.s2_offset_vars:
            return True
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return self._is_tracked_offset_expr(node.operand)
        return False

    def _is_scaled_or_s2_expr(self, node: ast.AST, tracked: set[str]) -> bool:
        if _expr_has_s2_scale(node) or _expr_has_s2_hint(node, tracked):
            return True
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and sub.id in self.s2_scale_vars:
                return True
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and sub.value.strip().lower() in ("scale", "raster:scale"):
                return True
        return False

    def visit_If(self, node: ast.If) -> None:
        if _is_collection_branch_test(node.test):
            self.visit(node.test)
            self._in_collection_branch += 1
            try:
                for stmt in node.body:
                    self.visit(stmt)
                for stmt in node.orelse:
                    self.visit(stmt)
            finally:
                self._in_collection_branch -= 1
            return
        self.generic_visit(node)

    def visit_IfExp(self, node: ast.IfExp) -> None:
        if _is_collection_branch_test(node.test):
            self.visit(node.test)
            self._in_collection_branch += 1
            try:
                self.visit(node.body)
                self.visit(node.orelse)
            finally:
                self._in_collection_branch -= 1
            return
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        catalog = self.doc_context.get("catalog")
        tracked = self.unmasked_s2_vars | self.s2_scaled_vars | self.s2_band_vars
        if (
            catalog == "earth-search-v1"
            and self._in_collection_branch == 0
            and not self.doc_context.get("all_search_fixed_pre04")
        ):
            if _is_offset_augassign(node, 1000.0) and _expr_has_s2_hint(node.target, tracked):
                self._add(
                    "TP006",
                    "error",
                    node.lineno,
                    "Subtracting 1000 DN BOA offset on Earth Search v1 sentinel-2-l2a data, whose pixels "
                    "already have the +1000 offset removed (double offset shift of -0.1 reflectance).",
                )
            elif _is_offset_augassign(node, 0.1) and (
                (isinstance(node.target, ast.Name) and node.target.id in tracked)
            ):
                self._add(
                    "TP006",
                    "error",
                    node.lineno,
                    "Subtracting 0.1 reflectance BOA offset on Earth Search v1 sentinel-2-l2a data, whose pixels "
                    "already have the +1000 offset removed (double offset shift of -0.1 reflectance).",
                )
            elif isinstance(node.op, (ast.Add, ast.Sub)) and self._is_tracked_offset_expr(node.value) and self._is_scaled_or_s2_expr(node.target, tracked):
                self._add(
                    "TP006",
                    "error",
                    node.lineno,
                    "Applying STAC/metadata BOA offset on Earth Search v1 sentinel-2-l2a pixels, whose "
                    "raster:bands offset (-0.1) is stale and already removed from stored pixels.",
                )
        elif (
            catalog == "planetary-computer"
            and self.doc_context.get("has_post04_evidence")
            and not self.doc_context.get("has_pc_offset_handling")
            and self._is_s2_scale_augassign_with_vars(node)
            and (_expr_has_s2_hint(node.target, tracked) or self._is_s2_band_expr(node.target, raw_only=False))
        ):
            self._add(
                "TP006",
                "error",
                node.lineno,
                "Scaling Planetary Computer post-04.00 sentinel-2-l2a DN without subtracting the -1000 DN "
                "(-0.1 reflectance) baseline-04.00 BOA offset.",
            )
        if isinstance(node.target, ast.Name) and (_is_offset_augassign(node, 1000.0) or _is_offset_augassign(node, 0.1)):
            self.s2_raw_dn_vars.discard(node.target.id)
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        catalog = self.doc_context.get("catalog")
        tracked = self.unmasked_s2_vars | self.s2_scaled_vars | self.s2_band_vars
        if (
            catalog == "earth-search-v1"
            and self._in_collection_branch == 0
            and not self.doc_context.get("all_search_fixed_pre04")
        ):
            if _is_offset_binop(node, 1000.0) and _expr_has_s2_hint(node.left, tracked):
                self._add(
                    "TP006",
                    "error",
                    node.lineno,
                    "Subtracting 1000 DN BOA offset on Earth Search v1 sentinel-2-l2a data, whose pixels "
                    "already have the +1000 offset removed (double offset shift of -0.1 reflectance).",
                )
            elif _is_offset_binop(node, 0.1) and (
                _expr_has_s2_scale(node.left)
                or (isinstance(node.left, ast.Name) and node.left.id in tracked)
            ):
                self._add(
                    "TP006",
                    "error",
                    node.lineno,
                    "Subtracting 0.1 reflectance BOA offset on Earth Search v1 sentinel-2-l2a data, whose pixels "
                    "already have the +1000 offset removed (double offset shift of -0.1 reflectance).",
                )
            elif isinstance(node.op, (ast.Add, ast.Sub)):
                if (
                    (self._is_tracked_offset_expr(node.right) and self._is_scaled_or_s2_expr(node.left, tracked))
                    or (isinstance(node.op, ast.Add) and self._is_tracked_offset_expr(node.left) and self._is_scaled_or_s2_expr(node.right, tracked))
                ):
                    self._add(
                        "TP006",
                        "error",
                        node.lineno,
                        "Applying STAC/metadata BOA offset on Earth Search v1 sentinel-2-l2a pixels, whose "
                        "raster:bands offset (-0.1) is stale and already removed from stored pixels.",
                    )
        elif (
            catalog == "planetary-computer"
            and self.doc_context.get("has_post04_evidence")
            and not self.doc_context.get("has_pc_offset_handling")
        ):
            scale_operand = self._is_s2_scale_binop_with_vars(node)
            if scale_operand is not None and (
                _expr_has_s2_hint(scale_operand, tracked) or self._is_s2_band_expr(scale_operand, raw_only=False)
            ):
                self._add(
                    "TP006",
                    "error",
                    node.lineno,
                    "Scaling Planetary Computer post-04.00 sentinel-2-l2a DN without subtracting the -1000 DN "
                    "(-0.1 reflectance) baseline-04.00 BOA offset.",
                )
            elif isinstance(node.op, ast.Div) and self._is_raw_s2_normalized_diff(node.left, node.right):
                self._add(
                    "TP006",
                    "error",
                    node.lineno,
                    "Computing a normalized difference directly on raw Planetary Computer post-04.00 sentinel-2-l2a DN "
                    "biases the index (the +1000 DN BOA offsets cancel in the numerator but add +2000 DN to the denominator); "
                    "subtract the baseline-04.00 BOA offset first.",
                )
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

    def _check_tp003(self, node: ast.Call, *, assigned_target: str | None = None, chained_to_crs: bool = False) -> None:
        if "TP003" not in self.enabled_rules:
            return
        for kw in node.keywords:
            if kw.arg == "allow_override" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                if chained_to_crs or self._tp003_is_deliberate_repair(node, assigned_target=assigned_target):
                    return
                self._add(
                    "TP003",
                    "warning",
                    node.lineno,
                    "set_crs(..., allow_override=True) relabels CRS metadata without transforming coordinates; "
                    "use to_crs() to reproject.",
                )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            signature = self.shapely_transform_arguments.get(f"{node.module}.{alias.name}")
            if signature:
                self.shapely_transform_arguments[alias.asname or alias.name] = signature
        self.generic_visit(node)

    def _is_xy_geometry_transform(self, node: ast.Call) -> bool:
        signature = self.shapely_transform_arguments.get(_dotted_name(node.func))
        if signature is None:
            return False
        index, keyword = signature
        callback = next((kw.value for kw in node.keywords if kw.arg == keyword),
                        node.args[index] if len(node.args) > index else None)
        return (isinstance(callback, ast.Attribute) and callback.attr == "transform"
                and (_dotted_name(callback.value) in self.authority_order_transformers
                     or _authority_order_transformer(callback.value)))

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if self._is_xy_geometry_transform(node):
            self._add("TP008", "error", node.lineno,
                      "A WGS 84 Transformer using authority axis order is passed to a Shapely x/y geometry "
                      "transform. Declare always_xy=True on Transformer.from_crs.")
        if isinstance(func, ast.Attribute):
            method = func.attr

            # Suppress TP003 when set_crs(..., allow_override=True) is immediately chained into .to_crs(...)
            if (
                method == "to_crs"
                and isinstance(func.value, ast.Call)
                and isinstance(func.value.func, ast.Attribute)
                and func.value.func.attr == "set_crs"
            ):
                self._seen_keys.add(("TP003", self.cell, func.value.lineno))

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

            # TP003 (opt-in): set_crs(..., allow_override=True)
            if method == "set_crs":
                self._check_tp003(node)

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

            # TP007: mean/sum statistics on an unmasked Sentinel-2 band read in the same file/notebook
            if method in _STAT_METHODS and not any(kw.arg == "where" for kw in node.keywords):
                if (
                    isinstance(func.value, ast.Name)
                    and func.value.id in ("np", "numpy", "xr", "xarray", "da")
                    and func.value.id not in self.unmasked_s2_vars
                    and node.args
                ):
                    target_expr = node.args[0]
                else:
                    target_expr = func.value
                if target_expr is not None and self._references_unmasked_s2(target_expr):
                    self._add(
                        "TP007",
                        "error",
                        node.lineno,
                        f"Statistic '.{method}()' called on a Sentinel-2 band read without masking DN 0 (nodata); "
                        "read with masked=True or mask DN 0 / nodata before computing statistics.",
                    )

        # TP006: Earth Search v1 sentinel-2-l2a STAC metadata rescaling via rescale=True or
        # stackstac.stack(...) with its default rescale=True (stackstac 0.5.0/0.5.1).
        # Note: mask_and_scale=True (rioxarray/xarray) reads the GeoTIFF header (scale 1, offset 0),
        # NOT STAC raster:bands, so it only masks nodata and must NOT be flagged.
        # Also silent when every search datetime is a fixed range ending before 2022-01-25.
        if (
            self.doc_context.get("catalog") == "earth-search-v1"
            and self._in_collection_branch == 0
            and not self.doc_context.get("all_search_fixed_pre04")
        ):
            explicit_rescale = _has_true_kwarg(node, ("rescale",))
            implicit_stackstac = (
                not explicit_rescale
                and _is_stackstac_stack_call(
                    node,
                    self.doc_context.get("stackstac_aliases") or {"stackstac"},
                    self.doc_context.get("stack_fn_aliases") or set(),
                )
                and _stackstac_uses_rescale(node)
            )
            if explicit_rescale or implicit_stackstac:
                lead = (
                    "Using rescale=True"
                    if explicit_rescale
                    else "stackstac.stack (rescale=True by default)"
                )
                self._add(
                    "TP006",
                    "error",
                    node.lineno,
                    f"{lead} on Earth Search v1 sentinel-2-l2a assets applies "
                    "their stale STAC raster:bands offset (-0.1) to pixels that already have the BOA offset removed "
                    "(pass rescale=False or switch to sentinel-2-c1-l2a).",
                )

        # TP006: Planetary Computer normalized difference via np.divide / np.true_divide on raw DN
        if (
            self.doc_context.get("catalog") == "planetary-computer"
            and self.doc_context.get("has_post04_evidence")
            and not self.doc_context.get("has_pc_offset_handling")
            and isinstance(func, ast.Attribute)
            and func.attr in ("divide", "true_divide")
            and len(node.args) >= 2
            and self._is_raw_s2_normalized_diff(node.args[0], node.args[1])
        ):
            self._add(
                "TP006",
                "error",
                node.lineno,
                "Computing a normalized difference directly on raw Planetary Computer post-04.00 sentinel-2-l2a DN "
                "biases the index (the +1000 DN BOA offsets cancel in the numerator but add +2000 DN to the denominator); "
                "subtract the baseline-04.00 BOA offset first.",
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


def lint_source(
    source: str,
    path: str = "<string>",
    *,
    include_rules: set[str] | list[str] | tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Lint Python source text and return sorted findings."""
    enabled = _normalise_rules(include_rules)
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        raise InputError(f"cannot parse {path}: {exc}") from exc
    doc_context = _collect_doc_context([(0, tree)])
    visitor = _GeoVisitor(path, enabled_rules=enabled, doc_context=doc_context)
    visitor.visit(tree)
    return sorted(visitor.findings, key=lambda item: (item["path"], item["line"], item["rule_id"], item["message"]))


def lint_notebook(
    source: str | dict[str, Any],
    path: str = "<notebook>",
    *,
    include_rules: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Lint code cells of a Jupyter notebook (.ipynb) in order without executing any code.

    Returns ``{"findings": [...], "cells_skipped": [...]}``.
    ``cell`` is the 1-based index in ``notebook["cells"]`` and ``line`` is the 1-based line
    number inside that cell; findings also include ``location`` formatted as ``cell N, line M``.
    A code cell that fails to parse is recorded in ``cells_skipped`` (with cell number and reason)
    and linting continues with the remaining cells. CRS, catalog, and Sentinel-2 variable state
    carries across cells.
    """
    enabled = _normalise_rules(include_rules)
    if isinstance(source, str):
        try:
            doc = json.loads(source)
        except json.JSONDecodeError as exc:
            raise InputError(f"cannot parse notebook JSON {path}: {exc}") from exc
    else:
        doc = source
    if not isinstance(doc, dict) or not isinstance(doc.get("cells"), list):
        raise InputError(f"invalid notebook structure (expected JSON object with 'cells' list): {path}")

    parsed_cells: list[tuple[int, ast.AST]] = []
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
        parsed_cells.append((cell_no, tree))

    doc_context = _collect_doc_context(parsed_cells)
    visitor = _GeoVisitor(path, enabled_rules=enabled, doc_context=doc_context)
    for cell_no, tree in parsed_cells:
        visitor.cell = cell_no
        visitor.visit(tree)

    findings = sorted(
        visitor.findings,
        key=lambda item: (item["path"], item.get("cell", 0), item["line"], item["rule_id"], item["message"]),
    )
    return {"findings": findings, "cells_skipped": cells_skipped}


def lint_paths(
    paths: list[str | Path],
    *,
    include_rules: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Lint one or more Python scripts, Jupyter notebooks (.ipynb), or directories recursively."""
    enabled = _normalise_rules(include_rules)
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
    files_skipped: list[dict[str, Any]] = []
    for file_path in files:
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise InputError(f"cannot read {file_path} as UTF-8 text: {exc}") from exc
        if file_path.suffix.lower() == ".ipynb":
            nb_res = lint_notebook(text, path=str(file_path), include_rules=enabled)
            findings.extend(nb_res["findings"])
            for skipped in nb_res["cells_skipped"]:
                cells_skipped.append({"path": str(file_path), **skipped})
        else:
            try:
                findings.extend(lint_source(text, path=str(file_path), include_rules=enabled))
            except InputError as exc:
                cause = exc.__cause__
                if isinstance(cause, SyntaxError):
                    files_skipped.append({
                        "path": str(file_path),
                        "reason": f"SyntaxError: {cause.msg} (line {cause.lineno})",
                    })
                    continue
                if isinstance(cause, ValueError):
                    files_skipped.append({
                        "path": str(file_path),
                        "reason": f"{type(cause).__name__}: {cause}",
                    })
                    continue
                raise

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
        "files_skipped": files_skipped,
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
    skipped_cells = report.get("cells_skipped") or []
    skipped_files = report.get("files_skipped") or []
    if lang == "ar":
        lines = [
            "# تقرير فحص الكود الجغرافي Terraproof",
            "",
            f"- الملفات المفحوصة: `{report['files_scanned']}`",
            f"- الأخطاء: `{report['error_count']}` | التحذيرات: `{report['warning_count']}`",
        ]
        if skipped_files:
            lines.append(f"- الملفات المتخطاة لخطأ في التحليل النحوي: `{len(skipped_files)}`")
        if skipped_cells:
            lines.append(f"- الخلايا المتخطاة لخطأ في التحليل النحوي: `{len(skipped_cells)}`")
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
        if skipped_files:
            lines += ["", "## الملفات المتخطاة", ""]
            for entry in skipped_files:
                lines.append(f"- `{entry['path']}`: {entry['reason']}")
        if skipped_cells:
            lines += ["", "## الخلايا المتخطاة", ""]
            for entry in skipped_cells:
                lines.append(f"- `{entry['path']}` (خلية {entry['cell']}): {entry['reason']}")
        return "\n".join(lines) + "\n"

    lines = [
        "# Terraproof geospatial code lint report",
        "",
        f"- Files scanned: `{report['files_scanned']}`",
        f"- Errors: `{report['error_count']}` | Warnings: `{report['warning_count']}`",
    ]
    if skipped_files:
        lines.append(f"- Unparseable files skipped: `{len(skipped_files)}`")
    if skipped_cells:
        lines.append(f"- Unparseable notebook cells skipped: `{len(skipped_cells)}`")
    lines.append("")
    if not report["findings"]:
        lines.append("No geospatial static lint issues found.")
    else:
        lines += ["| Rule | Severity | File | Line | Message |", "|---|---|---|---|---|"]
        for item in report["findings"]:
            lines.append(
                f"| `{item['rule_id']}` | {item['severity']} | `{item['path']}` | {_format_line(item, lang='en')} | {item['message']} |"
            )
    if skipped_files:
        lines += ["", "## Skipped files", ""]
        for entry in skipped_files:
            lines.append(f"- `{entry['path']}`: {entry['reason']}")
    if skipped_cells:
        lines += ["", "## Skipped cells", ""]
        for entry in skipped_cells:
            lines.append(f"- `{entry['path']}` (cell {entry['cell']}): {entry['reason']}")
    return "\n".join(lines) + "\n"


def to_lint_json(report: dict[str, Any]) -> str:
    return json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n"

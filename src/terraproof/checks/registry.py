"""Unified declarative check/parameter registry and third-party check plugin API."""

from __future__ import annotations

from dataclasses import dataclass
import functools
import hashlib
import importlib
import importlib.metadata
import importlib.util
import inspect
import json
import os
from pathlib import Path
import re
import sys
import types
from typing import Any, Callable, Iterable, Sequence

from terraproof._common import InputError, assets_root
from terraproof.checks.base import STATUSES, CheckResult

BUILTIN_FILE_PARAMETERS: frozenset[str] = frozenset({
    "compare_to",
    "reference_input",
    "stac_item",
    "dem",
    "nir",
    "red",
    "qa_path",
    "qa_source",
    "buffer_source",
    "accuracy_samples",
    "class_areas",
    "manifest",
    "categorical_source",
    "sar_filter_source",
    "summary_source",
    "summary_mask",
    "bathymetry",
    "aoi",
    "mass_source",
    "train_split",
    "test_split",
})

BUILTIN_LIST_FILE_PARAMETERS: tuple[str, ...] = ("stack", "vertical_sources", "support_sources")

VALID_KINDS: frozenset[str] = frozenset({"raster", "vector", "stac", "report", "eudr"})
ENTRY_POINT_GROUP = "terraproof.checks"
CHECK_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
PARAM_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
RESERVED_PARAM_NAMES: frozenset[str] = frozenset({
    "inputs",
    "paths",
    "profiles",
    "profile",
    "contract",
    "format",
    "lang",
    "out",
    "plugins",
    "plugin",
    "param",
    "plugin_params",
    "bands",
    "band_numbers",
})


@dataclass(frozen=True)
class CheckSpec:
    """Declarative specification for a custom deterministic verification check."""

    id: str
    description: str
    fn: Callable[[list[dict[str, Any]], dict[str, Any]], Iterable[CheckResult]]
    applies_to: tuple[str, ...] = ("raster", "vector")
    enabled_by: tuple[str, ...] = ()
    required_bindings: tuple[str, ...] = ()
    parameters: tuple[str, ...] = ()
    file_parameters: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        applies = tuple(dict.fromkeys(self.applies_to))
        files = tuple(dict.fromkeys(self.file_parameters))
        params = tuple(dict.fromkeys((*self.parameters, *files)))
        enabled = tuple(dict.fromkeys(self.enabled_by))
        required = tuple(dict.fromkeys(self.required_bindings))
        object.__setattr__(self, "applies_to", applies)
        object.__setattr__(self, "file_parameters", files)
        object.__setattr__(self, "parameters", params)
        object.__setattr__(self, "enabled_by", enabled)
        object.__setattr__(self, "required_bindings", required)

    @property
    def family(self) -> str:
        return self.id.split(".", 1)[0]

    def catalog_entry(self) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "family": self.family,
            "description": self.description,
            "applies_to": list(self.applies_to),
            "plugin": True,
        }
        if self.enabled_by:
            entry["enabled_by"] = list(self.enabled_by)
        if self.required_bindings:
            entry["required_bindings"] = list(self.required_bindings)
        if self.parameters:
            entry["parameters"] = list(self.parameters)
        if self.file_parameters:
            entry["file_parameters"] = list(self.file_parameters)
        return entry


_PLUGINS: dict[str, CheckSpec] = {}
_MODULE_SPECS: dict[str, dict[str, CheckSpec]] = {}
_DISCOVERED_ENTRY_POINTS: set[tuple[str, str]] = set()
_DISCOVERED_ENV_MODULES: set[str] = set()


@functools.lru_cache(maxsize=1)
def _raw_builtin_catalog() -> dict[str, dict[str, Any]]:
    data = json.loads((assets_root() / "routing" / "checks.json").read_text(encoding="utf-8"))
    return data["checks"]


def builtin_catalog() -> dict[str, dict[str, Any]]:
    """Built-in check catalog entries from routing/checks.json."""
    return {check_id: dict(entry) for check_id, entry in _raw_builtin_catalog().items()}


@functools.lru_cache(maxsize=1)
def builtin_parameters() -> frozenset[str]:
    """Built-in verification parameters derived from run_checks plus provenance options."""
    from terraproof.checks import run_checks

    sig_params = set(inspect.signature(run_checks).parameters) - {"inputs", "plugin_params"}
    return frozenset(sig_params | {"manifest", "require_provenance"})


def _validate_spec(spec: CheckSpec, *, replace: bool) -> None:
    if not isinstance(spec, CheckSpec):
        raise InputError(f"expected a CheckSpec instance, got {type(spec).__name__}")
    if not isinstance(spec.id, str) or not CHECK_ID_PATTERN.match(spec.id):
        raise InputError(
            f"invalid check id {spec.id!r}; expected '<family>.<name>' in lowercase ASCII letters, digits, or '_'"
        )
    if spec.id in _raw_builtin_catalog():
        raise InputError(f"plugin check {spec.id!r} cannot override a built-in check")
    if spec.id in _PLUGINS and not replace:
        raise InputError(f"plugin check {spec.id!r} is already registered")
    if (
        not isinstance(spec.description, str)
        or not spec.description.strip()
        or "\n" in spec.description
        or "\r" in spec.description
    ):
        raise InputError(f"plugin check {spec.id!r} requires a single-line non-empty description")
    if not callable(spec.fn):
        raise InputError(f"plugin check {spec.id!r} requires a callable fn")
    if not spec.applies_to or not all(isinstance(k, str) and k in VALID_KINDS for k in spec.applies_to):
        raise InputError(
            f"plugin check {spec.id!r} applies_to must be a non-empty subset of {sorted(VALID_KINDS)}"
        )

    builtins = builtin_parameters()
    builtin_non_files = builtins - BUILTIN_FILE_PARAMETERS
    for name in spec.parameters:
        if not isinstance(name, str) or not PARAM_NAME_PATTERN.match(name):
            raise InputError(f"plugin check {spec.id!r} declares invalid parameter name {name!r}")
        if name in RESERVED_PARAM_NAMES:
            raise InputError(f"plugin check {spec.id!r} cannot declare reserved parameter name {name!r}")
    bad_files = set(spec.file_parameters) & builtin_non_files
    if bad_files:
        raise InputError(
            f"plugin check {spec.id!r} cannot mark built-in non-file parameter(s) as file_parameters: "
            + ", ".join(sorted(bad_files))
        )
    bad_non_files = (set(spec.parameters) - set(spec.file_parameters)) & BUILTIN_FILE_PARAMETERS
    if bad_non_files:
        raise InputError(
            f"plugin check {spec.id!r} must include built-in file parameter(s) in file_parameters: "
            + ", ".join(sorted(bad_non_files))
        )

    for other_id, other in _PLUGINS.items():
        if other_id == spec.id:
            continue
        shared = set(spec.parameters) & set(other.parameters)
        for param in shared:
            if (param in spec.file_parameters) != (param in other.file_parameters):
                raise InputError(
                    f"plugin check {spec.id!r} conflicts with {other_id!r} on whether parameter {param!r} names a file"
                )

    allowed_refs = builtins | set(spec.parameters)
    unknown_enabled = sorted(set(spec.enabled_by) - allowed_refs)
    if unknown_enabled:
        raise InputError(
            f"plugin check {spec.id!r} enabled_by names undeclared parameter(s): {', '.join(unknown_enabled)}"
        )
    unknown_required = sorted(set(spec.required_bindings) - allowed_refs)
    if unknown_required:
        raise InputError(
            f"plugin check {spec.id!r} required_bindings names undeclared parameter(s): {', '.join(unknown_required)}"
        )


def register_check(spec: CheckSpec, *, replace: bool = False) -> CheckSpec:
    """Register a custom check specification."""
    _validate_spec(spec, replace=replace)
    _PLUGINS[spec.id] = spec
    module_name = getattr(spec.fn, "__module__", None)
    if isinstance(module_name, str) and module_name:
        _MODULE_SPECS.setdefault(module_name, {})[spec.id] = spec
    return spec


def check_plugin(
    check_id: str,
    description: str,
    *,
    applies_to: Sequence[str] = ("raster", "vector"),
    enabled_by: Sequence[str] = (),
    required_bindings: Sequence[str] = (),
    parameters: Sequence[str] = (),
    file_parameters: Sequence[str] = (),
    replace: bool = False,
) -> Callable[[Callable[[list[dict[str, Any]], dict[str, Any]], Iterable[CheckResult]]], Any]:
    """Decorator registering a custom deterministic check function."""

    def decorator(
        fn: Callable[[list[dict[str, Any]], dict[str, Any]], Iterable[CheckResult]]
    ) -> Callable[[list[dict[str, Any]], dict[str, Any]], Iterable[CheckResult]]:
        register_check(
            CheckSpec(
                id=check_id,
                description=description,
                fn=fn,
                applies_to=tuple(applies_to),
                enabled_by=tuple(enabled_by),
                required_bindings=tuple(required_bindings),
                parameters=tuple(parameters),
                file_parameters=tuple(file_parameters),
            ),
            replace=replace,
        )
        return fn

    return decorator


def unregister_check(check_id: str) -> bool:
    """Remove a registered plugin check by id; returns True if it was present."""
    return _PLUGINS.pop(check_id, None) is not None


def clear_plugins() -> None:
    """Clear all currently active plugin checks and reset automatic discovery state."""
    _PLUGINS.clear()
    _DISCOVERED_ENTRY_POINTS.clear()
    _DISCOVERED_ENV_MODULES.clear()


def _activate_object(obj: Any) -> list[str]:
    added: list[str] = []
    if isinstance(obj, CheckSpec):
        if obj.id not in _PLUGINS:
            register_check(obj)
            added.append(obj.id)
        return added
    if isinstance(obj, types.ModuleType):
        hook = getattr(obj, "terraproof_register", None)
        if callable(hook):
            before = set(_PLUGINS)
            _invoke_hook(hook)
            added.extend(sorted(set(_PLUGINS) - before))
        for cid, spec in sorted(_MODULE_SPECS.get(obj.__name__, {}).items()):
            if cid not in _PLUGINS:
                register_check(spec)
                added.append(cid)
        return added
    if callable(obj):
        before = set(_PLUGINS)
        returned = _invoke_hook(obj)
        if isinstance(returned, CheckSpec):
            if returned.id not in _PLUGINS:
                register_check(returned)
        elif isinstance(returned, Iterable) and not isinstance(returned, (str, bytes, dict)):
            for item in returned:
                if isinstance(item, CheckSpec) and item.id not in _PLUGINS:
                    register_check(item)
        added.extend(sorted(set(_PLUGINS) - before))
    return added


def _invoke_hook(fn: Callable[..., Any]) -> Any:
    sig = inspect.signature(fn)
    positional = [
        p
        for p in sig.parameters.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    required = [p for p in positional if p.default is inspect.Parameter.empty]
    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
    if len(required) >= 1 or (not positional and has_varargs):
        return fn(register_check)
    return fn()


def _import_path_module(file_path: Path) -> types.ModuleType:
    resolved = file_path.resolve()
    if not resolved.is_file():
        raise InputError(f"plugin file not found: {file_path}")
    digest = hashlib.sha256(os.path.normcase(str(resolved)).encode("utf-8")).hexdigest()[:16]
    module_name = f"_terraproof_plugin_{resolved.stem}_{digest}"
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, str(resolved))
    if spec is None or spec.loader is None:
        raise InputError(f"cannot load plugin file: {file_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return module


def load_plugin_module(target: str, *, base: Path | None = None) -> list[str]:
    """Import a Python module name or `.py` file path and activate its check plugins."""
    if not isinstance(target, str) or not target.strip():
        raise InputError("plugin target must be a non-empty module name or .py path")
    raw = target.strip()
    before = set(_PLUGINS)
    looks_like_path = raw.endswith(".py") or "/" in raw or "\\" in raw or raw.startswith(".")
    try:
        if looks_like_path:
            candidate = Path(raw)
            if not candidate.is_absolute() and base is not None:
                candidate = base / candidate
            module = _import_path_module(candidate)
        else:
            module = importlib.import_module(raw)
    except InputError:
        raise
    except Exception as exc:
        raise InputError(f"cannot load check plugin {raw!r}: {exc}") from exc
    _activate_object(module)
    return sorted(set(_PLUGINS) - before)


def discover_entry_point_plugins() -> list[str]:
    """Discover and register plugins from entry points and TERRAPROOF_PLUGINS unless disabled."""
    if os.environ.get("TERRAPROOF_DISABLE_PLUGINS") == "1":
        return []
    added: list[str] = []
    eps = sorted(
        importlib.metadata.entry_points(group=ENTRY_POINT_GROUP),
        key=lambda ep: (ep.name, ep.value),
    )
    for ep in eps:
        key = (ep.name, ep.value)
        if key in _DISCOVERED_ENTRY_POINTS:
            continue
        _DISCOVERED_ENTRY_POINTS.add(key)
        before = set(_PLUGINS)
        loaded = ep.load()
        _activate_object(loaded)
        added.extend(sorted(set(_PLUGINS) - before))

    env_raw = os.environ.get("TERRAPROOF_PLUGINS", "")
    for item in (part.strip() for part in env_raw.split(",") if part.strip()):
        if item in _DISCOVERED_ENV_MODULES:
            continue
        _DISCOVERED_ENV_MODULES.add(item)
        added.extend(load_plugin_module(item))
    return added


def registered_plugins() -> dict[str, CheckSpec]:
    """All currently active plugin specifications, keyed by check id."""
    discover_entry_point_plugins()
    return dict(sorted(_PLUGINS.items()))


def check_catalog() -> dict[str, dict[str, Any]]:
    """Merged catalog of built-in checks (routing/checks.json) and active plugin checks."""
    discover_entry_point_plugins()
    merged = builtin_catalog()
    for check_id, spec in sorted(_PLUGINS.items()):
        merged[check_id] = spec.catalog_entry()
    return merged


def plugin_parameters() -> set[str]:
    discover_entry_point_plugins()
    return {param for spec in _PLUGINS.values() for param in spec.parameters}


def plugin_file_parameters() -> set[str]:
    discover_entry_point_plugins()
    return {param for spec in _PLUGINS.values() for param in spec.file_parameters}


def all_parameters() -> set[str]:
    """All valid verification parameters: built-ins plus active plugin parameters."""
    return set(builtin_parameters()) | plugin_parameters()


def all_file_parameters() -> set[str]:
    """All single-file verification parameters: built-ins plus active plugin file_parameters."""
    return set(BUILTIN_FILE_PARAMETERS) | plugin_file_parameters()


def plugin_missing_bindings(check_id: str, values: dict[str, Any]) -> list[str]:
    """Missing required bindings declared by a plugin CheckSpec."""
    discover_entry_point_plugins()
    spec = _PLUGINS.get(check_id)
    if spec is None:
        return []
    return [
        key
        for key in spec.required_bindings
        if key not in values or values[key] is None or values[key] is False or values[key] in ([], {}, ())
    ]


def _is_enabled(spec: CheckSpec, params: dict[str, Any]) -> bool:
    if not spec.enabled_by:
        return True
    for key in spec.enabled_by:
        val = params.get(key)
        if val is not None and val is not False and val not in ([], {}, ()):
            return True
    return False


def run_plugin_checks(inputs: list[dict[str, Any]], params: dict[str, Any]) -> list[CheckResult]:
    """Execute all applicable, enabled plugin checks in deterministic id order."""
    discover_entry_point_plugins()
    if not _PLUGINS:
        return []
    emitted: list[CheckResult] = []
    for check_id in sorted(_PLUGINS):
        spec = _PLUGINS[check_id]
        applicable = [dataset for dataset in inputs if dataset.get("kind") in spec.applies_to]
        if not applicable or not _is_enabled(spec, params):
            continue
        raw_results = spec.fn(applicable, dict(params))
        if isinstance(raw_results, CheckResult):
            items = [raw_results]
        elif raw_results is None:
            items = []
        else:
            items = list(raw_results)
        for item in items:
            if not isinstance(item, CheckResult):
                raise InputError(
                    f"plugin check {spec.id!r} must emit CheckResult objects, got {type(item).__name__}"
                )
            if item.id != spec.id:
                raise InputError(
                    f"plugin check {spec.id!r} emitted mismatched check id {item.id!r}"
                )
            if item.family != spec.family:
                raise InputError(
                    f"plugin check {spec.id!r} emitted mismatched family {item.family!r}"
                )
            if item.status not in STATUSES:
                raise InputError(
                    f"plugin check {spec.id!r} emitted invalid status {item.status!r}"
                )
            emitted.append(item)
    return emitted

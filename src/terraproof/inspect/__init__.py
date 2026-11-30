"""Dataset inspectors. They read local files only and never use the network."""

from __future__ import annotations

import json
import os

from terraproof._common import InputError
from terraproof.inspect.raster import inspect_raster
from terraproof.inspect.stac import inspect_stac_item
from terraproof.inspect.vector import inspect_vector

__all__ = ["inspect_dataset", "inspect_raster", "inspect_stac_item", "inspect_vector"]

VECTOR_SUFFIXES = frozenset({".gpkg", ".geojson", ".json", ".shp", ".fgb", ".parquet", ".zip"})
RASTER_SUFFIXES = frozenset({".tif", ".tiff", ".vrt", ".jp2"})
JSON_SUFFIXES = frozenset({".json", ".geojson"})


def _is_stac_item(path: str) -> bool:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(data, dict) and data.get("type") == "Feature" and "stac_version" in data


GEOJSON_TYPES = frozenset({"FeatureCollection", "Feature", "Point", "MultiPoint", "LineString", "MultiLineString",
                           "Polygon", "MultiPolygon", "GeometryCollection"})


def _summary_report(path: str) -> dict | None:
    """A `.json` object that is neither STAC nor GeoJSON: a summary report, described by its top-level keys."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("type") in GEOJSON_TYPES:
        return None
    return {"kind": "report", "path": path, "keys": sorted(str(key) for key in data)[:200]}


def inspect_dataset(path: str | os.PathLike, *, layer: str | None = None) -> dict:
    """Inspect a file, choosing the inspector from its extension and, for JSON, its content.

    `layer` names the layer of a multi-layer vector container (such as a GeoPackage); by default the first."""
    path = os.fspath(path)
    if not os.path.isfile(path):
        raise InputError(f"file not found: {path}")
    suffix = os.path.splitext(path)[1].lower()
    if layer is not None and suffix not in VECTOR_SUFFIXES:
        raise InputError(f"a layer applies to vector files only: {path}")
    if suffix in JSON_SUFFIXES and _is_stac_item(path):
        return inspect_stac_item(path)
    if suffix == ".json":
        report = _summary_report(path)
        if report is not None:
            return report
    if suffix in RASTER_SUFFIXES:
        return inspect_raster(path)
    if suffix in VECTOR_SUFFIXES:
        return inspect_vector(path, layer=layer)
    raise InputError(f"unsupported file type '{suffix or '(none)'}': {path}")

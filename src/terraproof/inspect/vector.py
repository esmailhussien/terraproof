"""Read-only vector inspection with pyogrio and shapely (no pandas).

Features are read in bounded chunks so large layers stay bounded in memory.
Multi-layer containers (such as GeoPackage) expose every layer name in ``layers``
and accept an explicit ``layer`` selector.
"""

from __future__ import annotations

import math
import os
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import numpy as np
import pyogrio
import pyogrio.raw
import shapely

from terraproof._common import GEOMETRY_TYPE_NAMES, InputError, crs_summary, resolve_vector_source

INDEX_SAMPLE_SIZE = 10
CHUNK_SIZE = 50_000


def _append_indices(target: list[int], mask: np.ndarray, offset: int) -> None:
    remaining = INDEX_SAMPLE_SIZE - len(target)
    if remaining <= 0:
        return
    hits = np.flatnonzero(mask)[:remaining]
    for index in hits.tolist():
        target.append(offset + int(index))


def _null_count(values: np.ndarray) -> int:
    kind = values.dtype.kind
    if kind == "f":
        return int(np.isnan(values).sum())
    if kind in "mM":
        return int(np.isnat(values).sum())
    if kind == "O":
        return sum(1 for item in values if item is None or (isinstance(item, float) and math.isnan(item)))
    return 0


def _bounds(total_bounds) -> list[float] | None:
    if total_bounds is None:
        return None
    values = [float(v) for v in total_bounds]
    if any(math.isnan(v) for v in values):
        return None
    return values


def _right_hand_rule_breaks(geom_objects: np.ndarray, missing: np.ndarray) -> np.ndarray:
    """Mark features whose polygon rings break the RFC 7946 right-hand rule.

    RFC 7946 section 3.1.6: exterior rings are counterclockwise and holes are clockwise.
    Orientation is read in the stored coordinate order, as the file was written.
    """
    flagged = np.zeros(len(geom_objects), dtype=bool)
    for index, geom in enumerate(geom_objects):
        if missing[index] or geom.is_empty or geom.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        polygons = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
        flagged[index] = any(
            not shapely.is_ccw(polygon.exterior) or any(shapely.is_ccw(ring) for ring in polygon.interiors)
            for polygon in polygons
        )
    return flagged


def _list_layers(path: str) -> list[str]:
    try:
        listed = pyogrio.list_layers(path)
        return [str(row[0]) for row in listed.tolist()]
    except Exception:
        return []


def _has_cpg(path: str, source: str, layer: str) -> bool:
    file = Path(path)
    if file.suffix.lower() == ".zip":
        prefix = f"/vsizip/{file.resolve().as_posix()}"
        member = source[len(prefix):].lstrip("/") or f"{layer}.shp"
        name = PurePosixPath(member).with_suffix(".cpg").as_posix().casefold()
        with ZipFile(file) as archive:
            return any(entry.filename.casefold() == name and entry.file_size for entry in archive.infolist())
    name = file.with_suffix(".cpg").name.casefold()
    return any(entry.name.casefold() == name and entry.is_file() and entry.stat().st_size
               for entry in file.parent.iterdir())


def inspect_vector(
    path: str | os.PathLike,
    layer: str | None = None,
    *,
    chunk_size: int = CHUNK_SIZE,
) -> dict:
    """Describe a vector layer: CRS, bounds, fields, geometry types, and geometry problems."""
    path = os.fspath(path)
    source, source_layer = resolve_vector_source(path, layer)
    layers = _list_layers(source)
    if source_layer is not None and layers and source_layer not in layers:
        raise InputError(f"layer {layer!r} not found in {path}; available layers: {', '.join(layers)}")

    try:
        info = pyogrio.read_info(source, layer=source_layer)
    except Exception as exc:
        if path.lower().endswith(".parquet") and "parquet" in str(exc).lower():
            raise InputError(
                f"GDAL in this environment does not include the Parquet driver needed to read {path}: {exc}"
            ) from exc
        raise

    is_geojson = info["driver"] == "GeoJSON"
    check_code_page = (info["driver"] == "ESRI Shapefile"
                       and not _has_cpg(path, source, info["layer_name"]))
    non_ascii_fields = set()
    step = max(1, int(chunk_size))
    offset = 0
    feature_count = 0
    null_geom_count = 0
    empty_geom_count = 0
    invalid_geom_count = 0
    rhr_break_count = 0
    null_indices: list[int] = []
    empty_indices: list[int] = []
    invalid_indices: list[int] = []
    rhr_break_indices: list[int] = []
    type_counts: dict[str, int] = {}
    field_names: list[str] = []
    field_types: list[str] = []
    field_nulls: list[int] = []
    meta_initialized = False

    while True:
        meta, _fids, geoms, field_data = pyogrio.raw.read(
            source,
            layer=source_layer,
            skip_features=offset,
            max_features=step,
        )
        if not meta_initialized:
            if geoms is None:
                raise InputError(f"layer has no geometry column: {path}")
            ogr_types = list(meta.get("ogr_types", []))
            field_names = [str(name) for name in meta["fields"]]
            field_types = [
                ogr_types[i] if i < len(ogr_types) else str(meta["dtypes"][i])
                for i in range(len(field_names))
            ]
            field_nulls = [0] * len(field_names)
            meta_initialized = True

        batch_len = len(geoms)
        if batch_len == 0:
            break

        geom_objects = shapely.from_wkb(geoms)
        missing = np.asarray(shapely.is_missing(geom_objects), dtype=bool)
        empty = np.asarray(shapely.is_empty(geom_objects), dtype=bool) & ~missing
        invalid = ~np.asarray(shapely.is_valid(geom_objects), dtype=bool) & ~missing

        null_geom_count += int(missing.sum())
        empty_geom_count += int(empty.sum())
        invalid_geom_count += int(invalid.sum())
        _append_indices(null_indices, missing, offset)
        _append_indices(empty_indices, empty, offset)
        _append_indices(invalid_indices, invalid, offset)

        present_types = np.asarray(shapely.get_type_id(geom_objects))[~missing]
        if present_types.size:
            for type_id, count in zip(*np.unique(present_types, return_counts=True)):
                name = GEOMETRY_TYPE_NAMES[int(type_id)]
                type_counts[name] = type_counts.get(name, 0) + int(count)

        for index in range(len(field_names)):
            field_nulls[index] += _null_count(field_data[index])
            name = field_names[index]
            if check_code_page and name not in non_ascii_fields and (
                not name.isascii() or (field_data[index].dtype.kind in "OU" and
                    any(isinstance(value, str) and not value.isascii() for value in field_data[index]))
            ):
                non_ascii_fields.add(name)

        if is_geojson:
            breaks = _right_hand_rule_breaks(geom_objects, missing)
            rhr_break_count += int(breaks.sum())
            _append_indices(rhr_break_indices, breaks, offset)

        feature_count += batch_len
        offset += batch_len
        if batch_len < step:
            break

    type_counts = dict(sorted(type_counts.items()))
    fields = [
        {"name": name, "type": ftype, "null_count": nulls}
        for name, ftype, nulls in zip(field_names, field_types, field_nulls)
    ]
    winding = (
        {"right_hand_rule_break_count": rhr_break_count, "right_hand_rule_break_indices": rhr_break_indices}
        if is_geojson
        else None
    )

    result_doc = {
        "kind": "vector",
        "path": path,
        "driver": info["driver"],
        "layer": info["layer_name"],
        "layers": layers or ([info["layer_name"]] if info.get("layer_name") else []),
        "feature_count": int(feature_count),
        "crs": crs_summary(info["crs"]),
        "bounds": _bounds(info["total_bounds"]),
        "geometry_types": list(type_counts),
        "geometry_type_counts": type_counts,
        "fields": fields,
        "geometry": {
            "null_count": int(null_geom_count),
            "empty_count": int(empty_geom_count),
            "invalid_count": int(invalid_geom_count),
            "null_indices": null_indices,
            "empty_indices": empty_indices,
            "invalid_indices": invalid_indices,
            "winding": winding,
        },
    }
    if non_ascii_fields:
        result_doc["non_ascii_fields_without_cpg"] = sorted(non_ascii_fields)
    return result_doc

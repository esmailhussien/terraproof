"""Geolocation-file screening for the EUDR Information System's GeoJSON import."""

from __future__ import annotations

from decimal import Decimal, ROUND_DOWN
import json
from pathlib import Path
import re

import shapely
from shapely.geometry import shape

from terraproof._common import InputError
from terraproof.checks.base import FAIL, PASS, WARN, result

CHECK_ID = "eudr.geolocation"
PROFILE = "eudr"
PRECISION = Decimal("0.000001")
MAX_BYTES = 25_000_000
TYPES = ("Point", "MultiPoint", "Polygon", "MultiPolygon")


def requested_paths(paths, profiles, contract) -> set[str]:
    if PROFILE in (profiles or ()):
        return set(paths)
    if contract is None:
        return set()
    from terraproof.evidence.contract import load_contract, path_key

    covered = {path for group in load_contract(contract)["requirements"] if CHECK_ID in group["checks"]
               for path in group["paths"]}
    return {path for path in paths if path_key(path, Path.cwd()) in covered}


def inspect_submission(path: str) -> dict:
    if not Path(path).is_file():
        raise InputError(f"file not found: {path}")
    return {"kind": "eudr", "path": path}


def _number(value) -> bool:
    return type(value) is int or (isinstance(value, Decimal) and value.is_finite())


def _position(value) -> list:
    if not isinstance(value, list) or len(value) < 2 or not all(_number(v) for v in value):
        raise ValueError("positions must contain at least two finite numeric coordinates")
    lon, lat = value[:2]
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("position is outside longitude ±180 or latitude ±90")
    return value[:2]


def _polygon(coordinates) -> list:
    if not isinstance(coordinates, list) or len(coordinates) != 1:
        raise ValueError("polygons must have an exterior ring and no holes")
    ring = coordinates[0]
    if not isinstance(ring, list) or len(ring) < 4:
        raise ValueError("polygon rings must have at least four positions and close exactly")
    positions = [_position(point) for point in ring]
    if positions[0] != positions[-1]:  # the horizontal position closes the ring; a height is not compared
        raise ValueError("polygon rings must have at least four positions and close exactly")
    return [positions]


def _geometry(geometry: dict) -> tuple[str, list, list]:
    if not isinstance(geometry, dict) or geometry.get("type") not in TYPES:
        raise ValueError("expected a Point, MultiPoint, Polygon or MultiPolygon")
    if "crs" in geometry:
        raise ValueError("export WGS 84 longitude/latitude as RFC 7946 GeoJSON without a legacy crs member")
    kind, coords = geometry["type"], geometry.get("coordinates")
    if kind == "Point":
        position = _position(coords)
        return kind, position, [position]
    if kind == "Polygon":
        rings = _polygon(coords)
        return kind, rings, rings[0][:-1]
    if not isinstance(coords, list) or not coords:
        raise ValueError(f"{kind} must contain coordinates")
    if kind == "MultiPoint":
        positions = [_position(point) for point in coords]
        return kind, positions, positions
    polygons = [_polygon(polygon) for polygon in coords]
    return kind, polygons, [point for polygon in polygons for point in polygon[0][:-1]]


def _truncate(value):
    if isinstance(value, list):
        return [_truncate(item) for item in value]
    return float(Decimal(value).quantize(PRECISION, rounding=ROUND_DOWN))


def _feature(feature: dict) -> list[str]:
    if not isinstance(feature, dict) or feature.get("type") != "Feature":
        raise ValueError("each entry must be a GeoJSON Feature")
    if "crs" in feature:
        raise ValueError("GeoJSON features cannot override the WGS 84 CRS")
    properties = feature.get("properties")
    if properties is None:
        properties = {}
    if not isinstance(properties, dict):
        raise ValueError("properties must be an object or null")
    country = properties.get("ProducerCountry")
    if country is not None and (not isinstance(country, str) or not re.fullmatch("[A-Z]{2}", country)):
        raise ValueError("ProducerCountry must use a two-letter uppercase country code")
    for name in ("ProducerName", "ProductionPlace", "ProducerCountry", "Area"):
        if any(key.casefold() == name.casefold() and key != name for key in properties):
            raise ValueError(f"the Information System expects the property name {name!r}")
    kind, coords, positions = _geometry(feature.get("geometry"))
    if kind in ("Polygon", "MultiPolygon"):
        geom = shape({"type": kind, "coordinates": coords})
        if not geom.is_valid or geom.is_empty or not geom.area:
            raise ValueError("polygon geometry is empty, collapsed or self-intersecting")
        truncated = shape({"type": kind, "coordinates": _truncate(coords)})
        if not truncated.is_valid or not truncated.area:
            raise ValueError("polygon collapses or becomes invalid at the system's six-place precision")
    if kind != "Point":
        groups = [positions] if kind != "MultiPolygon" else [p[0][:-1] for p in coords]
        for group in groups:
            if len({tuple(_truncate(point)) for point in group}) < len({tuple(point) for point in group}):
                raise ValueError("distinct positions become duplicates at the system's six-place precision")
    warnings = []
    # A writer drops trailing zeros (31.124460 is written 31.12446), so only a feature none of whose coordinates
    # carries six decimals shows coarse precision.
    if all(Decimal(coordinate).as_tuple().exponent > -6 for point in positions for coordinate in point):
        warnings.append("no coordinate has six decimal places; verify source coordinate precision")
    if kind in ("Point", "MultiPoint"):
        area = properties.get("Area")
        if area is None:
            warnings.append("point Area is missing; confirm the plot size independently (the importer defaults to 4 ha)")
        elif not _number(area) or area <= 0:
            raise ValueError("point Area must be a positive numeric value in hectares")
        elif area > 4:
            raise ValueError("this non-cattle plot profile requires a polygon for Area greater than 4 hectares")
    return warnings


def check_geolocation(path: str) -> list:
    """Check the submitted file as written, before a GIS reader can close rings or alter precision."""
    evidence = {"input": path, "profile_scope": "non-cattle plot geolocation import"}
    try:
        file = Path(path)
        if file.stat().st_size > MAX_BYTES:
            raise ValueError("file exceeds the 25 MB import limit")
        document = json.loads(file.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
            raise ValueError("expected a GeoJSON FeatureCollection")
        if "crs" in document:
            raise ValueError("export WGS 84 longitude/latitude as RFC 7946 GeoJSON without a legacy crs member")
        features = document.get("features")
        if not isinstance(features, list) or not features:
            raise ValueError("FeatureCollection must contain at least one feature")
    except (OSError, ValueError) as exc:
        return [result(CHECK_ID, FAIL, f"Cannot import EUDR geolocation from {path}: {exc}.", **evidence)]

    errors, warnings = [], []
    failed = needs_review = 0
    for index, feature in enumerate(features):
        try:
            issues = _feature(feature)
        except (ValueError, TypeError, shapely.errors.GEOSException) as exc:
            if len(errors) < 10:
                errors.append({"feature_index": index, "problem": str(exc)})
            failed += 1
            continue
        if issues:
            if len(warnings) < 10:
                warnings.append({"feature_index": index, "problems": issues})
            needs_review += 1
    evidence.update(feature_count=len(features), failed_features=failed, review_features=needs_review,
                    errors=errors, warnings=warnings)
    if failed:
        return [result(CHECK_ID, FAIL, f"{failed} features fail the EUDR geolocation import screen. "
                       f"First issue at feature {errors[0]['feature_index']}: {errors[0]['problem']}.", **evidence)]
    if needs_review:
        return [result(CHECK_ID, WARN, f"{needs_review} features require EUDR geolocation review. "
                       f"First issue at feature {warnings[0]['feature_index']}: {warnings[0]['problems'][0]}.",
                       **evidence)]
    return [result(CHECK_ID, PASS, "The file satisfies these EUDR geolocation import checks. "
                   "Due diligence and deforestation status are outside the geolocation check.", **evidence)]

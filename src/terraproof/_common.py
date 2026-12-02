"""Helpers shared by the inspectors, checks, and evidence report."""

from __future__ import annotations

import hashlib
import math
import os
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np
import pyproj

GEOMETRY_TYPE_NAMES = {
    0: "Point",
    1: "LineString",
    2: "LinearRing",
    3: "Polygon",
    4: "MultiPoint",
    5: "MultiLineString",
    6: "MultiPolygon",
    7: "GeometryCollection",
}


class InputError(ValueError):
    """An input file is missing, unreadable, or not a supported dataset."""


def assets_root() -> Path:
    """The directory that holds `skills/` and `routing/`, in a checkout or an install.

    The current working directory is never used: the assets belong to the installed
    package, not to whichever project happens to be open.
    """
    package = Path(__file__).resolve().parent
    candidates = [package, package / "data", package / "_data", package / "resources",
                  Path(sys.prefix) / "share" / "terraproof", *package.parents]
    for candidate in candidates:
        if (candidate / "routing" / "registry.json").is_file() and (candidate / "skills").is_dir():
            return candidate
    raise InputError("Terraproof skills/routing assets not found beside the package or in share/terraproof")


def sha256_and_size(path: str | os.PathLike) -> tuple[str, int]:
    """Return the SHA-256 hex digest and byte size of a file."""
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _horizontal_component(crs: pyproj.CRS) -> pyproj.CRS | None:
    """The horizontal part of a compound CRS (its first non-vertical component), or the CRS itself."""
    if not crs.is_compound:
        return crs
    for component in crs.sub_crs_list:
        if not component.is_vertical:
            return component
    return None


def _kind(crs: pyproj.CRS | None) -> str:
    if crs is None:
        return "none"
    if crs.is_projected:
        return "projected"
    if crs.is_geographic:
        return "geographic"
    if crs.is_geocentric:
        return "geocentric"
    return "other"


def crs_summary(crs_value: Any) -> dict | None:
    """Describe a CRS given as WKT, an authority string, or a rasterio/pyproj CRS.

    `horizontal_kind` and `horizontal_axis_units` describe the horizontal component, which
    for a compound CRS (horizontal + vertical) is the first non-vertical sub-CRS. `horizontal_kind`
    is one of projected, geographic, geocentric, other, or none. Returns None when there is no CRS.
    """
    if crs_value is None:
        return None
    crs = pyproj.CRS.from_user_input(crs_value)
    axis_units = crs.axis_info[0].unit_name if crs.axis_info else None
    horizontal = _horizontal_component(crs)
    horizontal_units = horizontal.axis_info[0].unit_name if horizontal is not None and horizontal.axis_info else None
    return {
        "wkt": crs.to_wkt(),
        "epsg": crs.to_epsg(),
        "name": crs.name,
        "is_geographic": bool(crs.is_geographic),
        "is_projected": bool(crs.is_projected),
        "is_geocentric": bool(crs.is_geocentric),
        "axis_units": axis_units,
        "horizontal_kind": _kind(horizontal),
        "horizontal_axis_units": horizontal_units,
    }


WEB_MERCATOR_CODES = frozenset({3857, 900913, 3785, 102100, 102113})


def is_web_mercator(crs_dict: dict | None) -> bool:
    """Whether a summarised CRS (see crs_summary) is Web Mercator / Pseudo-Mercator.

    Web Mercator has metre axis units, but its scale factor grows as sec(latitude), and area as
    sec(latitude)^2, so planar distances, areas, buffers and lengths are distorted away from the equator.
    """
    if not isinstance(crs_dict, dict):
        return False
    if crs_dict.get("epsg") in WEB_MERCATOR_CODES:
        return True
    name = (crs_dict.get("name") or "").lower()
    if "pseudo-mercator" in name or "pseudo mercator" in name or "web mercator" in name:
        return True
    try:
        horizontal = _horizontal_component(pyproj.CRS.from_wkt(crs_dict.get("wkt") or ""))
    except Exception:
        return False
    if horizontal is None:
        return False
    if horizontal.to_epsg() in WEB_MERCATOR_CODES:
        return True
    method = (getattr(horizontal.coordinate_operation, "method_name", None) or "").lower()
    return "pseudo mercator" in method or "pseudo-mercator" in method


def web_mercator_distortion(crs_dict: dict | None, bounds: list[float] | None) -> dict | None:
    """Web Mercator linear and areal scale error at the latitude of the dataset's bounds centre."""
    if not isinstance(crs_dict, dict) or not bounds or len(bounds) != 4:
        return None
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in bounds):
        return None
    try:
        horizontal = _horizontal_component(pyproj.CRS.from_wkt(crs_dict["wkt"]))
        transformer = pyproj.Transformer.from_crs(horizontal, "EPSG:4326", always_xy=True)
        _lon, lat = transformer.transform((bounds[0] + bounds[2]) / 2.0, (bounds[1] + bounds[3]) / 2.0)
    except Exception:
        return None
    if not math.isfinite(lat) or abs(lat) >= 89.9:
        return None
    scale = 1.0 / math.cos(math.radians(lat))
    return {
        "center_latitude": round(float(lat), 4),
        "linear_scale_factor": round(float(scale), 4),
        "linear_error_pct": round(float((scale - 1.0) * 100.0), 2),
        "area_error_pct": round(float((scale * scale - 1.0) * 100.0), 2),
    }


ZIP_VECTOR_SUFFIXES = frozenset({".shp", ".gpkg", ".geojson", ".fgb", ".parquet"})


def resolve_vector_source(path: str | os.PathLike, layer: str | None = None) -> tuple[str, str | None]:
    """Return ``(gdal_path, layer)`` for a local vector file or a ``.zip`` vector archive.

    Non-zip paths pass through unchanged. For ``.zip`` archives (such as zipped Census
    shapefiles, flat or nested in a subfolder), resolves the archive member via GDAL's
    ``/vsizip/`` virtual filesystem while keeping callers free to report and hash the
    original ``.zip`` path on disk.
    """
    raw = os.fspath(path)
    if not raw.lower().endswith(".zip"):
        return raw, layer
    archive_path = Path(raw).resolve()
    if not archive_path.is_file():
        raise InputError(f"file not found: {raw}")
    try:
        with zipfile.ZipFile(archive_path) as archive:
            names = archive.namelist()
    except (OSError, zipfile.BadZipFile) as exc:
        raise InputError(f"cannot read zip archive {raw}: {exc}") from exc

    entries: list[str] = []
    for name in names:
        if not name or name.endswith("/"):
            continue
        posix = PurePosixPath(name.replace("\\", "/"))
        if posix.is_absolute() or ".." in posix.parts:
            raise InputError(f"unsafe member path {name!r} in zip archive: {raw}")
        if any(part == "__MACOSX" or part.startswith("._") for part in posix.parts):
            continue
        if posix.suffix.lower() in ZIP_VECTOR_SUFFIXES:
            entries.append(posix.as_posix())
    entries.sort()
    if not entries:
        raise InputError(f"no supported vector dataset found inside zip archive: {raw}")

    base = f"/vsizip/{archive_path.as_posix()}"
    if len(entries) == 1:
        return f"{base}/{entries[0]}", layer

    if layer is not None:
        matches = [entry for entry in entries if PurePosixPath(entry).stem == layer]
        if len(matches) == 1:
            matched = matches[0]
            sub_layer = None if PurePosixPath(matched).suffix.lower() == ".shp" else layer
            return f"{base}/{matched}", sub_layer

    if all("/" not in entry and PurePosixPath(entry).suffix.lower() == ".shp" for entry in entries):
        return base, layer

    listed = ", ".join(entries[:10])
    raise InputError(
        f"zip archive {raw} contains multiple vector datasets ({listed}); specify layer"
    )


def jsonable(value: Any) -> Any:
    """Convert numpy and path values to JSON-safe Python values.

    Non-finite floats become the strings "NaN", "Infinity", and "-Infinity" so
    that a NaN nodata value is not mistaken for "no nodata declared".
    """
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if isinstance(value, np.ndarray):
        return [jsonable(item) for item in value.tolist()]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
    return value

"""CRS and units checks: crs.defined, crs.consistent, crs.metric_operation, and the opt-in crs.area_of_use."""

from __future__ import annotations

import math

import numpy as np
import pyogrio.raw
import shapely
from pyproj import CRS, Transformer

from terraproof._common import _horizontal_component, is_web_mercator, resolve_vector_source, web_mercator_distortion
from terraproof.checks.base import FAIL, NOT_RUN, PASS, WARN, CheckResult, result
from terraproof.inspect.vector import CHUNK_SIZE

# Degrees of slack around a CRS area of use before bounds count as outside it.
AREA_OF_USE_TOLERANCE_DEG = 0.5
# Bounds within this many degrees of (0, 0) are read as collapsed at Null Island.
NULL_ISLAND_EPS_DEG = 0.01
# Degrees of longitude past its area of use that a transverse Mercator CRS (a UTM zone, a national grid) accepts:
# national grids routinely extend zones.
TRANSVERSE_MERCATOR_MARGIN_DEG = 3.0
# Swapped axes (Phase 18): a geographic point layer with an AOI fails as swapped when at least this share of its
# coordinates falls inside the AOI box with x and y exchanged, and at most SWAP_READ_SHARE_MAX does as read.
# Phase 18 measured point layers only; lines and polygons are not judged.
SWAP_INSIDE_SHARE_MIN = 0.9
SWAP_READ_SHARE_MAX = 0.5
SWAP_GEOMETRY_TYPES = frozenset({"Point", "MultiPoint"})
METRIC_BASES = ("planar", "geodesic")


def _label(dataset: dict) -> str:
    return dataset["path"]


def check_defined(datasets: list[dict]) -> list:
    results = []
    for dataset in datasets:
        crs = dataset["crs"]
        if crs is None:
            results.append(result("crs.defined", FAIL, f"No CRS defined for {_label(dataset)}.", input=_label(dataset)))
        else:
            results.append(
                result(
                    "crs.defined",
                    PASS,
                    f"CRS defined for {_label(dataset)}.",
                    input=_label(dataset),
                    epsg=crs["epsg"],
                    axis_units=crs["axis_units"],
                )
            )
    return results


def check_consistent(datasets: list[dict]) -> list:
    """Compare every input's CRS with the first one using pyproj CRS.equals."""
    if len(datasets) < 2:
        return []
    inputs = [d["path"] for d in datasets]
    epsg_codes = [d["crs"]["epsg"] if d["crs"] else None for d in datasets]
    missing = [d["path"] for d in datasets if d["crs"] is None]
    if missing:
        return [
            result(
                "crs.consistent",
                NOT_RUN,
                "Cannot compare CRSs because some inputs have no CRS: " + ", ".join(missing) + ".",
                inputs=inputs,
                epsg_codes=epsg_codes,
            )
        ]

    reference = datasets[0]
    reference_crs = CRS.from_user_input(reference["crs"]["wkt"])
    mismatched = [
        d for d in datasets[1:] if not reference_crs.equals(CRS.from_user_input(d["crs"]["wkt"]))
    ]
    if mismatched:
        names = ", ".join(d["path"] for d in mismatched)
        return [
            result(
                "crs.consistent",
                FAIL,
                f"CRS differs from {_label(reference)} for: {names}. Reproject to one CRS before combining.",
                inputs=inputs,
                epsg_codes=epsg_codes,
            )
        ]
    return [
        result(
            "crs.consistent",
            PASS,
            f"All {len(datasets)} inputs share one CRS.",
            inputs=inputs,
            epsg_codes=epsg_codes,
        )
    ]


def _is_metric_or_foot(units: str | None) -> bool:
    lowered = (units or "").lower()
    return any(word in lowered for word in ("metre", "meter", "foot", "feet"))


def check_metric_operation(datasets: list[dict], operation: str, metric_basis: str | None = None) -> list:
    """`metric_basis` is how the operation measures: `planar` (the default) in the stored CRS's coordinates, or
    `geodesic` on the ellipsoid, which does not depend on the storage CRS."""
    if metric_basis is not None and metric_basis not in METRIC_BASES:
        return [result("crs.metric_operation", NOT_RUN, f"metric_basis must be one of {', '.join(METRIC_BASES)}, "
                       f"not {metric_basis!r}.", operation=operation, metric_basis=metric_basis)]
    if not datasets:
        return [
            result(
                "crs.metric_operation",
                NOT_RUN,
                f"No vector or raster input to check for operation '{operation}'.",
                operation=operation,
            )
        ]
    results = []
    for dataset in datasets:
        path = _label(dataset)
        crs = dataset["crs"]
        if crs is None:
            results.append(
                result(
                    "crs.metric_operation",
                    NOT_RUN,
                    f"Cannot check operation '{operation}' on {path}: no CRS defined.",
                    input=path,
                    operation=operation,
                )
            )
        else:
            results.append(_metric_operation_result(path, operation, crs, dataset.get("bounds"), metric_basis))
    return results


def check_planar_risk(datasets: list[dict]) -> list:
    """Screen a display projection automatically without assuming an operation was performed."""
    results = []
    for dataset in datasets:
        crs = dataset.get("crs")
        if not crs or not is_web_mercator(crs):
            continue
        distortion = web_mercator_distortion(crs, dataset.get("bounds"))
        detail = (f" At latitude {distortion['center_latitude']}, planar area is distorted by about "
                  f"{distortion['area_error_pct']}%." if distortion else "")
        results.append(result("crs.metric_operation", WARN, f"{_label(dataset)} uses Web Mercator, whose planar "
                              f"areas and distances are distorted.{detail} Confirm any reported metric values "
                              "against geodesic measurements or a suitable projected CRS.",
                              input=_label(dataset), epsg=crs["epsg"], web_mercator=True, distortion=distortion))
    return results


def _metric_operation_result(path: str, operation: str, crs: dict, bounds: list | None = None,
                             metric_basis: str | None = None) -> CheckResult:
    """Decision rules, applied to the horizontal component of the CRS (see crs_summary).

    With `metric_basis="geodesic"` the operation is measured on the ellipsoid, so any CRS with a defined
    ellipsoid passes (geographic, projected, Web Mercator included) and one without warns. Otherwise (planar):

    - geographic: fail (distances and areas would be in degrees);
    - geocentric: fail (Earth-centred X/Y/Z, not map distances);
    - Web Mercator / Pseudo-Mercator (EPSG:3857): fail (metre units, but the scale grows as sec(latitude));
    - projected with metre or foot units: pass;
    - projected with other units, or any other kind (vertical-only, engineering, unknown): warn,
      because the units for the operation cannot be confirmed.
    """
    kind = crs["horizontal_kind"]
    units = crs["horizontal_axis_units"]
    evidence = {
        "input": path,
        "operation": operation,
        "epsg": crs["epsg"],
        "axis_units": crs["axis_units"],
        "horizontal_kind": kind,
        "horizontal_axis_units": units,
        "is_geocentric": crs["is_geocentric"],
    }
    if metric_basis is not None:
        evidence["metric_basis"] = metric_basis
    if metric_basis == "geodesic":
        ellipsoid = CRS.from_wkt(crs["wkt"]).ellipsoid
        if ellipsoid is None:
            return result(
                "crs.metric_operation",
                WARN,
                f"Operation '{operation}' on {path} is declared geodesic, but {crs['name']} defines no ellipsoid to "
                "measure on. Confirm the reference surface of the measurement.",
                **evidence,
            )
        evidence["ellipsoid"] = ellipsoid.name
        return result(
            "crs.metric_operation",
            PASS,
            f"The CRS of {path} ({crs['name']}) defines an ellipsoid ({ellipsoid.name}), so it suits a geodesic "
            f"'{operation}' measured on that ellipsoid, whatever its projection. This check does not check the "
            "measured values themselves.",
            **evidence,
        )
    if kind == "geographic":
        return result(
            "crs.metric_operation",
            FAIL,
            f"Operation '{operation}' on {path} uses a geographic CRS (units: {units}), "
            "so distances and areas would be in degrees. Reproject to a projected CRS first.",
            **evidence,
        )
    if kind == "geocentric":
        return result(
            "crs.metric_operation",
            FAIL,
            f"Operation '{operation}' on {path} uses a geocentric CRS (units: {units}); its X, Y and Z axes are "
            "Earth-centred Cartesian coordinates, not map distances. Reproject to a projected CRS first.",
            **evidence,
        )
    if kind == "projected" and is_web_mercator(crs):
        evidence["web_mercator"] = True
        distortion = web_mercator_distortion(crs, bounds)
        detail = ""
        if distortion is not None:
            evidence["distortion"] = distortion
            detail = (f" (at latitude {distortion['center_latitude']}: about {distortion['linear_error_pct']}% distance "
                      f"and {distortion['area_error_pct']}% area error)")
        label = f"EPSG:{crs['epsg']}" if crs["epsg"] else crs["name"]
        return result(
            "crs.metric_operation",
            FAIL,
            f"Operation '{operation}' on {path} uses Web Mercator ({label}), a display projection whose scale grows "
            f"with latitude, so planar distances and areas are distorted{detail}. Reproject to a local projected or "
            "equal-area CRS first.",
            **evidence,
        )
    if kind == "projected" and _is_metric_or_foot(units):
        return result(
            "crs.metric_operation",
            PASS,
            f"Projected CRS in {units} is suitable for '{operation}' on {path}.",
            **evidence,
        )
    if kind == "projected":
        return result(
            "crs.metric_operation",
            WARN,
            f"Units for '{operation}' on {path} cannot be confirmed: the projected CRS uses units '{units}'. "
            "Confirm they are metric or foot-based before the operation.",
            **evidence,
        )
    return result(
        "crs.metric_operation",
        WARN,
        f"Units for '{operation}' on {path} cannot be confirmed: {crs['name']} has no projected horizontal "
        "component. Confirm the operation's units before using it.",
        **evidence,
    )


def _lon_in_range(lon: float, west: float, east: float, tol: float) -> bool:
    if west <= east:
        return west - tol <= lon <= east + tol
    return lon >= west - tol or lon <= east + tol  # an area of use crossing the antimeridian


def _inside(wgs: tuple, west: float, south: float, east: float, north: float,
            tol: float = AREA_OF_USE_TOLERANCE_DEG, lon_tol: float | None = None) -> bool:
    minx, miny, maxx, maxy = wgs
    lon_tol = tol if lon_tol is None else lon_tol
    if miny < south - tol or maxy > north + tol:
        return False
    return _lon_in_range(minx, west, east, lon_tol) and _lon_in_range(maxx, west, east, lon_tol)


def _lon_outside(lon: float, west: float, east: float) -> float:
    """Degrees of longitude by which `lon` lies outside [west, east] (0 inside), across the antimeridian too."""
    if _lon_in_range(lon, west, east, 0.0):
        return 0.0
    return min((west - lon) % 360.0, (lon - east) % 360.0)


def _is_transverse_mercator(crs_wkt: str) -> bool:
    horizontal = _horizontal_component(CRS.from_wkt(crs_wkt))
    method = getattr(getattr(horizontal, "coordinate_operation", None), "method_name", None) or ""
    return method.lower().startswith("transverse mercator")


def _null_island_coordinates(dataset: dict, crs_wkt: str) -> tuple[int, int]:
    """(coordinates at Null Island, all coordinates) of a vector layer: its points and vertices transformed to WGS 84
    longitude/latitude, read in bounded chunks as the inspector reads them."""
    transformer = Transformer.from_crs(CRS.from_wkt(crs_wkt), "EPSG:4326", always_xy=True)
    at_null = total = offset = 0
    source, source_layer = resolve_vector_source(dataset["path"], dataset.get("layer"))
    while True:
        _meta, _fids, wkb, _fields = pyogrio.raw.read(source, layer=source_layer, columns=[],
                                                       skip_features=offset, max_features=CHUNK_SIZE)
        if wkb is None or not len(wkb):
            break
        xy = shapely.get_coordinates(shapely.from_wkb(wkb))
        if len(xy):
            lon, lat = transformer.transform(xy[:, 0], xy[:, 1])
            at_null += int(((np.abs(lon) < NULL_ISLAND_EPS_DEG) & (np.abs(lat) < NULL_ISLAND_EPS_DEG)).sum())
            total += len(xy)
        offset += len(wkb)
        if len(wkb) < CHUNK_SIZE:
            break
    return at_null, total


def _aoi_polygon(aoi: dict, bounds: tuple) -> shapely.Geometry | None:
    types = aoi.get("geometry_types")
    if not types or not set(types) <= {"Polygon", "MultiPolygon"} or bounds[2] - bounds[0] >= 180:
        return None
    source, layer = resolve_vector_source(aoi["path"], aoi.get("layer"))
    polygon = shapely.union_all(shapely.from_wkb(pyogrio.raw.read(source, layer=layer, columns=[])[2]))
    if polygon.is_empty or not polygon.is_valid:
        return None
    transformer = Transformer.from_crs(CRS.from_wkt(aoi["crs"]["wkt"]), "EPSG:4326", always_xy=True)
    def project(xy):
        x, y = transformer.transform(xy[:, 0], xy[:, 1])
        return np.column_stack((x, y))

    polygon = shapely.transform(polygon, project)
    return polygon if polygon.is_valid else None


def _aoi_coordinate_shares(dataset: dict, aoi_wgs: tuple, polygon=None) -> tuple[int, int, int]:
    """(coordinates inside the AOI as read, inside it with x and y exchanged, all coordinates) of a vector
    layer in a geographic CRS, where x is longitude. Both readings are transformed from the layer's CRS to
    WGS 84 before they meet the AOI box, which is in WGS 84. Read in bounded chunks as the inspector reads them."""
    west, south, east, north = aoi_wgs
    to_wgs = Transformer.from_crs(CRS.from_wkt(dataset["crs"]["wkt"]), "EPSG:4326", always_xy=True)

    def _in_box(x: np.ndarray, y: np.ndarray) -> int:
        with np.errstate(invalid="ignore"):
            lon, lat = (np.asarray(v, dtype=float) for v in to_wgs.transform(x, y, errcheck=False))
        if polygon is not None:
            return int(np.count_nonzero(shapely.intersects_xy(polygon, lon, lat)))
        return int(((lon >= west) & (lon <= east) & (lat >= south) & (lat <= north)).sum())

    inside = swapped = total = offset = 0
    source, source_layer = resolve_vector_source(dataset["path"], dataset.get("layer"))
    while True:
        _meta, _fids, wkb, _fields = pyogrio.raw.read(source, layer=source_layer, columns=[],
                                                       skip_features=offset, max_features=CHUNK_SIZE)
        if wkb is None or not len(wkb):
            break
        xy = shapely.get_coordinates(shapely.from_wkb(wkb))
        if len(xy):
            inside += _in_box(xy[:, 0], xy[:, 1])
            swapped += _in_box(xy[:, 1], xy[:, 0])
            total += len(xy)
        offset += len(wkb)
        if len(wkb) < CHUNK_SIZE:
            break
    return inside, swapped, total


def _overlaps(wgs: tuple, west: float, south: float, east: float, north: float) -> bool:
    minx, miny, maxx, maxy = wgs
    if maxy < south or miny > north:
        return False
    if west <= east:
        return not (maxx < west or minx > east)
    return maxx >= west or minx <= east


def _wgs84_bounds(crs_wkt: str, bounds) -> tuple[float, float, float, float]:
    """The WGS 84 box of the corners and centre of `bounds`, in longitude/latitude order."""
    minx, miny, maxx, maxy = (float(v) for v in bounds)
    transformer = Transformer.from_crs(CRS.from_wkt(crs_wkt), "EPSG:4326", always_xy=True)
    lons, lats = transformer.transform([minx, maxx, minx, maxx, (minx + maxx) / 2.0],
                                       [miny, miny, maxy, maxy, (miny + maxy) / 2.0])
    if not all(math.isfinite(v) for v in (*lons, *lats)):
        raise ValueError("bounds do not transform to finite WGS 84 coordinates")
    return min(lons), min(lats), max(lons), max(lats)


def _finite_bounds(bounds) -> bool:
    return (isinstance(bounds, (list, tuple)) and len(bounds) == 4
            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in bounds))


def check_area_of_use(datasets: list[dict], *, aoi: dict | None = None, bounds_only: bool = False) -> list:
    """Opt-in geographic sanity: each dataset's bounds are valid degrees when its CRS is geographic, do not
    collapse at Null Island (0, 0), touch a declared AOI, and lie inside the CRS's declared area of use. A vector
    layer also fails when any of its coordinates lies at Null Island, unless the declared AOI contains (0, 0).
    A point layer in a geographic CRS checked against an AOI fails as swapped when most of its coordinates
    fall inside the AOI box only with latitude and longitude exchanged (SWAP_INSIDE_SHARE_MIN, SWAP_READ_SHARE_MAX).

    Bounds wholly outside the area of use fail (with a hint when swapping latitude and longitude lands
    inside it); bounds that only extend past it warn. A transverse Mercator CRS (a UTM zone, a national grid)
    accepts bounds up to TRANSVERSE_MERCATOR_MARGIN_DEG of longitude past its area of use, since grids extend zones."""
    if not datasets:
        return [result("crs.area_of_use", NOT_RUN, "No vector or raster input to check against its CRS area of use.")]
    aoi_wgs = None
    aoi_polygon = None
    if aoi is not None:
        try:
            if aoi.get("crs") is None or not _finite_bounds(aoi.get("bounds")):
                raise ValueError("it has no CRS or no finite bounds")
            aoi_wgs = _wgs84_bounds(aoi["crs"]["wkt"], aoi["bounds"])
        except Exception as error:
            return [result("crs.area_of_use", NOT_RUN, f"Cannot compare with the AOI {aoi.get('path')}: {error}.",
                           input=_label(dataset), aoi=aoi.get("path")) for dataset in datasets]
        if any(set(d.get("geometry_types") or ("unknown",)) <= SWAP_GEOMETRY_TYPES for d in datasets):
            try:
                aoi_polygon = _aoi_polygon(aoi, aoi_wgs)
            except (ValueError, OSError, pyogrio.errors.DataSourceError, shapely.errors.GEOSException):
                pass

    results = []
    for dataset in datasets:
        path = _label(dataset)
        crs, bounds = dataset["crs"], dataset.get("bounds")
        evidence: dict = {"input": path, "bounds": bounds, "epsg": crs["epsg"] if crs else None}
        if aoi_wgs is not None:
            evidence.update(aoi=aoi.get("path"), aoi_wgs84_bounds=[round(v, 6) for v in aoi_wgs])
        if crs is None:
            results.append(result("crs.area_of_use", NOT_RUN, f"Cannot check {path} against a CRS area of use: no CRS "
                                  "defined.", **evidence))
            continue
        if not _finite_bounds(bounds):
            results.append(result("crs.area_of_use", NOT_RUN, f"Cannot check {path} against its CRS area of use: no "
                                  "finite bounds.", **evidence))
            continue
        if (aoi_wgs is not None and dataset.get("kind") == "vector" and crs["horizontal_kind"] == "geographic"
                and set(dataset.get("geometry_type_counts") or {"unknown": 0}) <= SWAP_GEOMETRY_TYPES):
            try:
                inside, swapped, total = _aoi_coordinate_shares(dataset, aoi_wgs, aoi_polygon)
            except Exception:
                total = 0  # unreadable coordinates: the checks below report it
            if total:
                read_share, swapped_share = inside / total, swapped / total
                evidence.update(coordinate_count=total, aoi_coordinate_share=round(read_share, 6),
                                swapped_aoi_coordinate_share=round(swapped_share, 6))
                if aoi_polygon is not None:
                    evidence["aoi_comparison"] = "polygon"
                polygon_contrast = aoi_polygon is not None and swapped == total and read_share <= 0.60
                if polygon_contrast or (swapped_share >= SWAP_INSIDE_SHARE_MIN and read_share <= SWAP_READ_SHARE_MAX):
                    evidence["swapped_axes_suspected"] = True
                    aoi_label = "AOI polygon" if aoi_polygon is not None else "AOI box"
                    results.append(result(
                        "crs.area_of_use", FAIL,
                        f"{path}: {read_share:.1%} of its {total} coordinates lie inside the {aoi_label} "
                        f"{evidence['aoi_wgs84_bounds']} as read, but {swapped_share:.1%} do with latitude and "
                        "longitude exchanged. The axes are swapped: latitude was written as x. Write longitude as x "
                        "(pyproj always_xy=True, GDAL OAMS_TRADITIONAL_GIS_ORDER).", **evidence))
                    continue
        minx, miny, maxx, maxy = (float(v) for v in bounds)
        x_extent, y_extent = max(abs(minx), abs(maxx)), max(abs(miny), abs(maxy))
        lat_limit = {"grad": 100.0, "radian": math.pi / 2}.get(crs["horizontal_axis_units"], 90.0)
        if crs["horizontal_kind"] == "geographic" and (y_extent > lat_limit + 0.0001
                                                       or x_extent > 2 * lat_limit + 0.0001):
            evidence["invalid_geographic_bounds"] = True
            hint = ""
            if y_extent > lat_limit + 0.0001 and x_extent <= lat_limit and y_extent <= 2 * lat_limit:
                evidence["swapped_axes_suspected"] = True
                hint = " Swapping longitude and latitude puts both axes within range."
            results.append(result(
                "crs.area_of_use", FAIL,
                f"{path} has a geographic CRS but bounds [{minx:.6g}, {miny:.6g}, {maxx:.6g}, {maxy:.6g}] outside "
                f"the valid angular range [-{2 * lat_limit:g}, {2 * lat_limit:g}] x [-{lat_limit:g}, {lat_limit:g}]."
                + hint, **evidence))
            continue
        try:
            wgs = _wgs84_bounds(crs["wkt"], bounds)
        except Exception as error:
            if bounds_only:  # a local or engineering CRS has no WGS 84 position to screen
                continue
            results.append(result("crs.area_of_use", FAIL, f"The bounds of {path} do not transform to WGS 84 under its "
                                  f"declared CRS ({error}).", **evidence))
            continue
        evidence["wgs84_bounds"] = [round(v, 6) for v in wgs]
        if not bounds_only and max(abs(v) for v in wgs) < NULL_ISLAND_EPS_DEG:
            evidence["null_island_suspected"] = True
            results.append(result(
                "crs.area_of_use", FAIL,
                f"{path} collapses at Null Island (0, 0) in WGS 84 ({evidence['wgs84_bounds']}); look for zeroed "
                "or missing coordinates or a wrong CRS assignment.", **evidence))
            continue
        if not bounds_only and dataset.get("kind") == "vector":
            try:
                at_null, total = _null_island_coordinates(dataset, crs["wkt"])
            except Exception as error:
                results.append(result("crs.area_of_use", NOT_RUN, f"Cannot read the coordinates of {path} to look for "
                                      f"Null Island ({error}).", **evidence))
                continue
            evidence.update(coordinate_count=total, null_island_coordinates=at_null,
                            null_island_share=round(at_null / total, 6) if total else None)
            aoi_has_null_island = aoi_wgs is not None and aoi_wgs[0] <= 0 <= aoi_wgs[2] and aoi_wgs[1] <= 0 <= aoi_wgs[3]
            if at_null and aoi_has_null_island:
                evidence["aoi_contains_null_island"] = True
            elif at_null:
                evidence["null_island_suspected"] = True
                results.append(result(
                    "crs.area_of_use", FAIL,
                    f"{path} has {at_null} of {total} coordinates ({at_null / total:.1%}) at Null Island (0, 0) in "
                    f"WGS 84, though its bounds {evidence['wgs84_bounds']} do not collapse there; look for zeroed or "
                    "missing coordinates written as (0, 0).", **evidence))
                continue
        if aoi_wgs is not None and not _overlaps(wgs, *aoi_wgs):
            evidence["outside_aoi"] = True
            results.append(result(
                "crs.area_of_use", FAIL,
                f"{path} (WGS 84 bounds {evidence['wgs84_bounds']}) does not touch the AOI "
                f"{evidence['aoi_wgs84_bounds']}.", **evidence))
            continue
        area = CRS.from_wkt(crs["wkt"]).area_of_use
        if area is None and crs["epsg"]:
            area = CRS.from_epsg(crs["epsg"]).area_of_use  # a CRS read from a file can lose its area of use
        if area is None:
            if aoi_wgs is not None:
                results.append(result("crs.area_of_use", PASS, f"{path} touches the AOI; its CRS declares no area of "
                                      "use to compare with.", **evidence))
            else:
                results.append(result("crs.area_of_use", NOT_RUN, f"The CRS of {path} declares no area of use; only "
                                      "Null Island and the degree range were checked.", **evidence))
            continue
        extent = (area.west, area.south, area.east, area.north)
        evidence["crs_area_of_use"] = {"name": area.name, "west": area.west, "south": area.south,
                                       "east": area.east, "north": area.north}
        if _inside(wgs, *extent):
            results.append(result("crs.area_of_use", PASS, f"{path} (WGS 84 bounds {evidence['wgs84_bounds']}) lies "
                                  f"inside the area of use of its CRS ({area.name}).", **evidence))
            continue
        if _is_transverse_mercator(crs["wkt"]) and _inside(wgs, *extent, lon_tol=TRANSVERSE_MERCATOR_MARGIN_DEG):
            overflow = max(_lon_outside(wgs[0], area.west, area.east), _lon_outside(wgs[2], area.west, area.east))
            evidence.update(transverse_mercator_margin_deg=TRANSVERSE_MERCATOR_MARGIN_DEG,
                            longitude_overflow_deg=round(overflow, 6))
            results.append(result(
                "crs.area_of_use", PASS,
                f"{path} (WGS 84 bounds {evidence['wgs84_bounds']}) extends {overflow:.2f} degrees of longitude past "
                f"the area of use of its CRS [{area.west}, {area.south}, {area.east}, {area.north}] ({area.name}), "
                f"within the {TRANSVERSE_MERCATOR_MARGIN_DEG:g} degrees accepted for a transverse Mercator zone, "
                "which national grids routinely extend.", **evidence))
            continue
        if crs["horizontal_kind"] == "geographic" and _inside((wgs[1], wgs[0], wgs[3], wgs[2]), *extent):
            evidence["swapped_axes_suspected"] = True
        if _overlaps(wgs, *extent):
            if bounds_only:
                # The reprojected envelope can extend beyond the geometry it contains.
                continue
            evidence["extends_past_area_of_use"] = True
            results.append(result(
                "crs.area_of_use", WARN,
                f"{path} (WGS 84 bounds {evidence['wgs84_bounds']}) extends past the area of use of its CRS "
                f"[{area.west}, {area.south}, {area.east}, {area.north}] ({area.name}), where its accuracy is not "
                "defined.", **evidence))
            continue
        hint = (" Swapping latitude and longitude lands inside it: check the axis order."
                if evidence.get("swapped_axes_suspected") else "")
        results.append(result(
            "crs.area_of_use", WARN if bounds_only and not hint else FAIL,
            f"{path} (WGS 84 bounds {evidence['wgs84_bounds']}) lies outside the area of use of its CRS "
            f"[{area.west}, {area.south}, {area.east}, {area.north}] ({area.name}).{hint}", **evidence))
    return results

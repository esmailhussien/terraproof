"""Geometry checks: geometry.valid, geometry.non_empty, geometry.type_consistent, geometry.winding, and the
opt-in layer topology checks geometry.duplicates and geometry.overlaps."""

from __future__ import annotations

import pyogrio.raw
import shapely

from terraproof._common import resolve_vector_source
from terraproof.checks.base import FAIL, NOT_RUN, PASS, WARN, result

TOPOLOGY_SAMPLE_LIMIT = 10
# Intersection areas at or below this (in squared CRS units) count as shared edges, not overlaps.
OVERLAP_AREA_EPS = 1e-9
POLYGONAL = ("Polygon", "MultiPolygon")

# Multi-part and single-part types count as one family, so Polygon + MultiPolygon is consistent.
GEOMETRY_FAMILY = {
    "Point": "point",
    "MultiPoint": "point",
    "LineString": "line",
    "LinearRing": "line",
    "MultiLineString": "line",
    "Polygon": "polygon",
    "MultiPolygon": "polygon",
    "GeometryCollection": "collection",
}


def check_geometry(dataset: dict) -> list:
    path = dataset["path"]
    geometry = dataset["geometry"]
    results = []
    if fields := dataset.get("non_ascii_fields_without_cpg"):
        results.append(result(
            "vector.text_encoding", WARN,
            f"{path} has non-ASCII attributes and no non-empty .cpg. The DBF fallback can decode Arabic or "
            "other text incorrectly. Verify the source encoding and re-export with an explicit code page "
            "or use UTF-8 GeoPackage.", input=path, fields=fields,
        ))

    invalid = geometry["invalid_count"]
    if invalid:
        results.append(
            result(
                "geometry.valid",
                FAIL,
                f"{invalid} invalid geometries in {path}; first feature indices (0-based): "
                f"{geometry['invalid_indices']}.",
                input=path,
                invalid_count=invalid,
                first_invalid_indices=geometry["invalid_indices"],
            )
        )
    else:
        results.append(result("geometry.valid", PASS, f"All geometries in {path} are valid.", input=path))

    null_count, empty_count = geometry["null_count"], geometry["empty_count"]
    if null_count or empty_count:
        results.append(
            result(
                "geometry.non_empty",
                WARN,
                f"{path} has {null_count} null and {empty_count} empty geometries.",
                input=path,
                null_count=null_count,
                empty_count=empty_count,
                null_indices=geometry["null_indices"],
                empty_indices=geometry["empty_indices"],
            )
        )
    else:
        results.append(result("geometry.non_empty", PASS, f"No null or empty geometries in {path}.", input=path))

    counts = dataset["geometry_type_counts"]
    families = sorted({GEOMETRY_FAMILY.get(name, name) for name in counts})
    if len(families) > 1:
        results.append(
            result(
                "geometry.type_consistent",
                WARN,
                f"{path} mixes geometry families: {', '.join(families)}.",
                input=path,
                geometry_type_counts=counts,
                families=families,
            )
        )
    else:
        results.append(
            result("geometry.type_consistent", PASS, f"{path} has one geometry family.", input=path,
                   geometry_type_counts=counts)
        )

    # Only GeoJSON has a ring-orientation rule (RFC 7946); other drivers are not checked. It warns: RFC 7946
    # 3.1.6 binds writers but tells parsers not to reject such polygons, and orientation changes no
    # coordinate, area or topology. A warning still keeps a contract from decision-grade.
    winding = geometry.get("winding")
    if winding is not None:
        breaks = winding["right_hand_rule_break_count"]
        if breaks:
            results.append(
                result(
                    "geometry.winding",
                    WARN,
                    f"{breaks} features in {path} break the RFC 7946 right-hand rule (exterior rings counterclockwise, "
                    f"holes clockwise); first feature indices (0-based): {winding['right_hand_rule_break_indices']}. "
                    "Rewrite the rings, e.g. with GDAL's RFC7946=YES layer option.",
                    input=path,
                    right_hand_rule_break_count=breaks,
                    first_break_indices=winding["right_hand_rule_break_indices"],
                )
            )
        else:
            results.append(
                result("geometry.winding", PASS, f"Polygon rings in {path} follow the RFC 7946 right-hand rule.", input=path)
            )
    return results


def check_topology(dataset: dict) -> list:
    """Opt-in layer topology: `geometry.duplicates` (topologically equal features, whatever their vertex order)
    and `geometry.overlaps` (polygon pairs sharing positive area; shared edges are allowed).

    Candidate pairs come from a Shapely STRtree. Null, empty and invalid geometries are skipped here; the
    per-feature checks report them. `geometry.overlaps` is omitted for a layer with no polygons."""
    path = dataset["path"]
    try:
        source, source_layer = resolve_vector_source(path, dataset.get("layer"))
        _meta, _fids, raw, _fields = pyogrio.raw.read(source, layer=source_layer, columns=[])
    except Exception as error:
        return [result("geometry.duplicates", NOT_RUN, f"Cannot read geometries from {path}: {error}", input=path),
                result("geometry.overlaps", NOT_RUN, f"Cannot read geometries from {path}: {error}", input=path)]
    geoms = shapely.from_wkb(raw) if raw is not None else []
    indices = [i for i, g in enumerate(geoms)
               if g is not None and not shapely.is_empty(g) and shapely.is_valid(g)]
    valid = [geoms[i] for i in indices]
    skipped = len(geoms) - len(valid)
    polygons = sum(1 for g in valid if g.geom_type in POLYGONAL)

    duplicates: list[tuple[int, int]] = []
    overlaps: list[tuple[int, int, float]] = []
    if len(valid) >= 2:
        left, right = shapely.STRtree(valid).query(valid, predicate="intersects")
        for li, ri in zip(left.tolist(), right.tolist()):
            if li >= ri:
                continue
            a, b = valid[li], valid[ri]
            if shapely.equals(a, b):
                duplicates.append((indices[li], indices[ri]))
            elif a.geom_type in POLYGONAL and b.geom_type in POLYGONAL and not shapely.touches(a, b):
                area = float(shapely.area(shapely.intersection(a, b)))
                if area > OVERLAP_AREA_EPS:
                    overlaps.append((indices[li], indices[ri], area))

    results = []
    if duplicates:
        results.append(result(
            "geometry.duplicates", FAIL,
            f"{len(duplicates)} pair(s) of topologically equal geometries in {path}; first pairs (0-based feature "
            f"indices): {duplicates[:TOPOLOGY_SAMPLE_LIMIT]}.",
            input=path, duplicate_pair_count=len(duplicates), skipped_geometries=skipped,
            sample_pairs=[list(pair) for pair in duplicates[:TOPOLOGY_SAMPLE_LIMIT]]))
    else:
        results.append(result("geometry.duplicates", PASS,
                              f"No two of the {len(valid)} valid geometries in {path} are topologically equal.",
                              input=path, duplicate_pair_count=0, skipped_geometries=skipped))
    if not polygons:
        return results
    if overlaps:
        total = sum(area for _, _, area in overlaps)
        results.append(result(
            "geometry.overlaps", FAIL,
            f"{len(overlaps)} pair(s) of overlapping polygons in {path} (total overlap {total:.6g} squared CRS units); "
            f"first pairs: {[(i, j) for i, j, _ in overlaps[:TOPOLOGY_SAMPLE_LIMIT]]}.",
            input=path, polygon_count=polygons, overlap_pair_count=len(overlaps), total_overlap_area=round(total, 6),
            sample_pairs=[{"pair": [i, j], "area": round(area, 6)} for i, j, area in overlaps[:TOPOLOGY_SAMPLE_LIMIT]]))
    else:
        results.append(result("geometry.overlaps", PASS,
                              f"No two of the {polygons} valid polygons in {path} share a positive area.",
                              input=path, polygon_count=polygons, overlap_pair_count=0))
    return results

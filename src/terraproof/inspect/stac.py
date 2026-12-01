"""Local STAC Item inspection. Only files on disk are read; nothing is fetched."""

from __future__ import annotations

import json
import os

from terraproof._common import InputError


def inspect_stac_item(path: str | os.PathLike) -> dict:
    """Describe a local STAC Item: identity, time, projection, and asset band scaling."""
    path = os.fspath(path)
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or data.get("type") != "Feature" or "stac_version" not in data:
        raise InputError(f"not a STAC Item (needs \"type\": \"Feature\" and \"stac_version\"): {path}")

    properties = data.get("properties") or {}
    assets = {}
    for key, asset in sorted((data.get("assets") or {}).items()):
        if not isinstance(asset, dict):
            continue
        raw_bands = asset.get("raster:bands")
        prefix = ""
        if not raw_bands and isinstance(asset.get("bands"), list):
            raw_bands = asset.get("bands")
            prefix = "raster:"
        bands = []
        for band in raw_bands or []:
            if not isinstance(band, dict):
                continue
            entry = {
                "scale": band.get(prefix + "scale") if prefix else band.get("scale"),
                "offset": band.get(prefix + "offset") if prefix else band.get("offset"),
            }
            if band.get("nodata") is not None:
                entry["nodata"] = band.get("nodata")
            bands.append(entry)
        assets[key] = {
            "href": asset.get("href"),
            "type": asset.get("type"),
            "roles": list(asset.get("roles") or []),
            "bands": bands,
        }

    links = [
        {"rel": link.get("rel"), "href": link.get("href")}
        for link in (data.get("links") or [])
        if isinstance(link, dict) and link.get("rel") in ("self", "collection", "root", "parent")
    ]
    earthsearch_properties = sorted(
        key for key in properties if isinstance(key, str) and key.startswith("earthsearch:")
    )

    return {
        "kind": "stac",
        "path": path,
        "id": data.get("id"),
        "collection": data.get("collection"),
        "datetime": properties.get("datetime"),
        "start_datetime": properties.get("start_datetime"),
        "end_datetime": properties.get("end_datetime"),
        "bbox": data.get("bbox"),
        "proj_epsg": properties.get("proj:epsg"),
        "proj_code": properties.get("proj:code"),
        "sat_orbit_state": properties.get("sat:orbit_state"),
        "sat_relative_orbit": properties.get("sat:relative_orbit"),
        "s2_processing_baseline": properties.get("s2:processing_baseline"),
        "earthsearch_boa_offset_applied": properties.get("earthsearch:boa_offset_applied"),
        "earthsearch_properties": earthsearch_properties,
        "links": links,
        "assets": assets,
    }

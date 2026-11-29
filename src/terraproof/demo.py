"""`terraproof demo`: a small offline workspace of deliberate geospatial mistakes, audited.

It writes synthetic data with one mistake each (parcels measured in Web Mercator, stations with swapped
latitude and longitude, a train/test split that leaks, Sentinel-2 Items across processing baseline 04.00,
Sentinel-1 Items from different orbits, a population grid resampled bilinearly, and a script with silent
mistakes), audits it, adds the mass-conservation check for the population grid, and saves the JSON report
and English and Arabic HTML reports. Nothing is downloaded.

    python -m terraproof demo --out-dir terraproof-demo
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pyogrio.raw
import pyproj
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.warp import reproject
import shapely
from shapely.geometry import Point, box

from terraproof.audit import audit_paths
from terraproof.checks import run_checks
from terraproof.checks.base import CheckResult
from terraproof.evidence import build_report, render_html, to_json
from terraproof.inspect import inspect_dataset


def _write_vector(path: Path, geoms: list, crs: str) -> Path:
    geometry = np.array([shapely.to_wkb(g) for g in geoms], dtype=object)
    field_data = [np.arange(len(geoms), dtype=np.int64)]
    driver = "GeoJSON" if path.suffix.lower() == ".geojson" else "GPKG"
    pyogrio.raw.write(
        path,
        geometry=geometry,
        field_data=field_data,
        fields=["id"],
        geometry_type=geoms[0].geom_type,
        crs=crs,
        driver=driver,
    )
    return path


def _write_raster(path: Path, data: np.ndarray, *, crs: str, transform) -> Path:
    arr = np.asarray(data, dtype=np.float32)[np.newaxis, :, :]
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=arr.shape[1],
        width=arr.shape[2],
        count=1,
        dtype="float32",
        crs=crs,
        transform=transform,
        nodata=-9999.0,
        tiled=True,
        blockxsize=256,
        blockysize=256,
    ) as dst:
        dst.write(arr)
    return path


def _write_stac(path: Path, item_id: str, properties: dict, collection: str) -> Path:
    doc = {
        "type": "Feature",
        "stac_version": "1.0.0",
        "id": item_id,
        "collection": collection,
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[31.0, 30.0], [31.5, 30.0], [31.5, 30.5], [31.0, 30.5], [31.0, 30.0]]],
        },
        "bbox": [31.0, 30.0, 31.5, 30.5],
        "properties": {"proj:epsg": 32636, **properties},
        "assets": {"data": {"href": f"{item_id}.tif", "type": "image/tiff; application=geotiff"}},
        "links": [],
    }
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return path


def generate_demo(out_dir: str | Path) -> dict[str, Path | str | int]:
    """Write the demo workspace, audit it, and save the JSON and English/Arabic HTML reports."""
    root = Path(out_dir).resolve()
    data_dir = root / "workspace"
    data_dir.mkdir(parents=True, exist_ok=True)

    # 1. Cairo parcels projected in Web Mercator (EPSG:3857) -> metric area distortion (~33%)
    tx = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    x0, y0 = tx.transform(31.20, 30.00)
    x1, y1 = tx.transform(31.28, 30.08)
    _write_vector(data_dir / "parcels_webmercator.gpkg", [box(x0, y0, x1, y1)], "EPSG:3857")

    # 2. Swapped lat/lon coordinates inside NAD83 (EPSG:4269) -> outside CRS area of use
    _write_vector(data_dir / "swapped_stations.gpkg", [Point(40.71, -74.00)], "EPSG:4269")

    # 3. GeoAI train/test split with spatial leakage (co-located & <200 m samples in EPSG:4326)
    _write_vector(
        data_dir / "crop_train.geojson",
        [Point(31.2000, 30.0200), Point(31.2100, 30.0200), Point(31.2200, 30.0200)],
        "EPSG:4326",
    )
    _write_vector(
        data_dir / "crop_test.geojson",
        [Point(31.2000, 30.0200), Point(31.2106, 30.0200), Point(31.2800, 30.0500)],
        "EPSG:4326",
    )

    # 4. Mixed Sentinel-2 Processing Baseline (pre-04.00 vs post-04.00 -0.1 offset shift)
    _write_stac(
        data_dir / "s2_2021_pre0400.json",
        "S2A_MSIL2A_20210715",
        {"datetime": "2021-07-15T08:30:00Z", "s2:processing_baseline": "03.01"},
        "sentinel-2-l2a",
    )
    _write_stac(
        data_dir / "s2_2023_post0400.json",
        "S2A_MSIL2A_20230715",
        {"datetime": "2023-07-15T08:30:00Z", "s2:processing_baseline": "05.09"},
        "sentinel-2-l2a",
    )

    # 5. Mixed Sentinel-1 SAR orbits (ascending orbit 87 vs descending orbit 160)
    _write_stac(
        data_dir / "s1_pre_asc.json",
        "S1A_IW_GRDH_PRE",
        {"datetime": "2024-03-01T04:00:00Z", "sat:orbit_state": "ascending", "sat:relative_orbit": 87},
        "sentinel-1-grd",
    )
    _write_stac(
        data_dir / "s1_post_desc.json",
        "S1A_IW_GRDH_POST",
        {"datetime": "2024-03-13T16:00:00Z", "sat:orbit_state": "descending", "sat:relative_orbit": 160},
        "sentinel-1-grd",
    )

    # 6. Extensive population count grid resampled with bilinear (loses ~55.6% total population)
    pop_src = np.full((12, 12), 10.0, dtype=np.float32)
    pop_src_path = _write_raster(
        data_dir / "population_10m_source.tif",
        pop_src,
        crs="EPSG:32636",
        transform=from_origin(320000.0, 3330000.0, 10.0, 10.0),
    )
    pop_bad = np.empty((8, 8), dtype=np.float32)
    reproject(
        source=pop_src,
        destination=pop_bad,
        src_transform=from_origin(320000.0, 3330000.0, 10.0, 10.0),
        src_crs="EPSG:32636",
        dst_transform=from_origin(320000.0, 3330000.0, 15.0, 15.0),
        dst_crs="EPSG:32636",
        resampling=Resampling.bilinear,
    )
    pop_dst_path = _write_raster(
        data_dir / "population_15m_bilinear.tif",
        pop_bad,
        crs="EPSG:32636",
        transform=from_origin(320000.0, 3330000.0, 15.0, 15.0),
    )

    # 7. Python script with silent geospatial bugs (TP001 Web Mercator buffer + TP004 dB mean)
    (data_dir / "pipeline.py").write_text(
        'import geopandas as gpd\n'
        'import numpy as np\n\n'
        'gdf = gpd.read_file("parcels_webmercator.gpkg").to_crs("EPSG:3857")\n'
        'buffered = gdf.buffer(500)\n'
        'sigma0_db = np.array([-12.0, -18.0])\n'
        'bad_mean = np.mean(sigma0_db)\n',
        encoding="utf-8",
    )

    # The audit needs no declaration; the population grid's source is declared for raster.mass_conservation.
    audited = audit_paths([data_dir], operation="area", leakage_buffer_m=200.0)
    mass_check = [r for r in run_checks([inspect_dataset(str(pop_dst_path))],
                                        mass_source=inspect_dataset(str(pop_src_path)))
                  if r.id == "raster.mass_conservation"]
    rebuilt = build_report(
        inputs=audited["inputs"],
        results=[CheckResult(c["id"], c["family"], c["status"], c["message"], c["evidence"])
                 for c in audited["checks"]] + mass_check,
        parameters={**audited["parameters"], "mass_source": str(pop_src_path)},
    )
    rebuilt.pop("next_step", None)

    json_path = root / "audit_report.json"
    html_en_path = root / "audit_en.html"
    html_ar_path = root / "audit_ar.html"
    json_path.write_text(to_json(rebuilt), encoding="utf-8", newline="\n")
    html_en_path.write_text(render_html(rebuilt, lang="en"), encoding="utf-8", newline="\n")
    html_ar_path.write_text(render_html(rebuilt, lang="ar"), encoding="utf-8", newline="\n")

    return {
        "out_dir": root,
        "workspace": data_dir,
        "json_report": json_path,
        "html_en": html_en_path,
        "html_ar": html_ar_path,
        "grade": rebuilt["grade"],
        "total_checks": len(rebuilt["checks"]),
        "failed_checks": sum(1 for c in rebuilt["checks"] if c["status"] == "fail"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="terraproof demo",
        description="Write a workspace of deliberate geospatial mistakes, audit it, and save the reports.",
    )
    parser.add_argument(
        "--out-dir",
        default="terraproof-demo",
        metavar="DIR",
        help="folder for the demo data and reports (default: terraproof-demo)",
    )
    args = parser.parse_args(argv)
    summary = generate_demo(args.out_dir)
    sys.stdout.write(
        json.dumps(
            {k: str(v) if isinstance(v, Path) else v for k, v in summary.items()},
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

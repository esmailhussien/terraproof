"""Phase 18 material: seed-drawn Natural Earth countries, each with a correct and a swapped point layer (plan §4).

Never imports terraproof. The truth is known by construction: `correct.gpkg` holds the country's populated places
with x = longitude, `swapped.gpkg` the same points with x and y exchanged, both labelled EPSG:4326.

    python tests/phase18_build.py NE_DIR OUT_DIR

NE_DIR holds the unzipped Natural Earth 1:10m `ne_10m_admin_0_countries.shp` and
`ne_10m_populated_places_simple.shp`. OUT_DIR gets one folder per drawn country, a `dry/` folder with one
eligible country outside the draw (for checking the run script), and `manifest.json`.
"""
from __future__ import annotations

import hashlib
import json
import random
import sys
from pathlib import Path

import numpy as np
import pyogrio.raw
import shapely

SEED = 2026120318
DRAW = 40
MIN_PLACES = 5
COUNTRIES = "ne_10m_admin_0_countries.shp"
PLACES = "ne_10m_populated_places_simple.shp"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(path: Path, columns: list[str]) -> tuple[list, dict]:
    meta, _fids, wkb, fields = pyogrio.raw.read(path, columns=columns)
    return list(shapely.from_wkb(wkb)), dict(zip(meta["fields"], fields))


def _write(path: Path, geoms: list) -> None:
    pyogrio.raw.write(path, np.array([shapely.to_wkb(g) for g in geoms], dtype=object),
                      [np.arange(len(geoms), dtype=np.int64)], ["id"], geometry_type=geoms[0].geom_type,
                      crs="EPSG:4326", driver="GPKG")


def _write_case(folder: Path, polygon, points: list) -> dict:
    folder.mkdir(parents=True, exist_ok=False)
    _write(folder / "aoi.gpkg", [polygon])
    _write(folder / "correct.gpkg", [shapely.Point(p.x, p.y) for p in points])
    _write(folder / "swapped.gpkg", [shapely.Point(p.y, p.x) for p in points])
    return {name: _sha256(folder / f"{name}.gpkg") for name in ("aoi", "correct", "swapped")}


def main(ne_dir: Path, out_dir: Path) -> None:
    countries, cfields = _read(ne_dir / COUNTRIES, ["ADM0_A3", "NAME"])
    places, _ = _read(ne_dir / PLACES, ["name"])
    places = [p for p in places if p is not None and not p.is_empty]
    tree = shapely.STRtree(places)

    by_code: dict[str, dict] = {}
    duplicates = []
    for geom, code, name in zip(countries, cfields["ADM0_A3"], cfields["NAME"]):
        if code in by_code:
            duplicates.append(code)
            continue
        inside = [places[i] for i in tree.query(geom, predicate="contains")]
        by_code[code] = {"name": name, "geom": geom, "places": inside}
    eligible = sorted(code for code, c in by_code.items() if len(c["places"]) >= MIN_PLACES)

    rng = random.Random(SEED)
    drawn = rng.sample(eligible, DRAW)
    dry = next(code for code in eligible if code not in drawn)

    out_dir.mkdir(parents=True, exist_ok=False)
    picks = []
    for code in drawn:
        c = by_code[code]
        picks.append({"code": code, "name": c["name"], "places": len(c["places"]),
                      "sha256": _write_case(out_dir / code, c["geom"], c["places"])})
    c = by_code[dry]
    dry_case = {"code": dry, "name": c["name"], "places": len(c["places"]),
                "sha256": _write_case(out_dir / "dry", c["geom"], c["places"])}

    manifest = {
        "seed": SEED, "draw": DRAW, "min_places": MIN_PLACES,
        "sources": {COUNTRIES: _sha256(ne_dir / COUNTRIES), PLACES: _sha256(ne_dir / PLACES)},
        "countries": len(by_code), "duplicate_codes_skipped": duplicates, "eligible": len(eligible),
        "picks": picks, "dry": dry_case,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"eligible {len(eligible)} of {len(by_code)}; drew {len(picks)}; dry {dry}; "
          f"manifest sha256 {_sha256(out_dir / 'manifest.json')}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))

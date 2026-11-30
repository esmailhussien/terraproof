"""Web Mercator in metric checks, vector topology, multi-layer and chunked vector inspection, the static linter,
and Arabic check messages."""

from __future__ import annotations

import ast
import json
import math

import numpy as np
import pyogrio.raw
import pyproj
import pytest
import shapely
from shapely.geometry import Point, Polygon

from terraproof.checks import run_checks
from terraproof.cli import main as cli_main
from terraproof.evidence import ADVISORY, build_report, input_record, render_markdown
from terraproof.inspect import inspect_dataset, inspect_vector
from terraproof.lint import lint_paths, render_lint_markdown
from terraproof.preflight import run_preflight

try:
    import anyio as _anyio
    from mcp import Client as _McpClient
    from terraproof.mcp.server import mcp as _mcp_server
except ImportError:
    _anyio = _McpClient = _mcp_server = None


def _one(results, check_id):
    matches = [item for item in results if item.id == check_id]
    assert len(matches) == 1, f"expected one {check_id}, got {[r.id for r in results]}"
    return matches[0]


def _square(x: float, y: float, size: float = 10.0) -> Polygon:
    return Polygon([(x, y), (x + size, y), (x + size, y + size), (x, y + size)])


def _mercator(lon: float, lat: float) -> tuple[float, float]:
    return pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform(lon, lat)


# --- Web Mercator -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("operation", ["area", "buffer", "distance", "length"])
def test_web_mercator_fails_metric_operations_with_its_distortion(make_vector, evaluate, operation):
    (x0, y0), (x1, y1) = _mercator(31.2, 30.0), _mercator(31.21, 30.01)
    path = make_vector("cairo_3857.gpkg", [Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])], crs="EPSG:3857")
    results, grade = evaluate([path], operation=operation)
    metric = _one(results, "crs.metric_operation")
    assert metric.status == "fail" and grade == ADVISORY and "Web Mercator" in metric.message
    assert metric.evidence["web_mercator"] is True
    scale = 1.0 / math.cos(math.radians(30.005))
    assert metric.evidence["distortion"]["linear_scale_factor"] == pytest.approx(scale, rel=1e-3)
    assert metric.evidence["distortion"]["area_error_pct"] == pytest.approx((scale ** 2 - 1.0) * 100.0, abs=0.5)


def test_a_utm_dataset_still_passes_metric_operations(make_vector, evaluate):
    results, _ = evaluate([make_vector("utm.gpkg", [_square(500000, 5000000)])], operation="area")
    assert _one(results, "crs.metric_operation").status == "pass"


def test_preflight_rejects_web_mercator_inputs_and_targets(make_vector):
    merc = make_vector("merc.gpkg", [_square(*_mercator(31.2, 30.0), 100.0)], crs="EPSG:3857")
    assert _one(run_preflight([inspect_dataset(merc)], {"operation": "area"}), "preflight.metric_crs").status == "fail"
    geographic = make_vector("geo.gpkg", [_square(31.2, 30.0, 0.01)], crs="EPSG:4326")
    metric = _one(run_preflight([inspect_dataset(geographic)],
                                {"operation": "buffer", "reproject": True, "target_crs": "EPSG:3857"}),
                  "preflight.metric_crs")
    assert metric.status == "fail" and metric.evidence["web_mercator"] is True


# --- topology ---------------------------------------------------------------------------------------------------

def test_topology_catches_reordered_duplicates_and_overlaps_but_allows_shared_edges(make_vector):
    adjacent = make_vector("adjacent.gpkg", [_square(500000, 5000000), _square(500010, 5000000)])
    results = run_checks([inspect_dataset(adjacent)], topology=True)
    assert _one(results, "geometry.duplicates").status == "pass"
    assert _one(results, "geometry.overlaps").status == "pass"

    first = Polygon([(500000, 5000000), (500010, 5000000), (500010, 5000010), (500000, 5000010)])
    reordered = Polygon([(500000, 5000010), (500010, 5000010), (500010, 5000000), (500000, 5000000)])
    bad = make_vector("bad_topology.gpkg", [first, reordered, _square(500005, 5000000)])
    results = run_checks([inspect_dataset(bad)], topology=True)
    duplicates, overlaps = _one(results, "geometry.duplicates"), _one(results, "geometry.overlaps")
    assert duplicates.status == "fail" and duplicates.evidence["duplicate_pair_count"] == 1
    assert duplicates.evidence["sample_pairs"] == [[0, 1]]
    assert overlaps.status == "fail" and overlaps.evidence["overlap_pair_count"] == 2


def test_overlaps_are_omitted_for_a_point_layer(make_vector):
    points = make_vector("points.gpkg", [Point(500000, 5000000), Point(500000, 5000000)], geometry_type="Point")
    results = run_checks([inspect_dataset(points)], topology=True)
    assert _one(results, "geometry.duplicates").status == "fail"
    assert not [r for r in results if r.id == "geometry.overlaps"]


def test_topology_cli_and_mcp_reports_match(make_vector, capsys):
    if _anyio is None:
        pytest.skip("the mcp extra is not installed")
    vector = make_vector("overlap.gpkg", [_square(500000, 5000000), _square(500005, 5000000)])
    assert cli_main(["check", vector, "--topology"]) == 3
    cli_report = json.loads(capsys.readouterr().out)

    async def call():
        async with _McpClient(_mcp_server, raise_exceptions=True) as client:
            return await client.call_tool("run_checks", {"paths": [vector], "topology": True})

    assert _anyio.run(call).structured_content["report"] == cli_report


# --- vector inspection ------------------------------------------------------------------------------------------

def test_multilayer_geopackage_and_chunked_inspection(tmp_path, capsys):
    gpkg = tmp_path / "multi.gpkg"
    pyogrio.raw.write(gpkg, shapely.to_wkb([_square(500000 + i * 20, 5000000) for i in range(11)]),
                      [np.arange(11)], ["pid"], layer="parcels", crs="EPSG:32636", geometry_type="Polygon")
    pyogrio.raw.write(gpkg, shapely.to_wkb([Point(500005, 5000005), Point(500025, 5000005)]),
                      [np.array([100, 200])], ["sid"], layer="stations", crs="EPSG:32636", geometry_type="Point")

    whole = inspect_vector(gpkg, layer="parcels", chunk_size=1000)
    assert inspect_vector(gpkg, layer="parcels", chunk_size=3) == whole  # chunked reads add up to one read
    assert whole["layers"] == ["parcels", "stations"] and whole["feature_count"] == 11

    assert cli_main(["inspect", str(gpkg), "--layer", "stations"]) == 0
    stations = json.loads(capsys.readouterr().out)
    assert (stations["layer"], stations["feature_count"], stations["geometry_types"]) == ("stations", 2, ["Point"])
    assert cli_main(["inspect", str(gpkg), "--layer", "missing"]) == 1
    assert "parcels" in capsys.readouterr().err


# --- static linter ----------------------------------------------------------------------------------------------

BAD_SCRIPT = "\n".join([
    "import numpy as np",
    "import geopandas as gpd",
    "from rasterio.enums import Resampling",
    "gdf = gpd.read_file('parcels.gpkg').to_crs('EPSG:3857')",
    "areas = gdf.geometry.area",
    "buf = gdf.buffer(500)",
    "reproj = reproject(scl_mask, dst, resampling=Resampling.bilinear)",
    "gdf = gdf.set_crs('EPSG:32636', allow_override=True)",
    "avg = np.mean(sigma0_db)",
    "url = 'https://example.invalid/item.tif?sig=SECRET123'",
    "raise SystemExit('this script must never run')",
]) + "\n"


def test_linter_flags_all_five_rules_without_running_the_script(tmp_path, capsys):
    bad = tmp_path / "bad_gis.py"
    bad.write_text(BAD_SCRIPT, encoding="utf-8")
    report = lint_paths([bad])
    # TP003 is opt-in by default (Phase 13 found 4/4 flags were deliberate CRS label repairs).
    assert {f["rule_id"] for f in report["findings"]} == {"TP001", "TP002", "TP004", "TP005"}
    assert report["exit_code"] == 3
    with_tp003 = lint_paths([bad], include_rules=["TP003"])
    assert {f["rule_id"] for f in with_tp003["findings"]} == {"TP001", "TP002", "TP003", "TP004", "TP005"}
    arabic = render_lint_markdown(report, lang="ar")
    assert "Web Mercator" in arabic and "بالديسيبل" in arabic

    clean = tmp_path / "clean_gis.py"
    clean.write_text("\n".join([
        "import geopandas as gpd",
        "from rasterio.enums import Resampling",
        "gdf = gpd.read_file('parcels.gpkg').to_crs('EPSG:32636')",
        "areas = gdf.geometry.area",
        "reproj = reproject(scl_mask, dst, resampling=Resampling.nearest)",
    ]) + "\n", encoding="utf-8")
    assert cli_main(["lint", str(clean)]) == 0
    assert json.loads(capsys.readouterr().out)["findings"] == []


def test_linter_scans_ipynb_cells_in_order_without_executing_code(tmp_path, capsys):
    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {},
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": ["# Analysis\n", "gdf.buffer(10)\n"]},
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": [
                    "%matplotlib inline\n",
                    "import geopandas as gpd\n",
                    "gdf = gpd.read_file('parcels.gpkg').to_crs('EPSG:3857')\n",
                ],
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": [
                    "%%time\n",
                    "# line 2 comment\n",
                    "buf = gdf.buffer(500)\n",
                    "reproj = reproject(scl_mask, dst, resampling=Resampling.bilinear)\n",
                    "raise SystemExit('notebook must never execute')\n",
                ],
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": ["%%bash\n", "echo not python at all\n"],
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": "gdf = gdf.to_crs('EPSG:32636')\nok_area = gdf.geometry.area\navg = np.mean(sigma0_db)\n",
            },
        ],
    }
    nb_path = tmp_path / "analysis.ipynb"
    nb_path.write_text(json.dumps(nb), encoding="utf-8")

    # Checkpoint copy inside .ipynb_checkpoints must be skipped by directory scans
    ckpt_dir = tmp_path / ".ipynb_checkpoints"
    ckpt_dir.mkdir()
    (ckpt_dir / "analysis-checkpoint.ipynb").write_text(json.dumps(nb), encoding="utf-8")

    assert cli_main(["lint", str(tmp_path)]) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["files_scanned"] == 1
    assert [(f["rule_id"], f["cell"], f["line"], f["location"]) for f in report["findings"]] == [
        ("TP001", 3, 3, "cell 3, line 3"),
        ("TP002", 3, 4, "cell 3, line 4"),
        ("TP004", 5, 3, "cell 5, line 3"),
    ]

    md_en = render_lint_markdown(report, lang="en")
    assert "cell 3, line 3" in md_en and "cell 5, line 3" in md_en
    md_ar = render_lint_markdown(report, lang="ar")
    assert "خلية 3، سطر 3" in md_ar and "خلية 5، سطر 3" in md_ar

    # Invalid notebook JSON produces clean CLI usage error (exit 1)
    broken = tmp_path / "broken.ipynb"
    broken.write_text("{not valid json", encoding="utf-8")
    assert cli_main(["lint", str(broken)]) == 1
    assert "cannot parse notebook JSON" in capsys.readouterr().err


def test_lint_notebook_preserves_continuations_and_records_unparseable_cells(tmp_path, capsys):
    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {},
        "cells": [
            # Cell 1: modulo '%' on continuation line inside open parens must NOT be stripped as magic
            {
                "cell_type": "code",
                "metadata": {},
                "source": "rem = (10\n % 3)\n",
            },
            # Cell 2: '!=' on its own line (both in parens and after backslash) must NOT be stripped as shell escape
            {
                "cell_type": "code",
                "metadata": {},
                "source": "ok1 = (1\n!= 2)\nok2 = 1 \\\n!= 2\ns = '''\n%not_a_magic\n!not_a_shell\n'''\n",
            },
            # Cell 3: genuinely broken Python syntax -> recorded in cells_skipped, linting continues!
            {
                "cell_type": "code",
                "metadata": {},
                "source": "def broken(:\n    pass\n",
            },
            # Cell 4: valid cell AFTER broken cell must still be linted cleanly
            {
                "cell_type": "code",
                "metadata": {},
                "source": "avg = np.mean(sigma0_db)\n",
            },
        ],
    }
    nb_path = tmp_path / "edge_cases.ipynb"
    nb_path.write_text(json.dumps(nb), encoding="utf-8")

    assert cli_main(["lint", str(nb_path)]) == 3
    report = json.loads(capsys.readouterr().out)
    assert [(f["rule_id"], f["cell"], f["line"], f["location"]) for f in report["findings"]] == [
        ("TP004", 4, 1, "cell 4, line 1"),
    ]
    assert len(report["cells_skipped"]) == 1
    skipped = report["cells_skipped"][0]
    assert skipped["path"] == str(nb_path)
    assert skipped["cell"] == 3
    assert "SyntaxError" in skipped["reason"]


def test_the_linter_only_parses_source():
    """lint.py never imports, compiles to bytecode, or executes what it scans: ast.parse is its only reader."""
    import terraproof.lint as lint

    tree = ast.parse(open(lint.__file__, encoding="utf-8").read())
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                for alias in node.names} | {node.module.split(".")[0] for node in ast.walk(tree)
                                            if isinstance(node, ast.ImportFrom) and node.module}
    builtins = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert not imported & {"subprocess", "importlib", "runpy", "os", "builtins"}
    assert not builtins & {"exec", "eval", "compile", "__import__"}


def test_cli_help_covers_the_new_commands():
    for argv in (["audit", "--help"], ["lint", "--help"], ["demo", "--help"]):
        with pytest.raises(SystemExit) as excinfo:
            cli_main(argv)
        assert excinfo.value.code == 0


# --- Arabic messages --------------------------------------------------------------------------------------------

def test_arabic_markdown_translates_check_messages_with_their_numbers(make_vector):
    path = make_vector("cairo_ar.gpkg", [_square(*_mercator(31.2, 30.0), 100.0)], crs="EPSG:3857")
    results = run_checks([inspect_dataset(path)], operation="area")
    report = build_report(inputs=[input_record(path, "input", "vector")], results=results,
                          parameters={"operation": "area"})
    arabic = render_markdown(report, lang="ar")
    assert "استرشادي فقط" in arabic
    assert "نظام الإحداثيات غير مناسب للقياس المتري" in arabic and "خطأ المسافة" in arabic
    assert "uses Web Mercator" not in arabic and "uses Web Mercator" in render_markdown(report)

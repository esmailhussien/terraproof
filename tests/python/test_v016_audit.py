"""Targeted reproductions from the paired v0.15/v0.16 release audit."""

import json

import numpy as np
import pyogrio.raw
from pyproj import Geod, Transformer
import pytest
import rasterio
from rasterio.enums import ColorInterp
from rasterio.transform import from_origin
from shapely import to_wkb
from shapely.geometry import Point, box
from shapely.ops import transform

from terraproof import __version__
from terraproof.cli import main
from terraproof.lint import lint_source


def check(capsys, *args):
    exit_code = main(["check", *map(str, args)])
    report = json.loads(capsys.readouterr().out)
    return exit_code, {check["id"]: check for check in report["checks"]}


def test_python_cli_reports_version(capsys):
    with pytest.raises(SystemExit) as exit:
        main(["--version"])
    assert exit.value.code == 0
    assert capsys.readouterr().out.strip() == f"terraproof {__version__}"


def test_checks_bad_degree_buffer_without_an_operation_flag(make_vector, capsys):
    layer = make_vector("buffer.gpkg", [Point(30, 29).buffer(1000)], crs="EPSG:4326")
    code, findings = check(capsys, layer)
    assert code == 3
    assert findings["crs.area_of_use"]["evidence"]["invalid_geographic_bounds"]


def test_axis_swap_has_a_range_hint_without_aoi(make_vector, capsys):
    layer = make_vector("swapped.gpkg", [Point(38, -98)], crs="EPSG:4326", geometry_type="Point")
    _, findings = check(capsys, layer)
    assert findings["crs.area_of_use"]["evidence"]["swapped_axes_suspected"]


def test_checks_delivered_area_without_binding(make_vector, tmp_path, capsys):
    ground = box(31.1, 30.7, 31.101, 30.701)
    mercator = transform(Transformer.from_crs(4326, 3857, always_xy=True).transform, ground)
    path = tmp_path / "reported_area.gpkg"
    pyogrio.raw.write(path, [to_wkb(mercator)], [np.array([mercator.area])], ["area_m2"],
                      crs="EPSG:3857", geometry_type="Polygon", driver="GPKG")
    code, findings = check(capsys, path)
    assert code == 3
    assert findings["geometry.metric_values"]["evidence"]["mismatched_features"] == 1
    assert findings["crs.metric_operation"]["evidence"]["distortion"]["area_error_pct"] > 30
    correct = tmp_path / "geodesic_area.gpkg"
    reported = abs(Geod(ellps="WGS84").geometry_area_perimeter(ground)[0])
    pyogrio.raw.write(correct, [to_wkb(ground)], [np.array([reported])], ["area_m2"],
                      crs="EPSG:4326", geometry_type="Polygon", driver="GPKG")
    code, findings = check(capsys, correct)
    assert code == 0 and findings["geometry.metric_values"]["status"] == "pass"

    stored_in_mercator = tmp_path / "geodesic_area_3857.gpkg"
    pyogrio.raw.write(stored_in_mercator, [to_wkb(mercator)], [np.array([reported])], ["area_m2"],
                      crs="EPSG:3857", geometry_type="Polygon", driver="GPKG")
    code, findings = check(capsys, stored_in_mercator, "--metric-quantity", "area", "--metric-property", "area_m2",
                           "--metric-unit", "m2", "--profile", "metric-values")
    assert code == 0 and findings["geometry.metric_values"]["status"] == "pass"


def test_a_missing_area_cannot_verify_the_whole_layer(tmp_path, capsys):
    ground = box(31.1, 30.7, 31.101, 30.701)
    second = box(31.2, 30.7, 31.201, 30.701)
    area = abs(Geod(ellps="WGS84").geometry_area_perimeter(ground)[0])
    path = tmp_path / "incomplete_areas.gpkg"
    pyogrio.raw.write(path, [to_wkb(ground), to_wkb(second)], [np.array([area, np.nan])], ["area_m2"],
                      crs="EPSG:4326", geometry_type="Polygon", driver="GPKG")
    code, findings = check(capsys, path, "--metric-quantity", "area", "--metric-property", "area_m2",
                           "--metric-unit", "m2", "--profile", "metric-values")
    assert code == 2
    evidence = findings["geometry.metric_values"]["evidence"]
    assert evidence["compared_features"] == evidence["unchecked_features"] == 1


def test_detects_swap_when_both_orders_overlap_aoi(make_vector, capsys):
    aoi = make_vector("country.gpkg", [box(24, 22, 36, 32)], crs="EPSG:4326")
    correct = [Point(30, 25 + n / 10) for n in range(6)] + [Point(34, 28 + n / 10) for n in range(4)]
    right = make_vector("correct.gpkg", correct, crs="EPSG:4326", geometry_type="Point")
    swapped = make_vector("exchanged.gpkg", [Point(p.y, p.x) for p in correct],
                          crs="EPSG:4326", geometry_type="Point")
    code, findings = check(capsys, right, "--aoi", aoi)
    assert code == 0 and "swapped_axes_suspected" not in findings["crs.area_of_use"]["evidence"]
    code, findings = check(capsys, swapped, "--aoi", aoi)
    assert code == 3 and findings["crs.area_of_use"]["evidence"]["swapped_axes_suspected"]
    assert findings["crs.area_of_use"]["evidence"]["aoi_coordinate_share"] == 0.6


def test_shapefile_without_code_page_warns_for_non_ascii_text(tmp_path, capsys):
    path = tmp_path / "places.shp"
    pyogrio.raw.write(path, [to_wkb(Point(31, 30))], [np.array(["القاهرة"], dtype=object)], ["name"],
                      crs="EPSG:4326", geometry_type="Point", driver="ESRI Shapefile", encoding="CP1256")
    code, findings = check(capsys, path)
    assert code == 0 and "vector.text_encoding" not in findings
    path.with_suffix(".cpg").unlink()
    code, findings = check(capsys, path)
    assert code == 2 and findings["vector.text_encoding"]["evidence"]["fields"] == ["name"]


@pytest.mark.parametrize(("scale", "offset"), [(1e-4, -0.1), (2.75e-5, -0.2)])
def test_science_dn_zero_detected_with_incorrect_nodata_tag(make_raster, capsys, scale, offset):
    raw = np.array([[0, 1000, 1200], [1100, 900, 65535]], dtype="uint16")
    source = make_raster("dn.tif", raw, nodata=65535, scale=scale, offset=offset, overviews=False)
    code, findings = check(capsys, source)
    issue = findings["raster.nodata_declared"]["evidence"]
    assert code == 3 and issue["nodata_conflict"]
    assert [(v["value"], v["count"]) for v in issue["undeclared_fill"]] == [(0, 1)]


def test_conflicting_conventional_fill_does_not_replace_old_nodata(make_raster, capsys):
    data = np.array([[-9999, 10, 20], [0, 15, 18]], dtype="int16")
    source = make_raster("different_fill.tif", data, nodata=0, overviews=False)
    code, findings = check(capsys, source)
    found = findings["raster.nodata_declared"]
    assert code == 3 and found["evidence"]["undeclared_fill"][0]["value"] == -9999
    assert "preserving the existing nodata mask" in found["message"]


def test_declared_landsat_encoding_verifies_ndvi_without_stac(make_raster, capsys):
    red_dn = np.array([[12000, 0], [13000, 12500]], dtype="uint16")
    nir_dn = np.full((2, 2), 18000, dtype="uint16")
    red = make_raster("raw_red.tif", red_dn, nodata=65535, overviews=False)
    nir = make_raster("raw_nir.tif", nir_dn, nodata=65535, overviews=False)
    red_reflectance, nir_reflectance = (band.astype("float64") * 2.75e-5 - 0.2 for band in (red_dn, nir_dn))
    result = (nir_reflectance - red_reflectance) / (nir_reflectance + red_reflectance)
    result[red_dn == 0] = -9999
    ndvi = make_raster("ndvi.tif", result.astype("float32"), nodata=-9999, overviews=False, tiled=True)
    _, findings = check(capsys, ndvi, "--index-formula", "ndvi", "--red", red, "--nir", nir,
                        "--encoding", "landsat-c2-l2")
    assert findings["rs.index_formula"]["status"] == "pass"
    assert findings["rs.index_formula"]["evidence"]["compared_cells"] == 3
    assert "rs.scale_applied_once" not in findings


@pytest.mark.parametrize(("kind", "top"), [("uint8", 255), ("uint16", 65535)])
def test_saturation_and_class_maxima_do_not_fail_as_fill(make_raster, capsys, kind, top):
    path = make_raster("maximum.tif", np.array([[1, 5, top], [1, 10, 0]], dtype=kind),
                       nodata=None, overviews=False)
    code, findings = check(capsys, path)
    found = findings["raster.nodata_declared"]
    assert code == 2 and found["status"] == "warn"
    assert "undeclared_fill" not in found["evidence"]
    assert found["evidence"]["ambiguous_unsigned_extrema"][0]["value"] == top
    assert "-a_nodata" not in found["message"]


@pytest.mark.parametrize("problem", ["none", "inverted", "shifted", "resized"])
def test_validity_mask_checks_grid_and_support_from_reference(make_raster, capsys, problem):
    image = np.full((12, 16), 10, dtype="int16")
    image[:3, :5] = -9999
    source = make_raster("image.tif", image, nodata=-9999)
    mask = (image != -9999).astype("uint8")
    if problem == "inverted":
        mask = 1 - mask
    if problem == "resized":
        mask = mask[:, :-1]
    output = make_raster("mask.tif", mask, nodata=None,
                         origin=(500010 if problem == "shifted" else 500000, 5000000))
    code, findings = check(capsys, output, "--output-form", "validity-mask", "--reference-input", source)
    assert code == (0 if problem == "none" else 3)
    assert findings["raster.nodata_support"]["status"] == ("pass" if problem == "none" else "fail")
    assert "rs.scale_applied_once" not in findings


def test_mask_can_use_a_multiband_image_reference(make_raster, capsys):
    image = np.full((3, 12, 16), 10, dtype="int16")
    image[:, :3, :5] = -9999
    image[0, 3:6, :5] = -9999  # another band still supports these pixels
    source = make_raster("image3.tif", image, nodata=-9999)
    mask = np.any(image != -9999, axis=0).astype("uint8")
    output = make_raster("validity.tif", mask, nodata=None)
    code, findings = check(capsys, output, "--output-form", "validity-mask", "--reference-input", source)
    assert code == 0 and findings["raster.nodata_support"]["status"] == "pass"


def test_proposed_mask_contract_keeps_zero_as_the_valid_code(make_raster, capsys):
    source = make_raster("image.tif", np.ones((12, 16), dtype="uint8"))
    output = make_raster("validity.tif", np.zeros((12, 16), dtype="uint8"))
    assert main(["check", output, "--output-form", "validity-mask", "--output-valid-value", "0",
                 "--reference-input", source]) == 0
    step = json.loads(capsys.readouterr().out)["next_step"]
    assert step["propose_contract"]["arguments"]["output_valid_value"] == 0
    assert step["command"][step["command"].index("--output-valid-value") + 1] == "0.0"
    assert main(step["command"][3:]) == 0
    proposal = json.loads(capsys.readouterr().out)
    assert proposal["check_arguments"]["output_valid_value"] == 0
    assert proposal["contract"]["requirements"][0]["parameters"]["output_valid_value"] == 0


def test_opacity_alone_does_not_support_a_mask_pixel(make_raster, capsys):
    image = np.full((4, 12, 16), 10, dtype="float32")
    image[:3, 0, 0] = np.nan
    image[3] = 255
    source = make_raster("rgba.tif", image, nodata=None)
    with rasterio.open(source, "r+") as dst:
        dst.colorinterp = (ColorInterp.red, ColorInterp.green, ColorInterp.blue, ColorInterp.alpha)

    mask = np.ones((12, 16), dtype="uint8")
    options = ("--output-form", "validity-mask", "--reference-input", source, "--profile", "nodata-support")
    wrong = make_raster("wrong.tif", mask)
    code, findings = check(capsys, wrong, *options)
    assert code == 3
    assert findings["raster.nodata_support"]["evidence"]["fill_treated_as_data_cells"] == 1

    mask[0, 0] = 0
    correct = make_raster("correct.tif", mask)
    code, findings = check(capsys, correct, *options)
    assert code == 0
    assert findings["raster.nodata_support"]["status"] == "pass"


POINT = [31.123456, 30.123456]
RING = [POINT, [31.223456, 30.123456], [31.223456, 30.223456], POINT]


@pytest.mark.parametrize(("geometry", "properties", "problem"), [
    ({"type": "Point", "coordinates": [31.123456, 190]}, {"Area": 2}, "outside longitude"),
    ({"type": "LineString", "coordinates": RING}, {}, "expected a Point"),
    ({"type": "Polygon", "coordinates": [RING[:-1]]}, {}, "close exactly"),
    ({"type": "Polygon", "coordinates": [RING, RING]}, {}, "no holes"),
    ({"type": "Point", "coordinates": POINT}, {"Area": 5}, "greater than 4"),
    ({"type": "Polygon", "coordinates": [[POINT, [31.1234561, 30.1234561],
                                         [31.223456, 30.123456], POINT]]}, {}, "six-place precision"),
])
def test_eudr_profile_rejects_invalid_submission(tmp_path, capsys, geometry, properties, problem):
    path = tmp_path / "plots.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": geometry, "properties": properties},
    ]}), encoding="utf-8")
    code, findings = check(capsys, path, "--profile", "eudr")
    assert code == 3 and problem in findings["eudr.geolocation"]["message"]


def test_eudr_profile_accepts_point_and_polygon_with_valid_geolocation(tmp_path, capsys):
    path = tmp_path / "plots.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": POINT},
         "properties": {"Area": 4, "ProducerCountry": "EG"}},
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [RING]}, "properties": {}},
    ]}), encoding="utf-8")
    code, findings = check(capsys, path, "--profile", "eudr")
    assert code == 0 and findings["eudr.geolocation"]["status"] == "pass"


def test_lint_wgs84_transformer_only_flags_geometry_use_with_authority_order():
    code = """
from pyproj import Transformer
from shapely.ops import transform as transform_geometry
order = Transformer.from_crs("EPSG:4326", 32636)
x, y = order.transform(latitude, longitude)
bad = transform_geometry(order.transform, geometry)
good = transform_geometry(Transformer.from_crs(4326, 32636, always_xy=True).transform, geometry)
"""
    findings = lint_source(code)
    assert [(finding["rule_id"], finding["line"]) for finding in findings] == [("TP008", 6)]


# Review of the audit corrections, before release.

@pytest.mark.parametrize("wrong", ["swapped", "constant"])
def test_wrong_ndvi_on_unverified_integer_bands_still_fails(make_raster, capsys, wrong):
    red_dn = np.array([[1200, 1500], [900, 2000]], dtype="uint16")
    nir_dn = np.array([[3000, 2500], [3500, 2600]], dtype="uint16")
    red = make_raster("red.tif", red_dn, nodata=65535, overviews=False)
    nir = make_raster("nir.tif", nir_dn, nodata=65535, overviews=False)
    r, n = red_dn.astype("float64"), nir_dn.astype("float64")
    output = (r - n) / (n + r) if wrong == "swapped" else np.full((2, 2), 0.5)
    ndvi = make_raster("ndvi.tif", output.astype("float32"), nodata=-9999, overviews=False)
    code, findings = check(capsys, ndvi, "--index-formula", "ndvi", "--red", red, "--nir", nir)
    found = findings["rs.index_formula"]
    assert code == 3 and found["status"] == "fail"
    assert "matches_product_decode" not in found["evidence"]


def test_ndvi_matching_a_product_decode_requires_review(make_raster, capsys):
    red_dn = np.array([[1200, 1500], [900, 2000]], dtype="uint16")
    nir_dn = np.array([[3000, 2500], [3500, 2600]], dtype="uint16")
    red = make_raster("red.tif", red_dn, nodata=65535, overviews=False)
    nir = make_raster("nir.tif", nir_dn, nodata=65535, overviews=False)
    r, n = (band.astype("float64") * 1e-4 - 0.1 for band in (red_dn, nir_dn))
    ndvi = make_raster("ndvi.tif", ((n - r) / (n + r)).astype("float32"), nodata=-9999, overviews=False)
    code, findings = check(capsys, ndvi, "--index-formula", "ndvi", "--red", red, "--nir", nir)
    found = findings["rs.index_formula"]
    assert code == 2 and found["status"] == "warn"
    assert found["evidence"]["matches_product_decode"].startswith("Sentinel-2 L2A (scale 0.0001, offset -0.1)")


def _geojson(tmp_path, name, features, text=None):
    path = tmp_path / name
    path.write_text(text if text is not None else json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": geometry, "properties": properties} for geometry, properties in features]}),
        encoding="utf-8")
    return path


SQUARE = [[[31, 30], [31.0005, 30], [31.0005, 30.0005], [31, 30.0005], [31, 30]]]  # about 0.27 ha


def test_area_field_on_points_or_without_values_is_not_reported_by_default(tmp_path, capsys):
    points = _geojson(tmp_path, "points.geojson", [({"type": "Point", "coordinates": [31, 30]}, {"area_m2": 1000.0})])
    code, findings = check(capsys, points)
    assert code == 0 and "geometry.metric_values" not in findings
    empty = _geojson(tmp_path, "empty.geojson", [({"type": "Polygon", "coordinates": SQUARE}, {"area_m2": None})])
    code, findings = check(capsys, empty)
    assert "geometry.metric_values" not in findings


@pytest.mark.parametrize(("value", "status"), [(0.3, "pass"), (0, "pass"), (0.2, "fail")])
def test_named_area_allows_the_rounding_of_its_written_value(tmp_path, capsys, value, status):
    layer = _geojson(tmp_path, "parcel.geojson", [({"type": "Polygon", "coordinates": SQUARE}, {"area_ha": value})])
    _, findings = check(capsys, layer)
    assert findings["geometry.metric_values"]["status"] == status


def test_named_area_in_a_local_crs_does_not_stop_the_check(tmp_path, capsys):
    path = tmp_path / "local.gpkg"
    local = 'LOCAL_CS["Site grid",UNIT["metre",1],AXIS["X",EAST],AXIS["Y",NORTH]]'
    pyogrio.raw.write(str(path), [to_wkb(box(0, 0, 50, 50))], [np.array([2500.0])], ["area_m2"],
                      geometry_type="Polygon", crs=local, driver="GPKG")
    code, findings = check(capsys, path)
    assert code in (0, 2) and "geometry.metric_values" not in findings


def test_cloud_mask_is_not_held_to_the_reference_data_support(make_raster, capsys):
    image = np.full((4, 4), 1200, dtype="uint16")
    image[0, 0] = 0
    img = make_raster("img.tif", image, nodata=0)
    scl = np.full((4, 4), 4, dtype="uint8")
    scl[1, 1], scl[0, 0] = 9, 0
    qa = make_raster("scl.tif", scl, nodata=None)
    mask = np.ones((4, 4), dtype="uint8")
    mask[0, 0] = mask[1, 1] = 0
    cloud = make_raster("cloudmask.tif", mask, nodata=None)
    _, findings = check(capsys, cloud, "--output-form", "validity-mask", "--qa", qa, "--qa-kind", "s2-scl",
                        "--reference-input", img)
    assert "raster.nodata_support" not in findings


def test_eudr_tolerates_dropped_trailing_zeros_bom_and_heights(tmp_path, capsys):
    ring = [[31.12446, 30.124452, 5], [31.223456, 30.124452, 5], [31.223456, 30.223456, 5],
            [31.12446, 30.124452, 7]]
    text = "\ufeff" + json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": {}}]})
    code, findings = check(capsys, _geojson(tmp_path, "plots.geojson", [], text), "--profile", "eudr")
    assert code == 0 and findings["eudr.geolocation"]["status"] == "pass"
    coarse = _geojson(tmp_path, "coarse.geojson", [({"type": "Polygon", "coordinates": [
        [[31.1, 30.1], [31.2, 30.1], [31.2, 30.2], [31.1, 30.1]]]}, {})])
    _, findings = check(capsys, coarse, "--profile", "eudr")
    assert findings["eudr.geolocation"]["status"] == "warn"


def test_eudr_profile_with_aoi_names_swapped_points_and_screens_open_rings(tmp_path, capsys):
    aoi = _geojson(tmp_path, "aoi.geojson", [({"type": "Polygon", "coordinates": [
        [[-8.6, 4.3], [-2.5, 4.3], [-2.5, 10.7], [-8.6, 10.7], [-8.6, 4.3]]]}, {})])
    places = [[-5.123456, 7.123456], [-4.654321, 6.654321], [-6.234567, 8.234567]]
    plots = [({"type": "Point", "coordinates": place}, {"Area": 1.5, "ProducerCountry": "CI"}) for place in places]
    correct = _geojson(tmp_path, "plots.geojson", plots)
    swapped = _geojson(tmp_path, "swapped.geojson", [({"type": "Point", "coordinates": place[::-1]}, props)
                                                     for (_, props), place in zip(plots, places)])

    code, findings = check(capsys, correct, "--profile", "eudr", "--aoi", aoi)
    assert code == 0 and findings["eudr.geolocation"]["status"] == "pass"
    assert findings["crs.area_of_use"]["status"] == "pass"

    code, findings = check(capsys, swapped, "--profile", "eudr", "--aoi", aoi)
    assert code == 3 and findings["eudr.geolocation"]["status"] == "pass"
    assert findings["crs.area_of_use"]["evidence"]["swapped_axes_suspected"] is True

    open_ring = _geojson(tmp_path, "open.geojson", [({"type": "Polygon", "coordinates": [
        [[-5.1, 7.1], [-5.0, 7.1], [-5.0, 7.2]]]}, {})])
    code, findings = check(capsys, open_ring, "--profile", "eudr", "--aoi", aoi)
    assert code == 3 and "close exactly" in findings["eudr.geolocation"]["message"]


def test_eudr_profile_with_aoi_keeps_mixed_and_clockwise_valid_and_screens_once(tmp_path, capsys, monkeypatch):
    from terraproof.checks import eudr as eudr_mod

    aoi = _geojson(tmp_path, "aoi.geojson", [({"type": "Polygon", "coordinates": [
        [[-8.6, 4.3], [-2.5, 4.3], [-2.5, 10.7], [-8.6, 10.7], [-8.6, 4.3]]]}, {})])
    mixed = _geojson(tmp_path, "mixed.geojson", [
        ({"type": "Point", "coordinates": [-5.123456, 7.123456]}, {"Area": 1.5, "ProducerCountry": "CI"}),
        ({"type": "Polygon", "coordinates": [[
            [-5.123456, 7.123456], [-5.120000, 7.123456], [-5.120000, 7.126000],
            [-5.123456, 7.126000], [-5.123456, 7.123456]]]}, {"Area": 5.2, "ProducerCountry": "CI"}),
    ])
    clockwise = _geojson(tmp_path, "clockwise.geojson", [
        ({"type": "Polygon", "coordinates": [[
            [-5.123456, 7.123456], [-5.123456, 7.126000], [-5.120000, 7.126000],
            [-5.120000, 7.123456], [-5.123456, 7.123456]]]}, {"Area": 5.2, "ProducerCountry": "CI"}),
    ])

    calls = []
    real_check = eudr_mod.check_geolocation

    def spy(path):
        calls.append(path)
        return real_check(path)

    monkeypatch.setattr(eudr_mod, "check_geolocation", spy)

    code, findings = check(capsys, mixed, "--profile", "eudr", "--aoi", aoi)
    assert code == 0 and findings["eudr.geolocation"]["status"] == "pass"
    assert findings["crs.area_of_use"]["status"] == "pass"
    assert "geometry.type_consistent" not in findings
    assert calls == [str(mixed)]

    calls.clear()
    code, findings = check(capsys, clockwise, "--profile", "eudr", "--aoi", aoi)
    assert code == 0 and findings["eudr.geolocation"]["status"] == "pass"
    assert findings["crs.area_of_use"]["status"] == "pass"
    assert "geometry.winding" not in findings
    assert calls == [str(clockwise)]

    # Multiple EUDR paths stay aligned in report.inputs and --check-area-of-use works without --aoi.
    calls.clear()
    code, findings = check(capsys, mixed, clockwise, "--profile", "eudr", "--check-area-of-use")
    assert code == 0 and findings["eudr.geolocation"]["status"] == "pass"
    assert findings["crs.area_of_use"]["status"] == "pass"
    assert calls == [str(mixed), str(clockwise)]

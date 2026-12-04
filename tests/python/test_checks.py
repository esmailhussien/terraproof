"""Check-level tests: each seeded error must produce the expected check status and grade."""

from __future__ import annotations

import numpy as np
import pytest
from shapely.geometry import Polygon

from terraproof.evidence import ADVISORY, CHECKS_PASSED, REVIEW
from terraproof.inspect import inspect_stac_item


def square(x: float, y: float, size: float = 10.0) -> Polygon:
    return Polygon([(x, y), (x + size, y), (x + size, y + size), (x, y + size)])


def one(results, check_id):
    matches = [result for result in results if result.id == check_id]
    assert len(matches) == 1, f"expected one {check_id} result, got {[r.id for r in results]}"
    return matches[0]


def test_clean_projected_polygons_are_decision_grade(make_vector, evaluate):
    path = make_vector("parcels.gpkg", [square(500000, 5000000), square(500100, 5000100)])

    results, grade = evaluate([path], operation="area")

    assert one(results, "crs.metric_operation").status == "pass"
    assert one(results, "crs.defined").status == "pass"
    assert one(results, "geometry.valid").status == "pass"
    assert grade == CHECKS_PASSED


def test_vector_without_crs_fails_and_metric_operation_not_run(make_vector, evaluate):
    path = make_vector("no_crs.gpkg", [square(500000, 5000000)], crs=None)

    results, grade = evaluate([path], operation="buffer")

    assert one(results, "crs.defined").status == "fail"
    assert one(results, "crs.metric_operation").status == "not-run"
    assert grade == ADVISORY


def test_geographic_crs_fails_metric_buffer(make_vector, evaluate):
    path = make_vector("lonlat.gpkg", [square(30.0, 30.0, 0.01)], crs="EPSG:4326")

    results, grade = evaluate([path], operation="buffer")

    assert one(results, "crs.metric_operation").status == "fail"
    assert grade == ADVISORY


def test_self_intersecting_polygon_fails_geometry_valid(make_vector, evaluate):
    bow_tie = Polygon([(500000, 5000000), (500010, 5000010), (500010, 5000000), (500000, 5000010)])
    path = make_vector("bowtie.gpkg", [bow_tie, square(500100, 5000100)])

    results, grade = evaluate([path])

    result = one(results, "geometry.valid")
    assert result.status == "fail"
    assert result.evidence["first_invalid_indices"] == [0]
    assert grade == ADVISORY


def test_empty_geometry_warns_non_empty(make_vector, evaluate):
    path = make_vector("with_empty.gpkg", [square(500000, 5000000), Polygon()])

    results, grade = evaluate([path])

    result = one(results, "geometry.non_empty")
    assert result.status == "warn"
    assert result.evidence["empty_count"] == 1
    assert grade == REVIEW


def test_mixed_points_and_polygons_warn_type_consistent(make_geojson, evaluate):
    path = make_geojson(
        "mixed.geojson",
        {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {"id": 1},
                 "geometry": {"type": "Point", "coordinates": [30.0, 30.0]}},
                {"type": "Feature", "properties": {"id": 2},
                 "geometry": {"type": "Polygon",
                              "coordinates": [[[30, 30], [30.01, 30], [30.01, 30.01], [30, 30.01], [30, 30]]]}},
            ],
        },
    )

    results, grade = evaluate([path])

    assert one(results, "geometry.type_consistent").status == "warn"
    assert grade == REVIEW


def test_two_inputs_in_different_crs_fail_consistency(make_vector, evaluate):
    projected = make_vector("utm.gpkg", [square(500000, 5000000)], crs="EPSG:32636")
    geographic = make_vector("wgs84.gpkg", [square(30.0, 30.0, 0.01)], crs="EPSG:4326")

    results, grade = evaluate([projected, geographic])

    assert one(results, "crs.consistent").status == "fail"
    assert grade == ADVISORY


def test_output_with_fewer_features_warns_record_count(make_vector, evaluate):
    source = make_vector("source.gpkg", [square(500000, 5000000), square(500100, 5000000), square(500200, 5000000)])
    output = make_vector("output.gpkg", [square(500000, 5000000), square(500100, 5000000)])

    results, grade = evaluate([output], compare_to=source)

    result = one(results, "scope.record_count")
    assert result.status == "warn"
    assert result.evidence["output_count"] == 2
    assert result.evidence["compare_count"] == 3
    assert result.evidence["difference"] == -1
    assert grade == REVIEW


def test_raster_without_nodata_warns(make_raster, evaluate):
    path = make_raster("dem_no_nodata.tif", np.ones((64, 64), dtype="float32"), nodata=None)

    results, grade = evaluate([path])

    assert one(results, "raster.nodata_declared").status == "warn"
    assert grade == REVIEW


def _dem(fill_value, dtype="float32", fill_share=0.22, low=0.0, high=40.0):
    """A 50 x 50 band of values in [low, high] whose first rows hold `fill_value`."""
    data = np.linspace(low, high, 2500).reshape(50, 50).astype(dtype)
    data[: round(50 * fill_share)] = fill_value
    return data


@pytest.mark.parametrize(
    ("fill_value", "dtype", "low", "high"),
    [
        (-9999, "float32", 0.0, 40.0),  # the outside review's DEM: mean -2221.7 instead of 0.41
        (-32767, "int16", 0, 3000),  # GIS SE 432729
        (-np.finfo(np.float32).max, "float32", -20.0, 900.0),  # GIS SE 334073
        (65535, "uint16", 0, 10000),  # reflectance with the uint16 maximum as fill
        (-32768, "int16", -400, 2500),
        (255, "uint8", 0, 100),  # a gray uint8 band, as 3dep-lidar-returns in the Phase 19 measurement
    ],
)
def test_undeclared_conventional_fill_fails_with_its_count_and_means(make_raster, evaluate, fill_value, dtype, low,
                                                                      high):
    path = make_raster("fill.tif", _dem(fill_value, dtype, low=low, high=high), nodata=None)

    found = one(evaluate([path])[0], "raster.nodata_declared")

    assert found.status == "fail"
    (fill,) = found.evidence["undeclared_fill"]
    assert fill["band"] == 1
    assert fill["value"] == pytest.approx(float(np.dtype(dtype).type(fill_value)))
    assert fill["count"] == 550 and fill["share"] == pytest.approx(0.22)
    assert low <= fill["mean_without"] <= high
    assert fill["mean_with"] != pytest.approx(fill["mean_without"])
    # Fourth review: the message gives the value exactly, as gdal_edit.py -a_nodata needs it.
    exact = str(fill["value"]) if isinstance(fill["value"], int) else repr(float(fill["value"]))
    assert f"of {exact}, a conventional fill value" in found.message
    assert found.evidence["bands_without_nodata"] == [1]


def test_undeclared_fill_is_named_in_the_arabic_report(make_raster, evaluate):
    from terraproof.evidence.report import arabic_message

    path = make_raster("fill_ar.tif", _dem(-9999), nodata=None)

    message = arabic_message(one(evaluate([path])[0], "raster.nodata_declared").to_dict())

    assert "قيمة تعبئة" in message and "-9999" in message and "550 خلية" in message


def test_declared_fill_passes_without_reading_cells(make_raster, evaluate):
    path = make_raster("declared.tif", _dem(-9999), nodata=-9999.0)

    assert one(evaluate([path])[0], "raster.nodata_declared").status == "pass"


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (_dem(-50.0, low=-50.0, high=300.0, fill_share=0.0), "clean data, negative values included"),
        (_dem(-999, "int16", low=-1500, high=1000), "-999 lies inside the data range"),
        (_dem(-9999, low=0.0, high=12000.0, fill_share=0.02), "-9999 is closer to the data than the data's own range"),
        (_dem(0, low=100.0, high=200.0), "fill 0 is not a candidate (documented limit)"),
        (_dem(-3000, "int16", low=0, high=500), "-3000 is not a conventional fill (documented limit)"),
        (np.full((50, 50), 254, dtype="uint8"), "uint8 without its maximum"),
        (np.where(np.arange(2500).reshape(50, 50) % 3, 0, 255).astype("uint8"), "a 0/255 mask"),
        (np.where(np.arange(2500).reshape(50, 50) % 3, 0, 65535).astype("uint16"), "a 0/65535 mask"),
        (np.where(np.arange(2500).reshape(50, 50) % 3, 254, 255).astype("uint8"), "two adjacent values"),
    ],
)
def test_bands_without_conventional_fill_beyond_their_data_keep_the_plain_warning(make_raster, evaluate, data, why):
    path = make_raster("plain.tif", data, nodata=None)

    found = one(evaluate([path])[0], "raster.nodata_declared")

    assert found.status == "warn", why
    assert "undeclared_fill" not in found.evidence


@pytest.mark.parametrize("dtype", ["float32", "int16"])
def test_fill_beside_one_constant_value_fails_outside_unsigned_masks(make_raster, evaluate, dtype):
    data = np.where(np.arange(2500).reshape(50, 50) % 3, 42, -9999).astype(dtype)
    path = make_raster("constant_and_fill.tif", data, nodata=None)

    found = one(evaluate([path])[0], "raster.nodata_declared")

    assert found.status == "fail"
    assert [fill["value"] for fill in found.evidence["undeclared_fill"]] == [-9999]


def test_a_band_holding_only_fill_fails(make_raster, evaluate):
    path = make_raster("all_fill.tif", np.full((20, 20), -9999, dtype="float32"), nodata=None)

    found = one(evaluate([path])[0], "raster.nodata_declared")

    assert found.status == "fail"
    assert found.evidence["undeclared_fill"][0]["other_min"] is None
    assert "holds no other value" in found.message


def test_fill_under_an_internal_mask_is_not_counted(tmp_path, evaluate):
    import rasterio
    from rasterio.transform import from_origin

    data = _dem(-9999)
    path = tmp_path / "masked.tif"
    with rasterio.open(path, "w", driver="GTiff", width=50, height=50, count=1, dtype="float32",
                       crs="EPSG:32636", transform=from_origin(500000, 5000000, 10, 10)) as dst:
        dst.write(data, 1)
        dst.write_mask(np.where(data == -9999, 0, 255).astype("uint8"))

    found = one(evaluate([str(path)])[0], "raster.nodata_declared")

    assert found.status == "warn"


def test_only_the_band_with_fill_is_named(make_raster, evaluate):
    clean, filled = _dem(0.0, fill_share=0.0), _dem(-9999)
    path = make_raster("two_bands.tif", np.stack([clean, filled]), nodata=None)

    found = one(evaluate([path])[0], "raster.nodata_declared")

    assert found.status == "fail"
    assert [fill["band"] for fill in found.evidence["undeclared_fill"]] == [2]
    assert found.evidence["bands_without_nodata"] == [1, 2]


def _rgba(path, rgb, alpha, colours=("red", "green", "blue")):
    import rasterio
    from rasterio.enums import ColorInterp
    from rasterio.transform import from_origin

    with rasterio.open(path, "w", driver="GTiff", width=50, height=50, count=4, dtype=rgb.dtype, crs="EPSG:32636",
                       transform=from_origin(500000, 5000000, 10, 10),
                       photometric="RGB" if colours[0] == "red" else "MINISBLACK") as dst:
        dst.write(rgb, [1, 2, 3])
        dst.write(alpha, 4)
        dst.colorinterp = [*(ColorInterp[name] for name in colours), ColorInterp.alpha]
    return str(path)


def test_an_opaque_alpha_band_is_not_read_as_fill(tmp_path, evaluate):
    # Third review: a fully opaque alpha band (all 255) was failed as a band holding only the fill.
    rgb = np.stack([_dem(0, "uint8", fill_share=0.0, high=200)] * 3)
    path = _rgba(tmp_path / "rgba.tif", rgb, np.full((50, 50), 255, "uint8"))

    found = one(evaluate([path])[0], "raster.nodata_declared")

    assert found.status == "warn" and "undeclared_fill" not in found.evidence


def test_fill_in_a_data_band_is_still_named_beside_an_alpha_band(tmp_path, evaluate):
    clean = _dem(0, "uint16", fill_share=0.0, high=10000)
    bands = np.stack([_dem(65535, "uint16", high=10000), clean, clean])
    path = _rgba(tmp_path / "bands16.tif", bands, np.full((50, 50), 65535, "uint16"),
                 colours=("gray", "undefined", "undefined"))

    found = one(evaluate([path])[0], "raster.nodata_declared")

    assert found.status == "fail"
    assert [fill["band"] for fill in found.evidence["undeclared_fill"]] == [1]


def test_colour_images_and_palette_classes_are_not_read_as_fill(tmp_path, evaluate):
    # Fourth review: in an RGB image 255 is white (saturated cloud), and in a palette band it is a class code.
    import rasterio
    from rasterio.transform import from_origin

    rgb = np.stack([_dem(255, "uint8", fill_share=0.16, high=100)] * 3)
    path = _rgba(tmp_path / "clouds.tif", rgb, np.full((50, 50), 255, "uint8"))
    found = one(evaluate([path])[0], "raster.nodata_declared")
    assert found.status == "warn" and "undeclared_fill" not in found.evidence

    classes = (np.arange(2500).reshape(50, 50) % 5 + 1).astype("uint8")
    classes[:4] = 255  # "unclassified" in the legend
    palette = tmp_path / "classes.tif"
    with rasterio.open(palette, "w", driver="GTiff", width=50, height=50, count=1, dtype="uint8", crs="EPSG:32636",
                       transform=from_origin(500000, 5000000, 10, 10)) as dst:
        dst.write(classes, 1)
        dst.write_colormap(1, {**{code: (40 * code, 120, 200, 255) for code in range(1, 6)}, 255: (0, 0, 0, 255)})
    found = one(evaluate([str(palette)])[0], "raster.nodata_declared")
    assert found.status == "warn" and "undeclared_fill" not in found.evidence


def test_means_stay_finite_when_the_sum_would_overflow(make_raster, evaluate):
    # Fourth review: with the float64 maximum as fill, summing the cells overflowed and the means were dropped.
    data = np.linspace(0.0, 1e308, 2500).reshape(50, 50)
    data[:11] = -np.finfo(np.float64).max
    found = one(evaluate([make_raster("huge.tif", data, nodata=None)])[0], "raster.nodata_declared")
    assert found.status == "fail"
    [fill] = found.evidence["undeclared_fill"]
    scale = np.finfo(np.float64).max
    assert fill["mean_with"] == pytest.approx(float(np.mean(data / scale)) * scale)
    assert fill["mean_without"] == pytest.approx(float(np.mean(data[11:] / scale)) * scale)


def test_the_nodata_advice_does_not_mask_valid_cells_of_other_bands(make_raster, evaluate):
    # Fifth review: gdal_edit.py -a_nodata sets one value for every band of a GeoTIFF, so declaring band 1's
    # fill would hide band 2's valid cells of 65535. Multi-band files are told to mask the fill instead.
    filled = _dem(65535, "uint16", high=10000)
    full_range = np.linspace(0, 65535, 2500).reshape(50, 50).astype("uint16")  # 65535 is valid data here
    found = one(evaluate([make_raster("two16.tif", np.stack([filled, full_range]), nodata=None)])[0],
                "raster.nodata_declared")
    assert found.status == "fail"
    assert [fill["band"] for fill in found.evidence["undeclared_fill"]] == [1]
    assert "-a_nodata 65535" not in found.message and "applies to every band" in found.message
    # Sixth review: the Arabic report gave the old "declare it as nodata or mask it" advice.
    from terraproof.evidence.report import arabic_message

    arabic = arabic_message(found.to_dict())
    assert "احجب هذه الخلايا في النطاق المذكور" in arabic and "تسري على كل النطاقات" in arabic
    assert "عرّفها كقيمة nodata أو احجبها" not in arabic

    found = one(evaluate([make_raster("one.tif", _dem(-9999), nodata=None)])[0], "raster.nodata_declared")
    assert "gdal_edit.py -a_nodata -9999)" in found.message
    assert "عرّفها كقيمة nodata أو احجبها" in arabic_message(found.to_dict())


def test_the_mean_without_fill_keeps_tiny_values(make_raster, evaluate):
    # Fifth review: scaling every value by the fill's magnitude underflowed tiny data to a mean of 0.
    data = np.linspace(1e-300, 2e-300, 2500).reshape(50, 50)
    data[:11] = -np.finfo(np.float64).max
    found = one(evaluate([make_raster("tiny.tif", data, nodata=None)])[0], "raster.nodata_declared")
    [fill] = found.evidence["undeclared_fill"]
    assert fill["mean_without"] == pytest.approx(float(np.mean(data[11:])), rel=1e-9, abs=0)


def _uint64(path, data):
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(path, "w", driver="GTiff", width=50, height=50, count=1, dtype="uint64", crs="EPSG:32636",
                       transform=from_origin(500000, 5000000, 10, 10)) as dst:
        dst.write(data, 1)
    return str(path)


def test_uint64_fill_is_compared_exactly(tmp_path, evaluate):
    # Third review: through float64, 2**64 - 2 rounded onto the uint64 maximum and was counted as its fill.
    top = np.iinfo(np.uint64).max
    data = np.arange(2500, dtype="uint64").reshape(50, 50)
    data[:5] = top
    found = one(evaluate([_uint64(tmp_path / "fill64.tif", data)])[0], "raster.nodata_declared")
    assert found.status == "fail"
    [fill] = found.evidence["undeclared_fill"]
    assert (fill["value"], fill["count"]) == (int(top), 250)
    assert "of 18446744073709551615, a conventional fill value" in found.message
    # Fifth review: JSON readers that hold numbers as doubles round the value, so it is also given as text.
    import json

    as_doubles = json.loads(json.dumps(found.evidence), parse_int=float)
    assert as_doubles["undeclared_fill"][0]["value_text"] == "18446744073709551615"

    data[:5] = top - 1  # a large value that is not the maximum: no conventional fill
    found = one(evaluate([_uint64(tmp_path / "near64.tif", data)])[0], "raster.nodata_declared")
    assert found.status == "warn" and "undeclared_fill" not in found.evidence


def test_categorical_bilinear_resampling_fails_and_nearest_passes(make_raster, evaluate):
    landcover = make_raster("landcover.tif", np.arange(64 * 64, dtype="uint8").reshape(64, 64) % 7)

    results, grade = evaluate([landcover], resampling="bilinear", categorical=True)
    assert one(results, "raster.resampling").status == "fail"
    assert grade == ADVISORY

    results, grade = evaluate([landcover], resampling="nearest", categorical=True)
    assert one(results, "raster.resampling").status == "pass"
    assert grade == CHECKS_PASSED


def test_half_pixel_offset_fails_grid_alignment(make_raster, evaluate):
    reference = make_raster("grid_a.tif", np.ones((64, 64), dtype="float32"), origin=(500000.0, 5000000.0))
    shifted = make_raster("grid_b.tif", np.ones((64, 64), dtype="float32"), origin=(500005.0, 5000000.0))

    results, grade = evaluate([reference, shifted])

    assert one(results, "raster.grid_alignment").status == "fail"
    assert grade == ADVISORY


def test_identical_grids_pass_grid_alignment(make_raster, evaluate):
    first = make_raster("same_a.tif", np.ones((64, 64), dtype="float32"))
    second = make_raster("same_b.tif", np.full((64, 64), 2.0, dtype="float32"))

    results, grade = evaluate([first, second])

    assert one(results, "raster.grid_alignment").status == "pass"
    assert grade == CHECKS_PASSED


def test_striped_geotiff_without_overviews_warns_cog_layout(make_raster, evaluate):
    path = make_raster("striped.tif", np.ones((512, 512), dtype="float32"), tiled=False, overviews=False)

    results, grade = evaluate([path])

    assert one(results, "raster.cog_layout").status == "warn"
    assert grade == REVIEW


def test_tiled_geotiff_with_overviews_passes_cog_layout(make_raster, evaluate):
    path = make_raster("cog.tif", np.ones((512, 512), dtype="float32"), tiled=True, overviews=True)

    results, grade = evaluate([path])

    assert one(results, "raster.cog_layout").status == "pass"
    assert grade == CHECKS_PASSED


def test_reflectance_stored_as_dn_fails(make_raster, evaluate):
    dn = make_raster("s2_dn.tif", np.linspace(0, 10000, 64 * 64).astype("uint16").reshape(64, 64),
                     nodata=65535)

    results, grade = evaluate([dn], expect="reflectance")

    result = one(results, "rs.reflectance_range")
    assert result.status == "fail"
    assert result.evidence["bands"][0]["p99"] > 1.5
    assert grade == ADVISORY


def test_reflectance_scaled_to_unit_range_passes(make_raster, evaluate):
    scaled = make_raster("s2_scaled.tif", np.linspace(0, 1, 64 * 64, dtype="float32").reshape(64, 64))

    results, grade = evaluate([scaled], expect="reflectance")

    assert one(results, "rs.reflectance_range").status == "pass"
    assert grade == CHECKS_PASSED


def test_index_values_above_one_fail(make_raster, evaluate):
    index = make_raster("ndvi_bad.tif", np.linspace(-1.0, 3.0, 64 * 64, dtype="float32").reshape(64, 64))

    results, grade = evaluate([index], expect="index")

    assert one(results, "rs.index_range").status == "fail"
    assert grade == ADVISORY


def test_index_values_within_range_pass(make_raster, evaluate):
    index = make_raster("ndvi_ok.tif", np.linspace(-1.0, 1.0, 64 * 64, dtype="float32").reshape(64, 64))

    results, grade = evaluate([index], expect="index")

    assert one(results, "rs.index_range").status == "pass"
    assert grade == CHECKS_PASSED


def test_stac_item_missing_datetime_warns_and_complete_item_passes(make_stac_item, evaluate):
    assets = {
        "B04": {
            "href": "B04.tif",
            "type": "image/tiff; application=geotiff; profile=cloud-optimized",
            "roles": ["data"],
            "raster:bands": [{"scale": 0.0001, "offset": -0.1}],
        }
    }
    missing_time = make_stac_item("no_time.json", {"proj:epsg": 32636}, assets)
    complete = make_stac_item(
        "complete.json",
        {"datetime": "2024-06-01T10:00:00Z", "proj:epsg": 32636},
        assets,
    )

    results, grade = evaluate([missing_time])
    assert one(results, "stac.provenance").status == "warn"
    assert grade == REVIEW

    results, grade = evaluate([complete])
    assert one(results, "stac.provenance").status == "pass"
    assert grade == CHECKS_PASSED


def test_inspect_stac_item_returns_asset_scale_and_offset(make_stac_item):
    assets = {
        "B04": {
            "href": "B04.tif",
            "roles": ["data"],
            "raster:bands": [{"scale": 0.0001, "offset": -0.1}],
        }
    }
    path = make_stac_item("item.json", {"datetime": "2024-06-01T10:00:00Z", "proj:code": "EPSG:32636"}, assets)

    description = inspect_stac_item(path)

    assert description["id"] == "S2A_TEST_ITEM"
    assert description["datetime"] == "2024-06-01T10:00:00Z"
    assert description["assets"]["B04"]["bands"] == [{"scale": 0.0001, "offset": -0.1}]

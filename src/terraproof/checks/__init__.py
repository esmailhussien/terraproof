"""Deterministic checks. Checks that do not apply to an input are omitted; checks that apply but cannot run are not-run."""

from __future__ import annotations

from terraproof._common import InputError
from terraproof.inspect import inspect_vector
from terraproof.checks import accuracy, crs, eudr, geoai, geometry, raster, rs, rs_processing, sar, scope, stac, terrain
from terraproof.checks import raster_conservation as conservation_checks
from terraproof.checks import bathymetry as bathymetry_checks
from terraproof.checks import index_formula as index_checks
from terraproof.checks import stack_reduction as stack_checks
from terraproof.checks import slope_formula as slope_checks, raster_identity as identity_checks
from terraproof.checks import nodata_support as support_checks, vertical_units as vertical_checks
from terraproof.checks import metric_values as metric_value_checks
from terraproof.checks import categorical_codes as code_checks, sar_filter as sar_filter_checks
from terraproof.checks import stack_window as window_checks
from terraproof.checks import summary_value as summary_checks
from terraproof.checks.base import FAIL, WARN, STATUSES, CheckResult, result
from terraproof.checks.registry import (
    CheckSpec,
    check_catalog,
    check_plugin,
    clear_plugins,
    discover_entry_point_plugins,
    is_builtin_check,
    load_plugin_module,
    plugin_provenance,
    register_check,
    registered_plugins,
    run_plugin_checks,
    unregister_check,
)

__all__ = [
    "STATUSES",
    "CheckResult",
    "CheckSpec",
    "check_catalog",
    "check_plugin",
    "clear_plugins",
    "discover_entry_point_plugins",
    "is_builtin_check",
    "load_plugin_module",
    "plugin_provenance",
    "register_check",
    "registered_plugins",
    "result",
    "run_checks",
    "unregister_check",
]


def run_checks(
    inputs: list[dict],
    *,
    compare_to: dict | None = None,
    operation: str | None = None,
    resampling: str | None = None,
    categorical: bool = False,
    expect: str | None = None,
    reference_input: dict | None = None,
    encoding: str | None = None,
    decode_scale: float | None = None,
    decode_offset: float | None = None,
    stac_item: dict | None = None,
    stac_asset: str | None = None,
    unit_conversion: str | None = None,
    qa_path: str | None = None,
    qa_kind: str | None = None,
    qa_keep_codes: list | None = None,
    qa_source: str | None = None,
    time_range: tuple[str, str] | list | None = None,
    sar_expect: str | None = None,
    accuracy_samples: dict | None = None,
    class_areas=None,
    min_per_class: int | None = None,
    estimates_requested: bool = False,
    dem: dict | None = None,
    dem_vertical_unit: str | None = None,
    slope_method: str | None = None,
    raster_identity: bool = False,
    index_formula: str | None = None,
    index_bands: dict | None = None,
    band_assets: dict[str, str] | None = None,
    stack: list | None = None,
    stack_reduction: str | None = None,
    stack_weights: list | None = None,
    stack_min_count: int | None = None,
    nir: dict | None = None,
    red: dict | None = None,
    processing_full_scan: bool = False,
    vertical_operation: str | None = None,
    vertical_sources: list | None = None,
    vertical_source_units: list | None = None,
    vertical_unit: str | None = None,
    vertical_level: float | None = None,
    support_sources: list | None = None,
    support_source_nodata: list | None = None,
    support_rule: str | None = None,
    metric_quantity: str | None = None,
    metric_property: str | None = None,
    metric_unit: str | None = None,
    buffer_distance_m: float | None = None,
    buffer_source: dict | None = None,
    categorical_source: dict | None = None,
    sar_filter: str | None = None,
    sar_filter_size: int | None = None,
    sar_filter_source: dict | None = None,
    stack_times: list | None = None,
    stack_window: list | None = None,
    output_form: str | None = None,
    output_valid_value: float | None = None,
    slope_unit: str | None = None,
    summary_key: str | None = None,
    summary_statistic: str | None = None,
    summary_source: dict | None = None,
    summary_unit: str | None = None,
    summary_feature: str | None = None,
    summary_mask: dict | None = None,
    summaries: list | None = None,
    bathymetry: dict | None = None,
    check_area_of_use: bool = False,
    aoi: dict | None = None,
    topology: bool = False,
    mass_source: dict | list | None = None,
    mass_rtol: float | None = None,
    check_orbit: bool = False,
    orbit_direction: str | None = None,
    relative_orbit: int | str | None = None,
    check_baseline: bool = False,
    baseline_rule: str | None = None,
    metric_basis: str | None = None,
    train_split: dict | None = None,
    test_split: dict | None = None,
    leakage_buffer_m: float | None = None,
    plugin_params: dict | None = None,
) -> list[CheckResult]:
    """Run every check that applies to the inspected inputs, in a fixed order.

    `output_form="validity-mask"` declares outputs as masks whose valid cells hold `output_valid_value`
    (default 1); the QA-mask and support checks then read every other value as invalid. `summaries` lists
    several declared report numbers ({key, statistic, source, unit, feature, mask}, sources inspected); the
    single `summary_*` arguments are one more entry.

    Opt-in screens: `check_area_of_use` (or an `aoi` dataset) for crs.area_of_use, `topology` for
    geometry.duplicates/overlaps, `check_orbit` (or a declared `orbit_direction`/`relative_orbit`) and
    `check_baseline` (or a declared `baseline_rule`) across the STAC items, `mass_source` (one dataset, or a
    list whose totals add up) for raster.mass_conservation, and `train_split`/`test_split` for
    geoai.spatial_leakage. `metric_basis="geodesic"`
    declares that `operation` is measured on the ellipsoid rather than in the stored CRS."""
    plugin_context = {k: v for k, v in locals().items() if k not in ("inputs", "plugin_params")}
    if plugin_params:
        unknown_plugin = sorted(
            set(plugin_params)
            - set(plugin_context)
            - {p for spec in registered_plugins().values() for p in spec.parameters}
        )
        if unknown_plugin:
            raise InputError("unknown plugin parameter(s): " + ", ".join(unknown_plugin))
        plugin_context.update(plugin_params)
    if output_form not in (None, "validity-mask"):
        raise ValueError(f"unknown output_form {output_form!r}; the only declared form is validity-mask")
    valid_value = (1.0 if output_valid_value is None else float(output_valid_value)) if output_form else None
    if bathymetry is not None and (len(inputs) != 1 or inputs[0]["kind"] != "raster"):
        raise InputError("A bathymetry audit requires exactly one primary depth raster")
    vectors = [d for d in inputs if d["kind"] == "vector"]
    rasters = [d for d in inputs if d["kind"] == "raster"]
    stac_items = [d for d in inputs if d["kind"] == "stac"]
    georeferenced = [d for d in inputs if d["kind"] in ("vector", "raster")]

    results: list[CheckResult] = []
    area_targets = list(georeferenced)
    for dataset in inputs:
        if dataset["kind"] == "eudr":
            screened = eudr.check_geolocation(dataset["path"])
            results += screened
            if (check_area_of_use or aoi is not None) and all(item.status != FAIL for item in screened):
                area_targets.append(inspect_vector(dataset["path"]))
    results += crs.check_defined(georeferenced)
    if len(georeferenced) >= 2:
        results += crs.check_consistent(georeferenced)
    if operation:
        results += crs.check_metric_operation(georeferenced, operation, metric_basis)
    elif metric_basis is None and metric_quantity is None:
        results += crs.check_planar_risk(vectors)
    if check_area_of_use or aoi is not None:
        results += crs.check_area_of_use(area_targets, aoi=aoi)
    else:
        results += [c for c in crs.check_area_of_use(georeferenced, bounds_only=True) if c.status in (FAIL, WARN)]

    for dataset in vectors:
        results += geometry.check_geometry(dataset)
        if topology:
            results += geometry.check_topology(dataset)
    if compare_to is not None and (vectors or not raster_identity):
        results += scope.check_record_count(vectors, compare_to)

    for dataset in rasters:
        results += raster.check_nodata(dataset, valid_value,
                                       encoding=encoding if reference_input is None and not index_formula else None)
        results += raster.check_cog_layout(dataset)
    if len(rasters) >= 2:
        results += raster.check_grid_alignment(rasters)
    if resampling is not None and categorical:
        results += raster.check_resampling(rasters, resampling)
    if categorical_source is not None:
        for dataset in rasters:
            results += code_checks.check_categorical_codes(dataset, categorical_source)

    if expect == "reflectance":
        results += rs.check_reflectance(rasters)
    elif expect == "index":
        results += rs.check_index(rasters)

    for dataset in stac_items:
        results += stac.check_provenance(dataset)

    # Processing-level checks (§3.3). Each one is emitted only when its own input was supplied:
    # a check that applies but cannot run reports not-run itself rather than being omitted.
    has_index_request = index_formula is not None or nir is not None or red is not None or bool(index_bands)
    mask_reference = valid_value is not None and reference_input is not None
    if not mask_reference and (reference_input is not None
                               or (not has_index_request and (encoding is not None or stac_item is not None))):
        for dataset in rasters:
            results += rs_processing.check_scale_applied_once(dataset, reference_input, encoding, decode_scale,
                                                              decode_offset, full_scan=processing_full_scan,
                                                              unit_conversion=unit_conversion,
                                                              stac_item=stac_item, stac_asset=stac_asset)
    if qa_path is not None or qa_kind is not None:
        for dataset in rasters:
            results += rs_processing.check_cloud_mask_applied(dataset, qa_path, qa_kind, full_scan=processing_full_scan,
                                                               keep_codes=qa_keep_codes, qa_source=qa_source,
                                                               valid_value=valid_value)
    if time_range is not None:
        results += rs_processing.check_temporal_scope(stac_items, time_range)
    if check_baseline or baseline_rule is not None:
        results += rs_processing.check_baseline_consistency(stac_items, baseline_rule)

    if stack_reduction is not None or stack:
        for dataset in inputs:
            results += stack_checks.check_stack_reduction(dataset, stack, stack_reduction, stack_weights,
                                                          stack_min_count)
    if stack_times or stack_window:
        for dataset in rasters:
            results += window_checks.check_stack_window(dataset, stack, stack_times, stack_window, stack_reduction,
                                                        stack_weights)

    if index_formula is not None or nir is not None or red is not None or index_bands:
        for dataset in inputs:
            results += index_checks.check_index_formula(
                dataset,
                index_formula,
                nir,
                red,
                index_bands,
                stac_item=stac_item,
                band_assets=band_assets,
                encoding=encoding,
                decode_scale=decode_scale,
                decode_offset=decode_offset,
            )

    if slope_method is not None:
        for dataset in inputs:
            results += slope_checks.check_slope_formula(dataset, dem, slope_method, slope_unit)
    elif dem is not None:
        for dataset in rasters:
            results += terrain.check_slope_consistent(dataset, dem, dem_vertical_unit, slope_unit)

    if raster_identity:
        for dataset in inputs:
            results += identity_checks.check_source_identity(dataset, compare_to)

    if mass_source is not None:
        for dataset in inputs:
            results += conservation_checks.check_mass_conservation(dataset, mass_source, rtol=mass_rtol)

    if vertical_operation is not None or vertical_sources or vertical_unit is not None:
        for dataset in rasters:
            results += vertical_checks.check_vertical_units(dataset, vertical_sources, vertical_source_units,
                                                            vertical_operation, vertical_unit, vertical_level)

    # A QA-derived mask (cloud, shadow) rightly excludes valid data, so only a plain validity mask must equal the
    # reference's data support.
    if mask_reference and support_sources is None and qa_path is None and qa_source is None:
        support_sources = [reference_input]
        support_rule = support_rule or "all"
    if support_rule is not None or support_sources:
        for dataset in rasters:
            results += support_checks.check_nodata_support(dataset, support_sources, support_source_nodata,
                                                           support_rule, valid_value)

    if metric_quantity is not None or metric_property is not None or buffer_distance_m is not None:
        for dataset in vectors:
            results += metric_value_checks.check_metric_values(dataset, metric_quantity, metric_property,
                                                               metric_unit, buffer_distance_m, buffer_source)
    elif operation is None:
        for dataset in vectors:
            results += metric_value_checks.check_named_metrics(dataset)

    entries = list(summaries or [])
    if summary_key is not None or summary_statistic is not None or summary_source is not None:
        entries.append({"key": summary_key, "statistic": summary_statistic, "source": summary_source,
                        "unit": summary_unit, "feature": summary_feature, "mask": summary_mask})
    if entries:
        for dataset in inputs:
            results += summary_checks.check_summaries(dataset, entries)

    if sar_expect is not None:
        results += sar.check_value_domain(rasters, sar_expect)
        results += sar.check_geocoded(rasters)
    if sar_filter is not None or sar_filter_size is not None or sar_filter_source is not None:
        for dataset in rasters:
            results += sar_filter_checks.check_filter_domain(dataset, sar_filter_source, sar_filter, sar_filter_size,
                                                             sar_expect)
    if check_orbit or orbit_direction is not None or relative_orbit is not None:
        results += sar.check_orbit_consistency(stac_items, orbit_direction, relative_orbit)
    if train_split is not None or test_split is not None:
        results += geoai.check_spatial_leakage(train_split, test_split, min_buffer_m=leakage_buffer_m)

    if accuracy_samples is not None:
        design_kwargs = {} if min_per_class is None else {"min_per_class": min_per_class}
        results += accuracy.check_sample_design(
            accuracy_samples,
            class_areas=class_areas,
            estimates_requested=estimates_requested,
            **design_kwargs,
        )
        results += accuracy.check_estimates(accuracy_samples, class_areas=class_areas)
    if bathymetry is not None:
        results += bathymetry_checks.check_bathymetry(inputs[0], bathymetry)
    results += run_plugin_checks(inputs, plugin_context)
    return results

"""Explicit verification requirements; no inferred task, execution or repair."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from terraproof._common import InputError, assets_root, jsonable
from terraproof.checks.base import CheckResult
from terraproof.evidence.grade import ADVISORY, CHECKS_PASSED, DECISION, REVIEW, grade_for

SCHEMA = 'terraproof.verification-contract/1'
FILE_PARAMETERS = {'compare_to', 'reference_input', 'stac_item', 'dem', 'nir', 'red', 'qa_path', 'qa_source', 'buffer_source',
                   'accuracy_samples', 'class_areas', 'manifest', 'categorical_source', 'sar_filter_source',
                   'summary_source', 'summary_mask', 'bathymetry', 'aoi', 'mass_source', 'train_split', 'test_split'}
PARAMETERS = FILE_PARAMETERS | set('operation resampling categorical expect encoding slope_method raster_identity '
    'index_formula index_bands band_assets stack stack_reduction stack_weights stack_min_count processing_full_scan qa_kind qa_keep_codes qa_source dem_vertical_unit metric_quantity metric_property '
    'metric_unit buffer_distance_m buffer_source '
    'time_range sar_expect min_per_class estimates_requested require_provenance vertical_operation vertical_sources '
    'decode_scale decode_offset stac_asset unit_conversion vertical_source_units vertical_unit vertical_level support_sources support_source_nodata support_rule '
    'categorical_source sar_filter sar_filter_size sar_filter_source stack_times stack_window '
    'output_form output_valid_value slope_unit summary_key summary_statistic summary_source summary_unit '
    'summary_feature summary_mask summaries check_area_of_use topology mass_rtol check_orbit check_baseline '
    'leakage_buffer_m orbit_direction relative_orbit baseline_rule metric_basis'.split())
SUMMARY_FIELDS = ('key', 'statistic', 'source', 'unit', 'feature', 'mask', 'codes', 'mask_codes', 'scale', 'offset')
LIST_FILE_PARAMETERS = ('stack', 'vertical_sources', 'support_sources')


def canonical(value):
    return json.dumps(jsonable(value), sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def _unique(pairs, source='verification contract'):
    document = {}
    for key, value in pairs:
        if key in document:
            raise InputError('duplicate JSON key in ' + source)
        document[key] = value
    return document


def path_key(value, base):
    if not isinstance(value, str) or not value or '\0' in value or '://' in value:
        raise InputError('contract paths must name local files')
    path = Path(value)
    return os.path.normcase(str((path if path.is_absolute() else base/path).resolve()))


def parameters(values, base):
    values = json.loads(canonical(values))
    if 'bands' in values or 'band_numbers' in values:
        if 'index_bands' in values or not isinstance(values.get('bands'), dict):
            raise InputError('use bands/band_numbers or index_bands, not both')
        numbers = values.pop('band_numbers', {})
        bands = values.pop('bands')
        if not isinstance(numbers, dict) or set(numbers) - set(bands):
            raise InputError('band_numbers must correspond to supplied bands')
        values['index_bands'] = {role: [path, numbers.get(role)] for role, path in bands.items()}
    if set(values) - PARAMETERS:
        raise InputError('unknown verification parameter: '+', '.join(sorted(set(values)-PARAMETERS)))
    for key in FILE_PARAMETERS:
        if isinstance(values.get(key), str):
            values[key] = path_key(values[key], base)
    if isinstance(values.get('mass_source'), list):
        # Several mass sources are an ordered list of paths; a list of one is that one path.
        sources = [path_key(p, base) for p in values['mass_source']]
        values['mass_source'] = sources[0] if len(sources) == 1 else sources
    for key in LIST_FILE_PARAMETERS:
        if values.get(key) is not None:
            if not isinstance(values[key], list):
                raise InputError(key+' must be an ordered list of local paths')
            values[key] = [path_key(p, base) for p in values[key]]
    if values.get('summaries') is not None:
        entries = values['summaries']
        if not isinstance(entries, list) or not all(isinstance(e, dict) and set(e) <= set(SUMMARY_FIELDS)
                                                    for e in entries):
            raise InputError('summaries must be a list of {'+', '.join(SUMMARY_FIELDS)+'} objects')
        values['summaries'] = [{k: (path_key(v, base) if k in ('source', 'mask') and isinstance(v, str) else v)
                                for k, v in e.items() if v is not None} for e in entries]
    if values.get('index_bands') is not None:
        if not isinstance(values['index_bands'], dict):
            raise InputError('index_bands must map roles to [path, band number or null]')
        for role, pair in values['index_bands'].items():
            if (not isinstance(pair, list) or len(pair) != 2 or
                    (pair[1] is not None and (type(pair[1]) is not int or pair[1] < 1))):
                raise InputError('invalid index source-band binding')
            values['index_bands'][role] = [path_key(pair[0], base), pair[1]]
    if values.get('band_assets') is not None:
        if (not isinstance(values['band_assets'], dict) or
                not all(isinstance(k, str) and k and isinstance(v, str) and v for k, v in values['band_assets'].items())):
            raise InputError('band_assets must map role names to STAC asset keys')
    return values


def load_contract(value, *, with_record=False):
    """Resolve file contracts relative to their own folder; inline ones use cwd."""
    base = Path.cwd()
    record = None
    try:
        if isinstance(value, (str, os.PathLike)):
            path = Path(value).resolve()
            base = path.parent
            with path.open('rb') as source:
                raw = source.read(65537)
            if len(raw) > 65536:
                raise InputError('verification contract exceeds 64 KiB')
            value = json.loads(raw, object_pairs_hook=_unique)
            record = {'path': str(path), 'role': 'contract', 'kind': 'verification-contract',
                      'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
        if (not isinstance(value, dict) or set(value) != {'schema', 'requirements'} or value['schema'] != SCHEMA
                or not isinstance(value['requirements'], list) or not value['requirements']):
            raise InputError('invalid verification contract schema')
        if len(json.dumps(value, allow_nan=False).encode('utf-8')) > 65536:
            raise InputError('verification contract exceeds 64 KiB')
        catalog = json.loads((assets_root()/'routing/checks.json').read_text(encoding='utf-8'))['checks']
        goal_profiles = profiles()
        groups = []
        for group in value['requirements']:
            if (not isinstance(group, dict) or not {'paths', 'parameters'} <= set(group)
                    or not set(group) <= {'paths', 'checks', 'profiles', 'parameters'}
                    or not ('checks' in group or 'profiles' in group)
                    or not isinstance(group['paths'], list) or not group['paths']
                    or not isinstance(group.get('checks', []), list)
                    or not all(isinstance(c, str) and c in catalog for c in group.get('checks', []))
                    or len(set(group.get('checks', []))) != len(group.get('checks', []))
                    or not isinstance(group.get('profiles', []), list)
                    or not all(isinstance(p, str) and p in goal_profiles for p in group.get('profiles', []))
                    or len(set(group.get('profiles', []))) != len(group.get('profiles', []))
                    or not isinstance(group['parameters'], dict)):
                raise InputError('invalid verification requirement')
            paths = sorted(path_key(p, base) for p in group['paths'])
            if len(set(paths)) != len(paths):
                raise InputError('duplicate verification path')
            # A profile is shorthand for its checks; it is kept so the report shows the declared goal.
            checks = set(group.get('checks', [])).union(*(goal_profiles[p]['checks'] for p in group.get('profiles', [])))
            if not checks:
                raise InputError('invalid verification requirement')
            normalized_group = {'paths': paths, 'checks': sorted(checks),
                                'parameters': parameters(group['parameters'], base)}
            if group.get('profiles'):
                normalized_group['profiles'] = sorted(group['profiles'])
            groups.append(normalized_group)
        if len({canonical(g) for g in groups}) != len(groups):
            raise InputError('duplicate verification requirement')
        shared = {}
        for group in groups:
            for key, value in group['parameters'].items():
                if key in shared and canonical(shared[key]) != canonical(value):
                    raise InputError('one contract describes one invocation; conflicting parameter: '+key)
                shared[key] = value
        normalized = {'schema': SCHEMA, 'requirements': sorted(groups, key=canonical)}
        return (normalized, record) if with_record else normalized
    except (OSError, ValueError, TypeError, KeyError) as error:
        if isinstance(error, InputError):
            raise
        raise InputError(f'cannot read verification contract ({type(error).__name__})') from error


def profiles():
    """Declared goal profiles: each names the checks its goal requires."""
    return json.loads((assets_root()/'routing/profiles.json').read_text(encoding='utf-8'))['profiles']


def supplied_arguments(arguments):
    """Exclude absent arguments and disabled flags while preserving numeric zero."""
    return {key: value for key, value in arguments.items()
            if value is not None and value is not False and value not in ([], {}, ())}


def profile_contract(paths, names, arguments):
    """A contract requiring the named goal profiles on every output, bound to the arguments actually given.

    Only supplied arguments are bound; one a profile needs but the caller did not give stays missing,
    so the requirement is incomplete rather than guessed."""
    unknown = sorted(set(names) - set(profiles()))
    if unknown:
        raise InputError('unknown goal profile: '+', '.join(unknown))
    bound = {key: value for key, value in arguments.items() if value is not None and key in PARAMETERS}
    return {'schema': SCHEMA, 'requirements': [{'paths': list(paths), 'profiles': sorted(set(names)),
                                                'parameters': bound}]}


def _missing_bindings(check, values):
    needed = {
        'crs.metric_operation': ['operation'], 'raster.resampling': ['resampling', 'categorical'],
        'rs.scale_applied_once': ['reference_input', 'processing_full_scan'],
        'rs.cloud_mask_applied': ['qa_path', 'qa_kind', 'processing_full_scan'],
        'rs.stack_reduction': ['stack', 'stack_reduction'],
        'rs.index_formula': ['index_formula'], 'terrain.slope_consistent': ['dem'],
        'terrain.slope_formula': ['dem', 'slope_method'],
        'raster.source_identity': ['compare_to', 'raster_identity'],
        'provenance.reproducible': ['manifest'],
        'rs.reflectance_range': ['expect'], 'rs.index_range': ['expect'],
        'raster.vertical_units': ['vertical_operation', 'vertical_sources', 'vertical_source_units', 'vertical_unit'],
        'raster.nodata_support': ['support_sources', 'support_rule'],
        'geometry.metric_values': ['metric_quantity'],
        'raster.categorical_codes': ['categorical_source'],
        'sar.filter_domain': ['sar_filter', 'sar_filter_size', 'sar_filter_source', 'sar_expect'],
        'rs.stack_window': ['stack', 'stack_times', 'stack_window'],
        'report.summary_value': ['summary_key', 'summary_statistic', 'summary_source'],
        'crs.area_of_use': [] if values.get('aoi') else ['check_area_of_use'],
        'geometry.duplicates': ['topology'], 'geometry.overlaps': ['topology'],
        'raster.mass_conservation': ['mass_source'],
        'rs.baseline_consistency': [] if values.get('baseline_rule') else ['check_baseline'],
        'sar.orbit_consistency': [] if values.get('orbit_direction') or values.get('relative_orbit') else ['check_orbit'],
        'geoai.spatial_leakage': ['train_split', 'test_split'],
        **{f'bathymetry.{name}': ['bathymetry'] for name in ('vertical_reference', 'reference_agreement', 'coverage',
                                                            'holdout_independence', 'repeatability')},
    }.get(check, [])
    missing = [key for key in needed if key not in values or values[key] is None]
    if check == 'rs.index_formula':
        from terraproof.checks.index_formula import FORMULAS
        roles = FORMULAS.get(values.get('index_formula'), ((),))[0]
        bound = set(values.get('index_bands') or {}) | {r for r in ('nir', 'red') if values.get(r)}
        missing += ['source_band:'+role for role in roles if role not in bound]
    if check == 'rs.cloud_mask_applied' and values.get('qa_kind') == 'keep-codes' and not values.get('qa_keep_codes'):
        missing.append('qa_keep_codes')
    if check == 'rs.cloud_mask_applied' and values.get('output_form') == 'validity-mask':
        # A declared validity mask is always read in full, so the full-scan flag adds nothing.
        missing = [key for key in missing if key != 'processing_full_scan']
    if check == 'raster.nodata_support' and values.get('output_form') == 'validity-mask' \
            and values.get('reference_input') and not values.get('support_sources'):
        missing = []  # the referenced raster supplies the expected validity mask
    if check == 'geometry.metric_values':
        missing += [key for key in (('buffer_distance_m', 'buffer_source') if values.get('metric_quantity') == 'buffer'
                                    else ('metric_property', 'metric_unit')) if values.get(key) is None]
    if check == 'raster.vertical_units' and values.get('vertical_operation') in ('depth-below-level', 'minus-level'):
        if values.get('vertical_level') is None:
            missing.append('vertical_level')
    if check == 'report.summary_value':
        # Several declared summaries, the single summary_* bindings being one more; each needs its own fields.
        entries = [(f'summaries[{i}].', e) for i, e in enumerate(values.get('summaries') or [])]
        if not entries or any(values.get('summary_'+k) is not None for k in ('key', 'statistic', 'source')):
            entries.append(('summary_', {k: values.get('summary_'+k) for k in SUMMARY_FIELDS}))
        missing = []
        for prefix, entry in entries:
            needed = ['key', 'statistic', 'source'] + (['unit'] if entry.get('statistic') in ('area', 'length',
                                                                                             'fraction') else [])
            missing += [prefix+k for k in needed if entry.get(k) is None]
    if check == 'rs.stack_reduction' and values.get('stack_reduction') in ('weighted-sum', 'ols-slope'):
        if not values.get('stack_weights'):
            missing.append('stack_weights')
    return missing


def check_paths(check, base):
    evidence = check.get('evidence', {})
    paths = [evidence.get(key) for key in ('input', 'output')]
    if isinstance(evidence.get('inputs'), list):
        paths += evidence['inputs']
    found = set()
    for path in paths:
        if isinstance(path, str):
            try:
                found.add(path_key(path, base))
            except InputError:
                pass
    return found


def recheck_arguments(group):
    values = dict(group['parameters'])
    if values.get('index_bands'):
        pairs = values.pop('index_bands')
        values['bands'] = {role: pair[0] for role, pair in pairs.items()}
        values['band_numbers'] = {role: pair[1] for role, pair in pairs.items() if pair[1] is not None}
    return {'paths': group['paths'], **values}


def coverage(report, contract, base=None):
    """Bind every check to its output and declared context, never just its ID."""
    base = Path.cwd() if base is None else Path(base)
    actual = parameters(report['parameters'], base)
    outputs = {path_key(r['path'], base) for r in report['inputs'] if r['role'] == 'input'}
    rows = []
    for group in contract['requirements']:
        mismatched = [key for key, value in group['parameters'].items()
                      if key not in actual or canonical(actual[key]) != canonical(value)]
        for path in group['paths']:
            for check in group['checks']:
                missing = _missing_bindings(check, group['parameters'])
                found = [c for c in report['checks'] if c['id'] == check and path in check_paths(c, base)]
                statuses = {c['status'] for c in found}
                if path not in outputs or missing or mismatched or not found:
                    status = 'missing'
                elif 'fail' in statuses:
                    status = 'fail'
                elif 'not-run' in statuses:
                    status = 'not-run'
                elif 'warn' in statuses:
                    status = 'warn'
                else:
                    status = 'pass'
                rows.append({'path': path, 'check': check, 'status': status,
                    'scope': ('full-grid' if check in ('rs.index_formula', 'rs.stack_reduction',
                        'terrain.slope_formula', 'raster.source_identity', 'raster.categorical_codes') else
                        'full-grid' if any(c['evidence'].get('processing_full_scan') for c in found) else
                        'sampled' if check in ('rs.scale_applied_once', 'rs.cloud_mask_applied',
                            'rs.index_range', 'rs.reflectance_range') else 'check-defined') if found else 'not-run',
                    'missing_bindings': missing, 'parameter_mismatches': mismatched,
                    'recheck': {'tool': 'run_checks', 'arguments': recheck_arguments(group),
                                'required_checks': [check], 'contract_sha256': digest(contract)}})
    statuses = {r['status'] for r in rows}
    status = ('failed' if 'fail' in statuses else 'incomplete' if statuses & {'missing', 'not-run'}
              else 'review-required' if 'warn' in statuses else 'verified')
    # The grade of every check that ran, required or not; the stored report grade may already include coverage.
    observed = grade_for([CheckResult(c['id'], c['family'], c['status'], c['message'], c['evidence'])
                          for c in report['checks']])
    if status == 'verified' and observed != CHECKS_PASSED:
        status = ('failed' if any(c['status'] == 'fail' for c in report['checks']) else
                  'incomplete' if observed == ADVISORY else 'review-required')
    # Only fully verified declared coverage is decision-grade.
    grade = ADVISORY if status in ('failed', 'incomplete') else REVIEW if status == 'review-required' else DECISION
    # Any other observed failure/warning remains material; a contract cannot bypass it.
    if observed == ADVISORY:
        grade = ADVISORY
    elif observed == REVIEW and grade == DECISION:
        grade = REVIEW
    return {'status': status, 'grade': grade, 'contract': contract, 'contract_sha256': digest(contract),
            'required': len(rows), 'passed': sum(r['status'] == 'pass' for r in rows), 'requirements': rows}


def diagnostics(report):
    """Measured conditions and bounded next steps; never an automatic patch."""
    findings = []
    for row in report['verification']['requirements']:
        if row['status'] == 'pass':
            continue
        matched = [c for c in report['checks'] if c['id'] == row['check']
                   and row['path'] in check_paths(c, Path.cwd())]
        findings.append({'check': row['check'], 'path': row['path'], 'status': row['status'],
            'observations': [{'message': c['message'], 'evidence': c['evidence']} for c in matched],
            'missing_bindings': row['missing_bindings'], 'parameter_mismatches': row['parameter_mismatches'],
            'action': 'supply-required-evidence-and-recheck' if row['status'] in ('missing', 'not-run')
                      else 'review-observations-correct-a-new-output-and-recheck',
            'recheck': row['recheck'], 'automatic_patch': False})
    covered = {(r['check'], r['path']) for r in report['verification']['requirements']}
    for check in report['checks']:
        paths = check_paths(check, Path.cwd())
        if check['status'] != 'pass' and not any((check['id'], p) in covered for p in paths):
            findings.append({'check': check['id'], 'paths': sorted(paths), 'status': check['status'],
                'observations': [{'message': check['message'], 'evidence': check['evidence']}],
                'action': 'review-additional-observed-finding', 'automatic_patch': False})
    return findings

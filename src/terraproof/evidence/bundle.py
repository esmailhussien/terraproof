"""Unsigned local and portable evidence bundles: content binding, not scientific certification."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path, PurePosixPath, PureWindowsPath

from terraproof._common import InputError, sha256_and_size
from terraproof.checks.registry import all_file_parameters, is_builtin_check, load_plugin_module
from terraproof.evidence.contract import (
    LIST_FILE_PARAMETERS,
    canonical,
    coverage,
    digest,
    load_contract,
    path_key,
)

SCHEMA = 'terraproof.evidence-bundle/1'
PORTABLE_SCHEMA = 'terraproof.evidence-bundle/2'
LIMIT = ('Unsigned record of supplied evidence and known local companions. Verification checks '
         'content binding, not authenticity, rerun correctness, complete lineage or external dependencies.')


def _is_link(path: Path) -> bool:
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def _ensure_no_links_under(target: Path, root: Path) -> None:
    """Reject any symlink or junction on target or between root and target."""
    rel = target.relative_to(root)
    current = root
    for part in rel.parts:
        current = current / part
        if _is_link(current):
            raise InputError('linked evidence files are not supported')


def _relative_posix(path: Path, root: Path) -> str:
    """Return a clean POSIX path relative to root, rejecting files outside root."""
    root_resolved = root.resolve()
    try:
        rel = path.resolve().relative_to(root_resolved)
    except ValueError:
        raise InputError(f'portable evidence bundles require every recorded file to be inside --root: {path}') from None
    if not rel.parts:
        raise InputError('portable bundle path cannot name the root directory itself')
    return rel.as_posix()


def _safe_relative_path(raw: str, root: Path) -> Path:
    """Resolve a portable POSIX relative path inside root, rejecting traversal and links."""
    if (not isinstance(raw, str) or not raw or '\0' in raw or '://' in raw or '\\' in raw
            or PurePosixPath(raw).is_absolute() or PureWindowsPath(raw).is_absolute()):
        raise InputError(f'invalid portable bundle path: {raw!r}')
    posix = PurePosixPath(raw)
    if not posix.parts or any(part in ('', '.', '..') for part in posix.parts):
        raise InputError(f'invalid portable bundle path: {raw!r}')
    root_resolved = root.resolve()
    candidate = root_resolved.joinpath(*posix.parts)
    _ensure_no_links_under(candidate, root_resolved)
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError:
        raise InputError(f'portable bundle path escapes --root: {raw!r}') from None
    return resolved


def _relativize_path_value(value, base: Path, root: Path):
    if not isinstance(value, str) or not value:
        return value
    resolved = Path(path_key(value, base))
    return _relative_posix(resolved, root)


def _relativize_parameters(values: dict, base: Path, root: Path) -> dict:
    out = copy.deepcopy(values)
    for key in all_file_parameters():
        if isinstance(out.get(key), str):
            out[key] = _relativize_path_value(out[key], base, root)
    if isinstance(out.get('mass_source'), list):
        out['mass_source'] = [_relativize_path_value(p, base, root) for p in out['mass_source']]
    for key in LIST_FILE_PARAMETERS:
        if isinstance(out.get(key), list):
            out[key] = [_relativize_path_value(p, base, root) for p in out[key]]
    if isinstance(out.get('bands'), dict):
        out['bands'] = {role: _relativize_path_value(p, base, root) for role, p in out['bands'].items()}
    if isinstance(out.get('index_bands'), dict):
        out['index_bands'] = {
            role: [_relativize_path_value(pair[0], base, root), pair[1]]
            if isinstance(pair, list) and len(pair) == 2 else pair
            for role, pair in out['index_bands'].items()
        }
    if isinstance(out.get('summaries'), list):
        out['summaries'] = [
            {k: (_relativize_path_value(v, base, root) if k in ('source', 'mask') and isinstance(v, str) else v)
             for k, v in entry.items()}
            if isinstance(entry, dict) else entry
            for entry in out['summaries']
        ]
    return out


def _relativize_verification(verification: dict, base: Path, root: Path) -> dict:
    out = copy.deepcopy(verification)
    contract = out.get('contract')
    if isinstance(contract, dict) and isinstance(contract.get('requirements'), list):
        for group in contract['requirements']:
            group['paths'] = [_relativize_path_value(p, base, root) for p in group.get('paths', [])]
            if isinstance(group.get('parameters'), dict):
                group['parameters'] = _relativize_parameters(group['parameters'], base, root)
        out['contract_sha256'] = digest(contract)
    for row in out.get('requirements', []):
        if isinstance(row.get('path'), str):
            row['path'] = _relativize_path_value(row['path'], base, root)
        recheck = row.get('recheck')
        if isinstance(recheck, dict):
            if isinstance(recheck.get('arguments'), dict):
                args = dict(recheck['arguments'])
                if isinstance(args.get('paths'), list):
                    args['paths'] = [_relativize_path_value(p, base, root) for p in args['paths']]
                recheck['arguments'] = _relativize_parameters(args, base, root)
            if 'contract_sha256' in out:
                recheck['contract_sha256'] = out['contract_sha256']
    return out


def _scrub_host_text(text: str, replacements: list[tuple[str, str]]) -> str:
    for old, new in replacements:
        if old in text:
            text = text.replace(old, new)
    return text


def _relativize_report(report: dict, base: Path, root: Path) -> dict:
    """Rewrite all local file references inside a verified report to POSIX paths relative to root."""
    out = copy.deepcopy(report)
    root_resolved = root.resolve()
    replacements: dict[str, str] = {}
    for record in out.get('inputs', []):
        raw_path = record['path']
        rel = _relativize_path_value(raw_path, base, root_resolved)
        resolved = Path(path_key(raw_path, base))
        for variant in (raw_path, str(resolved), resolved.as_posix(), str(resolved.resolve()), resolved.resolve().as_posix()):
            if variant and variant != rel and (Path(variant).is_absolute() or '\\' in variant):
                replacements[variant] = rel
        record['path'] = rel
    for plugin in out.get('plugins', []):
        raw_src = plugin.get('source')
        if plugin.get('sha256') and isinstance(raw_src, str) and raw_src:
            rel_src = _relativize_path_value(raw_src, base, root_resolved)
            resolved_src = Path(path_key(raw_src, base))
            for variant in (raw_src, str(resolved_src), resolved_src.as_posix(), str(resolved_src.resolve()), resolved_src.resolve().as_posix()):
                if variant and variant != rel_src and (Path(variant).is_absolute() or '\\' in variant):
                    replacements[variant] = rel_src
            plugin['source'] = rel_src
    for root_variant in (str(root_resolved) + '\\', str(root_resolved) + '/', root_resolved.as_posix() + '/'):
        replacements[root_variant] = ''
    ordered_replacements = sorted(replacements.items(), key=lambda kv: len(kv[0]), reverse=True)

    out['inputs'] = sorted(out.get('inputs', []), key=lambda r: (r['role'], r['path']))
    if 'companions' in out:
        for record in out['companions']:
            record['path'] = _relativize_path_value(record['path'], base, root_resolved)
        out['companions'] = sorted(out['companions'], key=lambda r: r['path'])
    if isinstance(out.get('parameters'), dict):
        out['parameters'] = _relativize_parameters(out['parameters'], base, root_resolved)
    for check in out.get('checks', []):
        if isinstance(check.get('message'), str):
            check['message'] = _scrub_host_text(check['message'], ordered_replacements)
        evidence = check.get('evidence')
        if isinstance(evidence, dict):
            for key in ('input', 'output'):
                if isinstance(evidence.get(key), str):
                    try:
                        evidence[key] = _relativize_path_value(evidence[key], base, root_resolved)
                    except InputError:
                        pass
            if isinstance(evidence.get('inputs'), list):
                rel_inputs = []
                for item in evidence['inputs']:
                    if isinstance(item, str):
                        try:
                            rel_inputs.append(_relativize_path_value(item, base, root_resolved))
                        except InputError:
                            rel_inputs.append(item)
                    else:
                        rel_inputs.append(item)
                evidence['inputs'] = rel_inputs
    if 'verification' in out:
        out['verification'] = _relativize_verification(out['verification'], base, root_resolved)
    if 'diagnostics' in out:
        for item in out['diagnostics']:
            if isinstance(item.get('path'), str):
                item['path'] = _relativize_path_value(item['path'], base, root_resolved)
            if isinstance(item.get('paths'), list):
                item['paths'] = sorted(_relativize_path_value(p, base, root_resolved) for p in item['paths'])
            for obs in item.get('observations', []):
                if isinstance(obs, dict) and isinstance(obs.get('message'), str):
                    obs['message'] = _scrub_host_text(obs['message'], ordered_replacements)
                if isinstance(obs, dict) and isinstance(obs.get('evidence'), dict):
                    for key in ('input', 'output'):
                        if isinstance(obs['evidence'].get(key), str):
                            try:
                                obs['evidence'][key] = _relativize_path_value(obs['evidence'][key], base, root_resolved)
                            except InputError:
                                pass
            recheck = item.get('recheck')
            if isinstance(recheck, dict) and isinstance(recheck.get('arguments'), dict):
                args = dict(recheck['arguments'])
                if isinstance(args.get('paths'), list):
                    args['paths'] = [_relativize_path_value(p, base, root_resolved) for p in args['paths']]
                recheck['arguments'] = _relativize_parameters(args, base, root_resolved)
                if 'verification' in out and 'contract_sha256' in out['verification']:
                    recheck['contract_sha256'] = out['verification']['contract_sha256']
    if isinstance(out.get('next_step'), dict):
        proposal = out['next_step'].get('propose_contract')
        if isinstance(proposal, dict):
            if isinstance(proposal.get('paths'), list):
                proposal['paths'] = [_relativize_path_value(p, base, root_resolved) for p in proposal['paths']]
            if isinstance(proposal.get('arguments'), dict):
                proposal['arguments'] = _relativize_parameters(proposal['arguments'], base, root_resolved)
        if isinstance(out['next_step'].get('command'), list):
            out['next_step']['command'] = [
                _scrub_host_text(part, ordered_replacements) if isinstance(part, str) else part
                for part in out['next_step']['command']
            ]
    return out


def companions(path):
    found = {path}
    for suffix in ('.msk', '.aux.xml', '.ovr', '-wal', '-shm'):
        candidate = Path(str(path)+suffix)
        if candidate.is_file():
            found.add(candidate)
    if path.suffix.lower() == '.shp':
        for suffix in ('.dbf', '.shx', '.prj', '.cpg', '.qix', '.sbn', '.sbx'):
            candidate = path.with_suffix(suffix)
            if candidate.is_file():
                found.add(candidate)
    return found


def guard_report_destinations(destinations, inputs):
    """Keep report writes separate from data, its local companions and other reports in the run."""
    targets = [Path(path).resolve() for path in destinations]
    inputs = [Path(path) for path in inputs]
    protected = {item.resolve() for path in inputs for item in companions(path) | companions(path.resolve())}
    if len(set(targets)) != len(targets) or protected.intersection(targets):
        raise InputError('report destinations must be distinct and must not overwrite input files')
    for target in targets:
        if target.exists() and any(path.exists() and target.samefile(path) for path in protected):
            raise InputError('report destinations must be distinct and must not overwrite input files')
        protected.add(target)


def capture_companions(report, root, *, portable: bool = False):
    paths = set()
    root_path = Path(root).resolve()
    for record in report['inputs']:
        path = _safe_relative_path(record['path'], root_path) if portable else Path(path_key(record['path'], root_path))
        paths.update(companions(path)-{path})
    records = []
    for path in sorted(paths):
        if portable:
            _ensure_no_links_under(path, root_path)
            rel = _relative_posix(path, root_path)
        else:
            rel = str(path)
        sha, size = sha256_and_size(path)
        records.append({'path': rel, 'sha256': sha, 'bytes': size})
    return sorted(records, key=lambda r: r['path'])


def file_records(report, root, *, portable: bool = False):
    root_path = Path(root).resolve()
    current_companions = capture_companions(report, root_path, portable=portable)
    if canonical(current_companions) != canonical(report.get('companions', [])):
        raise InputError('companion evidence changed or was not captured in the report; rerun with a contract')
    paths = {}
    for record in report['inputs']:
        if portable:
            path = _safe_relative_path(record['path'], root_path)
        else:
            original = Path(record['path'])
            if _is_link(original):
                raise InputError('linked evidence files are not supported')
            path = Path(path_key(record['path'], root_path))
        if path.suffix.lower() == '.vrt':
            raise InputError('VRT external dependency capture is not supported by evidence bundles')
        current, size = sha256_and_size(path)
        if current != record['sha256'] or size != record['bytes']:
            raise InputError('reported data changed before bundling: '+str(path))
        for item in companions(path):
            if _is_link(item):
                raise InputError('linked evidence files are not supported')
            if portable:
                _ensure_no_links_under(item, root_path)
                key = _relative_posix(item, root_path)
            else:
                key = str(item)
            sha, size = sha256_and_size(item)
            paths[key] = {'path': key, 'sha256': sha, 'bytes': size}
    for plugin in report.get('plugins') or []:
        if not plugin.get('sha256') or not isinstance(plugin.get('source'), str):
            continue
        if portable:
            p_path = _safe_relative_path(plugin['source'], root_path)
            _ensure_no_links_under(p_path, root_path)
            p_key = _relative_posix(p_path, root_path)
        else:
            p_orig = Path(plugin['source'])
            if _is_link(p_orig):
                raise InputError('linked plugin files are not supported')
            p_path = Path(path_key(plugin['source'], root_path))
            p_key = str(p_path)
        p_sha, p_size = sha256_and_size(p_path)
        if p_sha != plugin['sha256'] or (plugin.get('bytes') is not None and p_size != plugin['bytes']):
            raise InputError('reported plugin file changed before bundling: ' + str(p_path))
        paths[p_key] = {'path': p_key, 'sha256': p_sha, 'bytes': p_size}
    if not paths:
        raise InputError('an evidence bundle needs at least one recorded file')
    return sorted(paths.values(), key=lambda r: r['path'])


def _verify_report(report, root, *, portable: bool = False):
    from terraproof.evidence.grade import CHECKS_PASSED, DECISION, grade_for
    from terraproof.checks.base import CheckResult
    schema = report.get('schema_version')
    if schema not in ('terraproof.evidence/0.1', 'terraproof.evidence/0.2'):
        raise InputError('unsupported evidence report schema')
    checks = [CheckResult(c['id'], c['family'], c['status'], c['message'], c['evidence']) for c in report['checks']]
    observed = grade_for(checks)
    root_path = Path(root).resolve()
    if 'verification' in report:
        previous = report['verification']
        if portable:
            # Resolve relative contract paths against root_path, then project back to relative POSIX form.
            raw_contract = copy.deepcopy(previous['contract'])
            for group in raw_contract.get('requirements', []):
                group['paths'] = [str(_safe_relative_path(p, root_path)) for p in group.get('paths', [])]
                params = group.get('parameters') or {}
                for key in all_file_parameters():
                    if isinstance(params.get(key), str):
                        params[key] = str(_safe_relative_path(params[key], root_path))
                if isinstance(params.get('mass_source'), list):
                    params['mass_source'] = [str(_safe_relative_path(p, root_path)) for p in params['mass_source']]
                for key in LIST_FILE_PARAMETERS:
                    if isinstance(params.get(key), list):
                        params[key] = [str(_safe_relative_path(p, root_path)) for p in params[key]]
                if isinstance(params.get('index_bands'), dict):
                    params['index_bands'] = {
                        role: [str(_safe_relative_path(pair[0], root_path)), pair[1]]
                        for role, pair in params['index_bands'].items()
                    }
                if isinstance(params.get('summaries'), list):
                    params['summaries'] = [
                        {k: (str(_safe_relative_path(v, root_path)) if k in ('source', 'mask') and isinstance(v, str) else v)
                         for k, v in entry.items()}
                        for entry in params['summaries']
                    ]
            contract = load_contract(raw_contract)
            computed = _relativize_verification(coverage(report, contract, base=root_path), root_path, root_path)
            if canonical(computed) != canonical(previous):
                raise InputError('report contract coverage disagrees with its evidence')
        else:
            contract = load_contract(previous['contract'])
            if canonical(coverage(report, contract, base=root_path)) != canonical(previous):
                raise InputError('report contract coverage disagrees with its evidence')
    if schema == 'terraproof.evidence/0.1':
        # 0.1 reports graded passing checks decision-grade, with any contract grade kept apart.
        expected = DECISION if observed == CHECKS_PASSED else observed
    else:
        expected = report['verification']['grade'] if 'verification' in report else observed
        # The not-checked list follows the catalogue of the version that wrote it, so only its consistency
        # with the report is verified here: a later catalogue may know more checks.
        recorded = report.get('coverage') or {}
        ran = {check.id for check in checks}
        if (recorded.get('assessed') != ('verification' in report)
                or any(item.get('check') in ran for item in recorded.get('not_checked', []))):
            raise InputError('report coverage disagrees with its checks and contract')
    if expected != report['grade']:
        raise InputError('report grade disagrees with its checks')
    custom_ids = {check.id for check in checks if not is_builtin_check(check.id)}
    if 'verification' in report:
        for group in (report['verification'].get('contract') or {}).get('requirements') or []:
            custom_ids.update(cid for cid in group.get('checks') or [] if not is_builtin_check(cid))
    if custom_ids:
        recorded_plugins = report.get('plugins')
        if report.get('custom_checks_used') is not True or not isinstance(recorded_plugins, list):
            raise InputError('report with custom plugin checks must record custom_checks_used and plugins provenance')
        recorded_ids = {entry.get('id') for entry in recorded_plugins if isinstance(entry, dict)}
        if not custom_ids <= recorded_ids:
            raise InputError('report plugins provenance is missing one or more custom check ids')


def build_bundle(report, root=None, *, portable: bool = False):
    from terraproof.provenance._core import _has_credentials
    report = json.loads(canonical(report))
    if _has_credentials(report):
        raise InputError('credential-bearing URLs cannot be persisted in an evidence bundle')
    root_path = Path.cwd().resolve() if root is None else Path(root).resolve()
    _verify_report(report, root_path)
    if not portable:
        return {'schema': SCHEMA, 'report': report, 'report_sha256': digest(report),
                'root': str(root_path), 'files': file_records(report, root_path), 'limitation': LIMIT}
    # Verify original local files first, then project report and file list to POSIX relative paths.
    file_records(report, root_path)
    portable_report = _relativize_report(report, root_path, root_path)
    _verify_report(portable_report, root_path, portable=True)
    return {
        'schema': PORTABLE_SCHEMA,
        'path_mode': 'relative',
        'report': portable_report,
        'report_sha256': digest(portable_report),
        'files': file_records(portable_report, root_path, portable=True),
        'limitation': LIMIT,
    }


def verify_bundle(bundle, expected_report_sha256=None, *, root=None):
    """Check an existing local (schema/1) or portable (schema/2) bundle without replacing its digests."""
    try:
        if not isinstance(bundle, dict) or bundle.get('limitation') != LIMIT:
            raise InputError('invalid evidence bundle schema')
        schema = bundle.get('schema')
        if schema == SCHEMA:
            if (set(bundle) != {'schema', 'report', 'report_sha256', 'root', 'files', 'limitation'}
                    or not Path(bundle['root']).is_absolute()):
                raise InputError('invalid evidence bundle schema')
            if root is not None and Path(root).resolve() != Path(bundle['root']).resolve():
                raise InputError('evidence-bundle/1 stores absolute paths and cannot be relocated with --root; write a --portable (schema/2) bundle instead')
            portable = False
            verify_root = Path(bundle['root'])
        elif schema == PORTABLE_SCHEMA:
            if (set(bundle) != {'schema', 'path_mode', 'report', 'report_sha256', 'files', 'limitation'}
                    or bundle.get('path_mode') != 'relative'):
                raise InputError('invalid evidence bundle schema')
            portable = True
            verify_root = Path.cwd().resolve() if root is None else Path(root).resolve()
        else:
            raise InputError('invalid evidence bundle schema')
        if digest(bundle['report']) != bundle['report_sha256']:
            raise InputError('report digest mismatch')
        if expected_report_sha256 is not None and bundle['report_sha256'] != expected_report_sha256:
            raise InputError('report does not match the externally trusted digest')
        _verify_report(bundle['report'], verify_root, portable=portable)
        if canonical(file_records(bundle['report'], verify_root, portable=portable)) != canonical(bundle['files']):
            raise InputError('file or companion evidence changed')
        return {'status': 'pass', 'report_sha256': bundle['report_sha256'], 'limitation': LIMIT}
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        return {'status': 'fail', 'reason': str(error), 'limitation': LIMIT}


def main(argv=None):
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            self.exit(1, f'{self.prog}: error: {message}\n')
    parser = Parser(prog='terraproof evidence')
    sub = parser.add_subparsers(dest='command', required=True)
    write = sub.add_parser('write', help='bind an existing JSON report to its recorded files')
    write.add_argument('report', type=Path)
    write.add_argument('--root', type=Path, help='original data working directory (default current directory)')
    write.add_argument('--portable', action='store_true',
                       help='write a portable bundle (schema/2) with POSIX relative paths and no host root')
    write.add_argument('--plugin', action='append', default=[], metavar='MODULE',
                       help='load a check plugin module or .py file before verifying contract coverage; repeatable')
    write.add_argument('--out', type=Path, required=True)
    verify = sub.add_parser('verify', help='verify an existing unsigned evidence bundle')
    verify.add_argument('bundle', type=Path)
    verify.add_argument('--root', type=Path,
                        help='data directory to verify against (required for portable bundles outside cwd)')
    verify.add_argument('--expected-report-sha256', help='digest retained separately by a trusted caller')
    verify.add_argument('--plugin', action='append', default=[], metavar='MODULE',
                        help='load a check plugin module or .py file before verifying contract coverage; repeatable')
    args = parser.parse_args(argv)
    for plugin_target in args.plugin:
        load_plugin_module(plugin_target)
    if args.command == 'write':
        report = json.loads(args.report.read_text(encoding='utf-8'))
        bundle = build_bundle(report, args.root, portable=args.portable)
        root_path = Path.cwd().resolve() if args.root is None else args.root.resolve()
        protected = {
            (_safe_relative_path(r['path'], root_path) if args.portable else Path(r['path']).resolve())
            for r in bundle['files']
        } | {args.report.resolve()}
        if args.out.resolve() in protected:
            raise InputError('bundle output must not overwrite recorded data or its report')
        args.out.write_text(json.dumps(bundle, sort_keys=True, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
        print(json.dumps({'status': 'written', 'schema': bundle['schema'],
                          'report_sha256': bundle['report_sha256'], 'limitation': LIMIT}))
        return 0
    result = verify_bundle(json.loads(args.bundle.read_text(encoding='utf-8')),
                           args.expected_report_sha256, root=args.root)
    print(json.dumps(result))
    return 0 if result['status'] == 'pass' else 3

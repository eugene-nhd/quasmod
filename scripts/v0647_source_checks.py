"""M4-only source regressions, with item IDs. Never builds or gates firmware.

Invoked by run_m4_source.command inside the owner's existing bench image.
Quick: each item's authored source regressions. Full: those plus the explicitly
listed baseline source/model regressions. Neither mode executes the firmware
gates, regenerated code, or a .syx. Firmware/hardware obligations stay pending.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import signal
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'docs/v0647-items.json'


def run_group(key, tests, result_dir, timeout):
    log = result_dir / f'{key}.log'
    xml = result_dir / f'{key}.xml'
    if not tests:
        return {'id': key, 'verdict': 'NOT_IMPLEMENTED', 'tests': [], 'seconds': 0}
    start = time.monotonic()
    if key == 'BASELINE-MNM':
        golden = Path(os.environ.get('MNM_GOLDEN', ROOT.parent / 'mnm132/research/golden'))
        missing = []
        for name in ('WAVE', 'SID', 'DENS', 'DDRW', 'VO6', 'FMSTAT', 'FMPAR', 'FMDYN'):
            path = golden / (name + '.json')
            try:
                if not json.loads(path.read_text()).get('cases'):
                    missing.append(str(path))
            except (OSError, ValueError):
                missing.append(str(path))
        if missing:
            log.write_text('Required golden cases missing or empty:\n' + '\n'.join(missing) + '\n')
            return {'id': key, 'verdict': 'INCOMPLETE', 'tests': tests,
                    'seconds': 0, 'details': missing}
    cmd = [sys.executable, '-m', 'pytest', '-v', '-ra', '-p', 'no:cacheprovider',
           f'--junitxml={xml}', *tests]
    print(f'[{key}] START', flush=True)
    try:
        with log.open('w') as stream:
            stream.write(' '.join(cmd) + '\n'); stream.flush()
            process = subprocess.Popen(cmd, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
                                       start_new_session=True)
            try:
                rc = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                # Stop compiler/emulator subprocesses too, not just pytest.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                rc = 124
    except Exception as exc:
        log.write_text(f'SETUP ERROR: {exc}\n')
        rc = 125
    counts = dict(tests=0, failures=0, errors=0, skipped=0)
    failed = []
    try:
        tree = ET.parse(xml).getroot()
        cases = list(tree.iter('testcase'))
        counts['tests'] = len(cases)
        for case in cases:
            for kind in ('failure', 'error', 'skipped'):
                if case.find(kind) is not None:
                    counts[{'failure': 'failures', 'error': 'errors', 'skipped': 'skipped'}[kind]] += 1
                    failed.append({'name': case.get('name'), 'kind': kind,
                                   'message': case.find(kind).get('message', '')})
        # Collection/import failures can be suite-level rather than testcases.
        for suite in tree.iter('testsuite'):
            for error in suite.findall('error'):
                counts['errors'] += 1
                failed.append({'name': suite.get('name', 'collection'), 'kind': 'error',
                               'message': error.get('message', error.text or '')})
    except (OSError, ET.ParseError):
        pass
    verdict = ('FAILED' if rc != 0 or counts['failures'] or counts['errors'] else
               'INCOMPLETE' if not counts['tests'] or counts['skipped'] else 'PASS_SOURCE_ONLY')
    result = {'id': key, 'verdict': verdict, 'returncode': rc, 'counts': counts,
              'tests': tests, 'details': failed, 'seconds': round(time.monotonic() - start, 2)}
    print(f'[{key}] {verdict}: {counts}', flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', required=True, type=Path)
    parser.add_argument('--mode', choices=['quick', 'full'], required=True)
    parser.add_argument('ids', nargs='*')
    args = parser.parse_args()
    spec = json.loads(MANIFEST.read_text())
    items = spec['items']
    wanted = set(args.ids)
    known = {item['id'] for item in items}
    if wanted - known:
        parser.error('Unknown IDs: ' + ', '.join(sorted(wanted - known)))
    selected = [item for item in items if not wanted or item['id'] in wanted]
    groups = [(item['id'], item['source_tests']) for item in selected]
    impacts = spec.get('baseline_impacts', {})
    if args.mode == 'full':
        groups += [(key, paths) for key, paths in spec['baseline_source_regressions'].items()
                   if not wanted or wanted.intersection(impacts.get(key, []))]
    args.results.mkdir(parents=True, exist_ok=True)
    (args.results / 'items.json').write_text(json.dumps(spec, indent=2) + '\n')
    provenance = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for top in ('src', 'csrc', 'scripts', 'test') for p in sorted((ROOT / top).rglob('*'))
                  if p.is_file() and '__pycache__' not in p.parts}
    (args.results / 'source-sha256.json').write_text(json.dumps(provenance, indent=2) + '\n')
    jobs = max(1, min(6, int(os.environ.get('DN2_SOURCE_JOBS', '2'))))
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        tasks = [pool.submit(run_group, key, tests, args.results, 7200) for key, tests in groups]
        for task in concurrent.futures.as_completed(tasks):
            results.append(task.result())
    results.sort(key=lambda result: result['id'])
    for result in results:
        result['affected_ids'] = sorted(set(impacts.get(result['id'], [result['id']])).intersection(
            i['id'] for i in selected))
    (args.results / 'results.json').write_text(json.dumps(results, indent=2) + '\n')
    failed = [r['id'] for r in results if r['verdict'] == 'FAILED']
    incomplete = [r['id'] for r in results if r['verdict'] in ('INCOMPLETE', 'NOT_IMPLEMENTED')]
    failed_ids = sorted({i for result in results if result['verdict'] != 'PASS_SOURCE_ONLY'
                         for i in result['affected_ids']})
    (args.results / 'failed-ids.json').write_text(json.dumps(failed_ids) + '\n')
    status = 'FAILED' if failed else 'INCOMPLETE' if incomplete else 'PASSED (SOURCE CHECKS ONLY)'
    lines = [f'{args.mode.upper()} SOURCE CHECKS: {status}',
             'NO FIRMWARE BUILT OR CLEARED. Firmware gates and on-unit checks are still unrun.',
             f'Baseline: {spec["baseline_commit"]}', '', 'Item implementation status:']
    lines += [f'{i["id"]}: {i["status"]} — {i["summary"]}' for i in selected]
    lines += ['', 'Test outcomes:']
    lines += [f'{r["id"]} [{", ".join(r["affected_ids"])}]: {r["verdict"]} '
              f'({r["seconds"]} seconds); {r["id"]}.log' for r in results]
    lines += ['', 'Affected failing item IDs: ' + (', '.join(failed_ids) or 'none'),
              'Failed groups: ' + (', '.join(failed) or 'none'),
              'Missing/skipped: ' + (', '.join(incomplete) or 'none'),
              'Rerun one item after a fix: bash run_m4_source.command quick BUG-01',
              'After edits, refresh PACKAGE.sha256 with bench-tools/package_manifest.py.',
              'This source runner has no pass-reuse cache. The firmware gate cache is untouched.']
    (args.results / 'SUMMARY.txt').write_text('\n'.join(lines) + '\n')
    return 1 if failed else 2 if incomplete else 0


if __name__ == '__main__':
    raise SystemExit(main())

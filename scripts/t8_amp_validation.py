"""Fail-closed validation of compiled reverb envelope evidence; no emulator import."""
from __future__ import annotations
import hashlib
import math
from pathlib import Path
import re
import struct

SCRIPTS = Path(__file__).resolve().parent
FORCED = [0x3f800000, 1, 0xbf800000]
POINTERS = [0x268538 + 128*k for k in range(10)]
INIT_CORRECTIONS = {'0x1c8ca6':15, '0x1c8cb8':15, '0x1c8dc5':15, '0xb83cf9':16,
                    '0xb83c9c':1, '0xb83ca2':1, '0xb83ca8':1, '0xb83cae':1}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def words(values, count):
    return (isinstance(values, list) and len(values) == count
            and all(type(x) is int and 0 <= x <= 0xffffffff for x in values))


def validate_case(case, target, name):
    triggered = name == 'triggered'
    n = 35 if triggered else 10
    rows = case['rows']
    require(case['ok'] is True and case['run_ok'] is True and case['recipient'] == target
            and type(case['recipient']) is int and case['blocks'] == n and case['halt'] is None
            and type(case['instructions']) is int and case['instructions'] > 0
            and len(rows) == n, 'reverb run missing, halted, or wrong recipient')
    for b, row in enumerate(rows):
        routed = b >= 2 and not (triggered and 27 <= b < 30)
        require(type(row['b']) is int and row['b'] == b and row['routed'] is routed,
                'reverb rows are duplicated, reordered, or have wrong routing')
        for key in ('amp_before', 'amp_in_chain', 'amp_after_chain', 'amp_after_mix'):
            require(words(row[key], 3), 'invalid AMP state evidence')
        for prefix in ('chain', 'effect'):
            raw = row[prefix + '_words']
            require(words(raw, 64), 'missing raw stereo audio')
            values = struct.unpack('<64f', struct.pack('<64I', *raw))
            require(all(math.isfinite(x) for x in values), 'nonfinite raw reverb audio')
            require(row[prefix + '_finite'] is True
                    and row[prefix + '_peak'] == max(map(abs, values)),
                    'audio summary differs from raw stereo words')
    auto = rows[3:6] if triggered else rows[3:]
    facts = {'every block captured': True,
             'every chain and effect sample finite': True,
             'route without FX trig opens the carrier': all(
                 row['amp_in_chain'] == FORCED and row['chain_peak'] > 1e-4 for row in auto)}
    if triggered:
        explicit = rows[6:27]
        facts.update({
            'explicit FX trig retains stock envelope through injection': all(
                row['amp_in_chain'] == row['amp_before'] for row in explicit),
            'explicit FX envelope survives the effects pass': all(
                row['amp_after_mix'] == row['amp_after_chain'] for row in explicit),
            'gate-off reaches silence while route stays connected': all(
                row['chain_peak'] < 0.5 / 32767 for row in rows[15:18]),
            'next FX trig reopens the carrier': max(row['chain_peak'] for row in rows[18:23]) > 1e-4,
            'disconnect and reconnect restores automatic routing': all(
                row['amp_in_chain'] == FORCED and row['chain_peak'] > 1e-4 for row in rows[31:])})
    require(case['checks'] == facts and all(value is True for value in case['checks'].values())
            and all(value is True for value in facts.values()),
            'reverb envelope behavior failed or summary is inconsistent')


def validate_report(report, *, section7_sha256, build_sha256, main_sha256,
                    global_frame_sha256, stock_sha256, scripts=None):
    """Require both SIMD recipients, raw-audio behavior, and exact fixture identities."""
    scripts = Path(scripts) if scripts is not None else SCRIPTS
    try:
        expected = (section7_sha256, build_sha256, main_sha256, global_frame_sha256, stock_sha256)
        require(all(sha(value) for value in expected), 'invalid expected build identity')
        identity = report['build_identity']
        require(report['ok'] is True and report['recipient_voices'] == [0, 1]
                and all(type(t) is int for t in report['recipient_voices'])
                and set(report['targets']) == {'0', '1'}, 'both SIMD recipients are required')
        require(report['section7_sha256'] == section7_sha256
                and identity['compiled_section7']['sha256'] == section7_sha256
                and identity['build_section7_sha256'] == section7_sha256
                and identity['build']['sha256'] == build_sha256
                and identity['main']['sha256'] == identity['build_main_sha256'] == main_sha256
                and identity['stock']['sha256'] == stock_sha256
                and report['global_frame_sha256'] == global_frame_sha256,
                'reverb build/global-frame identity mismatch')
        helper_sha = digest(scripts / 't8_sharc_fixture.py')
        require(report['script_sha256'] == digest(scripts / 'emu_t8_reverb_amp.py')
                and report['fixture_sha256'] == helper_sha
                and report['harness_sha256'] == digest(scripts / 'emu_t8_fx_stress.py'),
                'reverb regression/fixture source mismatch')
        require(sha(report['snapshot_sha256']), 'invalid fresh snapshot identity')
        init = report['native_init']
        require(init['ok'] is True and init['instructions'] == 5019618
                and init['halt'] == 'return without followed call at 0x1c1733'
                and init['accelerated'] is True and 'cached' not in init
                and init['stock_sha256'] == stock_sha256 and init['helper_sha256'] == helper_sha
                and init['snapshot_sha256'] == report['snapshot_sha256'],
                'fresh native initialization missing or mismatched')
        require(init['additive_entries'] == {'0x1c47be':3212, '0x1c48e2':6395, '0x1c4a0c':3212},
                'native initialization coverage mismatch')
        corrections = init['semantic_corrections']
        require(corrections.get('type4b_normal') == 778 and all(
            corrections.get('raw_corrections_' + pc) == count for pc, count in INIT_CORRECTIONS.items()),
            'native initialization corrections missing')
        require(type(init['i7']) is int and 0x2f0000 <= init['i7'] < 0x300000 and init['i7'] % 4 == 0,
                'native caller stack is invalid')
        for target in (0, 1):
            value = report['targets'][str(target)]
            require(value['ok'] is True and set(value['cases']) == {'automatic', 'triggered'},
                    'missing recipient envelope cases')
            for name, case in value['cases'].items():
                validate_case(case, target, name)
        require(report['cases'] == report['targets']['0']['cases'], 'target0 compatibility evidence differs')
        runtime = report['runtime_inputs']
        require(runtime['input_pointers'] == POINTERS and runtime['words_per_block'] == 320
                and runtime['stream'] == 'disconnected zero hardware input', 'native input contract mismatch')
        rows = runtime['runs']
        required = {(f'reverb-recipient-{t}', role) for t in (0, 1) for role in ('automatic', 'triggered')}
        require(len(rows) == 4 and {(r['config'], r['role']) for r in rows} == required,
                'native runtime rows missing or duplicated')
        for row in rows:
            n = 35 if row['role'] == 'triggered' else 10
            require(row['section7_sha256'] == section7_sha256 and row['i7'] == init['i7']
                    and row['blocks'] == row['input_pointer_checks'] == n
                    and row['input_words_refreshed'] == 320*n and row['fixed_stack'] is True,
                    'native input refresh/stack/source evidence failed')
    except (KeyError, TypeError, AttributeError, OSError, struct.error) as error:
        raise ValueError('incomplete reverb AMP evidence: ' + str(error)) from error
    return True

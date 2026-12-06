"""Validate the T8 native-fixture evidence without importing either emulator."""
from __future__ import annotations
import ast
import collections
import hashlib
import json
import math
import struct
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
INIT_CORRECTIONS = {
    '0x1c8ca6': 15, '0x1c8cb8': 15, '0x1c8dc5': 15,
    '0xb83cf9': 16, '0xb83c9c': 1, '0xb83ca2': 1,
    '0xb83ca8': 1, '0xb83cae': 1,
}
POINTERS = [0x268538 + 128*k for k in range(10)]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_opcodes(scripts):
    tree = ast.parse((scripts / 't8_sharc_fixture.py').read_text())
    assignment = next(n for n in tree.body if isinstance(n, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == 'RAW_OPCODES' for t in n.targets))
    return ast.literal_eval(assignment.value)


def report_file(parent, filename, expected_hash):
    require(isinstance(filename, str) and Path(filename).name == filename,
            'fixture artifact must be a local filename')
    path = parent / filename
    require(path.is_file() and path.resolve().parent == parent.resolve(),
            'fixture artifact missing or outside gate output')
    require(digest(path) == expected_hash, 'fixture artifact hash mismatch: ' + filename)
    return path


NATIVE_VECTORS = ((0x800587e0, 1), (0x25b668, -1), (0x800587e0, -248),
                  (0, 0x25b668), (0xfffffff0, 32))


def width_opcode(typ, write, offset, post):
    """Frozen ISA vectors, independently decoded for the transfer-width proof."""
    if typ == '4b':
        return 0x683e003f | (write << 23) | (post << 22) | ((offset & 63) << 11)
    if typ == '3b':
        return 0x483e403f | (write << 15) | (post << 28)
    if typ == '15b':
        return 0x98880000 | (write << 24) | (offset & 127)
    raise ValueError('unexpected transfer-width opcode family')


def validate_width(proof):
    required = {(typ, write, offset, post, nw) for typ in ('4b', '3b', '15b')
                for write in (0, 1) for offset in (-2, 3)
                for post in ((0,) if typ == '15b' else (0, 1)) for nw in (False, True)}
    rows = proof['rows']
    require(proof['ok'] is True and proof['cases'] == len(rows) == 40
            and {(r['type'], r['write'], r['offset'], r['post'], r['nw32']) for r in rows} == required,
            'transfer-width proof coverage incomplete')
    for row in rows:
        typ, write, offset, post, nw = (row[k] for k in ('type', 'write', 'offset', 'post', 'nw32'))
        scale = 8 if typ == '3b' else (4 if nw else 1)
        address = 0x80010000 + (0 if post else offset*scale)
        operation = 'write' if write else 'read'
        operations = [[operation, address, 8 if typ == '3b' else 4]]
        if typ == '15b':
            operations.append([operation, address+4, 4])
        require(type(nw) is bool and int(row['raw'], 0) == width_opcode(typ, write, offset, post)
                and row['memory_operations'] == operations
                and row['index_after'] == 0x80010000 + (offset*scale if post else 0),
                'transfer-width opcode/address/width failure')


def generic_modify_rows():
    """Expected arithmetic and semantic roster of the independent ISA probes."""
    rows = {}
    def add(name, typ, bank, base, delta, *, inplace=False, eligible=True, scale=4, width=''):
        raw = (0x43f17000000 if typ == '7a' else 0x43f173f)
        raw |= (0x4000000000 if typ == '7a' else 0x400000) if bank else 0
        if inplace:
            raw &= ~(0x7000000 if typ == '7a' else 0x700)
        if width == 'nw':
            raw |= 0x8000000000
        elif width == 'sw':
            raw |= 0x800000
        original = (base+delta*scale) & 0xffffffff
        expected = (base+delta*(1 if eligible else scale)) & 0xffffffff
        rows[name] = dict(name=name, type=typ, raw=hex(raw), eligible=eligible,
                          original=hex(original), expected=hex(expected), observed=hex(expected),
                          other_registers_exact=True)
    for typ in ('7a', '7b'):
        for bank in (0, 8):
            for delta in (1, -1, 128, -248, 0x25b668):
                add(f'{typ}-bank{bank}-m{delta}', typ, bank, 0x800587e0, delta)
            add(f'{typ}-inplace-bank{bank}', typ, bank, 0x25b668, 4, inplace=True)
            add(f'{typ}-wrap32-bank{bank}', typ, bank, 0xfffffff0, 32)
            add(f'{typ}-outside-pc-bank{bank}', typ, bank, 0x25b668, 4, eligible=False)
            add(f'{typ}-already-unscaled-bank{bank}', typ, bank, 0x25b668, 4, eligible=False, scale=1)
    for bank in (0, 8):
        for width in ('nw', 'sw'):
            add(f'explicit-{width}-bank{bank}', '7a', bank, 0x25b668, 3,
                eligible=False, scale=4 if width == 'nw' else 2, width=width)
    add('nonzero-L-excluded', '7a', 0, 0x25b668, 4, eligible=False)
    return rows


def validate_modify(proof, scripts, helper_sha, stock7_sha):
    require(proof['schema'] == 1 and proof['stock_section7_sha256'] == stock7_sha,
            'native MODIFY proof has wrong stock identity')
    require(proof['fixture_sha256'] == helper_sha
            and proof['probe_sha256'] == digest(scripts / 't8_sharc_modify_probe.py'),
            'native MODIFY proof source mismatch')
    required_checks = {'native_identity', 'native_arithmetic', 'native_other_registers_exact',
                       'generic_arithmetic', 'generic_other_registers_exact', 'exclusion_guards',
                       'changed_opcodes_rejected', 'clear_exclusions',
                       'zero_delta_not_counted_as_correction', 'context_restored'}
    require(set(proof['checks']) == required_checks and all(v is True for v in proof['checks'].values()),
            'incomplete native MODIFY proof checks')
    require(proof['firmware_changed'] is False and proof['pinned_emulator_changed'] is False,
            'native proof changed firmware or pinned dependency')
    opcodes = source_opcodes(scripts)
    require(proof['native_site_count'] == len(opcodes) == 32 and len(proof['native_cases']) == 160,
            'native MODIFY coverage incomplete')
    observed = collections.Counter()
    vectors = collections.Counter()
    for row in proof['native_cases']:
        pc = int(row['pc'], 0)
        require(pc in opcodes and int(row['raw'], 0) == opcodes[pc], 'native MODIFY opcode mismatch')
        expected = (int(row['base'], 0) + row['delta']) & 0xffffffff
        original = (int(row['base'], 0) + 4*row['delta']) & 0xffffffff
        require(int(row['expected'], 0) == int(row['observed'], 0) == expected
                and int(row['original'], 0) == original and original != expected
                and row['other_registers_exact'] is True, 'native MODIFY arithmetic/parity failure')
        require(row['type'] == ('7a' if opcodes[pc] > 0xffffffff else '7b'), 'native MODIFY family mismatch')
        observed[pc] += 1
        vectors[(pc, int(row['base'], 0), row['delta'])] += 1
    require(observed == collections.Counter({pc: 5 for pc in opcodes}), 'native MODIFY site coverage incomplete')
    require(vectors == collections.Counter({(pc, base, delta): 1 for pc in opcodes for base, delta in NATIVE_VECTORS}),
            'native MODIFY negative/wrap vectors incomplete')
    require(proof['native_negative_controls'] == 160 and proof['generic_negative_controls'] == 28,
            'native MODIFY negative controls missing')
    require(len(proof['generic_cases']) == 41
            and {r['name']: r for r in proof['generic_cases']} == generic_modify_rows(),
            'generic MODIFY arithmetic or semantic coverage incomplete')
    guards = proof['guard_cases']
    required_guards = {typ+'-'+name for typ in ('7a', '7b') for name in (
        'conditional', 'unknown-index', 'unknown-modifier', 'unknown-length',
        'symbolic-index', 'symbolic-modifier', 'symbolic-length',
        'missing-index', 'missing-modifier', 'missing-length', 'unknown-result')} | {'unrelated-form'}
    require(len(guards) == 23 and {r['name'] for r in guards} == required_guards
            and all(r['declined'] is True and r['state_unchanged'] is True for r in guards),
            'unknown/conditional MODIFY exclusions incomplete')
    identities = proof['identity_guards']
    require(len(identities) == 32 and {int(r['pc'], 0) for r in identities} == set(opcodes)
            and all(r['changed_opcode_rejected'] is True and r['state_unchanged'] is True for r in identities),
            'changed native opcodes were not rejected')
    clear = proof['clear_guard_cases']
    require(len(clear) == 5 and {r['name'] for r in clear} == {
        'unknown-M12', 'symbolic-M12', 'missing-M12', 'other-PC', 'private-Y-state'}
        and all(r['only_explicit_write'] is True for r in clear), 'clear exclusions incomplete')
    require(proof['counter_check'] == {'zero_delta_visit_increment': 1, 'zero_delta_correction_increment': 0},
            'native correction accounting mismatch')


def validate_master_summary(audio, *, blocks, active_end):
    """Derive audibility and channel statistics from the proved raw master words.

    A saturated block is allowed only by the native clip's independent proof;
    the complete channel must still contain varying, audible audio. Reported
    statistics cannot stand in for the captured output samples.
    """
    import t8_native_clip
    try:
        proof = t8_native_clip.validate_report(audio['native_clip'],
            master_sha256=audio['sha256'], blocks=blocks, active_end=active_end)
        raw = proof['outputs']
        vals = [struct.unpack('<f', struct.pack('<I', word))[0] for word in raw]
        require(all(math.isfinite(value) for value in vals), 'nonfinite master output')
        expected = dict(words=len(raw), invalid=0, nonzero=sum(value != 0 for value in vals),
                        peak=max(abs(value) for value in vals), sha256=proof['output_sha256'])
        require(all(audio.get(key) == value for key, value in expected.items()),
                'master statistics do not match captured native output')
        channels = []
        for channel in range(2):
            planar = [word for b in range(blocks)
                      for word in raw[64*b+32*channel:64*b+32*(channel+1)]]
            values = [struct.unpack('<f', struct.pack('<I', word))[0] for word in planar]
            mean = sum(values)/len(values)
            ac = math.sqrt(sum((value-mean)**2 for value in values)/len(values))
            active = [raw[64*b+32*channel:64*b+32*(channel+1)] for b in range(2, active_end)]
            channels.append(dict(distinct=len(set(planar)), ac_rms=ac,
                active_blocks_nonconstant=all(len(set(row))>1 for row in active),
                active_blocks=len(active),
                constant_active_blocks=[b+2 for b,row in enumerate(active) if len(set(row))<=1]))
        supplied = audio.get('channels')
        require(isinstance(supplied, list) and len(supplied) == 2,
                'missing master channel statistics')
        for observed, expected_channel in zip(supplied, channels):
            # PyPy uses naive sum; CPython 3.13 uses a compensated float sum.
            # The independently recomputed samples must agree; allow only the
            # resulting tiny RMS accumulation difference in its summary.
            require(isinstance(observed, dict) and set(observed) == set(expected_channel)
                    and all(observed.get(key) == value for key,value in expected_channel.items() if key != 'ac_rms')
                    and math.isclose(observed.get('ac_rms', 0), expected_channel['ac_rms'], rel_tol=1e-12, abs_tol=1e-15),
                    'master channel statistics do not match captured native output')
        require(expected['peak'] > 1e-8 and all(
            channel['distinct'] >= 16 and channel['ac_rms'] > 1e-8 for channel in channels),
            'master output is silent or lacks independent channel variation')
    except (KeyError, TypeError, AttributeError, OverflowError) as error:
        raise ValueError('incomplete native master evidence: ' + str(error)) from error
    return True


def validate_native_fixture(report, report_path, *, stock_sha256, stock_section7_sha256,
                            candidate_section7_sha256, scripts=None):
    scripts = Path(scripts) if scripts is not None else SCRIPTS
    try:
        proof = report['native_fixture']
        helper_sha = digest(scripts / 't8_sharc_fixture.py')
        require(proof['schema'] == 1 and proof['helper_sha256'] == helper_sha
                and proof['stock_section7_sha256'] == stock_section7_sha256,
                'native fixture identity mismatch')
        require(report['fixture_script_sha256'] == digest(scripts / 'emu_t8_fx_stress.py'),
                'stress fixture source mismatch')
        validate_width(report['width_microprobes'])
        init = proof['init']
        require(init['ok'] is True and init['instructions'] == 5019618
                and init['halt'] == 'return without followed call at 0x1c1733'
                and init['accelerated'] is True and 'cached' not in init,
                'fresh native initialization missing')
        require(init['stock_sha256'] == stock_sha256 and init['helper_sha256'] == helper_sha,
                'native initialization source mismatch')
        require(init['additive_entries'] == {'0x1c47be': 3212, '0x1c48e2': 6395, '0x1c4a0c': 3212},
                'native initialization coverage mismatch')
        corrections = init['semantic_corrections']
        require(corrections.get('type4b_normal') == 778 and all(
            corrections.get('raw_corrections_' + pc) == count for pc, count in INIT_CORRECTIONS.items()),
            'native initialization missed required address/width corrections')
        parent = Path(report_path).parent
        report_file(parent, init['snapshot_file'], init['snapshot_sha256'])
        metadata = report_file(parent, init['metadata_file'], init['metadata_sha256'])
        file_fields = {'snapshot_file', 'snapshot_sha256', 'metadata_file', 'metadata_sha256'}
        require(json.loads(metadata.read_text()) == {k: v for k, v in init.items() if k not in file_fields},
                'native initialization metadata differs from report')
        require(isinstance(init['i7'], int) and 0x2f0000 <= init['i7'] < 0x300000 and init['i7'] % 4 == 0,
                'invalid initialized native stack')
        validate_modify(proof['modify_probes'], scripts, helper_sha, stock_section7_sha256)
        validate_native_probes(proof['native_probes'], scripts, helper_sha, stock_section7_sha256, init['snapshot_sha256'])
        validate_byte_gate_probes(proof['byte_gate_probes'], scripts, helper_sha, stock_section7_sha256, init['snapshot_sha256'])
        runtime = proof['runtime']
        require(runtime['input_pointers'] == POINTERS and runtime['words_per_block'] == 320
                and runtime['stream'] == 'disconnected zero hardware input', 'native input contract mismatch')
        expected_runs = {(name, role) for name in report['configs'] for role in ('stock', 'untimed', 'timed')}
        rows = runtime['runs']
        require(len(rows) == len(expected_runs) and {(r['config'], r['role']) for r in rows} == expected_runs,
                'missing or duplicate native runtime evidence')
        for row in rows:
            expected_image = stock_section7_sha256 if row['role'] == 'stock' else candidate_section7_sha256
            require(row['section7_sha256'] == expected_image and row['i7'] == init['i7']
                    and row['blocks'] == report['blocks'] and row['input_pointer_checks'] == report['blocks']
                    and row['input_words_refreshed'] == 320*report['blocks'] and row['fixed_stack'] is True,
                    'runtime input/stack evidence incomplete')
    except (KeyError, TypeError, AttributeError, OSError, StopIteration) as error:
        raise ValueError('incomplete native fixture evidence: ' + str(error)) from error
    return True


def validate_native_probes(proof, scripts, helper_sha, stock7_sha, snapshot_sha=None):
    import struct
    require(proof['schema'] == 1 and proof['stock_section7_sha256'] == stock7_sha
            and proof['fixture_sha256'] == helper_sha
            and proof['probe_sha256'] == digest(scripts / 't8_sharc_native_probe.py')
            and proof['harness_sha256'] == digest(scripts / 'emu_t8_fx_stress.py'),
            'native clear/input proof identity mismatch')
    require(snapshot_sha is not None and proof['snapshot_sha256'] == snapshot_sha,
            'native clear/input proof used another init snapshot')
    required_checks = {'native_clear_all_words', 'native_clear_negative_control',
                       'clear_registers_exact', 'clear_canaries_exact',
                       'clear_scalar_and_nonzero_unchanged', 'native_conversion_exact',
                       'native_pointer_publication', 'null_publication_rejected',
                       'context_restored', 'clear_memory_writes_counted_once', 'native_converter_return'}
    require(set(proof['checks']) == required_checks and all(v is True for v in proof['checks'].values()),
            'native clear/input proof incomplete')
    require(proof['firmware_changed'] is False and proof['pinned_emulator_changed'] is False,
            'native clear/input proof changed firmware or pinned dependency')
    rows = proof['clear_rows']
    require(len(rows) == 3 and {r['mode'] for r in rows} == {'simd', 'scalar', 'nonzero'},
            'native clear controls missing')
    expected_canaries = [(0x3f000000+k) & 0xffffffff for k in list(range(-4, 0))+list(range(1024, 1028))]
    expected = {'simd': (1024, 512, 512, 1024, 784),
                'scalar': (512, 512, 0, 512, 512), 'nonzero': (0, 0, 0, 784, 784)}
    for row in rows:
        require(row['ok'] is True and row['entry_pc'] == '0x1c1f36' and row['pc'] == '0x1c1f99'
                and row['steps'] == 537 and row['registers_equal'] is True
                and row['special_equal'] is True and row['canaries_equal'] is True
                and row['canaries'] == expected_canaries, 'native clear ABI or boundary failure')
        fields = ('zero_words', 'baseline_zero_words', 'missing_companion_writes',
                  'memory_writes', 'baseline_memory_writes')
        require(tuple(row[k] for k in fields) == expected[row['mode']],
                'native clear coverage or memory accounting failure')
    conversion = proof['conversion_rows']
    require(len(conversion) == 5 and {r['pair'] for r in conversion} == set(range(5))
            and proof['distinct_input_samples'] == 320, 'native input conversion coverage incomplete')
    for row in conversion:
        pair = row['pair']
        expected = [struct.unpack('<I', struct.pack('<f', (-1 if channel else 1)
                      * (0x10000000+pair*0x1000000+j*0x10000)/(2**31)))[0]
                    for channel in range(2) for j in range(32)]
        source = 0x2c0678 if pair == 0 else 0x2c18e8+8*(pair-1)
        require(row['ok'] is True and row['entry_pc'] == '0x1c9d00' and row['pc'] == '0x123456'
                and row['steps'] > 0 and row['callee_saved_exact'] is True
                and row['native_frame_restored'] is True and row['source'] == source
                and row['dest'] == 0x268538+256*pair and row['got'] == row['expected'] == expected,
                'native input conversion/return failure')
    require(proof['publication'] == POINTERS and proof['publication_entry_pc'] == '0x1c9f8d'
            and proof['publication_pc'] == '0x1c9fa7' and proof['publication_steps'] > 0,
            'native input pointers were not published')
    controls = proof['null_publication_controls']
    require(len(controls) == 11 and {r['null_index'] for r in controls} == {*range(10), 'all'}
            and all(r['rejected'] is True for r in controls), 'null input-pointer controls incomplete')


BYTE_GATE_OPCODES = {
    0x1c9abd: 0x413e96b00000, 0x1c9ac3: 0x48be96b00000,
    0x1c9ac6: 0x487e96b00000, 0x1c9ac9: 0x417e01300000,
    0x1c9acc: 0x60be81300000, 0x1c9acf: 0x50fe96b00000,
}


def validate_byte_gate_probes(proof, scripts, helper_sha, stock7_sha, snapshot_sha):
    """Prove all sixteen native byte gates, their odd-lane control, and scope."""
    import random
    require(type(proof['schema']) is int and proof['schema'] == 1
            and proof['stock_section7_sha256'] == stock7_sha
            and proof['fixture_sha256'] == helper_sha
            and proof['probe_sha256'] == digest(scripts / 't8_sharc_byte_probe.py')
            and proof['snapshot_sha256'] == snapshot_sha,
            'native byte-gate proof source/image/snapshot mismatch')
    require(proof['firmware_changed'] is False and proof['pinned_emulator_changed'] is False,
            'native byte-gate proof changed firmware or pinned dependency')
    checks = {'all16_gates_exact', 'negative_control_misses_odd_gates',
              'registers_special_index_exact', 'canaries_exact', 'scalar_unchanged',
              'changed_opcodes_rejected'}
    require(set(proof['checks']) == checks and all(v is True for v in proof['checks'].values())
            and proof['scalar_unchanged'] is True, 'native byte-gate checks or scalar exclusion incomplete')
    # Both independently maintained opcode tables must retain these exact six
    # native instructions; a changed source is not permission to accept drift.
    for filename, variable in (('t8_sharc_fixture.py', 'GATE_OPCODES'),
                               ('t8_sharc_byte_probe.py', 'OPCODES')):
        tree = ast.parse((scripts / filename).read_text())
        assignment = next(n for n in tree.body if isinstance(n, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == variable for t in n.targets))
        require(ast.literal_eval(assignment.value) == BYTE_GATE_OPCODES,
                'native byte-gate source opcode table changed')
    require(proof['native_opcodes'] == {hex(pc): hex(raw) for pc, raw in BYTE_GATE_OPCODES.items()},
            'native byte-gate opcode receipt mismatch')
    rejected = proof['changed_opcode_rejections']
    require(len(rejected) == 6 and set(rejected) == set(BYTE_GATE_OPCODES),
            'native byte-gate changed-opcode controls incomplete')
    patterns = [[0]*16, [1]*16] + [[int(i == voice) for i in range(16)] for voice in range(16)]
    rng = random.Random(83423)
    patterns += [[rng.randrange(256) for _ in range(16)] for _ in range(8)]
    rows = proof['rows']
    require(len(rows) == 26, 'native byte-gate pattern coverage incomplete')
    for case, (row, values) in enumerate(zip(rows, patterns)):
        require(type(row['case']) is int and row['case'] == case and row['input'] == values
                and all(type(v) is int for v in row['input']), 'native byte-gate input pattern changed')
        expected = [0xa5]*104
        for offset in (0, 32, 64, 80):
            expected[4+offset:20+offset] = [0]*16
        expected[20:36] = values
        baseline = expected[:]
        for offset in (0, 16, 32, 64, 80):
            for index in range(1, 16, 2):
                baseline[4+offset+index] = values[index] if offset == 0 else 0xa5
        for field, wanted in (('expected_bytes', expected), ('actual_bytes', expected),
                               ('baseline_bytes', baseline)):
            require(row[field] == wanted and all(type(v) is int for v in row[field]),
                    'native byte-gate memory/canary/negative-control failure')
        require(type(row['steps']) is int and row['steps'] == 63
                and type(row['companion_operations']) is int and row['companion_operations'] == 48
                and row['registers_exact_except_loaded_s2'] is True and row['special_exact'] is True
                and type(row['s2']) is int and row['s2'] == values[15],
                'native byte-gate register/step/correction accounting failure')
    return True

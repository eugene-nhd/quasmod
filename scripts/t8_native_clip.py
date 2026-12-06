"""Independent binary32 proof of the unchanged native planar output soft clip.

The two native branches use the same piecewise quadratic, with a rounded result
at every arithmetic instruction. Inputs are observed before native CLIP; this
module never changes audio, registers, memory, or the emulator's clock.
"""
from __future__ import annotations
import hashlib
import math
from pathlib import Path
import struct

INPUT_SITES = ((0x1C30D1, 2), (0x1C30E2, 6))
CONSTANTS = {9: 0xBF5D70A4, 10: 0x3FBF8BAC, 11: 0x408EB852,
             13: 0x3F5D70A4, 14: 0x3F8EB852, 15: 0x3F333333}
CODE_RANGES = ((0x1C30BE, 0x1C3104, '7a08e1db10ecc95f779666c645d93e4839ea9116e034add625de22c6c860e449'),
               (0x1C315B, 0x1C317F, 'be7107d35332aee9fcf810e363011faaaceeac4a88f59e54b2fe25244c63d1da'))
LAYOUT = '32 consecutive left words then 32 consecutive right words per block'


def f32(word):
    if type(word) is not int or not 0 <= word <= 0xFFFFFFFF:
        raise ValueError('native clip requires concrete uint32 words')
    return struct.unpack('<f', struct.pack('<I', word))[0]


def bits(value):
    return struct.unpack('<I', struct.pack('<f', value))[0]


def rounded(value):
    return f32(bits(value))


def digest(words):
    return hashlib.sha256(struct.pack('<%dI' % len(words), *words)).hexdigest()


def transfer(word):
    """Separate scalar recurrence, preserving every native rounding boundary."""
    x = f32(word)
    if not math.isfinite(x):
        raise ValueError('nonfinite input to native clip')
    c = {k: f32(v) for k, v in CONSTANTS.items()}
    x = max(-c[14], min(c[14], x))
    if x >= c[13]:
        y = rounded(rounded(c[11]*x) - rounded(rounded(x+x)*x))
        y = rounded(y-c[10])
    elif x > c[9]:
        y = x
    else:
        y = rounded(rounded(rounded(rounded(x+x)*x)+c[10]) + rounded(c[11]*x))
    return bits(rounded(c[15]*y))


def verify_code(read_span):
    """read_span(start_sw, end_sw) must read the actual executed image."""
    rows = []
    for start, end, expected in CODE_RANGES:
        code = read_span(start, end)
        actual = hashlib.sha256(code).hexdigest()
        if len(code) != 2*(end-start) or actual != expected:
            raise ValueError('native clip instruction identity changed at %#x' % start)
        rows.append({'start_sw': start, 'end_sw': end, 'bytes': len(code), 'sha256': actual})
    return rows


def make_report(inputs, outputs, active_end, native_code, constant_checks):
    """Return a recomputable receipt; retain both raw arrays for gate validation."""
    if not inputs or len(inputs) != len(outputs) or len(inputs) % 64:
        raise ValueError('native clip requires complete paired planar channels')
    blocks = len(inputs)//64
    if type(active_end) is not int or not 2 <= active_end <= blocks:
        raise ValueError('invalid native clip active block range')
    expected_code = [{'start_sw': a, 'end_sw': b, 'bytes': 2*(b-a), 'sha256': h}
                     for a, b, h in CODE_RANGES]
    if native_code != expected_code or constant_checks != len(inputs):
        raise ValueError('missing native instruction or per-sample constant proof')
    for word in outputs:
        if not math.isfinite(f32(word)):
            raise ValueError('nonfinite native master output')
    expected = [transfer(w) for w in inputs]
    differences = sum(a != b for a, b in zip(outputs, expected))
    flats = []
    limit = f32(CONSTANTS[14])
    for block in range(2, active_end):
        for channel in range(2):
            at = 64*block + 32*channel
            actual = outputs[at:at+32]
            if len(set(actual)) > 1:
                continue
            before = [f32(w) for w in inputs[at:at+32]]
            polarity = 1 if all(x >= limit for x in before) else -1 if all(x <= -limit for x in before) else 0
            justified = polarity != 0 and actual == expected[at:at+32]
            flats.append({'block': block, 'channel': channel, 'samples': 32,
                          'input_min': min(before), 'input_max': max(before),
                          'polarity': polarity, 'output_word': actual[0], 'justified': justified})
    return {'schema': 1, 'ok': differences == 0 and all(row['justified'] for row in flats),
            'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'layout': LAYOUT, 'input_sites': [list(x) for x in INPUT_SITES],
            'constants': [[k, v] for k, v in CONSTANTS.items()],
            'native_code': native_code, 'constant_checks': constant_checks,
            'blocks': blocks, 'words': len(inputs), 'active_end': active_end,
            'inputs': list(inputs), 'outputs': list(outputs),
            'input_sha256': digest(inputs), 'expected_sha256': digest(expected),
            'output_sha256': digest(outputs), 'different_words': differences,
            'constant_active_blocks': flats}


def validate_report(report, *, master_sha256, blocks, active_end):
    """Fail closed on missing samples, stale digests, edits, or wrong recurrence."""
    if not isinstance(report, dict):
        raise ValueError('missing native clip receipt')
    try:
        expected = make_report(report['inputs'], report['outputs'], active_end,
                               report['native_code'], report['constant_checks'])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError('invalid native clip receipt') from exc
    if (report != expected or not expected['ok'] or expected['blocks'] != blocks
            or expected['output_sha256'] != master_sha256):
        raise ValueError('native clip receipt does not prove this master output')
    return expected


class Capture:
    def __init__(self, native_code):
        self.native_code = native_code
        self.pending = [[], []]
        self.inputs = []
        self.constant_checks = 0

    def observe(self, state, channel, const_type):
        if channel not in (0, 1) or state.pc_sw != INPUT_SITES[channel][0]:
            raise ValueError('unexpected native clip observation site')
        for reg, wanted in CONSTANTS.items():
            value = state.uregs.get(reg)
            if not isinstance(value, const_type) or value.value != wanted:
                raise ValueError('native clip constant R%d changed or unknown' % reg)
        value = state.uregs.get(INPUT_SITES[channel][1])
        if not isinstance(value, const_type) or not math.isfinite(f32(value.value)):
            raise ValueError('native clip input is unknown or nonfinite')
        self.pending[channel].append(value.value)
        if len(self.pending[channel]) > 32:
            raise ValueError('duplicate native clip samples before master capture')
        self.constant_checks += 1

    def finish_block(self):
        if [len(x) for x in self.pending] != [32, 32]:
            raise ValueError('missing native clip channel or incomplete block')
        self.inputs.extend(self.pending[0] + self.pending[1])
        self.pending = [[], []]

    def report(self, outputs, active_end):
        if any(self.pending):
            raise ValueError('uncaptured native master block')
        return make_report(self.inputs, outputs, active_end, self.native_code, self.constant_checks)

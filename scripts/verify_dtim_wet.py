"""Measure the wet pitch of the actual SHARC Flt+Dly routine at 120 BPM."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from dnfw.cli.files import read_image
from dnfw.firmware.load import load
from dnfw.image import sharc_object
from dnfw.mfx2 import program as effect
from dnfw.perc import machines
from dnfw.perc.dsl import bits, flt
from dnfw.waverider import dsp
from test.test_mnmchain import DTIM_ROW_120, _frame_mem, _put16
import sharc_dn2_fixups as interpreter
import sharc_waverider_render as renderer
import sharc_waverider_voice as guest

RATE = 48000
INPUT_HZ = 400
PERIOD = RATE // INPUT_HZ
INPUT_AMPLITUDE = 0.014
VOICE = 3
# Measured on the v0.648-t2 Flt+Dly object in section 7 (748c594c0919...)
# for the FIRST 32 calls of the fixed fixture below. Guest instructions per
# call can be compared across Mac/Linux. They are not physical DSP cycles.
REFERENCE_GUEST_STEPS = {'steady': 18583, 'longer': 18586, 'shorter': 18588}


def wet_output_address(directory, memory):
    """Validate the assembled object and locate the left wet sample before dry mix."""
    obj = json.loads((directory / 'mfx2.json').read_text())
    source = (directory / 'mfx2.asm').read_bytes()
    assert hashlib.sha256(source).hexdigest() == obj['source_sha256']
    instructions = []
    for line in source.decode().splitlines():
        code = line.partition('//')[0].strip()
        if code and not code.startswith('.') and not code.endswith(':'):
            instructions.append(line)
    offsets = obj['instruction_offsets']
    assert len(instructions) == len(offsets)
    dry_store, = [i for i, line in enumerate(instructions) if "L's dry" in line]
    # The wet word may be loaded before the dry pointer setup. Locate the
    # actual mix rather than assuming a redundant late reload is present.
    mixes = [i for i in range(dry_store + 1, dry_store + 4)
             if instructions[i].strip().startswith('F1 = F0 + F1;')]
    assert len(mixes) == 1, mixes
    mix = mixes[0]
    code = sharc_object.load_bytes(bytes.fromhex(obj['object_parcels_be']))
    for offset in range(0, len(code), 2):
        assert memory.read_sw(dsp.MFX2_SW + offset // 2, 2) == code[offset:offset + 2]
    return dsp.MFX2_SW + offsets[mix] // 2


def sine(sample):
    return INPUT_AMPLITUDE * math.sin(math.tau * sample / PERIOD)


def initialize(layout, start, target):
    controls = {effect.CHAIN_DSND: 96, effect.CHAIN_DFB: 0, effect.CHAIN_PING: 127, 318: 0}
    state = _frame_mem(layout, VOICE, 14, (0, 127, 0, 0, 0, 127, 64, 64),
                       controls, ([0.0] * 32, [0.0] * 32), tempo=14400)
    _put16(state, machines.FRAME + effect.CHAIN_DTIM + 146 * VOICE, target << 8)
    base = layout.state + effect.STATE_STRIDE * VOICE
    distance = (start + 1) * DTIM_ROW_120
    write_head = int(distance) + 1024
    for name, value in [('W', write_head), ('R', 1), ('D', distance)]:
        state.put(base + 4 * effect.MC.S[name], bits(float(value)))
    state.put(base + 4 * effect.MC.S['up'], 1)
    for channel in (0, 1):
        room = layout.bufs + effect.BUF_STRIDE * VOICE + channel * (effect.MC.N + 1) * 4
        for i in range(effect.MC.N + 1):
            age = (write_head - i) % effect.MC.N
            state.put(room + 4 * i, bits(sine(-age)))
    return state


def measured_frequency(signal):
    crossings = np.flatnonzero((signal[:-1] <= 0) & (signal[1:] > 0))
    times = crossings - signal[crossings] / (signal[crossings + 1] - signal[crossings])
    times = times[times > 64]
    return float(RATE * (len(times) - 1) / (times[-1] - times[0])) if len(times) > 1 else None


def render(build, out, direction, object_dir, frames):
    start = 26
    digikit = Path(os.environ['DNFW_DIGIKIT_SHARC'])
    decoder = renderer.Digikit(digikit)
    interpreter.bind(str(digikit / 'tools'))
    section = (build.read_bytes() if build.suffix == '.bin'
               else load(read_image(build)).container.find(7).unpack())
    memory = decoder.ldr.LoadedMemory.from_stream(section)
    mix = wet_output_address(object_dir, memory)
    registers = {'I6': 0x2db000, 'I7': 0x2db000, 'M7': 0xffffffff, 'L7': 0}
    runner = interpreter.sr.Runner(memory, dsp.MFX2_SW, regs=registers, assume_nw32=True,
                                   explicit_memory_model=True, approx_recips=True,
                                   follow_loaded_calls=True, max_call_depth=64)
    offset, ratio = {'steady': (0, 1.0), 'longer': (16, 0.75), 'shorter': (-16, 1.25)}[direction]
    layout = effect.dsp_layout()
    target = start + offset
    for address, value in initialize(layout, start, target).w.items():
        guest.poke(runner.state, address, value)
    wet = []
    fixups = interpreter.Fixups()
    fixups.hooks[mix] = lambda cpu: wet.append(flt(guest.word(cpu.state, layout.mc.C['wl'])))
    lane = effect.LANES + 256 * VOICE
    distance = layout.state + effect.STATE_STRIDE * VOICE + 4 * effect.MC.S['D']
    read_steps, distances, samples, instruction_counts = [], [], [], []
    for block in range(frames):
        runner.state.pc_sw = dsp.MFX2_SW
        wet.clear()
        for i in range(64):
            guest.poke(runner.state, lane + 4 * i, bits(sine(32 * block + i % 32 + 1)))
        result = interpreter.run(runner, 150000, fixups, stop_at=(effect.RETURN,))
        assert result[0] == 'stop', (block, result)
        instruction_counts.append(result[2])
        assert len(wet) == 32, (block, len(wet))
        samples.extend(wet)
        read_steps.append(flt(guest.word(runner.state, layout.mc.C['inc'])))
        distances.append(flt(guest.word(runner.state, distance)))
    reference_peak = REFERENCE_GUEST_STEPS[direction]
    measured_peak = max(instruction_counts[:32])
    if measured_peak > reference_peak:
        raise AssertionError(f'{direction}: {measured_peak} instructions in one block, '
                             f'v0.648-t2 reference ceiling {reference_peak}')
    signal = np.array(samples)
    frequency = measured_frequency(signal)
    assert set(read_steps) == {ratio}
    # Each SHARC invocation advances two of the Monomachine's 16-sample blocks.
    slide = np.diff(distances) / 2
    expected_slide = (1.0 - ratio) * 16
    assert np.allclose(slide, expected_slide, rtol=0, atol=0.01)
    if len(signal) >= 512:
        assert frequency is not None and abs(frequency / INPUT_HZ - ratio) < 0.008, frequency
    out.mkdir(parents=True, exist_ok=True)
    pcm = np.int16(np.clip(signal / effect.LANE_LEVEL, -1.0, 1.0) * 32767)
    with wave.open(str(out / (direction + '.wav')), 'wb') as wav:
        wav.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        wav.writeframes(pcm.astype('<i2').tobytes())
    report = dict(source_section7_sha256=hashlib.sha256(section).hexdigest(),
                  mode='assembled MnM Flt+Dly SHARC effect at 120 BPM, 400 Hz input and seeded sine in ring. '
                       'Captured 32 wet samples per block at actual pre-mix PC.',
                  raw_start=start << 8, raw_target=target << 8, target_hz=INPUT_HZ * ratio,
                  first_32_calls_max_guest_instructions=measured_peak,
                  first_32_calls_reference_ceiling=reference_peak,
                  frames=frames, samples=len(signal), measured_hz=frequency,
                  read_steps=sorted(set(read_steps)), distance_first=distances[0],
                  distance_last=distances[-1],
                  measured_slide_per_16=sorted(set(slide.tolist())),
                  peak=float(np.max(np.abs(signal))))
    (out / (direction + '.json')).write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))


def main():
    if not __debug__:
        raise RuntimeError('DTIM validation requires assertions enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path, help='Candidate .syx or unpacked SHARC section .bin')
    parser.add_argument('out', type=Path, help='Directory for the PCM and JSON measurements')
    parser.add_argument('direction', nargs='?', choices=('steady', 'longer', 'shorter'))
    parser.add_argument('--frames', type=int, default=32,
                        help='Number of 32-frame calls, from 32 to 749, staying inside the glide')
    parser.add_argument('--object-dir', type=Path,
                        default=Path(__file__).resolve().parents[1] / 'csrc/waverider/sharc')
    args = parser.parse_args()
    if not 32 <= args.frames <= 749:
        parser.error('--frames must be between 32 and 749 for this fixture')
    for direction in ([args.direction] if args.direction else ('steady', 'longer', 'shorter')):
        render(args.build, args.out, direction, args.object_dir, args.frames)


if __name__ == '__main__':
    main()

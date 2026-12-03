"""Play a track, turn its physical DTIM encoder and replay its control frames through the shipped DSP."""
import argparse
import hashlib
import json
import math
import os
import struct
from itertools import groupby
from pathlib import Path

import numpy as np

import sharc_waverider_m4 as unpack
import sharc_waverider_m5 as spi
import verify_dtim_wet as wet
from dnfw.mods import platform
from dnfw.perc import program as perc
from dnfw.sampler import machines as sampler
from dnfw.waverider import frame as fr
from emu_coupled import Coupled
from emu_fine_seq import KIT, SEQ_PLAYING, SLOT_TRACK

ROOT = Path(__file__).resolve().parents[1]
# Repeated, signed encoder events while PLAY runs. The opposite turn passes
# the starting position, so both directions of the wet pitch bend are covered.
GESTURE = {0: 3, 18: 3, 36: 3, 55: -10, 72: -16}
BLOCKS = 116


def digest(data):
    return hashlib.sha256(data).hexdigest()


def word(frame, offset):
    return struct.unpack_from('>H', frame, offset)[0]


def acquire(args, layout, kind):
    cpu = Coupled(str(args.build), str(args.snapshot), str(args.stock),
                  png_dir=str(args.json.parent), dsp=False)
    panel, machine = cpu.panel, cpu.machine

    def key(number):
        return divmod(number - 1, 8)

    def tap(number):
        panel.tap(key(number), after=1_000_000)
        assert cpu.periods(3), cpu.halt

    owner = cpu.call(0x4018a97a)[0]
    cpu.call(layout['mfx_filter_commit'], owner + 0xf4, 0, kind, 1, 1)
    sound = cpu.long(KIT) + 52
    assert cpu.read(sound + 0xdf, 1)[0] == kind
    panel.hold(key(16), 1_000_000)
    tap(25)
    panel.let_go(key(16), 1_000_000)
    tap(2)
    tap(3)
    if kind != 12:
        tap(3)
    assert cpu.long(layout['mfx_page_shown']) == int(kind != 12)
    record = 45 if kind == 12 else 44
    slot = cpu.long(0x401f7f94 + 60 * record + 4)
    address = sound + 20 + 2 * slot
    # A pre-existing sound before note-on. All changes afterwards come from
    # panel events. The fine component also distinguishes the stock legacy A
    # record normalization from the original row (18, versus an incorrect 19).
    machine.write(address, struct.pack('>H', (18 << 8) + 100))
    tap(20)
    assert cpu.long(SEQ_PLAYING), 'PLAY did not start the sequencer'
    panel.hold(key(25), 2_000_000)
    voice = None
    for _ in range(14):
        assert cpu.period(ui=6000), cpu.halt
        mask = word(cpu.last_frame, fr.TRIG_NOTE)
        for v in range(16):
            if mask & (1 << v) and cpu.long(SLOT_TRACK + 4 * v) == 0:
                voice, trig = v, mask
    assert voice is not None, 'track-pad note did not reach a voice while playing'
    panel.let_go(key(25), 2_000_000)
    assert cpu.periods(380, ui=6000), cpu.halt
    offset = fr.slot_offset(voice, slot)
    frames = [cpu.last_frame]
    targets = [machine.word(address)]
    assert abs(word(frames[0], offset) - targets[0]) <= 1, (word(frames[0], offset), targets[0])
    for block in range(BLOCKS):
        if block in GESTURE:
            old = machine.word(address)
            delta = GESTURE[block]
            destination = max(0, min(127 << 8, old + (delta << 8)))
            direction = 1 if delta > 0 else -1
            for _ in range(48):
                machine.pc = panel.panelin.encoder(machine.m, panel.profile, 0, direction * 2)
                panel.settle(400_000)
                if direction * (machine.word(address) - destination) >= 0:
                    break
        assert cpu.period(ui=6000), cpu.halt
        assert cpu.long(SEQ_PLAYING), 'sequencer stopped during the gesture'
        assert cpu.long(SLOT_TRACK + 4 * voice) == 0, 'voice owner changed during gesture'
        frames.append(cpu.last_frame)
        targets.append(machine.word(address))
    return frames, targets, offset, voice, trig


def trajectory(frames, targets, offset):
    wire = [word(f, offset) for f in frames]
    moves = [i for i in range(1, len(wire)) if wire[i] != wire[i - 1]]
    errors = []
    for i in moves:
        # The original update is x + (target-x)/4. Allow the adjacent
        # panel read when encoder and control tick run on the same CPU period.
        nearby = [targets[i], targets[i - 1]]
        errors.append(min(abs(wire[i] - (wire[i - 1] + (v - wire[i - 1]) / 4)) for v in nearby))
    # The booted track's phase at capture is unknown. Match one continuous
    # clock against the entire trace, including reversals. A tick can be
    # inaudible at a destination because the transmitted word is quantized.
    def matches_clock(phase):
        for b in range(1, len(wire)):
            phase += 147
            tick = phase >= 640
            if tick:
                phase -= 640
            moved = wire[b] != wire[b - 1]
            if moved and not tick:
                return False
            if tick and not moved and min(abs(wire[b - 1] - targets[t]) for t in (b - 1, b)) > 4:
                return False
        return True

    cadence = len(moves) >= 6 and any(matches_clock(p) for p in range(640))
    return {'wire_sha256': digest(struct.pack(f'>{len(wire)}H', *wire)),
            'panel_words': [[n, x] for n,x in enumerate(targets) if n == 0 or targets[n - 1] != x],
            'wire_changes': [[n, wire[n]] for n in [0, *moves]],
            'quarter_step_max_error': max(errors, default=None),
            'checks': {'both_knob_directions': max(targets) > targets[0] > min(targets),
                       'native_control_interval': cadence,
                       'native_quarter_steps': bool(errors) and max(errors) <= 1.1}}


def target_time(wire, tempo):
    # P:$982-$9A1, original DSP56300: floor the tick multiplier first.
    tick = max(1, ((tempo or 14400) + 2) // 5)
    unit = (((0x800000 // tick) << 5) * (0x791fd0 << 8) >> 31) / 256
    row = min(127, (wire + 128) // 256)
    native = unit * (1 + row)
    return (16368.0 if native >= 16384 else native) * 48000 / 44100


def audio(memory, mix, tables, kind, voice, frames, offset):
    """Run the original section-7 frame decoder and actual effect; use a known, warm delay line."""
    fx = wet.effect
    layout = fx.dsp_layout()
    regs = {'I6': 0x2db000, 'I7': 0x2db000, 'M7': 0xffffffff, 'L7': 0}
    runner = wet.interpreter.sr.Runner(memory, wet.dsp.MFX2_SW, regs=regs, assume_nw32=True,
                                       explicit_memory_model=True, approx_recips=True,
                                       follow_loaded_calls=True, max_call_depth=64)
    state = runner.state

    def put(addr, val):
        wet.guest.poke(state, addr, val)

    def read(addr):
        return wet.flt(wet.guest.word(state, addr))

    # Simulate the completed table transfer with the actual bytes in section 3.
    for i, (val,) in enumerate(struct.iter_unpack('<I', tables)):
        put(wet.dsp.MFX2_TABLES_DDR + 4 * i, val)
    put(layout.ready, sampler.TABLE_MAGIC)
    put(layout.state, kind)
    target0 = target_time(word(frames[0], offset), word(frames[0], 216))
    write_head = int(target0) + 1024
    for field, val in [('W', write_head), ('R', 1.0), ('D', target0)]:
        put(layout.state + 4 * fx.MC.S[field], wet.bits(float(val)))
    put(layout.state + 4 * fx.MC.S['up'], 1)
    for ch in range(2):
        base = layout.bufs + 4 * (fx.MC.N + 1) * ch
        for pos in range(fx.MC.N + 1):
            put(base + 4 * pos, wet.bits(wet.sine(-((write_head - pos) % fx.MC.N))))
    # The sound has one carrier and no voice stealing during this take.
    route = [65535] * 16
    route[voice] = 0
    for v in range(0, 16, 2):
        put(fx.ROUTE16 + 2 * v, route[v] | (route[v + 1] << 16))
    samples, speeds, targets = [], [], []
    fixes = wet.interpreter.Fixups()
    fixes.hooks[mix] = lambda _: samples.append(read(layout.mc.C['wl']))
    # Each distinct DTIM word must go through stock unpacking (particularly
    # type 12, whose A knob is obtained from the legacy normalized voice record).
    records = {}
    lane = fx.LANES + voice * 256
    for b, frame in enumerate(frames):
        raw = spi.swap16(frame)
        fields = tuple(word(frame, fr.slot_offset(voice, idx)) for idx in (71, 72, 73, 74, 67, 68, 66, 69))
        if fields not in records:
            decoder = unpack.unpack_call(runner, raw, i7=0x2da000)
            res = wet.interpreter.run(decoder, 2_000_000, unpack.fixups(), stop_at=(0x1c3044,))
            assert res[0] == 'stop', ('stock unpack', b, res[0])
            rec = perc.RECORDS + perc.RECORD_STRIDE * voice
            records[fields] = [(rec + k, wet.guest.word(decoder.state, rec + k)) for k in fx.R_CELLS]
        for addr, val in records[fields]:
            put(addr, val)
        for i,(val,) in enumerate(struct.iter_unpack('<I', raw)):
            put(wet.machines.FRAME + 4 * i, val)
        for i in range(64):
            put(lane + 4 * i, wet.bits(wet.sine(32 * b + i % 32 + 1)))
        runner.state.pc_sw = wet.dsp.MFX2_SW
        res = wet.interpreter.run(runner, 150000, fixes, stop_at=(fx.RETURN,))
        assert res[0] == 'stop', ('effect', b, res[0])
        assert len(samples) == 32 * (b + 1), ('incomplete wet block', b, len(samples))
        speeds.append(read(layout.mc.C['inc']))
        targets.append(read(layout.mc.C['T']))
    errors = [abs(t - target_time(word(f, offset), word(f, 216))) for t, f in zip(targets, frames)]
    pitch = {}
    for speed, nominal in [(0.75, 300.), (1.25, 500.)]:
        intervals = [list(g) for matched, g in groupby(range(len(speeds)),
                     lambda b: abs(speeds[b] - speed) < 0.0001) if matched]
        segment = max(intervals, key=len, default=[])
        if len(segment) >= 8:
            signal = np.array(samples[32 * segment[0]:32 * (segment[-1] + 1)])
            pitch[str(nominal)] = wet.measured_frequency(signal)
    pitch_matches = all(pitch.get(str(hz)) is not None and abs(pitch[str(hz)] - hz) < 6.
                        for hz in (300., 500.))
    peak = max(map(abs, samples))
    return {
        'wet_pitch_hz': pitch,
        'samples': len(samples),
        'wet_sha256': digest(struct.pack(f'<{len(samples)}f', *samples)),
        'wet_peak': peak,
        'decoded_record_states': len(records),
        'distinct_wire_words': len({word(f, offset) for f in frames}),
        'target_max_error_samples': max(errors),
        'wet_read_speed_range': [min(speeds), max(speeds)],
        'checks': {
            'original_delay_targets': max(errors) < 0.05,
            'wet_signal': all(map(math.isfinite, samples)) and peak > 1e-6,
            'wet_bend_both_ways': min(speeds) < 0.90 and max(speeds) > 1.10,
            'wet_pitch': pitch_matches,
        },
    }


def main():
    if not __debug__:
        raise RuntimeError('verification requires Python assertions')
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('build', 'stock', 'snapshot', 'layout', 'json'):
        p.add_argument('--' + name, type=Path, required=True)
    p.add_argument('--object-dir', type=Path, default=ROOT / 'csrc/waverider/sharc')
    p.add_argument('--kind', type=int, choices=(12, 13, 14))
    args = p.parse_args()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    layout = json.loads(args.layout.read_text())['layout']
    firmware = wet.load(wet.read_image(args.build)).container
    section = firmware.find(7).unpack()
    pack = dict(platform.runtime(firmware.find(3).unpack()))[sampler.TABLE_LOAD]
    magic, size = struct.unpack_from('<II', pack)
    assert magic == sampler.TABLE_MAGIC and 8 + size <= len(pack)
    tables = pack[8 + wet.dsp.EFX_TABLES_OFF:8 + size]
    kit = Path(os.environ['DNFW_DIGIKIT_SHARC'])
    decoder = wet.renderer.Digikit(kit)
    wet.interpreter.bind(str(kit / 'tools'))
    memory = decoder.ldr.LoadedMemory.from_stream(section)
    mix = wet.wet_output_address(args.object_dir, memory)
    report = {'ok': False, 'build_sha256': digest(args.build.read_bytes()), 'cases': []}
    for kind in ([args.kind] if args.kind else (12, 13, 14)):
        case = {'kind': kind, 'ok': False}
        report['cases'].append(case)
        try:
            frames, targets, offset, voice, trig = acquire(args, layout, kind)
            case.update(voice=voice, trig_mask=trig, offset=offset, frames_sha256=digest(b''.join(frames)))
            case['panel'] = trajectory(frames, targets, offset)
            print('captured', kind, case['panel'], flush=True)
            case['dsp'] = audio(memory, mix, tables, kind, voice, frames, offset)
            case['ok'] = all(case['panel']['checks'].values()) and all(case['dsp']['checks'].values())
        except Exception as exc:
            case['error'] = f'{type(exc).__name__}: {exc}'
        print(kind, case.get('error', case.get('dsp')), flush=True)
        args.json.write_text(json.dumps(report,indent=2) + '\n')
    report['ok'] = all(c['ok'] for c in report['cases'])
    args.json.write_text(json.dumps(report,indent=2) + '\n')
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

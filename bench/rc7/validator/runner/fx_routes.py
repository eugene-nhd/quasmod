#!/usr/bin/env python3
"""Exercise the RC7 packed SHARC effect and routing kernels on deterministic audio blocks."""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import sys
import traceback


def require(test, message):
    if not test:
        raise ValueError(message)


POST_EFFECTS = (6, 7, 8, 10, 11, 12, 13, 14)
RING = 9


def cases():
    # One-factorization of K16. Two directions per matching cover all 240 edges
    # without cycles, without masking a failed receiver behind another source.
    ring = list(range(16))
    for turn in range(15):
        pairs = list(zip(ring[:8], reversed(ring[8:])))
        for reverse in (False, True):
            edges = {b: [a] for a, b in pairs} if reverse else {a: [b] for a, b in pairs}
            yield f'points-{turn:02d}-{int(reverse)}', edges, {}, 'points'
        ring = [ring[0], ring[-1], *ring[1:-1]]

    shapes = {
        'disconnected': {},
        'max-fanout': {15: [0, 2, 7, 11, 14]},
        'max-fanin': {s: [0] for s in range(1, 16)},
        'diamond': {9: [2, 14], 2: [5], 14: [5]},
        'serial-16': {s: [s - 1] for s in range(15, 0, -1)},
        'two-components': {0: [2], 2: [6], 8: [9, 10], 9: [11], 10: [11]},
        'dense-dag': {s: list(range(s + 1, min(16, s + 6))) for s in range(15)},
        'over-cap': {15: [0, 2, 4, 6, 8, 10, 12]},
        'broken-checksum': {3: [1]},
        'backwards-order': {3: [1]},
        'cycle': {3: [4], 4: [3]},
    }
    for name, edges in shapes.items():
        yield name, edges, {}, 'topology'

    # Eight paired tracks per frame, for every ordered pair incl. repeats.
    for shift in range(len(POST_EFFECTS)):
        kinds = {v: kind for v, kind in enumerate(POST_EFFECTS)}
        kinds.update({8 + v: POST_EFFECTS[(v + shift) % 8] for v in range(8)})
        yield f'fx-shift-{shift}', {v: [8 + v] for v in range(8)}, kinds, 'effects'
    for end in (0, 8):
        yield f'fx-dry-{end}', {v: [8 + v] for v in range(8)}, {
            end + v: kind for v, kind in enumerate(POST_EFFECTS)}, 'effects'


    for end in (0, 8):
        other = 8 - end
        kinds = {end + v: RING for v in range(8)}
        kinds.update({other + v: effect for v, effect in enumerate(POST_EFFECTS)})
        yield f'fx-ring-{end}', {v: [v + 8] for v in range(8)}, kinds, 'effects'
    yield 'fx-ring-self-bypass', {0: [8], 1: [9], 2: [10]}, {0: RING, 8: RING, 1: RING, 10: RING}, 'effects'


    serial_kinds = dict(enumerate(sorted((*POST_EFFECTS, RING))))
    yield 'serial-all-nine-inserts', {v: [v + 1] for v in range(8)}, serial_kinds, 'mixed-chain'


def expected_case_ids():
    return [name for name, _, _, _ in cases()]


def injector_end(repo, loaded):
    from dnfw.image import sharc_object
    directory = repo / 'csrc/waverider/sharc'
    source = (directory / 'ping.asm').read_bytes()
    obj = json.loads((directory / 'ping.json').read_bytes())
    require(hashlib.sha256(source).hexdigest() == obj['source_sha256'], 'ping source/object mismatch')
    code = sharc_object.load_bytes(bytes.fromhex(obj['object_parcels_be']))
    for i in range(0, len(code), 2):
        require(loaded.read_sw(dsp.PING_SW + i // 2, 2) == code[i:i + 2], 'candidate ping object mismatch')
    instructions = [line for line in source.decode().splitlines()
                    if (part := line.partition('//')[0].strip()) and not part.startswith('.') and not part.endswith(':')]
    offsets = obj['instruction_offsets']
    require(len(instructions) == len(offsets), 'instruction offsets do not match ping')
    stores = [n for n, line in enumerate(instructions) if '// injected: once' in line]
    require(len(stores) == 1, 'unidentified ping injection boundary')
    return dsp.PING_SW + offsets[stores[0] + 1] // 2


def resources(repo, build):
    from dnfw.cli.files import read_image
    from dnfw.firmware.load import load
    from dnfw.mods import platform
    from dnfw.sampler import machines as sampler
    import sharc_waverider_render as renderer
    from verify_dtim_wet import wet_output_address
    fw = load(read_image(build)).container
    section = fw.find(7).unpack()
    kit = Path(os.environ['DNFW_DIGIKIT_SHARC'])
    decoder = renderer.Digikit(kit)
    interpreter.bind(str(kit / 'tools'))
    loaded = decoder.ldr.LoadedMemory.from_stream(section)
    wet_output_address(repo / 'csrc/waverider/sharc', loaded)
    ping_end = injector_end(repo, loaded)
    chunk = dict(platform.runtime(fw.find(3).unpack()))[sampler.TABLE_LOAD]
    magic, size = struct.unpack_from('<II', chunk)
    require(magic == sampler.TABLE_MAGIC and dsp.EFX_TABLES_OFF < size <= len(chunk) - 8, 'invalid table chunk')
    tables = chunk[8 + dsp.EFX_TABLES_OFF:8 + size]
    fixture = Mem()
    for i, (word,) in enumerate(struct.iter_unpack('<I', tables)):
        fixture.put(dsp.MFX2_TABLES_DDR + 4 * i, word)
    fixture.put(layout.ready, magic)
    return loaded, ping_end, fixture


def voice_block(v):
    return 0x2F0000 + 128 * v


def lane(v):
    return fx.LANES + 256 * v


def incoming(v):
    return layout.bufs + fx.BUF_STRIDE * v + fx.INJ_OFF


def read_samples(read, start, length):
    return [read(start + 4 * k) for k in range(length)]


def controls(mem, v, kind):
    from test.test_mnmchain import _put16, _record_cell
    rec = perc.RECORDS + perc.RECORD_STRIDE * v
    _put16(mem, fx.ROUTE16 + 2 * v, v)
    _put16(mem, machines.FRAME + fx.FILTER_WORD + 2 * v, kind)
    _put16(mem, machines.FRAME + 148 + 2 * v, 4)
    for off, val in zip(fx.R_CELLS, (24, 82, 44, 64, 80, 52, 46, 64)):
        mem.put(rec + off, _record_cell(kind, off, val))
    for off, val in [(fx.CHAIN_INP, 0), (fx.CHAIN_DSND, 68), (fx.CHAIN_DFB, 37), (fx.CHAIN_DTIM, 10)]:
        _put16(mem, machines.FRAME + 146 * v + off, val << 8)
    if kind in POST_EFFECTS:
        p = Prog('run', mem=mem)
        p.i[4] = rec
        fx.params(p, layout.ch.C)
        p.i[2] = layout.state + fx.STATE_STRIDE * v
        fx._init(p, layout, kind)
    mem.put(perc.BUFFERS + 4 * v, voice_block(v))
    mem.put(fx.VOICE_BLOCKS + 4 * v, voice_block(v))
    for addr in (fx.GAIN_L, fx.GAIN_R):
        mem.put(addr + fx.GAIN_STRIDE * v, bits(fx.LANE_LEVEL))
    mem.put(fx.TRACKS + fx.TRACK_STRIDE * v + fx.TRACK_VOL, bits(volume(v)))


def volume(v):
    return (0.25, 0.50, 0.75, 1.0)[v % 4]


def signal(track, block, index):
    return f32(0.00045 * (1 + track / 16) * math.sin(0.14 * (index + 32 * block) + 0.31 * track))


def run_case(context, name, edges, kinds, family):
    from test.test_mnmchain import _put16
    from sharc_waverider_m5 import route_words
    loaded, ping_end, common = context
    regs = {'I6': 0x2db000, 'I7': 0x2db000, 'M7': 0xffffffff, 'L7': 0}
    r = interpreter.sr.Runner(loaded, dsp.MFX2_SW, regs=regs, assume_nw32=True,
                              explicit_memory_model=True, approx_recips=True, follow_loaded_calls=True,
                              max_call_depth=64)
    put = lambda a, w: guest.poke(r.state, a, w)
    read = lambda a: guest.word(r.state, a)
    fixes = interpreter.Fixups()
    from dnfw.mfx import program as ringfx
    ring_layout = ringfx.layout()
    ring_on = RING in kinds.values()
    # The original PERC oscillator/filter tables are already resident in section 7.
    # Read them from the immutable image before running either guest kernel.
    mem = Mem()
    if ring_on:
        from dnfw.shft import live as shft
        for addr, size in ((ring_layout.exp2, machines.EXP2_N), (ring_layout.sin, len(shft.table_sin())),
                           (ring_layout.tan, len(machines.table_tan()))):
            for k in range(size):
                cell = addr + 4 * k
                word = read(cell)
                require(word is not None, f'{name}: unreadable table at {cell:#x}')
                mem.put(cell, word)
    mem.w.update(common.w)
    mem.put(perc.SAVE + 0x24, 32)
    for v in range(16):
        controls(mem, v, kinds.get(v, 0))
    _put16(mem, machines.FRAME + 216, 14400)
    mem.put(perc.TRIG_WORD, 0xFFFF0000)
    invalid = name in ('broken-checksum', 'backwards-order')
    order = list(range(16)) if name in ('cycle', 'backwards-order') else None
    words = route_words(edges, order=order)
    if name == 'broken-checksum':
        words[-1] ^= 1
    for i, w in enumerate(words):
        mem.put(layout.routes + 4 * i, w)
    effective = {} if invalid else {a: sorted(ds)[:fx.MAX_OUT] for a, ds in edges.items()}
    if name == 'cycle':
        # The DSP only admits forward edges in the supplied order. It keeps
        # the legal arm while discarding the return arm of a malformed cycle.
        effective = {3: [4]}
    dests = {d for ds in effective.values() for d in ds}
    for a, w in mem.w.items():
        put(a, w)

    def write_both(a, w):
        put(a, w)
        mem.put(a, w)

    def invoke(entry, end):
        r.state.pc_sw = entry
        result = interpreter.run(r, 2_000_000, fixes, stop_at=(end,))
        require(result[0] == 'stop', f'{name}: SHARC did not reach {end:#x}: {result}')

    def check_words(start, length, description):
        want = read_samples(mem.get, start, length)
        got = read_samples(read, start, length)
        if got != want:
            index = next(i for i, (a, b) in enumerate(zip(got, want)) if a != b)
            raise ValueError(f'{name}: {description} word {index}, got {got[index]}, expected {want[index]}')

    # First exercise every track with independent source audio on topology cases.
    # For effect chains, isolate receivers so the second pass must play routed sound.
    sources = set(range(16)) if family != 'effects' else set(edges)
    peaks = {}
    blocks = {'serial-16': 16, 'diamond': 3, 'two-components': 3}.get(name, 2)
    if name == 'serial-16':
        sources = {15}
    if family == 'mixed-chain':
        sources = {0}
        blocks = 9
    for block in range(blocks):
        if block == 0 and not ring_on:
            for v in range(16):
                for k in range(64):
                    value = signal(v, 0, k % 32) * (1.0 if k < 32 else 0.64) if v in sources else 0.0
                    write_both(lane(v) + 4 * k, bits(value))
        else:
            # The guest injector runs before the stock voice chain. Read the guest's
            # own mono output to supply its scatter; give the reference model its own.
            for v in range(16):
                for k in range(32):
                    fresh = signal(v, 0, k) if block == 0 and v in sources else 0.0
                    write_both(voice_block(v) + 4 * k, bits(fresh))
            if ring_on:
                ringfx.run_frame(ring_layout, mem)
                invoke(dsp.PING_SW, 0x1c944c)
                for v, kind in kinds.items():
                    if kind == RING:
                        phase = read(ring_layout.state + ringfx.STATE_STRIDE * v + 4 * ringfx.S['osc'])
                        require(0.0 < flt(phase) < 1.0, f'{name}: ring oscillator on track {v} did not advance')
            else:
                fx.run_inject(layout, mem)
                invoke(dsp.PING_SW, ping_end)
            require(read(layout.X['injm']) == 0 and read(layout.X['ninj']) == block * len(dests),
                    f'{name}: incomplete or duplicated pre-chain injection')
            for v in range(16):
                check_words(voice_block(v), 32, f'injected voice {v}')
                gain = volume(v) * fx.CHAIN_GAIN
                for k in range(32):
                    a = voice_block(v) + 4 * k
                    left = bits(f32(flt(read(a)) * gain) * f32(fx.LANE_LEVEL))
                    want = bits(f32(flt(mem.get(a)) * gain) * f32(fx.LANE_LEVEL))
                    for off in (0, 128):
                        put(lane(v) + off + 4 * k, left)
                        mem.put(lane(v) + off + 4 * k, want)
            if block:
                write_both(perc.TRIG_WORD, 0)

        fx.run_frame(layout, mem)
        invoke(dsp.MFX2_SW, fx.RETURN)
        for key, value in [('nrt', (block + 1) * sum(map(len, effective.values()))),
                           ('nfx', (block + 1) * sum(k in POST_EFFECTS for k in kinds.values())),
                           ('injm', sum(1 << d for d in dests)), ('nblown', 0)]:
            require(read(layout.X[key]) == value, f'{name}: block {block}, {key}={read(layout.X[key])}, expected {value}')
        for v in range(16):
            check_words(lane(v), 64, f'block {block} track {v} stereo')
            if v in dests:
                check_words(incoming(v), 32, f'block {block} track {v} route')
                if not kinds and block == 0:
                    # Independent dry-route oracle. A hop sums both stereo lanes,
                    # compensates for each receiver's own volume and chain gain,
                    # then adds every legal source into that receiver's mono buffer.
                    senders = [s for s, ds in effective.items() if v in ds and s in sources]
                    for k, raw in enumerate(read_samples(read, incoming(v), 32)):
                        stereo = [signal(s, 0, k) * 1.64 for s in senders]
                        expected = sum(stereo) * 0.5 / (fx.LANE_LEVEL * fx.CHAIN_GAIN * volume(v))
                        require(math.isclose(flt(raw), expected, abs_tol=3e-7, rel_tol=2e-5),
                                f'{name}: wrong dry routing gain, block {block} track {v} sample {k}')
                if block == 0 and any(s in sources and v in ds for s, ds in effective.items()):
                    require(any(flt(x) != 0.0 for x in read_samples(read, incoming(v), 32)),
                            f'{name}: silent route into {v}')
            samples = [flt(x) for x in read_samples(read, lane(v), 64)]
            require(all(math.isfinite(x) and abs(x) < 1 for x in samples), f'{name}: unsafe output {v}')
            peak = max(map(abs, samples))
            if v in effective:
                require(peak == 0, f'{name}: routed track {v} leaks to master')
            elif family == 'effects' and block == 1 and v in dests:
                require(peak > 1e-12, f'{name}: silent effect target {v}')
            elif family != 'effects' and block == 0 and v in sources:
                require(peak > 0, f'{name}: disconnected track {v} muted')
            peaks[v] = peak
    if family == 'mixed-chain':
        require(peaks[8] > 1e-15, f'{name}: final track silent after nine insert effects')
    if name == 'serial-16':
        require(peaks[0] > 0.0001, f'{name}: impulse failed to traverse 15 hops')
    return {'blocks': blocks, 'peak': max(peaks.values()), 'edges': sum(map(len, effective.values())),
            'pairs': [[kinds.get(s, 0), kinds.get(d, 0)] for s, ds in edges.items() for d in ds]
                     if family == 'effects' else []}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for field in ('repo', 'build', 'report'):
        p.add_argument('--' + field, type=Path, required=True)
    args = p.parse_args()
    repo = args.repo.resolve()
    sys.path[:0] = [str(repo / 'src'), str(repo / 'scripts'), str(repo)]
    from dnfw.mfx2 import program as fx_mod
    from dnfw.perc import machines as machine_mod, program as perc_mod
    from dnfw.perc import dsl
    from dnfw.waverider import dsp as dsp_mod
    import sharc_dn2_fixups, sharc_waverider_voice
    global fx, machines, perc, dsp, Mem, Prog, flt, bits, f32, interpreter, guest, layout
    fx, machines, perc, dsp = fx_mod, machine_mod, perc_mod, dsp_mod
    Mem, Prog, flt, bits, f32 = dsl.Mem, dsl.Prog, dsl.flt, dsl.bits, dsl.f32
    interpreter, guest, layout = sharc_dn2_fixups, sharc_waverider_voice, fx.dsp_layout()
    require(__debug__, 'validation requires assertions enabled')
    require(tuple(fx.OURS) == POST_EFFECTS, 'firmware effect inventory has changed')
    report = {'schema': 1, 'suite': 'matrix-fx-routing', 'ok': False,
              'firmware_sha256': hashlib.sha256(args.build.read_bytes()).hexdigest(),
              'run_id': os.environ.get('RUN_ID', 'local'), 'cases': {},
              'bounds': {'tracks': 16, 'routing_edges': 240, 'max_outputs_per_track': fx.MAX_OUT,
                         'ordered_effect_pairs': 81, 'effect_bypass_pairs': 18,
                         'topology_probes': 11, 'channels': 2, 'frames_per_block': 32,
                         'scope': 'Packed pre-chain Ring Mod, post-chain insert effects and pre-chain router; '
                                  'deterministic warm fixtures and modeled stock scatter. Representative DAGs, '
                                  'not every graph or continuously valued knob setting.'}}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    def save():
        tmp = args.report.with_suffix('.tmp')
        tmp.write_text(json.dumps(report, indent=2) + '\n')
        tmp.replace(args.report)
    save()
    plan = list(cases())
    points = Counter((s, d) for _, edges, _, family in plan if family == 'points'
                     for s, ds in edges.items() for d in ds)
    require(len(points) == 240 and set(points.values()) == {1}, 'incomplete point-to-point coverage')
    pairs = Counter((kinds.get(s, 0), kinds.get(d, 0)) for _, edges, kinds, family in plan
                    if family == 'effects' for s, ds in edges.items() for d in ds)
    require(set(pairs) == {(a, b) for a in (*POST_EFFECTS, RING, 0) for b in (*POST_EFFECTS, RING, 0) if a or b}
            and set(pairs.values()) == {1}, 'incomplete effect coverage')
    ctx = resources(repo, args.build)
    for name, edges, kinds, family in plan:
        row = dict(name=name, family=family, ok=False)
        try:
            row.update(run_case(ctx, name, edges, kinds, family))
            row['ok'] = True
        except (Exception, SystemExit):
            row['error'] = traceback.format_exc()
        print(f"{name}: {'PASS' if row['ok'] else row['error']}", flush=True)
        report['cases'][name] = row
        save()
    report.update(ok=all(r['ok'] for r in report['cases'].values()), directed_track_edges=len(points),
                  ordered_effect_pairs=81, additional_effect_bypass_pairs=18,
                  topology_scenarios=sum(c[-1] == 'topology' for c in plan))
    save()
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

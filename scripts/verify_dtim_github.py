"""0.648-t10: the Monomachine delay (DTIM) on a candidate image, sample for sample against GitHub v0.648.

The owner (2026-12-07): "NEVER TOUCH DTIM or ALTER HOW IT SOUNDS" and "It used to be good with what's
on the GitHub build." This renders the candidate's own assembled effects routine (MFX2, from section 7
of the image) through the SHARC interpreter, for every scenario the reference names, and compares
every output word (a hash of all blocks), the whole delay ring and every delay state word with the
reference recorded from the published GitHub v0.648 image (test/v0648_reference/dtim_github_v0648.json).

Every scenario starts the effect fresh, as a newly chosen FLTR does, feeds the same deterministic
stereo input and applies the same parameter schedule: static DTIM rows and fine words, slow sweeps
both ways, lock jumps, the long-delay boundary, DFB, DSND, D CUT (its 0..127 low-pass/neutral half,
as GitHub had it) with resonance, INP, tempo, noise and bursts, the filter page, Flt+Dly v1 (type
13, PING on and off), MnM Delay (type 12) and long rows at 300 BPM.

usage: verify_dtim_github.py --build IMAGE.syx --json OUT.json [--reference REF.json] [--jobs N]
exit 0 only when every named scenario matches in output, ring and state.
"""
import argparse
import hashlib
import json
import math
import multiprocessing
import os
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT), str(ROOT / 'scripts')]
try:
    import pytest  # noqa: F401
except ImportError:                              # a bench venv without pytest: the helpers only need decorators
    import types

    class _Deco:
        def __getattr__(self, _):
            return self

        def __call__(self, *args, **kwargs):
            return args[0] if len(args) == 1 and callable(args[0]) and not kwargs else self
    sys.modules['pytest'] = _Deco()

from dnfw.cli.files import read_image                      # noqa: E402
from dnfw.firmware.load import load                        # noqa: E402
from dnfw.mfx2 import program as effect                    # noqa: E402
from dnfw.mfx2 import mnmchain as MC                       # noqa: E402
from dnfw.perc import machines                             # noqa: E402
from dnfw.perc.dsl import bits                             # noqa: E402
from dnfw.waverider import dsp                             # noqa: E402
from test.test_mnmchain import _frame_mem, _put16           # noqa: E402

REFERENCE = ROOT / 'test/v0648_reference/dtim_github_v0648.json'
VOICE = 3
FW = machines.FRAME + 146 * VOICE


def noise(seed):
    x = seed & 0xFFFFFFFF or 1
    while True:                                  # xorshift32, deterministic on any host
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        yield (x / 4294967296.0) * 2.0 - 1.0


def source(kind, block, i, ch, rng):
    n = 32 * block + i
    if kind == 'tone':                           # a decaying pluck every 3,000 samples, plus a low sine
        t = n % 3000
        return 0.012 * math.exp(-t / 400.0) * math.sin(0.09 * t + ch) + 0.004 * math.sin(n * 0.011)
    if kind == 'noise':
        return 0.010 * next(rng)
    if kind == 'burst':                          # 64 samples of noise, then silence: the echoes alone
        return 0.012 * next(rng) if n < 64 else 0.0
    raise ValueError(kind)


# Flt+Dly v2 (type 14) words: DTIM 308, DFB 326, DSND 322, D CUT 324 (0..127, GitHub's range),
# DRES 318, INP 320. Values are raw 16-bit words (row << 8 | fine).
def W(**k):
    m = {'dtim': 308, 'dfb': 326, 'dsnd': 322, 'dcut': 324, 'dres': 318, 'inp': 320, 'ping': 324}
    return {m[name]: value for name, value in k.items()}


def r(v):                                        # a dial value 0..127 as a frame word
    return v << 8


SCEN = []


def add(name, ftype, blocks, start, sched=(), cells=(0, 127, 0, 0, 0, 127, 64, 64), sig='tone', tempo=14400):
    SCEN.append(dict(name=name, ftype=ftype, blocks=blocks, start=start, sched=list(sched),
                     cells=list(cells), sig=sig, tempo=tempo))


base = dict(dsnd=r(96), dfb=r(48), dcut=r(127), dres=r(0), inp=r(0))
for row in (0, 1, 2, 3, 5, 7, 8, 12, 15, 16, 24, 31, 32, 47, 63, 64, 80, 95, 111, 126, 127):
    add(f'v2-dtim{row}', 14, 600, W(**{**base, 'dtim': r(row)}))
for raw in (0x0180, 0x0340, 0x07C0, 0x1080, 0x3F7F, 0x7EFF):
    add(f'v2-dtimraw{raw:04x}', 14, 600, W(**{**base, 'dtim': raw}))
up = [(b, 308, r(min(127, b // 6))) for b in range(0, 800, 6)]
add('v2-sweep-up', 14, 800, W(**{**base, 'dtim': r(0)}), up)
down = [(b, 308, r(max(0, 127 - b // 6))) for b in range(0, 800, 6)]
add('v2-sweep-down', 14, 800, W(**{**base, 'dtim': r(127)}), down)
fine = [(b, 308, 0x0800 + 37 * b) for b in range(0, 600, 3)]
add('v2-fine-sweep', 14, 600, W(**{**base, 'dtim': 0x0800}), fine)
jumps = [(b, 308, r(v)) for b, v in ((40, 3), (80, 90), (120, 7), (160, 127), (200, 1), (240, 64), (300, 0), (360, 111))]
add('v2-lock-jumps', 14, 420, W(**{**base, 'dtim': r(16)}), jumps)
cross = [(b, 308, r(v)) for b, v in ((60, 63), (120, 64), (180, 63), (240, 65), (300, 62))]
add('v2-long-boundary', 14, 360, W(**{**base, 'dtim': r(62)}), cross)
for fb in (0, 32, 64, 100, 127):
    add(f'v2-dfb{fb}', 14, 500, W(**{**base, 'dtim': r(7), 'dfb': r(fb)}))
for snd in (0, 32, 64, 96, 127):
    add(f'v2-dsnd{snd}', 14, 400, W(**{**base, 'dtim': r(5), 'dsnd': r(snd)}))
for cut in (0, 20, 50, 80, 110, 126, 127):
    for res in (0, 100):
        add(f'v2-dcut{cut}-res{res}', 14, 400, W(**{**base, 'dtim': r(3), 'dfb': r(90), 'dcut': r(cut), 'dres': r(res)}))
for inp in (64, 127):
    add(f'v2-inp{inp}', 14, 300, W(**{**base, 'dtim': r(5), 'inp': r(inp)}))
for tempo in (90 * 120, 133 * 120, 174 * 120):
    add(f'v2-tempo{tempo // 120}', 14, 400, W(**{**base, 'dtim': r(15)}), tempo=tempo)
cutmove = [(b, 324, r(int(63 + 63 * math.sin(b / 20)))) for b in range(0, 400, 2)]
add('v2-dcut-moving', 14, 400, W(**{**base, 'dtim': r(4), 'dfb': r(100)}), cutmove)
fbmove = [(b, 326, r(b % 128)) for b in range(0, 512, 4)]
add('v2-dfb-moving', 14, 512, W(**{**base, 'dtim': r(9)}), fbmove)
add('v2-noise-dtim0', 14, 400, W(**{**base, 'dtim': r(0), 'dfb': r(110)}), sig='noise')
add('v2-burst-dtim2', 14, 600, W(**{**base, 'dtim': r(2), 'dfb': r(115)}), sig='burst')
add('v2-filtpage', 14, 400, W(**{**base, 'dtim': r(6)}), cells=(40, 90, 20, 70, 10, 100, 30, 90))
for ping in (0, 127):
    for snd in (0, 64, 127):
        add(f'v1-ping{ping}-dsnd{snd}', 13, 400, W(dtim=r(6), dfb=r(70), dsnd=r(snd), ping=r(ping)))
add('v1-sweep', 13, 600, W(dtim=r(0), dfb=r(60), dsnd=r(64), ping=r(127)), up[:100])
for row in (0, 8, 64, 127):
    add(f'mdly-dtim{row}', 12, 400, W(dtim=r(row), dfb=r(60), dsnd=r(80)))
for row in (48, 64, 80, 95, 111, 127):
    add(f'v2-fast-dtim{row}', 14, 1300, W(**{**base, 'dtim': r(row), 'dfb': r(90)}), tempo=36000)
for row in (64, 127):
    add(f'v1-fast-dtim{row}', 13, 1300, W(dtim=r(row), dfb=r(90), dsnd=r(64), ping=r(127)), tempo=36000)
    add(f'mdly-fast-dtim{row}', 12, 1300, W(dtim=r(row), dfb=r(90), dsnd=r(80)), tempo=36000)
BY_NAME = {sc['name']: sc for sc in SCEN}


def section7(build):
    return load(read_image(build)).container.find(7).unpack()


_W = {}


def _worker_init(build):
    import sharc_dn2_fixups as interpreter                 # noqa: PLC0415
    import sharc_waverider_render as renderer              # noqa: PLC0415
    import sharc_waverider_voice as guest                  # noqa: PLC0415
    digikit = Path(os.environ['DNFW_DIGIKIT_SHARC'])
    decoder = renderer.Digikit(digikit)
    interpreter.bind(str(digikit / 'tools'))
    _W.update(interpreter=interpreter, guest=guest, decoder=decoder, sec=section7(Path(build)),
              layout=effect.dsp_layout())


def render(name):
    interpreter, guest, decoder = _W['interpreter'], _W['guest'], _W['decoder']
    layout, sec = _W['layout'], _W['sec']
    fixups = interpreter.Fixups()                # each scenario its own: no order between workers matters
    sc = BY_NAME[name]
    lane = effect.LANES + 256 * VOICE
    st0 = layout.state + effect.STATE_STRIDE * VOICE
    room = layout.bufs + effect.BUF_STRIDE * VOICE
    t0 = time.time()
    memory = decoder.ldr.LoadedMemory.from_stream(sec)
    regs = {'I6': 0x2db000, 'I7': 0x2db000, 'M7': 0xffffffff, 'L7': 0}
    runner = interpreter.sr.Runner(memory, dsp.MFX2_SW, regs=regs, assume_nw32=True,
                                   explicit_memory_model=True, approx_recips=True,
                                   follow_loaded_calls=True, max_call_depth=64)
    words = {k: 0 for k in sc['start']}
    mem = _frame_mem(layout, VOICE, sc['ftype'], tuple(sc['cells']), words,
                     ([0.0] * 32, [0.0] * 32), tempo=sc['tempo'])
    for off, raw in sc['start'].items():
        _put16(mem, FW + int(off), raw)
    for address, value in mem.w.items():
        guest.poke(runner.state, address, value)
    sched = {}
    for b, off, raw in sc['sched']:
        sched.setdefault(b, []).append((off, raw))
    rng = noise(0x5EED + len(sc['name']))
    h_all = hashlib.sha256()
    block_hashes = []
    steps = []
    for b in range(sc['blocks']):
        for off, raw in sched.get(b, ()):
            w = guest.word(runner.state, (FW + off) & ~3)
            sh = 16 if (FW + off) & 2 else 0
            guest.poke(runner.state, (FW + off) & ~3, (w & ~(0xFFFF << sh)) | ((raw & 0xFFFF) << sh))
        for ch in (0, 1):
            for i in range(32):
                guest.poke(runner.state, lane + 128 * ch + 4 * i, bits(source(sc['sig'], b, i, ch, rng)))
        runner.state.pc_sw = dsp.MFX2_SW
        res = interpreter.run(runner, 400000, fixups, stop_at=(effect.RETURN,))
        if res[0] != 'stop':
            return name, {'ok': False, 'error': f'block {b}: {res[0]}'}
        steps.append(res[2])
        out = [guest.word(runner.state, lane + 4 * k) for k in range(64)]
        if any(w is None for w in out):
            return name, {'ok': False, 'error': f'block {b}: unset output word'}
        raw = struct.pack('<64I', *out)
        h_all.update(raw)
        block_hashes.append(hashlib.sha256(raw).hexdigest()[:12])
    ring = hashlib.sha256()
    for i in range(2 * (MC.N + 1)):
        w = guest.word(runner.state, room + 4 * i)
        ring.update(struct.pack('<I', w if w is not None else 0xDEADBEEF))
    state = {k: guest.word(runner.state, st0 + 4 * v) for k, v in MC.S.items()}
    return name, {'blocks': sc['blocks'], 'out_sha256': h_all.hexdigest(), 'block_hashes': block_hashes,
                  'ring_sha256': ring.hexdigest(), 'state': state, 'max_guest_instructions': max(steps),
                  'seconds': round(time.time() - t0, 1)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--build', type=Path, required=True)
    ap.add_argument('--json', type=Path, required=True)
    ap.add_argument('--reference', type=Path, default=REFERENCE)
    ap.add_argument('--jobs', type=int, default=3)
    a = ap.parse_args(argv)
    ref_bytes = a.reference.read_bytes()
    ref = json.loads(ref_bytes)
    names = sorted(ref['scenarios'])
    unknown = [n for n in names if n not in BY_NAME]
    sec = section7(a.build)
    report = {'ok': False, 'build_sha256': hashlib.sha256(a.build.read_bytes()).hexdigest(),
              'section7_sha256': hashlib.sha256(sec).hexdigest(),
              'reference_sha256': hashlib.sha256(ref_bytes).hexdigest(),
              'reference_source': ref.get('source'), 'cases': {}}
    if unknown or not names:
        report['error'] = f'reference names unknown scenarios: {unknown}' if unknown else 'empty reference'
        a.json.write_text(json.dumps(report, indent=1) + '\n')
        print('FAIL', report['error'], flush=True)
        return 1
    # Schedule the 1,300-block cases first. A fresh Fixups per scenario
    # keeps the rendered audio and the reference comparisons independent.
    names.sort(key=lambda name: -BY_NAME[name]['blocks'])
    ctx = multiprocessing.get_context('fork')
    with ctx.Pool(max(1, a.jobs), initializer=_worker_init, initargs=(str(a.build),)) as pool:
        for name, got in pool.imap_unordered(render, names):
            want = ref['scenarios'][name]
            if 'error' in got:
                case = {'ok': False, 'error': got['error']}
            else:
                checks = {'blocks': got['blocks'] == want['blocks'],
                          'output': got['out_sha256'] == want['out_sha256'],
                          'ring': got['ring_sha256'] == want['ring_sha256'],
                          'state': got['state'] == want['state']}
                first = next((i for i, (p, q) in enumerate(zip(want.get('block_hashes', []), got['block_hashes']))
                              if p != q), None)
                case = {'ok': all(checks.values()), 'checks': checks, 'first_different_block': first,
                        'max_guest_instructions': got['max_guest_instructions'], 'seconds': got['seconds']}
            report['cases'][name] = case
            print(f"{name:24s} {'IDENTICAL' if case['ok'] else 'DIFFERENT'} "
                  f"{case.get('checks', case.get('error'))}", flush=True)
            a.json.write_text(json.dumps(report, indent=1) + '\n')
    report['ok'] = (set(report['cases']) == set(names)
                    and all(c['ok'] for c in report['cases'].values()))
    a.json.write_text(json.dumps(report, indent=1) + '\n')
    bad = [n for n, c in report['cases'].items() if not c['ok']]
    print(('PASS' if report['ok'] else 'FAIL') + f": {len(names) - len(bad)}/{len(names)} scenarios "
          f"sample-identical to GitHub v0.648" + (f"; differ: {' '.join(bad[:12])}" if bad else ''), flush=True)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

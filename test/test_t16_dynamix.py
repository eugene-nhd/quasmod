"""0.648-t16: FX-DYNAMIX, the Monomachine's compressor (dnfw.mfx2.dynamix; owner, 2026-12-09: "FX-DYNAMIX --
Compressor/limiter/expander (Most Important one)").

The SHARC runner holds the assembled code to the DSL's run, bit for bit (its mfx2 step). What it cannot say on its
own: that the DSL's run is the Monomachine's DYNAMIX. research/mnmfx/dynamix_ref.py is a bit-exact model of the
Monomachine OS 1.32B DSP code (render P:$1477E6), held word for word to that code running in an emulator on the 180
cases of test/data/t16/dynamix_cases.json (the gate's T16 step re-checks it where the records are). Here:

- the DSL at 44.1 kHz against that model on a spread of the 180 cases (all 180 in the gate), each at its floor;
- the gain computer (stages 3 and 4) the chip's at any level: the same 1/2048 octave, so the same target;
- the 48 kHz build's time constants the 44.1 kHz ones in seconds;
- every corner of the knobs at 48 kHz, with inputs far past full scale and a NaN block: finite and bounded, and the
  state too; a garbage state (NaN, infinities, out of range) held at the next block;
- the machine's defaults (its record) pass the sound at the Monomachine's own -0.003 dB;
- the tables in the build and their magic word; the exp polynomial against the ROM's table;
- what an MnM block costs.
The tables are read from the owner's Monomachine OS (dnfw.mnm.rom), never stored.
"""
from __future__ import annotations

import json
import math
import pathlib
import random
import struct
import sys

import pytest

from dnfw.mfx2 import dynamix as DX
from dnfw.mfx2 import program as P2
from dnfw.perc.dsl import Mem, Prog, bits, f32, flt

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "mnmfx"))
CASES = {c["name"]: c for c in json.loads((ROOT / "test/data/t16/dynamix_cases.json").read_text())}
SCR, TAB, STATE, TB = 0x100000, 0x110000, 0x102000, 0x300000

# each case's floor, dB of the model's output over the difference: 94 dB, or where a case measures under 97 dB
# (24 of the 180; the median is 110 dB), what it measures less 3, rounded down (scripts/t16_dynamix_ref.py, all 180,
# 2026-12-09). Those 24 part from the chip in one of two ways, both kept on purpose (cost; see the module):
# - the chip's 24-bit words at a low level: it scales its input by 4 (INP/128)^2 into 24-bit words (at INP 1 its dry
#   keeps 11 bits) and its wet into 24-bit words again before the make-up; ours keeps float32. A quiet input
#   (rand-02: a -32 dB square at INP 2, then +38 dB of make-up) is where the ratio shows; the difference itself stays
#   at -107 dB FS there;
# - the level detector's lowest bits: the chip's one-pole is 48-bit fixed point, ours float32; near the threshold
#   (THRS <= 32, the links) the two part by a word now and then, and at the fastest settings (ATK 0 REL 0 RMS 0,
#   ext-thrs0-rat127) that can turn one sample's attack/release choice, a few milliseconds of a 1.5 % gain difference.
# And on every case the difference itself: rms at most -80 dB FS (measured -86.2 at worst), peak at most -55 dB FS
# (measured -57.6, that one choice).
FLOOR = 94.0
FLOORS = {"rand-02": 41.0, "ext-thrs0-rat127": 52.0, "knob-INP-1": 55.0, "rand-04": 66.0, "knob-THRS-32": 72.0,
          "knob-THRS-16": 73.0, "knob-THRS-1": 74.0, "knob-THRS-0": 74.0, "rand-33": 77.0, "rand-05": 78.0,
          "rand-26": 80.0, "rand-25": 82.0, "link-R": 83.0, "rand-36": 85.0, "link-L": 86.0, "rand-35": 86.0,
          "rand-20": 87.0, "knob-INP-112": 88.0, "rand-27": 89.0, "rand-09": 89.0, "rand-00": 90.0,
          "rand-16": 91.0, "rand-30": 92.0, "rand-14": 93.0}
ERR_RMS_DBFS, ERR_PEAK_DBFS = -80.0, -55.0
SPREAD = ("def-sine-6", "def-clicks", "def-silence", "knob-ATK-0", "knob-REL-127", "knob-THRS-0", "knob-THRS-32",
          "knob-THRS-127", "knob-RAT-127", "knob-GAIN-127", "knob-RMS-127", "knob-INP-1", "knob-INP-127",
          "jump-THRS-0", "jump-RAT-127", "link-R", "ext-gain127-loud", "ext-all127", "ext-thrs0-rat127", "rand-07")


def _rom():
    from dnfw.mnm import rom
    if not rom.available():
        pytest.skip("the owner's Monomachine OS is not here (dnfw.mnm.rom)")
    return rom


def _mem(rate, level=1.0):
    rom = _rom()
    mem = Mem()
    L = DX.Layout(SCR, TAB, rate, level=level)
    for i, v in enumerate(DX.tables(rom.words, rate)):
        mem.put(TAB + 4 * i, v)
    return mem, L


def _knobs(mem, L, k):
    for j in range(8):
        mem.put(L.C[f"P{j}"], bits(float(k[j])))


def run_case(c, full=False):
    """the DSL at 44.1 kHz (level 1, the chip's +-1) against the model on case C -> (SNR dB, gain error, steps a
    block); FULL: and the difference's rms and peak, dB of full scale"""
    import dynamix_ref as R
    import dyncases
    rom = _rom()
    mem, L = _mem(44100.0)
    pr = Prog("run", mem=mem)
    ref = R.Dynamix(R.Tables(rom.words))
    words = dyncases.render(c["sig"], c["nblocks"])
    kn = {int(b): v for b, v in c["knobs"].items()}
    k, se, sr, gerr, steps, peak, count = None, 0.0, 0.0, 0.0, 0, 0.0, 0
    for blk in range(c["nblocks"]):
        k = kn.get(blk, k)
        inp = words[32 * blk:32 * blk + 32]
        out = ref.block(inp, k)
        _knobs(mem, L, k)
        for n in range(16):
            mem.put(TB + 4 * n, bits(R.s24(inp[2 * n]) / 2.0 ** 23))
            mem.put(TB + 4 * (32 + n), bits(R.s24(inp[2 * n + 1]) / 2.0 ** 23))
        pr.i[2], pr.i[0] = STATE, TB
        s0 = pr.steps
        DX.block(pr, L)
        steps = max(steps, pr.steps - s0)
        for n in range(16):
            for side, off in ((0, 0), (1, 32)):
                y = flt(mem.get(TB + 4 * (off + n)))
                e = R.s24(out[2 * n + side]) / 2.0 ** 23
                se += e * e
                sr += (y - e) ** 2
                peak = max(peak, abs(y - e))
                count += 1
        gerr = max(gerr, abs(flt(mem.get(STATE + 4 * DX.S["g"])) - R.s24(ref.g) / 2.0 ** 23))
    snr = 10 * math.log10(se / sr) if sr > 0 else math.inf
    if full:
        db = lambda x: 20 * math.log10(x) if x > 0 else -math.inf      # noqa: E731
        return snr, gerr, steps, db(math.sqrt(sr / count)), db(peak)
    return snr, gerr, steps


def test_the_cases_are_the_180_the_records_were_made_from():
    assert len(CASES) == 180
    assert sum(c["nblocks"] for c in CASES.values()) == 55_800


@pytest.mark.parametrize("name", SPREAD)
def test_the_port_is_the_monomachines_dynamix_at_441(name):
    snr, _, _, rms_db, peak_db = run_case(CASES[name], full=True)
    assert snr >= FLOORS.get(name, FLOOR), (name, round(snr, 1))
    assert rms_db <= ERR_RMS_DBFS and peak_db <= ERR_PEAK_DBFS, (name, rms_db, peak_db)


def _chip_target(R, T, w, THRS, RAT):
    """the chip's target gain word (stages 3 and 4 of dynamix_ref, one frame) for a level word W (A1 = W, A0 = 0)"""
    thr = R.s56(R.mpy(0xD00000, THRS << 16) + (0x320000 << 24))
    y1 = R.lim24(thr)
    x1 = R.lim24(R.s56(R.s56((0x400000 << 24) + R.mpy(0xC04000, RAT << 16)) << 1))
    a = R.s56((w << 24) | (1 << 24))
    b = R.clb(a) << 24
    a = R.normf(R.s24(b >> 24), a)
    x0 = (a >> 24) & 0xFFFFFF
    r1 = (R.mpy(0x200, x0) >> 24) & 0xFFFFFF
    b = R.s56(-b)
    b = R.s56((b & ~0xFFFFFF) | T.log[r1])
    b = R.s56(b << 17)
    y0 = R.lim24(b)
    x0 = R.lim24(R.s56(b - thr))
    a = R.s56(R.s56(R.mpy(x1, x0) + (R.s24(y1) << 24)) - (R.s24(y0) << 24))
    a = R.rnd(R.s56(max(a, 0) >> 7))
    bb = R.s56(a >> 11)
    a = R.s56(-R.s56((a & ~(0xFFFFFF << 24)) | (((a >> 24) & 0x7FF) << 24)))
    idx = (((a >> 24) & 0xFFFFFF) + 0x1407FF) & 0xFFFFFF
    sh = (bb >> 24) & 0x3F
    return T.exp[idx - 0x140000] / 2.0 ** 23 * 2.0 ** -sh      # before the chip's shift drops its low bits


@pytest.mark.parametrize("thrs,rat", [(0, 127), (32, 100), (64, 64), (127, 127), (127, 1), (100, 0)])
def test_the_gain_computer_is_the_chips_at_any_level(thrs, rat):
    """F8 from target() for 3,000 levels over every octave the detector can hold: within float32 and the
    polynomial (2^-21 relative) of the chip's own EXP word for its 1/2048 octave. A step off by one 1/2048
    octave would be 3.4e-4 out"""
    import dynamix_ref as R
    rom = _rom()
    T = R.Tables(rom.words)
    mem, L = _mem(44100.0)
    _knobs(mem, L, [64, 64, thrs, 127, rat, 0, 0, 64])
    rnd = random.Random(16 + thrs + rat)
    worst = 0.0
    for n in range(3000):
        w = max(1, min(0x7FFFFF, int(2.0 ** rnd.uniform(0, 23))))
        pr = Prog("run", mem=mem)
        DX.prepare(pr, L)
        pr.setF(0, 2.0 ** 23)
        pr.setF(15, w / 2.0 ** 23)
        DX.target(pr, L)
        want = _chip_target(R, T, w, thrs, rat)
        worst = max(worst, abs(pr.F(8) - want) / want)
    assert worst < 2.0 ** -21, worst


def test_the_48k_time_constants_are_the_441k_ones_in_seconds():
    rom = _rom()
    t44, t48 = DX.tables(rom.words, 44100.0), DX.tables(rom.words, 48000.0)
    assert t44[:256] == t48[:256]                                   # the log table: not a rate
    assert t44[-1] == t48[-1] == DX.MAGIC_BITS
    for i in range(256, 512):
        k44, k48 = flt(t44[i]), flt(t48[i])
        if k44 >= 1.0 or k44 <= 0.0:
            assert k48 == k44
            continue
        # samples to fall to 1/e, in seconds
        s44 = -1.0 / math.log1p(-k44) / 44100.0
        s48 = -1.0 / math.log1p(-k48) / 48000.0
        assert abs(s48 - s44) <= 1e-4 * s44, (i, s44, s48)       # (unscaled: 8.8 % out)


def _render48(knobs_of, inputs, state=None):
    """the build's own layout at 48 kHz (its level), blocks of 16 frames: inputs [(L16, R16)] in the lanes' units;
    -> (outputs, the state's words after each block)"""
    rom = _rom()
    L = P2.dsp_layout().dx
    mem = Mem()
    for i, v in enumerate(DX.tables(rom.words, 48000.0)):     # LOG, TAB1, TAB2, MAGIC from L.log on
        mem.put(L.log + 4 * i, v)
    if state:
        for k, v in state.items():
            mem.put(STATE + 4 * DX.S[k], v)
    pr = Prog("run", mem=mem)
    outs, states = [], []
    for b, (lft, rgt) in enumerate(inputs):
        _knobs(mem, L, knobs_of(b))
        for n in range(16):
            mem.put(TB + 4 * n, bits(f32(lft[n])))
            mem.put(TB + 4 * (32 + n), bits(f32(rgt[n])))
        pr.i[2], pr.i[0] = STATE, TB
        DX.block(pr, L)
        outs.append(([flt(mem.get(TB + 4 * n)) for n in range(16)], [flt(mem.get(TB + 4 * (32 + n))) for n in range(16)]))
        states.append({k: mem.get(STATE + 4 * v) for k, v in DX.S.items() if k != "kind"})
    return outs, states


def _bounded(outs, level):
    lo, hi = -f32(level), f32(DX.TOP * level)                       # the clamp's bounds, float32 as the DSP has them
    return all(math.isfinite(y) and lo <= y <= hi for o in outs for side in o for y in side)


def test_bounded_and_finite_at_every_corner_at_48k():
    level = P2.dsp_layout().dx.level
    big = [(([1e6, -1e6] * 8), ([-3e4, 3e4] * 8))] * 3
    nan = [([math.nan] * 16, [math.inf] * 16)]
    quiet = [([0.01 * level] * 16, [-0.01 * level] * 16)] * 3
    for corner in range(256):
        k = [127 if corner >> j & 1 else 0 for j in range(8)]
        outs, states = _render48(lambda b: k, big + nan + quiet)
        # past full scale: held to the chip's range; after a NaN block, the next blocks are numbers again
        assert _bounded(outs[:3], level) and _bounded(outs[4:], level), k
        assert all(math.isfinite(flt(v)) for s in states for v in s.values()), k


def test_a_garbage_state_is_held_at_the_next_block():
    level = P2.dsp_layout().dx.level
    x = [([0.3 * level * math.sin(n) for n in range(16)], [0.2 * level] * 16)] * 2
    for g in (0x7FC00000, 0x7F800000, 0xFF800000, 0xBF800000, 0x4F000000, 0x00000001):
        outs, states = _render48(lambda b: [10, 60, 30, 100, 120, 60, 0, 90], x, state={"g": g, "t": g, "lv": g})
        assert _bounded(outs, level), hex(g)
        assert all(0.0 <= flt(v) <= 1.0 for s in states for v in s.values()), hex(g)


def test_the_defaults_pass_the_sound_at_the_monomachines_own_loss():
    """the machine's record (ATK 64 REL 64 THRS 64 MIX 127 RAT 0 GAIN 0 RMS 0, INP 64): no compression, the
    Monomachine's own 2^-(1/2048) on the wet (-0.003 dB) and its 1/128 of dry. (Its gain starts at 0, as the chip's
    init leaves it, and rises at REL's rate: measured here from a settled gain, 1.0)"""
    from dnfw.mfx import pages as PG, program as X
    level = P2.dsp_layout().dx.level
    st = PG.defaults(X.DYNAMIX)
    assert [st[k] for k in (PG.ATK, PG.DEC, PG.SUS, PG.REL, PG.FREQ, PG.RESO, PG.TYPE, PG.DEPTH)] == \
        [64, 64, 64, 127, 0, 0, 0, 64]
    x = [([0.25 * level * math.sin(0.3 * (16 * b + n)) for n in range(16)],
          [0.25 * level * math.cos(0.2 * (16 * b + n)) for n in range(16)]) for b in range(40)]
    outs, _ = _render48(lambda b: [64, 64, 64, 127, 0, 0, 0, 64], x, state={"g": DX.ONE_BITS, "t": DX.ONE_BITS})
    num = sum(y * xx for o, i in zip(outs[20:], x[20:]) for s in (0, 1) for y, xx in zip(o[s], i[s]))
    den = sum(xx * xx for i in x[20:] for s in (0, 1) for xx in i[s])
    gain_db = 20 * math.log10(num / den)
    assert -0.0045 <= gain_db <= 0.0, gain_db


def test_the_tables_are_in_the_build_with_their_magic_word():
    from dnfw.waverider import dsp
    _rom()
    blob = dsp.efx_tables_bytes()
    dx = blob[P2.DX_TABLES_OFF:]
    assert len(dx) == 4 * DX.TABLE_WORDS
    assert struct.unpack_from("<I", dx, 4 * 512)[0] == DX.MAGIC_BITS == struct.unpack(">I", struct.pack(">f", DX.MAGIC))[0]
    assert dsp.DX_TABLES_DDR == dsp.MFX2_TABLES_DDR + P2.DX_TABLES_OFF
    assert P2.dsp_layout().dx.magic == dsp.DX_TABLES_DDR + 4 * 512


def test_the_exp_polynomial_is_the_roms_table():
    """2^-(f/2048), f = 0..2047, against the chip's EXP words: within 1.5 of its LSB in float64, 2.5 as the DSP
    evaluates it (float32, Horner). The chip's word for f is EXP[2048 - f] (it holds 2^-((i' + 1)/2048) at
    0x7FF - i'; its k is ours less 1), and for f = 0 EXP[0] one octave up"""
    rom = _rom()
    exp = rom.words(0x140000, 2048)
    w64 = w32 = 0.0
    at0 = None
    for f in range(2048):
        x = f / 2048.0
        p = 0.0
        for c in reversed(DX.EXP2_NEG):
            p = p * x + c
        q = f32(DX.EXP2_NEG[-1])
        for c in reversed(DX.EXP2_NEG[:-1]):
            q = f32(f32(q * f32(x)) + f32(c))
        if f == 0:                     # the chip's 0.5 is 0x3FFFFF, an LSB short: 2 x it is 2 short of 1.0
            at0 = (abs(p * 2 ** 23 - 2 * exp[0]), abs(q * 2 ** 23 - 2 * exp[0]))
            continue
        want = exp[2048 - f]
        w64 = max(w64, abs(p * 2 ** 23 - want))
        w32 = max(w32, abs(q * 2 ** 23 - want))
    assert w64 <= 1.5 and w32 <= 2.5, (w64, w32)
    assert at0[0] <= 2.0 and at0[1] <= 2.5, at0


def test_what_an_mnm_block_costs():
    _, _, steps = run_case(CASES["def-sine-6"])
    assert steps <= 2050, steps

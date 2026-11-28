"""The Monomachine effects in the filter slot (docs/mfx.md): the program's run (the model the
SHARC gate holds ping.asm to, step mfx) against dnfw.mfx.live written out plainly, bit for bit;
then what the design promises, measured on the model: MIX 0 leaves the track alone, a track
starts clean, its delay lines cleared a slice a block, nothing is written out of place whatever
the state holds, the sweep's rate, the delays' range, the carrier's pitch, the reverb's decay,
gate and ceiling, TRIG, and what a block costs."""

from __future__ import annotations

import math
import pathlib
import random
import sys

import pytest

from dnfw.mfx import live as LV
from dnfw.mfx import program as X
from dnfw.mfx import rig as R
from dnfw.perc import program as PP
from dnfw.perc.dsl import bits, flt
from dnfw.waverider import dsp

ROOT = pathlib.Path(__file__).resolve().parents[1]
# v0.636/7: CHORUS, FLANGER, PHASER and REVERB run post-sum, ported from the Monomachine's DSP
# (dnfw.mfx2, test_mfx2.py, the runner's mfx2 step); this program (ping.asm) keeps RING MOD only, and
# on those four only writes the record's DSP filter number 0 and idles (its handed_on). Their v0.632
# tests (sweep rate, delay range, the reverb's decay, gate and ceiling ...) went with them.
KINDS = (X.RINGMOD,)
SWEPT = (X.RINGMOD,)                                    # TRIG restarts the carrier
HANDED_ON = (X.CHORUS, X.FLANGER, X.PHASER, X.REVERB, X.MFILT, X.MDLY)
ALL5 = (X.RINGMOD,) + HANDED_ON


def rec(a=0.0, b=64 / 127, c=0.0, d=64 / 127, e=127 / 128, f=0.0, g=0.0, h=0.5, trig=0):
    """A FLTR page as the stock unpack leaves it; the defaults are Multi-Mode's. G is TYPE (the wet
    filter's low .. band .. high pass); TRIG (page 2's RESET) an integer, 0 or 1."""
    return {X.R_A: LV._f32(a), X.R_B: LV._f32(b), X.R_C: LV._f32(c), X.R_D: LV._f32(d),
            X.R_E: LV._f32(e), X.R_F: LV._f32(f), X.R_G: LV._f32(g), X.R_H: LV._f32(h), X.R_TRIG: int(trig)}


def sine(hz, b, amp=0.5, phase=0.0):
    return [LV._f32(amp * math.sin(2 * math.pi * (phase + hz * (b * X.BLOCK + k) / X.RATE))) for k in range(X.BLOCK)]


def run_one(kind, settings, blocks, src=lambda b: sine(220.0, b), trigs=lambda b: 0, note=60.0, t=3):
    """The model on one track: -> (the rig, every output block as floats, steps a block)."""
    r = R.Rig()
    r.set_kind(t, kind)
    out, steps = [], []
    for b in range(-(-X.CLEAR.get(kind, 0) // X.SLICE) - 1):      # the blocks it only clears its lines in
        r.set_rec(t, settings(0) if callable(settings) else settings)
        r.step({t: [0.0] * X.BLOCK})
    for b in range(blocks):
        r.set_rec(t, settings(b) if callable(settings) else settings)
        out.append(R.floats(r.step({t: src(b)}, {t: note}, trigs(b) << t)[t]))
        steps.append(r.steps)
    return r, out, steps


def live_one(kind, settings, blocks, src, trigs=lambda b: False):
    """The plain model on one track, started: every output sample."""
    v = LV.Voice()
    v.kind = kind
    out = []
    for b in range(blocks):
        out += LV.block(v, kind, src(b), settings(b) if callable(settings) else settings, 60.0, trigs(b),
                        fresh=(b == 0))
    return out


# -- the two models ---------------------------------------------------------------------------------
def random_rec(rng):
    def u():
        x = rng.random()
        return rng.choice((0.0, 1.0, 0.5, 127 / 128, x, x, x))
    r = {o: LV._f32(u()) for o in (X.R_A, X.R_B, X.R_C, X.R_D, X.R_E, X.R_F, X.R_G, X.R_H)}
    r[X.R_TRIG] = rng.choice((0, 1))
    return r


def agree(seed, blocks, nasty=False):
    rng = random.Random(seed)
    r = R.Rig()
    voices = [LV.Voice() for _ in range(16)]
    kinds = [rng.choice((0, 2, 5, 6, 7, 8, 9, 10, 10, 9, 8, 7, 6, 10, 11)) for _ in range(16)]
    recs = [random_rec(rng) for _ in range(16)]
    notes = [LV._f32(rng.uniform(24, 100)) for _ in range(16)]
    ph, hz = [rng.random() for _ in range(16)], [rng.uniform(40, 6000) for _ in range(16)]
    bad = []
    for b in range(blocks):
        for t in range(16):
            if rng.random() < 0.03:
                kinds[t] = rng.choice((0, 3, 6, 7, 8, 9, 10, 10, 11))
            if rng.random() < 0.08:
                recs[t] = random_rec(rng)
            if rng.random() < 0.05:
                notes[t] = LV._f32(rng.uniform(-5, 130))
        trigs = sum((rng.random() < 0.1) << t for t in range(16))
        bufs = [[LV._f32((0.9 if t % 3 else 0.3) * math.sin(2 * math.pi * (ph[t] + hz[t] * (b * 32 + k) / 48000))
                         + rng.uniform(-0.05, 0.05)) for k in range(32)] for t in range(16)]
        if nasty and rng.random() < 0.2:            # a machine that sends no number, or far too much
            bufs[rng.randrange(16)][rng.randrange(32)] = LV._f32(rng.choice((math.nan, math.inf, -math.inf, 1e30, -1e30)))
        for t in range(16):
            r.set_kind(t, kinds[t])
            r.set_rec(t, recs[t])
        got = r.step({t: bufs[t] for t in range(16)}, {t: notes[t] for t in range(16)}, trigs)
        want = LV.frame(voices, kinds, bufs, recs, notes, trigs)
        for t in range(16):
            for k in range(32):
                g, w = flt(got[t][k]), want[t][k]
                if not (got[t][k] == bits(w) or (math.isnan(g) and math.isnan(w))):
                    bad.append((b, t, k, "out"))
            v = voices[t]
            if r.word(t, "kind") != v.kind:
                bad.append((b, t, "kind"))
            if not v.kind and X.FIRST <= kinds[t] <= X.LAST and (r.word(t, "pend"), r.word(t, "cpos")) != (v.pend, v.cpos):
                bad.append((b, t, "clearing"))
            if v.kind:
                state = dict(lfo=v.lfo, w=v.w, dl=v.dl, lp=v.lp, hp=v.hp, fb=v.fb, osc=v.osc,
                             z0=v.z[0], z1=v.z[1], z2=v.z[2], z3=v.z[3], gcnt=v.gcnt, chk=v.chk, gg=v.gg)
                for name, val in state.items():
                    word = r.word(t, name)
                    same = word == val if isinstance(val, int) else (
                        word == bits(val) or (math.isnan(flt(word)) and math.isnan(val)))
                    if not same:
                        bad.append((b, t, name))
    return bad


@pytest.mark.parametrize("seed", range(6))
def test_the_program_is_the_plain_model_bit_for_bit(seed):
    assert agree(seed, 60) == []


@pytest.mark.parametrize("seed", range(3))
def test_and_when_a_machine_sends_no_number(seed):
    assert agree(100 + seed, 60, nasty=True) == []


# -- what the design promises ---------------------------------------------------------------------
@pytest.mark.parametrize("kind", KINDS)
def test_mix_0_leaves_the_track_alone_bit_for_bit(kind):
    r = R.Rig()
    r.set_kind(2, kind)
    r.set_rec(2, rec(a=0.4, b=1.0, c=0.8, d=0.0, e=0.3, f=0.5, g=1.0, h=1.0, trig=1))
    rng = random.Random(kind)
    for b in range(40):
        words = [rng.getrandbits(32) if b % 5 == 4 else bits(x) for x in sine(330.0, b)]
        words[7] = 0x80000000                       # -0.0 stays -0.0
        assert r.step({2: words})[2] == words
        assert r.filter_number(2) == 0


@pytest.mark.parametrize("kind", KINDS)
def test_stock_defaults_are_a_usable_setting(kind):
    """Multi-Mode's FLTR page as it stands when the effect is chosen: half mix, no feedback, the
    wet filter open, TRIG off. The track is changed, finite, and no louder than it was."""
    r, out, _ = run_one(kind, rec(), 150)
    flat = [x for blk in out[20:] for x in blk]
    dry = [x for b in range(20, 150) for x in sine(220.0, b)]
    assert all(math.isfinite(x) for x in flat)
    assert max(abs(x - y) for x, y in zip(flat, dry)) > 0.02
    assert max(abs(x) for x in flat) <= (0.5 * 1.02 if kind != X.REVERB else 0.75)    # the reverb's level is its own


@pytest.mark.parametrize("kind", KINDS)
def test_bounded_at_every_extreme(kind):
    rng = random.Random(7 * kind)
    peak = 0.0
    for trial in range(12):
        s = rec(*[rng.choice((0.0, 1.0)) for _ in range(8)], trig=rng.choice((0, 1)))
        s[X.R_D] = 1.0
        _, out, _ = run_one(kind, s, 80, src=lambda b: [LV._f32(rng.choice((-1.0, 1.0))) for _ in range(32)])
        assert all(math.isfinite(x) for blk in out for x in blk)
        peak = max(peak, max(abs(x) for blk in out for x in blk))
    assert peak < 64.0, peak            # RESO at its top rings the wet filter up to +23 dB; finite, bounded


def allowed(L, a):
    spans = [(L.state, 16 * X.STATE_STRIDE), (L.scratch, X.OUT_OFF + 4 * X.BLOCK),
             (R.BUF_AT, 16 * 4 * X.BLOCK), (PP.TRIG_WORD, 4)]
    spans += [(PP.RECORDS + PP.RECORD_STRIDE * t + X.R_DSPFILTER, 4) for t in range(16)]
    spans += [(L.bufs + X.BUF_STRIDE * t, 4 * X.RV_WORDS) for t in range(16)]
    spans += [(PP.NOTE_CELLS, 64), (PP.BUFFERS, 64), (PP.SAVE + 0x24, 4)]            # the rig's own
    spans += [(PP.RECORDS + PP.RECORD_STRIDE * t, PP.RECORD_STRIDE) for t in range(16)]
    spans += [(dsp.PERC_STATE_DM - 0x4000, 0)]
    return any(lo <= a < lo + n for lo, n in spans) or (0x25C48C <= a < 0x25C48C + 0x200)


@pytest.mark.parametrize("seed", range(2))
def test_nothing_is_written_out_of_place_whatever_the_state_holds(seed):
    """Every word of the effects' state and scratch random, or no number, with each state's kind
    already its effect's so that nothing is cleaned first; the settings random too. Every write
    lands in the effects' own words, the tracks' buffers, their delay lines, or the records'
    filter numbers; and within a third of a second every track is sound again (finite, under 64)."""
    rng = random.Random(900 + seed)
    r = R.Rig()
    L = r.L
    for t in range(16):
        r.set_kind(t, ALL5[t % 5])
        r.set_rec(t, random_rec(rng) if seed % 2 else rec(d=1.0, h=1.0))
        for k in range(X.STATE_STRIDE // 4):
            r.mem.put(L.state + X.STATE_STRIDE * t + 4 * k,
                      rng.choice((rng.getrandbits(32), 0xFFFFFFFF, 0x7F800000, bits(1e30), bits(-5e7))))
        r.mem.put(L.state + X.STATE_STRIDE * t, ALL5[t % 5])
        for k in range(X.RV_WORDS if ALL5[t % 5] == X.REVERB else X.DELAY_N + 1):
            r.mem.put(L.bufs + X.BUF_STRIDE * t + 4 * k, rng.getrandbits(32))
    for k in range((X.OUT_OFF + 4 * X.BLOCK) // 4):
        r.mem.put(L.scratch + 4 * k, rng.getrandbits(32))
    last = None
    for b in range(500):
        last = r.step({t: sine(300.0 + 20 * t, b) for t in range(16)})
        if b in (0, 1, 2, 40, 200):
            stray = [hex(a) for a in r.mem.w if not allowed(L, a)]
            assert stray == [], stray[:8]
    assert all(math.isfinite(flt(w)) and abs(flt(w)) < 64.0 for t in range(16) for w in last[t])


def test_a_machine_that_sends_no_number_does_not_poison_the_effect():
    for kind in KINDS:
        def src(b):
            s = sine(220.0, b)
            if b == 10:
                s[5] = math.nan
            return s
        _, out, _ = run_one(kind, rec(d=1.0, h=1.0), 70, src=src)
        assert all(math.isfinite(x) for blk in out[22:] for x in blk), X.NAMES[kind]
        assert max(abs(x) for blk in out[40:] for x in blk) > 0.05


# -- the sweep, the delays, the carrier ---------------------------------------------------------------
def test_the_carriers_pitch_and_key_tracking():
    def carrier(settings, note):
        _, out, _ = run_one(X.RINGMOD, settings, 300, src=lambda b: [1.0] * 32, note=note)
        x = [v for blk in out[100:] for v in blk]
        ups = [k for k in range(1, len(x)) if x[k - 1] < 0.0 <= x[k]]
        return (len(ups) - 1) * X.RATE / (ups[-1] - ups[0])
    for ptch in (57, 69, 81):
        hz = carrier(rec(a=0.0, b=ptch / 127, c=0.0, d=1.0, e=1.0, h=0.5), 60.0)
        assert abs(hz - 440.0 * 2 ** ((ptch - 69) / 12)) < 0.004 * hz, (ptch, hz)
    up = carrier(rec(a=0.0, b=69 / 127, c=0.0, d=1.0, e=1.0, h=1.0), 72.0)       # KTRK full: an octave up at C5
    assert abs(up - 880.0) < 0.02 * 880.0, up
    fine = carrier(rec(a=0.0, b=69 / 127, c=0.5, d=1.0, e=1.0, h=0.5), 60.0)
    assert abs(fine - 440.0 * 2 ** (0.5 / 12)) < 0.004 * fine


def test_wave_takes_the_carrier_from_a_sine_to_a_square():
    def shape(wave):
        _, out, _ = run_one(X.RINGMOD, rec(a=wave, b=45 / 127, d=1.0, e=1.0), 200, src=lambda b: [1.0] * 32)
        x = [abs(v) for blk in out[100:] for v in blk]
        return sum(x) / len(x)
    assert abs(shape(0.0) - 2 / math.pi) < 0.02          # a sine's mean magnitude
    assert shape(1.0) > 0.93                             # all but a square


@pytest.mark.parametrize("kind", SWEPT)
def test_trig_restarts_the_sweep_only_when_on(kind):
    def phases(trig):
        r = R.Rig()
        r.set_kind(0, kind)
        r.set_rec(0, rec(b=1.0, c=0.5, d=1.0, trig=trig))
        seen = []
        for b in range(30):
            r.step({0: sine(220.0, b)}, {0: 60.0}, 1 if b == 20 else 0)
            seen.append(flt(r.word(0, "osc")) if kind == X.RINGMOD else r.word(0, "lfo"))
        return seen
    off, on = phases(0), phases(1)
    assert off[:20] == on[:20]
    assert on[20] == off[0] and on[21] == off[1]         # as at the very start
    assert off[20] != off[0]


def test_what_a_block_costs():
    """Instructions a block in the model (the DSP's own count is the runner's): an idle frame, and
    each effect's share on one track. A frame is about 666,667 cycles on the unit, of which the
    stock firmware leaves about 36 % (docs/sharc-load.md)."""
    _, _, idle = run_one(0, rec(), 4)
    assert idle[-1] < 500
    cost = {}
    for kind in KINDS:
        _, _, steps = run_one(kind, rec(a=0.5, b=1.0, c=1.0, d=1.0, f=0.5, g=0.6, h=1.0, trig=1), 40)
        cost[kind] = max(steps[2:]) - idle[-1]
    assert all(cost[k] < 3200 for k in SWEPT), cost
    assert 16 * max(cost[k] for k in SWEPT) < 0.08 * 666_667     # sixteen RING MODs: under 8 % of a frame
    # v0.637: a track handed on (CHORUS .. REVERB, post-sum now) costs this loop a few instructions
    for kind in HANDED_ON:
        _, _, steps = run_one(kind, rec(d=1.0), 4)
        assert steps[-1] - idle[-1] < 60, (kind, steps[-1] - idle[-1])


# -- the wet filter -----------------------------------------------------------------------------------
def gain_db(settings, hz):
    v = LV.Voice()
    v.kind = X.RINGMOD
    c = {"mix": 1.0, **LV.wet_filter(settings)}
    n = 9600
    y = [LV._tone(v, c, s, s) for s in (LV._f32(math.sin(2 * math.pi * hz * i / X.RATE)) for i in range(n))]
    tail_ = y[n // 2:]
    return 10 * math.log10(2 * sum(t * t for t in tail_) / len(tail_))


def test_the_wet_filter_is_open_at_stocks_defaults():
    assert all(abs(gain_db(rec(), hz)) < 0.15 for hz in (50, 500, 5000, 15000))


@pytest.mark.parametrize("typ, at, want", [(0.0, 100, 0.0), (0.0, 640, -3.0), (0.0, 3000, -27.0),
                                           (1.0, 100, -32.0), (1.0, 640, -3.0), (1.0, 3000, 0.0),
                                           (0.5, 640, 0.0), (0.5, 100, -13.0)])
def test_the_wet_filter_low_band_high(typ, at, want):
    """FREQ 64: the cutoff at 658 Hz (20 Hz x 2^(10 x 64 x 256 / 32512)); TYPE 0 low pass, the middle
    band pass (unity at its peak), the top high pass; RESO 0: no peak."""
    assert abs(LV.filter_hz(64 * 256 / 32512) - 657.6) < 1.0
    s = rec(e=64 * 256 / 32768, g=typ)
    assert abs(gain_db(s, at) - want) < 1.0, gain_db(s, at)


def test_reso_raises_a_peak_at_the_cutoff():
    flat, peaked = rec(e=64 * 256 / 32768), rec(e=64 * 256 / 32768, f=127 * 256 / 32768)
    fc = 20 * 2 ** (10 * 64 * 256 / 32512)
    assert abs(gain_db(flat, fc) + 3.0) < 0.6 and gain_db(peaked, fc) > 18.0


# -- the reverb ---------------------------------------------------------------------------------------
def click(b):
    return [1.0 if (b, k) == (0, 0) else 0.0 for k in range(32)]


def decay_time(x):
    """Seconds for the energy still to come to fall from -5 to -35 dB, doubled: T60."""
    e, acc = [], 0.0
    for v in reversed(x):
        acc += v * v
        e.append(acc)
    e.reverse()
    db = [10 * math.log10(v / e[0] + 1e-30) for v in e]
    a = next(k for k, v in enumerate(db) if v < -5.0)
    b = next(k for k, v in enumerate(db) if v < -35.0)
    return 2.0 * (b - a) / X.RATE


def test_the_code_is_the_programs_and_fits():
    sys.path.insert(0, str(ROOT / "scripts"))
    import re
    text = (ROOT / "csrc" / "waverider" / "sharc" / "ping.asm").read_text(encoding="utf-8")
    unresolved = re.sub(r"JUMP 0x[0-9a-f]+;(\s*// -> )", r"JUMP 0x0;\1", text)
    unresolved = re.sub(r"R12 = 0x[0-9a-f]+;(\s*// return address - 1)", r"R12 = 0x0;\1", unresolved)
    assert unresolved == X.program(X.layout())
    L = X.layout()
    assert L.state == dsp.MFX_STATE_DM and L.state + 16 * X.STATE_STRIDE <= dsp.MNM_RENDER_DM
    assert L.scratch + X.OUT_OFF + 4 * X.BLOCK <= L.state
    assert dsp.PING_CODE_DM + len(dsp.objects()["ping"]) + 64 <= L.scratch
    assert 4 * max(X.CLEAR.values()) <= X.BUF_STRIDE == dsp.MFX_BUF_STRIDE and X.DELAY_N + 1 <= X.SLICE
    assert max(X.RV_LINES) < X.RV_RING and max(X.RV_DIFF) < X.RV_DRING and min(X.RV_LINES + X.RV_DIFF) > 0
    assert L.bufs >= dsp.DDR_FLOOR
    for what, at, payload in dsp.ddr_spans():        # nothing the build loads lies in the delay lines
        assert at + len(payload) <= L.bufs or at >= L.bufs + 16 * X.BUF_STRIDE, what
    assert X.STATE_WORDS * 4 <= X.STATE_STRIDE


def test_mnm_f_d_holds_its_voices_band_filter_open():
    """v0.645 (owner, 2026-11-27: MNM F+D's INP "on one of the free spots on page 2"): page 2's E and F are its INP
    and DSND, the records the stock band filter reads as BASE and WIDTH. On a voice whose filter type is MNM F+D
    ping puts that filter's coefficients (engine + 0x12148 + 0x20 v, words 2..5) back to BASE 0 / WIDTH 127's each
    block, whatever the stock setup made of them; on every other voice they are left as they are"""
    r = R.Rig()
    junk = (0x3E000000, 0x3E800000, 0x3F000000, 0x3F400000)            # what a setup made of INP / DSND
    for t in range(16):
        r.set_kind(t, X.MCHN if t in (2, 9) else (X.CHORUS if t == 5 else 0))
        for k, w in enumerate(junk):
            r.mem.put(X.BW_STATE + 0x20 * t + 8 + 4 * k, w)
        r.mem.put(X.BW_STATE + 0x20 * t, 0x1234)                          # (the raw values and the memory:
        r.mem.put(X.BW_STATE + 0x20 * t + 24, 0x5678)                     # never touched)
    r.step({t: [0.0] * X.BLOCK for t in range(16)})
    for t in range(16):
        got = tuple(r.mem.get(X.BW_STATE + 0x20 * t + 8 + 4 * k) for k in range(4))
        assert got == (X.BW_OPEN if t in (2, 9) else junk), t
        assert r.mem.get(X.BW_STATE + 0x20 * t) == 0x1234 and r.mem.get(X.BW_STATE + 0x20 * t + 24) == 0x5678
    assert X.BW_STATE == 0x241298 + 0x12148

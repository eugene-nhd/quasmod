"""v0.637: MNM FILT and MNM DLY (dnfw.mfx2.mnmchain), the Monomachine's FILTER and DELAY pages as
post-sum effects at 1x (the owner: "times 1 over sampled ... maintain how it manages its filter, delay").

Run in the DSL's run mode (the SHARC runner's mfx2 step holds the assembled code to that run, bit for
bit). Held here: the filter's tables come from the Monomachine's own (cutoff by index, the envelope's
attack and decay steps); a low BASE/WDTH band stops a high tone and passes a low one; the envelope's
BOFS/WOFS open it after a trig; the delay's time follows the tempo in 256th notes (DTIM 64 = a beat);
positive DSND ping-pongs, negative keeps the image; DFB 64 holds the echoes; every corner bounded and
finite; a call's cost within the deadline's estimate (the delay's writes are plain fills, v0.637).
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from dnfw.mfx2 import mnmchain as M, program as P2
from dnfw.mnm import rom
from dnfw.perc.dsl import Mem, Prog, bits, f32, flt

SCR, TAB, STATE, TB, BUF = 0x100000, 0x110000, 0x102000, 0x300000, 0x400000
TEMPO_120 = 14400
# OS 1.32B P:$995..$999, tick 2880: the 24-bit reciprocal and tempo
# multiply truncate to 88178 before indexing the 1-based DTIM table.
DTIM_ROW_120 = (88178 / 256) * 48000 / 44100


def _tables():
    return M.tables(lambda a, n: rom.words(a, n))


TABLES = None


def _run(kind, p8, x, trigs=(0,), tempo=TEMPO_120):
    global TABLES
    if TABLES is None:
        TABLES = _tables()
    mem, L = Mem(), M.Layout(SCR, TAB)
    for i, v in enumerate(TABLES):
        mem.put(TAB + 4 * i, bits(v))
    for k in range(8):
        mem.put(L.C[f"P{k}"], bits(float(p8[k])))
    mem.put(L.C["bufL"], BUF)
    mem.put(L.C["bufR"], BUF + 4 * (M.N + 1))
    mem.put(L.C["tempo"], tempo)
    pr = Prog("run", mem=mem)
    y = np.zeros_like(x)
    cost = 0
    for b in range(len(x) // 16):
        for n in range(16):
            mem.put(TB + 4 * n, bits(f32(x[b * 16 + n, 0] * M.LEVEL)))
            mem.put(TB + 4 * (32 + n), bits(f32(x[b * 16 + n, 1] * M.LEVEL)))
        pr.i[2], pr.i[0] = STATE, TB
        s0 = pr.steps
        if kind == "filt":
            pr.r[8] = 1 if b in trigs else 0
            M.filt_prepare(pr, L, 8)
            M.filt_block(pr, L)
        else:
            pr.i[4] = L.C["P0"]                  # v0.638: dly_prepare reads its five knobs at I4
            M.dly_prepare(pr, L)
            M.dly_block(pr, L)
        cost = max(cost, pr.steps - s0)
        for n in range(16):
            y[b * 16 + n, 0] = flt(mem.get(TB + 4 * n)) / M.LEVEL
            y[b * 16 + n, 1] = flt(mem.get(TB + 4 * (32 + n))) / M.LEVEL
    return y, cost


def _tone(hz, n=1600, a=0.3):
    t = np.arange(n) / M.RATE
    return np.stack([a * np.sin(2 * np.pi * hz * t)] * 2, 1)


def _rms(y, start=800):
    return float(np.sqrt(np.mean(y[start:] ** 2)))


def test_the_tables_are_the_monomachines():
    t = _tables()
    assert len(t) == M.TABLE_WORDS and 4 * M.TABLE_WORDS <= 0x2000          # GRAN's old 8 KB room
    assert all(math.isfinite(v) for v in t)
    g = t[:M.G_WORDS]
    assert all(b >= a for a, b in zip(g, g[1:]))                            # cutoff rises with the index
    # the chip's cos/sin pair at 88.2 kHz: index 0 ~ 3.6 Hz, an octave every 128 (G holds every 2nd)
    f = [math.atan(v) * M.RATE / math.pi for v in g]
    assert 3.0 < f[0] < 4.5
    assert 1.9 < f[64 + 64] / f[64] < 2.1
    atk = t[M.G_WORDS:M.G_WORDS + 128]
    dec = t[M.G_WORDS + 128:M.G_WORDS + 256]
    assert atk[0] > atk[127] > 0 and dec[0] > 0 and dec[127] == 0          # ATK 0 fastest; DEC 127 holds


def test_a_low_band_stops_a_high_tone_and_passes_a_low_one():
    p = [10, 20, 0, 0, 0, 127, 64, 64]                                     # BASE 10 WDTH 20, no env
    hi, _ = _run("filt", p, _tone(5000))
    lo, _ = _run("filt", [40, 60, 0, 0, 0, 127, 64, 64], _tone(200))
    assert _rms(hi) < 0.01 * _rms(_tone(5000))
    assert _rms(lo) > 0.5 * _rms(_tone(200))


def test_the_envelope_opens_the_band_after_a_trig():
    x = _tone(3000, 3200)
    shut, _ = _run("filt", [20, 30, 0, 0, 0, 127, 64, 64], x)              # BOFS/WOFS 64: no sweep
    opened, _ = _run("filt", [20, 30, 0, 0, 0, 127, 64, 127], x)           # WOFS: the low pass up past it
    raised, _ = _run("filt", [20, 30, 0, 0, 0, 127, 127, 127], x)          # BOFS too: the high pass past it
    assert _rms(raised) < _rms(opened) / 4
    assert _rms(opened) > 4 * _rms(shut)


@pytest.mark.parametrize("p", [[0, 0, 127, 127, 0, 0, 127, 127], [127, 127, 127, 127, 127, 127, 0, 0],
                               [64, 0, 127, 127, 0, 127, 127, 0], [0, 127, 0, 0, 0, 127, 0, 127]])
def test_the_filter_is_bounded_at_its_corners(p):
    rng = np.random.default_rng(3)
    x = np.clip(rng.standard_normal((1600, 2)) * 0.5, -0.99, 0.99)
    y, cost = _run("filt", p, x, trigs=(0, 40, 80))
    assert np.all(np.isfinite(y)) and np.max(np.abs(y)) < 8.0
    assert 2 * cost <= P2.EST[P2.MFILT]


def _peaks(a, thr=0.02):
    return [i for i in range(1, len(a) - 1) if a[i] > thr and a[i] >= a[i - 1] and a[i] > a[i + 1]]


def _echo_at(y, start, thr=0.02):
    pk = _peaks(np.abs(y[start:, 0]), thr)
    return start + pk[0] if pk else None


def test_the_delay_follows_the_tempo_in_64ths_of_a_beat_as_the_monomachines_table():
    """v0.642: the target is (DTIM + 1) / 64 of a beat (the chip's x:$144BC9: 0x8000 (n + 1)); the echo
    comes the delay later, give or take the chip's own one-sample filters (its send's one-pole, the echo's
    high and low pass: three samples)"""
    x = np.zeros((3600, 2))
    x[0] = [0.5, 0.5]
    y, cost = _run("dly", [3, 0, 60, 0, 127, 0, 0, 0], x)                 # DSND 0: full send, stereo
    e1 = _echo_at(y, 10)
    assert e1 is not None and 1500 <= e1 <= 1504, e1                      # DTIM 3 at 120 BPM: 4/64 beat
    y2, _ = _run("dly", [3, 0, 60, 0, 127, 0, 0, 0], np.zeros((3600, 2)) + np.array([[0.0, 0.0]]) * 0 + x, tempo=TEMPO_120 // 2)
    e2 = _echo_at(y2, 10)
    assert e2 is not None and 3000 <= e2 <= 3004, e2                      # at 60 BPM: twice as long
    y3, _ = _run("dly", [0, 0, 60, 0, 127, 0, 0, 0], x)
    e3 = _echo_at(y3, 10)
    assert e3 is not None and 375 <= e3 <= 379, e3                        # DTIM 0: a 64th of a beat, not none
    assert 2 * cost <= P2.EST[P2.MDLY], cost


def test_a_steady_delay_is_clean():
    """v0.642 (owner: "this bit-crushing artifact that shouldn't exist"): under the line's length the echo is the
    input itself, later (each word written once, read once, no resampling): a sine's echo is that sine, its
    spectrum clean of the images the tape's loop left"""
    n = 6000
    t = np.arange(n) / M.RATE
    x = np.stack([0.3 * np.sin(2 * np.pi * 1000.0 * t)] * 2, 1)
    y, _ = _run("dly", [3, 0, 0, 0, 127, 0, 0, 0], x)                      # DFB 0: one echo
    wet = (y - x)[2000:6000, 0]
    win = np.hanning(len(wet))
    sp = np.abs(np.fft.rfft(wet * win))
    f = np.fft.rfftfreq(len(wet), 1 / M.RATE)
    main = sp[(f > 900) & (f < 1100)].max()
    rest = sp[(f > 1300) | (f < 700)].max()
    assert 20 * np.log10(main / rest) > 60, 20 * np.log10(main / rest)


def _zc_rate(a):
    s = np.signbit(a)
    return np.count_nonzero(s[1:] != s[:-1]) / 2.0 / len(a) * M.RATE


def _run_knobs(knobs_of_block, x, tempo=TEMPO_120):
    """_run with the knobs per 16-sample block (a p-lock each block)"""
    global TABLES
    if TABLES is None:
        TABLES = _tables()
    mem, L = Mem(), M.Layout(SCR, TAB)
    for i, v in enumerate(TABLES):
        mem.put(TAB + 4 * i, bits(v))
    mem.put(L.C["bufL"], BUF)
    mem.put(L.C["bufR"], BUF + 4 * (M.N + 1))
    mem.put(L.C["tempo"], tempo)
    pr = Prog("run", mem=mem)
    y = np.zeros_like(x)
    for b in range(len(x) // 16):
        for k, v in enumerate(knobs_of_block(b)):
            mem.put(L.C[f"P{k}"], bits(float(v)))
        for n in range(16):
            mem.put(TB + 4 * n, bits(f32(x[b * 16 + n, 0] * M.LEVEL)))
            mem.put(TB + 4 * (32 + n), bits(f32(x[b * 16 + n, 1] * M.LEVEL)))
        pr.i[2], pr.i[0], pr.i[4] = STATE, TB, L.C["P0"]
        M.dly_prepare(pr, L)
        M.dly_block(pr, L)
        for n in range(16):
            y[b * 16 + n, 0] = flt(mem.get(TB + 4 * n)) / M.LEVEL
            y[b * 16 + n, 1] = flt(mem.get(TB + 4 * (32 + n))) / M.LEVEL
    return y, mem, L


@pytest.mark.parametrize("frm,to,ratio", [(10, 30, 0.75), (30, 10, 1.25)])
def test_a_moved_time_glides_at_the_chips_fixed_speeds(frm, to, ratio):
    """v0.642 (owner: "The way the Monomachine interpolates the delay time, quickly moving, it sounds almost oddly
    chromatic ... Don't fake it"): the chip moves D at most 4 samples a 16-sample block toward the new time and
    reads meanwhile at 0.75 (longer) or 1.25 (shorter) its speed (P:$9BC..$9CB, x:$fe): the echo of a steady
    tone is that tone 0.75 or 1.25 as high while it glides (about -5 and +4 semitones), and D arrives"""
    n = 64000
    t = np.arange(n) / M.RATE
    x = np.stack([0.3 * np.sin(2 * np.pi * 400.0 * t)] * 2, 1)
    switch = 1500                                                          # block 1500: t = 0.5 s
    y, mem, L = _run_knobs(lambda b: [frm if b < switch else to, 0, 0, 0, 127, 0, 0, 0], x)
    wet = (y - x)[:, 0]
    d_frm, d_to = (frm + 1) * DTIM_ROW_120, (to + 1) * DTIM_ROW_120
    glide = abs(d_to - d_frm) / 4 * 16                                     # samples of gliding
    a = switch * 16 + round(d_frm) + 2000                                         # well inside the glide's echo
    seg = wet[a:a + 4000]
    assert glide > 6000
    got = _zc_rate(seg) / 400.0
    assert abs(got - ratio) < 0.01, got
    D = flt(mem.get(STATE + 4 * M.S["D"]))
    assert abs(D - d_to) < 0.01, (D, d_to)                                 # and it arrives


def test_p_locked_times_near_zero_never_cut_out():
    """v0.642 (owner: "parameter lock the delay time, going just back and forth, really close to almost zero
    delay time, but the audio just seems to cut out"): DTIM 0 and 5 in turn each sixteenth: the echo glides back
    and forth and never goes silent (the tape's loop jumped its speed up to fifty-fold there)"""
    n = 48000
    t = np.arange(n) / M.RATE
    x = np.stack([0.3 * np.sin(2 * np.pi * 300.0 * t)] * 2, 1)
    six = 6000 // 16                                                       # a sixteenth at 120 BPM, blocks
    y, _, _ = _run_knobs(lambda b: [0 if (b // six) % 2 == 0 else 5, 0, 0, 0, 127, 0, 0, 0], x)
    wet = (y - x)[4000:, 0]
    w = 480                                                                # 10 ms windows
    rms = [np.sqrt(np.mean(wet[k:k + w] ** 2)) for k in range(0, len(wet) - w, w)]
    assert min(rms) > 0.1, min(rms)


def test_past_the_line_the_rate_drops_as_the_chips():
    """v0.642: DTIM 127 at 120 BPM, two beats (a second): past the line (0.3715 s), D stays at its longest and the
    line runs at R (the chip's x:$144C49 x Tick x $21D10, about DMAX / the target): the echo a second later
    (the chip's R: within its 0.1 %)"""
    n = 64000
    x = np.zeros((n, 2))
    x[0:64] = 0.4
    y, mem, L = _run_knobs(lambda b: [127, 0, 0, 0, 127, 0, 0, 0], x)
    R = flt(mem.get(STATE + 4 * M.S["R"]))
    assert 0.36 < R < 0.38, R
    e = _echo_at(y, 1000, thr=0.05)
    assert e is not None and abs(e - 48000) < 100, e


def test_feedback_64_holds_the_echoes():
    n = 9000
    t = np.arange(n) / M.RATE
    x = np.zeros((n, 2))
    burst = 0.3 * np.sin(2 * np.pi * 200.0 * t[:600]) * np.hanning(600)
    x[:600, 0] = x[:600, 1] = burst
    y, _ = _run("dly", [3, 0, 64, 0, 127, 0, 0, 0], x)
    e = [np.max(np.abs(y[k * 1500 + 200:k * 1500 + 700, 0])) for k in (1, 2, 3, 4)]
    assert e[0] > 0.1 and all(0.8 * e[0] < v < 1.25 * e[0] for v in e), e


def test_positive_send_ping_pongs_and_negative_keeps_the_image():
    x = np.zeros((4800, 2))
    x[0] = [0.5, 0.0]                                                      # left only
    pp, _ = _run("dly", [3, 127, 64, 0, 127, 0, 0, 0], x)
    st, _ = _run("dly", [3, 0, 64, 0, 127, 0, 0, 0], x)
    # ping-pong: the echoes alternate sides; stereo: they stay left
    w1, w2 = slice(1495, 1510), slice(2995, 3010)
    l1, r1 = np.abs(pp[w1, 0]).max(), np.abs(pp[w1, 1]).max()
    l2, r2 = np.abs(pp[w2, 0]).max(), np.abs(pp[w2, 1]).max()
    assert (l1 > 4 * r1 and r2 > 4 * l2) or (r1 > 4 * l1 and l2 > 4 * r2)
    assert np.abs(st[w1, 0]).max() > 0.02 and np.abs(st[w1, 1]).max() < 1e-3 and np.abs(st[w2, 1]).max() < 1e-3


def test_ping_pong_bounces_a_centred_voice():
    """v0.639 (the owner: "Width and ping pong need to be stereo, no exceptions"): a voice the same on
    both sides comes back on the left alone, then on the right alone, then left again; the stereo send
    keeps it centred"""
    x = np.zeros((6400, 2))
    x[0] = [0.5, 0.5]                                                      # centred
    pp, _ = _run("dly", [3, 127, 64, 0, 127, 0, 0, 0], x)
    st, _ = _run("dly", [3, 0, 64, 0, 127, 0, 0, 0], x)
    e = [(np.abs(pp[k * 1500 - 5:k * 1500 + 10, 0]).max(), np.abs(pp[k * 1500 - 5:k * 1500 + 10, 1]).max())
         for k in (1, 2, 3)]
    assert e[0][0] > 0.02 and e[0][1] < 1e-3                              # left
    assert e[1][1] > 0.02 and e[1][0] < 1e-3                              # right
    assert e[2][0] > 0.02 and e[2][1] < 1e-3                              # left
    assert np.max(np.abs(st[:, 0] - st[:, 1])) == 0.0 and np.abs(st[1495:1510, 0]).max() > 0.02


@pytest.mark.parametrize("p,tempo", [([1, 127, 127, 127, 0, 0, 0, 0], TEMPO_120), ([127, 0, 127, 0, 127, 0, 0, 0], TEMPO_120),
                                     ([0, 64, 127, 64, 64, 0, 0, 0], TEMPO_120),
                                     ([1, 127, 127, 127, 0, 0, 0, 0], 300 * 120),    # the shortest the chip makes
                                     ([127, 0, 127, 0, 127, 0, 0, 0], 30 * 120)])    # the longest: R about 0.09
def test_the_delay_is_bounded_at_its_corners(p, tempo):
    rng = np.random.default_rng(5)
    x = np.clip(rng.standard_normal((3200, 2)) * 0.7, -0.99, 0.99)
    y, cost = _run("dly", p, x, tempo=tempo)
    assert np.all(np.isfinite(y)) and np.max(np.abs(y)) < 8.0 * 4
    assert 2 * cost <= P2.EST[P2.MDLY], cost


# ---- v0.638: the effects on the voices' stereo lanes; MNM F+D ------------------------------------------
def _record_cell(ftype, off, val):
    if ftype == P2.MDLY and off == P2.R_CELLS[0]:
        # The stock frame decoder scales the 16-bit ATK wire word into record A.
        return bits(f32(val * 256.0) * f32(1.0 / 32512.0))
    return bits(val / 128.0)


def _frame_mem(L, v, ftype, cells, words, lanes_lr, tempo=300 * 120, trig=False):
    """a memory for dnfw.mfx2.program.run_frame: voice V on filter type FTYPE, its record's cells CELLS
    (0..127, A..H), its frame words WORDS {offset: value 0..127}, its lanes LANES_LR (L, R lists)"""
    from dnfw.perc import machines as PM
    from dnfw.perc import program as PP
    mem = Mem()
    global TABLES
    if TABLES is None:
        TABLES = _tables()
    for i, x in enumerate(TABLES):
        mem.put(L.mc.g + 4 * i, bits(x))
    for t in range(16):                                   # every other voice on Multi-Mode
        _put16(mem, PM.FRAME + P2.FILTER_WORD + 2 * t, ftype if t == v else 0)
    rec = PP.RECORDS + PP.RECORD_STRIDE * v
    for off, val in zip(P2.R_CELLS, cells):
        mem.put(rec + off, _record_cell(ftype, off, val))
    for t in range(16):                                   # v0.645: every voice's BASE 0 and WIDTH 127, as the
        _put16(mem, PM.FRAME + P2.CHAIN_INP + 146 * t, 0)            # init sound and every effect's start have
        _put16(mem, PM.FRAME + P2.CHAIN_DSND + 146 * t, 127 << 8)   # them (MNM F+D: INP x1, DSND all sent)
    for off, val in words.items():
        _put16(mem, PM.FRAME + off + 146 * v, val << 8)
    _put16(mem, PM.FRAME + 216, tempo)
    mem.put(PP.TRIG_WORD, (1 << (16 + v)) if trig else 0)
    mem.put(L.state + P2.STATE_STRIDE * v, ftype)       # started: its room is zeros (cleared)
    # v0.640: the effects are a track's: each voice its own track here (voice v is track v's only voice, so
    # its carrier and its newest), and the table chunk in (its READY word)
    for t in range(16):
        _put16(mem, P2.ROUTE16 + 2 * t, t)
    if L.ready is not None:
        from dnfw.sampler import machines as SM
        mem.put(L.ready, SM.TABLE_MAGIC)
    for k in range(32):
        mem.put(P2.LANES + 256 * v + 4 * k, bits(f32(lanes_lr[0][k])))
        mem.put(P2.LANES + 256 * v + 128 + 4 * k, bits(f32(lanes_lr[1][k])))
    return mem


def _put16(mem, a, v):
    w = mem.get(a & ~3)
    sh = 16 if a & 2 else 0
    mem.put(a & ~3, (w & ~(0xFFFF << sh)) | ((v & 0xFFFF) << sh))


def _lanes(mem, v):
    return ([flt(mem.get(P2.LANES + 256 * v + 4 * k)) for k in range(32)],
            [flt(mem.get(P2.LANES + 256 * v + 128 + 4 * k)) for k in range(32)])


def _layout():
    import sys, pathlib                                    # noqa: E401
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
    import gen_mfx2_asm as G2                               # noqa: PLC0415
    return G2.layout()


def test_the_effects_run_on_the_voices_lanes_between_the_voices_and_the_mixer():
    """v0.638: the hook is in the per-block function between the voices' call (whose scatter writes each
    voice's stereo lanes, 0x257EE8 + 256 v) and the mixer's; the tail re-runs the stock instruction"""
    from dnfw.waverider import dsp
    assert (P2.SITE, P2.RETURN, P2.LANES) == (0x1C304F, 0x1C3052, 0x257EE8)
    assert dsp.MFX2_SITE_SW == P2.SITE and dsp.MFX2_SITE_STOCK_LINE == P2.SITE_STOCK
    text = P2.program(_layout())
    code = [ln.split("//")[0].strip() for ln in text.splitlines() if ln.split("//")[0].strip()]
    i = code.index(P2.SITE_STOCK)
    assert code[i - 2:i] == ["POP STS;", "NOP;"] and code[i + 1].upper().startswith("JUMP 0X1C3052")
    assert "0x259f68" not in text.lower()                  # TRACK_BUF: never again


def test_the_lane_scale_changes_nothing_but_the_scale():
    """the effects at the lanes' scale (a voice's +-1 is 0.1096 there) give the TRACK_BUF build's output,
    scaled: the same signal in the Monomachine's own units"""
    from dnfw.mfx2 import chorus as CH
    rng = np.random.default_rng(3)
    x = np.clip(0.3 * rng.standard_normal((40 * 16, 2)), -0.9, 0.9)
    outs = {}
    for lev in (CH.LEVEL, P2.LANE_LEVEL):
        mem = Mem()
        Lc = CH.Layout(0x100000, 0x110000, 48000.0, level=lev)
        for i, v in enumerate(CH.lpk_table(48000.0, rom.words(0x144AC7, 128))):
            mem.put(0x110000 + 4 * i, bits(v))
        mem.put(Lc.C["lineL"], 0x200000)
        mem.put(Lc.C["lineR"], 0x200000 + 4 * (CH.N + 4))
        for k, pv in enumerate((64, 100, 90, 100, 90, 127, 60, 64)):
            mem.put(Lc.C[f"P{k}"], bits(float(pv)))
        mem.put(0x102000 + 4 * CH.S["c"], bits(-1.0))
        mem.put(0x102000 + 4 * CH.S["x1"], bits(-1.0))
        mem.put(0x102000 + 4 * CH.S["count"], 200)          # past the start-up fade
        pr = Prog("run", mem=mem)
        y = np.zeros_like(x)
        for b in range(len(x) // 16):
            for n in range(16):
                mem.put(0x300000 + 4 * n, bits(f32(x[b * 16 + n, 0] * lev)))
                mem.put(0x300000 + 4 * (32 + n), bits(f32(x[b * 16 + n, 1] * lev)))
            pr.i[2], pr.i[0] = 0x102000, 0x300000
            CH.block(pr, Lc)
            for n in range(16):
                y[b * 16 + n] = (flt(mem.get(0x300000 + 4 * n)) / lev, flt(mem.get(0x300000 + 4 * (32 + n))) / lev)
        outs[lev] = y
    a, b = outs[CH.LEVEL], outs[P2.LANE_LEVEL]
    assert np.max(np.abs(a - b)) < 1e-4 * max(1.0, float(np.max(np.abs(a))))


def test_mnm_f_d_page_2_inp_and_dsnd():
    """v0.645 (owner, 2026-11-27: "Filter does + delay needs an input knob as well. Just to make it louder use one
    of the free spots on page 2"): page 2's E (frame 320) is INP, x (1 + INP / 127)^2 before the filter: 0 leaves
    every bit as it was, 127 four times; F (322) is the delay's send DSND: 127 all sent (v0.638's 0 or 127 for D1,
    exactly), 0 none (D1 64: the filter alone, no echo)"""
    L = _layout()
    v = 3
    open_filter = (0, 127, 0, 0, 0, 127, 64, 64)
    burst = ([0.05 * math.sin(2 * math.pi * k / 16) for k in range(32)],
             [0.05 * math.sin(2 * math.pi * k / 16) for k in range(32)])

    def run(words, blocks=14):
        mem = _frame_mem(L, v, P2.MCHN, open_filter, {P2.CHAIN_DTIM: 0, P2.CHAIN_DFB: 40, **words}, burst)
        got = []
        for b in range(blocks):
            if b:
                for k in range(32):
                    mem.put(P2.LANES + 256 * v + 4 * k, 0)
                    mem.put(P2.LANES + 256 * v + 128 + 4 * k, 0)
            P2.run_frame(L, mem)
            got.append(_lanes(mem, v))
        return mem, np.concatenate([np.array(g[0]) for g in got]), np.concatenate([np.array(g[1]) for g in got])
    C = L.mc.C
    for ping in (0, 1):
        m0, l0, r0 = run({P2.CHAIN_PING: ping})                                  # INP 0, DSND 127 (the start)
        assert flt(m0.get(C["D1"])) == (127.0 if ping else 0.0)
        m1, l1, r1 = run({P2.CHAIN_PING: ping, P2.CHAIN_INP: 127})
        # the first block, the burst through the open filter: four times (the echoes are not: the delay's line holds
        # the chip's full scale, +-1 of the voice's level, and a burst four times as loud is clipped going in)
        assert np.allclose(l1[:32], 4.0 * l0[:32], rtol=1e-5, atol=1e-9)
        assert np.allclose(r1[:32], 4.0 * r0[:32], rtol=1e-5, atol=1e-9)
        assert np.max(np.abs(l1[140:400])) > np.max(np.abs(l0[140:400])) or \
            np.max(np.abs(r1[140:400])) > np.max(np.abs(r0[140:400]))                # the echoes louder too
        m2, l2, r2 = run({P2.CHAIN_PING: ping, P2.CHAIN_DSND: 0})
        assert flt(m2.get(C["D1"])) == 64.0 or abs(flt(m2.get(C["D1"])) - 64.0) < 1e-4
        assert np.max(np.abs(l2[64:])) < 1e-4 and np.max(np.abs(r2[64:])) < 1e-4     # no echo: the filter alone
        assert np.max(np.abs(l0[140:400])) > 1e-3 or np.max(np.abs(r0[140:400])) > 1e-3   # (the echo, with DSND 127)


def test_mnm_f_d_reads_its_delay_from_page_2_and_runs_the_filter_then_the_delay():
    """v0.638, MNM F+D (type 13): page 1's cells are FILT's; page 2's envelope delay (frame 308) is
    DTIM, key tracking (326) DFB, BW.RT (324) PING; a centred burst through an open filter comes back,
    with PING ON, on the left alone one DTIM later (DTIM 0: 1/64 beat, 150 samples at 300 BPM), then on the right alone
    (v0.639); with PING OFF centred, on both sides alike"""
    L = _layout()
    v = 3
    open_filter = (0, 127, 0, 0, 0, 127, 64, 64)          # BASE 0 WDTH 127 HPQ 0 LPQ 0 ATK 0 DEC 127 BOFS/WOFS 64
    for ping in (1, 0):
        burst = ([0.05 * math.sin(2 * math.pi * k / 16) for k in range(32)],
                 [0.05 * math.sin(2 * math.pi * k / 16) for k in range(32)])
        mem = _frame_mem(L, v, P2.MCHN, open_filter, {P2.CHAIN_DTIM: 0, P2.CHAIN_DFB: 40,      # v0.642: DTIM 0,
                                                       P2.CHAIN_PING: ping}, burst)                   # 1/64 beat
        C = L.mc.C
        got = []
        for b in range(14):
            if b:
                for k in range(32):
                    mem.put(P2.LANES + 256 * v + 4 * k, 0)
                    mem.put(P2.LANES + 256 * v + 128 + 4 * k, 0)
            P2.run_frame(L, mem)
            got.append(_lanes(mem, v))
        assert [flt(mem.get(C[f"D{k}"])) for k in range(5)] == [0.0, 127.0 if ping else 0.0, 40.0, 0.0, 127.0]
        Ls = np.concatenate([np.array(g[0]) for g in got])
        Rs = np.concatenate([np.array(g[1]) for g in got])
        if ping:
            # the left at one DTIM (150), the right silent until the second (300), then the right alone
            assert np.max(np.abs(Ls[140:200])) > 1e-3
            assert np.max(np.abs(Rs[64:290])) < 1e-4                         # (the filter's own tail only)
            assert np.max(np.abs(Rs[290:350])) > 1e-3 and np.max(np.abs(Ls[300:330])) < np.max(np.abs(Rs[300:330]))
        else:
            assert np.max(np.abs(Ls - Rs)) == 0.0                             # the image kept: centred
            assert np.max(np.abs(Ls[140:200])) > 1e-3
    # its delay knobs never touch MNM DLY's (P0..P4 stay FILT's knobs)
    assert flt(mem.get(L.mc.C["P1"])) == 127.0

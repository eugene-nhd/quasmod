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


def test_the_delay_follows_the_tempo_in_256th_notes():
    x = np.zeros((3200, 2))
    x[0] = [0.5, 0.5]
    y, cost = _run("dly", [4, 0, 60, 0, 127, 0, 0, 0], x)                 # DSND 0: full send, stereo
    pk = _peaks(np.abs(y[:, 0]))
    assert pk[:2] == [1500, 3000]                                          # DTIM 4 at 120 BPM: 1500 samples
    y2, _ = _run("dly", [4, 0, 60, 0, 127, 0, 0, 0], x, tempo=TEMPO_120 // 2)
    assert _peaks(np.abs(y2[:, 0]))[:1] == [3000]                          # at 60 BPM: twice as long
    assert 2 * cost <= P2.EST[P2.MDLY]


def test_positive_send_ping_pongs_and_negative_keeps_the_image():
    x = np.zeros((4800, 2))
    x[0] = [0.5, 0.0]                                                      # left only
    pp, _ = _run("dly", [4, 127, 64, 0, 127, 0, 0, 0], x)
    st, _ = _run("dly", [4, 0, 64, 0, 127, 0, 0, 0], x)
    # ping-pong: the echoes alternate sides; stereo: they stay left
    l1, r1 = abs(pp[1500, 0]), abs(pp[1500, 1])
    l2, r2 = abs(pp[3000, 0]), abs(pp[3000, 1])
    assert (l1 > 4 * r1 and r2 > 4 * l2) or (r1 > 4 * l1 and l2 > 4 * r2)
    assert abs(st[1500, 0]) > 0.02 and abs(st[1500, 1]) < 1e-3 and abs(st[3000, 1]) < 1e-3


def test_feedback_64_holds_the_echoes():
    x = np.zeros((6400, 2))
    x[0] = [0.5, 0.5]
    y, _ = _run("dly", [4, 0, 64, 0, 127, 0, 0, 0], x)
    e = [abs(y[k * 1500, 0]) for k in (1, 2, 3, 4)]
    assert e[0] > 0.02 and all(0.8 * e[0] < v < 1.25 * e[0] for v in e)


@pytest.mark.parametrize("p,tempo", [([1, 127, 127, 127, 0, 0, 0, 0], TEMPO_120), ([127, 0, 127, 0, 127, 0, 0, 0], TEMPO_120),
                                     ([0, 64, 127, 64, 64, 0, 0, 0], TEMPO_120),
                                     ([1, 127, 127, 127, 0, 0, 0, 0], 300 * 120)])    # the fastest: 64 words a sample at most
def test_the_delay_is_bounded_at_its_corners(p, tempo):
    rng = np.random.default_rng(5)
    x = np.clip(rng.standard_normal((3200, 2)) * 0.7, -0.99, 0.99)
    y, cost = _run("dly", p, x, tempo=tempo)
    assert np.all(np.isfinite(y)) and np.max(np.abs(y)) < 8.0 * 4
    assert 2 * cost <= P2.EST[P2.MDLY]

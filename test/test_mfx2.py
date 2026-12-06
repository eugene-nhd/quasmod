"""v0.637: the Monomachine effects ported from its DSP (dnfw.mfx2, docs/v0636-mnm-fx-port.md).

What the SHARC runner cannot say on its own (its mfx2 step holds the assembled code to the DSL's run,
bit for bit): that the DSL's run is the Monomachine's effect. Each effect's DSL, run at 44.1 kHz, is held
to the model lifted from the Monomachine OS 1.32B DSP code (research/mnmfx/*_ref.py, each checked against
that code running in dsp56kEmu) on a tone-and-noise signal, at several settings including the extremes.
Then, at 48 kHz (the DN2's build): every effect bounded and finite at every corner of its knobs; CHORUS's
feedback reaching the Monomachine's full range (the owner's "100 % should sound like 120"); the track
loop's parameter map and the effects' start values; the deadline (dnfw.mfx2.program.deadline) in the
emitted code; what a block costs.
"""
from __future__ import annotations

import hashlib
import math
import pathlib
import struct
import sys

import numpy as np
import pytest

from dnfw.mfx import pages as PG
from dnfw.mfx2 import chorus as CH, flanger as FL, phaser as PH, program as P, reverb as RV
from dnfw.perc.dsl import Mem, Prog, bits, f32, flt

ROOT = pathlib.Path(__file__).resolve().parents[1]
MNMFX = ROOT / "research" / "mnmfx"
sys.path.insert(0, str(MNMFX))
mem_pkl = ROOT.parent / "mnm-research" / "mnmre" / "mem.pkl"
needs_refs = pytest.mark.skipif(not mem_pkl.exists(), reason="the MnM research kit (mnm-research/mnmre/mem.pkl) is missing")


def sig(blocks, seed=1, rate=44100.0):
    t = np.arange(blocks * 16) / rate
    rng = np.random.default_rng(seed)
    x = np.stack([0.4 * np.sin(2 * np.pi * 440 * t) + 0.1 * rng.standard_normal(len(t)),
                  0.4 * np.sin(2 * np.pi * 663 * t) + 0.05 * rng.standard_normal(len(t))], 1)
    return np.clip(x, -0.99, 0.99)


def _init(mod, mem, L, state, p, rate):
    r = rate / 44100.0
    if mod is CH:
        mem.put(state + 4 * CH.S["c"], bits(-1.0))
        mem.put(state + 4 * CH.S["x1"], bits(-1.0))
        mem.put(state + 4 * CH.S["base"], bits(f32(math.floor(-7.75 * p[0] * r) if r == 1 else -7.75 * p[0] * r)))
    elif mod is FL:
        mem.put(state + 4 * FL.S["c"], bits(-1.0))
        mem.put(state + 4 * FL.S["x1"], bits(-1.0))
        a, b = FL.base_target(r)
        mem.put(state + 4 * FL.S["base"], bits(f32(math.floor(-1021 * p[0] / 128) - 3 if r == 1 else f32(p[0] * a) + b)))
    elif mod is PH:
        mem.put(state + 4 * PH.S["c"], bits(-1.0))
        mem.put(state + 4 * PH.S["x1"], bits(-1.0))
    else:
        for i in range(RV.NL):
            mem.put(state + 4 * RV.S[f"l{i}w"], L.l_wp[i])


def run_dsl(mod, p, rate, x, knobs=None):
    """the effect's DSL in run mode, one MnM block (16 stereo samples) a call, on X (n x 2, the MnM's
    +-1); -> (y, steps a block, the outputs' sha256). KNOBS(b): the eight cells for block b, when they
    move (an LFO's or a p-lock's), else P throughout"""
    SCR, TAB, STATE, LINES, TB = 0x100000, 0x110000, 0x102000, 0x200000, 0x300000
    mem = Mem()
    if mod is CH:
        from dnfw.mnm import rom
        L = CH.Layout(SCR, TAB, rate)
        for i, v in enumerate(CH.lpk_table(rate, rom.words(0x144AC7, 128))):
            mem.put(TAB + 4 * i, bits(v))
        mem.put(L.C["lineL"], LINES)
        mem.put(L.C["lineR"], LINES + 4 * (CH.N + 4))
    elif mod is FL:
        L = FL.Layout(SCR, rate)
        mem.put(L.C["lineL"], LINES)
        mem.put(L.C["lineR"], LINES + 4 * (FL.N + 8))
    elif mod is PH:
        L = PH.Layout(SCR, rate)
    else:
        import reverb_ref
        L = RV.Layout(SCR, TAB, 0, rate)
        mem.put(L.C["room"], LINES)
        for i, v in enumerate(RV.tables(reverb_ref.word, rate)):
            mem.put(TAB + 4 * i, bits(v))
    for k in range(8):
        mem.put(L.C[f"P{k}"], bits(float(p[k]) if k < 7 else 64.0))
    _init(mod, mem, L, STATE, p, rate)
    pr = Prog("run", mem=mem)
    lev = mod.LEVEL
    y = np.zeros_like(x)
    h = hashlib.sha256()
    for b in range(len(x) // 16):
        for n in range(16):
            mem.put(TB + 4 * n, bits(f32(x[b * 16 + n, 0] * lev)))
            mem.put(TB + 4 * (32 + n), bits(f32(x[b * 16 + n, 1] * lev)))
        if knobs is not None:
            for k, v in enumerate(knobs(b)):
                mem.put(L.C[f"P{k}"], bits(float(v)))
        pr.i[2], pr.i[0] = STATE, TB
        mod.block(pr, L)
        for n in range(16):
            wl, wr = mem.get(TB + 4 * n), mem.get(TB + 4 * (32 + n))
            h.update(struct.pack("<II", wl, wr))
            y[b * 16 + n, 0] = flt(wl) / lev
            y[b * 16 + n, 1] = flt(wr) / lev
    return y, pr.steps / (len(x) // 16), h.hexdigest()


def snr(ref, got):
    err = got - ref
    return 10 * np.log10(np.sum(ref ** 2) / max(np.sum(err ** 2), 1e-30))


# (settings DEL/CNTR/DEC .. LP, INP 64), the floor in dB: v0.637, 3 dB under what each measures. The
# rest is float32 against the chip's 24-bit words; CHORUS's and FLANGER's own LFO, a magic circle the chip
# runs in 48-bit accumulators saturating at +-1 (SR.SM), drifts from the DSL's float32 one most where it
# saturates (SPD high): CHORUS at SPD 127 is 145 dB for its first hundred blocks, about 20 dB for the
# next hundred, then back over 40 (the deviation is the LFO's phase, not the effect's structure)
CASES = {
    # LP below 127 deliberately filters the DN2's audible wet now. Compare the
    # donor at full-open LP; the independent spectral test covers the new range.
    "chorus": [([64, 64, 64, 127, 0, 127, 127, 64], 55.0), ([100, 127, 90, 127, 127, 127, 127, 64], 36.0),
               ([10, 30, 127, 100, 0, 30, 127, 64], 21.0)],
    "flanger": [([64, 64, 64, 127, 45, 127, 0, 64], 35.0), ([100, 127, 90, 127, 127, 127, 0, 64], 30.0),
                ([10, 30, 127, 100, 0, 30, 40, 64], 40.0)],
    "phaser": [([64, 64, 64, 127, 45, 127, 0, 64], 74.0), ([100, 127, 90, 127, 127, 127, 0, 64], 60.0),
               ([0, 0, 0, 127, 127, 0, 0, 64], 98.0)],
    "reverb": [([64, 2, 127, 32, 0, 127, 0, 64], 117.0), ([100, 30, 127, 127, 20, 100, 0, 64], 108.0),
               ([127, 10, 90, 64, 127, 10, 0, 64], 115.0)],
}
# v0.637: the DN2's own build (48 kHz), as v0.636 left it, bit for bit: every output word's sha256 over
# 300 MnM blocks (330 for REVERB: past its 256 blocks of start-up). The CPU work (fewer instructions)
# keeps every arithmetic step, so it must keep every bit
GOLD = {
    # T6 captures at full-open LP; lower LP is now an intentional wet filter.
    ("chorus", (64, 127, 127, 127, 127, 127, 127, 64)): "5edc531af4b826bf3b34658de02295ef14823599976ae5b98ec7ab74e727ac63",
    ("chorus", (10, 30, 100, 90, 20, 100, 127, 64)): "2ecf95a87ca00891c43526ade9a3731ba5079bac3543a1174f389a1014b293d9",
    ("flanger", (64, 127, 127, 127, 127, 127, 64, 64)): "88c36429db66c65626d8cef8218efbbf1d4b8689ff89eb24947ca791bf8602be",
    ("flanger", (10, 30, 100, 90, 20, 100, 30, 64)): "77d017f3116e2d2c49fbd6b0e4abbe1bc9c813e9d1009a94970363dca974d27d",
    ("phaser", (64, 127, 127, 127, 127, 127, 64, 64)): "28677ec0b8bad6e5f60c9bffb3d961b9a0814444c6736ed98a25ca72d95590fd",
    ("phaser", (10, 30, 100, 90, 20, 100, 30, 64)): "1ecf0718dc93ac932741983c8e7e693a2e06d4dc450be2cd94d41cba9c335367",
    ("reverb", (64, 127, 127, 127, 127, 127, 64, 64)): "6e5d9378d388283d0baa4f2295aa8fced2d558271d7feec5bde5459a973b7576",
    ("reverb", (10, 30, 100, 90, 20, 100, 30, 64)): "e6c6b622db4a37f511c4ffb4b06ab787f98d4520911306f45764b6bee9273e8a",
}
MODS = {"chorus": CH, "flanger": FL, "phaser": PH, "reverb": RV}


def _ref(name):
    if name == "chorus":
        import chorus_ref
        return chorus_ref.Chorus()
    if name == "flanger":
        import flanger_ref
        return flanger_ref.Flanger()
    if name == "phaser":
        import phaser_ref
        return phaser_ref.Phaser()
    import reverb_ref
    return reverb_ref.Reverb()


@needs_refs
@pytest.mark.parametrize("name,k", [(n, k) for n in CASES for k in range(3)])
def test_the_port_is_the_monomachines_effect_at_441(name, k):
    p, floor = CASES[name][k]
    blocks = 360 if name != "reverb" else 420
    x = sig(blocks)
    y, _, _ = run_dsl(MODS[name], p, 44100.0, x)
    e = _ref(name).run(x, p)
    s = slice((150 if name != "reverb" else 300) * 16, None)
    got = snr(e[s], y[s])
    assert got >= floor, (name, p, round(got, 1))


CORNERS = [[a, b, c, d, e, f, g, 64] for a in (0, 127) for b in (0, 127) for c in (0, 127)
           for d in (127,) for e in (0, 127) for f in (0, 127) for g in (0, 127)][::5]


@pytest.mark.parametrize("name", list(MODS))
def test_bounded_and_finite_at_every_corner_at_48k(name):
    x = sig(120, seed=3, rate=48000.0) * 2.0           # a hot input, past the MnM's full scale
    x = np.clip(x, -1.5, 1.5)
    for p in CORNERS:
        y, _, _ = run_dsl(MODS[name], p, 48000.0, x)
        assert np.all(np.isfinite(y)), (name, p)
        assert np.max(np.abs(y)) <= 8.0, (name, p, float(np.max(np.abs(y))))


@needs_refs
def test_chorus_feedback_reaches_the_monomachines_full_range():
    """The owner: "Feedback at 100% should sound like it's at 120" (v0.632 stopped at 0.9). FB 127 feeds
    the line back at the Monomachine's own gain, -(127/128 + 0.0077) ~ -1.0: the DSL's ring (the wet
    signal's energy after the input stops) at FB 127 matches the chip model's, and is far past FB 90's."""
    blocks = 300
    x = sig(blocks)
    x[100 * 16:] = 0.0
    tails = {}
    for fb in (90, 127):
        p = [64, 64, 64, 127, fb, 127, 127, 64]
        y, _, _ = run_dsl(CH, p, 44100.0, x)
        e = _ref("chorus").run(x, p)
        s = slice(110 * 16, 300 * 16)
        tails[fb] = (float(np.sqrt(np.mean(y[s] ** 2))), float(np.sqrt(np.mean(e[s] ** 2))))
    assert abs(tails[127][0] - tails[127][1]) <= 0.05 * tails[127][1], tails
    assert abs(tails[90][0] - tails[90][1]) <= 0.05 * tails[90][1], tails
    assert tails[127][0] > 1.25 * tails[90][0], tails                 # FB 127 rings on longer than FB 90


def test_the_track_loop_reads_the_pages_cells_in_the_monomachines_order():
    # page 1's cells A..G, as the DSP reads them, are the records dnfw.mfx.pages names the effect's
    ids = (PG.ATK, PG.DEC, PG.SUS, PG.REL, PG.FREQ, PG.RESO, PG.TYPE)
    cells = (0x1F0, 0x1F4, 0x1F8, 0x1FC, 0x1CC, 0x1D0, 0x1C8)
    assert P.R_CELLS[:7] == cells
    want = {P.CHORUS: ("DEL", "DEP", "SPD", "MIX", "FB", "WID", "LP"),
            P.FLANGER: ("DEL", "DEP", "SPD", "MIX", "FB", "WID", "-"),
            P.PHASER: ("CNTR", "DEP", "SPD", "MIX", "FB", "WID", "-"),
            P.REVERB: ("DEC", "DAMP", "GATE", "MIX", "HP", "LP", "-")}
    for t, names in want.items():
        assert tuple(PG.SETS[t][i][1] for i in ids) == names
        assert PG.SETS[t][PG.RSET][1] == "TRIG"
    # no TYPE on any effect's page (v0.637, the owner)
    assert all(PG.SETS[t].get(PG.TYPE, ("", "-"))[1] != "TYPE" for t in PG.SETS)


def test_an_effect_starts_at_the_monomachines_values_wid_127_trig_on():
    for t in (P.CHORUS, P.FLANGER, P.PHASER, P.REVERB):
        v = {**PG.START[t], **PG.START_ALL}
        assert v[PG.RSET] == 1 and v[PG.RESO] == 127 and v[PG.WDTH_ID] == 127 and v[PG.BASE_ID] == 0
    assert PG.START[P.CHORUS] == {PG.ATK: 64, PG.DEC: 64, PG.SUS: 64, PG.REL: 127, PG.FREQ: 0, PG.RESO: 127, PG.TYPE: 127}
    assert PG.START[P.REVERB][PG.ATK] == 64 and PG.START[P.REVERB][PG.DEC] == 2 and PG.START[P.REVERB][PG.REL] == 32
    assert PG.START[P.FLANGER][PG.FREQ] == 45 and PG.START[P.PHASER][PG.FREQ] == 45
    hdr = PG.c_header()
    assert "mfx_start_ids" in hdr and "#define MFX_START_N 14" in hdr      # v0.638: + page 2's DEL KEY.T BW.RT (MNM F+D)
    assert PG.START[P.MCHN] == {**PG.START[P.MFILT], PG.EDEL: 64, PG.KEYT: 28, PG.BWRT: 0}


def test_the_deadline_is_in_the_code():
    import gen_mfx2_asm as G2      # noqa: PLC0415
    text = P.program(G2.layout())
    code = [ln.split("//")[0].strip() for ln in text.splitlines()]
    # Both F+D kinds keep their own admission check before the shared audio instructions.
    assert set(P.EST) == set(P.OURS) and P.EST[P.MCHN] < P.EST[P.MCHN2]
    assert code.count("R8 = EMUCLK;") == len(P.OURS)
    assert code.count("R10 = EMUCLK;") == 1                 # the effects' end (MFX_REL, for the record)
    from dnfw.perc import guard as G
    # v0.637 (the owner's unit: every effect dry): the effects' time is counted from their own entry,
    # not from MARK0, which is a frame old where they run on the instrument
    assert code.count("R11 = EMUCLK;") == 1 and f"DM({G.MFX_ENTRY:#x}) = R11;" in text
    assert "MARK0" not in text and f"{G.MARK0:#x}" not in text.lower()
    # The intervening guard word belongs to completed-page telemetry in v0.647.
    assert G.MFX_ENTRY - G.MFX_DL == 8
    for w in (G.MFX_DL, G.MFX_SKIPS, G.MFX_POST, G.MFX_REL, G.MFX_ENTRY):
        assert G.GUARD <= w < G.END <= 0x2DE100
    assert f"DM({G.MFX_DL:#x}) = R10;" in text
    committed = (ROOT / "csrc" / "waverider" / "sharc" / "mfx2.asm").read_text()
    assert [ln.split("//")[0].strip() for ln in committed.splitlines() if "EMUCLK" in ln] == \
        ["R11 = EMUCLK;"] + ["R8 = EMUCLK;"] * len(P.OURS) + ["R10 = EMUCLK;"]


sys.path.insert(0, str(ROOT / "scripts"))


@needs_refs
@pytest.mark.parametrize("name,p", sorted(GOLD))
def test_the_48k_build_is_v0636s_bit_for_bit(name, p):
    x = sig(300 if name != "reverb" else 330, seed=7, rate=48000.0)
    _, _, h = run_dsl(MODS[name], list(p), 48000.0, x)
    assert h == GOLD[(name, p)]


@pytest.mark.parametrize("name,limit", [("chorus", 5000), ("flanger", 4850), ("phaser", 5300), ("reverb", 11700)])
def test_what_an_mnm_block_costs(name, limit):
    x = sig(40, rate=48000.0)
    _, steps, _ = run_dsl(MODS[name], [64, 127, 127, 127, 127, 127, 64, 64], 48000.0, x)
    assert steps < limit, (name, steps)


def test_chorus_lowpass_filters_the_wet_without_feedback_and_keeps_full_open():
    n = 320 * 16
    t = np.arange(n) / 48000.0
    x = np.stack([0.3 * np.sin(2 * np.pi * 100 * t),
                  0.3 * np.sin(2 * np.pi * 6000 * t)], axis=1)
    y = {}
    for lp in (64, 127):
        y[lp], _, h = run_dsl(CH, [10, 0, 0, 127, 0, 0, lp, 64], 48000.0, x)
        if lp == 127:
            # Captured on unchanged T6, with a settled, non-silent wet signal.
            assert h == "d6d09b62854483b724f7fa9ae7026399a701265546c5ab8a1828348f7e51aa8f"
    rms = {lp: np.sqrt(np.mean(v[-1024:] ** 2, axis=0)) for lp, v in y.items()}
    ratio = rms[64] / rms[127]
    assert ratio[0] > 0.8, ratio  # 100 Hz is kept.
    assert ratio[1] < 0.2, ratio  # 6 kHz is audibly attenuated at FB 0.


def test_chorus_lowpass_keeps_the_dry_words():
    x = sig(160, rate=48000.0)
    hashes = [run_dsl(CH, [10, 30, 70, 0, 64, 100, lp, 64], 48000.0, x)[2]
              for lp in (0, 64, 127)]
    assert len(set(hashes)) == 1


@pytest.mark.parametrize("knobs,want", [
    ([64, 127, 127, 127, 127, 127, 64, 64], "89b58dbcaf89e3b9ebf3803dd5f75719a4e598fea95f106710355adeb72f80b4"),
    ([10, 30, 100, 90, 20, 100, 30, 64], "fb72ecc66bcab2a4ee3895b9b278f5478d76a3567a66c21bceba4e99bf79e513"),
])
def test_chorus_lowpass_keeps_t6_feedback_state(monkeypatch, knobs, want):
    """LP changes the heard wet, not the oscillators, feedback or delay lines.
    These complete state/line hashes were captured from T6's source before the fix."""
    block, seen = CH.block, []

    def capture(p, layout):
        block(p, layout)
        seen[:] = [p.mem]
    monkeypatch.setattr(CH, "block", capture)
    run_dsl(CH, knobs, 48000.0, sig(300, seed=7, rate=48000.0))
    addresses = list(range(0x102000, 0x102000 + 4 * CH.STATE_WORDS, 4))
    addresses += list(range(0x200000, 0x200000 + 8 * (CH.N + 4), 4))
    actual = hashlib.sha256(b"".join(struct.pack("<I", seen[0].get(a)) for a in addresses)).hexdigest()
    assert actual == want


@pytest.mark.parametrize("name", ["chorus", "flanger", "phaser"])
def test_speed_zero_holds_the_sweep_still(name):
    """v0.640 (owner, 2026-11-24: "when it's set to zero ... they kept moving anyway, such as the flanger
    and the phaser"): SPD 0 is no sweep. One instance a track now (dnfw.mfx2.program), so no voices'
    instances frozen at different places either; the effect's own output, a steady tone in, is steady"""
    mod = {"chorus": CH, "flanger": FL, "phaser": PH}[name]
    p = [64, 127, 0, 127, 64, 127, 127]
    n = 48000 // 2 // 16 * 16
    t = np.arange(n) / 48000.0
    x = np.stack([0.3 * np.sin(2 * np.pi * 300 * t)] * 2, 1)
    y, _steps, _h = run_dsl(mod, p, 48000.0, x)
    blk = 16 * 60
    seg = [float(np.sqrt(np.mean(y[i:i + blk, 0] ** 2))) for i in range(n // 2, n - blk, blk)]
    assert max(seg) - min(seg) < 1e-3 * max(seg), seg


@pytest.mark.parametrize("name", list(MODS))
def test_knobs_moved_every_block_stay_bounded_and_finite(name):
    """v0.640 (owner, 2026-11-24: "stress test the filter parameters with LFOs"): every cell, INP too, moved
    every block at once, as the fastest LFO or a p-lock on every step would -- random values, then a square
    wave slamming each from 0 to 127 and back, then a slow sine -- on a hot input: finite throughout,
    bounded (INP up to x4 in), and with the input gone the output no larger than with it."""
    rng = np.random.default_rng(7)
    rand = rng.integers(0, 128, size=(80, 8))

    def knobs(b):
        if b < 80:
            return [int(v) for v in rand[b]]
        if b < 160:
            return [127 * ((b + k) & 1) for k in range(8)]
        return [int(63.5 + 63.5 * math.sin(2 * math.pi * (b / 40.0 + k / 8.0))) for k in range(8)]
    x = np.clip(sig(240, seed=5, rate=48000.0) * 2.0, -1.5, 1.5)
    x[200 * 16:] = 0.0                                  # then silence
    y, _, _ = run_dsl(MODS[name], [64] * 8, 48000.0, x, knobs=knobs)
    assert np.all(np.isfinite(y)), name
    loud = float(np.max(np.abs(y[:200 * 16])))
    assert loud <= 40.0, (name, loud)
    assert float(np.max(np.abs(y[215 * 16:]))) <= loud, name

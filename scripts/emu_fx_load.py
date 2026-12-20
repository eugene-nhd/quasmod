"""v0.645: a routed FX chain on the DSP, timed as the unit times it (owner, 2026-11-27: "The Digitakt instrument
plays correctly on its own. A bitcrushing-like artifact appears when I route it through the Monomachine filter.
When I added reverb, CPU usage reached 85% ... Record when the artifact first appears, the peak CPU load, and the
overrun count for each configuration").

    python scripts/emu_fx_load.py --image ../Digitone_II_OS1.11.syx [--blocks 120] [--only C0,C1] [--json OUT]

The SHARC runner's clock (EMUCLK) stands still, so there the frame-time guard always plays every voice and the
effects' deadline never leaves a track dry. Here every read of it in our code (block_count's MARK, the voices'
guard, our end mark, the effects' deadline, in_time and finish) gets the block's start plus the cost so far, on
the memory clock of the runner's stress step (cycles = instructions + 0.9 x (4 x L2 + 10 x DDR) accesses, the
weights calibrated on the unit's silent frame, 416,000 of 666,667 cycles: docs/timing-model.md), and the stock's
tail after our voices is handed to the guard each block as idle_load would measure it on the unit (TAIL: the
block's busy end less our voices' end). The guard and the effects then decide as on the instrument.

Each configuration is run twice: on the timed clock and with the clock still (the reference: nothing is ever left
out). A block whose voices' lanes differ between the two is one where the timing changed the sound: the guard left
a voice out (its block silent) or the effects' deadline left a track dry (its effect skipped). Per configuration:
the first such block (the artifact's onset), how many, the estimated DSP load a block (peak and mean, of the
frame), the frame overruns (a block's work past the frame), the voices left out (guard.SKIPS) and the tracks left
dry (guard.MFX_SKIPS). Also, with the clock still: what each target received against what its source sent (the
routing's level and alignment: a sample-rate mismatch or an overlap would show here), and every DDR word our
effects pass wrote, against the rooms it may write (an overrun of a line would show here).

The passage: track 1 an ONESHOT on SAMP 4 (the BEAT sample the runner's sampler steps use), a note every 40
blocks from block 1; the FX tracks (the FX machine) noted with it, so their AMP is open; every other track MIDI.
Measures, never a verdict on the instrument: the unit's meter (FUNC held on a Monomachine page) is the measure.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import re
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))

import sharc_waverider_m5 as R                     # noqa: E402
from sharc_waverider_m5 import fx, m1, m2, m3, m4, dsp, FR, SM   # noqa: E402
from dnfw.perc import guard as G                   # noqa: E402
from dnfw.perc import program as PP                # noqa: E402
from dnfw.mfx2 import program as P2                # noqa: E402
from dnfw.mfx import fxmachine as FXM              # noqa: E402

P = 666_667
MEM_SCALE = float(os.environ.get("DNFW_MEM_SCALE", "0.9"))
BLOCK = 32
NOTE_EVERY = 40
ONE = SM.TYPE_OF["ONESHOT"]
MIDI = 4

# the FLTR page's cells A..H (0..127) for each effect, as a user would set them
OPEN_FILT = dict(a=0, b=127, c=0, d=0, e=0, f=127, g=64, h=64)     # MNM FILT open: BASE 0, WDTH 127, no Q
FILT = dict(a=24, b=56, c=0, d=70, e=0, f=127, g=64, h=64)          # a band with a resonant top
REVERB = dict(a=100, b=40, c=127, d=110, e=10, f=90, h=64)
CHORUS = dict(a=64, b=90, c=100, d=100, e=110, f=64, g=40, h=64)
FLANGER = dict(a=30, b=127, c=0, d=127, e=110, f=30, h=64)
PHASER = dict(a=70, b=100, c=80, d=100, e=20, f=90, h=100)

# name -> (what it is, {track: (filter type, cells)}, routes {source: [targets]}). The FX tracks are 4..8: in
# this harness the stock chain zeroes voices 1..3's blocks while track 0 holds the ONESHOT (each voice v is
# given track v here; routed audio reached voice 4's amp and not voices 1 or 2's, 2026-11-27), so they are
# left free, as the runner's routing steps leave them
FX1, FX2, FX3, FX4, FX5 = 4, 5, 6, 7, 8
CONFIGS = {
    "C0": ("the Digitakt ONESHOT alone (the baseline)", {}, {}),
    "C1": ("ONESHOT -> FX track with MnM Filter", {FX1: (P2.MFILT, FILT)}, {0: [FX1]}),
    "C1o": ("ONESHOT -> FX track with MnM Filter wide open (should pass the sound as it is)",
            {FX1: (P2.MFILT, OPEN_FILT)}, {0: [FX1]}),
    "C2": ("ONESHOT -> MnM Filter -> FX track with Reverb", {FX1: (P2.MFILT, FILT), FX2: (P2.REVERB, REVERB)},
           {0: [FX1], FX1: [FX2]}),
    "C3": ("ONESHOT -> FX track with MnM F+D (filter, then delay)", {FX1: (P2.MCHN, FILT)}, {0: [FX1]}),
    "C4": ("ONESHOT -> MnM Filter -> Chorus -> Flanger -> Phaser -> Reverb (a long chain)",
           {FX1: (P2.MFILT, FILT), FX2: (P2.CHORUS, CHORUS), FX3: (P2.FLANGER, FLANGER), FX4: (P2.PHASER, PHASER),
            FX5: (P2.REVERB, REVERB)}, {0: [FX1], FX1: [FX2], FX2: [FX3], FX3: [FX4], FX4: [FX5]}),
}
# v0.645: the same chains in a fuller project -- stock FM Tone tracks playing with the ONESHOT (tracks 9..), the
# load a pattern of more tracks adds: where the guard and the effects' deadline start to leave things out
# (v0.645: the FM tracks are those the chain leaves free, below VOICES (13): 9.. ran past track 16 for eight)
for _n, _k in (("C2+4FM", 4), ("C2+6FM", 6), ("C2+8FM", 8), ("C4+4FM", 4)):
    _w, _f, _r = CONFIGS[_n.split("+")[0]]
    _free = [t for t in range(9, 13) if t not in _f] + [t for t in range(1, 9) if t not in _f]   # (13: VOICES)
    CONFIGS[_n] = (f"{_w}, with {_k} FM Tone tracks playing", _f, _r, {t: 0 for t in _free[:_k]})
# v0.645: in this harness only voices 0, 4, 8 and 12 have their chain set up (the snapshot's engine: the others'
# DC blocker and amp state are zero, so whatever they carry is silent after the chain): the audio paths are
# checked on those voices, the load on any. C5: the FX track on three voices, each of its notes on the next one
# (the unit's dynamic allocation: a new note, a new voice), the routed audio moving with its newest
CONFIGS["C2v"] = ("ONESHOT -> MnM Filter -> Reverb, on voices 4 and 8", {4: (P2.MFILT, FILT), 8: (P2.REVERB, REVERB)},
                  {0: [4], 4: [8]})
CONFIGS["C4v"] = ("ONESHOT -> MnM Filter -> Chorus -> Reverb, on voices 4, 8 and 12",
                  {4: (P2.MFILT, FILT), 8: (P2.CHORUS, CHORUS), 12: (P2.REVERB, REVERB)}, {0: [4], 4: [8], 8: [12]})
CONFIGS["C5"] = ("ONESHOT -> FX track (MnM Filter open) playing on voices 4, 8, 12 in turn, a note each 40 blocks",
                 {4: (P2.MFILT, OPEN_FILT)}, {0: [4]}, None, {4: (4, 8, 12)})
# v0.645 (owner, 2026-11-27: "When a track is routed to FX, mute its direct output immediately and pass its audio
# to the destination. When the route is removed, restore the direct output immediately. Test both changes while
# audio is already playing and before another trig occurs"): the ONESHOT's one note (block 1) and the FX track's
# (block 1) sounding on, the route put in at block ROUTE_ON and taken out at ROUTE_OFF, no trig between
ROUTE_ON, ROUTE_OFF = 20, 60
# v0.645 (owner, 2026-11-27: "test the Mono Machine reverb with the routings on Digitakt instruments within (Sampler
# instruments)"): the Digitakt's sample machines into MnM Reverb. S1 the ONESHOT into an FX track with REVERB; S2 the
# ONESHOT and a REPITCH (voice 8, the same sample) both into it; S3 the ONESHOT with REVERB in its own filter slot,
# no route; S4 S1's route put in and taken out mid-note (R1's switch, through the reverb)
REPITCH = SM.TYPE_OF["REPITCH"]
CONFIGS["S1"] = ("ONESHOT -> FX track with MnM Reverb", {FX1: (P2.REVERB, REVERB)}, {0: [FX1]})
CONFIGS["S2"] = ("ONESHOT and REPITCH (voice 8) -> one FX track with MnM Reverb", {FX1: (P2.REVERB, REVERB)},
                 {0: [FX1], 8: [FX1]}, {8: REPITCH})
CONFIGS["S3"] = ("ONESHOT with MnM Reverb in its own filter slot (no route)", {}, {}, None, None,
                 {0: (P2.REVERB, REVERB)})
CONFIGS["S4"] = ("ONESHOT playing; the route to MnM Reverb put in at block 20, out at 60",
                 {FX1: (P2.REVERB, REVERB)}, lambda b: {0: [FX1]} if ROUTE_ON <= b < ROUTE_OFF else {})
# 0.648-t11 (owner, 2026-12-07: "I can't seem to chain more than four tracks at once ... ideally, I should be able to
# rack or route as many tracks as I want without issue"; options B1 + B2): long chains of the heavier effects, the
# ONESHOT into FX tracks 4.. in a row. Until 0.648-t10 a fifth MNM F+D (K5) was left dry every block at 0.77 load and
# three of five REVERBs ran. Checked (LONG): no overrun, no voice left out, no effect left dry once the chain is up
# (after SETTLE blocks: the effects' budget grows P/16 a frame from what they took, dnfw.mfx2.program.deadline)
_LONG_FX = (4, 5, 6, 7, 8, 9, 10, 11)
for _n, _k, _c, _cnt in (("K5", P2.MCHN2, FILT, 5), ("K8", P2.MCHN2, FILT, 8), ("KR6", P2.REVERB, REVERB, 6)):
    _ts = _LONG_FX[:_cnt]
    CONFIGS[_n] = (f"ONESHOT -> {_cnt} x { {P2.MCHN2: 'MnM F+D', P2.REVERB: 'Reverb'}[_k] } chained (0.648-t11)",
                   {t: (_k, _c) for t in _ts}, {0: [_ts[0]], **{a: [b] for a, b in zip(_ts, _ts[1:])}})
LONG = ("K5", "K8", "KR6")
SETTLE = 16
# 0.648-t15 (owner, 2026-12-09: "Main goal: No overruns"): projects past any the gate held, built to overload the frame.
# Six REVERBs chained (the longest reverb chain the route screen allows) with the six other tracks below 13 playing FM
# Tone (XR6F), WERP (XR6S) or three of each (XR6M); seven MNM F+D chained with five FM Tone tracks (XK7F); eight WERP
# voices besides the ONESHOT, into MnM Filter -> Reverb (XS8). The notes start in one block, again every 40 blocks.
# v0.648-t14 ran XR6F, XR6S and XR6M past the frame's end in 93, 68 and 68 of 96 blocks (peaks 1.036, 1.074, 1.05).
# Checked (OVERLOAD): no overrun, and every block at most OVERLOAD_PEAK of the frame. The voices left out and the
# effect tracks left dry are what the voices' guard and the effects' frame cap (dnfw.mfx2.program.deadline) give up
# to keep it there; they are reported, not limited
def _x_chain(kind, cells, tracks):
    return {t: (kind, cells) for t in tracks}, {0: [tracks[0]], **{a: [b] for a, b in zip(tracks, tracks[1:])}}


_X_WERP = SM.TYPE_OF["WERP"]
_xf, _xr = _x_chain(P2.REVERB, REVERB, (4, 5, 6, 7, 8, 9))
CONFIGS["XR6F"] = ("ONESHOT -> 6 x Reverb chained, 6 FM Tone tracks (0.648-t15)", _xf, _xr,
                   {t: 0 for t in (10, 11, 12, 1, 2, 3)})
CONFIGS["XR6S"] = ("ONESHOT -> 6 x Reverb chained, 6 WERP tracks (0.648-t15)", _xf, _xr,
                   {t: _X_WERP for t in (10, 11, 12, 1, 2, 3)})
CONFIGS["XR6M"] = ("ONESHOT -> 6 x Reverb chained, 3 FM Tone + 3 WERP tracks (0.648-t15)", _xf, _xr,
                   {10: 0, 11: 0, 12: 0, 1: _X_WERP, 2: _X_WERP, 3: _X_WERP})
_xf, _xr = _x_chain(P2.MCHN2, FILT, (4, 5, 6, 7, 8, 9, 10))
CONFIGS["XK7F"] = ("ONESHOT -> 7 x MnM F+D chained, 5 FM Tone tracks (0.648-t15)", _xf, _xr,
                   {t: 0 for t in (11, 12, 1, 2, 3)})
_xf, _xr = _x_chain(P2.MFILT, FILT, (4,))
_xf[5] = (P2.REVERB, REVERB)
_xr[4] = [5]
CONFIGS["XS8"] = ("ONESHOT -> MnM Filter -> Reverb, 8 WERP tracks (0.648-t15)", _xf, _xr,
                  {t: _X_WERP for t in (1, 2, 3, 6, 7, 8, 9, 10)})
# 0.648-t16: FX-DYNAMIX (P2.DYNAMIX), the Monomachine's compressor: cells A..H = ATK REL THRS MIX RAT GAIN RMS INP,
# compressing hard (THRS 40, RAT 100), a fast attack, make-up gain. D2 and D6: chains of 2 and 6 (its cost, as each
# effect's was measured for EST: the worst block's difference / 4); KD8: 8 chained, held as the other LONG chains
# (every effect runs every block once the chain is up); XD8F: 8 chained with 4 FM Tone tracks, held as OVERLOAD;
# CD: MnM Filter -> Dynamix -> Reverb, a chain as a user would make it, held as LIGHT
DYNAMIX = dict(a=20, b=60, c=40, d=127, e=100, f=30, g=0, h=64)
for _n, _cnt in (("D2", 2), ("D6", 6), ("KD8", 8)):
    _xf, _xr = _x_chain(P2.DYNAMIX, DYNAMIX, _LONG_FX[:_cnt])
    CONFIGS[_n] = (f"ONESHOT -> {_cnt} x MnM Dynamix chained (0.648-t16)", _xf, _xr)
LONG = LONG + ("KD8",)
_xf, _xr = _x_chain(P2.DYNAMIX, DYNAMIX, _LONG_FX)
CONFIGS["XD8F"] = ("ONESHOT -> 8 x MnM Dynamix chained, 4 FM Tone tracks (0.648-t16)", _xf, _xr,
                   {t: 0 for t in (12, 1, 2, 3)})
_xf, _xr = _x_chain(P2.MFILT, FILT, (4,))
_xf[5], _xf[6] = (P2.DYNAMIX, DYNAMIX), (P2.REVERB, REVERB)
_xr[4], _xr[5] = [5], [6]
CONFIGS["CD"] = ("ONESHOT -> MnM Filter -> MnM Dynamix -> Reverb (0.648-t16)", _xf, _xr)
# 0.648-t18 (owner, 2026-12-11: "add EQF, EQG, and SRR for the delay parameters"; option 2): MNM DLY (P2.MDLY), back
# in the FX list, its Monomachine EQ and SRR before the delay: cells A..E DTIM DSND DFB DBAS DWID, F EQF, G EQG, H INP,
# page 2's A SRR. A band boosted to the top (EQG 127) at a low EQF, INP at its top, SRR 0 (its slowest: every input
# sample a step of the SRR's first stage), a long feedback. M2 and M6: chains of 2 and 6 (its cost, as each effect's
# was measured for EST); KM8: 8 chained, held as the other LONG chains; XM8F: 8 chained with 4 FM Tone tracks, held
# as OVERLOAD; CM: MnM Filter -> MnM Delay -> Reverb, held as LIGHT
MDLY_EQS = dict(a=40, b=96, c=100, d=10, e=110, f=20, g=127, h=127, srr=0)
for _n, _cnt in (("M2", 2), ("M6", 6), ("KM8", 8)):
    _xf, _xr = _x_chain(P2.MDLY, MDLY_EQS, _LONG_FX[:_cnt])
    CONFIGS[_n] = (f"ONESHOT -> {_cnt} x MnM Delay (EQ and SRR) chained (0.648-t18)", _xf, _xr)
LONG = LONG + ("KM8",)
_xf, _xr = _x_chain(P2.MDLY, MDLY_EQS, _LONG_FX)
CONFIGS["XM8F"] = ("ONESHOT -> 8 x MnM Delay (EQ and SRR) chained, 4 FM Tone tracks (0.648-t18)", _xf, _xr,
                   {t: 0 for t in (12, 1, 2, 3)})
_xf, _xr = _x_chain(P2.MFILT, FILT, (4,))
_xf[5], _xf[6] = (P2.MDLY, MDLY_EQS), (P2.REVERB, REVERB)
_xr[4], _xr[5] = [5], [6]
CONFIGS["CM"] = ("ONESHOT -> MnM Filter -> MnM Delay (EQ and SRR) -> Reverb (0.648-t18)", _xf, _xr)
OVERLOAD = ("XR6F", "XR6S", "XR6M", "XK7F", "XS8", "XD8F", "XM8F")
OVERLOAD_PEAK = 0.97
ONCE = ("R1", "S4")                          # the configurations whose notes come once, at block 1
CONFIGS["R1"] = ("ONESHOT playing; the route to the FX track (MnM Filter open) put in at block 20, out at 60",
                 {4: (P2.MFILT, OPEN_FILT)}, lambda b: {0: [4]} if ROUTE_ON <= b < ROUTE_OFF else {})
VOICES = 13                                  # the voices tapped: the source and every FX track


def clock_sites() -> list[tuple[int, str]]:
    """every `Rn = EMUCLK;` of our code that runs in the per-block routine: (the sw of the next instruction, Rn)"""
    out = []
    for name in ("block_count", "perc", "smp", "va", "ping", "mfx2"):
        if not (R.SHARC / f"{name}.json").exists():   # quasmod 1.0: no mfx2 (the effects are out)
            continue
        spec = json.loads((R.SHARC / f"{name}.json").read_text(encoding="utf-8"))
        src = [ln.split("//", 1)[0].strip() for ln in (R.SHARC / f"{name}.asm").read_text().splitlines()]
        src = [c for c in src if c and not c.startswith(".") and not c.endswith(":")]
        offs = spec["instruction_offsets"]
        if len(offs) != len(src):
            raise SystemExit(f"{name}: {len(offs)} offsets, {len(src)} instructions")
        base = int(spec["load_sw"], 0) if isinstance(spec["load_sw"], str) else spec["load_sw"]
        for k, c in enumerate(src):
            m = re.fullmatch(r"R(\d+) = EMUCLK;", c)
            if m:
                out.append((base + offs[k + 1] // 2, f"R{m.group(1)}"))
    return out


def frames_for(sound, machines, fxt: dict, extra=None, own=None, once=False, self_fx=None):
    voice_of = {v: t for t, vs in (own or {}).items() for v in vs}
    once = once or os.environ.get("DNFW_FXLOAD_ONCE") == "1"

    def noted(b):
        return b == 1 if once else b % NOTE_EVERY == 1

    def fb(b):
        f = R.base_frame(sound, machines, t0=ONE, overrides=R.smp_words({SM.SAMP_REC: 4}),
                         trigger=noted(b))
        for t in range(1, 16):
            f.header(FR.MACHINE, t, MIDI)
        for t, m in (extra or {}).items():   # stock tracks playing with it (the project's other tracks)
            f.header(FR.MACHINE, t, m)
            if m in SM.TYPE_OF.values():     # (v0.645: a sample machine, on the same sample)
                f.sound(t, {**machines.get(1, {}), R.TUN1: R.TUN1_ZERO, **R.smp_words({SM.SAMP_REC: 4})})
            else:
                f.sound(t, machines.get(m, {}))
            if noted(b):
                f.trigger(t)
        for t, (ftype, cells) in (self_fx or {}).items():   # an effect in a playing track's own filter slot
            f.header(FR.FILTER, t, ftype)
            f.sound(t, R.mfx_settings(**cells))
        for t, (ftype, cells) in fxt.items():
            vs = (own or {}).get(t, (t,))
            for v in vs:                     # (the frame's slots are the voices': each of the track's its sound)
                f.header(FR.MACHINE, v, FXM.FX_TYPE)
                f.sound(v, {**machines.get(FXM.FX_TYPE, {}), **R.mfx_settings(**cells)})
                f.header(FR.FILTER, v, ftype)
            if noted(b):
                f.trigger(vs[(b // NOTE_EVERY) % len(vs)])
        for v in range(16):                  # each voice plays its own track (frame 0xa5a + 2v), or OWN's
            f.put(0xA5A + 2 * v, voice_of.get(v, v))
        return f.to_bytes()
    return fb


def run(init, sound, machines, name, blocks, timed, counts):
    what, fxt, routes, *more = CONFIGS[name]
    self_fx = more[2] if len(more) > 2 else None
    L = P2.dsp_layout()
    if callable(routes):                     # a route that changes while the passage plays (R1)
        recs = {}

        def rec_of(b):
            r_ = routes(b)
            key = repr(sorted(r_.items()))
            if key not in recs:
                recs[key] = R.route_words(r_) if r_ else [0] * P2.ROUTE_WORDS
            return recs[key]
    else:
        rec0 = R.route_words(routes) if routes else [0] * P2.ROUTE_WORDS

        def rec_of(b):
            return rec0
    sites = clock_sites()
    fb = frames_for(sound, machines, fxt, more[0] if more else None, more[1] if len(more) > 1 else None,
                    once=name in ONCE, self_fx=more[2] if len(more) > 2 else None)
    state = init
    rows, lanes_out, lanes_in, inj_seen, writes, coefs = [], [], [], [], {}, []
    pcs: dict[int, set] = {}
    after_total = [0]
    blk = {"b": 0, "in_pass": False}

    def quiet(fn):                           # a tap of ours: not counted as the DSP's own accesses
        def wrapped(r):
            on = counts["on"]
            counts["on"] = False
            try:
                fn(r)
            finally:
                counts["on"] = on
        return wrapped

    def cycles(r):
        return int(getattr(r, "steps_n", 0) + MEM_SCALE * (4 * counts["L2"] + 10 * counts["DDR"]))

    def base():
        return (blk["b"] + 1) * P

    def clock(reg):
        def at(r):
            if timed:
                r.state.uregs[fx.UREG_CODES[reg]] = fx.Const((base() + cycles(r)) & 0xFFFFFFFF)
        return at

    @quiet
    def at_dispatch(r):
        for k, w in enumerate(rec_of(blk["b"])):   # the route record, as the ColdFire's link keeps it
            m2.poke(r.state, L.routes + 4 * k, w)

    @quiet
    def at_perc(r):
        if timed:
            m2.poke(r.state, G.MARK0, base() & 0xFFFFFFFF)
            m2.poke(r.state, G.AFTER, after_total[0] & 0xFFFFFFFF)

    @quiet
    def at_entry(r):
        st = r.state
        if blk["b"] == 0:                    # the effects' rooms cleared and started (set up long before)
            from dnfw.perc.dsl import Mem as _Mem, Prog as _Prog
            from dnfw.mfx2 import reverb as _RV
            for t, (kind, _c) in {**fxt, **(self_fx or {})}.items():
                room = L.bufs + P2.BUF_STRIDE * t
                for k in range(P2.CLEAR.get(kind, 0)):
                    m2.poke(st, room + 4 * k, 0)
                m0 = _Mem(lambda a, st=st: m2.word(st, a) or 0)
                p0 = _Prog("run", mem=m0)
                p0.i[4] = PP.RECORDS + PP.RECORD_STRIDE * t
                P2.params(p0, L.ch.C)
                p0.i[2] = L.state + P2.STATE_STRIDE * t
                P2._init(p0, L, kind)
                for a in sorted(m0.w):
                    m2.poke(st, a, m0.get(a))
                if kind == P2.REVERB:        # v0.645: past its start-up fade (256 MnM blocks, 93 ms, the wet
                    m2.poke(st, L.state + P2.STATE_STRIDE * t + 4 * _RV.S["count"], 300)   # muted), as set up long before
        for k, w in enumerate(rec_of(blk["b"])):   # and here, where our pass reads it (as the runner's steps)
            m2.poke(st, L.routes + 4 * k, w)
        blk["in_pass"] = True
        lanes_in.append([[R.f32_of(m2.word(st, P2.LANES + 256 * v + 4 * k) or 0) for k in range(64)]
                         for v in range(VOICES)])
        inj_seen.append([[R.f32_of(m2.word(st, P2.injection_address(u) + 4 * k) or 0)
                          for k in range(BLOCK)] for u in range(VOICES)])

    @quiet
    def at_back(r):
        if not blk["in_pass"]:
            return
        blk["in_pass"] = False
        coefs.append([R.f32_of(m2.word(r.state, L.mc.C[k]) or 0) for k in ("gl", "kl", "gh", "kh")])
        lanes_out.append([[R.f32_of(m2.word(r.state, P2.LANES + 256 * v + 4 * k) or 0) for k in range(64)]
                          for v in range(VOICES)])

    hooks = {m3.DISPATCH: at_dispatch, dsp.PERC_SW: at_perc, dsp.MFX2_SW: at_entry, P2.RETURN: at_back,
             **R.lane_fix_hooks()}
    # where the block's time goes: the cost clock at each landmark (instructions and weighted accesses so far)
    marks = {}
    landmarks = {"dispatch": m3.DISPATCH, "perc": dsp.PERC_SW, "smp": dsp.SMP_SW, "va": dsp.VA_SW, "ping": dsp.PING_SW,
                 "rejoin": R.LOOP_RESUME, "voices_back": m3.DISPATCH_RETURN, "fx_in": dsp.MFX2_SW,
                 "fx_out": P2.RETURN, "mixer": R.MIX_FROM, "zero": P2.ZERO_SITE, "mixed": R.MIX_TO}

    def landmark(nm):
        def at(r):
            marks.setdefault(nm, cycles(r))
        return at
    # v0.645, a diagnostic only (never in the gate): DNFW_FXLOAD_LIMIT=<cycles> sets the guard's LIMIT as the sample
    # voices begin (after PERC's entry computed it): what the guard would do with that much time allowed
    force_limit = int(os.environ.get("DNFW_FXLOAD_LIMIT", "0") or 0)
    if force_limit and timed:
        def at_smp(r, _prev=hooks.get(dsp.SMP_SW)):
            if _prev:
                _prev(r)
            m2.poke(r.state, G.LIMIT, force_limit)
        hooks[dsp.SMP_SW] = at_smp
    for nm, sw in landmarks.items():
        hooks[sw] = (lambda f0, f1: lambda r: (f0(r), f1(r)))(hooks[sw], landmark(nm)) if sw in hooks else landmark(nm)
    for sw, reg in sites:
        hooks[sw] = (lambda f0, f1: lambda r: (f0(r), f1(r)))(hooks[sw], clock(reg)) if sw in hooks else clock(reg)

    # our pass's DDR writes, by 4 KB page (the rooms it may write: MFX2_BUF_DDR + BUF_STRIDE t)
    orig_w = fx._dm_write
    conc = sys.modules["sharc_core.memory"]._concrete_address

    # (v0.645: by our pass's own instructions only, the program counter in mfx2.asm's code: stock's chain writes its
    # own DDR, 0x804ad000.., and a window by landmarks alone counted those)
    if (R.SHARC / "mfx2.json").exists():
        spec2 = json.loads((R.SHARC / "mfx2.json").read_text(encoding="utf-8"))
        lo2 = int(spec2["load_sw"], 0) if isinstance(spec2["load_sw"], str) else spec2["load_sw"]
        hi2 = lo2 + spec2["instruction_offsets"][-1] // 2 + 8
    else:                                        # quasmod 1.0: no effects' pass, so none of its writes to count
        lo2 = hi2 = 0

    def wr(stt, address, width, value):
        if blk["in_pass"] and lo2 <= stt.pc_sw < hi2:
            a = conc(address)
            if a is not None and a >= 0x80000000:
                writes[a >> 12] = writes.get(a >> 12, 0) + 1
                ps = pcs.setdefault(a >> 12, set())
                if len(ps) < 8:
                    ps.add(stt.pc_sw)
        return orig_w(stt, address, width, value)
    patched = []
    for mod in list(sys.modules.values()):
        if getattr(mod, "_dm_write", None) is orig_w:
            patched.append(mod)
            mod._dm_write = wr
    t_start = time.perf_counter()
    try:
        for b in range(blocks):
            blk["b"] = b
            marks.clear()
            f = R.fixups(hooks)
            r = m4.unpack_call(state, fb(b))
            for k in ("L1", "L2", "DDR"):    # the block's accesses, from its start (as step 3c's whole block)
                counts[k] = 0
            counts["on"] = True
            res = fx.run(r, 8_000_000, f)
            counts["on"] = False
            if not (res[0] == "halt" and res[1].pc_sw == m4.UNPACK_RETURN):
                why = f"{res[1].reason} at {res[1].pc_sw:#x}" if res[0] == "halt" else f"{res[0]} at {res[1]:#x}"
                return {"ok": False, "blocks": b, "halt": why}
            end = int(res[2] + MEM_SCALE * (4 * counts["L2"] + 10 * counts["DDR"]))
            w = {k: m2.word(r.state, a) or 0 for k, a in (("mark", G.MARK), ("ours_end", G.OURS_END),
                                                           ("skips", G.SKIPS), ("mfx_skips", G.MFX_SKIPS),
                                                           ("limit", G.LIMIT), ("tail", G.TAIL),
                                                           ("mfx_entry", G.MFX_ENTRY), ("mfx_rel", G.MFX_REL),
                                                           ("skipmask", G.SKIPMASK), ("struck", G.STRUCK),
                                                           ("reserve", G.RESERVE), ("limit_perc", G.LIMIT_PERC),
                                                           ("cost_smp0", G.COST_SMP))}
            mark = (w["mark"] - base()) & 0xFFFFFFFF if timed else 0
            if timed:
                after_total[0] += max(0, end - mark)
            rows.append({"end": end, "load": round(end / P, 4), "instructions": res[2], "L2": counts["L2"],
                         "DDR": counts["DDR"], "skips": w["skips"], "mfx_skips": w["mfx_skips"],
                         "limit": w["limit"], "tail": w["tail"],
                         # v0.645 (the owner's persistent DSP OVERLOAD): the guard's bookkeeping, as the
                         # unit's idle packet would carry SKIPMASK (cumulative here: no packet clears it)
                         "skipmask": w["skipmask"], "struck": w["struck"], "reserve": w["reserve"],
                         "limit_perc": w["limit_perc"], "cost_smp0": w["cost_smp0"],
                         "ours_end": ((w["ours_end"] - base()) & 0xFFFFFFFF) if timed else None,
                         "effects": ((w["mfx_rel"]) & 0xFFFFFFFF) if timed else None,
                         "marks": dict(marks)})
            if name == "XM8F":
                # The per-block costs above are frozen before these host reads.
                rows[-1].update({k: m2.word(r.state, L.X[k]) or 0
                                 for k in ("injm", "ninj", "nblown")})
            state = r
    finally:
        for mod in patched:
            mod._dm_write = orig_w
    # the tracks' own float blocks (stock's TRACK_BUFFERS, DDR): our pass silences an FX machine's own sound there
    from dnfw.waverider import voice as _V
    track_blocks = []
    for t in range(16):
        a = conc(m2.word(state.state, _V.TRACK_BUFFERS + 4 * t) or 0)
        track_blocks.append(f"{a:#x}" if a else None)
    return {"ok": True, "what": what, "rows": rows, "lanes": lanes_out, "lanes_in": lanes_in, "inj": inj_seen,
            "track_blocks": track_blocks,
            "coefs": coefs,
            "ddr_pages_written": {f"{k << 12:#x}": n for k, n in sorted(writes.items())},
            "ddr_pcs": {f"{k << 12:#x}": [f"{x:#x}" for x in sorted(v)] for k, v in sorted(pcs.items())},
            "mfx2_code": [f"{lo2:#x}", f"{hi2:#x}"],
            "wall_s": round(time.perf_counter() - t_start, 1)}


def compare(tm, st, voices=range(VOICES)) -> dict:
    """the blocks where the timed run's lanes differ from the still run's"""
    diff = []
    for b, (x, y) in enumerate(zip(tm["lanes"], st["lanes"])):
        d = max((abs(p - q) for v in voices for p, q in zip(x[v], y[v])), default=0.0)
        ref = max((abs(q) for v in voices for q in y[v]), default=0.0)
        if d > 1e-6 * max(ref, 1e-3):
            diff.append(b)
    return {"first_block": diff[0] if diff else None, "blocks": len(diff),
            "first_ms": round(diff[0] * BLOCK / 48.0, 2) if diff else None}


def loads(rows) -> dict:
    ends = [r["end"] for r in rows[2:]]
    sk = [r["skips"] for r in rows]
    ms = [r["mfx_skips"] for r in rows]
    return {"peak_load": round(max(ends) / P, 3) if ends else None,
            "mean_load": round(sum(ends) / len(ends) / P, 3) if ends else None,
            "overruns": sum(1 for e in ends if e > P),
            "initial_voice_skips": sk[0] if sk else None,
            "initial_mfx_skips": ms[0] if ms else None,
            "voices_left_out": (sk[-1] - sk[0]) & 0xFFFFFFFF if sk else None,
            "tracks_left_dry": (ms[-1] - ms[0]) & 0xFFFFFFFF if ms else None,
            "peak_effects_cycles": max((r["effects"] or 0) for r in rows[2:]) if rows[2:] else None,
            "first_voice_skip_block": next((b for b in range(1, len(sk)) if sk[b] != sk[b - 1]), None),
            "first_dry_block": next((b for b in range(1, len(ms)) if ms[b] != ms[b - 1]), None)}


def routing_check(st, routes) -> dict:
    """with the clock still: each target's INJ against its source's lanes the block before ((L + R) / 2 at the
    hop gain: compared as a ratio and a lag), and its spread (a sample-rate mismatch, a missing or doubled
    block, or another track's audio in it would show)"""
    out = {}
    for s_, ts in routes.items():
        for t in ts:
            ratios, lags = [], []
            for b in range(2, len(st["lanes"]) - 1):
                # the source's lanes at our pass's entry (the pass then silences a routed source)
                src = [(l + r) / 2 for l, r in zip(st["lanes_in"][b - 1][s_][:32], st["lanes_in"][b - 1][s_][32:])]
                inj = st["inj"][b][t]
                e_s = sum(x * x for x in src)
                if e_s < 1e-12:
                    continue
                best = max(range(-3, 4), key=lambda k: abs(sum(src[n] * inj[n + k] for n in range(32)
                                                              if 0 <= n + k < 32)))
                lags.append(best)
                num = sum(x * y for x, y in zip(src, inj))
                ratios.append(num / e_s)
            out[f"{s_}->{t}"] = {"blocks": len(ratios), "lag_samples": sorted(set(lags)),
                                 "gain_min": round(min(ratios), 4) if ratios else None,
                                 "gain_max": round(max(ratios), 4) if ratios else None}
    return out


def routing_sum(st, routes) -> dict:
    """v0.645: a target fed by several sources (S2): its INJ against all of them at once, a least-squares gain a
    source a block ((L + R) / 2 of each at our pass's entry the block before): the gains (each should be the hop's
    one) and what no such sum explains (a missing, doubled or misplaced block would), in dB under INJ"""
    into: dict[int, list[int]] = {}
    for s_, ts in routes.items():
        for t in ts:
            into.setdefault(t, []).append(s_)
    out = {}
    for t, srcs in into.items():
        if len(srcs) < 2:
            continue
        gains, res, tot = [], 0.0, 0.0
        for b in range(2, len(st["lanes"]) - 1):
            xs = [[(l + r) / 2 for l, r in zip(st["lanes_in"][b - 1][s_][:32], st["lanes_in"][b - 1][s_][32:])]
                  for s_ in srcs]
            if any(sum(x * x for x in col) < 1e-12 for col in xs):
                continue
            y = st["inj"][b][t]
            a = [[col[n] for col in xs] for n in range(32)]
            g = _solve(a, y)
            gains.append(g)
            res += sum((yy - sum(gg * aa for gg, aa in zip(g, row))) ** 2 for row, yy in zip(a, y))
            tot += sum(yy * yy for yy in y)
        out[f"{'+'.join(map(str, srcs))}->{t}"] = {
            "blocks": len(gains),
            "gains_min": [round(min(g[k] for g in gains), 4) for k in range(len(srcs))] if gains else None,
            "gains_max": [round(max(g[k] for g in gains), 4) for k in range(len(srcs))] if gains else None,
            "residual_db": _db(res, tot) if gains else None}
    return out


def residual_open(st, dst=FX1) -> dict:
    """C1o: the FX track's lanes (the routed sound through a wide open MnM Filter) against the source's lanes a
    block earlier, a least-squares gain a block (so the FX voice's own AMP envelope and VOL drop out): what is
    left is what the path added (noise, crush, aliasing, a misplaced block); in dB under the signal, by block"""
    per = []
    for b in range(2, len(st["lanes"])):
        src = st["lanes_in"][b - 1][0]
        out = st["lanes"][b][dst]
        xs = [(src[n] + src[32 + n]) / 2 for n in range(32)]
        ys = [(out[n] + out[32 + n]) / 2 for n in range(32)]
        e = sum(x * x for x in xs)
        if e < 1e-10:
            continue
        g = sum(x * y for x, y in zip(xs, ys)) / e
        res = sum((y - g * x) ** 2 for x, y in zip(xs, ys))
        sig = g * g * e
        if sig > 1e-14:
            per.append((b, round(10 * math.log10(max(res, 1e-30) / sig), 1), round(g, 4)))
    if not per:
        return {"note": "the source was silent"}
    dbs = sorted(x[1] for x in per)
    return {"blocks": len(per), "residual_db_median": dbs[len(dbs) // 2], "residual_db_worst": dbs[-1],
            "worst_blocks": sorted(per, key=lambda x: -x[1])[:5], "gains": sorted({x[2] for x in per})[:3]
            + sorted({x[2] for x in per})[-3:]}


def exact_mfilt(st, t=FX1) -> dict:
    """v0.645: MNM FILT's output against an exact float64 run of the same filter (dnfw.mfx2.mnmchain filt_block:
    a trapezoidal state-variable LP, then HP, each channel, on the coefficients the DSP itself computed, read at
    our pass's return), from the FX track's input lanes, state carried block to block. What is left is what the
    DSP added (rounding: float32's, about -130 dB; a crush, a misplaced sample or a skipped block would be far
    above). In dB under the output, from block 2 (the effect up)"""
    def coefs(g, k):
        a1 = 1.0 / (1.0 + g * (g + k))
        return a1, g * a1, g * g * a1
    out = {}
    for ch in (0, 32):
        s1l = s2l = s1h = s2h = 0.0
        res = sig = 0.0
        for b in range(len(st["lanes"])):
            gl, kl, gh, kh = st["coefs"][b]
            al, ah = coefs(gl, kl), coefs(gh, kh)
            xs, ys = st["lanes_in"][b][t][ch:ch + 32], st["lanes"][b][t][ch:ch + 32]
            for x, y in zip(xs, ys):
                v3 = x - s2l
                v1 = al[0] * s1l + al[1] * v3
                v2 = s2l + al[1] * s1l + al[2] * v3
                s1l, s2l = 2 * v1 - s1l, 2 * v2 - s2l
                lp = v2
                v3 = lp - s2h
                v1 = ah[0] * s1h + ah[1] * v3
                v2 = s2h + ah[1] * s1h + ah[2] * v3
                s1h, s2h = 2 * v1 - s1h, 2 * v2 - s2h
                want = lp - kh * v1 - v2
                if b >= 2:
                    res += (y - want) ** 2
                    sig += y * y
        out[ch] = (res, sig)
    res, sig = sum(v[0] for v in out.values()), sum(v[1] for v in out.values())
    return {"residual_db": round(10 * math.log10(res / sig), 1) if res > 0 and sig > 0 else (-999.0 if sig > 0 else None)}


def _db(a, b):
    return round(10 * math.log10(a / b), 1) if a > 0 and b > 0 else None


def switch_check(sw, level=True) -> dict:
    """R1: the route in at ROUTE_ON and out at ROUTE_OFF, the notes sounding on, no trig between. The source's own
    output is silent in every routed block and back in the first unrouted one; the FX track carries it from the
    block after ROUTE_ON (a block a hop) to the block after ROUTE_OFF; its level against the source's own the
    block before, for the blocks the source had sound"""
    if len(sw) <= ROUTE_OFF + 1:             # too short a run (--blocks) to see the route go: every fact false
        return {"source silent while routed": False, "source back when unrouted": False,
                "fx carries it from the next block": False, "fx silent before the route": False,
                "fx level vs the source's own (dB, median, low, high)": None,
                "too short": f"{len(sw)} blocks, {ROUTE_OFF + 2} needed"}
    on = [r for r in sw if r["routed"]]
    src_silent = all(r["source_out"] == 0.0 for r in on)
    back = all(r["source_out"] == r["source_in"] for r in sw if not r["routed"])
    carried = all(sw[b]["fx_out"] > 0.0 for b in range(ROUTE_ON + 1, ROUTE_OFF + 1)
                  if sw[b - 1]["source_in"] > 1e-9)
    before = all(sw[b]["fx_out"] == 0.0 for b in range(2, ROUTE_ON + 1))
    levels = [_db(sw[b]["fx_out"], sw[b - 1]["source_in"]) for b in range(ROUTE_ON + 1, ROUTE_OFF)
              if sw[b - 1]["source_in"] > 1e-6]
    levels = sorted(x for x in levels if x is not None) if level else []
    return {"source silent while routed": src_silent, "source back when unrouted": back,
            "fx carries it from the next block": carried, "fx silent before the route": before,
            "fx level vs the source's own (dB, median, low, high)":
                [levels[len(levels) // 2], levels[0], levels[-1]] if levels else None}


def _solve(a, y):
    """least squares: the normal equations by Gauss-Jordan (a few unknowns)"""
    n = len(a[0])
    m = [[sum(r[i] * r[j] for r in a) for j in range(n)] + [sum(r[i] * v for r, v in zip(a, y))] for i in range(n)]
    for i in range(n):
        piv = max(range(i, n), key=lambda k: abs(m[k][i]))
        if abs(m[piv][i]) < 1e-30:
            continue
        m[i], m[piv] = m[piv], m[i]
        for k in range(n):
            if k != i and m[k][i]:
                f = m[k][i] / m[i][i]
                m[k] = [x - f * z for x, z in zip(m[k], m[i])]
    return [m[i][n] / m[i][i] if abs(m[i][i]) > 1e-30 else 0.0 for i in range(n)]


def effect_residual(st, t, taps=8, *, include_tail_after=None) -> dict:
    """an effect's own output against its input (track T's lanes at our pass's entry and where it returns), by
    block and channel: the best TAPS-tap filter (and an offset) from the input to the output taken out, what is
    left is what no short linear filter makes -- added noise, crush, clipping, a misplaced or doubled sample. In
    dB under the output, by block (the effect's linear colour, its EQ and a short delay, is not counted)"""
    per = []
    for b in range(2, len(st["lanes"])):
        res = sig = 0.0
        for ch in (0, 32):
            xs = st["lanes_in"][b - 1][t][ch:ch + 32] + st["lanes_in"][b][t][ch:ch + 32]
            ys = st["lanes"][b][t][ch:ch + 32]
            if sum(x * x for x in xs[32:]) < 1e-12:
                # Once the route is removed, a reverberating track may have *zero*
                # input and a substantial wet tail. A finite FIR on zero input
                # can predict only its fitted constant. Include that residual at
                # the same output-energy floor as an actively driven block.
                if (include_tail_after is not None and b > include_tail_after
                        and not any(xs[32 - taps + 1:])):
                    offset = sum(ys) / len(ys)
                    res += sum((y - offset) ** 2 for y in ys)
                    sig += sum(y * y for y in ys)
                continue
            a = [[xs[32 + n - k] for k in range(taps)] + [1.0] for n in range(32)]
            h = _solve(a, ys)
            res += sum((y - sum(c * x for c, x in zip(h, row))) ** 2 for row, y in zip(a, ys))
            sig += sum(y * y for y in ys)
        if sig > 1e-12:
            per.append((b, round(10 * math.log10(max(res, 1e-30) / sig), 1)))
    if not per:
        return {"note": "no input"}
    dbs = sorted(x[1] for x in per)
    return {"blocks": len(per), "median_db": dbs[len(dbs) // 2], "worst_db": dbs[-1],
            "worst_blocks": sorted(per, key=lambda x: -x[1])[:5]}


def xm8f_transfers(passage):
    """Publication mask now, consumption counter and INJ at the next block."""
    def peak(samples, length):
        if len(samples) != length or not all(map(math.isfinite, samples)):
            raise ValueError("incomplete or nonfinite XM8F samples")
        return max(map(abs, samples))

    result = []
    for b, row in enumerate(passage["rows"]):
        result.append(dict(queued=row["injm"], accepted=row["ninj"], resets=row["nblown"],
                           source=peak(passage["lanes_in"][b][0], 64),
                           inputs=[peak(passage["inj"][b][i], 32) for i in _LONG_FX]))
    return result


def check_xm8f_transfers(config, blocks):
    """The timing fixture checks delivery. Native caller tests cover audible returns."""
    def count(x):
        return type(x) is int and 0 <= x <= 0xFFFFFFFF

    def peak(x):
        return type(x) in (int, float) and math.isfinite(x) and x >= 0

    checks = {}
    for mode in ("timed", "untimed"):
        trace = config.get("transfers", {}).get(mode, [])
        title = "XM8F " + mode
        if len(trace) != blocks or blocks < 3:
            checks[title + " complete transfer history"] = False
            continue
        valid, lost, missing = True, [], []
        for b, row in enumerate(trace):
            if (not all(count(row.get(k)) for k in ("queued", "accepted", "resets"))
                    or row["queued"] != (0xff0 if b else 0) or row["resets"] != 0
                    or not peak(row.get("source")) or len(row.get("inputs", [])) != 8
                    or not all(peak(x) for x in row["inputs"])):
                valid = False
                break
            if b:
                previous = trace[b - 1]
                n = (row["accepted"] - previous["accepted"]) & 0xffffffff
                if n != (8 if previous["queued"] else 0):
                    lost.append((b, n))
            if b >= 2 and (max(row["inputs"]) >= 64.0 or row["source"] <= 1e-9 or row["inputs"][0] <= 1e-9):
                missing.append(b)
        checks[title + " expected route mask, finite words and no resets"] = valid
        checks[f"{title} all {8*(blocks-2)} transfers consumed, first discrepancies {lost[:4]}"] = valid and not lost
        checks[f"{title} first sender active and every INJ within range {missing[:4]}"] = valid and not missing
    return checks


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", type=pathlib.Path, required=True)
    ap.add_argument("--digikit", type=pathlib.Path,
                    default=pathlib.Path(os.environ.get("DNFW_DIGIKIT_SHARC", HERE.parent.parent / "digikit-wt-sharcemu")))
    ap.add_argument("--blocks", type=int, default=120)
    ap.add_argument("--only", default=",".join(CONFIGS))
    ap.add_argument("--json", type=pathlib.Path, default=R.OUT / "fx_load.json")
    ap.add_argument("--wav-dir", type=pathlib.Path, default=None)
    ap.add_argument("--check", action="store_true", help="v0.645: a verdict on the criteria (CHECKS), as the gate reads it")
    a = ap.parse_args(argv)
    R.OUT.mkdir(parents=True, exist_ok=True)
    dk = m1.Digikit(a.digikit)
    fx.bind(str(a.digikit / "tools"))
    m4.IMAGE = a.image
    stock = m1.dn2_section7(a.image)
    sound, machines = m4.init_sound(a.image)
    m5 = R.Image(dk, dsp.section7(stock))
    R._fast("fxload")                       # the stock mixer and its effects run: they are the frame's tail
    report = {"section7_sha256": m5.sha, "memory_scale": MEM_SCALE, "frame_cycles": P, "configs": {}}
    counts, undo = R._count_memory()
    try:
        with tempfile.TemporaryDirectory(dir=R.OUT) as tmp:
            snap, m2mach = R.snapshot_path(dk, stock, pathlib.Path(tmp))
            # the Machinedrum's sine and tables already filled (as 0.7 s after power-on: until then PERC's loop
            # fills them, 120,000 cycles and more a block, which a project set up long before never pays)
            init = R.init_on(snap, m2mach, R.Image(dk, m5.stream), warm=True)
            for name in a.only.split(","):
                what, fxt, routes, *_more = CONFIGS[name]
                print(f"{name}: {what}", flush=True)
                st = run(init, sound, machines, name, a.blocks, False, counts)
                tm = run(init, sound, machines, name, a.blocks, True, counts)
                if not (st["ok"] and tm["ok"]):
                    report["configs"][name] = {"what": what, "ok": False, "still": st.get("halt"), "timed": tm.get("halt")}
                    print(f"  did not run: {st.get('halt')} / {tm.get('halt')}", flush=True)
                    continue
                c = {"what": what, "ok": True, **loads(tm["rows"]), "artifact": compare(tm, st),
                     "routing": routing_check(st, routes(ROUTE_ON) if callable(routes) else routes),
                     "wall_s": st["wall_s"] + tm["wall_s"],
                     "ddr_pages_written": st["ddr_pages_written"], "ddr_pcs": st["ddr_pcs"], "mfx2_code": st["mfx2_code"], "track_blocks": st["track_blocks"], "per_block": tm["rows"]}
                if name == "XM8F":
                    c["transfers"] = {"timed": xm8f_transfers(tm), "untimed": xm8f_transfers(st)}
                if name == "C1o":
                    c["open_filter_residual"] = residual_open(st)
                    c["exact_filter"] = exact_mfilt(st)
                if callable(routes):             # R1: the source's own output and the FX track's, block by block
                    def e(x):
                        return sum(v * v for v in x)
                    c["switch"] = [{"b": b, "routed": bool(routes(b)), "source_out": e(st["lanes"][b][0]),
                                    "fx_out": e(st["lanes"][b][4]), "source_in": e(st["lanes_in"][b][0])}
                                   for b in range(len(st["lanes"]))]
                    c["switch_check"] = switch_check(c["switch"], level=(name == "R1"))
                c["effect_residual"] = {t: effect_residual(st, t) for t in fxt}
                if callable(routes):
                    routes = routes(ROUTE_ON)
                if _more and len(_more) > 1 and _more[1]:        # C5: the track's voices together, after its effect
                    vs = sorted({v for vv in _more[1].values() for v in vv})
                    tot = [sum(st["lanes"][b][v][k] ** 2 for v in vs for k in range(64)) for b in range(len(st["lanes"]))]
                    src = [sum(x * x for x in st["lanes_in"][b][0]) for b in range(len(st["lanes"]))]
                    c["voices_total"] = tot
                    c["gaps"] = [b for b in range(3, len(tot)) if src[b - 1] > 1e-6 and tot[b] == 0.0]
                last = max(fxt) if fxt else None
                if last is not None and routes:
                    c["last_track_energy"] = sum(x * x for blk in st["lanes"] for x in blk[last])
                if name in ("S1", "S2"):         # the sources silent themselves, the reverb heard
                    srcs = sorted(routes)
                    c["sources_out"] = {s_: sum(x * x for blk in st["lanes"][1:] for x in blk[s_]) for s_ in srcs}
                    c["reverb_out"] = sum(x * x for blk in st["lanes"][2:] for x in blk[FX1])
                    c["reverb_in"] = sum(x * x for blk in st["lanes_in"][2:] for x in blk[FX1])
                if name in ("S1", "S2", "S4"):
                    c["reverb_wet"] = effect_residual(
                        st, FX1, include_tail_after=ROUTE_OFF if name == "S4" else None)
                c["routing_sum"] = routing_sum(st, routes) if routes else {}
                if name == "S3":                 # the reverb on the ONESHOT's own lanes: what it changed
                    c["reverb_wet"] = effect_residual(st, 0)
                    xin = [x for blk in st["lanes_in"][2:] for x in blk[0]]
                    xout = [x for blk in st["lanes"][2:] for x in blk[0]]
                    c["self_in"] = sum(x * x for x in xin)
                    c["self_out"] = sum(x * x for x in xout)
                    c["self_changed_db"] = _db(sum((a_ - b_) ** 2 for a_, b_ in zip(xin, xout)), c["self_in"])
                # the lanes with the clock still, the source's and every FX track's: our entry and where it returns
                c["lanes_still"] = {v: {"in": [x[v] for x in st["lanes_in"]], "out": [x[v] for x in st["lanes"]]}
                                    for v in sorted({0, 4, 8, 12, *fxt})}
                report["configs"][name] = c
                print(f"  load peak {c['peak_load']}, mean {c['mean_load']}; overruns {c['overruns']}; voices left "
                      f"out {c['voices_left_out']}, tracks left dry {c['tracks_left_dry']}; timing changed the sound "
                      f"from block {c['artifact']['first_block']} ({c['artifact']['blocks']} blocks); "
                      f"routing {c['routing']}; effects' own residual "
                      f"{ {t: (e.get('median_db'), e.get('worst_db')) for t, e in c['effect_residual'].items()} }", flush=True)
                if a.wav_dir:
                    a.wav_dir.mkdir(parents=True, exist_ok=True)
                    for tag, rr in (("still", st), ("timed", tm)):
                        for v in range(VOICES):
                            if v and v not in fxt:
                                continue
                            ser = [x for blkl in rr["lanes"] for x in blkl[v][:32]]
                            R.wav(f"fxload_{name}_{tag}_v{v}.wav", ser, 2.0, [], f"{name} {tag} voice {v} L")
    finally:
        undo()
    a.json.write_text(json.dumps(report, indent=1))
    print(f"report: {a.json}")
    if not a.check:
        return 0
    facts = check(report["configs"])
    if "XM8F" in a.only.split(","):
        facts.update(check_xm8f_transfers(report["configs"].get("XM8F", {}), a.blocks))
    for k, v in facts.items():
        print(f"  {'ok  ' if v else 'FAIL'}  {k}")
    ok = all(facts.values())
    print(f"\n  fx load: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


# v0.645: the criteria (owner, 2026-11-27: "Aim for zero overruns"; "Record each criterion, its result, and the
# evidence for it"). Every configuration: no frame overrun. The light ones (the passage alone, or with its FX
# tracks): no voice left out and no effect left dry either. The rest are numbers in the report (voices left out
# and tracks left dry under the heavier projects: how often, where)
LIGHT = ("C0", "C1", "C1o", "C2v", "C3", "C4v", "C5", "R1", "S1", "S2", "S3", "S4", "CD", "CM")


def check(cfgs: dict) -> dict:
    f = {}
    lo, hi = P2.dsp_layout().bufs, P2.dsp_layout().bufs + 16 * P2.BUF_STRIDE
    for name, c in cfgs.items():
        if not c.get("ok"):
            f[f"{name}: ran every block"] = False
            continue
        f[f"{name}: no frame overrun (peak load {c['peak_load']})"] = c["overruns"] == 0
        # (the rooms, and the tracks' own blocks, 32 floats each, where an FX machine's own sound is silenced)
        own = {pg for a in c.get("track_blocks", []) if a for pg in (int(a, 16) >> 12, (int(a, 16) + 127) >> 12)}
        out = [k for k in c.get("ddr_pages_written", {}) if not lo <= int(k, 16) < hi and int(k, 16) >> 12 not in own]
        f[f"{name}: every DDR write of our pass inside the effects' rooms or the tracks' own blocks "
          f"({len(c.get('ddr_pages_written', {}))} pages{', outside: ' + ' '.join(out[:4]) if out else ''})"] = not out
        if name in LIGHT:
            f[f"{name}: no voice left out, no effect left dry"] = c["voices_left_out"] == 0 and c["tracks_left_dry"] == 0
        if name == "XM8F":
            # The overload ceiling alone allowed six bypasses in 48 blocks.
            # Check both playback counters and the timed vs untimed comparison.
            f["XM8F: no skipped voice or dry effect during playback"] = (
                c["voices_left_out"] == 0 and c["tracks_left_dry"] == 0)
            f["XM8F: no differing lane block under the clock"] = (
                c.get("artifact", {}).get("blocks") == 0)
        if name in LONG:                         # 0.648-t11: once the chain is up, every effect runs every block
            rows = c.get("per_block", [])
            late = (rows[-1]["mfx_skips"] - rows[SETTLE]["mfx_skips"]) if len(rows) > SETTLE else None
            f[f"{name}: no voice left out; no effect left dry after block {SETTLE} ({late} dry; "
              f"{c['tracks_left_dry']} in all)"] = c["voices_left_out"] == 0 and late == 0
        if name == "D6" and cfgs.get("D2", {}).get("ok"):   # 0.648-t16: DYNAMIX's EST, its measured cost x 1.25
            a2, a6 = cfgs["D2"]["per_block"][2:], c["per_block"][2:]
            cost = max((y["effects"] - x["effects"]) / 4 for x, y in zip(a2, a6)) if a2 and a6 else None
            f[f"D2/D6: MnM Dynamix's cost a track a frame x 1.25 within its estimate ({cost} x 1.25 <= "
              f"EST {P2.EST[P2.DYNAMIX]})"] = cost is not None and 1.25 * cost <= P2.EST[P2.DYNAMIX]
        if name == "M6" and cfgs.get("M2", {}).get("ok"):   # 0.648-t18: MNM DLY's EST with its EQ and SRR
            a2, a6 = cfgs["M2"]["per_block"][2:], c["per_block"][2:]
            cost = max((y["effects"] - x["effects"]) / 4 for x, y in zip(a2, a6)) if a2 and a6 else None
            f[f"M2/M6: MnM Delay's cost (EQ and SRR on) a track a frame x 1.25 within its estimate ({cost} x 1.25 <= "
              f"EST {P2.EST[P2.MDLY]})"] = cost is not None and 1.25 * cost <= P2.EST[P2.MDLY]
        if name in OVERLOAD:                     # 0.648-t15: past what a frame holds: no block near its end
            f[f"{name}: every block at most {OVERLOAD_PEAK} of the frame (peak {c['peak_load']}; voices left out "
              f"{c['voices_left_out']}, effect tracks left dry {c['tracks_left_dry']})"] = c["peak_load"] <= OVERLOAD_PEAK
        if name == "C1o":
            r = c.get("exact_filter", {}).get("residual_db")
            f[f"C1o: MnM Filter open = the exact filter on the DSP's own coefficients ({r} dB under it)"] = (
                r is not None and r < -80.0)
        if name == "R1":
            sc = c["switch_check"]
            lv = sc["fx level vs the source's own (dB, median, low, high)"]
            f["R1: the route put in mid-note: the source silent in that block, the FX track carries it from the next"] = (
                sc["source silent while routed"] and sc["fx carries it from the next block"] and sc["fx silent before the route"])
            f["R1: the route taken out mid-note: the source back in that block"] = sc["source back when unrouted"]
            f[f"R1: what comes out of the FX track is the source's level, less its amp's sustain ({lv} dB)"] = (
                lv is not None and -6.0 <= lv[0] <= 1.0)
        if name in ("C2v", "C4v"):
            f[f"{name}: the chain's last track hears it"] = c.get("last_track_energy", 0.0) > 1e-9
        if name == "C5":
            f[f"C5: the FX track's notes moving voice to voice leave no silent block ({len(c.get('gaps', []))} gaps)"] = (
                not c.get("gaps"))
        if name in ("S1", "S2"):
            f[f"{name}: the sample machine(s) heard only through MnM Reverb (their own lanes silent), the reverb "
              f"heard"] = all(v == 0.0 for v in c["sources_out"].values()) and c["reverb_out"] > 1e-9
            if name == "S1":
                r = c["routing"]
                f[f"{name}: the sample machine's route a single gain, no lag ({sorted(r)})"] = all(
                    v["blocks"] > 0 and v["gain_min"] == v["gain_max"] and v["lag_samples"] == [0] for v in r.values())
            else:                                # two sources summed into one INJ: both at once
                rs = c.get("routing_sum", {})
                f[f"{name}: both sample machines' audio in the reverb's input, each at the hop's one gain "
                  f"({ {k: (v['gains_min'], v['gains_max'], v['residual_db']) for k, v in rs.items()} })"] = bool(rs) and all(
                    v["blocks"] > 0 and v["residual_db"] is not None and v["residual_db"] < -100.0
                    and all(abs(mx - mn) <= 1e-3 * abs(mx) for mn, mx in zip(v["gains_min"], v["gains_max"]))
                    for v in rs.values())
        if name == "S3":
            f[f"S3: MnM Reverb on the ONESHOT's own track changes its sound ({c.get('self_changed_db')} dB) and is heard"] = (
                c.get("self_out", 0.0) > 1e-9 and c.get("self_changed_db") is not None and c["self_changed_db"] > -40.0)
        if name in ("S1", "S2", "S3", "S4"):
            w = c.get("reverb_wet", {})
            f[f"{name}: the reverb's wet is there (median {w.get('median_db')} dB of its output no short filter of its "
              f"input makes)"] = w.get("median_db") is not None and w["median_db"] > -30.0
        if name == "S4":
            sc = c["switch_check"]
            f["S4: the route to MnM Reverb put in mid-note: the source silent in that block, the reverb from the next"] = (
                sc["source silent while routed"] and sc["fx carries it from the next block"] and sc["fx silent before the route"])
            f["S4: taken out mid-note: the source back in that block"] = sc["source back when unrouted"]
    return f


if __name__ == "__main__":
    raise SystemExit(main())

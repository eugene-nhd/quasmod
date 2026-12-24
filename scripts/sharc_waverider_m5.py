"""The section 7 a flashable build ships, run in the SHARC runner (offline; Waverider M5 began it).

    python scripts/sharc_waverider_m5.py \\
        --image 00_Resources/00_Firmware/Digitone_II_OS1.11_dist.zip \\
        --digikit D:/01_Code/Z_Personal/digikit-wt-sharcemu \\
        [--blocks 8] [--frame FILE | --frame-be FILE | --frames PATTERN]

The image is `dnfw.waverider.dsp.section7(stock)` -- byte for byte what the mod
applies -- and nothing is poked or redirected: the type-5 loop is entered by the JUMP
in the image, and every voice parameter arrives through a 2,688-byte frame image run
through the firmware's own per-block routine `sw 0x1c2712` (frame unpack, slot
dispatch, per-track chain), as Milestone 4 does. Steps, each PASS/FAIL
(`docs/waverider-m5-dsp.md`):

1. **decode** -- the section 7 is the builder's; every instruction of our code (PERC in
   L2 included) reads the same to digikit's decoder and to selache's `selmap` as its
   source line says, on the assembler's boundaries; the entry decodes as a 48-bit jump.
2. **map** -- frame words land where the machines read them, the trig note in the note
   cell; a type-5 frame reaches record +0x1b4 as 5 (control: without the lookup patch it
   is squashed to 0); every span we add (L1 and L2) reads back as the image put it.
3. **PERC** (docs/perc.md) -- at PERC's entry every block, `dnfw.perc.program` is run on
   the DSP's own memory; every type-5 track's buffer and voice state when PERC hands on
   must be bit-exact to it. All 24 machines (eight tracks at a time), pitch, retrigger,
   TYPE turned mid-note, every parameter at its top and bottom, silence without a note.
4. **stock** -- types 0-4 are bit-identical: the same frames with no type-5 track on
   the modded and the stock image give identical buffers on all 16 tracks, and in a
   type-5 run tracks 1-15 match a stock run; the stock filter types likewise.
5. **frame** (with --frame/--frame-be/--frames) -- a caller's frame(s), used verbatim
   every block; every type-5 track bit-exact to the model.
6-7. **PING, SHFT, GRAN** -- removed (SHFT, GRAN v0.27; PING v0.45); their step functions are kept only where shared.
8. **The Monomachine machines** (v0.26) -- bit-exact to PERC's program, as PERC's voice.

Every step writes WAVs under out/waverider/m5_*.wav (48 kHz, 16-bit mono, >= 2 s).
Runner blocks are short, so a WAV made of them is LOOPED and says so.
`m5_report.json` has the numbers. Exit 0 when
every step passes.
"""

from __future__ import annotations

import argparse
import dataclasses
import gc
import glob
import hashlib
import json
import math
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import sharc_dn2_fixups as fx                                  # noqa: E402
import sharc_waverider_m3 as m3                                # noqa: E402
import sharc_waverider_m4 as m4
from dnfw import voices as VOICES                                # noqa: E402
import sharc_waverider_render as m1                            # noqa: E402
import sharc_waverider_voice as m2                             # noqa: E402
from dnfw.image import bootstream, sharc_object                # noqa: E402
from dnfw.waverider import dsp, testtable                       # noqa: E402
from dnfw.tstretch import host as _tst_host                     # noqa: E402
from dnfw.perc import live as PL                                # noqa: E402
from dnfw.perc import machines as PM                            # noqa: E402
from dnfw.perc import program as PP                             # noqa: E402
from dnfw.sampler import live as SL                             # noqa: E402
from dnfw.sampler import machines as SM                         # noqa: E402
from dnfw.sampler import program as SP                          # noqa: E402
from dnfw.sampler import stereo as ST                           # noqa: E402
from dnfw.va import program as VAP                              # noqa: E402


_DET_LAST = [None]


def _det_moved(ty) -> list[int]:
    """a TSTRETCH voice's block in which the host's hit scan moved: its progress (tk_state's i, count), compared with
    the DSP's (2026-12-22: ts8's stale tk_fast.s scanned on garbage, every buffer still matching); [] otherwise (a
    block it did not move in: the DSP's detector memory then holds an earlier run's)"""
    if ty != SM.TYPE_OF.get("TSTRETCH"):
        return []
    now = _tst_host.det_progress()
    moved = now != _DET_LAST[0]
    _DET_LAST[0] = now
    return now if moved and now[0] > 0 else []      # (a reset's 0: no scan yet)


_TST_OUT: list[int] = []


def _tst_outs(ty, t) -> list[int]:
    """a TSTRETCH track's engine blocks (tst_out[t], both passes: L 32 then R 32 each), the addresses to compare
    (2026-12-22: the R half reaches the runner's buffers only through a stereo slot, which its cases never get; the
    hand-written ws_loop_a's stereo path is checked here)"""
    if ty != SM.TYPE_OF.get("TSTRETCH"):
        return []
    if not _TST_OUT:
        from dnfw.waverider import dsp as _d      # noqa: PLC0415
        _TST_OUT.append(_d.tst_object()["symbols"]["tst_out"])
    base = _TST_OUT[0] + 512 * t
    return [base + 4 * k for k in range(128)]


def s32w(x: int) -> int:
    return x - (1 << 32) if x & 0x80000000 else x
from dnfw.md import core as MDK                                 # noqa: E402
from dnfw.waverider import frame as FR                         # noqa: E402
from dnfw.waverider import voice as V                          # noqa: E402

OUT = ROOT / "out" / "waverider"
SHARC = ROOT / "csrc" / "waverider" / "sharc"
RATE, BLOCK = 48000, 32
LOOP_RESUME = 0x1C944C          # where the chain after PERC (RESONATOR, CZ, PING) rejoins the per-track chain
AMP_RETURN = 0x1C99D3
SETUP_GUARD, SETUP_TABLE_READ, SETUP_NONE = 0x1C905D, 0x1C90A9, 0x1C90D4
CLAMP_MIN = 0x1C294C
NOTE_CELL = V.ENGINE + 0x1387C
WAV1, TBL1 = 26, 27             # WaveTone's Osc1 Waveform, Osc1 Wave Table
DRIF = 38                       # W5: WaveTone's Osc Drift, TBL on Waverider's page
TRIG_WORD = 0x25C4AC            # W5: the frame copy's word holding TRIG_NOTE (offset 34), high half
TUN1 = 25                       # WaveTone's Osc1 Tune (Milestone 6)
TUN1_ZERO = 0x4000              # the frame word for 0 semitones: the sound's own (probe, 2026-09-30)
FRAME_COPY = 0x25C48C           # where sw 0x1c2712 copies the frame image
PERC_L = PL.layout()            # where the build puts PERC (dnfw.waverider.dsp)
VA_L = VAP.layout()             # ep/va: the VA synth
SMP_L = SL.layout()             # and the sample machines (v0.13)
SMP_RENDERED = tuple(SM.TYPE_OF[n] for n in SM.ENGINED)


# -- the machine ------------------------------------------------------------------------------

class Image:
    def __init__(self, dk, stream: bytes):
        self.stream = stream
        self.memory = dk.ldr.LoadedMemory.from_stream(stream)
        self.sha = hashlib.sha256(stream).hexdigest()


def snapshot_path(dk, stock: bytes, work: pathlib.Path) -> pathlib.Path:
    reader, _, _ = m1.reader_code(False, work)
    m2mach = m2.Machine(dk, stock, reader, testtable.table())
    snap = OUT / f"m2_init_{m2mach.sha[:12]}{fx.SNAP_TAG}.snap"
    if not snap.exists():
        raise SystemExit(f"{snap.name} missing: run scripts/sharc_waverider_voice.py once "
                         "(it builds and caches the engine-init snapshot, ~18 min)")
    return snap, m2mach


def init_on(snap, m2mach, image: Image, warm: bool = False):
    """The Milestone 2 post-init snapshot, re-pointed at IMAGE (engine init never
    touches the spans we add or the two words we patch; step 2 checks the spans)."""
    runner = fx.sr.load_snapshot(str(snap), m2mach.memory)
    runner.data = image.memory
    runner.state = dataclasses.replace(runner.state, concrete=image.memory)
    # v0.17: the build ships an empty pool; the test sounds go in as the ColdFire's loader
    # would put samples there
    # (v0.19: BEAT with sixteen slices of its own, for SLICE)
    beat = len(SL.test_samples()[3])
    pool = SL.pool_bytes(SL.test_samples(), dsp.SMP_POOL_DDR, SL.test_rates(), SL.test_fmts(),
                         SL.TEST_NAMES, [(), (), (), [(beat * k // 16, beat * (k + 1) // 16, beat * k // 16)
                                                      for k in range(16)]])
    for k in range(0, len(pool), 4):
        m2.poke(runner.state, dsp.SMP_POOL_DDR + k, struct.unpack_from("<I", pool, k)[0])
    # v0.26: the tables the ColdFire sends over the link at power-on (the host's pitch table
    # and zpack, at the pool's table area), then the word that says they are whole
    Lm = PL.layout().md
    shipped = MDK.tables_bytes()
    for k in range(0, len(shipped), 4):
        m2.poke(runner.state, Lm.T[MDK.SHIPPED] + k, struct.unpack_from("<I", shipped, k)[0])
    # v0.640: the effects' tables come in the same chunk now (dsp.efx_tables_bytes, at MFX2_TABLES_DDR):
    # the effects run only once its READY word is set
    efx = dsp.efx_tables_bytes()
    for k in range(0, len(efx), 4):
        m2.poke(runner.state, dsp.MFX2_TABLES_DDR + k, struct.unpack_from("<I", efx, k)[0])
    # 0.648-t17: then SWAVE's, at SW_TABLES_DDR (dsp.sw_tables_bytes)
    swt = dsp.sw_tables_bytes()
    for k in range(0, len(swt), 4):
        m2.poke(runner.state, dsp.SW_TABLES_DDR + k, struct.unpack_from("<I", swt, k)[0])
    # 0.648-t18: then MNM DLY's EQ and SRR, at EQS_TABLES_DDR (dsp.eqs_tables_bytes)
    eqt = dsp.eqs_tables_bytes()
    for k in range(0, len(eqt), 4):
        m2.poke(runner.state, dsp.EQS_TABLES_DDR + k, struct.unpack_from("<I", eqt, k)[0])
    m2.poke(runner.state, Lm.ready, SM.TABLE_MAGIC)
    if warm:
        # v0.17: the Machinedrum's sine and tables as the DSP has them 0.7 s after power-on
        # (it fills them itself, 32 blocks; the "sine" run checks that fill word for word),
        # so the machines' runs hear them from their first note
        from dnfw.md import bench as MDB
        L = PL.layout().md
        for a, w in MDB.table_mem(L).items():
            if L.tables <= a < L.T[MDK.SHIPPED]:
                m2.poke(runner.state, a, w)
        m2.poke(runner.state, L.C["fill"], MDK.Z_N)
        # v0.26: and the Digibank stand-in DENS and DDRW read, built (8 s after the tables)
        from dnfw.mnm import dpro as MNP
        for a, w in MNP.bench_words(L.mnm).items():
            m2.poke(runner.state, a, w)
    return runner


def fixups(hooks=None) -> fx.Fixups:
    return m4.fixups(hooks)


# -- frames --------------------------------------------------------------------------------------

def base_frame(sound, machines, *, t0=5, others=None, overrides=None, note=0x3C00,
               trigger=False, trigger_others=False) -> FR.Frame:
    """Track 0 on machine T0 with WaveTone's machine page (group 1) plus OVERRIDES;
    OTHERS = {track: machine type} for tracks 1-15 (default MIDI)."""
    # machines' defaults are the sound's scale, which is what the instrument's frame
    # carries (read through the USB probe, 2026-09-30)
    track0 = {**machines.get(1, {}), TUN1: TUN1_ZERO, **(overrides or {})}
    f = FR.init_frame(sound, t0, trigger=trigger, track0=track0)
    f.header(FR.NOTE, 0, note)
    for t, m in (others or {}).items():
        f.header(FR.MACHINE, t, m)
        f.sound(t, machines.get(m, {}) if m in machines else {})
        if trigger and trigger_others:
            f.trigger(t)
    return f


def swap16(data: bytes) -> bytes:
    out = bytearray(data)
    out[0::2], out[1::2] = data[1::2], data[0::2]
    return bytes(out)


def load_frames(a) -> list[bytes] | None:
    if a.frame:
        return [pathlib.Path(a.frame).read_bytes()]
    if a.frame_be:
        return [swap16(pathlib.Path(a.frame_be).read_bytes())]
    if a.frames:
        return [pathlib.Path(p).read_bytes() for p in sorted(glob.glob(a.frames))]
    return None


# -- running blocks ------------------------------------------------------------------------------

# v0.638 (the owner: the SHARC tests "take way too long"): a block's emulation spends about 45 % of its
# time in the stock code after the voices: the mixer (sw 0x1c1738), its effects and the main mix
# (0x1c1f1e), the per-track sums for Overbridge (0x1c244d), the meters and the limiter. Steps that read
# only the voices' buffers and state run with that stretch stepped over: from the per-block function's
# call of the mixer (sw 0x1C3054) to its call after the limiter (0x1C3105; every push and pop between is
# skipped with it, and the function's epilogue restores its registers). The steps that read the mix, the
# recorder, the link, Overbridge's buffers or the effects' lanes (pvmix, mainrec, rec, recwhole, mainsrc,
# tdm, link, mfx2), and those that time the frame (guard, stress, cost), run every instruction as before
SKIP_MIX = False
MIX_FROM, MIX_TO = 0x1C3054, 0x1C3105
FAST_STEPS = {"voice", "chords", "garbage", "wipe", "slicestatic", "smp", "stock", "mfx", "shft", "gran",
              "mnm", "frame", "tstretch", "tstscan"}


def _fast(step: str) -> None:
    """the step about to run: SKIP_MIX for the FAST_STEPS, every instruction for the rest"""
    global SKIP_MIX
    SKIP_MIX = step in FAST_STEPS


def run_blocks(init, frames, blocks: int, extra_hooks=None):
    """BLOCKS calls of sw 0x1c2712, FRAMES(b) -> frame bytes. Records, per block: every
    track buffer after the type-5 loop (at 0x1c944c) and at the end of the dispatch;
    track 0 at the amp's input and output; each type-5 track's inputs as the DSP holds
    them at PERC's entry, PERC's output and state against the model's (dnfw.perc.program
    run on the DSP's memory at that entry); loop entries."""
    state = init
    # ep/stretch, TSTRETCH: the model's engine (dnfw.tstretch.host, heavylight's C built for the host) starts again
    # whenever the DSP's has played nothing yet (tst.c's tst_ready all 0: a power-on's), so the two run in step
    _tready = dsp.tst_object()["symbols"]["tst_ready"]
    _st0 = getattr(init, "state", init)
    if not any(m2.word(_st0, _tready + 4 * t) for t in range(16)):
        from dnfw.tstretch import host as _TH
        _TH.reset()
    out = {"machine": [], "amp_in": [], "amp_out": [], "buffers": [], "buffer_bits": [], "t5_inputs": [],
           "perc": [], "smp": [], "loop_entries": 0, "smp_entries": 0, "setup": [], "block_instructions": []}
    instr = wall = 0
    for b in range(blocks):
        tap = {}

        def at_dispatch(r):
            tap["bufs"] = [m2.word(r.state, V.TRACK_BUFFERS + 4 * t) for t in range(16)]

        def at_loop(r):
            # PERC's entry: each type-5 track's inputs, and the model (dnfw.perc.program,
            # the same program as the assembled code) run on the DSP's memory as it is here
            out["loop_entries"] += 1
            ins, model = {}, {}
            # wr_perc first fills more of the Machinedrum's sine and tables (until whole):
            # the model does the same on the memory here before its voices run
            from dnfw.perc.dsl import Mem as _Mem, Prog as _Prog
            st0 = r.state
            filled = _Mem(lambda a, st0=st0: m2.word(st0, a) or 0)
            fp = _Prog("run", mem=filled)
            fp.spill = PERC_L.md.C["ash"]
            MDK.table_fill(fp, PERC_L.md)
            from dnfw.mnm import dpro as MNP           # v0.26: and the Digibank stand-in's build
            MNP.build(fp, PERC_L.md.mnm)
            filled.put(PERC_L.C["mcost"], 0)           # and the Monomachine voices' cost, carried slot to slot
            PP.mnm_ages(fp, PERC_L)                    # v0.29: and their ages (the newest first)
            for t in range(16):
                rec = V.track_record(t)
                if (m2.word(r.state, rec + V.TRACK_MACHINE) == 5
                        and frame_word(r.state, FR.header_offset(FR.MACHINE, t))
                        in (PP.MACHINE_TYPE, *PP.MNM_TYPES)):         # v0.26: and the Monomachine's
                    ins[t] = {"note": V.bits_f32(m2.word(r.state, NOTE_CELL + 4 * t) or 0),
                              "trig": bool(((m2.word(r.state, TRIG_WORD) or 0) >> 16) & (1 << t)),
                              "type": frame_word(r.state, FR.slot_offset(t, PM.TYPE_REC[1])),
                              "params": [frame_word(r.state, FR.slot_offset(t, slot))
                                         for _rid, slot, _lo, _top in PM.PARAMS]}
                    st = r.state
                    is_mnm = frame_word(r.state, FR.header_offset(FR.MACHINE, t)) in PP.MNM_TYPES
                    if (filled.get(PERC_L.md.C["fill"]) < MDK.Z_N
                            or (is_mnm and filled.get(PERC_L.md.mnm.DG["w"]) < PP.MNM_BANK_DONE)):
                        # v0.26: wr_perc runs no voice until the tables are whole (perc.program);
                        # 0.648-t6: nor a Monomachine voice until the Digibank stand-in is whole.
                        # The slot's buffer stays as it is; its 'on' word is 0 (the 'other' path)
                        buf = m2.word(st, PP.BUFFERS + 4 * t) or 0
                        state = [filled.get(PERC_L.state + 128 * t + 4 * k) for k in range(PM.STATE_WORDS)]
                        state[PM.V["on"]] = 0
                        model[t] = {"out": [filled.get(buf + 4 * k) for k in range(BLOCK)],
                                    "state": state, "steps": 0}
                        continue
                    p, mem = PP.run_voice(PERC_L, filled.get, t)
                    filled.put(PERC_L.C["mcost"], mem.get(PERC_L.C["mcost"]))
                    buf = m2.word(st, PP.BUFFERS + 4 * t) or 0
                    model[t] = {"out": [mem.get(buf + 4 * k) for k in range(BLOCK)],
                                "state": [mem.get(PERC_L.state + 128 * t + 4 * k)
                                          for k in range(PM.STATE_WORDS)],
                                "steps": p.steps}
            tap["t5_inputs"] = ins
            tap["perc_model"] = model

        def at_after_perc(r):
            # the sample machines' entry, PERC's tail: what PERC left in each type-5
            # track's buffer and state; then the sample machines' model (dnfw.sampler.program
            # run on the DSP's memory here) for every track on a rendered sample machine
            if "perc_dsp" in tap:
                return
            tap["perc_dsp"] = {t: {"out": [m2.word(r.state, tap["bufs"][t] + 4 * k) or 0 for k in range(BLOCK)],
                                   "state": [m2.word(r.state, PERC_L.state + 128 * t + 4 * k) or 0
                                             for k in range(PM.STATE_WORDS)]}
                               for t in tap.get("perc_model", {})}
            out["smp_entries"] += 1
            model = {}
            # FR-02: slot ownership is shared across voices, in their real render order.
            # Independent snapshots would predict four voices all claiming slot 0.
            from dnfw.perc.dsl import Mem, Prog
            stereo_mem = Mem(lambda a, st=r.state: m2.word(st, a) or 0)
            if SM.STEREO:
                SP.stereo_rblk_clear(Prog("run", mem=stereo_mem))
            for t in range(16):
                ty = frame_word(r.state, FR.header_offset(FR.MACHINE, t))
                if ty in SMP_RENDERED:
                    st = r.state
                    if SM.STEREO:               # stereo 2b: the program's own path (L, then R)
                        p, mem = SP.run_stereo_voice(SMP_L, t, ty, stereo_mem)
                        rsl = s32w(mem.get(ST.STSL))
                    else:
                        p, mem = SP.run_voice(SMP_L, lambda a, st=st: m2.word(st, a) or 0, t, ty)
                        rsl = -1
                    buf = m2.word(st, PP.BUFFERS + 4 * t) or 0
                    dm = _det_moved(ty)
                    model[t] = {"type": ty, "det": bool(dm), "out": [mem.get(buf + 4 * k) for k in range(BLOCK)],
                                "state": [mem.get(SMP_L.state + SP.STATE_STRIDE * t + 4 * k)
                                          for k in range(SP.STATE_STRIDE // 4)]
                                + ([mem.get(ST.RBLK + 4 * BLOCK * rsl + 4 * k) for k in range(BLOCK)] if rsl >= 0 else [])
                                + dm + [mem.get(a) for a in _tst_outs(ty, t)],
                                "rsl": rsl, "steps": p.steps, "tsto": _tst_outs(ty, t)}
                elif SM.STEREO:
                    p = Prog("run", mem=stereo_mem)
                    p.iconst(9, t)
                    p.st(SMP_L.C["t"], 9)
                    SP.stereo_free_t(p, SMP_L)
            tap["smp_model"] = model

        def at_after_smp(r):
            # RESONATOR's entry, the sample machines' tail
            if "smp_dsp" in tap:
                return
            tap["smp_dsp"] = {t: {"out": [m2.word(r.state, tap["bufs"][t] + 4 * k) or 0 for k in range(BLOCK)],
                                  "state": [m2.word(r.state, SMP_L.state + SP.STATE_STRIDE * t + 4 * k) or 0
                                            for k in range(SP.STATE_STRIDE // 4)]
                                  + ([m2.word(r.state, ST.RBLK + 4 * BLOCK * m["rsl"] + 4 * k) or 0 for k in range(BLOCK)]
                                     if m["rsl"] >= 0 else [])
                                  + ([s32w(m2.word(r.state, dsp.TST_DET_DDR + 12) or 0),      # tk_state's i, count
                                      s32w(m2.word(r.state, dsp.TST_DET_DDR + 80) or 0)]
                                     if m.get("det") else [])
                                  + [m2.word(r.state, a) or 0 for a in m.get("tsto", [])]}
                              for t, m in tap.get("smp_model", {}).items()}

        def at_va(r):
            # ep/va: the VA's entry, the sample machines' tail: its model (dnfw.va.program) on the DSP's memory
            if "va_model" in tap:
                return
            tap["va_model"] = {}
            for t in range(16):
                if frame_word(r.state, FR.header_offset(FR.MACHINE, t)) == VAP.TYPE:
                    p, mem = VAP.run_voice(VA_L, lambda a, st=r.state: m2.word(st, a) or 0, t)
                    buf = m2.word(r.state, PP.BUFFERS + 4 * t) or 0
                    tap["va_model"][t] = {"steps": p.steps, "out": [mem.get(buf + 4 * k) for k in range(BLOCK)],
                                          "state": [mem.get(VA_L.slot(t) + 4 * k) for k in range(VAP.NS + VAP.HIST)]}

        def at_after_va(r):
            if "va_dsp" not in tap:
                tap["va_dsp"] = {t: {"out": [m2.word(r.state, tap["bufs"][t] + 4 * k) or 0 for k in range(BLOCK)],
                                     "state": [m2.word(r.state, VA_L.slot(t) + 4 * k) or 0
                                               for k in range(VAP.NS + VAP.HIST)]} for t in tap.get("va_model", {})}

        def at_resume(r):
            tap["machine"] = [m2.floats(r.state, tap["bufs"][t], BLOCK) for t in range(16)]

        def amp(r):
            if m2.word_reg(r, "R12") == tap["bufs"][0] and "amp_in" not in tap:
                tap["amp_in"] = m2.floats(r.state, tap["bufs"][0], BLOCK)

        def amp_ret(r):
            if "amp_in" in tap and "amp_out" not in tap:
                tap["amp_out"] = m2.floats(r.state, tap["bufs"][0], BLOCK)

        def guard(r):
            out["setup"].append(("guard", b, m2.word_reg(r, "R2")))

        def table_read(r):
            out["setup"].append(("table", b, m2.word_reg(r, "M4")))

        def none_arm(r):
            out["setup"].append(("none-arm", b, None))

        hooks = {m3.DISPATCH: at_dispatch, dsp.PERC_SW: at_loop, dsp.SMP_SW: at_after_perc,
                 dsp.VA_SW: lambda r: (at_after_smp(r), at_va(r)), dsp.PING_SW: at_after_va,
                 LOOP_RESUME: at_resume,
                 m3.AMP_STAGE: amp, AMP_RETURN: amp_ret, SETUP_GUARD: guard,
                 SETUP_TABLE_READ: table_read, SETUP_NONE: none_arm}
        for k, fn in (extra_hooks or {}).items():
            if k in hooks:                      # both: ours first, then the step's
                hooks[k] = (lambda f0, f1: lambda r: (f0(r), f1(r)))(hooks[k], fn)
            else:
                hooks[k] = fn
        f = fixups(hooks)
        if SKIP_MIX:                            # v0.638: the stock mixer, its effects, the per-track sums
            f.skips[MIX_FROM] = MIX_TO          # and the limiter, for steps that read none of them
        r = m4.unpack_call(state, frames(b))
        t0 = time.perf_counter()
        res = fx.run(r, int(os.environ.get("M5_BLOCK_LIMIT", "8000000")), f)
        wall += time.perf_counter() - t0
        if not (res[0] == "halt" and res[1].pc_sw == m4.UNPACK_RETURN):
            halt = f"{res[1].reason} at {res[1].pc_sw:#x}" if res[0] == "halt" else f"{res[0]} at {res[1]:#x}"
            return {**out, "ok": False, "blocks": b, "halt": halt}
        out["machine"].append(tap.get("machine"))
        out["amp_in"] += tap.get("amp_in", [0.0] * BLOCK)
        out["amp_out"] += tap.get("amp_out", [0.0] * BLOCK)
        out["buffers"].append([m2.floats(r.state, tap["bufs"][t], BLOCK) for t in range(16)])
        out["buffer_bits"].append([[m2.word(r.state, tap["bufs"][t] + 4 * k) for k in range(BLOCK)]
                                   for t in range(16)])
        out["t5_inputs"].append(tap.get("t5_inputs", {}))
        model, got = tap.get("perc_model", {}), tap.get("perc_dsp", {})
        out["perc"].append({t: {"out_mismatches": sum(1 for x, y in zip(model[t]["out"], got.get(t, {}).get("out", [])) if x != y)
                                + (0 if t in got else BLOCK),
                                "state_mismatches": sum(1 for x, y in zip(model[t]["state"], got.get(t, {}).get("state", [])) if x != y)
                                + (0 if t in got else PM.STATE_WORDS),
                                "out": [V.bits_f32(x) for x in got.get(t, {}).get("out", [])],
                                "model_steps": model[t]["steps"]} for t in model})
        model, got = tap.get("smp_model", {}), tap.get("smp_dsp", {})
        if os.environ.get("TST_DIFF") and len(out["smp"]) < int(os.environ["TST_DIFF"]):   # (narrowing a mismatch)
            for t in model:
                for nm in ("out", "state"):
                    a_, b_ = model[t][nm], got.get(t, {}).get(nm, [])
                    bad = [(k, hex(x), hex(y)) for k, (x, y) in enumerate(zip(a_, b_)) if x != y]
                    if bad:
                        print(f"      diff block {len(out['smp'])} t{t} {nm} ({len(a_)}): {len(bad)} {bad[:8]}", flush=True)
                    if bad and nm == "state" and os.environ.get("TST_DIFF_FULL"):
                        f_ = lambda x: round(struct.unpack("<f", struct.pack("<I", x or 0))[0], 5)    # noqa: E731
                        print("      model", [f_(x) for x in a_[-128:]], "\n      dsp  ", [f_(x) for x in b_[-128:]], flush=True)
        out["smp"].append({t: {"type": model[t]["type"],
                               "out_mismatches": sum(1 for x, y in zip(model[t]["out"], got.get(t, {}).get("out", [])) if x != y)
                               + (0 if t in got else BLOCK),
                               "state_mismatches": sum(1 for x, y in zip(model[t]["state"], got.get(t, {}).get("state", [])) if x != y)
                               + (0 if t in got else SP.STATE_STRIDE // 4),
                               "out": [V.bits_f32(x) for x in got.get(t, {}).get("out", [])],
                               "rout": [V.bits_f32(x) for x in got.get(t, {}).get("state", [])[SP.STATE_STRIDE // 4:]],
                               "model_steps": model[t]["steps"]} for t in model})
        model, got = tap.get("va_model", {}), tap.get("va_dsp", {})
        out.setdefault("va", []).append(
            {t: {"mismatches": sum(x != y for k in ("out", "state") for x, y in zip(model[t][k], got[t][k]))
                 if t in got else BLOCK,
                 "where": [(k, i, hex(x), hex(y)) for k in ("out", "state") if t in got
                           for i, (x, y) in enumerate(zip(model[t][k], got[t][k])) if x != y][:10], "out": [V.bits_f32(x) for x in got[t]["out"]] if t in got else [],
                 "model_steps": model[t]["steps"]} for t in model})
        instr += res[2]
        out["block_instructions"].append(res[2])   # (ep/stretch 2026-12-21: a block's own, its spikes)
        state = r
    return {**out, "ok": True, "blocks": blocks, "instructions": instr, "wall_s": round(wall, 1),
            "state": state}


def frame_word(state, offset: int) -> int:
    """The 16-bit word at OFFSET of the frame copy the unpack made."""
    a = FRAME_COPY + offset
    w = m2.word(state, a & ~3) or 0
    return (w >> 16) & 0xFFFF if a & 2 else w & 0xFFFF


def track_series(run, t) -> list[float]:
    return [x for blk in run["machine"] if blk for x in blk[t]]


def mismatches(a, b) -> int:
    if len(a) != len(b):
        return -1
    return sum(1 for x, y in zip(a, b) if x != y)


def zero_crossings(s) -> int:
    return sum(1 for a, b in zip(s, s[1:]) if (a < 0) != (b < 0))


# -- step 1: decode --------------------------------------------------------------------------------

def norm(text: str) -> str:
    t = text.split("//", 1)[0].strip().rstrip(";").lower()
    t = re.sub(r"\bf(\d+)\b", r"r\1", t)
    t = re.sub(r"(?<![\w.])(-?)(\d+)\b(?!x)", lambda m: f"{m.group(1)}0x{int(m.group(2)):x}", t)
    t = re.sub(r"0x0*([0-9a-f]+)", r"0x\1", t)
    # an absolute DDR address the assembler takes signed (DM(-0x7c000000)) and selmap prints
    # unsigned (dm (0x84000000)): one 32-bit address either way
    t = re.sub(r"dm\((\s*)-0x([0-9a-f]{7,8})\)",
               lambda m: f"dm({(-int(m.group(2), 16)) & 0xFFFFFFFF:#x})", t)
    return re.sub(r"\s+", "", t)


def selmap_text(code: bytes, work: pathlib.Path) -> dict[int, tuple[int, str]]:
    blob = work / "walk.bin"
    blob.write_bytes(code)
    r = m1._wsl(f"{m1.SELMAP} < {m1._wsl_path(blob)}\n", work)
    if r.returncode or not r.stdout.strip():
        # v0.637: a missing or failing selmap is a bench fault, said once, not 600 '?' lines
        raise SystemExit(f"selmap could not run ({m1.SELMAP}, rc {r.returncode}): {r.stderr.strip()[-300:]}\n"
                         "build it (tools/selmap: cargo build --release) and/or set SELMAP=/path/to/selmap")
    out = {}
    for line in r.stdout.splitlines():
        p = line.split("\t", 2)
        if len(p) == 3:
            out[int(p[0])] = (int(p[1]), p[2])
    return out


def perc_links_ok() -> bool:
    """PERC: the block counter's jump into wr_perc (L2), and wr_perc's tail into
    ping.asm's wr_ping (v0.26: RESONATOR and CZ gone): addresses, not labels."""
    count = (SHARC / "block_count.asm").read_text(encoding="utf-8")
    perc = (SHARC / "perc.asm").read_text(encoding="utf-8")
    return (f"JUMP {dsp.PERC_SW:#x};" in count
            and re.findall(r"JUMP (0x[0-9a-f]+);\s*// smp.asm's wr_smp", perc) == [f"{dsp.SMP_SW:#x}"]
            and re.findall(r"JUMP (0x[0-9a-f]+);\s*// va.asm's wr_va",
                           (SHARC / "smp.asm").read_text(encoding="utf-8")) == [f"{dsp.VA_SW:#x}"]   # ep/va between
            and re.findall(r"JUMP (0x[0-9a-f]+);\s*// ping.asm's wr_ping",
                           (SHARC / "va.asm").read_text(encoding="utf-8")) == [f"{dsp.PING_SW:#x}"])


def no_gran_link() -> bool:
    """v0.28: GRAN and SHFT removed: nothing in ping.asm jumps to their former code."""
    ping = (SHARC / "ping.asm").read_text(encoding="utf-8")
    return f"JUMP {dsp.GRAN_SW:#x};" not in ping and "wr_gran" not in ping and "wr_s_track" not in ping


def gran_links_ok() -> bool:
    """GRAN: ping.asm's jump into wr_gran, and wr_gran's back to ping's wr_p_next."""
    import sharc_resolve_jumps as R                      # noqa: PLC0415
    ping = (SHARC / "ping.asm").read_text(encoding="utf-8")
    spec = json.loads((SHARC / "ping.json").read_text(encoding="utf-8"))
    nxt = dsp.PING_SW + spec["instruction_offsets"][R.labels(ping)["wr_p_next"]] // 2
    g = (SHARC / "gran.asm").read_text(encoding="utf-8")
    back = re.compile(r"JUMP (0x[0-9a-f]+);\s*// ping.asm's wr_p_next")
    return (f"IF EQ JUMP {dsp.GRAN_SW:#x};" in ping
            and [int(x, 16) for x in back.findall(g)] == [nxt])


DECODE_BLOCKS = (("perc", dsp.PERC_SW), ("smp", dsp.SMP_SW), ("va", dsp.VA_SW), ("block_count", dsp.COUNT_SW),
                 ("stereo", ST.CODE_SW), ("pvmix", dsp.PVMIX_SW), ("ping", dsp.PING_SW))
STATUS_REG_FIELD = {"astat": 0x76, "astatx": 0x76, "astaty": 0x77}


def decode_check(dk, image: Image, work: pathlib.Path, use_selmap: bool, stock: bytes) -> dict:
    res = {}
    for name, load_sw in DECODE_BLOCKS:
        spec = json.loads((SHARC / f"{name}.json").read_text(encoding="utf-8"))
        code = sharc_object.load_bytes(bytes.fromhex(spec["object_parcels_be"]))
        lines = [ln for ln in (SHARC / f"{name}.asm").read_text(encoding="utf-8").splitlines()
                 if (t := ln.split("//", 1)[0].strip()) and not t.startswith(".") and not t.endswith(":")]
        offsets = spec["instruction_offsets"]
        sel = selmap_text(code, work) if use_selmap else {}
        bad = []
        if name == "pvmix":
            # The linker replaces three placeholder instructions before the final jump
            # with stock's SPORT call and its two delay slots. Check all installed bytes.
            stock_tail = bootstream.read_span(stock, dsp.sw_to_load(dsp.PVMIX_SITE_SW), 18)
            placed = bootstream.read_span(image.stream, dsp.PVMIX_L2_LOAD, len(code))
            if stock_tail != dsp.PVMIX_SITE_STOCK or placed != code[:-24] + stock_tail + code[-6:]:
                bad.append("preview mixer differs from its object and the displaced stock instructions")
        for k, off in enumerate(offsets):
            end = offsets[k + 1] if k + 1 < len(offsets) else len(code)
            insn = dk.st.decode_at(image.memory, None, load_sw + off // 2)
            if insn.kind in ("unknown", "uncertain") or (insn.length_bytes or 0) != end - off:
                bad.append(f"+{off} digikit {insn.type_name}/{insn.length_bytes} vs {end - off}")
            if insn.type_name == "14a":
                # The formatter can name MMASK as ASTATX on absolute DM transfers.
                # Check the register field in the installed instruction independently.
                status = re.search(r"\b(astat[xy]?)\b", lines[k].split("//", 1)[0], re.IGNORECASE)
                if status:
                    reg = status.group(1).lower()
                    actual = (insn.fields or {}).get("ureg[6:0]")
                    if actual != STATUS_REG_FIELD[reg]:
                        bad.append(f"+{off} {reg} requires UREG {STATUS_REG_FIELD[reg]:#04x}, decoded {actual!r}")
            if use_selmap:
                n, text = sel.get(off, (0, "?"))
                want = norm(lines[k])
                got = norm(text)
                if "do" in want and "until" in want:
                    same = got.startswith(want.split("do")[0] + "do")
                else:
                    same = got == want
                if n != end - off or not same:
                    bad.append(f"+{off} selmap {n}B '{text}' vs source '{lines[k].strip()}'")
        # (a source committed with its branch targets unresolved decodes fine and jumps
        # to 0 -- PING's first block did, mid-way through a change: every target must be
        # filled, scripts/sharc_resolve_jumps.py)
        src = (SHARC / f"{name}.asm").read_text(encoding="utf-8")
        bad += [f"unresolved: {m.group(0)}" for m in re.finditer(r"JUMP\s+0x0;|=\s*0x0;\s*// return address", src)]
        res[name] = {"instructions": len(offsets), "bytes": len(code), "disagreements": bad,
                     "source_sha256_matches": spec["source_sha256"] == hashlib.sha256(
                         (SHARC / f"{name}.asm").read_bytes().replace(b"\r\n", b"\n")).hexdigest()}
    entry = dk.st.decode_at(image.memory, None, dsp.ENTRY_SW)
    nop = dk.st.decode_at(image.memory, None, dsp.ENTRY_SW + 3)
    nxt = dk.st.decode_at(image.memory, None, LOOP_RESUME)
    fields = entry.fields or {}
    res["entry"] = {"type": entry.type_name, "fields": {k: v for k, v in fields.items()},
                    "len": entry.length_bytes, "nop": nop.type_name, "after": nxt.type_name}
    ok = all(not res[n]["disagreements"] and res[n]["source_sha256_matches"]
             for n, _ in DECODE_BLOCKS) \
        and perc_links_ok() and no_gran_link() and entry.type_name.startswith("8a") \
        and entry.length_bytes == 6 and nop.length_bytes == 2
    return {"ok": ok, "detail": res}


# -- WAVs ------------------------------------------------------------------------------------------

def wav(name, samples, seconds, wavs, what, normalise=False):
    n = int(seconds * RATE)
    pk = V.peak(samples)
    scale = 0.9 / pk if normalise and pk else 1.0
    looped = 0 < len(samples) < n
    data = V.loop_to([x * scale for x in samples], n) if looped else [x * scale for x in samples]
    path = OUT / name
    m1.write_wav(path, data, RATE)
    wavs.append({"file": str(path), "seconds": round(len(data) / RATE, 3),
                 "rendered_samples": len(samples), "looped": looped, "gain": round(scale, 4),
                 "peak": pk, "rms": V.rms(samples),
                 "what": what + (" -- LOOPED from %d rendered samples" % len(samples) if looped else "")})


# -- main ------------------------------------------------------------------------------------------

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--image", type=pathlib.Path,
                   default=ROOT / "00_Resources/00_Firmware/Digitone_II_OS1.11_dist.zip")
    p.add_argument("--digikit", type=pathlib.Path,
                   default=pathlib.Path(os.environ.get("DNFW_DIGIKIT_SHARC",
                                                       ROOT.parent / "digikit-wt-sharcemu")))
    p.add_argument("--blocks", type=int, default=8)
    p.add_argument("--seconds", type=float, default=2.5)
    p.add_argument("--frame", help="a 2,688-byte frame in DSP memory order (dnfw.waverider.frame)")
    p.add_argument("--frame-be", help="a frame as the ColdFire holds it at 0x80005e60 (16-bit BE)")
    p.add_argument("--frames", help="a glob of per-block frames (DSP order), sorted")
    p.add_argument("--no-selmap", action="store_true", help="skip selmap (no WSL)")
    p.add_argument("--steps", default="decode,map,voice,guard,stress,chords,garbage,wipe,smp,stereo,owed,link,rec,mainrec,recwhole,pvmix,tdm,stock,mfx,mfx2,mnm,frame,tstretch")   # v0.27: shft, gran removed; v0.45: ping removed   # voice: PERC
    p.add_argument("--tag", default="", help="names this run's frame WAVs and report: m5_frame_TAG_*.wav, m5_report_TAG.json")
    a = p.parse_args(argv)
    if a.seconds < 2:
        raise SystemExit("--seconds must be at least 2")
    steps = set(a.steps.split(","))
    OUT.mkdir(parents=True, exist_ok=True)
    t_start = time.perf_counter()
    dk = m1.Digikit(a.digikit)
    fx.bind(str(a.digikit / "tools"))
    m4.IMAGE = a.image
    stock = m1.dn2_section7(a.image)
    sound, machines = m4.init_sound(a.image)
    m5 = Image(dk, dsp.section7(stock))
    stock_img = Image(dk, stock)
    s7 = OUT / f"m5_section7_waverider{'_' + a.tag if a.tag else ''}.bin"   # v0.637: one a part (parts run at once)
    s7.write_bytes(m5.stream)
    report = {"digikit": {"path": str(a.digikit), "head": dk.head}, "section7_sha256": m5.sha,
              "section7_bytes": len(m5.stream), "section7_file": str(s7),
              "placements": dsp.placements(), "blocks": a.blocks}
    results, wavs = {}, []
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        work = pathlib.Path(tmp)
        snap, m2mach = snapshot_path(dk, stock, work)

        if "decode" in steps:
            _fast("decode")
            print("step 1: decode")
            s1 = decode_check(dk, m5, work, not a.no_selmap, stock)
            s1["checks"] = {
                "section 7 is dnfw.waverider.dsp.section7(stock)": m5.sha == hashlib.sha256(dsp.section7(stock)).hexdigest(),
                "every instruction reads as its source to digikit and selmap, on selas's boundaries,"
                " sources match their objects; the entry decodes as a 48-bit jump + 16-bit nop": s1["ok"],
            }
            s1["ok"] = all(s1["checks"].values())
            results["1_decode"] = s1
            show(s1)
            for name, _ in DECODE_BLOCKS:
                block = s1["detail"][name]
                label = f"FR-02 {name}" if name in ("stereo", "pvmix") else name
                if not block["source_sha256_matches"]:
                    print(f"  FAIL  {label}: source SHA-256 differs from the assembled object record")
                for discrepancy in block["disagreements"][:40]:
                    print(f"  FAIL  {label}: {discrepancy}")

        init = init_on(snap, m2mach, m5)
        # v0.17: the same with the Machinedrum's sine and tables already filled, as 0.7 s after
        # power-on, for runs whose track 0 is a PERC voice heard from its first blocks (a
        # second image: the warm tables must not reach the cold runs' memory)
        warm_init = []

        def warm():
            if not warm_init:
                warm_init.append(init_on(snap, m2mach, Image(dk, m5.stream), warm=True))
            return warm_init[0]
        if "map" in steps:
            _fast("map")
            print("\nstep 2: map")
            results["2_map"] = step_map(dk, snap, m2mach, m5, stock, init, sound, machines)
            show(results["2_map"])

        if "voice" in steps:
            _fast("voice")
            print("\nstep 3: PERC")
            s3 = step_perc(warm(), sound, machines,
                           a.blocks, cold=init)
            results["3_perc"] = {k: v for k, v in s3.items() if k != "runs"}
            show(s3)
            runs = s3["runs"]
            for k, name in enumerate(PM.NAMES):
                r = runs[f"g{k // 8}"]
                if r["ok"]:
                    wav(f"perc_{k:02d}_{name}.wav", perc_series(r, k % 8), a.seconds, wavs,
                        f"PERC {name} (the owner's defaults, note 60, trigger on block 1): track 0's "
                        "buffer as PERC left it, bit-exact to dnfw.perc.program")
            if runs["g0"]["ok"]:
                wav("perc_amp_out.wav", runs["g0"]["amp_out"], a.seconds, wavs,
                    "TRX-BD at the amp's output, the end of the per-track chain")
            del s3, runs                        # each run holds a whole DSP memory: free them
            gc.collect()

        if "guard" in steps:
            _fast("guard")
            print("\nstep 3g: the frame-time guard")
            results["3g_guard"] = step_guard(warm(), sound, machines, a.blocks)
            show(results["3g_guard"])
            gc.collect()

        if "cost" in steps:
            _fast("cost")
            print("\nstep 3c: each machine's cost, one voice (v0.33)")
            results["3c_cost"] = step_cost(warm(), sound, machines)
            show(results["3c_cost"])
            gc.collect()
        if "garbage" in steps:
            _fast("garbage")
            print("\nstep 3g: voice state and scratch full of garbage (v0.33)")
            results["3g_garbage"] = step_garbage(warm(), sound, machines)
            show(results["3g_garbage"])
            gc.collect()
        if "wipe" in steps:
            _fast("wipe")
            print("\nstep 3w: the output guard's wipe, a poisoned P-I voice (v0.34)")
            results["3w_wipe"] = step_wipe(warm(), sound, machines)
            show(results["3w_wipe"])
            gc.collect()
        if "chords" in steps:
            _fast("chords")
            print("\nstep 3k: four-note chords on each Monomachine machine, the memory clock (v0.36); "
                  "and on the sample machines ONESHOT, WERP, SLICE (v0.38)")
            results["3k_chords"] = step_chords(warm(), sound, machines, cold=init)
            show(results["3k_chords"])
            gc.collect()
        if "mainsrc" in steps:
            _fast("mainsrc")
            print("\nstep (probe): the main mix as the recorder sees it")
            results["probe_mainsrc"] = step_mainsrc(warm(), sound, machines, a.blocks)
            show(results["probe_mainsrc"])
        if "stress" in steps:
            _fast("stress")
            print("\nstep 3s: the stress test (the clock made to move)")
            results["3s_stress"] = step_stress(warm(), sound, machines)
            show(results["3s_stress"])
            gc.collect()

        if "slicestatic" in steps:
            _fast("slicestatic")
            print("\nstep 3ss: SAMP onto an empty slot at a note (dreamsaremaps, v0.42)")
            sss = step_slicestatic(warm(), sound, machines, a.blocks)
            results["3ss_slicestatic"] = {k: v for k, v in sss.items() if k != "runs"}
            show(sss)
            print("     peaks:", sss["numbers"]["peaks"])
            del sss
            gc.collect()

        if "owed" in steps or "shed" in steps:   # shed alone: the guard's shedding steps only (stereo lane)
            print("\nstep 3sh (stereo lane, the guard for quasmod): stereo width shed first, then the oldest notes")
            ssh = step_shed(warm(), sound, machines)
            results["3sh_shed"] = ssh
            show(ssh)
            print("     ", ssh["numbers"])
            del ssh
            gc.collect()
            print("\nstep 3vs (stereo lane, the guard for quasmod; va's review): the plan steals VA notes")
            svs = step_va_steal(warm(), sound, machines)
            results["3vs_va_steal"] = svs
            show(svs)
            print("     ", svs["numbers"])
            del svs
            gc.collect()

        if "owed" in steps:
            print("\nstep 3ow (stereo lane, De-Pattern's v1.02..v1.11): owed notes; a late frame keeps LIMIT (F30)")
            sow = step_owed(warm(), sound, machines)
            results["3ow_owed"] = sow
            show(sow)
            print("     ", sow["numbers"])
            del sow
            gc.collect()
            print("\nstep 3gq (stereo lane, the guard for quasmod): the stereo slots' share of the tail")
            sgq = step_guardq(warm(), sound, machines)
            results["3gq_guardq"] = sgq
            show(sgq)
            print("     ", sgq["numbers"])
            del sgq
            gc.collect()
            print("\nstep 3ow-va (ep/va): the VA's owed notes and note-offs")
            svo = step_va_owed(warm(), sound, machines)
            results["3ow_va_owed"] = svo
            show(svo)
            print("     ", svo["numbers"])
            del svo
            gc.collect()

        if "stereo" in steps and SM.STEREO:
            print("\nstep 3st FR-02: stereo samples through stock's chain (stages 2b-4)")
            sst = step_stereo(warm(), sound, machines)
            from sharc_stereo_hook_abi import run_checks as check_stereo_hook_abi
            try:
                abi = check_stereo_hook_abi(dk, stock, m5.stream)
            except (RuntimeError, AssertionError) as e:     # reported, not raised: the step's own checks still show
                abi = {"passed": False, "error": str(e)}
                print("     hook ABI check:", e)
            sst["hook_abi"] = abi
            sst["checks"]["FR-02 linked stereo hooks preserve stock processor status"] = abi["passed"]
            sst["ok"] = sst["ok"] and abi["passed"]
            results["3st_stereo"] = {k: v for k, v in sst.items() if k != "runs"}
            show(sst)
            print("     ", {k: v for k, v in sst["numbers"].items() if k != "exact"})
            del sst
            gc.collect()

        if "tstretch" in steps:
            _fast("tstretch")
            print("\nstep 3u: TSTRETCH (ep/stretch; heavylight's keyframe stretch)")
            results["3u_tstretch"] = step_tstretch(warm(), sound, machines)
            show(results["3u_tstretch"])
            gc.collect()
        if "tstscan" in steps:                  # (not in the gate: ~25 minutes; run when the scan changes)
            _fast("tstscan")
            print("\nstep tstscan: TSTRETCH's hit scan over a 2.3 s sample, block by block")
            results["3v_tstscan"] = step_tstretch_scan(warm(), sound, machines)
            show(results["3v_tstscan"])
            gc.collect()
        if "va" in steps:                       # a quick look, not in the gate (its smp step has the check)
            print("\nstep va: the VA synth")
            rv = run_va(warm(), sound, machines, 18)
            wrong = [(b, t, v["mismatches"]) for b, blk in enumerate(rv.get("va", [])) for t, v in blk.items() if v["mismatches"]]
            results["va"] = {"ok": bool(rv["ok"] and len(rv["va"]) == 18 and all(set(blk) == set(VA_RUN) for blk in rv["va"])
                                        and not wrong), "wrong": wrong, "peaks": rv.get("va_loud")}
            print("     ", results["va"] if rv["ok"] else rv)
        if "smp" in steps:
            _fast("smp")
            print("\nstep 3b: the sample machines")
            s3b = step_smp(warm(), sound, machines, a.blocks)   # v0.26: PERC beside them needs its tables whole (as 0.7 s after power-on)
            results["3b_smp"] = {k: v for k, v in s3b.items() if k != "runs"}
            show(s3b)
            mr = s3b["runs"]["mixed"]
            if mr["ok"]:
                for t, what in ((0, "SNARE reversed"), (1, "GRID on BEAT"), (4, "HAT looping")):
                    wav(f"smp_{t}.wav", smp_series(mr, t), a.seconds, wavs,
                        f"the sample machines, mixed run, track {t}: {what}")
            del s3b, mr
            gc.collect()

        if "link" in steps:
            _fast("link")
            print("\nstep 3c: the sample link")
            results["3c_link"] = {k: v for k, v in step_link(snap, m2mach, m5, stock_img, sound, machines,
                                                             a.blocks).items() if k != "runs"}
            gc.collect()
            show(results["3c_link"])

        if "rec" in steps:
            _fast("rec")
            print("\nstep 3d: the recorder")
            results["3d_rec"] = step_rec(init, sound, machines, a.blocks)
            gc.collect()
            show(results["3d_rec"])

        if "mainrec" in steps:
            _fast("mainrec")
            print("\nstep 3m: MAIN recorded, previewed and played, in the instrument's order (v0.38)")
            results["3m_mainrec"] = step_mainrec(init, sound, machines, a.blocks)
            gc.collect()
            show(results["3m_mainrec"])

        if "recwhole" in steps:
            _fast("recwhole")
            print("\nstep 3r: whole takes, the ColdFire's link at work while they record (v0.39)")
            results["3r_recwhole"] = step_recwhole(init, sound, machines, a.blocks)
            gc.collect()
            show(results["3r_recwhole"])

        if "pvmix" in steps:
            _fast("pvmix")
            print("\nstep 3f: the recorder's preview (after the engine's mix)")
            results["3f_pvmix"] = step_pvmix(snap, m2mach, m5, stock_img)
            gc.collect()
            show(results["3f_pvmix"])

        if "tdm" in steps:
            _fast("tdm")
            print("\nstep 3e: the fast link (TDM)")
            results["3e_tdm"] = step_tdm(init, sound, machines, a.blocks)
            gc.collect()
            show(results["3e_tdm"])

        if "stock" in steps:
            _fast("stock")
            print("\nstep 4: types 0-4 unchanged")
            results["4_stock"] = step_stock(snap, m2mach, m5, stock_img, sound, machines,
                                            max(3, a.blocks // 2))
            show(results["4_stock"])
            print("\nstep 4b: stock filter types 0-5 unchanged")
            results["4b_filters"] = step_filters_stock(snap, m2mach, m5, stock_img, sound, machines,
                                                       max(3, a.blocks // 2))
            show(results["4b_filters"])

        if "mfx" in steps:
            _fast("mfx")
            print("\nstep 6: the Monomachine effects in the filter slot (v0.632)")
            results["6_mfx"] = step_mfx(warm(), sound, machines, a.blocks)
            show(results["6_mfx"])
            gc.collect()

        if "mfx2" in steps:
            _fast("mfx2")
            print("\nstep 6b: the Monomachine effects on the voices' stereo lanes (v0.638)")
            results["6b_mfx2"] = step_mfx2(warm(), sound, machines, a.blocks)
            show(results["6b_mfx2"])
            gc.collect()

        if "shft" in steps:
            _fast("shft")
            print("\nstep 7: SHFT")
            results["7_shft"] = step_shft(warm(), sound, machines, a.blocks)     # (track 0 is PERC)
            show(results["7_shft"])

        if "gran" in steps:
            _fast("gran")
            print("\nstep 7b: GRAN")
            results["7b_gran"] = step_gran(warm(), sound, machines)             # (track 0 is PERC)
            show(results["7b_gran"])

        if "mnm" in steps:
            _fast("mnm")
            print("\nstep 8: the Monomachine machines (v0.26)")
            results["8_mnm"] = step_mnm(warm(), sound, machines, a.blocks)
            show(results["8_mnm"])

        frames = load_frames(a)
        if frames and "frame" in steps:
            print("\nstep 5: the caller's frame(s)")
            sep = f"_{a.tag}_" if a.tag else "_"
            s5 = step_frame(init, frames, a.blocks)
            results["5_frame"] = {k: v for k, v in s5.items() if k != "run"}
            show(s5)
            run = s5["run"]
            if run["ok"] and s5["numbers"]["type5_tracks"]:
                t = s5["numbers"]["type5_tracks"][0]
                wav(f"m5_frame{sep}perc.wav", perc_series(run, t), a.seconds, wavs,
                    f"the caller's frame: track {t}'s buffer as PERC left it")
                wav(f"m5_frame{sep}amp_out.wav", run["amp_out"], a.seconds, wavs,
                    "the caller's frame: track 0 at the amp's output")

    ok = bool(results) and all(r.get("ok") for r in results.values())
    report["steps"] = results
    report["wavs"] = wavs
    report["wall_s"] = round(time.perf_counter() - t_start)
    report["result"] = "PASS" if ok else "FAIL"
    (OUT / (f"m5_report_{a.tag}.json" if a.tag else "m5_report.json")).write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print("\nWAVs:")
    for w in wavs:
        print(f"  {w['file']}  {w['seconds']} s, peak {w['peak']:.4g} -- {w['what']}")
    print(f"\n  {report['result']}  ({report['wall_s']} s; report: out/waverider/m5_report.json)")
    return 0 if ok else 1


def show(step):
    for k, v in step.get("checks", {}).items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")


# -- step 2 -------------------------------------------------------------------------------------------

def step_map(dk, snap, m2mach, m5: Image, stock: bytes, init, sound, machines) -> dict:
    rec0 = V.track_record(0)

    def unpack(runner, frame, hooks=None):
        r = m4.unpack_call(runner, frame)
        fx.run(r, 2_000_000, fixups(hooks), stop_at=[0x1C3044])
        return r

    got = {}
    window = None
    for t, idx, val in ((0, WAV1, 0x7812), (0, TBL1, 0x0100), (1, WAV1, 0x1234), (3, TBL1, 0x0100),
                        (15, WAV1, 0x4321)):
        f = base_frame(sound, machines, others={t: 5} if t else None,
                       overrides=None if t else {idx: val})
        if t:
            f.param(t, idx, val)
        r = unpack(init, f.to_bytes())
        got[f"track {t} param {idx} = {val:#06x} -> frame copy +{FR.slot_offset(t, idx)}"] = (
            frame_word(r.state, FR.slot_offset(t, idx)), val)
        if t == 0:
            w = [m2.word(r.state, rec0 + 4 * k) for k in range(0x9C // 4 + 1)]
            window = w if window is None else window
            got[f"track 0 param {idx} = {val:#06x}: record machine window unchanged"] = (w == window, True)
    notes = {}
    for note in (0x3C00, 0x4800, 0x3C80):
        r = unpack(init, base_frame(sound, machines, note=note).to_bytes())
        notes[hex(note)] = V.bits_f32(m2.word(r.state, NOTE_CELL) or 0)
    clamp = []
    r = unpack(init, base_frame(sound, machines).to_bytes(),
               {CLAMP_MIN: lambda rr: clamp.append((m2.word_reg(rr, "R2"), m2.word_reg(rr, "R0")))})
    type_m5 = m2.word(r.state, rec0 + V.TRACK_MACHINE)
    # field 84 + 2t is what the clamp sees: set it to 3 for track 0, and read R2 there
    f = base_frame(sound, machines)
    f.header(84, 0, 3)
    seen = []
    unpack(init, f.to_bytes(), {CLAMP_MIN: lambda rr: seen.append(m2.word_reg(rr, "R2"))})
    # control: the same frame on an image without the lookup patch
    nolook = bytearray(m5.stream)
    bootstream.write_span(nolook, dsp.dm_to_load(dsp.LOOKUP16_DM + 20), struct.pack("<I", 0))
    ctl = init_on(snap, m2mach, Image(dk, bytes(nolook)))
    type_ctl = m2.word(unpack(ctl, base_frame(sound, machines).to_bytes()).state, rec0 + V.TRACK_MACHINE)
    # our spans, as the runner's memory holds them after init
    spans = {}
    for what, at, payload in dsp.spans() + dsp.l2_spans():
        dm = at - dsp.LOAD_ALIAS if at >= dsp.LOAD_ALIAS else at
        words = [m2.word(init.state, dm + 4 * k) for k in range(len(payload) // 4)]
        want = [struct.unpack_from("<I", payload, 4 * k)[0] for k in range(len(payload) // 4)]
        spans[what] = sum(1 for x, y in zip(words, want) if x != y)
    clamp_imm = bootstream.read_span(m5.stream, dsp.sw_to_load(0x1C294A), 4).hex()
    checks = {
        "WAV1 and TBL1 are in the unpack's frame copy at 0x25c48c + 220/222 + 146t, verbatim; "
        "a type-5 record's machine window does not carry them": all(v == w for v, w in got.values()),
        "the trig note lands in the note cell as float semitones (60, 72, 60.5)":
            notes == {"0x3c00": 60.0, "0x4800": 72.0, "0x3c80": 60.5},
        "a type-5 frame reaches record +0x1b4 as 5, with the stock clamp": type_m5 == 5,
        "the stock clamp min(R2, 4) reads frame field 84 + 2t, not the machine type (3 in -> R2 = 3)":
            bool(seen) and seen[0] == 3 and bool(clamp) and clamp[0] == (0, 4),
        "control: without the lookup patch, type 5 is squashed to 0 (FM Tone)": type_ctl == 0,
        "every span we add reads back, after init, as the image put it": all(v == 0 for v in spans.values()),
    }
    return {"ok": all(checks.values()), "checks": checks,
            "numbers": {"fields": {k: {"got": v, "want": w} for k, (v, w) in got.items()},
                        "note_cell": notes, "clamp_R2_R0_track0_init_frame": clamp[:1],
                        "clamp_R2_with_field84_3": seen[:1], "type_with_lookup": type_m5,
                        "type_without_lookup": type_ctl, "span_word_mismatches": spans,
                        "clamp_parcel_at_0x1c294a": clamp_imm}}


# -- step 3: PERC (docs/perc.md) -------------------------------------------------------------------

PERC_TYPE_SLOT = PM.TYPE_REC[1]         # DRIF: TYPE
RETRIG = 4                              # the retrigger run's second note
FX_ON = (0.8, 0.6, 0.5, 0.9, 0.3, 0.4, 0.7)   # AMD AMF EQF EQG FLTF FLTW FLTQ, every effect on
LEAVE = (3, 5)                          # the leave run: FM Tone in the frames of blocks 3-4 (the
                                        # record follows a block later: PERC again from block 6)
TYPE_SWITCH = 3                         # the type-switch run turns TYPE at this block, no new note


def perc_type_word(k: int) -> int:
    """the frame word that selects machine K (as dnfw.perc.live.Harness sets it)"""
    knob = (k * 128 + 127) // PM.N
    while (knob * PM.N) >> 7 != k:
        knob -= 1
    return knob << 8


def perc_words(k: int, params=None, fx=None) -> dict:
    """frame slot -> word for machine K with PARAMS (eight 0..1, default the owner's) and
    the track effects FX (seven 0..1, default all off)"""
    params = PL.defaults(PM.NAMES[k]) if params is None else params
    out = {PERC_TYPE_SLOT: perc_type_word(k)}
    for (_rid, slot, lo, top), x in zip(PM.PARAMS + PM.FX_PARAMS, list(params) + list(fx or PL.FX_OFF)):
        out[slot] = PL.word_of(x, top, lo)
    return out


def perc_series(run, t) -> list[float]:
    return [x for blk in run["perc"] if t in blk for x in blk[t]["out"]]


def perc_exact(run) -> tuple[int, int, int]:
    """(type-5 voice-blocks checked, output words differing, state words differing)"""
    n = o = st = 0
    for blk in run["perc"]:
        for v in blk.values():
            n += 1
            o += v["out_mismatches"]
            st += v["state_mismatches"]
    return n, o, st


def step_perc(init, sound, machines, blocks, cold=None) -> dict:
    def frames(k, note=0x3C00, trig=(1,), params=None, others=None, other_words=None):
        def fb(b):
            f = base_frame(sound, machines, overrides=perc_words(k, params), note=note, trigger=b in trig,
                           others=others, trigger_others=True)
            for t, words in (other_words or {}).items():
                for slot, w in words.items():
                    f.param(t, slot, w)
            return f.to_bytes()
        return fb

    # the 25 Machinedrum machines (v0.17), eight tracks at a time (track t of group g plays
    # machine 8 g + t, all triggered on block 1): four runs, up to eight PERC slots busy
    runs = {}
    groups_n = (PM.N + 7) // 8
    for g in range(groups_n):
        t0 = time.perf_counter()
        n_g = min(8, PM.N - 8 * g)
        runs[f"g{g}"] = run_blocks(init, frames(8 * g, others={t: 5 for t in range(1, n_g)},
                                               other_words={t: perc_words(8 * g + t) for t in range(1, n_g)}),
                                   blocks)
        print(f"    machines {8 * g}-{8 * g + n_g - 1}: {round(time.perf_counter() - t0)} s", flush=True)
    rs = PM.NAMES.index("TRX-RS")
    sd = PM.NAMES.index("TRX-SD")
    hh = PM.NAMES.index("EFM-HH")
    runs["note60"] = run_blocks(init, frames(rs), blocks)
    runs["single_sd"] = run_blocks(init, frames(sd), blocks)
    runs["note72"] = run_blocks(init, frames(rs, note=0x4800), blocks)
    # v0.17: the Machinedrum's sine, which the DSP fills itself 1,024 words a block
    runs["sine"] = run_blocks(cold or init, frames(0, trig=()), MDK.Z_N // MDK.Z_PER_BLOCK + 1)
    runs["retrig"] = run_blocks(init, frames(sd, trig=(1, RETRIG)), blocks)
    runs["silent"] = run_blocks(init, frames(0, trig=()), blocks)
    # TYPE turned mid-note: the voice keeps the machine its note latched
    # (only TYPE moves: the parameters stay TRX-BD's, which the voice goes on reading)
    runs["type_switch"] = run_blocks(init, lambda b: base_frame(
        sound, machines, overrides={**perc_words(0), PERC_TYPE_SLOT: perc_type_word(0 if b < TYPE_SWITCH else hh)},
        trigger=b == 1).to_bytes(), blocks)
    # every parameter at its top, and at its bottom, on an FM machine and a TRX one
    # v0.12: the track effects, every one on (AM, EQ boost, high and low pass, resonance)
    runs["fx"] = run_blocks(init, lambda b: base_frame(
        sound, machines, overrides=perc_words(sd, fx=FX_ON), trigger=b == 1).to_bytes(), blocks)
    # v0.12: the track leaves PERC while it rings and comes back with no new note: silent
    runs["leave"] = run_blocks(init, lambda b: base_frame(
        sound, machines, t0=0 if LEAVE[0] <= b < LEAVE[1] else 5, overrides=perc_words(sd),
        trigger=b == 1).to_bytes(), blocks)
    runs["tops"] = run_blocks(init, frames(PM.NAMES.index("EFM-CB"), params=[1.0] * 8), blocks)
    runs["bottoms"] = run_blocks(init, frames(PM.NAMES.index("TRX-CY"), params=[0.0] * 8), blocks)
    # v0.31: a Machinedrum voice rests once the chain's block has stayed silent
    # PP.MNM_QUIET_BLOCKS blocks (as the Monomachine's, v0.29), and its next note wakes it.
    # GND-SN with every control at its top never decays; the chain's silence is made right
    # after track 0's amp, as in step_mnm's rest run. The control: the same without it.
    rest_at = PP.MNM_QUIET_BLOCKS + 4
    sn = PM.NAMES.index("GND-SN")
    hushed = {"on": True}

    def hush(r):
        if hushed["on"] and len(r_seen) < rest_at - 1:
            buf = m2.word(r.state, PP.BUFFERS) or 0
            for k in range(BLOCK):
                m2.poke(r.state, buf + 4 * k, 0)
    r_seen = []
    runs["rest"] = _slim(run_blocks(init, frames(sn, trig=(1, rest_at), params=[1.0] * 8), rest_at + 3,
                                    extra_hooks={dsp.SMP_SW: lambda r: r_seen.append(1), AMP_RETURN: hush}))
    hushed["on"] = False
    runs["rest_ctl"] = _slim(run_blocks(init, frames(sn, trig=(1,), params=[1.0] * 8), rest_at + 3))
    ok_runs = all(r["ok"] for r in runs.values())
    exact = {k: perc_exact(r) for k, r in runs.items() if r["ok"]}
    peaks = {PM.NAMES[k]: V.peak(perc_series(runs[f"g{k // 8}"], k % 8)) if runs[f"g{k // 8}"]["ok"] else None
             for k in range(PM.N)}
    m0 = runs["g0"]
    zc60 = zero_crossings(perc_series(runs["note60"], 0)) if runs["note60"]["ok"] else 0
    zc72 = zero_crossings(perc_series(runs["note72"], 0)) if runs["note72"]["ok"] else 0
    groups = [sorted({t for blk in runs[f"g{g}"]["perc"] for t in blk}) if runs[f"g{g}"]["ok"] else []
              for g in range(groups_n)]
    sine_ok = False
    if runs["sine"]["ok"]:
        st = runs["sine"]["state"].state
        L = PL.layout()
        got = [round(V.bits_f32(m2.word(st, L.md.T["sine"] + 4 * k) or 0) * 2 ** 23) for k in range(MDK.SINE_N)]
        sine_ok = got == MDK.md_sine_words()
        # and the packed tables, unpacked into their floats (unpack_fill), word for word
        from dnfw.md import bench as MDB
        want = MDB.table_mem(L.md)
        lo, hi = L.md.tables, L.md.tables + 4 * MDK.Z_N      # (v0.26: what ships is elsewhere)
        tables_ok = all((m2.word(st, a) or 0) == want.get(a, 0) for a in range(lo, hi, 4))
        sine_ok = sine_ok and tables_ok
    runs["sine"].pop("state", None)
    sw = runs["type_switch"]
    sw_state = [blk[0]["out"] for blk in sw["perc"] if 0 in blk] if sw["ok"] else []
    base = perc_series(runs["g0"], 0)
    sw_series = perc_series(sw, 0)
    rt = perc_series(runs["retrig"], 0)
    one = perc_series(runs["single_sd"], 0)
    silent = perc_series(runs["silent"], 0)
    trig_bits = [x[0]["trig"] for x in m0["t5_inputs"] if 0 in x] if m0["ok"] else []
    fxs = perc_series(runs["fx"], 0)
    def rest_pk(name, b):
        r = runs[name]
        return V.peak(r["perc"][b][0]["out"]) if r["ok"] and b < len(r["perc"]) and 0 in r["perc"][b] else None
    rest_quiet = rest_pk("rest", rest_at - 2)
    rest_ctl = rest_pk("rest_ctl", rest_at - 2)
    rest_wake = max((rest_pk("rest", b) or 0.0) for b in (rest_at, rest_at + 1))
    lv = runs["leave"]
    back = [x for b, blk in enumerate(lv["perc"]) if b >= LEAVE[1] and 0 in blk for x in blk[0]["out"]] if lv["ok"] else []
    before = [x for b, blk in enumerate(lv["perc"]) if b < LEAVE[0] and 0 in blk for x in blk[0]["out"]] if lv["ok"] else []
    n = {"perc_exact_voice_blocks_out_state_mismatches": exact,
         "peaks_by_machine": peaks,
         "loop_entries_m0": m0.get("loop_entries"),
         "trig_bits_m0": trig_bits,
         "zero_crossings_TRX-RS_note60_note72": (zc60, zc72),
         "tracks_rendered_per_group": groups,
         "model_steps_per_block": {k: max((v["model_steps"] for blk in r["perc"] for v in blk.values()), default=0)
                                   for k, r in runs.items() if r["ok"]},
         "amp_out_peak_m0": V.peak(m0["amp_out"]) if m0["ok"] else None,
         "silent_peak": V.peak(silent) if silent else 0.0,
         "rest_quiet_control_wake": (rest_quiet, rest_ctl, rest_wake),
         "instructions_per_block_m0": round(m0.get("instructions", 0) / max(blocks, 1)),
         "wall_s": {k: r.get("wall_s") for k, r in runs.items()},
         "halts": {k: r.get("halt") for k, r in runs.items() if not r["ok"]}}
    checks = {
        "every run returns every block": ok_runs,
        "PERC is entered by the image's own JUMP (the block counter's), once a block":
            m0.get("loop_entries") == blocks,
        "the trigger bit is seen on the trigger block only": trig_bits == [b == 1 for b in range(len(trig_bits))],
        "every type-5 track's buffer and state, every block of every run, are bit-exact to "
        "dnfw.perc.program run on the DSP's memory at PERC's entry":
            ok_runs and all(v[0] > 0 and v[1] == 0 and v[2] == 0 for k, v in exact.items() if k != "silent")
            and exact.get("silent", (0, 1, 1))[1:] == (0, 0),
        # (TRX-MA's shaker builds up over a second: 0.004 in its first 8 blocks, as the MD's)
        f"all {PM.N} Machinedrum machines sound at the Machinedrum's defaults (peak > 0.002 within {blocks} blocks)":
            all(v is not None and v > 0.002 for v in peaks.values()),
        "v0.17: the DSP's sine is the Machinedrum's own table, and its unpacked tables the firmware's, word for word, once filled": sine_ok,
        "nothing is non-finite or above 4.0 in any PERC buffer":
            ok_runs and all(math.isfinite(x) and abs(x) <= 4.0 for r in runs.values() for blk in r["perc"]
                            for v in blk.values() for x in v["out"]),
        "TRX-BD is heard at the amp's output (peak > 0.02)": bool(n["amp_out_peak_m0"]) and n["amp_out_peak_m0"] > 0.02,
        "v0.17: the note does not tune a Machinedrum machine (as on the Machinedrum): note 72 is note 60":
            zc72 == zc60 > 0,
        "up to eight PERC tracks at once are all rendered, in each group":
            groups == [list(range(min(8, PM.N - 8 * g))) for g in range(groups_n)],
        "TYPE turned mid-note leaves the note on its machine (track 0 identical to the untouched TRX-BD's)":
            bool(sw_series) and sw_series == base,
        "a second note restarts the voice (the retrigger run departs from the single note's at it)":
            bool(rt) and rt[:BLOCK * RETRIG] == one[:BLOCK * RETRIG] and rt[BLOCK * RETRIG:] != one[BLOCK * RETRIG:],
        "control: no trigger is silent (every PERC sample 0)": bool(silent) and all(x == 0.0 for x in silent),
        "v0.12: the track effects change the sound (every one on: the block differs from TRX-SD's own)":
            bool(fxs) and bool(one) and fxs != one and all(math.isfinite(x) for x in fxs),
        "v0.31: a Machinedrum voice whose sound has died away after the chain rests (renders nothing), "
        "its next note wakes it; the control, never hushed, still renders":
            rest_quiet == 0.0 and rest_ctl is not None and rest_ctl > 0.005 and rest_wake > 0.005,
        "v0.12: a track that leaves PERC while it rings is silent when it comes back with no note":
            bool(before) and V.peak(before) > 0.005 and len(back) >= BLOCK * 2
            and all(x == 0.0 for x in back),
    }
    return {"ok": all(checks.values()), "checks": checks, "numbers": n, "runs": runs}


# -- step 3g: the frame-time guard (v0.27, dnfw.perc.guard) ---------------------------------------

def _after_emuclk(name: str) -> list[int]:
    """sw addresses of the instructions after each `R8 = EMUCLK;` in NAME.asm (its object's offsets)."""
    spec = json.loads((SHARC / f"{name}.json").read_text(encoding="utf-8"))
    src = [ln.split("//", 1)[0].strip() for ln in (SHARC / f"{name}.asm").read_text().splitlines()]
    src = [c for c in src if c and not c.startswith(".") and not c.endswith(":")]
    offs = spec["instruction_offsets"]
    assert len(offs) == len(src), f"{name}: {len(offs)} offsets, {len(src)} instructions"
    base = int(spec["load_sw"], 0) if isinstance(spec["load_sw"], str) else spec["load_sw"]
    return [base + offs[k + 1] // 2 for k, c in enumerate(src) if c == "R8 = EMUCLK;"]


def _emuclk_sites(name: str) -> list[tuple[int, str]]:
    """v0.646: (the sw address after each `R8 = EMUCLK;` in NAME.asm, the instruction there), to tell
    a guard's reads from the others' (the meter, the end mark)"""
    spec = json.loads((SHARC / f"{name}.json").read_text(encoding="utf-8"))
    src = [ln.split("//", 1)[0].strip() for ln in (SHARC / f"{name}.asm").read_text().splitlines()]
    src = [c for c in src if c and not c.startswith(".") and not c.endswith(":")]
    offs = spec["instruction_offsets"]
    assert len(offs) == len(src), f"{name}: {len(offs)} offsets, {len(src)} instructions"
    base = int(spec["load_sw"], 0) if isinstance(spec["load_sw"], str) else spec["load_sw"]
    return [(base + offs[k + 1] // 2, src[k + 1]) for k, c in enumerate(src) if c == "R8 = EMUCLK;"]


def step_guard(init, sound, machines, blocks) -> dict:
    """The frame-time guard on quasmod's voices (stereo lane, 2026-12-21, the guard for quasmod: the Machinedrum's PERC
    voices this step drove went with quasmod 1.0; the same facts on sample voices). ONESHOTs (SAMP 4) on tracks 14 and
    15, both struck on block 1. The runner's EMUCLK does not move, so the guard plays every voice (control run: no
    skip). Then the clock is fed as if the frame were spent before track 15's voice from block FORCE on: its buffer is
    all zeros there, the skip counter counts two strikes in its note (v0.49: left out a second time, it stops until
    its next note), and track 14 is the control's bit for bit. v0.646: a sample voice is held to its kind's floor
    (guard.kinds()["SMP"]), v0.29: the newest note plays first, v0.32: the limit from the stock's measured tail."""
    from dnfw.perc import guard as G
    FORCE = 3
    one = SM.TYPE_OF["ONESHOT"]
    floor = G.kinds()["SMP"].floor
    sites = _emuclk_sites("smp")
    s_before = [a for a, nxt in sites if nxt == f"DM({G.START:#x}) = R8;"]
    s_after = [a for a, nxt in sites if nxt == f"R9 = DM({G.START:#x});"]

    def frames(strikes):
        def fb(b):
            f = base_frame(sound, machines, t0=0, trigger=False, others={t: one for t in strikes})
            for t, at_b in strikes.items():
                for slot, w in smp_words({SM.SAMP_REC: 4}).items():
                    f.param(t, slot, w)
                if b == at_b:
                    f.trigger(t)
            return f.to_bytes()
        return fb

    def fed(fb, n_blocks, when, left_of):
        """the clock fed before a sample voice WHEN(block, track, voices so far this block) says, as if LEFT_OF(LIMIT)
        cycles of the frame were left; after it, as if it cost nothing"""
        bb = {"b": -1, "n": 0, "lim": [], "fed": False}

        def s_entry(r):
            bb["b"] += 1
            bb["n"] = 0

        def s_before_h(r):
            t = m2.word(r.state, SMP_L.C["t"]) or 0
            bb["fed"] = when(bb["b"], t, bb["n"])
            bb["n"] += 1
            if bb["fed"]:
                mark0 = m2.word(r.state, G.MARK0) or 0
                lim = m2.word(r.state, G.LIMIT) or 0
                bb["lim"].append(lim)
                r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const((mark0 + lim - left_of(lim)) & 0xFFFFFFFF)

        def s_after_h(r):
            if bb["fed"]:
                r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const(m2.word(r.state, G.START) or 0)
        rr = run_blocks(init, fb, n_blocks, extra_hooks={dsp.PERC_SW: s_entry, s_before[0]: s_before_h,
                                                         s_after[0]: s_after_h})
        rr["skips"] = m2.word(rr["state"].state, G.SKIPS) if rr["ok"] else None
        rr["lim"] = bb["lim"]
        rr.pop("state", None)
        return rr

    def outs(rr, t):
        return [blk.get(t, {}).get("out", []) for blk in rr["smp"]] if rr["ok"] else []
    silent = lambda o: bool(o) and all(x == 0.0 for x in o)                 # noqa: E731
    two = frames({14: 1, 15: 1})
    ctl = fed(two, blocks, lambda b, t, k: False, lambda lim: 0)
    fr = fed(two, blocks, lambda b, t, k: t == 15 and b >= FORCE, lambda lim: -0x1000000)
    c14, c15, f14, f15 = outs(ctl, 14), outs(ctl, 15), outs(fr, 14), outs(fr, 15)
    n = {"guard_reads": [hex(a) for a in s_before + s_after], "control_skips": ctl["skips"], "forced_skips": fr["skips"],
         "track15_peaks": [round(V.peak(o), 4) if o else None for o in f15]}
    checks = {
        "the sample voice's guard reads the clock before and after it (one site each)":
            len(s_before) == 1 and len(s_after) == 1,
        "control: with the clock still, no voice is skipped, both sound": ctl["ok"] and ctl["skips"] == 0
            and len(c15) == blocks and V.peak(c14[-1]) > 0.0 and V.peak(c15[-1]) > 0.0,
        "fed past the limit: track 15 silent from that block, sounding before": fr["ok"] and len(f15) == blocks
            and all(silent(f15[b]) for b in range(FORCE, blocks)) and f15[:FORCE] == c15[:FORCE]
            and max(V.peak(o) for o in f15[:FORCE]) > 0.0,
        "... two skips counted (left out twice in its note, it stops), and track 14 the control's bit for bit":
            fr["skips"] == 2 and f14 == c14,
    }
    # v0.646 (the owner, 2026-11-28: "Voices tend to drop out quite often"): a sample voice is held to its kind's floor
    # (30,000 cycles: what it costs, about 20,000, x 1.5). An ONESHOT on track 15, struck on block 1; from block 2 the
    # clock fed as if LEFT cycles were left before its voice. LEFT 45,000, over the floor: it plays on, block for block
    # as with the clock still. LEFT 20,000, under it: left out in block 2, stopped in block 3, two skips, silent after
    solo = frames({15: 1})
    s_still = fed(solo, 6, lambda b, t, k: False, lambda lim: 0)
    s_mid = fed(solo, 6, lambda b, t, k: t == 15 and b >= 2, lambda lim: 45_000)
    s_low = fed(solo, 6, lambda b, t, k: t == 15 and b >= 2, lambda lim: 20_000)
    assert 20_000 < floor < 45_000
    o_still, o_mid, o_low = outs(s_still, 15), outs(s_mid, 15), outs(s_low, 15)
    pk = [V.peak(o) if o else 0.0 for o in o_still]
    n["smp_floor"] = {"floor": floor, "limit": sorted(set(s_mid["lim"])), "skips_45k": s_mid["skips"],
                      "skips_20k": s_low["skips"], "peaks_still": [round(x, 4) for x in pk]}
    checks[f"v0.646: an ONESHOT with 45,000 cycles left (over its floor {floor}) plays on, block for block as with the "
           "clock still, none left out"] = (
        s_still["ok"] and s_mid["ok"] and len(o_still) == 6 and o_mid == o_still and max(pk[2:]) > 1e-5
        and s_mid["skips"] == 0 and bool(s_mid["lim"]) and min(s_mid["lim"]) > 45_000)
    checks["v0.646: ... with 20,000 left (under its floor): left out, stopped at its second, two skips counted, silent "
           "after"] = (
        s_low["ok"] and len(o_low) == 6 and o_low[:2] == o_still[:2]
        and all(silent(o) for o in o_low[2:]) and s_low["skips"] == 2)
    # v0.29: the voices newest first. ONESHOTs on tracks 13, 14, 15 struck in turn (blocks 1, 3, 5), the clock fed so
    # that only the first sample voice of a block fits: that one is always the newest note, the older ones left out
    order = fed(frames({13: 1, 14: 3, 15: 5}), 7, lambda b, t, k: k >= 1, lambda lim: -0x1000000)

    def opk(b, t):
        o = outs(order, t)
        return V.peak(o[b]) if order["ok"] and o and o[b] else 0.0
    n["order_peaks"] = [[round(opk(b, t), 3) for t in (13, 14, 15)] for b in range(7)]
    checks["v0.29: newest first: with time for one voice a block, the newest note plays and the older are left out"] = (
        order["ok"] and opk(2, 13) > 0.005 and opk(4, 14) > 0.005 and opk(4, 13) == 0.0
        and opk(6, 15) > 0.005 and opk(6, 13) == 0.0 and opk(6, 14) == 0.0)
    # v0.32: the limit from the stock's measured tail (guard.tail_limit). Each block, before the front door, the
    # clock's words are set as a 666,667-cycle frame would leave them (the last MARK0 a frame back) and idle_load's
    # AFTER moved on by our time (100,000) plus a tail TAIL; LIMIT is read at the sample machines' entry
    P = 666_667

    def limit_of(tail_d, ours=100_000):
        def at_perc(r):
            mark0 = m2.word(r.state, G.MARK0) or 0
            m2.poke(r.state, G.PREV, (mark0 - P) & 0xFFFFFFFF)
            if tail_d is not None:
                pm = m2.word(r.state, G.PREV_MARK) or 0
                m2.poke(r.state, G.OURS_END, (pm + ours) & 0xFFFFFFFF)
                pa = m2.word(r.state, G.PREV_AFTER) or 0
                m2.poke(r.state, G.AFTER, (pa + ours + tail_d) & 0xFFFFFFFF)
        got = []
        rr = run_blocks(init, solo, 3, extra_hooks={dsp.PERC_SW: at_perc,
                                                    dsp.SMP_SW: lambda r: got.append(m2.word(r.state, G.LIMIT) or 0)})
        rr.pop("state", None)
        return got

    def want(tail_pk):
        six = (P >> 1) + (P >> 4) + (P >> 5) + (P >> 7)
        lim = max(P - tail_pk - (P >> 4) - (P >> 5), P >> 2)   # 0.648-t11: the reserve 3P/32 (P/8 until t10)
        return min(six, lim)
    tl = limit_of(300_000)
    tl_ctl = limit_of(None)
    tl_bad = limit_of(500_000)                 # past 0.7 P: not a reading
    pk = 300_000 - (300_000 >> 12)             # held, eased once
    n["tail_limits"] = {"tail_300k": tl, "none": tl_ctl, "tail_500k": tl_bad}
    checks["v0.32: a measured stock tail of 300,000 cycles sets LIMIT = P - tail - 3P/32 (below 0.6 P)"] = (
        len(tl) == 3 and tl[-1] in (want(pk), want(pk - (pk >> 12))) and tl[-1] < want(0))
    checks["v0.32: ... no reading (the idle task did not run) leaves 0.6 P, as before"] = (
        len(tl_ctl) == 3 and all(x == want(0) for x in tl_ctl))
    checks["v0.32: ... a reading past 0.7 P is not taken: 0.6 P"] = (
        len(tl_bad) == 3 and all(x == want(0) for x in tl_bad))
    return {"ok": all(checks.values()), "checks": checks, "numbers": n}


# -- step 3s: the stress test (v0.32) -----------------------------------------------------------

def step_guardq(init, sound, machines) -> dict:
    """stereo lane (2026-12-21, the guard for quasmod, notes/GUARD.md step 2a): a stereo slot's R work in Elektron's
    stages lands in the stock's tail; the guard takes it out of each TAIL reading (ANY x ST_EXTRA, ANY the slots held)
    and charges the slots held now, so the limit follows the stereo voices block by block. The clock's words are fed at
    the front door as step_guard's v0.32 check feeds them (a 666,667-cycle frame, our time 100,000, then the tail), and
    ANY set there (back to 0 at the sample machines' entry: no slot is really held). LIMIT read at the sample machines'
    entry, against the formula run in Python on the same readings.
    - held: 4 slots, the tail BASE + 4 ST_EXTRA, every block: LIMIT the formula's, the same as the tail alone would give.
    - released: 4 slots for 3 blocks, then none (the tail BASE): the limit rises the next block by 4 ST_EXTRA (the old
      guard held the peak and gave it back over ~3 s).
    - control: no slot, the tail BASE: the formula with no stereo term."""
    from dnfw.perc import guard as G
    from dnfw.sampler import stereo as ST
    P, OURS, BASE, X = 666_667, 100_000, 250_000, G.ST_EXTRA

    def fb(b):
        return base_frame(sound, machines, t0=0, trigger=False).to_bytes()

    def run(slots):
        bb = {"b": -1}
        got = []

        def at_perc(r):
            bb["b"] += 1
            n_ = slots[bb["b"]]
            mark0 = m2.word(r.state, G.MARK0) or 0
            m2.poke(r.state, G.PREV, (mark0 - P) & 0xFFFFFFFF)
            pm = m2.word(r.state, G.PREV_MARK) or 0
            m2.poke(r.state, G.OURS_END, (pm + OURS) & 0xFFFFFFFF)
            pa = m2.word(r.state, G.PREV_AFTER) or 0
            m2.poke(r.state, G.AFTER, (pa + OURS + BASE + n_ * X) & 0xFFFFFFFF)
            m2.poke(r.state, ST.ANY, n_)

        def at_smp(r):
            got.append(m2.word(r.state, G.LIMIT) or 0)
            m2.poke(r.state, ST.ANY, 0)
        rr = run_blocks(init, fb, len(slots), extra_hooks={dsp.PERC_SW: at_perc, dsp.SMP_SW: at_smp})
        rr.pop("state", None)
        return got

    def model(slots):
        """tail_limit on the same readings (guard.py: 0.6875 P bound, the peak held and eased by >> 12, 3P/32, P/4)"""
        six = (P >> 1) + (P >> 4) + (P >> 5) + (P >> 7)
        bound = (P >> 1) + (P >> 3) + (P >> 4)
        tail, out = 0, []
        for n_ in slots:
            rd = BASE + n_ * X - n_ * X
            if 0 < rd < bound:
                tail = max(tail, rd)
            tail -= tail >> 12
            lim = P - tail - n_ * X - (P >> 4) - (P >> 5)
            out.append(min(six, max(lim, P >> 2)))
        return out
    held, rel, ctl = [4] * 6, [4, 4, 4, 0, 0, 0], [0] * 6
    g_held, g_rel, g_ctl = run(held), run(rel), run(ctl)
    n = {"held": g_held, "released": g_rel, "control": g_ctl,
         "model": {"held": model(held), "released": model(rel), "control": model(ctl)}, "ST_EXTRA": X}
    checks = {
        "guard (quasmod, stereo lane): 4 stereo slots held, the tail 250,000 + 4 ST_EXTRA: LIMIT the formula's "
        "every block, P - TAIL - 4 ST_EXTRA - 3P/32": g_held == model(held),
        "guard: the 4 slots released at block 3: the limit 4 ST_EXTRA higher that block (not held for seconds)":
            g_rel == model(rel) and g_rel[3] - g_rel[2] >= 4 * X - 1000,
        "guard: no slot (the control): the tail alone, as before": g_ctl == model(ctl),
    }
    return {"ok": all(checks.values()), "checks": checks, "numbers": n}


def step_shed(init, sound, machines) -> dict:
    """stereo lane (2026-12-21, the guard for quasmod, notes/GUARD.md steps 2b and 3; Eugene: "when time runs short,
    stereo width first; then drop the oldest notes, the newest always plays"). The runner's clock stands still, so the
    plan's reading of the clock (perc.asm's `R8 = EMUCLK` before `R9 = DM(MARK0)`) is fed on the FORCED blocks: the
    voices start LIMIT - RESERVE - PLAN_VA + 1,000 into the frame, a shortfall of 1,000 cycles.
    - width: KICK as a stereo sample, R = -L/2, on track 0 (it holds a slot). Short on block D: the plan marks it
      (PLAN_DEMOTE), it fades to the mix over FADE_BLOCKS and its slot is freed (ANY 0, DEMOTES 1, nothing fading).
      Once the slot is given back, track 0's share each block (TRACK_BUF is not cleared between blocks in the runner:
      block minus block) departs from the same note set MONO from its start less and less: the stock chain's state
      still holds the L it had, and that dies away at the chain's own rate, ~5 % a block (O-24, closed: not a
      fault). The voice's own block is the ramp, then the mix, within 2^-12: test_stereo_fade (model).
    - steal: ONESHOTs on tracks 14 (struck on block 1) and 15 (block 3), mono. Short on block 5: the plan steals 14,
      the oldest (STEALS 1): its block 5 fades to 0 at its last sample, then silence; track 15 bit for bit the
      control's (not short). Short on block 3, track 15's own strike block: 14 is stolen, 15 (struck this block)
      plays, bit for bit. (The runner's trigger raises the note-off with the note-on, so both notes count as
      released there.)
    - released first (Eugene, 2026-12-21): 14 struck on block 1 and held (note-on only), 15 struck on block 3 and let
      go on block 4 (its note-off, frame +36). Short on block 5: 15, the newer but released, is stolen (RELEASED
      bit 15, not 14); 14, the oldest, held, plays bit for bit the control's."""
    from dnfw.perc import guard as G
    ONE = SM.TYPE_OF["ONESHOT"]
    plan_at = [a for a, nxt in _emuclk_sites("perc") if nxt == f"R9 = DM({G.MARK0:#x});"]
    assert len(plan_at) == 1, plan_at
    kpcm = [max(-32767, min(32767, round(x * 32767))) for x in SL.test_samples()[0]]
    rpcm = [-(x // 2) for x in kpcm]
    rate_w = struct.unpack("<I", struct.pack("<f", SL.test_rates()[0]))[0]
    at = dsp.SMP_POOL_DDR + 0x100000
    D, NB = 4, 16

    def fl(w):
        return struct.unpack("<f", struct.pack("<I", w & 0xFFFFFFFF))[0]

    def short_hook(bb, forced):
        def h(r):
            if bb["b"] in forced:
                w = lambda a: m2.word(r.state, a) or 0                       # noqa: E731
                now = w(G.MARK0) + w(G.LIMIT) - w(G.RESERVE) - w(G.PLAN_VA) + 1000
                r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const(now & 0xFFFFFFFF)
        return h

    def width(words, fmt, forced=(), instant=False, mono_set=False):
        bb = {"b": -1}
        tb, anys = [], []

        def entry(r):
            bb["b"] += 1
            if bb["b"] == 0:
                for k, w_ in enumerate(words):
                    m2.poke(r.state, at + 4 * k, w_)
                m2.poke(r.state, ST.CUT_AGE, ST.CUT_QUIET)       # as step_stereo: no voice cut lately
            for k, w_ in enumerate((at, len(kpcm), rate_w, fmt)):
                m2.poke(r.state, dsp.SMP_POOL_DDR + 8 + 4 * k, w_)

        def at_smp(r):
            if instant and bb["b"] == D:                       # a one-block fade, the slot freed at once after
                m2.poke(r.state, ST.FADE, 2)
                m2.poke(r.state, ST.FADEMASK, 1)
                m2.poke(r.state, ST.FADEN, 1)

        def after_sum(r):
            anys.append(m2.word(r.state, ST.ANY) or 0)
            tb.append([fl(m2.word(r.state, ST.TRACK_BUF + 4 * i) or 0) for i in range(64)])

        def fb(b):
            ov = smp_words()
            if mono_set:                                                   # FUNC + D's MONO: no slot, the mix
                ov[SM.ST_SLOT] = SM.ST_MONO_VALUE
            f = base_frame(sound, machines, t0=ONE, overrides=ov, trigger=b == 1)   # as step_stereo: SAMP 1, LEV
            f.header(FR.FILTER, 0, FR.FILTER_TO_DSP[0])
            return f.to_bytes()
        rr = run_blocks(init, fb, NB, extra_hooks={dsp.PERC_SW: entry, dsp.SMP_SW: at_smp, ST.SUM_POST_SITE + 3: after_sum,
                                                   plan_at[0]: short_hook(bb, forced)})
        st_ = rr.pop("state", None)
        if st_ is not None:
            w = lambda a: m2.word(st_.state, a) or 0                       # noqa: E731
            rr["end"] = {"DEMOTES": w(G.DEMOTES), "FADEN": w(ST.FADEN), "FADEMASK": w(ST.FADEMASK),
                         "STMASK": w(ST.STMASK), "FADE0": w(ST.FADE)}
        rr["tb"], rr["anys"] = tb, anys

        return rr

    st2 = lambda lp, rp: [(a & 0xFFFF) | (b & 0xFFFF) << 16 for a, b in zip(lp, rp)]   # noqa: E731
    mix = [(a + b) // 2 for a, b in zip(kpcm, rpcm)]
    mono = lambda pcm: [(pcm[k] & 0xFFFF) | (pcm[k + 1] & 0xFFFF) << 16 for k in range(0, len(pcm) - 1, 2)]   # noqa: E731
    keep = width(st2(kpcm, rpcm), SM.FMT_I16S)
    shed = width(st2(kpcm, rpcm), SM.FMT_I16S, forced={D})
    instant = width(st2(kpcm, rpcm), SM.FMT_I16S, instant=True)
    mixed = width(mono(mix), SM.FMT_I16)
    monoset = width(st2(kpcm, rpcm), SM.FMT_I16S, mono_set=True)
    def steal(forced, held=False):
        bb = {"b": -1}
        got = []

        def entry(r):
            bb["b"] += 1

        def at_smp(r):
            got.append({k: m2.word(r.state, getattr(G, k)) or 0
                        for k in ("PLAN_OVER", "PLAN_STEAL", "PLAN_DEMOTE", "RELEASED")})

        def fb(b):
            f = base_frame(sound, machines, t0=0, trigger=False, others={14: ONE, 15: ONE})
            for t_ in (14, 15):
                for slot, w_ in smp_words({SM.SAMP_REC: 4}).items():
                    f.param(t_, slot, w_)
            on_only, off_only = (FR.TRIG_MASKS[0], FR.TRIG_MASKS[2]), (FR.TRIG_MASKS[1], FR.TRIG_MASKS[3])
            if b == 1:
                f.trigger(14, masks=on_only) if held else f.trigger(14)
            if b == 3:
                f.trigger(15, masks=on_only) if held else f.trigger(15)
            if b == 4 and held:
                f.trigger(15, masks=off_only)
            return f.to_bytes()
        rr = run_blocks(init, fb, 9, extra_hooks={dsp.PERC_SW: entry, dsp.SMP_SW: at_smp,
                                                  plan_at[0]: short_hook(bb, set(forced))})
        st_ = rr.pop("state", None)
        rr["steals"] = (m2.word(st_.state, G.STEALS) or 0) if st_ is not None else None
        rr["words"] = got
        rr["out"] = {t_: [blk.get(t_, {}).get("out", []) for blk in rr["smp"]] for t_ in (14, 15)} if rr["ok"] else {}
        return rr
    s_ctl, s5, s3 = steal(()), steal({5}), steal({3})
    h_ctl, h5 = steal((), held=True), steal({5}, held=True)
    loud = lambda o: bool(o) and max(abs(x) for x in o) > 0.0               # noqa: E731
    silent = lambda o: bool(o) and all(x == 0.0 for x in o)                 # noqa: E731
    ok_all = all(r["ok"] for r in (keep, shed, instant, mixed, s_ctl, s5, s3, h_ctl, h5))
    def incs(run):          # TRACK_BUF is not cleared between blocks in the runner: each block's own share
        t_ = run["tb"]
        return [[a - b for a, b in zip(t_[k], t_[k - 1])] if k else list(t_[0]) for k in range(len(t_))]

    def dev_from(run, first):
        return [max(abs(a - b) for a, b in zip(x, y)) for x, y in zip(incs(run)[first:], incs(monoset)[first:])]
    after = {"shed": dev_from(shed, 13), "instant": dev_from(instant, 6)} if ok_all and monoset["ok"] else {}
    after_free_ok = bool(after) and all(all(b <= a + 1e-6 for a, b in zip(d, d[1:])) for d in after.values()) \
        and after["instant"][-1] < 0.8 * after["instant"][0]
    n = {"after_free_vs_monoset": {k: [round(x, 5) for x in v] for k, v in after.items()},
         "anys": {"keep": keep["anys"], "shed": shed["anys"], "instant": instant["anys"]},
         "end": {"keep": keep.get("end"), "shed": shed.get("end")},
         "steal_words": {"5": s5["words"][4:7] if ok_all else None, "3": s3["words"][2:5] if ok_all else None},
         "steals": {"ctl": s_ctl["steals"], "5": s5["steals"], "3": s3["steals"], "held_ctl": h_ctl["steals"],
                    "held5": h5["steals"]},
         "released_words": h5["words"][3:7] if ok_all else None}
    o14, o15 = (s5["out"].get(14, []), s5["out"].get(15, [])) if ok_all else ([], [])
    checks = {
        "shed (guard for quasmod): every run completes": ok_all,
        "width: not short, the stereo note keeps its slot to the end (the control)":
            ok_all and keep["anys"][-1] == 1 and keep["end"]["DEMOTES"] == 0,
        "width: short on block 4, the stereo note fades to its mix and gives its slot back (ANY 0, DEMOTES 1, no fade "
        "left)": ok_all and shed["anys"][D] == 1 and shed["anys"][-1] == 0 and shed["end"]["DEMOTES"] == 1
            and shed["end"]["FADEN"] == 0 and shed["end"]["FADEMASK"] == 0 and shed["end"]["STMASK"] == 0,
        "width: once the slot is given back (block 12; the instant control's block 5), track 0's share each block "
        "departs from the note set MONO from its start less and less (the stock chain's memory of L dying away; "
        "one block's control: down by a fifth in 9 blocks)":
            ok_all and monoset["ok"] and after_free_ok,
        "steal: not short, both notes play to the end (the control)": ok_all and s_ctl["steals"] == 0
            and loud(s_ctl["out"][14][8]) and loud(s_ctl["out"][15][8]),
        "steal: short on block 5, the oldest note (track 14) is stolen: its block fades to 0, then silence; track 15 "
        "bit for bit the control's": ok_all and s5["steals"] == 1 and s5["words"][5]["PLAN_STEAL"] == 1 << 14
            and loud(o14[5]) and o14[5][-1] == 0.0 and all(silent(o) for o in o14[6:])
            and o15 == s_ctl["out"][15],
        "steal: short on block 3, track 15's strike block: 14 is stolen and 15 (struck this block) plays, bit for bit":
            ok_all and s3["steals"] == 1 and s3["words"][3]["PLAN_STEAL"] == 1 << 14
            and s3["out"][15] == s_ctl["out"][15] and all(silent(o) for o in s3["out"][14][4:]),
        "released first: 14 held since block 1, 15 let go on block 4; short on block 5, 15 (released) is stolen, not "
        "14 (the oldest, held), which plays bit for bit the control's":
            ok_all and h_ctl["steals"] == 0 and h5["steals"] == 1 and h5["words"][5]["PLAN_STEAL"] == 1 << 15
            and h5["words"][5]["RELEASED"] & (1 << 15) and not h5["words"][5]["RELEASED"] & (1 << 14)
            and loud(h5["out"][15][5]) and h5["out"][15][5][-1] == 0.0 and all(silent(o) for o in h5["out"][15][6:])
            and h5["out"][14] == h_ctl["out"][14] and loud(h_ctl["out"][15][5]),
    }
    return {"ok": all(checks.values()), "checks": checks, "numbers": n}


def step_owed(init, sound, machines, blocks: int = 13) -> dict:
    """stereo lane (2026-12-19, Eugene: take De-Pattern's guard work): an ONESHOT on track 15, struck on block 1, the
    guard made to leave it out (the clock fed as if the frame were spent before its voice) on the blocks in FORCED.
    - De-Pattern's F21/F40: left out on its strike block only, the note is owed and plays from block 2: blocks 2.. the
      still run's 1.., bit for bit, block 1 silent; nothing owed at the end.
    - F24: left out on blocks 1..OWED_LIFE it still plays, from block OWED_LIFE + 1; left out one block more, it is
      dropped: silent to the end (nothing else strikes it).
    - F51: left out on block 1 and its track's machine another sample machine from block 2: the note is dropped
      (silent), where the same run without the change plays it.
    - F30: the frame's length fed at the front door's entry: a late frame (1,000,000 cycles) keeps LIMIT and PERIOD
      and puts SPARE below 0 (the stereo budget's reading); a frame of 700,000 (inside 0.9..1.1) sets both, the control."""
    from dnfw.perc import guard as G
    one = SM.TYPE_OF["ONESHOT"]
    other = SM.TYPE_OF["REPITCH"]
    sites = _emuclk_sites("smp")
    s_before = [a for a, nxt in sites if nxt == f"DM({G.START:#x}) = R8;"]
    s_after = [a for a, nxt in sites if nxt == f"R9 = DM({G.START:#x});"]

    def frames(change=False):
        def sb(b):
            typ = other if change and b >= 2 else one
            f = base_frame(sound, machines, t0=0, trigger=False, others={15: typ})
            for slot, w in smp_words({SM.SAMP_REC: 4}).items():
                f.param(15, slot, w)
            if b == 1:
                f.trigger(15)
            return f.to_bytes()
        return sb

    def run(forced=(), change=False, periods=None):
        bb = {"b": -1, "words": []}
        mark = {"t": 0x10000000}

        def s_entry(r):
            bb["b"] += 1
            if periods is not None:                    # the frame's length as entry() reads it: PREV, then MARK0
                m2.poke(r.state, G.PREV, mark["t"])
                mark["t"] = (mark["t"] + periods(bb["b"])) & 0xFFFFFFFF
                m2.poke(r.state, G.MARK0, mark["t"])

        def s_smp(r):
            bb["words"].append({k: m2.word(r.state, getattr(G, k)) or 0
                                for k in ("LIMIT", "PERIOD", "SPARE", "OWED", "TRIG_EFF")})

        def s_before_h(r):
            if (m2.word(r.state, SMP_L.C["t"]) or 0) == 15 and bb["b"] in forced:
                mark0 = m2.word(r.state, G.MARK0) or 0
                lim = m2.word(r.state, G.LIMIT) or 0
                r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const((mark0 + lim) & 0xFFFFFFFF)

        def s_after_h(r):
            if (m2.word(r.state, SMP_L.C["t"]) or 0) == 15 and bb["b"] in forced:
                r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const(m2.word(r.state, G.START) or 0)
        rr = run_blocks(init, frames(change), blocks, extra_hooks={dsp.PERC_SW: s_entry, dsp.SMP_SW: s_smp,
                                                                   s_before[0]: s_before_h, s_after[0]: s_after_h})
        rr["skips"] = m2.word(rr["state"].state, G.SKIPS) if rr["ok"] else None
        rr["owed_end"] = m2.word(rr["state"].state, G.OWED) if rr["ok"] else None
        rr["words"] = bb["words"]
        rr["out"] = [blk.get(15, {}).get("out", []) for blk in rr["smp"]] if rr["ok"] else []
        rr.pop("state", None)
        return rr

    life = G.OWED_LIFE
    still = run()
    late1 = run(forced={1})
    late_life = run(forced=set(range(1, life + 1)))
    dropped = run(forced=set(range(1, life + 2)))
    changed = run(forced={1}, change=True)
    unchanged = run(forced={1})
    F = G.FRAME_CYCLES
    fr = run(periods=lambda b: {4: 1_000_000, 7: 700_000}.get(b, F))
    silent = lambda o: bool(o) and all(x == 0.0 for x in o)            # noqa: E731
    loud = lambda o: bool(o) and max(abs(x) for x in o) > 0.0           # noqa: E731
    so = still["out"]

    def shifted(rr, by):
        o = rr["out"]
        return (len(o) == len(so) == blocks and all(silent(o[b]) for b in range(1, 1 + by))
                and loud(so[1]) and all(o[b + by] == so[b] for b in range(1, blocks - by)))
    w = fr["words"]
    n = {"skips": {k: r["skips"] for k, r in (("still", still), ("late1", late1), ("late_life", late_life),
                                              ("dropped", dropped), ("changed", changed))},
         "owed_end": {k: r["owed_end"] for k, r in (("late1", late1), ("late_life", late_life),
                                                    ("dropped", dropped), ("changed", changed))},
         "frame_words": w[2:9] if len(w) >= 9 else w,
         "peaks": {k: [round(max((abs(x) for x in o), default=0.0), 5) for o in r["out"]]
                   for k, r in (("still", still), ("late1", late1), ("late_life", late_life),
                                ("dropped", dropped), ("changed", changed))}}
    ok = all(r["ok"] for r in (still, late1, late_life, dropped, changed, unchanged, fr))
    checks = {
        "control: with the clock still the note plays from block 1 and nothing is left out":
            ok and loud(so[1]) and still["skips"] == 0,
        "F21/F40: a note left out on its strike block plays from the next, bit for bit the still run's one block "
        "late; nothing owed after":
            ok and shifted(late1, 1) and late1["owed_end"] == 0,
        f"F24: left out on blocks 1..{life} (OWED_LIFE) it still plays, from block {life + 1}, bit for bit":
            ok and shifted(late_life, life),
        f"F24: left out one block more ({life + 1} blocks) it is dropped: silent to the end, nothing owed":
            ok and all(silent(o) for o in dropped["out"]) and dropped["owed_end"] == 0,
        "F51: owed, and its track another sample machine on the next block: dropped (silent), nothing owed; "
        "the same run without the change plays it":
            ok and all(silent(o) for o in changed["out"]) and changed["owed_end"] == 0 and shifted(unchanged, 1),
        "F30: a late frame (1,000,000 cycles) keeps LIMIT and PERIOD, and puts SPARE below 0":
            ok and len(w) > 7 and w[4]["LIMIT"] == w[3]["LIMIT"] > 0 and w[4]["PERIOD"] == w[3]["PERIOD"] == F
            and (w[4]["SPARE"] ^ 0x80000000) - 0x80000000 < 0,
        "F30 control: a frame of 700,000 (inside 0.9..1.1) sets PERIOD and moves LIMIT":
            ok and len(w) > 7 and w[7]["PERIOD"] == 700_000 and w[7]["LIMIT"] != w[6]["LIMIT"],
    }
    return {"ok": all(checks.values()), "checks": checks, "numbers": n}


def step_va_steal(init, sound, machines, blocks: int = 8) -> dict:
    """stereo lane (2026-12-21, the guard for quasmod, step 3, va's review): the plan steals VA notes inside around(), in
    place of the voice's prep: off() ends it, its buffer zeroed, no note owed. VA voices (DEP 0) on tracks 1, 2, 3.
    - pair: all three struck on block 1; PLAN_STEAL's bit 2 set on block S (as the plan would, after it ran): track 2
      ends (its block S zeroed; off() clears its MAGIC, so its slot starts clean, gate 0, from S + 1; STEALS 1, nothing
      owed) and tracks 1 and 3, which now pair with each other, are the
      control's bit for bit every block (va: "A pairs with C and A's sound is unchanged").
    - plan: struck on blocks 1, 2, 3 in turn; the plan's clock fed short by 1,000 cycles on block 5: the oldest, track
      1, is stolen (PLAN_STEAL bit 1 alone), tracks 2 and 3 the control's bit for bit."""
    from dnfw.perc import guard as G
    from dnfw.va import bench as VAB, machines as FSx           # noqa: PLC0415
    S, TR = 3, (1, 2, 3)
    ws = VAB.words(DEP=0)
    plan_at = [a for a, nxt in _emuclk_sites("perc") if nxt == f"R9 = DM({G.MARK0:#x});"]
    assert len(plan_at) == 1, plan_at
    gate_at = {t: VA_L.slot(t) + 4 * VAP.SW["gate"] for t in TR}

    def frames(strike):
        def fb(b):
            f = base_frame(sound, machines, t0=0, trigger=False, others={t: FSx.TYPE for t in TR})
            on = 0
            for t in TR:
                f.header(FR.NOTE, t, (48 + 4 * t) << 8)
                for c, v in ws.items():
                    f.param(t, FSx.SLOTS[c][1], v)
                if strike[t] == b:
                    on |= 1 << t
            if on:
                f.put(34, on)
            return f.to_bytes()
        return fb

    def run(strike, poke_at=None, short_at=None):
        bb = {"b": -1, "words": []}

        def entry(r):
            bb["b"] += 1

        def at_smp(r):
            if poke_at is not None and bb["b"] == poke_at:
                m2.poke(r.state, G.PLAN_STEAL, 1 << 2)

        def short(r):
            if bb["b"] == short_at:
                w = lambda a: m2.word(r.state, a) or 0                       # noqa: E731
                now = w(G.MARK0) + w(G.LIMIT) - w(G.RESERVE) - w(G.PLAN_VA) + 1000
                r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const(now & 0xFFFFFFFF)

        def after(r):
            bb["words"].append({"gate": {t: m2.word(r.state, a) or 0 for t, a in gate_at.items()},
                                "steal": m2.word(r.state, G.PLAN_STEAL) or 0, "owed": m2.word(r.state, G.OWED) or 0})
        rr = run_blocks(init, frames(strike), blocks, extra_hooks={dsp.PERC_SW: entry, dsp.SMP_SW: at_smp,
                                                                   dsp.PING_SW: after, plan_at[0]: short})
        st_ = rr.pop("state", None)
        rr["steals"] = (m2.word(st_.state, G.STEALS) or 0) if st_ is not None else None
        rr["words"] = bb["words"]
        rr["out"] = {t: [blk.get(t, {}).get("out", []) for blk in rr.get("va", [])] for t in TR} if rr["ok"] else {}
        return rr
    together = {1: 1, 2: 1, 3: 1}
    ctl, pair = run(together), run(together, poke_at=S)
    turns = {1: 1, 2: 2, 3: 3}
    ctl2, planned = run(turns), run(turns, short_at=5)
    ok = all(r["ok"] for r in (ctl, pair, ctl2, planned))
    g = lambda r, t: [w["gate"][t] for w in r["words"]]                     # noqa: E731
    n = {"steals": {"ctl": ctl["steals"], "pair": pair["steals"], "ctl2": ctl2["steals"], "planned": planned["steals"]},
         "gate2": {"ctl": g(ctl, 2) if ok else None, "pair": g(pair, 2) if ok else None},
         "gate1_planned": g(planned, 1) if ok else None,
         "plan_steal": [w["steal"] for w in planned["words"]] if ok else None}
    checks = {
        "va steal: every run completes": ok,
        "va steal: the controls steal nothing, every voice's gate up to the end":
            ok and ctl["steals"] == 0 and ctl2["steals"] == 0 and all(g(ctl, t)[-1] for t in TR),
        "va steal: track 2 stolen on block 3: its block zeroed, its gate 0 from the next (off(): MAGIC cleared, the slot "
        "starts clean), STEALS 1, nothing owed":
            ok and pair["steals"] == 1 and g(pair, 2)[:S + 1] == g(ctl, 2)[:S + 1] and not any(g(pair, 2)[S + 1:])
            and not any(pair["out"][2][S]) and all(w["owed"] == 0 for w in pair["words"]),
        "va steal: ... tracks 1 and 3 (paired with each other now) the control's bit for bit every block":
            ok and pair["out"][1] == ctl["out"][1] and pair["out"][3] == ctl["out"][3],
        "va steal (the plan): short on block 5, the oldest VA note (track 1) is stolen alone; 2 and 3 the control's":
            ok and planned["steals"] == 1 and planned["words"][5]["steal"] == 1 << 1 and not any(g(planned, 1)[6:])
            and not any(planned["out"][1][5])
            and planned["out"][2] == ctl2["out"][2] and planned["out"][3] == ctl2["out"][3],
    }
    return {"ok": all(checks.values()), "checks": checks, "numbers": n}


def step_va_owed(init, sound, machines, blocks: int = 13) -> dict:
    """ep/va (2026-12-20, Eugene: the VA's dropped notes): a VA voice (type 18) on track 15, its note struck on block 1,
    the guard made to leave it out (the clock fed as if the frame were spent before its voice) on the blocks in FORCED,
    as step_owed does for an ONESHOT. The VA's buffer is its voice before stock's AMP (never silent: the oscillators
    run), so a note is told by its GATE word; DEP 0, so the DN2's FLTR envelope (stock's, run whether the voice is or
    not) moves nothing and a late note is bit for bit the still run's, late.
    - left out on block 1: it plays from block 2, the still run's buffers one block late, nothing owed after;
    - left out on blocks 1..OWED_LIFE it plays from OWED_LIFE + 1; one block more, it is dropped (gate never set);
    - owed, and its track an ONESHOT from block 2: dropped, the ONESHOT not struck by it;
    - its note-off (block 4) left out: the note ends on block 5, the still run's buffers from block 4 one block late;
    - an owed note-off and a new note on the block it plays: the new note holds, the owed off used up."""
    from dnfw.perc import guard as G
    from dnfw.va import bench as VAB, machines as FSx           # noqa: PLC0415
    T, OFF = 15, 4
    one = SM.TYPE_OF["ONESHOT"]
    sites = _emuclk_sites("va")
    s_before = [a for a, nxt in sites if nxt == f"DM({G.START:#x}) = R8;"]
    s_after = [a for a, nxt in sites if nxt == f"R9 = DM({G.START:#x});"]
    assert len(s_before) == len(s_after) == 1, (s_before, s_after)
    gate_at = VA_L.slot(T) + 4 * VAP.SW["gate"]
    ws = VAB.words(DEP=0)

    def frames(on=(1,), off=(), change=False):
        def fb(b):
            typ = one if change and b >= 2 else FSx.TYPE
            f = base_frame(sound, machines, t0=0, trigger=False, others={T: typ})
            if typ == FSx.TYPE:
                f.header(FR.NOTE, T, 48 << 8)
                for c, v in ws.items():
                    f.param(T, FSx.SLOTS[c][1], v)
            else:
                for slot, w in smp_words({SM.SAMP_REC: 4}).items():
                    f.param(T, slot, w)
            if b in on:
                f.put(34, 1 << T)
            if b in off:
                f.put(36, 1 << T)
            return f.to_bytes()
        return fb

    def run(forced=(), **kw):
        bb = {"b": -1, "words": []}

        def entry(r):
            bb["b"] += 1

        def after(r):
            bb["words"].append({"gate": m2.word(r.state, gate_at) or 0, "offs": m2.word(r.state, VA_L.offs) or 0,
                                "owed": m2.word(r.state, G.OWED) or 0})

        def before_h(r):
            if (m2.word(r.state, VA_L.t) or 0) == T and bb["b"] in forced:
                mark0 = m2.word(r.state, G.MARK0) or 0
                lim = m2.word(r.state, G.LIMIT) or 0
                r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const((mark0 + lim) & 0xFFFFFFFF)

        def after_h(r):
            if (m2.word(r.state, VA_L.t) or 0) == T and bb["b"] in forced:
                r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const(m2.word(r.state, G.START) or 0)
        rr = run_blocks(init, frames(**kw), blocks, extra_hooks={dsp.PERC_SW: entry, dsp.PING_SW: after,
                                                                 s_before[0]: before_h, s_after[0]: after_h})
        rr["owed_end"] = m2.word(rr["state"].state, G.OWED) if rr["ok"] else None
        rr["words"] = bb["words"]
        rr["gate"] = [w["gate"] for w in bb["words"]]
        rr["out"] = [blk.get(T, {}).get("out", []) for blk in rr.get("va", [])] if rr["ok"] else []
        rr["smp_out"] = [blk.get(T, {}).get("out", []) for blk in rr.get("smp", [])] if rr["ok"] else []
        rr.pop("state", None)
        return rr

    life = G.OWED_LIFE
    still = run()
    late1 = run(forced={1})
    late_life = run(forced=set(range(1, life + 1)))
    dropped = run(forced=set(range(1, life + 2)))
    changed = run(forced={1}, change=True)
    off_still = run(off=(OFF,))
    off_late = run(forced={OFF}, off=(OFF,))
    renote = run(forced={OFF}, on=(1, OFF + 1), off=(OFF,))
    so = still["out"]
    silent = lambda o: bool(o) and all(x == 0.0 for x in o)            # noqa: E731
    on_ = lambda g: g != 0                                              # noqa: E731

    def shifted(rr, ref, by, start=1):
        o, r0 = rr["out"], ref["out"]
        return (len(o) == len(r0) == blocks and all(silent(o[b]) for b in range(start, start + by))
                and all(o[b] == r0[b] for b in range(start))
                and all(o[b + by] == r0[b] for b in range(start, blocks - by)))

    def gate_from(rr, b0):
        g = rr["gate"]
        return len(g) == blocks and not any(on_(x) for x in g[:b0]) and all(on_(x) for x in g[b0:])
    n = {"gate": {k: [int(on_(x)) for x in r["gate"]] for k, r in (("still", still), ("late1", late1),
         ("late_life", late_life), ("dropped", dropped), ("changed", changed), ("off_still", off_still),
         ("off_late", off_late), ("renote", renote))},
         "owed_end": {k: r["owed_end"] for k, r in (("late1", late1), ("late_life", late_life), ("dropped", dropped),
                                                    ("changed", changed))},
         "offs": [w["offs"] for w in off_late["words"]]}
    ok = all(r["ok"] for r in (still, late1, late_life, dropped, changed, off_still, off_late, renote))
    og, lg = off_still["gate"], off_late["gate"]
    checks = {
        "VA control: with the clock still the note starts on block 1": ok and gate_from(still, 1),
        "VA: a note left out on its strike block starts on the next, bit for bit the still run's one block late; "
        "nothing owed after":
            ok and gate_from(late1, 2) and shifted(late1, still, 1) and late1["owed_end"] == 0,
        f"VA: left out on blocks 1..{life} (OWED_LIFE) it still starts, on block {life + 1}, bit for bit":
            ok and gate_from(late_life, life + 1) and shifted(late_life, still, life),
        f"VA: left out one block more ({life + 1} blocks) it is dropped: never struck, nothing owed":
            ok and not any(on_(x) for x in dropped["gate"]) and dropped["owed_end"] == 0,
        "VA: owed, and its track an ONESHOT from block 2: dropped, the ONESHOT silent (not struck by it), nothing owed":
            ok and all(silent(o) for o in changed["smp_out"][2:]) and len(changed["smp_out"]) == blocks
            and changed["owed_end"] == 0,
        f"VA: its note-off left out (block {OFF}) ends the note on block {OFF + 1}, the still run's from block {OFF} "
        "one block late; nothing left owed":
            ok and len(og) == len(lg) == blocks and on_(og[OFF - 1]) and not on_(og[OFF])
            and on_(lg[OFF]) and not any(on_(x) for x in lg[OFF + 1:]) and shifted(off_late, off_still, 1, OFF)
            and off_late["words"][OFF]["offs"] == 1 << T and off_late["words"][-1]["offs"] == 0,
        "VA: an owed note-off and a new note on the block it plays: the new note holds, the off used up":
            ok and len(renote["gate"]) == blocks and all(on_(x) for x in renote["gate"][1:])
            and renote["words"][-1]["offs"] == 0,
    }
    return {"ok": all(checks.values()), "checks": checks, "numbers": n}


def step_stress(init, sound, machines) -> dict:
    """v0.32: the DSP's time under load, with the clock made to move. The runner's EMUCLK
    stands still; here every read of it in our code (the guard's, our end mark, the meter)
    gets the block's start plus K x the instructions run in the block so far, MARK0 the
    block's start and MARK our entry, a frame P apart: the guard then works as on the unit,
    K standing for what a DN2 cycle costs an instruction (memory stalls: the unit's load is
    several times its instruction count; K = 3 here, past what v0.27..v0.31 were measured
    at). Scenario A (depaffect's): sixteen PERC voices, EFM-SD, a new note on the next voice
    each block (dynamic allocation). B: two SID and two VA voices (ep/va) and
    four PERC. Each block must end, our voices done by 0.8 P (the guard checks before each
    voice; one voice may run past LIMIT by its own cost), the newest note heard, voices
    left out (and counted) when time is short, nothing non-finite."""
    from dnfw.perc import guard as G
    from dnfw.mnm import machines as MMx
    K, P = 3, 666_667
    VA_K = int(os.environ.get("DNFW_VA_K", "9"))     # ep/va: scenario V
    sites = set(_after_emuclk("perc")) | set(_after_emuclk("smp")) | set(_after_emuclk("va"))
    efm = PM.NAMES.index("EFM-SD")
    td = PM.NAMES.index("TRX-BD")
    res = {}
    # v0.34 (docs/timing-model.md): the clock charged by where each access lands, as the
    # unit does (cost is memory, not instructions: docs/others-dn2-research.md), instead of
    # K an instruction: cycles = instructions + MEM_SCALE x (4 x L2 + 10 x DDR), the weights
    # complex-ping's, MEM_SCALE from the silent frame (step 3c's calibration: the unit's
    # 416,000 cycles against the runner's counts). Scenario F runs C's worst case on it.
    counts, undo_counts = _count_memory()
    # (3c's calibration, 2026-10-31: the silent block is 170,461 instructions, 1,032 L2 and
    # 26,923 DDR accesses in the runner; the unit's 416,000 cycles give S = 0.898)
    MEM_SCALE = float(os.environ.get("DNFW_MEM_SCALE", "0.9"))

    def scenario(name, blocks, frame_of, memory_clock=False, va_k=0):
        b_now = {"b": 0, "va": None}
        ends = []

        def cycles(r):
            n = getattr(r, "steps_n", 0)
            if not memory_clock:            # (ep/va: VA_K more an instruction from the VA's entry on)
                return K * n + (va_k * (n - b_now["va"]) if va_k and b_now["va"] is not None else 0)
            return int(n + MEM_SCALE * (4 * counts["L2"] + 10 * counts["DDR"]))

        def clock(r):
            base = (b_now["b"] + 1) * P
            r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const((base + cycles(r)) & 0xFFFFFFFF)

        def at_dispatch(r):
            for k in ("L1", "L2", "DDR"):
                counts[k] = 0
            counts["on"] = memory_clock

        def at_perc(r):
            base = (b_now["b"] + 1) * P
            m2.poke(r.state, G.MARK0, base & 0xFFFFFFFF)
            m2.poke(r.state, G.MARK, (base + cycles(r)) & 0xFFFFFFFF)

        def at_va(r):
            b_now["va"] = getattr(r, "steps_n", 0)
        hooks = {dsp.PERC_SW: at_perc, m3.DISPATCH: at_dispatch, **({dsp.VA_SW: at_va} if va_k else {})}
        hooks.update({s: clock for s in sites})
        got = {"limit": [], "end": [], "skips": []}

        def fb(b):
            b_now.update(b=b, va=None)
            return frame_of(b)
        rr = run_blocks(init, fb, blocks, extra_hooks=hooks)
        st = rr.get("state")
        skips = m2.word(st.state, G.SKIPS) if rr["ok"] else None
        end = m2.word(st.state, G.OURS_END) if rr["ok"] else None
        mark0 = m2.word(st.state, G.MARK0) if rr["ok"] else None
        limit = m2.word(st.state, G.LIMIT) if rr["ok"] else None
        rr.pop("state", None)
        return rr, skips, ((end - mark0) & 0xFFFFFFFF) if end is not None else None, limit

    def a_frame(b):
        f = base_frame(sound, machines, overrides=perc_words(efm), trigger=False, others={t: 5 for t in range(1, 16)})
        for t in range(1, 16):
            for slot, w in perc_words(efm).items():
                f.param(t, slot, w)
        f.trigger(b % 16)
        return f.to_bytes()
    ra, sa, ea, la = scenario("A", 20, a_frame)
    # ep/va: this branch has SID and the VA where t18 had VO-6, DDRW and DENS (7b787f50): B, two of each; D, in turn
    from dnfw.va import bench as VAB, machines as VAM      # noqa: PLC0415
    sidk = MMx.NAMES.index("SID 6581")

    def va_words(r=None):
        """the VA's parameter words: a pulse with the filter working, or every knob at random"""
        ws = VAB.words(WAV1=2, PW1=30, FRQ=70, RES=110, DEP=40) if r is None else {
            c: r.randrange(128) << 8 for c in VAB.words()}
        return {VAM.SLOTS[c][1]: w for c, w in ws.items()}

    def b_frame(b):
        f = base_frame(sound, machines, t0=MMx.TYPES[sidk], trigger=False,
                       others={1: VAM.TYPE, 2: MMx.TYPES[sidk], 3: VAM.TYPE, **{t: 5 for t in range(4, 8)}})
        for t in range(4):
            for slot, w in (va_words() if t % 2 else mnm_words(sidk)).items():
                f.param(t, slot, w)
        for t in range(4, 8):
            for slot, w in perc_words(td).items():
                f.param(t, slot, w)
        if b % 2 == 0:
            f.trigger((b // 2) % 8)
        return f.to_bytes()
    rb, sb, eb, lb = scenario("B", 16, b_frame)

    # v0.33, the worst cases (the owner's list): C, sixteen P-I voices (the heaviest
    # Machinedrum family), a new note on the next voice every block with every control
    # moving (p-locks on every step); D, sixteen Monomachine voices (VO-6 and DENS in
    # turn), the same; E, one track retriggered every block (zuzsw's RTRG at 1/80 and
    # faster) beside fifteen sounding EFM voices
    import random as _rr
    rnd = _rr.Random(80)
    pi = [k for k, n in enumerate(PM.NAMES) if n.startswith("PI-")]

    def c_frame(b):
        f = base_frame(sound, machines, overrides=perc_words(pi[0]), trigger=False, others={t: 5 for t in range(1, 16)})
        for t in range(16):
            k = pi[(t + b) % len(pi)]
            # (v0.33, Moog: a PERC track burst into noise, then all silent: the track effects
            # too, at random, the resonant filters included)
            for slot, w in perc_words(k, params=[rnd.random() for _ in range(8)],
                                      fx=[rnd.random() for _ in range(7)]).items():
                f.param(t, slot, w)
        f.trigger(b % 16)
        return f.to_bytes()
    rc, sc, ec, lc = scenario("C", 20, c_frame)

    def d_frame(b):
        f = base_frame(sound, machines, t0=MMx.TYPES[sidk], trigger=False,
                       others={t: VAM.TYPE if t % 2 else MMx.TYPES[sidk] for t in range(1, 16)})
        for t in range(16):
            for slot, w in (va_words(rnd) if t % 2 else
                            mnm_words(sidk, [rnd.randrange(128) for _ in range(8)])).items():
                f.param(t, slot, w)
        f.trigger(b % 16)
        return f.to_bytes()
    rd, sd, ed, ld = scenario("D", 20, d_frame)

    # ep/va: V, sixteen VA voices, a new note every block, every knob at random every block, on the K clock with the
    # VA's code dearer still (time runs short: the unit's stalls are not known); W, the same on the memory clock
    def v_frame(b):
        f = base_frame(sound, machines, t0=VAM.TYPE, trigger=False, others={t: VAM.TYPE for t in range(1, 16)})
        for t in range(16):
            for slot, w in va_words(rnd).items():
                f.param(t, slot, w)
        f.trigger(b % 16)
        return f.to_bytes()
    rv, sv, ev, lv = scenario("V", 20, v_frame, va_k=VA_K)
    rw, sw, ew, lw = scenario("W", 20, v_frame, memory_clock=True)

    def e_frame(b):
        f = base_frame(sound, machines, overrides=perc_words(td), trigger=False, others={t: 5 for t in range(1, 16)})
        for t in range(1, 16):
            for slot, w in perc_words(efm).items():
                f.param(t, slot, w)
        if b == 1:
            for t in range(1, 16):
                f.trigger(t)
        f.trigger(0)                            # track 0 again, every block
        return f.to_bytes()
    re_, se, ee, le = scenario("E", 16, e_frame)
    rf, sf, ef, lf = scenario("F", 20, c_frame, memory_clock=True)   # v0.34: C's worst case on the memory clock
    # v0.49 (NiKo, v0.47: an ONESHOT kick crunchy beside SID and PERC at ~85 %): G, twelve P-I
    # voices (all controls moving) and a SID on tracks 0..12, an ONESHOT (SAMP 4) on track 15,
    # the last our loop renders, on the memory clock; G0 the ONESHOT alone. The guard holds
    # the sample's time back from PERC's: its output equals G0's in every block
    sid = MMx.TYPES[MMx.NAMES.index("SID 6581")]
    one = SM.TYPE_OF["ONESHOT"]

    def g_frame(b, alone=False):
        others = {15: one} if alone else {**{t: 5 for t in range(1, 12)}, 12: sid, 15: one}
        f = base_frame(sound, machines, t0=0 if alone else 5, overrides=None if alone else perc_words(pi[0]),
                       trigger=False, others=others)
        if not alone:
            for t in range(12):
                for slot, w in perc_words(pi[(t + b) % len(pi)], params=[rnd.random() for _ in range(8)]).items():
                    f.param(t, slot, w)
            for slot, w in mnm_words(MMx.NAMES.index("SID 6581")).items():
                f.param(12, slot, w)
            f.trigger(b % 13)
        for slot, w in smp_words({SM.SAMP_REC: 4}).items():
            f.param(15, slot, w)
        if b == 1:
            f.trigger(15)
        return f.to_bytes()
    rg, sg, eg, lg = scenario("G", 16, g_frame, memory_clock=True)
    rg0, _, _, _ = scenario("G0", 16, lambda b: g_frame(b, alone=True), memory_clock=True)
    undo_counts()

    def smp_out(rr, t):
        return [blk.get(t, {}).get("out") for blk in rr.get("smp", [])] if rr["ok"] else []
    g_one, g0_one = smp_out(rg, 15), smp_out(rg0, 15)
    g_same = bool(g_one) and len(g_one) == len(g0_one) and all(a == b for a, b in zip(g_one, g0_one))
    g_heard = sum(1 for o in g0_one[2:] if o and V.peak(o) > 1e-5)

    def newest_heard(rr, every):
        if not rr["ok"]:
            return 0.0
        hits = tot = 0
        for b in range(2, len(rr["perc"])):
            t = (b - 1) % every if every == 16 else None
            if t is None:
                continue
            tot += 1
            blk = rr["perc"][b]
            if t in blk and V.peak(blk[t]["out"]) > 0.001:
                hits += 1
        return hits / max(tot, 1)
    fin = all(math.isfinite(x) for rr in (ra, rb, rc, rd, re_) if rr["ok"] for blk in rr["perc"]
              for v in blk.values() for x in v["out"])
    fin_bufs = all(math.isfinite(x) for rr in (rc, rd, re_) if rr["ok"] for blk in rr["buffers"]
                   for t in range(16) for x in blk[t])
    n = {"K": K, "skips": {"A": sa, "B": sb}, "our_end_over_P": {"A": ea and round(ea / P, 3), "B": eb and round(eb / P, 3)},
         "limit": {"A": la, "B": lb}, "newest_heard_A": newest_heard(ra, 16),
         "instructions_per_block": {"A": ra.get("instructions", 0) // 20, "B": rb.get("instructions", 0) // 16}}
    n.update({"skips_worst": {"C": sc, "D": sd, "E": se, "F": sf},
              "our_end_over_P_worst": {k: v and round(v / P, 3) for k, v in (("C", ec), ("D", ed), ("E", ee), ("F", ef))},
              "memory_clock_scale": MEM_SCALE})
    n.update({"G": {"skips": sg, "our_end_over_P": eg and round(eg / P, 3), "oneshot_same_as_alone": g_same,
                    "oneshot_blocks_heard": g_heard}})
    va_fin = {k: rr["ok"] and all(math.isfinite(x) and abs(x) < 8.0 for blk in rr["buffers"] for t in range(16)
                                  for x in blk[t]) for k, rr in (("V", rv), ("W", rw))}
    va_exact = {k: rr["ok"] and sum(v["mismatches"] for blk in rr.get("va", []) for v in blk.values())
                for k, rr in (("V", rv), ("W", rw))}
    va_rendered = {k: rr["ok"] and sum(len(blk) for blk in rr.get("va", [])) for k, rr in (("V", rv), ("W", rw))}
    n["VA"] = {"skips": {"V": sv, "W": sw}, "our_end_over_P": {"V": ev and round(ev / P, 3), "W": ew and round(ew / P, 3)},
               "finite_below_8": va_fin, "words_off_the_model": va_exact, "voice_blocks_compared": va_rendered}
    print("     ep/va:", n["VA"], flush=True)
    fin_f = rf["ok"] and all(math.isfinite(x) for blk in rf["buffers"] for t in range(16) for x in blk[t])
    checks = {
        "every block of both returns": ra["ok"] and rb["ok"],
        "our voices done by 0.8 of the frame in both (the guard's limit holds under load)":
            ea is not None and eb is not None and ea <= 0.8 * P and eb <= 0.8 * P,
        "v0.33, the worst cases: every block of C (16 P-I, all controls and track effects moving), D (8 SID and 8 VA, "
        "all controls moving) and E (a retrigger every block beside 15 voices) returns":
            rc["ok"] and rd["ok"] and re_["ok"],
        "v0.33: in each, our voices done by 0.8 of the frame (the guard leaves voices out instead)":
            all(x is not None and x <= 0.8 * P for x in (ec, ed, ee)),
        "v0.33: in C and D, with time short, voices are left out and counted": bool(sc) and bool(sd),
        "v0.33: every track buffer finite, no NaN, in C, D and E": fin_bufs,
        "v0.34: F (C's case on the memory-cost clock): every block returns, our voices done by 0.8 of the "
        "frame, voices left out and counted, every buffer finite":
            rf["ok"] and ef is not None and ef <= 0.8 * P and bool(sf) and fin_f,
        "v0.49: G (12 P-I voices and a SID beside an ONESHOT on track 15, the memory clock): every block "
        "returns, voices are left out (PERC's), and the ONESHOT's output is, block for block, its output alone "
        "(G0): never left out": rg["ok"] and rg0["ok"] and bool(sg) and g_same and g_heard >= 10,
        "ep/va: V and W (16 VA voices, every knob at random, a new note every block; the K clock and the memory "
        "clock): every block returns, our voices done by 0.8 of the frame, every buffer finite and below 8.0":
            all(va_fin.values()) and all(x is not None and x <= 0.8 * P for x in (ev, ew)),
        "ep/va: in V, with time short, voices are left out and counted": bool(sv),
        "ep/va: in W every voice is rendered, its output and state the model's, bit for bit":
            va_rendered["W"] == 320 and va_exact["W"] == 0 and sw == 0,
        "with time short, voices are left out and counted (A)": bool(sa),
        "A: the newest note is heard in most blocks (newest first)": n["newest_heard_A"] >= 0.8,
        "nothing non-finite": fin,
    }
    return {"ok": all(checks.values()), "checks": checks, "numbers": n}


def step_chords(init, sound, machines, need=4, cold=None) -> dict:
    """v0.36 (the owner and misterairplane: two voices at most on a Monomachine track, the
    oldest silenced). A chord: four notes of one Monomachine machine at once (four tracks,
    one note each, as dynamic allocation spreads a chord), held 24 blocks, for each machine,
    on the memory-cost clock (step 3s scenario F's: cycles = instructions + S x (4 L2 + 10
    DDR), EMUCLK moved by it, so the frame guard decides as on the unit). Counts the voices
    sounding in each block after the attack; NEED of them for every machine but DDRW
    (reported: its cost is the tables in DDR). Our voices done by 0.8 of the frame,
    everything finite.

    v0.38: then the sample machines in chords (step_smp_chords, on COLD: the cold init, as
    the standalone check that passed on v0.37 ran)."""
    from dnfw.perc import guard as G
    from dnfw.mnm import machines as MMx
    P = 666_667
    sites = set(_after_emuclk("perc")) | set(_after_emuclk("smp")) | set(_after_emuclk("va"))
    counts, undo_counts = _count_memory()
    S = float(os.environ.get("DNFW_MEM_SCALE", "0.9"))
    notes = (0x3C00, 0x4000, 0x4300, 0x4800)      # C, E, G, C
    res, nums = {}, {}
    only = [x for x in os.environ.get("DNFW_CHORDS_ONLY", "").split(",") if x]   # (a quicker look at some)
    try:
        for name in [n for n in MMx.NAMES if not only or n in only]:
            k = MMx.NAMES.index(name)
            typ = MMx.TYPES[k]
            b_now = {"b": 0}
            hist_of, last_hist = [None], [None]

            def cycles(r):
                return int(getattr(r, "steps_n", 0) + S * (4 * counts["L2"] + 10 * counts["DDR"]))

            def clock(r):
                r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const(((b_now["b"] + 1) * P + cycles(r)) & 0xFFFFFFFF)

            def at_dispatch(r):
                for x in ("L1", "L2", "DDR"):
                    counts[x] = 0
                counts["on"] = True
                counts["hist"] = {} if b_now["b"] == 12 else None    # one sustained block's DDR pages
                if b_now["b"] == 13:
                    hist_of[0] = dict(last_hist[0] or {})
                last_hist[0] = counts["hist"] if b_now["b"] == 12 else last_hist[0]

            trace = []

            def at_perc(r):
                base = (b_now["b"] + 1) * P
                if b_now["b"] <= 8:                 # the guard's view of the attack, for the numbers
                    trace.append({"b": b_now["b"], "limit": m2.word(r.state, G.LIMIT),
                                  "cost": [m2.word(r.state, G.COST_PERC + 4 * t) for t in range(4)],
                                  "skips": m2.word(r.state, G.SKIPS)})
                m2.poke(r.state, G.MARK0, base & 0xFFFFFFFF)
                m2.poke(r.state, G.MARK, (base + cycles(r)) & 0xFFFFFFFF)
            hooks = {dsp.PERC_SW: at_perc, m3.DISPATCH: at_dispatch}
            hooks.update({x: clock for x in sites})

            def fb(b, typ=typ, k=k):
                b_now["b"] = b
                f = base_frame(sound, machines, t0=typ, overrides=mnm_words(k), trigger=False,
                               others={t: typ for t in range(1, 4)})
                for t in range(4):
                    for slot, w in mnm_words(k).items():
                        f.param(t, slot, w)
                    f.header(FR.NOTE, t, notes[t])
                    if b == 1:
                        f.trigger(t)
                return f.to_bytes()
            rr = run_blocks(init, fb, 24, extra_hooks=hooks)
            st = rr.get("state")
            end = mark0 = None
            if rr["ok"]:
                end, mark0 = m2.word(st.state, G.OURS_END), m2.word(st.state, G.MARK0)
            rr.pop("state", None)
            sounding = []
            for b in range(4, len(rr.get("perc", []))):
                blk = rr["perc"][b]
                sounding.append(sum(1 for t in range(4) if t in blk and V.peak(blk[t]["out"]) > 1e-4))
            fin = rr["ok"] and all(math.isfinite(x) for blk in rr["buffers"] for t in range(16) for x in blk[t])
            over = ((end - mark0) & 0xFFFFFFFF) / P if end is not None else None
            top = sorted((hist_of[0] or {}).items(), key=lambda kv: -kv[1])[:6]
            nums[name] = {"ddr_pages_top": [(f"{pg << 12:#010x}", n) for pg, n in top],
                          "sounding_min": min(sounding) if sounding else 0,
                          "sounding_mean": round(sum(sounding) / max(len(sounding), 1), 2),
                          "our_end_over_P": over and round(over, 3)}
            print(f"    {name}: {nums[name]}", flush=True)
            want = need if name != "DPRO-DDRW" else 3      # (v0.37: DDRW skips its zero-weight level: three fit)
            flicker = any(b2 > a2 for a2, b2 in zip(sounding, sounding[1:]))    # a dropped voice back with no note
            nums[name]["flicker"] = flicker
            nums[name]["guard_attack"] = trace
            res[f"{name}: at least {want} of the chord's 4 voices sound in every block, a voice left out stays "
                f"out until its next note (no flicker), done by 0.8 of the frame, finite"] = (
                rr["ok"] and fin and over is not None and over <= 0.8 and not flicker
                and nums[name]["sounding_min"] >= want)
    finally:
        counts["hist"] = None
        undo_counts()
    # v0.38: the sample machines in chords (after the memory counters are undone: they run as
    # the standalone check did, without the cost clock)
    sres, snums = step_smp_chords(cold if cold is not None else init, sound, machines, only=only)
    res.update(sres)
    nums.update(snums)
    return {"ok": all(res.values()), "checks": res, "numbers": nums}


# v0.38: SLICE at NOTE plays slice (note - 24) mod slices (from C1). The test BEAT's 16 slices
# are its 16 steps, "K.H.SHH.K.HKS.HH" (src/dnfw/sampler/live.py): slices 0, 2, 4, 8 are kick,
# hat, snare, kick, none of them a rest
SMP_CHORD_SLICES = (0, 2, 4, 8)


def step_smp_chords(init, sound, machines, blocks=12, only=()) -> tuple[dict, dict]:
    """v0.38: sample machines in chords. Four voice slots of one sample machine at once (four
    tracks, one note each, as the DN2's allocation spreads a chord), triggered together, BLOCKS
    blocks. ONESHOT and WERP on SAMP 4 at notes C E G C; SLICE (SLCE NOTE) on BEAT, slices 0,
    2, 4, 8 by notes (24 + k) << 8. For each: every voice sounds in every block after the
    attack, the DSP equals its model (smp_exact: no output or state mismatch), everything
    finite; ONESHOT's and WERP's voices pairwise distinct (their own notes); SLICE's each equal
    to its slice played alone. -> (checks, numbers)"""
    notes = (0x3C00, 0x4000, 0x4300, 0x4800)      # C, E, G, C
    slice_notes = tuple((24 + k) << 8 for k in SMP_CHORD_SLICES)
    cases = {
        "ONESHOT": (SM.TYPE_OF["ONESHOT"], smp_words({SM.SAMP_REC: 4}), notes),
        "WERP": (SM.TYPE_OF["WERP"], smp_words({SM.SAMP_REC: 4}), notes),
        "SLICE": (SM.TYPE_OF["SLICE"], smp_words({SM.SAMP_REC: 4, SM.SLICE_REC: 0}), slice_notes),
    }
    res, nums = {}, {}
    for name, (typ, words, nts) in cases.items():
        if only and name not in only:
            continue
        t0 = time.perf_counter()

        def fb(b, typ=typ, words=words, nts=nts):
            f = base_frame(sound, machines, t0=typ, overrides=words, trigger=b == 1,
                           others={t: typ for t in range(1, 4)}, trigger_others=True)
            for t in range(4):
                for slot, w in words.items():
                    f.param(t, slot, w)
                f.header(FR.NOTE, t, nts[t])
            return f.to_bytes()
        rr = run_blocks(init, fb, blocks)
        rr.pop("state", None)
        sounding = [sum(1 for t in range(4) if t in blk and V.peak(blk[t]["out"]) > 1e-4)
                    for blk in rr.get("smp", [])[3:]]
        n, om, sm = smp_exact(rr) if rr["ok"] else (0, -1, -1)
        series = [smp_series(rr, t) for t in range(4)]
        fin = rr["ok"] and all(math.isfinite(x) for blk in rr["buffers"] for t in range(16) for x in blk[t])
        all_sound = bool(sounding) and min(sounding) == 4
        nums[f"smp {name}"] = {"sounding": sounding, "model_blocks": n, "out_mismatches": om,
                               "state_mismatches": sm}
        if name == "SLICE":                 # each voice is its slice as it plays alone (two are kicks)
            alone = []
            for t in range(4):
                def fs(b, typ=typ, words=words, t=t):
                    f = base_frame(sound, machines, t0=typ, overrides=words, trigger=b == 1)
                    f.header(FR.NOTE, 0, slice_notes[t])
                    return f.to_bytes()
                r1 = run_blocks(init, fs, blocks)
                r1.pop("state", None)
                alone.append(series[t] == smp_series(r1, 0))
            nums[f"smp {name}"]["each_as_alone"] = alone
            res[f"{name} (sample, SLCE NOTE): a chord of BEAT's slices {', '.join(map(str, SMP_CHORD_SLICES))} on "
                f"four voices: all four sound in every block after the attack, each is its slice played alone, "
                f"the DSP equals its model, finite"] = bool(rr["ok"] and fin and all_sound and om == 0 and sm == 0
                                                             and all(alone))
        else:
            same = [(i, j) for i in range(4) for j in range(i + 1, 4) if series[i] == series[j]]
            nums[f"smp {name}"]["same_pairs"] = same
            res[f"{name} (sample): a four-note chord (SAMP 4, C E G C) on four voices: all four sound in every "
                f"block after the attack, the voices differ, the DSP equals its model, finite"] = bool(
                    rr["ok"] and fin and all_sound and om == 0 and sm == 0 and not same)
        nums[f"smp {name}"]["seconds"] = round(time.perf_counter() - t0)
        print(f"    smp {name}: {nums[f'smp {name}']}", flush=True)
    return res, nums


def _count_memory():
    """wrap every module's DM read and write: -> (counts dict, undo). Counts by region:
    L1 (the core's own), L2 (0x20000000..), DDR (0x80000000..)"""
    counts = {"L1": 0, "L2": 0, "DDR": 0, "on": False}

    import sys as _s0
    conc = _s0.modules["sharc_core.memory"]._concrete_address

    def region(a):
        a = conc(a)
        if a is None:
            return None
        if a >= 0x80000000:
            h = counts.get("hist")              # v0.36: where in DDR, by 4 KB page, when asked
            if h is not None:
                h[a >> 12] = h.get(a >> 12, 0) + 1
            return "DDR"
        return "L2" if 0x20000000 <= a < 0x20200000 else "L1"
    import sys as _s
    orig_r, orig_w = fx._dm_read, fx._dm_write

    def rd(state, address, width, *a, **k):
        if counts["on"]:
            g = region(address)
            if g:
                counts[g] += 1
        return orig_r(state, address, width, *a, **k)

    def wr(state, address, width, value):
        if counts["on"]:
            g = region(address)
            if g:
                counts[g] += 1
        return orig_w(state, address, width, value)
    patched = []
    for m in list(_s.modules.values()):
        for name, new in (("_dm_read", rd), ("_dm_write", wr)):
            if getattr(m, name, None) in (orig_r, orig_w) and getattr(m, name) is (orig_r if name == "_dm_read" else orig_w):
                patched.append((m, name, getattr(m, name)))
                setattr(m, name, new)

    def undo():
        for m, name, f in patched:
            setattr(m, name, f)
    return counts, undo


def step_cost(init, sound, machines) -> dict:
    """v0.33: what each machine costs the DSP, one voice sounding: instructions of our code a
    block, and its memory accesses by region (on the unit an L2 access costs several times an
    instruction, a DDR one about ten: complex-ping's measurements). Six blocks after the note,
    less a run with nothing sounding. Written to the report; docs/dsp-cost.md reads it."""
    from dnfw.mnm import machines as MMx
    counts, undo = _count_memory()
    rows = {}

    def measure(name, fb):
        ins = {}

        def at_perc(r):
            ins["a"] = r.steps_n
            counts["on"] = True

        def at_ping(r):
            ins.setdefault("sum", 0)
            ins["sum"] += r.steps_n - ins.get("a", r.steps_n)
            counts["on"] = False
        for k in ("L1", "L2", "DDR"):
            counts[k] = 0
        rr = run_blocks(init, fb, 8, extra_hooks={dsp.PERC_SW: at_perc, dsp.PING_SW: at_ping})
        n = 8
        rows[name] = {"ok": rr["ok"], "instructions": ins.get("sum", 0) // n,
                      **{k: counts[k] // n for k in ("L1", "L2", "DDR")}}

    # v0.34 (docs/timing-model.md): the whole block too, nothing sounding -- the stock's
    # unpack, its machines' standing work, the mix -- to calibrate the cost clock against
    # the unit: its silent frame takes about 416,000 cycles (reply word 0, docs/sharc-load.md),
    # 62 % of the 666,667. cycles = instructions + S x (4 L2 + 10 DDR) solved for S
    whole = {}

    def whole_block(name, fb):
        for k in ("L1", "L2", "DDR"):
            counts[k] = 0
        counts["on"] = True
        rr = run_blocks(init, fb, 4)
        counts["on"] = False
        whole[name] = {"instructions": rr.get("instructions", 0) // 4, **{k: counts[k] // 4 for k in ("L1", "L2", "DDR")}}
    try:
        whole_block("silent", lambda b: base_frame(sound, machines, trigger=False).to_bytes())
        whole_block("fm_tone_note", lambda b: base_frame(sound, machines, t0=0, trigger=b == 1).to_bytes())
        for k in ("L1", "L2", "DDR"):
            counts[k] = 0
        measure("(nothing)", lambda b: base_frame(sound, machines, trigger=False).to_bytes())
        # v0.43: DNFW_COST_ONLY=mnm measures the Monomachine machines alone (the whole run is 2 h)
        only = os.environ.get("DNFW_COST_ONLY", "")
        for k, name in enumerate(PM.NAMES if only != "mnm" else ()):
            measure(name, (lambda k: lambda b: base_frame(sound, machines, overrides=perc_words(k), trigger=b == 1).to_bytes())(k))
        for k, name in enumerate(MMx.NAMES):
            def fb(b, k=k):
                f = base_frame(sound, machines, t0=MMx.TYPES[k], trigger=b == 1)
                for slot, w in mnm_words(k).items():
                    f.param(0, slot, w)
                return f.to_bytes()
            measure(name, fb)
        for name in (("ONESHOT", "WERP", "STRETCH", "REPITCH", "GRID", "SLICE") if only != "mnm" else ()):
            measure(name, (lambda ty: lambda b: base_frame(sound, machines, t0=ty, trigger=b == 1,
                                                          overrides=smp_words({SM.SAMP_REC: 4})).to_bytes())(SM.TYPE_OF[name]))
    finally:
        undo()
    base = rows["(nothing)"]
    table = {k: {"instructions": v["instructions"] - base["instructions"], "L1": v["L1"] - base["L1"],
                 "L2": v["L2"] - base["L2"], "DDR": v["DDR"] - base["DDR"],
                 "estimate": (v["instructions"] - base["instructions"]) + 4 * (v["L2"] - base["L2"])
                 + 10 * (v["DDR"] - base["DDR"]), "ok": v["ok"]} for k, v in rows.items() if k != "(nothing)"}
    ok = all(v["ok"] for v in rows.values())
    sil = whole.get("silent", {})
    mem = 4 * sil.get("L2", 0) + 10 * sil.get("DDR", 0)
    scale = round((416_000 - sil.get("instructions", 0)) / mem, 3) if mem else None
    return {"ok": ok, "checks": {"every machine measured (every block returned)": ok},
            "numbers": {"per_voice_block": table, "nothing": base, "whole_block": whole,
                        "unit_silent_cycles": 416_000, "memory_weight_scale": scale}}


def step_garbage(init, sound, machines) -> dict:
    """v0.33 (the freeze and silence reports; complex-ping: power-on memory holds garbage, NaN
    common, and one NaN in a feedback state silences the unit): every Machinedrum and
    Monomachine machine started on voice state that is not what a previous note left -- the
    sixteen 1 KB voice slots in L2 and the Monomachine's shared scratch (keys, costs, the
    voice order) filled with 0xFFFFFFFF (NaN) or random words before the first block. Each
    run must return every block (no halt, no stray jump), the machine's track must be
    finite from the note's block on, and PERC's bit-exact to its model (which reads the same
    memory at entry)."""
    import random as _r
    from dnfw.mnm import machines as MMx
    fills = {"nan": lambda k: 0xFFFFFFFF, "random": (lambda g: lambda k: g.getrandbits(32))(_r.Random(33))}
    spans = [(dsp.MD_STATE_L2, 16 * 1024), (dsp.MNM_SCRATCH_L2, dsp.MNM_SCRATCH_BYTES),
             (dsp.MNM_RENDER_DM, dsp.MNM_RENDER_BYTES),          # v0.43: the render scratch in L1
             (dsp.PI_SCRATCH_DM, dsp.PI_SCRATCH_BYTES)]          # v0.75: the P-I machines' block scratch
    res, bad = {}, []

    def filled(fill):
        done = {"n": 0}

        def poke(r):
            if done["n"]:
                return
            done["n"] = 1
            for a, n in spans:
                for k in range(0, n, 4):
                    m2.poke(r.state, a + k, fill(k))
        return {dsp.PERC_SW: poke}

    def finite_from(rr, t, b0=1):
        return rr["ok"] and all(math.isfinite(x) for blk in rr["buffers"][b0:] for x in blk[t])
    for fname, fill in fills.items():
        for g in range((PM.N + 7) // 8):         # the Machinedrum machines, eight tracks a run
            n_g = min(8, PM.N - 8 * g)

            def fb(b, g=g, n_g=n_g):
                f = base_frame(sound, machines, overrides=perc_words(8 * g), trigger=b == 1,
                               others={t: 5 for t in range(1, n_g)}, trigger_others=True)
                for t in range(1, n_g):
                    for slot, w in perc_words(8 * g + t).items():
                        f.param(t, slot, w)
                return f.to_bytes()
            rr = run_blocks(init, fb, 6, extra_hooks=filled(fill))
            ok = rr["ok"] and all(finite_from(rr, t) for t in range(n_g)) and perc_exact(rr)[1:] == (0, 0)
            res[f"{fname}_md{g}"] = {"ok": ok, "halt": rr.get("halt")}
            if not ok:
                bad.append(f"{fname}_md{g}")
        for k, name in enumerate(MMx.NAMES):    # each Monomachine machine, beside a PERC voice
            def fb(b, k=k):
                f = base_frame(sound, machines, t0=MMx.TYPES[k], trigger=b == 1, others={1: 5}, trigger_others=True)
                for slot, w in mnm_words(k).items():
                    f.param(0, slot, w)
                for slot, w in perc_words(0).items():
                    f.param(1, slot, w)
                return f.to_bytes()
            rr = run_blocks(init, fb, 6, extra_hooks=filled(fill))
            ok = rr["ok"] and finite_from(rr, 0) and finite_from(rr, 1)
            res[f"{fname}_{name}"] = {"ok": ok, "halt": rr.get("halt")}
            if not ok:
                bad.append(f"{fname}_{name}")
        print(f"    garbage {fname}: {len([k for k in res if k.startswith(fname)])} runs", flush=True)
    checks = {"every Machinedrum and Monomachine machine, started on NaN or random voice state and "
              "scratch: every block returns, its track finite, PERC bit-exact": not bad}
    return {"ok": not bad, "checks": checks, "numbers": {"failing": bad, "runs": res}}


def step_wipe(init, sound, machines) -> dict:
    """v0.34 (the owner's O13: P-I machines silent on the same voices every time; the cause:
    v0.33's output guard stored its loop counter instead of zeros when it wiped a voice, so
    a voice that once went non-finite never reset). For PI-BD and PI-RS on track 0: a note on
    block 1; from block 4 the voice's P-I delay lines are all NaN (as poisoned memory on the
    unit); the guard must wipe the voice once (BLOWN_COUNT 1, its slot and type recorded,
    WHERE naming the delay lines), the tainted block must be silent, the voice's state must
    be all zeros after that block, and a new note on block 8 must sound, finite, with no
    second wipe. PERC bit-exact to its model throughout (the model, like the core, carries a
    NaN input through every float operation)."""
    from dnfw.perc import guard as G
    from dnfw.md import core as MDK
    res, bad = {}, []
    for name in ("PI-BD", "PI-RS"):
        k = PM.NAMES.index(name)
        done = {"poked": 0, "state_after": None}

        def at_dispatch(r, done=done):
            # block 4's dispatch, before PERC's entry (where run_blocks runs the model on the
            # DSP's memory, so the model sees the poison too): the delay lines all NaN
            done["blocks"] = done.get("blocks", 0) + 1
            if done["blocks"] == 5 and not done["poked"]:
                done["poked"] = 1
                base = dsp.MD_DELAY_DDR
                for j in range(MDK.PI_DELAY_WORDS):
                    m2.poke(r.state, base + 4 * j, 0xFFC00000)

        def at_perc(r, done=done):
            # block 5's entry: the state the wipe left, and the record
            if done.get("blocks") == 6:
                done["state_after"] = [m2.word(r.state, dsp.PERC_STATE_DM + 4 * j) for j in range(32)]
                done["count_after"] = m2.word(r.state, G.BLOWN_COUNT)
                done["info"] = m2.word(r.state, G.BLOWN_INFO)
                done["where"] = m2.word(r.state, G.BLOWN_WHERE)
                done["word"] = m2.word(r.state, G.BLOWN_WORD)

        def fb(b, k=k):
            return base_frame(sound, machines, overrides=perc_words(k), trigger=b in (1, 8)).to_bytes()
        rr = run_blocks(init, fb, 12, extra_hooks={m3.DISPATCH: at_dispatch, dsp.PERC_SW: at_perc})
        st = rr.get("state")
        count_end = m2.word(st.state, G.BLOWN_COUNT) if rr["ok"] else None
        mask = m2.word(st.state, G.BLOWN_MASK) if rr["ok"] else None
        rr.pop("state", None)
        # PERC's own output for track 0 (what the guard left), not the buffer after the stock chain
        outs = [blk[0]["out"] if 0 in blk else [] for blk in rr["perc"]] if rr["ok"] else []
        peak = lambda b0, b1: max((abs(x) for blk in outs[b0:b1] for x in blk), default=0.0)   # noqa: E731
        tainted_silent = rr["ok"] and len(outs[4]) == 32 and all(x == 0.0 for x in outs[4])
        after = rr["ok"] and all(math.isfinite(x) for blk in outs[5:] for x in blk)
        checks = {
            "the note sounds before the poison (blocks 1..3)": rr["ok"] and peak(1, 4) > 0.01,
            "the poisoned block is silent (block 4)": tainted_silent,
            "the guard wiped the voice once, at that block": done.get("count_after") == 1 and count_end == 1,
            # (BLOWN_MASK is sent and cleared by the link's idle packet every block: the
            # ColdFire's copy is checked in test_perc_live and the link's unit test)
            "the record: slot 0, this machine, the delay lines, the NaN": done.get("info") == k << 8
                and done.get("where") == G.WHERE_DELAY and done.get("word") == 0xFFC00000,
            "the voice's state is all zeros after the wipe": done.get("state_after") is not None
                and all(w == 0 for w in done["state_after"]),
            "the new note sounds (blocks 8..11), finite": rr["ok"] and peak(8, 12) > 0.01 and after,
            "PERC bit-exact to its model": rr["ok"] and perc_exact(rr)[1:] == (0, 0),
        }
        res[name] = {"ok": all(checks.values()), "checks": checks, "halt": rr.get("halt"),
                     "debug": {"done": {k: v for k, v in done.items() if k != "state_after"}, "state_after": done.get("state_after"),
                               "count_end": count_end, "mask": mask, "peaks": [peak(b, b + 1) for b in range(12)],
                               "perc": perc_exact(rr) if rr["ok"] else None,
                               "mism": [(b, {t: (v["out_mismatches"], v["state_mismatches"]) for t, v in blk.items()}) for b, blk in enumerate(rr.get("perc", []))]}}
        if not res[name]["ok"]:
            bad.append(name)
        print(f"    wipe {name}: {'ok' if res[name]['ok'] else 'FAIL'}", flush=True)
    checks = {f"{name}: {c}": v for name, r in res.items() for c, v in r["checks"].items()}
    return {"ok": not bad, "checks": checks, "numbers": {"failing": bad, "runs": res}}


# -- step 3b: the sample machines (v0.13, docs/sampler.md) ----------------------------------------

def smp_words(values: dict | None = None) -> dict:
    """frame slot -> word for a sample machine: SL.Harness.defaults() plus VALUES
    {record: knob value 0..top}"""
    v = {SM.TUNE_REC: 60, SM.PLAY_REC: 127, SM.SAMP_REC: 1, SM.LEV_REC: SM.LEV_UNITY,
         SM.STRT_REC: 0, SM.LEN_REC: 127, SM.LOOP_REC: 0, SM.SLEN_REC: 0, **(values or {})}
    out = {}
    for rec, x in v.items():
        slot, lo, top = SM.RECORDS[rec]
        out[slot] = (min(top, max(0, x)) + lo) << 8
    return out


def _route_identity(r):
    """voice v plays track v, as the unit's allocator leaves a fresh kit (TRK_ROUTE left at zero puts every voice on
    track 0)"""
    for v in range(0, 16, 2):
        m2.poke(r.state, SM.TRK_ROUTE + 2 * v, v | (v + 1) << 16)


# -- ep/stretch: TSTRETCH (type 14, heavylight's keyframe stretch: csrc/tstretch, notes/STRETCH.md) -------------------
def tst_frame(sound, machines, tracks: dict, trig=(), tempo=140) -> bytes:
    """TRACKS = {t: {record: coarse}}: TSTRETCH on each; TRIG the tracks triggered"""
    TST = SM.TYPE_OF["TSTRETCH"]
    f = base_frame(sound, machines, t0=TST if 0 in tracks else 0,
                   overrides=smp_words(tracks[0]) if 0 in tracks else None, trigger=False)
    for t, words in tracks.items():
        if t:
            f.header(FR.MACHINE, t, TST)
        f.header(FR.NOTE, t, 0x3C00)
        for slot, w in smp_words(words).items():
            f.param(t, slot, w)
    for t in trig:
        f.trigger(t, masks=(34,))
    f.put(SP.TEMPO_OFFSET, tempo * 120)
    return f.to_bytes()


def step_tstretch(init, sound, machines) -> dict:
    """ep/stretch: TSTRETCH's voices (smp.asm's render_tstretch and the engine's object, csrc/tstretch) against
    dnfw.sampler.program run on the DSP's memory at its entry, with the engine's C built for the host
    (dnfw.tstretch.host): every voice's buffer and state, every block, bit for bit. BEAT looping over a bar at 140 BPM
    (SIZE 70, K 128) in each MODE (2026-12-20): TONE; BEAT cut at its hits (the transient detector runs beside it), on
    a 1/16 grid with DCAY; TEXT with SPRD and FLUX; MLDY (WSOLA, wsol.c) and MLDY reversed once. KICK reversed and
    played once, KICK as a stereo sample (the R run reuses the L run's block), a retrigger, three tracks at once in
    three modes, an empty slot. Page 2 at a new track's start (rec.c's: machines.TST_DEFAULTS) but where a case sets
    it"""
    from dnfw.sampler import live as _SL           # noqa: PLC0415
    td = dict(SM.TST_DEFAULTS)
    mode = lambda k: {SM.TST_MODE_REC: SM.TST_MODE_Q[1][k]}                 # noqa: E731
    beat = td | {SM.SAMP_REC: 4, SM.BARS_REC: 13, SM.PLAY_REC: 80, SM.TST_SIZE_REC: 70}
    kick = td | {SM.SAMP_REC: 1, SM.BARS_REC: 0, SM.TST_SIZE_REC: 80}
    kpcm = [max(-32767, min(32767, round(x * 32767))) for x in _SL.test_samples()[0]]
    st_at = dsp.SMP_POOL_DDR + 0x100000
    st_words = [(l_ & 0xFFFF) | ((-(l_ // 2)) & 0xFFFF) << 16 for l_ in kpcm]
    rate_w = struct.unpack("<I", struct.pack("<f", _SL.test_rates()[0]))[0]

    def stereo_slot1(r, done=[]):                  # KICK's slot (SAMP 1, entry 0) as a stereo sample, R = -L/2
        _route_identity(r)
        if not done:
            for k, w in enumerate(st_words):
                m2.poke(r.state, st_at + 4 * k, w)
            done.append(1)
        for k, w in enumerate((st_at, len(kpcm), rate_w, SM.FMT_I16S)):
            m2.poke(r.state, dsp.SMP_POOL_DDR + 8 + 4 * k, w)
    n = 48
    cases = {
        "TONE, a forward loop over a bar at 140 BPM": ({0: beat | mode(1)}, {0: (1,)}, _route_identity, True),
        "BEAT, cut at its hits": ({0: beat}, {0: (1,)}, _route_identity, True),
        "BEAT, a 1/16 grid, DCAY 40": ({0: beat | {SM.TST_CUT_REC: SM.TST_CUT_Q[1][2], SM.TST_DCAY_REC: 40}},
                                       {0: (1,)}, _route_identity, True),
        "TEXT, SPRD 127, FLUX 100, SIZE 60": ({0: beat | mode(2) | {SM.TST_SPRD_REC: 127, SM.TST_FLUX_REC: 100,
                                                                     SM.TST_SIZE_REC: 60}}, {0: (1,)},
                                              _route_identity, True),
        "MLDY": ({0: beat | mode(3)}, {0: (1,)}, _route_identity, True),
        "MLDY, KICK reversed, played once": ({0: kick | mode(3) | {SM.PLAY_REC: 0}},
                                                     {0: (1,)}, _route_identity, True),
        "KICK reversed, played once": ({0: kick | {SM.PLAY_REC: 0, SM.TST_SIZE_REC: 60}}, {0: (1,)},
                                       _route_identity, True),
        "KICK as a stereo sample": ({0: kick}, {0: (1,)}, stereo_slot1, True),
        "a retrigger": ({0: beat}, {0: (1, 20)}, _route_identity, True),
        "three tracks": ({0: beat, 1: kick | mode(3) | {SM.TUNE_REC: 67}, 2: beat | mode(2) | {SM.TST_SIZE_REC: 90,
                                                                                         SM.TST_SPRD_REC: 64}},
                         {0: (1,), 1: (3,), 2: (5,)}, _route_identity, True),
        "an empty slot": ({0: beat | {SM.SAMP_REC: 0}}, {0: (1,)}, _route_identity, False),
    }
    res, checks = {}, {}
    only = os.environ.get("TSTRETCH_ONLY")             # (narrowing: the cases whose name holds this)
    for name, case in cases.items():
        if only and only not in name:
            continue
        tracks, trigs, hook, need = case[:4]
        nb = case[4] if len(case) > 4 else n
        rr = run_blocks(init, lambda b, tracks=tracks, trigs=trigs: tst_frame(
            sound, machines, tracks, trig=tuple(t for t, bs in trigs.items() if b in bs)), nb,
            extra_hooks={m3.DISPATCH: hook})
        nv, om, sm_ = smp_exact(rr) if rr["ok"] else (0, -1, -1)
        peak = max((V.peak(smp_series(rr, t)) for t in tracks), default=0.0) if rr["ok"] else 0.0
        rpeak = V.peak(smp_rseries(rr, 0)) if rr["ok"] else 0.0
        fin = rr["ok"] and all(math.isfinite(x) and abs(x) <= 4.0 for blk in rr["smp"] for v in blk.values()
                               for x in v["out"])
        c = {"ok": rr["ok"], "voice_blocks": nv, "out_mismatches": om, "state_mismatches": sm_, "peak": peak,
             "r_peak": rpeak, "finite": fin, "halt": rr.get("halt"),
             "instructions_per_block": rr.get("instructions", 0) // nb,
             "most_in_a_block": max(rr.get("block_instructions") or [0]),
             "dearest_blocks": sorted(enumerate(rr.get("block_instructions") or []), key=lambda x: -x[1])[:6]}
        ok = bool(rr["ok"] and nv >= nb - 2 and om == 0 and sm_ == 0 and fin and ((peak > 0.01) == need))
        if name == "KICK as a stereo sample":
            ok = ok and rpeak > 0.01 and smp_rseries(rr, 0) != smp_series(rr, 0)
        res[name] = c
        print(f"    tstretch {name}: {c}", flush=True)
        checks[f"{name}: bit-exact (buffers, states), finite, {'sounding' if need else 'silent'}"
               + (" (R its own)" if name == "KICK as a stereo sample" else "")] = ok
    return {"ok": all(checks.values()), "checks": checks, "numbers": res}


def step_tstretch_scan(init, sound, machines) -> dict:
    """ep/stretch (2026-12-21, Eugene's unit: a new sample on BEAT/HITS played 0.5 s, then 0.25 s, then whole; the
    tstretch step's samples are short, their scan ~56 blocks): a 2.3 s beat in slot 1 (stereo, 48 kHz), BEAT, CUT HITS,
    its hit scan run to its end, every block's instructions. Bit-exact as the tstretch step; and no block dearer than
    MAX_BLOCK_RATIO x the run's median (a spike: the scan's events tidied or its grid made in one block)"""
    import random as _r                             # noqa: PLC0415
    rnd = _r.Random(11)
    nf = int(48000 * float(os.environ.get("TSTSCAN_SECONDS", "2.3")))
    at = dsp.SMP_POOL_DDR + 0x100000
    words = []
    for i in range(nf):
        k = i % 6000
        a = (0.9 if (i // 6000) % 4 == 0 else 0.3 + 0.4 * ((i // 6000) % 3 == 1)) * math.exp(-k / 500.0)
        x = a * (rnd.random() * 2 - 1) + 0.05 * math.sin(2 * math.pi * 110 * i / 48000)
        v_ = max(-32768, min(32767, int(x * 30000)))
        words.append((v_ & 0xFFFF) | (v_ & 0xFFFF) << 16)
    rate_w = struct.unpack("<I", struct.pack("<f", float(os.environ.get("TSTSCAN_RATE", "1.0"))))[0]   # (the pool's rate: a ratio to 48 kHz)
    fmt = SM.FMT_I16S
    if os.environ.get("TSTSCAN_WAV"):              # (a real file, 16-bit stereo: its last TSTSCAN_SECONDS)
        import wave as _wave                        # noqa: PLC0415
        with _wave.open(os.environ["TSTSCAN_WAV"]) as w_:
            assert w_.getnchannels() == 2 and w_.getsampwidth() == 2, "16-bit stereo only"
            fr_ = w_.getframerate()
            raw = w_.readframes(w_.getnframes())
        allw = list(struct.unpack(f"<{len(raw) // 4}I", raw))
        nf = min(len(allw), int(fr_ * float(os.environ.get("TSTSCAN_SECONDS", "2.3"))))
        words = allw[len(allw) - nf:]
        rate_w = struct.unpack("<I", struct.pack("<f", fr_ / 48000.0))[0]
    if os.environ.get("TSTSCAN_KICK"):              # (narrowing a fault: the tstretch step's KICK instead)
        from dnfw.sampler import live as _SL        # noqa: PLC0415
        kp = [max(-32767, min(32767, round(x * 32767))) for x in _SL.test_samples()[0]]
        words = [(v_ & 0xFFFF) | ((-(v_ // 2)) & 0xFFFF) << 16 for v_ in kp]
        nf = len(words)
    if os.environ.get("TSTSCAN_MONO"):              # int16 frames, two a word
        mono = [w_ & 0xFFFF for w_ in words]
        mono += [0] * (len(mono) & 1)
        words = [mono[i] | mono[i + 1] << 16 for i in range(0, len(mono), 2)]
        fmt = SM.FMT_I16

    def slot1(r, done=[]):
        _route_identity(r)
        if not done:
            for k, w in enumerate(words):
                m2.poke(r.state, at + 4 * k, w)
            done.append(1)
        for k, w in enumerate((at, nf, rate_w, fmt)):
            m2.poke(r.state, dsp.SMP_POOL_DDR + 8 + 4 * k, w)
    # (the scan: 2.3 s at 256 frames a block, ~430 blocks. Not 6 s: the runner's snapshot stops at its block 459,
    #  an empty track's too: "return target 0x1 differs" in stock code, 2026-12-21)
    n = int(os.environ.get("TSTSCAN_BLOCKS", "455"))
    tracks = {0: dict(SM.TST_DEFAULTS) | {SM.SAMP_REC: 1, SM.BARS_REC: 0, SM.TST_SIZE_REC: int(os.environ.get("TSTSCAN_SIZE", "70"))}}
    if os.environ.get("TSTSCAN_SAMP"):              # (a control: another slot, 0 none)
        tracks[0][SM.SAMP_REC] = int(os.environ["TSTSCAN_SAMP"])
    if os.environ.get("TSTSCAN_MODE"):              # (narrowing: MODE's raw value; CUT's)
        tracks[0][SM.TST_MODE_REC] = int(os.environ["TSTSCAN_MODE"])
    if os.environ.get("TSTSCAN_CUT"):
        tracks[0][SM.TST_CUT_REC] = int(os.environ["TSTSCAN_CUT"])
    if os.environ.get("TSTSCAN_DCAY"):
        tracks[0][SM.TST_DCAY_REC] = int(os.environ["TSTSCAN_DCAY"])
    if os.environ.get("TSTSCAN_PLAY", "80") != "-":
        tracks[0][SM.PLAY_REC] = int(os.environ.get("TSTSCAN_PLAY", "80"))
    hooks = {m3.DISPATCH: slot1}
    step = int(os.environ.get("TSTSCAN_CLOCK", "0"))
    prog = []
    if step:
        # (2026-12-23, TK_CLOCK_BUDGET: the runner's EMUCLK does not move, so tk_run's time budget never ends a call.
        #  TSTSCAN_CLOCK=N: tk_clock's every read returns N cycles more than its last, the guard's EMUCLK left as it is;
        #  then a call ends past TK_CLOCK_BUDGET / N reads. Not bit-exact with the model, which scans its 256 frames:
        #  checked instead, the scan's frames a block bounded, and the scan done)
        tkc = dsp.tst_object()["symbols"]["tk_clock"]
        clk = {"t": 0, "armed": False}

        def at_clock(r):
            clk["armed"] = True

        def after_clock(r):
            if clk["armed"]:
                clk["armed"] = False
                clk["t"] = (clk["t"] + step) & 0xFFFFFFFF
                r.state.uregs[fx.UREG_CODES["R0"]] = fx.Const(clk["t"])
        hooks[tkc] = at_clock
        for k in (1, 2, 3):                         # (the next instruction's start: only it is ever reached)
            hooks[tkc + k] = after_clock

        def slot1_prog(r, _s=slot1):
            _s(r)
            mbx = dsp.tst_object()["symbols"]["tst_mb"]
            prog.append((s32w(m2.word(r.state, dsp.TST_DET_DDR + 12) or 0),
                         s32w(m2.word(r.state, dsp.TST_DET_DDR + 8) or 0),
                         s32w(m2.word(r.state, dsp.TST_DET_DDR + 80) or 0),
                         s32w(m2.word(r.state, mbx + 4 * 24) or 0),      # (2026-12-24: room, the plan's slack)
                         s32w(m2.word(r.state, mbx + 4 * 25) or 0)))     # (scan's cycles: 0, the guard's settle took them)
        hooks[m3.DISPATCH] = slot1_prog
    rr = run_blocks(init, lambda b: tst_frame(sound, machines, tracks, trig=(0,) if b == 1 else ()), n,
                    extra_hooks=hooks)
    if step:
        import re as _re                                            # noqa: PLC0415
        hdr = (ROOT / "csrc" / "tstretch" / "tkeo.h").read_text()
        budget = int(_re.search(r"#define TK_CLOCK_BUDGET\s+(\d+)", hdr).group(1))
        chunk = int(_re.search(r"#define TK_CLOCK_CHUNK\s+(\d+)", hdr).group(1))
        moves = [b[0] - a[0] for a, b in zip(prog, prog[1:]) if a[1] == b[1] and b[0] > a[0]]
        cap = (budget // step + 1) * chunk
        c = {"ok": rr["ok"], "halt": rr.get("halt"), "clock_step": step, "frames_cap": cap,
             "most_frames_a_block": max(moves or [0]), "scan_blocks": len(moves), "last": prog[-1] if prog else None,
             "median_moves": sorted(moves)[len(moves) // 2] if moves else 0,
             "rooms": sorted({x[3] for x in prog})[:3], "scan_left": max((x[4] for x in prog), default=0)}
        print(f"    tstscan (clock fed): {c}", flush=True)
        done = bool(prog) and prog[-1][0] >= prog[-1][1] > 0
        checks = {f"the clock fed {step} a read: no block scans more than {cap} frames": bool(rr["ok"] and moves)
                  and max(moves) <= cap,
                  "... and the scan still ends (i = n), its events counted": done,
                  "... the guard's settle took every scan's cycles (tst_mb.scan 0 at each block's dispatch)": c["scan_left"] == 0}
        return {"ok": all(checks.values()), "checks": checks, "numbers": c}
    nv, om, sm_ = smp_exact(rr) if rr["ok"] else (0, -1, -1)
    bi = rr.get("block_instructions") or [0]
    med = sorted(bi)[len(bi) // 2]
    dear = sorted(enumerate(bi), key=lambda x: -x[1])[:10]
    c = {"ok": rr["ok"], "voice_blocks": nv, "out_mismatches": om, "state_mismatches": sm_, "median": med,
         "det_end": [s32w(m2.word(rr["state"].state, dsp.TST_DET_DDR + o) or 0) for o in (12, 8, 80)]
         if rr.get("state") else None,
         "most_in_a_block": max(bi), "dearest_blocks": dear, "first_blocks": bi[:48], "halt": rr.get("halt"),
         "halt_block": None if rr["ok"] else rr.get("blocks")}
    print(f"    tstscan: {c}", flush=True)
    checks = {"the 2.3 s scan: bit-exact (buffers, states)": bool(rr["ok"] and nv >= n - 2 and om == 0 and sm_ == 0),
              f"no block dearer than {MAX_BLOCK_RATIO} x the median": max(bi) <= MAX_BLOCK_RATIO * med}
    return {"ok": all(checks.values()), "checks": checks, "numbers": c}


MAX_BLOCK_RATIO = 1.5


def smp_series(run, t) -> list[float]:
    return [x for blk in run["smp"] if t in blk for x in blk[t]["out"]]


def smp_rseries(run, t) -> list[float]:
    """stereo 2b: voice T's R block, block after block (32 zeros where it had no slot: no R)"""
    return [x for blk in run["smp"] if t in blk for x in (blk[t].get("rout") or [0.0] * BLOCK)]


def smp_exact(run) -> tuple[int, int, int]:
    n = o = st = 0
    for blk in run["smp"]:
        for v in blk.values():
            n += 1
            o += v["out_mismatches"]
            st += v["state_mismatches"]
    return n, o, st


PAN_BLOCKS = 0x254A60     # the stock pan stage independently traced at 0x1c9aea
HIGH_VOICES = (9, 15)


REL_OFF, REL_BLOCKS, REL_HI = 6, 24, 9


def step_stereo(init, sound, machines, blocks: int = 8) -> dict:
    """stereo (docs/stereo-assessment.md, stages 2b-4), end to end through stock's chain: KICK
    as an int16 mono sample, as a stereo sample with R = L, with R silent, and with R = -L/2,
    and each channel alone as mono, on ONESHOT, with the sound's parameters moving every
    block (indices 66..92 and 95..99 swept, TUNE stepping), the same frames in every run. Checks: every
    run bit-exact to the model (R's block included); R = L renders L and R each bit for bit
    the mono sample, and every track buffer after the voices-into-tracks sum (both halves of
    all 16 tracks) and the main mix are bit for bit the mono run's, every block; R silent
    leaves every L half the mono run's while track 0's R half differs (the negative: R's
    path is live); R = -L/2 puts the mono R sample's block in R's slot."""
    ONE = SM.TYPE_OF["ONESHOT"]
    kpcm = [max(-32767, min(32767, round(x * 32767))) for x in SL.test_samples()[0]]
    rate_w = struct.unpack("<I", struct.pack("<f", SL.test_rates()[0]))[0]
    at = dsp.SMP_POOL_DDR + 0x100000

    def mono(pcm):
        pcm = pcm + [0] * (len(pcm) & 1)
        return [(pcm[k] & 0xFFFF) | (pcm[k + 1] & 0xFFFF) << 16 for k in range(0, len(pcm), 2)]

    def st(lp, rp):
        return [(a & 0xFFFF) | (b & 0xFFFF) << 16 for a, b in zip(lp, rp)]

    base = {**machines.get(1, {}), **sound}

    def moving(b):                          # the sound's indices 66..92, 95..99 moving about their
        w = {}                              # defaults (+-0x0c00), TUNE stepping
        for i in [*range(66, 93), *range(95, 100)]:
            if i in base:
                d = ((i * 7 + b * 3) % 7 - 3) * int(os.environ.get("ST_D", "0x200"), 0)
                w[i] = max(0, min(0x7F00, base[i] + d)) & 0xFF00
        return {**w, **smp_words({SM.TUNE_REC: 60 + 3 * (b % 5)})}

    def fb_of(cf, trig=(1,), busy=0, pans=None, quiet_from=None, held=None, amp=None):
        # BUSY = V > 0 (v0.76-t3, NiKo on t2: stereo goes mono, and the sampler can fall silent,
        # when a stereo note lands on voices 9..16): the frame's records are per voice (the
        # ColdFire allocates voices), so the note is put on record V: ONESHOT there with the moving
        # words, record 0 MIDI, the same filter type
        def panned(f):                      # De-Pattern's v0.76-t5 (stereo lane: ported): PAN (frame index 89) per record
            for v_, w_ in (pans or {}).items():
                f.param(v_, 89, w_)
            return f

        def fb(b):
            if held is not None:
                # 1.0-t16 (Eugene, t14/t15: a held stereo note's R rang on after its release): HELD = (on, off), a held
                # note as a key or a trig with a length plays it: the note-on masks alone (frame +34, +38) at block ON,
                # the gate-off ones (+36, +40) at block OFF; AMP (indices 81..85) fixed; on record BUSY if given
                words = {**(amp or {}), **smp_words({SM.TUNE_REC: 60})}
                if busy:
                    f = base_frame(sound, machines, t0=4, others={busy: ONE})
                    f.sound(busy, sound)
                    for slot, w in {**machines.get(1, {}), TUN1: TUN1_ZERO, **words}.items():
                        f.param(busy, slot, w)
                    f.header(FR.NOTE, busy, 0x3C00)
                else:
                    f = base_frame(sound, machines, t0=ONE, overrides=words)
                if b == held[0]:
                    f.trigger(busy, masks=(34, 38))
                if b == held[1]:
                    f.trigger(busy, masks=(36, 40))
                f.header(FR.FILTER, busy, FR.FILTER_TO_DSP[cf])
                return panned(f).to_bytes()
            if not busy:
                # QUIET_FROM: the volume (frame index 90) at 0 from that block on, the voice silent after its AMP
                fq = {90: 0} if quiet_from is not None and b >= quiet_from else {}
                f = base_frame(sound, machines, t0=ONE, overrides={**moving(b), **fq}, trigger=b in trig)
                f.header(FR.FILTER, 0, FR.FILTER_TO_DSP[cf])
                return panned(f).to_bytes()
            f = base_frame(sound, machines, t0=4, others={busy: ONE})
            f.sound(busy, sound)                     # the sound's own words (level, pan...), as track 0 has
            for slot, w in {**machines.get(1, {}), TUN1: TUN1_ZERO, **moving(b)}.items():
                f.param(busy, slot, w)
            f.header(FR.NOTE, busy, 0x3C00)
            if b in trig:
                f.trigger(busy)
            f.header(FR.FILTER, busy, FR.FILTER_TO_DSP[cf])
            return panned(f).to_bytes()
        return fb

    def run(words, fmt, cf=0, trig=(1,), frames=None, busy=0, pans=None, quiet_from=None, held=None, amp=None,
            nblocks=None):
        fb = fb_of(cf, trig, busy, pans, quiet_from, held, amp)
        nfr = len(kpcm) if frames is None else frames
        tb, mix = [], []
        done = []

        def poke(r):
            if not done:
                for k, w in enumerate(words):
                    m2.poke(r.state, at + 4 * k, w)
                done.append(1)
                # stereo lane, 1.0-t965: a fresh runner starts inside t961's cut window (CUT_AGE < CUT_QUIET: the guard
                # "cut voices lately"), where every stereo note plays mono (REFWHY's WHY_CUTTING); this step's stereo
                # runs need the window closed, as on a unit that hasn't cut a voice lately
                m2.poke(r.state, ST.CUT_AGE, ST.CUT_QUIET)
            for k, w in enumerate((at, nfr, rate_w, fmt)):
                m2.poke(r.state, dsp.SMP_POOL_DDR + 8 + 4 * k, w)
            if busy and os.environ.get("ST_TRACK"):
                m2.poke(r.state, ST.VOICE_TRACK + 4 * busy, int(os.environ["ST_TRACK"]))
        sbuf, ptrs, vblk = [], [], []

        anys = []

        vtrack = []

        def after_sum(r):
            if not vtrack:
                vtrack.append([m2.word(r.state, ST.VOICE_TRACK + 4 * i) or 0 for i in range(16)])
                vtrack.append([hex(m2.word(r.state, ST.VOICE_BLOCK + 4 * i) or 0) for i in range(16)])
                vtrack.append([hex(m2.word(r.state, 0x254A60 + 4 * i) or 0) for i in range(16)])
            anys.append((m2.word(r.state, ST.ANY) or 0, m2.word(r.state, ST.laddr(0, 0)) or 0))
            tb.append([m2.word(r.state, ST.TRACK_BUF + 4 * i) or 0 for i in range(16 * 64)])
            ptrs.append([m2.word(r.state, ST.STEREO_PTR + 4 * i) or 0 for i in range(32)])
        trace = []

        def tr(site):
            def h(r):
                if os.environ.get("ST_TRACE") and len(trace) < 400:
                    trace.append((hex(site), {n: hex(m2.word_reg(r, n) & 0xFFFFFFFF) for n in
                                              ("CURLCNTR", "I0", "I1", "I2", "I3", "I4", "I5", "M4", "M5", "R0", "R1", "R2", "R4", "R8", "R12", "R14", "R15")}))
            return h
        hooks = {dsp.PERC_SW: poke,
                 **({sw: tr(sw) for sw in (0x1C9AF6,)} if os.environ.get("ST_TRACE") else {}),
                 # the pan stage's end (sw 0x1c9b33): each voice's stereo buffer, what the sends and
                 # the main bus read (the runner writes them since G12, sharc_dn2_fixups)
                 0x1C9B33: lambda r: (sbuf.append([m2.word(r.state, ST.STEREO_BUF + 4 * i) or 0
                                                   for i in range(16 * 64)]),
                                      vblk.append([[m2.word(r.state, (m2.word(r.state, PAN_BLOCKS + 4 * v) or 0) + 4 * i) or 0
                                                    for i in range(BLOCK)] for v in range(16)])),
                 ST.SUM_POST_SITE + 3: after_sum}
        r = run_blocks(init, fb, nblocks or blocks, extra_hooks=hooks)
        r["sbuf"], r["ptrs"], r["anys"], r["vtrack"] = sbuf, ptrs, anys, vtrack
        r["trace"] = trace
        r["vblk"] = vblk
        r["odd"] = (m2.word(r["state"].state, ST.ODD) or 0) if r.get("state") is not None else None
        r.pop("state", None)
        r["tb"] = tb
        return r
    rpcm = [-(x // 2) for x in kpcm]
    if os.environ.get("ST_PROBE"):          # a development probe: the busy runs alone, their voices
        busy = int(os.environ["ST_PROBE"])
        pr = {"mono": run(mono(kpcm), SM.FMT_I16, busy=busy), "half": run(st(kpcm, rpcm), SM.FMT_I16S, busy=busy),
              "mono_r": run(mono(rpcm), SM.FMT_I16, busy=busy), "half0": run(st(kpcm, rpcm), SM.FMT_I16S)}
        for k, r in pr.items():
            vs = sorted({v for blk in r.get("smp", []) for v in blk})
            print(f"      probe {k}: ok={r['ok']} voices={vs} anys={r.get('anys', [])[:6]}", flush=True)
            for v in vs:
                print(f"        voice {v}: L peak {V.peak(smp_series(r, v)):.4f} R peak {V.peak(smp_rseries(r, v)):.4f}", flush=True)
        if all(r["ok"] for r in pr.values()):
            for v in sorted({v for blk in pr["half"].get("smp", []) for v in blk}):
                print(f"        voice {v}: half L == mono {smp_series(pr['half'], v) == smp_series(pr['mono'], v)}, "
                      f"half R == mono_r {smp_rseries(pr['half'], v) == smp_series(pr['mono_r'], v)}", flush=True)
            for v in (0, busy):
                sb = lambda r, lo: [w[v * 64 + lo + i] for w in r.get("sbuf", []) for i in range(32)]   # noqa: E731
                print(f"        voice {v} stereo buffer: half L == mono L {sb(pr['half'], 0) == sb(pr['mono'], 0)}, "
                      f"half R == mono_r R {sb(pr['half'], 32) == sb(pr['mono_r'], 32)}, "
                      f"half R == mono R (mono on R) {sb(pr['half'], 32) == sb(pr['mono'], 32)}, "
                      f"nonzero L/R words {sum(1 for x in sb(pr['half'], 0) if x)}/{sum(1 for x in sb(pr['half'], 32) if x)}", flush=True)
            def fl(w):
                return struct.unpack("<f", struct.pack("<I", w & 0xFFFFFFFF))[0]
            for nm in ("half", "mono"):
                for bi, (h, m_) in enumerate(zip(pr[nm].get("sbuf", []), pr["mono"].get("sbuf", []))):
                    if bi < 6:
                        hv = [round(fl(x), 5) for x in h[busy * 64:busy * 64 + 4]] + [round(fl(x), 5) for x in h[busy * 64 + 32:busy * 64 + 36]]
                        print(f"        {nm} block {bi} voice {busy} sbuf L[0:4] R[0:4]: {hv}", flush=True)
            for bi, blk in enumerate(pr["mono"].get("smp", [])[:6]):
                if busy in blk:
                    print(f"        mono block {bi} voice {busy} out[0:4]: {[round(x, 5) for x in blk[busy]['out'][:4]]}", flush=True)
            for nm in ("mono", "half"):
                sb_ = pr[nm].get("sbuf", [])
                nz = sorted({k for blk in sb_ for k in range(16) if any(blk[k * 64:(k + 1) * 64])})
                print(f"        {nm}: stereo buffers holding sound: {nz}; voice tracks {pr[nm].get('vtrack')}", flush=True)
            for nm in ("mono", "half", "half0"):
                pk = []
                for k in range(16):
                    mx = 0.0
                    for blk in pr[nm].get("sbuf", []):
                        for x in blk[k * 64:(k + 1) * 64]:
                            f_ = fl(x)
                            if f_ == f_ and abs(f_) < 1e6:
                                mx = max(mx, abs(f_))
                    pk.append(round(mx, 3))
                print(f"        {nm}: each stereo buffer's peak: {pk}", flush=True)
            for v in range(16):
                same = [b[v] for b in pr["half"]["vblk"]] == [b[v] for b in pr["mono"]["vblk"]]
                if not same or v in (0, busy, 5):
                    print(f"        voice {v}'s block after the pan stage: half == mono {same}", flush=True)
            print(f"        ODD (unrecognised changes, R fell back to L): half {pr['half'].get('odd')}, half0 {pr['half0'].get('odd')}", flush=True)
            if os.environ.get("ST_TRACE"):
                for site, regs in pr["mono"]["trace"][:40]:
                    print("        trace", site, " ".join(f"{k}={v}" for k, v in regs.items()), flush=True)
            pt = pr["mono"].get("ptrs", [])
            if pt:
                print("        stereo table (mono run, block 2):", [hex(x) for x in pt[2]], flush=True)
                print(f"        STEREO_BUF {ST.STEREO_BUF:#x}: voice v's L at +0x100 v, R at +0x80 + 0x100 v (the hook's model)", flush=True)
            tbv = lambda r, t, lo: [w[t * 64 + lo + i] for w in r.get("tb", []) for i in range(32)]   # noqa: E731
            for t in range(16):
                a, m_ = tbv(pr["half"], t, 0) + tbv(pr["half"], t, 32), tbv(pr["mono"], t, 0) + tbv(pr["mono"], t, 32)
                if any(a) or any(m_):
                    print(f"        track buffer {t}: half L == mono L {tbv(pr['half'], t, 0) == tbv(pr['mono'], t, 0)}, "
                          f"half R == mono_r R {tbv(pr['half'], t, 32) == tbv(pr['mono_r'], t, 32)}", flush=True)
        return {"ok": False, "checks": {"probe": False}, "numbers": {}, "runs": {}}
    runs = {"mono": run(mono(kpcm), SM.FMT_I16), "mono_r": run(mono(rpcm), SM.FMT_I16),
            "same": run(st(kpcm, kpcm), SM.FMT_I16S), "lonly": run(st(kpcm, [0] * len(kpcm)), SM.FMT_I16S),
            "half": run(st(kpcm, rpcm), SM.FMT_I16S),
            # a silent mono sample: what stock's chain itself makes of silence (in the runner the
            # bit-reduction stage 0xb8251b leaves a constant in each block's last sample, a silent
            # mono voice's too): what a stereo sample's silent side must be, bit for bit
            "mono_z": run(mono([0] * len(kpcm)), SM.FMT_I16),
            # v0.54-t1's "a loud click when the track is triggered again": the note again at block 4,
            # while it sounds (a retrigger: the voice's second pass, the slot kept)
            "mono_rt": run(mono(kpcm), SM.FMT_I16, trig=(1, 4)),
            "same_rt": run(st(kpcm, kpcm), SM.FMT_I16S, trig=(1, 4)),
            "half_rt": run(st(kpcm, rpcm), SM.FMT_I16S, trig=(1, 4)),
            # v0.76-t2 (a tester on v0.76-t1: stereo at first, then mono): a stereo note that ends
            # gives its slot back. KICK's first 64 frames as a stereo sample: it ends in a few blocks.
            # Stereo lane 2026-12-21: since 0.648 a slot is kept while the voice's output rings (ST.TAIL), and with
            # the moving parameters track 0 rings on long after the 64 frames (mono's the same, p4/short.py, 40
            # blocks): the volume goes to 0 at block 4, so the voice falls silent and the release is seen
            "short": run(st(kpcm[:64], kpcm[:64]), SM.FMT_I16S, frames=64, quiet_from=4)}
    # 1.0-t16 (Eugene on t14/t15: a held stereo note's R played on after its release, ONESHOT and TSTRETCH; mono
    # stopped): a 220 Hz tone held from block 1 and released at block REL_OFF, AMP's release short, R = L, on frame
    # record 0 and on record REL_HI (a high voice, its amp bytes not at a word boundary; record 5 sounds nowhere in the runner). Base: R from the release on
    # kept full level (R's amp read voice 15's byte, then missed the release byte; R's gate never closed)
    rel_tone = [round(12000 * math.sin(2 * math.pi * 220 * k / 48000)) for k in range(48000)]
    rel_amp = {81: 0, 82: 0x7F00, 83: 0x4000, 84: 0x7F00, 85: 0x0400}
    for nm, bz in (("", 0), ("_hi", REL_HI)):
        runs[f"rel_mono{nm}"] = run(mono(rel_tone), SM.FMT_I16, held=(1, REL_OFF), amp=rel_amp, nblocks=REL_BLOCKS, busy=bz)
        runs[f"rel_same{nm}"] = run(st(rel_tone, rel_tone), SM.FMT_I16S, held=(1, REL_OFF), amp=rel_amp,
                                    nblocks=REL_BLOCKS, busy=bz)
    # v0.76-t3 (NiKo on t2: stereo goes mono on voices 9-16, and another track can fall silent):
    # the note on a high voice. The runner's frame records are per voice (the ColdFire allocates
    # voices), so the ONESHOT is put on record V. t1/t2's hooks took the voice's block from a table
    # that is per voice only for voices 0 and 1: on voice 9 they wrote L into voice 5's block
    for hv in HIGH_VOICES:
        runs[f"hi{hv}_mono"] = run(mono(kpcm), SM.FMT_I16, busy=hv)
        runs[f"hi{hv}_mono_r"] = run(mono(rpcm), SM.FMT_I16, busy=hv)
        runs[f"hi{hv}_half"] = run(st(kpcm, rpcm), SM.FMT_I16S, busy=hv)
    # De-Pattern's v0.76-t5 per-voice PAN fact (stereo lane, 2026-12-19: ported, as his gate has it): a stereo
    # note on frame records 0, 4, 8, 12 (the voices this runner carries to the pan stage), its PAN hard left and
    # hard right, every other voice at centre: every voice's stereo buffer R side is the mono R sample's on the
    # same voice and pan, bit for bit, and the note sounds on the side it is panned to. Negative control: the
    # pan hook's old R gain (PAN_GR0, PAN_STRIDE = 0x254F90, 0x38: another voice's gain) fails it
    pv = {}
    pv_voices = [int(x) for x in os.environ.get("ST_PV_VOICES", "").split(",") if x] or [0, 4, 8, 12]
    for v in pv_voices:
        for pn, pw in (("L", 0x0000), ("R", 0x7F00)):
            pans = {u: 0x4000 for u in range(16)}
            pans[v] = pw
            pv[(v, pn)] = (run(mono(rpcm), SM.FMT_I16, busy=v, pans=pans),
                           run(st(kpcm, rpcm), SM.FMT_I16S, busy=v, pans=pans))
    # every filter type (FR.FILTER_NAMES), R = L against mono: the stereo pass, or for the comb
    # filters (0xb81526, not wrapped) the fallback to mono, leaves every track buffer as mono's
    for cf in range(1, len(FR.FILTER_NAMES)):
        runs[f"mono_f{cf}"] = run(mono(kpcm), SM.FMT_I16, cf)
        runs[f"same_f{cf}"] = run(st(kpcm, kpcm), SM.FMT_I16S, cf)
    ok = all(r["ok"] for r in runs.values())
    exact = {k: smp_exact(r) for k, r in runs.items() if r["ok"]}
    m, sm, lo, hf = runs["mono"], runs["same"], runs["lonly"], runs["half"]
    pairs = [("mono", "same")] + [(f"mono_f{cf}", f"same_f{cf}") for cf in range(1, len(FR.FILTER_NAMES))]
    lh = lambda tb: [w[t * 64 + i] for w in tb for t in range(16) for i in range(32)]        # noqa: E731
    rh0 = lambda tb: [w[32 + i] for w in tb for i in range(32)]                               # noqa: E731
    n = {"exact": exact, "tb_blocks": {k: len(r.get("tb", [])) for k, r in runs.items()},
         "peak_mono": V.peak(smp_series(m, 0)) if m["ok"] else None,
         "peak_r_half": V.peak(smp_rseries(hf, 0)) if hf["ok"] else None,
         "same_tb_words_differing": sum(1 for a, b in zip(sm.get("tb", []), m.get("tb", [])) for x, y in zip(a, b) if x != y),
         "same_l_vs_mono": smp_series(sm, 0) == smp_series(m, 0) if ok else None,
         "same_r_vs_mono": smp_rseries(sm, 0) == smp_series(m, 0) if ok else None,
         "lonly_r_half_words_differing": sum(1 for a, b in zip(rh0(lo.get("tb", [])), rh0(m.get("tb", []))) if a != b),
         "odd_by_run": {k: r.get("odd") for k, r in runs.items()},
         "track0_peak_after_sum": {k: max((abs(x) for blk in r.get("buffers", [])[1:] for x in blk[0]
                                             if x == x and abs(x) < 1e6), default=0.0) for k, r in runs.items()},
         "filters_tb_words_differing": {b: sum(1 for x, y in zip(runs[b].get("tb", []), runs[a].get("tb", []))
                                               for p_, q in zip(x, y) if p_ != q) for a, b in pairs}}
    flt = lambda w: struct.unpack("<f", struct.pack("<I", w))[0]                             # noqa: E731
    sb_peak = lambda r, lo_, hi_: max((abs(flt(w[i])) for w in r.get("sbuf", []) for i in range(lo_, hi_)), default=0.0)   # noqa: E731
    canon = [ST.STEREO_BUF + 0x100 * (i // 2) + 0x80 * (i % 2) for i in range(32)]
    n["stereo_buf"] = {"blocks": {k: len(r.get("sbuf", [])) for k, r in runs.items()},
                       "mono_peak_l": sb_peak(m, 0, 32), "mono_peak_r": sb_peak(m, 32, 64),
                       "lonly_peak_l": sb_peak(lo, 0, 32), "lonly_peak_r": sb_peak(lo, 32, 64),
                       "half_peak_l": sb_peak(hf, 0, 32), "half_peak_r": sb_peak(hf, 32, 64),
                       "lonly_r_vs_silent_mono_words_differing": sum(1 for x, z in zip(lo.get("sbuf", []), runs["mono_z"].get("sbuf", []))
                                                                     for p_, q in zip(x[32:64], z[32:64]) if p_ != q),
                       "same_words_differing": {b: sum(1 for x, y in zip(runs[b].get("sbuf", []), runs[a].get("sbuf", []))
                                                       for p_, q in zip(x, y) if p_ != q) for a, b in pairs}}
    pv_where = {}

    def pv_ok(v, pn):
        # (the frame's record v is not voice v at the pan stage, so every voice's R side is compared, and the
        # voice where the note sounds is found)
        mr, hh = pv[(v, pn)]
        if not (mr["ok"] and hh["ok"]) or len(hh["sbuf"]) != blocks or len(mr["sbuf"]) != blocks:
            return False
        rs = lambda r, u: [w[u * 64 + 32 + i] for w in r["sbuf"] for i in range(32)]   # noqa: E731
        ls = lambda r, u: [w[u * 64 + i] for w in r["sbuf"] for i in range(32)]        # noqa: E731
        pk = lambda xs: max((abs(flt(x)) for x in xs if flt(x) == flt(x) and abs(flt(x)) < 1e6), default=0.0)   # noqa: E731
        side = rs if pn == "R" else ls
        loud = [pk(side(mr, u)) for u in range(16)]
        u = max(range(16), key=lambda k: loud[k])
        pv_where[f"{v}{pn}"] = u
        return loud[u] > 0.00002 and all(rs(hh, k) == rs(mr, k) for k in range(16))
    pv_bad = sorted(f"{v}{pn}" for (v, pn) in pv if not pv_ok(v, pn))
    n["pan_voices_failing"] = pv_bad
    n["pan_voice_of_record"] = pv_where

    def hi_ok(hv):
        hm, hr, hh = runs[f"hi{hv}_mono"], runs[f"hi{hv}_mono_r"], runs[f"hi{hv}_half"]
        if not (hm["ok"] and hr["ok"] and hh["ok"]):
            return False
        blocks_same = all([b[v] for b in hh["vblk"]] == [b[v] for b in hm["vblk"]] for v in range(16))
        return (len(hh["vblk"]) == blocks and blocks_same
                and smp_series(hh, hv) == smp_series(hm, hv) and smp_rseries(hh, hv) == smp_series(hr, hv)
                and V.peak(smp_series(hh, hv)) > 0.05 and V.peak(smp_rseries(hh, hv)) > 0.02
                and len(hh["tb"]) == len(hm["tb"]) == len(hr["tb"]) == blocks
                and all(x[:32] == y[:32] for blk_h, blk_m in zip(hh["tb"], hm["tb"])
                        for x, y in [(blk_h[t * 64:t * 64 + 64], blk_m[t * 64:t * 64 + 64]) for t in range(16)])
                and all(x[32:64] == y[32:64] for blk_h, blk_r in zip(hh["tb"], hr["tb"])
                        for x, y in [(blk_h[t * 64:t * 64 + 64], blk_r[t * 64:t * 64 + 64]) for t in range(16)]))
    # track 0 sounding (peak > 0.05, either half) after the sum, each block of the short run. Not "nonzero": after the
    # voice falls silent (its post-chain output 0, ST.TAIL clear, block 6) track 0 holds a constant ~0.043 (p4/short4.py)
    short_snd = [max(abs(struct.unpack("<f", struct.pack("<I", w))[0]) for w in blk[0:64]) > 0.05
                 for blk in runs["short"]["tb"]]
    def rel_ok(nm):
        m_, s_ = runs[f"rel_mono{nm}"], runs[f"rel_same{nm}"]
        v = REL_HI if nm else 0
        if not (m_["ok"] and s_["ok"]) or not (len(m_["tb"]) == len(s_["tb"]) == len(m_["vblk"]) == REL_BLOCKS):
            return False
        # the note while held: the sampler's output for the voice (the amp, where R went wrong, comes after it)
        held = V.peak([x for blk in m_["smp"][1:REL_OFF] if v in blk for x in blk[v]["out"]])
        pairs = list(zip(m_["sbuf"], s_["sbuf"], m_["vblk"], s_["vblk"], m_["tb"], s_["tb"]))
        first = next((b_ for b_, (a, b, c, d, e, f) in enumerate(pairs) if a != b or c != d or e != f), None)
        n.setdefault("rel_detail", {})[nm or "_0"] = {"voice": v, "held_level": round(held, 4), "first_block_differing": first}
        return (first is None and held > 0.05 and smp_series(s_, v) == smp_series(m_, v)
                and smp_rseries(s_, v) == smp_series(m_, v))
    n["rel_ok"] = {nm or "_0": rel_ok(nm) for nm in ("", "_hi")}
    checks = {
        "1.0-t16: a held stereo note (R = L) released at block " + str(REL_OFF) + ", on record 0 and on record "
        + str(REL_HI) + ": every track buffer, stereo buffer and voice block "
        "bit for bit the mono run's, every block, and its L and R each the mono sample (the sampler's output for the "
        "voice > 0.05 while held)":
            ok and all(n["rel_ok"].values()),
        "v0.76-t5 (De-Pattern's, ported): a stereo note on frame records 0, 4, 8 and 12, its PAN hard left and "
        "hard right, every other voice at centre: every voice's stereo buffer R side is the mono R sample's on "
        "that voice and pan, bit for bit, and the note sounds on the side it is panned to":
            bool(pv) and not pv_bad,
        "v0.76-t3: a stereo note on a high voice (" + ", ".join(map(str, HIGH_VOICES)) + "): its L and R each the "
        "mono sample of that channel, bit for bit, in the sampler and in every track buffer (L halves the "
        "mono run's, R halves the R run's), and every voice's block after the pan stage the mono run's "
        "(t2 wrote voice 9's L into voice 5's block)":
            ok and all(hi_ok(hv) for hv in HIGH_VOICES),
        # 2026-11-25, v0.54-t1's field reports (a silent track, clicks, then no sound at all): the pan
        # stage sent the post-amp ramps, not the sample, to the stereo buffers. What a note is heard
        # through is now held: each voice's stereo buffer after the pan stage
        "stereo: R = L leaves every voice's stereo buffer after the pan stage (the sends' and the main "
        "bus's source) bit for bit the mono run's, every block, every filter type; voice 0's sounds on "
        "both sides (> 0.00005)":
            ok and n["stereo_buf"]["mono_peak_l"] > 0.00005 and n["stereo_buf"]["mono_peak_r"] > 0.00005
            and all(len(runs[b]["sbuf"]) == len(runs[a]["sbuf"]) == blocks and runs[b]["sbuf"] == runs[a]["sbuf"]
                    for a, b in pairs),
        "stereo: R silent: voice 0's stereo buffer has the mono run's L side, and its R side is a silent mono "
        "sample's, bit for bit (nothing of L in R); every other voice's is the mono run's":
            ok and len(lo["sbuf"]) == blocks == len(runs["mono_z"]["sbuf"])
            and all(x[:32] == y[:32] and x[64:] == y[64:] and x[32:64] == z[32:64]
                    for x, y, z in zip(lo["sbuf"], m["sbuf"], runs["mono_z"]["sbuf"])),
        "stereo: R = -L/2: voice 0's R side sounds (> 0.00002) and is not its L side, which is the mono run's":
            ok and n["stereo_buf"]["half_peak_r"] > 0.00002
            and all(x[:32] == y[:32] for x, y in zip(hf["sbuf"], m["sbuf"]))
            and any(x[32:64] != x[:32] for x in hf["sbuf"]),
        "stereo: a retrigger while the note sounds (block 4): R = L leaves every voice's stereo buffer and every "
        "track buffer bit for bit the mono run's, every block; R = -L/2 keeps the L side the mono run's":
            ok and len(runs["same_rt"]["sbuf"]) == blocks and runs["same_rt"]["sbuf"] == runs["mono_rt"]["sbuf"]
            and runs["same_rt"]["tb"] == runs["mono_rt"]["tb"] and runs["mono_rt"]["sbuf"] != m["sbuf"]
            and all(x[:32] == y[:32] for x, y in zip(runs["half_rt"]["sbuf"], runs["mono_rt"]["sbuf"])),
        "stereo: the stereo buffers' table is stock's after every block of every run":
            ok and all(pt == canon for r in runs.values() for pt in r["ptrs"])
            and all(len(r["ptrs"]) == (REL_BLOCKS if k.startswith("rel_") else blocks) for k, r in runs.items()),
        "stereo: every run returns every block, every sample track bit-exact to the model (R's block included)":
            ok and all(v[0] > 0 and v[1] == 0 and v[2] == 0 for v in exact.values()),
        "stereo: R = L renders L and R each bit for bit the mono sample, which sounds (peak > 0.05)":
            ok and n["peak_mono"] > 0.05 and n["same_l_vs_mono"] and n["same_r_vs_mono"]
            and len(smp_rseries(sm, 0)) == len(smp_series(m, 0)),
        "stereo: R = L leaves every track buffer after the sum (16 tracks, L and R halves) and the "
        "main mix bit for bit the mono run's, every block, with the parameters moving":
            ok and len(sm["tb"]) == len(m["tb"]) == blocks and n["same_tb_words_differing"] == 0
            and sm["buffer_bits"] == m["buffer_bits"],
        "stereo: R = L, every filter type (the comb filters by the fallback to mono), random sounds moving: "
        "every track buffer after the sum and the main mix bit for bit mono's (track 0 sounding, > 0.0005), every block; "
        "an unrecognised change of L's block (ODD) only on the comb filters":
            ok and all(n["track0_peak_after_sum"][a] > 0.0005 for a, _b in pairs)
            and all(len(runs[b]["tb"]) == blocks and runs[b]["tb"] == runs[a]["tb"]
                       and runs[b]["buffer_bits"] == runs[a]["buffer_bits"] for a, b in pairs)
            and all(not runs[b]["odd"] for a, b in pairs if "Comb" not in FR.FILTER_NAMES[int(b[-1]) if b[-1].isdigit() else 0]),
        "stereo: R silent leaves every track's L half the mono run's; track 0's R half differs (R's path is live)":
            ok and lh(lo["tb"]) == lh(m["tb"]) and n["lonly_r_half_words_differing"] > 0,
        "stereo (v0.76-t2; 0.648's tail rule): a stereo note holds a slot while it sounds, and gives it back once "
        "its voice is silent (64 frames, the volume 0 from block 4: in use while track 0 sounds, then free, the slot "
        "table cleared, before the run's last block)":
            ok and any(a == 1 and l0 != 0 and snd for (a, l0), snd in zip(runs["short"]["anys"], short_snd))
            and all(a != (0, 0) for a, snd in zip(runs["short"]["anys"][1:], short_snd[1:]) if snd)
            and runs["short"]["anys"][-1] == (0, 0),
        "stereo: R = -L/2 renders R's slot block bit for bit the mono -L/2 sample (sounds, > 0.02)":
            ok and n["peak_r_half"] > 0.02 and smp_rseries(hf, 0) == smp_series(runs["mono_r"], 0)
            and smp_series(hf, 0) == smp_series(m, 0),
    }
    return {"ok": all(checks.values()), "checks": checks, "numbers": n, "runs": runs}


def step_slicestatic(init, sound, machines, blocks) -> dict:
    """dreamsaremaps (v0.42): a SLICE track playing; SAMP scrolled onto an EMPTY slot at the
    moment a trig plays -> a blast of static. Track 0 SLICE on SAMP 4 (BEAT, loaded), a note on
    block 1; at block K another note, with SAMP an empty slot (90) from block K - 1, K or K + 1.
    Also the same on ONESHOT. Every block's output must stay finite and no louder than the
    sample itself; the blocks after the empty slot's note silent."""
    SLC, ONE = SM.TYPE_OF["SLICE"], SM.TYPE_OF["ONESHOT"]
    K = 5

    def frames(t0, at, slot=90, extra=None):
        def fb(b):
            w = smp_words({SM.SAMP_REC: slot if b >= at else 4, SM.SLICE_REC: 6, **(extra or {})})
            return base_frame(sound, machines, t0=t0, overrides=w, trigger=b in (1, K)).to_bytes()
        return fb
    runs = {}
    for t0, nm in ((SLC, "slice"), (ONE, "one")):
        for at in (K - 1, K, K + 1):
            runs[f"{nm}_at{at - K:+d}"] = run_blocks(init, frames(t0, at), blocks)
        runs[f"{nm}_ref"] = run_blocks(init, frames(t0, 10 ** 6), blocks)   # never empty
    peaks = {k: [round(max((abs(x) for x in blk[0]["out"]), default=0.0), 3) if 0 in blk else None
                 for blk in r["smp"]] for k, r in runs.items() if r["ok"]}
    ref = {nm: max(peaks[f"{nm}_ref"][:K]) for nm in ("slice", "one")}
    checks = {
        "every run ran": all(r["ok"] for r in runs.values()),
        "nothing non-finite anywhere": all(math.isfinite(x) for r in runs.values() for blk in r["smp"]
                                           for v in blk.values() for x in v["out"]),
        "with SAMP on an empty slot a block before or at the note: the old note fades over the note's "
        "block, no louder than the sample itself, then silence; a block after it: the note keeps the "
        "sample it latched (as the reference run)":
            all(max(peaks[k][K - 1:K + 1]) <= ref[nm] * 1.001 and max(peaks[k][K + 1:]) == 0.0
                for nm in ("slice", "one") for k in (f"{nm}_at-1", f"{nm}_at+0"))
            and all(peaks[f"{nm}_at+1"] == peaks[f"{nm}_ref"] for nm in ("slice", "one")),
    }
    return {"ok": all(checks.values()), "checks": checks, "numbers": {"peaks": peaks, "ref": ref}, "runs": runs}


VA_RUN = {                          # ep/va: every wave, sub, sync, AM, noise colour, the drive both ways, the plain lanes too
    1: {}, 2: dict(WAV1="PULS", PW1=30, FRQ=70, RES=110, DEP=40, TUN1=-5, DST2="PW1", DEP2=40, DEC2=40),   # 2026-12-18: ENV2, KTRK
    3: dict(WAV1="TPUL", WAV2="SAW", LEV2=90, SUB1="1OCT", SUB2="5TH", PWM1=40, PWM2=50, SMD="METAL", AM1=1, AM2=1, NLEV=60,
            NCOL=-20, OVR=30, FRQ=90, RES=80, DEP=20, TRG=1, DRFT=90, DST2="FRQ", DEP2=-30, ATK2=40, DEC2=60),
    4: dict(WAV2="PULS", LEV2=100, TUN2=12, SMD="2>1", SUB2="2OCT", BND=40, SLI=70, FRQ=100, KTRK="FIX2", DST2="PIT2",
            DEP2=30, DEC2=50),
    5: dict(WAV1="TRI", PW1=40, WAV2="TPUL", LEV2=80, TUN1=9, SMD="1>2", SNC=50, SUB1="2PUL", AM1=1, DRFT=127, FRQ=90, KTRK="FIX",
            DST2="DRFT", DEP2=-40),
    6: dict(WAV1="FDB", LEV1=118, WAV2="TRI", LEV2=110, FRQ=58, RES=84, OVR=-50),
    7: dict(WAV1="OFF", NLEV=100, NCOL=30, NSH=60, NFAD=40, OVR=63, FRQ=110), 8: dict(PW1=20, RES=60, FRQ=50, TUN1=7, DET1=40),
    9: dict(WAV1="OFF"),
}


def run_va(init, sound, machines, blocks) -> dict:
    """ep/va: nine VA voices (type 18) beside ONESHOT on track 0, in pairs and one left alone: a note, a second tied to it
    (glides), a note off and a note after it; va.asm's buffers and states against their model's, word for word"""
    from dnfw.va import bench as VAB, machines as FSx           # noqa: PLC0415
    ws = {t: VAB.words(**kw) for t, kw in VA_RUN.items()}
    on, off = blocks // 3 + 1, {2 * blocks // 3}

    def fb(b):
        f = base_frame(sound, machines, t0=SM.TYPE_OF["ONESHOT"], overrides=smp_words(), note=0x3C00,
                       trigger=b == 1, others={t: FSx.TYPE for t in ws}, trigger_others=True)
        for t, w in ws.items():
            f.header(FR.NOTE, t, (36 + 5 * t + (7 if b >= on else 0)) << 8)
            for c, v in w.items():
                f.param(t, FSx.SLOTS[c][1], v)
        every = sum(1 << t for t in ws)
        if b in (on, 2 * blocks // 3 + 1):
            f.put(34, every)
        if b in off:
            f.put(36, every)
        return f.to_bytes()
    r = run_blocks(init, fb, blocks)
    r.pop("state", None)
    for b, blk in enumerate(r.get("va", [])):
        for t, v in blk.items():
            if v["mismatches"]:
                print(f"     VA: block {b} track {t}: {v['mismatches']} words differ: {v['where']}")
    r["va_loud"] = {t: round(max(abs(x) for blk in r["va"] for x in blk[t]["out"]), 3) for t in ws} if r.get("va") else {}
    return r


def step_smp(init, sound, machines, blocks) -> dict:
    def rb(*args, **kw):                # a run without its final DSP memory: 12 runs, held at once
        r = run_blocks(*args, **kw)
        r.pop("state", None)
        return r

    ONE, GRID, WERP = SM.TYPE_OF["ONESHOT"], SM.TYPE_OF["GRID"], SM.TYPE_OF["WERP"]

    def frames(t0, words, others=None, other_words=None, trig=(1,), note=0x3C00):
        def fb(b):
            f = base_frame(sound, machines, t0=t0, overrides=words, note=note, trigger=b in trig,
                           others=others, trigger_others=True)
            for t, ws in (other_words or {}).items():
                for slot, w in ws.items():
                    f.param(t, slot, w)
            return f.to_bytes()
        return fb

    runs = {}
    t0 = time.perf_counter()
    runs["kick"] = rb(init, frames(ONE, smp_words()), blocks)
    runs["kick_up"] = rb(init, frames(ONE, smp_words({SM.TUNE_REC: 72})), blocks)
    # v0.51 (impbox: TUNE played whole semitones, -0.01 a semitone down, 0.5 as 0): TUNE's word with
    # a fraction, +0.50 (0x4080) and -0.01 (0x3ffd): the rate is 2^(word's semitones / 12)
    tslot = SM.RECORDS[SM.TUNE_REC][0]
    runs["kick_half"] = rb(init, frames(ONE, {**smp_words(), tslot: 0x4080}), blocks)
    runs["kick_hair"] = rb(init, frames(ONE, {**smp_words(), tslot: 0x3FFD}), blocks)
    # four sample voices, PERC and a machine with no renderer side by side: track 0 the
    # snare reversed, 1 GRID slicing BEAT, 2 PERC TRX-SD, 3 WERP (silent), 4 the hat
    # looping forward, 5 FM Tone
    sd = PM.NAMES.index("TRX-SD")
    runs["mixed"] = rb(init, frames(
        ONE, smp_words({SM.SAMP_REC: 2, SM.PLAY_REC: 0}),
        others={1: GRID, 2: 5, 3: WERP, 4: ONE, 5: 0},      # (3: WERP, on its defaults)
        other_words={1: smp_words({SM.SAMP_REC: 4, SM.GRID_REC: 48, SM.SLICE_REC: 40}),
                     2: perc_words(sd), 3: smp_words(),
                     4: smp_words({SM.SAMP_REC: 3, SM.PLAY_REC: 80, SM.LOOP_REC: 20})}), blocks)
    # v0.15, the time machines at 140 BPM: track 0 WERP on BEAT (1/8 bar, 64 segments,
    # FWD LOOP segments), 1 STRETCH on KICK (1/8 bar), 2 REPITCH on SNARE (1/4 bar)
    STR, REP = SM.TYPE_OF["STRETCH"], SM.TYPE_OF["REPITCH"]

    def timed(b):
        f = base_frame(sound, machines, t0=WERP, trigger=b == 1, others={1: STR, 2: REP},
                       trigger_others=True,
                       overrides=smp_words({SM.SAMP_REC: 4, SM.BARS_REC: 0, SM.SEG_REC: 20,
                                            SM.MODE_REC: 80}))
        for t, ws in ((1, smp_words({SM.SAMP_REC: 1, SM.BARS_REC: 0})),
                      (2, smp_words({SM.SAMP_REC: 2, SM.BARS_REC: 13}))):
            for slot, w in ws.items():
                f.param(t, slot, w)
        f.put(SP.TEMPO_OFFSET, 140 * 120)
        return f.to_bytes()
    runs["timed"] = rb(init, timed, blocks)
    # v0.14: CFAD, a short forward loop on the hat, with and without the crossfade
    loopw = {SM.SAMP_REC: 3, SM.PLAY_REC: 80, SM.LOOP_REC: 5, SM.LEN_REC: 10}
    runs["cfad"] = rb(init, frames(ONE, smp_words(loopw | {SM.CFAD_REC: 100})), blocks)
    runs["nocfad"] = rb(init, frames(ONE, smp_words(loopw)), blocks)
    runs["off"] = rb(init, frames(ONE, smp_words({SM.SAMP_REC: 0})), blocks)
    runs["empty_slot"] = rb(init, frames(ONE, smp_words({SM.SAMP_REC: 90})), blocks)
    runs["silent"] = rb(init, frames(ONE, smp_words(), trig=()), blocks)
    runs["va"] = run_va(init, sound, machines, blocks)

    # v0.33: an entry that does not lie in the pool (half-written, stale, garbage) plays as
    # an empty slot: the hat's (SAMP 3) entry overwritten each block at PERC's entry, before
    # the sample machines (and their model) read it
    def bad_entry(base, frames_, fmt):
        def poke(r):
            ent = dsp.SMP_POOL_DDR + 8 + 16 * 2
            for k, w in enumerate((base, frames_, 48000, fmt)):
                m2.poke(r.state, ent + 4 * k, w & 0xFFFFFFFF)
        return {dsp.PERC_SW: poke}              # (before the machines' model reads it at SMP_SW)
    hat = smp_words({SM.SAMP_REC: 3})
    for name, args in (("bad_below", (0x80000000, 48000, 1)), ("bad_above", (dsp.SMP_POOL_DDR + SM.POOL_BYTES, 4800, 1)),
                       ("bad_long", (dsp.SMP_POOL_DDR + 0x1000, 0x7FFFFFFF, 1)),
                       ("bad_end", (dsp.SMP_POOL_DDR + SM.POOL_BYTES - 0x100, 4800, 1)),
                       ("bad_fmt", (dsp.SMP_POOL_DDR + 0x1000, 4800, 7)), ("bad_zero", (dsp.SMP_POOL_DDR + 0x1000, 0, 1))):
        runs[name] = rb(init, frames(ONE, hat), blocks, extra_hooks=bad_entry(*args))
    # (and on a SLICE track, with the bad entry claiming slices: none is read; the review's case)
    runs["bad_slices"] = rb(init, frames(SM.TYPE_OF["SLICE"], smp_words({SM.SAMP_REC: 3, SM.SLICE_REC: 6})), blocks,
                            extra_hooks=bad_entry(0x80000000, 48000, 1 | 8 << 8))
    # stereo stage 2b (docs/stereo-assessment.md): KICK as a stereo sample (format 2, int16 L R:
    # L the kick, R -L/2), and each channel alone as an int16 mono sample, each poked into the
    # pool past the test sounds and given slot 0's entry: the DSP renders L into the voice's
    # block and R into its stereo slot's R block, each bit for bit the mono sample of that
    # channel (and bit-exact to the model, above, R block included)
    kpcm = [max(-32767, min(32767, round(x * 32767))) for x in SL.test_samples()[0]]
    rpcm = [-(l // 2) for l in kpcm]
    st_at, l_at, r_at = dsp.SMP_POOL_DDR + 0x100000, dsp.SMP_POOL_DDR + 0x180000, dsp.SMP_POOL_DDR + 0x1C0000
    st_words = [(l & 0xFFFF) | (r & 0xFFFF) << 16 for l, r in zip(kpcm, rpcm)]

    def mono_words(pcm):
        pcm = pcm + [0] * (len(pcm) & 1)
        return [(pcm[k] & 0xFFFF) | (pcm[k + 1] & 0xFFFF) << 16 for k in range(0, len(pcm), 2)]
    rate_w = struct.unpack("<I", struct.pack("<f", SL.test_rates()[0]))[0]

    def as_slot0(at, words, frames_n, fmt):
        done = []

        def poke(r):
            if not done:
                for k, w in enumerate(words):
                    m2.poke(r.state, at + 4 * k, w)
                done.append(1)
            for k, w in enumerate((at, frames_n, rate_w, fmt)):
                m2.poke(r.state, dsp.SMP_POOL_DDR + 8 + 4 * k, w)
        return {dsp.PERC_SW: poke}
    runs["stereo"] = rb(init, frames(ONE, smp_words({SM.TUNE_REC: 67})), blocks,
                        extra_hooks=as_slot0(st_at, st_words, len(kpcm), SM.FMT_I16S))
    runs["stereo_l"] = rb(init, frames(ONE, smp_words({SM.TUNE_REC: 67})), blocks,
                          extra_hooks=as_slot0(l_at, mono_words(kpcm), len(kpcm), SM.FMT_I16))
    runs["stereo_r"] = rb(init, frames(ONE, smp_words({SM.TUNE_REC: 67})), blocks,
                          extra_hooks=as_slot0(r_at, mono_words(rpcm), len(rpcm), SM.FMT_I16))
    runs["retrig"] = rb(init, frames(ONE, smp_words(), trig=(1, RETRIG)), blocks)
    runs["tops"] = rb(init, frames(GRID, smp_words({r: 127 for r in SM.RECORDS})), blocks)
    # v0.19, SLICE on BEAT's own sixteen slices: slice 3 and the next; NOTE, C1 + 5 (the sixth)
    SLC = SM.TYPE_OF["SLICE"]
    runs["slice"] = rb(init, frames(SLC, smp_words({SM.SAMP_REC: 4, SM.SLICE_REC: 6, SM.SLEN_REC: 2})), blocks)
    runs["slice_note"] = rb(init, frames(SLC, smp_words({SM.SAMP_REC: 4, SM.SLICE_REC: 0}),
                                         note=(24 + 5) << 8), blocks)
    runs["bottoms"] = rb(init, frames(ONE, smp_words({r: 0 for r in SM.RECORDS} | {SM.SAMP_REC: 1,
                                                                                       SM.LEV_REC: 100})), blocks)
    print(f"    sample machines: {round(time.perf_counter() - t0)} s", flush=True)
    ok_runs = all(r["ok"] for r in runs.values())
    exact = {k: smp_exact(r) for k, r in runs.items() if r["ok"]}
    mx = runs["mixed"]
    kick = smp_series(runs["kick"], 0)
    up = smp_series(runs["kick_up"], 0)
    # v0.18: the kick as the DSP played it against the DT2's own reader (the bit-exact model
    # of its code, outside the repository: ../dt2s117/research/tools/models_reader.py), times
    # LEV's make-up gain; 0.25 frames a 96 kHz sample
    kick_err = 1.0
    dt2_models = ROOT.parent / "dt2s117" / "research" / "tools"
    if (dt2_models / "models_reader.py").is_file():
        sys.path.insert(0, str(dt2_models))
        import models_reader as MR
        pcm = [max(-32768, min(32767, round(x * 32768))) for x in SL.test_samples()[0]]
        mv = MR.Voice(pcm, 0, 0, len(pcm) << 31, 1 << 29, 0)
        g = struct.unpack("<f", SP.tables_bytes()[-4:])[0]
        exp = []
        for _ in range(len(kick) // BLOCK - 1):
            exp += [g * float(x) for x in MR.read_block(mv, MR.load_polyphase())]
        kick_err = max((abs(a - b) for a, b in zip(kick[BLOCK:], exp)), default=1.0)
    werp_buf = [x for blk in mx["buffers"][1:] for x in blk[3]] if mx["ok"] else []
    rev = smp_series(mx, 0) if mx["ok"] else []
    rev_grows = len(rev) >= 4 * BLOCK and V.rms(rev[-2 * BLOCK:]) > V.rms(rev[BLOCK:3 * BLOCK])
    off = smp_series(runs["off"], 0)
    empty = smp_series(runs["empty_slot"], 0)
    silent = smp_series(runs["silent"], 0)
    rt, one = smp_series(runs["retrig"], 0), kick
    n = {"smp_exact_voice_blocks_out_state_mismatches": exact,
         "peaks_mixed": {t: V.peak(smp_series(mx, t)) for t in (0, 1, 4)} if mx["ok"] else None,
         "kick_vs_sample_max_err": kick_err,
         "zero_crossings_kick_kick_up": (zero_crossings(kick), zero_crossings(up)),
         "smp_entries_kick": runs["kick"].get("smp_entries"),
         "perc_in_mixed": perc_exact(mx) if mx["ok"] else None,
         "werp_peak": V.peak(werp_buf) if werp_buf else None,
         "timed_peaks": [V.peak(smp_series(runs["timed"], t)) for t in (0, 1, 2)] if runs["timed"]["ok"] else None,
         "model_steps_per_block": {k: max((v["model_steps"] for blk in r["smp"] for v in blk.values()), default=0)
                                   for k, r in runs.items() if r["ok"]},
         "instructions_per_block_mixed": round(mx.get("instructions", 0) / max(blocks, 1)),
         "halts": {k: r.get("halt") for k, r in runs.items() if not r["ok"]}}
    def rate_of(run, ref):
        """the rate a render plays its sample at, against the same sample at rate 1 (ref): the r
        whose resampling of ref best matches it, 0.9..1.1 in steps of 1/20000"""
        a, b = smp_series(run, 0), smp_series(ref, 0)
        sa = next((i for i, v in enumerate(a) if v != 0.0), None)     # each from its note's start
        sb = next((i for i, v in enumerate(b) if v != 0.0), None)
        if sa is None or sb is None:
            return None
        n = min(len(a) - sa, len(b) - sb) * 9 // 10
        if n < 128:                             # (8 blocks: about 200 samples from the note)
            return None
        best = (None, float("inf"))
        for k in range(-2000, 2001):
            r = 1.0 + k / 20000.0
            e = 0.0
            for i in range(4, n, 3):
                x = sb + i * r
                m = int(x)
                if m + 1 >= len(b):
                    e = float("inf")
                    break
                d = a[sa + i] - (b[m] + (b[m + 1] - b[m]) * (x - m))
                e += d * d
            if e < best[1]:
                best = (r, e)
        return best[0]
    fine_rates = [(rate_of(runs["kick_half"], runs["kick"]), 2 ** (0.5 / 12)),
                  (rate_of(runs["kick_hair"], runs["kick"]), 2 ** (-3 / 256 / 12))] \
        if runs["kick"]["ok"] and runs["kick_half"]["ok"] and runs["kick_hair"]["ok"] else [(None, 1.0)]
    n["fine_rates"] = [[r, w] for r, w in fine_rates]
    checks = {
        "every run returns every block": ok_runs,
        "the sample machines are entered from PERC's tail, once a block": runs["kick"].get("smp_entries") == blocks,
        "every rendered sample track's buffer and state, every block of every run, are bit-exact to "
        "dnfw.sampler.program run on the DSP's memory at its entry":
            ok_runs and all(v[0] > 0 and v[1] == 0 and v[2] == 0 for v in exact.values()),
        "v0.18: ONESHOT plays KICK from the pool as the DT2's reader does (max error < 2^-13)": kick_err < 2.0 ** -13,
        "TUNE +12 is higher (more zero crossings)": zero_crossings(up) > zero_crossings(kick) > 0,
        "v0.51: TUNE's fraction reaches the rate: +0.50 plays at 2^(0.5/12), -0.01 at 2^(-3/256/12) "
        "(each within 0.1 %; v0.50 played 1 and 2^(-1/12))":
            all(r is not None and abs(r - w) < 0.001 * w for r, w in fine_rates),
        "in the mixed run, GRID's slice and the looping hat sound (peak > 0.05); the reversed "
        "snare, which starts at its quiet end, sounds (> 0.01) and grows":
            bool(n["peaks_mixed"]) and n["peaks_mixed"][1] > 0.05 and n["peaks_mixed"][4] > 0.05
            and n["peaks_mixed"][0] > 0.01 and rev_grows,
        "PERC beside them is bit-exact to its model and sounds":
            mx["ok"] and perc_exact(mx)[0] > 0 and perc_exact(mx)[1:] == (0, 0)
            and V.peak(perc_series(mx, 2)) > 0.05,
        "v0.15: WERP, STRETCH and REPITCH at 140 BPM sound (peak > 0.05), bit-exact (above)":
            runs["timed"]["ok"] and all(V.peak(smp_series(runs["timed"], t)) > 0.05 for t in (0, 1, 2)),
        "v0.18: CFAD is gone (the DT2's ONESHOT has no such control): its record changes nothing; the loop sounds":
            runs["cfad"]["ok"] and runs["nocfad"]["ok"]
            and V.peak(smp_series(runs["cfad"], 0)) > 0.01
            and smp_series(runs["cfad"], 0) == smp_series(runs["nocfad"], 0),
        "v0.19: SLICE plays BEAT's own slices, by SLCE and by the note (peak > 0.05; bit-exact above)":
            all(runs[k]["ok"] and V.peak(smp_series(runs[k], 0)) > 0.05 for k in ("slice", "slice_note")),
        "v0.33: an entry outside the pool (below, above, too long, past its end, an unknown format, no "
        "frames) plays as an empty slot: silent, finite, bit-exact (above)":
            all(runs[k]["ok"] and all(x == 0.0 for x in smp_series(runs[k], 0))
                for k in ("bad_below", "bad_above", "bad_long", "bad_end", "bad_fmt", "bad_zero", "bad_slices")),
        "stereo: a format-2 sample renders L in the voice's block and R in its slot's R block, each bit for bit the int16 mono sample of that channel, and both sound":
            runs["stereo"]["ok"] and runs["stereo_l"]["ok"] and runs["stereo_r"]["ok"]
            and V.peak(smp_series(runs["stereo"], 0)) > 0.05 and V.peak(smp_rseries(runs["stereo"], 0)) > 0.02
            and smp_series(runs["stereo"], 0) == smp_series(runs["stereo_l"], 0)
            and smp_rseries(runs["stereo"], 0) == smp_series(runs["stereo_r"], 0)
            and smp_series(runs["stereo"], 0) != smp_series(runs["stereo_r"], 0),
        "SAMP 0 (OFF), an empty slot and no trigger are silent":
            all(s and all(x == 0.0 for x in s) for s in (off, empty, silent)),
        "ep/va: nine VA voices (type 18: every wave, sub, sync, AM, noise and drive, in pairs and one alone): va.asm's buffers and states are their models', bit for "
        "bit, every block; it sounds, below 4.0, and ONESHOT beside it does too":
            runs["va"]["ok"] and len(runs["va"]["va"]) == blocks
            and all(set(blk) == set(VA_RUN) and not any(v["mismatches"] for v in blk.values()) for blk in runs["va"]["va"])
            and all((0.03 if t != 9 else 1e-5) < v < 4.0 for t, v in runs["va"]["va_loud"].items())
            and V.peak(smp_series(runs["va"], 0)) > 0.05,
        "a second note restarts the sample": bool(rt) and rt[:BLOCK * RETRIG] == one[:BLOCK * RETRIG]
            and rt[BLOCK * RETRIG:] != one[BLOCK * RETRIG:],
        "nothing non-finite or above 4.0 in any sample buffer":
            ok_runs and all(math.isfinite(x) and abs(x) <= 4.0 for r in runs.values() for blk in r["smp"]
                            for v in blk.values() for x in v["out"]),
    }
    return {"ok": all(checks.values()), "checks": checks, "numbers": n, "runs": runs}


# -- step 3c: the sample link and the stock voices (v0.20, docs/sampler.md) ---------------------

def step_link(snap, m2mach, m5, stock, sound, machines, blocks) -> dict:
    """v0.20: the sample link's traffic leaves the stock voices alone. v0.14..v0.19 put
    packets in the frame's words 2650..2681, the DSP's per-track routing: WaveTone and FM
    buzzed after a sample track was used (the owner's report on v0.19). Now everything,
    commands too, comes over the TDM link (slots 8..15). Two runs on our image, track 0 a
    ONESHOT and WaveTone, FM Tone, FM Drum, Swarmer on tracks 1..4, all triggered: one with
    a packet every block (pool words, then MONITOR, VERIFY, ARM, STOP commands, each sent
    as the ColdFire sends them, several blocks running), one with stock's zeros in those
    slots; and the same tracks on the stock image. Tracks 1..15 must be bit-identical in
    all three; the frame's routing words are stock's in every frame (the runner's frame
    builder writes them as stock's does: nothing of ours touches them)."""
    import random
    rnd = random.Random(20)
    n = max(blocks, 16)
    ONE = SM.TYPE_OF["ONESHOT"]
    others = {1: 1, 2: 0, 3: 2, 4: 3}
    base_w = (SM.DATA_OFFSET + 0x30000) // 4
    cmds = {4: (1, SM.CMD_MONITOR, 0, 0, 1000, 0), 8: (2, SM.CMD_VERIFY, base_w, 124 * 3, 0, 0),
            11: (3, SM.CMD_ARM, 1, 0, 32000, (2 << 24) | 2000), 14: (4, SM.CMD_STOP, 1, 0, 0, 0)}

    def traffic(r, b):
        pg = (m2.word(r.state, SM.TDM_PAGE) or 0) & 1
        rx = SM.TDM_RX + (pg << 11) + 32
        live = [c for k, c in cmds.items() if k <= b < k + 3]
        if live:
            u = SL.rx_units(SM.CMD_OFFSET // 4, list(live[0]), b)
        else:
            u = SL.rx_units(base_w + 124 * (b % 3), [rnd.randrange(1 << 32) for _ in range(124)], b)
        for o, w in SL.rx_page(u, high=b % 2 == 0).items():
            m2.poke(r.state, rx + o, w)

    def frames(t0):
        return lambda b: base_frame(sound, machines, t0=t0, others=others, trigger=(b == 1),
                                    trigger_others=True,
                                    overrides=smp_words({SM.SAMP_REC: 1}) if t0 == ONE else None).to_bytes()
    state = {"b": 0}

    def at_dispatch(r):
        traffic(r, state["b"])
        state["b"] += 1
    runs = {"traffic": run_blocks(init_on(snap, m2mach, m5), frames(ONE), n,
                                  extra_hooks={m3.DISPATCH: at_dispatch}),
            "quiet": run_blocks(init_on(snap, m2mach, m5), frames(ONE), n),
            "stock": run_blocks(init_on(snap, m2mach, stock), frames(4), n)}
    ok_runs = all(r["ok"] for r in runs.values())

    def tail(r):
        return [blk[1:] for blk in r["buffer_bits"]]
    sounding = [t for t in (1, 2, 3, 4) if ok_runs and any(any(blk[t]) for blk in runs["stock"]["buffer_bits"])]
    stat = []
    if ok_runs:
        st = runs["traffic"]["state"].state
        for k in range(8):
            w = m2.word(st, SM.REPLY_PAGES[0] + SM.REPLY_TAIL + 4 * k) or 0
            stat += [w & 0xFFFF, w >> 16]
    for r in runs.values():
        r.pop("state", None)
    checks = {
        "the three runs return every block": ok_runs,
        "WaveTone, FM Tone, FM Drum and Swarmer sound in the stock run (tracks 1..4)":
            sorted(sounding) == [1, 2, 3, 4],
        f"with a link packet every block ({n} blocks: pool words and four commands), tracks "
        "1..15 bit-identical to the run without, and to the stock image's":
            ok_runs and tail(runs["traffic"]) == tail(runs["quiet"]) == tail(runs["stock"]),
        "the commands arrived by the TDM link: the status echoes the last (STOP, sequence 4)":
            ok_runs and stat[1] == 4 and stat[15] == (SM.LINK_SEED + sum(stat[:15])) & 0xFFFF,
    }
    return {"ok": all(checks.values()), "checks": checks,
            "numbers": {"status": stat, "sounding": sounding,
                        "halts": {k: r.get("halt") for k, r in runs.items() if not r["ok"]}}}


# -- step 3d: the recorder (docs/sampler.md) ------------------------------------------------------

def step_rec(init, sound, machines, blocks) -> dict:
    """The recorder (v0.15), driven as the ColdFire drives it: commands written into the
    pool's command block (dnfw.sampler.machines.CMD_OFFSET). Run 1: RECORD NOW from IN
    (the engine's input block, poked in at the dispatch, as the per-block driver would
    have converted it) into SAMP 124, STOP, then SAMP 124 plays it back. Run 2: RECORD NOW
    from TRK6, MONO L, into SAMP 125: track 6's panned block (poked into its slot of the
    buffer 0x1c244d fills, its routing half set to 5). Both: the recorded int16 frames
    are the model's, the status in both reply pages checks out, every sample track is
    bit-exact."""
    import math as _m
    n = max(blocks, 12)
    sig = [0.6 * _m.sin(2 * _m.pi * 330 * k / 48000) for k in range(32 * n)]
    ONE = SM.TYPE_OF["ONESHOT"]
    cmd_at = dsp.SMP_POOL_DDR + SM.CMD_OFFSET

    def bits(x):
        return struct.unpack("<I", struct.pack("<f", x))[0]

    def command(r, seq, cmd, src=0, chan=0, dest=0, frames=SM.REC_FRAMES, place=0, thres=0):
        # v0.22: DEST the slot, PLACE where in the recordings' area (512-byte units)
        for k, w in enumerate((seq, cmd, src, chan | place << 8, thres, (SM.REC_FIRST + dest) << 24 | frames)):
            m2.poke(r.state, cmd_at + 4 * k, w)

    def status(st):
        out = []
        for page in SM.REPLY_PAGES:
            h = []
            for k in range(8):
                w = m2.word(st, page + SM.REPLY_TAIL + 4 * k) or 0
                h += [w & 0xFFFF, w >> 16]
            out.append(h)
        return out

    def ok_status(h):
        return h[15] == (SM.LINK_SEED + sum(h[:15])) & 0xFFFF and h[0] & 0xFF00 == SM.STATUS_MAGIC

    def recorded(st, slot):
        ent = dsp.SMP_POOL_DDR + 8 + 16 * (SM.REC_FIRST + slot)
        words = [m2.word(st, ent + 4 * k) or 0 for k in range(4)]
        got = []
        for k in range(words[1] // 2):
            w = m2.word(st, words[0] + 4 * k) or 0
            for h in (w & 0xFFFF, w >> 16):
                got.append((h - 65536 if h >= 32768 else h) / 32768.0)
        return words, got

    play = 4

    # run 1: IN
    def frames_1(b):
        w = smp_words({SM.SAMP_REC: 1}) if b < n else smp_words({SM.SAMP_REC: SM.REC_FIRST + 1})
        return base_frame(sound, machines, t0=ONE, trigger=(b == n), overrides=w).to_bytes()
    state = {"b": 0}

    def at_dispatch_1(r):
        b = state["b"]
        if b == 0:
            command(r, 1, SM.CMD_NOW, src=0, dest=0)
        if b == n:
            command(r, 2, SM.CMD_STOP)
        if b == n + 2:                       # v0.25: PREVIEW frames [11, 101) of it: [10, 101)
            command(r, 3, SM.CMD_PREVIEW, src=SM.REC_FIRST, chan=11, thres=101)
        for k in range(32):
            x = bits(sig[32 * b + k] if b < n else 0.0)
            m2.poke(r.state, SM.IN_BUF + 4 * k, x)
            m2.poke(r.state, SM.IN_BUF + 0x80 + 4 * k, x)
        state["b"] += 1
    rec = run_blocks(init, frames_1, n + play, extra_hooks={m3.DISPATCH: at_dispatch_1})
    ok1 = rec["ok"]
    st = rec["state"].state if ok1 else None
    words, got = recorded(st, 0) if ok1 else ([0] * 4, [])
    want = [max(-32768, min(32767, int(x * 32768.0))) / 32768.0 for x in sig[:words[1]]]
    stat1 = status(st) if ok1 else []
    back = smp_series(rec, 0)[-play * BLOCK:] if ok1 else []
    exact1 = smp_exact(rec) if ok1 else (0, 1, 1)
    C = SL.layout().C
    pv1 = (m2.word(st, C["pva"]), m2.word(st, C["pvn"])) if ok1 else None
    rec.pop("state", None)

    # v0.33: +DRIVE's preview, at an offset into the pool (PREVIEW_AT): 4,800 frames at 64 KB
    # in; then one past the pool's end and too long, held to its last ten seconds' room
    # stereo lane: the room for a stereo one's (twice the bytes) kept below the end; and a stereo one (the last
    # word PV_STEREO): a frame a word
    pv_at = {}
    for name, (off, fr, last) in (("at", (0x10000, 4800, SM.REC_FRAMES)), ("clamped", (0x7FFFFFF0, 0x7FFFFFFF, SM.REC_FRAMES)),
                                  ("stereo", (0x10000, 4800, SP.PV_STEREO))):
        def at_dispatch_p(r, off=off, fr=fr, last=last, seen={"b": 0}):
            if seen["b"] == 1:
                command(r, 9, SM.CMD_PREVIEW, src=SP.PREVIEW_AT, chan=off, thres=fr,
                        dest=0 if last == SM.REC_FRAMES else -SM.REC_FIRST, frames=last)
            seen["b"] += 1

        def frames_p(b):
            return base_frame(sound, machines, t0=ONE, trigger=False, overrides=smp_words({SM.SAMP_REC: 1})).to_bytes()
        rp = run_blocks(init, frames_p, 3, extra_hooks={m3.DISPATCH: at_dispatch_p})
        sp = rp["state"].state if rp["ok"] else None
        pv_at[name] = (m2.word(sp, C["pva"]), m2.word(sp, C["pvn"]), m2.word(sp, C["pvl0"])) if rp["ok"] else None
        rp.pop("state", None)

    # run 2: TRK6, MONO L
    g = SM.TRK_GAIN
    left = [0.3 * _m.sin(2 * _m.pi * 500 * k / 48000) for k in range(32 * n)]
    right = [-0.7] * (32 * n)
    state2 = {"b": 0}

    def at_dispatch_2(r):
        b = state2["b"]
        if b == 0:
            command(r, 7, SM.CMD_NOW, src=2 + 5, chan=1, dest=1, place=0x4000)
        # v0.22: track 6 is bucket 5 whatever the voices' routing says (here every voice
        # in reach plays track 10): the recorder reads the track's bucket, not route[t]'s
        route = SM.TRK_ROUTE + 2 * 4                     # voices 4, 5: halves of one word
        m2.poke(r.state, route, 9 | 9 << 16)
        for k in range(32):
            m2.poke(r.state, SM.TRK_BUF + SM.TRK_STRIDE * 5 + 4 * k, bits(left[32 * b + k] * g))
            m2.poke(r.state, SM.TRK_BUF + SM.TRK_STRIDE * 5 + 0x80 + 4 * k, bits(right[32 * b + k] * g))
        state2["b"] += 1

    def frames_2(b):
        return base_frame(sound, machines, t0=ONE, trigger=False, overrides=smp_words({SM.SAMP_REC: 1})).to_bytes()
    rec2 = run_blocks(init, frames_2, n, extra_hooks={m3.DISPATCH: at_dispatch_2})
    ok2 = rec2["ok"]
    st2 = rec2["state"].state if ok2 else None
    words2, got2 = recorded(st2, 1) if ok2 else ([0] * 4, [])
    want2 = []
    for k in range(words2[1]):
        x = min(0.999969, max(-1.0, (left[k] * g + left[k] * g) * 0.5 * (1.0 / g)))
        want2.append(max(-32768, min(32767, int(x * 32768.0))) / 32768.0)
    stat2 = status(st2) if ok2 else []
    exact2 = smp_exact(rec2) if ok2 else (0, 1, 1)
    rec2.pop("state", None)
    close2 = bool(got2) and max(abs(a - b) for a, b in zip(got2, want2)) <= 2 / 32768

    # run 3, v0.37: MAIN, L+R (the owner: resampling MAIN recorded an empty sample; MIX_BUF is
    # empty while our code runs, so MAIN reads the tap pvmix fills at the master mix call,
    # SM.MAIN_TAP: poked here as pvmix would leave it, and MIX_BUF itself left empty)
    mainL = [0.4 * _m.sin(2 * _m.pi * 220 * k / 48000) for k in range(32 * n)]
    mainR = [0.2] * (32 * n)
    state3 = {"b": 0}

    def at_dispatch_3(r):
        b = state3["b"]
        if b == 0:
            command(r, 11, SM.CMD_NOW, src=1, chan=0, dest=2, place=0x8000)
        for k in range(32):
            m2.poke(r.state, SM.MAIN_TAP + 4 * k, bits(mainL[32 * b + k]))
            m2.poke(r.state, SM.MAIN_TAP + 0x80 + 4 * k, bits(mainR[32 * b + k]))
            m2.poke(r.state, SM.MIX_BUF + 4 * k, 0)
            m2.poke(r.state, SM.MIX_BUF + 0x80 + 4 * k, 0)
        state3["b"] += 1
    rec3 = run_blocks(init, frames_2, n, extra_hooks={m3.DISPATCH: at_dispatch_3})
    ok3 = rec3["ok"]
    st3 = rec3["state"].state if ok3 else None
    words3, got3 = recorded(st3, 2) if ok3 else ([0] * 4, [])
    want3 = [max(-32768, min(32767, int(min(0.999969, max(-1.0, (a + b) * 0.5)) * 32768.0))) / 32768.0
             for a, b in zip(mainL, mainR)][:words3[1]]
    rec3.pop("state", None)
    close3 = bool(got3) and max(abs(a - b) for a, b in zip(got3, want3)) <= 2 / 32768

    # run 4, v0.38: ARM (blskk on v0.37: THRES 0 "catches everything"). IN carries a noise
    # floor at about -50 dB (a hiss with a DC offset: over v0.30's fixed -60 dB floor, as an
    # input with something plugged in can be) for the first `quiet` blocks, then a tone at
    # -14 dB. THRES 0 (the ColdFire's word, 33): armed through the noise, it starts on the
    # tone's first block. A set threshold (THRES 60, the word 16383, the DT2's plain
    # threshold): the same input, a -14 dB tone stays under it, so it waits; then a -4 dB
    # one starts it, on its first block
    quiet = n // 2

    def noise(k):
        return 0.0015 + 0.0012 * (((k * 2654435761) >> 7 & 0xFFFF) / 32768.0 - 1.0)

    def arm_run(thres, tone_at, tone, seq, dest, place, n=n):
        st4 = {"b": 0}
        sig4 = [noise(k) + (tone * _m.sin(2 * _m.pi * 440 * k / 48000) if k >= 32 * tone_at else 0.0)
                for k in range(32 * n)]

        def at_dispatch_4(r):
            b = st4["b"]
            if b == 0:
                command(r, seq, SM.CMD_ARM, src=0, chan=0, dest=dest, place=place, thres=thres)
            for k in range(32):
                x = bits(sig4[32 * b + k])
                m2.poke(r.state, SM.IN_BUF + 4 * k, x)
                m2.poke(r.state, SM.IN_BUF + 0x80 + 4 * k, x)
            st4["b"] += 1
        r4 = run_blocks(init, frames_2, n, extra_hooks={m3.DISPATCH: at_dispatch_4})
        if not r4["ok"]:
            return None
        w4, g4 = recorded(r4["state"].state, dest)
        r4.pop("state", None)
        want4 = [max(-32768, min(32767, int(min(0.999969, max(-1.0, x)) * 32768.0))) / 32768.0
                 for x in sig4[32 * tone_at:]][:w4[1]]
        return w4[1], bool(g4) and g4 == want4
    # (v0.39: THRES 0 learns the floor over its first REC_AUTO_LEARN blocks; the tone after them)
    quiet_a = getattr(SP, "REC_AUTO_LEARN", 0) + 2
    auto = arm_run(33, quiet_a, 0.2, 13, 3, 0xC000, n=quiet_a + 6)
    plain_low = arm_run(16383, quiet, 0.2, 14, 3, 0xC000)
    plain = arm_run(16383, quiet, 0.63, 15, 3, 0xC000)

    # run 5, v0.635 (FLEX out whole, docs/flex-removal.md): v0.44..v0.634 played SAMP 129.. from
    # FLEX's buffer halves, a directory at 0xE10 of the pool's directory page (address, frames,
    # steps). An old project's sample machine may still hold such a SAMP: a ONESHOT on SAMP 129
    # plays nothing now, bit-exact to the model, though a take's plausible entry lies where that
    # directory was (the slot's bound is the pool's)
    old_dir = dsp.SMP_POOL_DDR + 0xE10
    state5 = {"b": 0}

    def at_dispatch_5(r):
        if state5["b"] == 0:
            for half in range(16):
                m2.poke(r.state, old_dir + 12 * half, dsp.SMP_POOL_DDR + SM.REC_OFFSET)
                m2.poke(r.state, old_dir + 12 * half + 4, 32 * n)
                m2.poke(r.state, old_dir + 12 * half + 8, 4)
        state5["b"] += 1

    def frames_5(b):
        f = base_frame(sound, machines, t0=ONE, trigger=(b == 0), overrides=smp_words({SM.SAMP_REC: 129}))
        f.put(SP.TEMPO_OFFSET, 120 * 120)
        return f.to_bytes()
    rec5 = run_blocks(init, frames_5, play, extra_hooks={m3.DISPATCH: at_dispatch_5})
    ok5 = rec5["ok"]
    back5 = smp_series(rec5, 0) if ok5 else []
    exact5 = smp_exact(rec5) if ok5 else (0, 1, 1)
    rec5.pop("state", None)

    # v0.22: the RAM check (CMD_PROBE) on the image's own code. Block 0 takes the command
    # and fills the low area's first 256 words; then the last chunk of phase 3 and of
    # phase 4 are set up (both areas' last 256 words as the fills would leave them; the
    # phases between are the same loop) and each runs in a block: the verdict is 1, and
    # 2 when one word of the high area is wrong
    pn = SM.PROBE_BYTES // 4
    lo, hi = dsp.SMP_POOL_DDR + SM.PROBE_LO, dsp.SMP_POOL_DDR + SM.PROBE_HI
    C = SMP_L.C

    def probe_run(bad):
        seen = {}

        def at_dispatch_p(r):
            b = seen.setdefault("b", 0)
            seen["b"] = b + 1
            if b == 0:
                command(r, 9, SM.CMD_PROBE)
            elif b == 1:
                seen["first"] = [m2.word(r.state, lo + 4 * k) for k in range(258)]
                seen["after0"] = (m2.word(r.state, C["pph"]), m2.word(r.state, C["pix"]))
                m2.poke(r.state, C["pph"], 3)
                m2.poke(r.state, C["pix"], pn - SM.PROBE_STEP)
                for k in range(pn - SM.PROBE_STEP, pn):
                    m2.poke(r.state, lo + 4 * k, SM.PROBE_PAT[0] + k)
            elif b == 2:
                seen["after1"] = (m2.word(r.state, C["pph"]), m2.word(r.state, C["pix"]))
                m2.poke(r.state, C["pix"], pn - SM.PROBE_STEP)
                for k in range(pn - SM.PROBE_STEP, pn):
                    m2.poke(r.state, hi + 4 * k, SM.PROBE_PAT[1] + k + (1 if bad and k == pn - 7 else 0))

        def frames_p(b):
            return base_frame(sound, machines, t0=ONE, trigger=False, overrides=smp_words({SM.SAMP_REC: 1})).to_bytes()
        rp = run_blocks(init, frames_p, 4, extra_hooks={m3.DISPATCH: at_dispatch_p})
        stp = status(rp["state"].state) if rp["ok"] else []
        pph = m2.word(rp["state"].state, C["pph"]) if rp["ok"] else None
        rp.pop("state", None)
        return rp["ok"], seen, stp, pph
    okp, seenp, statp, pphp = probe_run(False)
    okq, _seenq, statq, _ = probe_run(True)
    first_ok = okp and seenp.get("first", [None])[:256] == [SM.PROBE_PAT[0] + k for k in range(256)] \
        and all(not x for x in seenp["first"][256:]) and seenp.get("after0") == (1, SM.PROBE_STEP)
    checks = {
        "both runs return every block": ok1 and ok2,
        f"RECORD NOW records every block from the command ({n * 32} frames into slot 124's "
        "entry, int16 at 8 MB into the pool)": ok1 and words[1] == 32 * n
            and words[0] == dsp.SMP_POOL_DDR + SM.REC_OFFSET and words[3] == SM.FMT_I16,
        "the recorded frames are the input's, as the model converts them": ok1 and got == want,
        "STOP keeps the slot; the status says done (3), and (v0.25) a preview playing (+16), in both reply "
        "pages, checked":
            ok1 and all(ok_status(h) and h[0] == SM.STATUS_MAGIC | 3 | 16 and h[2] == (32 * n) >> 6 for h in stat1),
        "v0.25: PREVIEW of frames [11, 101): from frame 10 (on a word), 45 words, for pvmix":
            ok1 and pv1 == (words[0] + 20, 45),
        "v0.33: PREVIEW at an offset (+DRIVE's): 4,800 frames at 64 KB in, 2,400 words; past the "
        "pool's end and too long: held below the end by a stereo one's room (stereo lane: twice ten seconds' "
        "mono), ten seconds; marked stereo (PV_STEREO), 4,800 words":
            pv_at.get("at") == (dsp.SMP_POOL_DDR + 0x10000, 2400, dsp.SMP_POOL_DDR + 0x10000)
            and pv_at.get("clamped") == (dsp.SMP_POOL_DDR + SM.POOL_BYTES - 2 * SP.PREVIEW_BYTES,
                                         SP.PREVIEW_BYTES // 4, dsp.SMP_POOL_DDR + SM.POOL_BYTES - 2 * SP.PREVIEW_BYTES)
            and pv_at.get("stereo") == (dsp.SMP_POOL_DDR + 0x10000, 4800, dsp.SMP_POOL_DDR + 0x10000),
        "SAMP 124 plays the recording back": ok1 and len(back) == play * BLOCK and V.peak(back) > 0.3,
        "TRK6, MONO L: track 6's bucket's left (the voices' routing elsewhere), back to its level, "
        "into SAMP 125 at 8 MB into the recordings' area (within 2 LSB)":
            ok2 and words2[1] == 32 * n and close2 and words2[0] == dsp.SMP_POOL_DDR + SM.REC_OFFSET + 0x4000 * 512,
        "v0.37: MAIN, L+R: the main mix as the master mix call takes it (the tap), into SAMP 126, "
        "not silence (within 2 LSB)":
            ok3 and words3[1] == 32 * n and close3 and max(abs(x) for x in got3) > 0.2,
        "the status while recording: state 2, the command's sequence, frames / 64, the peak":
            ok2 and all(ok_status(h) and h[0] == SM.STATUS_MAGIC | 2 and h[1] == 7 and h[2] == (32 * n) >> 6
                        and abs(h[3] / 32767 - max(abs(x) for x in left[-32:])) < 0.01 for h in stat2),
        "v0.38: ARM at THRES 0 waits through a -50 dB noise floor (over v0.30's -60 dB) and "
        "starts on the tone's first block, its frames the input's":
            auto is not None and auto[0] == 32 * 6 and auto[1],
        "v0.38: ARM at a set threshold (THRES 60) stays armed under it (a -14 dB tone), and "
        "starts on the first block that exceeds it (-4 dB)":
            plain_low is not None and plain_low[0] == 0
            and plain is not None and plain[0] == 32 * (n - quiet) and plain[1],
        "every sample track bit-exact to the model, every block of both runs":
            ok1 and ok2 and exact1[1] == exact1[2] == exact2[1] == exact2[2] == 0,
        "v0.635: a ONESHOT on SAMP 129 (FLEX's old buffer code, past the pool's slots) plays "
        "nothing, bit-exact, a plausible take's entry where FLEX's buffer directory was":
            ok5 and len(back5) == play * BLOCK and V.peak(back5) == 0.0 and exact5[1] == exact5[2] == 0,
        "v0.22: the RAM check takes its command and fills 256 words a block of the low area, "
        "no more": first_ok,
        "v0.22: the RAM check's last chunks: phase 3 on to 4, then the verdict 1 (status half 4, "
        "both pages), the check idle again; one wrong word: 2":
            okp and okq and seenp.get("after1") == (4, 0) and pphp == 0
            and all(ok_status(h) and h[4] == 1 for h in statp) and all(ok_status(h) and h[4] == 2 for h in statq),
    }
    return {"ok": all(checks.values()), "checks": checks,
            "numbers": {"entry": [hex(w) for w in words], "entry2": [hex(w) for w in words2],
                        "status1": stat1, "status2": stat2, "exact": (exact1, exact2, exact5),
                        "back5": V.peak(back5) if back5 else None,
                        "probe": (seenp.get("after0"), seenp.get("after1"), [h[4] for h in statp],
                                  [h[4] for h in statq], pphp),
                        "halt": (rec.get("halt"), rec2.get("halt"))}}


# (v0.50..v0.634: step 3f, flexlevel, a FLEX take's level: gone with FLEX, docs/flex-removal.md)

# -- step 3e: the fast link (v0.16, docs/sampler.md) -------------------------------------------------

def step_pvmix(snap, m2mach, m5: Image, stock: Image) -> dict:
    """v0.25: the driver's call of 0x1c9d3f, run from its site (sw 0x1c9fd2) until it is
    back in the driver after the call (sw 0x1c9fdb), on the stock image and on the build: with no preview the two are identical in
    every register and every word written; with one, the build is exactly stock run on the
    block the model mixes (dnfw.sampler.program.pvmix: each of the 32 frames added on L
    and R), every register and every word, but the preview's own words; it ends after the
    words it has."""
    from itertools import product
    from sharc_core.values import PartialConst

    L = SL.layout()
    C = L.C
    REC_AT = dsp.SMP_POOL_DDR + SM.REC_OFFSET + 0x4000
    pairs = [((k * 1237) & 0xFFFF) | (((k * 7919 + 3) & 0xFFFF) << 16) for k in range(40)]
    regs = {f"R{k}": 0x01010101 * (k + 1) for k in range(16)}
    regs.update({"I1": 0x2DF000, "R2": 0x00C0FFEE})

    mix_in = [struct.unpack("<I", struct.pack("<f", 0.01 * k - 0.3))[0] for k in range(64)]

    # v0.59 MON: the input block, and (mon, rsrc, rst) as the recorder leaves them
    in_blk = [struct.unpack("<I", struct.pack("<f", 0.003 * k - 0.07))[0] for k in range(64)]

    def poke_mon(put, mon):
        if mon is None:
            return
        on, src, st = mon
        put(SM.REC_MON, on)
        put(C["rsrc"], src)
        put(C["rst"], st)
        for k in range(64):
            put(SM.IN_BUF + 4 * k, in_blk[k])

    # The snapshot may know individual status bits. The core's register-to-data
    # move represents a partial ASTATX as an unknown word and cannot store its
    # known bits in DM. Exercise both extreme concrete completions of precisely
    # those unknown bits. Keep every known bit and compare whole register files.
    bases = {image: init_on(snap, m2mach, image) for image in (stock, m5)}
    astatx = fx.UREG_CODES["ASTATX"]
    incoming = bases[stock].state.uregs[astatx]
    if bases[m5].state.uregs[astatx] != incoming:
        raise ValueError("stock and preview must begin at the same snapshot ASTATX")
    if isinstance(incoming, fx.Const):
        mask, bits = 0xffffffff, incoming.value
    elif isinstance(incoming, PartialConst):
        mask, bits = incoming.mask, incoming.bits & incoming.mask
    else:
        raise ValueError(f"unrecognized snapshot ASTATX {incoming!r}")
    completions = (("clear", bits), ("set", bits | (0xffffffff ^ mask)))

    # These private SHARC byte addresses follow the existing preview layout. Each
    # must contain its named live register. The adjacent successor word is outside it.
    saved_state = (("pvsm", "MODE1", 0x2e0094), ("pvsk", "STKYX", 0x2e0098),
                   ("pvsl", "L1", 0x2e009c), ("pvsa", "ASTATX", 0x2df788))
    def run(image, words_left, astat, mix0=mix_in, loop=False, mon=None, st=False):
        r = bases[image].fresh_call(dsp.PVMIX_SITE_SW, regs={**regs, "ASTATX": astat})
        poke_mon(lambda a, v: m2.poke(r.state, a, v), mon)
        if st and "pvw" in C:                   # stereo: a stereo slot's preview (a frame a word)
            m2.poke(r.state, C["pvw"], 32)
        for k in range(64):
            m2.poke(r.state, SM.MIX_BUF + 4 * k, mix0[k])
        for k, w in enumerate(pairs):
            m2.poke(r.state, REC_AT + 4 * k, w)
        m2.poke(r.state, C["pva"], REC_AT)
        m2.poke(r.state, C["pvn"], words_left)
        if loop:                                # v0.30: a looping preview (the slice editor's D)
            m2.poke(r.state, C["pvl0"], REC_AT)
            m2.poke(r.state, C["pvln"], words_left | SP.PV_LOOP)
        entry_words = {}
        for label, register, address in saved_state:
            value = r.state.uregs[fx.UREG_CODES[register]]
            if not isinstance(value, fx.Const):
                raise ValueError(f"preview entry {register} is not concrete: {value!r}")
            entry_words[label] = value.value
            m2.poke(r.state, address, value.value ^ 0xffffffff)
        m2.poke(r.state, 0x2e00a0, 0x74617073)  # the first word after the reserved spill
        # the call made, back in the driver. The emulator notes a CJUMP's return as the
        # instruction after its delay slots and checks the callee's return against it; the
        # callee returns through the C stack's word (the second push: 0x1c9fda, + 1), which
        # is stock's in both. From wr_pvmix the note is our tail's address, so at the call's
        # target it is set to the one stock's call notes, and the return itself is checked.
        how = fx.run(r, 200000, fx.Fixups(), stop_at=[0x1C9D3F])
        if how[0] == "stop":
            if r.state.call_stack and r.state.call_stack[-1] == dsp.PVMIX_SW + (len(dsp.pvmix_object()) - 6) // 2:
                r.state.call_stack[-1] = 0x1C9FDB
            how = fx.run(r, 200000, fx.Fixups(), stop_at=[0x1C9FDB])
        return r, how, entry_words

    def mix(r):
        return [m2.word(r.state, SM.MIX_BUF + 4 * k) or 0 for k in range(64)]

    def model(words_left, mix0, loop=False, mon=None, st=False):
        from dnfw.perc.dsl import Mem
        mem = Mem(lambda a: 0)
        poke_mon(mem.put, mon)
        if st and "pvw" in C:
            mem.put(C["pvw"], 32)
        for k in range(64):
            mem.put(SM.MIX_BUF + 4 * k, mix0[k])
        for k, w in enumerate(pairs):
            mem.put(REC_AT + 4 * k, w)
        mem.put(C["pva"], REC_AT)
        mem.put(C["pvn"], words_left)
        if loop:
            mem.put(C["pvl0"], REC_AT)
            mem.put(C["pvln"], words_left | SP.PV_LOOP)
        SP.pvmix_run(L, mem)
        return [mem.get(SM.MIX_BUF + 4 * k) for k in range(64)], mem.get(C["pva"]), mem.get(C["pvn"])

    own = {C[w] for w in ("pva", "pvn", "pvk", "pvs0", "pvs1", "pvs2", "pvs3", "pvs12", "pvs13", "pvsi", "pvsa",
                          "pvl0", "pvln", *(("pvw",) if "pvw" in C else ()))}
    own.update(address for _, _, address in saved_state)
    own |= {SM.MAIN_TAP + 4 * k for k in range(64)}     # v0.37: the MAIN tap is the preview's too
    out, checks = {}, {}
    # v0.59 MON: on, IN, armed (1) / recording (2): the input added; off, MAIN (1), a track (2),
    # idle (0) or done (3): nothing (each its own case, so a MON that ignored any of them fails)
    MON_CASES = (("mon armed", 0, False, (1, 0, 1)), ("mon recording", 5, False, (1, 0, 2)),
                 ("mon off", 0, False, (0, 0, 2)), ("mon MAIN", 0, False, (1, 1, 2)),
                 ("mon TRK1", 0, False, (1, 2, 2)), ("mon idle", 0, False, (1, 0, 0)),
                 ("mon done", 0, False, (1, 0, 3)))
    from dnfw.perc.dsl import f32
    added = [struct.unpack("<I", struct.pack("<f", f32(struct.unpack("<f", struct.pack("<I", a))[0]
                                                            + struct.unpack("<f", struct.pack("<I", b))[0])))[0]
             for a, b in zip(mix_in, in_blk)]
    ST_CASES = (("stereo full", 40, False), ("stereo tail", 5, False), ("stereo loop", 5, True)) if "pvw" in C else ()
    cases = (("none", 0, False), ("full", 40, False), ("tail", 5, False), ("loop", 5, True),
             *MON_CASES, *ST_CASES)
    for case, (completion, astat) in product(cases, completions):
        base_name, left, loop, *mon = case
        name = base_name if completion == "clear" else f"{base_name} / ASTATX unknown bits set"
        mon = mon[0] if mon else None
        st = name.startswith("stereo")
        want, pva, pvn = model(left, mix_in, loop, mon, st)
        if st:                                  # a stereo slot's frame k: its low half to L[k], its high half to R[k]
            def s16(x):
                return x - 0x10000 if x & 0x8000 else x
            exp = list(mix_in)
            for k in range(min(left, 32)):
                for side, half in ((0, pairs[k] & 0xFFFF), (32, pairs[k] >> 16)):
                    a = struct.unpack("<f", struct.pack("<I", mix_in[side + k]))[0]
                    exp[side + k] = struct.unpack("<I", struct.pack("<f", f32(a + f32(s16(half) / 262144.0))))[0]   # ep/rec: an eighth
            checks[f"{name}: the model's mix is each frame's L on the L side and R on the R side, an eighth level"] = want == exp
        if mon is not None and left == 0:
            hears = mon[0] == 1 and mon[1] == 0 and mon[2] in (1, 2)
            checks[f"{name}: the model's mix {'is the mix + the input' if hears else 'untouched'}"] = (
                want == (added if hears else mix_in))
        rs, hs, stock_entry = run(stock, 0, astat, want, mon=mon)   # stock, given the mix the preview makes (v0.59: MON's words too)
        rm, hm, candidate_entry = run(m5, left, astat, loop=loop, mon=mon, st=st)
        ok = hs[0] == "stop" and hm[0] == "stop"
        same_regs = ok and rm.state.uregs == rs.state.uregs
        diff = sorted(a for a in set(rm.state.overlay) | set(rs.state.overlay)
                      if rm.state.overlay.get(a) != rs.state.overlay.get(a))
        mixr = range(SM.MIX_BUF, SM.MIX_BUF + 256)
        # the overlay holds load (byte) addresses: DM + 0x28000000
        stray = [a for a in diff if not any(o <= a - dsp.LOAD_ALIAS < o + 4 or o <= a < o + 4 for o in own)]
        got = mix(rm)
        checks[f"{name}: both make the call and come back after it"] = ok
        checks[f"{name}: every register as stock's"] = same_regs
        checks[f"FR-02 {name}: preview saves the exact entry registers in its reserved words"] = (
            ok and stock_entry == candidate_entry and all(
                C.get(label) == address and m2.word(rm.state, address) == stock_entry[label]
                and m2.word(rs.state, address) == stock_entry[label] ^ 0xffffffff
                for label, _, address in saved_state))
        checks[f"FR-02 {name}: first word beyond preview scratch is preserved"] = (
            ok and m2.word(rm.state, 0x2e00a0) == m2.word(rs.state, 0x2e00a0) == 0x74617073)
        checks[f"{name}: every word written as stock's (given the mixed block), but the preview's own"] = ok and not stray
        checks[f"{name}: the mix as the model's ({min(left, 32 if st else 16)} words added)"] = ok and got == want
        tap = [m2.word(rm.state, SM.MAIN_TAP + 4 * k) or 0 for k in range(64)]
        checks[f"{name}: v0.37: the MAIN tap holds the mix as it came, before the preview"] = ok and tap == mix_in
        if left == 0 and mon is None:
            checks["none: the mix untouched"] = ok and got == mix_in
        if loop:                                # v0.30: at its end it starts again
            checks["loop: at its end the preview starts again (pva back at its start, pvn its length)"] = (
                (pva, pvn) == (REC_AT, left))
        checks[f"{name}: pva, pvn moved on as the model's"] = ok and (
            m2.word(rm.state, C["pva"]), m2.word(rm.state, C["pvn"])) == (pva, pvn)
        rd = {k: (rs.state.uregs.get(k), rm.state.uregs.get(k)) for k in set(rs.state.uregs) | set(rm.state.uregs)
              if rs.state.uregs.get(k) != rm.state.uregs.get(k)}
        out[name] = {"snapshot_astatx_known_mask": hex(mask), "entry_astatx": hex(astat), "how": [str(x) for x in hm], "stray": [hex(a) for a in stray[:8]],
                     "regs_differing": {str(k): [str(a), str(b)] for k, (a, b) in list(rd.items())[:12]}}
        if ok and base_name == "none":
            # Both cores stopped at the real return from filling the SPORT page.
            # Run stock's cleanup and the new clock probe to the same next PC.
            # Set the real EMUCLK register, since this runner's clock stands still.
            from dnfw.perc import guard as G
            start, end = 0xFFFF0000, 0x000A0000
            m2.poke(rm.state, G.MARK0, start)
            for r in (rm, rs):
                r.state.uregs[fx.UREG_CODES["EMUCLK"]] = fx.Const(end)
            stock_done = fx.run(rs, 32, fx.Fixups(), stop_at=[dsp.OUTPUT_SITE_SW + 3])
            mod_done = fx.run(rm, 32, fx.Fixups(), stop_at=[dsp.OUTPUT_SITE_SW + 3])
            label = "BUG-04 completed SPORT write: matched clock pair across counter wrap, stock registers"
            if completion == "set":
                label += " / ASTATX unknown bits set"
            checks[label] = (
                stock_done[0] == mod_done[0] == "stop" and rm.state.uregs == rs.state.uregs and
                m2.word(rm.state, G.OUTPUT_START) == start and m2.word(rm.state, G.OUTPUT_END) == end)
        if os.environ.get("PVMIX_DEBUG"):
            print(name, out[name])
    from sharc_preview_status import check_preview_status
    boundary = check_preview_status(stock.memory, m5.memory)
    out["fr02_preview_status_before_sport"] = boundary["cases"]
    for name, row in boundary["cases"].items():
        checks[f"FR-02 preview status before SPORT {name}"] = row["ok"]
    return {"ok": all(checks.values()), "checks": checks, "numbers": out}


def step_mainrec(init, sound, machines, blocks) -> dict:
    """v0.38 (the testers: "the recorder with SRC MAIN gets no signal", "FUNC + YES in TRIM
    never plays", "what I record does not play"): the recorder, MAIN, its TRIM preview and
    its playback in the order the instrument runs them, block after block: the per-block
    routine (sw 0x1c2712: the voices, our code with the recorder, the stock's master mix),
    then the driver's master-mix call from its site (sw 0x1c9fd2: wr_pvmix, then the stock's
    0x1c9d3f into the SPORT page), the state carried from each to the next. The runner does
    not model the stock's FX and master path (docs/waverider-dsp-silence.md: its master goes
    NaN), so the master mix is poked into MIX_BUF where the stock leaves it whole (after sw
    0x1c1f1e returns, sw 0x1c3064): a known stereo signal, as a pattern's mix. RECORD NOW,
    MAIN L+R, into a regular slot (SAMP 6, as rec.c's first empty slot), STOP; then the
    TRIM preview (CMD_PREVIEW slot, first, end, as rec.c's preview(1)); then the slot on a
    ONESHOT track once the count covers it (link.c's K_HEAD). Checks: the recording is the
    mix (one block late: the tap is the last block's) within 2 LSB and not silence; the
    SPORT page carries the mix plus the preview at a quarter level (v0.47: 6 dB under v0.40..v0.46's half) while it plays; the slot
    plays back."""
    import math as _m
    n = 10
    ONE = SM.TYPE_OF["ONESHOT"]
    slot = 5
    cmd_at = dsp.SMP_POOL_DDR + SM.CMD_OFFSET
    mixL = [0.4 * _m.sin(2 * _m.pi * 220 * k / 48000) for k in range(32 * (n + 8))]
    mixR = [0.3 * _m.cos(2 * _m.pi * 330 * k / 48000) for k in range(32 * (n + 8))]

    def bits(x):
        return struct.unpack("<I", struct.pack("<f", x))[0]

    def command(r, seq, cmd, src=0, chan=0, thres=0, last=0):
        for k, w in enumerate((seq, cmd, src, chan, thres, last)):
            m2.poke(r.state, cmd_at + 4 * k, w)
    cur = {"b": 0}

    def at_dispatch(r):
        b = cur["b"]
        if b == 0:                               # NOW, MAIN (1), L+R, into SAMP 6 at 0x8000 x 512
            command(r, 21, SM.CMD_NOW, src=1, chan=0 | 0x8000 << 8, last=slot << 24 | SM.REC_FRAMES)
        if b == n:
            command(r, 22, SM.CMD_STOP)
        if b == n + 1:                           # TRIM's FUNC + YES: the slot, START 0, END its frames
            command(r, 23, SM.CMD_PREVIEW, src=slot, chan=0, thres=32 * n)
        if b == n + 4:                           # the ColdFire's K_HEAD: the count covers the slot
            m2.poke(r.state, dsp.SMP_POOL_DDR + 4, max(slot + 1, m2.word(r.state, dsp.SMP_POOL_DDR + 4) or 0))

    def at_master(r):                            # the stock's master mix, whole: our known one
        b = cur["b"]
        for k in range(32):
            m2.poke(r.state, SM.MIX_BUF + 4 * k, bits(mixL[32 * b + k]))
            m2.poke(r.state, SM.MIX_BUF + 0x80 + 4 * k, bits(mixR[32 * b + k]))

    def frame(b):
        if b < n + 4:
            return base_frame(sound, machines, t0=0, trigger=b == 1).to_bytes()
        return base_frame(sound, machines, t0=ONE, trigger=b == n + 5,
                          overrides=smp_words({SM.SAMP_REC: slot + 1})).to_bytes()
    state, taps, dac, played, halt = init, [], [], [], None
    page_l = 0x2C0478
    for b in range(n + 8):
        cur["b"] = b
        rr = run_blocks(state, lambda _b, b=b: frame(b), 1,
                        extra_hooks={m3.DISPATCH: at_dispatch, 0x1C3064: at_master})
        if not rr["ok"]:
            halt = rr.get("halt")
            break
        if b >= n + 5:
            played += smp_series(rr, 0)
        st0 = rr["state"]
        idx = m2.word(st0.state, 0x268A38) or 0
        r = st0.fresh_call(dsp.PVMIX_SITE_SW, regs={"R4": page_l + (idx << 8), "R13": 4})
        how = fx.run(r, 400000, fx.Fixups(), stop_at=[0x1C9D3F])
        if how[0] == "stop":
            if r.state.call_stack and r.state.call_stack[-1] == dsp.PVMIX_SW + (len(dsp.pvmix_object()) - 6) // 2:
                r.state.call_stack[-1] = 0x1C9FDB
            how = fx.run(r, 400000, fx.Fixups(), stop_at=[0x1C9FDB])
        if how[0] != "stop":
            halt = f"the master-mix call: {how[0]} at block {b}"
            break
        taps.append([V.bits_f32(m2.word(r.state, SM.MAIN_TAP + 4 * k) or 0) for k in range(64)])
        base = page_l + (idx << 8)
        dac.append([((m2.word(r.state, base + 8 * k + 4 * c) or 0) ^ 0x80000000) - 0x80000000
                    for k in range(32) for c in (0, 1)])
        state = r
    ok = halt is None
    words, got = [0] * 4, []
    if ok:
        ent = dsp.SMP_POOL_DDR + 8 + 16 * slot
        words = [m2.word(state.state, ent + 4 * k) or 0 for k in range(4)]
        for k in range(words[1] // 2):
            w = m2.word(state.state, words[0] + 4 * k) or 0
            for h in (w & 0xFFFF, w >> 16):
                got.append((h - 65536 if h >= 32768 else h) / 32768.0)
    q = lambda x: max(-32768, min(32767, int(min(0.999969, max(-1.0, x)) * 32768.0))) / 32768.0   # noqa: E731
    # the tap the recorder reads in block b is block b - 1's mix: block 0 records the tap as
    # the snapshot left it, then the mix of blocks 0 .. n - 2
    want = [q((mixL[k] + mixR[k]) * 0.5) for k in range(32 * (n - 1))]
    close = ok and len(got) >= 32 * n and max(abs(a - b) for a, b in zip(got[32:32 * n], want)) <= 2 / 32768
    # the preview: frames [0, 32 n) at a quarter level (v0.47), 32 a block from block n + 1's master mix
    pv_ok = False
    if ok and len(dac) > n + 2:
        diffs = []
        for j, b in enumerate((n + 1, n + 2)):
            for k in range(32):
                f = 32 * j + k
                for c, mx in ((0, mixL), (1, mixR)):
                    heard = dac[b][2 * k + c] / 2147483648.0
                    diffs.append(abs(heard - mx[32 * b + k] - got[f] * 0.25))
        pv_ok = max(diffs) < 1e-4 and max(abs(x) for x in got[:64]) > 0.05
    f32 = lambda x: V.bits_f32(bits(x))         # noqa: E731  (as the DSP holds it)
    tap_ok = ok and all(all(t[k] == f32(mixL[32 * b + k]) and t[32 + k] == f32(mixR[32 * b + k])
                            for k in range(32)) for b, t in enumerate(taps))
    back = max((abs(x) for x in played), default=0.0)
    checks = {
        "every block ran, through the per-block routine and the driver's master-mix call": ok,
        "the MAIN tap is each block's whole master mix, as the master-mix call takes it": tap_ok,
        "MAIN, L+R, into SAMP 6 (a regular slot): its entry, 32 n frames, int16 in the recordings' area":
            ok and words[0] == dsp.SMP_POOL_DDR + SM.REC_OFFSET + 0x8000 * 512 and words[1] == 32 * n
            and words[3] & 0xFF == SM.FMT_I16,
        "the recording is the mix, one block late, within 2 LSB, and not silence":
            bool(close) and max(abs(x) for x in got[32:32 * n]) > 0.2,
        "TRIM's preview (FUNC + YES): the SPORT page carries the mix plus the recording at a quarter level (v0.47)": pv_ok,
        "the slot plays on a ONESHOT track once the count covers it": back > 0.05,
    }
    return {"ok": all(checks.values()), "checks": checks,
            "numbers": {"halt": halt, "entry": [hex(w) for w in words], "back_peak": round(back, 4),
                        "blocks": len(taps)}}


def step_recwhole(init, sound, machines, blocks, n=None) -> dict:
    """v0.39 (paQ and the owner on v0.38: "it only records one step and leaves the rest
    blank", MAIN or a track, the stored take the length asked for, its sound only in its
    first fraction; and "THRES 0 still triggers"). Every recording the runner made before
    ran 10..12 blocks with nothing else on the link and checked that it played: none ran
    while the ColdFire's loader worked. v0.38's count fix makes the loader work at every
    take's start (smp_count_cover: K_HEAD, 8 bytes, then checked by CMD_VERIFY), and the
    DSP took ANY new command's words 2..4 as the recorder's source, channel and threshold:
    VERIFY's (offset 0, 2 words, 0) made it IN, R, threshold 0 for the rest of the take, and
    an armed take started on the input's own hiss.

    Here each take runs as the instrument makes it, with the ColdFire's traffic as v0.38
    sends it (RECWHOLE_TRAFFIC=0: none, as before v0.38): the record command, K_HEAD's count
    and its VERIFY, a 64 KB chunk's VERIFY (LOAD TO PROJECT), a +DRIVE preview held and let
    go, a SCAN, then STOP and the save's SEND. The inputs are a real unit's: IN carries an
    input's hiss, DC offset and 50 Hz hum throughout (-45 dB, nothing played into it); MAIN idles on a
    reverb/delay tail with dither before the take's sound; every source has its own signal,
    so a take that changes source is caught wherever it does. Checks, per take, over its
    whole length: the entry's frame count is the take's, every frame its source's within
    2 LSB; an ARM starts on the sound's first block, not on the hiss or the tail. Takes of
    64 blocks here (the emulated SHARC's cost: about 10 s a block, the step an hour); the same takes 2 s long,
    and a second of hum or of a tail at THRES 0, run on the model (test_sampler.py, v039_*),
    which the runner holds this code to. On v0.38's code every take here keeps 96 frames of
    its source, then IN's right channel."""
    import math as _m
    n = n or int(os.environ.get("RECWHOLE_BLOCKS", "64"))
    traffic = os.environ.get("RECWHOLE_TRAFFIC", "1") != "0"
    quiet = 52                                       # ARM: blocks of idle input before the sound (v0.39's
                                                     # THRES 0 learns its floor over the first 48)
    cmd_at = dsp.SMP_POOL_DDR + SM.CMD_OFFSET
    ONE = SM.TYPE_OF["ONESHOT"]
    g = SM.TRK_GAIN
    main_tap = getattr(SM, "MAIN_TAP", SM.MIX_BUF)

    def bits(x):
        return struct.unpack("<I", struct.pack("<f", x))[0]

    def q(x):
        return max(-32768, min(32767, int(min(0.999969, max(-1.0, x)) * 32768.0))) / 32768.0

    def hiss(k, ch):                                 # an input's noise, DC and 50 Hz hum: about -45 dB
        return (0.0015 + 0.0012 * ((((k + 977 * ch) * 2654435761) >> 7 & 0xFFFF) / 32768.0 - 1.0)
                + 0.004 * _m.sin(2 * _m.pi * 50 * k / 48000))

    def tail(k, ch):                                 # MAIN idle: a reverb tail, dither (-50 dB)
        return (0.002 * _m.exp(-k / 20000.0) * _m.sin(2 * _m.pi * (90 + 7 * ch) * k / 48000)
                + 0.0004 * ((((k + 31 * ch) * 40503) >> 3 & 0xFF) / 128.0 - 1.0))

    def source(sid, k, ch, armed_take):
        """source SID's input, frame K, channel CH (as the DSP holds it, a track x TRK_GAIN
        undone). An armed take's sources are idle until block QUIET"""
        on = 1.0 if not armed_take or k >= 32 * quiet else 0.0
        z = 2 * _m.pi * (k - 32 * quiet) / 48000       # (the sound at its crest on its first frame)
        if sid == 0:
            return hiss(k, ch) + on * 0.45 * _m.cos((700 if ch == 0 else 1100) * z)
        if sid == 1:
            return tail(k, ch) + on * 0.6 * _m.cos((220 if ch == 0 else 330) * z)
        t = sid - 2
        return on * (0.62 + 0.01 * t) * _m.cos((150 + 40 * t) * z + (-0.5 if ch == 0 else 0.5))

    def frames_b(b):
        return base_frame(sound, machines, t0=ONE, trigger=False, overrides=smp_words({SM.SAMP_REC: 1})).to_bytes()

    def take(cmd, src, chan, thres, slot, place, armed_take):
        cur = {"b": 0, "seq": 40}

        def command(r, c, w2=0, w3=0, w4=0, w5=0):
            cur["seq"] += 1
            for k, w in enumerate((cur["seq"], c, w2, w3, w4, w5)):
                m2.poke(r.state, cmd_at + 4 * k, w)

        def at_dispatch(r):
            b = cur["b"]
            if b == 0:
                command(r, cmd, src, chan | place << 8, thres, slot << 24 | SM.REC_FRAMES)
            if traffic:
                if b == 2:                           # K_HEAD: the magic and the count, then its VERIFY
                    m2.poke(r.state, dsp.SMP_POOL_DDR + 4,
                            max(slot + 1, m2.word(r.state, dsp.SMP_POOL_DDR + 4) or 0))
                if b == 3:
                    command(r, SM.CMD_VERIFY, 0, 2)
                if b == n // 3:                      # LOAD TO PROJECT's chunk, checked
                    command(r, SM.CMD_VERIFY, SM.DATA_OFFSET // 4, 0x4000)
                if b == n // 2:                      # a +DRIVE preview held, and let go
                    command(r, SM.CMD_PREVIEW, SP.PREVIEW_AT, 0x10000, 4800)
                if b == n // 2 + 2:
                    command(r, SM.CMD_PREVIEW, SP.PREVIEW_AT, 0, 0)
                if b == 2 * n // 3:                  # a SCAN (tools/dn2diag.py)
                    command(r, SM.CMD_SCAN, dsp.SMP_POOL_DDR, 64)
            if b == n:
                command(r, SM.CMD_STOP, src, chan, thres)
            if traffic and b == n + 1:               # the save reads it back
                command(r, SM.CMD_SEND, (SM.REC_OFFSET + place * 512) // 4, 0x100)
            for k in range(32):
                x = 32 * b + k
                for ch in (0, 1):
                    m2.poke(r.state, SM.IN_BUF + 0x80 * ch + 4 * k, bits(source(0, x, ch, armed_take)))
                    m2.poke(r.state, main_tap + 0x80 * ch + 4 * k, bits(source(1, x, ch, armed_take)))
                    for t in range(16):
                        m2.poke(r.state, SM.TRK_BUF + SM.TRK_STRIDE * t + 0x80 * ch + 4 * k,
                                bits(source(2 + t, x, ch, armed_take) * g))
            cur["b"] += 1
        rr = run_blocks(init, frames_b, n + 3, extra_hooks={m3.DISPATCH: at_dispatch})
        if not rr["ok"]:
            return None, [], [], rr.get("halt")
        st = rr["state"].state
        ent = dsp.SMP_POOL_DDR + 8 + 16 * slot
        words = [m2.word(st, ent + 4 * k) or 0 for k in range(4)]
        got = []
        for k in range(words[1] // 2):
            w = m2.word(st, words[0] + 4 * k) or 0
            for h in (w & 0xFFFF, w >> 16):
                got.append((h - 65536 if h >= 32768 else h) / 32768.0)
        rr.pop("state", None)

        def want_frame(x):
            lft, rgt = source(src, x, 0, armed_take), source(src, x, 1, armed_take)
            if src >= 2:
                lft, rgt = lft * g * (1.0 / g), rgt * g * (1.0 / g)
            if chan == 1:
                rgt = lft
            elif chan == 2:
                lft = rgt
            return q((lft + rgt) * 0.5)
        start = 32 * quiet if armed_take else 0
        return words, got, [want_frame(x) for x in range(start, 32 * n)], None

    runs = (                                         # name, command, source, channel, THRES word, slot, place, armed
        ("MAIN L+R, RECORD NOW", SM.CMD_NOW, 1, 0, 33, 5, 0x0000, False),
        ("TRK3 MONO L, RECORD NOW", SM.CMD_NOW, 2 + 2, 1, 33, 6, 0x2000, False),
        ("IN L+R, RECORD NOW", SM.CMD_NOW, 0, 0, 33, 9, 0x8000, False),
        ("MAIN L+R, ARM at THRES 0", SM.CMD_ARM, 1, 0, 33, 7, 0x4000, True),
        ("IN L+R, ARM at THRES 0 (the input's hiss and DC)", SM.CMD_ARM, 0, 0, 33, 10, 0xA000, True),
        ("TRK3 L+R, ARM at THRES 60", SM.CMD_ARM, 2 + 2, 0, 16383, 8, 0x6000, True),
    )
    checks, numbers = {}, {}
    for name, cmd, src, chan, thres, slot, place, armed_take in runs:
        words, got, want, halt = take(cmd, src, chan, thres, slot, place, armed_take)
        if words is None:
            checks[f"{name}: ran"] = False
            numbers[name] = {"halt": halt}
            continue
        nw = len(want)
        bad = [k for k, (x, y) in enumerate(zip(got, want)) if abs(x - y) > 2 / 32768]
        late = got[-32 * 4:]
        what = (f"{name}: {nw} frames ({nw / 48000:.2f} s, the link at work throughout), every one its "
                "source's within 2 LSB, start to end")
        if armed_take:
            what += "; armed through the idle input, started on the sound's first block"
        checks[what] = words[1] == nw and len(got) == nw and not bad and max((abs(x) for x in late), default=0) > 0.1
        numbers[name] = {"entry": [hex(w) for w in words], "frames": words[1], "want": nw,
                         "wrong": len(bad), "first_wrong": bad[0] if bad else None,
                         "first_wrong_s": round(bad[0] / 48000, 4) if bad else None,
                         "late_peak": round(max((abs(x) for x in late), default=0), 4)}
    return {"ok": all(checks.values()), "checks": checks,
            "numbers": {"blocks": n, "traffic": traffic, **numbers}}


def step_mainsrc(init, sound, machines, blocks) -> dict:
    """v0.37 (the owner: resampling MAIN L+R records an empty sample): the main mix buffer
    (MIX_BUF) as our recorder sees it (at our sampler's entry) and as the master mix call
    sees it (at the preview mixer's site), with a stock FM Tone track sounding"""
    seen = {"smp": [], "pvmix": []}

    def peak(r):
        return max(abs(V.bits_f32(m2.word(r.state, SM.MIX_BUF + 4 * k) or 0)) for k in range(64))

    def at_smp(r):
        seen["smp"].append(peak(r))

    def at_pv(r):
        seen["pvmix"].append(peak(r))

    def fb(b):
        return base_frame(sound, machines, t0=0, trigger=b == 1).to_bytes()
    rr = run_blocks(init, fb, 8, extra_hooks={dsp.SMP_SW: at_smp, dsp.PVMIX_SW: at_pv})
    nums = {k: [round(x, 5) for x in v] for k, v in seen.items()}
    print(f"    MIX_BUF peak at our sampler's entry: {nums['smp']}", flush=True)
    print(f"    MIX_BUF peak at the master mix call:  {nums['pvmix']}", flush=True)
    return {"ok": rr["ok"], "checks": {"ran": rr["ok"]}, "numbers": nums}


def step_tdm(init, sound, machines, blocks) -> dict:
    """The fast link's DSP end on the SHARC: the ColdFire's packets poked into slots 8..15
    of the TDM receive page the engine reads (DM 0x268a38 picks it), in both
    justifications, land in the pool, one a block; a packet with a wrong check, or one over
    the command block, writes nothing (the recorder's parts are written: v0.16); VERIFY's
    sums are the pool's; SEND streams the pool back through slots 14..15 of the transmit
    page, every word, decoded as the ColdFire decodes it; every sample track stays
    bit-exact.

    The transmit page is read right after the sample machines' program (at PING_SW, v0.26): the
    runner puts each block's frame where the codec's DAC page is (m4.unpack_call), which
    reaches over the transmit page's first 24 frames, before the next block's dispatch. On
    the instrument the frame arrives in its own SPI page (docs/link-research.md)."""
    import random
    rnd = random.Random(16)
    n = max(blocks, 12)
    base_w = (SM.DATA_OFFSET + 0x20000) // 4          # an unused stretch of the pool, words
    words = [rnd.randrange(1 << 32) for _ in range(SM.RX_WORDS * n)]
    ONE = SM.TYPE_OF["ONESHOT"]
    cmd_at = dsp.SMP_POOL_DDR + SM.CMD_OFFSET
    bad_at = 3                                        # the block whose packet's check is wrong
    cmd_blk = 5                                       # the block whose packet spans the command block
    verify_from, send_from = n + 2, n + 30
    total = send_from + (SM.RX_WORDS * n) // SM.TX_WORDS + 6
    state = {"b": 0, "pg": [], "tx": []}

    def command(r, rx, seq, cmd, a0, a1):         # v0.20: as the ColdFire sends it, by TDM
        for o, w in SL.rx_page(SL.rx_units(SM.CMD_OFFSET // 4, [seq, cmd, a0, a1, 0, 0], seq)).items():
            m2.poke(r.state, rx + o, w)

    def at_dispatch(r):
        b = state["b"]
        pg = (m2.word(r.state, SM.TDM_PAGE) or 0) & 1
        state["pg"].append(pg)
        rx = SM.TDM_RX + (pg << 11) + 32
        if b < n:
            off = base_w + SM.RX_WORDS * b
            u = SL.rx_units(off, words[SM.RX_WORDS * b:SM.RX_WORDS * (b + 1)], b)
            if b == bad_at:
                u[255] = (u[255] + 1) & 0xFFFF
            if b == cmd_blk:
                u = SL.rx_units(SM.CMD_OFFSET // 4 - 60, [0x5A5A5A5A] * SM.RX_WORDS, b)
            for o, w in SL.rx_page(u, high=b % 2 == 0).items():
                m2.poke(r.state, rx + o, w)
        else:
            for o in range(0, 32 * 64, 64):           # stock's zeros in slots 8..15
                for k in range(8):
                    m2.poke(r.state, rx + o + 4 * k, 0)
        if b == verify_from:
            command(r, rx, 21, SM.CMD_VERIFY, base_w, SM.RX_WORDS * n)
        if b == send_from:
            command(r, rx, 22, SM.CMD_SEND, base_w, SM.RX_WORDS * n)
        state["b"] += 1

    from dnfw.perc import guard as GD
    state["gw"] = []

    def after_smp(r):
        at = SM.TDM_TX + (state["pg"][-1] << 11) + 56
        state["tx"].append(SL.tx_decode(lambda o: m2.word(r.state, at + o) or 0))
        g = SL.guard_window(lambda o: m2.word(r.state, at + o) or 0)   # stereo lane: idle packets' guard words
        if g is not None:
            w, ws = g
            base = SL.guard_win_base(w)
            mem = [(m2.word(r.state, base + 4 * k) or 0) & 0xFFFFFFFF for k in range(SM.GUARD_WIN_WORDS)]
            state["gw"].append((state["b"], w, ws, mem))

    def frames(b):
        return base_frame(sound, machines, t0=ONE, trigger=(b == 1),
                          overrides=smp_words({SM.SAMP_REC: 1})).to_bytes()
    run = run_blocks(init, frames, total, extra_hooks={m3.DISPATCH: at_dispatch,
                                                       dsp.PING_SW: after_smp})
    ok = run["ok"]
    st = run["state"].state if ok else None

    def pool_word(w):
        return (m2.word(st, dsp.SMP_POOL_DDR + 4 * w) or 0) & 0xFFFFFFFF
    want = list(words)
    for blk in (bad_at, cmd_blk):                     # never written: the pool's zeros
        for k in range(SM.RX_WORDS * blk, SM.RX_WORDS * (blk + 1)):
            want[k] = 0
    got = [pool_word(base_w + k) for k in range(len(words))] if ok else []
    cmd_clean = ok and all(pool_word(SM.CMD_OFFSET // 4 - 60 + k) != 0x5A5A5A5A for k in range(SM.RX_WORDS))
    x = y = 0
    for w in want:
        x = (x + w) & 0xFFFFFFFF
        y = (y + x) & 0xFFFFFFFF
    stat = []
    if ok:
        for page in SM.REPLY_PAGES:
            h = []
            for k in range(8):
                w = m2.word(st, page + SM.REPLY_TAIL + 4 * k) or 0
                h += [w & 0xFFFF, w >> 16]
            stat.append(h)
    sent = {}
    for p in state["tx"]:
        if p:
            for k, w in enumerate(p[2:]):
                sent[p[0] + k] = w
    back = [sent.get(base_w + k) for k in range(len(words))]
    exact = smp_exact(run) if ok else (0, 1, 1)
    run.pop("state", None)
    checks = {
        "the run returns every block": ok,
        f"{n - 2} good packets (both justifications) put their words in the pool, one a block; "
        "the bad check's and the one over the command block wrote nothing": ok and got == want and cmd_clean,
        "VERIFY: the sums of the range, and its sequence, in both reply pages, checked": ok and all(
            h[15] == (SM.LINK_SEED + sum(h[:15])) & 0xFFFF and h[14] == 21
            and (h[10] | h[11] << 16) == x and (h[12] | h[13] << 16) == y for h in stat),
        "SEND: every word of the range back through slots 14..15, as the ColdFire decodes them":
            ok and back == want,
        "every sample track bit-exact to the model, every block": ok and exact[1] == exact[2] == 0,
    }
    # stereo lane (De-Pattern's v0.97 check): the idle packets carry the guard's words, window by window
    gw = state["gw"]
    seq = [w for _b, w, _ws, _m in gw]
    diff = sorted({(w, k) for _b, w, ws, m in gw for k in range(SM.GUARD_WIN_WORDS) if ws[k] != m[k]})
    checks["stereo lane (De-Pattern's v0.97): the idle packets carry the guard's words, the windows in turn "
           "0..8 (5: the owed notes' ages, 6: the stereo budget's words, 7: the plan's words, 8: the owed notes' "
           "machines), each word as the DSP holds it after the sample machines"] = (
        ok and len(gw) >= SM.GUARD_WINS and all(b == (a + 1) % SM.GUARD_WINS for a, b in zip(seq, seq[1:]))
        and set(seq) == set(range(SM.GUARD_WINS)) and not diff)
    return {"ok": all(checks.values()), "checks": checks,
            "numbers": {"guard_windows": len(gw), "guard_window_seq": seq[:12], "guard_differs_at": diff[:20],
                        "status": stat, "packets_back": sum(1 for p in state["tx"] if p),
                        "pages": sorted(set(state["pg"])), "exact": exact, "halt": run.get("halt")}}


# -- step 4 -------------------------------------------------------------------------------------------

def step_stock(snap, m2mach, m5: Image, stock: Image, sound, machines, blocks) -> dict:
    others = {1: 1, 2: 0, 3: 2, 4: 3}                       # WaveTone, FM Tone, FM Drum, Swarmer

    def frames(t0):
        return lambda b: base_frame(sound, machines, t0=t0, others=others, trigger=(b == 1),
                                    trigger_others=True).to_bytes()

    a = run_blocks(init_on(snap, m2mach, m5), frames(4), blocks)        # no type-5 track, M5 image
    b = run_blocks(init_on(snap, m2mach, stock), frames(4), blocks)     # the same, stock image
    c = run_blocks(init_on(snap, m2mach, m5), frames(5), blocks)        # track 0 type 5, M5 image
    d = run_blocks(init_on(snap, m2mach, m5), frames(SM.TYPE_OF["ONESHOT"]), blocks)   # track 0 ONESHOT
    e = run_blocks(init_on(snap, m2mach, m5), frames(SM.TYPE_OF["WERP"]), blocks)      # track 0 WERP
    # v0.33: each Monomachine machine on track 0 (the owner's v0.32 report: with one MnM track a
    # noise on every track's notes, the stock machines' and the input's): tracks 1-15 must stay
    # the stock run's, bit for bit, while it plays
    from dnfw.mnm import machines as MMx

    def mnm_frames(k):
        def f(b):
            fr = base_frame(sound, machines, t0=MMx.TYPES[k], others=others, trigger=(b == 1), trigger_others=True)
            for slot, w in mnm_words(k).items():
                fr.param(0, slot, w)
            return fr.to_bytes()
        return f
    mn = {MMx.NAMES[k]: run_blocks(init_on(snap, m2mach, m5), mnm_frames(k), blocks) for k in range(len(MMx.NAMES))}
    ok_runs = a["ok"] and b["ok"] and c["ok"] and d["ok"] and e["ok"] and all(x["ok"] for x in mn.values())
    mn_bad = {n: [t for t in range(1, 16) if any(blk[t] != sb[t] for blk, sb in zip(x["buffer_bits"], b["buffer_bits"]))]
              for n, x in mn.items()} if ok_runs else None
    # compared as bit patterns: the runner's FM Tone voice can produce NaN, and NaN != NaN
    all16 = ok_runs and a["buffer_bits"] == b["buffer_bits"]
    t1_15 = ok_runs and [blk[1:] for blk in c["buffer_bits"]] == [blk[1:] for blk in b["buffer_bits"]]
    active = [t for t in range(1, 16) if ok_runs and any(any(blk[t]) for blk in b["buffer_bits"])]
    nan = [t for t in range(16) if ok_runs and any(x != x for blk in b["buffers"] for x in blk[t])]
    checks = {
        "the five runs return every block": ok_runs,
        "no type-5 track: all 16 track buffers bit-identical, M5 image vs stock": all16,
        "track 0 type 5: tracks 1-15 bit-identical to the stock run": t1_15,
        "v0.13: track 0 ONESHOT (8), then WERP (9): tracks 1-15 bit-identical to the stock run":
            ok_runs and all([blk[1:] for blk in x["buffer_bits"]] == [blk[1:] for blk in b["buffer_bits"]]
                            for x in (d, e)),
        "v0.33: a Monomachine machine on track 0 (each of them): tracks 1-15 bit-identical to the stock run":
            ok_runs and not any(mn_bad.values()),
        "stock machines wrote their tracks (non-zero bits on at least one of tracks 1-4)":
            bool(set(active) & {1, 2, 3, 4}),
    }
    return {"ok": all(checks.values()), "checks": checks,
            "numbers": {"others": others, "tracks_with_nonzero_bits_stock": active, "mnm_tracks_differing": mn_bad,
                        "tracks_with_nan_stock": nan,
                        "peaks_stock": [max((V.peak([x for x in blk[t] if x == x]) for blk in b["buffers"]), default=0)
                                        for t in range(16)] if ok_runs else None,
                        "loop_entries": {"m5_no_type5": a.get("loop_entries"), "stock": b.get("loop_entries"),
                                         "m5_type5": c.get("loop_entries")},
                        "halts": {k: r.get("halt") for k, r in (("a", a), ("b", b), ("c", c), ("d", d), ("e", e))
                                  if not r["ok"]}}}


# -- (step 6, PING, removed in v0.45; docs/ping.md) -----------------------------------------------------------------

PING_FIELDS = (0x1C8, 0x1CC, 0x1D0, 0x1EC, 0x1F0, 0x1F4, 0x1F8, 0x1FC, 0x204, 0x208)


def f32_of(word) -> float:
    return struct.unpack("<f", struct.pack("<I", (word or 0) & 0xFFFFFFFF))[0]


def bits_of(x: float) -> int:
    return struct.unpack("<I", struct.pack("<f", x))[0]


def ping_settings(kind: int, *, freq=0x4800, res=0x6000, drive=0x4000, atk=0x0300, dec=0x5800,
                  curve=0x6800, strike=0x7f00, depth=0x4000, keyt=0) -> dict:
    """Frame parameter words for a FLTR page set to PING: param index -> 16-bit value
    (the stock filter parameters 66..79, frame.RECORD_FIELDS)."""
    return {66: int((kind + 0.5) / 4 * 32512), 67: freq, 68: res, 69: depth, 70: drive,
            71: atk, 72: dec, 73: curve, 74: strike, 79: keyt}


# v0.45: PING removed (owner, 2026-11-08): run_ping and step_ping went with it. ping.asm is
# now the shared tail alone (the register restore and the rejoin at 0x1c944c), still entered
# at PING_SW; ping_settings, f32_of, bits_of and PING_FIELDS stay for the steps below.


# -- step 6: the Monomachine effects in the filter slot (v0.632, docs/mfx.md) --------------------------

def mfx_settings(a=0, b=64, c=0, d=64, e=127, f=0, g=0, h=64, trig=False, srr=None) -> dict:
    """Frame parameter words for a FLTR page, by its cells A..H as the panel shows them (0..127; H
    0..127 with 64 its centre): the envelope's ATK DEC SUS REL, then FREQ RESO TYPE and the depth;
    TRIG (page 2's RESET, param 75) OFF or ON (0x100). 0.648-t18: SRR, where given, page 2's A (param 70, the
    EDEL word: MNM DLY's sample-rate reduction)."""
    return {71: a << 8, 72: b << 8, 73: c << 8, 74: d << 8, 67: e << 8, 68: f << 8, 66: g << 8, 69: h << 8,
            75: 0x100 if trig else 0, **({} if srr is None else {70: srr << 8})}


def run_mfx(init, sound, machines, blocks, plan, poke=None, feed=None):
    """PLAN(b) -> {track: (machine type, filter type, settings, trigger)} for block b; every other
    track MIDI. Records, per block, where wr_ping is entered: every track's buffer, and the model
    (dnfw.mfx.program, the same program as the assembled code, run on the DSP's memory as it is
    there); and at the loop's end (0x1c944c): the buffers, the effects' state, the records' filter
    numbers. POKE(runner), once, at the first entry. FEED: {site: fn(runner, block)} at clock reads."""
    from dnfw.mfx import program as MX
    from dnfw.perc.dsl import Mem as _Mem
    L = MX.layout()
    taps, done = [], {"poke": False}

    def state_words(read):
        return [[read(L.state + MX.STATE_STRIDE * t + 4 * k) for k in range(MX.STATE_WORDS)] for t in range(16)]

    def at_ping(r):
        if poke and not done["poke"]:
            done["poke"] = True
            poke(r)
        st = r.state
        mem = _Mem(lambda a, st=st: m2.word(st, a) or 0)
        bufs = [m2.word(st, V.TRACK_BUFFERS + 4 * t) for t in range(16)]
        before = [[m2.word(st, bufs[t] + 4 * k) or 0 for k in range(BLOCK)] for t in range(16)]
        state_in = state_words(lambda a, st=st: m2.word(st, a) or 0)
        p = MX.run_frame(L, mem)
        taps.append({"bufs": bufs, "before": before, "n0": getattr(r, "steps_n", 0), "state_in": state_in,
                     "ftype": [frame_word(st, FR.FILTER + 2 * t) for t in range(16)],
                     "model": [[mem.get(bufs[t] + 4 * k) for k in range(BLOCK)] for t in range(16)],
                     "model_state": state_words(mem.get),
                     "writes": sorted(mem.w), "steps": p.steps})

    def at_end(r):
        tap = taps[-1]
        if "after" in tap:
            return
        tap["after"] = [[m2.word(r.state, tap["bufs"][t] + 4 * k) or 0 for k in range(BLOCK)] for t in range(16)]
        tap["state"] = state_words(lambda a: m2.word(r.state, a) or 0)
        tap["fnum"] = [m2.word(r.state, V.track_record(t) + MX.R_DSPFILTER) for t in range(16)]
        tap["dsp_instr"] = getattr(r, "steps_n", 0) - tap["n0"]         # the loop and the tail's restore

    def frames(b):
        pl = plan(b)
        t0 = pl.get(0, (4, 0, {}, False))
        f = base_frame(sound, machines, t0=t0[0], trigger=t0[3], overrides=t0[2] if t0[0] == 1 else None)
        if t0[0] != 1:
            f.sound(0, t0[2])
        f.header(FR.FILTER, 0, t0[1])
        for t, (mach, ftype, words, trig) in pl.items():
            if not t:
                continue
            f.header(FR.MACHINE, t, mach)
            f.sound(t, {**(machines.get(mach, {}) if mach in machines else {}),
                        **({TUN1: TUN1_ZERO} if mach == 1 else {}), **words})
            f.header(FR.FILTER, t, ftype)
            if trig:
                f.trigger(t)
        return f.to_bytes()
    hooks = {dsp.PING_SW: at_ping, LOOP_RESUME: at_end}
    for site, fn in (feed or {}).items():
        hooks[site] = (lambda fn: lambda r: fn(r, len(taps) - 1))(fn)
    run = run_blocks(init, frames, blocks, extra_hooks=hooks)
    return run, taps


def mfx_compare(run, taps, blocks) -> dict:
    """The DSP against the model, every track, every block: the buffers and the state."""
    if not run["ok"] or len(taps) != blocks or any("after" not in x for x in taps):
        return {"ok": False, "why": run.get("halt") or f"{len(taps)} entries of {blocks}"}
    out_bad = sum(1 for x in taps for t in range(16) for g, w in zip(x["after"][t], x["model"][t]) if g != w)
    st_bad = sum(1 for x in taps for t in range(16) for g, w in zip(x["state"][t], x["model_state"][t]) if g != w)
    return {"ok": True, "out_mismatches": out_bad, "state_mismatches": st_bad,
            "steps": [x["steps"] for x in taps]}


def step_mfx(init, sound, machines, blocks) -> dict:
    import random as _r
    from dnfw.mfx import program as MX
    L = MX.layout()
    n = max(34, blocks)
    lively = {MX.CHORUS: mfx_settings(a=20, b=90, c=100, d=80, e=127, f=10, g=0, h=110),
              MX.FLANGER: mfx_settings(a=30, b=127, c=110, d=127, e=110, f=30, g=64, h=20, trig=True),
              MX.PHASER: mfx_settings(a=70, b=100, c=120, d=100, e=127, f=0, g=0, h=115),
              MX.RINGMOD: mfx_settings(a=40, b=76, c=64, d=127, e=40, f=20, g=127, h=90, trig=True),
              MX.REVERB: mfx_settings(a=90, b=40, c=3, d=110, e=100, f=10, g=20, h=64, trig=True)}
    quiet = mfx_settings(a=50, b=80, c=90, d=0, e=40, f=30, g=127, h=100, trig=True)     # MIX 0

    def plan(b, t4=MX.RINGMOD):
        trig = b in (1, 12)
        pl = {0: (1, MX.CHORUS, lively[MX.CHORUS], trig),
              1: (1, MX.FLANGER, lively[MX.FLANGER], trig),
              2: (1, MX.PHASER, lively[MX.PHASER], trig),
              3: (1, MX.RINGMOD, lively[MX.RINGMOD], trig),
              4: (1, t4, quiet, trig),                       # an effect at MIX 0
              5: (5, MX.CHORUS, {**perc_words(0), **lively[MX.CHORUS]}, trig),   # one of ours into an effect
              6: (1, 0, mfx_settings(e=40), trig),           # Multi-Mode: not ours
              7: (1, 3, mfx_settings(e=60), trig),           # Comb-: not ours
              8: (1, MX.REVERB, lively[MX.REVERB], trig),    # eight blocks clearing its lines, then heard
              9: (1, MX.FLANGER, lively[MX.FLANGER], b == 3)}
        if b >= 16:                                          # the settings move
            pl[0] = (1, MX.CHORUS, mfx_settings(a=127, b=127, c=127, d=127, e=90, f=100, g=32, h=0, trig=True), trig)
            pl[3] = (1, MX.RINGMOD, mfx_settings(a=127, b=100, c=0, d=64, e=127, f=0, g=0, h=127), trig)
        if b >= 18:                                          # an effect changes on its track
            pl[2] = (1, MX.CHORUS, lively[MX.CHORUS], trig)
        if b >= 20:                                          # two at once that need their lines cleared: one a block
            pl[0] = (1, MX.FLANGER, lively[MX.FLANGER], trig)
            pl[1] = (1, MX.CHORUS, lively[MX.CHORUS], trig)
            pl[9] = (1, MX.PHASER, lively[MX.PHASER], trig)  # ... and one that needs none: at once
        if b in (22, 23):                                    # away and back: clean again
            pl[3] = (1, 1, lively[MX.RINGMOD], trig)
        if b >= 24:                                          # the reverb's GATE longer, its DEC shorter
            pl[8] = (1, MX.REVERB, mfx_settings(a=30, b=127, c=60, d=127, e=127, f=0, g=0, h=64), b == 28)
        return pl
    run, taps = run_mfx(init, sound, machines, n, plan)
    main = mfx_compare(run, taps, n)
    numbers = {"main": {k: v for k, v in main.items() if k != "steps"}}
    checks = {}
    if main["ok"]:
        ours = lambda x, t: MX.FIRST <= x["ftype"][t] <= L.last           # noqa: E731
        changed = {t: max((abs(f32_of(g) - f32_of(w)) for x in taps for g, w in zip(x["after"][t], x["before"][t])),
                          default=0.0) for t in range(16)}
        peak = {t: max((abs(f32_of(g)) for x in taps for g in x["after"][t]), default=0.0) for t in range(16)}
        numbers["main"].update(changed={t: round(v, 4) for t, v in changed.items() if v},
                               peak={t: round(v, 4) for t, v in peak.items() if v},
                               steps_first=main["steps"][0], steps_last=main["steps"][-1])
        allowed = [(L.state, 16 * MX.STATE_STRIDE), (L.scratch, MX.OUT_OFF + 4 * BLOCK)]
        allowed += [(V.track_record(t) + MX.R_DSPFILTER, 4) for t in range(16)]

        def room(x):                                     # words written in each track's room this block
            return [sum(1 for a in x["writes"] if 0 <= a - (L.bufs + MX.BUF_STRIDE * t) < MX.BUF_STRIDE)
                    for t in range(16)]

        def stray(x):
            ok = allowed + [(x["bufs"][t], 4 * BLOCK) for t in range(16)]
            ok += [(L.bufs + MX.BUF_STRIDE * t, 4 * max(MX.CLEAR.values())) for t in range(16)]
            return [a for a in x["writes"] if not any(lo <= a < lo + sz for lo, sz in ok)]
        handed = (MX.CHORUS, MX.FLANGER, MX.PHASER, MX.REVERB)
        checks = {
            "every track's buffer after the effects' loop is the model's, bit for bit, in every block "
            "(RING MOD; CHORUS, FLANGER, PHASER, REVERB handed on; a WaveTone and a PERC voice into them; TRIG "
            "on and off; the settings moving; an effect changing on its track, three at once, away and back)":
                main["out_mismatches"] == 0,
            "the effects' state after it is the model's, every word": main["state_mismatches"] == 0,
            "RING MOD is heard: its track changes (track 3)": changed[3] > 0.001,
            "v0.636/7: a track on CHORUS, FLANGER, PHASER or REVERB leaves this loop as it came (they run "
            "post-sum, the runner's mfx2 step), its state here idle":
                all(x["after"][t] == x["before"][t] and x["state"][t][0] == 0
                    for x in taps for t in range(16) if x["ftype"][t] in handed),
            # (a machine's full scale is 1.0 here; the chain after this loop lowers a track by about
            # 20 dB, docs/waverider-feasibility.md: feedback and resonance may take a wet signal past 1)
            "bounded: no track's peak above 8.0, every sample finite":
                all(v <= 8.0 for v in peak.values())
                and all(math.isfinite(f32_of(g)) for x in taps for t in range(16) for g in x["after"][t]),
            "MIX 0: the track is the machine's, bit for bit (track 4)":
                all(x["after"][4] == x["before"][4] for x in taps) and peak[4] > 0.001,
            "tracks on stock filter types pass through bit-identical, their state idle":
                all(x["after"][t] == x["before"][t] and x["state"][t][0] == 0
                    for x in taps for t in range(16) if not ours(x, t)),
            "an effect's track has DSP filter number 0 where the chain reads it (9 would get Multi-Mode's)":
                all(x["fnum"][t] == 0 for x in taps for t in range(16) if ours(x, t)),
            "the model writes only the effects' state and scratch, the tracks' buffers, their delay lines "
            "and their records' filter numbers": not any(stray(x) for x in taps),
            "v0.636/7: nothing is cleared for a track handed on: no delay-line word written in any room":
                all(max(room(x)) == 0 for x in taps),
        }
    else:
        checks["the effects' run returned every block"] = False
        numbers["main"]["why"] = main.get("why")

    # the stock chain runs no filter of its own on an effect's track: track 4 at MIX 0 on RING MOD
    # (type 9, which the stock unpack gives Multi-Mode's number) ends the block as on CHORUS (type 6,
    # "no filter" to the unpack already); on Multi-Mode itself it does not
    short = 6
    ends = {}
    for name, t4 in (("ring", MX.RINGMOD), ("chorus", MX.CHORUS), ("multimode", 0)):
        rr, tp = run_mfx(init, sound, machines, short, lambda b, t4=t4: {4: plan(b, t4)[4]})
        ends[name] = rr["buffer_bits"] if rr["ok"] else None
    sounding = ends["ring"] and any(f32_of(w) != 0.0 for blk in ends["ring"] for w in blk[4])
    checks["a RING MOD track at MIX 0 leaves the chain as a CHORUS track at MIX 0 does, every sample "
           "(no stock filter on either), and not as Multi-Mode leaves it"] = bool(
        sounding and ends["chorus"] and ends["multimode"]
        and [blk[4] for blk in ends["ring"]] == [blk[4] for blk in ends["chorus"]]
        and [blk[4] for blk in ends["ring"]] != [blk[4] for blk in ends["multimode"]])

    # what it costs, in the DSP's own instructions from wr_ping's entry to the chain's (the loop and
    # the tail's 31 restores): no effect anywhere, then all sixteen tracks on effects, four of each,
    # once every one has started (a frame is about 666,667 cycles on the unit, docs/dsp-time.md)
    kinds4 = (MX.RINGMOD, MX.RINGMOD, MX.RINGMOD, MX.RINGMOD)       # v0.636/7: the one it keeps
    busy = mfx_settings(a=64, b=127, c=127, d=127, e=100, f=40, g=64, h=127, trig=True)
    rr, tp = run_mfx(init, sound, machines, 2, lambda b: {})
    idle = max((x.get("dsp_instr", 0) for x in tp), default=0) if rr["ok"] else None
    rr, tp = run_mfx(init, sound, machines, 12, lambda b: {t: (4, kinds4[t % 4], busy, b == 9) for t in range(16)})
    okc = rr["ok"] and len(tp) == 12
    swept = max((x.get("dsp_instr", 0) for x in tp[9:]), default=0) if okc else None
    first = max((x.get("dsp_instr", 0) for x in tp[:9]), default=0) if okc else None
    exact = okc and mfx_compare(rr, tp, 12).get("out_mismatches") == 0
    # one REVERB track, measured once it has cleared its lines (eight blocks) and started
    rr, tp = run_mfx(init, sound, machines, 12, lambda b: {3: (4, MX.REVERB, busy, b == 9)})
    okr = rr["ok"] and len(tp) == 12 and tp[9]["state"][3][0] == 0              # v0.637: handed on, idle
    rev = max((x.get("dsp_instr", 0) for x in tp[9:]), default=0) if okr else None
    one = rev - idle if okr and idle else None
    exact = exact and okr and mfx_compare(rr, tp, 12).get("out_mismatches") == 0
    numbers["cost"] = {"idle": idle, "sixteen_swept": swept, "while_starting": first, "one_reverb_block": rev,
                       "a_reverb": one}
    checks["what the loop costs a block, in the DSP's instructions: under 800 with no effect anywhere; under "
           "52,000 with all sixteen tracks on RING MOD (7.8 % of a frame); v0.637: a REVERB track (post-sum "
           "now) costs this loop under 100"] = bool(
        idle and swept and first and exact and idle < 800 and swept < 52_000 and one is not None and one < 100
        and first < 52_000)

    # the overload valve (emit only; dnfw.mfx.program): with the clock still, no track was left out
    st_end = run.get("state")
    numbers["valve_idle"] = {k: (m2.word(st_end.state, L.V[k]) if st_end is not None else None) for k in ("skips", "cskips")}
    checks["the overload valve leaves nothing out while the clock stands still (every check fits)"] = (
        numbers["valve_idle"] == {"skips": 0, "cskips": 0})
    # V1: the clock fed past the deadline at the render check for tracks 0-3 from block 3 on: those
    # tracks are left dry (the machine's own samples), their state as it was, each counted; tracks
    # 4-7 stay the model's, bit for bit
    sites = _after_emuclk("ping")       # source order: clearing check, its cost, render check, its cost, the end
    numbers["valve_sites"] = [hex(s) for s in sites]
    from dnfw.perc import guard as G

    def late(r):
        mark0 = m2.word(r.state, G.MARK0) or 0
        r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const((mark0 + 0x10000000) & 0xFFFFFFFF)

    def v1_feed(r, b):
        if b >= 3 and (m2.word_reg(r, "R9") or 0) <= 3:
            late(r)
    v1_kinds = (MX.RINGMOD, MX.RINGMOD)
    rr, tp = run_mfx(init, sound, machines, 8,
                     lambda b: {t: (1, v1_kinds[t % 2], lively[v1_kinds[t % 2]], b == 1) for t in range(8)},
                     feed={sites[2]: v1_feed} if len(sites) == 5 else None)
    v1 = len(sites) == 5 and rr["ok"] and len(tp) == 8 and all("after" in x for x in tp)
    if v1:
        skipped = [(b, t) for b in range(3, 8) for t in range(4)]
        v1_facts = {
            "left out: dry": all(tp[b]["after"][t] == tp[b]["before"][t] for b, t in skipped),
            "left out: state kept": all(tp[b]["state"][t] == tp[b]["state_in"][t] for b, t in skipped),
            "the others the model's": all(tp[b]["after"][t] == tp[b]["model"][t] for b in range(8) for t in range(4, 8))
            and all(tp[b]["after"][t] == tp[b]["model"][t] for b in range(3) for t in range(4)),
            "counted": m2.word(rr["state"].state, L.V["skips"]) == len(skipped)}
        numbers["valve_render"] = v1_facts
        v1 = all(v1_facts.values())
    checks["the overload valve, the clock fed late for tracks 0-3 from block 3: those tracks left dry, "
           "their state kept, each counted; tracks 4-7 the model's, bit for bit"] = bool(v1)

    # V2 (v0.637): nothing of RING MOD's needs clearing, and the four handed on never reach the clearing
    # check: with the clock fed late there for every track, CHORUS (4), FLANGER (5) and REVERB (8) leave
    # the loop as they came, RING MOD (3) still runs (no lines to clear), nothing is counted
    def v2_feed(r, b):
        late(r)
    v2_plan = {8: MX.REVERB, 5: MX.FLANGER, 4: MX.CHORUS, 3: MX.RINGMOD}
    rr, tp = run_mfx(init, sound, machines, 6,
                     lambda b: {t: (1, k, lively[k], False) for t, k in v2_plan.items()},
                     feed={sites[0]: v2_feed} if len(sites) == 5 else None)
    v2 = len(sites) == 5 and rr["ok"] and len(tp) == 6 and all("after" in x for x in tp)
    if v2:
        endst = rr["state"].state
        v2_facts = {"4, 5, 8 as they came": all(x["after"][t] == x["before"][t] for x in tp for t in (4, 5, 8)),
                    "nothing counted": m2.word(endst, L.V["cskips"]) == 0,
                    "RING MOD started": tp[-1]["state"][3][0] == MX.RINGMOD,
                    "finite": all(math.isfinite(f32_of(w)) for x in tp for t in range(16) for w in x["after"][t]
                                  if math.isfinite(f32_of(w)))}
        numbers["valve_clearing"] = v2_facts
        v2 = all(v2_facts.values())
    checks["v0.637, the overload valve at the clearing, the clock fed late for every track: the tracks handed on "
           "(CHORUS, FLANGER, REVERB) as they came, RING MOD (no lines) started, nothing counted"] = bool(v2)

    # v0.33's rule: the effects' state, scratch and delay lines full of NaN, or of random words
    # (power-on memory): every block returns, the DSP is the model's, and once every track has
    # started clean (one a block) the tracks are finite
    g = _r.Random(64)
    for fname, fill in (("nan", lambda t, k: 0xFFFFFFFF), ("random", lambda t, k: g.getrandbits(32))):
        def poke(r, fill=fill):
            for t in range(16):
                for k in range(MX.STATE_STRIDE // 4):
                    m2.poke(r.state, L.state + MX.STATE_STRIDE * t + 4 * k, fill(t, k))
            for k in range((MX.OUT_OFF + 4 * BLOCK) // 4):
                m2.poke(r.state, L.scratch + 4 * k, fill(16, k + 1))
            for t in (0, 1, 2, 3, 8):
                for k in range(MX.RV_WORDS if t == 8 else MX.DELAY_N + 1):
                    m2.poke(r.state, L.bufs + MX.BUF_STRIDE * t + 4 * k, fill(16, k + 1))
        rr, tp = run_mfx(init, sound, machines, 14, lambda b: {t: plan(b)[t] for t in (0, 1, 2, 3, 8)}, poke=poke)
        cmp_ = mfx_compare(rr, tp, 14)
        numbers[f"garbage_{fname}"] = {k: v for k, v in cmp_.items() if k != "steps"}
        checks[f"started on {fname} state, scratch and delay lines: every block returns, the DSP is the "
               "model's, every track is finite in every block, RING MOD has started by the twelfth, the four "
               "handed on idle"] = bool(
            cmp_["ok"] and cmp_["out_mismatches"] == 0 and cmp_["state_mismatches"] == 0
            and all(math.isfinite(f32_of(w)) for x in tp for t in (0, 1, 2, 3, 8) for w in x["after"][t])
            and [tp[11]["state"][t][0] for t in (0, 1, 2, 3, 8)] == [0, 0, 0, MX.RINGMOD, 0])
    return {"ok": all(checks.values()), "checks": checks, "numbers": numbers}


# -- step 7: SHFT (docs/shft.md) -----------------------------------------------------------------

def shft_settings(mode: int, *, freq=0x5400, fdbk=0x0000, drive=0x3000, atk=0x0300, dec=0x5000,
                  mix=0x7f00, depth=0x4000, keyt=0) -> dict:
    """Frame parameter words for a FLTR page set to SHFT (the stock filter parameters)."""
    return {66: int((mode + 0.5) / 3 * 32512), 67: freq, 68: fdbk, 69: depth, 70: drive,
            71: atk, 72: dec, 73: mix, 79: keyt}


def run_filter_pair(init, sound, machines, blocks, ftypes, settings):
    """Track 0 (Waverider) and track 1 (WaveTone) on filter types FTYPES[0], FTYPES[1],
    with frame parameter words SETTINGS[0], SETTINGS[1], triggered on block 1; taps as
    run_ping's, at wr_ping's entry."""
    taps = []
    # v0.17: track 0's PERC voice is the Machinedrum's TRX-CY (a long ring, so a grain
    # scattered late still finds sound): its TYPE and its eight parameters, no effects
    cy = PM.NAMES.index("TRX-CY")
    source = {PERC_TYPE_SLOT: perc_type_word(cy)}
    for (_rid, slot, lo, top), x in zip(PM.PARAMS, PL.defaults("TRX-CY")):
        source[slot] = PL.word_of(x, top, lo)

    def at_entry(r):
        bufs = [m2.word(r.state, V.TRACK_BUFFERS + 4 * t) for t in range(16)]
        trig = (m2.word(r.state, TRIG_WORD) or 0) >> 16
        tap = {}
        for t in range(16):
            rec = V.track_record(t)
            tap[t] = {"before": [m2.word(r.state, bufs[t] + 4 * k) or 0 for k in range(BLOCK)],
                      "rec": {o: f32_of(m2.word(r.state, rec + o)) for o in PING_FIELDS},
                      "note": f32_of(m2.word(r.state, NOTE_CELL + 4 * t)),
                      "trig": bool(trig & (1 << t)),
                      "ftype": frame_word(r.state, FR.FILTER + 2 * t)}
        taps.append(tap)

    def frames(b):
        f = base_frame(sound, machines, t0=5, others={1: 1}, trigger=(b == 1), trigger_others=True,
                       overrides={WAV1: 0x3C00, **source, **settings[0]})
        f.header(FR.FILTER, 0, ftypes[0])
        f.header(FR.FILTER, 1, ftypes[1])
        f.sound(1, {**machines.get(1, {}), TUN1: TUN1_ZERO, **settings[1]})
        return f.to_bytes()
    run = run_blocks(init, frames, blocks, extra_hooks={dsp.PING_SW: at_entry})
    return run, taps


def step_shft(init, sound, machines, blocks) -> dict:
    """SHFT on its own (UP with feedback beside DOWN with the envelope), then beside PING
    (BOTH on track 0, PING VCFQ on track 1): every SHFT track bit-exact to
    dnfw.shft.live, every PING track still bit-exact to dnfw.ping.live."""
    from dnfw.ping import live as PL
    from dnfw.shft import live as SL
    PT, ST = PL.tables(), SL.tables()
    cases = {
        "UP+fdbk / DOWN+env": ((SL.FILTER_TYPE, SL.FILTER_TYPE),
                               (shft_settings(0, fdbk=0x7800), shft_settings(1, freq=0x3000, depth=0x7000))),
        "BOTH / PING VCFQ": ((SL.FILTER_TYPE, PL.FILTER_TYPE),
                             (shft_settings(2, freq=0x6000, mix=0x4000, keyt=0x7f00),
                              ping_settings(2, freq=0x3C00))),
    }
    results = {}
    for name, (ftypes, settings) in cases.items():
        run, taps = run_filter_pair(init, sound, machines, blocks, ftypes, settings)
        if not run["ok"] or len(taps) != blocks:
            results[name] = {"ok": False, "why": run.get("halt") or f"{len(taps)} entries"}
            continue
        sv = {t: SL.Voice() for t in range(16)}
        pv = {t: PL.Voice() for t in range(16)}
        mism, peaks, untouched, seen = {}, {}, True, set()
        for b, tap in enumerate(taps):
            after = run["machine"][b]
            for t in range(16):
                x = tap[t]
                if x["ftype"] == SL.FILTER_TYPE:
                    want = SL.block(sv[t], [f32_of(w) for w in x["before"]], x["rec"], x["note"], x["trig"], ST)
                elif x["ftype"] == PL.FILTER_TYPE:
                    want = PL.block(pv[t], [f32_of(w) for w in x["before"]], x["rec"], x["note"], x["trig"], PT)
                else:
                    untouched &= [bits_of(v) for v in after[t]] == x["before"]
                    continue
                seen.add((t, x["ftype"]))
                got = [bits_of(v) for v in after[t]]
                mism[t] = mism.get(t, 0) + sum(1 for g, w in zip(got, want) if g != bits_of(w))
                peaks[t] = max(peaks.get(t, 0.0), max(abs(v) for v in after[t] if v == v))
        results[name] = {"ok": True, "mismatches": mism, "peaks": peaks, "others_untouched": untouched,
                         "tracks": sorted(seen), "want": [(0, ftypes[0]), (1, ftypes[1])]}
    checks = {
        "SHFT runs on every track set to filter type 7, beside SHFT and beside PING":
            all(r.get("ok") and r["tracks"] == r["want"] for r in results.values()),
        "every SHFT track bit-exact to dnfw.shft.live, and PING beside it to dnfw.ping.live, "
        "fed the DSP's own inputs, in every block (UP, DOWN, BOTH)":
            all(r.get("ok") and not any(r["mismatches"].values()) for r in results.values()),
        "every SHFT / PING track is audible and bounded (0.001 < peak <= 1.0)":
            all(r.get("ok") and all(0.001 < p <= 1.0 + 1e-6 for p in r["peaks"].values())
                for r in results.values()),
        "tracks on other filter types pass through bit-identical":
            all(r.get("ok") and r["others_untouched"] for r in results.values()),
    }
    return {"ok": all(checks.values()), "checks": checks,
            "numbers": {k: {kk: vv for kk, vv in v.items() if kk != "want"} for k, v in results.items()}}


# -- step 7b: GRAN (docs/gran.md) -----------------------------------------------------------------

GRAN_BLOCKS = 24                # 768 samples: grains start, overlap, end and read back the feedback


def gran_settings(mode: int, *, size=0x3000, dens=0x7f00, sprd=0x4000, drive=0x3000, fdbk=0,
                  mix=0x7f00) -> dict:
    """Frame parameter words for a FLTR page set to GRAN (the stock filter parameters)."""
    return {66: int((mode + 0.5) / 4 * 32512), 67: size, 68: dens, 69: sprd, 70: drive,
            71: fdbk, 73: mix}


def step_gran(init, sound, machines) -> dict:
    """GRAN in each mode, beside itself and beside SHFT: every GRAN track bit-exact to
    dnfw.grain.live (its buffer carried from block to block), SHFT beside it still
    bit-exact to dnfw.shft.live, every other track untouched."""
    from dnfw.grain import live as GL
    from dnfw.shft import live as SL
    GT, ST = GL.tables(), SL.tables()
    cases = {
        "NORM / UP+fdbk": ((GL.FILTER_TYPE, GL.FILTER_TYPE),
                           (gran_settings(0), gran_settings(1, size=0x1000, fdbk=0x6000, mix=0x5000))),
        "DOWN+sprd / REV": ((GL.FILTER_TYPE, GL.FILTER_TYPE),
                            # (v0.17: track 0's source is the MD's TRX-CY, which starts at the
                            # note: a spread of 0x7f00 put this case's one grain before it)
                            (gran_settings(2, sprd=0x2000, dens=0x2000), gran_settings(3, size=0x0800, dens=0))),
        "GRAN / SHFT": ((GL.FILTER_TYPE, SL.FILTER_TYPE),
                        (gran_settings(0, sprd=0x0400, fdbk=0x7f00), shft_settings(0, fdbk=0x7800))),
    }
    results = {}
    for name, (ftypes, settings) in cases.items():
        run, taps = run_filter_pair(init, sound, machines, GRAN_BLOCKS, ftypes, settings)
        if not run["ok"] or len(taps) != GRAN_BLOCKS:
            results[name] = {"ok": False, "why": run.get("halt") or f"{len(taps)} entries"}
            continue
        gv = {t: GL.Voice() for t in range(16)}
        sv = {t: SL.Voice() for t in range(16)}
        mism, peaks, untouched, seen = {}, {}, True, set()
        for b, tap in enumerate(taps):
            after = run["machine"][b]
            for t in range(16):
                x = tap[t]
                if x["ftype"] == GL.FILTER_TYPE:
                    want = GL.block(gv[t], [f32_of(w) for w in x["before"]], x["rec"], x["note"], x["trig"], GT)
                elif x["ftype"] == SL.FILTER_TYPE:
                    want = SL.block(sv[t], [f32_of(w) for w in x["before"]], x["rec"], x["note"], x["trig"], ST)
                else:
                    untouched &= [bits_of(v) for v in after[t]] == x["before"]
                    continue
                seen.add((t, x["ftype"]))
                got = [bits_of(v) for v in after[t]]
                mism[t] = mism.get(t, 0) + sum(1 for g, w in zip(got, want) if g != bits_of(w))
                peaks[t] = max(peaks.get(t, 0.0), max(abs(v) for v in after[t] if v == v))
        results[name] = {"ok": True, "mismatches": mism, "peaks": peaks, "others_untouched": untouched,
                         "tracks": sorted(seen), "want": [(0, ftypes[0]), (1, ftypes[1])],
                         "grains_started": {t: gv[t].idx for t, ft in enumerate(ftypes)
                                            if ft == GL.FILTER_TYPE}}
    checks = {
        "GRAN runs on every track set to filter type 8, beside GRAN and beside SHFT":
            all(r.get("ok") and r["tracks"] == r["want"] for r in results.values()),
        "every GRAN track bit-exact to dnfw.grain.live, fed the DSP's own inputs, in every block of "
        f"{GRAN_BLOCKS} (NORM, UP, DOWN, REV; feedback; scatter), and SHFT beside it to dnfw.shft.live":
            all(r.get("ok") and not any(r["mismatches"].values()) for r in results.values()),
        "every GRAN / SHFT track is audible and bounded (0.001 < peak <= 1.0), and grains start":
            all(r.get("ok") and all(0.001 < p <= 1.0 + 1e-6 for p in r["peaks"].values())
                and all(n > 0 for n in r["grains_started"].values()) for r in results.values()),
        "tracks on other filter types pass through bit-identical":
            all(r.get("ok") and r["others_untouched"] for r in results.values()),
    }
    return {"ok": all(checks.values()), "checks": checks,
            "numbers": {k: {kk: vv for kk, vv in v.items() if kk != "want"} for k, v in results.items()}}


# -- step 8: the Monomachine machines (v0.26, docs/mnm.md) ---------------------------------------

def mnm_words(k: int, knobs=None) -> dict:
    """frame slot -> word for the Monomachine machine K's eight knobs (0..127, default its
    own defaults), on PERC's eight parameter records (as page.c's mnm_knob reads them)"""
    from dnfw.mnm import machines as MM
    knobs = MM.DEFAULTS[MM.NAMES[k]] if knobs is None else knobs
    return {slot: PL.knob_word(x, top, lo) for (_rid, slot, lo, top), x in zip(PM.PARAMS, knobs)}


def _slim(run: dict) -> dict:
    """a run without the emulator's state (the Monomachine step keeps 16 runs: memory)"""
    run.pop("state", None)
    return run


def step_mnm(init, sound, machines, blocks) -> dict:
    """Each Monomachine machine (its own machine type, PERC's voice) on track 0, beside the
    next one on track 1, and with every knob up: every such track's buffer and state
    bit-exact to dnfw.perc.program run on the DSP's memory at PERC's entry, every block;
    audible and bounded; an untriggered track silent; the DSP budget in track order. (Their
    pitch is test_perc_live's, on the same program in the model.)"""
    from dnfw.mnm import machines as MM
    types = {k: typ for typ, k in PP.MNM_TYPES.items()}

    def frames(k, note=0x3C00, trig=(1,), knobs=None, other=None):
        def fb(b):
            others = {1: types[other]} if other is not None else None
            f = base_frame(sound, machines, t0=types[k], overrides=mnm_words(k, knobs), note=note,
                           trigger=b in trig, others=others, trigger_others=True)
            if other is not None:
                f.header(FR.NOTE, 1, note)               # the same note on track 1
                for slot, w in mnm_words(other).items():
                    f.param(1, slot, w)
            return f.to_bytes()
        return fb

    runs = {}
    for k, name in enumerate(MM.NAMES):
        t0 = time.perf_counter()
        runs[f"{name}"] = _slim(run_blocks(init, frames(k, other=(k + 1) % len(MM.NAMES)), blocks))
        runs[f"{name}_tops"] = _slim(run_blocks(init, frames(k, knobs=[127] * 8), blocks))
        print(f"    {name}: {round(time.perf_counter() - t0)} s", flush=True)
    runs["silent"] = _slim(run_blocks(init, frames(0, trig=()), blocks))
    # the budget: SID on tracks 0..3 at once; those whose cost fits PP.MNM_BUDGET in track
    # order play, the rest are silent
    sid = MM.NAMES.index("SID 6581")
    fits = PP.MNM_BUDGET // PP.MNM_COST["SID 6581"]

    def four(b):
        f = base_frame(sound, machines, t0=types[sid], overrides=mnm_words(sid), trigger=b == 1,
                       others={t: types[sid] for t in (1, 2, 3)}, trigger_others=True)
        for t in (1, 2, 3):
            for slot, w in mnm_words(sid).items():
                f.param(t, slot, w)
        return f.to_bytes()
    runs["budget"] = _slim(run_blocks(init, four, blocks))

    # v0.29: dynamic voice allocation -- each new note on a new slot (0, 1, 2, 3 at blocks
    # 1, 3, 5, 7), the older voices still sounding: the newest always plays, and once more
    # than fit, the oldest are the ones silenced (before, the first slots kept the budget)
    def dyn(b):
        f = base_frame(sound, machines, t0=types[sid], overrides=mnm_words(sid), trigger=b == 1,
                       others={t: types[sid] for t in (1, 2, 3)})
        for t in (1, 2, 3):
            for slot, w in mnm_words(sid).items():
                f.param(t, slot, w)
            if b == 1 + 2 * t:
                f.trigger(t)
        return f.to_bytes()
    dyn_blocks = max(blocks, 9)
    runs["dynamic"] = _slim(run_blocks(init, dyn, dyn_blocks))

    # v0.29: a voice whose sound has died away after the chain rests after
    # PP.MNM_QUIET_BLOCKS blocks -- no cost -- and its next note wakes it. The runner's AMP
    # never closes (no note-off), so the chain's silence is made right after track 0's amp
    # (its buffer zeroed there, as an AMP envelope that has closed would leave it, which is
    # what PERC's entry reads next block); the voice's own render, taken at the sample
    # machines' entry, is what the check reads after the wake
    REST_AT = PP.MNM_QUIET_BLOCKS + 4
    seen_cost = {}

    def rest_frame(b):
        return base_frame(sound, machines, t0=types[sid], overrides=mnm_words(sid),
                          trigger=b in (1, REST_AT)).to_bytes()

    def rest_hook(r):
        seen_cost[len(seen_cost)] = m2.word(r.state, PERC_L.md.mnm.scratch + PP.MNM_COSTS_OFF) or 0

    def hush(r):                                # after the amp: the chain's block silent
        if len(seen_cost) <= REST_AT - 1:
            buf = m2.word(r.state, PP.BUFFERS) or 0
            for k in range(BLOCK):
                m2.poke(r.state, buf + 4 * k, 0)
    rr = run_blocks(init, rest_frame, REST_AT + 3, extra_hooks={dsp.SMP_SW: rest_hook, AMP_RETURN: hush})
    rest_peak_after = max(V.peak(rr["perc"][b][0]["out"]) for b in (REST_AT, REST_AT + 1, REST_AT + 2)) \
        if rr["ok"] and all(0 in rr["perc"][b] for b in (REST_AT, REST_AT + 1, REST_AT + 2)) else 0.0
    rest_ok = rr["ok"] and seen_cost.get(REST_AT - 2) == 0 and seen_cost.get(2, 0) > 0 and rest_peak_after > 0.01
    rr.pop("state", None)
    ok_runs = all(r["ok"] for r in runs.values())
    exact = {k: perc_exact(r) for k, r in runs.items() if r["ok"]}
    peaks = {name: V.peak(perc_series(runs[name], 0)) if runs[name]["ok"] else None for name in MM.NAMES}
    budget = [V.peak(perc_series(runs["budget"], t)) if runs["budget"]["ok"] else None for t in range(4)]
    # still sounding at the end (a voice that writes over its own words falls silent after
    # its first block, and its model with it: v0.26 WIP)
    late = {name: V.peak(perc_series(runs[name], 0)[-4 * BLOCK:]) if runs[name]["ok"] else None
            for name in MM.NAMES}
    other = {name: V.peak(perc_series(runs[name], 1)) if runs[name]["ok"] else None for name in MM.NAMES}
    silent = perc_series(runs["silent"], 0)
    n = {"exact_voice_blocks_out_state_mismatches": exact, "peaks": peaks, "peaks_track1": other,
         "instructions_per_block": {k: round(r.get("instructions", 0) / max(blocks, 1))
                                    for k, r in runs.items() if r["ok"]},
         "wall_s": {k: r.get("wall_s") for k, r in runs.items()},
         "halts": {k: r.get("halt") for k, r in runs.items() if not r["ok"]}}
    checks = {
        "every run returns every block": ok_runs,
        "every Monomachine track's buffer and state, every block of every run, are bit-exact to "
        "dnfw.perc.program run on the DSP's memory at PERC's entry":
            ok_runs and all(v[0] > 0 and v[1] == 0 and v[2] == 0 for k, v in exact.items() if k != "silent")
            and exact.get("silent", (0, 1, 1))[1:] == (0, 0),
        "each machine sounds on track 0 and beside it on track 1 (peak > 0.005; VO-6's onset is 0.009)":
            all(v is not None and v > 0.005 for v in list(peaks.values()) + list(other.values())),
        "each machine is still sounding in the run's last four blocks (peak > 0.005)":
            all(v is not None and v > 0.005 for v in late.values()),
        "nothing is non-finite or above 4.0 in any buffer":
            ok_runs and all(math.isfinite(x) and abs(x) <= 4.0 for r in runs.values() for blk in r["perc"]
                            for v in blk.values() for x in v["out"]),
        "control: no trigger is silent (every sample 0)": bool(silent) and all(x == 0.0 for x in silent),
        f"the budget: of four SID tracks the first {fits} play, the rest are silent":
            None not in budget and all(v > 0.01 for v in budget[:fits]) and all(v == 0.0 for v in budget[fits:]),
    }
    dynr = runs["dynamic"]

    def dpk(b, t):
        return V.peak(dynr["perc"][b][t]["out"]) if dynr["ok"] and t in dynr["perc"][b] else 0.0
    newest = [max(dpk(1 + 2 * k, k), dpk(2 + 2 * k, k)) for k in range(4)]   # (a SID note's onset can fall in the next block)
    last = [dpk(dyn_blocks - 1, t) for t in range(4)]
    checks["v0.29, dynamic allocation: each new note sounds by the block after its own; at the end the newest " \
           f"{fits} play and the oldest are silent"] = (
        all(v > 0.01 for v in newest) and all(v > 0.01 for v in last[4 - fits:])
        and all(v == 0.0 for v in last[:4 - fits]))
    n["dynamic_newest_peaks"], n["dynamic_last_peaks"] = newest, last
    checks["v0.29: a voice whose sound has died away rests (no cost) and its next note wakes it"] = rest_ok
    n["rest_costs"] = {k: seen_cost.get(k) for k in (2, REST_AT - 2, REST_AT + 1)}
    n["rest_peak_after"] = rest_peak_after
    n["budget_peaks"] = budget
    n["late_peaks"] = late
    return {"ok": all(checks.values()), "checks": checks, "numbers": n, "runs": runs}


def step_filters_stock(snap, m2mach, m5: Image, stock: Image, sound, machines, blocks) -> dict:
    """Tracks 1-6 on the six stock filter types (0..5), no PING: every track buffer and
    the amp's input and output bit-identical between the modified image and stock."""
    def frames(b):
        f = base_frame(sound, machines, t0=1, others={t: 1 for t in range(1, 7)}, trigger=(b == 1),
                       trigger_others=True)
        for t, ft in enumerate(range(6), start=1):
            f.header(FR.FILTER, t, ft)
        return f.to_bytes()
    a = run_blocks(init_on(snap, m2mach, m5), frames, blocks)
    b = run_blocks(init_on(snap, m2mach, stock), frames, blocks)
    ok = a["ok"] and b["ok"]
    checks = {
        "the two runs return every block": ok,
        "stock filter types 0-5 (tracks 1-6): every track buffer bit-identical, modified image vs stock":
            ok and a["buffer_bits"] == b["buffer_bits"],
        "the amp stage's input and output on track 0 bit-identical":
            ok and [bits_of(x) for x in a["amp_in"]] == [bits_of(x) for x in b["amp_in"]]
            and [bits_of(x) for x in a["amp_out"]] == [bits_of(x) for x in b["amp_out"]],
    }
    return {"ok": all(checks.values()), "checks": checks,
            "numbers": {"halts": {k: r.get("halt") for k, r in (("mod", a), ("stock", b)) if not r["ok"]}}}


# -- step 5 -------------------------------------------------------------------------------------------

def step_frame(init, frames, blocks) -> dict:
    for fr in frames:
        if len(fr) != FR.FRAME_BYTES:
            raise SystemExit(f"a frame is {len(fr)} bytes, not {FR.FRAME_BYTES}")
    run = run_blocks(init, lambda b: frames[min(b, len(frames) - 1)], blocks)
    types = sorted({t for i in run["t5_inputs"] for t in i}) if run["ok"] else []
    exact = perc_exact(run) if run["ok"] else (0, -1, -1)
    checks = {"the run returns every block": run["ok"],
              "at least one track is type 5": bool(types),
              "every type-5 track is bit-exact to dnfw.perc.program": exact[0] > 0 and exact[1:] == (0, 0)}
    if any(fr[FR.TRIG_NOTE] & 1 for fr in frames):
        # a frame that triggers track 0: it must be heard at the amp's output
        checks["triggered: track 0 audible at the amp's output (peak > 0.02)"] = (
            run["ok"] and V.peak(run["amp_out"]) > 0.02)
    return {"ok": all(checks.values()), "checks": checks, "run": run,
            "numbers": {"type5_tracks": types, "exact": exact,
                        "inputs_last_block": run["t5_inputs"][-1] if run["ok"] and run["t5_inputs"] else None,
                        "amp_out_peak": V.peak(run["amp_out"]) if run["ok"] else None,
                        "halt": run.get("halt")}}


LANE_TABLE = 0x258EE8


def lane_fix_hooks() -> dict:
    """The shared G12 fixup in sharc_dn2_fixups handles the stock pan scatter.
    Diagnostic callers can retain this hook set without scaling M4 a second time."""
    return {}


def _tone(b: int, v: int, amp: float, left_only=False) -> tuple[list, list]:
    """a voice's test lanes for block B: two sines (L, R) of the voice's own pitches, AMP x LANE_LEVEL"""
    L = [amp * math.sin(2 * math.pi * (220 + 37 * v) * (32 * b + n) / 48000.0) for n in range(BLOCK)]
    R = [0.0] * BLOCK if left_only else [0.8 * amp * math.sin(2 * math.pi * (330 + 41 * v) * (32 * b + n) / 48000.0)
                                         for n in range(BLOCK)]
    return L, R


def run_mfx2(init, sound, machines, blocks, plan, feed=None, inject=None, warm=None, tempo=None, at_block=None):
    """v0.638: dnfw.mfx2 on the voices' stereo lanes (LANES + 256 v: L 32 floats, R 32), entered between
    the voices' call and the mixer's. At our entry (MFX2_SW): INJECT(b) -> {voice: (L, R)} written into
    those voices' lanes first (the effects' input, whatever the emulator's voices render), then every
    voice's lanes and the model (dnfw.mfx2.program.run_frame on the DSP's memory as it is there); where
    our tail jumps back (SITE + 3): the lanes and the state. WARM {voice: effect}: those voices' effects
    start cleared (their room zeroed, and the program's own params() and _init() run on the DSP's memory
    before the first block), so they are heard from block 0. TEMPO: the frame's tempo word (BPM x 120).
    AT_BLOCK(state, b) (0.648-t16): called at each entry first, before the injection and the model."""
    from dnfw.mfx2 import program as P2
    from dnfw.perc.dsl import Mem as _Mem, Prog as _Prog
    import gen_mfx2_asm as G2                     # noqa: PLC0415
    L = G2.layout()
    taps = []

    def stw(read):
        return [[read(L.state + P2.STATE_STRIDE * v + 4 * k) for k in range(64)] for v in range(16)]

    def lanes(read):
        return [[read(P2.LANES + 256 * v + 4 * k) for k in range(64)] for v in range(16)]

    def at_entry(r):
        st = r.state
        b = len(taps)
        if at_block:
            at_block(st, b)
        if b == 0 and warm:
            for v, kind in warm.items():
                room = L.bufs + P2.BUF_STRIDE * v
                for k in range(P2.CLEAR.get(kind, 0)):
                    m2.poke(st, room + 4 * k, 0)
                m0 = _Mem(lambda a, st=st: m2.word(st, a) or 0)
                p0 = _Prog("run", mem=m0)
                p0.i[4] = PP.RECORDS + PP.RECORD_STRIDE * v
                P2.params(p0, L.ch.C)
                p0.i[2] = L.state + P2.STATE_STRIDE * v
                P2._init(p0, L, kind)
                for a in sorted(m0.w):
                    m2.poke(st, a, m0.get(a))
        for v, (lv, rv) in (inject(b) if inject else {}).items():
            for k in range(BLOCK):
                m2.poke(st, P2.LANES + 256 * v + 4 * k, bits_of(lv[k]))
                m2.poke(st, P2.LANES + 256 * v + 128 + 4 * k, bits_of(rv[k]))
        mem = _Mem(lambda a, st=st: m2.word(st, a) or 0)
        before = lanes(lambda a, st=st: m2.word(st, a) or 0)
        p = P2.run_frame(L, mem)
        state_in = stw(lambda a, st=st: m2.word(st, a) or 0)
        taps.append({"before": before, "ftype": [frame_word(st, FR.FILTER + 2 * v) for v in range(16)],
                     "model": lanes(mem.get), "model_state": stw(mem.get), "writes": sorted(mem.w), "steps": p.steps,
                     "state_in": state_in,
                     "lane_table": [m2.word(st, LANE_TABLE + 4 * k) or 0 for k in range(32)]})

    def at_back(r):
        tap = taps[-1]
        if "after" in tap:
            return
        tap["after"] = lanes(lambda a: m2.word(r.state, a) or 0)
        tap["state"] = stw(lambda a: m2.word(r.state, a) or 0)

    def frames(b):
        pl = plan(b)
        f = base_frame(sound, machines, t0=4)                 # every voice MIDI: nothing rendered; INJECT feeds
        if tempo:
            f.put(216, tempo)
        for t, (ftype, words, trig) in pl.items():
            f.header(FR.MACHINE, t, 4)
            f.sound(t, words)
            f.header(FR.FILTER, t, ftype)
            if trig:
                f.trigger(t)
        for v in range(16):                  # each voice into its own track's slot (frame 0xa5a + 2v ->
            f.put(0xA5A + 2 * v, v)          # 0x257898: docs/link-research.md 7)
        return f.to_bytes()
    hooks = {dsp.MFX2_SW: at_entry, P2.RETURN: at_back, **lane_fix_hooks()}
    if feed:                                 # v0.637: {site: fn(runner, block)} after the deadline's clock reads
        for site, fn in feed.items():
            hooks[site] = lambda r, fn=fn: fn(r, len(taps) - 1)
    run = run_blocks(init, frames, blocks, extra_hooks=hooks)
    return run, taps


def _lr(rows):
    return [f32_of(w) for w in rows[:BLOCK]], [f32_of(w) for w in rows[BLOCK:]]


def step_mfx2(init, sound, machines, blocks) -> dict:
    """v0.638: the Monomachine effects on the voices' stereo lanes, held to the model bit for bit; each
    heard; ping-pong in stereo; MNM F+D; the clearing; the deadline; and the lanes reach the main mix."""
    from dnfw.mfx2 import program as P2
    from dnfw.perc import guard as G
    import gen_mfx2_asm as _G2                 # noqa: PLC0415
    G2L = _G2.layout()
    TEMPO = 300 * 120                          # v0.642: DTIM 0 (the chip's 1/64 beat) is 150 samples at 300 BPM
    echo = 150
    lively = {P2.CHORUS: mfx_settings(a=64, b=90, c=100, d=100, e=110, f=64, g=40, trig=True),
              P2.FLANGER: mfx_settings(a=30, b=127, c=90, d=127, e=110, f=30, trig=True),
              P2.PHASER: mfx_settings(a=70, b=100, c=80, d=100, e=20, f=90),
              P2.REVERB: mfx_settings(a=100, b=40, c=127, d=110, e=10, f=90),
              P2.MFILT: mfx_settings(a=20, b=50, c=30, d=100, e=10, f=60, g=64, h=110),
              # MNM DLY: DTIM 0, DSND 96 (ping-pong), DFB 60, DBAS 10, DWID 110; 0.648-t18: EQF 64, EQG 63 (flat),
              # SRR 0 (slot 70): the delay's own checks here (its EQ and SRR: _mfx2_mdly_eqsrr)
              P2.MDLY: mfx_settings(a=0, b=96, c=60, d=10, e=110, f=64, g=63, srr=0),
              # MNM F+D: FILT as above; page 2 DTIM 0 (slot 70), DFB 40 (79), PING ON (78)
              P2.MCHN: {**mfx_settings(a=20, b=80, c=30, d=60, e=10, f=60, g=64, h=110), 70: 0 << 8, 79: 40 << 8, 78: 0x100},
              P2.MCHN2: {**mfx_settings(a=0, b=127, c=0, d=0, e=0, f=0, g=64, h=64),
                         70: 0x007f, 77: 32 << 8, 78: 76 << 8, 75: 60 << 8, 79: 32 << 8}}
    # voice -> effect; 5 and 9..15 stock Multi-Mode (pass through); 8 MNM DLY from cold at block 2, the
    # image kept (DSND 32), cleared one 1,024-word slice a block (35 blocks, v0.642), then heard
    warm = {0: P2.CHORUS, 1: P2.FLANGER, 2: P2.PHASER, 3: P2.REVERB, 4: P2.MFILT, 6: P2.MDLY, 7: P2.MCHN, 10: P2.MCHN2}
    cold8 = mfx_settings(a=0, b=32, c=60, d=0, e=127, f=64, g=63, srr=0)      # 0.648-t18: EQ flat, SRR 0
    clear_blocks = -(-P2.CLEAR[P2.MDLY] // P2.SLICE)            # v0.642: 35 (17 until v0.641)
    start8 = 2
    run8 = start8 + clear_blocks + 1                           # its first block with the effect: 38
    n = max(26, run8 + 12)                                     # past its first echo and its second

    def plan(b, late=False):
        trig = b % 8 == 1
        pl = {v: (kind, lively[kind], trig) for v, kind in warm.items()}
        pl[5] = (0, mfx_settings(e=40), trig)
        pl[8] = (P2.MDLY if b >= start8 else 0, cold8, False)
        return pl

    def inject(b):
        out = {v: _tone(b, v, 0.3 * P2.LANE_LEVEL) for v in (0, 1, 2, 3, 4, 5, 9)}
        # the delays: a burst, blocks 0..1: centred into the ping-pongs (6, 7: v0.639, the owner's "ping
        # pong need[s] to be stereo, no exceptions"), on the left alone into voice 8 at its first two
        # blocks with the effect
        for v, at in ((6, 0), (7, 0), (8, run8), (10, 0)):
            if at <= b < at + 2:
                lv, _ = _tone(b, v, 0.5 * P2.LANE_LEVEL, left_only=True)
                out[v] = (lv, list(lv) if v in (6, 7) else [0.0] * BLOCK)
            else:
                out[v] = ([0.0] * BLOCK, [0.0] * BLOCK)
        return out
    run, taps = run_mfx2(init, sound, machines, n, plan, inject=inject, warm=warm, tempo=TEMPO)
    if not run["ok"] or len(taps) != n or any("after" not in x for x in taps):
        return {"checks": {"the effects' run returned every block": False},
                "numbers": {"why": run.get("halt") or f"{len(taps)} entries of {n}"}}
    out_bad = sum(1 for x in taps for v in range(16) for g, w in zip(x["after"][v], x["model"][v]) if g != w)
    st_bad = sum(1 for x in taps for v in range(16) for g, w in zip(x["state"][v], x["model_state"][v]) if g != w)

    def changed(v, blocks_):
        return max((abs(f32_of(g) - f32_of(w)) for x in blocks_ for g, w in zip(x["after"][v], x["before"][v])
                    if math.isfinite(f32_of(g)) and math.isfinite(f32_of(w))), default=0.0)
    heard = {v: round(changed(v, taps[1:]), 6) for v in warm}

    def first_on(v, side, start):             # the first block from START with a sample on SIDE (0 L, 1 R) past 1e-6
        for b in range(start, n):
            Lb, Rb = _lr(taps[b]["after"][v])
            if max(abs(x) for x in (Lb if side == 0 else Rb)) > 1e-6:
                return b
        return None
    # a centred burst: the two sides stay bit-identical (MNM F+D's filter treats them alike) until the
    # first echo, which comes on the left (more left than right), the second on the right
    def side_energy(v, b):
        Lb, Rb = _lr(taps[b]["after"][v])
        return sum(x * x for x in Lb), sum(x * x for x in Rb)

    def first_split(v):
        for b in range(n):
            Lb, Rb = _lr(taps[b]["after"][v])
            if any(a != c for a, c in zip(Lb, Rb)):
                return b
        return None
    b1, b2 = echo // BLOCK, (2 * echo) // BLOCK               # (want_echo(0), defined below, is b1)
    pp = {}
    for v in (6, 7):
        e1, e2 = side_energy(v, b1), side_energy(v, b2)
        pp[v] = (first_split(v), e1[0] > e1[1], e2[1] > e2[0])
    # 0.648-t18: from run8 + 3: SRR 0 is the Monomachine's 2 samples late, so the burst (blocks run8, run8 + 1) ends
    # 2 samples into run8 + 2; its echo, one DTIM (150 samples) later, is still want_echo(run8)'s block
    l8 = first_on(8, 0, run8 + 3)
    r8 = first_on(8, 1, 0)
    dry8 = all(taps[b]["after"][8] == taps[b]["before"][8] for b in range(run8))
    want_echo = lambda at: (32 * at + echo) // BLOCK                # noqa: E731
    table_ok = taps[0]["lane_table"] == [P2.LANES + 128 * k for k in range(32)]
    bound = 8 * P2.LANE_LEVEL
    checks = {
        "v0.638: the scatter's lane table (0x258EE8) holds our 32 lanes (LANES + 128 k: each voice's L then R)":
            table_ok,
        "every voice's lanes after the effects are the model's, bit for bit, every block": out_bad == 0,
        "the effects' state after them is the model's, every word": st_bad == 0,
        "BUG-08: bipolar Flt+Dly type 14 with cutoff and resonance matches the source DSP":
            heard[10] > 1e-5 and all(x["after"][10] == x["model"][10] for x in taps),
        "CHORUS, FLANGER, PHASER, REVERB, MNM FILT, MNM DLY, MNM F+D each change their voice's lanes":
            all(v > 1e-5 for v in heard.values()),
        "voices on stock filter types pass through bit-identical (5, 9, 11..15)":
            all(x["after"][v] == x["before"][v] for x in taps for v in (5, 9, *range(11, 16))),
        "v0.639, stereo ping-pong from a centred voice: MNM DLY (DSND 96) and MNM F+D (PING ON) keep a "
        "centred burst's two sides bit-identical until one DTIM later (150 samples at 300 BPM), where the "
        "first echo comes on the left, and the second, at two DTIMs, on the right":
            all(pp[v][0] == b1 and pp[v][1] and pp[v][2] for v in (6, 7)),
        f"MNM DLY from cold (voice 8, block {start8}): dry while its room is cleared ({clear_blocks} blocks of "
        f"{P2.SLICE} words), then with the image kept (DSND 32) a burst on the left comes back on the left "
        "alone, one DTIM later (0.648-t18: EQ flat, SRR 0: the burst itself 2 samples late, as the "
        "Monomachine's)": dry8 and l8 == want_echo(run8) and r8 is None,
        "every sample finite and within 8 x a voice's full scale in the lanes":
            all(math.isfinite(f32_of(g)) and abs(f32_of(g)) <= bound for x in taps for v in range(9) for g in x["after"][v]),
    }
    # the deadline: fed as if the effects' time were spent before voice 2's effect from block FORCE on:
    # voice 2 is left dry (its lanes as the scatter left them), its state as it entered, the skips
    # counted; every other voice still the model's, bit for bit
    FORCE, nf = 6, 12
    at = _after_emuclk("mfx2")

    def feed(r, b):
        # v0.640: the track the loop is on (X t; v0.637..v0.639's voice loop kept its count + 1 in W t, which
        # nothing writes now: fed by that, the check never fed the clock). Voice 2 is track 2's only voice
        t = m2.word(r.state, G2L.X["t"]) or 0
        if t == 2 and b >= FORCE:
            entry = m2.word(r.state, G.MFX_ENTRY) or 0
            r.state.uregs[fx.UREG_CODES["R8"]] = fx.Const((entry + 0x10000000) & 0xFFFFFFFF)
    fr, ftaps = run_mfx2(init, sound, machines, nf, plan, inject=inject, warm=warm, tempo=TEMPO,
                         feed={a: feed for a in at})
    okf = fr["ok"] and len(ftaps) == nf and all("after" in x for x in ftaps)
    skips = m2.word(fr["state"].state, G.MFX_SKIPS) if okf else None
    others_bad = sum(1 for x in ftaps for v in range(16) if v != 2 for g, w in zip(x["after"][v], x["model"][v])
                     if g != w) if okf else -1
    dry = okf and all(ftaps[b]["after"][2] == ftaps[b]["before"][2] and ftaps[b]["state"][2] == ftaps[b]["state_in"][2]
                      for b in range(FORCE, nf))
    early = okf and all(ftaps[b]["after"][2] == ftaps[b]["model"][2] for b in range(FORCE))
    checks.update({
        "the deadline reads the clock once per effect kind": len(at) == len(P2.OURS),
        f"fed past the deadline from block {FORCE}, voice 2 (PHASER) is left dry, its state kept, the skips "
        f"counted ({nf - FORCE}); before it, and every other voice throughout, the model's bit for bit":
            okf and dry and early and others_bad == 0 and skips == nf - FORCE,
    })
    # the lanes reach the main mix: a tone written into voice 0's left lane after our code (at the mixer's
    # call) changes the main mix's left (MIX_BUF, 0x268438) in that block (the emulator's main mix is only
    # sane in its first block: its stock effects go NaN after)
    mix = {}

    def at_mixer(tag):
        def h(r):
            if tag == "tone" and "done" not in mix:
                for k in range(BLOCK):
                    m2.poke(r.state, P2.LANES + 4 * k, bits_of(0.25 * math.sin(2 * math.pi * 1000 * k / 48000.0)))
                mix["done"] = True
        return h

    def at_end(tag):
        def h(r):
            mix.setdefault(tag, [f32_of(m2.word(r.state, 0x268438 + 4 * k) or 0) for k in range(64)])
        return h
    for tag in ("base", "tone"):
        mix.pop("done", None)
        run_blocks(init, lambda b: base_frame(sound, machines, t0=4).to_bytes(), 1,
                   extra_hooks={**lane_fix_hooks(), 0x1C3054: at_mixer(tag), 0x1C3105: at_end(tag)})
    dl = max((abs(a - b) for a, b in zip(mix.get("tone", [])[:BLOCK], mix.get("base", [])[:BLOCK])
              if math.isfinite(a) and math.isfinite(b)), default=0.0)
    checks["the lanes are what the main mix hears: a tone in voice 0's left lane after the effects changes the "
           "main mix's left in that block"] = dl > 1e-3
    tchecks, tnums = _mfx2_tracks(init, sound, machines)
    checks.update(tchecks)
    pchecks, pnums = _route_pre(init, sound, machines)
    checks.update(pchecks)
    tnums["pre"] = pnums
    cchecks, cnums = _route_clear(init, sound, machines)
    checks.update(cchecks)
    tnums["clear"] = cnums
    dchecks, dnums = _mfx2_dynamix(init, sound, machines)
    checks.update(dchecks)
    tnums["dynamix"] = dnums
    echecks, enums = _mfx2_mdly_eqsrr(init, sound, machines)
    checks.update(echecks)
    tnums["mdly_eqsrr"] = enums
    return {"ok": all(checks.values()), "checks": checks, "tracks": tnums,
            "numbers": {"heard": heard, "pingpong_left_right_quiet": pp, "want_echo_block": want_echo(0),
                        "cold": {"start": start8, "first_effect_block": run8, "first_left_echo": l8, "right": r8},
                        "out_mismatches": out_bad, "state_mismatches": st_bad, "main_mix_left_change": round(dl, 4),
                        "steps_first": taps[0]["steps"], "steps_max": max(x["steps"] for x in taps),
                        "forced": {"skips": skips, "others_bad": others_bad, "dry": dry, "early": early,
                                   "emuclk_reads": [hex(x) for x in at]}}}



def route_words(masks: dict, order=None) -> list:
    """v0.640: the ColdFire's route record (csrc/waverider/route.c): MASKS {source track: [targets]}"""
    from dnfw.mfx2 import program as P2
    m = [0] * 16
    for s_, ts in masks.items():
        for t in ts:
            m[s_] |= 1 << t
    if order is None:                          # sources first (by depth, as route.c's)
        order, done = [], set()
        while len(order) < 16:
            for t in range(16):
                if t not in done and all(s_ in done or s_ == t or not m[s_] >> t & 1 for s_ in range(16)):
                    order.append(t)
                    done.add(t)
                    break
    w = [P2.ROUTE_MAGIC << 16 | 1] + [0] * (P2.ROUTE_WORDS - 1)
    for t in range(16):
        w[P2.ROUTE_MASKS + t // 2] |= m[t] << (16 * (t & 1))
    for i, t in enumerate(order):
        w[P2.ROUTE_ORDER + i // 4] |= t << (8 * (i & 3))
    w[-1] = sum(w[:-1]) & 0xFFFFFFFF
    return w


def _mfx2_dynamix(init, sound, machines):
    """0.648-t16: MnM Dynamix (dnfw.mfx2 DYNAMIX, filter type 15) on voices 11, 12 and 13, the assembled code held to
    the model (dnfw.mfx2.program.run_frame on the DSP's memory there) bit for bit, lanes and state, every block: 11
    compressing hard (THRS 40, RAT 100, ATK 20, GAIN 30), 12 the fastest limiter at its loudest (ATK REL THRS RMS 0,
    RAT GAIN INP 127) on a full-scale tone, 13 the slowest (ATK REL THRS RMS 127) at half MIX and INP 1 on a quiet
    one. Every other voice passes as it came. Then its tables' magic word cleared at block 3 (tables not loaded):
    from that block its tracks pass dry, as the model says."""
    from dnfw.mfx2 import program as P2
    import gen_mfx2_asm as G2                     # noqa: PLC0415
    L = G2.layout()
    sets = {11: mfx_settings(a=20, b=60, c=40, d=127, e=100, f=30, g=0, h=64),
            12: mfx_settings(a=0, b=0, c=0, d=127, e=127, f=127, g=0, h=127),
            13: mfx_settings(a=127, b=127, c=127, d=64, e=64, f=64, g=127, h=1)}
    amps = {11: 0.3, 12: 1.0, 13: 0.05, 5: 0.3}
    n, nm, cut = 24, 8, 3

    def plan(b):
        trig = b % 8 == 1
        pl = {v: (P2.DYNAMIX, st, trig) for v, st in sets.items()}
        pl[5] = (0, mfx_settings(e=40), trig)        # a stock filter type: passes
        return pl

    def inject(b):
        return {v: _tone(b, v, a * P2.LANE_LEVEL) for v, a in amps.items()}

    def held(taps_):
        return sum(1 for x in taps_ for v in range(16) for g, w in zip(x["after"][v], x["model"][v]) if g != w), \
            sum(1 for x in taps_ for v in range(16) for g, w in zip(x["state"][v], x["model_state"][v]) if g != w)
    run, taps = run_mfx2(init, sound, machines, n, plan, inject=inject, warm={v: P2.DYNAMIX for v in sets})
    if not run["ok"] or len(taps) != n or any("after" not in x for x in taps):
        return ({"T16 MnM Dynamix: the effects' run returned every block": False},
                {"why": run.get("halt") or f"{len(taps)} entries of {n}"})
    out_bad, st_bad = held(taps)
    level = L.dx.level
    heard = {v: max(abs(f32_of(g) - f32_of(w)) for x in taps[1:] for g, w in zip(x["after"][v], x["before"][v]))
             for v in sets}
    peak = max(abs(f32_of(g)) for x in taps for v in sets for g in x["after"][v])
    finite = all(math.isfinite(f32_of(g)) for x in taps for v in sets for g in x["after"][v])
    others = [v for v in range(16) if v not in sets]

    def magic_off(st, b):
        if b == cut:
            m2.poke(st, L.dx.magic, 0)
    mrun, mtaps = run_mfx2(init, sound, machines, nm, plan, inject=inject, warm={v: P2.DYNAMIX for v in sets},
                           at_block=magic_off)
    mok = mrun["ok"] and len(mtaps) == nm and all("after" in x for x in mtaps)
    m_out, m_st = held(mtaps) if mok else (-1, -1)
    dry = mok and all(mtaps[b]["after"][v] == mtaps[b]["before"][v] for b in range(cut, nm) for v in sets)
    wet = mok and all(mtaps[b]["after"][v] != mtaps[b]["before"][v] for b in range(1, cut) for v in (11, 12))
    checks = {
        "T16 MnM Dynamix on voices 11..13 (a hard compressor; the fastest limiter at its loudest on a full-scale "
        "tone; the slowest at INP 1 on a quiet one): every block's lanes the model's, bit for bit, and its state, "
        "every word": out_bad == 0 and st_bad == 0,
        "T16 MnM Dynamix changes each of its voices' lanes": all(h > 1e-6 for h in heard.values()),
        f"T16 MnM Dynamix: every sample finite and within the lane's full scale ({level:.4f}; peak {peak:.4f})":
            finite and peak <= level * (1 + 2 ** -22),
        "T16 every voice not on MnM Dynamix passes as it came (a stock filter type, MIDI)":
            all(x["after"][v] == x["before"][v] for x in taps for v in others),
        f"T16 MnM Dynamix with its tables' magic word cleared at block {cut}: its tracks pass dry from that block "
        "(heard before it), lanes and state the model's throughout": mok and dry and wet and m_out == 0 and m_st == 0,
    }
    return checks, {"out_mismatches": out_bad, "state_mismatches": st_bad, "heard": {str(k): round(v, 6) for k, v in heard.items()},
                    "peak": round(peak, 6), "level": level, "magic_off": {"out_mismatches": m_out, "state_mismatches": m_st,
                                                                          "dry_from_cut": dry, "wet_before": wet},
                    "steps_max": max(x["steps"] for x in taps)}


def _mfx2_mdly_eqsrr(init, sound, machines):
    """0.648-t18: MNM DLY's EQ and SRR (dnfw.mfx2.mnmeqsrr; mfx2e.asm, its own code in L2) on voices 11, 12 and 13, the
    assembled code held to the model (dnfw.mfx2.program.run_frame on the DSP's memory there) bit for bit, lanes and
    state, every block: 11 at MNM DLY's start (EQF 64 EQG 64 SRR 0), 12 every knob at its top (EQF EQG SRR 127, INP
    127: x3.94) on a full-scale tone, 13 EQF, EQG and SRR jumping every block (as parameter locks do: up and down,
    0 and 127 among them) at DFB 127. Every other voice passes as it came. Then its tables' magic word cleared at
    block 3 (the table chunk without them): from that block the EQ and SRR are left out and the delay runs as before,
    as the model says."""
    from dnfw.mfx2 import program as P2
    import gen_mfx2_asm as G2                     # noqa: PLC0415
    L = G2.layout()
    jumps = (0, 127, 64, 1, 126, 33, 99, 0, 127, 2, 80, 127, 0, 63, 64, 17, 127, 0, 90, 5, 127, 127, 0, 45)

    def sets(b):
        j = jumps[b % len(jumps)]
        k = jumps[(b * 7 + 3) % len(jumps)]
        m = jumps[(b * 5 + 11) % len(jumps)]
        return {11: mfx_settings(a=64, b=32, c=28, d=0, e=127, f=64, g=64, h=64, srr=0),
                12: mfx_settings(a=0, b=96, c=100, d=127, e=127, f=127, g=127, h=127, srr=127),
                13: mfx_settings(a=1, b=127, c=127, d=40, e=90, f=j, g=k, h=90, srr=m)}
    amps = {11: 0.3, 12: 1.0, 13: 0.5, 5: 0.3}
    n, nm, cut = 24, 8, 3

    def plan(b):
        trig = b % 8 == 1
        pl = {v: (P2.MDLY, st, trig) for v, st in sets(b).items()}
        pl[5] = (0, mfx_settings(e=40), trig)        # a stock filter type: passes
        return pl

    def inject(b):
        return {v: _tone(b, v, a * P2.LANE_LEVEL) for v, a in amps.items()}

    def held(taps_):
        return sum(1 for x in taps_ for v in range(16) for g, w in zip(x["after"][v], x["model"][v]) if g != w), \
            sum(1 for x in taps_ for v in range(16) for g, w in zip(x["state"][v], x["model_state"][v]) if g != w)
    warm = {v: P2.MDLY for v in (11, 12, 13)}
    run, taps = run_mfx2(init, sound, machines, n, plan, inject=inject, warm=warm)
    if not run["ok"] or len(taps) != n or any("after" not in x for x in taps):
        return ({"T18 MNM DLY's EQ and SRR: the effects' run returned every block": False},
                {"why": run.get("halt") or f"{len(taps)} entries of {n}"})
    out_bad, st_bad = held(taps)
    bound = 8 * P2.LANE_LEVEL
    heard = {v: max(abs(f32_of(g) - f32_of(w)) for x in taps[1:] for g, w in zip(x["after"][v], x["before"][v]))
             for v in warm}
    peak = max(abs(f32_of(g)) for x in taps for v in warm for g in x["after"][v])
    finite = all(math.isfinite(f32_of(g)) for x in taps for v in warm for g in x["after"][v])
    sfinite = all(math.isfinite(f32_of(w)) for x in taps for v in warm for w in x["state"][v][38:53])
    others = [v for v in range(16) if v not in warm]

    def magic_off(st, b):
        if b == cut:
            m2.poke(st, L.eqs.magic, 0)
    mrun, mtaps = run_mfx2(init, sound, machines, nm, plan, inject=inject, warm=warm, at_block=magic_off)
    mok = mrun["ok"] and len(mtaps) == nm and all("after" in x for x in mtaps)
    m_out, m_st = held(mtaps) if mok else (-1, -1)
    same_before = mok and all(mtaps[b]["after"][v] == taps[b]["after"][v] for b in range(cut) for v in warm)
    apart_after = mok and all(any(mtaps[b]["after"][v] != taps[b]["after"][v] for b in range(cut, nm)) for v in (12, 13))
    checks = {
        "T18 MNM DLY's EQ and SRR (mfx2e.asm) on voices 11..13 (its start values; every knob at its top on a "
        "full-scale tone at INP 127; EQF, EQG and SRR jumping every block): every block's lanes the model's, bit "
        "for bit, and its state, every word": out_bad == 0 and st_bad == 0,
        "T18 MNM DLY with its EQ and SRR changes each of its voices' lanes": all(h > 1e-6 for h in heard.values()),
        f"T18 MNM DLY's EQ and SRR: every sample finite and within 8 x a voice's full scale ({bound:.4f}; peak "
        f"{peak:.4f}), and their state words finite": finite and sfinite and peak <= bound * (1 + 2 ** -22),
        "T18 every voice not on MNM DLY passes as it came (a stock filter type, MIDI)":
            all(x["after"][v] == x["before"][v] for x in taps for v in others),
        f"T18 MNM DLY with its EQ and SRR tables' magic word cleared at block {cut}: the same as with them before "
        "that block, from it the EQ and SRR left out (the delay as before), lanes and state the model's throughout":
            mok and m_out == 0 and m_st == 0 and same_before and apart_after,
    }
    return checks, {"out_mismatches": out_bad, "state_mismatches": st_bad,
                    "heard": {str(k): round(v, 6) for k, v in heard.items()}, "peak": round(peak, 6),
                    "magic_off": {"out_mismatches": m_out, "state_mismatches": m_st, "same_before": same_before,
                                  "apart_after": apart_after},
                    "steps_max": max(x["steps"] for x in taps)}


def _mfx2_tracks(init, sound, machines):
    """v0.640: one effect a TRACK (its voices summed onto one carrier), ROUTE AUDIO TO (a source's audio
    into its targets', and silent itself), the FX machine (silent of its own), the guard (a NaN into a
    track's voices: wiped, counted, never on), the READY gate (no tables: no effect). Every block's lanes
    and state held to the model (dnfw.mfx2.program.run_frame on the DSP's memory there) bit for bit."""
    from dnfw.mfx2 import program as P2
    from dnfw.perc.dsl import Mem as _Mem
    import gen_mfx2_asm as G2                     # noqa: PLC0415
    from dnfw.mfx import fxmachine as FXM
    L = G2.layout()
    X = L.X
    n = 14
    # voice -> track: 0..3 track 0 (CHORUS, four voices), 4 track 1 (FLANGER), 5 track 2 (PHASER), 6 track 3
    # (stock filter: the source), 7 track 4 (the FX machine, REVERB), 8 track 5 (MNM DLY), 9..15 tracks 6..12
    trk = {0: 0, 1: 0, 2: 0, 3: 0, 4: 1, 5: 2, 6: 3, 7: 4, 8: 5, **{v: v - 3 for v in range(9, 16)}}
    fxk = {0: P2.CHORUS, 1: P2.FLANGER, 2: P2.PHASER, 4: P2.REVERB, 5: P2.MDLY}
    sets = {P2.CHORUS: mfx_settings(a=64, b=90, c=100, d=100, e=110, f=64, g=40, h=90),
            P2.FLANGER: mfx_settings(a=30, b=127, c=0, d=127, e=110, f=30, h=64),
            P2.PHASER: mfx_settings(a=70, b=100, c=80, d=100, e=20, f=90, h=100),
            P2.REVERB: mfx_settings(a=100, b=40, c=127, d=110, e=10, f=90, h=64),
            P2.MDLY: mfx_settings(a=1, b=96, c=60, d=10, e=110)}
    rec = route_words({3: [2, 4]})
    NAN_AT, ROUTE_FROM = 6, 2
    taps = []

    def lanes(read):
        return [[read(P2.LANES + 256 * v + 4 * k) for k in range(64)] for v in range(16)]

    def stw(read):
        return [[read(L.state + P2.STATE_STRIDE * t + 4 * k) for k in range(64)] for t in range(16)]

    def xw(read):
        return {k: read(X[k]) for k in ("nfx", "nrt", "nblown", "ngather")}

    def at_entry(r):
        st, b = r.state, len(taps)
        if b == 0:                                 # the effects' rooms cleared: heard from block 0
            for t in fxk:
                for k in range(P2.CLEAR.get(fxk[t], 0)):
                    m2.poke(st, L.bufs + P2.BUF_STRIDE * t + 4 * k, 0)
        for k, w in enumerate(rec if b >= ROUTE_FROM else [0] * P2.ROUTE_WORDS):
            m2.poke(st, L.routes + 4 * k, w)
        for v in range(16):
            if v == 7:                             # v0.642: the FX machine's voice: its lanes as the scatter
                continue                           # wrote them (its chain's, of its zeroed block and what came in)
            lv, rv = _tone(b, v, 0.3 * P2.LANE_LEVEL)
            if v == 1 and b == NAN_AT:
                lv = [float("nan")] * BLOCK
            for k in range(BLOCK):
                m2.poke(st, P2.LANES + 256 * v + 4 * k, bits_of(lv[k]))
                m2.poke(st, P2.LANES + 256 * v + 128 + 4 * k, bits_of(rv[k]))
        mem = _Mem(lambda a, st=st: m2.word(st, a) or 0)
        before, x0 = lanes(lambda a, st=st: m2.word(st, a) or 0), xw(lambda a, st=st: m2.word(st, a) or 0)
        P2.run_frame(L, mem)
        taps.append({"before": before, "model": lanes(mem.get), "model_state": stw(mem.get), "x0": x0,
                     "x1": xw(mem.get), "car": [mem.get(L.A["CAR"] + 4 * t) for t in range(16)]})

    def at_back(r):
        if taps and "after" not in taps[-1]:
            taps[-1]["after"] = lanes(lambda a: m2.word(r.state, a) or 0)
            taps[-1]["state"] = stw(lambda a: m2.word(r.state, a) or 0)

    def at_zero(r):                               # v0.642: stock's sends have run; the routing is next
        if taps and "at_zero" not in taps[-1]:
            taps[-1]["at_zero"] = lanes(lambda a: m2.word(r.state, a) or 0)
            taps[-1]["zmask"] = m2.word(r.state, X["zmask"]) or 0

    def zero_back(r):
        if taps and "zeroed" not in taps[-1]:
            taps[-1]["zeroed"] = lanes(lambda a: m2.word(r.state, a) or 0)
            taps[-1]["zmask_after"] = m2.word(r.state, X["zmask"]) or 0

    def frames(b):
        f = base_frame(sound, machines, t0=4)
        for v in range(16):
            t = trk[v]
            kind = fxk.get(t, 0)
            f.header(FR.MACHINE, v, FXM.FX_TYPE if t == 4 else 4)
            f.sound(v, sets.get(kind, mfx_settings(e=40)))
            f.header(FR.FILTER, v, kind)
            f.put(0xA5A + 2 * v, t)
        f.trigger(b % 4)                          # track 0's notes go round its four voices
        if b % 8 == 1:
            for v in (4, 5, 6, 7, 8):
                f.trigger(v)
        return f.to_bytes()
    run = run_blocks(init, frames, n, extra_hooks={dsp.MFX2_SW: at_entry, P2.RETURN: at_back, dsp.MFX2Z_SW: at_zero,
                                                   P2.ZERO_RETURN: zero_back, **lane_fix_hooks()})
    good = run["ok"] and len(taps) == n and all("after" in x and "zeroed" in x for x in taps)
    if not good:
        return {"v0.640, tracks: the run returned every block": False}, {"why": run.get("halt")}
    out_bad = sum(1 for x in taps for v in range(16) for g, w in zip(x["after"][v], x["model"][v]) if g != w)
    st_bad = sum(1 for x in taps for t in range(16) for g, w in zip(x["state"][t], x["model_state"][t]) if g != w)
    d = [{k: (x["x1"][k] - x["x0"][k]) & 0xFFFFFFFF for k in x["x0"]} for x in taps]
    fin = all(math.isfinite(f32_of(g)) for x in taps for v in range(16) for g in x["after"][v])
    car0 = [x["car"][0] for x in taps]
    others_zero = all(all(g in (0, 0x80000000) for g in x["after"][v]) for x in taps for v in range(4) if v != x["car"][0])
    # v0.643 (owner, 2026-11-26: only the last track in a chain feeds the master FX): our pass zeroes the source's
    # lanes, so stock's sends read zeros there (at the routing's entry every voice's lanes are what our pass left);
    # still marked, and zero_program zeroes exactly the marked voices there, before the routing
    src_zero = all(all(g in (0, 0x80000000) for g in x["zeroed"][6]) for x in taps[ROUTE_FROM:])
    src_silent = all(x["at_zero"] == x["after"] for x in taps) and \
        all(all(g in (0, 0x80000000) for g in x["at_zero"][6]) for x in taps[ROUTE_FROM:])
    marked = all(x["zmask"] == (1 << 6 if b >= ROUTE_FROM else 0) and x["zmask_after"] == 0
                 for b, x in enumerate(taps))
    only_marked = all(x["zeroed"][v] == x["at_zero"][v] for x in taps for v in range(16) if not (x["zmask"] >> v) & 1)
    fx_quiet = all(max(abs(f32_of(g)) for g in x["after"][7]) < 1e-6 for x in taps[:ROUTE_FROM])
    blk7 = m2.word(run["state"].state, V.TRACK_BUFFERS + 4 * 7) if run.get("state") else None
    fx_zeroed = blk7 is not None and all((m2.word(run["state"].state, blk7 + 4 * k) or 0) in (0, 0x80000000)
                                         for k in range(BLOCK))
    checks = {
        "v0.640, tracks: every voice's lanes and every track's effect state are the model's, bit for bit, every block":
            out_bad == 0 and st_bad == 0,
        "v0.640: one effect a track, not a voice: CHORUS's track of four voices runs it once a block (five "
        "effect tracks, five runs, every block)": all(x["nfx"] == 5 for x in d),
        "v0.640: the track's other voices are summed onto its carrier (their lanes zero after)": others_zero,
        "v0.640, ROUTE AUDIO TO: track 4 into 3 and 5 (two routes a block once the record is in), the "
        "source silent itself": all(x["nrt"] == 0 for x in d[:ROUTE_FROM]) and all(x["nrt"] == 2 for x in d[ROUTE_FROM:])
            and src_zero,
        "v0.643, a routed track sends nothing to the master FX: its lanes are zero when stock's FX sends read "
        "them (every voice's lanes there as our pass left them), it alone is marked, and the zeroing before "
        "the routing zeroes it and nothing else": src_silent and marked and only_marked,
        "v0.640, the FX machine: silent of its own (nothing out before the route; v0.642: its block zeroed "
        "after our pass, so nothing goes round; what is routed in is heard: the pre-chain check)": fx_quiet and fx_zeroed,
        "v0.640, the guard: a NaN into a track's voice is wiped and counted, every sample out finite":
            fin and d[NAN_AT]["nblown"] >= 1,
    }
    nums = {"out_bad": out_bad, "state_bad": st_bad, "deltas": d, "carrier0": car0}
    # READY not set: no effect runs, every voice's lanes as they came
    ready = {"n": 0}

    def unready(r):
        if ready["n"] == 0:
            m2.poke(r.state, PL.layout().md.ready, 0)
        ready["n"] += 1
    taps.clear()
    run2 = run_blocks(init, frames, 2, extra_hooks={dsp.MFX2_SW: lambda r: (unready(r), at_entry(r)), P2.RETURN: at_back,
                                                    **lane_fix_hooks()})
    ok2 = run2["ok"] and len(taps) == 2 and all("after" in x for x in taps)
    checks["v0.640: before the tables are whole (READY not set) no effect runs, whatever the tracks' filters"] = (
        ok2 and all(((x["x1"]["nfx"] - x["x0"]["nfx"]) & 0xFFFFFFFF) == 0 for x in taps)
        and all(x["after"][v] == x["model"][v] for x in taps for v in range(16)))
    return checks, nums


def _route_clear(init, sound, machines):
    """Release an already sounding FX voice while routed, then give that voice
    to a stock synth without triggering it. Compare a deliberate note on the
    same synth and an otherwise identical run without routing."""
    from dnfw.mfx2 import program as P2
    from dnfw.waverider import dsp

    layout = P2.dsp_layout()
    first_route, release, last_route, clear, intentional, end = 2, 5, 6, 8, 13, 18

    def frame(b):
        f = base_frame(sound, machines, t0=P2.FX_TYPE if b < clear else 1, overrides={85: 0})
        for voice in range(16):
            f.header(FR.FILTER, voice, 0)
            f.put(0xA5A + 2 * voice, voice)  # one voice per track
        if b in (0, intentional):
            f.trigger(0, masks=(34, 38))    # note-on and filter trigger
        if b == 0:
            f.trigger(6, masks=(34, 38))
        if b == release:
            f.trigger(0, masks=(36, 40))    # stock amp and filter gate-off
        return f.to_bytes()

    def capture(routed):
        samples = []
        def in_mixer(r):
            b = len(samples)
            active = routed and first_route <= b <= last_route
            for k, word in enumerate(route_words({6: [0]} if active else {})):
                m2.poke(r.state, layout.routes + 4 * k, word)
            samples.append(None)
        def after_mixer(r):
            if samples[-1] is None:
                samples[-1] = m2.floats(r.state, P2.LANES, 64)
        run_blocks(init, frame, end, extra_hooks={dsp.MFX2_SW: in_mixer, P2.RETURN: after_mixer})
        return samples

    routed, control = capture(True), capture(False)
    complete = all(len(run) == end and all(block is not None and all(math.isfinite(v) for v in block)
                                           for block in run) for run in (routed, control))
    checks = {"stopped clear: all receiver samples captured and finite with and without routing": complete}
    if not complete:
        return checks, {"captured_blocks": [len(routed), len(control)]}
    def maximum(blocks):
        return max(abs(v) for block in blocks for v in block)

    floor = 0.5 / 32767
    silent = [maximum(run[clear:intentional]) for run in (routed, control)]
    notes = [maximum(run[intentional:]) for run in (routed, control)]
    difference = max(abs(x - y) for a, b in zip(routed[intentional:], control[intentional:]) for x, y in zip(a, b))
    checks["note before routing, real gate-off, then FX cleared to synth: no voice at PCM16 output resolution"] = (
        max(silent) < floor)
    checks["a subsequent intentional stock note sounds at the same level and shape as its unrouted control"] = (
        min(notes) > 1e-3 and difference < floor)
    return checks, {"clear_peaks": silent, "note_peaks": notes, "note_max_difference": difference}


def _route_pre(init, sound, machines, n=9):
    """v0.642 (owner, 2026-11-25: "The routed audio needs to join before the chain. That way, it shares the
    effects on the track it's routed to. Pre"): track 6 (its lanes a tone at our entry, standing in for any
    source) routed to track 0 (the FX machine, a note at block 0) and track 4 (MIDI, a note at block 0: nothing
    renders either), from block ROUTE_FROM. Each block: ping.asm (its inject, then the track loop) held to the
    model (dnfw.mfx.program.run_frame on the DSP's memory at its entry) bit for bit, our pass likewise (lanes,
    state, INJ, the injection words); what came in is in the targets' blocks before the chain, heard in their
    lanes after stock's own chain and scatter, never twice (the blocks nothing renders are zeroed first); the
    control run (no route) leaves both targets silent"""
    from dnfw.mfx import program as MX, fxmachine as FXM
    from dnfw.mfx2 import program as P2
    from dnfw.perc.dsl import Mem as _Mem
    L2 = P2.dsp_layout()
    LX = MX.layout()
    X = L2.X
    SRC, TGTS, ROUTE_FROM = 6, (0, 4), 2

    def one(routed):
        taps = []

        def blocks(st):
            ptr = [m2.word(st, V.TRACK_BUFFERS + 4 * v) or 0 for v in range(16)]
            return ptr, [[m2.word(st, ptr[v] + 4 * k) or 0 for k in range(BLOCK)] for v in range(16)]

        def inj(read):
            return [[read(P2.injection_address(u) + 4 * k) for k in range(BLOCK)] for u in range(16)]

        def words(read):
            return {k: read(X[k]) for k in ("injm", "ninj", "nstale", *(f"injv{u}" for u in TGTS),
                                            *(f"sa{u}" for u in TGTS), *(f"sb{u}" for u in TGTS))}

        def stock_amp(st):
            return [m2.word(st, P2.AMP_STATE + 4 * k) or 0 for k, _ in P2.AMP_HOLD]

        def at_ping(r):
            st = r.state
            ptr, before = blocks(st)
            mem = _Mem(lambda a, st=st: m2.word(st, a) or 0)
            w0 = words(mem.get)
            MX.run_frame(LX, mem)
            taps.append({"amp_before": stock_amp(st), "ptr": ptr, "ping_in": before, "ping_model": [[mem.get(ptr[v] + 4 * k) for k in range(BLOCK)]
                                                                       for v in range(16)],
                         "w_ping_in": w0, "w_ping_model": words(mem.get)})

        def at_resume(r):
            if taps and "ping_out" not in taps[-1]:
                taps[-1]["amp_in_chain"] = stock_amp(r.state)
                taps[-1]["ping_out"] = blocks(r.state)[1]
                taps[-1]["w_ping_out"] = words(lambda a: m2.word(r.state, a) or 0)

        def at_entry(r):
            if not taps or "entry" in taps[-1]:
                return
            st, b = r.state, len(taps) - 1
            tap = taps[-1]
            for k, w in enumerate(route_words({SRC: list(TGTS)}) if routed and b >= ROUTE_FROM else [0] * P2.ROUTE_WORDS):
                m2.poke(st, L2.routes + 4 * k, w)
            lv, rv = _tone(b, SRC, 0.3 * P2.LANE_LEVEL)
            for k in range(BLOCK):
                m2.poke(st, P2.LANES + 256 * SRC + 4 * k, bits_of(lv[k]))
                m2.poke(st, P2.LANES + 256 * SRC + 128 + 4 * k, bits_of(rv[k]))
            tap["entry"] = [[m2.word(st, P2.LANES + 256 * v + 4 * k) or 0 for k in range(64)] for v in range(16)]
            tap["chain_out"] = blocks(st)[1]
            mem = _Mem(lambda a, st=st: m2.word(st, a) or 0)
            P2.run_frame(L2, mem)
            tap["model"] = [[mem.get(P2.LANES + 256 * v + 4 * k) for k in range(64)] for v in range(16)]
            tap["inj_model"], tap["w_model"] = inj(mem.get), words(mem.get)
            tap["blk_model"] = [[mem.get(tap["ptr"][v] + 4 * k) for k in range(BLOCK)] for v in range(16)]

        def at_back(r):
            if taps and "entry" in taps[-1] and "after" not in taps[-1]:
                st = r.state
                tap = taps[-1]
                tap["amp_after_mix"] = stock_amp(st)
                tap["after"] = [[m2.word(st, P2.LANES + 256 * v + 4 * k) or 0 for k in range(64)] for v in range(16)]
                tap["inj"], tap["w"] = inj(lambda a: m2.word(st, a) or 0), words(lambda a: m2.word(st, a) or 0)
                tap["blk"] = blocks(st)[1]

        def frames(b):
            f = base_frame(sound, machines, t0=4)
            for v in range(16):
                f.header(FR.MACHINE, v, FXM.FX_TYPE if v == 0 else 4)
                f.header(FR.FILTER, v, 0)
                f.put(0xA5A + 2 * v, v)
            if b == 0:
                for v in TGTS:
                    f.trigger(v)
            return f.to_bytes()
        run = run_blocks(init, frames, n, extra_hooks={dsp.PING_SW: at_ping, LOOP_RESUME: at_resume,
                                                       dsp.MFX2_SW: at_entry, P2.RETURN: at_back, **lane_fix_hooks()})
        good = run["ok"] and len(taps) == n and all("after" in x and "ping_out" in x for x in taps)
        return good, taps, run.get("halt")
    ok_r, taps, why = one(True)
    ok_c, ctl, why_c = one(False)
    if not (ok_r and ok_c):
        return {"v0.642, pre-chain routing: the runs returned every block": False}, {"why": why, "why_control": why_c}
    ping_bad = sum(1 for x in taps + ctl for v in range(16) for g, w in zip(x["ping_out"][v], x["ping_model"][v]) if g != w)
    ping_w_bad = sum(1 for x in taps + ctl if x["w_ping_out"] != x["w_ping_model"])
    pass_bad = sum(1 for x in taps + ctl for v in range(16) for g, w in zip(x["after"][v], x["model"][v]) if g != w)
    inj_bad = sum(1 for x in taps + ctl for u in range(16) for g, w in zip(x["inj"][u], x["inj_model"][u]) if g != w)
    w_bad = sum(1 for x in taps + ctl if x["w"] != x["w_model"])
    blk_bad = sum(1 for x in taps + ctl for v in range(16) for g, w in zip(x["blk"][v], x["blk_model"][v]) if g != w)

    def peak(rows):
        return max((abs(f32_of(g)) for g in rows), default=0.0)
    # what came in: in a target's block after ping's inject = what was in it (zeroed: nothing rendered it) + INJ
    came = []
    for b in range(ROUTE_FROM + 1, n):
        prev = taps[b - 1]
        for u in TGTS:
            came.append([f32_of(g) for g in taps[b]["ping_out"][u]] == [f32_of(w) for w in prev["inj"][u]]
                        and peak(prev["inj"][u]) > 1e-3)
    heard = {u: [round(peak(taps[b]["entry"][u]), 6) for b in range(n)] for u in TGTS}
    quiet = {u: [round(peak(ctl[b]["entry"][u]), 6) for b in range(n)] for u in TGTS}
    stale = taps[-1]["w"]["nstale"] - taps[ROUTE_FROM]["w"]["nstale"]
    # (2026-11-25, e5: the FX machine's voice on track 1 is not silent here without a route: stock's chain
    # makes about 0.002 of its zeroed block once the amp opens, in the emulator. So what is held is the
    # difference the route makes, each target, and MIDI's silence without it)
    moved = {u: max((abs(f32_of(g) - f32_of(w)) for b in range(ROUTE_FROM + 1, n)
                     for g, w in zip(taps[b]["entry"][u], ctl[b]["entry"][u])), default=0.0) for u in TGTS}
    forced_amp = [w for _, w in P2.AMP_HOLD]
    held = taps[ROUTE_FROM + 1:]
    checks = {
        "routed FX carrier: the stock chain passes its audio; afterward the voice is idle at zero with its own sustain":
            bool(held) and any(x["amp_before"] != forced_amp for x in held)
            and all(x["amp_in_chain"] == forced_amp
                    and x["amp_after_mix"] == [x["amp_before"][0], P2.AMP_IDLE_STAGE, 0] for x in held),
        "v0.642, pre-chain routing: ping.asm (its inject, then the track loop) is the model's bit for bit, every "
        "block, every voice's block and the injection words": ping_bad == 0 and ping_w_bad == 0,
        "v0.642: our pass (lanes, INJ, the injection words, the blocks it leaves) is the model's bit for bit":
            pass_bad == 0 and inj_bad == 0 and w_bad == 0 and blk_bad == 0,
        "v0.642: what track 7 sent last block is in each target's block before the chain (the FX machine's and "
        "MIDI's: nothing rendered them, so it alone, never last block's again)": bool(came) and all(came)
            and stale == 2 * (n - 1 - ROUTE_FROM),
        "v0.642: the targets' own chains carry it to their lanes: with the route each target's lanes differ "
        "from the control run's from the block after it (track 5, MIDI: silent without it, heard with it)":
            all(moved[u] > 1e-4 for u in TGTS) and max(quiet[4]) < 1e-9 and max(heard[4][ROUTE_FROM + 1:]) > 1e-4,
    }
    nums = {"carrier_envelopes": [{k: x[k] for k in ("amp_before", "amp_in_chain", "amp_after_mix")} for x in held],
            "heard": heard, "control": quiet, "moved": {u: round(m, 6) for u, m in moved.items()}, "stale": stale, "ping_bad": ping_bad, "pass_bad": pass_bad,
            "inj_bad": inj_bad, "w_bad": w_bad, "blk_bad": blk_bad,
            "inj_peak": [round(peak(taps[b]["inj"][0]), 4) for b in range(n)]}
    try:            # v0.643 (owner: serial routing "quieter each hop"), numbers only, never the verdict: each
        def rms(xs):  # target's gain on what came in (its lanes' difference from the control run, over INJ at
            return math.sqrt(sum(x * x for x in xs) / max(len(xs), 1))   # the stock level's lane scale; 1: a
        hop = {}                                                          # hop that gives back what came in)
        for u in TGTS:
            hop[u] = []
            for b in range(ROUTE_FROM + 1, n):
                diff = [f32_of(g) - f32_of(w) for g, w in zip(taps[b]["entry"][u], ctl[b]["entry"][u])]
                came_in = rms([f32_of(g) for g in taps[b - 1]["inj"][u]]) * P2.LANE_LEVEL
                hop[u].append(round(rms(diff) / came_in, 4) if came_in > 0 else None)
        nums["hop_gain"] = hop
    except Exception as e:                                                # noqa: BLE001
        nums["hop_gain_error"] = repr(e)
    return checks, nums


if __name__ == "__main__":
    raise SystemExit(main())

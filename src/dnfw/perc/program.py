"""PERC's whole DSP program: the type-5 loop (in Waverider's former place), one voice a
slot, the machines (dnfw.perc.machines), written once for both backends (dnfw.perc.dsl).

`voice(p, L, t)` is one slot's block -- what run mode executes as the model, and what the
SHARC runner holds the assembled code to. `program(L, ...)` adds the loop around it: the
register save the per-track chain expects (PING's tail restores it), the 16 slots, and the
jump on to RESONATOR's entry.
"""

from __future__ import annotations

import math

from . import machines as M
from .dsl import Prog
from . import cold as CO
from ..md import voice as MDV
from ..md import core as MDK

MD_LEVEL = 1.4                            # the Machinedrum's full scale on a DN2 track: v0.22 +6 dB (0.7 in v0.17..v0.21),
                                          # its default hits as loud as WaveTone's and FM Tone's default notes

SAVE = 0x2DDE00                          # the save area PING's tail restores from
SAVE_REGS = [f"R{k}" for k in range(16)] + ["I0", "I1", "I2", "I3", "I4", "I5", "I12",
                                            "M0", "M1", "M2", "M3", "M4"]
NOTE_CELLS = 0x254B14
TRIG_WORD = 0x25C4AC
BUFFERS = 0x254A60
RECORDS, RECORD_STRIDE = 0x2554B8, 0x234
MACHINE_TYPE = 5
# v0.26: the Monomachine's synth machines (docs/mnm.md), each its own machine type, in PERC's
# voice: type -> index in dnfw.mnm.machines.MACHINES
from ..mnm import machines as _mnm_types   # noqa: E402
MNM_TYPES = {t: k for k, t in enumerate(_mnm_types.TYPES)}   # 6, 7 (CZ's and RESONATOR's until v0.25), 14..
MNM_LEVEL = 0.25                         # a Monomachine machine's full scale on a DN2 track
# v0.27: each machine's own (owner: MNM-1 was quiet). 0.25 put SID's default sound at a peak
# of 0.046 on its track's buffer, DPRO Wave's 0.022, DDRW's 0.26, DENS's 0.13, VO-6's 0.015,
# where the Machinedrum machines peak at 1.0..1.4 (the model, 2026-10-27); each now peaks
# about 1.0 at its defaults. MODULES order (SID, WAVE, DDRW, DENS, VO-6).
MNM_LEVELS = (5.4, 11.5, 0.95, 2.0, 16.5)
# v0.26: the DSP's room for the Monomachine voices. They never go quiet (as on the
# Monomachine, a voice plays until the next note), and one costs as much as two to ten of
# the Machinedrum's, so each block they are rendered in track order while their cost (the
# instructions a DN2 block takes, measured in the model at the most each can take,
# test_perc_live) fits MNM_BUDGET; a track past it plays silence that block. About half of
# what the SHARC has free beside the stock engines (docs/sharc-load.md: ~250,000 cycles).
MNM_COST = {"SID 6581": 60_000, "DPRO-WAVE": 34_000, "DPRO-DDRW": 78_000, "DPRO-DENS": 70_000,
            "VO-6": 75_000,
            # v0.59: FM+ (the model's steps a DN2 block: STAT ~8,100, PAR ~12,100, DYN ~8,200)
            "FM+STAT": 30_000, "FM+PAR": 40_000, "FM+DYN": 30_000,
            # T17: GND (test_perc_live's cost test's worst, x 1.5 as FM+'s: SIN 13,139, NOIS 18,262; FM+STAT 19,942)
            "GND-SIN": 20_000, "GND-NOIS": 28_000,
            # T17: SWAVE (the most steps a DN2 block the model took, x 1.5 as GND's, rounded up to 1,000s: every knob
            # setting tried at notes up to the DN2's top, F 0x5800, each its first block, init and all; SAW 42,370, PULS
            # 46,014, ENS 36,047 -- as DDRW's, DENS's and VO-6's; the kernel to SW_K at power-on, dnfw.mnm.dpro.build)
            "SWAVE-SAW": 64_000, "SWAVE-PULS": 70_000, "SWAVE-ENS": 55_000}
# v0.36: no longer the limit (the owner and misterairplane: two voices at most on a Monomachine
# track). 150,000 fitted 2 SID / VO-6 / DENS and 1 DDRW whatever the DSP's real time; it came
# before the frame guard (v0.27), which measures the frame and leaves out (v0.36: steals) the
# oldest voices that do not fit. Kept as a ceiling far above what sixteen voices can reach.
MNM_BUDGET = 1_000_000
# v0.29: which Monomachine voices get the budget: the newest first (the owner, 2026-10-28:
# with the DN2's dynamic voice allocation each note lands on a new voice; the older ones,
# which never go quiet, kept the budget in slot order, so most new notes were silent --
# CZ's v0.10 bug again, docs/cz.md). At PERC's entry every slot gets a key, its age in
# blocks (0 the block it is triggered) times 16 plus the slot, or NONE for a slot not on a
# Monomachine machine; a voice plays if the costs of the voices with smaller keys, and its
# own, fit the budget. In the Monomachine scratch's free tail (dnfw.mnm.core uses < 4 KB).
MNM_KEYS_OFF, MNM_COSTS_OFF = 0x3000, 0x3040
# v0.29: and every voice of ours (PERC, the Monomachine's, the sample machines') is rendered
# newest first: the owner's PERC test (TRX-CY, dynamic allocation) heard voices 1-8 and
# then silence -- the ringing older voices took the frame in slot order and the guard
# skipped every newer one. ORDER: the slots by key, the newest first (the ones not ours
# last); PERC's loop and the sample machines' loop walk it (their own index words).
ORDER_OFF, RANK_U, RANK_N, PERC_I, SMP_I = 0x3080, 0x30C0, 0x30C4, 0x30C8, 0x30CC
# v0.29: a Monomachine voice rests once its sound has died away after the AMP envelope (the
# owner: two Monomachine tracks sounding, a third stayed silent -- the budget held by voices
# whose notes had ended long before). At PERC's entry a type-5 track's buffer still holds
# its last block as the chain left it, after AMP (measured in the runner); QUIET_BLOCKS
# blocks under QUIET_LEVEL there, no note, and the voice rests: no cost, silent, until its
# next note. QUIET counts each slot's blocks at RESTS_OFF.
RESTS_OFF = 0x3100
# v0.36: the frame guard's strikes against each slot since its note: a voice left out a second
# time in one note is stolen (rests until its next note); once is a one-block gap (a note's
# first blocks cost the most: DDRW's chord lost three of its four voices to the attack alone)
STRIKES_OFF = 0x3140
STEAL_STRIKES = 2
# v0.649: a sample voice's hold on the quiet count, a word a slot: 1 when its own last block (before the
# chain) was under dnfw.sampler.program.QUIET_PRE, or a stereo slot plays it; written by a sounding sample
# voice every block it renders, and cleared here as it is read, so a slot nothing wrote (another machine's,
# a voice left out, an ended one) holds 0. The count then grows only
# while the voice itself sounds and the chain (its AMP) has silenced it, so a sample's own silent
# stretch (a gap in a loop, leading silence) never rests it. 0 for the Machinedrum's and the
# Monomachine's slots: their count as before
GATE_OFF = 0x3180
# 0.648-t11 (owner, option A2): this block's floor for the slot being admitted, its machine's (guard.FLOOR_MNM; FLOOR
# for PERC's own and any other), written in the slot loop before guard.around reads it. One word after GATE's 16
FLOOR_OFF = 0x31C0
# T17 round 2 (owner, 2026-12-10: "tries to reduce dropouts and like audio mutes ... optimized to be more accurate"): a
# slot's settle words, SETTLE_STRIDE bytes a slot from SETTLE_OFF in the Monomachine scratch (L2, zeros at load; to
# 0x3a08 of its 0x4000), a Monomachine voice's only: the frame's words its voice reads as it last played (SET_WORDS
# from the word holding byte SET_FROM of its knobs, every knob and effect knob in bytes 218..263; the word holding its
# type in the header, 148 + 2 t; its note cell), how many blocks it has played since one of them or a note last
# changed (SET_RUN, at most SETTLE_AFTER; 0 after a block it played but rested in or was wiped in), the costs of its
# last two played blocks (SET_PREV, SET_LAST: guard.around's own measure, never an eased cost word), this block's
# count before it plays (SET_CAND), and the frame it last played in
# (SET_STAMP, SETTLE_FRAMES's count then: a voice that did not play the frame before, left out, not ours or a
# Machinedrum machine's, starts its count again). After the slots' words: SETTLE_FRAMES, the frames, one more at each
# PERC entry; SETTLE_ME, 1 while the slot being played is a Monomachine voice (settle_check), 0 for a Machinedrum
# voice (the slot loop), read by settle_played. guard.around then expects a settled voice (SETTLE_AFTER such blocks,
# nothing changed since) to cost what it cost, not its machine's floor: see settle_check
SETTLE_OFF, SETTLE_STRIDE = 0x3200, 128
SET_FROM, SET_WORDS = 216, 13
SET_TYPE, SET_NOTE, SET_RUN, SET_PREV, SET_CAND, SET_STAMP, SET_LAST = 13, 14, 15, 16, 17, 18, 19
SETTLE_AFTER = 3
SETTLE_FRAMES_OFF = SETTLE_OFF + 16 * SETTLE_STRIDE
SETTLE_ME_OFF = SETTLE_FRAMES_OFF + 4
assert FLOOR_OFF + 4 <= SETTLE_OFF and SETTLE_ME_OFF + 4 <= 0x4000 and 4 * (SET_LAST + 1) <= SETTLE_STRIDE
# 0.648-t6: a Monomachine slot plays once the Digibank stand-in is whole (dnfw.mnm.dpro.ready: L.DG w = 32)
MNM_BANK_DONE = 32
MNM_QUIET_LEVEL = 2.0 ** -16                # -96 dB: an AMP envelope's tail and a filter's are under it
MNM_QUIET_BLOCKS = 64                      # 43 ms
MNM_SCRATCH = 0x200A4000                   # dsp.MNM_SCRATCH_L2 (v0.32: L2; test_waverider_dsp holds them equal)
ORDER = MNM_SCRATCH + ORDER_OFF
MNM_AGE_TOP = (1 << 26) - 1
MNM_NONE = 0x7FFFFFF0
SEED = 0x2545F491
OFF_LEVEL = 0.0002


def t146(p: Prog, d: int, t: int) -> None:
    """Rd = 146 Rt. Clobbers R12, R13."""
    p.lsh(12, t, 7)
    p.lsh(13, t, 4)
    p.iop(12, 12, "+", 13)
    p.lsh(13, t, 1)
    p.iop(d, 12, "+", 13)


def half(p: Prog, d: int, off: int, k146: int) -> None:
    """Rd = the frame copy's 16-bit word at offset OFF for this slot (Rk146 = 146 t).
    Clobbers R0, R1, R12, I1."""
    p.iconst(12, M.FRAME + off)
    p.iop(0, 12, "+", k146)
    p.iconst(12, 2)
    p.iop(1, 0, "AND", 12)
    p.iconst(12, -4)
    p.iop(0, 0, "AND", 12)
    p.seti(1, 0)
    p.ldi(d, 0, 1)
    p.ifz(1, "NE", lambda: p.lsh(d, d, -16))
    p.iconst(12, 0xFFFF)
    p.iop(d, d, "AND", 12)


def raw_type(p: Prog, d: int) -> None:
    """Rd = this slot's machine type as the ColdFire sent it: the frame's header word at
    148 + 2 t (v0.13). The record's copy (+0x1b4) is the lookup's answer, which is 5 for
    PERC and for every sample machine (types 8..12 borrow PERC's engine slot, the one
    path through the stock code the runner and the instrument have proven), so the frame
    word tells them apart. Needs C['t'] in R9; clobbers R0, R1, R10, R12, I1."""
    p.iop(10, 9, "+", 9)
    half(p, d, 148, 10)



def mnm_floors() -> dict[int, int]:
    """Per-machine guard floor. Only VO-6 needs a higher cap than the default."""
    from . import guard as G
    from ..mnm import machines as MMx
    return {ty: G.FLOOR_MNM.get(name, G.FLOOR) for ty, name in zip(MMx.TYPES, MMx.NAMES)}


def _machine_floor(p: Prog, L) -> None:
    """0.648-t11 (A2): the floor of the machine slot t plays this block (R2, raw_type's) into the scratch's
    FLOOR_OFF word: guard.FLOOR, or its Monomachine machine's (mnm_floors). Runs between raw_type, which
    clobbered R0, R1, R10, R12, and _render_type, which sets R3 and R12 afresh: clobbers R10, R12 only.
    0.648-t11 (owner: "Yes, margin + speedups"): the comparisons only for a type at or above the first with a
    floor of its own: a native slot (types below the Monomachine's) pays 5 instructions, not 26. R10 and the word
    are as before for every type; R12 (dead: _render_type loads it before it reads it) may differ."""
    from . import guard as G
    p.iconst(10, G.FLOOR)
    own = [(ty, fl) for ty, fl in sorted(mnm_floors().items()) if fl != G.FLOOR]

    def scan():
        for ty, fl in own:
            p.iconst(12, ty)
            p.if_(2, "EQ", 12, lambda fl=fl: p.iconst(10, fl), kind="i")
    if own:
        p.iconst(12, own[0][0])
        p.if_(2, "GE", 12, scan, kind="i")
    p.st(L.md.mnm.scratch + FLOOR_OFF, 10)


def _fm_running_floor(p: Prog, L) -> None:
    """T19. A live FM+DYN with no pending assignment cannot run the
    expensive slot reset or machine init. Keep the normal 53,400 startup
    floor otherwise. The guard still takes the larger of this and 1.5x
    the last measured cost. R9 is the slot. Preserve I2, R2 and R3.
    """
    from . import guard as G
    from ..md import core as K
    if "FM+DYN" not in _mnm_types.NAMES:       # quasmod 1.0: no FM+ (no Monomachine machines)
        return
    typ = _mnm_types.TYPES[_mnm_types.NAMES.index("FM+DYN")]
    machine = MDV.N + MNM_TYPES[typ]
    floor = L.md.mnm.scratch + FLOOR_OFF

    def running():
        p.lsh(12, 9, 7)
        p.iconst(11, L.state)
        p.iop(12, 11, "+", 12)
        p.seti(1, 12)
        p.lsh(12, 9, 10)
        p.iconst(11, L.md.state)
        p.iop(12, 11, "+", 12)
        p.iconst(10, 1)
        p.ldi(0, M.V["on"], 1)
        p.seti(1, 12)
        p.iconst(11, G.FM_DYN_RUNNING)
        p.iop(0, 0, "-", 10)
        p.iconst(10, machine)
        p.iconst(12, machine)
        for word, reg in (("mach", 10), ("want", 12)):
            p.ldi(1, K.VW[word], 1)
            p.iop(1, 1, "-", reg)
            p.iop(0, 0, "OR", 1)
        p.ldi(1, K.VW["chg"], 1)
        p.iop(0, 0, "OR", 1)
        p.ifz(0, "EQ", lambda: p.st(floor, 11))

    def maybe():
        # SET_TYPE was just updated in I2. Its packed pair includes the adjacent slot.
        p.ldi(8, SET_TYPE, 2)
        p.iconst(12, 1)
        p.iop(1, 9, "AND", 12)
        p.ifz(1, "NE", lambda: p.lsh(8, 8, -16))
        p.iconst(12, 0xFFFF)
        p.iop(8, 8, "AND", 12)
        p.iconst(12, typ)
        p.if_(8, "EQ", 12, running, kind="i")
    p.ld(10, floor)
    p.iconst(12, G.FLOOR_MNM["FM+DYN"])
    p.if_(10, "EQ", 12, maybe, kind="i")


def _settle_base(p: Prog, L) -> None:
    """I2 = slot C['t']'s settle words; R9 = t. Clobbers R11, R12."""
    p.ld(9, L.C["t"])
    p.lsh(12, 9, 7)
    p.iconst(11, L.md.mnm.scratch + SETTLE_OFF)
    p.iop(12, 11, "+", 12)
    p.seti(2, 12, "T17 r2: the slot's settle words")


def settle_check(p: Prog, L) -> None:
    """T17 round 2 (owner, 2026-12-10: fewer mutes, "more accurate"): before guard.around, this slot's floor word
    (_machine_floor's: its machine's worst block x 1.5, measured at the defaults) becomes 1.5 x the cost of the block
    before its last, if that is less, when the Monomachine voice has settled: it played (and rendered: not resting)
    its last SETTLE_AFTER (3) blocks, and nothing it reads has changed since the first of them nor changes now: no
    note, the same knobs, effect knobs, type and note cell (and it played the frame before this one: SET_STAMP,
    SETTLE_FRAMES's count less one). Three, not two: a change can show in the voice's cost a block after the frame
    shows it (VO-6, every knob swung to 127: 36k in the block its frame changed, 69k the next, 83k the one after), so
    the two blocks whose costs are used both ran a block or more after the change. The guard expects max(1.5 x the
    last block's cost, the floor word), so a settled voice is expected to cost 1.5 x the larger of its last two
    blocks, capped for the older block by the current machine's floor. T19 keeps VO-6's 78-96k render in that
    estimate even when the most recent block only advanced the resampler.
    Why the two blocks' costs: a Monomachine voice renders its machine's 32 samples only in a block whose read
    position has reached 35 (md.voice.block; 29.4 a block, the 44.1 to 48 kHz step), 11 blocks of 12; in the twelfth
    it costs only its frame (3.7k), and two such blocks never come in a row (the position is 29.4 or more after any
    block), so of two played blocks one rendered. A change shows in the first block that renders after it.
    Any change, or a note, starts the count again: that block and the next two are held to the floor, as in T17.
    The costs are settle_played's (SET_PREV, SET_LAST: what guard.around measured), never an eased cost word.
    A slot not ACTIVE this block (guard.ACTIVE's bit clear: resting and not noted, its voice silent until a note)
    skips the check: SETTLE_ME 0, so settle_played leaves its words alone, its floor its machine's; the note that
    wakes it is a change, and its stamp is old. Each address register is set 5 or more instructions before it is
    used (PRM table 4-38: no DAG stall). Sets SETTLE_ME (settle_played's: bit t, not 0, for a slot checked). Emit
    only (the slot loop, for a Monomachine slot). Clobbers R0, R1, R8-R14, I1, I2."""
    from . import guard as G
    p.ld(9, L.C["t"])
    p.iconst(1, 1)
    _shift_by(p, 1, 9)                         # R1: bit t
    p.ld(0, G.ACTIVE)
    p.iop(0, 0, "AND", 1)                      # sounding or noted this block (the guard's ACTIVE)
    p.st(L.md.mnm.scratch + SETTLE_ME_OFF, 0)  # settle_played counts it only if so (bit t, not 0)
    p.ifz(0, "NE", lambda: _settle_check(p, L))


def _settle_check(p: Prog, L) -> None:
    """settle_check's for a slot ACTIVE this block. Clobbers R0, R1, R8-R14, I1, I2."""
    _settle_base(p, L)                         # R9 = t, I2 = its settle words
    p.lsh(12, 9, 2)
    p.iconst(11, NOTE_CELLS)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12, "T17 r2: the slot's note cell")
    p.iconst(14, 0)                            # R14: the differences, ORed
    p.iop(10, 9, "+", 9)                       # R10: the word holding its type
    p.iconst(12, M.FRAME + 148)
    p.iop(10, 12, "+", 10)
    p.iconst(12, -4)
    p.iop(10, 10, "AND", 12)
    p.ldi(11, 0, 1)                            # R11: the note cell (kept for a change)
    p.ldi(1, SET_NOTE, 2)
    p.iop(0, 11, "-", 1)
    p.iop(14, 14, "OR", 0)
    p.seti(1, 10, "T17 r2: the word holding the slot's type")
    t146(p, 10, 9)                             # R10: the first of its knobs' words
    p.iconst(12, M.FRAME + SET_FROM)
    p.iop(10, 12, "+", 10)
    p.iconst(12, -4)
    p.iop(10, 10, "AND", 12)
    p.ldi(8, 0, 1)                             # R8: the type word (kept for a change)
    p.ldi(1, SET_TYPE, 2)
    p.iop(0, 8, "-", 1)
    p.iop(14, 14, "OR", 0)
    p.seti(1, 10, "T17 r2: the slot's knobs' words")
    p.ld(0, TRIG_WORD)                         # a note
    p.lsh(0, 0, -16)
    p.iconst(1, 1)
    _shift_by(p, 1, 9)
    p.iop(0, 0, "AND", 1)
    p.iop(14, 14, "OR", 0)
    p.ld(0, L.md.mnm.scratch + SETTLE_FRAMES_OFF)   # played the frame before: the frames less its stamp, 1
    p.ldi(1, SET_STAMP, 2)
    p.iop(0, 0, "-", 1)
    p.iconst(12, 1)
    p.iop(0, 0, "-", 12)
    p.iop(14, 14, "OR", 0)
    for k in range(SET_WORDS):
        p.ldi(0, k, 1)
        p.ldi(1, k, 2)
        p.iop(0, 0, "-", 1)
        p.iop(14, 14, "OR", 0)

    def changed():                             # kept afresh; the count from 0
        for k in range(SET_WORDS):
            p.ldi(0, k, 1)
            p.sti(k, 2, 0)
        p.sti(SET_TYPE, 2, 8)
        p.sti(SET_NOTE, 2, 11)
        p.iconst(0, 0)
        p.sti(SET_CAND, 2, 0)

    def same():
        p.ldi(0, SET_RUN, 2)
        p.sti(SET_CAND, 2, 0)
    p.ifz(14, "NE", changed, same)

    def settled():                             # the floor word: 1.5 x the block before the last, if less
        p.ldi(8, SET_PREV, 2)
        p.lsh(10, 8, -1)
        p.iop(8, 8, "+", 10)
        p.ld(10, L.md.mnm.scratch + FLOOR_OFF)  # its machine's floor (_machine_floor's)
        p.iop(8, 8, "MIN", 10)
        p.st(L.md.mnm.scratch + FLOOR_OFF, 8)
    p.ldi(0, SET_CAND, 2)
    p.iconst(12, SETTLE_AFTER)
    p.if_(0, "GE", 12, settled, lambda: _fm_running_floor(p, L), kind="i")
    p.iconst(0, 0)
    p.sti(SET_RUN, 2, 0)                       # 0 unless it plays (settle_played)


def settle_played(p: Prog, L) -> None:
    """T17 round 2: guard.around's SETTLE hook for a PERC slot, after a played voice's cost is stored (R8 the cost);
    a Monomachine voice's only, checked this block (SETTLE_ME not 0: a Machinedrum voice's words, and a slot's not
    ACTIVE, are left alone): SET_RUN = its count + 1
    (at most SETTLE_AFTER) if it rendered (C['mskip'] clear: not resting, not over the budget) and is still on (its
    'on' word set: out_guard clears it when it wipes a voice that went non-finite, and the next block starts it
    afresh), else 0; SET_STAMP = this frame (SETTLE_FRAMES); SET_PREV = SET_LAST, SET_LAST = R8. Each address
    register is set 5 or more instructions before it is used. Clobbers R0, R1, R9, R11-R13, I2."""
    p.ld(0, L.md.mnm.scratch + SETTLE_ME_OFF)
    p.ifz(0, "NE", lambda: _settle_count(p, L))


def _settle_count(p: Prog, L) -> None:
    p.ld(12, L.C["sbase"])
    p.seti(2, 12, "T17 r2: the voice's state")
    p.ld(9, L.C["t"])
    p.lsh(11, 9, 7)
    p.iconst(12, L.md.mnm.scratch + SETTLE_OFF)
    p.iop(11, 12, "+", 11)                     # R11: its settle words
    p.ld(1, L.C["mskip"])
    M.v(p, 13, "on")                           # R13: 0 if the output guard wiped it
    p.seti(2, 11, "T17 r2: the slot's settle words")
    p.ld(12, L.md.mnm.scratch + SETTLE_FRAMES_OFF)
    p.iconst(9, 1)
    p.iconst(11, SETTLE_AFTER)
    p.ifz(1, "NE", lambda: p.iconst(13, 0))   # resting or over the budget: not counted, as a wiped voice
    p.ldi(0, SET_CAND, 2)
    p.iop(0, 9, "+", 0)
    p.iop(0, 0, "MIN", 11)
    p.ifz(13, "EQ", lambda: p.iconst(0, 0))
    p.sti(SET_RUN, 2, 0)
    p.sti(SET_STAMP, 2, 12)
    p.ldi(0, SET_LAST, 2)
    p.sti(SET_PREV, 2, 0)
    p.sti(SET_LAST, 2, 8)


def _render_type(p: Prog) -> None:
    """Classify R2 exactly as the original main-loop comparison chain.

    Native engines fall below the Monomachine range, so they need no per-type
    comparisons. The original chain remains inside the range, including holes.
    Preserve its full register result: R2, R3 and final R12; no memory changes.
    """
    p.iconst(3, 0)
    if MNM_TYPES:
        # 0.648-t17: T16's range and chain for T16's types; GND's (above the FX machine's) out of line (perc/cold.py)
        CO.range_chain(p, 2, MNM_TYPES, lambda typ: (p.iconst(2, MACHINE_TYPE), p.iconst(3, 1)))
        p.iconst(12, next(reversed(MNM_TYPES)))


def mnm_ages(p: Prog, L: M.Layout) -> None:
    """v0.29: every slot's key and Monomachine cost for this block (MNM_KEYS_OFF), and the
    slots in key order (ORDER_OFF). Clobbers R0-R15, I1, I2, I4."""
    from ..mnm import machines as MNM
    from ..sampler import machines as SMx
    keys = L.md.mnm.scratch + MNM_KEYS_OFF
    p.ld(3, TRIG_WORD)
    p.lsh(3, 3, -16)                           # the slots' note triggers
    # One scan keeps the hardware slot order. R8 is the slot index, R9 its note bit,
    # I2 points to that slot's key, and the remaining tables are word offsets from it.
    # A binary search of the machine type changes the unrolled per-slot comparison
    # chain into at most four comparisons, including stock and unknown machine types.
    owned = {typ: 0 for typ in (MACHINE_TYPE, *SMx.TYPES)}
    owned.update({typ: MNM_COST[MNM.NAMES[k]] for typ, k in MNM_TYPES.items()})
    starts = sorted({0, *owned, *(typ + 1 for typ in owned)})
    classes = []
    for typ in starts:
        value = (owned.get(typ, 0), int(typ in owned))
        if not classes or classes[-1][1] != value:
            classes.append((typ, value))

    # 0.648-t17: the tree over the classes up to the FX machine's type is T16's, instruction for instruction; the
    # classes above it (GND's) are a tree of their own under the FX machine's leaf, behind one comparison
    # (perc/cold.py: the FX machine's slots, three instructions more; every type below it, T16's)
    upper = [c for c in classes if c[0] > CO.FX_TYPE]
    classes = [c for c in classes if c[0] <= CO.FX_TYPE]
    assert not upper or classes[-1][1] == (0, 0)   # quasmod 1.0: (the FX machine's class, or the last empty one)

    def emit_class(lo, hi, cls=None):
        cls = classes if cls is None else cls
        if hi - lo == 1:
            cost, ours = cls[lo][1]
            p.iconst(4, cost)
            p.iconst(14, ours)
            if upper and cls is classes and lo == len(classes) - 1:
                p.iconst(12, upper[0][0])
                p.if_(2, "GE", 12, lambda: emit_class(0, len(upper), upper), kind="i")
            return
        mid = (lo + hi) // 2
        p.iconst(12, cls[mid][0])
        p.if_(2, "LT", 12, lambda: emit_class(lo, mid, cls),
              lambda: emit_class(mid, hi, cls), kind="i")

    cost_word = (MNM_COSTS_OFF - MNM_KEYS_OFF) // 4
    rest_word = (RESTS_OFF - MNM_KEYS_OFF) // 4
    strike_word = (STRIKES_OFF - MNM_KEYS_OFF) // 4
    gate_word = (GATE_OFF - MNM_KEYS_OFF) // 4
    p.iconst(8, 0)
    p.iconst(9, 1)

    def scan():
        p.lsh(11, 8, 2)
        p.iconst(12, keys)
        p.iop(12, 12, "+", 11)
        p.seti(2, 12)
        p.lsh(10, 8, 1)
        half(p, 2, 148, 10)                    # the slot's machine type, as raw_type
        emit_class(0, len(classes))
        p.sti(cost_word, 2, 4)

        def mnm():
            p.iop(12, 3, "AND", 9)

            def struck():
                p.iconst(0, 0)
                p.sti(rest_word, 2, 0)
                p.sti(strike_word, 2, 0)    # v0.36: a new note, no strikes

            def listen():                      # the block the chain left in its buffer
                p.iconst(12, BUFFERS)
                p.iop(12, 12, "+", 11)
                p.seti(4, 12)
                p.ldi(0, 0, 4)
                p.seti(4, 0)
                p.fconst(7, 0.0)

                def peak():
                    p.ldpost(6, 4)
                    p.fop(7, 7, "MAX", 6)
                    p.fconst(13, 0.0)
                    p.fop(6, 13, "-", 6)
                    p.fop(7, 7, "MAX", 6)
                p.loop_r(10, 32, peak)         # v0.649: the count in R10 (free here), not an L2 word
                p.ldi(0, rest_word, 2)
                p.fconst(12, MNM_QUIET_LEVEL)
                p.if_(7, "LT", 12, lambda: (p.iconst(12, 1), p.iop(0, 12, "+", 0)), lambda: p.iconst(0, 0))
                p.ldi(12, gate_word, 2)        # v0.649: a sample voice's own block quiet: no count
                p.ifz(12, "NE", lambda: (p.iconst(0, 0), p.sti(gate_word, 2, 0)))   # read: cleared (the sampler sets it again)
                p.sti(rest_word, 2, 0)
            p.ifz(12, "NE", struck, listen)
            p.ldi(0, rest_word, 2)
            p.iconst(12, MNM_QUIET_BLOCKS)
            p.if_(0, "GE", 12, lambda: (p.iconst(4, 0), p.sti(cost_word, 2, 4)), kind="i")   # resting: free
            p.ldi(13, 0, 2)
            p.lsh(13, 13, -4)                  # its age last block
            p.iconst(12, MNM_AGE_TOP)
            p.if_(13, "LT", 12, lambda: (p.iconst(12, 1), p.iop(13, 13, "+", 12)), kind="i")
            p.iop(12, 3, "AND", 9)
            p.ifz(12, "NE", lambda: p.iconst(13, 0))    # a note this block: the newest
            p.lsh(13, 13, 4)
            p.iop(13, 13, "OR", 8)
            p.sti(0, 2, 13)

        def none():
            p.iconst(5, MNM_NONE)
            p.iop(5, 5, "OR", 8)
            p.sti(0, 2, 5)
        p.ifz(14, "NE", mnm, none)
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.lsh(9, 9, 1)
    p.loop_r(15, 16, scan)
    _order_keys(p, keys, L.md.mnm.scratch + ORDER_OFF)
    p.st(L.md.mnm.scratch + RANK_U, 9)
    p.iconst(0, 0)
    p.st(L.md.mnm.scratch + RANK_N, 0)


def _order_keys(p: Prog, keys: int, order: int) -> None:
    """Keep exactly the established age order. Already ordered slots need no
    quadratic rank scan (common with stock voices and one sample track).
    Any inversion takes the original rank path. R9 still ends at 16."""
    p.iconst(12, keys)
    p.seti(1, 12)
    p.ldpost(6, 1)
    p.iconst(8, 0)

    def adjacent():
        p.ldpost(7, 1)
        p.if_inc(6, "GE", 7, 8)
        p.ipass(6, 7)
    p.loop_r(15, 15, adjacent)
    p.iconst(9, 0)

    def ordered():
        p.iconst(12, order)
        p.seti(1, 12)
        p.loop_r(15, 16, lambda: (p.stpost(1, 9), p.inc(9)))

    def rank():
        # Original rank calculation: slot u goes to the place equal to the
        # number of smaller keys. Slots are encoded in each key's low nibble.
        def place():
            p.lsh(12, 9, 2)
            p.iconst(11, keys)
            p.iop(12, 11, "+", 12)
            p.seti(1, 12)
            p.ldi(6, 0, 1)
            p.iconst(8, 0)
            for v in range(16):
                p.ld(7, keys + 4 * v)
                p.if_inc(7, "LT", 6, 8)
            p.lsh(12, 8, 2)
            p.iconst(11, order)
            p.iop(12, 11, "+", 12)
            p.seti(1, 12)
            p.sti(0, 1, 9)
            p.inc(9)
        p.loop_r(15, 16, place)
    p.ifz(8, "EQ", ordered, rank)


def order_slot(p: Prog, idx: int) -> None:
    """v0.29: C['t'] (the caller's) = ORDER[the index word IDX]; R9 = it. Clobbers R0, R12, I1."""
    p.ld(0, idx)
    p.lsh(12, 0, 2)
    p.iconst(9, ORDER)
    p.iop(12, 9, "+", 12)
    p.seti(1, 12)
    p.ldi(9, 0, 1)


def voice(p: Prog, L: M.Layout, t: int | None = None) -> None:
    """One slot's block. In run mode T is the slot (also stored at C['t']); in emit mode
    the slot is read from C['t']."""
    C = L.C
    if p.run:
        p.iconst(9, t)
        p.st(C["t"], 9)
    # v0.26: which Monomachine machine (index + 1), 0 for PERC, from the frame's type word
    p.ld(9, C["t"], "t")
    raw_type(p, 2)
    p.iconst(0, 0)
    # 0.648-t17: T16's chain for T16's types, instruction for instruction (FM+DYN's 20 one more); GND's and
    # SWAVE's (above the FX machine's) out of line (perc/cold.py scan)
    CO.scan(p, 2, MNM_TYPES, lambda typ: p.iconst(0, MNM_TYPES[typ] + 1))
    p.st(C["mnm"], 0)
    p.ld(9, C["t"], "t")
    p.lsh(12, 9, 7)
    p.iconst(11, L.state)
    p.iop(12, 11, "+", 12)
    p.seti(2, 12, "this slot's state")
    p.st(C["sbase"], 12)
    # the trigger
    p.ld(0, TRIG_WORD)
    p.lsh(0, 0, -16)
    p.iconst(1, 1)
    p.ld(9, C["t"])
    _shift_by(p, 1, 9)
    p.iop(0, 0, "AND", 1)
    p.st(C["trig"], 0)
    # TYPE and the eight parameters from the frame
    p.ld(9, C["t"])
    t146(p, 10, 9)
    half(p, 4, M.frame_offset(M.TYPE_REC[1]), 10)
    p.lsh(4, 4, -8)
    p.iconst(12, 127)
    p.iop(4, 4, "MIN", 12)
    p.iconst(12, 0)
    p.float_(4, 4, 12)
    p.fconst(12, MDV.N / 128.0)               # 0..127 over the machines (v0.17)
    p.fop(4, 4, "*", 12)
    p.trunc(4, 4)
    p.ld(5, C["mnm"])                         # v0.26: a Monomachine machine's type picks it
    p.ifz(5, "NE", lambda: (p.iconst(12, MDV.N - 1), p.iop(4, 12, "+", 5)))
    p.st(C["type"], 4)
    for k, (_rid, slot, lo, top) in enumerate(M.PARAMS + M.FX_PARAMS):
        half(p, 4, M.frame_offset(slot), 10)
        p.lsh(4, 4, -8)
        p.iconst(12, -lo)
        p.iop(4, 12, "+", 4)
        p.iconst(12, 0)
        p.iop(4, 4, "MAX", 12)
        p.iconst(12, top)
        p.iop(4, 4, "MIN", 12)
        p.iconst(12, 0)
        p.float_(5, 4, 12)
        p.fconst(12, 1.0 / top)
        p.fop(5, 5, "*", 12)
        p.st(C[f"p{k}" if k < 8 else f"q{k - 8}"], 5)
    # the Machinedrum machine (v0.17, docs/md.md): its slot's words at I3
    p.ld(9, C["t"])
    p.lsh(12, 9, 10)
    p.iconst(11, L.md.state)
    p.iop(12, 11, "+", 12)
    p.seti(3, 12, "this slot's Machinedrum words")
    p.st(L.md.C["mdb"], 12)
    # the slot's buffer
    p.ld(9, C["t"])
    p.lsh(12, 9, 2)
    p.iconst(11, BUFFERS)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12)
    p.ldi(0, 0, 1)
    p.seti(4, 0, "the slot's buffer")
    p.st(C["buf"], 0)
    # a slot that has just become PERC starts clean, playing nothing until its first note
    M.v(p, 0, "on")

    def fresh():
        MDV.reset(p, L.md)
        p.iconst(0, 1)
        M.vs(p, "on", 0)
    p.ifz(0, "EQ", fresh)
    # the level, and for a Monomachine machine the note (float semitones, as RESONATOR reads it)
    p.fconst(0, MD_LEVEL)
    p.st(C["lev"], 0)
    p.ld(0, C["mnm"])

    def mnm_note():
        from ..mnm import core as MNC
        for k, lev in enumerate(MNM_LEVELS):    # v0.27: the machine's own level
            p.iconst(12, k + 1)
            p.if_(0, "EQ", 12, lambda lev=lev: (p.fconst(1, lev), p.st(C["lev"], 1)), kind="i")
        p.ld(9, C["t"])
        p.lsh(12, 9, 2)
        p.iconst(11, NOTE_CELLS)
        p.iop(12, 11, "+", 12)
        p.seti(1, 12)
        p.ldi(8, 0, 1)
        p.lsh(12, 8, -23)
        p.iconst(13, 0xFF)
        p.iop(12, 12, "AND", 13)
        p.if_(12, "EQ", 13, lambda: p.iconst(8, 0), kind="i")    # NaN, infinite: 0
        p.ifz(8, "LT", lambda: p.iconst(8, 0))                    # negative: 0
        MNC.vws(p, "pitch", 8)
    p.ifz(0, "NE", mnm_note)
    # v0.26: a Monomachine voice only while the block's Monomachine cost fits MNM_BUDGET
    p.iconst(0, 0)
    p.st(C["mskip"], 0)
    p.ld(0, C["mnm"])

    def budget():
        # v0.29: the newer voices' costs first (mnm_ages), then this one's
        keys = L.md.mnm.scratch + MNM_KEYS_OFF
        p.ld(8, C["t"])
        p.lsh(12, 8, 2)
        p.iconst(11, keys)
        p.iop(12, 11, "+", 12)
        p.seti(1, 12)
        p.ldi(6, 0, 1)                         # this slot's key
        p.ldi(1, (MNM_COSTS_OFF - MNM_KEYS_OFF) // 4, 1)   # and its cost
        p.iconst(8, 0)
        for u in range(16):
            p.ld(7, keys + 4 * u)
            p.if_(7, "LT", 6, lambda u=u: (p.ld(5, L.md.mnm.scratch + MNM_COSTS_OFF + 4 * u),
                                           p.iop(8, 8, "+", 5)), kind="i")
        p.iop(8, 8, "+", 1)
        p.ldi(5, (RESTS_OFF - MNM_KEYS_OFF) // 4, 1)    # v0.29: resting (its sound died away)
        p.iconst(12, MNM_QUIET_BLOCKS)
        p.if_(5, "GE", 12, lambda: p.iconst(8, MNM_BUDGET + 1), kind="i")
        p.iconst(12, MNM_BUDGET)
        p.if_(8, "GT", 12, lambda: (p.iconst(0, 1), p.st(C["mskip"], 0)),
              lambda: p.st(C["mcost"], 8), kind="i")
    p.ifz(0, "NE", budget)

    def md_rest():
        # v0.31: a Machinedrum voice rests too once its sound has died away after the AMP
        # (depaffect: eight PERC tracks with dynamic allocation stopped all audio; each note
        # takes another voice, and the old ones went on costing a full render each block)
        p.ld(8, C["t"])
        p.lsh(12, 8, 2)
        p.iconst(11, L.md.mnm.scratch + RESTS_OFF)
        p.iop(12, 11, "+", 12)
        p.seti(1, 12)
        p.ldi(5, 0, 1)
        p.iconst(12, MNM_QUIET_BLOCKS)
        p.if_(5, "GE", 12, lambda: (p.iconst(0, 1), p.st(C["mskip"], 0)), kind="i")
    p.ld(0, C["mnm"])
    p.ifz(0, "EQ", md_rest)

    def render():
        p.ld(2, C["trig"])
        p.ld(5, C["type"])
        MDV.block(p, L.md, [C[f"p{k}"] for k in range(8)], 2, 5, level_word=C["lev"])

    def silence():                            # past the budget: this block is silent
        p.ld(0, C["buf"])
        p.seti(4, 0)
        p.fconst(1, 0.0)
        p.loop(C["tmp"], 32, lambda: p.stpost(4, 1))
    p.ld(0, C["mskip"])
    p.ifz(0, "NE", silence, render)
    p.ld(12, C["sbase"])
    p.seti(2, 12, "this slot's state, again")
    p.ld(0, C["mnm"])
    p.ifz(0, "EQ", lambda: fx(p, L))          # the Machinedrum's track effects: PERC's only
    out_guard(p, L)


OUT_LIMIT = 8.0                                # v0.33: our voices' samples, at most (+- 18 dBFS)


def out_guard(p: Prog, L: M.Layout) -> None:
    """v0.33 (Moog, CAT: a PERC track burst into white noise, then all audio went silent until
    a restart -- the signature of a voice blowing up: a resonant filter or a feedback state
    running away to infinity, then NaN, which the stock chain carries into the delay and
    reverb, where it stays). Every sample of the block our voice wrote is held to
    +-OUT_LIMIT; and if one is not finite (infinite or NaN: its exponent all ones), the whole
    block is zeroed and the voice's state cleared (its 'on' word with it: the next block starts
    it fresh, as a new machine), so nothing non-finite ever leaves our code. Uses R0, R5-R7,
    R12-R15, F0, F5, F6, F12, I2, I4 and fxy (a flag, free after the effects); v0.649 added R5-R7,
    R14 and R15, which nothing after the voice reads (guard.around and the slot loop load theirs)."""
    C = L.C
    p.ld(0, C["buf"])
    p.seti(4, 0, "the slot's buffer, the guard")
    # v0.649: the constants in registers for the whole block, the count in R15, and the exponents'
    # largest kept as it goes (R14) instead of a branch a sample: fxy is 1 exactly when some sample's
    # exponent byte is 0xFF, as before; every sample is clamped as before, in the same order
    p.iconst(7, 0xFF)
    p.fconst(5, OUT_LIMIT)
    p.fconst(6, -OUT_LIMIT)
    p.iconst(14, 0)

    def sample():
        p.ldi(0, 0, 4)
        p.lsh(12, 0, -23)
        p.iop(12, 12, "AND", 7)
        p.iop(14, 14, "MAX", 12)
        p.fop(0, 0, "MIN", 5)
        p.fop(0, 0, "MAX", 6)
        p.stpost(4, 0)
    p.loop_r(15, 32, sample)
    p.iconst(0, 0)
    p.if_(14, "EQ", 7, lambda: p.iconst(0, 1), kind="i")
    p.st(C["fxy"], 0)
    p.iconst(0, 0)
    p.st(C["tmp"], 0, "v0.649: the word the guard's loop counted in, as that loop left it")

    def blown():
        # v0.34: the record first (docs/timing-model.md; the owner's O13: P-I machines silent
        # on the same voices every time). Which slot and machine, and the first non-finite
        # word in the voice's P-I delay lines; none: the poison was in the voice's own state
        # (the filters', zeroed here), its input, or the effects
        from . import guard as G
        p.comment("v0.34: the guard's record: count, slot | type << 8, the mask")
        p.ld(1, G.BLOWN_COUNT)
        p.iconst(12, 1)
        p.iop(1, 12, "+", 1)
        p.st(G.BLOWN_COUNT, 1)
        p.ld(1, C["type"])
        p.lsh(1, 1, 8)
        p.ld(12, C["t"])
        p.iop(1, 1, "OR", 12)
        p.st(G.BLOWN_INFO, 1)
        p.iconst(1, 1)
        p.ld(12, C["t"])
        _shift_by(p, 1, 12)                   # 1 << t
        p.ld(12, G.BLOWN_MASK)
        p.iop(1, 1, "OR", 12)
        p.st(G.BLOWN_MASK, 1)
        p.iconst(1, G.WHERE_NONE)
        p.st(G.BLOWN_WHERE, 1)
        p.iconst(1, 0)
        p.st(C["fxy"], 1, "the scan's index")

        def scan(n: int, tag: int):
            """I5 walks N words; the first non-finite one's index | TAG and bits are kept"""
            def word():
                p.ldpost(1, 5)
                p.lsh(12, 1, -23)
                p.iconst(13, 0xFF)
                p.iop(12, 12, "AND", 13)

                def first():
                    p.ld(13, G.BLOWN_WHERE)
                    p.iconst(12, G.WHERE_NONE)

                    def keep():
                        p.st(G.BLOWN_WORD, 1)
                        p.ld(13, C["fxy"])
                        p.iconst(12, tag)
                        p.iop(13, 13, "OR", 12)
                        p.st(G.BLOWN_WHERE, 13)
                    p.if_(13, "EQ", 12, keep, kind="i")
                p.if_(12, "EQ", 13, first, kind="i")
                p.ld(13, C["fxy"])
                p.iconst(12, 1)
                p.iop(13, 12, "+", 13)
                p.st(C["fxy"], 13)
            p.loop(C["tmp"], n, word)
        # (the delay lines only: the voice's stream holds the tainted output itself, and
        # its machine words hold integers, -1 among them, whose bits are the core's NaN)
        MDK.delay_base(p, L.md, 1)
        p.seti(5, 1, "the P-I delay lines")
        scan(MDK.PI_DELAY_WORDS, G.WHERE_DELAY)
        # then the wipe: the block silent and the voice's state zeroed, so the next block
        # starts it fresh (reset: its words and delay lines cleared). v0.33 stored R0 here,
        # which loop() uses as its counter: the state got 32, 31 .. 1 instead of zeros, its
        # 'on' word with them, so the voice never reset and stayed silent until a power-on
        p.ld(0, C["buf"])
        p.seti(4, 0)
        p.fconst(1, 0.0)
        p.loop(C["tmp"], 32, lambda: p.stpost(4, 1))
        p.ld(12, C["sbase"])
        p.seti(2, 12, "this slot's state, cleared")
        p.iconst(1, 0)
        p.loop(C["tmp"], 32, lambda: p.stpost(2, 1))
    p.ld(0, C["fxy"])
    p.ifz(0, "NE", blown)


def fx(p: Prog, L: M.Layout) -> None:
    """The Machinedrum's track effects on the block the machine just wrote (rv_perc.c
    perc_render): amplitude modulation, a one-band peaking EQ, a high pass and a low pass
    (the band filter). Each runs only when its control turns it on; at the records'
    defaults none does and the block is left as it is. Linear, so run after the machine's
    trim rather than before it."""
    C = L.C
    one = 12

    def q(d, k):
        p.ld(d, C[f"q{k}"])

    # AM: depth, and the phase step a sample (0.1 Hz .. 2.3 kHz)
    q(4, 0)
    p.st(C["amd"], 4)
    p.iconst(5, 0)
    p.st(C["fxam"], 5)
    p.fconst(6, 0.0)
    p.if_(4, "GT", 6, lambda: (p.iconst(5, 1), p.st(C["fxam"], 5)))
    q(8, 1)
    p.fconst(one, 14.5)
    p.fop(8, 8, "*", one)
    M.exp2(p, L, 8, 8)
    p.fconst(one, 0.1 * M.DT)
    p.fop(8, 8, "*", one)
    p.st(C["amdt"], 8)
    # EQ: gain in dB, (EQG - 0.5) x 36: +-18, 0 at the record's default
    q(4, 3)
    p.fconst(one, 0.5)
    p.fop(4, 4, "-", one)
    p.fconst(one, 36.0)
    p.fop(4, 4, "*", one)
    p.st(C["tmp"], 4)
    p.iconst(5, 0)
    p.st(C["fxeq"], 5)

    def eq_on():
        p.iconst(5, 1)
        p.st(C["fxeq"], 5)
        p.ld(4, C["tmp"])
        p.fconst(one, 0.1661)
        p.fop(4, 4, "*", one)
        M.exp2(p, L, 9, 4)
        p.fconst(one, 1.0)
        p.fop(9, 9, "-", one)
        p.st(C["eqm"], 9)                   # 2^(eqg 0.1661) - 1
        q(8, 2)
        p.fconst(one, 8.9)
        p.fop(8, 8, "*", one)
        M.exp2(p, L, 8, 8)
        p.fconst(one, 40.0)
        p.fop(8, 8, "*", one)                # 40 .. 19 kHz
        M.svf_set(p, L, 3, 8, qc=1.2)
        p.ld(9, C["eqm"])
        p.ld(10, C["s3k"])
        p.fop(9, 9, "*", 10)
        p.st(C["eqm"], 9)                   # eq.k (2^(eqg 0.1661) - 1)
    p.fconst(one, 0.2)
    p.if_(4, "GT", one, eq_on, lambda: (p.fconst(one, -0.2), p.if_(4, "LT", one, eq_on)))
    # the band filter: base FLTF, width FLTW, q 0.5 + FLTQ^2 x 12 / 16129 (0..127 each)
    q(4, 4)
    p.fconst(one, 127.0)
    p.fop(4, 4, "*", one)
    p.st(C["y"], 4)                          # e13
    q(5, 5)
    p.fop(5, 5, "*", one)
    p.st(C["ns"], 5)                         # e14
    q(6, 6)
    p.fop(6, 6, "*", one)
    p.fop(6, 6, "*", 6)
    p.fconst(one, 12.0 / 16129.0)
    p.fop(6, 6, "*", one)
    p.fconst(one, 0.5)
    p.fop(6, 6, "+", one)
    p.st(C["tmp2"], 6)                       # fq
    p.iconst(7, 0)
    p.st(C["fxhp"], 7)
    p.st(C["fxlp"], 7)

    def hp_on():
        p.iconst(7, 1)
        p.st(C["fxhp"], 7)
        p.ld(8, C["y"])
        p.fconst(one, 10.0 / 127.0)
        p.fop(8, 8, "*", one)
        M.exp2(p, L, 8, 8)
        p.fconst(one, 20.0)
        p.fop(8, 8, "*", one)
        p.ld(6, C["tmp2"])
        M.svf_set(p, L, 4, 8, q=6)
    p.ld(4, C["y"])
    p.fconst(one, 0.5)
    p.if_(4, "GE", one, hp_on)

    def lp_on():
        p.iconst(7, 1)
        p.st(C["fxlp"], 7)
        p.ld(8, C["y"])
        p.ld(5, C["ns"])
        p.fop(8, 8, "+", 5)
        p.fconst(one, 127.0)
        p.fop(8, 8, "MIN", one)
        p.fconst(9, 0.0)
        p.fop(8, 8, "MAX", 9)
        p.fconst(one, 10.0 / 127.0)
        p.fop(8, 8, "*", one)
        M.exp2(p, L, 8, 8)
        p.fconst(one, 20.0)
        p.fop(8, 8, "*", one)
        p.ld(6, C["tmp2"])
        M.svf_set(p, L, 5, 8, q=6)
    p.ld(5, C["ns"])
    p.fconst(one, 126.5)
    p.if_(5, "LE", one, lp_on)
    # anything on? then once more through the block
    p.ld(0, C["fxam"])
    p.ld(1, C["fxeq"])
    p.iop(0, 0, "OR", 1)
    p.ld(1, C["fxhp"])
    p.iop(0, 0, "OR", 1)
    p.ld(1, C["fxlp"])
    p.iop(0, 0, "OR", 1)

    def run():
        p.ld(0, C["buf"])
        p.seti(4, 0, "the slot's buffer, again")

        def sample():
            p.ldi(0, 0, 4)
            p.st(C["fxy"], 0)

            def am():
                M.v(p, 13, "amph")
                p.ld(12, C["amdt"])
                p.fop(13, 13, "+", 12)
                M.frac(p, 13)
                M.vs(p, "amph", 13)
                M.sin_(p, L, 9, 13)
                p.fconst(12, 0.5)
                p.fop(9, 9, "*", 12)
                p.fop(9, 12, "-", 9)            # 0.5 - 0.5 sin
                p.ld(10, C["amd"])
                p.fop(9, 10, "*", 9)
                p.fconst(12, 1.0)
                p.fop(9, 12, "-", 9)
                p.ld(0, C["fxy"])
                p.fop(0, 0, "*", 9)
                p.st(C["fxy"], 0)
            p.ld(5, C["fxam"])
            p.ifz(5, "NE", am)

            def eq():
                p.ld(0, C["fxy"])
                M.svf_tick(p, L, 3)
                p.ld(12, C["eqm"])
                p.fop(2, 2, "*", 12)
                p.ld(0, C["fxy"])
                p.fop(0, 0, "+", 2)
                p.st(C["fxy"], 0)
            p.ld(5, C["fxeq"])
            p.ifz(5, "NE", eq)

            def hp():
                p.ld(0, C["fxy"])
                M.svf_tick(p, L, 4, hp=True)
                p.st(C["fxy"], 3)
            p.ld(5, C["fxhp"])
            p.ifz(5, "NE", hp)

            def lp():
                p.ld(0, C["fxy"])
                M.svf_tick(p, L, 5)
                p.st(C["fxy"], 1)
            p.ld(5, C["fxlp"])
            p.ifz(5, "NE", lp)
            p.ld(0, C["fxy"])
            p.stpost(4, 0)
        M.samples(p, L, sample)
    p.ifz(0, "NE", run)


def _shift_by(p: Prog, d: int, s: int) -> None:
    """Rd = LSHIFT Rd BY Rs."""
    p.e(f"R{d} = LSHIFT R{d} BY R{s};")
    if p.run:
        n = p.r[s] & 0xFF
        assert n < 32
        p.setR(d, p.r[d] << n)


def program(L: M.Layout, rings_sw: int, prefix: str = "pk") -> str:
    """perc.asm: entered by the block counter's JUMP (in machine5_live's former place)."""
    p = Prog("emit", prefix=prefix)
    p.spill = L.md.C["ash"]
    p.raw("// perc.asm -- PERC, machine type 5 (docs/perc.md): the owner's Ravel PERC machines")
    p.raw("// (TRX, EFM, GND) on the DN2's DSP. GENERATED by scripts/gen_perc_asm.py from")
    p.raw("// dnfw.perc (one program for this text and its model); do not edit by hand.")
    p.raw("")
    p.raw(".SECTION/PM seg_pmco;")
    p.raw("")
    p.raw(".GLOBAL wr_perc.;")
    p.raw("wr_perc.:")
    for k, r in enumerate(SAVE_REGS):
        p.e(f"DM({SAVE + 4 * k:#x}) = {r};")
    from ..md import core as MDK
    MDK.table_fill(p, L.md)                    # the Machinedrum's sine and tables, 1024 words a block until whole (v0.24: zpack)
    from ..mnm import dpro as MNP
    MNP.build(p, L.md.mnm)                     # v0.26: then DENS's and DDRW's Digibank stand-in, 8 words a block
    p.iconst(0, 0)
    p.st(L.C["mcost"], 0)                      # v0.26: no Monomachine voice rendered yet this block
    mnm_ages(p, L)                             # v0.29: the newest Monomachine voices first
    from . import guard as G
    G.entry(p)                                 # v0.27: the frame's length and the time our voices have
    from ..sampler import machines as SMx2
    from ..sampler.program import V as SV
    from ..waverider import dsp as DSPx
    G.perc_limit(p, [SMx2.TYPE_OF[n] for n in SMx2.ENGINED], DSPx.SMP_STATE_DM, DSPx.SMP_STATE_STRIDE,
                 SV["on"], TRIG_WORD, lambda p, d, k: half(p, d, 148, k),   # v0.49: the samples' time first
                 perc_types=(MACHINE_TYPE, *MNM_TYPES), rests=L.md.mnm.scratch + RESTS_OFF,   # v0.646: and which
                 quiet_blocks=MNM_QUIET_BLOCKS)                                              # voices are playing
    p.ld(0, L.md.mnm.scratch + SETTLE_FRAMES_OFF)   # T17 round 2: one frame more (the settle stamps' clock)
    p.iconst(12, 1)
    p.iop(0, 12, "+", 0)
    p.st(L.md.mnm.scratch + SETTLE_FRAMES_OFF, 0)
    p.iconst(0, 0)
    p.st(L.md.mnm.scratch + PERC_I, 0)
    top = p.label("slot")
    nxt = p.label("next")
    p.place(top)
    order_slot(p, L.md.mnm.scratch + PERC_I)   # v0.29: the newest first
    p.st(L.C["t"], 9)
    p.lsh(12, 9, 9)
    p.lsh(13, 9, 5)
    p.iop(12, 12, "+", 13)
    p.lsh(13, 9, 4)
    p.iop(12, 12, "+", 13)
    p.lsh(13, 9, 2)
    p.iop(12, 12, "+", 13)
    p.iconst(11, RECORDS)
    p.iop(12, 11, "+", 12)
    p.seti(4, 12, "record: 0x2554b8 + 0x234 t")
    raw_type(p, 2)
    _machine_floor(p, L)                       # 0.648-t11: this slot's floor, its machine's (A2)
    _render_type(p)                           # R2=5, R3=1 for Monomachine; native range skips the chain
    p.ipass(0, 2)
    p.iconst(12, MACHINE_TYPE)
    p.e("COMP(R0, R12);")
    other = p.label("other")
    p.jump("NE", other)
    p.ld(0, L.md.C["fill"])                   # v0.26: silent until the tables (sent by the
    p.iconst(12, MDK.Z_N)                     # ColdFire at power-on) are decoded
    p.e("COMP(R0, R12);")
    p.jump("LT", other)
    # 0.648-t6 (the owner: PLAY pressed while the unit loads leaves every Monomachine generator
    # glitched until its voice changes machine): a Monomachine slot also waits, silent and reset
    # as the 'other' path leaves it, until the DSP's power-on work is done: the Digibank stand-in
    # DENS and DDRW read, built 8 words a block after the tables (about 8 s). Its first note after
    # that sets the voice up from whole tables and the loaded kit, as a voice change did by hand.
    # The Machinedrum's machines and the effects are as before.
    def mnm_wait():
        p.ld(0, L.md.mnm.DG["w"])
        p.iconst(12, MNM_BANK_DONE)
        p.e("COMP(R0, R12);")
        p.jump("LT", other)
    p.ifz(3, "NE", mnm_wait)
    def not_mnm():                             # T17 round 2: a Machinedrum voice: T17's floor, its words alone
        p.iconst(0, 0)
        p.st(L.md.mnm.scratch + SETTLE_ME_OFF, 0)
    p.ifz(3, "NE", lambda: settle_check(p, L), not_mnm)   # T17 round 2: a settled voice's floor is its cost x 1.5
    G.around(p, L.C["t"], G.COST_PERC, BUFFERS, lambda: voice(p, L),   # v0.27: if it fits in the frame
             rests=L.md.mnm.scratch + RESTS_OFF, rest_blocks=MNM_QUIET_BLOCKS,   # v0.36: else, the second
             strikes=L.md.mnm.scratch + STRIKES_OFF, steal_at=STEAL_STRIKES,       # time in a note, stolen
             limit=G.LIMIT_PERC,                                                    # v0.49: after the samples' share
             floor_word=L.md.mnm.scratch + FLOOR_OFF,                               # 0.648-t11: its machine's floor
             settle=lambda: settle_played(p, L))                                    # T17 round 2: its count
    p.jump("", nxt)
    # not PERC: its voice is silenced, so a track that comes back to PERC starts clean
    # (v0.12: v0.11 resumed what it had left ringing)
    p.place(other)
    p.ld(9, L.C["t"])
    p.lsh(12, 9, 7)
    p.iconst(11, L.state)
    p.iop(12, 11, "+", 12)
    p.seti(2, 12)
    p.iconst(0, 0)
    M.vs(p, "on", 0)
    p.place(nxt)
    p.ld(0, L.md.mnm.scratch + PERC_I)
    p.iconst(12, 1)
    p.iop(0, 12, "+", 0)
    p.st(L.md.mnm.scratch + PERC_I, 0)
    p.iconst(12, 16)
    p.e("COMP(R0, R12);")
    p.jump("LT", top)
    p.e(f"JUMP {rings_sw:#x};", "smp.asm's wr_smp, then PING (which restores)")
    p.emit_subs()
    CO.emit(p)                                 # 0.648-t17: the type checks above the FX machine's (perc/cold.py)
    p.raw(".wr_perc..end:")
    p.raw("      .type wr_perc.,STT_FUNC;")
    return p.text()


def run_voice(L: M.Layout, read, t: int, mem=None):
    """The model: one slot's block, on memory READ (and MEM's earlier writes, carried
    across blocks). -> (Prog, its memory)."""
    from .dsl import Mem
    mem = mem or Mem(read)
    p = Prog("run", mem=mem)
    p.spill = L.md.C["ash"]
    voice(p, L, t)
    return p, mem

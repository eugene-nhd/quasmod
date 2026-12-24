"""Stereo, stage 3 (docs/stereo-assessment.md): the R pass through stock's voice chain.

Stock's chain (sw 0x1c8ef1) runs all sixteen voices stage by stage: for each of seven stages it
calls the stage once per voice, `CJUMP stage (DB)` with R4 the voice's state, R8 = R12 its block,
two words pushed. The build points each of those seven call sites at a wrapper here. For a voice
with no stereo slot the wrapper jumps straight on to the stage (stock, frame and all). For a
stereo voice it:

  1. keeps the frame the body's call made (the body's pushed words above it);
  2. copies the voice's L state for this stage (its stride) to PRE, and calls the stage for L
     with a CJUMP of its own, returning here;
  3. brings R's copy of the state up to date: a word that something else changed since the
     stage's last call on L (PRE differs from LPOST, what L's call left) follows L; a word only
     the stage itself changed (its filter history, its ramps) stays R's own. LPOST becomes what
     L's call left now. (Both copies are equal from the voice's first stereo block: LPOST starts
     at zero, so every non-zero word comes from L.)
  4. before L's call of the first stage after the body's +4 dB step (0xb80c39 or 0x1cdb56,
     whichever the body calls first; GPEND): if that step changed L's block since the first stage, R's block is multiplied by the same constant (the step is per voice and
     keeps nothing; whether it ran is read from L's block: equal before and after, it did not;
     equal to before x the constant, it did; a silent L keeps the last block's answer);
  5. puts R's state in the voice's own place (L's kept in LPOST) and calls the stage again with
     R8 = R12 = R's block, the same pushed words; then R's state back to its copy, L's back;
  6. puts every register back as L's call left them and returns to the body as the stage would.

Each extra call pushes the ARGS words above our frame again (the body's arguments, where the stage
reads them) and makes its own frame, so every call and return pairs as stock's do. Each wrapper
keeps the stock argument registers, both processing elements’ flags and the incoming core mode. Test mode (DUP): the first
stage's wrapper copies L's block, as the machine rendered it, into R's before L's call, so R's
pass must come out bit for bit L's (the runner's check of the whole pass).
"""

from __future__ import annotations

import pathlib
import re

# Stereo lanes (docs/stereo-lanes.md, ep/stereo, 2026-12-18): every body call into the per-voice chain
# state is mirrored. That state is one region, 0x24eba0..0x254a60: 13 tables end to end, 16 voices
# each, 0x5ec bytes a voice (traced: scripts/sharc_call_sites.py). A stereo voice's R lane has a
# column of its own in each table (RST), started as a copy of L's when the voice claims its slot, and
# every call the body makes on L's column is made again, right after, on R's (R4 R's column, R8/R12
# R's block where they were the voice's): R's state evolves as L's, with no copy in or out and no
# comparison of state.
TABLES = [(0x24EBA0, 0x78), (0x24F320, 0x70), (0x24FA20, 0x60), (0x250020, 0x14), (0x250160, 0x14),
          (0x2502A0, 0x30), (0x2505A0, 0xCC), (0x251260, 0x12C), (0x252520, 0xEC), (0x2533E0, 0x20),
          (0x2535E0, 0x48), (0x253A60, 0xD4), (0x2547A0, 0x2C)]
if sum(st for _b, st in TABLES) != 0x5EC or TABLES[0][0] + 16 * 0x5EC != 0x254A60:
    raise ValueError("the per-voice chain state tables must tile 0x24eba0..0x254a60")
# the EQ (table 7) and Lowpass 4 (table 8) reach past their stride (De-Pattern's footprint,
# sharc_stereo_foot, 2026-11-14; LP4 helper 0xb811f1 writes to +0x160, runner 2026-12-18): R's column holds the span
TABLE_BYTES = [max(st, {7: 0x200, 8: 0x180}.get(t, 0)) for t, (_b, st) in enumerate(TABLES)]
ROFF = [sum(TABLE_BYTES[:t]) for t in range(len(TABLES))]
RSLOT_SHIFT = 11
RSLOT = 1 << RSLOT_SHIFT         # bytes of R's columns a slot
if sum(TABLE_BYTES) > RSLOT:
    raise ValueError("R's columns exceed a slot")
# words the body itself writes into a table (not through a call), copied L to R before each R call
# 1.0-t965 (O-22): table 2's 0x8 and table 5's seven words were missing. Every body store (sw 0x1c8ef1..0x1c9c70) traced
# by the value it changes, 6 filter types, parameters moving (p4/o22g.py): 2: 0x0 0x8; 3, 4: 0x0; 5: 0x4..0x14, 0x1c,
# 0x24 (sw 0x1c913c..0x1c914f, the envelope's words before stage 0's call). Without them R's stage 0 read the words of
# the block its slot was claimed in: R's envelope drifted from L's while the parameters moved.
# 1.0-t16 (Eugene, t14/t15: a held stereo note's R rang on after its release): table 5's 0x28 and 0x2c, the note-on
# and note-off flags. The note-on's are set by stage 1's call (R's too), the note-off's by 0xb80880 at 0x1c91af only (no
# R call: a hook there shares a branch window with the JUMP at 0x1c91ad, hwrules BRANCH-WIN); stage 0 reads and clears
# both (0xb80896, 0xb809e8). The trace's notes ended in the block they started, so R's never differed then (p4/rel5.py)
BODY_WORDS = {2: (0x0, 0x4, 0x8), 3: (0x0, 0x4), 4: (0x0, 0x4), 5: (0x4, 0x8, 0xC, 0x10, 0x14, 0x1C, 0x24, 0x28, 0x2C),
              6: (0x28,)}
# (call site sw, the routine, its table): every body call whose R4 is a voice's column (traced at the
# callee's entry, all six filter types and a type change). Not here: 0xb82440 (R4 outside the region),
# the machine renders, and 0xb81526 at 0x1c9c08 (the comb mix writes a buffer of its own; below)
def _calls() -> list[tuple[int, int, int]]:
    """the traced calls (docs/data/stereo-call-sites.txt), at their CJUMPs, with their table"""
    out = []
    data = pathlib.Path(__file__).resolve().parents[3] / "docs" / "data"
    text = (data / "stereo-call-sites.txt").read_text()
    # every CJUMP in the body (sharc_list.py 0x1c8ef1..0x1c9c70): a call's site is the last CJUMP to
    # its routine before its return
    cj = [tuple(int(x, 16) for x in ln.split()) for ln in (data / "stereo-body-cjumps.txt").read_text().split("\n") if ln]
    for m in re.finditer(r"ret (0x[0-9a-f]+) -> (0x[0-9a-f]+) .*?R4\[v0\] \['(0x[0-9a-f]+)'\]", text):
        ret, tgt, r4 = (int(x, 16) for x in m.groups())
        if ret == 0 or tgt in UNMIRRORED:
            continue
        t = [t for t, (base, st) in enumerate(TABLES) if base <= r4 < base + 16 * st]
        if t:
            site = max(a for a, g in cj if g == tgt and a < ret)
            if ret - site > 12:
                raise ValueError(f"no CJUMP {tgt:#x} just before {ret:#x}")
            out.append((site, tgt, t[0]))
    out.append((0x1C9935, 0x1CDB56, 2))     # 0x1cdb56 between the body's x16 and x1/16 (De-Pattern's
                                            # EXTRA_SITES; not hit by the trace's sounds)
    # the type branches' calls at 0x1c9b7a and 0x1c9b8f (reached from 0x1c9993 and 0x1c99a8; not hit by the
    # trace's sounds; filter type 3 on the runner): the same routines as at 0x1c959f and 0x1c95b4, same tables
    out += [(0x1C9B7A, 0xB81368, 9), (0x1C9B8F, 0xB8265B, 4)]
    out.append((COMB_SITE, 0xB81526, 11))
    return out


# 0xb81526: the comb mix (writes a buffer of its own, mixed into the block by the body after it): not mirrored;
# its call turns the voice mono for the block (R = L from the amp on), as De-Pattern's fallback did
UNMIRRORED = {0xB81526}
COMB_SITE = 0x1C9C08
CALLS = _calls()
# the calls on the voice's block (R8 = R12 = it): they run the block checks (the body's in-between
# scales, LLAST) and their R call gets R's block
BLOCK_CALLS = {0x1C9459, 0x1C94FD, 0x1C959F, 0x1C95B4, 0x1C95C9, 0x1C98AF, 0x1C9935, 0x1C99CC,
               0x1C9BB6, 0x1C9BD1, 0x1C9BE9, 0x1C9C4F}   # the trace's block(R8,R12) not None
FIRST_SITE, AMP_SITE = 0x1C9459, 0x1C99CC
# one wrapper a call site: (site, routine, the table's voice-0 base, its stride), as before
STAGES = [(site, tgt, TABLES[t][0], TABLES[t][1]) for site, tgt, t in CALLS]
TABLE_OF = [t for _s, _g, t in CALLS]
SIZES = [TABLE_BYTES[t] for t in TABLE_OF]
# 1.0-t965, stereo lanes in Elektron's loops (phase 1): the audio half's six stage-major calls (all 16 voices, one stage
# after another: traced, builds/wip/stereo-run/p4/sitetrace.py) get R's lanes at their loops' ends (LANE_HOOKS, below),
# as the DT2's loops run 32 lanes; their call sites keep stock's CJUMP. The parameter half and the filters stay wrapped.
LANE_STAGES = {k for k, (site, *_r) in enumerate(STAGES) if site in (0x1C9459, 0x1C95C9, 0x1C94FD, 0x1C95B4, 0x1C959F,
                                                                       0x1C99CC)}
assert len(LANE_STAGES) == 6
SITES = [(site, k) for k, (site, *_r) in enumerate(STAGES) if k not in LANE_STAGES]
# 1.0-t965: the stages every voice calls every block. At their calls a body pointer walks a voice table, 4 bytes a
# voice (traced, p4/vreg.py, vreg2.py: every voice, filter types 0..5, notes on voices 0, 4 and 9, triggers): in the
# parameter half I15 = 0x254B14 + 4 v at stage 0 (and 1), 0x254B18 + 4 v from stage 2 on; in the filter/machine
# dispatch I2 = 0x254AD8 + 4 v. Their sites enter at wr_st_q<k>, which reads VW[voice] through that pointer and jumps
# without an ALU operation (no flag, no mode saved). Not here: 1 and 10..17 (a trigger's, rare), 35..37 (not seen).
_QSITES = {0x1C9151: ("I15", 0x254B14), 0x1C9268: ("I15", 0x254B18), 0x1C929B: ("I15", 0x254B18),
           0x1C92B0: ("I15", 0x254B18), 0x1C98AF: ("I2", 0x254AD8),
           **{s_: ("I15", 0x254B18) for s_ in (0x1C9716, 0x1C9733, 0x1C9747, 0x1C975E, 0x1C976F, 0x1C97B7, 0x1C97CD,
                                               0x1C9831, 0x1C9842, 0x1C988B, 0x1C989F)},
           **{s_: ("I2", 0x254AD8) for s_ in (0x1C9BB6, 0x1C9BD1, 0x1C9BE9, 0x1C9C4F, 0x1C9C08)},
     # 1.0-t965: the note-start stages (p4/vreg2.py: 1 on voices 0, 4, 9; 10..17 on voices 0, 4, the parameter half's
     # pointer as at 18..28, traced on all 16)
     0x1C91BB: ("I15", 0x254B14),
     # 35..37, every block (p4/vreg3.py, parameters moving: voices 0, 4, 9, 13, all filter types)
     **{s_: ("I5", 0x254A60) for s_ in (0x1C9935, 0x1C9B7A, 0x1C9B8F)},
     **{s_: ("I15", 0x254B18) for s_ in (0x1C964B, 0x1C9673, 0x1C9684, 0x1C9692, 0x1C96AA, 0x1C96B3, 0x1C96BE, 0x1C96CB)}}
QUICK = {k: _QSITES[site] for k, (site, *_r) in enumerate(STAGES) if site in _QSITES}
assert len(QUICK) == len(_QSITES) == 33 and not set(QUICK) & LANE_STAGES
VW_D = 7                          # sw from wr_st_qb<k> to wr_st_qs<k> (checked against the assembly: tests, hook ABI)
# 1.0-t965 phase 2: parameter stages whose R call is L's call over again (no audio in, the same words out): R's words
# are L's, copied, and R's call not made. The words each writes (byte offsets in its table's column), traced on every
# call of 6 filter types with the parameters moving (p4/wset.py) and complete: every instruction of the routine ran
# (p4/cover.py), each store always lands on the same word, and the code not run (a shared maths helper of 21's) has no
# store. R's words were L's on every block (p4/phase2.py, R = -L/2). Every unrun path of each, walked through its
# jumps to where it rejoins run code or returns (p4/walk2.py), has no store.
COPY_R = {3: (0x0, 0x4, 0x8, 0xC, 0x10, 0x14),                   # table 9
          4: (0x0, 0x4, 0x8, 0xC, 0x10, 0x14, 0x18),             # table 12
          21: (0x0, 0x4, 0x8, 0xC, 0x10, 0x38, 0x3C, 0x40),      # table 8
          # table 7: its own code all run, its loop a fixed LCNTR = 4 (0xb81c4d), its helpers' code not run no store
          19: tuple(range(0x4, 0x28, 4)) + tuple(x + d for x in range(0x30, 0x11C, 0x1C) for d in (0, 4, 8)),
          # table 10 (one routine, 0xb80607): the code not run has no store (a stack load in a helper)
          23: (0x8, 0x28, 0x2C, 0x3C), 27: (0x8, 0x28, 0x2C, 0x3C),
          # table 11: unrolled, one store an instruction; the code not run is store-free (p4/walk2.py: 0xb81794 is
          # not an instruction, the runner runs 0xb81792 (16-bit), 0xb81793, 0xb81795)
          25: (0xC, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x2C, 0x30, 0x34, 0x48, 0x4C, 0x50, 0x64, 0x68, 0x6C, 0x80, 0x84,
               0x88, 0x9C, 0xA0, 0xA4, 0xB8, 0xBC, 0xC0)}
COPY_FLAG = 4                     # CURFL's bit: L's call, then COPY_R's words; CURTR holds the copy's address - 1


def entry_label(k: int) -> str:
    """the label stage K's call site jumps to"""
    return f"wr_st_q{k}" if k in QUICK else f"wr_st_t{k}"
# the block calls' index for the per-slot scale memory (DMEM: 16 a slot)
DIDX = {}
for _k, (_site, *_r) in enumerate(STAGES):
    if _site in BLOCK_CALLS:
        DIDX[_k] = len(DIDX)
if len(DIDX) > 15:                 # 15: any other call found on the block at run time
    raise ValueError("DMEM holds 16 block calls a slot")
# Not wrapped: 0xb81526 (sw 0x1c9c08, the comb filters): it writes a buffer of its own that the
# body then mixes into the block (sw 0x1c9c12..0x1c9c44). L's block changes there in a way no
# check below recognises, so the voice falls back to mono for the rest of the block (MONO).
# Between stages the body may scale L's block by a constant (its +4 dB step after the first
# stage, x16 and x1/16 around 0x1cdb56's second site): each wrapper after the first compares L's
# block on entry with what the last wrapper left (LLAST) and scales R the same.
CONSTS = (0x3FCADE01, 0x41800000, 0x3D800000)     # +4 dB (sw 0x1c948c), 16.0, 1/16
GAIN = CONSTS[0]
SLOTS = 8                        # stereo voices at most (stereo lane, 2026-12-19: Eugene, raise it, with the budget below;
                                 # the per-slot lists sized by SLOTS (SLOT_L1, the L2 blocks); B3: 2, Eugene 2026-12-17: 1-2)
BLOCK = 32                       # samples a block

# FR-02 placement: preserves this fork's FX code; this relocation awaits the M4 gate.
CODE_L2 = 0x200B0400  # FR-02: after this fork's MFX2Z; upstream address overlaps MFX2
CODE_SW = 0xB80000 + (CODE_L2 - 0x20000000) // 2
# stereo lanes: the data is what it holds (R's columns, no LPOST), ending where it did (0x200B7BC0); the code
# has the rest of the span (FR-02's DATA_L2 was 0x200B3A00, 0x41C0 bytes)
DATA_END = 0x200C0000          # stereo lane (2026-12-19): up to the front door, the sample machines' old room (was 0x200B7BC0)
# stereo lane (2026-12-19): the per-slot blocks sized by SLOTS (4 fitted 0x200 each before), offsets from DATA_L2
_BLK = 128 * SLOTS                                     # a 32-float block a slot
_O_RBLK = 0x680
_O_LAMP = _O_RBLK + _BLK
_O_LLAST = _O_LAMP + _BLK
_O_R1RAMP = _O_LLAST + _BLK
_O_RDEC = _O_R1RAMP + _BLK
_O_SNAP_PRE = _O_RDEC + ((48 * SLOTS + 0xFF) & ~0xFF)  # 12 decimator words a slot (program.DEC_STRIDE)
_O_SNAP_POST = _O_SNAP_PRE + 0x100
_O_RST = _O_SNAP_POST + 0x100
DATA_BYTES = (_O_RST + SLOTS * (1 << 11) + 16 + 16 * SLOTS + 0x3F) & ~0x3F
DATA_L2 = DATA_END - DATA_BYTES
# Hot bookkeeping is in the already zero-filled L1 gap after MFX2's per-block
# words and before the still-active RING MOD scratch at 0x2e2500. The audio
# blocks and per-channel histories keep their L2 addresses. No DSP arithmetic
# or register/flag preservation changes; every native voice visits the probes.
HOT_L1 = 0x2E2000
HOT_BYTES = 0x4B0

ANY = HOT_L1 + 0x00             # stereo slots in use (0: every wrapper jumps straight on)
SLOT = HOT_L1 + 0x04            # the slot being run
SAVE_I7 = HOT_L1 + 0x08         # I7 before an extra call's argument copies
ODD = HOT_L1 + 0x0C             # wrappers where L's block changed in a way not recognised (diagnostic)
CURK = HOT_L1 + 0x10            # the wrapper running: its stage,
CURN = HOT_L1 + 0x14            # its stride in words,
CUROFF = HOT_L1 + 0x18          # its offset in a slot's state copy,
CURFL = HOT_L1 + 0x1C           # bit 0 the first stage, bit 1 the amp,
CURTL = HOT_L1 + 0x20           # its L call's trampoline - 1,
CURTR = HOT_L1 + 0x24           # its R call's
RING_PHASE = HOT_L1 + 0x28      # phase before the extra right-channel ring render
ACTIVE = HOT_L1 + 0x2C          # FR-02: playing or triggered on entry; retain a terminal block
ARGS = 6                         # words above the frame copied for each extra call (every stage reads
                                 # at most four: its pushed words and the slot the body reserves)
# stage 2b, the render (dnfw.sampler.program.stereo_voice): a stereo voice's sample is read
# twice a block, L then R (the reader's weights: 0 0 the mix, 1 -1 L, -1 1 R, see fetch)
STW_L = HOT_L1 + 0x30           # the reader's weights (float): out = fa + fb + WL fa + WR fb
STW_R = HOT_L1 + 0x34
STBUF = HOT_L1 + 0x38           # the voice's block, when not stock's (R's run: RBLK[slot])
STSL = HOT_L1 + 0x3C            # the slot of the voice being rendered (-1: none)
STMIX = HOT_L1 + 0x40           # 1: its L run read the mix (a new stereo note), run again
STCTR = HOT_L1 + 0x44           # a loop counter
STPASS = HOT_L1 + 0x48          # stereo_voice's pass: 0 first, 1 L again, 2 R; 3 done (4, 5: next is R, L again)
# stereo lane (2026-12-19): the per-slot lists in SLOT_L1, the L1 the effects' scratch and state left (quasmod step 4a;
# 0x2e2600..0x2e3b00: after RING MOD's scratch, before its state, dsp.MFX_STATE_DM), sized by SLOTS
SLOT_L1 = 0x2E2600
VOICE = SLOT_L1                 # [slot]: the voice
DUP = VOICE + 4 * SLOTS         # [slot]: test mode, R's block is L's as rendered
MONO = DUP + 4 * SLOTS          # [slot]: this block, R is L from here on (an unrecognised change)
LADDR = MONO + 4 * SLOTS         # [slot][stage]: cached stock state address, zero for every free slot
SAVE_IN = HOT_L1 + 0x200        # R0..R15 and I0, I1, I3, I4 as the body called
SAVE_OUT = HOT_L1 + 0x280       # the same, as L's call returned
SAVE_SUM = HOT_L1 + 0x300       # the sum hooks' register save
RING_CUR = HOT_L1 + 0x358       # right ring-filter state address during a pass
INJ_SLOT = HOT_L1 + 0x35C       # stereo slot of the target of the current injection
TAIL = LADDR + 4 * SLOTS * 13    # [slot]: previous post-chain L or R block had nonzero output (13: len(TABLES), below)
DMEM = TAIL + 4 * SLOTS          # [slot][stage]: the last scale recognised (0 none, j: CONSTS[j - 1]); unused since B3b
LANE_SAVE = DMEM + 64 * SLOTS   # 1.0-t965: the lane hooks' register save (SAVED, the status frame, then I12 M4 S2)
LANE_X = LANE_SAVE + 116          # I12, M4, S2
SLOT_BYTES = LANE_X + 16 - SLOT_L1
# B4 (stereo lanes): one pass reads both channels (render's machines: ONESHOT, REPITCH, GRID); in DMEM's old place
DUAL = HOT_L1 + 0x380           # 1: this pass may read both channels (the voice holds a slot)
DUSED = HOT_L1 + 0x384          # 1: render read both channels this pass (no R pass follows)
DXR = HOT_L1 + 0x388            # R's 96 kHz pair (the x, y of render's L)
DYR = HOT_L1 + 0x38C
DL = HOT_L1 + 0x390             # L's decimated sample, held while R's is made
DROUT = HOT_L1 + 0x394          # R's next output word (RBLK[slot])
DRDEC = HOT_L1 + 0x398          # R's decimator words (RDEC[slot])
REFWHY = HOT_L1 + 0x39C         # 1.0-t963: why stereo notes played mono, cumulative, a byte each (wrapping at 256;
                                # the readout's difference over its seconds): window 6's last word
WHY_SLOT, WHY_ROOM, WHY_BUDGET, WHY_CUTTING = 1, 1 << 8, 1 << 16, 1 << 24     # no slot free; no room for time; the
                                # block's budget spent; the guard cut voices lately (CUT_AGE < CUT_QUIET)
HTRACK = HOT_L1 + 0x3A0         # 1.0-t964: the claiming voice's track, while the claim looks for a slot to hand over
SBLK = HOT_L1 + 0x3A4           # 1.0-t965: [slot] its voice's block (VOICE_BLOCK[VOICE[slot]]), set when the slot is taken
# 1.0-t965 (the quick entry): [voice] 0, the voice holds no slot (its calls go straight to the stock routine), or VW_D,
# it does (the full entry, wr_st_t<k>). Kept with STMASK by the sampler's claim and free (program._vw_put). In the hot
# gap after PANTMP, zero at boot; QSAVE: I0, I13, M13 while the quick entry runs.
VW = HOT_L1 + 0x100
QSAVE = VW + 4 * 16
                                # and at each block's start (program.stereo_rblk_clear), for the wrappers and the hooks
# stereo lane (2026-12-21, the guard for quasmod, step 2b: Eugene, "when time runs short: stereo width first"): the
# guard's plan (perc.guard.plan) marks a stereo note to give its width up (PLAN_DEMOTE); at its voice's turn its slot
# fades: L and R each move to the mix by 1/FADE_BLOCKS of their difference a block (program._fade), then the slot is
# freed and the note plays its mix to its end, as past the cap. No step: each block moves L and R by 1/8 of L - R.
FADE_BLOCKS = 8                  # 8 blocks, 5.3 ms
FADEMASK = SBLK + 4 * SLOTS     # bit t: voice t's slot fading (with STMASK's bit; both cleared as the slot is freed)
FADEN = FADEMASK + 4            # slots fading (the plan counts their R work as ending)
FADE = FADEN + 4                # [slot]: 0, not fading; FADE_BLOCKS + 1 .. 2, fading (the weight k - 1 / FADE_BLOCKS
                                # after this block's step); 1: the mix played, the slot freed at the voice's next turn
assert FADE + 4 * SLOTS <= HOT_L1 + 0x480     # SUM_STATUS
PRE = DATA_L2 + 0x480            # L's state for this stage before its call (0x200 bytes at most)
RBLK = DATA_L2 + _O_RBLK         # [slot]: R's block, 32 float32
LAMP = DATA_L2 + _O_LAMP         # [slot]: L's block as the amp left it (the post-amp ramps, below)
LLAST = DATA_L2 + _O_LLAST       # [slot]: L's block as the last wrapper left it
R1RAMP = DATA_L2 + _O_R1RAMP     # [slot]: the first post-amp ramp (from the hook between the two)
RDEC = DATA_L2 + _O_RDEC         # [slot]: R's decimator history (12 words)
SNAP_PRE = DATA_L2 + _O_SNAP_PRE  # the voice's own words before its L run (48 words)
SNAP_POST = DATA_L2 + _O_SNAP_POST  # ... and after it
ONE = 0x3F800000                 # 1.0

MID_SITE, MID_STOCK = 0x1C9A3A, "R1 = 0x4f800000;"            # between the two ramp loops
OFF = [ROFF[t] for t in TABLE_OF]   # each wrapper's table's offset in a slot's R columns
STATE_BYTES = sum(TABLE_BYTES)
SLOT_STRIDE = RSLOT
RST = DATA_L2 + _O_RST           # [slot]: R's columns, RSLOT apart
LPOST = RST + SLOTS * SLOT_STRIDE   # (no longer used: the end of R's columns)
RARGS = LPOST                    # R's call: R4, R8, R12

# stage 4: the voices into the tracks (sw 0x1c2512..0x1c2557, docs/stereo-assessment.md). Each
# voice's block x a gain is added to both halves of its track's buffer (64 words a track: L half,
# R half); the mixer takes them on. The gain: 11.6266 (0x413a068e) on the first sample, then
# minus 0.37505 (0x3ec006c4) a sample when the voice's fade word is not zero (a fade out), else
# flat. The hook after the sum turns a stereo voice's share of its track's R half from L into R.
#
# Between the amp and the sum the body runs two per-voice gain ramps on the blocks (sw 0x1c99ed and
# 0x1c9a59: each sample x a value that moves by a step; a level ramp and a fade). They are not
# copied: the amp's wrapper keeps L's block (LAMP) and fills it with 1.0, so the ramps leave their
# own values in it. A hook between the two loops keeps the first ramp (R1RAMP) and fills the block
# with 1.0 again; the hook before the sum makes L = r2 x (r1 x LAMP) and R = r2 x (r1 x R), stock's
# own multiplies in its order.
SUM_PRE_SITE, SUM_PRE_STOCK = 0x1C2512, "R4 = 0x413a068e;"     # the instruction before the sum
# the pan stage (sw 0x1c9ae7..0x1c9b30, measured 2026-11-25 with the runner's G12): for each voice
# its block x an L gain ramp to STEREO_BUF + 0x100 v and x an R gain ramp to that + 0x80, through
# the table STEREO_PTR (voice v: its L address, its R address). The R gain is the voice's word
# at PAN_GR0 + PAN_STRIDE v, its step a sample at PAN_STEP_R + PAN_STRIDE v (first sample: the
# gain as it stands). The hook is on the instruction that leaves SIMD after the loop before it.
PAN_SITE, PAN_STOCK = 0x1C9AD2, "BIT CLR MODE1 0x200000;"
# De-Pattern's v0.76-t5 (firmware/ 6259c865): 0x1c apart from 0x254f74 (stock's loop steps I4 by a post-modify of 7
# normal words). 0x38 from 0x254f90 (t1..t4, and kittito's copy until 2026-12-18) gave voice v voice 2v+1's R gain
# and, for v >= 8, a word past the 16 gains (zero): R silent on voices 9..16 on units (NiKo's report). A runner without
# De-Pattern's G13 steps that instruction wrongly, so emulator checks at centre pan pass either way.
PAN_GR0, PAN_STEP_R, PAN_STRIDE = 0x254F74, 0x254F7C, 0x1C
STEREO_PTR, STEREO_BUF = 0x258EE8, 0x257EE8
PANRED = HOT_L1 + 0x4C          # 1: the pan hook sent an R side to PANTMP this block
PANTMP = HOT_L1 + 0x80          # 32 words: stock's own R side of a stereo voice (L x the R gain), dropped
SUM_POST_SITE, SUM_POST_STOCK = 0x1C2557, "I2 = 0x25b768;"     # the instruction after it
TRACK_BUF = 0x259F68             # 16 tracks x 64 words
VOICE_TRACK = 0x257898           # each voice's track word
VOICE_FADE = 0x2578B8            # 16 packed retrigger bytes (stock sw 0x1c2520)
# The pan-stage load at sw 0x1c9aea uses a contiguous per-voice table.
# 0x257ea8 aliases a different voice on high slots (upstream stereo v0.76-t3).
VOICE_BLOCK = 0x254A60
SUM_GAIN, SUM_STEP = 0x413A068E, 0x3EC006C4

assert STATE_BYTES <= SLOT_STRIDE and RARGS + 16 <= DATA_L2 + DATA_BYTES
assert len(TABLES) == 13 and LADDR + 4 * SLOTS * len(TABLES) <= TAIL
assert LANE_X + 16 == SLOT_L1 + SLOT_BYTES and SLOT_L1 + SLOT_BYTES <= 0x2E3B00 and len(DIDX) <= 16
assert SNAP_POST + 4 * 48 <= RST
RING_STATE = RARGS + 16             # 16 bytes per slot: low, band, valid, spare
assert RING_STATE + 16 * SLOTS <= DATA_L2 + DATA_BYTES
assert DATA_L2 + DATA_BYTES <= 0x200C0000          # the front door's code (dsp.PERC_L2_LOAD)

SAVED = [f"R{r}" for r in range(16)] + ["I0", "I1", "I3", "I4"]
# 1.0-t965: the registers a stock stage changes, traced in the emulator (builds/wip/stereo-run/p4/regtrace.py: every
# wrapped call of one stereo voice, each filter type, 291 calls): the calling convention's scratch registers. Of
# SAVED, these: R0 R1 R2 R4 R8 R12 I4 (and I12 I13 M4 M12 B13 S2, which the wrapper never kept). Every other
# register came back as it went in. The flags of both elements are kept as L's call left them (in SIMD a stage
# changes ASTATY: the hook ABI check's SIMD case).
STAGE_SCRATCH = ("R0", "R1", "R2", "R4", "R8", "R12", "I4")
# 1.0-t965: the registers the generic wrapper writes itself (besides R0, R1, I0, saved at its entry, and I12, I7):
# with the stage's inputs (R4 R8 R12), all it saves at SAVE_IN and puts back before each call; every other
# register is the body's throughout (no stage changes it: STAGE_SCRATCH). I1 and I3 run linear (L1 L3 0).
WRAP_WORK = ("R2", "R3", "R4", "R8", "R12", "R13", "R14", "R15", "I1", "I3")
WRAP_LENGTHS = ("L1", "L3")
STATUS = ("ASTATX", "ASTATY", "STKYX", "STKYY")
LENGTHS = ("L0", "L1", "L3", "L4")
# Three independent frames: input snapshot (used twice), stock L return and inline sum hooks.
SUM_STATUS = HOT_L1 + 0x480
RIGHT_ARG = SUM_STATUS + 9 * 4
# t961 (Eugene: "never cut a note for width"; t960 on the unit: with 8 stereo tracks the stock's tail grew ~50k, the
# guard's limit fell by as much and it cut voices, heard as level dips): a claim needs CUT_QUIET blocks with no voice
# left out (the guard's SKIPS unchanged)
SKIPS_SEEN = RIGHT_ARG + 4                  # the guard's SKIPS at the last block
CUT_AGE = RIGHT_ARG + 8                     # blocks since SKIPS last moved (at most CUT_QUIET; readout)
CUT_QUIET = 750                             # half a second of 0.67 ms blocks
assert CUT_AGE + 4 == HOT_L1 + HOT_BYTES <= 0x2E2500
assert SAVE_IN + 29 * 4 <= SAVE_OUT and SAVE_OUT + 29 * 4 <= SAVE_SUM
assert PANTMP + 4 * 32 <= VW and QSAVE + 12 <= SAVE_IN

def frame_status(at: int) -> int:
    return SUM_STATUS if at == SAVE_SUM else at + 20 * 4


assert SAVE_SUM + 4 * len(SAVED) <= RING_CUR and TAIL + 4 * SLOTS <= DMEM
# stereo lane (2026-12-19, owner: "raise the limit, assuming we have a way to handle DSP overload"): a stereo note takes
# a slot only in its first block and only if the time left covers its R pass; else it plays its mix (mono) to its end.
# BUDGET: at each block's start the guard's SPARE (the last frame's time after its busy stretch, perc.guard.frame_spare;
# 0, not measured: no limit), less CLAIM_COST for each slot taken this block. CLAIM_NEED: what a claim must find left,
# the R pass's cost (the runner's estimate for one stereo voice, B4: +8.05 % of a frame, 53.7k cycles, rounded up) and a
# margin of a sixteenth of a frame. To tune from the unit's load readings.
BUDGET = HOT_L1 + 0x360
# 1.0-t957 on the unit (2026-12-19, readout during 8 looping stereo tracks): a voice in stereo cost 22,161..25,840 cycles,
# one started mono 20,081..21,449 (COST_SMP): the R side adds ~1-5k since B4 reads both channels in one pass, not the
# runner's pre-B4 53.7k. With 60k, 96 of 112 stereo notes in 30 s played mono. About twice the largest measured.
# 1.0-t962 (Eugene's unit, 2026-12-19, 8 stereo tracks): in stereo 20,205..21,471 cycles, the mix 20,160..20,225
# (COST_SMP): R adds ~1.3k at most now. 1.0-t963 tried 6,000: with 8 stereo tracks the stock's chain after the voices
# (TAIL) took 312k against 224k in mono, ~11k a stereo voice, and the guard left out 229 notes in 30 s. Back to 12,000.
CLAIM_COST = 12_000
# 1.0-t958 on the unit (2026-12-19, 8 stereo tracks starting together): no claim in 30 s. Each new note of the block was
# reserved at the guard's FLOOR_SMP (30,000); the unit measured a note at 20,071..22,667 (COST_SMP). NEW_EST: what the
# claim reserves for each other new note, and for its own (with CLAIM_COST): the largest measured, rounded up.
NEW_EST = 23_000
CLAIM_NEED = CLAIM_COST + 666_667 // 16
BUDGET_UNKNOWN = 0x3FFFFFFF
# stereo lane (2026-12-19, t956 on the unit: 8 looping stereo tracks, 195 notes left out in 30 s while SPARE held 16 %):
# the budget asks the guard too. A claim also needs the guard's room at the voice's turn: LIMIT less how far into the
# frame the voice began (START - MARK0), its own mono pass (FLOOR_SMP), the R pass (CLAIM_COST) and NEWRES, a FLOOR_SMP
# for each new note of the block still to come, so a stereo note never pushes a newer note past the guard's limit: it
# plays mono instead. LIMIT 0 (not measured yet): no room check, as BUDGET_UNKNOWN.
NEWRES = HOT_L1 + 0x364         # the new notes still to come this block, a FLOOR_SMP each (set at the block's start)
STMASK = HOT_L1 + 0x368         # bit t: voice t holds a stereo slot (readout)
FBMASK = HOT_L1 + 0x36C         # bit t: voice t's last stereo note started mono: budget, room or every slot taken (readout)
CLAIMS = HOT_L1 + 0x370         # stereo notes that took a slot, cumulative (readout)
REFUSED = HOT_L1 + 0x374        # stereo notes that started mono, cumulative (readout)
STOFF = HOT_L1 + 0x378          # bit t: voice t's sound is set MONO (machines.ST_REC at its top): no claim (readout)
ROOM = HOT_L1 + 0x37C                       # t959: the room the last claim check found (signed; below 0: refused for time)
STATUS_WIN = BUDGET              # the readout's window 6: BUDGET .. 16 words (machines.GUARD_WIN_*)


def guard_win_base(w: int) -> int:
    """the DSP address of the readout's window W's first word (machines.GUARD_WIN_*): 0..4 the guard's, 5 the owed
    notes' ages, 6 STATUS_WIN. (Here, not in live.py: tools/dn2diag.py imports it on a computer without the OS files.)"""
    from ..perc import guard as G
    from . import machines as SM
    assert 0 <= w < SM.GUARD_WINS == 7
    return {5: G.OWED_AGES, 6: STATUS_WIN}.get(w, G.GUARD + 64 * w)
assert SAVE_SUM + 4 * len(SAVED) <= RING_CUR and INJ_SLOT + 4 <= BUDGET and ROOM + 4 <= HOT_L1 + 0x380


def laddr(slot: int, t: int) -> int:
    """LADDR[slot][table t]: the slot's voice's L column in table T (0: the slot is free)"""
    return LADDR + 4 * (len(TABLES) * slot + t)


def voice_laddr(v: int) -> list[int]:
    """voice V's L column in each table (what LADDR holds for a stereo voice)"""
    return [base + v * stride for base, stride in TABLES]


class _Asm:
    def __init__(self):
        self.lines: list[str] = []

    def e(self, text: str, note: str = "") -> None:
        line = f"      {text}"
        self.lines.append(line.ljust(40) + f"// {note}" if note else line)

    def label(self, name: str) -> None:
        self.lines += [f".GLOBAL {name}.;", f"{name}.:"]

    def jump(self, cond: str, name: str) -> None:
        pre = f"IF {cond} " if cond else ""
        self.lines.append(f"      {pre}JUMP 0x0;".ljust(40) + f"// -> {name}.")

    def jump_abs(self, cond: str, addr: int, note: str) -> None:
        pre = f"IF {cond} " if cond else ""
        self.lines.append(f"      {pre}JUMP {addr:#x};".ljust(40) + f"// {note}")

    def scalar_mode(self, at: int) -> None:
        # Absolute DAG-register transfers work the same in scalar and SIMD modes.
        self.e(f"DM({at + 16 * 4:#x}) = I0;")
        self.e("I0 = MODE1;")
        self.e("BIT CLR MODE1 0x200000;", "only PEYEN changes, preserving IRQ and register-bank bits")
        self.e("NOP;")
        self.e(f"DM({frame_status(at):#x}) = I0;")

    def restore_mode(self, at: int) -> None:
        self.e(f"I0 = DM({frame_status(at):#x});")
        self.e("MODE1 = I0;")
        self.e("NOP;")
        self.e(f"I0 = DM({at + 16 * 4:#x});")

    def status(self, at: int, regs, *, restore: bool = False) -> None:
        for reg in regs:
            addr = frame_status(at) + 4 * (1 + STATUS.index(reg))
            if restore:
                self.e(f"R0 = DM({addr:#x});")
                self.e(f"{reg} = R0;")
            else:
                self.e(f"R0 = {reg};")
                self.e(f"DM({addr:#x}) = R0;")

    def probe_save(self, at: int) -> None:
        self.scalar_mode(at)
        self.e(f"DM({at:#x}) = R0;")
        self.status(at, ("ASTATX", "STKYX"))

    def probe_restore(self, at: int) -> None:
        self.status(at, ("ASTATX", "STKYX"), restore=True)
        self.e(f"R0 = DM({at:#x});")
        self.restore_mode(at)

    def save(self, at: int, args_saved: bool = False, *, live=None) -> None:
        if not args_saved:
            self.scalar_mode(at)
        for k, reg in enumerate(SAVED):
            if k != 16 and (not args_saved or k > 1) and (live is None or reg in live):
                self.e(f"DM({at + 4 * k:#x}) = {reg};")
        flags = ("ASTATY", "STKYY") if args_saved else STATUS
        self.status(at, flags if live is None else ("ASTATX", "STKYX"))
        for k, reg in enumerate(LENGTHS, 5):
            if live is None or "I" + reg[1:] in live:
                self.e(f"DM({frame_status(at) + 4 * k:#x}) = {reg};")
                self.e(f"{reg} = 0;")

    def restore(self, at: int, right: bool = False, *, live=None) -> None:
        for k, reg in enumerate(SAVED):
            if k not in (0, 16) and (live is None or reg in live):
                addr = RARGS + {4: 0, 8: 4, 12: 8}[k] if right and k in (4, 8, 12) else at + 4 * k
                self.e(f"{reg} = DM({addr:#x});")
        for k, reg in enumerate(LENGTHS, 5):
            if live is None or "I" + reg[1:] in live:
                self.e(f"{reg} = DM({frame_status(at) + 4 * k:#x});")
        self.status(at, STATUS if live is None else ("ASTATX", "STKYX"), restore=True)
        self.e(f"R0 = DM({at:#x});")
        self.restore_mode(at)

    def call_stage(self, target: str, back: str) -> None:
        """the body's call again from inside our frame: the ARGS words above our frame (the
        body's pushed arguments, as the stage reads them: DM(1..ARGS, I6)) pushed again, then
        CJUMP (DB) with the frame pushed, back to BACK; after it, I7 as before the copies"""
        self.e(f"DM({SAVE_I7:#x}) = I7;")
        for j in range(ARGS, 0, -1):
            self.e(f"R2 = DM({j}, I6);")
            self.e("DM(I7, M7) = R2;")
        self.e(f"CJUMP {target} (DB);")
        self.e("DM(I7, M7) = R2;")
        self.lines.append("      DM(I7, M7) = 0x0;".ljust(40) + f"// return address - 1: {back}. - 1")


HW_LOOP_MIN = 3    # 1.0-t965: bodies this long or longer run as hardware loops


def _loop(a: _Asm, name: str, n: int, ops) -> None:
    """N times OPS (each iteration's instructions, post-modifying with M6 = 1, the ABI's).
    1.0-t965: as Elektron's own loops (0x1c99ed: LCNTR = n, DO ... UNTIL LCE), a hardware loop when the body has
    HW_LOOP_MIN instructions or more and no branch: no count or jump an iteration. The loop stack holds an enclosing
    loop's count (the +4 dB hook's runs inside stock's 0x1c9478 loop). A shorter body keeps the count in R15 (the
    SHARC+'s short-loop rules not taken on)."""
    start = len(a.lines)
    a.label(name)
    ops()
    body = a.lines[start + 2:]
    ins = [k for k, l in enumerate(body) if l.startswith("      ") and l.split("//")[0].strip().endswith(";")]
    if n >= 1 and len(ins) >= HW_LOOP_MIN and not any(w in l.split("//")[0] for l in body for w in ("JUMP", "CALL", "RTS", "LCNTR")):
        last = start + 2 + ins[-1]
        a.lines[last:last] = [f".GLOBAL {name}_e.;", f"{name}_e.:"]
        a.lines.insert(start, f"      LCNTR = {n}, DO {name}_e. UNTIL LCE;")
        return
    a.lines.insert(start, f"      R15 = {n};")
    a.e("R15 = R15 - 1;")
    a.jump("NE", name)


def _copy(a: _Asm, name: str, n: int) -> None:
    """N words from I1 on to I3 on. Clobbers R0, R15, I1, I3."""
    def ops():
        a.e("R0 = DM(I1, M6);")
        a.e("DM(I3, M6) = R0;")
    _loop(a, name, n, ops)


def _set(a: _Asm, i: int, addr: int) -> None:
    a.e(f"R0 = {addr:#x};")
    a.e(f"I{i} = R0;")


def _loop_n(a: _Asm, name: str, ops) -> None:
    """CURN times OPS (the running wrapper's stride in words). Counts in R15."""
    a.e(f"R15 = DM({CURN:#x});")
    a.label(name)
    ops()
    a.e("R15 = R15 - 1;")
    a.jump("NE", name)


def _copy_n(a: _Asm, name: str) -> None:
    """CURN words from I1 on to I3 on. Clobbers R0, R15, I1, I3."""
    def ops():
        a.e("R0 = DM(I1, M6);")
        a.e("DM(I3, M6) = R0;")
    _loop_n(a, name, ops)


def _state_copy(a: _Asm, base: int, i: int) -> None:
    """I<i> = BASE + CUROFF + SLOT x SLOT_STRIDE (a slot's copy of the running stage's state).
    Clobbers R12, R13."""
    a.e(f"R13 = DM({SLOT:#x});")
    a.e("R12 = LSHIFT R13 BY 10;", "slot x 0x600")
    a.e("R13 = LSHIFT R13 BY 9;")
    a.e("R12 = R12 + R13;")
    a.e(f"R13 = DM({CUROFF:#x});")
    a.e("R12 = R12 + R13;")
    a.e(f"R13 = {base:#x};")
    a.e("R13 = R13 + R12;")
    a.e(f"I{i} = R13;")


def _voice_block_r3(a: _Asm) -> None:
    """R3 = the running slot's voice's block (stock's table). Clobbers R12..R14, I1."""
    a.e(f"R14 = DM({SLOT:#x});")
    a.e("R12 = LSHIFT R14 BY 2;")
    a.e(f"R13 = {SBLK:#x};", "1.0-t965: the slot's voice's block, kept (SBLK)")
    a.e("R13 = R13 + R12;")
    a.e("I1 = R13;")
    a.e("R3 = DM(0, I1);", "the voice's block")


def _r_column(a: _Asm, i: int) -> None:
    """I<i> = R's column in the running call's table: RST + SLOT << RSLOT_SHIFT + CUROFF.
    Clobbers R12, R13."""
    a.e(f"R12 = DM({SLOT:#x});")
    a.e(f"R12 = LSHIFT R12 BY {RSLOT_SHIFT};")
    a.e(f"R13 = DM({CUROFF:#x});")
    a.e("R12 = R12 + R13;")
    a.e(f"R13 = {RST:#x};")
    a.e("R13 = R13 + R12;")
    a.e(f"I{i} = R13;")


def _push_and_go(a: _Asm, tramp: int, *, right: bool = False) -> None:
    """the body's call again from inside our frame: the ARGS words above our frame (the body's
    pushed arguments, as the stage reads them: DM(1..ARGS, I6)) pushed again, then on to the
    running wrapper's trampoline (TRAMP: CURTL or CURTR), which makes the CJUMP"""
    a.e(f"DM({SAVE_I7:#x}) = I7;")
    for j in range(ARGS, 0, -1):
        a.e(f"R2 = DM({j}, I6);")
        a.e("DM(I7, M7) = R2;")
    _lean_restore_in(a, right)
    a.e(f"I12 = DM({tramp:#x});")
    a.e("JUMP (M14, I12);", "not delayed: not the return idiom (JUMP (M14, I12) (DB))")


def _flag(a: _Asm, bit: int, skip: str) -> None:
    """on to SKIP unless the running wrapper's flag BIT is set. Clobbers R0, R1."""
    a.e(f"R0 = DM({CURFL:#x});")
    a.e(f"R1 = {1 << bit};")
    a.e("R0 = R0 AND R1;")
    a.jump("EQ", skip)


def _mono(a: _Asm, skip: str) -> None:
    """on to SKIP when the slot's MONO is set. Clobbers R0, R12, R13, I1."""
    _slot_base(a, MONO, 1, 2)
    a.e("R0 = DM(0, I1);")
    a.e("R0 = PASS R0;")
    a.jump("NE", skip)


def _detect(a: _Asm) -> None:
    """L's block on entry against LLAST: unchanged, or LLAST x one of CONSTS bit for bit (the
    body's own order: sample x constant), R's block is scaled the same; both (an all-zero L):
    the last answer for this slot and stage (DMEM); neither: ODD counted, MONO set. Clobbers
    R0..R5, R12, R13, R15, I0, I1, I3."""
    def l_and_last():
        a.e(f"R0 = DM({SAVE_IN + 4 * 12:#x});", "L's block (R12 as called)")
        a.e("I1 = R0;")
        _slot_base(a, LLAST, 3, 7)
    l_and_last()
    a.e("R3 = 1;", "unchanged, until a word differs")

    def same():
        a.e("R0 = DM(I1, M6);")
        a.e("R1 = DM(I3, M6);")
        a.e("COMP(R0, R1);")
        a.jump("NE", "wr_st_dsn")
    _loop(a, "wr_st_dsame", BLOCK, same)
    a.jump("", "wr_st_dc")
    a.label("wr_st_dsn")
    a.e("R3 = 0;")
    a.label("wr_st_dc")
    a.e("R5 = 0;", "the scale found (0: none)")
    for j, c in enumerate(CONSTS, 1):
        l_and_last()
        a.e(f"R2 = {c:#x};")

        def scaled(j=j):
            a.e("R0 = DM(I1, M6);")
            a.e("R1 = DM(I3, M6);")
            a.e("F1 = F1 * F2;")
            a.e("COMP(R0, R1);")
            a.jump("NE", f"wr_st_dx{j}")
        _loop(a, f"wr_st_dk{j}", BLOCK, scaled)
        a.e(f"R5 = {j};")
        a.jump("", "wr_st_dd")
        a.label(f"wr_st_dx{j}")
    a.label("wr_st_dd")
    a.e(f"R12 = DM({SLOT:#x});", "DMEM[slot][stage]")
    a.e("R12 = LSHIFT R12 BY 6;")
    a.e(f"R13 = DM({CURK:#x});")
    a.e("R13 = LSHIFT R13 BY 2;")
    a.e("R12 = R12 + R13;")
    a.e(f"R13 = {DMEM:#x};")
    a.e("R13 = R13 + R12;")
    a.e("I0 = R13;")
    a.e("R3 = PASS R3;")
    a.jump("EQ", "wr_st_dnot")
    a.e("R5 = PASS R5;")
    a.jump("EQ", "wr_st_dstore")
    a.e("R5 = DM(0, I0);", "both: the last answer")
    a.jump("", "wr_st_dapply")
    a.label("wr_st_dnot")
    a.e("R5 = PASS R5;")
    a.jump("NE", "wr_st_dstore")
    a.e(f"R0 = DM({ODD:#x});", "neither: counted, and R is L from here on")
    a.e("R1 = -1;")
    a.e("R0 = R0 - R1;", "+ 1 (G5: no add with a low first register)")
    a.e(f"DM({ODD:#x}) = R0;")
    _slot_base(a, MONO, 1, 2)
    a.e("R0 = 1;")
    a.e("DM(0, I1) = R0;")
    a.jump("", "wr_st_dend")
    a.label("wr_st_dstore")
    a.e("DM(0, I0) = R5;")
    a.label("wr_st_dapply")
    a.e("R5 = PASS R5;")
    a.jump("EQ", "wr_st_dend")
    a.e(f"R2 = {CONSTS[0]:#x};")
    for j, c in enumerate(CONSTS[1:], 2):
        a.e(f"R0 = {j - 1};")
        a.e("COMP(R5, R0);")
        a.jump("EQ", "wr_st_dm")
        a.e(f"R2 = {c:#x};")
    a.label("wr_st_dm")
    _rblk_to_i3(a)

    def mul():
        a.e("F0 = DM(0, I3);")
        a.e("F0 = F0 * F2;")
        a.e("DM(I3, M6) = F0;")
    _loop(a, "wr_st_dmul", BLOCK, mul)
    a.label("wr_st_dend")


def _l_to_r(a: _Asm) -> None:
    """R's block = L's (SAVE_IN's R12). Clobbers R0, R12, R13, R15, I1, I3."""
    a.e(f"R0 = DM({SAVE_IN + 4 * 12:#x});")
    a.e("I1 = R0;")
    _rblk_to_i3(a)
    _copy(a, f"wr_st_l2r{len(a.lines)}", BLOCK)


def _quick_entry(a: _Asm, k: int, target: str) -> None:
    """1.0-t965: stage K's site, for a voice with no slot, straight to the stock routine in 8 to 12 instructions and
    no flag, mode or register changed (the full entry's test was 36, with MODE1 and the flags saved round it).
    VW[voice] (through the body's voice pointer, QUICK) is the jump's offset from wr_st_qb<k>: 0 there, VW_D the full
    entry. Only I0 (for I15, a DAG2 register, which cannot address DM here), I13 and M13 change, put back (I13 in the
    jump's delay slot: the jump has its address by then); no register is used for an address in the instruction after
    it is loaded."""
    reg, base = QUICK[k]
    assert (VW - base) % 4 == 0
    off = ((VW - base) // 4) & 0xFFFFFFFF        # in words: the core scales an indexed displacement by 4 here
    a.label(f"wr_st_q{k}")
    if reg == "I15":
        a.e(f"DM({QSAVE:#x}) = I0;")
        a.e("I0 = I15;", f"the body's voice pointer: {base:#x} + 4 x the voice")
        ix = "I0"
    else:
        ix = reg                                  # DAG1: addresses DM itself
    a.e(f"DM({QSAVE + 4:#x}) = I13;")
    a.e(f"DM({QSAVE + 8:#x}) = M13;")
    a.lines.append("      I13 = 0x0;".ljust(40) + f"// address: wr_st_qb{k}.")
    a.e(f"M13 = DM({off:#x}, {ix});", f"VW[voice] ({ix} = {base:#x} + 4 x the voice): 0, or VW_D (it holds a slot)")
    if reg == "I15":
        a.e(f"I0 = DM({QSAVE:#x});")
    else:
        a.e("NOP;")
    a.e("JUMP (M13, I13) (DB);")
    a.e(f"I13 = DM({QSAVE + 4:#x});")
    a.e("NOP;")
    a.label(f"wr_st_qb{k}")
    a.e(f"JUMP {target} (DB);", "no slot: the stock routine")
    a.e(f"M13 = DM({QSAVE + 8:#x});")
    a.e("NOP;")
    a.label(f"wr_st_qs{k}")
    a.e(f"M13 = DM({QSAVE + 8:#x});")
    a.jump("", f"wr_st_t{k}")


def program() -> str:
    a = _Asm()
    a.lines += ["// stereo.asm -- the R pass through stock's voice chain (docs/stereo-assessment.md).",
                "// GENERATED by scripts/gen_smp_asm.py from dnfw.sampler.stereo; do not edit by hand.",
                "", ".SECTION/PM seg_pmco;", ""]
    for k, (site, target, _base, _stride) in enumerate(STAGES):
        if k in LANE_STAGES:                       # 1.0-t965: R's lanes at the loop's end (_lane_hooks)
            continue
        t = f"{target:#x}"
        tab = TABLE_OF[k]
        # -- the entry: no stereo voice, or not this one: straight on to the routine --
        if k in QUICK:
            _quick_entry(a, k, t)
        a.label(f"wr_st_t{k}")
        a.probe_save(SAVE_IN)
        a.e(f"R0 = DM({ANY:#x});", "stereo slots in use")
        a.e("R0 = PASS R0;")
        a.jump("EQ", f"wr_st_bypass{k}")
        a.e("R0 = PASS R4;", "a free slot's entry is 0: R4 = 0 matches none")
        a.jump("EQ", f"wr_st_bypass{k}")
        # 1.0-t965: R4's voice, (R4 - the table's base) / its stride (a multiply by 2^20 / stride rounded up, exact for
        # a column), and its STMASK bit: clear, the voice holds no slot (a slot's L column is always its voice's, and
        # STMASK has its bit while it does). Any other R4 gives some bit or none; the compares below decide.
        _b, _st = STAGES[k][2], STAGES[k][3]
        a.e(f"DM({SAVE_IN + 4:#x}) = R1;")
        a.e(f"R0 = {_b:#x};")
        a.e("R0 = R4 - R0;")
        a.e(f"R1 = {-(-(1 << 20) // _st):#x};", f"2^20 / {_st:#x}, up")
        a.e("R0 = R0 * R1 (SSI);")
        a.e("R0 = LSHIFT R0 BY -20;", "the voice")
        a.e("R1 = 1;")
        a.e("R1 = LSHIFT R1 BY R0;")
        a.e(f"R0 = DM({STMASK:#x});")
        a.e("R0 = R0 AND R1;")
        a.e(f"R1 = DM({SAVE_IN + 4:#x});")
        a.jump("EQ", f"wr_st_bypass{k}")
        for s_ in range(SLOTS):
            # the slot's voice's L column in this call's table (0 for a free slot)
            a.e(f"R0 = DM({laddr(s_, tab):#x});")
            a.e("COMP(R4, R0);")
            a.jump("EQ", f"wr_st_s{k}_{s_}")
        a.label(f"wr_st_bypass{k}")
        a.probe_restore(SAVE_IN)
        a.jump_abs("", target, "the stock routine with its incoming registers and flags")
        for s_ in range(SLOTS):
            a.label(f"wr_st_s{k}_{s_}")
            a.e(f"DM({SAVE_IN + 4:#x}) = R1;")
            a.e(f"R1 = {s_};")
            a.jump("", f"wr_st_c{k}")
        # -- a stereo voice: this call's words, the body's own words L to R, then the generic wrapper --
        a.label(f"wr_st_c{k}")
        a.e(f"DM({SLOT:#x}) = R1;")
        flags = ((1 if site == FIRST_SITE else 0) | (2 if site == AMP_SITE else 0)    # 4: set below, at run time
                 | (8 if site == COMB_SITE else 0) | ((1 << COPY_FLAG) if k in COPY_R else 0))
        for at, v in ((CURK, DIDX.get(k, 15)), (CURN, SIZES[k] // 4), (CUROFF, OFF[k]), (CURFL, flags)):
            a.e(f"R0 = {v:#x};")
            a.e(f"DM({at:#x}) = R0;")
        if tab in BODY_WORDS:                      # I0 was saved by probe_save; R2 R12 R13 here
            for r in (2, 12, 13):
                a.e(f"DM({SAVE_IN + 4 * r:#x}) = R{r};")
            for w in BODY_WORDS[tab]:
                a.e("I0 = R4;", "L's column")
                a.e(f"R2 = DM({w // 4:#x}, I0);")
                _r_column(a, 0)
                a.e(f"DM({w // 4:#x}, I0) = R2;", "the body's own word, into R's column")
            for r in (2, 12, 13):
                a.e(f"R{r} = DM({SAVE_IN + 4 * r:#x});")
            a.e(f"I0 = DM({SAVE_IN + 4 * 16:#x});")
        rlab = f"wr_st_w{k}" if k in COPY_R else f"wr_st_cr{k}"
        for at, lab in ((CURTL, f"wr_st_cl{k}"), (CURTR, rlab)):
            a.lines.append("      R0 = 0x0;".ljust(40) + f"// return address - 1: {lab}. - 1")
            a.e(f"DM({at:#x}) = R0;")
        a.jump("", "wr_st_gen")
        if k in COPY_R:
            # 1.0-t965 phase 2: R's words = L's (L's column: R4 as called), R's call not made
            a.label(rlab)
            a.e("BIT CLR MODE1 0x200000;", "scalar: one word a transfer (the mode comes back at wr_st_out)")
            a.e(f"R0 = DM({SAVE_IN + 4 * 4:#x});", "L's column (R4 as called)")
            a.e("I0 = R0;")
            _r_column(a, 1)
            for w in COPY_R[k]:
                a.e(f"R0 = DM({w // 4:#x}, I0);")
                a.e(f"DM({w // 4:#x}, I1) = R0;")
            a.jump("", "wr_st_after")
        for lab, back in ((f"wr_st_cl{k}", "wr_st_gl"),) + (() if k in COPY_R else ((f"wr_st_cr{k}", "wr_st_gr"),)):
            a.label(lab)                               # the routine returns just after its call,
            a.e(f"CJUMP {t} (DB);")                   # as everywhere (the runner checks it)
            a.e("DM(I7, M7) = R2;")
            a.lines.append("      DM(I7, M7) = 0x0;".ljust(40) + f"// return address - 1: {lab}_b. - 1")
            a.label(f"{lab}_b")
            a.jump("", back)
        a.lines.append("")

    # -- the generic wrapper (the running call's words: CURK CURN CUROFF CURFL CURTL CURTR) --
    a.label("wr_st_gen")
    _lean_save_in(a)
    # flag 4: this call is on the voice's block (R8 or R12 is it), whatever the site: the block checks run and
    # R's call gets R's block (a call on the block that the checks miss leaves LLAST behind: R fell to mono)
    _voice_block_r3(a)
    a.e(f"R1 = DM({CURFL:#x});")
    for reg in (8, 12):
        a.e(f"R0 = DM({SAVE_IN + 4 * reg:#x});")
        a.e("COMP(R0, R3);")
        a.jump("NE", f"wr_st_nb{reg}")
        a.e("R0 = 4;")
        a.e("R1 = R1 OR R0;")
        a.label(f"wr_st_nb{reg}")
    a.e(f"DM({CURFL:#x}) = R1;")
    _flag(a, 0, "wr_st_notfirst")                  # the block's first block call: no MONO yet this block
    _slot_base(a, MONO, 1, 2)
    a.e("R0 = 0;")
    a.e("DM(0, I1) = R0;")
    _slot_base(a, DUP, 1, 2)                       # test mode: R's block is L's as rendered
    a.e("R0 = DM(0, I1);")
    a.e("R0 = PASS R0;")
    a.jump("EQ", "wr_st_lcall")
    _l_to_r(a)
    a.label("wr_st_notfirst")
    _flag(a, 3, "wr_st_lcall")                     # the comb: mono from here this block
    _slot_base(a, MONO, 1, 2)
    a.e("R0 = 1;")
    a.e("DM(0, I1) = R0;")
    a.label("wr_st_lcall")
    _push_and_go(a, CURTL)
    a.label("wr_st_gl")
    a.e(f"I7 = DM({SAVE_I7:#x});", "the copies off")
    a.save(SAVE_OUT, live=STAGE_SCRATCH)        # 1.0-t965: what L's call can have changed; the rest is SAVE_IN's
    a.status(SAVE_OUT, ("ASTATY", "STKYY"))       # and the second element's flags (a stage run in SIMD sets them)
    a.e(f"L4 = DM({frame_status(SAVE_OUT) + 4 * (5 + LENGTHS.index('L4')):#x});", "1.0-t965: the body's L4 for R's call")
    _flag(a, COPY_FLAG, "wr_st_nocopy")            # 1.0-t965 phase 2: R's words copied (COPY_R), no R call
    a.e(f"I12 = DM({CURTR:#x});")
    a.e("JUMP (M14, I12);", "not delayed (M14 = 1, the body's): to wr_st_w<k>")
    a.label("wr_st_nocopy")
    _flag(a, 3, "wr_st_notcomb")
    a.jump("", "wr_st_after")                      # the comb: no R call
    a.label("wr_st_notcomb")
    _flag(a, 2, "wr_st_rargs")
    # R is L from here on this block (MONO): R's block = L's, no R call
    _slot_base(a, MONO, 1, 2)
    a.e("R0 = DM(0, I1);")
    a.e("R0 = PASS R0;")
    a.jump("EQ", "wr_st_rargs")
    _l_to_r(a)
    a.jump("", "wr_st_after")
    a.label("wr_st_rargs")
    # R's call: R4 = R's column; R8 and R12 R's block where they were the voice's block
    _r_column(a, 1)
    a.e("R0 = I1;")
    a.e(f"DM({RARGS:#x}) = R0;")
    _voice_block_r3(a)
    _rblk_to_i3(a)
    a.e("R1 = I3;", "R's block")
    for reg, off in ((8, 4), (12, 8)):
        a.e(f"R0 = DM({SAVE_IN + 4 * reg:#x});", f"R{reg} as called")
        a.e("COMP(R0, R3);")
        a.jump("NE", f"wr_st_ra{reg}")
        a.e("R0 = R1;")
        a.label(f"wr_st_ra{reg}")
        a.e(f"DM({RARGS + off:#x}) = R0;")
    _push_and_go(a, CURTR, right=True)
    a.label("wr_st_gr")
    a.e("BIT CLR MODE1 0x200000;", "R returned in stock mode; resume the scalar wrapper")
    a.e("NOP;")
    for reg in WRAP_LENGTHS:                       # 1.0-t965: the wrapper's own (L0 L4 are the body's)
        a.e(f"{reg} = 0;")
    a.e(f"I7 = DM({SAVE_I7:#x});", "the copies off")
    a.label("wr_st_after")
    _flag(a, 1, "wr_st_out")                       # the amp: LAMP = L's block, L's block = 1.0
    a.e(f"R0 = DM({SAVE_IN + 4 * 12:#x});", "L's block (R12 as called)")
    a.e("I1 = R0;")
    _slot_base(a, LAMP, 3, 7)
    _copy(a, "wr_st_lamp", BLOCK)
    a.e(f"R0 = DM({SAVE_IN + 4 * 12:#x});")
    a.e("I1 = R0;")
    a.e(f"R0 = {ONE:#x};")

    def ones():
        a.e("DM(I1, M6) = R0;")
    _loop(a, "wr_st_ones", BLOCK, ones)
    a.label("wr_st_out")
    _restore_out(a)
    a.e("I12 = DM(-1, I6);", "back to the body: the routine's own return")
    a.e("JUMP (M14, I12) (DB);")
    a.e("I7 = I6;")
    a.e("I6 = DM(0, I6);")
    a.lines.append("")
    _mid_hook(a)
    for h in SCALES:
        _scale_hook(a, *h)
    _pan_hook(a)
    _pre_hook(a)
    _sum_hooks(a)
    _lane_hooks(a)
    a.lines += [".wr_stereo..end:"]
    return "\n".join(a.lines) + "\n"


def _lean_save_in(a: _Asm) -> None:
    """1.0-t965: SAVE_IN gets WRAP_WORK, ASTATY STKYY and L1 L3 (then 0); R0 R1 I0, ASTATX STKYX and the mode are
    there from the entry"""
    for k, reg in enumerate(SAVED):
        if reg in WRAP_WORK:
            a.e(f"DM({SAVE_IN + 4 * k:#x}) = {reg};")
    a.status(SAVE_IN, ("ASTATY", "STKYY"))
    for k, reg in enumerate(LENGTHS, 5):
        if reg in WRAP_LENGTHS:
            a.e(f"DM({frame_status(SAVE_IN) + 4 * k:#x}) = {reg};")
            a.e(f"{reg} = 0;")


def _lean_restore_in(a: _Asm, right: bool) -> None:
    """1.0-t965: the body's registers for a stage call, as restore(SAVE_IN, right) gave them: what the wrapper changed
    (WRAP_WORK, R1, L1 L3, both elements' flags) back, R4 R8 R12 R's (RARGS) for R's call, then R0 and the mode"""
    for k, reg in enumerate(SAVED):
        if reg in WRAP_WORK or reg == "R1":
            addr = RARGS + {4: 0, 8: 4, 12: 8}[k] if right and k in (4, 8, 12) else SAVE_IN + 4 * k
            a.e(f"{reg} = DM({addr:#x});")
    for k, reg in enumerate(LENGTHS, 5):
        if reg in WRAP_LENGTHS:
            a.e(f"{reg} = DM({frame_status(SAVE_IN) + 4 * k:#x});")
    a.status(SAVE_IN, STATUS, restore=True)        # both elements' (the hook ABI check: R's entry has the body's ASTATY)
    a.e(f"R0 = DM({SAVE_IN:#x});")
    a.restore_mode(SAVE_IN)


def _restore_out(a: _Asm) -> None:
    """1.0-t965: the registers as L's call left them. A stage changes only STAGE_SCRATCH (and flags): those from
    SAVE_OUT; of the rest only what the wrapper changed (WRAP_WORK) comes back, from SAVE_IN (its value at L's
    call, which the stage kept); both elements' flags as L's call left them and the core mode, as
    restore(SAVE_OUT) did (the hook ABI check's SIMD case: a stage changes ASTATY too)."""
    for k, reg in enumerate(SAVED):
        if k in (0, 16):
            continue
        if reg in STAGE_SCRATCH:
            a.e(f"{reg} = DM({SAVE_OUT + 4 * k:#x});")
        elif reg in WRAP_WORK:
            a.e(f"{reg} = DM({SAVE_IN + 4 * k:#x});")
    for k, reg in enumerate(LENGTHS, 5):
        if "I" + reg[1:] in STAGE_SCRATCH:
            a.e(f"{reg} = DM({frame_status(SAVE_OUT) + 4 * k:#x});")
        elif reg in WRAP_LENGTHS:
            a.e(f"{reg} = DM({frame_status(SAVE_IN) + 4 * k:#x});")
    a.status(SAVE_OUT, STATUS, restore=True)
    a.e(f"R0 = DM({SAVE_OUT:#x});")
    a.restore_mode(SAVE_OUT)


def _slot_base(a: _Asm, base: int, i: int, shift: int = 10) -> None:
    """I<i> = BASE + SLOT << SHIFT (the DSL's own idiom, R12 R13, which the runner's decoder
    reads at the assembler's boundaries). Clobbers R12, R13."""
    a.e(f"R12 = DM({SLOT:#x});")
    a.e(f"R12 = LSHIFT R12 BY {shift};")
    a.e(f"R13 = {base:#x};")
    a.e("R13 = R13 + R12;")
    a.e(f"I{i} = R13;")


def _rblk_to_i3(a: _Asm) -> None:
    """I3 = R's block for SLOT. Clobbers R12, R13."""
    _slot_base(a, RBLK, 3, 7)


def _voice_block_i4(a: _Asm, sl: int) -> None:
    """I4 = slot SL's voice's block (stock's table). Clobbers R0, R12..R14."""
    a.e(f"R0 = DM({SBLK + 4 * sl:#x});", "1.0-t965: the slot's voice's block, kept (SBLK)")
    a.e("I4 = R0;", "the voice's block")


def _mid_hook(a: _Asm) -> None:
    """wr_st_smid, at MID_SITE (after the first post-amp ramp loop): each stereo voice's block
    holds the first ramp (from 1.0): kept in R1RAMP, the block 1.0 again"""
    a.label("wr_st_smid")
    live = "R0 R1 R12 R13 R14 R15 I3 I4".split()
    a.save(SAVE_SUM, live=live)
    a.e(f"R0 = DM({ANY:#x});")
    a.e("R0 = PASS R0;")
    a.jump("EQ", "wr_st_smid_out")
    for sl in range(SLOTS):
        a.e(f"R0 = DM({laddr(sl, 0):#x});")
        a.e("R0 = PASS R0;")
        a.jump("EQ", f"wr_st_md_next{sl}")
        _voice_block_i4(a, sl)
        a.e(f"R0 = {R1RAMP + 4 * BLOCK * sl:#x};")
        a.e("I3 = R0;")
        a.e(f"R1 = {ONE:#x};")

        def one():
            a.e("R0 = DM(0, I4);")
            a.e("DM(I3, M6) = R0;")
            a.e("DM(I4, M6) = R1;")
        _loop(a, f"wr_st_md_s{sl}", BLOCK, one)
        a.label(f"wr_st_md_next{sl}")
    a.label("wr_st_smid_out")
    a.restore(SAVE_SUM, live=live)
    a.e(MID_STOCK, "the displaced instruction")
    a.jump_abs("", MID_SITE + 3, "on, as stock")
    a.lines.append("")


# The body's own gain steps on the voices' blocks (stereo lanes B3b, replacing the detection): each loop's end is
# stock's BIT CLR MODE1 0x200000 (it leaves SIMD); the hook runs it, then gives a stereo voice's R block the same
# multiply, sample x constant, as stock's loop gave L. The voice: its block, from the loop's own pointer.
SCALES = [("wr_st_k4db", 0x1C94B0, 0x3FCADE01, "R2 = DM(-1, I4);"),     # +4 dB, all voices (i4: the table, moved on)
          ("wr_st_kx16", 0x1C9926, 0x41800000, "R2 = DM(0, I5);"),      # x16 before 0x1cdb56's second site
          ("wr_st_kd16", 0x1C9975, 0x3D800000, "R2 = DM(0, I5);")]      # x1/16 after it
SCALE_STOCK = "BIT CLR MODE1 0x200000;"


K4DB_QUICK = "wr_st_k4db"              # 1.0-t965: its voice through the loop's I4 (VOICE_BLOCK + 4 (v + 1), where)


def _scale_hook(a: _Asm, name: str, site: int, const: int, where: str) -> None:
    a.label(name)
    a.e(SCALE_STOCK, "the displaced instruction")
    a.e("NOP;")
    if name == K4DB_QUICK:
        # 1.0-t965: the +4 dB loop visits all 16 voices every block; a voice with no slot goes straight back to it
        # (VW[voice], as the stage sites' quick entry: no flag or mode touched), one with a slot to the full hook
        off = ((VW - (VOICE_BLOCK + 4)) // 4) & 0xFFFFFFFF
        a.e(f"DM({QSAVE + 4:#x}) = I13;")
        a.e(f"DM({QSAVE + 8:#x}) = M13;")
        a.lines.append("      I13 = 0x0;".ljust(40) + f"// address: {name}_qb.")
        a.e(f"M13 = DM({off:#x}, I4);", "VW[voice]: I4 = VOICE_BLOCK + 4 (voice + 1) here")
        a.e("NOP;")
        a.e("JUMP (M13, I13) (DB);")
        a.e(f"I13 = DM({QSAVE + 4:#x});")
        a.e("NOP;")
        a.label(f"{name}_qb")
        a.e(f"JUMP {site + 3:#x} (DB);", "no slot: on, as stock")
        a.e(f"M13 = DM({QSAVE + 8:#x});")
        a.e("NOP;")
        a.label(f"{name}_qs")
        a.e(f"M13 = DM({QSAVE + 8:#x});")
    live = "R0 R1 R2 R12 R13 R14 R15 I1 I3".split()
    a.save(SAVE_SUM, live=live)
    a.e(f"R0 = DM({ANY:#x});")
    a.e("R0 = PASS R0;")
    a.jump("EQ", f"{name}_out")
    a.e(where, "this voice's block")
    for sl in range(SLOTS):
        a.e(f"R0 = DM({laddr(sl, 0):#x});")
        a.e("R0 = PASS R0;")
        a.jump("EQ", f"{name}_n{sl}")
        a.e(f"R0 = DM({SBLK + 4 * sl:#x});", "1.0-t965: the slot's voice's block, kept (SBLK)")
        a.e("COMP(R0, R2);")
        a.jump("NE", f"{name}_n{sl}")
        a.e(f"R0 = {RBLK + 4 * BLOCK * sl:#x};")
        a.e("I3 = R0;")
        a.e(f"R1 = {const:#x};")

        def mul():
            a.e("F0 = DM(0, I3);")
            a.e("F0 = F0 * F1;", "stock's order: sample x constant")
            a.e("DM(I3, M6) = F0;")
        _loop(a, f"{name}_m{sl}", BLOCK, mul)
        a.label(f"{name}_n{sl}")
    a.label(f"{name}_out")
    a.restore(SAVE_SUM, live=live)
    a.jump_abs("", site + 3, "on, as stock (its NOP)")
    a.lines.append("")


def _pan_hook(a: _Asm) -> None:
    """wr_st_span, at PAN_SITE: after the second post-amp ramp loop, before stock's pan stage
    (sw 0x1c9ae7..0x1c9b30), which writes each voice's block x its L gain ramp and x its R gain
    ramp to its stereo buffer (STEREO_BUF: what the sends and the main bus read). v0.54-t1 left
    the block holding the ramps (from 1.0) until the hook before the sum, so the pan stage sent
    the ramps, not the sample, to the outputs: a level instead of sound (its silent track, its
    clicks, and the level it put on the main bus). Here, for each stereo slot in use: its
    voice's block holds the second ramp r2 (from 1.0); L = r2 x (r1 x LAMP) into the block and
    R = r2 x (r1 x R) into the slot's R block, stock's multiplies in its order; then the R
    side of its stereo buffer is written here, R x the R gain ramp as stock computes it (the
    gain PAN_GR0, plus PAN_STEP_R a sample from the second sample on), and the pan stage's own
    write of that side (L x the R gain) is sent to PANTMP for this block (the table's entry;
    the hook before the sum puts every entry back). Stock's pan stage then writes the L side
    from the block as it does for any voice. With R == L every word is stock's, bit for bit.
    The displaced instruction leaves SIMD (the loop before this runs in it): it runs first,
    with its NOP, as stock's order has it."""
    a.label("wr_st_span")
    a.e(PAN_STOCK, "the displaced instruction")
    a.e("NOP;")
    live = "R0 R1 R2 R3 R5 R6 R12 R13 R14 R15 I0 I1 I3 I4".split()
    a.save(SAVE_SUM, live=live)
    a.e(f"R0 = DM({ANY:#x});")
    a.e("R0 = PASS R0;")
    a.jump("EQ", "wr_st_span_out")
    for sl in range(SLOTS):
        a.e(f"R0 = DM({laddr(sl, 0):#x});")
        a.e("R0 = PASS R0;")
        a.jump("EQ", f"wr_st_pn_next{sl}")
        a.e(f"R14 = DM({VOICE + 4 * sl:#x});", "the voice (its gain and stereo buffer, below; 13707c0a lost this load)")
        a.e(f"R0 = DM({SBLK + 4 * sl:#x});", "1.0-t965: the slot's voice's block, kept (SBLK)")
        a.e("I4 = R0;", "the voice's block: the second ramp")
        a.e(f"R0 = {LAMP + 4 * BLOCK * sl:#x};")
        a.e("I1 = R0;", "L as the amp left it")
        a.e(f"R0 = {RBLK + 4 * BLOCK * sl:#x};")
        a.e("I3 = R0;", "R")
        a.e(f"R0 = {R1RAMP + 4 * BLOCK * sl:#x};")
        a.e("I0 = R0;", "the first ramp")

        def one():
            # 1.0-t965: the same products in the same order, a load or store beside a multiply (8 a sample, was 10)
            a.e("F1 = DM(I0, M6);", "r1")
            a.e("F2 = DM(0, I4);", "r2 (the block, from 1.0)")
            a.e("F0 = DM(I1, M6);")
            a.e("F0 = F1 * F0, F3 = DM(0, I3);", "stock's order: ramp x sample, r1 then r2; R's sample")
            a.e("F0 = F2 * F0;")
            a.e("F3 = F1 * F3, DM(I4, M6) = F0;")
            a.e("F3 = F2 * F3;")
            a.e("DM(I3, M6) = F3;")
        _loop(a, f"wr_st_pn_s{sl}", BLOCK, one)
        # the R gain and its step: the voice's words (PAN_STRIDE apart: 32 v - 4 v)
        assert PAN_STRIDE == 0x1C
        a.e("R12 = LSHIFT R14 BY 5;")
        a.e("R13 = LSHIFT R14 BY 2;")
        a.e("R12 = R12 - R13;")
        a.e(f"R13 = {PAN_GR0:#x};")
        a.e("R13 = R13 + R12;")
        a.e("I3 = R13;")
        a.e("R5 = DM(0, I3);", "F5: the R gain")
        a.e(f"R13 = {PAN_STEP_R:#x};")
        a.e("R13 = R13 + R12;")
        a.e("I3 = R13;")
        a.e("R6 = DM(0, I3);", "F6: its step a sample")
        a.e(f"R0 = {RBLK + 4 * BLOCK * sl:#x};")
        a.e("I1 = R0;", "R, as it goes on")
        a.e("R12 = LSHIFT R14 BY 8;")
        a.e(f"R13 = {STEREO_BUF + 4 * BLOCK:#x};")
        a.e("R13 = R13 + R12;")
        a.e("I4 = R13;", "the voice's stereo buffer, R side")
        a.e("F0 = DM(I1, M6);")
        a.e("F0 = F5 * F0;", "the first sample: the gain as it stands")
        a.e("DM(I4, M6) = F0;")

        def rest():
            a.e("F5 = F5 + F6, F0 = DM(I1, M6);", "1.0-t965: the step and the load in one")
            a.e("F0 = F5 * F0;")
            a.e("DM(I4, M6) = F0;")
        _loop(a, f"wr_st_pn_g{sl}", BLOCK - 1, rest)
        # stock's own write of that side, for this block, to PANTMP
        a.e("R12 = LSHIFT R14 BY 3;")
        a.e(f"R13 = {STEREO_PTR + 4:#x};")
        a.e("R13 = R13 + R12;")
        a.e("I3 = R13;")
        a.e(f"R0 = {PANTMP:#x};")
        a.e("DM(0, I3) = R0;")
        a.e("R0 = 1;")
        a.e(f"DM({PANRED:#x}) = R0;")
        a.label(f"wr_st_pn_next{sl}")
    a.label("wr_st_span_out")
    a.restore(SAVE_SUM, live=live)
    a.jump_abs("", PAN_SITE + 3, "on (stock's NOP, then the pan stage)")
    a.lines.append("")


def _pre_hook(a: _Asm) -> None:
    """wr_st_spre, at SUM_PRE_SITE (after the pan stage, before the sum): the stereo buffers'
    table as stock built it, if the pan hook sent an R side elsewhere this block (every
    voice's entry, whatever the slots hold now). The blocks are already L and R (the pan
    hook; v0.54-t1 made them here, after the pan stage had read them)."""
    a.label("wr_st_spre")
    a.probe_save(SAVE_SUM)
    a.e(f"R0 = DM({PANRED:#x});")
    a.e("R0 = PASS R0;")
    a.jump("EQ", "wr_st_spre_out")
    for v in range(16):
        a.e(f"R0 = {STEREO_BUF + 0x100 * v + 4 * BLOCK:#x};")
        a.e(f"DM({STEREO_PTR + 8 * v + 4:#x}) = R0;")
    a.e("R0 = 0;")
    a.e(f"DM({PANRED:#x}) = R0;")
    a.label("wr_st_spre_out")
    a.probe_restore(SAVE_SUM)
    a.e(SUM_PRE_STOCK, "the displaced instruction")
    a.jump_abs("", SUM_PRE_SITE + 3, "on to the sum, as stock")
    a.lines.append("")


def find_slot(p, voice: int) -> None:
    """R0 = stereo slot of a voice, or -1. R1/R12 are temporary. No stored buffer pointer."""
    p.iconst(0, -1)
    p.ld(12, ANY)
    def search():
        for slot in range(SLOTS):
            def occupied(slot=slot):
                p.ld(1, VOICE + 4*slot)
                p.if_(1, "EQ", voice, lambda: p.iconst(0, slot), kind="i")
            p.ld(1, laddr(slot, 0))
            p.ifz(1, "NE", occupied)
    p.ifz(12, "NE", search)


def right_pointer(p, destination: int, slot: int) -> None:
    """R[destination] = the 32-sample right block of a checked slot. Clobbers R12/R13."""
    p.lsh(12, slot, 7)
    p.iconst(13, RBLK)
    p.iop(destination, 13, "+", 12)


def sum_route(p) -> None:
    """FR-02: R0 = voice R14's track R-half address, or 0 for an invalid route.

    VOICE_TRACK holds packed u16 values, two voices per word. Preserve R12 (the
    caller's 4*voice fade-word offset). The same DSL runs in source regressions and
    emits the actual sum hook, so odd voices and invalid sentinels exercise this code.
    Clobbers R0,R1,R13,I3; reads only the packed routing word, writes no memory.
    An invalid voice returns 0 without reading memory.
    """
    def decode():
        p.lsh(1, 14, -1)
        p.lsh(1, 1, 2)
        p.iconst(13, VOICE_TRACK)
        p.iop(13, 13, "+", 1)
        p.seti(3, 13)
        p.ldi(0, 0, 3)
        p.iconst(1, 1)
        p.iop(1, 14, "AND", 1)
        p.ifz(1, "NE", lambda: p.lsh(0, 0, -16))
        p.iconst(1, 0xFFFF)
        p.iop(0, 0, "AND", 1)
        p.iconst(1, 16)
        def valid():
            p.lsh(0, 0, 8)                    # 64 float words per track
            p.iconst(13, TRACK_BUF + 128)     # R half
            p.iop(0, 13, "+", 0)
        p.if_(0, "LT", 1, valid, lambda: p.iconst(0, 0), kind="i")
    def nonnegative():
        p.iconst(1, 16)
        p.if_(14, "LT", 1, decode, lambda: p.iconst(0, 0), kind="i")
    # A damaged slot must not cause even a route-table read outside the 16 voices.
    p.ifz(14, "LT", lambda: p.iconst(0, 0), nonnegative)


def sum_slot(p, sl: int) -> None:
    """Correct this slot's share of its track's right output. R14 holds its voice.
    Stock adds gain*L to both halves. Apply the same gain and retrigger-byte ramp
    separately to R and L, preserving the summation order where voices share a track.
    """
    from ..mfx2.program import _byte

    sum_route(p)
    def valid():
        p.seti(3, 0)
        # The stock mixer reads the routing halfword and the retrigger byte with
        # different widths (SW 0x1c2518, 0x1c2520). The block pointer is a word.
        _byte(p, 0, VOICE_FADE, 14)
        p.iconst(1, 0)
        p.ifz(0, "NE", lambda: p.iconst(1, SUM_STEP))
        p.lsh(12, 14, 2)
        p.iconst(13, VOICE_BLOCK)
        p.iop(13, 13, "+", 12)
        p.seti(4, 13)
        p.ldi(0, 0, 4)
        p.seti(4, 0)
        p.iconst(0, RBLK + 4 * BLOCK * sl)
        p.seti(1, 0)
        p.iconst(2, SUM_GAIN)
        p.iconst(6, 0)
        def one():
            p.ldpost(0, 1)
            p.ldpost(3, 4)
            p.iop(6, 6, "OR", 0)
            p.iop(6, 6, "OR", 3)
            p.fop(0, 2, "*", 0)
            p.fop(3, 2, "*", 3)
            p.fop(0, 0, "-", 3)
            p.ldi(3, 0, 3)
            p.fop(3, 3, "+", 0)
            p.stpost(3, 3)
            p.fop(2, 2, "-", 1)
        p.loop_r(15, BLOCK, one)
        p.iconst(12, 0x7FFFFFFF)  # +/-0.0 both mean quiet
        p.iop(6, 6, "AND", 12)
        p.st(TAIL + 4 * sl, 6)
    p.ifz(0, "NE", valid)


def _sum_hooks(a: _Asm) -> None:
    """After stock sums the voices, correct each live stereo slot on its assigned track."""
    from ..perc.dsl import Prog
    a.label("wr_st_spost")
    live = "R0 R1 R2 R3 R6 R12 R13 R14 R15 I1 I3 I4".split()
    a.save(SAVE_SUM, live=live)
    a.e(f"R0 = DM({ANY:#x});")
    a.e("R0 = PASS R0;")
    a.jump("EQ", "wr_st_spost_out")
    for sl in range(SLOTS):
        a.e(f"R0 = DM({laddr(sl, 0):#x});")
        a.e("R0 = PASS R0;")
        a.jump("EQ", f"wr_st_sp_next{sl}")
        a.e(f"R14 = DM({VOICE + 4 * sl:#x});", "the voice")
        p = Prog("emit", prefix=f"stroute{sl}")
        sum_slot(p, sl)
        a.lines.extend(p.lines)
        a.label(f"wr_st_sp_next{sl}")
    a.label("wr_st_spost_out")
    a.restore(SAVE_SUM, live=live)
    a.e(SUM_POST_STOCK, "the displaced instruction")
    a.jump_abs("", SUM_POST_SITE + 3, "on, as stock")
    a.lines.append("")


# every hook's JUMP: (label, site, the stock instruction it displaces, big-endian parcels)
HOOKS = [("wr_st_smid", MID_SITE, "010f804f0000"), ("wr_st_spre", SUM_PRE_SITE, "040f3a418e06"),
         ("wr_st_spost", SUM_POST_SITE, "120f250068b7"), ("wr_st_span", PAN_SITE, "221420000000")] + \
        [(name, site, "221420000000") for name, site, _c, _w in SCALES]


# ---- 1.0-t965: R's lanes at the ends of Elektron's stage loops (phase 1) ----
# Each hook displaces one 48-bit instruction just after a stage loop (or the scans that pick a stage's voices) and,
# for each stereo slot in use, calls the same stage routine for R: R4 R's column, R8 = R12 R's block, the stack words
# the body pushes (R9, the block's length; for the amp also its two bytes a voice), the body's own words into R's
# column first (BODY_WORDS), as the wrappers did. The voice's flags (three 16-word tables after VOICE_BLOCK, read by the
# body as bytes: (BW), the word's low byte [emulator]) pick 9 8 7 as the body's scans do: a stage runs when its byte is
# 0. A flag word with any higher bit set (a read we haven't seen) sends the slot to MONO for the block (R = L).
# R's order is Elektron's: 5 (then the +4 dB loop, whose hook scales R), 9 6 8 7, the filters (wrapped), the amp.
FLAG8, FLAG9, FLAG7 = 0x1380C, 0x1381C, 0x1382C      # from I9 (the body's state base): 0x254aa4.. at I9 0x241298
AMPB = 0x1390C                                       # the amp's bytes: r2 at + v, r1 at + v + 0x10 (the body: (BW) post-modify, then +15)
LANE_HOOKS = [  # (label, site, the displaced instruction, its parcels, the stages: (stage site, flag or None))
    ("wr_st_h5", 0x1C946B, "R0 = 0x3fcade01;", "000fca3f01de", [(0x1C9459, None)]),
    ("wr_st_hm", 0x1C9549, "MODIFY(I5, 0x11288);", "051601008812",
     [(0x1C95C9, FLAG9), (0x1C94FD, None), (0x1C95B4, FLAG8), (0x1C959F, FLAG7)]),
    ("wr_st_ha", 0x1C99EA, "R4 = LSHIFT R9 BY -1;", "3e02007849ff", [(0x1C99CC, None)]),
]
STAGE_AT = {site: k for k, (site, *_r) in enumerate(STAGES)}
HOOKS += [(name, site, enc) for name, site, _txt, enc, _ks in LANE_HOOKS]


LANE_REGS = (1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 13, 14, 15)
# 1.0-t965: h5 sits between stock's COMP(R9, R11) (0x1c946a, a 16-bit compute) and its IF EQ JUMP (0x1c946e: an empty
# block skips the +4 dB loop). The hook puts the flags back from its word save, exact on the unit; in the runner a
# partly known ASTATX is not stored, the restore read an older hook's word, and stock skipped its +4 dB loop. Doing
# stock's compare again on the restored registers sets those same flag bits to the same values on the unit, and to
# known ones in the runner. (hm's and ha's sites: no flag read before the next flag write, traced.)
LANE_REDO = {"wr_st_h5": "COMP(R9, R11);"}     # what the lanes change of R0..R15 (R0: probe_save's)


def _lane_len(reg: str) -> int:
    return frame_status(LANE_SAVE) + 4 * (5 + LENGTHS.index(reg))


def _lane_save(a: _Asm) -> None:
    """after probe_save(LANE_SAVE): what the lanes change (a stage: R0 R1 R2 R4 R8 R12 I4 I12 M4 S2, both elements'
    flags; ours: R3 R5 R6 R7 R10 R13 R14 R15, I0 (probe_save's) and I4 with L0 L4 0)"""
    for k in LANE_REGS:
        a.e(f"DM({LANE_SAVE + 4 * k:#x}) = R{k};")
    a.e(f"DM({LANE_SAVE + 4 * 19:#x}) = I4;")
    for j, reg in enumerate(("I12", "M4", "S2")):
        a.e(f"DM({LANE_X + 4 * j:#x}) = {reg};")
    a.status(LANE_SAVE, ("ASTATY", "STKYY"))
    for reg in ("L0", "L4"):                     # ours linear; the body's back for each stage call
        a.e(f"DM({_lane_len(reg):#x}) = {reg};")
        a.e(f"{reg} = 0;")


def _lane_restore(a: _Asm) -> None:
    for k in LANE_REGS:
        a.e(f"R{k} = DM({LANE_SAVE + 4 * k:#x});")
    a.e(f"I4 = DM({LANE_SAVE + 4 * 19:#x});")
    for j, reg in enumerate(("I12", "M4", "S2")):
        a.e(f"{reg} = DM({LANE_X + 4 * j:#x});")
    for reg in ("L0", "L4"):
        a.e(f"{reg} = DM({_lane_len(reg):#x});")
    a.status(LANE_SAVE, ("ASTATY", "STKYY"), restore=True)


# the slot loop's registers: R3 the slot, R5 4 x slot, R6 its R columns (RST + slot << RSLOT_SHIFT), R7 its R block,
# R10 its LADDR row, R14 its voice. A stage keeps them (the calling convention's preserved registers).
def _at_slot(a: _Asm, base: int, reg: str = "R5") -> None:
    """I4 = BASE + REG. Clobbers R13."""
    a.e(f"R13 = {base:#x};")
    a.e(f"R13 = R13 + {reg};")
    a.e("I4 = R13;")


def _lane_flag(a: _Asm, off: int, bad: str, skip: str | None) -> None:
    """R1 = the voice's byte at I9 + OFF + voice (R14), as the body reads it with (BW): the 4-aligned word that holds
    it, shifted down by 8 x (the address's low 2 bits), its low 8 bits (little-endian bytes: the runner's words and
    the body's byte reads agree). 1.0-t16: this read the 32-bit word at the byte's own address, not a multiple of 4
    for most voices; its bits 8..31 were the next voices' bytes and sent the slot to MONO (BAD) when one was set (a
    note-off's amp byte: the release was lost on R). BAD is kept for the callers' shape, no longer taken. The byte
    not 0 -> SKIP (the body's scan leaves the voice out). Clobbers R0, R1, R13, I0."""
    a.e("R13 = I9;")
    a.e(f"R0 = {off:#x};")
    a.e("R13 = R13 + R0;")
    a.e("R13 = R13 + R14;", "the byte's address")
    a.e("R0 = 3;")
    a.e("R1 = R13 AND R0;", "its place in the word")
    a.e("R0 = R13 - R1;", "the word's address (a multiple of 4)")
    a.e("I0 = R0;")
    a.e("R0 = DM(0, I0);")
    a.e("R13 = -8;")
    a.e("R1 = R1 * R13 (SSI);", "-8 x its place: the shift down")
    a.e("R1 = LSHIFT R0 BY R1;", "the byte at the bottom")
    a.e("R0 = 0xFF;")
    a.e("R1 = R1 AND R0;")
    if skip:
        a.e("R1 = PASS R1;")
        a.jump("NE", skip)


def _lane_call(a: _Asm, k: int, pushes: list[str], tag: str) -> None:
    """stage K for the slot's R: the body's words to R's column, R4 R8 R12, PUSHES (registers, as the body pushes
    them, after one reserved word), the CJUMP, then the stack back"""
    tab = TABLE_OF[k]
    a.e(f"R13 = {ROFF[tab]:#x};")
    a.e("R4 = R6 + R13;", "R's column")
    for w in BODY_WORDS.get(tab, ()):
        a.e("I4 = R10;")
        a.e(f"R0 = DM({tab}, I4);", "the slot's L column (LADDR)")
        a.e("I0 = R0;")
        a.e(f"R0 = DM({w // 4:#x}, I0);")
        a.e("I0 = R4;")
        a.e(f"DM({w // 4:#x}, I0) = R0;", "the body's own word, into R's column")
    a.e("R8 = R7;", "R's block")
    a.e("R12 = R7;")
    for reg in ("L0", "L4"):
        a.e(f"{reg} = DM({_lane_len(reg):#x});", "the body's, for the stage")
    a.e("MODIFY(I7, -1) (NW);", "the word the body reserves (NW: a word, as stock's; plain is one byte here)")
    for r in pushes:
        a.e(f"DM(I7, M7) = {r};")
    a.e(f"CJUMP {STAGES[k][1]:#x} (DB);")
    a.e("DM(I7, M7) = R2;")
    a.lines.append("      DM(I7, M7) = 0x0;".ljust(40) + f"// return address - 1: {tag}. - 1")
    a.label(tag)
    a.e(f"MODIFY(I7, {1 + len(pushes)}) (NW);", "as stock after its calls (0x1c9464: 19a scaled)")
    a.e("L0 = 0;")
    a.e("L4 = 0;")


def _lane_copy(a: _Asm, src_sblk: bool, dst: int | None, tag: str, ones: bool = False) -> None:
    """from the voice's block (SBLK[slot]) to DST + 128 x slot (R's block: R7), or the block = 1.0 (ONES). Clobbers
    R0, R13, R15, I0, I4."""
    _at_slot(a, SBLK)
    a.e("R0 = DM(0, I4);")
    a.e("I0 = R0;", "the voice's block")
    if ones:
        a.e(f"R0 = {ONE:#x};")
        _loop(a, tag, BLOCK, lambda: a.e("DM(I0, M6) = R0;"))
        return
    if dst is None:
        a.e("I4 = R7;", "R's block")
    else:
        a.e("R13 = R3;")
        a.e("R13 = LSHIFT R13 BY 7;")
        a.e(f"R0 = {dst:#x};")
        a.e("R13 = R13 + R0;")
        a.e("I4 = R13;")

    def one():
        a.e("R0 = DM(I0, M6);")
        a.e("DM(I4, M6) = R0;")
    _loop(a, tag, BLOCK, one)


def _lane_slot_regs(a: _Asm) -> None:
    """R5 R6 R7 for slot R3 (R10, its LADDR row, is set at the loop's top). Clobbers R13."""
    a.e("R5 = LSHIFT R3 BY 2;")
    a.e(f"R6 = LSHIFT R3 BY {RSLOT_SHIFT};")
    a.e(f"R13 = {RST:#x};")
    a.e("R6 = R13 + R6;")
    a.e("R7 = LSHIFT R3 BY 7;")
    a.e(f"R13 = {RBLK:#x};")
    a.e("R7 = R13 + R7;")


def _lane_hooks(a: _Asm) -> None:
    for name, site, txt, _enc, stages in LANE_HOOKS:
        amp = name == "wr_st_ha"
        a.label(name)
        a.probe_save(LANE_SAVE)
        a.e(f"R0 = DM({ANY:#x});", "stereo slots in use")
        a.e("R0 = PASS R0;")
        a.jump("EQ", f"{name}_fast")
        _lane_save(a)
        a.e("R3 = 0;")
        a.label(f"{name}_slot")
        a.e(f"R13 = {4 * len(TABLES):#x};")
        a.e("R10 = R3 * R13 (SSI);")
        a.e(f"R13 = {LADDR:#x};")
        a.e("R10 = R13 + R10;", "the slot's LADDR row")
        a.e("I4 = R10;")
        a.e("R0 = DM(0, I4);", "the slot in use? (its first L column)")
        a.e("R0 = PASS R0;")
        a.jump("EQ", f"{name}_next")
        _lane_slot_regs(a)
        _at_slot(a, VOICE)
        a.e("R14 = DM(0, I4);", "its voice")
        _at_slot(a, MONO)
        if name == "wr_st_h5":
            a.e("R0 = 0;")
            a.e("DM(0, I4) = R0;", "a new block: no MONO yet (the first block call, as before)")
        else:
            a.e("R0 = DM(0, I4);")
            a.e("R0 = PASS R0;")
            a.jump("NE", f"{name}_mono" if amp else f"{name}_next")
        for j, (ssite, flag) in enumerate(stages):
            k = STAGE_AT[ssite]
            skip = f"{name}_s{j}"
            pushes = ["R9"]
            if flag is not None:
                _lane_flag(a, flag, f"{name}_bad", skip)
            if amp:
                _lane_flag(a, AMPB + 0x10, f"{name}_bad", None)
                a.e("R15 = R1;", "r1: its byte at + 0x10 (1.0-t16; was + 0xf: voice v - 1's r2)")
                _lane_flag(a, AMPB, f"{name}_bad", None)
                a.e("R2 = R1;", "r2: its byte")
                a.e("R1 = R15;")
                pushes = ["R9", "R1", "R2"]
            _lane_call(a, k, pushes, f"{name}_r{j}")
            a.label(skip)
        a.jump("", f"{name}_amp" if amp else f"{name}_next")
        # a flag we can't read as the body does: R is L from here this block
        a.label(f"{name}_bad")
        _at_slot(a, MONO)
        a.e("R0 = 1;")
        a.e("DM(0, I4) = R0;")
        a.label(f"{name}_mono")
        _lane_copy(a, True, None, f"{name}_l2r")
        if amp:
            # the amp, as its wrapper did: LAMP = L's block as the amp left it, L's block = 1.0 (the ramps write theirs)
            a.label(f"{name}_amp")
            _lane_copy(a, True, LAMP, f"{name}_lamp")
            _lane_copy(a, True, None, f"{name}_ones", ones=True)
        a.label(f"{name}_next")
        # the next slot's registers from its number (an add then a constant load decodes 32 bits wide in the runner)
        a.e("R13 = 1;")
        a.e("R3 = R13 + R3;")
        a.e(f"R13 = {SLOTS};")
        a.e("COMP(R3, R13);")
        a.jump("LT", f"{name}_slot")
        _lane_restore(a)
        a.label(f"{name}_fast")
        a.probe_restore(LANE_SAVE)
        if name in LANE_REDO:
            a.e(LANE_REDO[name], "stock's own compare again (its flags are what the branch after the site reads)")
        a.e(txt, "the displaced instruction")
        a.jump_abs("", site + 3, "on, as stock")
        a.lines.append("")

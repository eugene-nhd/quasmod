"""v0.27: the frame-time guard (docs/sharc-load.md, "The frame-time guard").

The owner's v0.26 report: two PERC tracks p-locked with a sample track and an FM track
gave a loud click and then no audio at all until a reboot. Each of our voices runs inside
the SHARC's per-frame work (the per-block routine, after the stock machines), and an
exact Machinedrum voice costs up to about 40,000 instructions a block. If the frame's
work runs past the frame, the audio stops.

So before each of our voices the loop asks the core's cycle counter how far into the
frame it is, and plays the voice only if its expected cost still fits under a limit;
a voice that does not fit is silent for that block (its buffer zeroed, its state kept)
and counted. The time a frame has is measured: entry_mark.asm stores EMUCLK as the
handler calls the per-block routine (MARK0), once a frame, so the difference between
two frames' MARK0 is the frame's length in cycles; the limit is about 0.6 of it (the
stock work after our voices, the effects and the mix, took about 0.29 of a frame on the
instrument, docs/sharc-load.md). Each voice's own cost is measured too, around its
render, and the next block expects one and a half times it (at least FLOOR).

Emit only: the DSP code, not the model. The runner's EMUCLK does not move, so there the
guard always plays the voice (and the checks hold every voice to the model as before);
the runner's guard step feeds the clock to make it skip.
"""

from __future__ import annotations

MARK0 = 0x2DE13C                 # entry_mark.asm: EMUCLK as the handler calls the per-block routine
GUARD = 0x2DE000                 # free words between PERC's scratch (to 0x2ddfc8) and idle_load's state (0x2de100)
LIMIT = GUARD + 0x00             # cycles after MARK0 by which our voices must be done
PREV = GUARD + 0x04              # the last frame's MARK0
SKIPS = GUARD + 0x08             # voices left silent, cumulative
START = GUARD + 0x0C             # EMUCLK as the current voice began
PERIOD = GUARD + 0x10            # the last frame's length, cycles
COUNT = GUARD + 0x14             # the zeroing loop's counter
SKIPMASK = GUARD + 0x18          # v0.30: the slots skipped since the ColdFire last heard (bit t), sent and cleared by smp's idle packet
# v0.32: the limit from what the stock does after our voices, measured (the owner's dropouts
# with many voices: the fixed 0.6 of a frame assumed the stock's tail -- the voice chain,
# FX, mix -- took 0.29 of it, as measured with few voices; with sixteen it takes more)
TAIL = GUARD + 0x1C              # the stock's tail after our voices, cycles, held at its peak
PREV_AFTER = GUARD + 0x20        # idle_load's AFTER total at the last entry
PREV_MARK = GUARD + 0x24         # MARK (our entry, block_count.asm) at the last entry
OURS_END = GUARD + 0x28          # EMUCLK as our voices finished (smp.asm's tail)
METER_NOW = GUARD + 0x2C         # v0.32, the load meter: EMUCLK and the idle total at the
METER_IDLE = GUARD + 0x30        # last idle packet (dnfw.sampler.program)
# v0.646 (the owner, 2026-11-28: "DSP Overload is a persistent error I get"): ACTIVE, bit t, set once a frame
# at PERC's entry (perc_limit), read by around(): slot t's voice is sounding or noted this block (a sample
# machine's ON word or its trigger; a Machinedrum or Monomachine voice not resting, or its trigger). Only those
# are counted and flagged when left out (the DSP OVERLOAD the unit shows), struck, stopped or stolen; any other
# is left out quietly when it does not fit (its buffer zeroed, as before: it is silent). v0.27..v0.645 counted
# every slot of our types every block, playing or not, so a silent slot late in the frame kept DSP OVERLOAD up.
ACTIVE = GUARD + 0x34
OUTPUT_START = GUARD + 0x38      # entry and completion of the last completed SPORT page
OUTPUT_END = GUARD + 0x3C
FRAME_CYCLES = 666_667           # 32 samples at 48 kHz on the 1 GHz core (docs/sharc-load.md)
AFTER = 0x2DE12C                 # idle_load.asm: AFTER, cumulative (MARK to the busy stretch's end)
MARK = 0x2DE124                  # block_count.asm: EMUCLK at our entry
IDLE_TOTAL = 0x2DE110            # idle_load.asm: the idle task's cycles, cumulative
COST_PERC = GUARD + 0x40         # 16 words: each PERC slot's last cost, cycles
COST_SMP = GUARD + 0x80          # 16 words: each sample slot's
# v0.34: the output guard's record (docs/timing-model.md): which voice went non-finite and
# where its memory first held a non-finite word, so the unit can say what poisons a voice
BLOWN_COUNT = GUARD + 0xC0       # voices wiped, cumulative
BLOWN_INFO = GUARD + 0xC4        # the last: slot | machine type << 8
BLOWN_WHERE = GUARD + 0xC8       # the last: WHERE_NONE, or the first non-finite word's index
BLOWN_WORD = GUARD + 0xCC        # that word's bits
BLOWN_MASK = GUARD + 0xD0        # bit t: slot t wiped since the ColdFire last heard (sent, then cleared)
# v0.49 (NiKo's report: an ONESHOT kick crunchy at ~85 % beside SID and three PERC voices): the
# sample voices' time is held back from PERC's, and a sample voice left out twice in a note stops
RESERVE = GUARD + 0xD4           # the sample voices' expected cost this block (sounding or triggered)
LIMIT_PERC = GUARD + 0xD8        # LIMIT less RESERVE: PERC's and the Monomachine's limit
STRUCK = GUARD + 0xDC            # bit t: sample slot t left out once in its current note
RES_I = GUARD + 0xE0             # perc_limit's loop counter
# v0.637 (owner: "When overruns happen, it plays an extremely loud, painful click. This needs to never
# happen"): the post-sum effects (dnfw.mfx2.program) run after our voices, in the stock's tail, where
# the voices' guard does not reach. They keep their own deadline (dnfw.mfx2.program.deadline)
MFX_REL = GUARD + 0xE4           # EMUCLK at the effects' end, less MARK (the last frame's)
# 0.648-t15 (owner, 2026-12-09: "No overruns"): the last frame's spare time, cycles from the end of its busy
# stretch to this frame's MARK0 (below 0: it ran past this frame's start), measured at PERC's entry
# (frame_spare) for the effects' deadline (dnfw.mfx2.program.deadline); 0: not measured. The word v0.637 kept
# for MFX_POST, which nothing ever wrote or read
SPARE = GUARD + 0xE8
MFX_SKIPS = GUARD + 0xEC         # effect tracks left dry for want of time, cumulative
MFX_DL = GUARD + 0xF0            # this frame's deadline for the effects, cycles after MARK0
LATE_BLOCKS = GUARD + 0xF4       # completed SPORT pages whose render exceeded one full audio period
MFX_ENTRY = GUARD + 0xF8         # v0.637: EMUCLK as the effects began this time: their time is counted from it
END = GUARD + 0xFC
WHERE_NONE = 0xFFFF              # the voice's delay lines held nothing non-finite (its state, input or effects did)
WHERE_DELAY = 0x8000             # | the first non-finite delay-line word's index (0..2047)
LIMIT_DEFAULT = 400_000          # until a frame has been measured: 0.6 of 666,667 (1 GHz, 1,500 frames a second)
FLOOR = 60_000                   # what a Machinedrum or Monomachine voice is expected to cost at least, every block
# v0.646 (the owner: "Voices tend to drop out quite often"): a sample machine's voice, every block, and in
# RESERVE (v0.49..v0.645: FLOOR, held for a voice that costs a third of it). A sample voice costs about 17,500
# cycles a block on the cost estimate (docs/dsp-cost.md: every sample machine 2.6-2.7 % of the frame) and
# 20,129 in a note's first block (scripts/emu_fx_load.py's C2+6FM, 2026-11-28): x 1.5 is 30,000, so it is
# never expected under what it costs. FLOOR stays the Machinedrum's and the Monomachine's: their cost varies
# with the machine a p-lock gives each step (v0.646's first build held them to their own cost x 1.5 once they
# had played, and the runner's stress step G left the ONESHOT out: a P-I voice whose machine changed between
# blocks ran past PERC's limit, into the time held for the sample)
FLOOR_SMP = 30_000
# 0.648-t11 (owner, 2026-12-07, option C2: "Sample voices at 1.25 x last, floor 1.25 x the measured worst"): NOT
# taken. Its premise was a sample voice's worst block of 18.3k (the cost words); but a retrigger's block (two notes,
# dnfw.sampler.program's settle) stores half what it cost, and costs 30k..37.7k (scripts/emu_voice_costs.py, timed
# clock: WERP 2 x 18,853). A floor of 1.25 x 18.3k = 23k would expect a retrigger 10k..15k a voice under its cost,
# against the reserve the voices' guard keeps free (P/8 then; 3P/32 since). So the expected stays t10's: the last block's cost x 1.5, at least
# FLOOR_SMP. SMP_MARGIN_SHIFT: the expected = last + last >> it (1: x 1.5)
SMP_MARGIN_SHIFT = 1
# 0.648-t11 (owner, option A2: "Per-machine floor"): a Monomachine voice's floor is its own machine's, the
# machine the frame gives the slot this block (so a lock that changes the machine is held to the new one's):
# 1.5 x the worst block measured for it, never above FLOOR. PERC's own machines (the Machinedrum's, type 5) keep
# FLOOR. Measured 2026-12-07 (scripts/emu_voice_costs.py, groups mnmA and mnmB, timed clock, a note every 8
# blocks): every machine's worst is its first block once the slot becomes that machine, 35,487..35,558 (its
# state set up); VO-6's is a steady block, 43,119 (x 1.5 over FLOOR: FLOOR). Rounded up to 100s.
# 0.648-t17: GND-SIN and GND-NOIS measured the same way (group mnmC, 2026-12-10): worst 35,475 and 35,481, each its
# first block (steady 6,827 and 11,651). Their floor is FLOOR (60,000, more margin than measured), as VO-6's: a floor
# below FLOOR would put two more comparisons in the floor chain of every slot from type 6 up, every machine's
# (_machine_floor compares only the floors under FLOOR).
# T19. VO-6 at full controls reached 96k in the T17 timed sweep. Reserve
# the same 1.5x margin after changes and retain both settled cost samples.
VO6_FLOOR = 144_000
# A warm FM+DYN render, including a note and parameter change, ran under
# 18k in the full-control sweep. Allow 20k plus the normal 50% margin.
FM_DYN_RUNNING = 30_000
FLOOR_MNM: dict[str, int] = {"SID 6581": 53_300, "DPRO-WAVE": 53_300, "DPRO-DDRW": 53_300, "DPRO-DENS": 53_300,
                             "VO-6": VO6_FLOOR, "FM+STAT": 53_400, "FM+PAR": 53_400, "FM+DYN": 53_400,
                             "GND-SIN": 60_000, "GND-NOIS": 60_000,
                             "SWAVE-SAW": 60_000, "SWAVE-PULS": 60_000, "SWAVE-ENS": 60_000}
# stereo lane (2026-12-21, the guard for quasmod, notes/GUARD.md step 2): a stereo slot's R work in Elektron's stages (the R
# lanes, phase 1/2, and its pan) runs in the stock body, after our voices, so it lands in TAIL, which is peak-held and
# eased over ~3 s: the limit learnt a stereo voice a block late and forgot it seconds after it ended. TAIL now holds
# the rest (each reading less the slots held that frame x ST_EXTRA), and the limit takes the slots held now x ST_EXTRA.
# ST_EXTRA: the R work's share of the tail [emulator, block 5, one voice: ~6.8k instructions (stage routines +4.1k,
# our hooks ~2.7k); with the chip's stalls ~8-10k cycles est.; t963 on the unit, before phase 1/2: ~11k]. To tune
# from the unit (the guard readout: TAIL with 8 stereo vs 8 mono tracks).
ST_EXTRA = 11_000
PERIOD_MIN, PERIOD_MAX = 300_000, 3_000_000
# stereo lane (2026-12-19, Eugene: take De-Pattern's v1.06 fix, audit F30): MARK0 is stamped when a block STARTS, so
# after a late block the difference is that block's own length, and LIMIT went UP just when it should go down (his
# measurement: one 1.5-frame block took LIMIT from 198,315 to 490,074 and made two more blocks run over). The frame
# does not vary (1 GHz / 1,500): a reading outside PERIOD_LO..PERIOD_HI (0.9..1.1 of it) is a late frame. It still
# feeds the measurements (TAIL, and SPARE, which the stereo budget reads: a late frame is spare time below 0), but
# it neither sets PERIOD nor raises LIMIT: the limit's arithmetic takes the last good PERIOD (FRAME_CYCLES before one).
PERIOD_LO, PERIOD_HI = 600_000, 733_000
# stereo lane (2026-12-19, Eugene: take De-Pattern's owed notes, v1.02 F21, v1.03 F24, v1.10 F40, v1.11 F51): a sample
# note left out on its strike block is owed to the next block (the frame's trigger is there for one block only, so
# before, it never sounded), for OWED_LIFE blocks, and dropped if its track's machine changed. The words in the L1
# the effects left (quasmod 4a), after the stereo slot lists (sampler.stereo SLOT_L1), zero-loaded (ping's span):
OWED_L1 = 0x2E2B00
TRIG_EFF = OWED_L1 + 0x00        # this block's trigger word: the frame's (TRIG_WORD) | OWED, built at the front door
OWED = OWED_L1 + 0x04            # bit 16 + t: slot t's note left out on its strike block, owed to the next
OWED_I = OWED_L1 + 0x08          # drop_changed_owed's loop counter
OWED_AGES = OWED_L1 + 0x40       # 16 words: blocks a slot's note has been owed (1 on the frame's own trigger)
OWED_KEYS = OWED_L1 + 0x80       # 16 words: the machine (the frame's type word) a slot's note was owed on
OWED_END = OWED_L1 + 0xC0
OWED_LIFE = 8                    # blocks an owed note may wait (5 ms), then it is dropped as before


def count_completed_output(p) -> None:
    """Consume the timestamps from the driver's last returned SPORT write exactly once."""
    p.ld(8, OUTPUT_END)
    p.ld(9, OUTPUT_START)
    p.iop(8, 8, "-", 9)
    p.iconst(9, FRAME_CYCLES)
    def late():
        p.ld(10, LATE_BLOCKS)
        p.iconst(11, 1)
        p.iop(10, 10, "+", 11)
        p.st(LATE_BLOCKS, 10)
    # Treat unsigned elapsed >= 2**31 as late, too. Arithmetic wraps once
    # across EMUCLK rollover. The pair (0, 0) is the empty, already read state.
    p.ifz(8, "LT", late, lambda: p.if_(8, "GT", 9, late, kind="i"))
    p.iconst(9, 0)
    p.st(OUTPUT_START, 9)
    p.st(OUTPUT_END, 9)


def entry(p) -> None:
    """Once a frame, at PERC's entry: the frame's length, and the limit from it."""
    count_completed_output(p)
    p.comment("v0.27: the frame's length (MARK0 - the last MARK0) and the limit, 0.6 of it")
    keep = p.label("gkeep")
    ok = p.label("gok")
    late = p.label("glate")
    p.ld(8, MARK0)
    p.ld(9, PREV)
    p.st(PREV, 8)
    p.e("R9 = R8 - R9;", "the frame's length")
    p.iconst(10, PERIOD_MIN)
    p.e("COMP(R9, R10);")
    p.jump("LT", keep)
    p.iconst(10, PERIOD_MAX)
    p.e("COMP(R9, R10);")
    p.jump("GT", keep)
    p.iconst(10, PERIOD_LO)                    # stereo lane (De-Pattern's F30): a late frame measures, but
    p.e("COMP(R9, R10);")                      # sets neither PERIOD nor the 0.6 P limit
    p.jump("LT", late)
    p.iconst(10, PERIOD_HI)
    p.e("COMP(R9, R10);")
    p.jump("GT", late)
    p.st(PERIOD, 9)
    p.lsh(8, 9, -1)                            # 1/2 + 1/16 + 1/32 + 1/128 = 0.6016
    p.lsh(10, 9, -4)
    p.iop(8, 8, "+", 10)
    p.lsh(10, 9, -5)
    p.iop(8, 8, "+", 10)
    p.lsh(10, 9, -7)
    p.iop(8, 8, "+", 10)
    p.st(LIMIT, 8)
    p.place(late)
    tail_limit(p)
    p.place(keep)
    p.ld(8, LIMIT)
    p.e("R8 = PASS R8;")
    p.jump("NE", ok)
    p.iconst(8, LIMIT_DEFAULT)
    p.st(LIMIT, 8)
    p.place(ok)


def frame_spare(p) -> None:
    """0.648-t15 (owner, 2026-12-09: "No overruns"): SPARE, the last frame's spare time, for the effects' deadline
    (dnfw.mfx2.program.deadline). Inside tail_limit, with R8 = AFTER's move since the last entry (its flags set)
    and R13 = P. Keeps R8 and remakes its flags; clobbers R10, R11.
    - AFTER moved (the idle task ran after the last frame's busy stretch): that stretch ended at PREV_MARK + the
      move, so the spare time is MARK0 - PREV_MARK - the move. A reading not inside -P..P is not taken (nor 0,
      which stands for "not measured").
    - AFTER did not move (no idle time since the last entry): if this frame began late (its period over
      FRAME_CYCLES + FRAME_CYCLES/64), the last frame ran past this one's start by as much, and the spare time
      is FRAME_CYCLES - P, below 0. If not, nothing is known and SPARE is kept.
    The runner, whose clock stands still, never comes here (entry() calls tail_limit only for a period between
    PERIOD_MIN and PERIOD_MAX). On emu_fx_load's timed clock it reads P less the last block's cycles."""
    late = p.label("splate")
    done = p.label("spdone")
    p.jump("EQ", late)
    p.ld(10, MARK0)
    p.ld(11, PREV_MARK)
    p.e("R10 = R10 - R11;", "0.648-t15: MARK0 less the last frame's MARK")
    p.e("R10 = R10 - R8;", "less the stretch after it: the last frame's spare time")
    p.e("COMP(R10, R13);")
    p.jump("GE", done)                         # a frame or more: not a reading
    p.e("R11 = R10 + R13;")
    p.jump("LE", done)                         # -P or less: not a reading
    p.e("R10 = PASS R10;")
    p.jump("EQ", done)                         # (0 stands for "not measured")
    p.st(SPARE, 10)
    p.jump("", done)
    p.place(late)
    p.iconst(10, FRAME_CYCLES + (FRAME_CYCLES >> 6))
    p.e("COMP(R13, R10);")
    p.jump("LE", done)                         # on time: nothing known
    p.iconst(10, FRAME_CYCLES)
    p.e("R10 = R10 - R13;", "began late: the last frame ran over by as much")
    p.st(SPARE, 10)
    p.place(done)
    p.e("R8 = PASS R8;", "AFTER's move, its flags again")


def good_p(p) -> None:
    """stereo lane (De-Pattern's F30): R13 = PERIOD, the last frame length inside PERIOD_LO..PERIOD_HI (entry() stored
    this frame's there if it was one), or FRAME_CYCLES before any; frame_spare has read the real P already. Keeps R8 and
    remakes its flags."""
    p.ld(13, PERIOD)
    p.ifz(13, "EQ", lambda: p.iconst(13, FRAME_CYCLES))   # none yet: the nominal frame
    p.e("R8 = PASS R8;", "AFTER's move, its flags again")


def _less_stereo(p, d: int) -> None:
    """stereo lane (2026-12-21): Rd -= the stereo slots in use (sampler.stereo.ANY) x ST_EXTRA, its flags set. At the
    front door ANY is the last frame's count (no claim or release has run yet this block). Clobbers R11, R12."""
    from ..sampler import stereo as ST
    p.ld(11, ST.ANY)
    p.iconst(12, ST_EXTRA)
    p.mul_ssi(11, 11, 12)
    p.e(f"R{d} = R{d} - R11;")
    if p.run:
        p.setR(d, p.r[d] - p.r[11])


def tail_limit(p) -> None:
    """v0.32: LIMIT = min(0.6 P, max(P - TAIL - 3P/32, P/4)) (0.648-t11; P/8 until t10), P the frame's length (R9 on entry).
    TAIL: the last frame's busy stretch after our entry (idle_load's AFTER moved on: the idle
    task ran since) less our own time then (OURS_END - PREV_MARK), held at its peak and eased
    by 1/4096 a frame; a reading that is not between 0 and 0.7 P is not taken. With no reading
    (the runner, or no idle time at all) TAIL stays 0 and the limit 0.6 P, as before.
    Emit only (as the rest of the guard). Clobbers R8, R10-R13."""
    p.comment("v0.32: the stock's tail after our voices, measured, sets the limit")
    no = p.label("tno")
    done = p.label("tdone")
    p.e("R13 = PASS R9;", "P")
    p.ld(8, AFTER)
    p.ld(10, PREV_AFTER)
    p.st(PREV_AFTER, 8)
    p.e("R8 = R8 - R10;", "AFTER's move: the last stretch from our entry")
    frame_spare(p)                             # 0.648-t15: the last frame's spare time, for the effects
    good_p(p)                                  # stereo lane (De-Pattern's F30): P for the limit, the last good one
    p.jump("EQ", no)
    p.ld(10, OURS_END)
    p.ld(11, PREV_MARK)
    p.e("R10 = R10 - R11;", "our own time then")
    p.e("R8 = R8 - R10;", "the stock's tail")
    _less_stereo(p, 8)                         # stereo lane: less the stereo slots' R work (ST_EXTRA a slot)
    p.jump("LE", no)
    p.lsh(10, 13, -1)                          # 0.7 P = P/2 + P/8 + P/16 (0.6875)
    p.lsh(11, 13, -3)
    p.iop(10, 10, "+", 11)
    p.lsh(11, 13, -4)
    p.iop(10, 10, "+", 11)
    p.e("COMP(R8, R10);")
    p.jump("GE", no)
    p.ld(10, TAIL)
    p.iop(8, 8, "MAX", 10)
    p.st(TAIL, 8)
    p.place(no)
    p.ld(8, TAIL)
    p.lsh(10, 8, -12)
    p.e("R8 = R8 - R10;", "eased by 1/4096 (about 3 s)")
    p.st(TAIL, 8)
    p.ld(10, MARK)
    p.st(PREV_MARK, 10)
    p.e("R10 = R13 - R8;", "P - TAIL")
    _less_stereo(p, 10)                        # stereo lane: and the slots held now, ST_EXTRA each
    p.lsh(11, 13, -4)                          # 0.648-t11 (owner, 2026-12-07: "Yes, margin + speedups"): the
    p.e("R10 = R10 - R11;", "less P/16")       # reserve is 3P/32 (P/16 + P/32; v0.32..t10: P/8). 8FM left the
    p.lsh(11, 13, -5)                          # sample voice out on the block after each note by <= 4,938 against
    p.e("R10 = R10 - R11;", "and P/32: 3P/32")  # P/8; all of it the stock's FM note-on, none of it ours
    p.lsh(11, 13, -2)
    p.e("COMP(R10, R11);")
    p.jump("GE", done)
    p.e("R10 = PASS R11;", "at least P/4")
    p.place(done)
    keep = p.label("tkeep")
    p.ld(8, LIMIT)
    p.e("COMP(R10, R8);")
    p.jump("GE", keep)
    p.st(LIMIT, 10)
    p.place(keep)


def meter(p, dst: int) -> None:
    """v0.32, the load meter: DST = the DSP's load since the last call, in permille: 1000 -
    1000 x (idle cycles / cycles), idle_load's total against EMUCLK, held to 0..1000; 0 when no
    time passed (the runner's clock does not move) or more than 2^31 cycles (over two
    seconds). Emit only (the runner's model never builds the idle packet). Clobbers R8,
    R10-R13."""
    from .machines import _recip_inline
    if p.run:                                  # the model (dnfw.sampler.live's packets): no clock, 0
        p.iconst(8, 0)
        p.st(dst, 8)
        return
    p.comment("v0.32: the DSP's load since the last idle packet, permille")
    zero = p.label("mzero")
    done = p.label("mdone")
    p.e("R8 = EMUCLK;")
    p.ld(10, METER_NOW)
    p.st(METER_NOW, 8)
    p.e("R8 = R8 - R10;", "cycles since")
    p.jump("LE", zero)
    p.ld(11, IDLE_TOTAL)
    p.ld(10, METER_IDLE)
    p.st(METER_IDLE, 11)
    p.e("R11 = R11 - R10;", "idle cycles since")
    p.iconst(12, 0)
    p.float_(8, 8, 12)
    p.float_(11, 11, 12)
    _recip_inline(p, 10, 8, 13)                # F10 = 1 / cycles (clobbers R12, R13)
    p.fop(11, 11, "*", 10)                     # idle share
    p.fconst(12, 1000.0)
    p.fop(11, 11, "*", 12)
    p.fop(11, 12, "-", 11)                     # 1000 - 1000 x idle share
    p.fconst(12, 0.0)
    p.fop(11, 11, "MAX", 12)
    p.fconst(12, 1000.0)
    p.fop(11, 11, "MIN", 12)
    p.trunc(8, 11)
    p.st(dst, 8)
    p.jump("", done)
    p.place(zero)
    p.iconst(8, 0)
    p.st(dst, 8)
    p.place(done)


def end_mark(p) -> None:
    """v0.32: OURS_END = EMUCLK, as our voices finish (smp.asm's tail). Clobbers R8."""
    p.e("R8 = EMUCLK;", "v0.32: our voices are done")
    p.st(OURS_END, 8)


def _sample_member(p, smp_types) -> None:
    """R14 = whether R2 is a sampler type; preserve all guard decisions.

    The six sampler types are contiguous. A bounded range avoids testing every
    type separately on every voice. Keep the old membership path for any future
    noncontiguous set; callers need not depend on the current allocation.
    """
    types = sorted(set(smp_types))
    p.iconst(14, 0)
    if types and types == list(range(types[0], types[-1] + 1)):
        def above_minimum():
            p.iconst(12, types[-1])
            p.if_(2, "LE", 12, lambda: p.iconst(14, 1), kind="i")
        p.iconst(12, types[0])
        p.if_(2, "GE", 12, above_minimum, kind="i")
    else:
        for ty in smp_types:
            p.iconst(12, ty)
            p.if_(2, "EQ", 12, lambda: p.iconst(14, 1), kind="i")


def _perc_member(p, perc_types) -> None:
    """R7 membership with the native machine range rejected before the list."""
    p.iconst(7, 0)
    if not perc_types:
        return
    # 0.648-t17: T16's range and chain for T16's types; GND's (above the FX machine's) out of line (perc/cold.py)
    from .cold import range_chain
    range_chain(p, 2, perc_types, lambda ty: p.iconst(7, 1))


def perc_limit(p, smp_types, smp_state: int, smp_stride: int, on_word: int, trig_word: int,
               frame_type, perc_types=(), rests: int | None = None, quiet_blocks: int = 0) -> None:
    """v0.49, once a frame after entry(): RESERVE = the expected cost of every sample voice that
    is sounding (its state's ON word) or triggered this block: its last cost x 1.5, at least
    FLOOR_SMP (v0.646; FLOOR before, 60,000 a sample voice), at most 3/4 of LIMIT;
    LIMIT_PERC = LIMIT - RESERVE.
    PERC's and the Monomachine's voices then give way first, and a sample voice (cheap) is not
    starved by them. A sample slot's new note clears its STRUCK bit. v0.646: and ACTIVE (above),
    for the sample slots and for PERC_TYPES' (the Machinedrum's and the Monomachine's: RESTS their
    rest counters, a word a slot, a voice resting at QUIET_BLOCKS). FRAME_TYPE(p, d, k2):
    Rd = slot t's machine type from the frame, Rk2 = 2 t. Clobbers R0-R14, I1, I4."""
    p.comment("v0.49: the sample voices' time held back from PERC's")
    p.ld(3, trig_word)
    p.lsh(3, 3, -16)                           # R3: this block's note triggers, bit t
    p.ld(8, STRUCK)                            # a new note: no strikes
    p.iop(9, 8, "AND", 3)
    p.e("R8 = R8 - R9;")
    if p.run:
        p.setR(8, p.r[8] - p.r[9])
    p.st(STRUCK, 8)
    p.iconst(0, 0)
    p.st(RESERVE, 0)
    p.st(ACTIVE, 0)                            # v0.646: the mask, from nothing

    def mark(word, reg_bit):
        """v0.646: WORD |= the bit in REG_BIT. Clobbers R8."""
        p.ld(8, word)
        p.iop(8, 8, "OR", reg_bit)
        p.st(word, 8)

    def body():
        p.ld(9, RES_I)
        p.iconst(12, 1)
        p.e("R9 = R9 - R12;", "t")
        if p.run:
            p.setR(9, p.r[9] - 1)
        p.iop(10, 9, "+", 9)
        frame_type(p, 2, 10)                   # R2: slot t's machine type
        _sample_member(p, smp_types)
        _perc_member(p, perc_types)            # R7: Machinedrum or Monomachine

        def perc():                            # v0.646: ACTIVE unless resting (a note this block: ACTIVE)
            p.ld(9, RES_I)
            p.iconst(12, 1)
            p.e("R9 = R9 - R12;")
            if p.run:
                p.setR(9, p.r[9] - 1)
            p.iconst(6, 1)
            p.e("R6 = LSHIFT R6 BY R9;", "bit t")
            if p.run:
                p.setR(6, 1 << (p.r[9] & 31))
            p.iop(1, 6, "AND", 3)              # R1: noted this block
            p.lsh(12, 9, 2)
            p.iconst(11, rests)
            p.iop(12, 11, "+", 12)
            p.seti(4, 12)
            p.ldi(5, 0, 4, "its rest count")
            p.iconst(12, quiet_blocks)
            p.if_(5, "LT", 12, lambda: mark(ACTIVE, 6), lambda: p.ifz(1, "NE", lambda: mark(ACTIVE, 6)), kind="i")
        if perc_types:
            p.ifz(7, "NE", perc)

        def sample():
            p.ld(9, RES_I)
            p.iconst(12, 1)
            p.e("R9 = R9 - R12;")
            if p.run:
                p.setR(9, p.r[9] - 1)
            p.iconst(10, 1)
            p.e("R10 = LSHIFT R10 BY R9;")
            if p.run:
                p.setR(10, 1 << (p.r[9] & 31))
            p.iop(10, 10, "AND", 3)            # triggered this block
            p.iconst(6, 1)                     # v0.646: R6, bit t (ACTIVE's)
            p.e("R6 = LSHIFT R6 BY R9;")
            if p.run:
                p.setR(6, 1 << (p.r[9] & 31))
            p.lsh(12, 9, {128: 7}[smp_stride])
            p.iconst(11, smp_state)
            p.iop(12, 11, "+", 12)
            p.seti(4, 12)
            p.ldi(5, on_word, 4, "sounding")
            p.iop(5, 5, "OR", 10)

            def expect():
                mark(ACTIVE, 6)                # v0.646: sounding or noted: checked and counted
                p.lsh(12, 9, 2)
                p.iconst(11, COST_SMP)
                p.iop(12, 11, "+", 12)
                p.seti(4, 12)
                p.ldi(13, 0, 4, "its last cost")
                p.lsh(12, 13, -SMP_MARGIN_SHIFT)
                p.iop(13, 13, "+", 12)         # x 1.5 (SMP_MARGIN_SHIFT; 0.648-t11's C2 not taken)
                p.iconst(12, FLOOR_SMP)        # v0.646: the samples' time held at FLOOR_SMP at least (was FLOOR)
                p.iop(13, 13, "MAX", 12)
                p.ld(8, RESERVE)
                p.iop(8, 8, "+", 13)
                p.st(RESERVE, 8)
            p.ifz(5, "NE", expect)
        p.ifz(14, "NE", sample)
    p.loop(RES_I, 16, body)
    p.ld(8, LIMIT)
    p.lsh(9, 8, -1)
    p.lsh(10, 8, -2)
    p.iop(9, 9, "+", 10)                       # 3/4 LIMIT
    p.ld(10, RESERVE)
    p.iop(10, 10, "MIN", 9)
    p.e("R8 = R8 - R10;")
    if p.run:
        p.setR(8, p.r[8] - p.r[10])
    p.st(LIMIT_PERC, 8)


def _owe(p, t_word: int, trig: int, owed_key) -> None:
    """stereo lane, De-Pattern's v1.02 (F21), v1.03 (F24), v1.11 (F51) as his guard.around's skip path: slot t's note
    struck this block (TRIG's bit 16 + t: the frame's own, or owed) and left out is owed to the next block, with its
    age (1 on the frame's own trigger, one more each block) and its machine; past OWED_LIFE it is dropped. Clobbers
    R0, R1, R8 to R12, I1, I4."""
    from .program import TRIG_WORD
    p.comment("stereo lane (De-Pattern's F21): a note struck this block and left out is owed to the next")
    p.ld(9, t_word)
    p.iconst(10, 1 << 16)
    p.e("R10 = LSHIFT R10 BY R9;")
    if p.run:
        p.setR(10, (1 << 16) << (p.r[9] & 31) & 0xFFFFFFFF)
    p.ld(8, trig)
    p.iop(11, 8, "AND", 10)

    def owe():
        p.iconst(9, OWED_AGES)
        p.ld(8, t_word)
        p.lsh(8, 8, 2)
        p.iop(9, 9, "+", 8)
        p.seti(4, 9)
        p.ldi(9, 0, 4)                         # the slot's age so far
        p.iconst(8, 1)
        p.iop(9, 9, "+", 8)                    # one block more
        p.ld(8, TRIG_WORD)
        p.iop(8, 8, "AND", 10)
        p.ifz(8, "NE", lambda: p.iconst(9, 1))   # the frame's own trigger: a new note, age 1
        p.iconst(8, OWED_LIFE + 1)
        p.iop(8, 9, "-", 8)

        def keep():
            p.sti(0, 4, 9)
            p.ld(8, OWED)
            p.iop(8, 8, "OR", 10)
            p.st(OWED, 8)
            p.ld(9, t_word)                    # F51: and the machine it is owed on
            owed_key()
            p.ld(9, t_word)
            p.lsh(9, 9, 2)
            p.iconst(10, OWED_KEYS)
            p.iop(9, 10, "+", 9)
            p.seti(4, 9)
            p.sti(0, 4, 8)

        def drop():
            p.iconst(9, 0)
            p.sti(0, 4, 9)
        p.ifz(8, "LT", keep, drop)
    p.ifz(11, "NE", owe)


def around(p, t_word: int, cost: int, buffers: int, voice, rests: int | None = None,
           rest_blocks: int = 0, strikes: int | None = None, steal_at: int = 1,
           limit: int = LIMIT, struck: int | None = None, stop=None, floor: int = FLOOR,
           settle=None, floor_word: int | None = None, margin_shift: int = 1,
           trig: int | None = None, owed: bool = False, owed_key=None, extra: int = 0, skipped=None) -> None:
    """VOICE() if it fits, else the slot's buffer zeroed and the skip counted. T_WORD:
    the scratch word holding the slot; COST: the slots' cost words; BUFFERS: the track
    buffers' pointers (0x254a60). v0.36: RESTS (the slots' rest counters) given, a voice
    left out (with STRIKES, the slots' strike counters: left out STEAL_AT times in one note) is stolen: its counter set to REST_BLOCKS, so it rests (silent, free) until
    its next note, as a synth steals its oldest voice. Before, it was tried again the next
    block and, with time short, flickered in and out (DDRW's four-note chord: one block
    two voices, the next one). v0.49: LIMIT the limit word (PERC's: LIMIT_PERC); STRUCK and
    STOP (a sample voice): left out a second time in one note (STRUCK's bit t set by the
    first), STOP() ends the voice until its next note, instead of a crunchy flicker. v0.646: FLOOR the
    least it is expected to cost (a sample voice's FLOOR_SMP); a slot not ACTIVE is left out quietly
    when it does not fit (no strike, no stop, no steal, not counted, not flagged). 0.648-t10: SETTLE,
    when given, runs after a played voice's cost is stored (R8 the cost, I5 its cost word): the caller
    may store a truer cost for the next block (a sample voice's two-note retrigger block). 0.648-t11:
    FLOOR_WORD, when given, the word holding this voice's floor this block (the caller's per-machine
    floor, A2), read in place of FLOOR; MARGIN_SHIFT the expected cost's margin, last + last >> it
    (1: x 1.5, every voice's; guard.SMP_MARGIN_SHIFT, a sample voice's). Stereo lane (De-Pattern's owed notes):
    OWED with TRIG (TRIG_EFF, the block's trigger word) and OWED_KEY() (R8 = the slot's machine from R9 = t): a voice
    left out on a block its trigger is set keeps the note owed (OWED's bit 16 + t, its age at OWED_AGES[t], its machine
    at OWED_KEYS[t]) for OWED_LIFE blocks; the front door makes the next block's TRIG_EFF from it. EXTRA (ep/va, 2026-12-19): cycles added
    to the expected cost after the floor, work the voice commits that its own measured cost leaves out (the VA's pair
    pass, run after the voice). SKIPPED (ep/va, 2026-12-20), when given, runs on the skip path after the owed note
    (an active slot only): the VA owes its note-off there."""
    skip = p.label("gskip")
    done = p.label("gdone")
    quiet = p.label("gquiet")
    p.e("R8 = EMUCLK;")
    p.st(START, 8)
    p.ld(9, MARK0)
    p.e("R8 = R8 - R9;", "how far into the frame")
    p.ld(9, t_word)
    p.lsh(9, 9, 2)
    p.iconst(10, cost)
    p.iop(9, 10, "+", 9)
    p.seti(5, 9)
    p.ldi(9, 0, 5, "this slot's last cost")
    p.lsh(10, 9, -margin_shift)
    p.iop(9, 9, "+", 10)                       # x 1.5 (MARGIN_SHIFT 1)
    if floor_word is None:
        p.iconst(10, floor)                    # v0.646: the caller's floor (a sample voice's: FLOOR_SMP)
    else:
        p.ld(10, floor_word, "0.648-t11: this voice's machine's floor (A2)")
    p.iop(9, 9, "MAX", 10)
    if extra:
        p.iconst(10, extra)
        p.iop(9, 9, "+", 10)
    p.iop(8, 8, "+", 9)
    p.ld(10, limit)
    p.e("COMP(R8, R10);")
    p.jump("GT", skip)
    voice()
    p.e("R8 = EMUCLK;")
    p.ld(9, START)
    p.e("R8 = R8 - R9;", "what the voice cost")
    p.ld(9, t_word)
    p.lsh(9, 9, 2)
    p.iconst(10, cost)
    p.iop(9, 10, "+", 9)
    p.seti(5, 9)
    p.sti(0, 5, 8)
    if settle is not None:
        settle()
    p.jump("", done)
    p.place(skip)
    p.comment("no time left in this frame: the voice is silent this block (its state kept),")
    p.comment("and its expected cost eased by a quarter, so it is tried again")
    p.comment("v0.646: a slot not sounding nor noted (ACTIVE's bit clear) is left out quietly: no strike, not counted")
    p.ld(9, t_word)
    p.iconst(10, 1)
    p.e("R10 = LSHIFT R10 BY R9;")
    if p.run:
        p.setR(10, 1 << (p.r[9] & 31))
    p.ld(8, ACTIVE)
    p.iop(8, 8, "AND", 10)
    p.jump("EQ", quiet)
    if owed:
        assert trig is not None and owed_key is not None
        _owe(p, t_word, trig, owed_key)
    if skipped is not None:
        skipped()
    if rests is not None:
        def steal():
            p.ld(9, t_word)
            p.lsh(9, 9, 2)
            p.iconst(10, rests)
            p.iop(9, 10, "+", 9)
            p.seti(4, 9)
            p.iconst(9, rest_blocks)
            p.sti(0, 4, 9)
        if strikes is None:
            p.comment("v0.36: stolen: it rests until its next note")
            steal()
        else:
            p.comment("v0.36: a strike; at STEAL_AT strikes in one note, stolen: it rests until its next note")
            p.ld(9, t_word)
            p.lsh(9, 9, 2)
            p.iconst(10, strikes)
            p.iop(9, 10, "+", 9)
            p.seti(4, 9)
            p.ldi(9, 0, 4)
            p.iconst(10, 1)
            p.iop(9, 10, "+", 9)
            p.sti(0, 4, 9)
            p.iconst(10, steal_at)
            p.if_(9, "GE", 10, steal, kind="i")
        p.ld(9, t_word)                        # I5 again: the slot's cost word
        p.lsh(9, 9, 2)
        p.iconst(10, cost)
        p.iop(9, 10, "+", 9)
        p.seti(5, 9)
    if struck is not None:
        p.comment("v0.49: a sample voice left out a second time in this note stops until its next")
        p.ld(9, t_word)
        p.iconst(10, 1)
        p.e("R10 = LSHIFT R10 BY R9;")
        if p.run:
            p.setR(10, 1 << (p.r[9] & 31))
        p.ld(8, struck)
        p.iop(11, 8, "AND", 10)
        p.ifz(11, "NE", stop, lambda: (p.iop(8, 8, "OR", 10), p.st(struck, 8)))
        p.ld(9, t_word)                        # I5 again: the slot's cost word
        p.lsh(9, 9, 2)
        p.iconst(10, cost)
        p.iop(9, 10, "+", 9)
        p.seti(5, 9)
    p.ldi(9, 0, 5)                             # I5: the slot's cost word, still
    p.lsh(10, 9, -2)
    p.e("R9 = R9 - R10;")
    p.sti(0, 5, 9)
    p.ld(8, SKIPS)
    p.iconst(9, 1)
    p.iop(8, 8, "+", 9)
    p.st(SKIPS, 8)
    p.ld(9, t_word)                            # v0.30: and which slot, for the page's CPU flag
    p.iconst(10, 1)
    p.e("R10 = LSHIFT R10 BY R9;")
    if p.run:
        p.setR(10, 1 << (p.r[9] & 31))
    p.ld(8, SKIPMASK)
    p.iop(8, 8, "OR", 10)
    p.st(SKIPMASK, 8)
    p.place(quiet)
    p.ld(9, t_word)
    p.lsh(9, 9, 2)
    p.iconst(10, buffers)
    p.iop(9, 10, "+", 9)
    p.seti(5, 9)
    p.ldi(9, 0, 5)
    # I4, not I5: I5 is the DT2 decimator's, used only pre-modified (its L5 may be a
    # circular length on the unit, which a post-modify would wrap into stock memory)
    p.seti(4, 9, "the slot's buffer")
    p.iconst(8, 0)
    p.loop(COUNT, 8, lambda: [p.stpost(4, 8) for _ in range(4)])
    p.place(done)

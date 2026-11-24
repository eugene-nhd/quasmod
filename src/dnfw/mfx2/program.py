"""The Monomachine effects' loop, on each voice's stereo lanes (v0.638; v0.636 docs/v0636-mnm-fx-port.md 2).

v0.638 (the owner's unit, v0.637a..c: every effect dry on the outputs; with Overbridge's USB connected no
sound, back once it was unplugged; "it sounds like a sample rate mismatch"): v0.636..v0.637d ran the
effects on TRACK_BUF (0x259F68) at sw 0x1C2557. That buffer is not on the way to the outputs: the
per-block function (sw 0x1c2712) calls the voices (0x1c8ef1, whose last loop, sw 0x1c9ae7, scatters
each voice's mono block with its pan and level gains into its two LANES), then the mixer (0x1c1738,
which reads the lanes into the main bus and the sends), then the effects and the main mix (0x1c1f1e,
0x268438), and only then 0x1c244d, which sums the voices' blocks into TRACK_BUF for Overbridge's
per-track streams and the sends' next block. So the effects were never heard on the outputs, and they
rewrote the stream Overbridge was sending.

Now: entered by the JUMP at sw 0x1C304F (SITE; stock `R4 = PASS R1, R8 = DM(-31, I6);`), in 0x1c2712
between its call of the voices and its call of the mixer: every voice's lanes are written and nothing
has read them. Voice v's lanes: LANES + 256 v, L 32 floats then R 32 (the scatter's table at 0x258EE8
holds exactly these 32 addresses). For each voice whose frame filter type is one of ours, the effect
runs in place on its two lanes, in stereo, two MnM blocks (16 samples each) a DN2 block; the mixer then
takes them to the main bus and the sends as any voice. The registers the code uses are saved and
restored; the tail re-does the stock instruction the JUMP replaced and goes back to SITE + 3.

State a voice: 256 bytes at STATE + 256 v (word 0 the effect it holds, 0 none). A voice whose state is
not its effect's has its lines cleared first, SLICE words a block, one voice at a time, dry meanwhile.
"""
from __future__ import annotations

from ..perc import guard as G
from ..perc import program as PP
from ..perc.dsl import Prog
from . import chorus as CH, flanger as FL, mnmchain as MC, phaser as PH, reverb as RV

SITE, SITE_STOCK = 0x1C304F, "R4 = PASS R1, R8 = DM(-31, I6);"   # v0.638 (was 0x1C2557, on TRACK_BUF)
RETURN = SITE + 3
LANES = 0x257EE8                        # v0.638: voice v's L lane at + 256 v, its R lane at + 256 v + 128
# a voice's +-1 reaches its lanes x 0.1096 at the track's stock level and centre pan (the scatter's
# gains, read in the runner); the effects work in the Monomachine's own scale through it
LANE_LEVEL = 0.1096
FILTER_WORD = 180
CHORUS, FLANGER, PHASER, RINGMOD, REVERB = 6, 7, 8, 9, 10
MFILT, MDLY = MC.MFILT, MC.MDLY           # v0.637: the Monomachine's FILT and delay (dnfw.mfx2.mnmchain)
MCHN = MC.MCHN                            # v0.638: FILT then the delay, one voice
OURS = (CHORUS, FLANGER, PHASER, REVERB, MFILT, MDLY, MCHN)
LAST = MCHN
# MCHN's delay knobs, page 2 (the frame's words for the voice, value = word >> 8; dnfw.mfx.pages):
# A the envelope's delay (record 44, 0..127) DTIM; D key tracking (51, 0..100) DFB; G BW.RT (60, OFF/ON)
# PING: OFF sends the voice in with its stereo image kept, ON crosses left and right (ping-pong); both
# send it whole. DBAS 0 and DWID 127: the loop's filters open
CHAIN_DTIM, CHAIN_DFB, CHAIN_PING = 308, 326, 324
R_CELLS = (0x1F0, 0x1F4, 0x1F8, 0x1FC, 0x1CC, 0x1D0, 0x1C8, 0x204)     # A..H (dnfw.mfx.program)
R_TRIG = 0x200
STATE_STRIDE = 256
BUF_STRIDE = 0x20000
SLICE = 1024                            # v0.637a: a started effect's DDR room cleared 1,024 words a block (was 4,096:
                                        # some 40,000 cycles of DDR writes in the block the effect was picked in)
SAVED = [f"R{k}" for k in range(16)] + ["I0", "I1", "I2", "I3", "I4", "M6", "I12", "M14",
                                        "L0", "L1", "L2", "L3", "L4"]
# v0.637c (the owner's unit, Overbridge on: a beep whenever an effect ran): the effects' subroutines
# return through I12 (`JUMP (M14, I12)`, dnfw.perc.dsl.call) and the entry never saved it: PERC's does
# (perc.asm, DM(0x2dde58) = I12), mfx2's did not, so every effect that ran handed stock back a wrong
# I12. And M14 is the C ABI's 1 at PERC's C call, but this entry is inside stock's own mix code: set
# here, restored at the exit
# v0.637a: ASTAT (and MODE1) go through the status stack (PUSH STS / POP STS), not through memory: the
# assembler encodes `DM(a) = ASTAT` as MMASK's code (0x73; ASTATx is 0x76, MODE1 0x72; digikit's and
# selache's own disassembler agree), so v0.636/v0.637 saved MMASK twice and never gave stock its ASTAT back
# the lines' words to clear, by effect (+ guard words)
CLEAR = {CHORUS: 2 * (CH.N + 4), FLANGER: 2 * (FL.N + 8), PHASER: 0, MFILT: 0, MDLY: 2 * (MC.N + 1),
         MCHN: 2 * (MC.N + 1)}


TABLES_BEFORE_MC = 128 + 64 * 11 + 128      # CHORUS's LP (128), REVERB's (DAMP 320, DEC 384, LP 128)


class Layout:
    def __init__(self, state: int, scratch: int, bufs: int, tables: int, rate: float = 48000.0,
                 mc_tables: int | None = None, level: float = LANE_LEVEL):
        self.state, self.scratch, self.bufs, self.tables = state, scratch, bufs, tables
        self.save = scratch                                     # SAVED, then the loop's words
        self.W = {n: scratch + 4 * (len(SAVED) + i) for i, n in enumerate(["t", "kind", "clr", "buf", "room"])}
        self.mode1 = scratch + 4 * (len(SAVED) + 6)             # v0.637a: stock's MODE1 at the entry
        fx = scratch + 4 * (len(SAVED) + 8)
        self.lpk = tables                                       # CHORUS's LP table (128)
        self.level = level                                      # v0.638: the lanes' scale
        self.ch = CH.Layout(fx, self.lpk, rate, level=level)
        self.fl = FL.Layout(fx, rate, level=level)
        self.ph = PH.Layout(fx, rate, level=level)
        self.rv = RV.Layout(fx, tables + 4 * 128, 0, rate, level=level)      # bufs per voice: set at run time
        self.mc = MC.Layout(fx, mc_tables if mc_tables is not None else tables + 4 * TABLES_BEFORE_MC,  # v0.637
                            level=level)
        self.rate = rate
        CLEAR[REVERB] = (self.rv.end - 0) // 4


def save(p: Prog, L: Layout) -> None:
    for k, r in enumerate(SAVED):
        p.e(f"DM({L.save + 4 * k:#x}) = {r};")


def restore(p: Prog, L: Layout) -> None:
    for k, r in enumerate(SAVED):
        p.e(f"{r} = DM({L.save + 4 * k:#x});")


def params(p: Prog, C: dict) -> None:
    """P0..P7 = the record's cells (I4) x 128, held to 0..127 (P7, INP, 64)"""
    for k, off in enumerate(R_CELLS[:7]):
        p.ldi(0, off // 4, 4)
        p.fconst(1, 128.0)
        p.fop(0, 0, "*", 1)
        p.fconst(1, 0.0)
        p.fop(0, 0, "MAX", 1)
        p.fconst(1, 127.0)
        p.fop(0, 0, "MIN", 1)
        p.st(C[f"P{k}"], 0)
    p.fconst(0, 64.0)
    p.st(C["P7"], 0)


PEND, CPOS = 63, 62                     # state words: the effect being cleared for, the words done

# v0.637, the effects' deadline (owner: "When overruns happen, it plays an extremely loud, painful
# click. This needs to never happen"; "eliminate all parts of the machine that may cause overruns").
# A frame whose work runs past its length stops the audio with a full-scale click. Our voices have
# had a guard since v0.27 (dnfw.perc.guard); these effects run later, after the voices are summed,
# in the stock's own tail, and had none: sixteen REVERB tracks alone cost about a third of a frame.
# Now, before each effect track: if the frame's time so far (EMUCLK - MARK0) and the track's expected
# cost would pass DL, the track is left dry this block (its buffer as summed, its effect's state and
# lines kept as they were) and counted. DL = P - P/8 - POST: POST the stock's work after ours, from
# the end of our effects to the end of the frame's busy stretch (idle_load's AFTER), measured each
# frame, held at its peak and eased by 1/4096 a frame, at least P/8; DL at least P/4. P the frame's
# length the voices' guard measured (666,667 until it has). Emit only: the runner's clock does not
# move, so there every effect runs (the model's); its mfx2 step feeds the clock to make one skip.
EST = {CHORUS: 24_000, FLANGER: 22_000, PHASER: 22_000, REVERB: 48_000, MFILT: 12_000, MDLY: 16_000,
       MCHN: 28_000}                                          # cycles a voice, x ~2 the instructions
P_DEFAULT = 666_667
# v0.637d (the owner's unit: with Overbridge's USB connected an effect left no sound, back once the USB
# was unplugged): v0.637b/c cleared CBUFEN, BDCST1/9 and BR0/8 for the effects' whole run. An interrupt
# that lands in it (Overbridge's USB and TDM ones, only live with the USB connected) runs in the mode it
# finds, and stock's start-up has CBUFEN on for code that keeps circular buffers: their pointers stopped
# wrapping. Now only PEYEN is cleared (stock has it off here already: BIT CLR at 0x1c2506, SET at
# 0x1c255f after the hook); circular buffering stays on, and the effects' own DAGs (I0..I4) get L = 0
MODE1_OFF = 0x200000                                                  # PEYEN


def deadline(p: Prog) -> None:
    """At the entry: ENTRY = EMUCLK, and DL = 3/16 of the frame (PERIOD, or P_DEFAULT when PERIOD is
    0 or out of reason). v0.637, the owner's unit (2026-11-24: every effect silent): the first build
    counted the effects' time from MARK0 and left a track dry once MARK0 + its cost passed a deadline
    near the frame's end. On the instrument the effects run where MARK0 is a frame old, so every
    track was always late, and the emulator (whose clock stands still) never showed it. Now the
    effects' own time is what is limited: they may take 3/16 of a frame between them, wherever in
    the frame they run (the voices' guard sees the rest: their TAIL includes the effects).
    Clobbers R8, R10, R11, R13."""
    if p.run:
        return
    p.comment("v0.637: the effects' budget (dnfw.mfx2.program.deadline)")
    gotp, bad, low = (p.label(x) for x in ("pgot", "pbad", "plow"))
    p.e("R11 = EMUCLK;")
    p.st(G.MFX_ENTRY, 11)
    p.ld(13, G.PERIOD)
    p.iconst(10, P_DEFAULT // 8)
    p.e("COMP(R13, R10);", "a period under P_DEFAULT / 8 is not one")
    p.jump("LT", bad)
    p.iconst(10, 4 * P_DEFAULT)
    p.e("COMP(R13, R10);", "nor one past 4 P_DEFAULT")
    p.jump("LE", gotp)
    p.place(bad)
    p.iconst(13, P_DEFAULT)
    p.place(gotp)
    p.lsh(10, 13, -3)
    p.lsh(11, 13, -4)
    p.e("R10 = R10 + R11;", "3/16 of the frame (the stock's silent frame alone is 62 % of it)")
    p.st(G.MFX_DL, 10)


def in_time(p: Prog, kind: int, then) -> None:
    """then() if the effects' time so far and KIND's expected cost fit under DL; else the track stays dry
    and is counted. Clobbers R8, R10, R11 (R9, the track, kept)."""
    if p.run:
        then()
        return
    late, done = p.label("late"), p.label("intime")
    p.e("R8 = EMUCLK;")
    p.ld(10, G.MFX_ENTRY)
    p.e("R8 = R8 - R10;", "the effects' time so far this frame")
    p.iconst(10, EST[kind])
    p.iop(8, 8, "+", 10)
    p.ld(10, G.MFX_DL)
    p.e("COMP(R8, R10);")
    p.jump("GT", late)
    then()
    p.jump("", done)
    p.place(late)
    p.ld(10, G.MFX_SKIPS)
    p.iconst(11, 1)
    p.iop(10, 10, "+", 11)
    p.st(G.MFX_SKIPS, 10)
    p.place(done)


def finish(p: Prog) -> None:
    """At the exit: our effects' end, from MARK, for the next frame's POST. Clobbers R10, R11."""
    if p.run:
        return
    p.e("R10 = EMUCLK;")
    p.ld(11, G.MARK)
    p.e("R10 = R10 - R11;")
    p.st(G.MFX_REL, 10)


def _init(p: Prog, L: Layout, kind: int) -> None:
    """a started track's state: zeros, then the effect's own start values (I2 the state)"""
    p.e("R8 = I2;")
    if p.run:
        p.r[8] = p.i[2]
    p.iconst(12, 4)
    p.iop(8, 8, "+", 12)
    p.seti(1, 8)
    p.iconst(0, 0)
    p.loop_r(10, 61, lambda: p.stpost(1, 0), one=12)
    if kind in (CHORUS, FLANGER, PHASER):
        S = {CHORUS: CH.S, FLANGER: FL.S, PHASER: PH.S}[kind]
        p.fconst(0, -1.0)
        p.sti(S["c"], 2, 0)
        p.sti(S["x1"], 2, 0)
    C = L.ch.C
    r = L.rate / CH.MNM_RATE
    if kind == CHORUS:
        p.ld(0, C["P0"])
        p.fconst(1, -7.75 * r)
        p.fop(0, 0, "*", 1)
        p.sti(CH.S["base"], 2, 0)
    elif kind == FLANGER:
        a, b = FL.base_target(r)
        p.ld(0, C["P0"])
        p.fconst(1, a)
        p.fop(0, 0, "*", 1)
        p.fconst(1, b)
        p.fop(0, 0, "+", 1)
        p.sti(FL.S["base"], 2, 0)
    elif kind == REVERB:
        for i in range(RV.NL):
            p.iconst(0, L.rv.l_wp[i])
            p.sti(RV.S[f"l{i}w"], 2, 0)
    p.iconst(0, kind)
    p.sti(0, 2, 0)


def _run(p: Prog, L: Layout, kind: int) -> None:
    """two MnM blocks on the track's buffer (I0 its L half); C lines/room from R13 (the track's room)"""
    if kind in (MFILT, MDLY, MCHN):
        _run_mc(p, L, kind)
        return
    mod, lay = {CHORUS: (CH, L.ch), FLANGER: (FL, L.fl), PHASER: (PH, L.ph), REVERB: (RV, L.rv)}[kind]
    C = lay.C
    if kind in (CHORUS, FLANGER):
        n = CH.N + 4 if kind == CHORUS else FL.N + 8
        p.st(C["lineL"], 13)
        p.iconst(12, 4 * n)
        p.iop(12, 13, "+", 12)
        p.st(C["lineR"], 12)
    elif kind == REVERB:
        p.st(C["room"], 13)
    p.ld(8, L.W["buf"])
    p.seti(0, 8)
    p.call(f"blk{kind}", lambda: mod.block(p, lay))
    p.ld(8, L.W["buf"])
    p.iconst(12, 64)
    p.iop(8, 8, "+", 12)
    p.seti(0, 8)
    p.call(f"blk{kind}", lambda: mod.block(p, lay))


def _run_mc(p: Prog, L: Layout, kind: int) -> None:
    """v0.637: MNM FILT / MNM DLY, two 16-sample calls on the track's buffer; R13 the track's room, R9 the
    track. FILT: H (WOFS, cell 0x204) is its eighth knob; each of the track's notes restarts its envelope.
    DLY: the loops in the room, the frame's tempo word."""
    C = L.mc.C
    # v0.637: the tables' last word first: not MAGIC, the track stays dry (no table read at all)
    p.iconst(12, L.mc.magic)
    p.seti(1, 12)
    p.ldi(0, 0, 1)
    p.iconst(1, MC.MAGIC_BITS)
    p.if_(0, "EQ", 1, lambda: _run_mc_body(p, L, kind), kind="i")


def _chain_knobs(p: Prog, L: Layout) -> None:
    """v0.638, MCHN: its delay's knobs from page 2 into C D0..D4 (floats 0..127, as dly_prepare reads
    P0..P4): DTIM the envelope's delay, DSND 0 (PING OFF: the image kept, all sent) or 127 (ON:
    ping-pong, all sent), DFB key tracking, DBAS 0, DWID 127. R9 the voice. Clobbers R0, R1, R10,
    R11, R12, I1"""
    C = L.mc.C
    p.lsh(10, 9, 7)
    p.lsh(11, 9, 4)
    p.iop(10, 10, "+", 11)
    p.lsh(11, 9, 1)
    p.iop(10, 10, "+", 11, "146 v: the voice's words in the frame")
    for word, cell in ((CHAIN_DTIM, "D0"), (CHAIN_DFB, "D2"), (CHAIN_PING, "D1")):
        PP.half(p, 0, word, 10)
        p.lsh(0, 0, -8)
        p.iconst(12, 127)
        p.iop(0, 0, "MIN", 12)
        if cell == "D1":
            p.ifz(0, "NE", lambda: p.iconst(0, 127))      # ON: DSND 127 (ping-pong); OFF: 0 (image kept)
        p.iconst(12, 0)
        p.float_(0, 0, 12)
        p.st(C[cell], 0)
    p.fconst(0, 0.0)
    p.st(C["D3"], 0)
    p.fconst(0, 127.0)
    p.st(C["D4"], 0)


def _run_mc_body(p: Prog, L: Layout, kind: int) -> None:
    C = L.mc.C
    filt, dly = kind in (MFILT, MCHN), kind in (MDLY, MCHN)
    if filt:
        p.ldi(0, R_CELLS[7] // 4, 4, "H: WOFS")
        p.fconst(1, 128.0)
        p.fop(0, 0, "*", 1)
        p.fconst(1, 0.0)
        p.fop(0, 0, "MAX", 1)
        p.fconst(1, 127.0)
        p.fop(0, 0, "MIN", 1)
        p.st(C["P7"], 0)
        p.ld(0, PP.TRIG_WORD)
        p.lsh(0, 0, -16)
        p.iconst(1, 1)
        p.e("R1 = LSHIFT R1 BY R9;")
        if p.run:
            p.setR(1, 1 << (p.r[9] & 31))
        p.iop(8, 0, "AND", 1)
        p.st(C["cnt"], 8, "the note's bit: the envelope restarts")
    if dly:
        p.st(C["bufL"], 13)
        p.iconst(12, 4 * (MC.N + 1))
        p.iop(12, 13, "+", 12)
        p.st(C["bufR"], 12)
        p.iconst(10, 0)
        PP.half(p, 0, 216, 10)                   # the frame's tempo word (BPM x 120)
        p.st(C["tempo"], 0)
    if kind == MCHN:
        _chain_knobs(p, L)
    for half in (0, 1):
        def at_half():
            p.ld(8, L.W["buf"])
            if half:
                p.iconst(12, 64)
                p.iop(8, 8, "+", 12)
            p.seti(0, 8)
        at_half()
        if filt:
            if half:
                p.iconst(8, 0)                   # (the note restarts it once a block)
            else:
                p.ld(8, C["cnt"])
            p.call("mcfp", lambda: MC.filt_prepare(p, L.mc, 8))
            at_half()
            p.call("mcfb", lambda: MC.filt_block(p, L.mc))
        if dly:
            if kind == MCHN:
                at_half()
            p.iconst(12, C[MC.CHAIN_DLY_CELLS[0] if kind == MCHN else MC.DLY_CELLS[0]])
            p.seti(4, 12, "the delay's five knobs (dly_prepare)")
            p.call("mcdp", lambda: MC.dly_prepare(p, L.mc))
            p.call("mcdb", lambda: MC.dly_block(p, L.mc))


def track(p: Prog, L: Layout) -> None:
    """track R9 (15..0)"""
    W = L.W
    p.lsh(12, 9, 8)
    p.iconst(11, L.state)
    p.iop(12, 11, "+", 12)
    p.seti(2, 12, "this track's state")
    p.iop(10, 9, "+", 9)
    PP.half(p, 8, FILTER_WORD, 10)
    p.st(W["kind"], 8)
    p.lsh(12, 9, 8)
    p.iconst(11, LANES)
    p.iop(12, 11, "+", 12)
    p.st(W["buf"], 12, "the voice's two lanes (v0.638)")
    p.lsh(12, 9, 17)
    p.iconst(11, L.bufs)
    p.iop(13, 11, "+", 12)
    p.st(W["room"], 13, "the track's room in DDR")

    def record():
        p.lsh(12, 9, 9)
        p.lsh(13, 9, 5)
        p.iop(12, 12, "+", 13)
        p.lsh(13, 9, 4)
        p.iop(12, 12, "+", 13)
        p.lsh(13, 9, 2)
        p.iop(12, 12, "+", 13)
        p.iconst(11, PP.RECORDS)
        p.iop(12, 11, "+", 12)
        p.seti(4, 12, "the track's record: 0x2554b8 + 0x234 t")

    def ours(kind):
        p.ldi(0, 0, 2)
        p.iconst(12, kind)

        def started():
            if kind in (CHORUS, FLANGER, PHASER):
                S = {CHORUS: CH.S, FLANGER: FL.S, PHASER: PH.S}[kind]
                p.ld(0, PP.TRIG_WORD)
                p.lsh(0, 0, -16)
                p.iconst(1, 1)
                p.e("R1 = LSHIFT R1 BY R9;")
                if p.run:
                    p.setR(1, 1 << (p.r[9] & 31))
                p.iop(0, 0, "AND", 1)
                p.ldi(1, R_TRIG // 4, 4, "TRIG")
                p.ifz(1, "NE", lambda: p.ifz(0, "NE", lambda: (
                    p.fconst(0, -1.0), p.sti(S["c"], 2, 0), p.sti(S["x1"], 2, 0), p.fconst(0, 0.0),
                    p.sti(S["s"], 2, 0))))
            p.ld(13, W["room"])
            in_time(p, kind, lambda: (p.ld(13, W["room"]), _run(p, L, kind)))

        def start():
            n = CLEAR[kind]
            if n == 0:
                _init(p, L, kind)
                return
            p.ldi(0, PEND, 2)
            p.iconst(12, kind)
            p.if_(0, "NE", 12, lambda: (p.sti(PEND, 2, 12), p.iconst(0, 0), p.sti(CPOS, 2, 0)), kind="i")
            p.ld(0, W["clr"])

            def slice_():
                p.iconst(0, 1)
                p.st(W["clr"], 0, "one track's slice a block")
                p.ldi(1, CPOS, 2)
                p.iconst(12, n)
                p.iop(2, 12, "-", 1)
                p.iconst(12, SLICE)
                p.iop(2, 2, "MIN", 12)
                p.lsh(13, 1, 2)
                p.ld(12, W["room"])
                p.iop(13, 12, "+", 13)
                p.seti(1, 13)
                p.ldi(3, CPOS, 2)
                p.ipass(8, 3)
                p.iop(8, 8, "+", 2)
                p.sti(CPOS, 2, 8)
                p.iconst(0, 0)
                p.loop_r(2, None, lambda: p.stpost(1, 0))
                p.ldi(1, CPOS, 2)
                p.iconst(12, n)
                p.if_(1, "GE", 12, lambda: _init(p, L, kind), kind="i")
            p.ifz(0, "EQ", slice_)
        p.if_(0, "EQ", 12, started, start, kind="i")

    def idle():
        p.iconst(0, 0)
        p.sti(0, 2, 0)

    def dispatch(i):
        if i == len(OURS):
            idle()
            return
        if i == 0:
            p.ld(8, W["kind"])
            p.iconst(12, CHORUS)
            p.iconst(13, LAST)

            def maybe():
                record()
                params(p, L.ch.C)
            p.if_(8, "GE", 12, lambda: p.if_(8, "LE", 13, maybe, kind="i"), kind="i")
        p.ld(8, W["kind"])
        p.iconst(12, OURS[i])
        p.if_(8, "EQ", 12, lambda: ours(OURS[i]), lambda: dispatch(i + 1), kind="i")
    dispatch(0)


def frame(p: Prog, L: Layout) -> None:
    p.iconst(0, 0)
    p.st(L.W["clr"], 0)

    def body():
        p.ld(9, L.W["t"])
        p.iconst(12, 1)
        p.iop(9, 9, "-", 12, "t")
        track(p, L)
    p.loop(L.W["t"], 16, body)


def program(L: Layout) -> str:
    p = Prog("emit", prefix="m2")
    p.raw("// mfx2.asm -- the Monomachine effects, post-sum (docs/v0636-mnm-fx-port.md). GENERATED by")
    p.raw("// dnfw.mfx2.program; do not edit.")
    p.raw(".SECTION/PM seg_pmco;")
    p.place("wr_m2_entry")
    # v0.637a (the owner's unit: a high, repeating beep once an effect ran): this entry is in the middle
    # of stock's mix code, not at a C call, so the core's modes are stock's there: SIMD (PEYEN), which
    # stock toggles, the broadcast loads (BDCST1/BDCST9, which write the S registers stock's SIMD code
    # keeps), circular buffering (CBUFEN, on since start-up) and bit reversal. The runner enters with
    # MODE1 = 0 and could not show it. Stock's ASTAT and MODE1 go on the status stack first; ours run
    # with those modes off; POP STS gives stock both back after our registers are restored
    p.e("PUSH STS;", "stock's ASTATx, ASTATy, MODE1")
    p.e(f"BIT CLR MODE1 {MODE1_OFF:#x};", "PEYEN off (stock's own state at this point)")
    p.e("NOP;", "a MODE1 change takes effect a cycle later")
    save(p, L)
    p.e("M6 = 1;")
    p.e("M14 = 1;", "the subroutines' return stride (dnfw.perc.dsl.call); stock's back at the exit")
    for k in range(5):
        p.e(f"L{k} = 0;", "no circular wrap on our I0..I4 (CBUFEN stays as stock has it)" if k == 0 else "")
    deadline(p)
    frame(p, L)
    finish(p)
    restore(p, L)
    p.e("POP STS;", "stock's ASTAT and MODE1 back")
    p.e("NOP;", "its MODE1 in force before stock's own instruction")
    p.e(SITE_STOCK, "the instruction the JUMP replaced")
    p.jump_abs("", RETURN, "back")
    p.emit_subs()
    return p.text()


def run_frame(L: Layout, mem) -> Prog:
    p = Prog("run", mem=mem, prefix="m2")
    frame(p, L)
    return p

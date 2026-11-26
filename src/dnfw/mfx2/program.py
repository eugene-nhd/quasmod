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
from ..perc.dsl import Prog, s32
from . import chorus as CH, flanger as FL, mnmchain as MC, phaser as PH, reverb as RV

SITE, SITE_STOCK = 0x1C304F, "R4 = PASS R1, R8 = DM(-31, I6);"   # v0.638 (was 0x1C2557, on TRACK_BUF)
RETURN = SITE + 3
# v0.642 (owner, 2026-11-25: "If a track that's been routed is wet, I want those wet effects to carry over"):
# a routed source's lanes are no longer zeroed in our pass; it is marked (X zmask) and zeroed by
# zero_program at the entry of stock's per-track routing (0x1c1f1e: the lanes into the tracks' main
# buffers, called only from 0x1c305d), after stock's FX sends (0x1c1738, called at 0x1c3054) have read it:
# so it still feeds the delay, reverb and chorus at its own send levels, and is heard otherwise only
# through its targets. The JUMP replaces the routing's first instruction, which zero_program then runs
ZERO_SITE, ZERO_SITE_STOCK = 0x1C1F1E, "MODIFY(I7, -16) (NW);"     # stock `I7 = modify(I7, -16)` (NW)
ZERO_RETURN = ZERO_SITE + 3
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
# v0.640 (owner, 2026-11-24: "just because Unison is set to 16 means that the Monomachine effects should
# not have 16 instances of it running. Absolutely not. It should just be one"): one instance a TRACK. The
# track's voices are summed onto one voice's lanes, its CARRIER, and the effect runs there once; the mixer
# then takes that voice as any other (its track's sends, its track's per-track sum for Overbridge).
ROUTE16 = 0x257898                       # s16 a voice: the track it plays (frame 0xa5a + 2v)
FLAG_A = 0x2578B8                        # u8 a voice: its block fades out (0x1c1f1e's track sums, 0x1c244d's)
FLAG_S = 0x2578C8                        # u8 a voice: its send gains dip to 0 (the mixer, 0x1c1738)
VOICE_BLOCKS = 0x257EA8                  # a voice's mono block (pointers: TRACK_BUFFERS, DDR)
GAIN_L, GAIN_R, GAIN_STRIDE = 0x254DB4, 0x254F74, 0x38   # the scatter's lane gains, a voice (pan, level)
FADE_A = 0.45565804839134216 / 14.125399589538574          # 0x1c1f1e: 14.1254 - 0.45566 n, a flagged voice
FADE_B = 0.3750516176223755 / 11.62660026550293            # 0x1c244d: 11.6266 - 0.37505 n, its mono block
HEAD = 4.0                               # CHORUS..REVERB work at 4 x the lanes' scale: 12 dB over the MnM's
# v0.640 (owner: the CPU "should not" sit over 80 %; "without sacrificing DSP quality"): a track's effect
# rests while it has nothing to do: its input silent (every lane word zero), no note, and its own output
# under QUIET_EXP (2^-23 of full scale, -138 dB under the lanes' 0.1 a voice) for QUIET_BLOCKS blocks in a
# row, longer than any effect's line (MNM DLY's, the longest, is 17,408 words: 544 blocks), so nothing
# it holds can still come out. It then costs a scan of its input a block, and the next sound (or note)
# wakes it with its state as it was
QUIET_EXP = 0x68
QUIET_BLOCKS = 1024
NONE = 16                                # no voice, no track
# v0.640, ROUTE AUDIO TO (owner: "track 1's audio is routed to track 2 ... assignable in any way"; 2026-11-25:
# "one track can only realistically be routed to 5 other instruments"): the ColdFire's route record in the
# pool's directory page (csrc/waverider/route.c, sent by the sample link): magic | generation, 16 target
# masks (16 bits a track, two to a word, the even track's low), 16 order bytes (sources before their
# targets, four to a word, little-endian), v0.642 the hard stops' count, the sum of the fourteen
ROUTE_OFFSET = 0xF40
ROUTE_MAGIC = 0x5254                     # word 0's top half ("RT")
ROUTE_WORDS = 15                         # v0.642: 14 until then (no stop word)
ROUTE_MASKS, ROUTE_ORDER = 1, 9          # the words the masks and the order start at
ROUTE_STOP = 13                          # v0.642: STOP twice (route.c rt_stop_key): a new count forgets every effect
MAX_OUT = 5                              # targets a track at most (more in a record: the lowest five)
from ..mfx import fxmachine as _fxm      # noqa: E402  v0.640: the FX machine: silent of its own
FX_TYPE = _fxm.FX_TYPE
# MCHN's delay knobs, page 2 (the frame's words for the voice, value = word >> 8; dnfw.mfx.pages):
# A the envelope's delay (record 44, 0..127) DTIM; D key tracking (51, 0..100) DFB; G BW.RT (60, OFF/ON)
# PING: OFF sends the voice in with its stereo image kept, ON crosses left and right (ping-pong); both
# send it whole. DBAS 0 and DWID 127: the loop's filters open
CHAIN_DTIM, CHAIN_DFB, CHAIN_PING = 308, 326, 324
R_CELLS = (0x1F0, 0x1F4, 0x1F8, 0x1FC, 0x1CC, 0x1D0, 0x1C8, 0x204)     # A..H (dnfw.mfx.program)
R_TRIG = 0x200
STATE_STRIDE = 256
BUF_STRIDE = 0x40000                    # v0.642: 256 KB a track (0x20000 until v0.641): the MnM delay's two lines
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


A_NAMES = ("CAR", "ON", "OWN", "NEW", "TGT", "POS", "G0L", "G0R")       # 16 words each
X_NAMES = ("cnt", "trig16", "effm", "inm", "outm", "trgm", "rv", "i", "v", "t", "c", "u", "pv", "k", "nblown",
           "g1l", "g1r", "dgl", "dgr", "seen", "full", "nrt", "nfx", "ngather",
           *(f"w{k}" for k in range(ROUTE_WORDS)), "uc", "ready", "fxm", "isfx", "tm", "tcnt", "j",
           "qin", "nskip", *(f"q{t}" for t in range(16)),
           "zmask", "zk", "zv",                     # v0.642: the voices zero_program zeroes, its loop's words
           "stopseen", "nstop",                     # v0.642: the hard stops' count last seen, the stops done
           *(f"vt{v}" for v in range(16)))          # v0.642: each voice's track at its last note, + 1 (0: none)


class Layout:
    def __init__(self, state: int, scratch: int, bufs: int, tables: int, rate: float = 48000.0,
                 mc_tables: int | None = None, level: float = LANE_LEVEL, trk: int | None = None,
                 misc: int | None = None, routes: int | None = None, ready: int | None = None):
        self.state, self.scratch, self.bufs, self.tables = state, scratch, bufs, tables
        self.save = scratch                                     # SAVED, then the loop's words
        self.W = {n: scratch + 4 * (len(SAVED) + i) for i, n in enumerate(["t", "kind", "clr", "buf", "room", "trig"])}
        self.mode1 = scratch + 4 * (len(SAVED) + 6)             # v0.637a: stock's MODE1 at the entry
        fx = scratch + 4 * (len(SAVED) + 8)
        self.lpk = tables                                       # CHORUS's LP table (128)
        self.level = level                                      # v0.638: the lanes' scale
        lv = level * HEAD                                       # v0.640: the four ported effects' headroom
        self.ch = CH.Layout(fx, self.lpk, rate, level=lv)
        self.fl = FL.Layout(fx, rate, level=lv)
        self.ph = PH.Layout(fx, rate, level=lv)
        self.rv = RV.Layout(fx, tables + 4 * 128, 0, rate, level=lv)         # bufs per track: set at run time
        self.mc = MC.Layout(fx, mc_tables if mc_tables is not None else tables + 4 * TABLES_BEFORE_MC,  # v0.637
                            level=level)
        self.rate = rate
        CLEAR[REVERB] = (self.rv.end - 0) // 4
        # v0.640: the tracks' words (L1): the carrier a track, a voice's last note, the voices a track, the
        # newest voice a track, the route a track, the order's positions, the route's last gains
        self.trk = trk if trk is not None else state + 16 * STATE_STRIDE
        self.A = {n: self.trk + 0x40 * i for i, n in enumerate(A_NAMES)}
        self.misc = misc if misc is not None else self.trk + 0x40 * len(A_NAMES)
        self.X = {n: self.misc + 4 * i for i, n in enumerate(X_NAMES)}
        self.routes = routes if routes is not None else self.misc + 4 * len(X_NAMES)
        self.ready = ready                     # v0.640: the table chunk's READY word (None: the tables are in place)
        self.fx = fx
        _check_regions(self)


def regions(L: "Layout") -> dict:
    """{name: (first byte, end)} of the program's L1 words: the saved registers and the loop's words, the
    effects' shared scratch (to the furthest word any effect touches, REVERB's output array included), the
    tracks' state, the tracks' words, the per-block words"""
    fx_end = max(max(lay.C.values()) + 4 for lay in (L.ch, L.fl, L.ph, L.rv, L.mc))
    fx_end = max(fx_end, L.rv.C["arr"] + 4 * RV.ARR_WORDS)
    return {"saved and loop words": (L.scratch, L.fx), "effects' scratch": (L.fx, fx_end),
            "tracks' state": (L.state, L.state + 16 * STATE_STRIDE), "tracks' words": (L.trk, L.trk + 0x40 * len(A_NAMES)),
            "per-block words": (L.misc, L.misc + 4 * len(X_NAMES))}


def _check_regions(L: "Layout") -> None:
    """v0.640: no two of the program's regions share a word (the per-block words once sat under REVERB's
    output array, and every REVERB block zeroed the track loop's counter)"""
    r = sorted(regions(L).items(), key=lambda kv: kv[1][0])
    for (a, (_a0, a1)), (b, (b0, _b1)) in zip(r, r[1:]):
        if b0 < a1:
            raise ValueError(f"dnfw.mfx2.program: {a} (to {a1:#x}) overlaps {b} (from {b0:#x})")


def save(p: Prog, L: Layout) -> None:
    for k, r in enumerate(SAVED):
        p.e(f"DM({L.save + 4 * k:#x}) = {r};")


def restore(p: Prog, L: Layout) -> None:
    for k, r in enumerate(SAVED):
        p.e(f"{r} = DM({L.save + 4 * k:#x});")


def params(p: Prog, C: dict) -> None:
    """P0..P7 = the record's cells (I4) x 128, held to 0..127. v0.640: P7 is H's (the owner: "The chorus
    doesn't have an input volume knob, so it's really quiet"): INP on CHORUS, FLANGER, PHASER and REVERB,
    the Monomachine's own input gain (INP^2 x 4: 64 is x1, 127 about x4), WOFS on MNM FILT; it was 64"""
    for k, off in enumerate(R_CELLS):
        p.ldi(0, off // 4, 4)
        p.fconst(1, 128.0)
        p.fop(0, 0, "*", 1)
        p.fconst(1, 0.0)
        p.fop(0, 0, "MAX", 1)
        p.fconst(1, 127.0)
        p.fop(0, 0, "MIN", 1)
        p.st(C[f"P{k}"], 0)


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
        # (H, WOFS, is P7: params() reads all eight since v0.640)
        p.ld(8, L.W["trig"])
        p.st(C["cnt"], 8, "a note on the track: the envelope restarts (v0.640: the track's, any voice)")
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
    """v0.640: the effect of track X t, once, on its carrier's lanes (W buf, set by the caller); its
    state and room the track's; its kind, cells and page-2 words the newest voice's (X pv, in R9)"""
    W, X = L.W, L.X
    p.ld(9, X["t"])
    p.lsh(12, 9, 8)
    p.iconst(11, L.state)
    p.iop(12, 11, "+", 12)
    p.seti(2, 12, "this track's state")
    p.lsh(12, 9, 18)                          # v0.642: BUF_STRIDE 0x40000
    p.iconst(11, L.bufs)
    p.iop(13, 11, "+", 12)
    p.st(W["room"], 13, "the track's room in DDR")
    p.ld(9, X["pv"])
    p.iop(10, 9, "+", 9)
    PP.half(p, 8, FILTER_WORD, 10)
    p.st(W["kind"], 8, "the newest voice's filter type")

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
        p.seti(4, 12, "the newest voice's record: 0x2554b8 + 0x234 v")

    def ours(kind):
        p.ldi(0, 0, 2)
        p.iconst(12, kind)

        def started():
            if kind in (CHORUS, FLANGER, PHASER):
                S = {CHORUS: CH.S, FLANGER: FL.S, PHASER: PH.S}[kind]
                p.ld(0, W["trig"], "a note on the track (v0.640)")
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
            # v0.640: the track's old effect is forgotten as soon as a new one starts: its room is being
            # cleared under it, so a slot turned back to it before the new one is up starts it clean too
            p.iconst(0, 0)
            p.sti(0, 2, 0)
            # v0.642 (the owner's hard crashes): the clearing starts over unless it is this effect's and
            # part done (0 <= CPOS < n). An effect that was up and then forgotten (a block with another
            # filter on the newest voice, a blown reset, the tables re-sent) left PEND its kind and CPOS
            # n: picked again, its slice was n - n = 0 words, a loop of 2^32 zeros through memory that
            # hung the DSP. A CPOS out of range (memory it never wrote) starts over too
            p.ldi(0, PEND, 2)
            p.iconst(12, kind)
            p.ldi(1, CPOS, 2)
            p.iconst(13, n)

            def over():
                p.sti(PEND, 2, 12)
                p.iconst(0, 0)
                p.sti(CPOS, 2, 0)
            p.if_(0, "NE", 12, over,
                  lambda: p.if_(1, "GE", 13, over, lambda: p.ifz(1, "LT", over), kind="i"), kind="i")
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


def _sh(p: Prog, d: int, a: int, rn: int) -> None:
    """Rd = Ra LSHIFT by Rn (signed: a negative count shifts right, as the core does)"""
    p.e(f"R{d} = LSHIFT R{a} BY R{rn};")
    if p.run:
        n = s32(p.r[rn])
        x = p.r[a]
        p.setR(d, 0 if abs(n) > 31 else (x << n) if n >= 0 else (x >> -n))


def _at(p: Prog, i: int, base: int, rx: int, shift: int = 2) -> None:
    """Ii = BASE + Rx << SHIFT. Clobbers R12, R13"""
    p.lsh(13, rx, shift)
    p.iconst(12, base)
    p.iop(13, 12, "+", 13)
    p.seti(i, 13)


def _byte(p: Prog, d: int, base: int, rx: int) -> None:
    """Rd = the byte Rx (0..15) of the 16 at BASE (little-endian words). Clobbers R12, R13, R1, I1"""
    p.lsh(1, rx, -2)
    _at(p, 1, base, 1)
    p.ldi(d, 0, 1)
    p.iconst(12, 3)
    p.iop(1, rx, "AND", 12)
    p.lsh(1, 1, 3)
    p.iconst(12, 0)
    p.iop(1, 12, "-", 1, "minus 8 (x & 3): a right shift")
    _sh(p, d, d, 1)
    p.iconst(12, 0xFF)
    p.iop(d, d, "AND", 12)


def _clear_byte(p: Prog, base: int, rx: int) -> None:
    """byte Rx of the 16 at BASE = 0. Clobbers R0, R1, R12, R13, I1"""
    p.lsh(1, rx, -2)
    _at(p, 1, base, 1)
    p.iconst(12, 3)
    p.iop(1, rx, "AND", 12)
    p.lsh(1, 1, 3)
    p.iconst(0, 0xFF)
    _sh(p, 0, 0, 1)
    p.iconst(12, -1)
    p.iop(0, 12, "-", 0, "~(0xFF << 8 (x & 3))")
    p.ldi(1, 0, 1)
    p.iop(1, 1, "AND", 0)
    p.sti(0, 1, 1)


def _route_of(p: Prog, d: int, rv: int) -> None:
    """Rd = the track voice Rv plays (the s16 at ROUTE16 + 2v, as 0..0xFFFF). Clobbers R0, R1, R12, R13, I1"""
    p.lsh(1, rv, -1)
    _at(p, 1, ROUTE16, 1)
    p.ldi(d, 0, 1)
    p.iconst(12, 1)
    p.iop(1, rv, "AND", 12)
    p.ifz(1, "NE", lambda: p.lsh(d, d, -16))
    p.iconst(12, 0xFFFF)
    p.iop(d, d, "AND", 12)


def _half(p: Prog, d: int, base: int, rv: int) -> None:
    """Rd = the 16-bit field Rv (0..15) of the 16 at BASE (two to a word, the even one low). Clobbers R1,
    R12, R13, I1"""
    p.lsh(1, rv, -1)
    _at(p, 1, base, 1)
    p.ldi(d, 0, 1)
    p.iconst(12, 1)
    p.iop(1, rv, "AND", 12)
    p.ifz(1, "NE", lambda: p.lsh(d, d, -16))
    p.iconst(12, 0xFFFF)
    p.iop(d, d, "AND", 12)


def _lanes(p: Prog, i: int, rv: int) -> None:
    """Ii = voice Rv's L lane (its R lane 32 words on). Clobbers R12, R13"""
    _at(p, i, LANES, rv, 8)


def _fade(p: Prog, i: int, k: float, n: int = 32, stride_r: int | None = 32) -> None:
    """the N samples at Ii (and at Ii + STRIDE_R words) x (1 - k j), j = 0.. N-1: a flagged voice's
    block as stock's track sums would have faded it. Clobbers R0, R2, R4, R10, R12, Ii"""
    p.fconst(2, 1.0)
    p.fconst(4, k)

    def one():
        if stride_r is not None:
            p.ldi(0, stride_r, i)
            p.fop(0, 0, "*", 2)
            p.sti(stride_r, i, 0)
        p.ldi(0, 0, i)
        p.fop(0, 0, "*", 2)
        p.stpost(i, 0)
        p.fop(2, 2, "-", 4)
    p.loop_r(10, n, one, one=12)


def _voices(p: Prog, L: Layout) -> None:
    """Pass 0. OWN t = the voices track t plays, NEW t its newest note's voice (NONE: none), ON v the
    block of voice v's last note, trgm the tracks that had a note this block; the carriers kept while
    they are still their tracks'"""
    A, X = L.A, L.X
    p.ld(8, X["cnt"])
    p.iconst(12, 1)
    p.iop(8, 8, "+", 12)
    p.st(X["cnt"], 8, "the blocks")
    for arr, v in (("OWN", 0), ("NEW", NONE)):
        p.iconst(12, A[arr])
        p.seti(1, 12)
        p.iconst(0, v)
        p.loop_r(10, 16, lambda: p.stpost(1, 0), one=12)
    p.ld(0, PP.TRIG_WORD)
    p.lsh(0, 0, -16)
    p.st(X["trig16"], 0, "the note-on mask, a bit a voice")
    p.iconst(0, 0)
    p.st(X["trgm"], 0)
    p.st(X["fxm"], 0)
    p.st(X["v"], 0)

    def voice():
        p.ld(9, X["v"])
        _route_of(p, 8, 9)
        p.iconst(12, 16)

        def owned():
            p.st(X["t"], 8)
            _at(p, 3, A["OWN"], 8)
            p.ldi(0, 0, 3)
            p.iconst(1, 1)
            _sh(p, 1, 1, 9)
            p.iop(0, 0, "OR", 1)
            p.sti(0, 3, 0)
            p.ld(2, X["trig16"])
            p.iop(2, 2, "AND", 1)

            def noted():
                _at(p, 3, A["ON"], 9)
                p.ld(0, X["cnt"])
                p.sti(0, 3, 0)
                p.ld(9, X["v"])                      # v0.642: the track this note is for, + 1
                _at(p, 3, X["vt0"], 9)
                p.ld(8, X["t"])
                p.iconst(12, 1)
                p.iop(0, 12, "+", 8)
                p.sti(0, 3, 0)
                p.ld(8, X["t"])
                p.iconst(1, 1)
                _sh(p, 1, 1, 8)
                p.ld(0, X["trgm"])
                p.iop(0, 0, "OR", 1)
                p.st(X["trgm"], 0)
            p.ifz(2, "NE", noted)
            # the newest: a later note, or the first voice seen
            p.ld(8, X["t"])
            _at(p, 3, A["NEW"], 8)
            p.ldi(2, 0, 3)
            p.iconst(12, NONE)

            def take():
                p.ld(9, X["v"])
                p.sti(0, 3, 9)
            p.ld(9, X["v"])

            def cmp_on():
                _at(p, 1, A["ON"], 9)
                p.ldi(4, 0, 1)
                _at(p, 1, A["ON"], 2)
                p.ldi(5, 0, 1)
                p.iop(4, 4, "-", 5, "this voice's note less the newest's (signed: blocks wrap)")
                p.ifz(4, "GT", take)
            p.if_(2, "EQ", 12, take, cmp_on, kind="i")
            # v0.640: a voice of the FX machine's: its track's own sound is silence
            p.ld(9, X["v"])
            PP.raw_type(p, 2)
            p.iconst(12, FX_TYPE)

            def fx():
                p.ld(8, X["t"])
                p.iconst(1, 1)
                _sh(p, 1, 1, 8)
                p.ld(0, X["fxm"])
                p.iop(0, 0, "OR", 1)
                p.st(X["fxm"], 0)
            p.if_(2, "EQ", 12, fx, kind="i")
        p.if_(8, "LT", 12, owned, kind="i")
        p.ld(8, X["v"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["v"], 8)
    p.loop(X["k"], 16, voice)

    # the carriers: kept while still their track's, else the newest voice (NONE when the track has none)
    p.iconst(0, 0)
    p.st(X["t"], 0)

    def carrier():
        p.ld(8, X["t"])
        _at(p, 3, A["CAR"], 8)
        p.ldi(2, 0, 3, "the carrier so far")
        _at(p, 1, A["OWN"], 8)
        p.ldi(4, 0, 1, "the track's voices")
        p.iconst(5, 0)

        def in_range():
            p.iconst(12, 0)
            p.iop(6, 12, "-", 2, "minus the carrier")
            _sh(p, 5, 4, 6)
            p.iconst(12, 1)
            p.iop(5, 5, "AND", 12, "still the track's")
        p.iconst(12, 15)
        p.if_(2, "LE", 12, lambda: p.ifz(2, "GE", in_range), kind="i")

        def renew():
            p.ld(8, X["t"])
            _at(p, 1, A["NEW"], 8)
            p.ldi(0, 0, 1)
            _at(p, 3, A["CAR"], 8)
            p.sti(0, 3, 0, "the newest voice (NONE: the track has none)")
        p.ifz(5, "EQ", renew)
        p.ld(8, X["t"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["t"], 8)
    p.loop(X["k"], 16, carrier)


def _routes(p: Prog, L: Layout) -> None:
    """rv = the ColdFire's route record checks out (magic, sum, an order with every track once); TGT t =
    the mask of its targets: each another track that comes later in the order and has a carrier, t having
    voices, at most MAX_OUT (the lowest). outm / inm: the tracks that route / are routed to"""
    A, X = L.A, L.X
    for k in range(ROUTE_WORDS):
        p.ld(0, L.routes + 4 * k)
        p.st(X[f"w{k}"], 0)
    p.iconst(0, 0)
    p.st(X["rv"], 0)
    p.st(X["outm"], 0)
    p.st(X["inm"], 0)
    p.iconst(12, A["TGT"])
    p.seti(1, 12)
    p.loop_r(10, 16, lambda: p.stpost(1, 0), one=12)
    p.ld(0, X["w0"])
    p.lsh(0, 0, -16)
    p.iconst(1, ROUTE_MAGIC)

    def magic_ok():
        p.ld(8, X["w0"])
        for k in range(1, ROUTE_WORDS - 1):
            p.ld(1, X[f"w{k}"])
            p.iop(8, 8, "+", 1)
        p.ld(1, X[f"w{ROUTE_WORDS - 1}"])

        def sum_ok():
            # POS: each track's place in the order, and every track once
            p.iconst(0, 0)
            p.st(X["seen"], 0)
            p.st(X["i"], 0)

            def place():
                p.ld(9, X["i"])
                _byte(p, 8, X[f"w{ROUTE_ORDER}"], 9)
                p.iconst(12, 16)

                def ok():
                    _at(p, 3, A["POS"], 8)
                    p.ld(9, X["i"])
                    p.sti(0, 3, 9)
                    p.iconst(1, 1)
                    _sh(p, 1, 1, 8)
                    p.ld(0, X["seen"])
                    p.iop(0, 0, "OR", 1)
                    p.st(X["seen"], 0)
                p.if_(8, "LT", 12, ok, kind="i")
                p.ld(8, X["i"])
                p.iconst(12, 1)
                p.iop(8, 8, "+", 12)
                p.st(X["i"], 8)
            p.loop(X["k"], 16, place)
            p.ld(0, X["seen"])
            p.iconst(1, 0xFFFF)
            p.if_(0, "EQ", 1, lambda: (p.iconst(0, 1), p.st(X["rv"], 0)), kind="i")
        p.if_(8, "EQ", 1, sum_ok, kind="i")
    p.if_(0, "EQ", 1, magic_ok, kind="i")

    def targets():
        p.iconst(0, 0)
        p.st(X["t"], 0)

        def one():
            p.ld(9, X["t"])
            _half(p, 8, X[f"w{ROUTE_MASKS}"], 9)
            p.iconst(12, 1)
            _sh(p, 12, 12, 9)
            p.iconst(13, -1)
            p.iop(12, 13, "-", 12, "~(1 << t)")
            p.iop(8, 8, "AND", 12, "not itself")
            p.st(X["tm"], 8)
            _at(p, 1, A["OWN"], 9)
            p.ldi(4, 0, 1)

            def some():                              # its targets, lowest first, while any remain
                p.iconst(0, 0)
                p.st(X["tcnt"], 0)
                p.st(X["u"], 0)

                def target():
                    p.ld(8, X["u"])
                    p.ld(4, X["tm"])
                    p.iconst(12, 0)
                    p.iop(5, 12, "-", 8)
                    _sh(p, 4, 4, 5)
                    p.iconst(12, 1)
                    p.iop(4, 4, "AND", 12)

                    def bit():
                        p.ld(8, X["u"])
                        _at(p, 1, A["POS"], 8)
                        p.ldi(4, 0, 1)
                        p.ld(9, X["t"])
                        _at(p, 1, A["POS"], 9)
                        p.ldi(5, 0, 1)
                        p.if_(4, "GT", 5, carried, kind="i")

                    def carried():
                        p.ld(8, X["u"])
                        _at(p, 1, A["CAR"], 8)
                        p.ldi(4, 0, 1)
                        p.iconst(12, 16)
                        p.if_(4, "LT", 12, room, kind="i")

                    def room():
                        p.ld(4, X["tcnt"])
                        p.iconst(12, MAX_OUT)
                        p.if_(4, "LT", 12, take, kind="i")

                    def take():
                        p.ld(4, X["tcnt"])
                        p.iconst(12, 1)
                        p.iop(4, 12, "+", 4)
                        p.st(X["tcnt"], 4)
                        p.ld(9, X["t"])
                        p.ld(8, X["u"])
                        p.iconst(1, 1)
                        _sh(p, 1, 1, 8)
                        _at(p, 2, A["TGT"], 9)
                        p.ldi(0, 0, 2)
                        p.iop(0, 0, "OR", 1)
                        p.sti(0, 2, 0)
                        p.ld(0, X["inm"])
                        p.iop(0, 0, "OR", 1)
                        p.st(X["inm"], 0)
                        p.iconst(1, 1)
                        _sh(p, 1, 1, 9)
                        p.ld(0, X["outm"])
                        p.iop(0, 0, "OR", 1)
                        p.st(X["outm"], 0)
                    p.ifz(4, "NE", bit)
                    p.ld(8, X["u"])
                    p.iconst(12, 1)
                    p.iop(8, 8, "+", 12)
                    p.st(X["u"], 8)
                p.loop(X["j"], 16, target)
            p.ld(8, X["tm"])
            p.ifz(8, "NE", lambda: p.ifz(4, "NE", some))
            p.ld(8, X["t"])
            p.iconst(12, 1)
            p.iop(8, 8, "+", 12)
            p.st(X["t"], 8)
        p.loop(X["k"], 16, one)
    p.ld(0, X["rv"])
    p.ifz(0, "NE", targets)
    p.ld(0, X["rv"])
    p.ifz(0, "NE", lambda: _hard_stop(p, L))


def _hard_stop(p: Prog, L: Layout) -> None:
    """v0.642 (owner, 2026-11-25: "If I press the stop button twice, it cuts off audio to any delay or
    feedback"): a record whose stop count is not the one last seen: every track's effect is forgotten (its
    state's word 0), so each clears its lines again before it runs (start: their tails gone at once, the
    track dry until its effect is up again), and the count is kept. Clobbers R0, R1, R12, I2"""
    X = L.X
    p.ld(0, X[f"w{ROUTE_STOP}"])
    p.ld(1, X["stopseen"])

    def stop():
        p.ld(0, X[f"w{ROUTE_STOP}"])
        p.st(X["stopseen"], 0, "the stop count, seen")
        p.iconst(12, L.state)
        p.seti(2, 12, "the tracks' state")
        p.iconst(0, 0)
        for t in range(16):
            p.sti(STATE_STRIDE // 4 * t, 2, 0)
        p.ld(0, X["nstop"])
        p.iconst(12, 1)
        p.iop(0, 12, "+", 0)
        p.st(X["nstop"], 0)
    p.if_(0, "NE", 1, stop, kind="i")


def _effects_mask(p: Prog, L: Layout) -> None:
    """effm: the tracks whose newest voice carries one of our effects; none until the table chunk is in
    (v0.640: the tables come with it, a few seconds after power-on; until then every track is dry and its
    effect's state forgotten, so each starts clean, lines cleared first, once they are there)"""
    A, X = L.A, L.X
    p.iconst(0, 0)
    p.st(X["effm"], 0)
    p.st(X["t"], 0)
    if L.ready is not None:
        from ..sampler import machines as _SM
        p.ld(0, L.ready)
        p.iconst(1, _SM.TABLE_MAGIC)
        p.if_(0, "EQ", 1, lambda: _effects_scan(p, L), kind="i")
    else:
        _effects_scan(p, L)


def _effects_scan(p: Prog, L: Layout) -> None:
    A, X = L.A, L.X

    def one():
        p.ld(8, X["t"])
        _at(p, 1, A["NEW"], 8)
        p.ldi(9, 0, 1)
        p.iconst(12, 16)

        def voiced():
            p.iop(10, 9, "+", 9)
            PP.half(p, 2, FILTER_WORD, 10)
            for kind in OURS:
                p.iconst(12, kind)

                def mark():
                    p.ld(8, X["t"])
                    p.iconst(1, 1)
                    _sh(p, 1, 1, 8)
                    p.ld(0, X["effm"])
                    p.iop(0, 0, "OR", 1)
                    p.st(X["effm"], 0)
                p.if_(2, "EQ", 12, mark, kind="i")
        p.if_(9, "LT", 12, voiced, kind="i")
        p.ld(8, X["t"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["t"], 8)
    p.loop(X["k"], 16, one)


def _gather(p: Prog, L: Layout) -> None:
    """Pass 1, track X t (involved: an effect, routed, routed to). Its flagged voices' blocks are faded as
    stock's sums would fade them, the carrier's also in its mono block, and its flags cleared: its lanes
    are about to hold the whole track, which stock must not fade. X full (an effect or a route out): every
    other voice of the track summed onto the carrier, and its lanes zeroed"""
    A, X = L.A, L.X
    p.ld(8, X["t"])
    _at(p, 1, A["CAR"], 8)
    p.ldi(0, 0, 1)
    p.st(X["c"], 0)
    _at(p, 1, A["OWN"], 8)
    p.ldi(0, 0, 1)
    p.st(X["seen"], 0, "the track's voices")
    p.ld(0, X["fxm"])
    p.iconst(12, 0)
    p.iop(5, 12, "-", 8)
    _sh(p, 0, 0, 5)
    p.iconst(12, 1)
    p.iop(0, 0, "AND", 12)
    p.st(X["isfx"], 0, "the FX machine's track: its own sound is silence")
    p.iconst(0, 0)
    p.st(X["v"], 0)

    def voice():
        p.ld(9, X["v"])
        p.ld(4, X["seen"])
        p.iconst(12, 0)
        p.iop(5, 12, "-", 9)
        _sh(p, 4, 4, 5)
        p.iconst(12, 1)
        p.iop(4, 4, "AND", 12)

        def mine():
            p.ld(9, X["v"])
            p.ld(8, X["c"])
            p.ld(2, X["full"])

            def faded():
                p.ld(9, X["v"])
                _lanes(p, 1, 9)
                _fade(p, 1, FADE_A)

            def a_flag():
                p.ld(9, X["v"])
                _byte(p, 0, FLAG_A, 9)
                p.ifz(0, "NE", faded)

            def carrier():
                a_flag()
                p.ld(9, X["v"])
                _byte(p, 0, FLAG_A, 9)

                def mono():
                    p.ld(9, X["v"])
                    _at(p, 1, VOICE_BLOCKS, 9)
                    p.ldi(0, 0, 1)
                    p.seti(1, 0)
                    _fade(p, 1, FADE_B, stride_r=None)
                    p.ld(9, X["v"])
                    _clear_byte(p, FLAG_A, 9)
                p.ifz(0, "NE", mono)
                p.ld(9, X["v"])
                _clear_byte(p, FLAG_S, 9)

            def other():
                def summed():
                    a_flag()
                    p.ld(9, X["v"])
                    _lanes(p, 1, 9)
                    p.ld(8, X["c"])
                    _lanes(p, 3, 8)
                    p.iconst(5, 0)

                    def add():
                        p.ldi(0, 0, 3)
                        p.ldi(2, 0, 1)
                        p.fop(0, 0, "+", 2)
                        p.stpost(3, 0)
                        p.stpost(1, 5)
                    p.loop_r(10, 64, add, one=12)
                p.ld(2, X["full"])
                p.ifz(2, "NE", summed)
            p.if_(9, "EQ", 8, carrier, other, kind="i")

        def fx_voice():                          # v0.640: zeroed, every block: lanes, the engine's
            p.ld(9, X["v"])                      # block (nothing renders the FX machine: what a type
            _lanes(p, 1, 9)                      # before it left there would go round), the carrier's
            p.iconst(0, 0)                       # mono block and flags
            p.loop_r(10, 64, lambda: p.stpost(1, 0), one=12)
            p.ld(9, X["v"])
            _at(p, 1, PP.BUFFERS, 9)
            p.ldi(0, 0, 1)
            p.seti(1, 0)
            p.iconst(0, 0)
            p.loop_r(10, 32, lambda: p.stpost(1, 0), one=12)

            def car():
                p.ld(9, X["v"])
                _at(p, 1, VOICE_BLOCKS, 9)
                p.ldi(0, 0, 1)
                p.seti(1, 0)
                p.iconst(0, 0)
                p.loop_r(10, 32, lambda: p.stpost(1, 0), one=12)
                p.ld(9, X["v"])
                _clear_byte(p, FLAG_A, 9)
                p.ld(9, X["v"])
                _clear_byte(p, FLAG_S, 9)
            p.ld(9, X["v"])
            p.ld(8, X["c"])
            p.if_(9, "EQ", 8, car, kind="i")

        def either():
            p.ld(0, X["isfx"])
            p.ifz(0, "NE", fx_voice, mine)
        p.ifz(4, "NE", either)
        p.ld(8, X["v"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["v"], 8)
    p.loop(X["i"], 16, voice)


def _guard(p: Prog, L: Layout, reset: bool) -> None:
    """the carrier's lanes (X c) once we have written them: any word not finite, or of 16 and more (the
    lanes carry about 0.1 a voice), and the lanes are zeroed (and with RESET the track's effect starts
    again, its lines cleared first) and counted: nothing non-finite ever reaches stock's mix and sends"""
    X = L.X
    p.ld(8, X["c"])
    _lanes(p, 1, 8)
    p.iconst(2, 0)
    p.iconst(13, 0xFF)

    def one():
        p.ldpost(0, 1)
        p.lsh(0, 0, -23)
        p.iop(0, 0, "AND", 13)
        p.iop(2, 2, "MAX", 0)
    p.loop_r(10, 64, one, one=12)
    p.iconst(12, 0x83)

    def blown():
        p.ld(8, X["c"])
        _lanes(p, 1, 8)
        p.iconst(0, 0)
        p.loop_r(10, 64, lambda: p.stpost(1, 0), one=12)
        if reset:
            p.ld(9, X["t"])
            _at(p, 2, L.state, 9, 8)
            p.iconst(0, 0)
            p.sti(0, 2, 0)
        p.ld(8, X["nblown"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["nblown"], 8)
    p.if_(2, "GE", 12, blown, kind="i")


def _scan(p: Prog, L: Layout, d: int) -> None:
    """Rd = the largest exponent byte over the carrier's (X c) 64 lane words: 0 when every one is zero (or
    denormal). Clobbers R0, R10, R12, R13, I1"""
    X = L.X
    p.ld(8, X["c"])
    _lanes(p, 1, 8)
    p.iconst(d, 0)
    p.iconst(13, 0xFF)

    def one():
        p.ldpost(0, 1)
        p.lsh(0, 0, -23)
        p.iop(0, 0, "AND", 13)
        p.iop(d, d, "MAX", 0)
    p.loop_r(10, 64, one, one=12)


def _gain(p: Prog, d: int, base: int, rv: int) -> None:
    """Fd = voice Rv's lane gain at BASE (GAIN_L / GAIN_R) over the lanes' scale. Clobbers R12, R13, R1, I1"""
    p.lsh(13, rv, 3)
    p.lsh(12, rv, 4)
    p.iop(13, 12, "+", 13)
    p.lsh(12, rv, 5)
    p.iop(13, 12, "+", 13, "0x38 v")
    p.iconst(12, base)
    p.iop(13, 12, "+", 13)
    p.seti(1, 13)
    p.ldi(d, 0, 1)
    p.fconst(1, 1.0 / LANE_LEVEL)
    p.fop(d, d, "*", 1)


def _tgain(p: Prog, L: Layout, d: int, base: int, rv_addr: int, rt_addr: int) -> None:
    """v0.642 (owner, 2026-11-25: "adjusting the voices as it's playing, audio stopped coming out of the right
    channel"): Fd = voice (word RV_ADDR)'s lane gain at BASE over the lanes' scale when its last note was for
    track (word RT_ADDR); else 1 (centred, the lanes' scale). A voice moved to a track by a VOICES change keeps
    the gains of the track it played last (its pan: hard left, no right) until it plays for the new one; as
    the target's carrier it put routed audio on one side alone. Clobbers R0, R1, R8, R9, R12, R13, I1"""
    X = L.X
    p.ld(9, rv_addr)
    _at(p, 1, X["vt0"], 9)
    p.ldi(0, 0, 1)
    p.ld(8, rt_addr)
    p.iconst(12, 1)
    p.iop(8, 12, "+", 8)

    def fresh():
        p.ld(9, rv_addr)
        _gain(p, d, base, 9)
    p.if_(0, "EQ", 8, fresh, lambda: p.fconst(d, 1.0), kind="i")


def _route_out(p: Prog, L: Layout) -> None:
    """X t's carrier (X c) into target X u's carrier, x the target's own lane gains (its pan and level,
    ramped from its last block's G0 to this block's over 32 samples) over the lanes' scale. (The source's
    lanes are zeroed after its last target, _route_all: it is heard only through its targets)"""
    A, X = L.A, L.X
    p.ld(8, X["u"])
    _at(p, 1, A["CAR"], 8)
    p.ldi(9, 0, 1)
    p.st(X["uc"], 9, "the target's carrier")
    for side in ("l", "r"):
        _tgain(p, L, 0, GAIN_L if side == "l" else GAIN_R, X["uc"], X["u"])
        p.st(X[f"g1{side}"], 0, f"the target's {side.upper()} gain over the lanes' scale")
        p.ld(8, X["u"])
        _at(p, 1, A[f"G0{side.upper()}"], 8)
        p.ldi(1, 0, 1)
        p.fop(0, 0, "-", 1)
        p.fconst(2, 1.0 / 32.0)
        p.fop(0, 0, "*", 2)
        p.st(X[f"dg{side}"], 0, "its ramp a sample")
    p.ld(8, X["c"])
    _lanes(p, 1, 8)
    p.ld(9, X["uc"])
    _lanes(p, 3, 9)
    for side in ("L", "R"):                     # L 32, then R 32: the pointers run on
        p.ld(8, X["u"])
        _at(p, 4, A[f"G0{side}"], 8)
        p.ldi(4, 0, 4, "the ramp's start")
        p.ld(5, X[f"dg{side.lower()}"])

        def one():
            p.ldpost(0, 1)
            p.fop(2, 0, "*", 4)
            p.ldi(0, 0, 3)
            p.fop(0, 0, "+", 2)
            p.stpost(3, 0)
            p.fop(4, 4, "+", 5)
        p.loop_r(10, 32, one, one=12)


def _route_all(p: Prog, L: Layout) -> None:
    """X t's carrier into each of its targets (TGT t), then marked for zero_program (X zmask): stock's sends
    read it first (v0.642; before, its lanes were zeroed here, and its own sends went silent)"""
    A, X = L.A, L.X
    p.iconst(0, 0)
    p.st(X["u"], 0)

    def target():
        p.ld(9, X["t"])
        _at(p, 1, A["TGT"], 9)
        p.ldi(4, 0, 1)
        p.ld(8, X["u"])
        p.iconst(12, 0)
        p.iop(5, 12, "-", 8)
        _sh(p, 4, 4, 5)
        p.iconst(12, 1)
        p.iop(4, 4, "AND", 12)

        def out():
            p.ld(8, X["nrt"])
            p.iconst(12, 1)
            p.iop(8, 8, "+", 12)
            p.st(X["nrt"], 8)
            _route_out(p, L)
        p.ifz(4, "NE", out)
        p.ld(8, X["u"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["u"], 8)
    p.loop(X["j"], 16, target)
    p.ld(8, X["c"])
    p.iconst(1, 1)
    _sh(p, 1, 1, 8)
    p.ld(0, X["zmask"])
    p.iop(0, 0, "OR", 1)
    p.st(X["zmask"], 0, "its carrier: zeroed after stock's sends (zero_program)")


def _route_gains(p: Prog, L: Layout) -> None:
    """after track X t's turn: its G0 = this block's gains if it was routed to (the next block's ramp
    starts there), 0 else (a new route fades in)"""
    A, X = L.A, L.X
    p.ld(8, X["t"])
    p.ld(0, X["inm"])
    p.iconst(12, 0)
    p.iop(5, 12, "-", 8)
    _sh(p, 0, 0, 5)
    p.iconst(12, 1)
    p.iop(0, 0, "AND", 12)

    def gains():
        for side, base in (("L", GAIN_L), ("R", GAIN_R)):
            p.ld(8, X["t"])
            _at(p, 1, A["CAR"], 8)
            p.ldi(9, 0, 1)
            p.st(X["uc"], 9)
            _tgain(p, L, 0, base, X["uc"], X["t"])
            p.ld(8, X["t"])
            _at(p, 1, A[f"G0{side}"], 8)
            p.sti(0, 1, 0)

    def zero():
        for side in ("L", "R"):
            p.ld(8, X["t"])
            _at(p, 1, A[f"G0{side}"], 8)
            p.iconst(0, 0)
            p.sti(0, 1, 0)
    p.ifz(0, "NE", gains, zero)


def frame(p: Prog, L: Layout) -> None:
    """v0.640: the voices into tracks (pass 0), the routes, the involved tracks gathered onto their
    carriers (pass 1), then each in the route order (sources before their targets): its effect once,
    then into its target (pass 2)"""
    A, X, W = L.A, L.X, L.W
    p.iconst(0, 0)
    p.st(W["clr"], 0)
    p.st(X["zmask"], 0, "v0.642: no source to zero after the sends yet")
    _voices(p, L)
    _routes(p, L)
    _effects_mask(p, L)
    p.iconst(0, 0)
    p.st(X["t"], 0)

    def gather_one():
        p.ld(8, X["t"])
        p.ld(0, X["effm"])
        p.ld(1, X["outm"])
        p.iop(0, 0, "OR", 1)
        p.ld(1, X["fxm"])
        p.iop(0, 0, "OR", 1)
        p.st(X["full"], 0)
        p.ld(1, X["inm"])
        p.iop(0, 0, "OR", 1)
        p.iconst(12, 0)
        p.iop(5, 12, "-", 8)
        _sh(p, 0, 0, 5)
        p.iconst(12, 1)
        p.iop(0, 0, "AND", 12)
        p.ld(2, X["full"])
        _sh(p, 2, 2, 5)
        p.iop(2, 2, "AND", 12)
        p.st(X["full"], 2)

        def involved():
            _at(p, 1, A["OWN"], 8)
            p.ldi(0, 0, 1)

            def go():
                p.ld(8, X["ngather"])
                p.iconst(12, 1)
                p.iop(8, 8, "+", 12)
                p.st(X["ngather"], 8)
                _gather(p, L)
            p.ifz(0, "NE", go)
        p.ifz(0, "NE", involved)
        p.ld(8, X["t"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["t"], 8)
    p.loop(X["k"], 16, gather_one)

    p.iconst(0, 0)
    p.st(X["i"], 0)

    def process_one():
        p.ld(9, X["i"])
        p.ld(0, X["rv"])

        def ordered():
            _byte(p, 8, X[f"w{ROUTE_ORDER}"], 9)
            p.st(X["t"], 8)

        def plain():
            p.st(X["t"], 9)
        p.ifz(0, "NE", ordered, plain)
        p.ld(8, X["t"])
        _at(p, 1, A["OWN"], 8)
        p.ldi(0, 0, 1)

        def voiced():
            p.ld(8, X["t"])
            _at(p, 1, A["CAR"], 8)
            p.ldi(0, 0, 1)
            p.st(X["c"], 0)
            _at(p, 1, A["NEW"], 8)
            p.ldi(0, 0, 1)
            p.st(X["pv"], 0)
            p.ld(0, X["effm"])
            p.iconst(12, 0)
            p.iop(5, 12, "-", 8)
            _sh(p, 0, 0, 5)
            p.iconst(12, 1)
            p.iop(0, 0, "AND", 12)

            def effect():
                p.ld(0, X["trgm"])
                p.ld(8, X["t"])
                p.iconst(12, 0)
                p.iop(5, 12, "-", 8)
                _sh(p, 0, 0, 5)
                p.iconst(12, 1)
                p.iop(0, 0, "AND", 12)
                p.st(W["trig"], 0, "a note on the track this block")
                p.ld(8, X["c"])
                p.lsh(13, 8, 8)
                p.iconst(12, LANES)
                p.iop(13, 12, "+", 13)
                p.st(W["buf"], 13, "the carrier's lanes")
                _scan(p, L, 2)
                p.st(X["qin"], 2, "the input's largest exponent (0: silent)")
                p.ld(9, X["t"])
                _at(p, 1, X["q0"], 9)
                p.ldi(4, 0, 1, "its quiet blocks")
                p.ld(5, W["trig"])
                p.iop(2, 2, "OR", 5)
                p.iconst(12, QUIET_BLOCKS)

                def run():
                    p.ld(8, X["nfx"])
                    p.iconst(12, 1)
                    p.iop(8, 8, "+", 12)
                    p.st(X["nfx"], 8)
                    track(p, L)
                    _guard(p, L, reset=True)
                    # the quiet count: on while the input is silent and the output under QUIET_EXP
                    p.iconst(4, 0)
                    p.ld(0, X["qin"])

                    def silent_in():
                        _scan(p, L, 2)
                        p.iconst(12, QUIET_EXP)

                        def quiet_out():
                            p.ld(9, X["t"])
                            _at(p, 1, X["q0"], 9)
                            p.ldi(4, 0, 1)
                            p.iconst(12, 1)
                            p.iop(4, 12, "+", 4)
                        p.if_(2, "LT", 12, quiet_out, kind="i")
                    p.ifz(0, "EQ", silent_in)
                    p.ld(9, X["t"])
                    _at(p, 1, X["q0"], 9)
                    p.sti(0, 1, 4)

                def rest():
                    p.ld(8, X["nskip"])
                    p.iconst(12, 1)
                    p.iop(8, 8, "+", 12)
                    p.st(X["nskip"], 8)
                # resting: silent in, no note, quiet long enough (R0 1), else its block
                p.iconst(0, 0)
                p.ifz(2, "EQ", lambda: p.if_(4, "GE", 12, lambda: p.iconst(0, 1), kind="i"))
                p.ifz(0, "NE", rest, run)
            def no_effect():                         # its state forgets the effect: a new one starts clean
                p.ld(9, X["t"])
                _at(p, 2, L.state, 9, 8)
                p.iconst(0, 0)
                p.sti(0, 2, 0)
                p.ld(9, X["t"])
                _at(p, 1, X["q0"], 9)
                p.sti(0, 1, 0)
            p.ifz(0, "NE", effect, no_effect)
            p.ld(8, X["t"])
            _at(p, 1, A["TGT"], 8)
            p.ldi(0, 0, 1)
            p.ifz(0, "NE", lambda: _route_all(p, L))
            p.ld(0, X["inm"])
            p.ld(8, X["t"])
            p.iconst(12, 0)
            p.iop(5, 12, "-", 8)
            _sh(p, 0, 0, 5)
            p.iconst(12, 1)
            p.iop(0, 0, "AND", 12)
            p.ld(1, X["effm"])
            _sh(p, 1, 1, 5)
            p.iop(1, 1, "AND", 12)

            def routed_to():                         # its carrier holds its sources: guarded (an effect's is)
                p.ld(8, X["t"])
                _at(p, 1, A["CAR"], 8)
                p.ldi(0, 0, 1)
                p.st(X["c"], 0)
                _guard(p, L, reset=False)
            p.if_(0, "GT", 1, routed_to, kind="i")
            _route_gains(p, L)
        p.ifz(0, "NE", voiced)
        p.ld(8, X["i"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["i"], 8)
    p.loop(X["k"], 16, process_one)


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


def zero(p: Prog, L: Layout) -> None:
    """v0.642: every voice in X zmask (the routed sources' carriers, marked by _route_all) has its lanes
    zeroed, and zmask is cleared. Clobbers R0, R1, R5, R8, R10, R12, R13, I1"""
    X = L.X
    p.iconst(0, 0)
    p.st(X["zv"], 0)

    def one():
        p.ld(1, X["zmask"])
        p.ld(8, X["zv"])
        p.iconst(12, 0)
        p.iop(5, 12, "-", 8)
        _sh(p, 1, 1, 5)
        p.iconst(12, 1)
        p.iop(1, 1, "AND", 12)

        def wipe():
            p.ld(8, X["zv"])
            _lanes(p, 1, 8)
            p.iconst(0, 0)
            p.loop_r(10, 64, lambda: p.stpost(1, 0), one=12)
        p.ifz(1, "NE", wipe)
        p.ld(8, X["zv"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["zv"], 8)
    p.loop(X["zk"], 16, one)
    p.iconst(0, 0)
    p.st(X["zmask"], 0)


def zero_program(L: Layout) -> str:
    """v0.642: wr_m2_zero, entered by the JUMP at sw ZERO_SITE (the first instruction of stock's per-track
    routing, 0x1c1f1e): the marked sources' lanes zeroed (zero), the registers and modes as the main entry
    keeps them (every register it touches saved and restored, ASTAT and MODE1 on the status stack, PEYEN
    off, L0..L4 0), then the routing's own first instruction and back to its second"""
    p = Prog("emit", prefix="m2z")
    p.raw("// mfx2z.asm -- v0.642: the routed sources' lanes zeroed after stock's FX sends. GENERATED by")
    p.raw("// dnfw.mfx2.program.zero_program; do not edit.")
    p.raw(".SECTION/PM seg_pmco;")
    p.place("wr_m2_zero")
    p.e("PUSH STS;", "stock's ASTATx, ASTATy, MODE1")
    p.e(f"BIT CLR MODE1 {MODE1_OFF:#x};", "PEYEN off")
    p.e("NOP;", "a MODE1 change takes effect a cycle later")
    save(p, L)
    p.e("M6 = 1;")
    for k in range(5):
        p.e(f"L{k} = 0;")
    zero(p, L)
    restore(p, L)
    p.e("POP STS;", "stock's ASTAT and MODE1 back")
    p.e("NOP;", "its MODE1 in force before stock's own instruction")
    p.e(ZERO_SITE_STOCK, "the instruction the JUMP replaced (the routing's frame: I7 -= 16 words)")
    p.jump_abs("", ZERO_RETURN, "back: the routing's second instruction")
    return p.text()


def run_zero(L: Layout, mem) -> Prog:
    p = Prog("run", mem=mem, prefix="m2z")
    zero(p, L)
    return p

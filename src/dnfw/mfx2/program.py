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
from . import chorus as CH, dynamix as DX, flanger as FL, mnmchain as MC, phaser as PH, reverb as RV
from . import mnmeqsrr as EQS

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
MCHN2 = MC.MCHN2
# 0.648-t16 (owner, 2026-12-09: "FX-DYNAMIX -- Compressor/limiter/expander (Most Important one)"): the Monomachine's
# DYNAMIX (dnfw.mfx2.dynamix), its tables (DX_TABLES_OFF on from the effects' tables) and its code ours as the others'
DYNAMIX = 15
OURS = (CHORUS, FLANGER, PHASER, REVERB, MFILT, MDLY, MCHN, MCHN2, DYNAMIX)
LAST = DYNAMIX
DX_TABLES_OFF = 0x3000                   # from the effects' tables (dnfw.waverider.dsp.DX_TABLES_DDR)
# 0.648-t18 (owner, 2026-12-11: EQF, EQG and SRR on MNM DLY): the Monomachine's EQ and SRR before its delay
# (dnfw.mfx2.mnmeqsrr; _eqsrr), their tables EQS_TABLES_OFF on from the effects' tables, after SWAVE's; SRR is page
# 2's A (the frame's EDEL word, MNM F+D's DTIM there)
EQS_TABLES_OFF = 0x9000                  # (dnfw.waverider.dsp.EQS_TABLES_DDR)
EQS_SRR_WORD = 308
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
# v0.645 (owner, 2026-11-27: "Filter does + delay needs an input knob as well. Just to make it louder use one of the
# free spots on page 2"): E (record 52, the stock band filter's BASE, frame 320) is INP, F (53, its WIDTH, 322) the
# delay's send DSND; the band filter itself is held open on these voices (dnfw.mfx.program band_open). Both read so
# that the values every MNM F+D track has had (START_ALL: BASE 0, WIDTH 127) do what they did: INP 0 is x1, DSND
# 127 all sent
CHAIN_INP, CHAIN_DSND = 320, 322
R_CELLS = (0x1F0, 0x1F4, 0x1F8, 0x1FC, 0x1CC, 0x1D0, 0x1C8, 0x204)     # A..H (dnfw.mfx.program)
R_TRIG = 0x200
STATE_STRIDE = 256
BUF_STRIDE = 0x40000                    # v0.642: 256 KB a track (0x20000 until v0.641): the MnM delay's two lines
BUF_SHIFT = 18
assert BUF_STRIDE == 1 << BUF_SHIFT
# The former DDR slot is reserved for the historical assembly checks. The
# active 16 x 32 word injection buffers now occupy the zero-filled L1 span
# before the PERC save area. No delay-line address or length moves.
INJ_OFF = BUF_STRIDE - 0x100
INJ_BASE, INJ_SHIFT = 0x2DD600, 7


def injection_address(track: int) -> int:
    if not 0 <= track < 16:
        raise ValueError("invalid injection track")
    return INJ_BASE + (track << INJ_SHIFT)


INJ_LIMIT = 0x85                        # an INJ word of 64 and more (exponent 0x85), or not finite: none added
# v0.643 (owner, 2026-11-26: serial routing "quieter each hop"): the target's chain multiplies what comes in by
# its AMP's VOL gain (stock's track record + 0x228, (VOL / 32768)^2: 0.7385 at the init sound's VOL 110, -2.6 dB
# a hop; dnfw.waverider.frame RECORD_FIELDS, read by the amp's setup, dnfw.waverider.voice AMP_SETUP). So what
# goes into INJ is divided by that gain: a hop gives back what came in, whatever the target's VOL; its filter,
# envelope and LEVEL (the scatter) still act on it. Below VOL_FLOOR (-24 dB) the division stops, so a target
# turned down that far turns the routed audio down with it, and INJ stays within 16 x its input
TRACKS, TRACK_STRIDE, TRACK_VOL = 0x2554B8, 0x234, 0x228   # dnfw.waverider.voice TRACKS: 16 records
VOL_FLOOR = 1.0 / 16
# v0.645 (owner, 2026-11-27, MNM F+D "needs an input knob ... just to make it louder"; measured in the SHARC runner,
# scripts/emu_fx_load.py R1: a routed ONESHOT came out of its FX track 23.8 dB under its own direct sound): every
# voice's chain carries a fixed gain besides its VOL, +4 dB (x 0x3fcade01 inline at 0x1c946a) and the DC blocker's
# -24 dB (its a0, a1 x 0.0625 at the engine's init, 0x1c8cf6): x 0.0991, -20.1 dB, the headroom stock gives sixteen
# voices (docs/waverider-feasibility.md). What a source sends has been through its own chain; going into a target
# before that one's chain it went through a second, so each hop lost 20 dB. The hop now undoes it with the VOL
CHAIN_GAIN = 1.5849000215530396 * 0.0625
RECIP_SEED = 0x7EF311C3                 # 1/x's first guess, on the bits (three Newton steps: float32's own)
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
         MCHN: 2 * (MC.N + 1), MCHN2: 2 * (MC.N + 1), DYNAMIX: 0}


TABLES_BEFORE_MC = 128 + 64 * 11 + 128      # CHORUS's LP (128), REVERB's (DAMP 320, DEC 384, LP 128)


A_NAMES = ("CAR", "ON", "OWN", "NEW", "TGT", "POS")       # 16 words each (v0.642: G0L, G0R gone with the post-sum routes)
X_NAMES = ("cnt", "trig16", "effm", "inm", "outm", "trgm", "rv", "i", "v", "t", "c", "u", "pv", "k", "nblown",
           "seen", "full", "nrt", "nfx", "ngather",
           *(f"w{k}" for k in range(ROUTE_WORDS)), "ready", "fxm", "isfx", "tm", "tcnt", "j",
           "qin", "nskip", *(f"q{t}" for t in range(16)),
           "zmask", "zk", "zv",                     # v0.642: the voices zero_program zeroes, its loop's words
           "stopseen", "nstop",                     # v0.642: the hard stops' count last seen, the stops done
           *(f"vt{v}" for v in range(16)),          # v0.642: each voice's track at its last note, + 1 (0: none)
           # v0.642, routed audio before the target's chain (inject, at ping.asm's start): the tracks given a block
           # this block (read and cleared there next block), the voice each goes into, that voice's block as our
           # pass left it (a Fletcher pair: a block nothing rendered since is zeroed before the add), the
           # injection loop's words, the injections done
           "injm", *(f"injv{u}" for u in range(16)), *(f"sa{u}" for u in range(16)), *(f"sb{u}" for u in range(16)),
           "ju", "jn", "jv", "jp", "ninj", "nstale",
           "amp_mask", *(f"amp_sustain{v}" for v in range(16)),
           "reverb_amp", "reverb_seen",
           "fxpeak",                                # 0.648-t11: the effects' own time, held at its peak (deadline)
           "fxlast",                                # 0.648-t15: the effects' own time in the last frame
           *(f"amp_kind{t}" for t in range(16)))    # T19: previous FLTR selection per FX track


class Layout:
    def __init__(self, state: int, scratch: int, bufs: int, tables: int, rate: float = 48000.0,
                 mc_tables: int | None = None, level: float = LANE_LEVEL, trk: int | None = None,
                 misc: int | None = None, routes: int | None = None, ready: int | None = None,
                 dx_tables: int | None = None, eqs_tables: int | None = None):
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
        # 0.648-t16: DYNAMIX, at the four ported effects' level; its knobs are params()' words (L.ch.C's P0..P7)
        self.dx = DX.Layout(fx, dx_tables if dx_tables is not None else tables + DX_TABLES_OFF, rate, level=lv)
        assert all(self.dx.C[f"P{k}"] == self.ch.C[f"P{k}"] for k in range(8)), "DYNAMIX reads params()' knobs"
        # 0.648-t18: MNM DLY's EQ and SRR, their words after MNM DLY's own (both live through its block)
        self.eqs = EQS.Layout(max(self.mc.C.values()) + 4,
                              eqs_tables if eqs_tables is not None else tables + EQS_TABLES_OFF, level=level)
        assert all(self.mc.C[f"P{k}"] == self.ch.C[f"P{k}"] for k in range(8)), "MNM DLY reads params()' knobs"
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
        assert 4 * max(CLEAR.values()) <= INJ_OFF, "an effect's lines reach the routed-in block"


def regions(L: "Layout") -> dict:
    """{name: (first byte, end)} of the program's L1 words: the saved registers and the loop's words, the
    effects' shared scratch (to the furthest word any effect touches, REVERB's output array included), the
    tracks' state, the tracks' words, the per-block words"""
    fx_end = max(max(lay.C.values()) + 4 for lay in (L.ch, L.fl, L.ph, L.rv, L.mc, L.dx))
    fx_end = max(fx_end, L.eqs.end)                                    # 0.648-t18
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


def _inp(p: Prog, L: Layout) -> None:
    """v0.644 (owner, 2026-11-27: "Ensure the input knobs work on each of the Monomachine effects"; "the INP
    knob is supposed to also just be another gain control"): INP (H, P7, 0..127) on CHORUS, FLANGER, PHASER
    and REVERB, the Monomachine FX machines' input level, and on MNM DLY (its H was unused). v0.640 named the knob and read it into P7, but no
    effect used it, so it did nothing. Now the carrier's lanes (W buf: the whole track, and what is routed
    into it) are multiplied by (INP / 64)^2 before the effect: 64 is unity, 127 about x3.94 (+11.9 dB), 0
    silence; dry and wet alike, as the Monomachine's INP scales the machine's input. At exactly unity the
    lanes are not touched at all, so the bits at INP 64 (the start value, and every older project's) are
    v0.643's. Called after params() (P7 read). Clobbers R0, R1, R2, R8, R10, R12, I1"""
    C, W = L.ch.C, L.W
    p.ld(0, C["P7"])
    p.fconst(1, 1.0 / 64.0)
    p.fop(0, 0, "*", 1)
    p.fop(0, 0, "*", 0, "(INP / 64)^2")
    p.fconst(1, 1.0)

    def scale():
        p.ld(8, W["buf"])
        p.seti(1, 8, "the carrier's lanes, L then R")

        def one():
            p.ldi(2, 0, 1)
            p.fop(2, 2, "*", 0)
            p.stpost(1, 2)
        p.loop_r(10, 64, one, one=12)
    p.if_(0, "NE", 1, scale)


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
# 0.648-t11 (owner, 2026-12-07, option B1): EST each effect's measured cost x 1.25, cycles a track (until t10 hand
# estimates, x ~2 the instructions: MNM F+D v2 36,000, REVERB 48,000). Measured on emu_fx_load's timed clock
# with every effect admitted: chains of 2 and of 6 tracks of one effect, ONESHOT feeding the first; a track's
# cost = the worst block's difference / 4 (the effects' own time, EMUCLK from ENTRY to the exit): CHORUS 17,936,
# FLANGER 17,118, PHASER 14,714, REVERB 25,488, MFILT 8,168, MDLY 12,000, MCHN 16,921, MCHN2 20,012; the pass's own
# work 6,803 a frame (csrc/waverider/route_cpu.h's RC_OVERHEAD, x 1.25). Rounded up to 100s. 0.648-t16: DYNAMIX
# the same way (emu_fx_load's D2 and D6, 48 blocks): 8,034..8,101 a track a frame, the worst block's 8,101.
# 0.648-t18: MNM DLY with its EQ and SRR (they run on every MNM DLY track, whatever their knobs) the same way
# (emu_fx_load's M2 and M6, 48 blocks, SRR 0: the most first-stage steps): 16,555..16,631, the worst block's 16,631,
# before round 3 put I4 back after them (a dozen instructions a track a frame): 21,000 holds 16,800 (x 1.25)
EST = {CHORUS: 22_500, FLANGER: 21_400, PHASER: 18_400, REVERB: 31_900, MFILT: 10_300, MDLY: 21_000,
       MCHN: 21_200, MCHN2: 25_100, DYNAMIX: 10_200}
P_DEFAULT = 666_667
# 0.648-t11 (B2): the effects' budget, in sixteenths of the frame: at least 3 (t10's fixed budget), at most 5; between,
# the effects' held peak + 1/16 (deadline). The code makes them by shifts: 3/16 = 1/8 + 1/16, 5/16 = 1/4 + 1/16
DL_LEAST_SIXTEENTHS, DL_MOST_SIXTEENTHS, DL_STEP_SIXTEENTHS = 3, 5, 1
# v0.637d (the owner's unit: with Overbridge's USB connected an effect left no sound, back once the USB
# was unplugged): v0.637b/c cleared CBUFEN, BDCST1/9 and BR0/8 for the effects' whole run. An interrupt
# that lands in it (Overbridge's USB and TDM ones, only live with the USB connected) runs in the mode it
# finds, and stock's start-up has CBUFEN on for code that keeps circular buffers: their pointers stopped
# wrapping. Now only PEYEN is cleared (stock has it off here already: BIT CLR at 0x1c2506, SET at
# 0x1c255f after the hook); circular buffering stays on, and the effects' own DAGs (I0..I4) get L = 0
MODE1_OFF = 0x200000                                                  # PEYEN


def deadline(p: Prog, L: "Layout") -> None:
    """At the entry: ENTRY = EMUCLK, and DL the effects' budget this frame. v0.637, the owner's unit (2026-11-24:
    every effect silent): the first build counted the effects' time from MARK0 and left a track dry once MARK0 +
    its cost passed a deadline near the frame's end. On the instrument the effects run where MARK0 is a frame
    old, so every track was always late, and the emulator (whose clock stands still) never showed it. Now the
    effects' own time is what is limited, wherever in the frame they run (the voices' guard sees the rest: their
    TAIL includes the effects).
    0.648-t11 (owner, 2026-12-07, options B1 + B2: "I can't seem to chain more than four tracks at once"): until
    t10 DL was a fixed 3/16 of the frame, and a fifth MNM F+D in a chain was left dry every block at 0.77 load.
    DL is now FXPEAK + P/16, held to 3/16 P .. 5/16 P: FXPEAK the effects' own time (finish), held at its peak and
    eased by 1/4096 a frame as the voices' TAIL is. So the effects may take up to 5/16 of the frame, but never
    more than P/16 over what they took before: the voices' guard keeps 3P/32 of the frame free over its TAIL (P/8
    until t10; owner, 2026-12-07), and the effects' time can grow by at most P/16 of it from one frame to the next,
    before TAIL has seen it: P/32 stays free even then.
    0.648-t15 (owner, 2026-12-09: "No overruns"): DL is at most FXLAST + SPARE - P/16, what the effects took in the
    last frame and that frame's spare time (dnfw.perc.guard.frame_spare), less P/16. Six REVERBs in a chain with
    six FM Tone tracks playing, or six WERP voices, ran every frame past the frame's end (0.996..1.003 of it on
    emu_fx_load's timed clock, peaks to 1.074): the voices' guard leaves only our own voices out, and it takes
    no TAIL reading over 0.7 P. The frame now keeps P/16 free: the effects give back what the last frame ran
    over that, the tracks last in the order left dry first. Below 3/16 P too, down to every track dry. Nothing
    changes while a frame leaves P/16 plus an effect's estimate over its cost free (every load the gate held
    to before: 0.904 of the frame at most), nor when either word is 0 (not measured: the runner's still clock).
    And less how much later in the frame the effects start than in the last frame: their own period (this ENTRY
    less the last) over the frame's length (PERIOD), when that is over P/64 and at most P/2 (more: an entry
    missed, not a reading). A block whose voices start notes ran the effects up to 88,000 cycles later than the
    block before, and six REVERBs with six WERP voices ran past the frame's end in that block (1.018 of it).
    Measured from the effects' own entries, not from MARK0 (a frame old where the effects run: v0.637a).
    Clobbers R8, R9, R10, R11, R12, R13."""
    if p.run:
        return
    p.comment("v0.637: the effects' budget (dnfw.mfx2.program.deadline); 0.648-t11: FXPEAK + P/16 in 3/16..5/16 P")
    gotp, bad, lo_ok, hi_ok = (p.label(x) for x in ("pgot", "pbad", "dllo", "dlhi"))
    p.e("R11 = EMUCLK;")
    p.ld(12, G.MFX_ENTRY)
    p.e("R12 = R11 - R12;", "0.648-t15: this entry less the last, the effects' own period (the cap below)")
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
    p.ld(10, L.X["fxpeak"])
    p.lsh(11, 13, -4)
    p.e("R10 = R10 + R11;", "the effects' peak + P/16")
    p.lsh(11, 13, -3)
    p.lsh(8, 13, -4)
    p.e("R11 = R11 + R8;", "3/16 P, the least")
    p.e("COMP(R10, R11);")
    p.jump("GE", lo_ok)
    p.e("R10 = PASS R11;")
    p.place(lo_ok)
    p.lsh(11, 13, -2)
    p.e("R11 = R11 + R8;", "5/16 P, the most")
    p.e("COMP(R10, R11);")
    p.jump("LE", hi_ok)
    p.e("R10 = PASS R11;")
    p.place(hi_ok)
    capped = p.label("dlcap")                  # 0.648-t15: at most FXLAST + SPARE - P/16
    p.ld(11, L.X["fxlast"])
    p.e("R11 = PASS R11;")
    p.jump("EQ", capped)                       # the effects' time never measured
    p.ld(8, G.SPARE)
    p.e("R8 = PASS R8;")
    p.jump("EQ", capped)                       # no spare time measured
    p.e("R11 = R11 + R8;", "0.648-t15: the effects' last time and the frame's spare time then")
    p.lsh(8, 13, -4)
    p.e("R11 = R11 - R8;", "less P/16")
    noshift = p.label("dlnosh")                # 0.648-t15: less how much later than last frame they start
    p.e("R8 = R12 - R13;", "the effects' period less the frame's length")
    p.lsh(9, 13, -6)
    p.e("COMP(R8, R9);")
    p.jump("LE", noshift)                      # within P/64 (or earlier): none
    p.lsh(9, 13, -1)
    p.e("COMP(R8, R9);")
    p.jump("GT", noshift)                      # over P/2: an entry missed, not a reading
    p.e("R11 = R11 - R8;", "less how much later than in the last frame the effects start")
    p.place(noshift)
    p.e("COMP(R11, R10);")
    p.jump("GE", capped)
    p.e("R10 = PASS R11;")
    p.place(capped)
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


def finish(p: Prog, L: "Layout") -> None:
    """At the exit: our effects' end, from MARK, for the next frame's POST; 0.648-t11: FXPEAK, the effects' own
    time this frame (EMUCLK - ENTRY) if over the peak, else the peak eased by 1/4096 (deadline). A reading
    that is not between 0 and P_DEFAULT is not taken. Clobbers R10, R11, R13."""
    if p.run:
        return
    take, keep = p.label("pktake"), p.label("pkkeep")
    p.e("R10 = EMUCLK;")
    p.ld(11, G.MARK)
    p.e("R11 = R10 - R11;")
    p.st(G.MFX_REL, 11)
    p.ld(11, G.MFX_ENTRY)
    p.e("R10 = R10 - R11;", "0.648-t11: the effects' own time this frame")
    p.jump("LE", keep)
    p.iconst(11, P_DEFAULT)
    p.e("COMP(R10, R11);")
    p.jump("GE", keep)
    p.st(L.X["fxlast"], 10)                    # 0.648-t15: for the next frame's cap (deadline)
    p.ld(13, L.X["fxpeak"])
    p.lsh(11, 13, -12)
    p.e("R13 = R13 - R11;", "the peak eased by 1/4096 (about 3 s)")
    p.e("COMP(R10, R13);")
    p.jump("GT", take)
    p.e("R10 = PASS R13;")
    p.place(take)
    p.st(L.X["fxpeak"], 10)
    p.place(keep)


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
    if kind in (MFILT, MDLY, MCHN, MCHN2):
        if kind == MDLY:
            _eqsrr(p, L)                    # 0.648-t18: EQF, EQG and SRR first; the delay as it was
        _run_mc(p, L, kind)
        return
    if kind == DYNAMIX:
        _run_dx(p, L)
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


def _eqsrr(p: Prog, L: Layout) -> None:
    """0.648-t18 (owner, 2026-12-11: "add EQF, EQG, and SRR for the delay parameters"; option 2): MNM DLY's EQ (EQF, F;
    EQG, G: params()' P5, P6) and SRR (page 2's A: the newest voice's frame word EDEL, rounded), the Monomachine's
    (dnfw.mfx2.mnmeqsrr), on the track's buffer before its delay; the delay (_run_mc, MNM DLY's own code) then runs
    as it did. Their code (_eqsrr_body) is its own object, mfx2e.asm in L2 at dnfw.waverider.dsp.MFX2E_L2_LOAD
    (mfx2.asm's span had 1,182 bytes left, the EQ and SRR are about 1.4 KB), a leaf subroutine called here as
    dnfw.perc.dsl's call (the return address - 1 in I12; it ends `JUMP (M14, I12)`); run mode runs the body here.
    R13 (the room), R9 (the newest voice) and I4 (its record: the delay reads DTIM there) as they were on exit.
    Clobbers R0..R12, R14, R15, I0, I1, I3, I12"""
    if p.run:
        assert not p.in_sub
        p.in_sub = True
        _eqsrr_body(p, L)
        p.in_sub = False
    else:
        from ..waverider import dsp
        ret = p.label("ret")
        p.known.clear()
        p.lines.append("      R12 = 0x0;".ljust(40) + f"// return address - 1: {ret}. - 1")
        p.e("I12 = R12;")
        p.jump_abs("", dsp.MFX2E_SW, "wr_m2e_eqs: mfx2e.asm, MNM DLY's EQ and SRR")
        p.place(ret)
    p.ld(9, L.X["pv"])
    # round 3: I4 back to the newest voice's record, as track() set it (record()): the delay reads its DTIM there
    # (_run_mc_body, record A), and the EQ and SRR's DAGs use I4. test_the_delay_reads_every_register_as_track_left_it
    p.lsh(12, 9, 9)
    p.lsh(13, 9, 5)
    p.iop(12, 12, "+", 13)
    p.lsh(13, 9, 4)
    p.iop(12, 12, "+", 13)
    p.lsh(13, 9, 2)
    p.iop(12, 12, "+", 13)
    p.iconst(11, PP.RECORDS)
    p.iop(12, 11, "+", 12)
    p.seti(4, 12, "the newest voice's record again: 0x2554b8 + 0x234 v (DTIM's, for the delay)")
    p.ld(13, L.W["room"])


def _eqsrr_body(p: Prog, L: Layout) -> None:
    """mfx2e.asm's: as MNM FILT's (v0.637), the tables' last word first, here their own: not their MAGIC (the table
    chunk not in, or not ours), nothing is done (no table read) and the delay runs as before. Then the knobs
    (mnmeqsrr.prepare) and the track's two MnM blocks of 16 (mnmeqsrr.block), in place. Calls nothing"""
    E = L.eqs

    def body():
        p.ld(9, L.X["pv"])
        _voice_frame(p)
        PP.half(p, 0, EQS_SRR_WORD, 10)
        p.iconst(12, 128)
        p.iop(9, 12, "+", 0)
        p.lsh(9, 9, -8, "SRR: the word rounded, 0..256 (held to 127 in prepare)")
        EQS.prepare(p, E, L.ch.C, 9)
        p.ld(8, L.W["buf"])
        p.st(E.C["hp"], 8)

        def half():
            p.ld(8, E.C["hp"])
            p.seti(0, 8)
            EQS.block(p, E)
            p.ld(8, E.C["hp"])
            p.iconst(12, 64)
            p.iop(8, 8, "+", 12)
            p.st(E.C["hp"], 8)
        p.loop(E.C["hn"], 2, half)
    p.iconst(12, E.magic)
    p.seti(1, 12)
    p.ldi(0, 0, 1)
    p.iconst(1, EQS.MAGIC_BITS)
    p.if_(0, "EQ", 1, body, kind="i")


def eqs_program(L: Layout) -> str:
    """0.648-t18: mfx2e.asm, wr_m2e_eqs: MNM DLY's EQ and SRR (_eqsrr_body), a leaf subroutine of mfx2.asm's
    (_eqsrr): entered with the return address - 1 in I12, mfx2.asm's modes and registers (M6 = M14 = 1, L0..L4 0,
    PEYEN off), back by `JUMP (M14, I12)`"""
    p = Prog("emit", prefix="m2e", fast=False)
    p.raw("// mfx2e.asm -- 0.648-t18: MNM DLY's EQ and SRR, the Monomachine's, before its delay. GENERATED by")
    p.raw("// dnfw.mfx2.program.eqs_program; do not edit.")
    p.raw(".SECTION/PM seg_pmco;")
    p.place("wr_m2e_eqs")
    p.in_sub = True
    _eqsrr_body(p, L)
    p.in_sub = False
    # the body ends in a loop's jump back: a NOP before the return, so the two branches' last short words do not
    # share a 48-bit fetch window (PRM 4-12/4-14, the branch target buffer; as SWAVE's, swave._sub_end). A cycle a call
    p.e("NOP;", "not two branches in one 48-bit window (PRM 4-12): the return after the jump back")
    p.e("JUMP (M14, I12);", "back to mfx2.asm")
    assert not p.subs
    return p.text()


def _run_dx(p: Prog, L: Layout) -> None:
    """0.648-t16: DYNAMIX, two MnM blocks on the track's buffer; as MNM FILT's (v0.637), the tables' last word
    first: not MAGIC (the table chunk not in, or not ours), the track stays dry and no table is read"""
    lay = L.dx

    def blocks():
        p.ld(8, L.W["buf"])
        p.seti(0, 8)
        p.call(f"blk{DYNAMIX}", lambda: DX.block(p, lay))
        p.ld(8, L.W["buf"])
        p.iconst(12, 64)
        p.iop(8, 8, "+", 12)
        p.seti(0, 8)
        p.call(f"blk{DYNAMIX}", lambda: DX.block(p, lay))
    p.iconst(12, lay.magic)
    p.seti(1, 12)
    p.ldi(0, 0, 1)
    p.iconst(1, DX.MAGIC_BITS)
    p.if_(0, "EQ", 1, blocks, kind="i")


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
    p.if_(0, "EQ", 1, lambda: _run_mc_body(p, L, MCHN if kind == MCHN2 else kind), kind="i")


def _voice_frame(p: Prog) -> None:
    """R10 = 146 v, the voice's words in the frame (R9 the voice). Clobbers R11"""
    p.lsh(10, 9, 7)
    p.lsh(11, 9, 4)
    p.iop(10, 10, "+", 11)
    p.lsh(11, 9, 1)
    p.iop(10, 10, "+", 11, "146 v: the voice's words in the frame")


def _chain_knobs(p: Prog, L: Layout) -> None:
    """v0.638, MCHN: its delay's knobs from page 2 into C D0..D4 (floats 0..127, as dly_prepare reads
    P0..P4): DTIM the envelope's delay, DFB key tracking, DBAS 0, DWID 127; DSND from PING and the send S
    (v0.645: F, 0..127; the chip's DSND is bipolar about 64, its send (|DSND - 64| / 64)^2): PING OFF (the image
    kept) 64 - 64 S / 127, ON (ping-pong) 64 + 63 S / 127, each made from 127 - S so that S 127 gives v0.638's 0
    and 127 exactly. R9 the voice. Clobbers R0, R1, R2, R10, R11, R12, I1"""
    C = L.mc.C
    _voice_frame(p)
    for word, cell in ((CHAIN_DTIM, "D0"), (CHAIN_DFB, "D2")):
        PP.half(p, 0, word, 10)
        # Retain raw lock precision until the MnM DSP table lookup.
        if word == CHAIN_DTIM:
            p.iconst(12, -8)
            p.float_(0, 0, 12)
            p.fconst(1, 127.0)
            p.fop(0, 0, "MIN", 1)
        else:
            p.lsh(0, 0, -8)
            p.iconst(12, 127)
            p.iop(0, 0, "MIN", 12)
            p.iconst(12, 0)
            p.float_(0, 0, 12)
        p.st(C[cell], 0)
    # Type 13 retains its original magnitude and ping-pong lock IDs. Type
    # 14 has a signed send plus independent cutoff/resonance on page two.
    def v2():
        for off, cell in ((CHAIN_DSND, "D1"), (CHAIN_PING, "cutoff"), (318, "resonance")):
            PP.half(p, 0, off, 10)
            p.lsh(0, 0, -8)
            p.iconst(12, 254 if cell == "cutoff" else 127)
            p.iop(0, 0, "MIN", 12)
            if cell == "D1":
                p.iconst(12, 0)
                p.float_(0, 0, 12)
            p.st(C[cell], 0)
    def v1():
        _legacy_send(p, C)
    p.ldi(8, MC.S["kind"], 2)
    p.iconst(12, MCHN2)
    p.if_(8, "EQ", 12, v2, v1, kind="i")
    p.fconst(0, 0.0)
    p.st(C["D3"], 0)
    p.fconst(0, 127.0)
    p.st(C["D4"], 0)


def _legacy_send(p, C):
    PP.half(p, 2, CHAIN_PING, 10)
    p.lsh(2, 2, -8, "PING: 0 OFF")
    PP.half(p, 0, CHAIN_DSND, 10)
    p.lsh(0, 0, -8)
    p.iconst(12, 127)
    p.iop(0, 0, "MIN", 12)
    p.iop(0, 12, "-", 0, "127 - DSND")
    p.iconst(12, 0)
    p.float_(0, 0, 12)

    def ping():
        p.fconst(1, 63.0 / 127.0)
        p.fop(0, 0, "*", 1)
        p.fconst(1, 127.0)
        p.fop(0, 1, "-", 0, "64 + 63 S / 127")

    def kept():
        p.fconst(1, 64.0 / 127.0)
        p.fop(0, 0, "*", 1, "64 - 64 S / 127")
    p.ifz(2, "NE", ping, kept)
    p.st(C["D1"], 0)


def _inp_chain(p: Prog, L: Layout) -> None:
    """v0.645, MCHN's INP (page 2's E, the frame's 320, 0..127): the carrier's lanes (W buf) x (1 + INP /
    127)^2 before the filter: 0 leaves them untouched (every MNM F+D sound before this: BASE 0), 127 x4 (+12
    dB, the other effects' INP's top). R9 is loaded with the newest voice (X pv). Clobbers R0, R1, R2, R8,
    R9, R10, R11, R12, I1"""
    W = L.W
    p.ld(9, L.X["pv"])
    _voice_frame(p)
    PP.half(p, 0, CHAIN_INP, 10)
    p.lsh(0, 0, -8)
    p.iconst(12, 127)
    p.iop(0, 0, "MIN", 12)

    def scale():
        p.iconst(12, 0)
        p.float_(0, 0, 12)
        p.fconst(1, 1.0 / 127.0)
        p.fop(0, 0, "*", 1)
        p.fconst(1, 1.0)
        p.fop(0, 0, "+", 1)
        p.fop(0, 0, "*", 0, "(1 + INP / 127)^2")
        p.ld(8, W["buf"])
        p.seti(1, 8, "the carrier's lanes, L then R")

        def one():
            p.ldi(2, 0, 1)
            p.fop(2, 2, "*", 0)
            p.stpost(1, 2)
        p.loop_r(10, 64, one, one=12)
    p.ifz(0, "NE", scale)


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
    if kind == MDLY:
        # The stock unpacker writes the unsigned wire word / 32512 at record A.
        # Recover its 8.8 value before DTIM rounds to a ROM row.
        p.ldi(0, R_CELLS[0] // 4, 4)
        p.fconst(1, 32512.0)
        p.fop(0, 0, "*", 1)
        p.fop(0, 0, "MIN", 1)
        p.fix_by(0, 0, 10)                      # R10 still holds the zero frame offset
        p.iconst(12, -8)
        p.float_(0, 0, 12)
        p.st(C["P0"], 0)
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

    shared_chain = p.label("shared_chain")
    track_end = p.label("track_end")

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
            def run_effect():
                p.ld(13, W["room"])
                if not p.run and kind in (MCHN, MCHN2):
                    p.jump("", shared_chain)
                else:
                    _run(p, L, kind)
            in_time(p, kind, run_effect)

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
                # v0.644: INP (H) scales what goes in (_inp) on the Monomachine's four FX machines (kinds up to
                # REVERB) and on MNM DLY (its H was unused); MNM FILT and MNM F+D keep H as WOFS
                p.ld(8, W["kind"])
                p.iconst(0, 0)
                p.iconst(12, REVERB)
                p.if_(8, "LE", 12, lambda: p.iconst(0, 1), kind="i")
                p.iconst(12, MDLY)
                p.if_(8, "EQ", 12, lambda: p.iconst(0, 1), kind="i")
                p.ifz(0, "NE", lambda: _inp(p, L))
                # v0.645: MNM F+D's INP, its own (page 2's E). 0.648-t16: MNM F+D's only (MCHN..MCHN2): DYNAMIX's
                # INP is its own (dnfw.mfx2.dynamix: the Monomachine's x 4 INP^2, on its dry side too)
                p.ld(8, W["kind"])
                p.iconst(12, MCHN)
                p.iconst(13, MCHN2)
                p.if_(8, "GE", 12, lambda: p.if_(8, "LE", 13, lambda: _inp_chain(p, L), kind="i"), kind="i")
                p.ld(9, L.X["pv"])
            p.if_(8, "GE", 12, lambda: p.if_(8, "LE", 13, maybe, kind="i"), kind="i")
        p.ld(8, W["kind"])
        p.iconst(12, OURS[i])
        p.if_(8, "EQ", 12, lambda: ours(OURS[i]), lambda: dispatch(i + 1), kind="i")
    dispatch(0)
    if not p.run:
        # Both chain variants leave the same track state and room pointer.
        # Their individual admission checks have already run before this branch.
        p.jump("", track_end)
        p.place(shared_chain)
        _run(p, L, MCHN)
        p.place(track_end)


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
        p.loop_r(10, 16, lambda: p.stpost(1, 0), one=12, fast=True)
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
    p.loop(X["k"], 16, voice, fast=True)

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
    p.loop(X["k"], 16, carrier, fast=True)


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
    p.loop_r(10, 16, lambda: p.stpost(1, 0), one=12, fast=True)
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
            p.loop(X["k"], 16, place, fast=True)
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
                # R14/R15 survive every target check below. Scan the same
                # ascending bits without rebuilding a variable shift per bit.
                p.ld(15, X["tm"])

                def target():
                    p.iconst(12, 1)
                    p.iop(4, 15, "AND", 12)

                    def bit():
                        p.iconst(8, 16)
                        p.iop(8, 8, "-", 14)
                        p.st(X["u"], 8)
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
                    p.lsh(15, 15, -1)
                p.loop_r(14, 16, target, fast=True)
                p.iconst(0, 16)
                p.st(X["u"], 0)
                p.iconst(0, 0)
                p.st(X["j"], 0)
            p.ld(8, X["tm"])
            p.ifz(8, "NE", lambda: p.ifz(4, "NE", some))
            p.ld(8, X["t"])
            p.iconst(12, 1)
            p.iop(8, 8, "+", 12)
            p.st(X["t"], 8)
        p.loop(X["k"], 16, one, fast=True)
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
        p.st(X["reverb_amp"], 0)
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
    p.st(X["reverb_seen"], 0)
    p.st(X["t"], 0)
    if L.ready is not None:
        from ..sampler import machines as _SM
        p.ld(0, L.ready)
        p.iconst(1, _SM.TABLE_MAGIC)
        p.if_(0, "EQ", 1, lambda: _effects_scan(p, L), kind="i")
    else:
        _effects_scan(p, L)
    # T19. Keep T8's scratch offsets. A note on the *receiving FX track*
    # selects stock ADSR until disconnection, effect change or hard stop.
    # A note on a source or a non-FX recipient never latches a carrier.
    p.ld(0, X["reverb_amp"])
    p.ld(1, X["reverb_seen"])                  # tracks with unchanged FLTR
    p.iop(0, 0, "AND", 1)
    p.ld(1, X["trgm"])
    p.iop(0, 0, "OR", 1)
    for key in ("fxm", "inm"):
        p.ld(1, X[key])
        p.iop(0, 0, "AND", 1)
    p.st(X["reverb_amp"], 0)


def _effects_scan(p: Prog, L: Layout) -> None:
    A, X = L.A, L.X
    # These IDs are contiguous except for RINGMOD, which runs in the other
    # pass. Fail generation if another machine makes the range test invalid.
    assert OURS == tuple(k for k in range(CHORUS, LAST + 1) if k != RINGMOD)

    def one():
        p.ld(8, X["t"])
        _at(p, 1, A["NEW"], 8)
        p.ldi(9, 0, 1)
        p.iconst(12, 16)

        def voiced():
            p.iop(10, 9, "+", 9)
            PP.half(p, 2, FILTER_WORD, 10)
            p.ld(8, X["t"])
            p.iconst(4, 1)
            _sh(p, 4, 4, 8)

            def mark(key):
                p.ld(0, X[key])
                p.iop(0, 0, "OR", 4)
                p.st(X[key], 0)

            def routed_fx():
                _at(p, 1, X["amp_kind0"], 8)
                p.ldi(1, 0, 1)
                p.sti(0, 1, 2)
                p.if_(2, "EQ", 1, lambda: mark("reverb_seen"), kind="i")
            p.ld(0, X["fxm"])
            p.iop(0, 0, "AND", 4)
            p.ifz(0, "NE", routed_fx)

            def in_range():
                p.iconst(12, RINGMOD)
                p.if_(2, "NE", 12, lambda: mark("effm"), kind="i")

            def above_stock():
                p.iconst(12, LAST)
                p.if_(2, "LE", 12, in_range, kind="i")
            p.iconst(12, CHORUS)
            p.if_(2, "GE", 12, above_stock, kind="i")
        p.if_(9, "LT", 12, voiced, kind="i")
        p.ld(8, X["t"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["t"], 8)
    p.loop(X["k"], 16, one, fast=True)


def _carrier_first(p: Prog, L: Layout) -> None:
    """0.648-t13 (owner, 2026-12-07: "no matter the attack and release status, a routed track will click";
    "Happens on a trigger"): the carrier's (X c) own flags, before any other voice is summed onto it. Its
    lanes faded if it is flagged (stock's fade of a retriggered voice), its mono block too, and its flags
    cleared. Until T12 this ran when the voice loop reached the carrier, so every voice of a lower number
    was already in its lanes and was faded with it: the track's other notes dipped to nothing for one block
    (0.67 ms), a click on each trig that retriggered the carrier while they rang. Only the carrier's own old
    note fades now, as stock fades it. The same operations as before, on X c in place of X v. X c is always
    one of the track's voices here: frame() gathers only a track with voices (OWN t nonzero), and _voices
    keeps CAR t while it is the track's, else makes it NEW t, the track's newest voice.
    R9 is loaded with X c once: no helper below writes R9 (_byte: R1 R12 R13 I1 and its Rd, R0 here; _lanes and
    _at: R12 R13; _fade: R0 R2 R4 R10 R12 Ii; _clear_byte: R0 R1 R12 R13 I1), so T12's five reloads of the same
    word (30 bytes of the DSP upload) are left out. Clobbers R0, R1, R2, R4, R9, R10, R12, R13, I1"""
    X = L.X

    def faded():
        _lanes(p, 1, 9)
        _fade(p, 1, FADE_A)
    p.ld(9, X["c"])
    _byte(p, 0, FLAG_A, 9)
    p.ifz(0, "NE", faded)
    _byte(p, 0, FLAG_A, 9)

    def mono():
        _at(p, 1, VOICE_BLOCKS, 9)
        p.ldi(0, 0, 1)
        p.seti(1, 0)
        _fade(p, 1, FADE_B, stride_r=None)
        _clear_byte(p, FLAG_A, 9)
    p.ifz(0, "NE", mono)
    _clear_byte(p, FLAG_S, 9)


def _gather(p: Prog, L: Layout) -> None:
    """Pass 1, track X t (involved: an effect, routed, routed to). Its flagged voices' blocks are faded as
    stock's sums would fade them, the carrier's also in its mono block, and its flags cleared: its lanes
    are about to hold the whole track, which stock must not fade. X full (an effect or a route out): every
    other voice of the track summed onto the carrier, and its lanes zeroed. 0.648-t13: the carrier's own
    flags first (_carrier_first), before the loop sums any voice onto it"""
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
    _carrier_first(p, L)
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
                    p.loop_r(10, 64, add, one=12, fast=True)
                p.ld(2, X["full"])
                p.ifz(2, "NE", summed)
            p.if_(9, "NE", 8, other, kind="i")          # 0.648-t13: the carrier's flags already done

        def fx_voice():                          # v0.640: its mono block zeroed every block, after use
            p.ld(9, X["v"])                      # (nothing renders the FX machine: what a type before it
            _at(p, 1, PP.BUFFERS, 9)             # left there would go round); v0.642: its lanes kept, the
            p.ldi(0, 0, 1)                       # routed audio its chain made of last block's INJ, and it
            p.seti(1, 0)                         # is summed onto the carrier as any voice of the track
            p.iconst(0, 0)
            p.loop_r(10, 32, lambda: p.stpost(1, 0), one=12, fast=True)
            mine()

        def either():
            p.ld(0, X["isfx"])
            p.ifz(0, "NE", fx_voice, mine)
        p.ifz(4, "NE", either)
        p.ld(8, X["v"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["v"], 8)
    _gather_owned(p, L, voice)


def _gather_owned(p: Prog, L: Layout, voice) -> None:
    """A single owner is the carrier. Its flags were already processed by
    _carrier_first. There is no other lane to sum. Retain the FX mono
    clear and leave both loop counters as the full scan would."""
    X = L.X
    p.ld(8, X["seen"])
    p.ipass(9, 8)
    p.dec(9)
    p.iop(0, 8, "AND", 9)

    def single():
        def clear():
            p.ld(9, X["c"])
            _at(p, 1, PP.BUFFERS, 9)
            p.ldi(0, 0, 1)
            p.seti(1, 0)
            p.iconst(0, 0)
            p.loop_r(10, 32, lambda: p.stpost(1, 0), fast=True)
        p.ld(0, X["isfx"])
        p.ifz(0, "NE", clear)
        p.iconst(0, 16)
        p.st(X["v"], 0)
        p.iconst(0, 0)
        p.st(X["i"], 0)
    # frame calls _gather only when OWN is nonzero.
    p.ifz(0, "EQ", single, lambda: p.loop(X["i"], 16, voice, fast=True))


def _guard(p: Prog, L: Layout, reset: bool) -> None:
    """the carrier's lanes (X c) once we have written them: any word not finite, or of 16 and more (the
    lanes carry about 0.1 a voice), and the lanes are zeroed (and with RESET the track's effect starts
    again, its lines cleared first) and counted: nothing non-finite ever reaches stock's mix and sends"""
    X = L.X
    p.ld(8, X["c"])
    _lanes(p, 1, 8)
    p.iconst(2, 0)
    # 0.648-t11 (owner: "Yes, margin + speedups"): the largest exponent byte as the largest (w AND 0x7FFFFFFF),
    # shifted once after the loop: x >> 23 is monotone on 0..2^31-1, so max((w >> 23) AND 0xFF) = (max(w AND
    # 0x7FFFFFFF)) >> 23, the same byte for every word (zeros, denormals, infinities, NaNs). One instruction less a word
    p.iconst(13, 0x7FFFFFFF)

    def one():
        p.ldpost(0, 1)
        p.iop(0, 0, "AND", 13)
        p.iop(2, 2, "MAX", 0)
    p.loop_r(10, 64, one, one=12, fast=True)
    p.lsh(2, 2, -23)
    p.iconst(12, 0x83)

    def blown():
        p.ld(8, X["c"])
        _lanes(p, 1, 8)
        p.iconst(0, 0)
        p.loop_r(10, 64, lambda: p.stpost(1, 0), one=12, fast=True)
        if reset:
            p.ld(9, X["t"])
            _at(p, 2, L.state, 9, 8)
            p.iconst(0, 0)
            p.sti(0, 2, 0)
        p.ld(8, X["nblown"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["nblown"], 8)
        p.iconst(2, 0, "the cleared output's largest exponent")
    p.if_(2, "GE", 12, blown, kind="i")


def _scan(p: Prog, L: Layout, d: int) -> None:
    """Rd = the largest exponent byte over the carrier's (X c) 64 lane words: 0 when every one is zero (or
    denormal). Clobbers R0, R10, R12, R13, I1"""
    X = L.X
    p.ld(8, X["c"])
    _lanes(p, 1, 8)
    p.iconst(d, 0)
    # 0.648-t11 (owner: "Yes, margin + speedups"): the largest exponent byte as the largest (w AND 0x7FFFFFFF),
    # shifted once after the loop: x >> 23 is monotone on 0..2^31-1, so max((w >> 23) AND 0xFF) = (max(w AND
    # 0x7FFFFFFF)) >> 23, the same byte for every word (zeros, denormals, infinities, NaNs). One instruction less a word
    p.iconst(13, 0x7FFFFFFF)

    def one():
        p.ldpost(0, 1)
        p.iop(0, 0, "AND", 13)
        p.iop(d, d, "MAX", 0)
    p.loop_r(10, 64, one, one=12, fast=True)
    p.lsh(d, d, -23)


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


def _inj(p: Prog, L: Layout, i: int, ru: int) -> None:
    """Ii = track Ru's 32-float injection block. Clobbers R12, R13."""
    p.lsh(13, ru, INJ_SHIFT)
    p.iconst(12, INJ_BASE)
    p.iop(13, 12, "+", 13)
    p.seti(i, 13)


def _hop_gain(p: Prog, d: int, ru: int) -> None:
    """v0.643: Fd = 0.5 / LANE_LEVEL / max(VOICE Ru's VOL gain, VOL_FLOOR) (v0.645: / CHAIN_GAIN), what a source's (L + R) is
    multiplied by on its way into a target's INJ: the lanes back to a voice's units, and the VOL of the voice
    it goes into undone (that voice's chain multiplies by it again). v0.644: Ru is that voice (the records
    are per voice slot); v0.643 passed the track. 1 / x is a guess on the bits, then three Newton steps
    (y (2 - x y)): all in float ops, so the model is the core's to the bit. Clobbers R0, R2, R5, R6, R12,
    R13, I1"""
    p.lsh(13, ru, 9)
    p.lsh(12, ru, 5)
    p.iop(13, 12, "+", 13)
    p.lsh(12, ru, 4)
    p.iop(13, 12, "+", 13)
    p.lsh(12, ru, 2)
    p.iop(13, 12, "+", 13, "0x234 v: the voice's record (v0.644: the voice, not the track)")
    p.iconst(12, TRACKS + TRACK_VOL)
    p.iop(13, 12, "+", 13)
    p.seti(1, 13)
    p.ldi(0, 0, 1, "its VOL gain")
    p.fconst(2, VOL_FLOOR)
    p.fop(0, 0, "MAX", 2)
    p.iconst(12, RECIP_SEED)
    p.iop(2, 12, "-", 0, "1 / VOL, a first guess")
    p.fconst(6, 2.0)
    for _ in range(3):
        p.fop(5, 0, "*", 2)
        p.fop(5, 6, "-", 5)
        p.fop(2, 2, "*", 5, "y (2 - x y)")
    p.fconst(5, 0.5 / LANE_LEVEL / CHAIN_GAIN, "v0.645: and the chain's own fixed gain")
    p.fop(d, 2, "*", 5)


def _bit(p: Prog, d: int, addr: int, rx: int) -> None:
    """Rd = bit Rx of the word at ADDR. Clobbers R5, R12"""
    p.ld(d, addr)
    p.iconst(12, 0)
    p.iop(5, 12, "-", rx)
    _sh(p, d, d, 5)
    p.iconst(12, 1)
    p.iop(d, d, "AND", 12)


def _route_out(p: Prog, L: Layout) -> None:
    """v0.642 (owner, 2026-11-25: "The routed audio needs to join before the chain. That way, it shares the
    effects on the track it's routed to. Pre"): X t's carrier (X c, after its effect) into target X u's INJ,
    mono ((L + R) / 2 over the lanes' scale: a voice's own units), added to what other sources gave it this
    block; next block, before the voices' chain, inject() adds INJ into the target's voice (X injv u): its
    newest, if that has had a note for it since it came to the track (X vt: a voice moved by a VOICES change
    still has its old track's pan, envelopes and level until it plays for the new one). Until then the target
    gets nothing (its own amp would be its old track's). v0.643: divided by the target's VOL gain (_hop_gain),
    so a hop gives back what came in. The source is heard only through its targets (its lanes zeroed in our
    pass, _route_all)"""
    A, X = L.A, L.X
    p.ld(8, X["u"])
    _at(p, 1, A["NEW"], 8)
    p.ldi(9, 0, 1, "the target's newest voice")
    p.iconst(12, NONE)

    def voiced():
        _at(p, 1, X["vt0"], 9)
        p.ldi(0, 0, 1, "the track its last note was for, + 1")
        p.ld(8, X["u"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)

        def fresh():
            p.ld(8, X["u"])
            _at(p, 1, X["injv0"], 8)
            p.sti(0, 1, 9, "the voice it goes into")
            _bit(p, 0, X["injm"], 8)

            # The first contribution previously cleared INJ, then read each zero
            # straight back. R7 keeps this flag across _hop_gain; +0 remains an
            # explicit float operation, including its signed-zero behavior.
            p.ipass(7, 0)
            # v0.644: the gain undoes the VOL of the voice the block goes into (R9, the target's newest voice,
            # kept since it was loaded above), whose chain applies it. v0.643 read the record at the TRACK's
            # number: the DSP's records are per voice slot (0x2554b8 + 0x234 v, as record() reads them), so on
            # the unit, where a track's voice need not be the one with its number, each hop undid another
            # voice's VOL (and the tests, every track on the voice of its own number, could not see it)
            _hop_gain(p, 4, 9)
            p.ld(8, X["c"])
            _lanes(p, 1, 8)
            p.ld(8, X["u"])
            _inj(p, L, 3, 8)

            def add(first):
                def one():
                    p.ldi(2, 32, 1, "R")
                    p.ldpost(0, 1, "L")
                    p.fop(0, 0, "+", 2)
                    p.fop(0, 0, "*", 4)
                    if not first:
                        p.ldi(2, 0, 3)
                    p.fop(0, 0, "+", 7 if first else 2)
                    p.stpost(3, 0)
                p.loop_r(10, 32, one, one=12, fast=True)
            p.ifz(7, "EQ", lambda: add(True), lambda: add(False))
            p.ld(8, X["u"])
            p.iconst(1, 1)
            _sh(p, 1, 1, 8)
            p.ld(0, X["injm"])
            p.iop(0, 0, "OR", 1)
            p.st(X["injm"], 0)
        p.if_(0, "EQ", 8, fresh, kind="i")
    p.if_(9, "LT", 12, voiced, kind="i")


def _route_all(p: Prog, L: Layout) -> None:
    """X t's carrier into each of its targets (TGT t), then its lanes zeroed here, before stock's FX sends
    read them: v0.643 (owner, 2026-11-26: "master fx should affect the last track in the routing chain";
    only the last track feeds it): a source sends nothing to the delay, reverb or chorus, and the last track's
    sends take everything that reached it (v0.642 zeroed them after the sends, so each source fed them at its
    own levels). Still marked for zero_program (X zmask), which finds them zero"""
    A, X = L.A, L.X
    # R14/R15 are not used by _route_out or its callees. Traverse the same
    # ascending target bits once; keep the source mask out of repeated loads.
    p.ld(9, X["t"])
    _at(p, 1, A["TGT"], 9)
    p.ldi(15, 0, 1)
    def target():
        p.iconst(12, 1)
        p.iop(4, 15, "AND", 12)
        def out():
            p.iconst(8, 16)
            p.iop(8, 8, "-", 14)
            p.st(X["u"], 8)
            p.ld(8, X["nrt"])
            p.inc(8)
            p.st(X["nrt"], 8)
            _route_out(p, L)
        p.ifz(4, "NE", out)
        p.lsh(15, 15, -1)
    p.loop_r(14, 16, target, fast=True)
    # Preserve the original completed-loop scratch values.
    p.iconst(0, 16)
    p.st(X["u"], 0)
    p.iconst(0, 0)
    p.st(X["j"], 0)
    p.ld(8, X["c"])
    _lanes(p, 1, 8)
    p.iconst(0, 0)
    p.loop_r(10, 64, lambda: p.stpost(1, 0), one=12, fast=True)
    p.ld(8, X["c"])
    p.iconst(1, 1)
    _sh(p, 1, 1, 8)
    p.ld(0, X["zmask"])
    p.iop(0, 0, "OR", 1)
    p.st(X["zmask"], 0, "its carrier: zeroed here, before stock's sends (zero_program finds it zero)")


def _sig(p: Prog) -> None:
    """R8, R9 = the 32 words at I1: their sum and the sum of the running sums (a Fletcher pair, as integers).
    Clobbers R0, R10, R12, I1"""
    p.iconst(8, 0)
    p.iconst(9, 0)

    def one():
        p.ldpost(0, 1)
        p.iop(8, 8, "+", 0)
        p.iop(9, 9, "+", 8)
    p.loop_r(10, 32, one, one=12, fast=True)     # 0.648-t10: the count by Rn = Rn - 1 (bit-exact)


# After summation the voice compensation in _hop_gain can push a legal FX
# send over the injection limit. A single word at 64 would lose the entire
# transfer. Only that case gets a common gain on its 32 samples. Invalid
# blocks stay invalid for inject(). Keep the original guard independent.
_FX_FEED_WILD = 0x49000000  # 2**19, above the largest legal compensated sum
assert 16 * 16 / (LANE_LEVEL * CHAIN_GAIN * VOL_FLOOR) < 2**19


def _finish_fx_feed(p: Prog, L: Layout) -> None:
    """R8 is the destination. Leave in-range transfers and nonfinite data untouched."""
    _inj(p, L, 1, 8)
    p.iconst(13, 0x7FFFFFFF)
    p.iconst(2, 0)

    def peak():
        p.ldpost(0, 1, "T24 completed FX send")
        p.iop(0, 0, "AND", 13)
        p.iop(2, 2, "MAX", 0)

    p.loop_r(10, 32, peak, one=12, fast=True)
    p.iconst(1, INJ_LIMIT << 23)

    def over():
        p.iconst(3, _FX_FEED_WILD)

        def scale():
            # The same reciprocal refinement as _hop_gain. Leave 16 binary32
            # steps below 64 for rounding in the reciprocal and multiplies.
            p.iconst(12, RECIP_SEED)
            p.iop(4, 12, "-", 2)
            p.fconst(6, 2.0)
            for _ in range(3):
                p.fop(5, 2, "*", 4)
                p.fop(5, 6, "-", 5)
                p.fop(4, 4, "*", 5)
            p.fconst(5, 64.0 - 2**-14)
            p.fop(4, 4, "*", 5)
            _inj(p, L, 1, 8)

            def apply():
                p.ldpost(0, 1)
                p.fop(0, 0, "*", 4)
                p.sti(-1, 1, 0)

            p.loop_r(10, 32, apply, one=12, fast=True)

        p.if_(2, "LT", 3, scale, kind="i")

    p.if_(2, "GE", 1, over, kind="i")


def _signatures(p: Prog, L: Layout) -> None:
    """v0.642, the end of our pass: each voice given a block next block (X injm, injv), its mono block as we
    leave it (sa, sb). A voice that renders nothing (the FX machine, MIDI, PERC before its tables) still has
    it at the next ping (the SHARC runner, 2026-11-25: stock's voices render every block, those do not; the
    chain and the scatter run on every voice): inject() then zeroes it before the add, so nothing goes round"""
    X = L.X
    p.iconst(0, 0)
    p.st(X["t"], 0)

    def one():
        p.ld(8, X["t"])
        _bit(p, 0, X["injm"], 8)

        def sign():
            p.ld(8, X["t"])

            def measured():
                _at(p, 1, X["injv0"], 8)
                p.ldi(9, 0, 1)
                _at(p, 1, PP.BUFFERS, 9)
                p.ldi(0, 0, 1)
                p.seti(1, 0, "its mono block")
                _sig(p)
            # _gather clears PP.BUFFERS for every owned voice on an FX
            # track. NEW is one of those owners; subsequent mono fades
            # multiply by positive factors, and pass 2 never writes mono.
            # This holds even when VOICE_BLOCKS points somewhere else.
            # (0.648-t13: the carrier's mono fade now comes before the
            # loop's clearing, so the clearing is last: still zero.)
            # Non-FX recipients still need the ordinary sample signature.
            _bit(p, 0, X["fxm"], 8)

            def fx_feed():
                _finish_fx_feed(p, L)
                p.iconst(8, 0)
                p.iconst(9, 0)

            p.ifz(0, "NE", fx_feed, measured)
            p.ld(11, X["t"])
            _at(p, 1, X["sa0"], 11)
            p.sti(0, 1, 8)
            _at(p, 1, X["sb0"], 11)
            p.sti(0, 1, 9)
        p.ifz(0, "NE", sign)
        p.ld(8, X["t"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["t"], 8)
    p.loop(X["k"], 16, one, fast=True)


# v0.645 (owner, 2026-11-27: "When a track is routed to FX, mute its direct output immediately and pass its audio to
# the destination ... before another trig occurs"): each voice's amp (engine 0x241298 + 0x13508 + 0x2c v, eleven
# words: [3] its sustain level, [7] its stage (5 idle, 2 attack, 1 decay to the sustain), [10] its level, negated;
# read in the SHARC runner, 2026-11-27: 2 then 1 after a note, the level -0.36, -0.72, -0.9998 and on toward -0.756,
# the init sound's sustain). On the FX machine's voice routed audio was the amp's: silent once its note was let go,
# cut back to the attack by each of its trigs (a dip a trig: the voice a note moved to starts from nothing). The
# FX machine renders nothing of its own: its amp is now held open, at its sustain, while routed audio comes into
# it (written each block after the stock setup, before the chain: _amp_hold, from inject)
AMP_STATE = 0x2547A0
AMP_HOLD = ((3, 0x3F800000), (7, 1), (10, 0xBF800000))     # sustain 1, decay to it, at it
AMP_IDLE_STAGE = 5


def _amp_address(p: Prog) -> None:
    """I1 points to the stock envelope of voice R9. Clobbers R12, R13."""
    p.lsh(13, 9, 5)
    p.lsh(12, 9, 3)
    p.iop(13, 13, "+", 12)
    p.lsh(12, 9, 2)
    p.iop(13, 13, "+", 12, "0x2c v")
    p.iconst(12, AMP_STATE)
    p.iop(13, 12, "+", 13)
    p.seti(1, 13)


def _amp_hold(p: Prog, L: Layout) -> None:
    """Let this FX carrier pass routed audio through the stock amp for this block."""
    _amp_address(p)
    _at(p, 3, L.X["amp_sustain0"], 9)
    p.ldi(0, 3, 1)
    p.sti(0, 3, 0)
    for k, w in AMP_HOLD:
        p.iconst(0, w)
        p.sti(k, 1, 0)
    p.iconst(0, 1)
    _sh(p, 0, 0, 9)
    p.ld(8, L.X["amp_mask"])
    p.iop(8, 8, "OR", 0)
    p.st(L.X["amp_mask"], 8)


def _fx_amp(p: Prog, L: Layout) -> None:
    """Stock owns a triggered FX envelope, including the first attack and
    silence after release. Automatic routes keep their open carrier."""
    p.ld(8, L.X["ju"])
    _bit(p, 0, L.X["reverb_amp"], 8)
    p.ipass(4, 0)
    # Injection precedes _voices. Check this voice's own note immediately.
    p.iconst(12, 16)
    p.iop(10, 9, "+", 12)
    _bit(p, 0, PP.TRIG_WORD, 10)
    p.iop(0, 0, "OR", 4)
    p.ifz(0, "EQ", lambda: _amp_hold(p, L))


def _close_fx_amps(p: Prog, L: Layout) -> None:
    """An FX carrier has no oscillator. Once its routed audio has passed the stock
    chain, return its sustain parameter and leave its voice idle. Restoring an
    earlier envelope level here can resurrect a note released while routed."""
    p.ld(8, L.X["amp_mask"])

    def some():
        p.iconst(9, 0)

        def voice():
            p.iconst(12, 1)
            p.iop(0, 8, "AND", 12)

            def close():
                _amp_address(p)
                _at(p, 3, L.X["amp_sustain0"], 9)
                p.ldi(0, 0, 3)
                p.sti(3, 1, 0)
                p.iconst(0, AMP_IDLE_STAGE)
                p.sti(7, 1, 0)
                p.iconst(0, 0)
                p.sti(10, 1, 0)
            p.ifz(0, "NE", close)
            p.lsh(8, 8, -1)
            p.iconst(12, 1)
            p.iop(9, 9, "+", 12)
        p.loop_r(10, 16, voice, fast=True)
        p.iconst(0, 0)
        p.st(L.X["amp_mask"], 0)
    p.ifz(8, "NE", some)


def inject(p: Prog, L: Layout) -> None:
    """v0.642: at ping.asm's start (dnfw.mfx.program.frame): inside the voices' call (0x1c8ef1), every voice
    rendered, before their chain (filter, BASE/WDTH, amp, overdrive), the scatter (pan, level) and the sends.
    For each track given a block last block (X injm): its INJ added into its voice's mono block (X injv), so
    what is routed in goes through the target's own chain and then its effect, as its own voice does; one
    block (32 samples, 0.67 ms) a hop. Not added: when the voice is no longer the track's (ROUTE16), or INJ
    holds a word of 64 and more or not finite. A block our pass left as it is (no render since: X sa, sb) is
    zeroed first. Then X injm = 0 (a block is injected once, whatever runs after). Uses R0..R13, I1, I3 (ping's
    registers are PERC's, saved at 0x2dde00)"""
    from ..sampler import machines as SM, stereo as ST
    X = L.X
    p.ld(0, X["injm"])

    def some():
        p.iconst(0, 0)
        p.st(X["ju"], 0)

        def one():
            p.ld(8, X["ju"])
            _bit(p, 0, X["injm"], 8)

            def go():
                p.ld(8, X["ju"])
                _at(p, 1, X["injv0"], 8)
                p.ldi(9, 0, 1)
                p.st(X["jv"], 9)
                _route_of(p, 8, 9)
                p.ld(9, X["ju"])

                def same():
                    p.ld(9, X["jv"])
                    if SM.STEREO:
                        ST.find_slot(p, 9)
                        p.st(ST.INJ_SLOT, 0)
                    _at(p, 1, PP.BUFFERS, 9)
                    p.ldi(0, 0, 1)
                    p.st(X["jp"], 0, "the voice's mono block")
                    p.seti(1, 0)
                    _sig(p)
                    p.ld(11, X["ju"])
                    _at(p, 1, X["sa0"], 11)
                    p.ldi(0, 0, 1)
                    _at(p, 1, X["sb0"], 11)
                    p.ldi(1, 0, 1)

                    def count(word):
                        p.ld(8, X[word])
                        p.iconst(12, 1)
                        p.iop(8, 8, "+", 12)
                        p.st(X[word], 8)

                    def fx_amp_after_add():
                        # v0.645: into an FX machine's voice: its amp held open (_amp_hold)
                        p.ld(9, X["jv"])
                        PP.raw_type(p, 2)
                        p.iconst(12, FX_TYPE)
                        p.ld(9, X["jv"])
                        p.if_(2, "EQ", 12, lambda: _fx_amp(p, L), kind="i")

                    def stale():
                        # 0.648-t10: a stale block (no render since our pass left it) was zeroed (32 writes),
                        # INJ scanned (32 reads), then read back as zeros and INJ added (64 reads, 32 writes):
                        # 160 DDR words. Here one pass reads INJ once and writes +0.0 + INJ, the same sum in the
                        # same operand order as add()'s (the zeroed word first); if INJ then fails the check,
                        # the block is zeroed, as it was left before. Every word, count and flag as before
                        count("nstale")
                        p.ld(0, X["jp"])
                        p.seti(1, 0)
                        p.ld(8, X["ju"])
                        _inj(p, L, 3, 8)
                        p.iconst(2, 0)
                        p.iconst(13, 0x7FFFFFFF)      # 0.648-t11: the exponent as _scan's (one instruction less)
                        p.iconst(4, 0, "+0.0: the zeroed word")

                        def one_s():
                            p.ldpost(0, 3)
                            p.iop(5, 0, "AND", 13)
                            p.iop(2, 2, "MAX", 5)
                            p.fop(0, 4, "+", 0)
                            p.stpost(1, 0)
                        p.loop_r(10, 32, one_s, one=12, fast=True)
                        p.lsh(2, 2, -23)
                        p.iconst(12, INJ_LIMIT)

                        def passed():
                            count("ninj")
                            fx_amp_after_add()

                        def failed():
                            p.ld(0, X["jp"])
                            p.seti(1, 0)
                            p.iconst(0, 0)
                            p.loop_r(10, 32, lambda: p.stpost(1, 0), one=12, fast=True)
                        p.if_(2, "LT", 12, passed, failed, kind="i")

                    def fresh():
                        p.ld(8, X["ju"])
                        _inj(p, L, 3, 8)
                        p.iconst(2, 0)
                        p.iconst(13, 0x7FFFFFFF)      # 0.648-t11: the exponent as _scan's (one instruction less)

                        def ex():
                            p.ldpost(0, 3)
                            p.iop(0, 0, "AND", 13)
                            p.iop(2, 2, "MAX", 0)
                        p.loop_r(10, 32, ex, one=12, fast=True)
                        p.lsh(2, 2, -23)
                        p.iconst(12, INJ_LIMIT)

                        def add():
                            count("ninj")
                            p.ld(0, X["jp"])
                            p.seti(1, 0)
                            p.ld(8, X["ju"])
                            _inj(p, L, 3, 8)

                            def a1():
                                p.ldi(0, 0, 1)
                                p.ldpost(2, 3)
                                p.fop(0, 0, "+", 2)
                                p.stpost(1, 0)
                            p.loop_r(10, 32, a1, one=12, fast=True)
                            if SM.STEREO:
                                def add_right():
                                    ST.right_pointer(p, 0, 0)
                                    p.seti(1, 0)
                                    p.ld(8, X["ju"])
                                    _inj(p, L, 3, 8)
                                    p.loop_r(10, 32, a1, one=12, fast=True)
                                p.ld(0, ST.INJ_SLOT)
                                p.ifz(0, "GE", add_right)
                            fx_amp_after_add()
                        p.if_(2, "LT", 12, add, kind="i")

                    # R4: 1 when the block is stale (its signature as our pass left it)
                    p.iconst(4, 0)

                    def flag():
                        # The sampler freshly renders or clears both sides of a stereo
                        # voice every frame, even if its left channel repeats exactly.
                        if SM.STEREO:
                            p.ld(11, ST.INJ_SLOT)
                            p.ifz(11, "LT", lambda: p.iconst(4, 1))
                        else:
                            p.iconst(4, 1)
                    p.if_(8, "EQ", 0, lambda: p.if_(9, "EQ", 1, flag, kind="i"), kind="i")
                    p.ifz(4, "NE", stale, fresh)
                p.if_(8, "EQ", 9, same, kind="i")
            p.ifz(0, "NE", go)
            p.ld(8, X["ju"])
            p.iconst(12, 1)
            p.iop(8, 8, "+", 12)
            p.st(X["ju"], 8)
        p.loop(X["jn"], 16, one, fast=True)
        p.iconst(0, 0)
        p.st(X["injm"], 0, "injected: once")
    p.ifz(0, "NE", some)


def run_inject(L: Layout, mem) -> Prog:
    """inject() run on MEM: the model of ping.asm's first part"""
    p = Prog("run", mem=mem, prefix="mj", fast=False)
    inject(p, L)
    return p


def dsp_layout() -> Layout:
    """The layout the DSP's build uses (scripts/gen_mfx2_asm.py, and ping.asm's inject)"""
    from ..waverider import dsp
    return Layout(dsp.MFX2_STATE_DM, dsp.MFX2_SCRATCH_DM, dsp.MFX2_BUF_DDR, dsp.MFX2_TABLES_DDR,
                  mc_tables=dsp.MC_TABLES_DDR, trk=dsp.MFX2_TRACKS_DM, misc=dsp.MFX2_MISC_DM,
                  routes=dsp.MFX2_ROUTES_DDR, ready=dsp.MFX2_READY_DDR, dx_tables=dsp.DX_TABLES_DDR,
                  eqs_tables=dsp.EQS_TABLES_DDR)


def _quiet_exponent(p: Prog, L: Layout) -> None:
    """R2 already holds the largest exponent from _guard for every kind.
    A blown block leaves R2 at zero. No lane write intervenes."""


def frame(p: Prog, L: Layout) -> None:
    """v0.640: the voices into tracks (pass 0), the routes, the involved tracks gathered onto their
    carriers (pass 1), then each in the route order (sources before their targets): its effect once,
    then into its targets' INJ (pass 2; v0.642: added before their chain next block, inject); then the
    signatures of the voices that get them"""
    A, X, W = L.A, L.X, L.W
    p.iconst(0, 0)
    p.st(W["clr"], 0)
    p.st(X["zmask"], 0, "v0.642: no source to zero after the sends yet")
    p.st(X["injm"], 0, "v0.642: nothing routed in yet (ping.asm took last block's)")
    _close_fx_amps(p, L)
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
    p.loop(X["k"], 16, gather_one, fast=True)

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
                        _quiet_exponent(p, L)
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
        p.ifz(0, "NE", voiced)
        p.ld(8, X["i"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["i"], 8)
    p.loop(X["k"], 16, process_one, fast=True)
    _signatures(p, L)


def program(L: Layout) -> str:
    p = Prog("emit", prefix="m2", fast=False)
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
    deadline(p, L)
    frame(p, L)
    finish(p, L)
    restore(p, L)
    p.e("POP STS;", "stock's ASTAT and MODE1 back")
    p.e("NOP;", "its MODE1 in force before stock's own instruction")
    p.e(SITE_STOCK, "the instruction the JUMP replaced")
    p.jump_abs("", RETURN, "back")
    p.emit_subs()
    return p.text()


def run_frame(L: Layout, mem) -> Prog:
    p = Prog("run", mem=mem, prefix="m2", fast=False)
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
            p.loop_r(10, 64, lambda: p.stpost(1, 0), one=12, fast=True)
        p.ifz(1, "NE", wipe)
        p.ld(8, X["zv"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["zv"], 8)
    p.loop(X["zk"], 16, one, fast=True)
    p.iconst(0, 0)
    p.st(X["zmask"], 0)


def zero_program(L: Layout) -> str:
    """v0.642: wr_m2_zero, entered by the JUMP at sw ZERO_SITE (the first instruction of stock's per-track
    routing, 0x1c1f1e): the marked sources' lanes zeroed (zero), the registers and modes as the main entry
    keeps them (every register it touches saved and restored, ASTAT and MODE1 on the status stack, PEYEN
    off, L0..L4 0), then the routing's own first instruction and back to its second"""
    p = Prog("emit", prefix="m2z", fast=False)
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
    p = Prog("run", mem=mem, prefix="m2z", fast=False)
    zero(p, L)
    return p

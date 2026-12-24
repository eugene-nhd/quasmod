"""gen_tk_asm.py: tk_fast, the transient detector's frames by hand for the SHARC+ (ep/stretch, TSTRETCH's HITS),
after heavylight's kf/tkeo.c (AGPL-3.0): tk_run's per-frame part (the TKEO from the cubic through lags 1..4, the SVF
lowpass, the envelope's derivative at lag 2), bit for bit as the C (the same operations on the same values, each
rounded as the C's). Back to the C for a frame's tail only when there is one: io.ev 1 a candidate peak (the
derivative turned from < 0 to >= 0: tk_peak, tk_tail), 2 the pending hump fallen TK_HYST below its top (tk_tail
commits it). heavylight's keyframer-lab names this function (tkeo.c: "kf/sharc/tk.asm's tk_fast") but does not
publish it; this one is ours, written to the interface tkeo.c declares (tk_fastio).

Also here: tk_zero (tk_init's and kf_init's clears, by words), tk_clock (EMUCLK, tk_run's time budget) and tk_onset (tk_peak's two onset walks, through
a tk_onio: tst_mkpatch.py puts both calls in under KF_ASM).

Input shapes (tst.c's two, the only ones it makes): mono, pcm_l == pcm_r, int16 frames (pcm_r is not read); stereo,
pcm_l = b | 1 and pcm_r = (b + 2) | 1, one 32-bit word a frame at b (4-aligned, as kf_run reads them), L the low
half and R the high (pcm_r is not read).

C ABI (selcc): R4 s, R8 frames, R12 io; R0 the frames done before the event's frame (all of them when io.ev 0).
s->i is the event's frame (its common part done), or the next frame. R2, R3, R5..R15, I0, I1 kept; I4 scratch.

    python scripts/gen_tk_asm.py      (writes csrc/tstretch/tk_fast.s)"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import sharc_pair  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent.parent / "csrc" / "tstretch" / "tk_fast.s"

# tk_state (tkeo.h), word offsets
S_PCML, S_PCMR, S_N, S_I, S_H1, S_H2, S_H3, S_H4, S_S1, S_S2, S_D1 = 0, 1, 2, 3, 5, 6, 7, 8, 9, 10, 11
S_PEND, S_PENDV, S_EW, S_ENV_BYTES = 14, 15, 19, 88
# tk_fastio, word offsets: k[0..7] = 2^-16, 0.5, 2, NUM, INV_DEN, G, 1 - HYST, 0
K_IN, K_HALF, K_TWO, K_NUM, K_INV, K_G, K_HYST = 0, 1, 2, 3, 4, 5, 6
IO_MASK, IO_EV, IO_OLDER, IO_NEWER = 8, 9, 10, 11
# the frame's locals, DM(-k, I6)
SAVED = ("R2", "R3", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12", "R13", "R14", "R15")
L_SAVE = 2                                   # R2.. at -2 .. -14
L_I0, L_I1 = 15, 16
L_END, L_THR, L_I_START = 17, 18, 19
FRAME = 19
# tk_onio (tkeo.c under KF_ASM, tst_mkpatch.py), word offsets
O_ENV, O_EW, O_MASK, O_K, O_KMAX, O_LI1, O_LIM, O_LO, O_VAL, O_VALLEY, O_FRAC, O_KB = range(12)
ON_SAVED = ("R2", "R3", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12")
ON_FRAME = 2 + len(ON_SAVED)
F_NEG_MAX = "0xFF7FFFFF"                     # -FLT_MAX: no lp is below it (the threshold when nothing is pending)

out = []


def e(s):
    out.append("    " + s + ";")


def lab(s):
    out.append(s + ":")


def frame_body(stereo):
    """one frame's common part: x, the TKEO, the SVF, env, the derivative; then the checks. Registers: R8..R11
    h1..h4, R12 s1, R13 s2, R14 d1, R15 i, R2 ew, R5 the frame's byte address, R6 env's byte address; temps R0,
    R1, R3, R4, R7"""
    t = "st" if stereo else "mo"
    lab(f".L_tk_{t}_loop")
    if stereo:                                       # one word: L low, R high
        e("I4=R5")
        e("R0=DM (I4,M5)")
        e("R1 = LSHIFT R0 BY 16")
        e("R1 = ASHIFT R1 BY -16")
        e("R0 = ASHIFT R0 BY -16")
        e("R0 = R1 + R0")
        e("R4 = 0x4")
        e("R5 = R5 + R4")
    else:                                            # the half at R5 (pcm_l == pcm_r: twice it)
        e("R4 = -0x4")
        e("R0 = R5 AND R4")
        e("I4=R0")
        e("R0=DM (I4,M5)")
        e("R4 = 0x2")
        e("R1 = R5 AND R4")
        e("R5 = R5 + R4")
        e("R1 = LSHIFT R1 BY 3")                     # 0 (the low half) or 16 (the high)
        e("R4 = 0x10")
        e("R1 = R4 - R1")
        e("R0 = LSHIFT R0 BY R1")
        e("R0 = ASHIFT R0 BY -16")
        e("R0 = R0 + R0")
    e("F0 = FLOAT R0")
    e(f"F1=DM ({K_IN},I1)")
    e("F0 = F0 * F1")                                # x
    # (x3 - x1) * 0.5 first, from the old h4, then the history moves on
    e(f"F4=DM ({K_HALF},I1)")
    e("F1 = F11 - F9")
    e("F1 = F1 * F4")                                # q = (x3 - x1) * 0.5
    e("R11 = PASS R10")
    e("R10 = PASS R9")
    e("R9 = PASS R8")
    e("R8 = PASS R0")                                # h1 = x; old x0 now R9, x1 R10, x2 R11
    e("F0 = F11 - F9")
    e("F0 = F0 * F4")                                # c = (x2 - x0) * 0.5
    e("F7 = F10 - F11")                              # v = x1 - x2
    e("F3 = F0 + F7")                                # w = c + v
    e("F7 = F3 + F7")                                # w + v
    e("F7 = F7 + F1")                                # a = w + v + q
    e("F3 = F3 + F7")                                # bneg = w + a
    e("F0 = F0 * F0")                                # c * c
    e(f"F4=DM ({K_TWO},I1)")
    e("F1 = F4 * F10")                               # 2 x1
    e("F1 = F1 * F3")                                # 2 x1 bneg
    e("F0 = F0 + F1")
    e("F0 = ABS F0")                                 # tk
    # the SVF
    e(f"F4=DM ({K_NUM},I1)")
    e("F1 = F4 * F12")
    e("F0 = F0 - F1")
    e("F0 = F0 - F13")
    e(f"F4=DM ({K_INV},I1)")
    e("F0 = F0 * F4")                                # hp
    e(f"F4=DM ({K_G},I1)")
    e("F1 = F4 * F0")
    e("F1 = F1 + F12")                               # bp = G hp + s1
    e("F3 = F4 * F1")
    e("F3 = F3 + F13")                               # lp = G bp + s2
    e("F7 = F4 * F0")
    e("F12 = F7 + F1")                               # s1 = G hp + bp
    e("F7 = F4 * F1")
    e("F13 = F7 + F3")                               # s2 = G bp + lp
    # env[ew + 1] = lp
    e(f"R4=DM ({IO_MASK},I1)")
    e("R2 = R2 + 1")
    e("R2 = R2 AND R4")
    e("R7 = LSHIFT R2 BY 2")
    e("R7 = R7 + R6")
    e("I4=R7")
    e("DM (I4,M5)=R3")
    # newer = (env[ew - 3] - env[ew - 1]) * 0.5
    e("R7 = R2 - 1")
    e("R7 = R7 AND R4")
    e("R7 = LSHIFT R7 BY 2")
    e("R7 = R7 + R6")
    e("I4=R7")
    e("F1=DM (I4,M5)")
    e("R0 = 0x3")
    e("R7 = R2 - R0")
    e("R7 = R7 AND R4")
    e("R7 = LSHIFT R7 BY 2")
    e("R7 = R7 + R6")
    e("I4=R7")
    e("F0=DM (I4,M5)")
    e("F0 = F0 - F1")
    e(f"F4=DM ({K_HALF},I1)")
    e("F0 = F0 * F4")                                # newer
    # older < 0 and newer >= 0: a candidate (io.ev 1)
    e("R4 = 0x0")
    e("COMP (F14,F4)")
    e(f"IF GE JUMP .L_tk_{t}_no1")
    e("COMP (F0,F4)")
    e(f"IF LT JUMP .L_tk_{t}_no1")
    e(f"DM ({IO_OLDER},I1)=R14")
    e(f"DM ({IO_NEWER},I1)=R0")
    e("R14 = PASS R0")
    e("R0 = 0x1")
    e("JUMP .L_tk_event")
    lab(f".L_tk_{t}_no1")
    e("R14 = PASS R0")                               # d1 = newer
    # the pending hump fallen below its threshold (io.ev 2)
    e(f"F4=DM (-{L_THR},I6)")
    e("COMP (F3,F4)")
    e("IF LT JUMP .L_tk_ev2")
    e("R15 = R15 + 1")
    e(f"R4=DM (-{L_END},I6)")
    e("COMP (R15,R4)")
    e(f"IF LT JUMP .L_tk_{t}_loop")
    e("JUMP .L_tk_done")


def gen() -> str:
    out.clear()
    out.append("// tk_fast.s -- GENERATED by scripts/gen_tk_asm.py (ep/stretch, TSTRETCH's HITS): the per-frame part of "
               "heavylight's tk_run (kf/tkeo.c, AGPL-3.0) by hand")
    out.append(".SECTION/SW seg_l1_block0_swco;")
    out.append(".GLOBAL tk_fast.;")
    lab("tk_fast.")
    e(f"I7=MODIFY (I7,-{FRAME})(NW)")
    for k, r in enumerate(SAVED):
        e(f"DM (-{L_SAVE + k},I6)={r}")
    e("R0=I0")
    e(f"DM (-{L_I0},I6)=R0")
    e("R0=I1")
    e(f"DM (-{L_I1},I6)=R0")
    e("I0=R4")
    e("I1=R12")
    e("R4 = 0x0")
    e(f"DM ({IO_EV},I1)=R4")
    # the state in registers
    e(f"R15=DM ({S_I},I0)")
    e(f"DM (-{L_I_START},I6)=R15")
    e(f"R0=DM ({S_N},I0)")
    e("R1 = R15 + R8")
    e("COMP (R1,R0)")
    e("IF GT R1 = PASS R0")
    e(f"DM (-{L_END},I6)=R1")                       # end = min(i + frames, n)
    e(f"R0 = {F_NEG_MAX}")
    e(f"R1=DM ({S_PEND},I0)")
    e("R4 = 0x0")
    e("COMP (R1,R4)")
    e("IF EQ JUMP .L_tk_thr")
    e(f"F0=DM ({S_PENDV},I0)")
    e(f"F1=DM ({K_HYST},I1)")
    e("F0 = F0 * F1")                                # pend_val (1 - HYST): constant while nothing is committed
    lab(".L_tk_thr")
    e(f"DM (-{L_THR},I6)=R0")
    e(f"R8=DM ({S_H1},I0)")
    e(f"R9=DM ({S_H2},I0)")
    e(f"R10=DM ({S_H3},I0)")
    e(f"R11=DM ({S_H4},I0)")
    e(f"R12=DM ({S_S1},I0)")
    e(f"R13=DM ({S_S2},I0)")
    e(f"R14=DM ({S_D1},I0)")
    e(f"R2=DM ({S_EW},I0)")
    e("R6=I0")
    e(f"R0 = {S_ENV_BYTES:#x}")
    e("R6 = R6 + R0")
    # the shape: stereo (pcm_l odd: frames of one word at pcm_l - 1) or mono (pcm_r taken to be pcm_l)
    e(f"R0=DM ({S_PCML},I0)")
    e("R4 = 0x1")
    e("R3 = R0 AND R4")
    e("COMP (R3,R4)")
    e("IF NE JUMP .L_tk_mono")
    e("R4 = -0x2")
    e("R5 = R0 AND R4")
    e("R0 = LSHIFT R15 BY 2")
    e("R5 = R5 + R0")
    e("JUMP .L_tk_st_loop")
    lab(".L_tk_mono")
    e("R5 = LSHIFT R15 BY 1")
    e("R5 = R5 + R0")
    e("JUMP .L_tk_mo_loop")
    frame_body(True)
    frame_body(False)
    lab(".L_tk_ev2")
    e("R0 = 0x2")
    lab(".L_tk_event")                               # R0 the event; i this frame
    e(f"DM ({IO_EV},I1)=R0")
    lab(".L_tk_done")
    e(f"DM ({S_I},I0)=R15")
    e(f"DM ({S_H1},I0)=R8")
    e(f"DM ({S_H2},I0)=R9")
    e(f"DM ({S_H3},I0)=R10")
    e(f"DM ({S_H4},I0)=R11")
    e(f"DM ({S_S1},I0)=R12")
    e(f"DM ({S_S2},I0)=R13")
    e(f"DM ({S_D1},I0)=R14")
    e(f"DM ({S_EW},I0)=R2")
    e(f"R1=DM (-{L_I_START},I6)")
    e("R0 = R15 - R1")
    lab(".L_tk_ret")
    for k, r in enumerate(SAVED):
        e(f"{r}=DM (-{L_SAVE + k},I6)")
    e(f"I0=DM (-{L_I0},I6)")
    e(f"I1=DM (-{L_I1},I6)")
    e("I12=DM (M7,I6)")
    e("JUMP (M14,I12) (DB)")
    e("RFRAME")
    e("NOP")
    lab(".tk_fast.end")
    # tk_zero(p, n): n words from p to 0 (tk_init's envelope; R4 p, R8 n > 0). Leaf: R0, R1, I4 only
    out.append(".GLOBAL tk_zero.;")
    lab("tk_zero.")
    e("R0 = 0x0")
    e("R1 = PASS R8")
    e("I4=R4")
    lab(".L_tk_z")
    e("DM (I4,M6)=R0")                               # (M6 = 1: one word on, as the C's DM(I4,M6) word walks)
    e("R1 = R1 - 1")
    e("IF GT JUMP .L_tk_z")
    e("I12=DM (M7,I6)")
    e("JUMP (M14,I12) (DB)")
    e("RFRAME")
    e("NOP")
    lab(".tk_zero.end")
    # tk_clock(): R0 = the DSP's cycle clock (ep/stretch 2026-12-23: tk_run's TK_CLOCK_BUDGET). Leaf: R0 only
    out.append(".GLOBAL tk_clock.;")
    lab("tk_clock.")
    e("R0 = EMUCLK")
    e("I12=DM (M7,I6)")
    e("JUMP (M14,I12) (DB)")
    e("RFRAME")
    e("NOP")
    lab(".tk_clock.end")
    # tk_onset(o): tk_peak's onset walks (tkeo.c), R4 o (tk_onio, word offsets O_*). Back from k while k < kmax: ek the
    # envelope k back; ek < lo: lo, klo = ek, k; stop at ek <= lim or ek > lo valley; k++. Then k = klo and forward
    # while k > li + 1 and the envelope k - 1 back <= rise (lo + (val - lo) frac): k--. Out: o.k, o.lo
    out.append(".GLOBAL tk_onset.;")
    lab("tk_onset.")
    e(f"I7=MODIFY (I7,-{ON_FRAME})(NW)")
    for k, r in enumerate(ON_SAVED):
        e(f"DM (-{2 + k},I6)={r}")
    e("R0=I0")
    e(f"DM (-{2 + len(ON_SAVED)},I6)=R0")
    e("I0=R4")
    e(f"R8=DM ({O_ENV},I0)")
    e(f"R9=DM ({O_EW},I0)")
    e(f"R10=DM ({O_MASK},I0)")
    e(f"F11=DM ({O_VALLEY},I0)")
    e(f"R3=DM ({O_K},I0)")
    e(f"R5=DM ({O_KMAX},I0)")
    e(f"F6=DM ({O_LO},I0)")
    e(f"F7=DM ({O_LIM},I0)")
    e("R2 = PASS R3")                                # klo = k
    # back: a pointer one word back a step; the ring's wrap (at most one: kmax <= TK_ENV_N - 8) once, by segments
    e("R0 = R9 - R3")
    e("R0 = R0 AND R10")                             # the index of step k
    e("R4 = R3 + R0")
    e("R4 = R4 + 1")                                 # the k that would wrap (index -1)
    e("COMP (R4,R5)")
    e("IF GT R4 = PASS R5")                          # this segment's end: min(that, kmax)
    e("R0 = LSHIFT R0 BY 2")
    e("R0 = R0 + R8")
    e("I4=R0")
    e("F12 = F6 * F11")                              # lo valley (again only when lo moves: the same value)
    lab(".L_tk_ob")
    e("COMP (R3,R4)")
    e("IF GE JUMP .L_tk_obs")
    e("F1=DM (I4,M7)")                               # ek, then one word back
    e("COMP (F1,F6)")
    e("IF GE JUMP .L_tk_ob1")
    e("R6 = PASS R1")
    e("R2 = PASS R3")
    e("F12 = F6 * F11")
    lab(".L_tk_ob1")
    e("COMP (F1,F7)")
    e("IF LE JUMP .L_tk_obd")
    e("COMP (F1,F12)")
    e("IF GT JUMP .L_tk_obd")
    e("R3 = R3 + 1")
    e("JUMP .L_tk_ob")
    lab(".L_tk_obs")                                 # the segment's end: kmax, or the wrap (index mask on)
    e("COMP (R3,R5)")
    e("IF GE JUMP .L_tk_obd")
    e("R0 = LSHIFT R10 BY 2")
    e("R0 = R0 + R8")
    e("I4=R0")
    e("R4 = PASS R5")
    e("JUMP .L_tk_ob")
    lab(".L_tk_obd")
    e(f"DM ({O_KB},I0)=R3")                         # where the walk back stopped (tk_peak's work, 2026-12-21)
    e(f"F0=DM ({O_VAL},I0)")
    e("F0 = F0 - F6")
    e(f"F4=DM ({O_FRAC},I0)")
    e("F0 = F0 * F4")
    e("F0 = F6 + F0")                                # rise
    # forward: k from klo down while k > li + 1 and the envelope k - 1 back <= rise; a pointer one word on a step
    e("R3 = PASS R2")
    e(f"R5=DM ({O_LI1},I0)")
    e("R4 = R3 - 1")
    e("R4 = R9 - R4")
    e("R4 = R4 AND R10")                             # the index read at k
    e("R7 = R10 - R4")                               # words before the wrap: mask - index, so the wrap at k - (that + 1)
    e("R7 = R3 - R7")
    e("R7 = R7 - 1")                                 # the k at which the next read would wrap
    e("COMP (R7,R5)")
    e("IF LT R7 = PASS R5")                          # this segment's end: max(that, li + 1)
    e("R4 = LSHIFT R4 BY 2")
    e("R4 = R4 + R8")
    e("I4=R4")
    lab(".L_tk_of")
    e("COMP (R3,R7)")
    e("IF LE JUMP .L_tk_ofs")
    e("F1=DM (I4,M6)")
    e("COMP (F1,F0)")
    e("IF GT JUMP .L_tk_ofd")
    e("R3 = R3 - 1")
    e("JUMP .L_tk_of")
    lab(".L_tk_ofs")
    e("COMP (R3,R5)")
    e("IF LE JUMP .L_tk_ofd")
    e("I4=R8")                                       # index 0 on
    e("R7 = PASS R5")
    e("JUMP .L_tk_of")
    lab(".L_tk_ofd")
    e(f"DM ({O_K},I0)=R3")
    e(f"DM ({O_LO},I0)=R6")
    for k, r in enumerate(ON_SAVED):
        e(f"{r}=DM (-{2 + k},I6)")
    e(f"I0=DM (-{2 + len(ON_SAVED)},I6)")
    e("I12=DM (M7,I6)")
    e("JUMP (M14,I12) (DB)")
    e("RFRAME")
    e("NOP")
    lab(".tk_onset.end")
    paired, n = sharc_pair.pair(out)              # (ep/stretch 2026-12-20: a compute and its neighbouring access in one)
    print(f"tk_fast.s: {n} pairs")
    return "\n".join(paired) + "\n"


def main() -> int:
    OUT.write_text(gen(), encoding="utf-8", newline="\n")
    print(f"wrote {OUT.name}: {sum(1 for l in out if l.startswith('    '))} instructions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

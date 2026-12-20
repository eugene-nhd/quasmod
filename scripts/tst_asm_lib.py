"""tst_asm_lib.py (TSTRETCH, ep/stretch; scripts/gen_tst_asm.py uses its helpers): kf_run (heavylight's keyframe engine, kf/kf.c, AGPL-3.0) by hand for the SHARC+: the samples
between events, bit for bit as the C (kf.c's kf_run). ep/stretch. Writes kf_run.s.

The voice (kf.h, byte addressing, -char-size-8): fields at 32-bit word offsets, DM(k, I0) (immediate offsets
count words). Heads in registers: play R8 ip, R9 fq, R10 ri, R11 m; ref R12..R15; the next reference (nref) R4
ip, R5 fq, R6 ri. The temp head and t stay in the voice. I1 the output, post-incremented a word a sample.
C ABI (selcc): R4 v, R8 out, R12 count; R0 the samples done; R8..R15, R2, I0, I1 kept."""
import pathlib

# kf_voice word offsets
SIG, TAU, GAIN, K, S, E, PCM, N, RING, MASK, BASE, COUNT, LO, HI = 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13
REF, PLAY, TEMP = 18, 22, 26                       # ip, fq, ri, m
SPLICING, FORCE, T, INC = 30, 31, 32, 33
SIG_I, SIG_F, TAU_I, TAU_F, RD, EB, SB, ZE, ZS, KC2 = 48, 49, 50, 51, 52, 53, 54, 55, 56, 57
SPARSE_MIN = 2 * (256 + 2)                         # KF_SPARSE_MIN: 2 (KF_BORDER_FADE + 2)
# the frame's locals, DM(-k, I6)
L_R2, L_R8, L_I0, L_I1, L_TOP, L_END, L_OUT0, L_DT, L_A = 2, 3, 11, 12, 13, 14, 15, 16, 17
# each head's keyframe bounds while the window holds: lob = ring[m] (m >= base, else INT_MIN), hib = ring[m + 1]
# (m < top, else INT_MAX): lob <= ip < hib is a seek that moves nothing
B_PLAY, B_REF, B_TEMP = 18, 20, 22
FRAME = 22

out = []
n_lab = [0]


def e(s):
    out.append("    " + s + ";")


def lab(s):
    out.append(s + ":")


def new(stem):
    n_lab[0] += 1
    return f".L_kr_{stem}_{n_lab[0]}"


def wrap(ri):
    """ri into [0, n): while (ri >= n) ri -= n; while (ri < 0) ri += n (R0: n)"""
    a, b, c = new("w1"), new("w2"), new("w3")
    e(f"R0=DM ({N},I0)")
    lab(a)
    e(f"COMP ({ri},R0)")
    e(f"IF LT JUMP {b}")
    e(f"{ri} = {ri} - R0")
    e(f"JUMP {a}")
    lab(b)
    e(f"{ri} = PASS {ri}")
    e(f"IF GE JUMP {c}")
    e(f"{ri} = {ri} + R0")
    e(f"JUMP {b}")
    lab(c)


def step(ip, fq, ri, rate_i, rate_f, dst=None):
    """KSTEP: fq += rate_f (its carry into the step), ip, ri += rate_i + carry, ri wrapped. dst: (ip, fq, ri)
    to write the stepped head to instead (the source unchanged). R0, R1, R2"""
    dip, dfq, dri = dst or (ip, fq, ri)
    e(f"R0=DM ({rate_f},I0)")
    e(f"R1 = {fq} + R0")
    e(f"R2=DM ({rate_i},I0)")
    e(f"COMPU (R1,{fq})")
    e("IF LT R2 = R2 + 1")
    e(f"{dfq} = PASS R1")
    e(f"{dip} = {ip} + R2")
    e(f"{dri} = {ri} + R2")
    wrap(dri)


def bounds(m, slot):
    """the bounds of m to the frame's slot (lob at -slot, hib at -(slot + 1)). R0, R1, R2"""
    a, c = new("bl"), new("bh")
    e("R0 = 0x80000000")
    e(f"R2=DM ({BASE},I0)")
    e(f"COMP ({m},R2)")
    e(f"IF LT JUMP {a}")
    e(f"R2=DM ({MASK},I0)")
    e(f"R1 = {m} AND R2")
    e("R1 = LSHIFT R1 BY 2")
    e(f"R2=DM ({RING},I0)")
    e("R1 = R1 + R2")
    e("I4=R1")
    e("R0=DM (I4,M5)")
    lab(a)
    e(f"DM (-{slot},I6)=R0")
    e("R0 = 0x7FFFFFFF")
    e(f"R2=DM (-{L_TOP},I6)")
    e(f"COMP ({m},R2)")
    e(f"IF GE JUMP {c}")
    e(f"R1 = {m} + 1")
    e(f"R2=DM ({MASK},I0)")
    e("R1 = R1 AND R2")
    e("R1 = LSHIFT R1 BY 2")
    e(f"R2=DM ({RING},I0)")
    e("R1 = R1 + R2")
    e("I4=R1")
    e("R0=DM (I4,M5)")
    lab(c)
    e(f"DM (-{slot + 1},I6)=R0")


def seek(m, ip, slot):
    """KSEEK: m to the last keyframe at or before ip, the window as it was at the run's start; nothing to do
    while lob <= ip < hib (the bounds at slot), else the walk and the bounds again. R0, R1, R2"""
    f, b, d, x = new("sf"), new("sb"), new("sd"), new("sx")
    e(f"R0=DM (-{slot},I6)")
    e(f"COMP (R0,{ip})")
    e(f"IF GT JUMP {f}")
    e(f"R0=DM (-{slot + 1},I6)")
    e(f"COMP ({ip},R0)")
    e(f"IF LT JUMP {x}")
    lab(f)
    e(f"R2=DM (-{L_TOP},I6)")
    e(f"COMP ({m},R2)")
    e(f"IF GE JUMP {b}")
    e(f"R1 = {m} + 1")
    e(f"R2=DM ({MASK},I0)")
    e("R1 = R1 AND R2")
    e("R1 = LSHIFT R1 BY 2")
    e(f"R2=DM ({RING},I0)")
    e("R1 = R1 + R2")
    e("I4=R1")
    e("R0=DM (I4,M5)")
    e(f"COMP (R0,{ip})")
    e(f"IF GT JUMP {b}")
    e(f"{m} = {m} + 1")
    e(f"JUMP {f}")
    lab(b)
    e(f"R2=DM ({BASE},I0)")
    e(f"COMP ({m},R2)")
    e(f"IF LT JUMP {d}")
    e(f"R2=DM ({MASK},I0)")
    e(f"R1 = {m} AND R2")
    e("R1 = LSHIFT R1 BY 2")
    e(f"R2=DM ({RING},I0)")
    e("R1 = R1 + R2")
    e("I4=R1")
    e("R0=DM (I4,M5)")
    e(f"COMP (R0,{ip})")
    e(f"IF LE JUMP {d}")
    e(f"{m} = {m} - 1")
    e(f"JUMP {b}")
    lab(d)
    bounds(m, slot)
    lab(x)


def half(addr, dst, t):
    """dst = the int16 at byte address addr (a register, kept), as KX: its aligned word, the half by bit 1. t: a
    scratch register"""
    e("R0 = -0x4")
    e(f"R0 = {addr} AND R0")
    e("I4=R0")
    e(f"{dst}=DM (I4,M5)")
    e(f"{t} = 0x2")
    e(f"{t} = {addr} AND {t}")
    e(f"IF EQ {dst} = LSHIFT {dst} BY 16")
    e(f"{dst} = ASHIFT {dst} BY -16")


def read(dst, tmp, ri, fq):
    """KREAD: F(dst) = (a + KFP * (b - a)) * gain, a = x(ri), b = x(ri + 1 wrapped), KFP the fraction's top 24
    bits / 2^24. fq: a register, or ('mem', k) the voice's word k. Both samples from one word when a is its low
    half and ri + 1 does not wrap. R0, R1, R2, tmp"""
    odd, two, fl = new("rodd"), new("rtwo"), new("rfl")
    e(f"R0=DM ({PCM},I0)")
    e(f"R1 = {ri} + {ri}")
    e("R1 = R1 + R0")                             # x(ri)'s byte address
    e("R0 = -0x4")
    e("R0 = R1 AND R0")
    e("I4=R0")
    e("R2=DM (I4,M5)")                            # its word
    e(f"{tmp} = 0x2")
    e(f"{tmp} = R1 AND {tmp}")
    e(f"IF NE JUMP {odd}")
    e(f"{tmp} = LSHIFT R2 BY 16")
    e(f"{tmp} = ASHIFT {tmp} BY -16")             # x(ri): the low half
    e(f"R1 = {ri} + 1")
    e(f"R0=DM ({N},I0)")
    e("COMP (R1,R0)")
    e(f"IF GE JUMP {two}")
    e("R2 = ASHIFT R2 BY -16")                    # x(ri + 1): the same word's high half
    e(f"JUMP {fl}")
    lab(odd)
    e(f"{tmp} = ASHIFT R2 BY -16")                # x(ri): the high half
    e(f"R1 = {ri} + 1")
    e(f"R0=DM ({N},I0)")
    e("COMP (R1,R0)")
    lab(two)
    e("IF GE R1 = R1 - R0")
    e("R1 = R1 + R1")
    e(f"R0=DM ({PCM},I0)")
    e("R1 = R1 + R0")
    half("R1", "R2", dst)                         # x(ri + 1) in R2
    lab(fl)
    e(f"F{tmp[1:]} = FLOAT {tmp}")
    e("F2 = FLOAT R2")
    e(f"F2 = F2 - F{tmp[1:]}")                    # b - a
    if isinstance(fq, tuple):
        e(f"R1=DM ({fq[1]},I0)")
        e("R1 = LSHIFT R1 BY -8")
    else:
        e(f"R1 = LSHIFT {fq} BY -8")
    e("F1 = FLOAT R1")
    e("R0 = 0x33800000")                          # 2^-24
    e("F1 = F1 * F0")
    e("F2 = F1 * F2")
    e(f"F2 = F{tmp[1:]} + F2")
    e(f"F0=DM ({GAIN},I0)")
    e(f"F{dst[1:]} = F2 * F0")


V_LO, V_HI, HI_R, LO_STALE, HI_STALE, N_KEYS = 16, 17, 15, 39, 40, 36


def x_at(r, dst, t):
    """dst = x(r): the int16 at sample r (wrapped). R0, t"""
    e(f"R0=DM ({PCM},I0)")
    e(f"{t} = {r} + {r}")
    e(f"{t} = {t} + R0")
    half(t, dst, "R0")


def emit_grow():
    """kf_grow_hi (kf.c), by hand: the window analysed on the right up to hi_need. R4 v, R8 hi_need, R12 eps.
    c R9, rc R10, xm2 R11, xm1 R13, x0 R14, xp1 R15, rp R3, n R5, v_hi R7; R0, R1, R2, R4, R6 scratch"""
    global out
    out = []
    out.append("// kf_grow_hi.s -- GENERATED by gen_kfrun.py (ep/stretch): heavylight's kf_grow_hi (kf/kf.c, AGPL-3.0) by hand")
    out.append(".SECTION/SW seg_l1_block0_swco;")
    out.append(".GLOBAL kf_grow_hi.;")
    lab("kf_grow_hi.")
    e("I7=MODIFY (I7,-12)(NW)")
    e("DM (-2,I6)=R2")
    for k in range(8):
        e(f"DM (-{3 + k},I6)=R{8 + k}")
    e("DM (-11,I6)=I0")
    e("I0=R4")
    e(f"R5=DM ({N},I0)")
    e(f"R0=DM ({HI_STALE},I0)")
    e("R0 = PASS R0")
    st = new("gst")
    e(f"IF EQ JUMP {st}")
    e(f"R10=DM ({HI},I0)")                       # hi_r = kwrap(hi), v_hi = x(hi_r), hi_stale = 0
    a, b = new("gw1"), new("gw2")
    lab(a)
    e("COMP (R10,R5)")
    e(f"IF LT JUMP {b}")
    e("R10 = R10 - R5")
    e(f"JUMP {a}")
    lab(b)
    c = new("gw3")
    e("R10 = PASS R10")
    e(f"IF GE JUMP {c}")
    e("R10 = R10 + R5")
    e(f"JUMP {b}")
    lab(c)
    e(f"DM ({HI_R},I0)=R10")
    x_at("R10", "R7", "R1")
    e(f"DM ({V_HI},I0)=R7")
    e("R0 = 0x0")
    e(f"DM ({HI_STALE},I0)=R0")
    lab(st)
    e(f"R7=DM ({V_HI},I0)")
    e(f"R9=DM ({HI},I0)")
    e("R9 = R9 + 1")                             # c
    e(f"R10=DM ({HI_R},I0)")
    e("R10 = R10 + 1")
    e("COMP (R10,R5)")
    e("IF GE R10 = R10 - R5")                    # rc
    e("R4 = R10 - 1")
    e("R4 = R4 - 1")
    e("R4 = PASS R4")
    e("IF LT R4 = R4 + R5")
    x_at("R4", "R11", "R1")                      # xm2
    e("R4 = R10 - 1")
    e("R4 = PASS R4")
    e("IF LT R4 = R4 + R5")
    x_at("R4", "R13", "R1")                      # xm1
    x_at("R10", "R14", "R1")                     # x0
    e("R3 = R10 + 1")
    e("COMP (R3,R5)")
    e("IF GE R3 = R3 - R5")                      # rp
    x_at("R3", "R15", "R1")                      # xp1
    lab(".L_kg_loop")
    # KTURN: d0 = x0 - xm2, d1 = xp1 - xm1; a turn: d0 > 0, d1 <= 0 or d0 < 0, d1 >= 0
    e("R1 = R14 - R11")                          # d0
    e(f"IF EQ JUMP .L_kg_next")
    e("R2 = R15 - R13")                          # d1
    e("R1 = PASS R1")
    e(f"IF LT JUMP .L_kg_neg")
    e("R2 = PASS R2")
    e(f"IF GT JUMP .L_kg_next")                  # d0 > 0: a turn when d1 <= 0
    e(f"JUMP .L_kg_turn")
    lab(".L_kg_neg")
    e("R2 = PASS R2")
    e(f"IF LT JUMP .L_kg_next")                  # d0 < 0: a turn when d1 >= 0
    lab(".L_kg_turn")
    e("R1 = R14 - R7")
    e("R1 = ABS R1")
    e("COMP (R1,R12)")
    e(f"IF LE JUMP .L_kg_next")                  # |x0 - v_hi| > eps: a keyframe
    e(f"R1=DM ({COUNT},I0)")
    e(f"R2=DM ({MASK},I0)")
    e("R4 = R2 - 1")
    e("COMP (R1,R4)")
    full = new("gfull")
    e(f"IF LT JUMP {full}")
    e(f"R4=DM ({BASE},I0)")                      # full: the outermost on the left out
    e("R4 = R4 + 1")
    e(f"DM ({BASE},I0)=R4")
    e("R1 = R1 - 1")
    e(f"DM ({COUNT},I0)=R1")
    e("R4 = R4 AND R2")
    e("R4 = LSHIFT R4 BY 2")
    e(f"R6=DM ({RING},I0)")
    e("R4 = R4 + R6")
    e("I4=R4")
    e("R4=DM (I4,M5)")
    e(f"DM ({LO},I0)=R4")
    e("R4 = 0x1")
    e(f"DM ({LO_STALE},I0)=R4")
    lab(full)
    e(f"R4=DM ({BASE},I0)")
    e("R4 = R4 + R1")
    e("R4 = R4 AND R2")
    e("R4 = LSHIFT R4 BY 2")
    e(f"R6=DM ({RING},I0)")
    e("R4 = R4 + R6")
    e("I4=R4")
    e("DM (I4,M5)=R9")                           # ring[(base + count) & mask] = c
    e("R1 = R1 + 1")
    e(f"DM ({COUNT},I0)=R1")
    e(f"R1=DM ({N_KEYS},I0)")
    e("R1 = R1 + 1")
    e(f"DM ({N_KEYS},I0)=R1")
    e("R7 = PASS R14")                           # v_hi = x0
    lab(".L_kg_next")
    e("COMP (R9,R8)")
    e(f"IF GE JUMP .L_kg_done")
    e("R9 = R9 + 1")
    e("R11 = PASS R13")
    e("R13 = PASS R14")
    e("R14 = PASS R15")
    e("R10 = PASS R3")
    e("R3 = R10 + 1")
    e("COMP (R3,R5)")
    e("IF GE R3 = R3 - R5")
    x_at("R3", "R15", "R1")
    e("JUMP .L_kg_loop")
    lab(".L_kg_done")
    e(f"DM ({HI},I0)=R9")
    e(f"DM ({HI_R},I0)=R10")
    e(f"DM ({V_HI},I0)=R7")
    e("R2=DM (-2,I6)")
    for k in range(8):
        e(f"R{8 + k}=DM (-{3 + k},I6)")
    e("I0=DM (-11,I6)")
    e("I12=DM (M7,I6)")
    e("JUMP (M14,I12) (DB)")
    e("RFRAME")
    e("NOP")
    lab(".kf_grow_hi.end")
    pathlib.Path(__file__).with_name("kf_grow_hi.s").write_text("\n".join(out) + "\n")


def emit():
    out.append("// kf_run.s -- GENERATED by gen_kfrun.py (ep/stretch): heavylight's kf_run (kf/kf.c, AGPL-3.0) by hand")
    out.append(".SECTION/SW seg_l1_block0_swco;")
    out.append(".GLOBAL kf_run.;")
    lab("kf_run.")
    e(f"I7=MODIFY (I7,-{FRAME})(NW)")
    e(f"DM (-{L_R2},I6)=R2")
    for k in range(8):
        e(f"DM (-{L_R8 + k},I6)=R{8 + k}")
    e(f"DM (-{L_I0},I6)=I0")
    e(f"DM (-{L_I1},I6)=I1")
    e("I0=R4")
    e("I1=R8")
    e(f"DM (-{L_OUT0},I6)=R8")
    e("R0 = LSHIFT R12 BY 2")
    e("R0 = R0 + R8")
    e(f"DM (-{L_END},I6)=R0")                     # the output's end
    e(f"R0=DM ({BASE},I0)")
    e(f"R1=DM ({COUNT},I0)")
    e("R0 = R0 + R1")
    e("R0 = R0 - 1")
    e(f"DM (-{L_TOP},I6)=R0")                     # top = base + count - 1
    e(f"F0=DM ({SIG},I0)")                        # dt = inc |sig|
    e("F0 = ABS F0")
    e(f"F1=DM ({INC},I0)")
    e("F0 = F1 * F0")
    e(f"DM (-{L_DT},I6)=F0")
    for k in range(4):
        e(f"R{8 + k}=DM ({PLAY + k},I0)")
        e(f"R{12 + k}=DM ({REF + k},I0)")
    bounds("R11", B_PLAY)
    bounds("R15", B_REF)
    e(f"R3=DM ({TEMP + 3},I0)")
    bounds("R3", B_TEMP)
    e(f"R0=DM ({SPLICING},I0)")
    e("R0 = PASS R0")
    e("IF NE JUMP .L_kr_splice")

    # ---- not splicing: the run's first sample, or the first after a splice (check: the play head in the window)
    lab(".L_kr_steady_in")
    e("R0=I1")
    e(f"R1=DM (-{L_END},I6)")
    e("COMP (R0,R1)")
    e("IF GE JUMP .L_kr_out0")
    e(f"R0=DM ({FORCE},I0)")
    e("R0 = PASS R0")
    e("IF NE JUMP .L_kr_out0")
    e(f"R0=DM ({LO},I0)")
    e("COMP (R8,R0)")
    e("IF LT JUMP .L_kr_out0")
    e(f"R0=DM ({HI},I0)")
    e("COMP (R8,R0)")
    e("IF GT JUMP .L_kr_out0")
    e("JUMP .L_kr_body")
    lab(".L_kr_steady")
    e("R0=I1")
    e(f"R1=DM (-{L_END},I6)")
    e("COMP (R0,R1)")
    e("IF GE JUMP .L_kr_out0")
    lab(".L_kr_body")
    # the end zone: a play head behind the reference runs on (no leash)
    e(f"R0=DM ({ZE},I0)")
    e("COMP (R12,R0)")
    e("IF LT JUMP .L_kr_ze_no")
    e("COMP (R8,R12)")
    e("IF LT JUMP .L_kr_held")
    lab(".L_kr_ze_no")
    e(f"R0=DM ({ZS},I0)")
    e("COMP (R12,R0)")
    e("IF GT JUMP .L_kr_leash")
    e("COMP (R8,R12)")
    e("IF GT JUMP .L_kr_held")
    lab(".L_kr_leash")
    e("R3 = R11 - R15")
    e("R3 = ABS R3")                               # d
    e(f"R1=DM ({K},I0)")
    e("COMP (R3,R1)")
    e("IF GT JUMP .L_kr_out0")
    e("R2 = R8 - R12")
    e("R2 = ABS R2")                               # ds
    e(f"R1=DM ({RD},I0)")
    e("R1 = PASS R1")
    e("IF LE JUMP .L_kr_held")
    e(f"R1 = {SPARSE_MIN:#x}")
    e("COMP (R2,R1)")
    e("IF LE JUMP .L_kr_held")
    e("F2 = FLOAT R2")
    e("F2 = F2 * F2")                              # f f
    e("R1 = 0x1")
    e("R3 = MAX (R3,R1)")
    e("F3 = FLOAT R3")                             # kd
    e(f"F1=DM ({KC2},I0)")
    e("F1 = F1 * F3")                              # kc2 kd
    e("COMP (F2,F1)")
    e("IF GT JUMP .L_kr_out0")
    lab(".L_kr_held")
    e(f"R0=DM ({EB},I0)")
    e("COMP (R8,R0)")
    e("IF GE JUMP .L_kr_out0")
    e(f"R0=DM ({SB},I0)")
    e("COMP (R8,R0)")
    e("IF LE JUMP .L_kr_out0")
    step("R12", "R13", "R14", TAU_I, TAU_F, dst=("R4", "R5", "R6"))
    e(f"R0=DM ({E},I0)")
    e("COMP (R4,R0)")
    e("IF GE JUMP .L_kr_out0")
    e(f"R0=DM ({S},I0)")
    e("COMP (R4,R0)")
    e("IF LT JUMP .L_kr_out0")
    read("R3", "R7", "R10", "R9")
    e("DM (I1,M6)=F3")
    step("R8", "R9", "R10", SIG_I, SIG_F)
    seek("R11", "R8", B_PLAY)
    e("R12 = PASS R4")
    e("R13 = PASS R5")
    e("R14 = PASS R6")
    seek("R15", "R12", B_REF)
    e("JUMP .L_kr_steady")

    # ---- splicing: the crossfade from the play head to the temp head
    lab(".L_kr_splice")
    e("R0=I1")
    e(f"R1=DM (-{L_END},I6)")
    e("COMP (R0,R1)")
    e("IF GE JUMP .L_kr_out1")
    step("R12", "R13", "R14", TAU_I, TAU_F, dst=("R4", "R5", "R6"))
    e(f"R0=DM ({E},I0)")
    e("COMP (R4,R0)")
    e("IF GE JUMP .L_kr_out1")
    e(f"R0=DM ({S},I0)")
    e("COMP (R4,R0)")
    e("IF LT JUMP .L_kr_out1")
    e(f"R11=DM ({TEMP + 2},I0)")
    read("R3", "R7", "R11", ("mem", TEMP + 1))     # a: the temp head
    e(f"DM (-{L_A},I6)=F3")
    read("R3", "R7", "R10", "R9")                   # b: the play head
    e(f"F7=DM (-{L_A},I6)")
    e("F0 = F7 - F3")                              # a - b
    e(f"F1=DM ({T},I0)")
    e("F0 = F1 * F0")
    e("F3 = F3 + F0")                              # b + t (a - b)
    e("DM (I1,M6)=F3")
    step("R8", "R9", "R10", SIG_I, SIG_F)
    e(f"R3=DM ({TEMP},I0)")
    e(f"R7=DM ({TEMP + 1},I0)")
    e(f"R11=DM ({TEMP + 2},I0)")
    step("R3", "R7", "R11", SIG_I, SIG_F)
    e(f"DM ({TEMP},I0)=R3")
    e(f"DM ({TEMP + 1},I0)=R7")
    e(f"DM ({TEMP + 2},I0)=R11")
    e(f"R7=DM ({TEMP + 3},I0)")
    seek("R7", "R3", B_TEMP)
    e(f"DM ({TEMP + 3},I0)=R7")
    e(f"F0=DM ({T},I0)")
    e(f"F1=DM (-{L_DT},I6)")
    e("F0 = F0 + F1")
    e(f"DM ({T},I0)=F0")
    e("R12 = PASS R4")
    e("R13 = PASS R5")
    e("R14 = PASS R6")
    seek("R15", "R12", B_REF)
    e(f"F0=DM ({T},I0)")
    e("R1 = 0x3F800000")
    e("COMP (F0,F1)")
    e("IF LT JUMP .L_kr_splice")
    for k in range(4):                             # play = temp; splicing ends
        e(f"R{8 + k}=DM ({TEMP + k},I0)")
    for k in range(2):
        e(f"R0=DM (-{B_TEMP + k},I6)")
        e(f"DM (-{B_PLAY + k},I6)=R0")
    e("JUMP .L_kr_steady_in")

    # ---- out: the heads, splicing, the samples done
    for tag, sp in (("0", 0), ("1", 1)):
        lab(f".L_kr_out{tag}")
        e(f"R0 = {sp:#x}")
        e(f"DM ({SPLICING},I0)=R0")
        e("JUMP .L_kr_out")
    lab(".L_kr_out")
    for k in range(4):
        e(f"DM ({PLAY + k},I0)=R{8 + k}")
        e(f"DM ({REF + k},I0)=R{12 + k}")
    e("R0=I1")
    e(f"R1=DM (-{L_OUT0},I6)")
    e("R0 = R0 - R1")
    e("R0 = LSHIFT R0 BY -2")
    e(f"R2=DM (-{L_R2},I6)")
    for k in range(8):
        e(f"R{8 + k}=DM (-{L_R8 + k},I6)")
    e(f"I0=DM (-{L_I0},I6)")
    e(f"I1=DM (-{L_I1},I6)")
    e("I12=DM (M7,I6)")
    e("JUMP (M14,I12) (DB)")
    e("RFRAME")
    e("NOP")
    lab(".kf_run.end")
    pathlib.Path(__file__).with_name("kf_run.s").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    emit()
    emit_grow()

"""gen_ws_asm.py: ws_score_a, MLDY's candidate scorer by hand for the SHARC+ (ep/stretch, TSTRETCH's MLDY, wsol.c).

wsol.c's ws_score, bit for bit: the continuation's WS_MW words of sign bits (src) against the row's from bit k (each
word the row's two words around it, shifted), XOR, the bits set counted (the C's popcount: the same sum), summed.
selcc made ~100 instructions a word of it (every variable through memory; 2026-12-21: a WIDE search ~20k
instructions a block a voice); this is ~22.

C ABI (selcc): R4 w (a ws_state), R8 k; R0 the mismatch. R2, R8..R15, I0, I1 kept (saved here when used); R0, R1,
R3..R7, I4 scratch. No hardware loop (kf.h's rule: the firmware's loop stack).

The ws_state word offsets are read from csrc/tstretch/wsol.h here, and checked in the build's own run (m5's
tstretch MLDY cases: bit-exact against the C).

    python scripts/gen_ws_asm.py      (writes csrc/tstretch/ws_fast.s)"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "csrc" / "tstretch" / "ws_fast.s"
HDR = ROOT / "csrc" / "tstretch" / "wsol.h"


def offsets() -> dict[str, int]:
    """ws_state's fields -> word offsets (every field a word, arrays of words: wsol.h's own rule)"""
    text = HDR.read_text()
    body = text[text.index("typedef struct {"):text.index("} ws_state;")]
    consts = {m.group(1): int(m.group(2)) for m in re.finditer(r"#define\s+(\w+)\s+(\d+)", text)}
    off, out = 0, {}
    for line in body.splitlines()[1:]:
        for decl in line.split("/*")[0].split(";"):
            decl = decl.strip()
            if not decl:
                continue
            typ, rest = decl.split(None, 1)
            assert typ in ("uintptr_t", "int32_t", "uint32_t", "float"), line
            for name in rest.split(","):
                m = re.fullmatch(r"(\w+)(?:\[(\w+)\])?", name.strip())
                assert m, name
                out[m.group(1)] = off
                off += (consts[m.group(2)] if m.group(2) in consts else int(m.group(2))) if m.group(2) else 1
    return out


SAVED = ("R2", "R8", "R9", "R10", "R11", "R12", "R13", "R14", "R15")
F_HALF, F_ONE, F_GAIN = "0x3F000000", "0x3F800000", "0x38000000"     # 0.5, 1.0, 1 / 32768 (WS_GAIN)


class Asm:
    def __init__(self, name: str, frame: int):
        self.lines = [f".GLOBAL {name}.;", f"{name}.:"]
        self.name, self.frame = name, frame

    def e(self, s: str) -> None:
        self.lines.append("    " + s + ";")

    def lab(self, s: str) -> None:
        self.lines.append(s + ":")

    def enter(self, save_i=("I0", "I1")) -> None:
        """the frame; R2, R8..R15 at -2..-10, then the I registers at -11.."""
        self.e(f"I7=MODIFY (I7,-{self.frame})(NW)")
        for i, r in enumerate(SAVED):
            self.e(f"DM (-{i + 2},I6)={r}")
        self.save_i = save_i
        for i, r in enumerate(save_i):
            self.e(f"R0={r}")
            self.e(f"DM (-{11 + i},I6)=R0")

    def leave(self) -> None:
        for i, r in enumerate(SAVED):
            self.e(f"{r}=DM (-{i + 2},I6)")
        for i, r in enumerate(self.save_i):
            self.e(f"{r}=DM (-{11 + i},I6)")
        self.e("I12=DM (M7,I6)")
        self.e("JUMP (M14,I12) (DB)")
        self.e("RFRAME")
        self.e("NOP")
        self.lines.append(f".{self.name}.end:")

    def wrap(self, r: str, tag: str) -> None:
        """WS_WRAP: while (r >= e) r -= len; while (r < s) r += len (R8 s, R12 e, R9 len)"""
        a, b, c = f".L_{self.name}_{tag}_w1", f".L_{self.name}_{tag}_w2", f".L_{self.name}_{tag}_w3"
        self.lab(a)
        self.e(f"COMP ({r},R12)")
        self.e(f"IF LT JUMP {b}")
        self.e(f"{r} = {r} - R9")
        self.e(f"JUMP {a}")
        self.lab(b)
        self.e(f"COMP ({r},R8)")
        self.e(f"IF GE JUMP {c}")
        self.e(f"{r} = {r} + R9")
        self.e(f"JUMP {b}")
        self.lab(c)


def bits(o: dict) -> list[str]:
    """ws_bits_a(w R4, s R8, e R12, u DM(1,I6)) -> R0 u left: ws_work's first loop (the sign bits of the continuation,
    then of the candidates' row), bit for bit ws_bit's: x = fr0 + (float)j * incd, floored, + ip0, wrapped into
    [s, e); the frame's L + R > 0 sets the bit. Only while st is 1; nb and st written back."""
    a = Asm("ws_bits_a", 13)
    e, lab = a.e, a.lab
    a.enter(("I0",))
    e("R10=DM (1,I6)")                          # u
    e("I0=R4")
    e(f"R0=DM ({o['st']},I0)")
    e("R1 = 0x1")
    e("COMP (R0,R1)")
    e("IF NE JUMP .L_wb_ret")
    e("R9 = R12 - R8")                          # len
    e(f"R11=DM ({o['nb']},I0)")
    e(f"R13=DM ({o['nrow']},I0)")
    e("R0 = 384")                               # WS_M
    e("R13 = R13 + R0")                         # the last bit + 1
    e(f"R14=DM ({o['pcm']},I0)")
    e(f"R15=DM ({o['incd']},I0)")
    lab(".L_wb_loop")
    e("R10 = PASS R10")
    e("IF LE JUMP .L_wb_out")
    e("COMP (R11,R13)")
    e("IF GE JUMP .L_wb_out")
    e("R0 = 384")
    e("COMP (R11,R0)")
    e("IF GE JUMP .L_wb_row")
    e("R3 = PASS R11")                          # jj: the continuation's
    e(f"R5=DM ({o['b_ip']},I0)")
    e(f"R6=DM ({o['b_fr']},I0)")
    e(f"R7 = {4 * o['src']}")
    e("JUMP .L_wb_go")
    lab(".L_wb_row")
    e("R3 = R11 - R0")                          # jj: the row's
    e(f"R5=DM ({o['t_ip']},I0)")
    e(f"R6=DM ({o['t_fr']},I0)")
    e(f"R7 = {4 * o['row']}")
    lab(".L_wb_go")
    e("F0 = FLOAT R3")
    e("F0 = F0 * F15")                          # off = (float)j * incd
    e("F0 = F6 + F0")                           # x = fr0 + off
    e("R1 = TRUNC F0")
    e("F4 = FLOAT R1")
    e("COMP (F4,F0)")
    e("IF GT R1 = R1 - 1")                      # WS_FLOOR
    e("R1 = R1 + R5")
    a.wrap("R1", "b")
    e("R0 = 0x1")
    e("R4 = R14 AND R0")
    e("IF EQ JUMP .L_wb_mono")
    e("R0 = -0x2")
    e("R4 = R14 AND R0")
    e("R1 = LSHIFT R1 BY 2")
    e("R1 = R1 + R4")
    e("I4=R1")
    e("R0=DM (I4,M5)")
    e("R1 = LSHIFT R0 BY 16")
    e("R1 = ASHIFT R1 BY -16")                  # l
    e("R0 = ASHIFT R0 BY -16")                  # r
    e("R0 = R0 + R1")
    e("JUMP .L_wb_test")
    lab(".L_wb_mono")
    e("R1 = LSHIFT R1 BY 1")
    e("R6 = R1 + R14")                          # the sample's byte address
    e("R0 = -0x4")
    e("R4 = R6 AND R0")
    e("I4=R4")
    e("R0=DM (I4,M5)")
    e("R1 = LSHIFT R0 BY 16")
    e("R4 = 0x2")
    e("R4 = R6 AND R4")
    e("IF NE R1 = PASS R0")
    e("R1 = ASHIFT R1 BY -16")                  # l (= r)
    e("R0 = R1 + R1")
    lab(".L_wb_test")
    e("R0 = PASS R0")
    e("IF LE JUMP .L_wb_next")
    e("R0 = LSHIFT R3 BY -5")
    e("R0 = LSHIFT R0 BY 2")
    e("R0 = R0 + R7")
    e("R4=I0")
    e("R0 = R0 + R4")
    e("I4=R0")
    e("R1 = 0x1F")
    e("R1 = R3 AND R1")
    e("R1 = -R1")
    e("R0 = 0x80000000")
    e("R0 = LSHIFT R0 BY R1")
    e("R1=DM (I4,M5)")
    e("R1 = R1 OR R0")
    e("DM (I4,M5)=R1")
    lab(".L_wb_next")
    e("R11 = R11 + 1")
    e("R10 = R10 - 1")
    e("JUMP .L_wb_loop")
    lab(".L_wb_out")
    e(f"DM ({o['nb']},I0)=R11")
    e("COMP (R11,R13)")
    e("IF LT JUMP .L_wb_ret")
    e("R0 = 0x2")
    e(f"DM ({o['st']},I0)=R0")
    lab(".L_wb_ret")
    e("R0 = PASS R10")
    a.leave()
    return a.lines


# ws_loop_a's locals (below the saved registers and I0, I1 at -11, -12)
L_PF, L_PCM, L_C1, L_C0, L_K2, L_YL, L_YR = 13, 14, 15, 16, 17, 18, 19


def head(a: Asm, st: bool, ip: str, fr: str) -> None:
    """one window's channels at (ip, fr), linear between frame ip and the next (the region's start after its end):
    stereo L to F5, R to F3; mono both F5. R0..R6"""
    e = a.e
    e(f"R0=DM (-{L_PCM},I6)")
    if st:
        e(f"R1 = LSHIFT {ip} BY 2")
        e("R1 = R1 + R0")
        e("I4=R1")
        e("R3=DM (I4,M5)")                      # frame a
        e(f"R1 = {ip} + 1")
        e("COMP (R1,R12)")
        e("IF GE R1 = PASS R8")
        e("R1 = LSHIFT R1 BY 2")
        e("R1 = R1 + R0")
        e("I4=R1")
        e("R4=DM (I4,M5)")                      # frame b
        e("R5 = LSHIFT R3 BY 16")
        e("R5 = ASHIFT R5 BY -16")              # l0
        e("R6 = LSHIFT R4 BY 16")
        e("R6 = ASHIFT R6 BY -16")              # l1
        e("R6 = R6 - R5")
        e("F6 = FLOAT R6")
        e(f"F6 = {fr.replace('R', 'F')} * F6")
        e("F5 = FLOAT R5")
        e("F5 = F5 + F6")                       # (float)l0 + fr * (float)(l1 - l0)
        e("R3 = ASHIFT R3 BY -16")              # r0
        e("R4 = ASHIFT R4 BY -16")              # r1
        e("R4 = R4 - R3")
        e("F4 = FLOAT R4")
        e(f"F4 = {fr.replace('R', 'F')} * F4")
        e("F3 = FLOAT R3")
        e("F3 = F3 + F4")
        return
    for k, (dst, src) in enumerate((("R5", ip), ("R6", "R1"))):
        if k == 0:
            e(f"R1 = LSHIFT {ip} BY 1")
        else:
            e(f"R1 = {ip} + 1")
            e("COMP (R1,R12)")
            e("IF GE R1 = PASS R8")
            e("R1 = LSHIFT R1 BY 1")
        e("R1 = R1 + R0")                       # the sample's byte address
        e("R3 = -0x4")
        e("R4 = R1 AND R3")
        e("I4=R4")
        e("R4=DM (I4,M5)")
        e(f"{dst} = LSHIFT R4 BY 16")
        e("R3 = 0x2")
        e("R3 = R1 AND R3")
        e(f"IF NE {dst} = PASS R4")
        e(f"{dst} = ASHIFT {dst} BY -16")
    e("R6 = R6 - R5")
    e("F6 = FLOAT R6")
    e(f"F6 = {fr.replace('R', 'F')} * F6")
    e("F5 = FLOAT R5")
    e("F5 = F5 + F6")


def advance(a: Asm, ip: str, fr: str, tag: str) -> None:
    """fr += pf; ip += pi; fr >= 1: fr -= 1, ip + 1; wrapped (R15 pi)"""
    e = a.e
    f = fr.replace("R", "F")
    e(f"R0=DM (-{L_PF},I6)")
    e(f"{f} = {f} + F0")
    e(f"{ip} = {ip} + R15")
    e(f"R1 = {F_ONE}")
    e(f"COMP ({f},F1)")
    e(f"IF LT JUMP .L_wr_{tag}_c")
    e(f"{f} = {f} - F1")
    e(f"{ip} = {ip} + 1")
    a.lab(f".L_wr_{tag}_c")
    a.wrap(ip, tag)


def render(o: dict) -> list[str]:
    """ws_loop_a(w R4, out R8, p R12): ws_render's 32 samples, bit for bit its C: the incoming window (n) and the
    outgoing (o), each linear between frames, crossfaded by the Hann weight 0.5 - 0.5 c1, times WS_GAIN; L to out[i],
    R to out[i + 32]; both heads stepped by the pitch (its floor pi, the rest pf), wrapped; c1, c0 by the
    recurrence. Registers: R8 s, R12 e, R9 len, R10 n_ip, R11 n_fr, R13 o_ip, R14 o_fr, R15 pi, R2 the count, I1 out"""
    a = Asm("ws_loop_a", 20)
    e, lab = a.e, a.lab
    a.enter()
    e("I0=R4")
    e("I1=R8")
    e("I4=R12")
    e("R8=DM (0,I4)")                           # p->s
    e("R12=DM (1,I4)")                          # p->e
    e("R0=DM (2,I4)")                           # p->pitch
    e("R9 = R12 - R8")
    e("R15 = TRUNC F0")
    e("F1 = FLOAT R15")
    e("COMP (F1,F0)")
    e("IF GT R15 = R15 - 1")                    # pi: WS_FLOOR
    e("F1 = FLOAT R15")
    e("F0 = F0 - F1")
    e(f"DM (-{L_PF},I6)=R0")                    # pf
    e(f"R10=DM ({o['n_ip']},I0)")
    e(f"R11=DM ({o['n_fr']},I0)")
    e(f"R13=DM ({o['o_ip']},I0)")
    e(f"R14=DM ({o['o_fr']},I0)")
    a.wrap("R10", "n0")
    a.wrap("R13", "o0")
    for fld, loc in (("c1", L_C1), ("c0", L_C0), ("k2", L_K2)):
        e(f"R0=DM ({o[fld]},I0)")
        e(f"DM (-{loc},I6)=R0")
    e("R2 = 32")
    e(f"R0=DM ({o['pcm']},I0)")
    e("R1 = 0x1")
    e("R1 = R0 AND R1")
    e("IF EQ JUMP .L_wr_m_in")
    e("R1 = -0x2")
    e("R0 = R0 AND R1")
    e(f"DM (-{L_PCM},I6)=R0")
    e("JUMP .L_wr_s_loop")
    lab(".L_wr_m_in")
    e(f"DM (-{L_PCM},I6)=R0")
    e("JUMP .L_wr_m_loop")
    for st in (True, False):
        tg = "s" if st else "m"
        lab(f".L_wr_{tg}_loop")
        head(a, st, "R10", "R11")
        e(f"DM (-{L_YL},I6)=R5")
        if st:
            e(f"DM (-{L_YR},I6)=R3")
        head(a, st, "R13", "R14")               # z: F5 (L), F3 (R)
        e(f"R0=DM (-{L_C1},I6)")
        e(f"R1 = {F_HALF}")
        e("F0 = F1 * F0")
        e("F0 = F1 - F0")                       # wn = 0.5 - 0.5 c1
        e(f"R1 = {F_GAIN}")
        e(f"R6=DM (-{L_YL},I6)")
        e("F6 = F6 - F5")
        e("F6 = F0 * F6")
        e("F6 = F5 + F6")
        e("F6 = F6 * F1")
        if st:
            e(f"R4=DM (-{L_YR},I6)")
            e("F4 = F4 - F3")
            e("F4 = F0 * F4")
            e("F4 = F3 + F4")
            e("F4 = F4 * F1")
            e("DM (32,I1)=R4")
        else:
            e("DM (32,I1)=R6")
        e("DM (I1,M6)=R6")
        advance(a, "R10", "R11", tg + "n")
        advance(a, "R13", "R14", tg + "o")
        e(f"R0=DM (-{L_K2},I6)")
        e(f"R1=DM (-{L_C1},I6)")
        e("F0 = F0 * F1")
        e(f"R3=DM (-{L_C0},I6)")
        e("F0 = F0 - F3")                       # c2 = k2 c1 - c0
        e(f"DM (-{L_C0},I6)=R1")
        e(f"DM (-{L_C1},I6)=R0")
        e("R2 = R2 - 1")
        e(f"IF GT JUMP .L_wr_{tg}_loop")
        e("JUMP .L_wr_done")
    lab(".L_wr_done")
    e(f"DM ({o['n_ip']},I0)=R10")
    e(f"DM ({o['n_fr']},I0)=R11")
    e(f"DM ({o['o_ip']},I0)=R13")
    e(f"DM ({o['o_fr']},I0)=R14")
    for fld, loc in (("c1", L_C1), ("c0", L_C0)):
        e(f"R0=DM (-{loc},I6)")
        e(f"DM ({o[fld]},I0)=R0")
    a.leave()
    return a.lines


def gain() -> list[str]:
    """tst_gain_a(o R4, g R8, dg R12): tst.c's DCAY loop, 32 samples: o[i] *= g, o[i + 32] *= g, g += dg"""
    a = Asm("tst_gain_a", 12)
    e, lab = a.e, a.lab
    a.enter(())
    e("I4=R4")
    e("R2 = 32")
    lab(".L_tg_loop")
    e("R0=DM (0,I4)")
    e("F0 = F0 * F8")
    e("R1=DM (32,I4)")
    e("F1 = F1 * F8")
    e("DM (32,I4)=R1")
    e("DM (I4,M6)=R0")
    e("F8 = F8 + F12")
    e("R2 = R2 - 1")
    e("IF GT JUMP .L_tg_loop")
    a.leave()
    return a.lines


def main() -> None:
    o = offsets()
    lines = [f"// ws_fast.s -- GENERATED by scripts/gen_ws_asm.py (ep/stretch, TSTRETCH's MLDY): wsol.c's ws_score by "
             "hand (AGPL-3.0-or-later, as csrc/tstretch)",
             ".SECTION/SW seg_l1_block0_swco;", ".GLOBAL ws_score_a.;", "ws_score_a.:"]
    e = lambda s: lines.append("    " + s + ";")              # noqa: E731
    e("I7=MODIFY (I7,-11)(NW)")
    for i, r in enumerate(("R2", "R9", "R10", "R11", "R12", "R13", "R14", "R15")):
        e(f"DM (-{i + 2},I6)={r}")
    e("R0=I1")
    e("DM (-10,I6)=R0")
    e("I4=R4")                                  # (w)
    e(f"R14=DM ({o['mw']},I4)")                 # words to compare
    e("R0 = ASHIFT R8 BY -5")                   # the row's first word: k >> 5
    e(f"R1 = {o['row']}")
    e("R0 = R0 + R1")
    e("R0 = LSHIFT R0 BY 2")                    # (byte addresses, -char-size-8: a word 4; DM's offsets and M6 in words)
    e("R0 = R0 + R4")
    e(f"R1 = {4 * o['src']}")
    e("R1 = R1 + R4")
    e("I1=R1")
    e("R1 = 0x1F")
    e("R12 = R8 AND R1")                        # r: the shift into the word
    e("R1 = 0x20")
    e("R13 = R12 - R1")                         # r - 32: the next word's right shift
    e("R3 = 0x0")
    e("R1 = 0x0")
    e("COMP (R12,R1)")
    e("IF NE R3 = NOT R3")                      # (r 0: the next word adds nothing)
    e("I4=R0")
    e("R9 = 0x55555555")
    e("R10 = 0x33333333")
    e("R11 = 0x0F0F0F0F")
    e("R2 = 0x3F")
    e("R15 = 0x0")
    lines.append(".L_ws_w:")
    e("R0=DM (I4,M6)")                          # row[wd]
    e("R1=DM (0,I4)")                           # row[wd + 1]
    e("R0 = LSHIFT R0 BY R12")
    e("R1 = LSHIFT R1 BY R13")
    e("R1 = R1 AND R3")
    e("R0 = R0 OR R1")
    e("R1=DM (I1,M6)")                          # src[q]
    e("R0 = R0 XOR R1")
    e("R1 = LSHIFT R0 BY -1")                   # the bits set (the C's popcount)
    e("R1 = R1 AND R9")
    e("R0 = R0 - R1")
    e("R1 = LSHIFT R0 BY -2")
    e("R1 = R1 AND R10")
    e("R0 = R0 AND R10")
    e("R0 = R0 + R1")
    e("R1 = LSHIFT R0 BY -4")
    e("R0 = R0 + R1")
    e("R0 = R0 AND R11")
    e("R1 = LSHIFT R0 BY -8")
    e("R0 = R0 + R1")
    e("R1 = LSHIFT R0 BY -16")
    e("R0 = R0 + R1")
    e("R0 = R0 AND R2")
    e("R15 = R15 + R0")
    e("R14 = R14 - 1")
    e("IF GT JUMP .L_ws_w")
    e("R0 = PASS R15")
    for i, r in enumerate(("R2", "R9", "R10", "R11", "R12", "R13", "R14", "R15")):
        e(f"{r}=DM (-{i + 2},I6)")
    e("I1=DM (-10,I6)")
    e("I12=DM (M7,I6)")
    e("JUMP (M14,I12) (DB)")
    e("RFRAME")
    e("NOP")
    lines.append(".ws_score_a.end:")
    lines += bits(o) + render(o) + gain()
    OUT.write_text("\n".join(lines) + "\n")
    print(f"wrote {OUT.relative_to(ROOT)}: {sum(1 for x in lines if x.startswith('    '))} instructions "
          f"(ws_state: mw {o['mw']}, src {o['src']}, row {o['row']})")


if __name__ == "__main__":
    main()

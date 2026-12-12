"""0.648-t15 (owner, 2026-12-09: "Main goal: No overruns"): the effects' frame cap.

v0.648-t14 ran six REVERBs chained with six FM Tone or WERP tracks past the frame's end in most blocks on
emu_fx_load's timed clock (peaks 1.036..1.074): the effects' budget (dnfw.mfx2.program.deadline) did not look at
how full the frame was, and the voices' guard takes no TAIL reading over 0.7 P. In T15:
- PERC's entry keeps the last frame's spare time (dnfw.perc.guard.frame_spare, guard word SPARE), and the
  effects keep their own time in the last frame (X fxlast, dnfw.mfx2.program.finish);
- the effects' deadline is at most FXLAST + SPARE - P/16, less how much later in the frame than last time the
  effects start (their own period over the frame's length, when over P/64 and at most P/2);
- nothing changes while either word is 0 (the runner's still clock).
These tests run the committed assembly of the three pieces, instruction by instruction, against those formulas,
and hold the words to their places. The load is the gate's fxload-xreverb and fxload-xmix (scripts/emu_fx_load.py).
"""
from __future__ import annotations

import itertools
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dnfw.mfx2 import program as P2                        # noqa: E402
from dnfw.perc import guard as G                           # noqa: E402
from dnfw.sampler import stereo as ST                      # noqa: E402

SHARC = ROOT / "csrc" / "waverider" / "sharc"
M32 = 0xFFFFFFFF
P = P2.P_DEFAULT
FC = G.FRAME_CYCLES


def s32(x: int) -> int:
    x &= M32
    return x - (1 << 32) if x & 0x80000000 else x


_RX = (("clock", re.compile(r"R(\d+) = EMUCLK;$")),
       ("load", re.compile(r"R(\d+) = DM\((0x[0-9a-f]+)\);$")),
       ("store", re.compile(r"DM\((0x[0-9a-f]+)\) = R(\d+);$")),
       ("addsub", re.compile(r"R(\d+) = R(\d+) ([+-]) R(\d+);$")),
       ("pass", re.compile(r"R(\d+) = PASS R(\d+);$")),
       ("lsh", re.compile(r"R(\d+) = LSHIFT R(\d+) BY (-?\d+);$")),
       ("comp", re.compile(r"COMP\(R(\d+), R(\d+)\);$")),
       ("imm", re.compile(r"R(\d+) = (0x[0-9a-f]+|-?\d+);$")),
       ("jump", re.compile(r"(?:IF (\w+) )?JUMP 0x[0-9a-f]+;$")))


class Asm:
    """The few fixed-point instructions these pieces use, run as the SHARC runs them: 32-bit two's complement,
    AZ/AN from the ALU (add, subtract, PASS, COMP), the shifter leaving them, LT = AN and LE = AN or AZ (fixed
    point, ALUSAT off). Any other instruction fails the test: the model must be looked at again."""

    def __init__(self, lines: list[str]):
        self.code: list = []
        self.labels: dict[str, int] = {}
        for ln in lines:
            body, _, note = ln.partition("//")
            body = body.strip()
            if not body or body.startswith(".GLOBAL"):
                continue
            m = re.match(r"(wr_\w+\.):$", body)
            if m:
                self.labels[m.group(1)] = len(self.code)
                continue
            for kind, rx in _RX:
                m = rx.match(body)
                if m:
                    tgt = re.search(r"->\s*(wr_\S+?\.)(?:\s|$)", note) if kind == "jump" else None
                    assert kind != "jump" or tgt, body
                    self.code.append((kind, m.groups(), tgt.group(1) if tgt else None))
                    break
            else:
                raise AssertionError(f"an instruction this model does not know: {body!r}")
        for kind, _g, tgt in self.code:
            assert kind != "jump" or tgt in self.labels, f"a jump out of the piece: {tgt}"

    def run(self, mem: dict, regs: dict | None = None, clock: int = 0):
        r = {k: v & M32 for k, v in (regs or {}).items()}
        az = an = False
        pc = steps = 0
        while pc < len(self.code):
            steps += 1
            assert steps < 1000, "no loop in these pieces"
            kind, g, tgt = self.code[pc]
            pc += 1
            if kind == "clock":
                r[int(g[0])] = clock & M32
            elif kind == "load":
                r[int(g[0])] = mem.get(int(g[1], 16), 0) & M32
            elif kind == "store":
                mem[int(g[0], 16)] = r[int(g[1])]
            elif kind == "addsub":
                a, b = r[int(g[1])], r[int(g[3])]
                v = (a + b if g[2] == "+" else a - b) & M32
                r[int(g[0])] = v
                az, an = v == 0, bool(v & 0x80000000)
            elif kind == "pass":
                v = r[int(g[1])]
                r[int(g[0])] = v
                az, an = v == 0, bool(v & 0x80000000)
            elif kind == "lsh":
                n, v = int(g[2]), r[int(g[1])]
                r[int(g[0])] = (v << n) & M32 if n >= 0 else v >> -n
            elif kind == "comp":
                a, b = s32(r[int(g[0])]), s32(r[int(g[1])])
                az, an = a == b, a < b
            elif kind == "imm":
                r[int(g[0])] = int(g[1], 0) & M32
            else:
                take = {None: True, "EQ": az, "NE": not az, "LT": an, "GE": not an,
                        "LE": an or az, "GT": not (an or az)}[g[0]]
                if take:
                    pc = self.labels[tgt]
        return r, az, an


def _code(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def _body(ln: str) -> str:
    return ln.split("//")[0].strip()


@pytest.fixture(scope="module")
def deadline() -> Asm:
    text = _code(SHARC / "mfx2.asm")
    a = next(i for i, ln in enumerate(text) if _body(ln) == "R11 = EMUCLK;")
    b = next(i for i in range(a, len(text)) if _body(text[i]) == f"DM({G.MFX_DL:#x}) = R10;")
    return Asm(text[a:b + 1])


@pytest.fixture(scope="module")
def finish() -> Asm:
    text = _code(SHARC / "mfx2.asm")
    a = next(i for i, ln in enumerate(text) if _body(ln) == "R10 = EMUCLK;")
    b = next(i for i in range(a, len(text)) if re.match(r"wr_m2_pkkeep_\d+\.:$", _body(text[i])))
    return Asm(text[a:b + 1])


@pytest.fixture(scope="module")
def spare() -> Asm:
    """tail_limit from AFTER's move (R8 = R8 - R10, its flags the first jump's) to frame_spare's last instruction
    (R8 = PASS R8, the flags again for tail_limit's own jump)"""
    text = _code(SHARC / "perc.asm")
    m = next(i for i in range(len(text) - 1) if _body(text[i]) == f"R10 = DM({G.MARK0:#x});"
             and _body(text[i + 1]) == f"R11 = DM({G.PREV_MARK:#x});")
    a, b = m - 2, next(i for i in range(m, len(text)) if _body(text[i]) == "R8 = PASS R8;")
    assert _body(text[a]) == "R8 = R8 - R10;" and "AFTER's move" in text[a]
    assert _body(text[a + 1]).startswith("IF EQ JUMP") and "splate" in text[a + 1]
    assert "flags again" in text[b] and b - a < 40
    return Asm(text[a:b + 1])


def ref_deadline(fxpeak: int, fxlast: int, spare_: int, entry: int, clock: int, period: int) -> int:
    p = period & M32 if P // 8 <= s32(period) <= 4 * P else P
    dl = s32(fxpeak + (p >> 4))
    dl = max(dl, (p >> 3) + (p >> 4))
    dl = min(dl, (p >> 2) + (p >> 4))
    if fxlast & M32 and spare_ & M32:
        cap = s32(fxlast + spare_ - (p >> 4))
        late = s32(s32(clock - entry) - p)
        if (p >> 6) < late <= (p >> 1):
            cap = s32(cap - late)
        dl = min(dl, cap)
    return dl & M32


def test_the_words_have_their_places():
    """SPARE is the guard word v0.637 kept for MFX_POST, which nothing ever wrote or read; fxlast the last of the
    effects' per-block words, under the stereo machines' hot words; neither moves a word that was there"""
    assert G.SPARE == G.GUARD + 0xE8 and G.GUARD <= G.SPARE < G.END and not hasattr(G, "MFX_POST")
    assert P2.X_NAMES[154:156] == ("fxpeak", "fxlast")
    L = P2.dsp_layout()
    assert L.X["fxlast"] == L.misc + 4 * 155 == 0x2e1f6c
    assert L.X["amp_kind0"] == L.X["fxlast"] + 4
    assert L.X["amp_kind15"] == L.misc + 4 * (len(P2.X_NAMES) - 1)
    assert L.misc + 4 * len(P2.X_NAMES) <= ST.HOT_L1


def test_who_writes_and_reads_the_words():
    """SPARE: written only by PERC's frame_spare (its two stores), read only by the effects' deadline; fxlast:
    written by finish, read by the deadline, nowhere else"""
    files = {f.name: f.read_text(encoding="utf-8") for f in SHARC.glob("*.asm")}

    def uses(addr: int):
        a = f"{addr:#x}"
        st = {n: sum(1 for ln in t.splitlines() if _body(ln).startswith(f"DM({a}) =")) for n, t in files.items()}
        ld = {n: sum(1 for ln in t.splitlines() if _body(ln).endswith(f"= DM({a});")) for n, t in files.items()}
        every = {n: sum(1 for ln in t.splitlines() if a in _body(ln).lower()) for n, t in files.items()}
        return ({k: v for k, v in st.items() if v}, {k: v for k, v in ld.items() if v},
                {k: v for k, v in every.items() if v})
    assert uses(G.SPARE) == ({"perc.asm": 2}, {"mfx2.asm": 1}, {"perc.asm": 2, "mfx2.asm": 1})
    fx = P2.dsp_layout().X["fxlast"]
    assert uses(fx) == ({"mfx2.asm": 1}, {"mfx2.asm": 1}, {"mfx2.asm": 2})


def test_the_deadline_is_the_formula(deadline):
    """every combination of the words, the period and the effects' own period, the plausible and the not, against
    ref_deadline; ENTRY is this entry's clock"""
    periods = (0, P, P // 8 - 1, P // 8, 4 * P, 4 * P + 1, 700_000, -5 & M32)
    peaks = (0, 60_000, 150_000, 300_000, 0x7FFFFFF0)
    lasts = (0, 1, 158_000, 400_000)
    spares = (0, -700_000 & M32, -50_000 & M32, 1, 30_000, 76_316, 400_000)
    lates = (-100_000, 0, P >> 6, (P >> 6) + 1, 22_234, 88_205, P >> 1, (P >> 1) + 1, 0x7FFFFFFF)
    entry = 0x7FFF0000                                   # the clock wraps in some
    n = 0
    for period, fxpeak, fxlast, sp, late in itertools.product(periods, peaks, lasts, spares, lates):
        p = period if P // 8 <= s32(period) <= 4 * P else P
        clock = (entry + p + late) & M32
        mem = {G.PERIOD: period, P2.dsp_layout().X["fxpeak"]: fxpeak, P2.dsp_layout().X["fxlast"]: fxlast,
               G.SPARE: sp, G.MFX_ENTRY: entry}
        deadline.run(mem, clock=clock)
        want = ref_deadline(fxpeak, fxlast, sp, entry, clock, period)
        assert mem[G.MFX_DL] == want, (period, fxpeak, fxlast, s32(sp), late, s32(mem[G.MFX_DL]), s32(want))
        assert mem[G.MFX_ENTRY] == clock
        n += 1
    assert n == 8 * 5 * 4 * 7 * 9


def test_the_deadline_cases(deadline):
    """the cases the change is for, in numbers: the runner's still clock (T14's deadline), the gate's K8 (above
    what the effects took), XR6S's block 41 (six REVERBs, six WERP notes started: 104,445 cycles, not 200,000)"""
    X = P2.dsp_layout().X

    def dl(fxpeak, fxlast, sp, late, period=P):
        mem = {G.PERIOD: period, X["fxpeak"]: fxpeak, X["fxlast"]: fxlast, G.SPARE: sp & M32, G.MFX_ENTRY: 1000}
        deadline.run(mem, clock=1000 + period + late)
        return s32(mem[G.MFX_DL])
    # the still clock: FXLAST never measured, SPARE 0: FXPEAK + P/16 in 3/16 .. 5/16 P, as T14
    assert dl(0, 0, 0, -P) == 3 * P // 16 - 1 == (P >> 3) + (P >> 4)
    assert dl(158_000, 0, 50_000, 88_205) == 158_000 + (P >> 4)
    assert dl(158_000, 158_000, 0, 88_205) == 158_000 + (P >> 4)
    # K8's tightest block (spare 84,120, the effects 20,117 later): over what they need, so nothing changes
    assert dl(160_000, 160_000, 84_120, 20_117) == 160_000 + 84_120 - (P >> 4) - 20_117 == 182_337
    # XR6S block 41
    assert dl(158_000, 158_000, 76_316, 88_205) == 158_000 + 76_316 - (P >> 4) - 88_205 == 104_445
    # late by P/64 or less, or by more than P/2 (an entry missed): no shift
    assert dl(158_000, 158_000, 76_316, P >> 6) == dl(158_000, 158_000, 76_316, 0) == 192_650
    assert dl(158_000, 158_000, 76_316, (P >> 1) + 1) == 192_650
    # a frame that ran over (SPARE below 0): every track can be left dry
    assert dl(158_000, 158_000, -200_000, 0) < 0


def test_finish_keeps_a_frame_or_less(finish):
    """FXLAST is the effects' own time when it is more than 0 and less than P_DEFAULT, else left as it was (the
    still clock: never written, so 0)"""
    X = P2.dsp_layout().X
    for own in (-5, 0, 1, 150_000, P - 1, P, P + 1, 0x7FFFFFFF, 0x80000000):
        for old in (0, 12_345):
            mem = {G.MARK: 0, G.MFX_ENTRY: 0x10000000, X["fxlast"]: old, X["fxpeak"]: 50_000}
            finish.run(mem, clock=(0x10000000 + own) & M32)
            want = own if 0 < s32(own) < P else old
            assert mem[X["fxlast"]] == want & M32, (own, old)


def ref_spare(mark0: int, prev: int, after: int, period: int, old: int) -> int:
    if after & M32 == 0:
        return s32(FC - period) if s32(period) > FC + (FC >> 6) else old
    sp = s32(s32(mark0 - prev) - after)
    if sp >= s32(period) or s32(sp + period) <= 0 or sp == 0:
        return old
    return sp


def test_frame_spare_is_the_formula(spare):
    """the last frame's spare time, MARK0 - the last MARK - AFTER's move, kept only between -P and P (0 not); with
    AFTER still, only a frame that began more than P/64 late is a reading (P - its length). R8, R13 and the flags
    of R8 as they came: tail_limit's next jump (EQ: AFTER did not move) is unchanged"""
    mark0 = 0x40000000
    n = 0
    for back, after, period, old in itertools.product(
            (FC, FC + 20_000, 2 * FC, 10, 0, -FC),
            (0, 1, 500_000, 590_351, 660_000, 700_000, 1_400_000, -5),
            (FC, FC + (FC >> 6), FC + (FC >> 6) + 1, 2 * FC, 300_000),
            (0, 12_345)):
        prev = (mark0 - back) & M32
        mem = {G.MARK0: mark0, G.PREV_MARK: prev, G.SPARE: old}
        regs, az, an = spare.run(mem, regs={8: 0x50000000 + after, 10: 0x50000000, 13: period, 9: 77})
        want = ref_spare(mark0, prev, after, period, old)
        assert s32(mem[G.SPARE]) == want, (back, after, period, old, s32(mem[G.SPARE]), want)
        assert regs[8] == after & M32 and regs[13] == period & M32 and regs[9] == 77
        assert az == (after & M32 == 0) and an == (s32(after) < 0)
        n += 1
    assert n == 6 * 8 * 5 * 2

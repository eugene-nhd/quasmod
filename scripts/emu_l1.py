"""L2 the DT2's way (drive lane): l1.asm (ARM, the PB_00 callback, the task's serve) against the DN2 1.11 sound chip's
own SPI1 driver and FreeRTOS, in digikit's SHARC runner.

    ./dev 'cd /work/kittito/drive && DNFW_SELAS=/work/tools/sel/selas $EMU_PY scripts/emu_l1.py'

REAL, executed: our code; stock's SPI1 open (0x1cc753), its six set-up calls, the ring hand-over (0x1cc019) and the
PA_3 routine (0x1ca6b7), FreeRTOS's xTaskCreate (0xb88839) and notify (0xb88e41), from the DN2 1.11 image. MODELLED: register reset values (zero). NOT SHOWN: the SPI1
block and its DMA running, the scheduler switching to the task (its loop is two calls; serve is run here directly), timing. The wires were seen working on Eugene's unit (L1).
"""
from __future__ import annotations

import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DK = pathlib.Path(os.environ.get("LP0_DIGIKIT", "/work/digikit"))
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts"), str(DK / "tools"), str(DK)]
import l1_gen as gen  # noqa: E402
from dnfw.sampler import machines as SM  # noqa: E402
from dnfw.waverider import dsp  # noqa: E402
import sharc_harness as h  # noqa: E402
import sharcldr  # noqa: E402
from dnfw.image import bootstream  # noqa: E402
from dnfw.sampler import l1probe as L  # noqa: E402

BLOB = pathlib.Path(os.environ.get("DN2_SECTION7", "/work/emu-data/sections-1.11/section_7_BLOB.bin"))
W = L.WORDS
SPI = {0: 0x3102E000, 1: 0x3102F000, 2: 0x31030000}
PORTA = 0x31004000
STOCK_OPEN = 0x1CA63E
HANDLE = 0x268D08                                   # what stock's own open puts at 0x2c0078 (emu_spi1_probe.py open)


def mmrs() -> list[int]:
    out = []
    for k, base in SPI.items():
        out += range(base, base + 0x80, 4)
        out += range(0x3102D000 + 0x100 * k, 0x3102D000 + 0x100 * k + 0x40, 4)
        out += range(0x3102D080 + 0x100 * k, 0x3102D080 + 0x100 * k + 0x40, 4)
    for n in (85, 86, 87, 88, 158, 159, 89, 90, 91, 92, 160, 161, 69, 70, 71, 72, 156, 157):
        out += (0x31089800 + 8 * n, 0x31089804 + 8 * n)
    out += range(PORTA, PORTA + 0x80, 4)
    return out


def xs(x: int) -> int:
    return (((x << 7) | (x >> 25)) + 0x9E3779B9) & 0xFFFFFFFF


def pattern(seed: int, n: int) -> list[int]:
    out, x = [], seed
    for _ in range(n):
        x = xs(x)
        out.append(x)
    return out


class Sharc:
    def __init__(self, stream: bytes, start: int):
        self.runner = h._make_runner(sharcldr.LoadedMemory.from_stream(stream), "dn2-1.11", start,
                                     {"I6": 0x300000, "I7": 0x2FFF00})
        for a in mmrs():
            self.poke(a, 0)

    def poke(self, a, v): h._poke(self.runner.state, a, v)
    def word(self, a): return h._dm_word(self.runner.state, a)

    def writes(self) -> dict[int, int]:
        return {a: v for a, v in ((a, self.word(a)) for a in mmrs()) if v}

    def call(self, sw, regs=None, steps=400_000):
        new = self.runner.fresh_call(sw, regs={"R12": 0xFFF, **(regs or {})}, diagnose_unknown=True)
        r = new.run(max_steps=steps)
        back = r.halt.pc_sw == 0x1000 and "unmapped" in r.halt.text      # l1_cmd's own return: JUMP to R12 + 1
        if r.halt.reason != "return without followed call" and not back:
            raise RuntimeError(f"call {sw:#x}: {r.halt.reason} at {r.halt.pc_sw:#x}: {r.halt.text}")
        self.runner = new
        return r.instructions


def main() -> int:
    fails = []

    def check(what, ok, more=""):
        print(("ok    " if ok else "FAIL  ") + what + (f"  ({more})" if more else ""), flush=True)
        if not ok:
            fails.append(what)

    stock = BLOB.read_bytes()
    code, sw = gen.assemble()
    for a, n in ((L.CODE_LOAD, L.SPAN), (L.TXBUF, 0x2000)):
        hit = [b for b in bootstream.walk(stock).blocks if b.count and b.target < a + n and a < b.target + b.count]
        check(f"stock loads nothing in {a:#x}+{n:#x}", not hit, ", ".join(f"{b.target:#x}+{b.count:#x}" for b in hit))
    stream = bootstream.insert_before_final(stock, bootstream.block(L.CODE_LOAD, code + bytes(L.SPAN - len(code))))

    ref = Sharc(stock, STOCK_OPEN)                  # stock's own open (DN2 0x1ca63e, never called by stock)
    ref.call(STOCK_OPEN)
    want = {a: v for a, v in ref.writes().items() if SPI[1] <= a < SPI[1] + 0x80}

    s = Sharc(stream, sw["l1_cmd"])
    for a in [*range(L.CODE_LOAD + L.TAIL, L.CODE_LOAD + L.SPAN, 4), *range(L.TXBUF, L.BLOCK + 0x40, 4)]:
        s.poke(a, 0)
    s.poke(L.HANDLE_AT, 0)

    s.poke(W["OP"], 0)
    for op in (0, 2, 4, 7):
        s.poke(W["OP"], op)
        s.call(sw["l1_cmd"])
    check("ops other than ARM do nothing", s.word(W["ERROR"]) == 0 and not s.writes())
    n = s.call(sw["l1_pb0"])
    check("a PB_00 pulse before ARM does nothing (stock would end a transfer through a null handle)",
          not s.writes() and s.word(W["CLOSE_RET"]) == 0 and s.word(W["WOKEN"]) == 0, f"{n} instructions")

    s.poke(W["ERROR"], 0)
    s.poke(W["OP"], L.ARM)
    n = s.call(sw["l1_cmd"], steps=2_000_000)
    got = s.writes()
    task = s.word(W["TASK"])
    check("ARM: no error, armed, the handle where stock's open puts it",
          s.word(W["ERROR"]) == 0 and s.word(W["ARMED"]) == 1 and s.word(L.HANDLE_AT) == HANDLE,
          f"{n} instructions, error {s.word(W['ERROR']):#x}, handle {s.word(L.HANDLE_AT):#x}")
    check("ARM: the request task created by stock FreeRTOS's xTaskCreate (a handle back)", task != 0, f"task {task:#x}")
    spi1 = {a: v for a, v in got.items() if SPI[1] <= a < SPI[1] + 0x80}
    check("ARM: SPI1's registers as stock's own open sets them", spi1 == want,
          f"ours {[(hex(a - SPI[1]), hex(v)) for a, v in sorted(spi1.items())]}, "
          f"stock {[(hex(a - SPI[1]), hex(v)) for a, v in sorted(want.items())]}")
    others = {a: v for a, v in got.items() if not (SPI[1] <= a < SPI[1] + 0x80 or 0x3102D100 <= a < 0x3102D200
                                                    or 0x31089800 + 8 * 89 <= a < 0x31089800 + 8 * 162)}
    check("ARM: no other SPI, its DMA or port A register written", not others,
          str([(hex(a), hex(v)) for a, v in sorted(others.items())]))
    TXD, RXD = 0x3102D100, 0x3102D180

    def rings_at_start(first=0x400):
        """each channel in descriptor-list mode (FLOW 4, enabled) from its first descriptor; both descriptors a direction
        on our buffer, linked in a loop, as the driver makes stock's own (drive-l2h): the first FIRST 16-bit words (the
        whole buffer at ARM, after a request the answer and its sum, drive-l2i), the second the whole buffer"""
        ok = True
        for dma, d, buf, cfg in ((TXD, L.DTX, L.TXBUF, 0x144115), (RXD, L.DRX, L.RXBUF, 0x144117)):
            ok &= s.word(dma) == d and (s.word(dma + 8) >> 12) & 7 == 4 and s.word(dma + 8) & 1 == 1
            ok &= s.word(d) == d + 0x1C and s.word(d + 0x1C) == d
            ok &= all((s.word(e + 4), s.word(e + 8), s.word(e + 0xC), s.word(e + 0x10)) == (buf, cfg, count, 2)
                      for e, count in ((d, first), (d + 0x1C, 0x400)))
        return bool(ok)
    check("ARM: both rings 2 KB on our buffers, 16 bits a step, two descriptors a direction in a loop the DMA follows "
          "itself (the DT2's 0x1c7d09 shape)", rings_at_start())
    sec = {(a - 0x31089800) // 8: v for a, v in got.items() if 0x31089800 + 8 * 89 <= a < 0x31089800 + 8 * 162}
    ref_sec = {(a - 0x31089800) // 8: v for a, v in ref.writes().items() if 0x31089800 + 8 * 89 <= a < 0x31089800 + 8 * 162}
    check("ARM: SPI1's interrupt sources as stock's own open sets them", sec == ref_sec, f"{sec} vs {ref_sec}")
    s.poke(W["OP"], L.ARM)
    s.call(sw["l1_cmd"])
    check("a second ARM does nothing (no second task)", s.word(W["ERROR"]) == 0 and s.writes() == got and s.word(W["TASK"]) == task)
    check("ARM: the handle copied beside ERROR (the pair ARM reports)", s.word(W["HANDLE"]) == HANDLE)

    notes = task + 0x50                             # the TCB's notification count (0xb891fa reads it there)
    before = s.word(notes)
    s.poke(W["CLOSE_RET"], 0xDEAD)
    n = s.call(sw["l1_pb0"], steps=400_000)
    check("PB_00 after ARM: the transfer ended (stock 0x1cbac0 ran) and the task notified once",
          s.word(W["CLOSE_RET"]) != 0xDEAD and s.word(notes) == before + 1, f"{n} instructions, count {before} -> {s.word(notes)}")
    s.poke(notes, 0)

    def be32(x):                                    # a big-endian u32 as the receive ring lands it: two 16-bit frames
        return ((x >> 16) & 0xFFFF) | (x & 0xFFFF) << 16

    def request(kind, off, frames, flag=0):
        s.poke(L.RXBUF, kind | flag << 16)
        s.poke(L.RXBUF + 4, be32(off))
        s.poke(L.RXBUF + 8, be32(frames))

    POOLB = SM.POOL_WORDS * 4
    for off, frames in ((SM.REC_OFFSET, 1024), (0, 1), (SM.REC_OFFSET + 0x12340, 7), (POOLB - 2048, 1024)):
        words = (frames + 1) // 2
        tail = 2 if words < L.ANSWER // 4 else 0       # a whole answer fills the buffer: nothing after it to look at
        pat = pattern(off ^ frames, words + 2)
        for j, v in enumerate(pat):
            s.poke(dsp.SMP_POOL_DDR + off + 4 * j, v)
        for j in range(words + tail):
            s.poke(L.TXBUF + 4 * j, 0x5A5A5A5A)
        request(L.REQ_SAVE, off, frames)
        s.poke(PORTA + 0x34, 0)
        for o in (4, 0xC):
            s.poke(TXD + o, 0)
            s.poke(RXD + o, 0)
        served = s.word(W["SERVED"])
        s.call(sw["l1_pb0"], steps=400_000)           # as on the unit: the request's pulse ends the transfer first
        s.poke(notes, 0)
        n = s.call(sw["serve"], steps=400_000)
        sent = [s.word(L.TXBUF + 4 * j) for j in range(words + tail)]
        check(f"request 4, {frames} frames at pool byte {off:#x}: copied into the send buffer (and no further), its sum after "
              f"the 2 KB, rings back at their start, PA_3 flipped", sent[:words] == pat[:words] and sent[words:] == [0x5A5A5A5A] * tail
              and rings_at_start(L.ANSWER_IN // 2) and s.word(PORTA + 0x34) == 8 and s.word(W["SERVED"]) == served + 1
              and s.word(L.SUM_AT) == sum(pat[:words]) & 0xFFFFFFFF,
              f"{n} instructions, error {s.word(W['ERROR']):#x}, copy {sent[:words] == pat[:words]}, after {sent[words:] == [0x5A5A5A5A] * tail}, "
              f"sum {s.word(L.SUM_AT):#x}, rings {rings_at_start(L.ANSWER_IN // 2)} TX {[hex(s.word(TXD + o)) for o in (4, 8, 0xC, 0x10)]} RX {[hex(s.word(RXD + o)) for o in (4, 8, 0xC, 0x10)]}, "
              f"PA {s.word(PORTA + 0x34):#x}")
    for kind, off, frames, why in ((5, 0, 16, "another request number"), (L.REQ_SAVE, 0, 0, "no frames"),
                                   (L.REQ_SAVE, 0, 1025, "over 2 KB"), (L.REQ_SAVE, 2, 16, "not word aligned"),
                                   (L.REQ_SAVE, POOLB, 1, "past the pool"), (L.REQ_SAVE, POOLB - 1024, 1024, "running past the pool"),
                                   (L.REQ_SAVE, 0xFFFFFFFC, 16, "a huge offset")):
        request(kind, off, frames)
        s.poke(PORTA + 0x34, 0)
        s.poke(L.TXBUF, 0x5A5A5A5A)
        bad, served = s.word(W["BAD"]), s.word(W["SERVED"])
        s.call(sw["l1_pb0"], steps=400_000)
        s.poke(notes, 0)
        s.call(sw["serve"], steps=400_000)
        check(f"refused ({why}): counted, nothing copied, no ready edge, the rings put back for the next request",
              s.word(W["BAD"]) == bad + 1 and s.word(W["SERVED"]) == served and s.word(L.TXBUF) == 0x5A5A5A5A
              and s.word(PORTA + 0x34) == 0 and rings_at_start(L.ANSWER_IN // 2))
    check("the span's code is untouched", all(s.word(L.CODE_LOAD + 4 * j) == int.from_bytes(code[4 * j:4 * j + 4], "little")
                                             for j in range(len(code) // 4)))
    print(f"\n{len(fails)} failed" if fails else "\nall passed")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())

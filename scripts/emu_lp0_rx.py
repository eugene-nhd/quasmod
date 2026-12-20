"""EXPERIMENT (drive lane): pages from stock DN2's own sender, through the stock link-port driver, into lp0_rx.asm.

    ./dev 'cd /work/kittito/drive && DNFW_SELAS=/work/tools/sel/selas $EMU_PY scripts/emu_lp0_rx.py'

REAL, executed: the ColdFire page sender 0x400cf9aa with its word senders; the SHARC driver's open (0x1caffb), set
callback, submit and DMA-done interrupt routine (0x1cae6b) from the DN2 1.11 image; our receiver.
MODELLED: the scheduler lock and the 100 us sleep (return at once); the wires (a byte is latched when the clock
falls, low byte first, as digikit's sharc_lp0.py); the port and its DMA (Port, below: words go where the driver's
registers say, only while they say so); the interrupt's dispatch (a direct call).
NOT SHOWN: that the wires exist, timing, speed, cache behaviour, audio while it runs.
"""
from __future__ import annotations

import os
import pathlib
import random
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DK = pathlib.Path(os.environ.get("LP0_DIGIKIT", "/work/digikit"))
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts"), str(DK / "tools"), str(DK)]
import lp0_rx as rx  # noqa: E402
import sharc_harness as h  # noqa: E402
import sharc_lp0 as wire  # noqa: E402
import sharcldr  # noqa: E402
from dnfw.image import bootstream  # noqa: E402

SEC = pathlib.Path(os.environ["DT2_SECTIONS"])
C = rx.C
LP, DMA = 0x30FFE000, 0x30FFF000
SEC_SOURCE = 0x31089800                                                  # interrupt controller: control, status a source
SOURCES = (81, 82, 168)                                                  # LP0: DMA done, status, DMA error
ISR_DONE = 0x1CAE6B
I6 = 0x16                                                                # its register code
TABLE = 0x268CA8                                                         # LP0's entry in the driver's table: its handle
POOL, GUARD = 0x84000000, 0xA5A5A5A5


def dt2_reference() -> tuple[int, int]:
    """-> (LP0 control, DMA configuration) after the DT2's own receive setup 0x1c7ec5, executed"""
    blob = pathlib.Path(os.environ.get("DT2_SECTION7", "/work/dt2s117/section_7_BLOB.bin")).read_bytes()
    r = h._make_runner(sharcldr.LoadedMemory.from_stream(blob), "dt2-1.16", 0x1C7EC5, {"I6": 0x300000, "I7": 0x2FFF00})
    for a in [*range(0x261C20, 0x261CA0, 4), *range(0x268220, 0x268240, 4), 0x269244, *mmrs()]:
        h._poke(r.state, a, 0)
    if r.run(max_steps=100_000).halt.reason != "return without followed call":
        raise RuntimeError("the DT2's setup did not return")
    return h._dm_word(r.state, LP), h._dm_word(r.state, DMA + 8)


def mmrs() -> list[int]:
    """the registers the driver reads; their reset values are [assumed] zero"""
    return ([LP + 4 * k for k in range(8)] + [DMA + 4 * k for k in range(16)]
            + [SEC_SOURCE + 8 * n + k for n in SOURCES for k in (0, 4)])


# -- the main chip ---------------------------------------------------------------------------------------------

class Sender:
    """stock 0x400cf9aa(tag, buffer, header) in a bare unicorn ColdFire"""
    ENTRY, LOCK, UNLOCK, SLEEP = 0x400CF9AA, 0x400015A0, 0x400016D2, 0x4013464C
    STACK, BUF, STOP = 0x4E000000, 0x4D000000, 0x4C000000

    def __init__(self):
        import unicorn as U
        from unicorn import m68k_const as K
        self.K, self.uc = K, U.Uc(U.UC_ARCH_M68K, U.UC_MODE_BIG_ENDIAN)
        self.uc.ctl_set_cpu_model(K.UC_CPU_M68K_CFV4E)
        self.uc.mem_map(0x40000000, 0x10000000)
        self.uc.mem_map(0x8C000000, 0x1000)
        self.uc.mem_write(0x40000400, (SEC / "section_3_MAIN_OS.bin").read_bytes())
        for a in (self.LOCK, self.UNLOCK, self.SLEEP):
            self.uc.mem_write(a, b"\x4e\x75")                            # rts
        self.writes, self.polls, self.ready_after = [], 0, 0
        self.uc.hook_add(U.UC_HOOK_MEM_WRITE, self._write, begin=0x8C000000, end=0x8C00000F)
        self.uc.hook_add(U.UC_HOOK_MEM_READ, self._read, begin=0x8C000002, end=0x8C000003)

    def _write(self, uc, typ, addr, size, value, data):
        self.writes.append((addr, value & 0xFFFF))

    def _read(self, uc, typ, addr, size, value, data):
        self.polls += 1
        uc.mem_write(0x8C000002, struct.pack(">H", 1 if self.polls > self.ready_after else 0))

    def send(self, tag: int, block: bytes, header: int, count: int = 0) -> list[int]:
        """-> the 32-bit words on the wire. COUNT bounds the run (a line that is never ready)"""
        assert len(block) == 4096
        self.writes, self.polls = [], 0
        sp = self.STACK
        self.uc.mem_write(self.BUF, block)
        self.uc.mem_write(sp, struct.pack(">4I", self.STOP, tag, self.BUF, header))
        self.uc.reg_write(self.K.UC_M68K_REG_A7, sp)
        self.uc.emu_start(self.ENTRY, self.STOP, count=count)
        self.finished = self.uc.reg_read(self.K.UC_M68K_REG_PC) == self.STOP
        words, tail = wire.pack_words(wire.latch_bytes((a, v, False) for a, v in self.writes))
        assert not tail
        return words


# -- the sound chip ----------------------------------------------------------------------------------------------

class Sharc:
    def __init__(self):
        self.code, self.sw = rx.assemble()
        stock = (SEC / "section_7_BLOB.bin").read_bytes()
        for a, n in ((rx.CODE_LOAD, rx.CODE_SPAN), (rx.BUFFER, 0x4000)):
            if any(b.count and b.target < a + n and a < b.target + b.count for b in bootstream.walk(stock).blocks):
                raise SystemExit(f"stock loads something in {a:#x}+{n:#x}")
        stream = bootstream.insert_before_final(stock, bootstream.block(rx.CODE_LOAD, self.code + bytes(rx.CODE_SPAN - len(self.code))))
        self.memory = sharcldr.LoadedMemory.from_stream(stream)
        self.runner = h._make_runner(self.memory, "dn2-1.11", self.sw["lp0_start"], {"I6": 0x300000, "I7": 0x2FFF00})
        for a in list(range(rx.WORK, rx.WORK + rx.WORK_BYTES, 4)) + list(range(rx.BLOCK, rx.BLOCK + 0x80, 4)):
            self.poke(a, 0)
        for a in mmrs():
            self.poke(a, 0)

    def poke(self, a, v): h._poke(self.runner.state, a, v)
    def word(self, a): return h._dm_word(self.runner.state, a)

    def call(self, sw, regs=None, steps=200_000):
        """a C call. The driver reaches our callback by an indirect JUMP, which the runner does not record as a
        call: record it at the callback's entry, from the return address the driver pushed"""
        new = self.runner.fresh_call(sw, regs=regs or {}, diagnose_unknown=True)
        done = self.sw["lp0_done"]
        new.breakpoints = frozenset({done} - {sw})
        n, self.callbacks = 0, []
        while True:
            r = new.run(max_steps=steps)
            n += r.instructions
            if r.halt.reason != "breakpoint":
                break
            back = h._dm_word(new.state, new.state.uregs[I6].value - 4) + 1
            self.callbacks.append(back)
            new.state.call_stack.append(back)
            new.breakpoints = frozenset()
        if r.halt.reason != "return without followed call":
            raise RuntimeError(f"call {sw:#x}: {r.halt}")
        self.runner = new
        return n


class Port:
    """Link port 0 and its DMA channel, as far as the driver's own register writes define them"""
    def __init__(self, s: Sharc): self.s = s

    def armed(self) -> bool:
        ctl, cfg = self.s.word(LP), self.s.word(DMA + 8)
        return bool(ctl & 1) and not ctl & 8 and bool(cfg & 1) and bool(cfg & 2)

    def deliver(self, words, event=True) -> int:
        s = self.s
        if not self.armed():
            raise RuntimeError("the port is not armed")
        at, n, step = s.word(DMA + 4), s.word(DMA + 12), s.word(DMA + 16)
        if len(words) != n:
            raise RuntimeError(f"{len(words)} words for a transfer of {n}")
        for k, w in enumerate(words):
            s.poke(at + k * step, w)
        s.poke(DMA + 0x30, 1)                                            # the DMA status: done
        steps = s.call(ISR_DONE, {"R4": 81, "R8": s.word(C["HANDLE"])})
        s.poke(DMA + 0x30, 0)                                            # write-1-to-clear
        return steps


def main() -> int:
    fails = []

    def check(what, ok, more=""):
        print(("ok    " if ok else "FAIL  ") + what + (f"  ({more})" if more else ""), flush=True)
        if not ok:
            fails.append(what)

    cf, s = Sender(), Sharc()
    port = Port(s)
    rnd = random.Random(1)
    s.poke(C["BASE"], POOL); s.poke(C["LIMIT"], 0xC8000)
    tag = lambda p, n=8: 0xA5 << 24 | n << 20 | p * 8                     # noqa: E731  (page p: sector 8 p)

    n = s.call(s.sw["lp0_start"])  # (lp0_cmd sets BASE and LIMIT itself; called directly here)
    regs = {k: hex(s.word(a)) for k, a in (("ctl", LP), ("addr", DMA + 4), ("cfg", DMA + 8), ("count", DMA + 12), ("step", DMA + 16))}
    check("the stock driver opens, takes our callback and arms", s.word(C["ERROR"]) == 0 and s.word(C["HANDLE"]) == TABLE and port.armed(),
          f"{n} instructions, error {s.word(C['ERROR'])}, handle {s.word(C['HANDLE']):#x}, {regs}")
    check("the transfer it arms is ours", (s.word(DMA + 4), s.word(DMA + 12), s.word(DMA + 16)) == (rx.BUFFER, rx.WORDS, 4))

    ref = dt2_reference()
    check("port control and DMA configuration equal what the DT2 programs", (s.word(LP), s.word(DMA + 8)) == ref, f"{ref[0]:#x}, {ref[1]:#x}")

    pages = [1, 2, 3, 0x7FF, 0x18FFF]
    sent, steps = {}, []
    for p in pages:
        sent[p] = bytes(rnd.randrange(256) for _ in range(4096))
        for a in (POOL + p * 4096 - 4, POOL + p * 4096 + 4096):
            if s.word(a) == 0:
                s.poke(a, GUARD)
    for p in pages:
        words = cf.send(tag(p), sent[p], 0)
        check(f"page {p:#x}: the stock sender puts 1,025 words on the wire", cf.finished and len(words) == 1025 and words[0] == tag(p))
        steps.append(port.deliver(words))
        check(f"page {p:#x}: the driver called us once, from its own place, and the port is armed again",
              s.callbacks == [0x1CAE1C] and port.armed() and s.word(C["ERROR"]) == 0 and (s.word(LP), s.word(DMA + 8)) == ref)

    def page(p):
        return struct.pack("<1024I", *(s.word(POOL + p * 4096 + 4 * k) for k in range(1024)))

    for p in pages:
        want = struct.pack("<2048h", *struct.unpack(">2048h", sent[p]))
        check(f"page {p:#x}: all 4,096 bytes in the pool, as little-endian int16", page(p) == want)
    check("nothing written just outside the pages", s.word(POOL + 4096 - 4) == GUARD and s.word(POOL + 4 * 4096) == GUARD
          and s.word(POOL + 0x7FF * 4096 - 4) == GUARD and s.word(POOL + 0x800 * 4096) == GUARD and s.word(POOL + 0x19000 * 4096) == GUARD)
    check("five pages counted", s.word(C["PAGES"]) == 5 and s.word(C["REFUSED"]) == 0, f"{max(steps)} instructions a page")

    before = {a: v for a, v in ((a, s.word(a)) for a in (POOL, POOL + 4092, POOL + 0x19000 * 4096))}
    junk = bytes(range(256)) * 16
    for k, t in enumerate((0, 1, tag(0x18FFF, 9), tag(0x18FFF, 0), tag(0x19000), tag(0x18FFF) + 1, 0xFFFFFFFF, 0xA5FFFFFF), 1):
        port.deliver(cf.send(t, junk, 1))
        check(f"tag {t:#x} refused, port armed again", s.word(C["REFUSED"]) == k and s.word(C["LAST_TAG"]) == t and port.armed())
    check("refused pages wrote nothing", all(s.word(a) == v for a, v in before.items()) and s.word(C["PAGES"]) == 5)

    part = bytes(rnd.randrange(256) for _ in range(4096))
    s.poke(POOL + 0x900 * 4096 + 3 * 512, GUARD)
    port.deliver(cf.send(0xA5 << 24 | 3 << 20 | 0x900 * 8, part, 0))
    check("a short page: 3 sectors kept, nothing after them", page(0x900)[:1536] == struct.pack("<768h", *struct.unpack(">768h", part[:1536]))
          and s.word(POOL + 0x900 * 4096 + 1536) == GUARD and s.word(C["PAGES"]) == 6)
    h_ = s.word(C["HANDLE"])
    s.call(s.sw["lp0_done"], {"R4": 0, "R8": 2, "R12": 0})
    check("an error event is counted and nothing else", s.word(C["EVENTS"]) == 1 and s.word(C["LAST_EVENT"]) == 2 and s.word(C["PAGES"]) == 6 and h_ == s.word(C["HANDLE"]))

    cf.ready_after = 10 ** 9
    cf.send(1, junk, 0, count=200_000)
    check("stock's sender never gives up when the line is never ready (so we must not call it untested)",
          not cf.finished and not any(a == wire.FLEXBUS_DATA for a, _ in cf.writes), f"{cf.polls} polls")
    print(f"\n{len(fails)} failed" if fails else "\nall passed")
    return bool(fails)


if __name__ == "__main__":
    sys.exit(main())

"""TEST BUILD ONLY (drive lane): the whole fast-link test, emulated, against a build's own bytes.

    ./dev 'cd /work/kittito/drive && DNFW_SELAS=/work/tools/sel/selas $EMU_PY scripts/emu_linktest.py /work/builds/wip/drive-NAME.syx'

REAL, executed: the page's core (tools/web/linktest.html, node); the build's ColdFire code from the SysEx handler (smp_rx),
the page sender among it, and the sample link's sender (smp_tdm); the build's SHARC code from wr_smp to the voices, which
starts stock's link-port driver; the driver's DMA-done routine and our callback.
MODELLED: USB; the TDM link and the SPI reply (as emu_lp0_rx and the ready-line test did); the wires (Fault), the port and
its DMA as the driver's register writes define them; the interrupt's dispatch; one block a SysEx message.
NOT SHOWN: that the wires exist, speed, timing, whether the gap is long enough, audio while it runs.
"""
from __future__ import annotations

import functools
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
DK = pathlib.Path(os.environ.get("LP0_DIGIKIT", "/work/digikit"))
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts"), str(DK / "tools"), str(DK)]
import sharc_harness as h  # noqa: E402
import sharcldr  # noqa: E402
import lp0_rx as rx  # noqa: E402
from dnfw.sampler import linktest as T  # noqa: E402
from dnfw.sampler import machines as SM  # noqa: E402
from dnfw.waverider import cpage, dsp  # noqa: E402
from dnfw.waverider import coldfire as CF  # noqa: E402

STOP, STACK, MSG = 0x4C000000, 0x4E000000, 0x4D000000
SYSEX_SEND, REPLY = 0x401233F2, 0x80005E40
LP, DMA, SEC_SOURCE = T.LP0, T.LP0_DMA, 0x31089800
ISR_DONE, I6 = 0x1CAE6B, 0x16
FER, FER_STOCK = T.PORTB, 0x7FD0
MMRS = ([LP + 4 * k for k in range(8)] + [DMA + 4 * k for k in range(16)] + [FER, FER + 0x18]
        + [SEC_SOURCE + 8 * n + k for n in (81, 82, 168) for k in (0, 4)])


def sections(build: pathlib.Path) -> tuple[bytes, bytes]:
    with tempfile.TemporaryDirectory() as t:
        subprocess.run([sys.executable, "-m", "dnfw.cli.main", "extract", str(build), "-o", t], check=True,
                       capture_output=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
        f = {int(re.search(r"section_(\d+)", p.name)[1]): p for p in pathlib.Path(t).rglob("section_*.bin")}
        return f[3].read_bytes(), f[7].read_bytes()


class Fault:
    """what is wrong with the made-up wires: STUCK {data line: level}, SWAP two data lines, CLOCK False, READY a fixed
    level, LOSE: the clock edge (counted from the first) that does not arrive, FLIP: the word with one bit wrong"""
    def __init__(self, stuck=None, swap=None, clock=True, ready=None, lose=None, flip=None):
        self.stuck, self.swap, self.clock, self.ready, self.lose, self.flip = stuck or {}, swap, clock, ready, lose, flip

    def byte(self, v):
        for line, level in self.stuck.items():
            v = v & ~(1 << line) | level << line
        if self.swap:
            a, b = self.swap
            x = (v >> a ^ v >> b) & 1
            v ^= x << a | x << b
        return v


class Dsp:
    def __init__(self, blob: bytes, fault: Fault):
        self.fault = fault
        self.memory = sharcldr.LoadedMemory.from_stream(blob)
        self.runner = h._make_runner(self.memory, "dn2-linktest", dsp.SMP_SW, {"I6": 0x300000, "I7": 0x2FFF00})
        self.end = dsp.SMP_SW + self._front_end() // 2
        self.filled, self.steps, self.start_steps, self.isr_steps = set(), 0, 0, 0
        for a in [*MMRS, *range(rx.WORK, rx.WORK + rx.WORK_BYTES, 4), *range(rx.BLOCK, rx.BLOCK + 0x80, 4)]:
            self.poke(a, 0)
        self.poke(FER, FER_STOCK)
        self.edges, self.part, self.words, self.word_n, self.missed = 0, [], [], 0, 0

    @staticmethod
    def _front_end() -> int:
        """the offset where the block's front (recorder .. tdm_tx) ends: the store of the voice counter"""
        obj = json.loads((ROOT / "csrc/waverider/sharc/smp.json").read_text())
        text = [ln.split("//")[0].strip() for ln in (ROOT / "csrc/waverider/sharc/smp.asm").read_text().splitlines()]
        ins = [ln for ln in text if ln and not ln.startswith(".") and not ln.endswith(":")]
        assert len(ins) == len(obj["instruction_offsets"]), (len(ins), len(obj["instruction_offsets"]))
        from dnfw.perc import program as PP
        from dnfw.perc.dsl import imm
        want = f"DM({imm(PP.MNM_SCRATCH + PP.SMP_I)}) = R0;"
        return obj["instruction_offsets"][ins.index(want)]

    def poke(self, a, v): h._poke(self.runner.state, a, v & 0xFFFFFFFF)
    def word(self, a): return h._dm_word(self.runner.state, a)

    def armed(self) -> bool:
        ctl, cfg = self.word(LP), self.word(DMA + 8)
        return bool(ctl & 1) and not ctl & 8 and cfg & 3 == 3

    def ready(self) -> int:
        return self.fault.ready if self.fault.ready is not None else int(self.armed())

    def clock_fell(self, byte: int) -> None:
        self.edges += 1
        if not self.fault.clock or self.edges == self.fault.lose:
            return
        if not self.armed():
            self.missed += 1
            return
        self.part.append(self.fault.byte(byte))
        if len(self.part) < 4:
            return
        w, self.part = int.from_bytes(bytes(self.part), "little"), []
        self.word_n += 1
        self.words.append(w ^ (1 << 13 if self.word_n == self.fault.flip else 0))
        n = self.word(DMA + 12)
        assert n == rx.WORDS
        if len(self.words) == n:
            at, step = self.word(DMA + 4), self.word(DMA + 16)
            for k, v in enumerate(self.words):
                self.poke(at + k * step, v)
            self.words = []
            self.poke(DMA + 0x30, 1)
            self.interrupt()
            self.poke(DMA + 0x30, 0)

    def interrupt(self) -> None:
        """the driver's DMA-done routine, with our callback (an indirect jump: emu_lp0_rx.Sharc.call)"""
        new = self.runner.fresh_call(ISR_DONE, regs={"R4": 81, "R8": self.word(T.WORDS["HANDLE"])}, diagnose_unknown=True)
        new.breakpoints, n = frozenset({DONE}), 0
        while True:
            r = new.run(max_steps=200_000)
            n += r.instructions
            if r.halt.reason != "breakpoint":
                break
            new.state.call_stack.append(h._dm_word(new.state, new.state.uregs[I6].value - 4) + 1)
            new.breakpoints = frozenset()
        if r.halt.reason != "return without followed call":
            raise RuntimeError(f"the interrupt routine: {r.halt}")
        self.runner, self.isr_steps = new, max(self.isr_steps, n)

    def block(self) -> None:
        for _ in range(4000):
            new = self.runner.fresh_call(dsp.SMP_SW, regs={}, diagnose_unknown=True)
            new.breakpoints = frozenset({self.end})
            r = new.run(max_steps=400_000)
            if r.halt.reason == "breakpoint":
                break
            m = re.search(r"unknown (?:memory|DM|normal|value)?.*?(0x[0-9a-f]{5,8})", str(r.halt)) or re.search(r"(0x2[0-9a-f]{5,7}|0x[89][0-9a-f]{7})", str(r.halt))
            if not m or int(m[1], 16) in self.filled:
                raise RuntimeError(f"the block's front stopped: {r.halt}")
            self.filled.add(int(m[1], 16))
            self.poke(int(m[1], 16) & ~3, 0)                             # memory the engine's own start would have set
        self.runner, self.steps = new, r.instructions
        self.start_steps = max(self.start_steps, r.instructions)

    def reply(self) -> bytes:
        w = [self.word(SM.REPLY_PAGES[0] + SM.REPLY_TAIL + 4 * k) for k in range(8)]
        return b"".join(struct.pack(">HH", x & 0xFFFF, x >> 16) for x in w)


@functools.lru_cache(1)
def compiled() -> tuple[bytes, dict]:
    """the C chunk and its symbols, composed as scripts/gen_waverider_code.py does"""
    import gen_waverider_code as G  # noqa: PLC0415
    kept = []

    def keep(*a, **k):
        kept.append(cpage.compile_page(*a, **k))
        return kept[-1]
    CF.compose(G.load(G.read_image(G.STOCK)).container.find(3).unpack(), G.assemble, keep)
    return bytes(kept[-1][0]), kept[-1][1]


class Cf:
    def __init__(self, main: bytes, sh: Dsp, dir_=0xFF80, enb=0xFF81, hi=0x100000, lstate=4):
        import unicorn as U
        from unicorn import m68k_const as K
        self.K, self.sh, self.clock, self.ticks = K, sh, 0, 0
        uc = self.uc = U.Uc(U.UC_ARCH_M68K, U.UC_MODE_BIG_ENDIAN)
        uc.ctl_set_cpu_model(K.UC_CPU_M68K_CFV4E)
        uc.mem_map(0, 0x10000)
        uc.mem_map(0x40000000, 0x10000000)
        uc.mem_map(0x80000000, 0x10000)
        uc.mem_map(0x8C000000, 0x1000)
        uc.mem_map(0xFC070000, 0x1000)
        uc.mem_write(0x40000400, main)
        want = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())["c_chunk"]
        image, self.syms = compiled()
        assert bytes(image) == bytes.fromhex(want["code"]), "the C compiled here is not the build's"
        uc.mem_write(want["load"], bytes(image))
        uc.mem_write(SYSEX_SEND, b"\x4e\x75")
        uc.mem_write(0x8C000000, struct.pack(">HHH", dir_, 0, enb))
        self.sent, self.port_writes = [], []
        uc.mem_write(self.syms["smp_hi"], struct.pack(">I", hi))
        uc.mem_write(self.syms["smp_lstate"], struct.pack(">I", lstate))
        uc.hook_add(U.UC_HOOK_CODE, self._send, begin=SYSEX_SEND, end=SYSEX_SEND)
        uc.hook_add(U.UC_HOOK_MEM_READ, self._read, begin=0x8C000002, end=0x8C000003)
        uc.hook_add(U.UC_HOOK_MEM_WRITE, self._write, begin=0x8C000000, end=0x8C000FFF)
        uc.hook_add(U.UC_HOOK_MEM_READ, self._time, begin=0xFC07000C, end=0xFC07000F)

    def _send(self, uc, a, s, d):
        sp = uc.reg_read(self.K.UC_M68K_REG_A7)
        b, n = struct.unpack(">2I", bytes(uc.mem_read(sp + 4, 8)))
        self.sent.append(bytes(uc.mem_read(b, n)))

    def _time(self, uc, t, a, s, v, d):
        self.ticks += 400                                                # a made-up clock: 3 us a look
        uc.mem_write(0xFC07000C, struct.pack(">I", self.ticks & 0xFFFFFFFF))

    def _read(self, uc, t, a, s, v, d):
        uc.mem_write(0x8C000002, struct.pack(">H", self.sh.ready()))

    def _write(self, uc, t, a, s, v, d):
        self.port_writes.append(a)
        assert (a, s) == (0x8C000002, 2) and not v & 0x7F, f"write of {v:#x} ({s}) to {a:#x}"
        c = v >> 7 & 1
        if self.clock and not c:
            self.sh.clock_fell(v >> 8 & 0xFF)
        self.clock = c

    def call(self, name: str, *args) -> None:
        self.uc.mem_write(STACK, struct.pack(f">{len(args) + 1}I", STOP, *args))
        self.uc.reg_write(self.K.UC_M68K_REG_A7, STACK)
        self.uc.emu_start(self.syms[name], STOP, count=60_000_000)
        assert self.uc.reg_read(self.K.UC_M68K_REG_PC) == STOP, f"{name} did not return"

    def sysex(self, msg: bytes) -> bytes:
        self.uc.mem_write(MSG, msg)
        self.sent.clear()
        self.call("smp_rx", MSG, len(msg), 2)
        return self.sent[-1] if self.sent else b""

    def packet(self) -> list[int] | None:
        """what the sample link's sender puts in the transmit half this period: a command's six words, or None"""
        import ctypes
        at = TX_AT
        self.uc.mem_write(at, bytes(0x800))
        self.call("smp_tdm", 0)
        raw = struct.unpack(">512I", bytes(self.uc.mem_read(at, 0x800)))
        unit = [raw[16 * (i >> 3) + 8 + (i & 7)] for i in range(256)]
        if unit[0] != SM.TDM_TAG << 16 | SM.RX_MAGIC:
            return None
        u = [x & 0xFFFF for x in unit]
        if u[255] != (SM.LINK_SEED + sum(u[:255])) & 0xFFFF or u[2] | u[3] << 16 != SM.CMD_OFFSET // 4:
            return None
        return [u[4 + 2 * j] | u[5 + 2 * j] << 16 for j in range(6)]


NODE = r"""
const lines = []; let wake; let buf = "";
process.stdin.on("data", d => { buf += d; let k; while ((k = buf.indexOf("\n")) >= 0) { lines.push(buf.slice(0, k)); buf = buf.slice(k + 1); if (wake) { const w = wake; wake = null; w(); } } });
const line = async () => { while (!lines.length) await new Promise(r => wake = r); return lines.shift(); };
let seed = 7, seq = 0; const rnd = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
(async () => {
  const call = async (cmd, payload) => {
    console.log("TX " + Buffer.from(LT.request(++seq, cmd, payload)).toString("hex"));
    const r = LT.parse(Buffer.from(await line(), "hex")); if (!r || r.seq !== seq) throw new Error("no answer from the instrument"); return r; };
  const r = await LT.run(call, t => console.log("LOG " + t.replace(/\n/g, "\nLOG ")), { rnd, bursts: BURSTS, pause: async () => {} });
  console.log("END " + JSON.stringify(r)); process.exit(0);
})();
"""


def scenario(main: bytes, blob: bytes, fault=None, quiet=True, bursts=2, pair=None, **cf_args):
    sh = pair[1] if pair else Dsp(blob, fault or Fault())
    cf = pair[0] if pair else Cf(main, sh, **cf_args)
    pool = dsp.SMP_POOL_DDR + SM.CMD_OFFSET
    for k in range(6):
        sh.poke(pool + 4 * k, 0)
    html = (ROOT / "tools/web/linktest.html").read_text(encoding="utf-8")
    core = re.search(r'<script id="core">(.*?)</script>', html, re.S)[1]
    node = subprocess.Popen(["node", "-e", f"const BURSTS = {bursts};" + core + NODE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    log = []
    for ln in node.stdout:
        if ln.startswith("TX "):
            msg = bytes.fromhex(ln[3:])
            words = cf.packet()
            if words:
                for k, w in enumerate(words):
                    sh.poke(pool + 4 * k, w)
            sh.block()
            cf.uc.mem_write(REPLY, sh.reply())
            node.stdin.write(cf.sysex(msg).hex() + "\n")
            node.stdin.flush()
        elif ln.startswith("LOG "):
            log.append(ln[4:].rstrip())
            if not quiet:
                print("    " + log[-1])
        elif ln.startswith("END "):
            return json.loads(ln[4:]), cf, sh, log
    raise RuntimeError("the page's core stopped early")


def main_() -> int:
    build = pathlib.Path(sys.argv[1])
    sec3, sec7 = sections(build)
    global DONE
    code, names = rx.assemble()
    DONE = names["lp0_done"]
    assert code == dsp.objects()["lp0"], "lp0.asm in the build is not lp0_rx.asm as it stands"
    fails = []

    def check(what, ok, more=""):
        print(("ok    " if ok else "FAIL  ") + what + (f"  ({more})" if more else ""), flush=True)
        if not ok:
            fails.append(what)
    r, cf, sh, log = scenario(sec3, sec7, quiet=False)
    check("good wires: the whole test passes", r["verdict"] == "THE FAST LINK WORKS", r["detail"])
    check("  and the pages came over the modelled wires", sh.edges == 17 * 4 * rx.WORDS and not sh.missed, f"{sh.edges} bytes")
    check("  the driver was started once, from our block code", sh.word(T.WORDS["STARTED"]) == 1 and sh.word(T.WORDS["ERROR"]) == 0,
          f"longest block front {sh.start_steps} instructions, a page's interrupt {sh.isr_steps}")
    check("  the clock is left low", cf.clock == 0)
    check("  nothing outside the test's pages", sh.runner.state is not None and all(
        not _known(sh, dsp.SMP_POOL_DDR + T.FIRST_PAGE * 4096 + a) for a in (-4, 17 * 4096)))
    r, cf, sh, log = scenario(sec3, sec7, pair=(cf, sh))
    check("a second run without a power cycle passes too", r["verdict"] == "THE FAST LINK WORKS" and sh.word(T.WORDS["PAGES"]) == 34, r["detail"])

    for op, body, what in ((34, struct.pack(">IHHHB", 1, 0, 9, 100, 0), "nine pages at once"), (34, struct.pack(">IHHHB", 1, 250, 8, 100, 0), "pages past the test's area"),
                           (34, struct.pack(">IHHHB", 1, 0, 0, 100, 0), "no pages"), (34, struct.pack(">IHHHB", 1, 0, 1, 5, 0), "too short a gap"),
                           (34, struct.pack(">IHHHB", 1, 0, 1, 100, 9), "a ninth line"), (34, b"\0\0", "a short request"), (32, b"\6", "an unknown operation"),
                           (35, struct.pack(">II", 256 * 1024 - 1, 2), "a check past the area"), (36, struct.pack(">IHHB", 1, 0, 9, 0), "sums of nine pages")):
        n = len(cf.port_writes)
        check(f"the firmware refuses {what}", _status(cf.sysex(_request(op, body))) == 1 and len(cf.port_writes) == n)

    BAD = {
        "data line 3 stuck at 0": (dict(stuck={3: 0}), "a data wire"),
        "data line 6 stuck at 1": (dict(stuck={6: 1}), "a data wire"),
        "data line 5 stuck at 0 (the tag does not use it)": (dict(stuck={5: 0}), "not as it was sent"),
        "data lines 0 and 7 swapped": (dict(swap=(0, 7)), "a data wire"),
        "no clock": (dict(clock=False), "the clock wire"),
        "ready stuck at 0": (dict(ready=0), "ready wire stayed low"),
        "ready stuck at 1": (dict(ready=1), None),
        "one clock edge lost in the first page": (dict(lose=700), "the clock wire"),
    }
    for name, (f, want) in BAD.items():
        r, cf, sh, log = scenario(sec3, sec7, Fault(**f))
        if want is None:
            check(f"{name}: still passes, since the gap alone is enough here", r["verdict"] == "THE FAST LINK WORKS", r["detail"])
        else:
            check(f"{name}: stopped", r["verdict"] == "STOPPED" and want in r["detail"], r["detail"] + " | " + log[-2].strip())
    r, cf, sh, log = scenario(sec3, sec7, Fault(flip=1025 * 5 + 40))
    check("one wrong bit in a later page: found, one page", r["verdict"] == "IT WORKS, WITH ERRORS" and r["detail"].startswith("1 of 16"), r["detail"])
    r, cf, sh, log = scenario(sec3, sec7, Fault(lose=4100 * 5 + 9))
    check("one clock edge lost in a later page: not called working", r["verdict"] != "THE FAST LINK WORKS", r["detail"])

    for name, args, want in (("our end's direction is unexpected", dict(dir_=0xFF81), "not set up"), ("our end is switched off", dict(enb=0xFF80), "not set up"),
                             ("the samples reach the test's pages", dict(hi=T.FIRST_PAGE * 4096 + 1), "reach the test"), ("samples are loading", dict(lstate=2), "still loading")):
        r, cf, sh, log = scenario(sec3, sec7, **args)
        check(f"{name}: stopped, receiver not started, nothing sent", r["verdict"] == "STOPPED" and want in r["detail"]
              and not cf.port_writes and not _known(sh, LP, 1), r["detail"])
        check("  and the firmware itself refuses to send", _status(cf.sysex(_request(34, struct.pack(">IHHHB", 1, 0, 1, 100, 0)))) == 1 and not cf.port_writes)

    # the line drops in the middle of a page: the sender must come back by itself
    sh = Dsp(sec7, Fault()); cf = Cf(sec3, sh)
    sh.ready = lambda: int(sh.edges < 2000)
    t0 = cf.ticks
    rep = _unpack7(cf.sysex(_request(34, struct.pack(">IHHHB", 1, 0, 8, 100, 0)))[6:-1])
    sent, words = struct.unpack(">2H", rep[4:8])
    check("ready drops mid-page: the sender gives up", (sent, words) == (0, 499) and sh.edges == 2000, f"after {(cf.ticks - t0) / 132000:.1f} ms on the made-up clock")
    print(f"\n{len(fails)} failed" if fails else "\nall passed")
    return bool(fails)


def _known(sh, a, want=None):
    try:
        v = sh.word(a)
    except Exception:                                                    # never written, never loaded
        return False
    return bool(v) if want is None else bool(v & want)


def _unpack7(d):
    out, i = bytearray(), 0
    while i < len(d):
        top, i = d[i], i + 1
        for k in range(1, 8):
            if i < len(d):
                out.append(d[i] | (top << k & 0x80))
                i += 1
    return bytes(out)


def _pack7(d):
    out = bytearray()
    for i in range(0, len(d), 7):
        g = d[i:i + 7]
        out.append(sum(1 << (6 - k) for k, b in enumerate(g) if b & 0x80))
        out += bytes(b & 0x7F for b in g)
    return bytes(out)


def _request(cmd, payload): return bytes([0xF0, 0, 0x20, 0x3C, 0x7D, 1]) + _pack7(struct.pack(">HB", 9, cmd) + payload) + b"\xF7"
def _status(rep): return rep[6 + 1 + 3] if rep else None


def _tx_at() -> int:
    m = re.search(r"#define TDM_TX\(h\)\s+\(\(volatile u32 \*\)\((0x[0-9A-Fa-f]+)u?", (ROOT / "csrc/sampler/link.c").read_text(encoding="utf-8"))
    return int(m[1], 16)


TX_AT = _tx_at()
DONE = 0
if __name__ == "__main__":
    sys.exit(main_())

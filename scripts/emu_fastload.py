"""The fast link's loading, end to end (drive lane, ../../notes/DRIVE-LINK.md "Design: loading samples over the fast link").

    ./dev 'cd /work/kittito/drive && DNFW_SELAS=/work/tools/sel/selas $EMU_PY scripts/emu_fastload.py /work/builds/wip/drive-NAME.syx'

REAL, executed: the build's ColdFire code: the power-on (smp_boot: the self-test, the loader, a UI pass every PASS
periods), the TDM sender (smp_tdm), the fast sender, fl9's two tasks' steps; the build's SHARC code from wr_smp to the voices (the
receiver started from it, CMD_VERIFY), stock's link-port driver's DMA-done routine and our callback.
MODELLED: the +Drive (stock's block reader answered from a dict), the TDM link (a packet's words put where its
offset says, as the DSP's TDM receiver does), the SPI reply, the wires, the port and its DMA (as emu_linktest), the
clock. The RAM check is taken as passed.
NOT SHOWN: the wires (seen on Eugene's unit, step 5), speed, timing, the sound while loading; the RTOS (the tasks' steps
are called as if the UI task had blocked); the load order's locks (no kit or pattern here: the gate's boot steps run it).
"""
from __future__ import annotations

import functools
import json
import os
import pathlib
import random
import re
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
DK = pathlib.Path(os.environ.get("LP0_DIGIKIT", "/work/digikit"))
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts"), str(DK / "tools"), str(DK)]
import lp0_rx as rx  # noqa: E402
import sharc_harness as h  # noqa: E402
import sharcldr  # noqa: E402
from dnfw.sampler import fastlink as T  # noqa: E402
from dnfw.sampler import live as SL  # noqa: E402
from dnfw.sampler import machines as SM  # noqa: E402
from dnfw.waverider import coldfire as CF  # noqa: E402
from dnfw.waverider import cpage, dsp  # noqa: E402

STOP, STACK, MSG, RESULT = 0x4C000000, 0x4E000000, 0x4D000000, 0x4C001000
SYSEX_SEND, REPLY = 0x401233F2, 0x80005E40
BLK_READ, BLK_WRITE = 0x4012C59A, 0x4012C780
OS_CREATE, OS_START, OS_SEM_INIT, OS_SEM_GIVE, OS_SLEEP = 0x400012C8, 0x40001314, 0x40001398, 0x4000155C, 0x4013464C
OS_SEM_TAKE = 0x4000141A                                                 # fl9: the page lock's (and the tasks' waits)
OS_CALLS = (OS_CREATE, OS_START, OS_SEM_INIT, OS_SEM_GIVE, OS_SLEEP, OS_SEM_TAKE)
BLK_READY, BLK_SECTORS, STORE = 0x4461B68C, 0x4461B6B0, 0x600000
LP, DMA, SEC_SOURCE = T.LP0, T.LP0_DMA, 0x31089800
ISR_DONE, I6 = 0x1CAE6B, 0x16
FER, FER_STOCK = T.PORTB, 0x7FD0
MMRS = ([LP + 4 * k for k in range(8)] + [DMA + 4 * k for k in range(16)] + [FER, FER + 0x18]
        + [SEC_SOURCE + 8 * n + k for n in (81, 82, 168) for k in (0, 4)])
DONE = 0
PASS = 4                                                                 # periods a UI pass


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
        self.runner = h._make_runner(self.memory, "dn2-fastload", dsp.SMP_SW, {"I6": 0x300000, "I7": 0x2FFF00})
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
    """the ColdFire: the build's C code in a bare unicorn, the +Drive, the RGPIO wires to SH"""
    def __init__(self, main: bytes, sh, disk: dict, dir_=0xFF80, enb=0xFF81):
        import unicorn as U
        from unicorn import m68k_const as K
        self.K, self.sh, self.disk, self.clock, self.ticks = K, sh, disk, 0, 0
        uc = self.uc = U.Uc(U.UC_ARCH_M68K, U.UC_MODE_BIG_ENDIAN)
        uc.ctl_set_cpu_model(K.UC_CPU_M68K_CFV4E)
        for a, n in ((0, 0x10000), (0x40000000, 0x10000000), (0x80000000, 0x10000), (0x8C000000, 0x1000), (0xFC070000, 0x1000)):
            uc.mem_map(a, n)
        uc.mem_write(0x40000400, main)
        want = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())["c_chunk"]
        image, self.syms = compiled()
        assert bytes(image) == bytes.fromhex(want["code"]), "the C compiled here is not the build's"
        uc.mem_write(want["load"], bytes(image))
        uc.mem_write(SYSEX_SEND, b"\x4e\x75")
        uc.mem_write(0x8C000000, struct.pack(">HHH", dir_, 0, enb))
        self.sent, self.writes = [], 0
        uc.hook_add(U.UC_HOOK_CODE, self._send, begin=SYSEX_SEND, end=SYSEX_SEND)
        for a in (BLK_READ, BLK_WRITE):
            uc.mem_write(a, bytes.fromhex("2039") + struct.pack(">I", RESULT) + b"\x4e\x75")
            uc.hook_add(U.UC_HOOK_CODE, self._blk, begin=a, end=a)
        uc.mem_write(BLK_READY, struct.pack(">I", 1))
        uc.mem_write(BLK_SECTORS, struct.pack(">I", 0x6D0000))   # the image, not the pools' lists (pools.c PL_SB): one pool
        uc.hook_add(U.UC_HOOK_MEM_WRITE, self._port, begin=0x8C000000, end=0x8C000FFF)
        uc.hook_add(U.UC_HOOK_MEM_READ, self._ready, begin=0x8C000002, end=0x8C000003)
        uc.hook_add(U.UC_HOOK_MEM_READ, self._time, begin=0xFC07000C, end=0xFC07000F)
        for name, v in (("smp_booted", 1), ("smp_ram", 1)):              # the RAM check: passed
            self.put(name, v)
        # fl6: no RTOS here. Stock's task create and start, the semaphore's init and give and the microsecond sleep
        # return at once (recorded); Run.period runs the task's step, as if the UI task had blocked each period
        self.os_calls, self.in_task, self.task_reads, self.created = {}, False, 0, []
        for a in OS_CALLS:
            uc.mem_write(a, b"\x4e\x75")
            uc.hook_add(U.UC_HOOK_CODE, self._os, begin=a, end=a)

    def put(self, name, v): self.uc.mem_write(self.syms[name], struct.pack(">I", v & 0xFFFFFFFF))
    def get(self, name): return struct.unpack(">i", bytes(self.uc.mem_read(self.syms[name], 4)))[0]

    def _blk(self, uc, a, size, d):
        s, n, buf = struct.unpack(">3I", bytes(uc.mem_read(uc.reg_read(self.K.UC_M68K_REG_A7) + 4, 12)))
        if a == BLK_READ and self.in_task:
            self.task_reads += 1                                        # fl7: read by the task
        if a == BLK_READ:
            uc.mem_write(buf, b"".join(self.disk.get(s + k, bytes(512)) for k in range(n // 512)))
        else:
            self.writes += 1
            data = bytes(uc.mem_read(buf, n))
            for k in range(n // 512):
                self.disk[s + k] = data[512 * k:512 * k + 512]
        uc.mem_write(RESULT, bytes(4))

    def _os(self, uc, a, s, d):
        self.os_calls[a] = self.os_calls.get(a, 0) + 1
        if a == OS_CREATE:                                              # fl9: (tcb, entry, priority, stack, bytes)
            self.created.append(struct.unpack(">5I", bytes(uc.mem_read(uc.reg_read(self.K.UC_M68K_REG_A7) + 4, 20)))[2:])

    def _send(self, uc, a, s, d):
        b, n = struct.unpack(">2I", bytes(uc.mem_read(uc.reg_read(self.K.UC_M68K_REG_A7) + 4, 8)))
        self.sent.append(bytes(uc.mem_read(b, n)))

    def _time(self, uc, t, a, s, v, d):
        self.ticks += 2000                                              # (fast: a turn's spin ends by its budget here)
        uc.mem_write(0xFC07000C, struct.pack(">I", self.ticks & 0xFFFFFFFF))

    def _ready(self, uc, t, a, s, v, d):
        uc.mem_write(0x8C000002, struct.pack(">H", self.sh.ready()))

    def _port(self, uc, t, a, s, v, d):
        assert (a, s) == (0x8C000002, 2) and not v & 0x7F, f"write of {v:#x} ({s}) to {a:#x}"
        c = v >> 7 & 1
        if self.clock and not c:
            self.sh.clock_fell(v >> 8 & 0xFF)
        self.clock = c

    def call(self, name: str, *args) -> int:
        self.uc.mem_write(STACK, struct.pack(f">{len(args) + 1}I", STOP, *args))
        self.uc.reg_write(self.K.UC_M68K_REG_A7, STACK)
        self.uc.emu_start(self.syms[name], STOP, count=200_000_000)
        assert self.uc.reg_read(self.K.UC_M68K_REG_PC) == STOP, f"{name} did not return"
        return self.uc.reg_read(self.K.UC_M68K_REG_D0)

    def sysex(self, msg: bytes) -> bytes:
        self.uc.mem_write(MSG, msg)
        self.sent.clear()
        self.call("smp_rx", MSG, len(msg), 2)
        return self.sent[-1] if self.sent else b""

    def tdm(self, h_) -> tuple[int, list[int]] | None:
        """this period's TDM packet: (its word offset, its words), as the DSP's receiver takes them"""
        at = TX_AT + (h_ << 11)
        self.uc.mem_write(at, bytes(0x800))
        self.call("smp_tdm", h_)
        raw = struct.unpack(">512I", bytes(self.uc.mem_read(at, 0x800)))
        u = [raw[16 * (i >> 3) + 8 + (i & 7)] for i in range(256)]
        if u[0] != SM.TDM_TAG << 16 | SM.RX_MAGIC:
            return None
        u = [x & 0xFFFF for x in u]
        if u[255] != (SM.LINK_SEED + sum(u[:255])) & 0xFFFF:
            return None
        return u[2] | u[3] << 16, [u[4 + 2 * j] | u[5 + 2 * j] << 16 for j in range(u[252])]


def adler(b):                                                           # link.c's checksum (no modulus)
    a, s = 1, 0
    for x in b:
        a = (a + x) & 0xFFFFFFFF
        s = (s + a) & 0xFFFFFFFF
    return (s << 16 ^ a) & 0xFFFFFFFF


def disk_with(img: bytes) -> dict:
    img = bytes(img) + bytes((-len(img)) % 512)
    hdr = img[:SM.DATA_OFFSET]
    magic, nb, ck = 0x444E3251, len(img), adler(hdr)
    d = {STORE: struct.pack(">5I", magic, 2, nb, ck, (~magic ^ nb ^ ck) & 0xFFFFFFFF).ljust(512, b"\0")}
    for k in range(len(img) // 512):
        d[STORE + 1 + k] = img[512 * k:512 * k + 512]
    return d


class Run:
    def __init__(self, sec3, sec7, img, fault=None, **cf_args):
        self.sh = Dsp(sec7, fault or Fault())
        self.cf = Cf(sec3, self.sh, disk_with(img), **cf_args)
        self.img, self.n, self.tdm_words, self.verifies = img, 0, 0, 0
        self.vseqs, self.vat = set(), []
        # fl5: the loader's sums asks (CMD_LINK SUMS, fast link on) as the DSP sees them: "drop" (an old sequence: never
        # answered), "overtake" (that, and a later command at once), "look" (answered with another report: wrong)
        self.mangle, self.left, self.mangled, self.asks, self.last_seq, self.seen = None, 0, set(), [], 0, set()
        self.task = True                                                # fl6: False: the task never runs
        for k in range(6):
            self.sh.poke(dsp.SMP_POOL_DDR + SM.CMD_OFFSET + 4 * k, 0)

    def period(self):
        sh, cf = self.sh, self.cf
        p = cf.tdm(self.n & 1)
        if p:
            off, words = p
            if off == SM.CMD_OFFSET // 4 and len(words) >= 3:
                words, s = list(words), words[0]
                if words[1] == SM.CMD_LINK and words[2] == T.SUMS and cf.get("smp_fl_state") == 4:
                    if s not in self.seen:                      # (not the self-test's, still repeated after it)
                        self.asks.append((s, self.n))
                        if self.mangle and self.left > 0:
                            self.left -= 1
                            self.mangled.add(s)
                            if self.mangle == "overtake":
                                cf.call("smp_command", SM.CMD_LINK, T.LOOK, 0, 0, 0)
                if s in self.mangled:
                    if self.mangle == "look":
                        words[2] = T.LOOK
                    else:
                        words[0] = self.last_seq
                else:
                    self.last_seq = s
                self.seen.add(s)
            if off != SM.CMD_OFFSET // 4:
                self.tdm_words += len(words)
            elif len(words) >= 3 and words[1] == SM.CMD_VERIFY and words[0] not in self.vseqs:
                self.vseqs.add(words[0])                                # (a command goes again each period until done)
                self.verifies += 1
                self.vat.append(4 * words[2])
            for k, w in enumerate(words):
                sh.poke(dsp.SMP_POOL_DDR + 4 * (off + k), w)
        sh.block()
        cf.uc.mem_write(REPLY, sh.reply())
        if self.n % PASS == 0:
            cf.call("smp_boot")
            if self.task and cf.os_calls.get(OS_START):                 # fl9: the tasks, once started, run
                cf.put("smp_fl_tasks", 3)                               # while the UI task waits
                cf.in_task = True
                cf.call("smp_fl_p_step")
                cf.call("smp_fl_v_step")
                cf.in_task = False
        self.n += 1

    def until_loaded(self, most=6000):
        start = self.n
        while self.n - start < most:
            self.period()
            if self.n - start > 8 and self.cf.get("smp_lstate") == 4:
                return self.n - start
        return None

    def wrong(self) -> list[int]:
        """the image's frame words (past the directory page) the DSP does not hold"""
        return [a for a in range(SM.DATA_OFFSET, len(self.img) & ~3, 4)
                if self.sh.word(dsp.SMP_POOL_DDR + a) != struct.unpack_from("<I", self.img, a)[0]]


def image() -> bytes:
    rnd = random.Random(5)
    long_ = [rnd.uniform(-0.9, 0.9) for _ in range(70_000)]             # 140,000 bytes: 3 chunks, the last short
    short = [0.3 * ((k % 50) / 25 - 1) for k in range(700)]
    return SL.pool_bytes([long_, short], dsp.SMP_POOL_DDR, [48000, 48000], [SM.FMT_I16, SM.FMT_I16], ["LONG", "TRI"])


def main_() -> int:
    global DONE
    sec3, sec7 = sections(pathlib.Path(sys.argv[1]))
    code, names = rx.assemble()
    DONE = names["lp0_done"]
    assert code == dsp.objects()["lp0"], "lp0.asm in the build is not lp0_rx.asm as it stands"
    img = image()
    frames = (len(img) - SM.DATA_OFFSET + 0xFFFF) // 0x10000
    pieces = (len(img) - SM.DATA_OFFSET + 0x7FFF) // 0x8000
    fails = []

    def check(what, ok, more=""):
        print(("ok    " if ok else "FAIL  ") + what + (f"  ({more})" if more else ""), flush=True)
        if not ok:
            fails.append(what)

    def state(r):
        return f"fast link {r.cf.get('smp_fl_state')} (why {r.cf.get('smp_fl_why')}), {r.cf.get('smp_fl_chunks')} chunks fast, " \
               f"{r.cf.get('smp_fl_fallbacks')} fallbacks, {r.tdm_words} words over TDM, {r.verifies} VERIFYs, retries {r.cf.get('smp_retries')}"

    def scenario(name, fault=None, want_state=4, want_why=0, fast_min=0, sums=None, task=True, **args):
        r = Run(sec3, sec7, img, fault, **args)
        r.task = task
        if sums is not None:                                            # the receiver's sums wrong from the start
            r.sh.poke(T.WORDS["SUM_A"], sums)
        n = r.until_loaded()
        w = r.wrong() if n else ["not loaded"]
        check(f"{name}: loads, every word right", n is not None and not w, f"{n} periods; {state(r)}")
        check(f"  fast link {want_state}, why {want_why}", (r.cf.get("smp_fl_state"), r.cf.get("smp_fl_why")) == (want_state, want_why))
        check("  nothing written to the +Drive", not r.cf.writes)
        if fast_min:
            check(f"  at least {fast_min} pieces fast", r.cf.get("smp_fl_chunks") >= fast_min)
        return r

    def frames_verified(r):                                             # VERIFYs of the samples' frames (not the self-test's)
        return [a for a in r.vat if SM.DATA_OFFSET <= a < len(img)]

    r = scenario("fl9: the tasks never run: everything over the TDM link, checked", task=False)
    check("  no piece fast, every frames chunk checked", r.cf.get("smp_fl_chunks") == 0 and len(frames_verified(r)) >= frames, state(r))
    r = scenario("good wires", fast_min=pieces)
    check("fl9: two tasks created: the project's at priority 3, the preview's at 5, 16 KB stacks; both started",
          sorted(c[0] for c in r.cf.created) == [3, 5] and all(c[2] == 0x4000 for c in r.cf.created)
          and r.cf.os_calls.get(OS_START) == 2, f"{r.cf.created}, {r.cf.os_calls}")
    check("fl9: every sample's frames read from the +Drive by the project task, 32 KB at a time, sleeping between pages; "
          "no VERIFY of them (the DT2's)", r.cf.task_reads == r.cf.get("smp_fl_chunks") >= pieces and not frames_verified(r)
          and r.cf.os_calls.get(OS_SLEEP, 0) >= pieces, f"{r.cf.task_reads} reads by the task, {state(r)}, {r.cf.os_calls}")
    sa, sb = r.sh.word(T.WORDS["SUM_A"]), r.sh.word(T.WORDS["SUM_B"])
    check("  the receiver's sums are not zero, and its refused count is", sa != 0 and sb != 0 and r.sh.word(T.WORDS["REFUSED"]) == 0, f"{sa:#x} {sb:#x}")
    check("  the frames did not go over the TDM link", r.tdm_words < 4096, f"{r.tdm_words} words")
    check("  the self-test page is in place, and nothing past it", r.sh.word(dsp.SMP_POOL_DDR + T.TEST_SECTOR * 512 + 4092) != 0)
    good = r

    r = Run(sec3, sec7, img, Fault())                                   # fl9: a project switch while the task loads
    r.task = False                                                      # (the task's step held back: it is mid-sample)
    while r.n < 6000 and not r.cf.call("smp_fl_p_busy"):
        r.period()
        if r.cf.os_calls.get(OS_START):
            r.cf.put("smp_fl_tasks", 3)
    r.task = True
    busy = r.cf.call("smp_fl_p_busy")
    r.cf.call("smp_pl_quiesce")
    idle_then = r.cf.call("smp_pl_idle", 0)
    r.cf.in_task = True
    r.cf.call("smp_fl_p_step")
    r.cf.in_task = False
    stopped = r.cf.call("smp_fl_p_busy") == 0
    for _ in range(400):
        r.period()
    r.cf.call("smp_load")
    n = r.until_loaded()
    check("fl9: a switch while the task loads a sample: it stops at its next piece, the switch waits for it, the next load"
          " is right", busy == 1 and idle_then == 0 and stopped and n is not None and not r.wrong(), f"{busy} {idle_then} {stopped}; {state(r)}")

    pv = Run(sec3, sec7, img, Fault())                                  # fl9: a preview, streamed by its task
    pv.until_loaded()
    rd = pv.cf.syms["smp_lib_read"]
    pv.cf.uc.mem_write(rd, b"\x70\x00\x4e\x75")                       # (moveq #0, d0; rts: the library modelled here)

    def lib_read(uc, a, s_, d):
        k, off, n_, buf = struct.unpack(">4I", bytes(uc.mem_read(uc.reg_read(pv.cf.K.UC_M68K_REG_A7) + 4, 16)))
        uc.mem_write(buf, bytes((7 * (off + i) + k) & 0xFF for i in range(n_)))
        pv.lib_reads.append((off, n_, pv.cf.in_task))
    pv.lib_reads = []
    import unicorn as U
    pv.cf.uc.hook_add(U.UC_HOOK_CODE, lib_read, begin=rd, end=rd)
    at, size = 0x200000, 300 * 1024
    ok0 = pv.cf.call("smp_fl_v_load", 2, at, size, 0, 0, 0x20000)
    first = pv.cf.get("smp_fl_v_done")
    pv.cf.in_task = True
    pv.cf.call("smp_fl_v_step")
    pv.cf.in_task = False
    want = bytes((7 * i + 2) & 0xFF for i in range(size))
    got = b"".join(pv.sh.word(dsp.SMP_POOL_DDR + at + 4 * w).to_bytes(4, "little") for w in range(size // 4))
    check("fl9: a preview: its first 128 KB sent at once (the DT2's), the rest by its task, 32 KB a read; in the DSP as read",
          ok0 == 0 and first == 0x20000 and pv.cf.get("smp_fl_v_done") == size and got == want
          and all(n_ <= 0x8000 for _, n_, _t in pv.lib_reads) and sum(n_ for o, n_, t in pv.lib_reads if not t) == 0x20000,
          f"{ok0} {first:#x} {pv.cf.get('smp_fl_v_done'):#x}, {len(pv.lib_reads)} reads, same {got == want}")
    pv.lib_reads.clear()
    ok1 = pv.cf.call("smp_fl_v_load", 3, at, 0x10000, 1, 0x1F000, 0x8000)
    pv.cf.in_task = True
    pv.cf.call("smp_fl_v_step")
    pv.cf.in_task = False
    def st(i):
        src = bytes((7 * j + 3) & 0xFF for j in range(4 * i, 4 * i + 4)) if 4 * i + 4 <= 0x1F000 else bytes(4)
        l, r_ = struct.unpack("<hh", src)
        return ((l + r_) >> 1) & 0xFFFF
    got = [pv.sh.word(dsp.SMP_POOL_DDR + at + 4 * w) for w in range(0x10000 // 4)]
    want = [st(2 * w) | st(2 * w + 1) << 16 for w in range(0x10000 // 4)]
    check("  a stereo one: read at twice, summed to mono, zeros past the file's end", ok1 == 0 and got == want,
          f"{sum(a != b for a, b in zip(got, want))} words differ")
    ok2 = pv.cf.call("smp_fl_v_load", 2, at, size, 0, 0, 0x20000)
    pv.cf.call("smp_fl_v_stop")
    busy = pv.cf.call("smp_fl_v_busy")
    pv.cf.call("smp_fl_v_step")
    check("  stopped (a newer preview, or the key let go): it ends at its next piece", ok2 == 0 and busy == 1
          and pv.cf.get("smp_fl_v_done") == 0x20000 and pv.cf.call("smp_fl_v_busy") == 0 and pv.cf.call("smp_fl_v_ready") == 1)

    tdm = scenario("pins not as expected", want_state=-1, want_why=1, dir_=0xFF81)
    check("  over TDM, every frames chunk checked; fast, none", len(frames_verified(tdm)) >= frames and not frames_verified(good),
          f"{len(frames_verified(tdm))} {len(frames_verified(good))}")
    scenario("the receiver's sums wrong (the self-test's second check)", want_state=-1, want_why=10, sums=0x1234)

    scenario("data line 2 stuck at 1", Fault(stuck={2: 1}), want_state=-1, want_why=6)
    scenario("no clock (the test page never arrives: its check finds old memory)", Fault(clock=False), want_state=-1, want_why=6)
    scenario("ready stuck at 0", Fault(ready=0), want_state=-1, want_why=4)
    r = Run(sec3, sec7, img, Fault(flip=1025 * 2 + 300))
    n = r.until_loaded()
    w = r.wrong() if n is not None else None
    check("fl7: one bit wrong in the second piece: not caught (as the DT2's loader), one word wrong, the link stays on",
          n is not None and w is not None and len(w) == 1 and r.cf.get("smp_fl_state") == 4, f"{w and w[:3]}; {state(r)}")
    r = Run(sec3, sec7, img, Fault())
    r.sh.ready = lambda: int(r.sh.edges < 4 * 1025 * 4 + 6000)        # the line drops in the second chunk
    n = r.until_loaded()
    check("ready drops in a piece: the sender gives up, the rest of that sample and every other right over TDM", n is not None and not r.wrong()
          and (r.cf.get("smp_fl_state"), r.cf.get("smp_fl_why")) == (-1, 5), state(r))
    print(f"\n{len(fails)} failed" if fails else "\nall passed")
    return bool(fails)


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

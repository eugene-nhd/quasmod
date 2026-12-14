"""TEST BUILD ONLY (drive lane): the whole ready-line test, emulated, against a build's own bytes.

    ./dev 'cd /work/kittito/drive && $EMU_PY scripts/emu_linetest.py /work/builds/wip/drive-NAME.syx'

REAL, executed: the page's core (tools/web/linetest.html, node); the build's ColdFire code from the SysEx handler
(smp_rx) and the sample link's sender (smp_tdm); the build's SHARC code from wr_smp to the voices.
MODELLED: USB; the TDM link (the packet smp_tdm made, its command words put where the DSP's receiver puts them) and
the SPI reply; the pins and the port registers (Pins); one block a READ. The wire is WIRES below. Nothing here
says whether the real one exists.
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
from dnfw.sampler import linetest as T  # noqa: E402
from dnfw.sampler import machines as SM  # noqa: E402
from dnfw.waverider import cpage, dsp  # noqa: E402
from dnfw.waverider import coldfire as CF  # noqa: E402

STOP, STACK, MSG = 0x4C000000, 0x4E000000, 0x4D000000
SYSEX_SEND, REPLY = 0x401233F2, 0x80005E40
SENTINEL = 0xDEAD0001
PORT = {"FER": 0x00, "DATA": 0x0C, "DIR": 0x18, "INEN": 0x24}


def sections(build: pathlib.Path) -> tuple[bytes, bytes]:
    with tempfile.TemporaryDirectory() as t:
        subprocess.run([sys.executable, "-m", "dnfw.cli.main", "extract", str(build), "-o", t], check=True,
                       capture_output=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
        f = {int(re.search(r"section_(\d+)", p.name)[1]): p for p in pathlib.Path(t).rglob("section_*.bin")}
        return f[3].read_bytes(), f[7].read_bytes()


class Pins:
    """PB4 and LP0 as the registers define them; WIRE(level or None for not driven) -> what the ColdFire sees"""
    def __init__(self, wire, broken=False):
        self.fer, self.data, self.dir, self.inen, self.lp = T.FER_STOCK, 0, 0, 0, 0
        self.wire, self.broken = wire, broken

    def level(self):
        if not self.fer & T.PIN:
            return (self.data >> 4) & 1 if self.dir & T.PIN else None
        return 1 if self.lp & 1 and not self.lp & 8 else None

    def own(self):
        v = self.level()
        return T.PIN if v and self.inen & T.PIN and not self.broken else 0


class Dsp:
    def __init__(self, blob: bytes, pins: Pins):
        self.pins = pins
        self.memory = sharcldr.LoadedMemory.from_stream(blob)
        self.runner = h._make_runner(self.memory, "dn2-linetest", dsp.SMP_SW, {"I6": 0x300000, "I7": 0x2FFF00})
        self.end = dsp.SMP_SW + self._front_end() // 2
        self.filled, self.writes, self.steps = set(), [], 0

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

    def block(self) -> None:
        p = self.pins
        before = {"FER": p.fer, "DATA": p.own(), "DIR": p.dir, "INEN": p.inen}
        for tries in range(4000):
            for name, off in PORT.items():
                self.poke(T.PORTB + off, before[name])
                self.poke(T.PORTB + off + 4, SENTINEL)
                self.poke(T.PORTB + off + 8, SENTINEL)
            self.poke(T.LP0_CTL, p.lp)
            new = self.runner.fresh_call(dsp.SMP_SW, regs={}, diagnose_unknown=True)
            new.breakpoints = frozenset({self.end})
            r = new.run(max_steps=400_000)
            if r.halt.reason == "breakpoint":
                break
            m = re.search(r"unknown (?:memory|DM|normal|value)?.*?(0x[0-9a-f]{5,8})", str(r.halt)) or re.search(r"(0x2[0-9a-f]{5,7}|0x8[0-9a-f]{7})", str(r.halt))
            if not m or int(m[1], 16) in self.filled:
                raise RuntimeError(f"the block's front stopped: {r.halt}")
            a = int(m[1], 16) & ~3
            self.filled.add(int(m[1], 16))
            self.poke(a, 0)                                              # memory the engine's own start would have set
        self.runner, self.steps = new, r.instructions
        for name, off in PORT.items():
            assert self.word(T.PORTB + off) == before[name], f"{name} written whole"
            v = before[name] if name != "DATA" else p.data
            for s, f in ((4, lambda v, w: v | w), (8, lambda v, w: v & ~w)):
                w = self.word(T.PORTB + off + s)
                if w != SENTINEL:
                    assert w == T.PIN, f"{name} + {s}: {w:#x} touches another pin"
                    self.writes.append((name, s, w))
                    v = f(v, w)
            setattr(p, name.lower(), v)
        if self.word(T.LP0_CTL) != p.lp:
            p.lp = self.word(T.LP0_CTL)
            self.writes.append(("LP0", 0, p.lp))
        assert p.lp in (0, 1)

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
    def __init__(self, main: bytes, pins: Pins, dir_=0xFF80, enb=0xFF81):
        import unicorn as U
        from unicorn import m68k_const as K
        self.K, self.pins = K, pins
        uc = self.uc = U.Uc(U.UC_ARCH_M68K, U.UC_MODE_BIG_ENDIAN)
        uc.ctl_set_cpu_model(K.UC_CPU_M68K_CFV4E)
        uc.mem_map(0, 0x10000)
        uc.mem_map(0x40000000, 0x10000000)
        uc.mem_map(0x80000000, 0x10000)
        uc.mem_map(0x8C000000, 0x1000)
        uc.mem_write(0x40000400, main)
        want = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())["c_chunk"]
        image, self.syms = compiled()
        assert bytes(image) == bytes.fromhex(want["code"]), "the C compiled here is not the build's"
        uc.mem_write(want["load"], bytes(image))
        uc.mem_write(SYSEX_SEND, b"\x4e\x75")
        uc.mem_write(0x8C000000, struct.pack(">HHH", dir_, 0, enb))
        self.sent, self.port_writes, self.wire_n = [], [], 0
        uc.hook_add(U.UC_HOOK_CODE, self._send, begin=SYSEX_SEND, end=SYSEX_SEND)
        uc.hook_add(U.UC_HOOK_MEM_READ, self._read, begin=0x8C000002, end=0x8C000003)
        uc.hook_add(U.UC_HOOK_MEM_WRITE, lambda u, t, a, s, v, d: self.port_writes.append(a), begin=0x8C000000, end=0x8C000FFF)

    def _send(self, uc, a, s, d):
        sp = uc.reg_read(self.K.UC_M68K_REG_A7)
        b, n = struct.unpack(">2I", bytes(uc.mem_read(sp + 4, 8)))
        self.sent.append(bytes(uc.mem_read(b, n)))

    def _read(self, uc, t, a, s, v, d):
        self.wire_n += 1
        uc.mem_write(0x8C000002, struct.pack(">H", 1 if self.pins.wire(self.pins.level(), self.wire_n) else 0))

    def call(self, name: str, *args) -> None:
        self.uc.mem_write(STACK, struct.pack(f">{len(args) + 1}I", STOP, *args))
        self.uc.reg_write(self.K.UC_M68K_REG_A7, STACK)
        self.uc.emu_start(self.syms[name], STOP, count=3_000_000)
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
  const r = await LT.run(call, t => console.log("LOG " + t.replace(/\n/g, "\nLOG ")), rnd, async () => {});
  console.log("END " + JSON.stringify(r)); process.exit(0);
})();
"""


def scenario(main: bytes, blob: bytes, wire, broken=False, quiet=True, **cf_args):
    pins = Pins(wire, broken)
    cf, sh = Cf(main, pins, **cf_args), Dsp(blob, pins)
    pool = dsp.SMP_POOL_DDR + SM.CMD_OFFSET
    for k in range(6):
        sh.poke(pool + 4 * k, 0)
    html = (ROOT / "tools/web/linetest.html").read_text(encoding="utf-8")
    core = re.search(r'<script id="core">(.*?)</script>', html, re.S)[1]
    node = subprocess.Popen(["node", "-e", core + NODE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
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
            return json.loads(ln[4:]), pins, cf, sh, log
    raise RuntimeError("the page's core stopped early")


def main_() -> int:
    build = pathlib.Path(sys.argv[1])
    sec3, sec7 = sections(build)
    fails = []

    def check(what, ok, more=""):
        print(("ok    " if ok else "FAIL  ") + what + (f"  ({more})" if more else ""), flush=True)
        if not ok:
            fails.append(what)
    noise = lambda lv, n: lv if lv is not None else (n * 2654435761 >> 13) & 1  # noqa: E731
    WIRES = {
        "wired, reads 0 when nothing drives it": (lambda lv, n: lv or 0, {}, "THE WIRE IS THERE"),
        "wired, reads 1 when nothing drives it": (lambda lv, n: 1 if lv is None else lv, {}, "THE WIRE IS THERE"),
        "wired, floats when nothing drives it": (noise, {}, "THE WIRE IS THERE"),
        "no wire, input stuck at 0": (lambda lv, n: 0, {}, "NO WIRE TO THE MAIN CHIP"),
        "no wire, input stuck at 1": (lambda lv, n: 1, {}, "NO WIRE TO THE MAIN CHIP"),
        "no wire, input floats": (lambda lv, n: (n * 2654435761 >> 13) & 1, {}, "NO CONCLUSION"),
        "wired, but the pin is held at 0": (lambda lv, n: 0, {"broken": True}, "NO CONCLUSION"),
        "our end is an output (must not be driven)": (lambda lv, n: 0, {"dir_": 0xFF81}, "STOPPED"),
        "our end is switched off (must not be driven)": (lambda lv, n: 0, {"enb": 0xFF80}, "STOPPED"),
    }
    for k, (name, (wire, args, want)) in enumerate(WIRES.items()):
        r, pins, cf, sh, log = scenario(sec3, sec7, wire, quiet=k > 0, **args)
        check(f"{name}: {want}", r["verdict"] == want, r["detail"])
        check("  pins and link port left as found", (pins.fer, pins.dir, pins.inen, pins.lp) == (T.FER_STOCK, 0, 0, 0)
              and "not restored" not in r["detail"])
        check("  the main chip never writes the port", not cf.port_writes)
        if want == "STOPPED":
            check("  nothing was driven", not sh.writes)
            rep = cf.sysex(_request(32, bytes([T.HIGH])))
            check("  and the firmware itself refuses to", _status(rep) == 1)
        elif k == 0:
            print(f"      the sound chip's front: {sh.steps} instructions a block; {len(sh.filled)} words of engine memory taken as 0")
    rep = cf.sysex(_request(32, bytes([9])))
    check("an unknown operation is refused", _status(rep) == 1)
    print(f"\n{len(fails)} failed" if fails else "\nall passed")
    return bool(fails)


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
if __name__ == "__main__":
    sys.exit(main_())

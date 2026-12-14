"""TEST BUILD ONLY (drive lane): the +Drive reading-speed test, emulated, against a build's own bytes.

    ./dev 'cd /work/kittito/drive && $EMU_PY scripts/emu_readtest.py /work/builds/wip/drive-NAME.syx'

REAL, executed: the page's core (tools/web/readtest.html, node); the build's ColdFire code from the SysEx handler (smp_rx).
MODELLED: USB, stock's block reader (0x4012c59a: a made-up card that takes MADE-UP time), the clock. No speed printed here
means anything; what is checked is that the sums and times are right, that nothing is ever written, and what is refused.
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
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
from dnfw.sampler import machines as SM  # noqa: E402
from dnfw.waverider import coldfire as CF  # noqa: E402
from dnfw.waverider import cpage, dsp  # noqa: E402

STOP, STACK, MSG, RESULT = 0x4C000000, 0x4E000000, 0x4D000000, 0x4C001000
SYSEX_SEND, BLK_READ, BLK_WRITE, BLK_TRIM = 0x401233F2, 0x4012C59A, 0x4012C780, 0x4012C4B2
BLK_READY, BLK_SECTORS, IMAGE = 0x4461B68C, 0x4461B6B0, 0x600001


def sections(build: pathlib.Path) -> bytes:
    with tempfile.TemporaryDirectory() as t:
        subprocess.run([sys.executable, "-m", "dnfw.cli.main", "extract", str(build), "-o", t], check=True,
                       capture_output=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
        f = {int(re.search(r"section_(\d+)", p.name)[1]): p for p in pathlib.Path(t).rglob("section_*.bin")}
        return f[3].read_bytes()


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
    """the main chip and a made-up card: TICKS_A_REQUEST + TICKS_A_SECTOR; FAIL: a sector whose read is refused"""
    PER_REQUEST, PER_SECTOR = 20_000, 3_000

    def __init__(self, main: bytes, slots, blank=False, fail=None, flaky=False, **words):
        import unicorn as U
        from unicorn import m68k_const as K
        self.K, self.fail, self.flaky, self.blank = K, fail, flaky, blank
        uc = self.uc = U.Uc(U.UC_ARCH_M68K, U.UC_MODE_BIG_ENDIAN)
        uc.ctl_set_cpu_model(K.UC_CPU_M68K_CFV4E)
        for a, n in ((0, 0x10000), (0x40000000, 0x10000000), (0x80000000, 0x10000), (0xFC070000, 0x1000)):
            uc.mem_map(a, n)
        uc.mem_write(0x40000400, main)
        want = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())["c_chunk"]
        image, self.syms = compiled()
        assert bytes(image) == bytes.fromhex(want["code"]), "the C compiled here is not the build's"
        uc.mem_write(want["load"], bytes(image))
        uc.mem_write(SYSEX_SEND, b"\x4e\x75")
        self.sent, self.ticks, self.reads, self.writes = [], 0, [], 0
        uc.hook_add(U.UC_HOOK_CODE, self._send, begin=SYSEX_SEND, end=SYSEX_SEND)
        for a, f in ((BLK_READ, self._blk), (BLK_WRITE, self._never), (BLK_TRIM, self._never)):
            uc.mem_write(a, bytes.fromhex("2039") + struct.pack(">I", RESULT) + b"\x4e\x75")
            uc.hook_add(U.UC_HOOK_CODE, f, begin=a, end=a)
        uc.hook_add(U.UC_HOOK_MEM_READ, self._time, begin=0xFC07000C, end=0xFC07000F)
        uc.mem_write(BLK_READY, struct.pack(">I", 1))
        uc.mem_write(BLK_SECTORS, struct.pack(">I", 0x3A00000))
        self.mirror = SM.MIRROR
        d = bytearray(SM.DATA_OFFSET)
        struct.pack_into("<2I", d, 0, SM.POOL_MAGIC, SM.POOL_SLOTS)
        for k, (off, frames) in slots.items():
            struct.pack_into("<4I", d, 8 + 16 * k, dsp.SMP_POOL_DDR + off, frames, 48000, 0)
        uc.mem_write(self.mirror, bytes(d))
        for name, v in {"smp_lstate": 4, "smp_dir_ok": 1, **words}.items():
            uc.mem_write(self.syms[name], struct.pack(">I", v))

    def sector(self, s):
        return bytes(512) if self.blank else random.Random(s).randbytes(512)

    def _args(self): return struct.unpack(">3I", bytes(self.uc.mem_read(self.uc.reg_read(self.K.UC_M68K_REG_A7) + 4, 12)))
    def _never(self, *a): self.writes += 1

    def _blk(self, uc, a, size, d):
        s, n, buf = self._args()
        self.reads.append((s, n, buf))
        if self.fail is not None and s <= self.fail < s + n // 512:
            uc.mem_write(RESULT, struct.pack(">i", -1))
            return
        data = bytearray(b"".join(self.sector(s + k) for k in range(n // 512)))
        if self.flaky and len(self.reads) == 12:
            data[700] ^= 4
        uc.mem_write(buf, bytes(data))
        uc.mem_write(RESULT, bytes(4))
        self.ticks += self.PER_REQUEST + self.PER_SECTOR * (n // 512)

    def _send(self, uc, a, s, d):
        b, n, _ = self._args()
        self.sent.append(bytes(uc.mem_read(b, n)))

    def _time(self, uc, t, a, s, v, d):
        uc.mem_write(0xFC07000C, struct.pack(">I", self.ticks & 0xFFFFFFFF))

    def sysex(self, msg: bytes) -> bytes:
        self.uc.mem_write(MSG, msg)
        self.sent.clear()
        self.uc.mem_write(STACK, struct.pack(">4I", STOP, MSG, len(msg), 2))
        self.uc.reg_write(self.K.UC_M68K_REG_A7, STACK)
        self.uc.emu_start(self.syms["smp_rx"], STOP, count=60_000_000)
        assert self.uc.reg_read(self.K.UC_M68K_REG_PC) == STOP, "smp_rx did not return"
        return self.sent[-1] if self.sent else b""


NODE = r"""
const lines = []; let wake; let buf = "";
process.stdin.on("data", d => { buf += d; let k; while ((k = buf.indexOf("\n")) >= 0) { lines.push(buf.slice(0, k)); buf = buf.slice(k + 1); if (wake) { const w = wake; wake = null; w(); } } });
const line = async () => { while (!lines.length) await new Promise(r => wake = r); return lines.shift(); };
let seed = 7, seq = 0; const rnd = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
(async () => {
  const call = async (cmd, payload) => {
    console.log("TX " + Buffer.from(LT.request(++seq, cmd, payload)).toString("hex"));
    const r = LT.parse(Buffer.from(await line(), "hex")); if (!r || r.seq !== seq) throw new Error("no answer from the instrument"); return r; };
  const r = await LT.run(call, t => console.log("LOG " + t.replace(/\n/g, "\nLOG ")), { rnd });
  console.log("END " + JSON.stringify(r)); process.exit(0);
})();
"""


def scenario(main: bytes, quiet=True, **args):
    cf = Cf(main, **args)
    html = (ROOT / "tools/web/readtest.html").read_text(encoding="utf-8")
    core = re.search(r'<script id="core">(.*?)</script>', html, re.S)[1]
    node = subprocess.Popen(["node", "-e", core + NODE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    log = []
    for ln in node.stdout:
        if ln.startswith("TX "):
            node.stdin.write(cf.sysex(bytes.fromhex(ln[3:])).hex() + "\n")
            node.stdin.flush()
        elif ln.startswith("LOG "):
            log.append(ln[4:].rstrip())
            if not quiet:
                print("    " + log[-1])
        elif ln.startswith("END "):
            return json.loads(ln[4:]), cf, log
    raise RuntimeError("the page's core stopped early")


SLOTS = {0: (0x1000, 300_000), 3: (0x1000 + 600_064, 200_000), 120: (0x8000000, 120_000)}     # 600,000 + 400,000 + 240,000 bytes


def main_() -> int:
    main = sections(pathlib.Path(sys.argv[1]))
    fails = []

    def check(what, ok, more=""):
        print(("ok    " if ok else "FAIL  ") + what + (f"  ({more})" if more else ""), flush=True)
        if not ok:
            fails.append(what)
    r, cf, log = scenario(main, quiet=False, slots=SLOTS)
    check("real data: measured", r["verdict"] == "MEASURED", r["detail"])
    want = 65536 / ((Cf.PER_REQUEST + 128 * Cf.PER_SECTOR) / 132)
    check("  the speed is the made-up card's", f"{want:.2f} MB/s" in log[1], f"{want:.2f}")
    inside = lambda s, n: any(o <= (s - IMAGE) * 512 and (s - IMAGE) * 512 + n <= o + 2 * f for o, f in SLOTS.values())  # noqa: E731
    check("  every read lies inside a sample", cf.reads and all(inside(s, n) for s, n, _ in cf.reads), f"{len(cf.reads)} reads")
    check("  into the upload's 64 KB stage only", all(cf.mirror + 0x30000 <= b and b + n <= cf.mirror + 0x40000 for _, n, b in cf.reads))
    total = sum(sum(struct.unpack(">16384I", b"".join(cf.sector(IMAGE + a // 512 + k) for k in range(128)))) for a in (0x10000,)) & 0xFFFFFFFF
    rep = _unpack7(cf.sysex(_request(32, struct.pack(">IIB", 0x10000, 4096, 8)))[6:-1]), _unpack7(cf.sysex(_request(32, struct.pack(">IIB", 0x18000, 4096, 8)))[6:-1])
    check("  the sum it reports is the data's", sum(struct.unpack(">I", x[16:20])[0] for x in rep) & 0xFFFFFFFF == total)
    all_cf = [cf]
    for name, args, verdict, text in (("blank blocks", dict(slots=SLOTS, blank=True), "NOT REAL DATA", "blank"),
                                      ("one bit read wrong once", dict(slots=SLOTS, flaky=True), "READS DIFFER", "1 of 16 blocks"),
                                      ("a refused read", dict(slots=SLOTS, fail=IMAGE + 0x40000 // 512 + 5), "STOPPED", "refused a read"),
                                      ("too little to read", dict(slots={0: (0x1000, 50_000)}), "STOPPED", "too little"),
                                      ("samples still loading", dict(slots=SLOTS, smp_lstate=2), "STOPPED", "still loading"),
                                      ("a preview playing", dict(slots=SLOTS, smp_pv_state=3), "STOPPED", "refused to read")):
        r, cf, log = scenario(main, **args)
        all_cf.append(cf)
        check(f"{name}: {verdict}", r["verdict"] == verdict and text in r["detail"], r["detail"])
    cf = Cf(main, SLOTS)
    all_cf.append(cf)
    for what, body in (("an offset off a sector", (100, 512, 1)), ("a size off a sector", (0, 700, 1)), ("no bytes", (0, 0, 1)), ("over 64 KB a request", (0, 0x10200, 1)),
                       ("no requests", (0, 512, 0)), ("nine requests", (0, 512, 9)), ("over 256 KB in all", (0, 0x10000, 5))):
        rep = cf.sysex(_request(32, struct.pack(">IIB", *body)))
        check(f"refused: {what}", _status(rep) == 1 and not cf.reads)
    check("refused: a short request", _status(cf.sysex(_request(32, b"\0\0"))) == 1 and not cf.reads)
    cf = Cf(main, SLOTS, smp_er_lock=1)
    all_cf.append(cf)
    check("refused while ERASE holds the +Drive", _status(cf.sysex(_request(32, struct.pack(">IIB", 0x10000, 512, 1)))) == 1 and not cf.reads)
    cf = Cf(main, SLOTS)                                                 # BEGIN itself writes the image's header: not in all_cf
    check("refused while the computer is sending samples", _status(cf.sysex(_request(8, struct.pack(">I", 0x100000)))) == 0
          and _status(cf.sysex(_request(32, struct.pack(">IIB", 0x10000, 512, 1)))) == 1 and not cf.reads)
    cf = Cf(main, SLOTS)
    all_cf.append(cf)
    rep = _unpack7(cf.sysex(_request(32, struct.pack(">IIB", SM.POOL_BYTES - 512, 512, 2)))[6:-1])
    check("past the image's end: the first read, the second refused", struct.unpack(">2H", rep[4:8]) == (1, 1) and len(cf.reads) == 1)
    check("in all of it, nothing was written or erased", not any(c.writes for c in all_cf))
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


if __name__ == "__main__":
    sys.exit(main_())

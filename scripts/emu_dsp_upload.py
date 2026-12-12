"""Gate step `dsp-upload` (0.648-t16, dnfw.dspupload): MAIN OS's DSP uploader with the 2 MiB program buffer.

    ../digikit/.venv/bin/python scripts/emu_dsp_upload.py BUILD.syx

Boots the build from reset in digikit's ColdFire machine (scripts/emulib/quickboot) and watches the uploader
(0x400cf34c) once: the program buffer it asks for, every byte it pushes over SPI, its return code, each run of the
shim, the buddy heap's free lists before its mallocs and after its frees, and the program block's upper 1 MiB (the
bytes past stock's 1 MiB) before the upload and after the frees. Requires: the uploader returns 0; the bytes pushed
are exactly the 0x03 header and the build's section 7; the program buffer is 0x4484abf0 (the address stock's 1 MiB
request gets: T16's room research); the shim ran once, with that buffer; the free lists after the frees are the ones
before the mallocs (every later allocation gets the address it gets today); and the upper 1 MiB holds after the frees
exactly what it held before the upload.

Prints JSON lines, the checks, then `DSP UPLOAD PASS` or `DSP UPLOAD FAIL`.
"""

import argparse
import hashlib
import json
import os
import pathlib
import struct
import sys

ap = argparse.ArgumentParser()
ap.add_argument("syx")
ap.add_argument("--limit", type=int, default=450_000_000)
a = ap.parse_args()

os.environ.setdefault("DNFW_DIGIKIT", str(pathlib.Path(__file__).resolve().parent.parent.parent / "digikit"))
sys.path.insert(0, os.environ["DNFW_DIGIKIT"])
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from emulib import quickboot                                    # noqa: E402
from unicorn import UC_HOOK_CODE                                # noqa: E402
from unicorn.m68k_const import (UC_M68K_REG_D0, UC_M68K_REG_D1,  # noqa: E402
                                UC_M68K_REG_D2, UC_M68K_REG_D3, UC_M68K_REG_D4,
                                UC_M68K_REG_A7)

from dnfw.firmware.load import load                             # noqa: E402
import gate_sections                                            # noqa: E402

HEAP = 0x4029EB9C
BASE = 0x40000400
MIB = 0x100000

build = load(pathlib.Path(a.syx).read_bytes())
sec3, sec7 = gate_sections.unpack(build)
img = bytes(sec3)
second = struct.unpack(">I", img[0x400CF578 - BASE:0x400CF57C - BASE])[0]
free_target = struct.unpack(">I", img[0x400CF656 - BASE:0x400CF65A - BASE])[0]
print(json.dumps({"syx": a.syx, "sec7_unpacked": len(sec7), "second_request": hex(second),
                  "program_free_calls": hex(free_target)}))


def heap(uc):
    w = struct.unpack(">6I", bytes(uc.mem_read(HEAP, 24)))
    init, arena, _x, heads_at, top, units = w
    if not init:
        return {"init": 0}
    heads = struct.unpack(f">{top + 1}i", bytes(uc.mem_read(heads_at, 4 * (top + 1))))
    h, free = hashlib.sha256(), 0
    for lvl, first in enumerate(heads):
        seq, i, n = [], first, 0
        while i != -1 and n < 5000:
            seq.append(i)
            i, n = struct.unpack(">3i", bytes(uc.mem_read(arena + 16 * i, 12)))[2], n + 1
        h.update(struct.pack(f">i{len(seq)}i", lvl, *seq))
        free += (16 << lvl) * len(seq)
    return {"digest": h.hexdigest()[:16], "free_bytes": free}


def region(uc, lo, n):
    mem = bytes(uc.mem_read(lo, n))
    return {"at": hex(lo), "nonzero": sum(1 for b in mem if b), "sha": hashlib.sha256(mem).hexdigest()[:16]}


st = {"pushed": bytearray(), "shim_runs": [], "buf": None, "rows": [], "upper_before": None}
holder = {}
# the program block's address: the stock run and the 2 MiB run both give 0x4484abf0 (T16 room research); read from d0
# after the second malloc, and its upper 1 MiB measured there and after the frees
UPPER_GUESS = 0x4484ABF0 + MIB


def pre_start(m):
    uc = m.uc

    def at(addr, fn):
        uc.hook_add(UC_HOOK_CODE, lambda uc_, address, size, user: fn(uc_), begin=addr, end=addr)

    def before_mallocs(uc_):
        st["upper_before"] = region(uc_, UPPER_GUESS, MIB)
        row = {"at": "before-first-malloc", "heap": heap(uc_), "upper": st["upper_before"]}
        st["rows"].append(row)
        print(json.dumps(row), flush=True)

    def after_mallocs(uc_):
        st["buf"] = uc_.reg_read(UC_M68K_REG_D0)
        row = {"at": "after-both-mallocs", "stored_buf": hex(uc_.reg_read(UC_M68K_REG_D4)), "program_buf": hex(st["buf"])}
        st["rows"].append(row)
        print(json.dumps(row), flush=True)

    def push(uc_):
        st["pushed"].append(uc_.reg_read(UC_M68K_REG_D1) & 0xFF)

    def before_frees(uc_):
        buf = uc_.reg_read(UC_M68K_REG_D3)
        row = {"at": "before-frees", "rc": uc_.reg_read(UC_M68K_REG_D2), "buf": hex(buf),
               "upper": region(uc_, buf + MIB, MIB)}
        st["rows"].append(row)
        print(json.dumps(row), flush=True)

    def shim(uc_):
        st["shim_runs"].append(hex(struct.unpack(">I", bytes(uc_.mem_read(uc_.reg_read(UC_M68K_REG_A7) + 4, 4)))[0]))

    def after_frees(uc_):
        buf = st["buf"] or 0
        row = {"at": "after-frees", "rc": uc_.reg_read(UC_M68K_REG_D2), "heap": heap(uc_),
               "upper": region(uc_, buf + MIB, MIB) if buf else None}
        st["rows"].append(row)
        print(json.dumps(row), flush=True)
        uc_.emu_stop()

    at(0x400CF574, before_mallocs)
    at(0x400CF584, after_mallocs)
    at(0x400CF620, push)
    at(0x400CF652, before_frees)
    if free_target != 0x401201EE:
        at(free_target, shim)
    at(0x400CF67C, after_frees)


m, stt, stop = quickboot.run(a.syx, img, limit=a.limit, machine_out=holder, pre_start=pre_start)
want = b"\x03" + bytes(sec7)
pushed = bytes(st["pushed"])
first_diff = next((i for i in range(min(len(pushed), len(want))) if pushed[i] != want[i]), None)
before = next((r for r in st["rows"] if r["at"] == "before-first-malloc"), None)
after = next((r for r in st["rows"] if r["at"] == "after-frees"), None)
mall = next((r for r in st["rows"] if r["at"] == "after-both-mallocs"), None)
summary = {"stop": str(stop), "pushed": len(pushed), "want": len(want), "first_diff": first_diff,
           "pushed_sha": hashlib.sha256(pushed).hexdigest()[:16], "shim_runs": st["shim_runs"], "snapshots": len(st["rows"])}
print(json.dumps(summary))
checks = {
    "the uploader ran and returned 0": after is not None and after["rc"] == 0,
    f"every byte pushed over SPI is the 0x03 header and the build's section 7 ({len(pushed):,} of {len(want):,})":
        pushed == want,
    f"the program buffer is 0x4484abf0, the address stock's 1 MiB request gets ({mall and mall['program_buf']})":
        mall is not None and mall["program_buf"] == "0x4484abf0",
    f"the program buffer's free went through the shim once, with that buffer ({st['shim_runs']})":
        st["shim_runs"] == ["0x4484abf0"],
    "the heap's free lists after both frees are the ones before the mallocs":
        before is not None and after is not None and "digest" in before["heap"]
        and before["heap"]["digest"] == after["heap"]["digest"],
    "the program block's upper 1 MiB holds after the frees what it held before the upload":
        before is not None and after is not None and after["upper"] is not None
        and before["upper"]["sha"] == after["upper"]["sha"] and before["upper"]["at"] == after["upper"]["at"],
}
for k, v in checks.items():
    print(f"  {'ok  ' if v else 'FAIL'}  {k}")
ok = all(checks.values())
print(f"DSP UPLOAD {'PASS' if ok else 'FAIL'}")
sys.exit(0 if ok else 1)

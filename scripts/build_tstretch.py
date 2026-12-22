"""Build TSTRETCH's DSP object (ep/stretch): heavylight's keyframe engine and transient detector (csrc/tstretch,
AGPL-3.0) and its glue, compiled with selache's selcc, linked at dnfw.waverider.dsp's TST_* addresses, into
csrc/tstretch/tst.json (committed, as the other objects' .json: the build reads it, no compiler needed there).

    python scripts/build_tstretch.py [--check]

The toolchain is selache (js216, GPL-3.0; used as a tool, never linked in) at SELACHE_BIN, default the dev
container's /work/builds/wip/stretch-run/rust/target/release (selcc, selas, seld). It must be the selas that writes
the stock's encodings of a shift by a negative immediate and of ASHIFT (the older /opt/sel/bin/selas writes ASHIFT's
wrong: notes/STRETCH.md); this checks that first.

The object: the code (tst_entry, bridge.s, first) at TST_SW in L2, then the data (the mailbox tst_mb and the
engines' state; zeros but for the C's initialised words) at TST_DATA_L2. --check: build and compare with the
committed tst.json, write nothing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from dnfw.image import sharc_object  # noqa: E402
from dnfw.waverider import dsp  # noqa: E402

SRC = ROOT / "csrc" / "tstretch"
OUT = SRC / "tst.json"
BIN = pathlib.Path(os.environ.get("SELACHE_BIN", "/work/builds/wip/stretch-run/rust/target/release"))
C_FILES = ("tst.c", "kf.c", "tkeo.c", "wsol.c")   # (wsol.c: MLDY, 2026-12-20)          # (kf_grow_lo.c: the host bench's; the DSP's is kf_grow_lo.s, 2026-12-20)
S_FILES = ("bridge.s", "kf_run.s", "kf_grow_hi.s", "kf_grow_lo.s", "kf_seek.s", "tk_fast.s", "ws_fast.s")
# the stock's encodings (section 7 of DN2 1.11 holds 248 of the first form and 99 of the second)
SHIFT_PROBE = ("R0 = LSHIFT R1 BY -16;", "023e7800f001"), ("R0 = ASHIFT R1 BY -16;", "023e7801f001")


def defines() -> list[str]:
    return [f"-D{k}={v:#x}" for k, v in (("TST_RINGS_DDR", dsp.TST_RINGS_DDR), ("TST_CUTS_DDR", dsp.TST_CUTS_DDR),
                                          ("TST_DET_DDR", dsp.TST_DET_DDR), ("TST_DETEV_DDR", dsp.TST_DETEV_DDR),
                                          ("TST_DETSCR_DDR", dsp.TST_DETSCR_DDR), ("TST_CVAL_DDR", dsp.TST_CVAL_DDR),
                                          ("TST_TCUT_DDR", dsp.TST_TCUT_DDR), ("TST_WS_DDR", dsp.TST_WS_DDR))]



def ldf() -> str:
    code_end = dsp.TST_L2_LOAD + dsp.TST_CODE_SPAN - 1
    data_end = dsp.TST_DATA_L2 + dsp.TST_DATA_SPAN - 1
    det_end = dsp.TST_DETC_L2 + dsp.TST_DETC_SPAN - 1
    return f"""ARCHITECTURE(ADSP-21569)
$OBJECTS = $COMMAND_LINE_OBJECTS;
MEMORY
{{
   mem_tst_code {{ TYPE(BW RAM) START({dsp.TST_L2_LOAD:#010x}) END({code_end:#010x}) WIDTH(8) }}
   mem_tst_data {{ TYPE(BW RAM) START({dsp.TST_DATA_L2:#010x}) END({data_end:#010x}) WIDTH(8) }}
   mem_tst_det {{ TYPE(BW RAM) START({dsp.TST_DETC_L2:#010x}) END({det_end:#010x}) WIDTH(8) }}
}}
PROCESSOR p0
{{
   OUTPUT($COMMAND_LINE_OUTPUT_FILE)
   ENTRY(tst_entry.)
   SECTIONS
   {{
      entry SW {{ INPUT_SECTION_ALIGN(2) INPUT_SECTIONS( $OBJECTS(seg_tstentry) ) }} > mem_tst_code
      code SW {{ INPUT_SECTION_ALIGN(2) INPUT_SECTIONS( $OBJECTS(seg_l1_block0_swco seg_l1_block0_pmco seg_l1_block1_swco seg_l1_block1_pmco seg_pmco seg_swco) ) }} > mem_tst_code
      det SW {{ INPUT_SECTION_ALIGN(2) INPUT_SECTIONS( $OBJECTS(seg_tstdet) ) }} > mem_tst_det
      data BW {{ INPUT_SECTION_ALIGN(4) INPUT_SECTIONS( $OBJECTS(seg_dmda seg_data seg_l2 seg_tstsave seg_l1_bss seg_bss seg_l2_bss) ) }} > mem_tst_data
   }}
}}
"""


def run(args: list, cwd: pathlib.Path) -> str:
    r = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"{' '.join(str(a) for a in args)} failed:\n{r.stdout}{r.stderr}")
    return r.stdout + r.stderr


def probe_selas(work: pathlib.Path) -> None:
    src = work / "probe.s"
    src.write_text(".SECTION/SW seg_swco;\n.GLOBAL f.;\nf.:\n" + "\n".join(f"    {t}" for t, _ in SHIFT_PROBE) + "\n    NOP;\n")
    run([BIN / "selas", "-proc", "ADSP-21569", "-o", work / "probe.doj", src], work)
    got = sharc_object.code((work / "probe.doj").read_bytes(), "seg_swco").hex()
    want = "".join(h for _, h in SHIFT_PROBE)
    if not got.startswith(want):
        raise SystemExit(f"{BIN / 'selas'} encodes the shifts as {got[:24]}, not the stock's {want}: wrong selas")


def elf_sections(data: bytes) -> dict[str, tuple[int, int, bytes]]:
    """-> {name: (type, address, bytes)} from a linked ELF32 (a NOBITS section's bytes: zeros of its size)"""
    shoff, = struct.unpack_from("<I", data, 0x20)
    ent, num, stridx = struct.unpack_from("<HHH", data, 0x2E)
    hs = [struct.unpack_from("<10I", data, shoff + i * ent) for i in range(num)]
    names = hs[stridx][4]
    out = {}
    for h in hs:
        name = data[names + h[0]:].split(b"\0", 1)[0].decode()
        body = bytes(h[5]) if h[1] == 8 else data[h[4]:h[4] + h[5]]
        out[name] = (h[1], h[3], body)
    return out


GENERATORS = ("gen_tk_asm.py", "gen_tst_asm.py", "gen_ws_asm.py")


def regen() -> None:
    """the hand-written .s files from their generators, every build (2026-12-22: ts8 shipped a tk_fast.s older than
    gen_tk_asm.py, its new out word never written: tkeo.c read stack garbage, the unit's audio garbled)"""
    import subprocess
    here = pathlib.Path(__file__).resolve().parent
    for g in GENERATORS:
        subprocess.run([sys.executable, str(here / g)], check=True, stdout=subprocess.DEVNULL)


def build() -> dict:
    regen()
    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp)
        probe_selas(work)
        objs = []
        for c in C_FILES:
            s = work / (pathlib.Path(c).stem + ".s")
            extra = ["-DKF_ASM"] if c in ("kf.c", "tkeo.c", "wsol.c", "tst.c") else []   # (tkeo.c: tk_fast.s, ep/stretch 2026-12-20; tst.c: tst_gain_a, 2026-12-22)
            run([BIN / "selcc", "-proc", "ADSP-21569", "-char-size-8", *extra, *defines(), f"-I{SRC}", "-S", "-o", s,
                 SRC / c], work)
            if c in ("tkeo.c", "wsol.c"):   # (2026-12-20, quasmod 1.0-t7's L2: the detector's code in a room of its own,
                t = s.read_text()             #  dsp.TST_DETC_L2; MLDY's beside it: the main room is full)
                if ".SECTION/SW seg_l1_block0_swco;" not in t:
                    raise SystemExit(f"{s.name}: no code section to move")
                s.write_text(t.replace(".SECTION/SW seg_l1_block0_swco;", ".SECTION/SW seg_tstdet;"))
            if "LCNTR" in s.read_text():   # (2026-12-20) the engine runs no hardware loop (kf.h: the loop stack is
                raise SystemExit(f"{s.name}: a hardware loop (LCNTR)")   #  the firmware's, six deep)
            objs.append(s)
        for f in S_FILES:
            objs.append(SRC / f)
        dojs = []
        for s in objs:
            d = work / (s.stem + ".doj")
            run([BIN / "selas", "-proc", "ADSP-21569", "-o", d, s], work)
            dojs.append(d)
        (work / "tst.ldf").write_text(ldf())
        log = run([BIN / "seld", "-proc", "ADSP-21569", "-T", work / "tst.ldf", "-o", work / "tst.dxe", *dojs], work)
        dxe = (work / "tst.dxe").read_bytes()
        secs = elf_sections(dxe)
        syms = {k: v for k, v in sharc_object.symbols(dxe).items() if not k.startswith((".L", "x_i"))}
    _t, entry_at, entry = secs["entry"]
    _t, code_at, code = secs["code"]
    gap = code_at - (entry_at + len(entry) // 2)
    if not 0 <= gap < 4:
        raise SystemExit(f"the code ({code_at:#x}) does not follow the entry ({entry_at:#x}, {len(entry)} B)")
    code = entry + bytes.fromhex("0001") * gap + code    # (the alignment's parcels: the firmware's 16-bit NOP)
    _t, data_at, data = secs["data"]
    _t, det_at, det = secs["det"]
    if det_at != 0xB80000 + (dsp.TST_DETC_L2 - 0x20000000) // 2:
        raise SystemExit(f"the detector's code is at {det_at:#x}, not {dsp.TST_DETC_L2:#x}'s")
    if syms.get("tst_entry.") != dsp.TST_SW:
        raise SystemExit(f"tst_entry is at {syms.get('tst_entry.', 0):#x}, not TST_SW {dsp.TST_SW:#x}")
    if len(code) + 64 > dsp.TST_CODE_SPAN or len(data) > dsp.TST_DATA_SPAN or len(det) + 64 > dsp.TST_DETC_SPAN:
        raise SystemExit(f"code {len(code)} B (span {dsp.TST_CODE_SPAN}), detector {len(det)} B (span "
                         f"{dsp.TST_DETC_SPAN}) or data {len(data)} B (span {dsp.TST_DATA_SPAN}) does not fit")
    keep = ("tst_entry.", "tst_block.", "tst_mb", "tst_save", "tst_stack", "kf_render.", "kf_run.", "kf_grow_hi.",
            "kf_grow_lo.", "tk_run.", "tst_size_k.")
    return {"note": "generated by scripts/build_tstretch.py; do not edit (ep/stretch, TSTRETCH: heavylight's engine, AGPL-3.0)",
            "code_sw": f"{dsp.TST_SW:#x}", "code_load": f"{dsp.TST_L2_LOAD:#x}", "code_section_address": f"{code_at:#x}",
            "object_parcels_be": code.hex(),
            "data_load": f"{data_at:#x}", "data": data.hex(),
            "det_load": f"{dsp.TST_DETC_L2:#x}", "det_parcels_be": det.hex(),
            "sha256": hashlib.sha256(code + data + det).hexdigest(),
            "symbols": {k: f"{v:#x}" for k, v in sorted(syms.items()) if k in keep or not k.endswith(".")},
            "link_log": log.strip().splitlines()[-6:]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    spec = build()
    if a.check:
        old = json.loads(OUT.read_text())
        if old.get("sha256") != spec["sha256"]:
            print(f"FAIL: csrc/tstretch/tst.json is not this build ({old.get('sha256', '')[:12]} vs {spec['sha256'][:12]})")
            return 1
        print("PASS: csrc/tstretch/tst.json is this build")
        return 0
    OUT.write_text(json.dumps(spec, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)}: code {len(spec['object_parcels_be']) // 2} B at {spec['code_sw']}, "
          f"detector {len(spec['det_parcels_be']) // 2} B at {spec['det_load']}, "
          f"data {len(spec['data']) // 2} B at {spec['data_load']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

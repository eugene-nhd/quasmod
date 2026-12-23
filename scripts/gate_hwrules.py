"""v0.32: the SHARC+ hardware rules no emulator sees, on a build's DSP code.

    python scripts/gate_hwrules.py STOCK.syx BUILD.syx SKILL_DIR

complex-ping's digitone-2-modding-skill (MIT, github.com/complex-ping/digitone-2-modding-skill)
ships `hwrules.py`: hardware-loop shape (the last 11 instructions 48-bit), loop ends, CALL
near a loop's end, branch spacing and the 12-instruction window after a branch, and same-DAG
loads and stores -- rules each of which silenced or crashed a unit once while both emulators
ran the code "fine" (its references/sharc.md). This runs it on every instruction of ours in
the build's section 7 (PERC, the sample machines, the recorder's preview, PING, the stubs)
and around each patch of the stock's code, and reports only what the stock image does not
already have at the same place. Exit 0 and PASS, or 1 and the violations.

SKILL_DIR is a checkout of that repository (its scripts are run from there, never copied).
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def section7(path: pathlib.Path) -> bytes:
    from dnfw.cli.files import read_image
    from dnfw.firmware.load import load
    return load(read_image(path)).container.find(7).unpack()


def ranges() -> list[tuple[int, int, str]]:
    """(sw from, sw to, what) of our code and of a window round each patch of the stock's"""
    from dnfw.waverider import dsp
    obj = dsp.objects()
    out = [(dsp.PERC_SW, dsp.PERC_SW + len(obj["perc"]) // 2, "perc.asm"),
           (dsp.SMP_SW, dsp.SMP_SW + len(obj["smp"]) // 2, "smp.asm"),
           (dsp.PVMIX_SW, dsp.PVMIX_SW + len(dsp.pvmix_object()) // 2, "pvmix.asm"),
           (dsp.PING_SW, dsp.PING_SW + len(obj["ping"]) // 2, "ping.asm"),
           (dsp.IDLE_SW, dsp.IDLE_SW + len(obj["idle_load"]) // 2, "idle_load.asm"),
           (dsp.COUNT_SW, dsp.COUNT_SW + len(obj["block_count"]) // 2, "block_count.asm"),
           (dsp.EMARK_SW, dsp.EMARK_SW + len(obj["entry_mark"]) // 2, "entry_mark.asm")]
    if "mfx2" in obj:                    # v0.637d: the post-sum effects (v0.636) were never in the check
        out.append((dsp.MFX2_SW, dsp.MFX2_SW + len(obj["mfx2"]) // 2, "mfx2.asm"))
    if "mfx2z" in obj:
        end = dsp.MFX2Z_SW + len(obj["mfx2z"]) // 2
        out.append((dsp.MFX2Z_SW, end, "mfx2z.asm"))
        out.append((dsp.MFX2Z_SITE_SW - 48, dsp.MFX2Z_SITE_SW + 48, "round the routing source-zero hook"))
    if "mfx2e" in obj:                   # 0.648-t18: MNM DLY's EQ and SRR
        out.append((dsp.MFX2E_SW, dsp.MFX2E_SW + len(obj["mfx2e"]) // 2, "mfx2e.asm"))
    # ep/stretch: TSTRETCH's object (heavylight's engine compiled by selcc, its hand-written loops, the bridge)
    out.append((dsp.TST_SW, dsp.TST_SW + len(dsp.tst_object()["code"]) // 2, "tstretch (csrc/tstretch)"))
    _det = 0xB80000 + (dsp.TST_DETC_L2 - 0x20000000) // 2       # (2026-12-20) its detector's code, apart
    out.append((_det, _det + len(dsp.tst_object()["det_code"]) // 2, "tstretch's detector (tkeo.c)"))
    out.append((dsp.VA_SW, dsp.VA_SW + len(obj["va"]) // 2, "va.asm"))          # ep/va: the VA synth
    if "lp0" in obj:                     # the fast link's receiver
        out.append((dsp.LP0_SW, dsp.LP0_SW + len(obj["lp0"]) // 2, "lp0.asm"))
    if "l1" in obj:                      # the second link's request task (drive lane; fx lane found it unlisted)
        out.append((dsp.L1_SW, dsp.L1_SW + len(obj["l1"]) // 2, "l1.asm"))
        out.append((dsp.PB0_SITE_SW - 48, dsp.PB0_SITE_SW + 48, "round the PB_00 pin callback's JUMP"))
    for name, sw in (("the entry JUMP", dsp.ENTRY_SW), ("the machine lookup's base", dsp.LOOKUP_SITE_SW),
                     ("the filter map's base", dsp.FMAP_SITE_SW),          # v0.632
                     ("the idle loop's back edge", dsp.IDLE_SITE_SW), ("the handler's call", dsp.CALL_SITE_SW),
                     ("the driver's call of the mix", dsp.PVMIX_SITE_SW), ("the output mark", dsp.OUTPUT_SITE_SW),
                     ("the effects' JUMP between the voices and the mixer (v0.638)", dsp.MFX2_SITE_SW)):
        out.append((sw - 48, sw + 48, f"round {name}"))
    from dnfw.sampler import stereo as ST, machines as SM
    if SM.STEREO:
        out.append((ST.CODE_SW, ST.CODE_SW + len(dsp.stereo_object()) // 2, "FR-02 stereo.asm"))
        out.extend((site - 48, site + 48, f"FR-02 stereo hook {site:#x}")
                   for site, _stock, _ours in dsp.stereo_jumps())
    return out


def snap(rs, img, hwrules):
    """1.0-t13: a window round a patch of the stock's code starts at site - 48, often inside an instruction; decoded
    from there, an address field reads as an instruction the DSP never runs (t8-t12 failed on one: a CJUMP's new
    target, 0x1c9b8f, read from 0x1c9b86 inside a MODIFY as `DM(-0x600d6040, I5) = B1`). Move each such start up to
    the next instruction of hwrules' own linear decode of the stock code areas (an instruction is 1-3 words). Our
    own code's ranges start at their first instruction already, outside those areas: left as they are."""
    import bisect
    starts = sorted(i.sw for i in hwrules.code_insns(img))
    out = []
    for a, b, w in rs:
        j = bisect.bisect_left(starts, a)
        if j < len(starts) and 0 < starts[j] - a <= 2:
            a = starts[j]
        out.append((a, b, w))
    return out


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    stock_syx, build_syx, skill = pathlib.Path(argv[0]), pathlib.Path(argv[1]), pathlib.Path(argv[2])
    scripts = skill / "skills" / "digitone-2-modding-skill" / "scripts"
    if not (scripts / "hwrules.py").exists():
        print(f"FAIL: no hwrules.py under {skill} (clone github.com/complex-ping/digitone-2-modding-skill)")
        return 1
    with tempfile.TemporaryDirectory() as ws:
        wsp = pathlib.Path(ws)
        (wsp / "repos").mkdir()
        (wsp / "repos" / "dnfw").symlink_to(ROOT)          # its scripts import dnfw from here
        (wsp / "extracted").mkdir()
        stock7, build7 = section7(stock_syx), section7(build_syx)
        (wsp / "extracted" / "section_7.bin").write_bytes(stock7)
        os.environ["DN2_WORKSPACE"] = ws
        sys.path.insert(0, str(scripts))
        import dn2frame as D                                # noqa: E402  (the skill's)
        import hwrules                                      # noqa: E402
        img, base = D.image_from_sec7(build7), D.image_from_sec7(stock7)
        rs = snap(ranges(), img, hwrules)
        # 1.0-t13: every stock instruction this build changes must lie in a window (the second link's PB_00 hook
        # had none until now): a hook added without its window fails here instead of going unchecked
        si = {i.sw: i.text for i in hwrules.code_insns(base)}
        bi = {i.sw: i.text for i in hwrules.code_insns(img)}
        loose = sorted(x for x in si.keys() | bi.keys()
                       if si.get(x) != bi.get(x) and not any(a <= x < b for a, b, _ in rs))
        bad = hwrules.new_violations(img, base, [(a, b) for a, b, _ in rs])
        n = sum(1 for a, b, _ in rs for i in img.linear(a, end=b, stop_invalid=False) if i.sw < b)
    if loose:
        print(f"FAIL: {len(loose)} changed stock instruction(s) outside every window (add the patch to ranges()): "
              + " ".join(f"{x:#x}" for x in loose[:20]))
        return 1
    if bad:
        print(f"FAIL: {len(bad)} hardware-rule violation(s) the stock does not have:")
        for r, a, b, t in bad[:40]:
            print(f"  {r:10s} {a:#08x} {b if isinstance(b, str) else hex(b)}  {t}")
        return 1
    print(f"PASS: {n} instructions in {len(rs)} ranges (ours and round each patch): no hardware-rule "
          f"violation the stock does not have (loop shape and ends, branch spacing, same-DAG)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

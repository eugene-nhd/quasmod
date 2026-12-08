"""0.648-t13: the SHARC+ branch predictor's VISA window rule on a build's DSP code, by each branch's LAST short word.

    python scripts/gate_branch_window.py STOCK.syx BUILD.syx SKILL_DIR

SHARC+ Core Programming Reference (SC58x-2158x PRM), 4-12 BTB Function: "In order to ensure there is only one
branch in the fetch stage, the last short word of two branches should not fall in one 48-bit window when using
VISA mode"; 4-14 Restrictions Related to the Branch Predictor: "In case of VISA encoding, two branches (partially
or fully) should not come in any 48-bit window."

complex-ping's hwrules.py (the gate's hwrules step) measures BRANCH-WIN from where each branch STARTS
(`0 < ins.sw - prev.sw < 3`). That passes a 48-bit branch followed at once by a 32-bit one (starts 3 apart,
last short words 2 apart), the pair t12 had three times (wr_m2_sub_mcfb, wr_m2_sub_mcdb, wr_pk_sub_vo6_copy: a
loop's `IF NE JUMP` back, then the subroutine's `JUMP (M14, I12)`). This measures from where each branch ENDS:
two branches (jump, call, conditional jump, return) whose last short words are under 3 apart fail. Stock 1.11's
code (all four of its code ranges) has no such pair at all; back-to-back 48-bit branches, which stock has, are 3
apart and pass. Run on our code (gate_hwrules.ranges: every one of our sources and a window round each patch of
the stock's code); only pairs the stock image does not have at the same place count. Exit 0 and PASS, or 1.

SKILL_DIR is a checkout of github.com/complex-ping/digitone-2-modding-skill (its decoder, run from there).
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

FLOW = ("jump", "call", "cjump", "ret")
WINDOW = 3                                   # short words in a 48-bit window


def pairs(img, rs) -> list[tuple[str, int, int, int, str]]:
    """(range, first branch's sw, second's sw, last-short-word distance, text) for every two branches in a
    range, one after the other (anything not a branch may lie between), whose last short words are under
    WINDOW apart"""
    out = []
    for lo, hi, what in rs:
        prev = None
        for ins in img.linear(lo, end=hi, stop_invalid=False):
            if ins.sw >= hi:
                break
            if ins.kind == "invalid" or ins.kind not in FLOW:
                continue
            if prev is not None:
                d = (ins.sw + ins.size - 1) - (prev.sw + prev.size - 1)
                if d < WINDOW:
                    out.append((what, prev.sw, ins.sw, d, f"{prev.text} / {ins.text}"))
            prev = ins
    return out


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    stock_syx, build_syx, skill = pathlib.Path(argv[0]), pathlib.Path(argv[1]), pathlib.Path(argv[2])
    scripts = skill / "skills" / "digitone-2-modding-skill" / "scripts"
    if not (scripts / "visa.py").exists():
        print(f"FAIL: no visa.py under {skill} (clone github.com/complex-ping/digitone-2-modding-skill)")
        return 1
    from gate_hwrules import ranges, section7       # noqa: PLC0415  (the hwrules step's own ranges)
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
        img, base = D.image_from_sec7(build7), D.image_from_sec7(stock7)
        rs = ranges()
        stock_has = {(a, t) for _, a, _, _, t in pairs(base, rs)}
        bad = [x for x in pairs(img, rs) if (x[1], x[4]) not in stock_has]
        n = sum(1 for a, b, _ in rs for i in img.linear(a, end=b, stop_invalid=False)
                if i.sw < b and i.kind in FLOW)
    if bad:
        print(f"FAIL: {len(bad)} branch pair(s) with their last short words under {WINDOW} apart (SHARC+ PRM 4-12, "
              "4-14: one branch per 48-bit window in VISA), not in the stock:")
        for what, a, b, d, t in bad[:40]:
            print(f"  {a:#08x} {b:#08x} ({d} apart)  {what}: {t}")
        return 1
    print(f"PASS: {n} branches in {len(rs)} ranges (ours and round each patch): no two whose last short words "
          f"share a 48-bit window (SHARC+ PRM 4-12, 4-14), none the stock does not have")
    return 0


if __name__ == "__main__":
    sys.exit(main())

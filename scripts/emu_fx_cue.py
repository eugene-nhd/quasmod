"""v0.645: the FX page's page indicator, and no YES:ROUTING text in its bar.

    DT2_SYX=.. DT2_SECTIONS=../sec111 DT2_MAIN_IMG=../sec111/section_3_MAIN_OS.bin \\
    DNFW_EMU_FLAGS='{"weakptr": false}' ../digikit/.venv/bin/python -u \\
        scripts/emu_fx_cue.py --snapshot BOOTED.snap --stock STOCK_SECTION_3 [--png-dir DIR] [--json OUT]

BOOTED.snap is scripts/emu_machine_boot.py's. The owner, 2026-11-27: "Add a page indicator on the right so users can
see that the second FX page contains track routing", then "please remove the yes: routing text as it's just visible
in page 2".

- [FX] opens the FX page: two page marks at the right edge (route.c page_marks), the first solid, the second an
  outline; its bar has MASTER FX and nothing right of it (the YES:ROUTING text drawn there until rc3 gone);
- a knob turned there shows its value in its cell, and the marks are still there;
- [FX] again opens TRACK ROUTING, its marks the second page's; NO goes back, the FX page's marks again;
- no read below 0x40000000 by our code, no EXCEPTION. The screens are kept (--png-dir).

0.648-t14 (owner, 2026-12-08: "the menu that goes to the track routing page is still long. That needs to be dots
like everything else"): the marks are stock's own page dots now (route.c page_marks calls stock's routine, as our
other pages do), so this checks them pixel for pixel as stock draws a two-page screen (stock's FLTR page, OS 1.11,
in the emulator: page 1 a 3 x 3 square at x 125..127, screen rows 32..34, and one pixel at (126, 40); page 2 one
pixel at (126, 33) and the square at rows 39..41). The v0.645 bars (3 x 17) fail it.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import struct
import sys

HERE = pathlib.Path(os.environ.get("DNFW_SCRIPTS", pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))

import emu_machine_sweep as S                                  # noqa: E402
from emulib.panel import NO                                    # noqa: E402

FX_KEY = 5


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--stock", required=True)
    ap.add_argument("--png-dir", default="out/fx_cue")
    ap.add_argument("--json")
    a = ap.parse_args()
    from dnfw.mods import waverider as W
    lay = W.SPEC["layout"]
    r = S.Run(a.snapshot, pathlib.Path(a.stock).read_bytes(), a.png_dir)
    P = r.panel
    facts: dict[str, bool] = {}
    notes: dict[str, object] = {}

    def u32(name):
        return struct.unpack(">I", bytes(r.uc.mem_read(lay[name], 4)))[0] if name in lay else None

    def lit():
        return set(P.panel.lit(bytes(P.capture.frames[-1]))) if P.capture and P.capture.frames else set()

    def turn(enc, delta):
        P.m.pc = P.panelin.encoder(P.m.m, P.profile, enc, delta)
        P.settle(1_500_000)

    def marks(px):
        """the right edge's page marks (x 125..127, below the bar): [(top row, bottom row, kind)], top to bottom;
        kind (0.648-t14): "square" (every pixel of x 125..127 lit on every row of the run, 3 rows: the page shown),
        "dot" (one row, only x 126 lit: another page), else "other" (v0.645's bars, or anything not stock's dots)"""
        rows = sorted({y for (x, y) in px if 125 <= x <= 127 and y >= 11})     # (the bar is rows 0..9)
        runs, start = [], None
        for y in rows + [None]:
            if start is None:
                start = prev = y
            elif y is None or y != prev + 1:
                runs.append((start, prev))
                start = prev = y
            else:
                prev = y

        def kind(a, b):
            cols = [{x for x in (125, 126, 127) if (x, y) in px} for y in range(a, b + 1)]
            if b - a == 2 and all(c == {125, 126, 127} for c in cols):
                return "square"
            if a == b and cols[0] == {126}:
                return "dot"
            return "other"
        return [(a, b, kind(a, b)) for a, b in runs if a is not None]

    def bar_text_right(px):
        """the bar's right part (x 70..126, rows 1..8) beside MASTER FX: its dark pixels (letters on the white box)"""
        return sum(1 for x in range(70, 127) for y in range(1, 9) if (x, y) not in px)

    # 0.648-t14: stock's two-page dots exactly (stock's FLTR page 1 and 2, OS 1.11, in the emulator)
    STOCK_PAGE_ONE = [(32, 34, "square"), (40, 40, "dot")]
    STOCK_PAGE_TWO = [(33, 33, "dot"), (39, 41, "square")]

    def page_one(m):
        return m == STOCK_PAGE_ONE

    def page_two(m):
        return m == STOCK_PAGE_TWO

    r.step = "fx page"
    h0 = u32("rt_hints")
    P.tap(S.code_key(FX_KEY), after=8_000_000)
    P.settle(6_000_000)
    P.screen("cue_01_fx_page")
    px1 = lit()
    h1 = u32("rt_hints")
    r.step = "knob"
    turn(1, 1)                                      # encoder B: OVER (the value for its name, as stock draws it)
    P.settle(9_000_000)
    P.screen("cue_02_knob")
    px2 = lit()
    turn(1, -1)                                     # (back to where it was)
    P.settle(60_000_000)
    r.step = "routing"
    P.tap(S.code_key(FX_KEY), after=8_000_000)
    P.settle(4_000_000)
    P.screen("cue_03_routing")
    px3 = lit()
    P.tap(NO, after=8_000_000)
    P.settle(6_000_000)
    P.screen("cue_04_back")
    px4 = lit()
    notes["marks: page, knob, routing, back"] = [marks(px1), marks(px2), marks(px3), marks(px4)]
    notes["bar: dark pixels right of MASTER FX, on the FX page (title shown)"] = bar_text_right(px1)
    notes["knob: cells changed"] = len({q for q in px1 ^ px2 if q[1] >= 9})
    notes["marks drawn"] = (h1 or 0) - (h0 or 0)
    if "rt_fx_title" in lay or "rt_fx_titles" in lay:
        notes["leftover"] = "rt_fx_title still in the build"

    facts["0.648-t14: the FX page: stock's page dots at the right edge, page 1 of 2 (as stock's FLTR page 1)"] = (
        (h1 or 0) > (h0 or 0) and page_one(marks(px1)))
    facts["v0.645: no YES:ROUTING text in the FX page's bar (nothing right of MASTER FX)"] = (
        bar_text_right(px1) == 0 and "rt_fx_title" not in lay)
    facts["0.648-t14: a knob turned shows its value in its cell, the dots still there"] = (
        notes["knob: cells changed"] > 0 and page_one(marks(px2)))
    facts["0.648-t14: TRACK ROUTING (the FX page's [FX] again): stock's dots, page 2 of 2 (as stock's FLTR page 2)"] = (
        page_two(marks(px3)))
    facts["0.648-t14: NO back to the FX page: its dots again"] = page_one(marks(px4))
    facts["no read below 0x40000000 by our code"] = not r.low
    facts["no EXCEPTION"] = not r.faults
    notes["low"], notes["faults"] = r.low[:4], r.faults[:4]
    for k, v in facts.items():
        print(f"  {'ok  ' if v else 'FAIL'}  {k}")
    print(json.dumps(notes, default=str))
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps({"facts": facts, "notes": notes}, indent=1, default=str))
    ok = all(facts.values())
    print(f"\n  fx cue: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

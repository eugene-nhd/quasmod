"""v0.645: the FX page's YES:ROUTING cue while a knob shows its value, and its page indicator.

    DT2_SYX=.. DT2_SECTIONS=../sec111 DT2_MAIN_IMG=../sec111/section_3_MAIN_OS.bin \\
    DNFW_EMU_FLAGS='{"weakptr": false}' ../digikit/.venv/bin/python -u \\
        scripts/emu_fx_cue.py --snapshot BOOTED.snap --stock STOCK_SECTION_3 [--png-dir DIR] [--json OUT]

BOOTED.snap is scripts/emu_machine_boot.py's. The owner, 2026-11-27: "Keep the `Yes: Routing` cue readable when
an encoder displays its parameter name and value. Add a page indicator on the right so users can see that the
second FX page contains track routing."

- [FX] opens the FX page: YES:ROUTING beside MASTER FX in its bar (route.c rt_fx_hint), and two page marks at
  the right edge (route.c page_marks), the first solid, the second an outline;
- past stock's two seconds for a page's name (when the bar went back to the pattern's name, and the cue with it,
  until v0.644) the bar still says MASTER FX and YES:ROUTING (route.c rt_fx_title);
- a knob turned there shows its value in its cell, and the cue is still there;
- [FX] again opens TRACK ROUTING, its marks the second page's; NO goes back, and the FX page's name and the cue
  are up again (stock's own countdown for the name ran out while TRACK ROUTING was up: said again);
- no read below 0x40000000 by our code, no EXCEPTION. The screens are kept (--png-dir).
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
        """the right edge's page marks (x 125..127, below the bar): [(top row, bottom row, solid)], top to bottom;
        solid: the middle column lit at the run's middle (an outline's is dark there)"""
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
        return [(a, b, (126, (a + b) // 2) in px) for a, b in runs if a is not None]

    def cue(px):
        """the bar's right part (x 68..126, rows 1..8) holds dark letters on white: the cue"""
        dark = sum(1 for x in range(68, 127) for y in range(1, 9) if (x, y) not in px)
        lit = sum(1 for x in range(68, 127) for y in range(1, 9) if (x, y) in px)
        return dark > 20 and lit > 200

    def page_one(m):
        return len(m) == 2 and m[0][2] and not m[1][2] and m[0][1] < m[1][0]

    def page_two(m):
        return len(m) == 2 and not m[0][2] and m[1][2] and m[0][1] < m[1][0]

    r.step = "fx page"
    h0, t0 = u32("rt_hints"), u32("rt_fx_titles")
    P.tap(S.code_key(FX_KEY), after=8_000_000)
    P.settle(6_000_000)
    P.screen("cue_01_fx_page")
    px1 = lit()
    h1 = u32("rt_hints")
    if os.environ.get("FXCUE_TIMELINE"):           # the bar over time, then right after a turn
        for k in range(6):
            P.settle(15_000_000)
            P.screen(f"tl_page_{k}")
        P.m.pc = P.panelin.encoder(P.m.m, P.profile, 1, 1)
        for k in range(6):
            P.settle(3_000_000)
            P.screen(f"tl_knob_{k}")
    r.step = "later"                                # past stock's two seconds for a page's name
    P.settle(90_000_000)
    P.screen("cue_02_later")
    px2 = lit()
    r.step = "knob"
    turn(1, 1)                                      # encoder B: OVER (the value for its name, as stock draws it)
    P.settle(9_000_000)
    P.screen("cue_03_knob")
    px3 = lit()
    h3 = u32("rt_hints")
    turn(1, -1)                                     # (back to where it was)
    P.settle(60_000_000)
    r.step = "routing"
    P.tap(S.code_key(FX_KEY), after=8_000_000)
    P.settle(4_000_000)
    P.screen("cue_04_routing")
    px4 = lit()
    P.tap(NO, after=8_000_000)
    P.settle(90_000_000)
    P.screen("cue_05_back_later")
    px5 = lit()
    t5 = u32("rt_fx_titles")
    notes["marks: page, later, knob, routing, back"] = [marks(px1), marks(px2), marks(px3), marks(px4), marks(px5)]
    notes["cue: page, later, knob, routing, back"] = [cue(px1), cue(px2), cue(px3), cue(px4), cue(px5)]
    notes["hints, titles said again"] = [(h3 or 0) - (h0 or 0), (t5 or 0) - (t0 or 0)]
    notes["knob: cells changed"] = len({q for q in px2 ^ px3 if q[1] >= 9})

    facts["v0.645: the FX page: YES:ROUTING in its bar and two page marks at the right edge, the first solid"] = (
        (h1 or 0) > (h0 or 0) and cue(px1) and page_one(marks(px1)))
    facts["v0.645: past stock's two seconds the bar still says MASTER FX and YES:ROUTING (was: the pattern's name)"] = (
        cue(px2) and page_one(marks(px2)))
    facts["v0.645: a knob turned shows its value in its cell, and the cue is still there"] = (
        cue(px3) and notes["knob: cells changed"] > 0 and page_one(marks(px3)))
    facts["v0.645: TRACK ROUTING (the FX page's [FX] again): its marks show the second page"] = page_two(marks(px4))
    facts["v0.645: NO back to the FX page: its name and the cue up again, and stay"] = (
        cue(px5) and page_one(marks(px5)))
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

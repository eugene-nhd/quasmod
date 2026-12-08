"""v0.640: SETUP > ROUTE AUDIO TO on the build's own power-on, driven by its keys.

    DT2_SYX=.. DT2_SECTIONS=../sec111 DT2_MAIN_IMG=../sec111/section_3_MAIN_OS.bin \\
    DNFW_EMU_FLAGS='{"weakptr": false}' ../digikit/.venv/bin/python -u \\
        scripts/emu_route_screen.py --snapshot BOOTED.snap --stock STOCK_SECTION_3 [--png-dir DIR] [--json OUT]

BOOTED.snap is scripts/emu_machine_boot.py's (the SETUP list is built from the build's own code).
The owner's mockup (2026-11-25), entered the way he described it: hold a track's [TRIG], press its
targets' [TRIG]s ("you hold down Trig 1, you press 2 to route it to 2"). Each [TRIG] goes in with
the one held still in its channel's mask, as two fingers would.

- SETUP (FUNC + FLTR) opens with no EXCEPTION, ROUTE AUDIO TO is the TRACK section's first row (v0.642,
  before PLAY MODE; v0.640..v0.641 its last), and YES opens our screen (route.c's draw runs on it);
- 1 > 2, 4 > 5 6, 11 > 10 12 13 16, 13 > 15: exactly those targets, the held track held while its
  [TRIG] is down and let go with it;
- 2 > 1 refused (a loop), 11's sixth target refused (five at most), neither changing anything;
- the record the DSP gets (rt_words[rt_cur]): its magic, the masks, every source before its
  targets, its sum;
- NO closes it, YES opens it again with the routes kept;
- v0.641: track 1's FX machine page shows its OUT box (1 > 2), the number centred in it; v0.642: five
  (1 > 2 3 7 9 14), each centred, no two alike;
- v0.643 (owner, 2026-11-26: "in FX menu, if (YES) is pressed, should bring up the pattern routing menu. FX
  menu should state YES = Track Routing somewhere, where it wont conflict with other ui elements, must be
  small"): YES on the FX page opens TRACK ROUTING, NO goes back (v0.645, owner: "please remove the yes: routing
  text as it's just visible in page 2": the bar has MASTER FX and nothing right of it; the page marks say it);
- v0.643 ("Track routing should be remembered when patterns change. each pattern should remember what has
  been assigned"): A01's routes stay A01's when A02 is chosen (PTN + [TRIG] 2: nothing routed there), A02's
  own route kept as A02's, and back on A01 its routes are up again (and A02's gone);
- v0.643 ("no message menus for pattern clear etc"): PTN + FUNC + REC (COPY) on TRACK ROUTING puts stock's
  message in its title bar;
- v0.644 ("Track routing visual doesn't update for each pattern"): TRACK ROUTING left open while the pattern
  changes (PTN + [TRIG] 2, then 1) is drawn again at once with that pattern's routes (route.c rt_watch);
- 0.648-t14 (owner, 2026-12-08: "when the menu is open, I want it to just, by default, highlight and invert the
  colors of the track it's on"): with no [TRIG] held, the box of the track the UI is on (0x42431a6c) is the filled
  (inverted) one and the other fifteen are outlines: on open; after the owner's example (each [TRIG] let go); after
  [TRK] + [TRIG] 5 with TRACK ROUTING open (drawn again at once, no route changed, no [TRIG] taken as held); after
  [TRK] + [TRIG] 9 in the SETUP list, reopened; and back on track 1. A [TRIG] held: that track's box is the filled
  one, the UI's track's an outline (as before);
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
from emulib.panel import DOWN, NO, UP, YES                     # noqa: E402

OWNER = {0: [1], 3: [4, 5], 10: [9, 11, 12, 15], 12: [14]}     # his example, tracks from 0
PATTERN_ROWS = 5                    # v0.642: stock's SETUP builder makes five section-1 rows before the TRACK section
# dnfw.mfx2.program's (this python has no numpy for that module; test_route_layout holds them equal)
ROUTE_MAGIC, ROUTE_WORDS, ROUTE_MASKS, ROUTE_ORDER = 0x5254, 15, 1, 9
UI_TRACK = 0x42431A6C               # 0.648-t14: the track the UI is on, a byte 0..15 (page.c UI_TRACK)


def box_fills(lit):
    """0.648-t14: TRACK ROUTING's sixteen boxes (route_layout.h: x 5 + 15 c, 13 wide, 9 rows: screen rows 20..28 for
    tracks 1..8, 44..52 for 9..16), LIT the frame's lit (x, y): -> each box's inside (inside its border), the part
    lit. A filled (inverted) box is lit but its digit (0.79..0.90 in T14's run); an outline is dark but its digit
    (0.09..0.26)"""
    out = []
    for t in range(16):
        x0, top = 5 + 15 * (t & 7), 20 if t < 8 else 44
        inner = [(x, y) for x in range(x0 + 1, x0 + 12) for y in range(top + 1, top + 8)]
        out.append(sum(1 for q in inner if q in lit) / len(inner))
    return out


def filled_boxes(lit):
    """the tracks whose box is filled, or None if any box is neither clearly filled nor clearly an outline"""
    f = box_fills(lit)
    if any(0.4 <= v <= 0.6 for v in f):
        return None
    return [t for t, v in enumerate(f) if v > 0.6]


def fx_boxes_centred(lit, rows):
    """the FX page's IN or OUT boxes (md_page.c fx_boxes: 11 x 11 at x 50 + 13 n, screen ROWS top..bottom), LIT
    the frame's lit (x, y): -> (every box's ink as far from its left side as its right and from its top as its
    bottom, [margins])"""
    px = lambda x, y: (x, y) in lit                                     # noqa: E731
    top, bot = rows
    out = []
    for n in range(6):
        x = 50 + 13 * n
        if not px(x + 5, top) or not px(x, top + 5):                     # no box drawn here
            break
        ink = [(cx, cy) for cx in range(x + 1, x + 10) for cy in range(top + 1, bot) if px(cx, cy)]
        if not ink:
            out.append(None)
            continue
        xs, ys = [c[0] for c in ink], [c[1] for c in ink]
        out.append((min(xs) - (x + 1), (x + 9) - max(xs), min(ys) - (top + 1), (bot - 1) - max(ys)))
    ok = bool(out) and all(m and m[0] == m[1] and m[2] == m[3] for m in out)
    return ok, out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--stock", required=True)
    ap.add_argument("--png-dir", default="out/route_screens")
    ap.add_argument("--json")
    a = ap.parse_args()
    from dnfw.mods import waverider as W
    lay = W.SPEC["layout"]
    stock = pathlib.Path(a.stock).read_bytes()
    r = S.Run(a.snapshot, stock, a.png_dir)
    P = r.panel
    facts: dict[str, bool] = {}
    notes: dict[str, object] = {}

    def u32(addr):
        return struct.unpack(">I", bytes(r.uc.mem_read(addr, 4)))[0]

    def masks():
        m = struct.unpack(">16H", bytes(r.uc.mem_read(lay["rt_mask"], 32)))
        return {s: [t for t in range(16) if m[s] >> t & 1] for s in range(16) if m[s]}

    def held():
        return struct.unpack(">i", bytes(r.uc.mem_read(lay["rt_held"], 4)))[0]

    draws = [0]
    from unicorn import UC_HOOK_CODE
    r.uc.hook_add(UC_HOOK_CODE, lambda *x: draws.__setitem__(0, draws[0] + 1),
                  begin=lay["rt_draw"], end=lay["rt_draw"])

    down: dict[int, int] = {}

    def send(key, is_down, after):
        ch, bit = key
        m = down.get(ch, 0)
        m = m | (1 << bit) if is_down else m & ~(1 << bit)
        down[ch] = m
        P.m.pc = P.panelin.buttons(P.m.m, P.profile, ch, m)
        P.settle(after)

    def trig(k):
        return S.code_key(S.TRIG1 + k)

    def frame_px():
        return set(P.panel.lit(bytes(P.capture.frames[-1]))) if P.capture and P.capture.frames else set()

    def ui_track():
        return bytes(r.uc.mem_read(UI_TRACK, 1))[0]

    shot_px: dict[str, set] = {}                # 0.648-t14: each held [TRIG]'s screen, for its filled box

    def route(src, dsts, shot=None):
        send(trig(src), True, 3_000_000)
        ok = held() == src
        for d in dsts:
            send(trig(d), True, 2_000_000)
            send(trig(d), False, 3_000_000)
        ok = ok and held() == src
        if shot:
            P.screen(shot)
            shot_px[shot] = frame_px()
        send(trig(src), False, 3_000_000)
        return ok and held() == -1

    r.step = "open"
    P.settle(4_000_000)
    P.hold(S.FUNC, 3_000_000)
    P.tap(S.FLTR, after=3_000_000)
    P.let_go(S.FUNC)
    P.settle(8_000_000)
    for _ in range(24):                     # past the top: the cursor stays on the first row
        P.tap(UP, after=1_500_000)
    for _ in range(PATTERN_ROWS):           # v0.642: the PATTERN section's rows, then the TRACK section's first
        P.tap(DOWN, after=1_500_000)
    P.screen("route_00_setup_track_first")
    n0 = draws[0]
    P.tap(YES, after=8_000_000)
    P.screen("route_01_open")
    open_px, ui0 = frame_px(), ui_track()
    facts["SETUP opens and ROUTE AUDIO TO, the TRACK section's first row (before PLAY MODE), opens our screen"] = (
        u32(lay["rt_view"]) != 0 and draws[0] > n0 and not r.faults)
    facts["nothing routed at the start"] = masks() == {}
    notes["0.648-t14 open: UI track, box fills"] = [ui0, [round(v, 2) for v in box_fills(open_px)]]
    facts["0.648-t14: TRACK ROUTING opens with the box of the track the UI is on filled (inverted), the other "
          "fifteen outlines"] = ui0 < 16 and held() == -1 and filled_boxes(open_px) == [ui0]

    r.step = "owner"
    held_ok = route(0, [1], "route_02_hold1")
    held_ok &= route(3, [4, 5])
    held_ok &= route(10, [9, 11, 12, 15], "route_03_hold11")
    held_ok &= route(12, [14])
    P.settle(4_000_000)
    P.screen("route_04_owner_example")
    owner_px = frame_px()
    got = masks()
    notes["owner"] = got
    facts["the owner's example routed exactly: 1>2, 4>5 6, 11>10 12 13 16, 13>15"] = got == OWNER
    facts["a held [TRIG] is the held track until it is let go"] = held_ok
    # 0.648-t14: [TRIG] 1 held (the UI's own track) and [TRIG] 11 held: the held one's box the filled one, the UI's
    # track's an outline while 11 is held; all let go, the UI's track's box again (the routes' lanes drawn)
    notes["0.648-t14 held 1, held 11, let go: filled"] = [filled_boxes(shot_px.get("route_02_hold1", set())),
                                                         filled_boxes(shot_px.get("route_03_hold11", set())),
                                                         filled_boxes(owner_px)]
    facts["0.648-t14: a [TRIG] held, its box is the filled one (the UI's track's an outline); all let go, the UI's "
          "track's box again"] = (
        ui0 == 0 and filled_boxes(shot_px.get("route_02_hold1", set())) == [0]
        and filled_boxes(shot_px.get("route_03_hold11", set())) == [10]
        and filled_boxes(owner_px) == [ui0] and ui_track() == ui0)

    r.step = "refused"
    ref0 = u32(lay["rt_refused"])
    route(1, [0], "route_05_loop")
    loop_ok = u32(lay["rt_refused"]) == ref0 + 1 and masks() == OWNER
    route(10, [13, 8], "route_06_max5")
    five = {**OWNER, 10: [9, 11, 12, 13, 15]}
    max_ok = u32(lay["rt_refused"]) == ref0 + 2 and masks() == five
    facts["2>1 refused (a loop), nothing changed"] = loop_ok
    facts["a sixth target refused (five at most), the fifth kept"] = max_ok

    r.step = "record"
    P.settle(4_000_000)
    cur = u32(lay["rt_cur"]) & 1
    words = [u32(lay["rt_words"] + 4 * (cur * ROUTE_WORDS + k)) for k in range(ROUTE_WORDS)]
    want = [0] * ROUTE_WORDS
    for s_, ts in five.items():
        for t in ts:
            want[ROUTE_MASKS + s_ // 2] |= 1 << (t + 16 * (s_ & 1))
    order = [words[ROUTE_ORDER + i // 4] >> (8 * (i & 3)) & 0xFF for i in range(16)]
    pos = {t: i for i, t in enumerate(order)}
    facts["the DSP's record: magic, masks, every source before its targets, sum"] = (
        words[0] >> 16 == ROUTE_MAGIC
        and words[ROUTE_MASKS:ROUTE_ORDER] == want[ROUTE_MASKS:ROUTE_ORDER]
        and sorted(order) == list(range(16))
        and all(pos[s] < pos[t] for s, ts in five.items() for t in ts)
        and words[-1] == sum(words[:-1]) & 0xFFFFFFFF)
    notes["record"] = [f"{w:08x}" for w in words]

    r.step = "reopen"
    P.tap(NO, after=8_000_000)
    P.screen("route_07_closed")
    n1 = draws[0]
    P.tap(YES, after=8_000_000)
    P.screen("route_08_reopened")
    facts["NO closes it, YES opens it again with the routes kept"] = draws[0] > n1 and masks() == five

    # 0.648-t14: another track chosen, stock's way ([TRK] held, a [TRIG]): with TRACK ROUTING open (stock takes the
    # [TRIG] while [TRK] is down: no route, nothing held; route.c rt_watch draws it again), and in the SETUP list
    # with it closed (drawn by its own open); then track 1 again, TRACK ROUTING open over SETUP as the steps below
    # expect
    r.step = "0.648-t14 track"
    trk_key = S.code_key(16)

    def pick_track(k):                                          # [TRK] held, [TRIG] K, both let go
        send(trk_key, True, 4_000_000)
        send(trig(k), True, 3_000_000)
        send(trig(k), False, 3_000_000)
        send(trk_key, False, 6_000_000)
    rf0, d_t0 = u32(lay["rt_refused"]), draws[0]
    pick_track(4)
    P.screen("route_08b_open_track5")
    px_t5, ui_t5, held_t5, masks_t5, d_t5 = frame_px(), ui_track(), held(), masks(), draws[0]
    pick_track(0)
    P.screen("route_08c_open_track1")
    px_t1, ui_t1, d_t1 = frame_px(), ui_track(), draws[0]
    P.tap(NO, after=8_000_000)                                  # closed: the SETUP list
    pick_track(8)
    ui_t9 = ui_track()
    P.tap(YES, after=8_000_000)
    P.screen("route_08d_reopened_track9")
    px_t9 = frame_px()
    P.tap(NO, after=8_000_000)
    pick_track(0)
    P.tap(YES, after=8_000_000)
    P.screen("route_08e_reopened_track1")
    px_b1 = frame_px()
    notes["0.648-t14 track: UI, filled"] = {"open, track 5": [ui_t5, filled_boxes(px_t5)],
                                            "open, track 1": [ui_t1, filled_boxes(px_t1)],
                                            "reopened, track 9": [ui_t9, filled_boxes(px_t9)],
                                            "reopened, track 1": [ui_track(), filled_boxes(px_b1)],
                                            "draws": [d_t0, d_t5, d_t1], "held": held_t5,
                                            "refused": u32(lay["rt_refused"]) - rf0}
    facts["0.648-t14: [TRK] + [TRIG] 5 with TRACK ROUTING open: drawn again at once, box 5 the filled one, no route "
          "changed, no [TRIG] held"] = (
        ui_t5 == 4 and filled_boxes(px_t5) == [4] and held_t5 == -1 and masks_t5 == five and d_t5 > d_t0
        and u32(lay["rt_refused"]) == rf0)
    facts["0.648-t14: track 1 again (open): box 1; [TRK] + [TRIG] 9 in the SETUP list, reopened: box 9; track 1 "
          "again, reopened: box 1; the routes kept"] = (
        ui_t1 == 0 and filled_boxes(px_t1) == [0] and d_t1 > d_t5 and ui_t9 == 8 and filled_boxes(px_t9) == [8]
        and ui_track() == 0 and filled_boxes(px_b1) == [0] and masks() == five and held() == -1)

    # v0.641 (owner, 2026-11-25: "center the numbers of the tracks ins and outs on the FX instrument to its
    # bounding box"): track 1 is the FX machine on this power-on; 1 > 2 puts one OUT box on its page
    r.step = "fx page"
    P.tap(NO, after=8_000_000)
    P.tap(NO, after=8_000_000)
    P.tap(S.SRC, after=8_000_000)
    P.screen("route_09_fx_page")
    lit = set(P.panel.lit(bytes(P.capture.frames[-1]))) if P.capture and P.capture.frames else set()
    centred, boxes = fx_boxes_centred(lit, rows=(47, 57))
    notes["fx page OUT boxes"] = boxes
    facts["the FX machine's page: its OUT box (track 2) there, the number centred in it"] = centred and len(boxes) == 1

    # v0.642: the title bar (stock's way: y 57..63 inverted, the screen's top seven rows), the FX page's shortcut
    # ([FX] again opens TRACK ROUTING over it, NO back), its title MASTER FX, STOP twice counted for the DSP
    r.step = "v0.642"

    def views():
        s_ = u32(lay["wr_screen_obj"])
        out, node = [], u32(s_ + 28)
        for _ in range(32):
            if node == s_ + 20 or not 0x40000000 <= node < 0x48000000:
                break
            v = u32(node + 8)
            out.append(u32(v) if 0x40000000 <= v < 0x48000000 else 0)
            node = u32(node)
        return out

    def band():
        lit = set(P.panel.lit(bytes(P.capture.frames[-1]))) if P.capture and P.capture.frames else set()
        return sum(1 for x in range(128) for y in range(7) if (x, y) in lit) / (128 * 7)

    def cstr(a, n=24):
        return bytes(r.uc.mem_read(a, n)).split(b"\0")[0].decode("latin1")
    P.tap(NO, after=8_000_000)
    P.tap(S.code_key(5), after=8_000_000)                       # [FX]: the FX page
    P.screen("route_10_fx_page")
    fx_vt = 0x401E1038
    on_fx = fx_vt in views()
    n2, sc0 = draws[0], u32(lay["rt_shortcuts"])
    P.tap(S.code_key(5), after=8_000_000)                       # [FX] again: TRACK ROUTING
    P.screen("route_11_fx_again")
    opened = draws[0] > n2 and u32(lay["rt_shortcuts"]) == sc0 + 1 and fx_vt not in views()
    title_band = band()
    notes["title band lit"] = round(title_band, 3)
    send(trig(0), True, 3_000_000)
    P.screen("route_12_held_1")
    held_band = band()
    held_px = set(P.panel.lit(bytes(P.capture.frames[-1]))) if P.capture and P.capture.frames else set()
    send(trig(0), False, 3_000_000)
    P.screen("route_13_let_go")
    free_px = set(P.panel.lit(bytes(P.capture.frames[-1]))) if P.capture and P.capture.frames else set()
    top_rows = lambda px: {p for p in px if p[1] < 7}                # noqa: E731
    facts["v0.642: the title bar drawn as stock's (the top seven rows lit but its text), TRACK ROUTING, and "
          "ROUTE 1 TO ... while [TRIG] 1 is held (the bar's text changes)"] = (
        title_band > 0.6 and held_band > 0.6 and top_rows(held_px) != top_rows(free_px))
    # v0.642 (owner, 2026-11-25: "out channels properly displayed"): track 1 feeding five (1 > 2 3 7 9 14, the
    # most a track feeds) puts five OUT boxes on its FX machine page, each number centred, each box its own
    # track's. The other routes go first (pressed again, each goes): with the owner's example still up, the
    # screen has no lane left for 1 > 14 and refuses it (FULL; the M4 bench, 2026-11-26)
    route(3, [4, 5])
    route(10, [9, 11, 12, 13, 15])
    route(12, [14])
    cleared = masks() == {0: [1]}
    five_ok = route(0, [2, 6, 8, 13], "route_13b_five_out") and masks().get(0) == [1, 2, 6, 8, 13]
    notes["five out: masks"] = masks()
    P.tap(NO, after=8_000_000)
    P.screen("route_14_back_on_fx")
    facts["v0.642: [FX] again on the FX page opens TRACK ROUTING over it, NO goes back to the FX page"] = (
        on_fx and opened and fx_vt in views())
    P.tap(S.SRC, after=8_000_000)                               # track 1's own page: the FX machine's
    P.screen("route_15_fx_machine_five")
    lit5 = set(P.panel.lit(bytes(P.capture.frames[-1]))) if P.capture and P.capture.frames else set()
    centred5, boxes5 = fx_boxes_centred(lit5, rows=(47, 57))
    inks = [frozenset((x - (50 + 13 * n), y) for x in range(50 + 13 * n + 1, 50 + 13 * n + 10)
                      for y in range(48, 57) if (x, y) in lit5) for n in range(len(boxes5))]
    notes["fx page OUT boxes, five targets"] = boxes5
    facts["v0.642: a track feeding five shows five OUT boxes on its FX page (2 3 7 9 14), each number centred, "
          "no two alike"] = cleared and five_ok and centred5 and len(boxes5) == 5 and len(set(inks)) == 5
    nm = cstr(u32(0x42432C00 + 44 * 16 + 4))
    notes["the [FX] page's title"] = nm
    notes["wr_fx_named"] = u32(lay["wr_fx_named"])
    # the title itself is the fact (stock's is "FX"); wr_fx_named, our code's own flag, is kept as a note: rc2's
    # run drew MASTER FX with it not at 2 (our data can be cleared after the first draw, the flag set again)
    facts["v0.642: the [FX] page's title is MASTER FX"] = nm == "MASTER FX"
    # STOP twice within a second (1,500 of the UI clock at 0x4058E8D4) counts; two seconds apart does not.
    # This run's clock does not move by itself (no audio periods): the check moves it, as emu_slicefine does
    clock = 0x4058E8D4

    def tick(dt):
        r.uc.mem_write(clock, struct.pack(">I", (u32(clock) + dt) & 0xFFFFFFFF))
    st0, gen0, pr0 = u32(lay["rt_stops"]), u32(lay["rt_gen"]), u32(lay["rt_stop_presses"])
    P.tap(S.code_key(21), after=600_000)                        # STOP, then STOP 0.2 s later: counted
    tick(300)
    P.tap(S.code_key(21), after=4_000_000)
    cur2 = u32(lay["rt_cur"]) & 1
    stop_word = u32(lay["rt_words"] + 4 * (cur2 * ROUTE_WORDS + 13))
    w2 = [u32(lay["rt_words"] + 4 * (cur2 * ROUTE_WORDS + k)) for k in range(ROUTE_WORDS)]
    once = u32(lay["rt_stops"])
    tick(3000)
    P.tap(S.code_key(21), after=600_000)                        # STOP, then STOP 2 s later: not
    tick(3000)
    P.tap(S.code_key(21), after=4_000_000)
    notes["stops"] = [st0, once, u32(lay["rt_stops"]), stop_word, u32(lay["rt_stop_presses"]) - pr0]
    facts["v0.642: STOP twice is a hard stop: counted, and the record the DSP gets carries the count (its sum "
          "with it); two seconds apart is not"] = (
        once == st0 + 1 and stop_word == st0 + 1 and u32(lay["rt_gen"]) > gen0
        and w2[-1] == sum(w2[:-1]) & 0xFFFFFFFF and u32(lay["rt_stops"]) == once
        and u32(lay["rt_stop_presses"]) - pr0 == 4)

    # v0.643: the FX page's hint and its YES; each pattern's routes
    r.step = "v0.643"

    def frame_lit():
        return set(P.panel.lit(bytes(P.capture.frames[-1]))) if P.capture and P.capture.frames else set()
    h0 = u32(lay["rt_hints"])
    P.tap(S.code_key(5), after=8_000_000)                       # [FX]: the FX page (from track 1's page)
    P.settle(6_000_000)
    P.screen("route_16_fx_hint")
    lit_h = frame_lit()
    on_fx2 = fx_vt in views()
    hinted = u32(lay["rt_hints"]) > h0
    # the bar (rows 0..9) lit but the text: MASTER FX's (rows 2..7) unlit left of x 66; nothing unlit right of x 70
    # (v0.645: YES:ROUTING's text, there until rc3, gone)
    bar_right = sum(1 for x in range(70, 127) for y in range(2, 8) if (x, y) not in lit_h)
    bar_left = sum(1 for x in range(17, 66) for y in range(2, 8) if (x, y) not in lit_h)
    notes["hint: unlit text pixels right, left"] = [bar_right, bar_left]
    y0, n3 = u32(lay["rt_yes_opens"]), draws[0]
    P.tap(YES, after=8_000_000)
    P.screen("route_17_fx_yes")
    yes_opened = u32(lay["rt_yes_opens"]) == y0 + 1 and draws[0] > n3 and fx_vt not in views()
    P.tap(NO, after=8_000_000)
    back_fx = fx_vt in views()
    notes["v0.643 hint, yes"] = {"on_fx": on_fx2, "hints": u32(lay["rt_hints"]) - h0, "yes_opened": yes_opened,
                                 "back_fx": back_fx}
    facts["v0.645: the FX page's bar has MASTER FX and no YES:ROUTING right of it (its page marks drawn); YES opens "
          "TRACK ROUTING, NO goes back"] = (
        on_fx2 and hinted and bar_right == 0 and bar_left > 20 and yes_opened and back_fx)

    ptn = S.code_key(23)

    def pattern(k):                                             # PTN held, [TRIG] K, both let go
        send(ptn, True, 6_000_000)
        send(trig(k), True, 3_000_000)
        send(trig(k), False, 3_000_000)
        send(ptn, False, 8_000_000)
    i32 = lambda name: struct.unpack(">i", bytes(r.uc.mem_read(lay[name], 4)))[0]   # noqa: E731
    a01 = masks()
    sw0 = u32(lay["rt_pat_switches"])
    cur0 = i32("rt_pat_cur")
    pattern(1)                                                  # A02
    cur1, at_a02 = i32("rt_pat_cur"), masks()
    P.tap(YES, after=8_000_000)                                 # TRACK ROUTING, from the FX page
    route(4, [7], "route_18_a02_routed")
    a02 = masks()
    P.tap(NO, after=8_000_000)
    pattern(0)                                                  # A01 again
    cur2, back_a01 = i32("rt_pat_cur"), masks()
    P.tap(YES, after=8_000_000)
    P.screen("route_19_a01_again")
    P.tap(NO, after=8_000_000)
    pattern(1)
    again_a02 = masks()
    pattern(0)
    notes["v0.643 patterns"] = {"A01": a01, "at A02": at_a02, "A02 routed": a02, "A01 again": back_a01,
                               "A02 again": again_a02, "cur": [cur0, cur1, cur2],
                               "switches": u32(lay["rt_pat_switches"]) - sw0}
    facts["v0.643: each pattern its own routes: A02 starts with none, its route stays A02's, A01's come back"] = (
        bool(a01) and cur0 == 0 and cur1 == 1 and at_a02 == {} and a02 == {4: [7]} and cur2 == 0
        and back_a01 == a01 and again_a02 == {4: [7]} and u32(lay["rt_pat_switches"]) - sw0 >= 4)

    # v0.644 (owner, 2026-11-27: "Track routing visual doesn't update for each pattern ... make sure if this is
    # either a visual error or a DSP routing error"): the routes themselves followed the pattern (the fact above:
    # rt_mask, built and sent to the DSP), but TRACK ROUTING left open across a pattern change was never drawn
    # again. Now it is, at once, re-planned with the new pattern's routes (route.c rt_watch, rt_pat_redraws)
    r.step = "v0.644"
    redraws = lambda: u32(lay["rt_pat_redraws"])               # noqa: E731
    P.tap(YES, after=8_000_000)                                 # TRACK ROUTING, from the FX page, on A01
    up0 = fx_vt not in views()
    P.screen("route_19b_open_on_a01")
    d0, rd0 = draws[0], redraws()
    pattern(1)                                                  # A02, the screen left up
    P.screen("route_19c_open_now_a02")
    d1, rd1, open_a02, cur_o1 = draws[0], redraws(), masks(), i32("rt_pat_cur")
    pattern(0)                                                  # and A01 again
    P.screen("route_19d_open_back_on_a01")
    d2, rd2, open_a01, cur_o2 = draws[0], redraws(), masks(), i32("rt_pat_cur")
    up2 = fx_vt not in views()
    for _ in range(3):                                          # back to the FX page (a PTN box first, if any)
        if fx_vt in views():
            break
        P.tap(NO, after=8_000_000)
    notes["v0.644 open across patterns"] = {"draws": [d0, d1, d2], "redraws": [rd0, rd1, rd2], "A02": open_a02,
                                            "A01": open_a01, "cur": [cur_o1, cur_o2], "open": [up0, up2],
                                            "back on FX": fx_vt in views()}
    facts["v0.644: TRACK ROUTING left open while the pattern changes is drawn again at once with that pattern's "
          "routes (A02's, then A01's again)"] = (
        up0 and up2 and cur_o1 == 1 and open_a02 == {4: [7]} and rd1 > rd0 and d1 > d0
        and cur_o2 == 0 and open_a01 == a01 and rd2 > rd1 and d2 > d1 and fx_vt in views())

    # v0.643 ("holding down ptn brings up A??, no message menus for pattern clear etc"): TRACK ROUTING is drawn
    # whole, over stock's title bar; a pattern's COPY there (PTN + FUNC + REC) now says stock's message in its bar
    P.tap(S.SRC, after=8_000_000)                               # away from the FX page and back: its name
    P.tap(S.code_key(5), after=8_000_000)                       # said in the bar (its countdown running)
    s_open = u32(lay["rt_said"])
    P.tap(YES, after=8_000_000)                                 # TRACK ROUTING, from the FX page
    P.screen("route_20_routing_before_copy")
    bar0 = {p_ for p_ in frame_lit() if p_[1] < 7}
    s0 = u32(lay["rt_said"])
    func = S.code_key(17)
    send(ptn, True, 6_000_000)
    send(func, True, 3_000_000)
    send(S.code_key(19), True, 3_000_000)                       # REC: COPY
    P.screen("route_21_routing_copy_said")
    bar1 = {p_ for p_ in frame_lit() if p_[1] < 7}
    send(S.code_key(19), False, 2_000_000)
    send(func, False, 2_000_000)
    send(ptn, False, 8_000_000)
    P.settle(100_000_000)                                       # past the message's countdown (120 of the bar's ticks)
    P.screen("route_22_routing_message_gone")
    bar2 = {p_ for p_ in frame_lit() if p_[1] < 7}
    P.tap(NO, after=8_000_000)                                  # the PTN box
    P.tap(NO, after=8_000_000)
    P.tap(NO, after=8_000_000)
    notes["v0.643 said"] = [s_open, s0, u32(lay["rt_said"])]
    facts["v0.643: TRACK ROUTING opens titled as itself (the FX page's name, said before, not shown); a pattern's "
          "COPY there: stock's message (Copy Pattern A01) in its bar while PTN is held, gone when stock's is"] = (
        s0 == s_open and u32(lay["rt_said"]) > s0 and bar1 != bar0 and bar2 == bar0)

    r.step = "BUG-07 pattern clear and undo"
    P.tap(S.SRC, after=8_000_000)
    pattern(0)
    before = bytes(r.uc.mem_read(lay["rt_pat"], 128 * 16 * 2))
    before_live = masks()
    before_gen = u32(lay["rt_gen"])

    def clear_pattern_keys():
        send(ptn, True, 6_000_000)
        send(func, True, 3_000_000)
        send(S.code_key(20), True, 3_000_000)  # PLAY: CLEAR, not track preset clear
        send(S.code_key(20), False, 2_000_000)
        send(func, False, 2_000_000)
        send(ptn, False, 8_000_000)

    # OS 1.11's keyboard voice event and audio-ISR voice trigger. Pattern-
    # prepare visits the synth event builder even for empty tracks; that
    # builder alone is not evidence that a voice was actually triggered.
    before_transport = u32(0x42C5A918)
    voice_calls = []
    hooks = [r.uc.hook_add(UC_HOOK_CODE, lambda uc, pc, size, data: voice_calls.append(pc),
                           begin=addr, end=addr) for addr in (0x40137D3C, 0x400DB524)]
    clear_pattern_keys()
    for handle in hooks:
        r.uc.hook_del(handle)
    P.screen("route_23_pattern_clear")
    facts["a stopped Pattern Clear starts no transport or voice during the panel gesture"] = (
        before_transport == u32(0x42C5A918) == 0 and not voice_calls)
    after_clear = bytes(r.uc.mem_read(lay["rt_pat"], 128 * 16 * 2))
    clear_live = masks()
    words = struct.unpack(">15I", bytes(r.uc.mem_read(
        lay["rt_words"] + 4 * ROUTE_WORDS * u32(lay["rt_cur"]), 4 * ROUTE_WORDS)))
    facts["BUG-07: real Pattern+Clear removes A01 routes live, saved and in the DSP packet"] = (
        bool(before_live) and clear_live == {} and after_clear[:32] == bytes(32)
        and not any(words[1:9]) and u32(lay["rt_gen"]) > before_gen
        and words[-1] == (sum(words[:-1]) & 0xffffffff))
    facts["BUG-07: clearing A01 does not change the other 127 patterns' routes"] = (
        after_clear[32:] == before[32:])
    # Stock interprets the repeated clear as its undo. A future implementation
    # must restore only the affected routing rows with the stock operation.
    clear_pattern_keys()
    P.screen("route_24_pattern_undo")
    after_undo = bytes(r.uc.mem_read(lay["rt_pat"], 128 * 16 * 2))
    facts["BUG-07: Pattern+Clear undo restores its routes with its sequence"] = (
        after_undo == before and masks() == before_live)
    notes["BUG-07"] = {"before_live": before_live, "after_clear_live": clear_live,
                       "after_undo_live": masks(), "clear_packet": list(words),
                       "stock_action": "Pattern Clear / Undo", "transport_before": before_transport,
                       "voice_starts_during_clear": voice_calls}

    facts["no read below 0x40000000 by our code"] = not r.low
    facts["no EXCEPTION"] = not r.faults
    ok = all(facts.values())
    for k, v in facts.items():
        print(f"  {'ok  ' if v else 'FAIL'}  {k}")
    if not ok:
        print("  routes:", notes.get("owner"), "faults:", r.faults[:3], "low:", r.low[:3])
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps({"ok": ok, "facts": facts, "notes": notes,
                                                    "faults": r.faults[:8], "low": r.low[:8]}, indent=1))
    print(f"\n  route screen: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

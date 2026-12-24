"""VA4's own pages on the FLTR, AMP and LFO keys (csrc/va4/pages.c; dnfw.va4.layout PAGES) on the ColdFire emulator.
Category 2: the modified ColdFire alone, no DSP.

Track 0 is put on VA4 (MACHINE SEL's commit, smp_machine_commit). Then, through the front panel:
  - each key's view holds VA4's page list (layout.KEY_PAGES), and the key's short presses walk it in order, back to
    the first; each page of ours is drawn by our renderer with its eight labels (layout.PAGES; read at the label
    font's text routine as the page draws), and every page's picture differs from the others';
  - SYN has the VA's first four pages (t46: OSC1 OSC2 NOISE/PWS OSC1+2), its fifth press back at the first;
  - each knob of ours, turned one detent with no trig held, changes exactly its byte of its word: a hidden (low) byte
    one value (a shape, a length, a destination one step through the list), a whole record or a high byte by stock's
    path with the low byte kept; no other word of the sound changes;
  - its value is drawn as its name (a shape LIN.., a destination NONE DET1 ..) in its cell's box;
  - with RECORD on, a trig on step 1 and [TRIG 1] held: a hidden byte's knob p-locks step 1's word (the high byte the
    sound's), the sound itself unchanged;
  - an FM Tone track: stock's lists back on the three views, stock's FLTR page drawn; FX stock's page on both (2026-12-24);
  - LFO1/LFO2's B routes (csrc/va4/lfob.c, through the frame hook's stub): on a VA4 voice, DEP B x the LFO's output
    (its state) added to the B destination's OUT word, as stock's DEP arithmetic (DEP B 127 as DEP 127), clamped
    0..0x7f00; nothing on an FM Tone voice, nothing for a routing number with no slot; LFO3's DEST put back to none;
    the instructions it takes (1 and 16 VA4 voices, both routes on) printed.
Usage: emu_va4_pages.py --build BUILD.syx [--snapshot SNAP] [--json OUT] [--stock-sections DIR] (ship_gate's "va4pages"). PASS/FAIL on the last line."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import struct
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))
import emu_encoder_trace as T                                   # noqa: E402

UI_OWNER, PARAM_SET, SET_VALUE = 0x4018A97A, 0x40041A40, 0x40037326
MAIN_VIEW = 0x44647980
LABEL_TEXT = 0x40115668                       # the 4 x 5 label font's text routine (smp_page.c LABEL)
SAMP_LOCK_GET = 0x40037C52
KEY = {"SYN": (0, 1), "FLTR": (0, 2), "AMP": (0, 3), "FX": (0, 4), "LFO": (0, 5), "RECORD": (2, 2), "TRIG1": (3, 0)}
VIEW_AT = {"FLTR": 0x114, "AMP": 0x11C, "LFO": 0x12C, "SYN": 0x10C, "FX": 0x124}
KEYS = ("FLTR", "AMP", "LFO")                  # (2026-12-24: FX's page is stock's on VA4 too)
SRC, OUT, VTYPE = 0x80003AF0, 0x800068E4, 0x8000487C
LFO_STATE = 0x4463FC18                        # stock's LFO state: 120 bytes a voice, 40 an LFO; +4 the output
NOW = 0x4058E8D4
SHORT = 300_000                               # a short press: the next page (a longer one shows values)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--build", required=True)
    p.add_argument("--snapshot", default=os.environ.get("DNFW_GATE_UI_SNAP", T.SNAP))
    p.add_argument("--json", default=None)
    p.add_argument("--stock-sections", default=os.environ.get("DT2_SECTIONS", str(HERE.parent.parent / "sec111")))
    a = p.parse_args()
    from unicorn import UC_HOOK_CODE
    from emulib.image import differences
    from emulib.machine import Machine
    from emulib.panel import Panel
    from dnfw.cli.files import read_image
    from dnfw.firmware.load import load
    from dnfw.mods import platform
    from dnfw.va4 import layout as L
    from dnfw.va import machines as VM
    m = Machine(a.snapshot)
    stock = open(pathlib.Path(a.stock_sections) / "section_3_MAIN_OS.bin", "rb").read()
    m.apply([(va, stock[va - 0x40000400:va - 0x40000400 + len(b)])
             for va, b in differences(stock, open(a.snapshot + ".section_3_MAIN_OS.bin", "rb").read())
             if va + len(b) <= 0x40000400 + len(stock)])
    sec3 = load(read_image(pathlib.Path(a.build))).container.find(3).unpack()
    m.apply(differences(stock, sec3))
    for va_, blob in platform.runtime(sec3):
        m.write(va_, blob)
    m.flush()
    code = json.load(open(HERE.parent / "src/dnfw/mods/waverider_code.json"))
    sym = code["layout"] if "layout" in code else code
    need = ("smp_machine_commit", "va4_pg_on", "va4_pg_turns", "va4_pg_locks", "smp_knob_d", "smp_knob_at",
            "va4_frame_stub", "va4_lfob", "va4_lfob_moves", "va4_titles")
    if any(k not in sym for k in need):
        print(f"FAIL: symbols missing from waverider_code.json: {[k for k in need if k not in sym]}")
        return 1
    out = pathlib.Path(a.json or "out/va4pages/run.json")
    labels = []
    from unicorn import m68k_const as K

    def cstr(addr):
        try:
            raw = bytes(m.uc.mem_read(addr, 24))
        except Exception:                                        # noqa: BLE001
            return "?"
        return raw.split(b"\0")[0].decode("latin-1")

    def on_label(uc, addr, size, user):
        sp = uc.reg_read(K.UC_M68K_REG_A7)
        args = struct.unpack(">10I", bytes(uc.mem_read(sp + 4, 40)))
        fmt = cstr(args[7])
        if "s" in fmt and "%" in fmt:
            labels.append((args[2], args[3], cstr(args[8])))

    m.uc.hook_add(UC_HOOK_CODE, on_label, begin=LABEL_TEXT, end=LABEL_TEXT)   # (before anything runs: translated
    count = [0, False]                          # va4_lfob's instructions while counting (a hook added later never fires)

    def on_ins(uc, addr, size, user):
        if count[1]:
            count[0] += 1

    m.uc.hook_add(UC_HOOK_CODE, on_ins, begin=sym["va4_lfob"], end=sym["va4_lfob"] + 0x400)
    panel = Panel(m, png_dir=str(out.with_suffix("")) + "_png")
    panel.settle(5_000_000)
    g = lambda fn, *xs: T.guest(m, fn, *xs)                     # noqa: E731
    snd = m.long(T.KIT) + 52
    results, ok = [], True

    def check(name, good, detail=""):
        nonlocal ok
        good = bool(good)
        ok &= good
        results.append({"case": name, "ok": good, "detail": str(detail)})
        print(f"{'ok  ' if good else 'FAIL'} {name}{': ' + str(detail) if detail else ''}")

    def word(slot):
        return struct.unpack(">H", bytes(m.read(snd + 0x14 + 2 * slot, 2)))[0]

    def words():
        return [word(s) for s in range(101)]

    def poke(slot, w):
        m.uc.mem_write(snd + 0x14 + 2 * slot, struct.pack(">H", w))

    def lng(addr):
        return m.long(addr)

    def view(key):
        return lng(lng(MAIN_VIEW) + VIEW_AT[key])

    def ids(key):
        v = view(key)
        b, e = lng(v + 0x7C), lng(v + 0x80)
        return tuple(struct.unpack(f">{(e - b) // 4}i", bytes(m.read(b, e - b)))) if 0 < e - b <= 64 else ()

    def index(key):
        return struct.unpack(">i", bytes(m.read(view(key) + 0x90, 4)))[0]

    def tap(key, dwell=SHORT):
        labels.clear()
        panel.tap(KEY[key], dwell=dwell, after=4_000_000)

    def turn(enc, delta=1):
        """a knob turned DELTA counts; the UI clock (0x4058E8D4: still in this run unless moved) moved on 2 s first,
        as the gate's VA step does: stock's encoder reads it"""
        m.uc.mem_write(NOW, struct.pack(">I", (lng(NOW) + 3000) & 0xFFFFFFFF))
        labels.clear()
        m.pc = panel.panelin.encoder(panel.receiver, panel.profile, enc, delta)
        panel.settle(10_000_000)

    def cell_labels():
        """the labels under the knobs drawn last (y 27 the top row, 0 the bottom; x the cell's centre)"""
        got = {}
        for x, y, t in labels:
            for i in range(8):
                cx, cy = 21 + 26 * (i & 3) + 12, (34 if i < 4 else 7) - 7
                if x == cx and y == cy:
                    got[i] = t
        return got

    # --- a stock track first: its FLTR page's picture -------------------------------------------------------------
    tap("FLTR")
    stock_fltr = panel.screen("stock_fltr")
    stock_lists = {k: ids(k) for k in KEYS}
    check("an FM Tone track: stock's lists", stock_lists == {k: L.KEY_STOCK[k] for k in stock_lists}, stock_lists)
    # --- VA4 ------------------------------------------------------------------------------------------------------
    g(sym["smp_machine_commit"], g(UI_OWNER) + 0xF4, 0, VM.TYPE, 1, 1)   # MACHINE SEL's commit, through our hook
    panel.settle(8_000_000)
    check("track 0 is VA4", struct.unpack(">b", bytes(m.read(snd + 0xDE, 1)))[0] == VM.TYPE)
    check("va4_poll: VA4's lists on", lng(sym["va4_pg_on"]) == 1)
    for k in KEYS:
        check(f"{k}: VA4's page list", ids(k) == L.KEY_PAGES[k], ids(k))
    check("FX on a VA4 track: stock's page list (16: BR OVER SRR SR.RT DEL REV CHR OD.RT LEV)", ids("FX") == (16,),
          ids("FX"))
    pics = {}
    by_id = {p[0]: p for p in L.PAGES}
    for k in KEYS:
        n = len(L.KEY_PAGES[k])
        # the key's first press opens its view on the page it was left at: walk to index 0 first
        tap(k)
        for _ in range(n):
            if index(k) == 0:
                break
            tap(k)
        for i, pid in enumerate(L.KEY_PAGES[k]):
            if i:
                tap(k)
            check(f"{k} press {i + 1}: page {pid}", index(k) == i and ids(k)[index(k)] == pid,
                  f"index {index(k)}")
            pics[(k, i)] = pathlib.Path(panel.screen(f"{k.lower()}{i}")).read_bytes()
            if pid in by_id:
                want = {j: c[0] for j, c in enumerate(by_id[pid][4]) if c is not None}
                got = cell_labels()
                check(f"{k} page {pid} ({by_id[pid][2]}): its labels", all(got.get(j) == t for j, t in want.items()),
                      got)
        tap(k)
        check(f"{k}: the next press back at the first", index(k) == 0)
    check("each page's picture its own", len(set(pics.values())) == len(pics))
    check("VA4's FLTR page not stock's", pics[("FLTR", 0)] != pathlib.Path(stock_fltr).read_bytes())
    # SYN: the VA's first four pages
    tap("SYN")
    for _ in range(6):
        if index("SYN") == 0:
            break
        tap("SYN")
    seen = [index("SYN")]
    for _ in range(L.SYN_PAGES):
        tap("SYN")
        seen.append(index("SYN"))
    check(f"SYN: {L.SYN_PAGES} pages, then the first", seen == list(range(L.SYN_PAGES)) + [0], seen)

    # --- the knobs --------------------------------------------------------------------------------------------------
    D = L.DEST_LIST

    def goto(k, pid):
        tap(k)
        for _ in range(4):
            if ids(k)[index(k)] == pid:
                return True
            tap(k)
        return ids(k)[index(k)] == pid

    # 2026-12-22 (Eugene): a list knob moves a value every few detents (csrc/va4/ui.c VA4_LIST_DETENTS, VA4_LONG_DETENTS)
    SHP_D, LIST_D = 4, 2

    def knob(k, pid, enc, slot, before, want, name, text=None, delta=1):
        """WANT a word, or None: stock's turn (the high byte up, the low byte kept)"""
        goto(k, pid)
        poke(slot, before)
        panel.settle(2_000_000)
        w0 = words()
        turn(enc, delta)
        w1 = words()
        others = [s for s in range(101) if s != slot and w0[s] != w1[s]]
        if want is None:
            check(f"{name}: {before:#06x} -> high byte up, low byte kept, nothing else",
                  w1[slot] >> 8 > before >> 8 and w1[slot] & 0xFF == before & 0xFF and not others,
                  f"got {w1[slot]:#06x}, others {others}")
        else:
            check(f"{name}: {before:#06x} -> {want:#06x}, nothing else", w1[slot] == want and not others,
                  f"got {w1[slot]:#06x}, others {others}")
        panel.screen(f"knob_{k}_{pid}_{enc}_{len(results)}")
        if text is not None:
            got = cell_labels().get(enc)
            boxes = [t for x, y, t in labels if t == text]
            check(f"{name}: drawn {text}", got == text or boxes, f"label {got}")

    pg = {p[2]: p[0] for p in L.PAGES}
    t0 = lng(sym["va4_pg_turns"])
    tips0 = lng(sym["va4_titles"])

    def overlay(k):
        """the title overlay's text on KEY's view (its model, the view's +108: the text a std::string at +72, its
        frames left at +76), as the title bar draws it (0x400f854a)"""
        mdl = lng(view(k) + 108)
        return cstr(lng(mdl + 72)), struct.unpack(">i", bytes(m.read(mdl + 76, 4)))[0]

    knob("FLTR", pg["ENV F"], 4, 70, 0x4005, 0x4006, "ENV F SHP (hidden): one shape", L.SHAPES[6], delta=SHP_D)
    ov = overlay("FLTR")
    check("t46: ENV F SHP's turn: stock's title overlay shows its name and value", ov[0] == f"EnvF Shape={L.SHAPES[6]}"
          and ov[1] > 0, ov)
    panel.screen("overlay_envf_shp")
    knob("FLTR", pg["ENV F"], 4, 70, 0x400B, 0x400B, "ENV F SHP at the last shape: stays", delta=SHP_D)
    knob("FLTR", pg["ENV F"], 5, 76, 0x2010, 0x2011, "ENV F LEN (hidden): one count")
    knob("FLTR", pg["ENVF ROUTE"], 0, 77, 0x7F00 | L.NONE, 0x7F00 | D[1], "ENVF DST A (hidden): NONE -> the first",
         L.DEST[D[1]], delta=LIST_D)
    knob("FLTR", pg["ENVF ROUTE"], 2, 80, 0x0800 | D[1], 0x0800 | D[2], "ENVF DST B (hidden): the next", L.DEST[D[2]], delta=LIST_D)
    knob("AMP", pg["ENV 2"], 4, 82, 0x4002, 0x4003, "ENV2 SHP (hidden)", L.SHAPES[3], delta=SHP_D)
    # 2026-12-24 (layout 2): ENV2 LEN, ENV2 DST B, AMP SHP and the vibrato in LFO3's low bytes
    knob("AMP", pg["ENV 2"], 5, 22, 0x2000, 0x2001, "ENV2 LEN (hidden, LFO2 DST B's word)")
    knob("AMP", pg["ENV2 ROUTE"], 2, 24, 0x4000 | L.NONE, 0x4000 | D[1], "ENV2 DST B (hidden, LFO2 DEP B's word)",
         L.DEST[D[1]], delta=LIST_D)
    knob("AMP", pg["AMP"], 4, 21, 0x0002, 0x0003, "AMP SHP (hidden, LFO3 WAVE's word)", L.SHAPES[3], delta=SHP_D)
    knob("LFO", pg["LFO ROUTE"], 4, 17, 0x4020, 0x4021, "VIB SPD (hidden, LFO1 DEP B's word)")
    knob("LFO", pg["LFO ROUTE"], 5, 18, 0x0000, 0x0001, "VIB DEP (hidden, LFO3 MULT's word)")
    knob("LFO", pg["LFO ROUTE"], 6, 19, 0x6040, 0x6041, "VIB FAD (hidden, LFO1 DST B's word)")
    knob("FLTR", pg["ENVF ROUTE"], 0, 77, 0x7F00 | L.NONE, 0x7F00 | D[1], "ENVF DST A under SUS 127 (the record's top)", delta=LIST_D)
    # t44: FORK (LFO1's MULT's low byte): OFF, LFO1 x1..x2k, LFO2 x1..x2k, one a click; LFO1's MULT kept
    knob("LFO", pg["LFO ROUTE"], 7, L.FORK_SLOT, 0x0300, 0x0301, "FORK (hidden, LFO1 MULT's word): OFF -> 1x1",
         L.FORK_NAMES[1], delta=LIST_D)
    ov = overlay("LFO")
    check("t46: FORK's turn: stock's title overlay", ov[0] == f"LFO Tuning Fork={L.FORK_NAMES[1]}" and ov[1] > 0, ov)
    panel.screen("overlay_fork")
    knob("LFO", pg["LFO ROUTE"], 7, L.FORK_SLOT, 0x0318, 0x0318, "FORK at 2x2K: stays", delta=LIST_D)
    check("hidden bytes turned by va4_knob", lng(sym["va4_pg_turns"]) - t0 == 13, lng(sym["va4_pg_turns"]) - t0)
    # t46: each hidden knob's turn shows its name and value in stock's own title overlay (t45's box under it is gone)
    check("hidden knobs: stock's title overlay set at each turn", lng(sym["va4_titles"]) - tips0 >= 14,
          lng(sym["va4_titles"]) - tips0)
    # high bytes and whole records: stock's knob. In this emulator a turn does not reach stock's value step (its
    # encoder path stops short on every page, the SYN pages' too), so as emu_va4_panel: (1) each view's column method
    # (class method 47, the knob -> record map stock's turn uses) gives each page of ours its descriptor's records,
    # a hidden byte's none; (2) stock's setter (SET_VALUE, the knob's write) on those records keeps the low byte
    for k in KEYS:
        v = view(k)
        col = struct.unpack(">I", bytes(m.read(lng(v) + 4 * 47, 4)))[0]
        i0 = index(k)
        for i, pid in enumerate(L.KEY_PAGES[k]):
            if pid not in by_id:
                continue
            m.uc.mem_write(v + 0x90, struct.pack(">i", i))
            got = [g(col, v, c) for c in range(8)]
            want = [0 if c is None or L.cell_of(c[1])[2] else L.cell_of(c[1])[0] for c in by_id[pid][4]]
            check(f"{k} page {pid}: knob A..H -> records {want}", got == want, got)
        m.uc.mem_write(v + 0x90, struct.pack(">i", i0))

    def put(rid, slot, before, value, want, name, fresh=True, clicks=1):
        """CLICKS detents' setter writes (2026-12-22: a list moves a value every few: ui.c va4_list_turn)"""
        poke(slot, before)
        w0 = words()
        owner = g(UI_OWNER)
        for n in range(clicks):
            m.uc.mem_write(sym["smp_knob_d"], struct.pack(">i", 1 if fresh else 0))
            m.uc.mem_write(sym["smp_knob_at"], struct.pack(">I", lng(NOW)))
            g(SET_VALUE, g(PARAM_SET, owner, rid, 0), rid, value, 0, 0, 0, 1)
            if n == clicks - 2:
                check(f"{name}: not yet after {clicks - 1} of {clicks} detents", words()[slot] == before,
                      f"got {words()[slot]:#06x}")
        w1 = words()
        others = [s for s in range(101) if s != slot and w0[s] != w1[s]]
        check(f"{name}: {before:#06x} -> {want:#06x}, nothing else", w1[slot] == want and not others,
              f"got {w1[slot]:#06x}, others {others}")

    put(44, 70, 0x4005, 0x4100, 0x4105, "ENVF DEP A (high byte): the setter keeps SHP")
    put(53, 77, 0x4000 | D[3], 0x4100, 0x4100 | D[3], "ENV2 SUS (high byte): DST A kept")
    put(95, 17, 0x4020, 0x4100, 0x4120, "LFO1 DEP B (high byte): VIB SPD kept")
    put(301, 95, 0x0000, 0x2100, 0x2100, "FX BR on VA4: stock's write (2026-12-24)")
    put(97, 19, L.NONE << 8, (L.NONE + 1) << 8, D[1] << 8, "LFO1 DST B: one step", clicks=LIST_D)
    put(38, 66, 0x0300, 0x0400, 0x0400, "F2 TYPE one value", clicks=SHP_D)
    # --- p-locks: RECORD on, a trig on step 1, [TRIG 1] held ---------------------------------------------------------
    goto("FLTR", pg["ENV F"])
    poke(70, 0x4005)
    panel.settle(2_000_000)
    tap("RECORD", dwell=1_000_000)
    tap("TRIG1", dwell=1_000_000)
    panel.hold(KEY["TRIG1"], 6_000_000)
    l0 = lng(sym["va4_pg_locks"])
    w0 = words()
    turn(4, SHP_D)
    lock = g(SAMP_LOCK_GET, 0, 44, 0) & 0xFFFF
    check("[TRIG 1] held: SHP p-locked on step 1, the high byte the sound's", lock == 0x4006, f"{lock:#06x}")
    check("... the sound unchanged", words() == w0)
    check("... through va4_knob's lock path", lng(sym["va4_pg_locks"]) - l0 == 1)
    panel.let_go(KEY["TRIG1"], 4_000_000)
    goto("FLTR", pg["ENVF ROUTE"])
    panel.hold(KEY["TRIG1"], 6_000_000)
    w0 = words()
    turn(1, 1)
    lock2 = g(SAMP_LOCK_GET, 0, 44, 0) & 0xFFFF
    check("[TRIG 1] held: DEP A (the high byte) locked by its own turn, the locked SHP kept", lock2 == 0x4106,
          f"{lock2:#06x}")
    check("... the sound unchanged", words() == w0)
    panel.let_go(KEY["TRIG1"], 4_000_000)
    tap("RECORD", dwell=1_000_000)

    # --- back to FM Tone --------------------------------------------------------------------------------------------
    g(sym["smp_machine_commit"], g(UI_OWNER) + 0xF4, 0, 0, 1, 1)
    panel.settle(8_000_000)
    check("an FM Tone track again: VA4's lists off", lng(sym["va4_pg_on"]) == 0)
    for k in KEYS:
        check(f"{k}: stock's list back", ids(k) == L.KEY_STOCK[k], ids(k))
    tap("FLTR")
    for _ in range(3):
        if index("FLTR") == 0:
            break
        tap("FLTR")
    last = pathlib.Path(panel.screen("stock_fltr2")).read_bytes()
    check("stock's FLTR page drawn again (none of VA4's)", all(last != pics[(k, i)] for k, i in pics))
    check("... its labels not VA4's", not any(t in ("F1FRQ", "F2FRQ", "F2TYP") for x, y, t in labels),
          sorted({t for x, y, t in labels})[:12])
    check("FX on an FM Tone track: stock's page list", ids("FX") == (16,), ids("FX"))

    # --- LFO1 / LFO2's B routes (lfob.c, from the frame hook's stub) ----------------------------------------------
    def cell(base, v, s):
        return base + 34 + 202 * v + 2 * s

    rd = lambda base, v, s: struct.unpack(">H", bytes(m.read(cell(base, v, s), 2)))[0]   # noqa: E731
    wr = lambda base, v, s, w: m.uc.mem_write(cell(base, v, s), struct.pack(">H", w))   # noqa: E731

    def lfo_out(v, j, x):
        m.uc.mem_write(LFO_STATE + 120 * v + 40 * j + 4, struct.pack(">i", x))

    def frac(a, b):                              # stock's DEP: mac.l (fractional) + movclr.l
        return (a * b) >> 31

    def stock_move(cellw, dep_word, out):
        c = cellw + frac((dep_word - 0x4000) * 2, out)
        return max(0, min(0x7F00, c))

    slot = L.lfo_b_slot()
    frq, pan = slot[0x22], slot[0x30]            # F1 FRQ (a VA control), PAN (stock's AMP)
    check("LFO B map: F1 FRQ -> FRQ's slot, PAN -> 89, LFO1 SPD (0x4C) none, NONE none",
          frq == VM.SLOTS["FRQ"][1] and pan == 89 and slot[0x4C] == 0 and slot[L.NONE] == 0, (frq, pan))
    cases = (                                     # voice, type, LFO1 (dst, dep B, out), LFO2 (dst, dep B, out)
        (0, VM.TYPE, (0x22, 127, 0x40000000), (0x30, 0, 0x20000000)),
        (1, 0, (0x22, 127, 0x40000000), (0x30, 0, 0x20000000)),
        (2, VM.TYPE, (0x4C, 127, 0x40000000), (L.NONE, 127, 0x7FFFFFFF)),
        (3, VM.TYPE, (0x22, 127, -0x80000000), (0x30, 127, 0x7FFFFFFF)),
        (4, VM.TYPE, (0x22, 64, 0x7FFFFFFF), (0x30, 96, -0x30000000)))
    for v, ty, *routes in cases:
        m.uc.mem_write(VTYPE + 153 * v, struct.pack(">b", ty))
        for s in range(101):
            wr(SRC, v, s, 0)
            wr(OUT, v, s, 0x2000 + s)
        wr(SRC, v, 20, 0x1500 if v == 0 else 0)
        for j, (dst, dep, x) in enumerate(routes):
            wr(SRC, v, (19, 22)[j], dst << 8)
            wr(OUT, v, (17, 24)[j], dep << 8)
            lfo_out(v, j, x)
    before = {v: [rd(OUT, v, s) for s in range(101)] for v, *_r in cases}
    n0 = lng(sym["va4_lfob_moves"])
    g(sym["va4_frame_stub"])
    for v, ty, *routes in cases:
        want = list(before[v])
        if ty == VM.TYPE:
            for j, (dst, dep, x) in enumerate(routes):
                if slot[dst]:
                    want[slot[dst]] = stock_move(want[slot[dst]], dep << 8, x)
        got = [rd(OUT, v, s) for s in range(101)]
        skip = set(L.BORROWED) | {VM.SLOTS[c][1] for c in L.CARRIERS}     # (the frame hook's own writes; and AMP's,
        skip |= set(L.AMP_OPEN) | set(L.AMP_FIXED) if ty == VM.TYPE else set()   # emu_va4_panel checks them)
        skip |= {s for s, _ in L.FORK_BYTES} if ty == VM.TYPE else set()       # (t44: the fork's bytes, the same)
        skip |= set(L.OLD_BORROWED) if ty == VM.TYPE else set()     # (2026-12-24: no marker here, a layout-1 voice: BR
        #                                                             SRR OVER neutral, emu_va4_panel checks them)
        diff = [(s, hex(got[s]), hex(want[s])) for s in range(101) if s not in skip and got[s] != want[s]]
        name = {0: "VA4: LFO1 B -> FRQ +full, LFO2 B -> PAN at DEP B 0 (-64)", 1: "FM Tone voice: untouched",
                2: "VA4: LFO1 B -> LFO1 SPD (no slot), LFO2 B NONE: nothing", 3: "VA4: clamped at 0 and 0x7f00",
                4: "VA4: DEP B 64 nothing; 96 against a negative output"}[v]
        check(f"LFO B, voice {v}: {name}", not diff, diff[:6])
    check("LFO B: six moves (voices 0, 3, 4: two routes each)", lng(sym["va4_lfob_moves"]) - n0 == 6, lng(sym["va4_lfob_moves"]) - n0)
    check("LFO B: a VA4 voice's LFO3 DEST put back to none (SRC)", rd(SRC, 0, 20) >> 8 == 0, hex(rd(SRC, 0, 20)))
    # the ColdFire time: instructions va4_lfob runs in one block (both routes on)
    def cost(nv):
        for v in range(16):
            m.uc.mem_write(VTYPE + 153 * v, struct.pack(">b", VM.TYPE if v < nv else 0))
            wr(SRC, v, 19, 0x22 << 8)
            wr(SRC, v, 22, 0x30 << 8)
        count[0], count[1] = 0, True
        g(sym["va4_lfob"])
        count[1] = False
        return count[0]

    c0, c1, c16 = cost(0), cost(1), cost(16)
    check(f"LFO B cost: {c0} instructions with no VA4 voice, {c1} with one, {c16} with sixteen (both routes on)",
          0 < c1 and c16 < 4000, c16)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=1))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

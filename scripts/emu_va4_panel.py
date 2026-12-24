"""VA4's panel and frame hook on the ColdFire emulator (csrc/va4; notes/VA4.md BATCH 1). Category 2: the modified
ColdFire alone, no DSP.

Track 0 is put on VA4 (the VA's type, 18). MACHINE SEL's commit writes VA4's starting values (layout.default_words). Then stock's own value writer SET_VALUE (0x40037326, the knob's path: its
quantiser hook smp_quant -> va4_quant) writes each case's value with FUNC held or not, and the sound's word is checked:
  - a turn of a borrowed knob keeps the hidden (low) byte, FUNC held or not (2026-12-20: FUNC + turn no longer edits
    the hidden value: it has a knob of its own on VA4's pages, scripts/emu_va4_pages.py);
  - filter 2's TYPE and an LFO B destination step one a click and land on the nearest on a jump;
  - a stock machine's track: the write as stock's (the low byte not kept).
Then the frame hook (va4_frame_stub) on voice 0 playing VA4: the carriers' low bytes get the 16 values, the 8 borrowed
words their neutral values, stock's AMP open with the AMP page's values in its words' low bytes (2026-12-21); a voice of
another type is untouched. t44: the tuning fork: with LFO1's MULT's low byte 2 (LFO1 a fork, x2) the hook packs the fork's
fields into its seven frame bytes (layout.FORK_BYTES; as bench.Dsp writes them for the DSP model), and va4_lfo_pre (run before
stock's LFO routine) puts DEST 0xFF in the fork LFO's OUT word (stock's LFO then moves nothing) and gives it back when the
fork is off; LFO2 and another type's voice keep theirs. 2026-12-24 (layout 2, VA4's FX page stock's): a voice without the
marker is read as layout 1 (its six from FX BR SRR OVER, those neutral), one with it from LFO3's low bytes (BR SRR OVER
stock's); the UI loop (va4_poll) moves a layout-1 sound in the kit to layout 2 once; LFO3's writes keep the six and the marker.

Usage: emu_va4_panel.py --build BUILD.syx [--snapshot SNAP] [--json OUT]. PASS/FAIL on the last line."""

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

UI_OWNER, PARAM_SET, SET_VALUE, MACHINE_SET = 0x4018A97A, 0x40041A40, 0x40037326, 0x40031880
NOW = 0x4058E8D4
SRC, OUT, VTYPE = 0x80003AF0, 0x800068E4, 0x8000487C


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--build", required=True)
    p.add_argument("--snapshot", default=os.environ.get("DNFW_GATE_UI_SNAP", T.SNAP))
    p.add_argument("--json", default=None)
    a = p.parse_args()
    from emulib.image import differences
    from emulib.machine import Machine
    from emulib.panel import Panel
    from dnfw.cli.files import read_image
    from dnfw.firmware.load import load
    from dnfw.mods import platform
    from dnfw.va4 import layout as L
    from dnfw.va import machines as VM
    m = Machine(a.snapshot)
    stock = open(pathlib.Path(os.environ.get("DT2_SECTIONS", HERE.parent.parent / "sec111")) / "section_3_MAIN_OS.bin",
                 "rb").read()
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
    need = ("smp_func_held", "smp_knob_d", "smp_knob_at", "va4_frame_stub", "smp_machine_commit", "va4_lfo_pre",
            "va4_poll", "va4_relayouts")
    syms = {k: sym[k] for k in need if k in sym}
    if len(syms) != len(need):
        print(f"FAIL: symbols missing from waverider_code.json: {[k for k in need if k not in syms]}")
        return 1
    panel = Panel(m, png_dir=str(pathlib.Path(a.json or "out/va4panel").with_suffix("")) + "_png")
    panel.settle(5_000_000)
    g = lambda fn, *xs: T.guest(m, fn, *xs)                     # noqa: E731
    snd = m.long(T.KIT) + 52

    def word(slot):
        return struct.unpack(">H", bytes(m.read(snd + 0x14 + 2 * slot, 2)))[0]

    def poke(slot, w):
        m.uc.mem_write(snd + 0x14 + 2 * slot, struct.pack(">H", w))

    def func(held, d=0):
        m.uc.mem_write(syms["smp_func_held"], struct.pack(">i", 1 if held else 0))
        m.uc.mem_write(syms["smp_knob_d"], struct.pack(">i", d))
        m.uc.mem_write(syms["smp_knob_at"], struct.pack(">I", m.long(NOW)))

    def put(rid, value):
        owner = g(UI_OWNER)
        ps = g(PARAM_SET, owner, rid, 0)
        g(SET_VALUE, ps, rid, value, 0, 0, 0, 1)

    results, ok = [], True

    def check(name, got, want):
        nonlocal ok
        good = got == want
        ok &= good
        results.append({"case": name, "got": hex(got), "want": hex(want), "ok": good})
        print(f"{'ok  ' if good else 'FAIL'} {name}: {got:#06x} (want {want:#06x})")

    g(syms["smp_machine_commit"], g(UI_OWNER) + 0xF4, 0, VM.TYPE, 1, 1)   # MACHINE SEL's commit, through our hook
    panel.settle(5_000_000)
    check("track 0 is VA4", struct.unpack(">b", bytes(m.read(snd + 0xDE, 1)))[0], VM.TYPE)
    check("MACHINE SEL: the VA's FRQ at its default", word(VM.SLOTS["FRQ"][1]), VM.default_words()["FRQ"])
    for slot, rid in sorted(L.RECORD.items()):              # MACHINE SEL wrote VA4's starting values
        if slot == L.FORK_SLOT:                             # (t44: LFO1's MULT: the VA's own; FORK, its low byte, off)
            check("MACHINE SEL: FORK off", word(slot) & 0xFF, 0)
            continue
        check(f"MACHINE SEL: slot {slot} (record {rid}) VA4's default", word(slot), L.default_words()[rid])
    D = L.DEST_LIST
    # ENVF DEP A (slot 70, record 44) + ENVF SHP (its low byte)
    poke(70, 0x4005); func(False); put(44, 0x5000)
    check("plain turn keeps the hidden byte", word(70), 0x5005)
    func(True, 1); put(44, 0x5100)
    check("FUNC + turn: the knob's value, the hidden byte kept (no FUNC edit of it now)", word(70), 0x5105)
    # ENV2 SUS (slot 77, record 53) + ENVF DST A: a destination, kept under FUNC + turn too
    poke(77, 0x7E00 | L.NONE); func(True, 1); put(53, 0x7F00)
    check("FUNC + turn ENV2 SUS: DST A kept", word(77), 0x7F00 | L.NONE)
    # filter 2's type (slot 66, record 38): 0..6, one a click
    poke(66, 0x0300); func(False, 4); put(38, 0x0400)              # (2026-12-22: a list's value 4 detents; ui.c)
    check("F2 TYPE one value right (4 detents): 3 -> 4", word(66), 0x0400)
    func(False, 1); m.uc.mem_write(syms["smp_knob_at"], struct.pack(">I", 0)); put(38, 0x7F00)
    check("F2 TYPE a jump to the top: 6", word(66), 0x0600)
    # LFO1 DST B (slot 19, record 97): the list on the knob's byte
    poke(19, L.NONE << 8); func(False, 2); put(97, (L.NONE + 1) << 8)   # (a destination: 2 detents a value)
    check("LFO1 DST B one value right (2 detents): NONE -> the first", word(19), D[1] << 8)
    # 2026-12-24 (layout 2): LFO3's words hold the six that were in BR SRR OVER, and the marker: a write keeps them
    poke(17, 0x4020); func(False); put(95, 0x5000)
    check("LFO1 DEP B turned: VIB SPD (its low byte) kept", word(17), 0x5020)
    poke(23, 0x0000 | L.MARK); func(False); put(102, 0x0200)
    check("LFO3 MODE written (a MIDI CC): the marker kept", word(23), 0x0200 | L.MARK)
    poke(21, 0x0003); func(False); put(99, 0x0400)
    check("LFO3 WAVE written: AMP SHP kept", word(21), 0x0403)
    # a layout-1 sound (saved by t15 or before) in the kit: the UI loop moves it to layout 2, once
    old = {95: 0x2003, 96: 0x1460, 98: 0x4005}           # VIB SPD 32 / ENV2 LEN 3, VIB DEP 20 / DST B NONE, VIB FAD 64 / SHP 5
    lfo3 = {17: 0x4000, 18: 0x1700, 19: 0x6000, 21: 0x0200, 22: 0x6000, 23: 0x0100, 24: 0x4000}
    for s_, w_ in {**old, **lfo3}.items():
        poke(s_, w_)
    n0 = m.long(syms["va4_relayouts"])
    g(syms["va4_poll"])
    check("layout 1 -> 2: one sound moved", m.long(syms["va4_relayouts"]) - n0, 1)
    for nm, (fs, half) in L.OLD.items():
        x = L.BY_NAME[nm]
        want = (lfo3[x.slot] & 0xFF00) | ((old[fs] >> 8) if half == "hi" else old[fs] & 0xFF)
        check(f"layout 1 -> 2: {nm} from slot {fs}'s {half} byte to slot {x.slot}'s low byte", word(x.slot), want)
    check("layout 1 -> 2: the marker, LFO3 MODE kept", word(L.MARK_SLOT), (lfo3[23] & 0xFF00) | L.MARK)
    for s_, rid in L.OLD_RECORDS.items():
        check(f"layout 1 -> 2: slot {s_} (record {rid}) at stock's default", word(s_), m.long(0x401F7F94 + 60 * rid + 16))
    poke(95, 0x3000)
    g(syms["va4_poll"])
    check("layout 2: seen again, nothing moved (BR left as set)", word(95) | (m.long(syms["va4_relayouts"]) - n0) << 16,
          0x3000 | 1 << 16)
    # a stock machine: as stock (FM Tone, type 0)
    g(syms["smp_machine_commit"], g(UI_OWNER) + 0xF4, 0, 0, 1, 1)
    panel.settle(5_000_000)
    poke(70, 0x4005); func(False); put(44, 0x5000)
    check("a stock track: the write as stock's", word(70) & 0xFF00, 0x5000)
    check("... its low byte not VA4's", int(word(70) & 0xFF != 0x05), 1)
    func(False)
    # the frame hook: voice 0 VA4, voice 1 another type
    def cell(base, v, s):
        return base + 34 + 202 * v + 2 * s

    for v, ty in ((0, VM.TYPE), (1, 0)):
        m.uc.mem_write(VTYPE + 153 * v, struct.pack(">b", ty))
        for s in range(101):
            m.uc.mem_write(cell(SRC, v, s), struct.pack(">H", 0x4000 + s))
            m.uc.mem_write(cell(OUT, v, s), struct.pack(">H", ((0x10 + s) << 8) | 0xEE))
    g(syms["va4_frame_stub"])
    rd = lambda base, v, s: struct.unpack(">H", bytes(m.read(cell(base, v, s), 2)))[0]   # noqa: E731
    # t44: SRC slot 2 is 0x4002 (its low byte 2): LFO1 a tuning fork x2. Its fields, as frame.c takes them:
    hi = lambda s: (0x10 + s) & 0x7F                                                        # noqa: E731
    ia, ib = L.fork_tables()
    fk = L.fork_pack({"M": 2, "J": 0, "SPD": hi(1), "FAD": hi(3), "WAV": min(hi(5), 6), "SPH": hi(6),
                      "MODE": min(hi(7), 4), "DA": hi(8), "IA": ia[0x40], "DB": hi(L.BY_NAME["LFO1 DEP B"].slot),
                      "IB": ib[0x40]})
    fw = {}
    for (s, sh), b in zip(L.FORK_BYTES, fk):
        fw[s] = fw.get(s, {}) | {sh: b}

    def forked(s, w):                            # the word W of slot S with the fork's bytes in it
        for sh, b in fw.get(s, {}).items():
            w = (w & ~(0xFF << sh)) | b << sh
        return w

    # SRC's slot 23 is 0x4017: no marker, a layout-1 voice (2026-12-24): the six from BR SRR OVER, those three neutral
    for x in L.DSP_SIDE:
        c = VM.SLOTS[L.CARRIER_OF[x.name]][1]
        hs, half = L.OLD.get(x.name, (x.slot, x.half))
        want_lo = (0x10 + hs) if half == "hi" else (hs & 0xFF)
        check(f"frame, layout 1: {x.name} in {L.CARRIER_OF[x.name]}'s low byte", rd(OUT, 0, c), ((0x10 + c) << 8) | want_lo)
    for s in L.OLD_BORROWED:
        check(f"frame, layout 1: slot {s} (FX) neutral", rd(OUT, 0, s), 0)
    for s in L.BORROWED:
        check(f"frame: slot {s} neutral" + (" (the fork's bytes in it)" if s in fw else ""), rd(OUT, 0, s),
              forked(s, L.NEUTRAL[s]))
    # the marker in SRC: layout 2, the six from LFO3's low bytes (SRC), BR SRR OVER stock's (OUT as stock left it)
    m.uc.mem_write(cell(SRC, 0, L.MARK_SLOT), struct.pack(">H", 0x4000 | L.MARK))
    for s in range(101):
        m.uc.mem_write(cell(OUT, 0, s), struct.pack(">H", ((0x10 + s) << 8) | 0xEE))
    g(syms["va4_frame_stub"])
    for x in L.DSP_SIDE:
        c = VM.SLOTS[L.CARRIER_OF[x.name]][1]
        want_lo = (0x10 + x.slot) if x.half == "hi" else (x.slot & 0xFF)
        check(f"frame, layout 2: {x.name} in {L.CARRIER_OF[x.name]}'s low byte", rd(OUT, 0, c), ((0x10 + c) << 8) | want_lo)
    for s in L.OLD_BORROWED + (97, 99):
        check(f"frame, layout 2: slot {s} (FX) stock's", rd(OUT, 0, s), ((0x10 + s) << 8) | 0xEE)
    for s, hi in L.AMP_OPEN.items():             # 2026-12-21: stock's amp open, the AMP page's value in the low byte
        check(f"frame: AMP slot {s} open, its value below", rd(OUT, 0, s), (hi << 8) | min((((0x10 + s) << 8) | 0xEE) >> 7, 254))   # t44: half steps
    for s, w in L.AMP_FIXED.items():
        check(f"frame: AMP slot {s} fixed" + (" (the fork's bytes in it)" if s in fw else ""), rd(OUT, 0, s), forked(s, w))
    for s in sorted(set(fw) - set(L.BORROWED) - set(L.AMP_FIXED)):
        check(f"frame: slot {s} has the fork's bytes, its high byte kept", rd(OUT, 0, s), forked(s, ((0x10 + s) << 8) | 0xEE))
    # va4_lfo_pre: LFO1 (the fork) DEST 0xFF, LFO2 kept; another type kept; fork off: given back from SRC
    m.uc.mem_write(cell(OUT, 1, 4), struct.pack(">H", 0x1234))
    g(syms["va4_lfo_pre"])
    check("LFO pre: the fork LFO's DEST off (0xFF) for stock's LFO", rd(OUT, 0, 4), 0xFF00 | ((0x10 + 4) << 8 | 0xEE) & 0xFF)
    check("LFO pre: LFO2's DEST kept", rd(OUT, 0, 12), ((0x10 + 12) << 8) | 0xEE)
    check("LFO pre: another type's DEST kept", rd(OUT, 1, 4), 0x1234)
    m.uc.mem_write(cell(SRC, 0, 2), struct.pack(">H", 0x4000))
    g(syms["va4_lfo_pre"])
    check("LFO pre: fork off, LFO1's DEST given back", rd(OUT, 0, 4), 0x4004)
    m.uc.mem_write(cell(SRC, 0, 2), struct.pack(">H", 0x4000 | 13))         # LFO2 the fork (13: 2x1)
    g(syms["va4_lfo_pre"])
    check("LFO pre: LFO2 the fork: its DEST off", rd(OUT, 0, 12) >> 8, 0xFF)
    check("LFO pre: ... and LFO1's kept", rd(OUT, 0, 4), 0x4004)
    check("frame: another type's voice untouched", rd(OUT, 1, 70), ((0x10 + 70) << 8) | 0xEE)
    check("frame: another type's AMP untouched", rd(OUT, 1, 84), ((0x10 + 84) << 8) | 0xEE)
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps(results, indent=1))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

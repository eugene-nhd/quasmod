"""v0.37: the start-up animation, every frame, under the emulator.

    DT2_SECTIONS=../sec111 ../digikit/.venv/bin/python -u scripts/emu_aniz_check.py BUILD.syx

The boot from reset (`emu_boot_check.py --aniz`) reaches the intro and shows its first
frame, but under `dspboot` the intro's timers do not run on, so the intro stops there
(stock too: one frame in 450M). This check starts instead from digikit's 1.11 snapshot
taken just before the intro (`boot400M`, as `film_bootscreen.py` did), with the intro's
timers as `guirun.py` runs them, and installs the BUILD's own bytes as its loader would
have: the intro hook at INTRO_VA (8 bytes) and the whole appended area
(`platform.runtime`: its header, every CODE chunk at its load address with its BSS, every
data chunk). Nothing else of the build is written: the snapshot is stock past boot.

At each `aniz_show` the decoded frame (zst + 16, 1 KB) is compared with s!Rwa²'s frame d3
(`dnfw.bootanim.images()`, his own frames since v0.39). Passes when every frame was shown,
none wrong, in order (never going back), and the intro ran to its end. v0.39: and at each
`aniz_drawn` the source bitmap the panel is drawn from must be `dnfw.bootanim.shown()`: his
frame, with the mod's version label ORed over the last frame only.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIGIKIT = pathlib.Path(os.environ.get("DNFW_DIGIKIT", "/mnt/d/01_Code/Z_Personal/digikit-up"))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(DIGIKIT / "tools"))
sys.path.insert(0, str(DIGIKIT))

from dnfw import bootanim                                     # noqa: E402
from dnfw.cli.files import read_image                         # noqa: E402
from dnfw.firmware.load import load                           # noqa: E402
from dnfw.mods import bootscreen, platform                    # noqa: E402

SNAP = DIGIKIT / "out/snapshots/dn2-1.11/boot400M.snap"
SYX = os.environ.get("DT2_SYX", ROOT / "00_Resources/00_Firmware/Digitone_II_OS1.11_dist/Digitone_II_OS1.11.syx")
if "DT2_SECTIONS" in os.environ:          # the stock MAIN OS the emulator runs (not the .aplib)
    os.environ.setdefault("DT2_MAIN_IMG", os.path.join(os.environ["DT2_SECTIONS"], "section_3_MAIN_OS.bin"))
LIMIT = 80_000_000            # the intro's 175 frames come at about four per 1M


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("build", type=pathlib.Path)
    ap.add_argument("--limit", type=int, default=LIMIT)
    a = ap.parse_args()

    content = load(read_image(a.build)).container.find(3).unpack()
    writes0 = platform.runtime(content)
    # v0.635: the build's stamp is the boot-screen mod's (SPEC) or the waverider mod's with the
    # [TRIG] keys' lights (LEDS_SPEC): the one whose code the build carries at the stamp's address
    specs = [sp for sp in (bootscreen.LEDS_SPEC, bootscreen.SPEC)
             if any(addr == sp["load"] and bytes(data).startswith(bytes.fromhex(sp["code"])[:64])
                    and bytes(data)[:len(bytes.fromhex(sp["code"]))] == bytes.fromhex(sp["code"])
                    for addr, data in writes0)]
    if not specs:
        print("  the build carries neither stamp at its load address\n\n  DO NOT FLASH.")
        return 1
    spec = specs[0]
    leds = spec.get("leds")
    va = spec["intro_va"]
    hook = bytes(content[va - bootscreen.BASE:va - bootscreen.BASE + 8])
    writes = [(va, hook)] + writes0
    expect = bootanim.images()
    drawn = bootanim.shown()
    res = {"shown": 0, "frames": [], "wrong": [], "stamp": 0, "written": [], "skipped": [], "counters": [],
           "drawn": 0, "drawn_wrong": [], "labelled": set(),
           "led_calls": [], "pal_calls": [], "sent": [], "led_callers": set()}

    import guirun                                               # digikit
    from unicorn import UC_HOOK_CODE
    from unicorn.m68k_const import UC_M68K_REG_A7, UC_M68K_REG_D3

    real_build = guirun.build

    def build(*args, **kw):
        out = real_build(*args, **kw)
        m = out[0]
        # the intro hook, the area's header, the stamp (and its BSS, zst) and ANIZ must go
        # in; another chunk at an address the snapshot never mapped is left out (the intro
        # never reaches it) and said so
        need = {va, platform.RUNTIME_VA, spec["stamp"]}
        # the snapshot maps only the 1 MB pages stock had touched; the area's pages above
        # stock's BSS are mapped here, as RAM (the unit's DDR runs to 0x48000000)
        have = [(b, e) for b, e, _ in m.uc.mem_regions()]
        for addr, data in writes:
            for page in range(addr & ~0xFFFFF, addr + len(data), 0x100000):
                if page < 0x48000000 and not any(b <= page <= e for b, e in have):
                    m.uc.mem_map(page, 0x100000)
                    have.append((page, page + 0xFFFFF))
        for addr, data in writes:
            try:
                m.uc.mem_write(addr, bytes(data))
                res["written"].append(addr)
            except Exception as e:                              # noqa: BLE001
                if addr in need:
                    raise
                res["skipped"].append(f"{addr:#x} ({len(data)} B): {e}")

        def at_show(uc, address, size, user):
            k = uc.reg_read(UC_M68K_REG_D3)
            got = bytes(uc.mem_read(spec["zst"] + 16, 1024))
            res["shown"] += 1
            res["frames"].append(k)
            res.setdefault("pairs", []).append((res["counters"][-1] if res["counters"] else None, k))
            if not (0 <= k < len(expect)) or got != expect[k]:
                res["wrong"].append(k)

        def at_stamp(uc, address, size, user):
            if "cache0" not in res:                             # v0.636: the driver's last values, before the intro
                res["cache0"] = bytes(uc.mem_read(0x466B7420, 54))
            res["stamp"] += 1                                   # its first argument: the intro frame
            sp = uc.reg_read(UC_M68K_REG_A7)
            res["counters"].append(int.from_bytes(uc.mem_read(sp + 4, 4), "big"))
        m.uc.hook_add(UC_HOOK_CODE, at_show, begin=spec["aniz_show"], end=spec["aniz_show"])

        def at_drawn(uc, address, size, user):
            k = uc.reg_read(UC_M68K_REG_D3)
            src = int.from_bytes(uc.mem_read(spec["source_data_ptr"], 4), "big")
            got = bytes(uc.mem_read(src, 1024))
            res["drawn"] += 1
            if got != expect[k]:
                res["labelled"].add(k)
            if not (0 <= k < len(drawn)) or got != drawn[k]:
                res["drawn_wrong"].append(k)
        m.uc.hook_add(UC_HOOK_CODE, at_drawn, begin=spec["aniz_drawn"], end=spec["aniz_drawn"])
        m.uc.hook_add(UC_HOOK_CODE, at_stamp, begin=spec["stamp"], end=spec["stamp"])

        # v0.635: the [TRIG] keys' lights. Every call of stock's LED driver and palette setter
        # during the intro, with the intro frame it came in and who called it; and every message
        # that reached the UART8 ring (0x4000220c(n, bytes)) that is a light's or a palette entry's
        def rd32(uc, a):
            return int.from_bytes(uc.mem_read(a, 4), "big")
        LED_DRIVER, PALETTE_SET, RING = 0x40132148, 0x4013201C, 0x4000220C

        def at_led(uc, address, size, user):
            sp = uc.reg_read(UC_M68K_REG_A7)
            res["led_calls"].append((res["counters"][-1] if res["counters"] else None, rd32(uc, sp + 4), rd32(uc, sp + 8)))
            res["led_callers"].add(rd32(uc, sp))

        def at_pal(uc, address, size, user):
            sp = uc.reg_read(UC_M68K_REG_A7)
            res["pal_calls"].append(tuple(rd32(uc, sp + 4 * k) for k in range(1, 5)))
            res["led_callers"].add(rd32(uc, sp))

        def at_ring(uc, address, size, user):
            sp = uc.reg_read(UC_M68K_REG_A7)
            n, ptr = rd32(uc, sp + 4), rd32(uc, sp + 8)
            if n in (3, 5):
                b = bytes(uc.mem_read(ptr, n))
                if b[0] in (0xB9, 0xB5):
                    res["sent"].append(b)
        m.uc.hook_add(UC_HOOK_CODE, at_led, begin=LED_DRIVER, end=LED_DRIVER)
        m.uc.hook_add(UC_HOOK_CODE, at_pal, begin=PALETTE_SET, end=PALETTE_SET)
        m.uc.hook_add(UC_HOOK_CODE, at_ring, begin=RING, end=RING)
        return out

    guirun.build = build
    sys.argv = ["guirun", str(SNAP), "--syx", str(SYX),
                "--limit", str(a.limit)]
    try:
        guirun.main()
    except SystemExit as e:
        if e.code not in (None, 0):
            print(f"guirun exited {e.code}")

    fr = res["frames"]
    distinct = sorted(set(fr))
    backwards = [i for i in range(1, len(fr)) if fr[i] < fr[i - 1]]
    print(f"\n  wrote {len(res['written'])} of {len(writes)} range(s): the intro hook and the appended area")
    for line in res["skipped"]:
        print(f"    not mapped in the snapshot, left out: {line}")
    c = res["counters"]
    print(f"  the intro called the stamp {res['stamp']} time(s), intro frames "
          f"{c[0] if c else None}..{c[-1] if c else None}")
    print(f"  start-up animation: {res['shown']} frame(s) shown, {len(distinct)} of {len(expect)} "
          f"distinct, {len(res['wrong'])} not his, {len(backwards)} going back")
    # the intro to its last frame (the snapshot may come after its first call or two)
    print(f"  shown on the panel: {res['drawn']} time(s), {len(res['drawn_wrong'])} wrong; the label "
          f"({bootanim.label_text() if bootanim.LABEL else 'none'}) over frame(s) {sorted(res['labelled'])}"
          f" ({'the last only: ' + str(len(expect) - 1) if bootanim.LABEL else 'none expected'})")
    # v0.635: a looping animation goes back to frame 0 by design: there, each intro frame must show
    # the table's frame (frame f mod n), and no label is drawn
    tab = bootanim.table()
    off_table = [(f, k) for f, k in res.get("pairs", []) if f is not None and k != (tab[f] if f < len(tab) else len(expect) - 1)]
    if bootanim.looping():
        print(f"  looping: {len(res.get('pairs', []))} intro frame(s) checked against the table, {len(off_table)} off it")
        order_ok, label_ok = not off_table, not res["labelled"]
    else:
        order_ok, label_ok = not backwards, sorted(res["labelled"]) == [len(expect) - 1]
    ok = (bool(c) and c[-1] >= bootanim.INTRO_FRAMES - 1 and distinct == list(range(len(expect)))
          and not res["wrong"] and order_ok and res["drawn"] >= res["shown"] and not res["drawn_wrong"]
          and label_ok)
    # v0.635: the [TRIG] keys' lights (LEDS_SPEC's stamp): at every intro frame the 16 lights, ids
    # first_id.., each the white of its 8 columns' lit pixels / 4 (0 off) in the frame shown, and
    # off on the intro's last frame; the sixteen whites sent to the palette once, first, with
    # stock's values; every change on the UART8 ring as [0xB9, id - 1, value], every palette entry as
    # [0xB5, index, r, g, b]; nothing else lit or set the lights during the intro
    if leds:
        tab = bootanim.table()
        drawn_shown = bootanim.shown()

        others = leds.get("others", [])

        def want_calls(f):
            """-> [(id, value)] in the stamp's order: the sixteen [TRIG] keys, then (v0.636) every
            other key at their mean level ((sum + 8) / 16)"""
            if f + 1 >= bootanim.INTRO_FRAMES:
                return ([(leds["first_id"] + k, 0) for k in range(16)] + [(i, 0) for i in others])
            fr = drawn_shown[tab[f] if f < len(tab) else len(expect) - 1]
            out, total = [], 0
            for k in range(16):
                n = sum(bin(x).count("1") for x in fr[64 * k:64 * k + 64])
                lv = min(15, n >> 2)
                total += lv
                out.append((leds["first_id"] + k, leds["white0"] + lv if lv else 0))
            g = (total + 8) >> 4
            return out + [(i, leds["white0"] + g if g else 0) for i in others]
        by_frame = {}
        for f, lid, val in res["led_calls"]:
            by_frame.setdefault(f, []).append((lid, val))
        frames_seen = sorted(f for f in by_frame if f is not None)
        led_wrong = [f for f in frames_seen if by_frame[f] != want_calls(f)]
        stray = [f for f in by_frame if f is None]
        lo, hi = spec["load"], spec["load"] + len(bytes.fromhex(spec["code"]))
        callers_ok = all(lo <= r < hi for r in res["led_callers"])
        pal_want = [(leds["white0"] + k, w, w, w) for k, w in enumerate(leds["whites"])]
        # what must have reached the ring: the palette entries (the snapshot's cache holds none), then
        # each light's value where it differs from the one before (the snapshot's cache: all 0)
        last = {i: res["cache0"][i - 1] for i in [leds["first_id"] + k for k in range(16)] + list(others)}
        sent_want = [bytes([0xB5, i, r, g, b]) for i, r, g, b in pal_want]
        for f in frames_seen:
            for lid, val in by_frame[f]:
                if val != last[lid]:
                    sent_want.append(bytes([0xB9, lid - 1, val]))
                    last[lid] = val
        if os.environ.get("ANIZ_DEBUG") and res["sent"] != sent_want:
            import difflib
            for d in list(difflib.unified_diff([x.hex() for x in sent_want], [x.hex() for x in res["sent"]], lineterm=""))[:60]:
                print("    ", d)
        print(f"  the keys' lights: {len(frames_seen)} intro frame(s) with {16 + len(others)} lights each, "
              f"{len(led_wrong)} wrong ({led_wrong[:6]}), {len(stray)} call(s) outside the intro's frames; "
              f"palette calls {len(res['pal_calls'])} (want the 16 whites once); "
              f"{len(res['sent'])} light/palette message(s) on the ring (want {len(sent_want)}); "
              f"callers {'the stamp only' if callers_ok else sorted(hex(r) for r in res['led_callers'])}; "
              f"last frame's lights {by_frame.get(frames_seen[-1]) and [v for _, v in by_frame[frames_seen[-1]]]}")
        leds_ok = (frames_seen == sorted(set(c)) and not led_wrong and not stray and callers_ok
                   and res["pal_calls"] == pal_want and res["sent"] == sent_want
                   and frames_seen[-1] == bootanim.INTRO_FRAMES - 1
                   and all(v == 0 for _, v in by_frame[frames_seen[-1]]))
        if leds_ok:
            print("  the [TRIG] keys' lights follow every frame, off at the intro's end: PASS")
            if others:
                print(f"  and every other key's light ({len(others)}) pulses at their mean level: PASS")
        ok = ok and leds_ok
    if not ok:
        missing = [k for k in range(len(expect)) if k not in set(fr)]
        print(f"  the animation is wrong or incomplete (wrong: {sorted(set(res['wrong']))[:10]}, "
              f"missing: {missing[:10]})\n\n  DO NOT FLASH.")
        return 1
    print("  every frame of the animation, bit for bit, as the table orders them: PASS" if bootanim.looping()
          else "  every frame of the animation, his frames bit for bit, in order: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

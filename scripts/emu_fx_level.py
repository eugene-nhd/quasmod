"""T21 regression. FX SRC must expose the native LEVEL encoder all the way to its voice frame."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "src")]

TRACK = 1  # Idle voices can map to track 0.
DELTAS = (-8,) * 6 + (8,) * 6
# T26. The reviewed TRK:02 / FX / >FX / FX>THRU crop, in OLED coordinates.
# Exclude the varying title, tempo, transpose display, level bar and routes.
FX_BADGE = "708b2000cb897f50496522f79debc16f1b349c1137ed9242e3775dc989c87b62"


def fx_oled(lit):
    badge = bytes((x, y) in lit for y in range(32, 63) for x in range(47))
    meter = sum((x, y) in lit for y in range(17, 30) for x in range(37, 41))
    return [hashlib.sha256(badge).hexdigest(), meter]


def qualifies(report, image_sha):
    """Check the evidence before accepting an emulator exit status."""
    if report.get("image") != image_sha or report.get("faults") != [] or report.get("halt") is not None:
        return False
    if report.get("descriptor") != [0] * 8 + [10] or report.get("extra_page_empty") is not True:
        return False
    if report.get("events") != [[9, d] for d in DELTAS] or report.get("inert") != list(range(8)):
        return False
    rows = report.get("levels", [])
    if len(rows) != len(DELTAS) + 1:
        return False
    endpoints = (rows[0], rows[len(DELTAS) // 2], rows[-1])
    if report.get("oled") != [[FX_BADGE, 4 * (13 * r["ui"] // 32512)] for r in endpoints]:
        return False
    if any(not (0 <= v <= 32512) for r in rows for v in (r["ui"], r["frame"])):
        return False
    if not 0 <= rows[0]["voice"] < 16:
        return False
    if any(r["voice"] != rows[0]["voice"] or r["type"] != 21 or r["track"] != TRACK for r in rows):
        return False
    if any(r["slots"] != rows[0]["slots"] for r in rows):
        return False
    # Glides can trail a reversal. Check the settled end of each leg independently.
    if any(abs(rows[k]["ui"] - rows[k]["frame"]) > 256 for k in (0, len(DELTAS) // 2, -1)):
        return False
    for name in ("ui", "frame"):
        first, low, end = [rows[k][name] for k in (0, len(DELTAS) // 2, -1)]
        if min(first - low, end - low) < 256:
            return False
    return all((b["ui"] - a["ui"]) * d >= 0 for a, b, d in zip(rows, rows[1:], DELTAS))


def measure(a):
    from emu_coupled import Coupled, SENTINEL
    from emu_fine_seq import KIT, STRIDE, SLOT_TRACK, UI_TRACK
    from emulib.live_record_machine import select_machine
    from dnfw.waverider.pages import EMPTY_PAGE, TRACK_LEVEL_ID
    from dnfw.waverider.frame import LEVEL, MACHINE
    from unicorn import UC_HOOK_CODE, m68k_const as K

    layout = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_bytes())["layout"]
    c = Coupled(str(a.build), str(a.snapshot), str(a.stock), verbose=False, dsp=False,
                png_dir=str(a.json.parent / "fx-level-screens"))
    panel, m = c.panel, c.machine
    views, events = {}, []

    def guest(address, *args):
        value, pc = c.call(address, *args)
        if pc != SENTINEL:
            raise RuntimeError(f"ColdFire call {address:#x} stopped at {pc:#x}")
        return value

    def get_value(uc, pc, size, context):
        sp = uc.reg_read(K.UC_M68K_REG_A7)
        view, item = struct.unpack(">II", c.read(sp + 4, 8))
        if item == TRACK_LEVEL_ID:
            views["level"] = view

    def dispatch(uc, pc, size, context):
        event = c.long(uc.reg_read(K.UC_M68K_REG_A7) + 8)
        events.append(list(struct.unpack(">ii", c.read(event + 12, 8))))

    for pc, callback in ((0x4006538E, get_value), (0x4002C55C, dispatch)):
        c.uc.hook_add(UC_HOOK_CODE, callback, begin=pc, end=pc)
    m.flush()

    def turn(i, delta):
        m.pc = panel.panelin.encoder(m.m, panel.profile, i, delta)
        panel.settle(3_000_000)

    def edge(code, down):
        deliver = panel.panelin.press if down else panel.panelin.release
        m.pc = deliver(m.m, panel.profile, *divmod(code - 1, 8))
        c.periods(2)

    def ui_level():
        # GET_VALUE's flag is a scratch output. Restore the original bytes after each read.
        scratch = 0x46A1FC00
        saved = c.read(scratch, 4)
        try:
            return guest(0x4006538E, views["level"], TRACK_LEVEL_ID, scratch) & 0xffff
        finally:
            c.poke(scratch, saved)

    c.periods(4)
    edge(16, True)
    edge(25 + TRACK, True)
    edge(25 + TRACK, False)
    edge(16, False)
    c.periods(4)
    if c.read(UI_TRACK, 1)[0] != TRACK:
        raise RuntimeError("FX track selection failed")
    typ = select_machine(c, layout, TRACK, "FX")
    c.periods(6)
    panel.tap((0, 1))
    c.periods(5)
    page = guest(0x400C24EE, typ, 0)
    other = guest(0x400C24EE, typ, 1)
    report = dict(image=hashlib.sha256(a.build.read_bytes()).hexdigest(), main=hashlib.sha256(c.sec3).hexdigest(),
                  descriptor=list(struct.unpack(">9I", c.read(page + 8, 36))),
                  extra_page_empty=(page != EMPTY_PAGE and other == EMPTY_PAGE and c.read(other + 8, 36) == bytes(36)),
                  inert=[], levels=[], oled=[])

    def capture(name):
        panel.screen(name)
        pixels = panel.panel.lit(bytes(panel.capture.frames[-1]))
        report["oled"].append(fx_oled(pixels))

    capture("fx_track_02")
    address = c.long(KIT) + 52 + STRIDE * TRACK + 20

    def slots():
        return hashlib.sha256(c.read(address, 202)).hexdigest()

    base = slots(), ui_level()
    for i in range(8):
        events.clear()
        turn(i, 8)
        unchanged = base == (slots(), ui_level())
        turn(i, -8)
        if unchanged and events == [[i + 1, 8], [i + 1, -8]] and base == (slots(), ui_level()):
            report["inert"].append(i)
    print("FX descriptor", report["descriptor"], "inactive knobs", report["inert"], flush=True)
    edge(25 + TRACK, True)
    c.periods(5)
    edge(25 + TRACK, False)
    c.periods(8)
    events.clear()

    def sample(settle=False):
        if settle:
            # The stock smoother starts near zero after snapshot restore. Exercise the real
            # ISR for another 128 ms (1,500 Hz) at each endpoint without a UI key or knob.
            for _ in range(192):
                if not c.period(ui=0):
                    raise RuntimeError(c.halt or "audio period failed")
        mapping = struct.unpack(">16I", c.read(SLOT_TRACK, 64))
        if mapping.count(TRACK) != 1:
            raise ValueError("Missing unique FX voice")
        voice = mapping.index(TRACK)
        word = lambda k: struct.unpack_from(">H", c.last_frame, k + 2 * voice)[0]
        row = dict(ui=ui_level(), frame=word(LEVEL), voice=voice, type=word(MACHINE),
                   track=c.read(UI_TRACK, 1)[0], slots=slots())
        report["levels"].append(row)
        print("UI and frame", row["ui"], row["frame"], flush=True)

    sample(settle=True)
    for k, delta in enumerate(DELTAS, 1):
        turn(8, delta)
        at_end = k in (len(DELTAS) // 2, len(DELTAS))
        c.periods(10 if at_end else 2)
        sample(settle=at_end)
        if at_end:
            capture(f"fx_level_{k}")
    print("FX badge and LEV pixels at start, down, up", report["oled"], flush=True)
    report.update(events=events, faults=c.faults(), halt=c.halt)
    report["passed"] = qualifies(report, report["image"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("stock", "build", "snapshot", "json"):
        parser.add_argument("--" + field, type=Path, required=True)
    args = parser.parse_args()
    result = measure(args)
    args.json.write_text(json.dumps(result, indent=2) + "\n")
    print("FX LEVEL", "PASS" if result["passed"] else "FAIL")
    return int(not result["passed"])


if __name__ == "__main__":
    sys.exit(main())

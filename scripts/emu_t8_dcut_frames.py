"""Verify both DCUT halves in actual ColdFire voice and outbound ISR frame words.

Run through scripts/emulib/run_emac_checked.sh, as the DTIM playback check does.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "stock", "snapshot", "json"):
        p.add_argument("--" + name, type=Path, required=True)
    a = p.parse_args()
    from emu_coupled import Coupled
    from emu_slides_paths import key
    layout = json.loads((Path(__file__).resolve().parents[1] / "src/dnfw/mods/waverider_code.json").read_text())["layout"]
    a.json.parent.mkdir(parents=True, exist_ok=True)
    c = Coupled(str(a.build), str(a.snapshot), str(a.stock), dsp=False)
    c.watchdog()
    report = {"ok": False, "main_sha256": hashlib.sha256(c.sec3).hexdigest()}
    try:
        owner = c.call(0x4018a97a)[0]
        c.call(layout["mfx_filter_commit"], owner + 0xf4, 1, 14, 1, 1)
        def tap(number):
            c.panel.tap(key(number), after=1_000_000)
            c.periods(3)
        c.panel.hold(key(16), 1_000_000)
        tap(26)
        c.panel.let_go(key(16), 1_000_000)
        tap(2); tap(3); tap(3)
        c.periods(8)
        pattern = c.long(0x42c5a9a0)
        c.poke(pattern + 122196, struct.pack(">H", 2))
        slot = c.long(0x401f7f94 + 60 * 60 + 4)
        assert slot == 78
        tap(19); tap(25); tap(26)
        sound = c.long(0x800052a0) + 52 + 1163
        c.poke(sound + 20 + 2 * slot, struct.pack(">H", 0xc800))
        tap(19)
        c.periods(8)
        tap(20)
        seen, last, rows = {}, {}, []
        for block in range(1000):
            if block == 499:
                c.poke(sound + 20 + 2 * slot, struct.pack(">H", 0x1800))
            assert c.period(ui=6000), c.halt
            owners = struct.unpack(">16I", c.read(0x80005308, 64))
            for voice, track in enumerate(owners):
                if track != 1:
                    continue
                raw = c.machine.word(0x80003af0 + 2 * (17 + 101 * voice + slot))
                wire = struct.unpack_from(">H", c.last_frame, 324 + 146 * voice)[0]
                seen[str(raw)] = wire
                if last.get(voice) != (raw, wire):
                    rows.append([block, voice, raw, wire])
                    last[voice] = (raw, wire)
            if block % 125 == 0:
                print(f"DCUT outbound block {block}: {seen}", flush=True)
        tap(21)
        report.update(seen=seen, transitions=rows, faults=c.faults(), halt=c.halt)
        assert seen.get(str(0xc800)) == 0xc800, "positive HP value lost before DSP"
        assert seen.get(str(0x1800)) == 0x1800, "negative LP value lost before DSP"
        assert not c.faults() and not c.halt
        report["ok"] = True
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        a.json.write_text(json.dumps(report, indent=2) + "\n")
    print("PASS: both cutoff halves reached the real outbound DSP frame")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

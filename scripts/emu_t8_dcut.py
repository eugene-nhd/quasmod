"""Exercise signed DCUT through the physical panel, locks and stock serialization."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct
from types import SimpleNamespace


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("stock", "main", "snapshot", "layout", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    a = p.parse_args()
    from emu_v0647_locks import prepare
    from emu_slides_paths import Paths, key
    from emu_slides import SAVE, LOAD, REC, RECS, TABLE_BYTES
    a.out.mkdir(parents=True, exist_ok=True)
    layout = json.loads(a.layout.read_text())
    layout = layout.get("layout", layout)
    m, panel = prepare(SimpleNamespace(stock=a.stock, main=a.main, snapshot=a.snapshot, png_dir=a.out))
    ui = Paths(m, panel, layout, lambda *args: None, {})
    # Paths.call uses a temporary native stack ending at 0x46a20000.
    # Three complete lock tables exceed Machine's default scratch area;
    # keep disposable serialization buffers above that stack, as emu_slides.
    m.at = 0x46a30000
    def progressing(ran, action):
        assert ran > 0, f"CPU stopped during {action} at {m.pc:#x}; a native exception HALT may not populate faults"
    def tap(code, after):
        progressing(panel.tap(key(code), after=after), f"key {code}")
    owner = ui.call(0x4018a97a)
    ui.call(layout["mfx_filter_commit"], owner + 0xf4, 0, 14, 1, 1)
    tap(3, 5_000_000)
    tap(3, 5_000_000)
    record = 0x401f7f94 + 60 * 60
    slot = m.long(record + 4)
    sound = m.long(0x800052a0) + 52
    address = sound + 20 + 2 * slot
    assert m.long(record + 12) == 0xfe00, "DCUT descriptor must cover both LP and HP"
    assert m.word(address) == 0x7f00, "existing neutral default must stay unchanged"
    # Native absent-lane branches land on these shared epilogues. They must
    # remain executable even though the preceding value reads are hooked.
    for entry, expected in ((0x4003ce32, "4cd7041c4fef00104e75"),
                            (0x40064150, "4cef041c00104fef00204e75")):
        assert m.read(entry, len(expected) // 2) == bytes.fromhex(expected), f"shared getter exit overwritten at {entry:#x}"
    model = m.long(ui.ctx() + 44)
    getter_rows = []
    def read_lock(step):
        return ui.call(0x4003cdba, model, 0, step, slot)
    # Check the whole compiled native getter, including its absent-lane
    # branch, rather than calling only the new C conversion helper.
    assert (slot, 0) not in ui.now(), "fixture requires an initially absent DCUT lane"
    assert read_lock(120) == 0xffffffff
    for raw in (0, 0x7f00, 0x8000, 0xc800, 0xfe00, 0xffff):
        assert ui.set_stock(slot, 120, raw)
        got = read_lock(120)
        assert got == (raw if raw != 0xffff else 0xffffffff), (raw, got)
        getter_rows.append([raw, got])
    assert ui.set_stock(slot, 120, 0xc800)
    saved_filter = m.read(sound + 0xdf, 1)
    for filter_type in (0, 8, 10, 12, 13, 14):
        m.write(sound + 0xdf, bytes([filter_type]))
        got = read_lock(120)
        assert got == (0xc800 if filter_type == 14 else 0xffffc800), (filter_type, got)
    m.write(sound + 0xdf, saved_filter)
    assert ui.set_stock(slot, 120, 0xffff)
    assert read_lock(120) == 0xffffffff
    buf = m.alloc(16)
    formatter = m.long(record + 0x34)
    labels = {}
    for raw, expected in ((0, "-127"), (127, "0"), (128, "+1"), (254, "+127")):
        ui.call(formatter, raw << 8, buf)
        value = m.read(buf, 8).split(b"\0", 1)[0].decode()
        assert value == expected, (raw, value)
        labels[str(raw)] = value
    rows = []
    def turn(delta):
        m.pc = panel.panelin.encoder(m.m, panel.profile, 6, delta)
        progressing(panel.settle(3_000_000), f"DCUT turn {delta}")
    # Ordinary turns must cross neutral in both directions without a push.
    for delta in [4] * 12 + [-4] * 24:
        before = m.word(address)
        turn(delta)
        rows.append({"delta": delta, "before": before, "after": m.word(address)})
        print(json.dumps(rows[-1]), flush=True)
        (a.out / "turns.json").write_text(json.dumps(rows, indent=2) + "\n")
        assert (rows[-1]["after"] - before) * delta >= 0, "DCUT reversed a turn"
    assert any(r["after"] > 0x7f00 for r in rows), "positive HP half unreachable"
    assert any(r["after"] < 0x7f00 for r in rows), "negative LP half unreachable"
    assert all((r["after"] - r["before"]) * r["delta"] >= 0 for r in rows), "DCUT reversed a turn"
    # The stock lock table stores unsigned 16-bit words, including HP > 0x7fff.
    tap(19, 3_000_000)
    tap(25, 3_000_000)
    tap(33, 3_000_000)
    assert ui.set_stock(slot, 0, 0xc800)
    assert ui.set_stock(slot, 8, 0xfe00)
    progressing(panel.hold(key(25), 5_000_000), "hold trig 1")
    before = ui.now()[(slot, 0)][0]
    for _ in range(8):
        turn(-4)
    after = ui.now()[(slot, 0)][0]
    assert 0x7f00 < after < before, (before, after)
    progressing(panel.let_go(key(25), 3_000_000), "release trig 1")
    # Existing HP locks on different held steps move from their own values.
    progressing(panel.hold(key(25), 3_000_000), "hold trig 1 for multiple locks")
    progressing(panel.hold(key(33), 3_000_000), "hold trig 9 for multiple locks")
    multiple_before = [ui.now()[(slot, 0)][step] for step in (0, 8)]
    for _ in range(4):
        turn(-8)
    multiple_after = [ui.now()[(slot, 0)][step] for step in (0, 8)]
    assert all(0x7f00 < new < old for old, new in zip(multiple_before, multiple_after))
    assert multiple_before[0] - multiple_after[0] == multiple_before[1] - multiple_after[1]
    progressing(panel.let_go(key(33), 3_000_000), "release trig 9")
    progressing(panel.let_go(key(25), 3_000_000), "release trig 1")
    assert ui.set_stock(slot, 4, 0x1800)  # an existing LP word in the same HP lane
    for neighbor, raw in ((77, 0x2345), (79, 0x7e00)):
        assert ui.set_stock(neighbor, 4, raw)
    before_save = ui.now()
    current = list(ui.now()[(slot, 0)])
    stored, restored = m.alloc(REC * RECS), m.alloc(TABLE_BYTES)
    ui.call(SAVE, stored, ui.tbl)
    ui.call(LOAD, restored, stored)
    saved = ui.maps(bytes(m.read(restored, TABLE_BYTES)))
    assert list(saved[(slot, 0)]) == current, "HP lock changed during stock save/load"
    for neighbor in (77, 79):
        assert saved[(neighbor, 0)] == before_save[(neighbor, 0)], "neighboring stock lock changed during save/load"
    # Exercise the loader's exact accepted boundary on a disposable copy of
    # the serialized table. Pattern LOAD has no authoritative current kit;
    # the exception belongs only to stored ID105 / decoded RAM slot78.
    stored_row = next(i for i in range(RECS) if m.read(stored + REC * i, 2) == bytes([105, 0]))
    edge_words = (0x7fff, 0x8000, 0xfe00, 0xfe01, 0xfffe, 0xffff)
    for step, raw in enumerate(edge_words, 120):
        m.write(stored + REC * stored_row + 2 + 2 * step, struct.pack(">H", raw))
    # Stock ID84 (slot77) must continue skipping a negative word.
    neighbor_row = next(i for i in range(RECS) if m.read(stored + REC * i, 2) == bytes([84, 0]))
    m.write(stored + REC * neighbor_row + 2 + 2 * 120, struct.pack(">H", 0x8000))
    edge_loaded = m.alloc(TABLE_BYTES)
    ui.call(LOAD, edge_loaded, stored)
    edge_map = ui.maps(bytes(m.read(edge_loaded, TABLE_BYTES)))
    loader_rows = [[raw, edge_map[(slot, 0)][step]] for step, raw in enumerate(edge_words, 120)]
    assert [got for _, got in loader_rows] == [0x7fff, 0x8000, 0xfe00, 0xffff, 0xffff, 0xffff]
    assert edge_map[(77, 0)][120] == 0xffff and edge_map[(77, 0)][4] == 0x2345
    from emu_t8_dcut_modulation import run_modulation
    modulation = run_modulation(m, layout, a.stock.read_bytes())
    from emu_t8_dcut_smoothing import run_smoothing
    smoothing = run_smoothing(m, layout, a.stock.read_bytes())
    from emu_t8_dcut_locks import run_lock_eligibility
    lock_eligibility = run_lock_eligibility(m, layout, a.stock.read_bytes())
    panel.screen("dcut-signed")
    assert not m.m.faults, m.m.faults
    report = {"ok": True, "main_sha256": hashlib.sha256(a.main.read_bytes()).hexdigest(), "labels": labels,
              "native_getter": getter_rows, "turns": rows, "held": [before, after],
              "multiple_held": {"before": multiple_before, "after": multiple_after},
              "native_loader": loader_rows, "neighbor_slots_preserved": [77, 79], "saved_lp": current[4],
              "saved_locks": [current[0], current[8]], "faults": len(m.m.faults), "modulation": modulation, "smoothing": smoothing, "lock_eligibility": lock_eligibility}
    (a.out / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print("PASS: signed DCUT physical turns, held trig and unsigned lock save/load")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Exercise the BUG-05, BUG-08 and FR-03 controls on the ColdFire panel snapshot.

Accepts unpacked candidate emulator sections or an existing firmware image.
"""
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
SNAP = HERE.parent.parent / "digikit/out/snapshots/dn2-1.11/ui800M-v014.snap"
# REC is eight bytes into the full stock descriptor. REC+4 is its parameter
# slot (the full record's +12), not a guessed ID->slot mapping.
REC = lambda i: 0x401F7F94 + 60 * i
ENT = lambda i: 0x4243325C + 68 * i


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", required=True, type=pathlib.Path,
                        help="generated emulator section directory or packaged firmware file")
    parser.add_argument("--stock-sections", type=pathlib.Path,
                        default=pathlib.Path(os.environ.get("DT2_SECTIONS", HERE.parent.parent / "sec111")))
    parser.add_argument("--snapshot", default=str(SNAP))
    parser.add_argument("--layout", default=str(HERE.parent / "src/dnfw/mods/waverider_code.json"))
    parser.add_argument("--json", required=True)
    parser.add_argument("--ids", nargs="+", choices=("BUG-05", "BUG-08", "FR-03"))
    args = parser.parse_args()
    wanted = set(args.ids or ("BUG-05", "BUG-08", "FR-03"))
    from emu_encoder_trace import guest
    from emulib.image import differences
    from emulib.machine import Machine
    from emulib.panel import Panel
    from dnfw.cli.files import read_image
    from dnfw.firmware.load import load
    from dnfw.mods import platform
    from dnfw.mnm import machines as MM

    layout = json.loads(pathlib.Path(args.layout).read_text())["layout"]
    required = ("mfx_filter_commit", "smp_machine_commit", "smp_quant", "smp_func_held",
                "smp_knob_d", "smp_knob_at", "smp_knob_seq", "mfx_page_shown")
    missing = [n for n in required if n not in layout]
    if missing:
        raise RuntimeError("BUG-05/FR-03: missing generated symbols: " + ", ".join(missing))
    m = Machine(args.snapshot, syx=os.environ.get("DT2_SYX", str(args.stock_sections.parent / "Digitone_II_OS1.11.syx")),
                digikit=os.environ.get("DNFW_DIGIKIT", str(args.stock_sections.parent / "digikit")))
    stock = (args.stock_sections / "section_3_MAIN_OS.bin").read_bytes()
    snapshot_os = pathlib.Path(args.snapshot + ".section_3_MAIN_OS.bin").read_bytes()
    m.apply([(va, stock[va - 0x40000400:va - 0x40000400 + len(blob)])
             for va, blob in differences(stock, snapshot_os)
             if va + len(blob) <= 0x40000400 + len(stock)])
    if args.build.is_dir():
        new = (args.build / "section_3_MAIN_OS.bin").read_bytes()
    else:
        new = load(read_image(args.build)).container.find(3).unpack()
    m.apply(differences(stock, new))
    for va, blob in platform.runtime(new):
        m.write(va, blob)
    # The restored OS snapshot predates the sampler DDR mirror. smp_boot clears
    # its runtime status there during the panel path, as on the real machine.
    from dnfw.sampler import machines as sampler
    from unicorn import UC_PROT_ALL, UcError
    for page in range(sampler.MIRROR, sampler.MIRROR + sampler.MIRROR_BYTES, 0x100000):
        try:
            m.uc.mem_map(page, 0x100000, UC_PROT_ALL)
        except UcError:
            # A snapshot revision may already map this physical DDR page.
            if not any(start <= page and page + 0xfffff <= end for start, end, _ in m.uc.mem_regions()):
                raise
    m.flush()
    panel = Panel(m, png_dir=str(pathlib.Path(args.json).with_suffix("")) + "_png")
    panel.settle(5_000_000)
    result = []

    def check(item, name, ok, got=None):
        result.append({"id": item, "name": name, "passed": bool(ok), "got": got})
        print(f"{'PASS' if ok else 'FAIL'} {item} {name}: {got}", flush=True)

    def write32(addr, value):
        m.write(addr, struct.pack(">I", value & 0xFFFFFFFF))

    def record_state(rid):
        return {
            "invariant": bytes(m.read(REC(rid), 20)).hex(),  # identity, slot, min/max and default
            "flag": bytes(m.read(REC(rid) + 20, 4)).hex(),
            "type": bytes(m.read(ENT(rid) + 4, 16)).hex(),
            "formatter": m.long(REC(rid) + 0x34),
        }

    def commit(kind, track=0):
        owner = guest(m, 0x4018A97A)
        guest(m, layout["mfx_filter_commit"], owner + 0xF4, track, kind, 1, 1)
        panel.settle(5_000_000)

    def machine(kind):
        owner = guest(m, 0x4018A97A)
        guest(m, layout["smp_machine_commit"], owner + 0xF4, 0, kind, 1, 1)
        panel.settle(5_000_000)

    names = {}
    for code in range(1, 64):
        name = panel.panelin.control_name(m.m, panel.profile, code)
        if name:
            names[name.upper()] = code
    trk = names.get("TRK") or names.get("TRACK")
    if trk is None:
        raise RuntimeError("BUG-05: stock panel exposes no TRK key; track transition check cannot run")
    trk_key = divmod(trk - 1, 8)

    def select(track):
        # Same panel path/numbering as the existing emu_fine_swap.py harness.
        m.pc = panel.panelin.press(m.m, panel.profile, *trk_key)
        panel.settle(1_000_000)
        panel.tap(divmod(24 + track, 8), after=1_000_000)
        m.pc = panel.panelin.release(m.m, panel.profile, *trk_key)
        panel.settle(5_000_000)
        check("BUG-05", f"panel selected track {track + 1}", m.read(0x42431A6C, 1)[0] == track)

    select(0)
    commit(0)
    baseline = {rid: record_state(rid) for rid in (44, 45)}

    def fine_state(rid, where):
        have, reference = record_state(rid), record_state(36)
        check("BUG-05", where + ": fine flag and runtime type",
              have["flag"] == reference["flag"] and have["type"] == reference["type"], have)
        check("BUG-05", where + ": slot/range/default preserved",
              have["invariant"] == baseline[rid]["invariant"], have)
        check("FR-03", where + ": musical/fine formatter installed",
              have["formatter"] != baseline[rid]["formatter"], have["formatter"])

    def restored(where):
        for rid in (44, 45):
            have = record_state(rid)
            check("BUG-05", f"{where}: record {rid} fully restored",
                  have == baseline[rid], have)

    def setter_case(rid, page, old, direction, held, incoming, want, label, fresh=True, events=1, repeats=1):
        # 0.648-t3: EVENTS knob events (each a new smp_knob_seq, as rec.c counts them), each written
        # REPEATS times by the setter; the setter stores what smp_quant returns, as the stock setter does
        sound = m.long(0x800052A0) + 52
        slot = m.long(REC(rid) + 4)
        m.write(sound + 20 + 2 * slot, struct.pack(">H", old))
        write32(layout["mfx_page_shown"], page)
        write32(layout["smp_func_held"], held)
        got = old
        if held and fresh and direction:
            # a turn the other way first, which moves nothing: each case starts its own gesture
            write32(layout["smp_knob_seq"], (m.long(layout["smp_knob_seq"]) + 1) & 0xFFFFFFFF)
            write32(layout["smp_knob_d"], -direction)
            write32(layout["smp_knob_at"], m.long(0x4058E8D4))
            got = guest(m, layout["smp_quant"], sound, slot, old, rid) & 0xFFFF
            m.write(sound + 20 + 2 * slot, struct.pack(">H", got))
        for _ in range(events):
            write32(layout["smp_knob_seq"], (m.long(layout["smp_knob_seq"]) + 1) & 0xFFFFFFFF)
            for _ in range(repeats):
                write32(layout["smp_knob_d"], direction)
                now = m.long(0x4058E8D4)
                write32(layout["smp_knob_at"], now if fresh else now - 151)
                got = guest(m, layout["smp_quant"], sound, slot, incoming, rid) & 0xFFFF
                m.write(sound + 20 + 2 * slot, struct.pack(">H", got))
        check("FR-03" if held else "BUG-05", label, got == want, hex(got))
        write32(layout["smp_func_held"], 0)

    def live_delay_turns(kind, rid, page):
        # The v0.647 setter tests supplied raw words directly. Drive the
        # encoder dispatcher here: a free turn must move the audible ROM row.
        panel.tap(divmod(2 - 1, 8), after=2_000_000)  # SYN, then FLTR page 1
        for _ in range(page + 1):
            panel.tap(divmod(3 - 1, 8), after=2_000_000)
        address = m.long(0x800052A0) + 52 + 20 + 2 * m.long(REC(rid) + 4)
        check("FR-03", f"filter {kind}: DTIM page displayed", m.long(layout["mfx_page_shown"]) == page)

        travel = [0]                                  # 0.648-t4: the detents the knob reported, summed

        def change(direction, func=False):
            before = m.word(address)
            travel[0] = 0
            if func:
                panel.hold(divmod(17 - 1, 8), 2_000_000)
            # From rest the stock encoder absorbs initial detents. Observe
            # the first edit it commits, just as emu_fine_swap.py does.
            for _ in range(48):
                seq = m.long(layout["smp_knob_seq"])
                m.pc = panel.panelin.encoder(m.m, panel.profile, 0, direction)
                panel.settle(200_000)
                if m.long(layout["smp_knob_seq"]) != seq:
                    travel[0] += abs(struct.unpack(">i", m.read(layout["smp_knob_d"], 4))[0])
                if m.word(address) != before:
                    break
            after = m.word(address)
            if func:
                panel.let_go(divmod(17 - 1, 8), 2_000_000)
            return before, after

        # Choose a direction into the range even if the saved sound is at
        # a limit. The second free turn reverses the first one.
        direction = 1 if m.word(address) < 63 << 8 else -1
        for step in (direction, -direction):
            before, after = change(step)
            delta = struct.unpack(">i", m.read(layout["smp_knob_d"], 4))[0]
            want = max(0, min(127 << 8, before + 256 * delta))
            check("FR-03", f"filter {kind}: free turn {step:+d} moves one ROM row per detent",
                  delta * step > 0 and after == want and before != after,
                  {"before": before, "after": after, "detents": delta, "expected": want})
            panel.settle(2_000_000)
            panel.screen(f"delay-{kind}-free-{'up' if step > 0 else 'down'}")
        seq0 = m.long(layout["smp_knob_seq"])
        before, after = change(direction, func=True)
        events = (m.long(layout["smp_knob_seq"]) - seq0) & 0xFFFFFFFF
        detents = travel[0]
        notes = [n << 8 for n in (0, 1, 3, 7, 15, 31, 63, 127)]
        want = (min(n for n in notes if n > before) if direction > 0
                else max(n for n in notes if n < before))
        # 0.648-t4: the first division takes 8 detents of the knob's travel (the stock encoder may report
        # them as one accelerated event), not one
        check("FR-03", f"filter {kind}: FUNC turn reaches the adjacent note division after 8 detents of travel",
              after == want and detents >= 8,
              {"before": before, "after": after, "want": want, "knob events": events, "detents": detents})
        panel.settle(2_000_000)
        panel.screen(f"delay-{kind}-func-snap")

    if "BUG-08" in wanted:
        commit(0)
        old_color = {rid: record_state(rid) for rid in (50, 53, 60)}
        commit(14)
        for rid, slot in ((50, 75), (60, 78)):
            check("BUG-08", f"v2 {rid} retains its independent lock slot", m.long(REC(rid)+4) == slot)
            # T8 adds high-pass above D CUT's preserved 0..127 low-pass half.
            maximum = 0xfe00 if rid == 60 else 0x7f00
            check("BUG-08", f"v2 {rid} accepts the full 8.8 range", m.long(REC(rid)+12) == maximum)
            check("BUG-08", f"v2 {rid} has the integer encoder type", record_state(rid)["type"] == record_state(47)["type"])
        for target in (0, 12, 13):
            commit(target)
            for rid in old_color:
                check("BUG-08", f"v2 -> filter {target} restores record {rid}", record_state(rid) == old_color[rid])
            commit(14)

    if wanted.intersection(("BUG-05", "FR-03")):
        for kind, rid, page in ((13, 44, 1), (12, 45, 0), (14, 44, 1)):
            commit(kind)
            fine_state(rid, f"filter {kind}")
            other = 45 if rid == 44 else 44
            check("BUG-05", f"filter {kind}: other control fully restored",
                  record_state(other) == baseline[other], record_state(other))
            # 0.648-t3: FUNC moves a division per 16 detents, the first after 8 (owner's v0.642 rule)
            cases = (
                (0x1F00, 1, 1, 0x2000, 0x1F00, "FUNC up: one detent stays at 1/8", True, 1, 1),
                (0x1F00, 1, 1, 0x2000, 0x1F00, "FUNC up: seven detents stay at 1/8", True, 7, 1),
                (0x1F00, 1, 1, 0x2000, 0x3F00, "FUNC up: eight detents reach 1/4", True, 8, 1),
                (0x1F00, 1, 1, 0x2000, 0x7F00, "FUNC up: 24 detents reach 1/2", True, 24, 1),
                (0x3F00, -1, 1, 0x3E00, 0x1F00, "FUNC down: eight detents reach 1/8", True, 8, 1),
                (0x1F00, 1, 1, 0x2000, 0x1F00, "FUNC: a detent written 8 times moves nothing", True, 1, 8),
                (0x1F00, 1, 1, 0x2000, 0x3F00, "FUNC: 8 detents written twice each reach 1/4, not 1/2", True, 8, 2),
                (0x0380, 1, 0, 0x0381, 0x0381, "no FUNC keeps fine value", True, 1, 1),
                (0x0380, 1, 1, 0x0381, 0x0381, "stale FUNC turn passes through", False, 1, 1),
                (0x0380, 0, 1, 0x0381, 0x0381, "zero-direction FUNC passes through", True, 1, 1),
            )
            for old, direction, held, incoming, want, label, fresh, events, repeats in cases:
                setter_case(rid, page, old, direction, held, incoming, want, f"filter {kind}: {label}", fresh,
                            events, repeats)
            if "FR-03" in wanted:
                live_delay_turns(kind, rid, page)

    if "BUG-05" in wanted:
        # Both fine-control transitions must restore stock descriptors, not merely
        # one Multi-Mode transition. Names may intentionally differ; these fields may not.
        for kind in range(12):  # stock filters 0..5; other MnM effects 6..11
            commit(13)
            commit(kind)
            restored(f"F+D -> filter {kind}")
            commit(12)
            commit(kind)
            restored(f"DLY -> filter {kind}")

    if wanted.intersection(("BUG-05", "FR-03")):
        # Real panel track changes: an inactive stock-filter track must not undo the
        # active delay's descriptor; selecting it must restore that descriptor.
        commit(13, 0)
        commit(0, 1)
        fine_state(44, "active track 1 after inactive track 2 filter edit")
        select(1)
        restored("selected stock-filter track 2")
        select(0)
        fine_state(44, "selected delay track 1 again")

        # Use the already-established MACHINE SEL commit wrapper. Reapply each
        # filter after machine selection because a real machine change may reset it.
        for ty in (1, 5, 8, MM.TYPES[0]):  # stock, PERC, ONESHOT, Monomachine
            machine(ty)
            for filt in (0, 13):
                commit(filt)
                if filt == 13:
                    fine_state(44, f"machine {ty}, F+D")
                else:
                    restored(f"machine {ty}, stock filter")
                for held, direction, fresh, label in (
                    (0, 1, True, "no FUNC"),
                    (1, 1, False, "stale FUNC"),
                    (1, 0, True, "zero-direction FUNC"),
                ):
                    setter_case(44, 1, 0x0380, direction, held, 0x0381, 0x0381,
                                f"machine {ty}, filter {filt}: {label} keeps incoming value", fresh)
        commit(0)
        restored("final stock filter")
    faults = getattr(m.m, "faults", [])
    for item in sorted(wanted):
        check(item, "no ColdFire faults", not faults, str(faults[:3]))
    if args.ids:
        result = [row for row in result if row["id"] in args.ids]
    report = {"results": result, "failed_ids": sorted({r["id"] for r in result if not r["passed"]}),
              "scope": "ColdFire panel, descriptor transitions and parameter setters. Companion probes exercise sequencer lock delivery and wet SHARC output."}
    path = pathlib.Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2))
    return 1 if report["failed_ids"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

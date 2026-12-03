"""Measure physical SRC encoder reports and check both REPITCH parameter pages."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
from types import SimpleNamespace

from emu_v0647_locks import prepare
from emu_slides_paths import Paths, key
from dnfw.sampler import machines


def check_turns(args, layout):
    from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE, m68k_const as K

    machine, panel = prepare(SimpleNamespace(stock=args.stock, main=args.main,
                                             snapshot=args.snapshot, png_dir=args.out))
    ui = Paths(machine, panel, layout, lambda *unused: None, {})
    owner = ui.call(0x4018A97A)
    sound = machine.long(0x800052A0) + 52
    checks, trace = {}, []
    faults = len(machine.m.faults)
    setter_records = []
    count_writes = []
    stock_dispatch = []

    def setter(uc, address, size, unused):
        sp = uc.reg_read(K.UC_M68K_REG_A7)
        if machine.long(sp + 4) == sound:
            setter_records.append(machine.long(sp + 16))

    machine.uc.hook_add(UC_HOOK_CODE, setter, begin=layout["smp_quant"], end=layout["smp_quant"])
    def count_write(uc, access, addr, size, value, unused):
        count_writes.append(value)

    def dispatch(uc, address, size, unused):
        sp = uc.reg_read(K.UC_M68K_REG_A7)
        event = machine.long(sp + 8)
        stock_dispatch.append(struct.unpack(">ii", machine.read(event + 12, 8)))

    count_address = layout["smp_knob_d"]
    machine.uc.hook_add(UC_HOOK_MEM_WRITE, count_write, begin=count_address, end=count_address + 3)
    machine.uc.hook_add(UC_HOOK_CODE, dispatch, begin=0x4002c55c, end=0x4002c55c)
    machine.flush()

    def turn(index, delta):
        setter_records.clear()
        count_writes.clear()
        stock_dispatch.clear()
        machine.pc = panel.panelin.encoder(machine.m, panel.profile, index, delta)
        panel.settle(3_000_000)
        received = struct.unpack(">i", machine.read(layout["smp_knob_d"], 4))[0]
        return received if count_writes else None, list(setter_records)

    def tap(code):
        panel.tap(key(code), after=4_000_000)

    checks["REPITCH SRC mapping matches OS 1.17 appendix A.2.4"] = [
        entry[0] for entry in machines.PAGES["REPITCH"]
    ] == [0, 254, 0, 256, 239, 258, 240, 241]

    def value(record):
        return machine.word(sound + 20 + 2 * machines.RECORDS[record][0])

    for name in args.machines:
        tap(3)
        ui.call(layout["smp_machine_commit"], owner + 0xf4, 0, machines.TYPE_OF[name], 1, 1)
        tap(2)
        for page in range(1, 3):
            for record, _, _ in machines.PAGES[name]:
                if record:
                    slot = machines.RECORDS[record][0]
                    fixture_value = 8 if record == machines.SAMP_REC else 48
                    machine.write(sound + 20 + 2 * slot, struct.pack(">H", fixture_value << 8))
            if page == 2:
                tap(2)
            for enc, (record, short, _) in enumerate(machines.PAGES[name]):
                case = f"{name} SRC {page} {'ABCDEFGH'[enc]} {short}"
                if record == machines.SAMP_REC:
                    original = value(record)
                    turn(enc, 1)
                    opened = machine.long(layout["smp_lst_open"])
                    at_open = value(record)
                    turns = []
                    for count in (8, -1, -1, -1, 1):
                        effective, _ = turn(enc, count)
                        turns.append((effective, value(record)))
                    actual = [v - original for _, v in turns]
                    checks[case] = bool(opened and at_open == original
                                        and actual == [4*256, 3*256, 3*256, 2*256, 3*256])
                    tap(12)
                    checks[case + " cancel"] = not machine.long(layout["smp_lst_open"]) and value(record) == original
                    trace.append([case, original, at_open, turns])
                else:
                    initial = value(record) if record else None
                    seen = []
                    effective = []
                    reports = 12 if record == machines.BARS_REC else 5
                    for _ in range(reports if name == "REPITCH" and record else 1):
                        delta, edits = turn(enc, 8)
                        effective.append(delta)
                        seen.extend(edits)
                    expected = 4 if record and 1 <= enc <= 6 else 8
                    checks[case + " counts"] = all(d == expected for d in effective)
                    # REPITCH has two genuinely empty knobs. Every other knob must
                    # dispatch to its own OS record and visibly change its sound value.
                    if name == "REPITCH":
                        checks[case + " binding"] = (record in seen and value(record) != initial
                                                     if record else not seen)
                    trace.append([case, initial, value(record) if record else None, effective, seen])
            panel.screen(f"{name.lower()}-src-{page}")
        slow_record, slow_name, _ = machines.PAGES[name][4]
        indexed = name in ("GRID", "SLICE")
        slot = machines.RECORDS[slow_record][0]
        machine.write(sound + 20 + 2 * slot, struct.pack(">H", 0x7e00 if indexed else 48 << 8))
        for direction in (1, -1):
            start = value(slow_record)
            points = []
            for _ in range(48):
                delivered, ids = turn(4, 2 * direction)
                points.append((delivered, value(slow_record), ids))
                if points[-1][1] != start:
                    break
            case = f"{name} {slow_name} slow {2 * direction:+} counts"
            end = points[-1][1]
            checks[case] = (all(delta == 2 * direction for delta, _, _ in points)
                            and direction * (end - start) > 0 and slow_record in points[-1][2])
            if indexed:
                checks[case + " adjacent slices 63/64"] = (
                    (start, end) == ((0x7e00, 0x7f00) if direction > 0 else (0x7f00, 0x7e00)))
            trace.append([case, start, points])
        if name == "WERP":
            play_slot = machines.RECORDS[machines.PLAY_REC][0]
            machine.write(sound + 20 + 2 * play_slot, struct.pack(">H", 32 << 8))
            for direction, initial_zone in ((1, 1), (-1, 2)):
                start = value(machines.PLAY_REC) >> 13
                moves = []
                for _ in range(48):
                    delivered, ids = turn(1, 2 * direction)
                    zone = value(machines.PLAY_REC) >> 13
                    moves.append((delivered, zone, ids))
                    if zone != start:
                        break
                case = f"WERP PLAY slow {2 * direction:+} moves one displayed mode"
                checks[case] = (start == initial_zone and zone == initial_zone + direction
                                and all(count == 2 * direction for count, _, _ in moves)
                                and machines.PLAY_REC in moves[-1][2])
                trace.append([case, start, moves])
        if name == "REPITCH":
            for modifier, label in ((17, "FUNC"), (45, "pushed E")):
                panel.hold(key(modifier), 2_000_000)
                received, _ = turn(4, 8)
                panel.let_go(key(modifier), after=2_000_000)
                checks[f"REPITCH {label} keeps full travel"] = received == 8
            # Stock FLTR briefly owns input during the change of page. The
            # lock regression likewise waits for the active parameter page.
            ui.tap(3)
            reports = []
            for _ in range(6):
                received, ids = turn(4, -8)
                reports.append([received, list(stock_dispatch), ids])
            case = "FLTR FREQ keeps full travel on a REPITCH track"
            checks[case] = (all((5, -8) in dispatches for _, dispatches, _ in reports)
                            and any(36 in ids for _, _, ids in reports))
            trace.append([case, reports])
        print(name, sum(checks.values()), "/", len(checks), flush=True)
        for label, valid in checks.items():
            if not valid and label.startswith(name + " "):
                print("  FAIL", label, flush=True)
    checks["no new CPU faults"] = len(machine.m.faults) == faults
    return checks, trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key_name in ("stock", "main", "layout", "snapshot", "out"):
        parser.add_argument("--" + key_name, type=Path, required=True)
    parser.add_argument("--machines", nargs="+", default=list(machines.PAGES), choices=machines.PAGES)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    layout_json = json.loads(args.layout.read_text())
    checks, trace = check_turns(args, layout_json.get("layout", layout_json))
    passed = all(checks.values())
    report = dict(passed=passed, main_sha256=hashlib.sha256(args.main.read_bytes()).hexdigest(),
                  checks=checks, trace=trace)
    (args.out / "src-turns.json").write_text(json.dumps(report, indent=2) + "\n")
    print("PASS" if passed else "FAIL", [k for k, v in checks.items() if not v], flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

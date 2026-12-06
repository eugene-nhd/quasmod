"""Physical UART regressions for sampler PLAY and untouched factory knob input.

These checks measure packet delivery and stored values in the emulator. They do
not claim a physical shaft-to-display latency measurement on the instrument.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
from types import SimpleNamespace

from emu_digitakt_src_turns import check_turns
from emu_v0647_locks import prepare
from emu_slides_paths import Paths, key
from dnfw.sampler import machines


def native_delivery(args, layout):
    from unicorn import UC_HOOK_CODE, m68k_const as K

    m, panel = prepare(SimpleNamespace(stock=args.stock, main=args.main,
                                       snapshot=args.snapshot, png_dir=args.out))
    ui = Paths(m, panel, layout, lambda *unused: None, {})
    owner = ui.call(0x4018A97A)
    sound = m.long(0x800052A0) + 52
    dispatched, checks, trace = [], {}, []
    faults_before = len(m.m.faults)

    def dispatch(uc, address, size, unused):
        event = m.long(uc.reg_read(K.UC_M68K_REG_A7) + 8)
        dispatched.append(struct.unpack(">ii", m.read(event + 12, 8)))

    m.uc.hook_add(UC_HOOK_CODE, dispatch, begin=0x4002C55C, end=0x4002C55C)
    m.flush()
    # A stock track's filter and AMP pages, plus the two imported engine
    # families, must receive the original signed packet on every A..H knob.
    for label, machine_type, page in (("stock FLTR", 0, 3), ("stock AMP", 0, 4),
                                       ("Machinedrum SRC", 5, 2), ("Monomachine SID SRC", 6, 2)):
        panel.tap(key(3), after=3_000_000)
        ui.call(layout["smp_machine_commit"], owner + 0xf4, 0, machine_type, 1, 1)
        # SRC first makes the destination page independent of the prior page.
        panel.tap(key(2), after=3_000_000)
        if page != 2:
            panel.tap(key(page), after=4_000_000)
        for enc in range(8):
            rows = []
            for count in (2, 8, -2, -8):
                dispatched.clear()
                before = list(struct.unpack(">101H", m.read(sound + 20, 202)))
                m.pc = panel.panelin.encoder(m.m, panel.profile, enc, count)
                panel.settle(3_000_000)
                after = list(struct.unpack(">101H", m.read(sound + 20, 202)))
                rows.append(dict(count=count, delivered=list(dispatched),
                                 edits=[[n, a, b] for n, (a, b) in enumerate(zip(before, after)) if a != b]))
            checks[f"{label} {'ABCDEFGH'[enc]} keeps native slow/fast/reverse packets"] = all(
                (enc + 1, row["count"]) in row["delivered"] for row in rows)
            trace.append([label, enc, rows])
        print(label, sum(checks.values()), "/", len(checks), flush=True)
    faults = len(m.m.faults) - faults_before
    checks["native controls introduce no CPU faults"] = faults == 0
    return checks, trace, faults


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stock", "main", "snapshot", "layout", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--machines", nargs="+", choices=machines.PAGES, default=list(machines.PAGES))
    subset = parser.add_mutually_exclusive_group()
    subset.add_argument("--controls-only", action="store_true")
    subset.add_argument("--play-only", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    spec = json.loads(args.layout.read_text())
    layout = spec.get("layout", spec)
    checks, trace, faults = {}, {}, {}
    want_native = not args.play_only
    if not args.controls_only:
        args.play_only = True
        play_stats = {}
        checks, trace["play"] = check_turns(args, layout, play_stats)
        faults["play"] = play_stats["faults"]
    if want_native:
        native, trace["native"], faults["native"] = native_delivery(args, layout)
        checks.update(native)
    ok = all(checks.values())
    report = dict(ok=ok, main_sha256=hashlib.sha256(args.main.read_bytes()).hexdigest(),
                  faults=sum(faults.values()), faults_by_stage=faults,
                  casecounts=dict(total=len(checks), passed=sum(checks.values())),
                  checks=checks, trace=trace)
    (args.out / "encoders.json").write_text(json.dumps(report, indent=2) + "\n")
    print("PASS" if ok else "FAIL", [name for name, valid in checks.items() if not valid], flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Exercise RC7 machine changes and for every model cancel a real front-panel machine selector."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


# Independent release inventory. New or missing entries invalidate this matrix at startup.
MODELS = (
    "FM Tone", "WaveTone", "FM Drum", "Swarmer", "MIDI",
    "TRX-BD", "TRX-B2", "TRX-SD", "TRX-XT", "TRX-CP", "TRX-RS", "TRX-CB", "TRX-CH",
    "TRX-OH", "TRX-CY", "TRX-MA", "TRX-CL", "TRX-XC", "TRX-S2",
    "EFM-BD", "EFM-SD", "EFM-XT", "EFM-CP", "EFM-RS", "EFM-CB", "EFM-HH", "EFM-CY",
    "GND-SN", "GND-NS", "GND-IM", "PI-BD", "PI-SD", "PI-MT", "PI-ML", "PI-MA", "PI-RS",
    "PI-RC", "PI-CC", "PI-HH", "SID 6581", "DPRO-WAVE", "DPRO-DDRW", "DPRO-DENS", "VO-6",
    "FM+STAT", "FM+PAR", "FM+DYN", "ONESHOT", "WERP", "STRETCH", "REPITCH", "GRID", "SLICE", "FX",
)
SUITE = "matrix-machines-menus"


def transition_id(source, target):
    return f"commit/{source}/{target}"


def expected_case_ids():
    return ([transition_id(a, b) for a in MODELS for b in MODELS]
            + [f"menu/{name}" for name in MODELS])


def require(check, message):
    if not check:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Bench:
    def __init__(self, args, snapshot):
        from emu_coupled import Coupled, SENTINEL
        from emu_fine_seq import KIT, STRIDE
        from emulib.live_record_machine import MACHINE_TYPES, select_machine
        from dnfw.sampler import machines as sampler
        from dnfw.md import machines as drums
        from dnfw.perc import machines as perc

        self.c = Coupled(str(args.build), str(snapshot), os.environ["DT2_SYX"], dsp=False)
        self.sentinel = SENTINEL
        self.layout = json.loads((args.source / "src/dnfw/mods/waverider_code.json").read_bytes())["layout"]
        self.kit_pointer = KIT
        self.stride = STRIDE
        self.machine_types = MACHINE_TYPES
        self.select = select_machine
        self.samplers = sampler.TYPE_OF
        self.sample_offset = 20 + 2 * sampler.RECORDS[sampler.SAMP_REC][0]
        self.drums = drums.NAMES
        self.drum_offset = 20 + 2 * perc.TYPE_REC[1]
        require(set(MODELS) == set(MACHINE_TYPES), "release model inventory changed")
        self.root = self.call(0x4018A97A) + 0xF4

    def call(self, func, *args):
        value, stop = self.c.call(func, *args)
        require(stop == self.sentinel, f"firmware call {func:#x} stopped at {stop:#x}")
        return value

    def sound(self, track):
        return self.c.long(self.kit_pointer) + 52 + self.stride * track

    def other_tracks(self, track):
        data = self.c.read(self.sound(0), 16 * self.stride)
        return data[:track * self.stride] + data[(track + 1) * self.stride:]

    def identity(self, track, name):
        address = self.sound(track)
        actual = self.c.read(address + 0xDE, 1)[0]
        expected = self.machine_types[name]
        require(actual == expected, f"track {track + 1} stores type {actual}, expected {expected}")
        # This is the model getter used to mark the current machine in the menu.
        marked = self.call(0x4003134E, self.root, track)
        require(marked == expected, f"machine selector marks type {marked}, expected {expected}")
        if name in self.drums:
            value = self.c.machine.word(address + self.drum_offset)
            index = ((value >> 8) * len(self.drums)) >> 7
            require(self.drums[index] == name, f"track {track + 1} stores drum {self.drums[index]}")
        return actual

    def transition(self, source, target, track, sample):
        faults = len(self.c.faults())
        others = self.other_tracks(track)
        self.select(self.c, self.layout, track, source)
        self.identity(track, source)
        preserve = source in self.samplers and target in self.samplers
        if preserve:
            self.call(self.layout["smp_set_samp"], track, sample)
            require(self.c.machine.word(self.sound(track) + self.sample_offset) == sample << 8,
                    "source sample did not latch")
        if target in self.samplers:
            # select_machine seeds slot four for live recording. Use the same commit
            # directly here so a dropped assignment cannot be hidden by that fixture.
            self.call(self.layout["smp_machine_commit"], self.root, track,
                      self.machine_types[target], 1, 1)
        else:
            self.select(self.c, self.layout, track, target)
        kind = self.identity(track, target)
        require(others == self.other_tracks(track), "a different track's sound changed")
        if preserve:
            require(self.c.machine.word(self.sound(track) + self.sample_offset) == sample << 8,
                    f"sample {sample} was lost during the machine change")
        require(len(self.c.faults()) == faults, "new ColdFire fault while changing machine")
        row = {"ok": True, "track": track + 1, "selected_type": kind}
        if preserve:
            row["preserved_sample"] = sample
        return row


def snapshot_for_menus(args, temp):
    sidecar = Path(str(args.snapshot) + ".section_3_MAIN_OS.bin")
    candidate = (args.build / "section_3_MAIN_OS.bin").read_bytes()
    if sidecar.is_file() and sidecar.read_bytes() == candidate:
        return args.snapshot
    # Machine selector rows are allocated at boot. A patched stock UI snapshot still
    # has the old rows and cannot verify the marker and cursor for the added machines.
    snap = temp / "rc7-menu.snap"
    metadata = temp / "boot.json"
    command = [sys.executable, str(args.source / "scripts/emu_machine_boot.py"),
               "--build", str(args.build), "--stock", os.environ["DT2_MAIN_IMG"],
               "--digikit", os.environ["DNFW_DIGIKIT"],
               "--snapshot", str(args.snapshot.parent / "boot400M.snap"), "--types", "0",
               "--out", str(snap), "--json", str(metadata)]
    subprocess.run(command, check=True)
    require(json.loads(metadata.read_text()).get("ok") is True, "machine-selector boot did not pass")
    require(Path(str(snap) + ".section_3_MAIN_OS.bin").read_bytes() == candidate,
            "machine-selector snapshot is from a different OS")
    return snap


class PanelTour:
    def __init__(self, bench):
        from emu_machine_sweep import ACTIVE, FLTR, FUNC, SRC
        from emulib.panel import DOWN, LEFT, NO, RIGHT
        from unicorn import UC_HOOK_CODE, m68k_const

        self.bench = bench
        self.track = bench.c.read(ACTIVE, 1)[0]
        self.panel = bench.c.panel
        self.fltr, self.func, self.src = FLTR, FUNC, SRC
        self.down, self.left, self.no, self.right = DOWN, LEFT, NO, RIGHT
        self.markers = []

        def selector_open(uc, address, size, user):
            # The menu stores the raw getter result at view+412 on open.
            self.markers.append((uc.reg_read(m68k_const.UC_M68K_REG_A3),
                                 uc.reg_read(m68k_const.UC_M68K_REG_D0)))

        bench.c.uc.hook_add(UC_HOOK_CODE, selector_open, begin=0x4005A9CE, end=0x4005A9CE)
        bench.c.machine.flush()
        self.panel.settle(10_000_000)

    def frame(self, previous):
        require(self.panel.frames() > previous, "gesture produced no OLED frame")
        buffer = bytes(self.panel.capture.frames[-1])
        require(len(buffer) == 1024 and any(buffer) and any(v != 255 for v in buffer), "invalid OLED frame")
        # The first eight rows can show a transient title, tempo or meter. All
        # seven remaining OLED bands, including the selection cursor, enter the hash.
        return digest(bytes(value for offset, value in enumerate(buffer) if offset % 8 != 7))

    def tap(self, key):
        previous = self.panel.frames()
        self.panel.tap(key, after=3_000_000)
        return self.frame(previous)

    def scenario(self, name):
        b, track = self.bench, self.track
        faults = len(b.c.faults())
        b.select(b.c, b.layout, track, name)
        b.identity(track, name)
        self.tap(self.fltr)
        src = self.tap(self.src)
        previous = self.panel.frames()
        self.markers.clear()
        self.panel.hold(self.func, 2_000_000)
        self.panel.tap(self.src, after=2_000_000)
        self.panel.let_go(self.func, after=3_000_000)
        menu = self.frame(previous)
        require(self.markers, "machine-selector open handler did not run")
        view, marked = self.markers[-1]
        require(marked == b.machine_types[name] and b.c.long(view + 412) == marked,
                f"hardware menu marked the wrong machine ({marked})")
        sounds = b.c.read(b.sound(0), 16 * b.stride)
        right = self.tap(self.right)
        down = self.tap(self.down)
        left = self.tap(self.left)
        closed = self.tap(self.no)
        require(src != menu and right != menu and left != down, "selector or column did not change")
        if name != "MIDI":
            require(right != down, "filter list cursor did not move")
        require(closed != menu and closed != left, "NO did not leave the machine selector")
        # Reenter SRC via FLTR. Its stable parameter area must match the frame
        # reached by NO. This also detects cancellation into the wrong parent.
        self.tap(self.fltr)
        reopened = self.tap(self.src)
        require(closed == src or closed == reopened, "cancel did not restore SRC")
        require(b.c.read(b.sound(0), 16 * b.stride) == sounds, "cancel altered a track's sound")
        b.identity(track, name)
        require(len(b.c.faults()) == faults, "new ColdFire fault during menu navigation")
        return {"ok": True, "track": track + 1, "marked_type": marked,
                "source": src, "selector": menu, "filter": right,
                "filter_down": down, "selector_return": left, "cancel": closed, "source_reopen": reopened}


def record(cases, name, function, *args):
    try:
        cases[name] = function(*args)
    except (Exception, SystemExit) as exc:
        cases[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        print(f"FAIL {name}: {exc}", flush=True)
    return cases[name]["ok"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "build", "snapshot", "image", "json"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    ids = expected_case_ids()
    cases = {}
    report = {"schema": 1, "suite": SUITE, "run_id": os.environ.get("RUN_ID", "local"), "cases": cases}
    try:
        for name in ("source", "build", "snapshot", "image", "json"):
            setattr(args, name, getattr(args, name).resolve())
        report["firmware_sha256"] = digest(args.image.read_bytes())
        sys.path[:0] = [str(args.source / "src"), str(args.source / "scripts")]
        os.environ.setdefault("DT2_MAIN_IMG", str(Path(os.environ["DT2_SECTIONS"]) / "section_3_MAIN_OS.bin"))
        os.environ["DNFW_SCRIPTS"] = str(args.source / "scripts")
        from dnfw.cli.files import read_image
        from dnfw.firmware.load import load
        embedded = load(read_image(args.image)).container.find(3).unpack()
        require(embedded == (args.build / "section_3_MAIN_OS.bin").read_bytes(),
                "unpacked test OS differs from the supplied SysEx")
        report["main_sha256"] = digest(embedded)
        # Transition and panel setup are independent. A dependency failure in
        # either lane must leave explicit failed cases and let the other lane run.
        try:
            bench = Bench(args, args.snapshot)
            for index, source in enumerate(MODELS):
                for j, target in enumerate(MODELS):
                    track = (index + j) % 16
                    sample = 1 + ((index * len(MODELS) + j) % 100)
                    record(cases, transition_id(source, target), bench.transition, source, target, track, sample)
                print(f"machine transitions {index + 1}/{len(MODELS)}", flush=True)
        except (Exception, SystemExit) as exc:
            report["transition_error"] = str(exc)
            for case in ids:
                if case.startswith("commit/"):
                    cases.setdefault(case, {"ok": False, "error": f"transition setup: {exc}"})
        try:
            with tempfile.TemporaryDirectory(prefix="rc7-menu-") as folder:
                snap = snapshot_for_menus(args, Path(folder))
                tour = None
                for model in MODELS:
                    def visit():
                        nonlocal tour
                        if tour is None:
                            tour = PanelTour(Bench(args, snap))
                        return tour.scenario(model)
                    good = record(cases, f"menu/{model}", visit)
                    if not good:
                        tour = None
                    print(f"menu {model}: {'PASS' if good else 'FAIL'}", flush=True)
        except (Exception, SystemExit) as exc:
            report["menu_error"] = str(exc)
            for model in MODELS:
                cases.setdefault(f"menu/{model}", {"ok": False, "error": f"panel setup: {exc}"})
    except (Exception, SystemExit) as exc:
        report["error"] = str(exc)
    for case in ids:
        cases.setdefault(case, {"ok": False, "error": report.get("error", "case was not executed")})
    good = set(cases) == set(ids) and all(item["ok"] is True for item in cases.values())
    report["ok"] = good
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(report, indent=1) + "\n")
    print(f"{SUITE}: {sum(item['ok'] for item in cases.values())}/{len(ids)} passed", flush=True)
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())

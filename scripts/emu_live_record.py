"""Record a live note, stop, then check its real outbound voice triggers on playback."""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dnfw.cli.files import read_image
from dnfw.firmware.load import load
from emu_coupled import Coupled, SENTINEL
from emu_fine_seq import PAT_LENGTH, SEQ_PATTERN, TRACK_CUR, UI_TRACK
from emu_slides_paths import APP, CUR_A, PLAY, RECORD, STEP_KEY, STOP, key
from emulib.live_record_machine import AUDIO_MACHINES, select_machine

TRACK = 3                     # empty track 4 in the stock gate snapshot
RECORDER = 0x446478C8
GRID_ENABLED = 0x40055CCA
LIVE_ENABLED = 0x40055DEC
NOTE_ON_MASK = 34
FRAME_VOICE_TRACKS = 0xA5A


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def run_case(build, stock, snapshot, machine, keyboard, outdir, layout=None):
    c = Coupled(str(build), str(snapshot), str(stock), png_dir=str(outdir), dsp=False)
    if layout is None:
        layout = (json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())["layout"]
                  if c.sec3 != c.stock3 else {})
    def call(fn, *args):
        result, pc = c.call(fn, *args)
        require(pc == SENTINEL, f"{machine}: guest call {fn:#x} stopped at {pc:#x}")
        return result

    def periods(n):
        require(c.periods(n, ui=7000), f"{machine}: CPU halted: {c.halt}")

    masks = [0] * 8
    def edge(code, down):
        channel, bit = key(code)
        if down:
            masks[channel] |= 1 << bit
        else:
            masks[channel] &= ~(1 << bit)
        # Each UART message replaces a whole row. REC and PLAY share row 2.
        c.machine.pc = c.panel.panelin.buttons(c.machine.m, c.panel.profile, channel, masks[channel])
        c.panel.settle(1_500_000 if down else 2_000_000)
        periods(3)

    def tap(code):
        edge(code, True)
        edge(code, False)

    model = call(CUR_A, call(APP))
    track = call(0x4003B2EA, model, TRACK)
    flags = call(c.long(c.long(track) + 40), track)
    count = call(0x4004F896, track) & 0xffff
    require(count >= 2, f"{machine}: incomplete track")
    recorder = c.long(RECORDER)

    def note_steps():
        return [i for i, (word,) in enumerate(struct.iter_unpack(">H", c.read(flags, count * 2)))
                if word & 1]

    edge(16, True)
    tap(STEP_KEY + TRACK)
    edge(16, False)
    require(c.read(UI_TRACK, 1)[0] == TRACK, f"{machine}: active track mismatch")
    machine_type = select_machine(c, layout, TRACK, machine)
    # Only the loop length is shortened; note flags and locks are created by panel input.
    pattern = c.long(SEQ_PATTERN)
    c.poke(pattern + PAT_LENGTH, struct.pack(">H", 2))
    if keyboard:
        tap(18)
    tap(2)
    require(not note_steps(), f"{machine}: test track must begin empty")
    require(not call(LIVE_ENABLED, recorder) & 255, f"{machine}: recording already active")

    edge(RECORD, True)
    edge(PLAY, True)
    edge(PLAY, False)
    edge(RECORD, False)
    require(call(LIVE_ENABLED, recorder) & 255 and not call(GRID_ENABLED, recorder) & 255,
            f"{machine}: REC + PLAY did not enter live recording")
    for _ in range(600):
        periods(1)
        if c.read(TRACK_CUR + TRACK, 1)[0] == 1:
            break
    else:
        raise RuntimeError(f"{machine}: playhead did not reach step 2 while recording")
    periods(18)
    # A different pad than the selected track makes keyboard routing observable.
    pad = STEP_KEY + (5 if keyboard else TRACK)
    edge(pad, True)
    periods(60)
    edge(pad, False)
    placed = note_steps()
    require(len(placed) == 1 and placed[0] < 2, f"{machine}: expected one recorded note, got {placed}")
    tap(STOP)
    require(note_steps() == placed, f"{machine}: STOP lost the recorded note")
    require(not call(LIVE_ENABLED, recorder) & 255, f"{machine}: transport is still recording")

    # No keys or encoder input after PLAY until playback is observed. A voice's
    # owner can stay assigned after note-off; its route alone proves nothing.
    tap(PLAY)
    onsets = []
    cursors = set()
    for period in range(1800):
        periods(1)
        cursor = c.read(TRACK_CUR + TRACK, 1)[0]
        cursors.add(cursor)
        trig = struct.unpack_from(">H", c.last_frame, NOTE_ON_MASK)[0]
        if trig:
            owners = struct.unpack_from(">16H", c.last_frame, FRAME_VOICE_TRACKS)
            voices = [v for v, t in enumerate(owners) if t == TRACK and trig & (1 << v)]
            if voices:
                onsets.append({"period": period, "step": cursor, "voices": voices})
                if len(onsets) >= 2 and len(cursors) > 1:
                    break
    tap(STOP)
    require(len(onsets) >= 2 and len(cursors) > 1,
            f"{machine}: recorded step {placed} did not retrigger its own routed voice: {onsets}")
    require(all(onset["step"] == placed[0] for onset in onsets),
            f"{machine}: note-on at the wrong sequencer step: {placed} vs {onsets}")
    require(onsets[-1]["period"] - onsets[0]["period"] > 30,
            f"{machine}: duplicate onsets inside one step: {onsets}")
    require(note_steps() == placed and not c.faults() and not c.halt,
            f"{machine}: changed pattern or CPU fault during replay: {c.faults()} {c.halt}")
    return {"machine": machine, "type": machine_type, "keyboard": keyboard, "passed": True,
            "stored_step": placed[0], "onsets": onsets}


def machine_case(build, stock, snapshot, machine, keyboard, outdir, automation):
    row = run_case(build, stock, snapshot, machine, keyboard, outdir)
    if automation:
        from emulib.live_record_automation import observe_machine_automation
        observed = observe_machine_automation(build, stock, snapshot, outdir / "automation", machine)
        require(observed.get("passed") is True, f"{machine}: automation failed: {observed}")
        row["automation"] = observed
    return row


def note_matrix(args, names, output):
    rows = []
    progress = args.json.with_suffix(".progress.jsonl")
    progress.write_text("")
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        pending = {
            pool.submit(machine_case, args.build, args.stock, args.snapshot, name, keyboard,
                        output / (name + ("-keyboard" if keyboard else "")), not args.notes_only and not keyboard): (i, name, keyboard)
            for i, (name, keyboard) in enumerate(names)
        }
        for future in as_completed(pending):
            i, name, keyboard = pending[future]
            try:
                row = future.result()
                print(f"PASS {name} (keyboard={keyboard}): step {row['stored_step']+1}, {len(row['onsets'])} playback triggers", flush=True)
            except Exception as exc:
                row = {"machine": name, "keyboard": keyboard, "passed": False, "error": str(exc)}
                print(f"FAIL {name} (keyboard={keyboard}): {exc}", flush=True)
            with progress.open("a") as log:
                log.write(json.dumps(row, separators=(",", ":")) + "\n")
            rows.append((i, row))
    return [row for _, row in sorted(rows)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("build", "stock", "snapshot", "json"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--machine", choices=AUDIO_MACHINES, action="append")
    parser.add_argument("--keyboard", action="store_true", help="Use keyboard mode for the selected machines")
    parser.add_argument("--notes-only", action="store_true", help="Skip automation, external MIDI and FX controls")
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=os.environ.get("DNFW_LIVE_RECORD_JOBS", "1"))
    args = parser.parse_args()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    output = args.json.parent / (args.json.stem + "-artifacts")
    image = read_image(args.build)
    main_bytes = load(image).container.find(3).unpack()
    report = {"image_sha256": hashlib.sha256(image).hexdigest(),
              "main_sha256": hashlib.sha256(main_bytes).hexdigest(), "cases": [], "passed": False}
    try:
        names = [(name, args.keyboard) for name in (args.machine or AUDIO_MACHINES)]
        if not args.machine and not args.keyboard:
            names.extend([("WaveTone", True), ("SLICE", True)])
        report["cases"] = note_matrix(args, names, output)
        failed = [row["machine"] for row in report["cases"] if not row["passed"]]
        if not args.notes_only:
            from emulib.live_record_automation import observe_automation
            from emulib.live_record_fx import check_fx
            from emulib.live_record_midi import check_midi
            checks = (("automation", observe_automation, {}),
                      ("fx", check_fx, {}), ("midi", check_midi, {}))
            for category, check, options in checks:
                try:
                    result = check(args.build, args.stock, args.snapshot, output / category, **options)
                    require(result.get("passed") is True, f"{category}: {result}")
                    report[category] = result
                except Exception as exc:
                    report[category] = {"passed": False, "error": str(exc)}
                    failed.append(category)
                print(f"{'PASS' if report[category]['passed'] else 'FAIL'} {category}", flush=True)
        report["failed"] = failed
        report["passed"] = not failed
    except Exception as exc:
        report["error"] = str(exc)
        print("FAIL live recording:", exc, flush=True)
    finally:
        args.json.write_text(json.dumps(report, indent=2) + "\n")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

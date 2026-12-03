"""BUG-05. Record a raw DTIM lock using the panel, then play it on and off grid.

Uses the Digikit ColdFire's sequencer and audio interrupts. The two runs begin
from the same snapshot. The second run
delays its locked trig through the instrument's Micro Timing menu. Read the voice
owner, lock mirror, and actual outbound ISR frame, never a constructed DSP frame.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import struct

from emu_coupled import Coupled
from emu_fine_seq import KIT, STRIDE, SEQ_PATTERN, PAT_LENGTH, SLOT_TRACK, TRACK_CUR, UI_TRACK
from emulib.panel import RIGHT

TRACK = 1
LOCK_STEP = 1                         # step 2 in GRID RECORDING
REC_DTIM = 44
RECORDS, RECORD_BYTES = 80, 258       # two identifier bytes, 128 big-endian lock words
FRAME_DTIM, FRAME_VOICE = 308, 146


def lock_value(c, table, slot):
    raw = c.read(table, RECORDS * RECORD_BYTES)
    for pos in range(0, len(raw), RECORD_BYTES):
        if raw[pos:pos + 2] == bytes((slot, TRACK)):
            return struct.unpack_from(">H", raw, pos + 2 + 2 * LOCK_STEP)[0]
    return 0xffff


def observe(args, layout, late):
    label = "offset" if late else "grid"
    outdir = args.json.parent / (args.json.stem + "-oled") / label
    c = Coupled(str(args.build), str(args.snapshot), str(args.stock), png_dir=str(outdir), dsp=False)
    c.watchdog()
    word = c.machine.word

    def key(number):
        return divmod(number - 1, 8)

    def check(ok, message):
        if not ok:
            raise RuntimeError(f"BUG-05 {label}: {message}")

    def tap(number):
        c.panel.tap(key(number), after=1_000_000)
        c.periods(3)

    def turn_a():
        c.machine.pc = c.panel.panelin.encoder(c.machine.m, c.panel.profile, 0, 1)
        c.panel.settle(200_000)
        c.periods(2)

    owner = c.call(0x4018A97A)[0]
    c.call(layout["mfx_filter_commit"], owner + 0xf4, TRACK, args.filter, 1, 1)
    sound = c.long(KIT) + 52 + STRIDE * TRACK
    check(c.read(sound + 0xdf, 1)[0] == args.filter, "filter selection")
    c.panel.hold(key(16), 1_000_000)
    tap(25 + TRACK)
    c.panel.let_go(key(16), 1_000_000)
    check(c.read(UI_TRACK, 1)[0] == TRACK, "panel track selection")
    tap(2)                             # start on SYN so the two FLTR taps are repeatable
    tap(3)
    tap(3)
    c.periods(8)
    if "mfx_page_shown" in layout:
        check(c.long(layout["mfx_page_shown"]) == 1, "F+D page 2 was not displayed")
    slot = c.long(0x401F7F94 + 60 * REC_DTIM + 4)
    check(218 + 2 * (slot - 25) == FRAME_DTIM, f"unexpected DTIM slot {slot}")
    address = sound + 20 + 2 * slot
    pattern = c.long(SEQ_PATTERN)
    c.poke(pattern + PAT_LENGTH, struct.pack(">H", 4))
    # Select a starting value close to a genuine change of ROM index. The lock
    # itself must be inserted by the firmware. No harness writes the lock table.
    c.poke(address, struct.pack(">H", 0x037f))
    base = word(address)
    tap(19)
    tap(25 + LOCK_STEP)
    tap(28)                            # an unlocked note on step 4 restores base
    c.panel.hold(key(25 + LOCK_STEP), 5_000_000)
    table = pattern + 97872
    target = 0xffff
    def distinct_fine_lock(value):
        return (value != 0xffff and value % 256 not in (0, base % 256)
                and (value + 128) // 256 > (base + 128) // 256)

    for detent in range(48):
        turn_a()
        target = lock_value(c, table, slot)
        if detent % 8 == 0:
            print(f"{label}: DTIM lock after {detent + 1} detents: {target:04x}", flush=True)
        if distinct_fine_lock(target):
            break
    check(distinct_fine_lock(target),
          f"held encoder failed to write distinct fractional DTIM lock: {target:04x}")
    c.panel.let_go(key(25 + LOCK_STEP), 4_000_000)
    check(word(address) == base, "the lock also changed the track sound")
    if late:
        c.panel.hold(key(25 + LOCK_STEP), 5_000_000)
        for _ in range(4):
            c.panel.tap(RIGHT, after=2_000_000)
        c.panel.screen("microtiming")
        c.panel.let_go(key(25 + LOCK_STEP), 4_000_000)
    tap(19)
    c.periods(30)
    tap(20)
    samples, step_changes, starts = [], [], []
    previous_step, previously_locked_voices = None, set()
    locked_frame_observed = False
    for n in range(args.periods):
        check(c.period(ui=6000), f"CPU halted at period {n}: {c.halt}")
        step = c.read(TRACK_CUR + TRACK, 1)[0]
        if previous_step != step:
            step_changes.append((n, step))
            previous_step = step
        owners = struct.unpack(">16I", c.read(SLOT_TRACK, 64))
        voices = []
        for v, trk in enumerate(owners):
            if trk != TRACK:
                continue
            src = word(0x80003af0 + 2 * (17 + 101*v + slot))
            wire = struct.unpack_from(">H", c.last_frame, FRAME_DTIM + FRAME_VOICE * v)[0]
            voices.append((v, src, wire))
            if src == target and wire == target:
                locked_frame_observed = True
        if n % 250 == 0:
            print(f"{label}: period {n}, step {step}, voices {voices}, lock onsets {starts}", flush=True)
        locked_voices = {v for v, src, _ in voices if src == target}
        # Stock can keep a released voice assigned while a different voice takes
        # the next note. Count new transitions per voice.
        if locked_voices - previously_locked_voices:
            starts.append(n)
        previously_locked_voices = locked_voices
        samples.append([n, step, voices])
    tap(21)
    check(not c.faults() and not c.halt, f"CPU faults: {c.faults()[:3]} {c.halt}")
    (outdir / "observations.json").parent.mkdir(parents=True, exist_ok=True)
    (outdir / "observations.json").write_text(json.dumps({
        "raw_lock": target, "step_changes": step_changes, "onsets": starts,
        "samples": samples}, separators=(",", ":")) + "\n")
    check(locked_frame_observed, "outbound DTIM word never equalled the stored lock")
    check(len(starts) >= 2, f"only {len(starts)} lock trigger(s)")
    check(word(address) == base and lock_value(c, table, slot) == target, "playback changed kit or lock")
    # Compare relative to the preceding step 0 in each complete loop to cancel
    # any startup-phase differences between the two panel interactions.
    times = []
    for start in starts:
        anchor = [n for n, step in step_changes if step == 0 and n <= start]
        if anchor:
            times.append(start - anchor[-1])
    check(len(times) >= 2, "not enough complete anchored loops")
    return dict(raw_lock=target, track_base=base, onsets=starts, phase=times,
                source_slot=slot, actual_frames=samples)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--build", type=Path, required=True)
    p.add_argument("--stock", type=Path, required=True)
    p.add_argument("--snapshot", type=Path, required=True)
    p.add_argument("--layout", type=Path, default=Path(__file__).resolve().parents[1] / "src/dnfw/mods/waverider_code.json")
    p.add_argument("--json", type=Path, required=True)
    p.add_argument("--periods", type=int, default=2050)
    p.add_argument("--filter", type=int, default=14)
    args = p.parse_args()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    layout = json.loads(args.layout.read_text())["layout"]
    report = {"id": "BUG-05", "image_sha256": hashlib.sha256((args.build / "section_3_MAIN_OS.bin" if args.build.is_dir() else args.build).read_bytes()).hexdigest(), "passed": False}
    try:
        with ProcessPoolExecutor(max_workers=2) as pool:
            grid_run = pool.submit(observe, args, layout, False)
            offset_run = pool.submit(observe, args, layout, True)
            report["grid"] = grid = grid_run.result()
            report["offset"] = offset = offset_run.result()
        from statistics import median
        shift = median(offset["phase"]) - median(grid["phase"])
        report["measured_shift_audio_periods"] = shift
        if grid["raw_lock"] != offset["raw_lock"] or shift <= 1:
            raise RuntimeError(f"BUG-05: expected same raw lock delivered later, observed shift {shift}")
        report["passed"] = True
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        args.json.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    print("PASS BUG-05: held DTIM lock reached the outbound frame on both grids,", shift, "periods later")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

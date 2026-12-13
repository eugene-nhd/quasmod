"""0.648-t12: SAMP (D on SRC) turned in LIVE RECORDING stores a SAMP lock per step on every
sample machine, and playback sends each step its locked sample.

Owner, 2026-12-07: "I can't parameter-lock samples selection in the Digitakt engines."
T11 set SAMP's knob turns through the stock setter with its record flag 0, so LIVE RECORDING
(REC + PLAY) changed the track's sample and stored no lock. Stock's knob path passes 1.

Each case, through the front panel only (after the machine and a 12-sample pool are set up):
  1. not recording: D turned on SRC changes the track's SAMP and stores no lock (as before);
  2. two trigs placed (GRID RECORDING), then REC + PLAY: D turned on step 1, then on step 2,
     to two different samples: each step's SAMP lock is the sample set while it played, and
     the second turn leaves the first step's lock as it was;
  3. STOP: the locks stay; PLAY with no input: on each step the track's voice gets that step's
     locked sample in the voice values the frame is built from (step 1's lock differs from
     the track's own SAMP, so a lock that was not applied would show).
"""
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
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

MACHINES = ("ONESHOT", "WERP", "STRETCH", "REPITCH", "GRID", "SLICE")
TRACK = 1
SAMP = 43                      # SAMP's frame slot (sound + 20 + 2 x 43)
RECORDER = 0x446478C8
LIVE_RECORDING = 0x40055DEC
VOICE_VALUES = 0x80003AF0      # the voice values (TARGET cells) the frame is built from
NAMES = ('KICK', 'CLAP', 'SNARE', 'TOM', 'HAT', 'SHAKER', 'BELL', 'RIM', 'BASS', 'VOICE', 'TAMB', 'CRASH')


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


def run_case(build, stock, snapshot, name, outdir, layout_path=None):
    from emu_coupled import Coupled, SENTINEL
    from emu_fine_seq import KIT, STRIDE, SEQ_PATTERN, PAT_LENGTH, SLOT_TRACK, TRACK_CUR, UI_TRACK
    from emu_slides_paths import APP, CUR_A, key
    from emulib.live_record_machine import select_machine
    from dnfw.sampler import machines as sm

    c = Coupled(str(build), str(snapshot), str(stock), png_dir=str(outdir), dsp=False)
    machine, panel = c.machine, c.panel
    layout = json.loads(Path(layout_path or ROOT / "src/dnfw/mods/waverider_code.json").read_text())["layout"]
    held = [0] * 8

    def guest(address, *args):
        value, pc = c.call(address, *args)
        check(pc == SENTINEL, f"{name}: guest call {address:#x} stopped at {pc:#x}")
        return value

    def periods(n):
        check(c.periods(n, ui=6000), f"{name}: CPU halted: {c.halt}")

    def edge(code, down):
        g, b = key(code)
        held[g] = held[g] | (1 << b) if down else held[g] & ~(1 << b)
        machine.pc = panel.panelin.buttons(machine.m, panel.profile, g, held[g])
        panel.settle(2_000_000)
        periods(2)

    def tap(code):
        edge(code, True)
        edge(code, False)

    def turn(delta):                       # encoder D (index 3): SAMP on SRC page 1
        machine.pc = panel.panelin.encoder(machine.m, panel.profile, 3, delta)
        panel.settle(1_500_000)
        periods(2)

    # the project's pool: 12 loaded samples, as the picker tests build it (fixture only)
    bank = bytearray(4096)
    struct.pack_into('<II', bank, 0, 0x31504d53, len(NAMES))
    meta = bytearray(sm.META_BYTES)
    struct.pack_into('<III', meta, 0, sm.META_MAGIC, 1, 0)
    for i in range(128):
        off = 12 + sm.META_FOLDERS * sm.META_FOLDER_BYTES + i * sm.META_SLOT_BYTES
        meta[off] = 255
        if i < len(NAMES):
            n = NAMES[i].encode()
            struct.pack_into('<IIfI', bank, 8 + 16 * i, 0x84001000 + 0x40000 * i, 48000, 1., 1)
            bank[0x808 + i * 8:0x808 + i * 8 + len(n)] = n
            meta[off + 4:off + 4 + len(n)] = n
    c.poke(sm.MIRROR, bytes(bank))
    c.poke(sm.MIRROR + 0x80000, bytes(meta))
    for field in ('smp_dir_ok', 'smp_meta_ok'):
        c.poke(layout[field], struct.pack('>I', 1))

    pattern = c.long(SEQ_PATTERN)
    c.poke(pattern + PAT_LENGTH, struct.pack('>H', 2))          # fixture timing only
    table = pattern + 97872

    def samp_locks():
        memory = c.read(table, 80 * 258)
        for off in range(0, len(memory), 258):
            if memory[off:off + 2] == bytes((SAMP, TRACK)):
                return {s: v for s, (v,) in enumerate(struct.iter_unpack('>H', memory[off + 2:off + 258]))
                        if v != 0xffff}
        return {}

    def step():
        return c.read(TRACK_CUR + TRACK, 1)[0]

    def reach(target):
        for _ in range(900):
            if step() == target:
                return
            periods(1)
        raise AssertionError(f"{name}: the sequencer never reached step {target + 1}")

    recorder = c.long(RECORDER)
    model = guest(CUR_A, guest(APP))
    trk = guest(0x4003B2EA, model, TRACK)
    flags = guest(c.long(c.long(trk) + 40), trk)
    panel.settle(3_000_000)
    edge(16, True)
    tap(25 + TRACK)
    edge(16, False)
    check(c.read(UI_TRACK, 1)[0] == TRACK, f"{name}: track {TRACK + 1} not active")
    type_id = select_machine(c, layout, TRACK, name)
    sound = c.long(KIT) + 52 + STRIDE * TRACK + 20 + 2 * SAMP
    tap(2)                                                      # SRC
    periods(10)
    row = {"machine": name, "type": type_id}

    # 1. not recording: the track's SAMP moves, no lock
    before = machine.word(sound)
    for _ in range(3):
        turn(2)
    row["idle"] = {"before": before >> 8, "after": machine.word(sound) >> 8, "locks": samp_locks()}
    check(machine.word(sound) != before and not samp_locks(),
          f"{name}: a turn outside recording: {row['idle']}")
    check(not guest(LIVE_RECORDING, recorder) & 255, f"{name}: recording already active")

    # 2. two trigs, then LIVE RECORDING; D on step 1, then on step 2
    tap(19)
    for t in (0, 1):
        if not (machine.word(flags + 2 * t) & 1):
            tap(25 + t)
        check(machine.word(flags + 2 * t) & 1, f"{name}: no trig on step {t + 1}")
    tap(19)
    edge(19, True)
    edge(20, True)
    edge(20, False)
    edge(19, False)
    check(guest(LIVE_RECORDING, recorder) & 255, f"{name}: REC + PLAY did not start LIVE RECORDING")
    recorded = {}
    for t, delta in ((0, 2), (1, 5)):
        reach(t)
        for _ in range(3):
            turn(delta)
        value = machine.word(sound)
        locks = samp_locks()
        check(locks.get(t) == value, f"{name}: D turned on step {t + 1} (SAMP {value >> 8}): locks {locks}")
        recorded[t] = value
        check(all(locks.get(s) == v for s, v in recorded.items()),
              f"{name}: a later turn moved an earlier step's lock: {recorded} {locks}")
    check(recorded[0] != recorded[1], f"{name}: the two steps' locks are the same sample: {recorded}")
    tap(21)
    check(not guest(LIVE_RECORDING, recorder) & 255, f"{name}: STOP left LIVE RECORDING on")
    after = samp_locks()
    check(after == recorded, f"{name}: locks after STOP {after} != recorded {recorded}")
    # T22. Leaving SAMP on the second recorded value would hide a missing
    # playback lock on step 2. Use D to select a third base with recording off.
    row["idle_before_reselection"] = machine.word(sound) >> 8
    for _ in range(32):
        current = machine.word(sound) >> 8
        if current == 5:
            break
        turn(-1 if current > 5 else 1)
    periods(12)
    track_samp = machine.word(sound)
    check(track_samp == 5 << 8 and all(v >> 8 != 5 for v in recorded.values()),
          f"{name}: base sample must differ from both locks")
    check(samp_locks() == after, f"{name}: idle reselection altered the recorded locks")
    row["recorded"] = {str(s + 1): v >> 8 for s, v in recorded.items()}
    row["track_samp"] = track_samp >> 8

    # 3. Playback twice, including a round trip through the instrument's
    # lock-record codec. This uses emulated RAM only. It performs no file I/O.
    def playback():
        tap(20)
        sent = {}
        for period in range(1500):
            periods(1)
            s = step()
            if s not in recorded or s in sent:
                continue
            for voice, owner in enumerate(struct.unpack('>16I', c.read(SLOT_TRACK, 64))):
                if owner != TRACK:
                    continue
                value = machine.word(VOICE_VALUES + 2 * (17 + 101 * voice + SAMP))
                if value == recorded[s]:
                    sent[s] = {"voice": voice, "period": period, "sample": value >> 8}
                    break
            if len(sent) == len(recorded):
                break
        tap(21)
        check(set(sent) == set(recorded), f"{name}: playback did not send each step its lock: {recorded} {sent}")
        check(samp_locks() == after, f"{name}: playback changed the locks")
        check(machine.word(sound) == track_samp, f"{name}: playback changed base SAMP")
        return {str(s + 1): v for s, v in sent.items()}

    row["played"] = playback()
    from emu_slides import LOAD, SAVE, REC, RECS, TABLE_BYTES
    from emu_slides_paths import Paths
    before_map = Paths.maps(c.read(table, TABLE_BYTES))
    stored, loaded = machine.alloc(REC * RECS), machine.alloc(TABLE_BYTES)
    guest(SAVE, stored, table)
    guest(LOAD, loaded, stored)
    restored = c.read(loaded, TABLE_BYTES)
    check(Paths.maps(restored) == before_map and (SAMP, TRACK) in before_map,
          f"{name}: saved lock records did not round trip")
    # Replay the independently reconstructed records and slot index. The
    # first playback remains a separate check on the original live table.
    c.poke(table, restored)
    check(samp_locks() == after, f"{name}: reloaded SAMP lock mismatch")
    row["played_after_reload"] = playback()
    check(not c.faults() and not c.halt, f"{name}: CPU fault {c.faults()[:3]} {c.halt}")
    row["passed"] = True
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("build", "stock", "snapshot", "json"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--machine", choices=MACHINES, action="append")
    parser.add_argument("--layout", type=Path, help="another build's waverider_code.json (a control run)")
    parser.add_argument("--jobs", type=int, default=int(os.environ.get("DNFW_LIVE_RECORD_JOBS", "1")))
    args = parser.parse_args()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    from dnfw.cli.files import read_image
    from dnfw.firmware.load import load
    image = read_image(args.build)
    report = {"image_sha256": hashlib.sha256(image).hexdigest(),
              "main_sha256": hashlib.sha256(load(image).container.find(3).unpack()).hexdigest(),
              "cases": [], "passed": False}
    names = args.machine or list(MACHINES)
    art = args.json.parent / (args.json.stem + "-artifacts")
    rows = {}
    with ProcessPoolExecutor(max_workers=max(1, min(args.jobs, len(names)))) as pool:
        futures = {pool.submit(run_case, args.build, args.stock, args.snapshot, n, art / n, args.layout): n for n in names}
        for future in as_completed(futures):
            n = futures[future]
            try:
                rows[n] = future.result()
                r = rows[n]
                print(f"ok {n}: steps 1 and 2 locked to samples {r['recorded']['1']} and {r['recorded']['2']} "
                      f"(track SAMP {r['track_samp']}), each played on its step; a turn outside recording "
                      f"stored no lock", flush=True)
            except Exception as exc:
                rows[n] = {"machine": n, "passed": False, "error": f"{type(exc).__name__}: {exc}"}
                print(f"FAIL {n}: {rows[n]['error']}", flush=True)
    report["cases"] = [rows[n] for n in names]
    report["passed"] = len(names) == len(MACHINES) and all(r.get("passed") is True for r in report["cases"])
    args.json.write_text(json.dumps(report, indent=2) + "\n")
    print("SAMP live locks: PASS" if report["passed"] else "SAMP live locks: FAIL", flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

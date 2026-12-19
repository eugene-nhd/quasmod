"""Verify forward SLICE playback, including note wraparound, in an assembled SHARC image."""
from __future__ import annotations

import argparse
import hashlib
from itertools import accumulate
import json
import math
import os
from pathlib import Path
from statistics import median
import struct

import verify_grid_dsp as grid


# (fixed SLCE, displayed LEN, number of saved slices, MIDI note). SLCE 0 selects by note.
CASES = {
    "fixed_one": (2, 1, 9, 60),
    "fixed_three": (2, 3, 9, 60),
    "fixed_six": (2, 6, 9, 60),
    "fixed_clamp": (8, 6, 9, 60),
    "note_wrap_one": (0, 1, 64, 88),
    "note_wrap_three": (0, 3, 64, 88),
    "note_wrap_six": (0, 6, 64, 88),
    "note_first": (0, 3, 64, 24),
    "note_after_wrap": (0, 3, 64, 89),
    "note_below_base": (0, 1, 64, 23),
    "note_wrap_eight_slices": (0, 6, 8, 32),
    "middle_c_eight_slices": (0, 1, 8, 60),
    "middle_c_four_slices": (0, 3, 4, 60),
    "middle_c_nine_slices": (0, 6, 9, 60),
    "multiple_wraps": (0, 3, 16, 72),
    "negative_wrap_uneven": (0, 3, 9, 23),
    "zero_slices_play_whole_sample": (0, 1, 0, 60),
}


def fixture(count):
    # Adjacent uneven durations and a different PCM level in every region. Even the
    # shortest region has a stable plateau between the attack and terminal fades.
    durations = [145 + (i * 37) % 49 for i in range(count or 3)]
    boundaries = [0, *accumulate(durations)]
    tags = [(i + 8) / 96.0 * (1 if i % 2 else -1) for i in range(len(durations))]
    cuts = [(a, b, a) for a, b in zip(boundaries, boundaries[1:])]
    samples = [tag for tag, duration in zip(tags, durations) for _ in range(duration)]
    return cuts, samples, tags


def render_case(memory, selected, length, count, note):
    layout = grid.live.layout()
    regs = {"I6": 0x2DB000, "I7": 0x2DB000, "M5": 0, "M6": 1, "M7": 0xffffffff,
            "L7": 0, "MODE1": 0, "EMUCLK": 0}
    cpu = grid.interp.sr.Runner(memory, grid.dsp.SMP_SW, regs=regs, assume_nw32=True,
                                explicit_memory_model=True, approx_recips=True,
                                follow_loaded_calls=True, max_call_depth=64)

    def put(address, value):
        grid.guest.poke(cpu.state, address, value)

    def get(address):
        return grid.guest.word(cpu.state, address)

    cuts, samples, tags = fixture(count)
    pool = grid.live.pool_bytes([samples], layout.pool, rates=[1.0], fmts=[grid.sm.FMT_I16])
    for offset in range(0, len(pool), 4):
        put(layout.pool + offset, struct.unpack_from("<I", pool, offset)[0])
    if count:
        # Editor-saved tables live in the dedicated DDR area, identified by bit 16.
        put(layout.pool + 20, grid.sm.FMT_I16 | (count << 8) | (1 << 16))
        for i, entry in enumerate(cuts):
            for field, value in enumerate(entry):
                put(layout.pool + grid.sm.SLICE_AREA + 12 * i + 4 * field, value)
    controls = {grid.sm.SLICE_REC: min(127, selected * 2), grid.sm.SLEN_REC: 2 * (length - 1),
                grid.sm.SAMP_REC: 1, grid.sm.PLAY_REC: 127, grid.sm.TUNE_REC: 60,
                grid.sm.LEV_REC: 100}
    for rec, value in controls.items():
        slot, low, _ = grid.sm.RECORDS[rec]
        addr = grid.pm.FRAME + grid.pm.frame_offset(slot)
        shift = 16 if addr & 2 else 0
        word = get(addr & ~3) or 0
        put(addr & ~3, (word & ~(0xffff << shift)) | ((value + low) << (shift + 8)))
    for i in range(16):
        put(grid.pp.ORDER + 4 * i, i)
    for addr, value in ((grid.guard.LIMIT, 0x70000000), (grid.pm.FRAME + 148, grid.SLICE),
                        (grid.pp.NOTE_CELLS, grid.bits(float(note))), (grid.pp.BUFFERS, grid.live.BUF)):
        put(addr, value)

    first, last = 0, len(cuts) - 1
    if count:
        first = selected - 1 if selected else (note - 24) % count
        last = min(first + length, count) - 1
    lo, hi = cuts[first][0], cuts[last][1]
    blocks = math.ceil((hi - lo) / 32) + 3
    pcm = []
    bounds = None
    fixes = grid.interp.Fixups()
    for block in range(blocks):
        put(grid.pp.TRIG_WORD, 1 << 16 if block == 0 else 0)
        put(grid.guard.TRIG_EFF, 1 << 16 if block == 0 else 0)   # stereo lane (owed notes): as the front door builds it
        cpu.state.pc_sw = grid.dsp.SMP_SW
        end = grid.interp.run(cpu, 100_000, fixes, stop_at=(grid.dsp.PING_SW,))
        if end[0] != "stop":
            raise RuntimeError(f"Sampler did not return at block {block}: {end[0]}")
        if block == 0:
            bounds = [get(layout.state + 4 * grid.program.V[field]) for field in ("lo", "hi")]
        pcm.extend(grid.flt(get(grid.live.BUF + 4 * i)) for i in range(32))

    medians = []
    for i in range(first, last + 1):
        middle = (cuts[i][0] + cuts[i][1]) // 2 - lo
        medians.append(median(pcm[middle - 4:middle + 5]))
    expected_levels = tags[first:last + 1]
    checks = {
        "bounds": bounds == [lo, hi],
        "ordered_pcm": all(abs(got-want) < 0.006 for got, want in zip(medians, expected_levels)),
        "stops": get(layout.state + 4 * grid.program.V["on"]) == 0 and all(x == 0 for x in pcm[-64:]),
    }
    return {"selected": selected, "note": note, "slice_count": count, "length": length,
            "expected_slices": list(range(first + 1, last + 2)) if count else [],
            "bounds": bounds, "expected_bounds": [lo, hi],
            "levels": medians, "expected_levels": expected_levels, "checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True, help="SysEx or extracted section 7")
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    section = (args.build.read_bytes() if args.build.suffix == ".bin"
               else grid.load(grid.read_image(args.build)).container.find(7).unpack())
    digikit = Path(os.environ["DNFW_DIGIKIT_SHARC"])
    decoder = grid.render.Digikit(digikit)
    grid.interp.bind(str(digikit / "tools"))
    memory = decoder.ldr.LoadedMemory.from_stream(section)
    results = {}
    for name, params in CASES.items():
        try:
            row = render_case(memory, *params)
        except Exception as exc:
            row = {"error": str(exc), "checks": {"render": False}}
        print(name, row["checks"], flush=True)
        results[name] = row
    ok = all(all(row["checks"].values()) for row in results.values())
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(
        {"ok": ok, "source_section7_sha256": hashlib.sha256(section).hexdigest(), "cases": results},
        indent=2) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

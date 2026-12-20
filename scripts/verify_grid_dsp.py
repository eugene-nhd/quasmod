"""Render GRID from a candidate SYX or section 7, using its actual SHARC instructions."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import struct
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import sharc_dn2_fixups as interp
import sharc_waverider_render as render
import sharc_waverider_voice as guest
from dnfw.cli.files import read_image
from dnfw.firmware.load import load
from dnfw.perc import guard, machines as pm, program as pp
from dnfw.perc.dsl import bits, flt
from dnfw.sampler import live, machines as sm, program
from dnfw.waverider import dsp

FRAMES = 8195  # A 64-way split exercises fractional boundaries and a non-empty last slice.
BLOCK = 32
GRID = sm.TYPE_OF["GRID"]
SLICE = sm.TYPE_OF["SLICE"]


def source(frame, frames=FRAMES):
    # A distinct local waveform and DC level for each region, at low enough bandwidth
    # to compare against the source despite the reader's interpolation/decimation delay.
    return 0.23 * math.sin(frame * 0.039) + 0.13 * math.sin(frame * 0.017) + 0.3 * frame / frames


def render_case(memory, samples, *, grid, selected, length=1, note=60, tune=0, mode=3,
                blocks=3, machine=GRID, frames=FRAMES, raw_slice=None, raw_length=None):
    layout = live.layout()
    index = (note - 24) % grid if selected == 0 else min(grid, selected) - 1
    lo, hi = frames * index // grid, frames * min(grid, index + length) // grid
    regs = {"I6": 0x2DB000, "I7": 0x2DB000, "M5": 0, "M6": 1, "M7": 0xffffffff, "L7": 0,
            "MODE1": 0, "EMUCLK": 0}
    cpu = interp.sr.Runner(memory, dsp.SMP_SW, regs=regs, assume_nw32=True, explicit_memory_model=True,
                           approx_recips=True, follow_loaded_calls=True, max_call_depth=64)
    # The caller normally populates the voice order, available budget, Note and TRIG frame.
    # Only the user-loaded sample directory/PCM is supplied. Pitch tables, interpolation
    # coefficients and program instructions all come from the candidate's boot stream.
    if frames == FRAMES:
        cuts = [(frames * i // 64, frames * (i + 1) // 64, frames * i // 64) for i in range(64)]
        pool = live.pool_bytes([samples], layout.pool, rates=[1.0], fmts=[sm.FMT_I16], slices=[cuts])
        for offset in range(0, len(pool), 4):
            guest.poke(cpu.state, layout.pool + offset, struct.unpack_from("<I", pool, offset)[0])
    else:
        # A sparse guest sample exercises large, valid directory lengths without a 200 MB
        # host allocation. Populate every PCM word the first blocks can actually read.
        base = layout.pool + sm.DATA_OFFSET
        for i, word in enumerate((sm.POOL_MAGIC, 1, base, frames, bits(1.0), sm.FMT_I16)):
            guest.poke(cpu.state, layout.pool + 4 * i, word)
        first = max(0, lo - 16) & ~1
        end = min(frames, lo + blocks * BLOCK + 32)
        for i in range(first, end, 2):
            left = round(source(i, frames) * 32768)
            right = round(source(i + 1, frames) * 32768) if i + 1 < frames else 0
            guest.poke(cpu.state, base + 2 * i, (right & 0xffff) << 16 | (left & 0xffff))
    controls = {sm.GRID_REC: (grid.bit_length() - 3) * 24,
                sm.SLICE_REC: min(127, 2 * selected) if raw_slice is None else raw_slice,
                sm.SLEN_REC: 2 * (length - 1) if raw_length is None else raw_length,
                sm.PLAY_REC: (0, 32, 64, 127)[mode], sm.TUNE_REC: 60 + tune,
                sm.SAMP_REC: 1, sm.LEV_REC: 100}
    for rec, value in controls.items():
        slot, low, _ = sm.RECORDS[rec]
        address = pm.FRAME + pm.frame_offset(slot)
        shift = 16 if address & 2 else 0
        old = guest.word(cpu.state, address & ~3) or 0
        guest.poke(cpu.state, address & ~3, (old & ~(0xffff << shift)) | ((value + low) << (shift + 8)))
    for slot in range(16):
        guest.poke(cpu.state, pp.ORDER + 4*slot, slot)
    for address, value in ((guard.LIMIT, 0x70000000), (pm.FRAME+148, machine),
                           (pp.NOTE_CELLS, bits(float(note))), (pp.BUFFERS, live.BUF)):
        guest.poke(cpu.state, address, value)
    fixes = interp.Fixups()
    states, audio, steps = [], [], []
    for block in range(blocks):
        guest.poke(cpu.state, pp.TRIG_WORD, 1 << 16 if block == 0 else 0)
        guest.poke(cpu.state, guard.TRIG_EFF, 1 << 16 if block == 0 else 0)   # stereo lane (owed notes): as the front door builds it
        cpu.state.pc_sw = dsp.SMP_SW
        result = interp.run(cpu, 100_000, fixes, stop_at=(dsp.PING_SW,))
        if result[0] != "stop":
            raise RuntimeError(f"sampler did not return at block {block}: {result}")
        steps.append(result[2])
        states.append({key: guest.word(cpu.state, layout.state + 4 * program.V[key])
                       for key in ("lo", "hi", "loop", "mode", "pos", "on", "fixed")})
        audio.extend(flt(guest.word(cpu.state, live.BUF+4*i)) for i in range(BLOCK))
    speed = 2**((tune + (note-60 if selected else 0))/12)
    forward, looping = mode >= 2, mode in (1, 2)
    start = lo if forward else hi-1
    direction = 1 if forward else -1
    # The first block fades in. Compare real PCM while still within the first pass;
    # estimate the interpolator's fixed group delay within an eight-frame window.
    # One-shots start their terminal fade in the preceding block; use block 2,
    # after the attack and before that fade even on a 128-frame slice.
    window = range(40, min(63, int((hi - lo) / speed) - 34))
    checks = {
        "region": all((s["lo"], s["hi"], s["loop"]) == (lo, hi, lo) for s in states),
        "finite": all(math.isfinite(x) and abs(x) <= 1.0 for x in audio),
    }
    error = None
    if window:
        error = min(max(abs(audio[i] - source(start + direction * (i - lag) * speed, frames))
                        for i in window) for lag in range(9))
        checks["source_audio"] = error < 0.025
        checks["mode_and_note_pitch"] = (states[0]["mode"] == mode
                                         and bool(states[0]["fixed"]) == (selected == 0))
        checks["signed_pitch_and_origin"] = abs(states[0]["pos"] - (start + direction * 32 * speed)) <= 1
    if hi == lo:
        checks["empty_slice_silent"] = states[0]["on"] == 0 and all(x == 0.0 for x in audio)
    if blocks*BLOCK >= (hi-lo)/speed + 64:
        if looping:
            period = hi-lo
            expected = lo + ((start-lo + direction*blocks*BLOCK*speed) % period)
            checks["loop_wrap_and_sound"] = (states[-1]["on"] == 1 and abs(states[-1]["pos"]-expected) <= 1
                                              and max(abs(x) for x in audio[-32:]) > 0.015)
        else:
            checks["one_shot_stops"] = states[-1]["on"] == 0 and all(x == 0.0 for x in audio[-32:])
    return dict(checks=checks, frames=frames, grid=grid, selected=selected, consecutive_slices=length, midi_note=note,
                tune_semitones=tune, mode=sm.PLAY_MODES[mode], bounds=[lo, hi], first_block=states[0],
                last_block=states[-1], max_source_error=error, max_guest_steps=max(steps),
                guest_steps=steps), audio


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    section = (args.build.read_bytes() if args.build.suffix == ".bin"
               else load(read_image(args.build)).container.find(7).unpack())
    digikit = Path(os.environ["DNFW_DIGIKIT_SHARC"])
    decoder = render.Digikit(digikit)
    interp.bind(str(digikit / "tools"))
    memory = decoder.ldr.LoadedMemory.from_stream(section)
    samples = [source(i) for i in range(FRAMES)]
    configs = {
        "four_grid_fixed_clamps": dict(grid=4, selected=64),
        "eight_grid_note_wrap": dict(grid=8, selected=0, note=24+8+1),
        "sixteen_grid_consecutive": dict(grid=16, selected=8, length=3),
        "thirty_two_grid_chromatic": dict(grid=32, selected=7, note=72),
        "first_slice_note_C1": dict(grid=64, selected=0, note=24),
        "sixty_third": dict(grid=64, selected=63),
        "last_slice_fixed": dict(grid=64, selected=64, length=4, blocks=7),
        "last_slice_by_note": dict(grid=64, selected=0, note=87, length=4, blocks=7),
        "last_slice_forward_loop": dict(grid=64, selected=64, mode=2, blocks=8),
        "last_slice_reverse_loop": dict(grid=64, selected=64, mode=1, blocks=8),
        "reverse_once": dict(grid=64, selected=64, mode=0, blocks=7),
        "note_tune_octave": dict(grid=16, selected=0, note=24+16+5, tune=12),
        "twenty_two_second_slice_51": dict(grid=64, selected=51, frames=1_048_591),
        "twenty_two_second_slice_52": dict(grid=64, selected=52, frames=1_048_591),
        "five_minute_last_frame": dict(grid=64, selected=64, frames=16_777_217),
        "largest_valid_directory_length": dict(grid=64, selected=63, length=64, raw_length=127,
                                               frames=sm.POOL_BYTES // 4),
        "short_empty_first_slice": dict(grid=64, selected=1, frames=3),
        "short_final_slice": dict(grid=64, selected=64, length=64, frames=3, raw_length=127),
        "legacy_odd_slice_and_length": dict(grid=16, selected=6, length=3, raw_slice=13, raw_length=5),
        "legacy_note_1_wraps": dict(grid=64, selected=0, length=1, raw_slice=1, raw_length=1, note=23),
        "slice_machine_shared_endpoint": dict(grid=64, selected=64, machine=SLICE),
    }
    report, outputs = {}, {}
    for name, config in configs.items():
        try:
            row, outputs[name] = render_case(memory, samples, **config)
            report[name] = row
        except Exception as error:
            report[name] = dict(error=str(error), checks={"render": False})
        print(name, report[name]["checks"], flush=True)
    if "last_slice_by_note" in outputs and "last_slice_fixed" in outputs:
        report["last_slice_by_note"]["checks"]["matches_fixed_pcm"] = (
            outputs["last_slice_by_note"] == outputs["last_slice_fixed"])
    # RC2 counts for the same source frames and output in two correctly addressed cases.
    # Both the note-on and all subsequent blocks must stay within those budgets.
    # These counts are deterministic guest steps, not hardware cycles.
    reference_steps = {"sixteen_grid_consecutive": [18533, 17780, 17810],
                       "last_slice_by_note": [18545, 17683, 17683, 18887, 7094, 7094, 7094]}
    for name, reference in reference_steps.items():
        row = report[name]
        measured = row.get("guest_steps", [])
        row["checks"]["instruction_budget"] = (
            len(measured) == len(reference) and measured[0] <= reference[0]
            and all(got <= prior for got, prior in zip(measured[1:], reference[1:])))
    ok = all(all(row["checks"].values()) for row in report.values())
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(dict(ok=ok, source_section7_sha256=hashlib.sha256(section).hexdigest(),
                                         cases=report), indent=2) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

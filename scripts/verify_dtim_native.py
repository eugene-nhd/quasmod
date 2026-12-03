"""Compare the packaged DTIM kernel with wet audio and timing captured from Monomachine OS 1.32B."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

import verify_dtim_wet as wet

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "test" / "v0647_reference" / "dtim_native_motion.json"
NATIVE_HZ = 44100
OUTPUT_HZ = 48000
HALF_FRAMES = 16
BLOCKS_PER_GESTURE = 8


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def fitted_pitch(pcm, nominal):
    """Least-squares tone fit over the original capture's short, uniformly bent interval."""
    time = np.arange(len(pcm)) / OUTPUT_HZ
    pcm = np.asarray(pcm)
    best_error = float("inf")
    best_hz = None
    for hz in np.linspace(nominal - 15, nominal + 15, 121):
        angle = 2 * np.pi * hz * time
        waves = np.column_stack((np.sin(angle), np.cos(angle), np.ones_like(angle)))
        coeff = np.linalg.lstsq(waves, pcm, rcond=None)[0]
        error = np.linalg.norm(waves @ coeff - pcm)
        if error < best_error:
            best_error, best_hz = error, float(hz)
    return best_hz


def render_motion(memory, mix_pc, name, reference, oscillator):
    effect = wet.effect
    voice = wet.VOICE
    reg = {"I6": 0x2db000, "I7": 0x2db000, "M7": 0xffffffff, "L7": 0}
    runner = wet.interpreter.sr.Runner(memory, wet.dsp.MFX2_SW, regs=reg, assume_nw32=True,
                                       explicit_memory_model=True, approx_recips=True,
                                       follow_loaded_calls=True, max_call_depth=64)
    state = runner.state
    layout = effect.dsp_layout()
    fx = effect.MC
    track_state = layout.state + effect.STATE_STRIDE * voice
    controls = {effect.CHAIN_DSND: 96, effect.CHAIN_DFB: 0, effect.CHAIN_PING: 127, 318: 0}
    frame = wet._frame_mem(layout, voice, 14, (0, 127, 0, 0, 0, 127, 64, 64),
                           controls, ([0.0] * 32, [0.0] * 32), tempo=120 * reference["bpm"])
    for addr, value in frame.w.items():
        wet.guest.poke(state, addr, value)

    def value(addr):
        return wet.flt(wet.guest.word(state, addr))

    def tone(position):
        return 0.04 * oscillator(math.tau * 400 * position / OUTPUT_HZ)

    if not reference["empty"]:
        # Model a delay line which already contains a continuous tone. The smallest
        # case builds its history by passing audio through the running firmware.
        for channel in range(2):
            base = layout.bufs + effect.BUF_STRIDE * voice + channel * (fx.N + 1) * 4
            for i in range(fx.N + 1):
                wet.guest.poke(state, base + i * 4, wet.bits(tone(i % fx.N)))
    pcm = []
    halves = []

    def sample(_):
        pcm.append(value(layout.mc.C["wl"]))
        if len(pcm) % HALF_FRAMES == 0:
            halves.append({
                "distance": value(track_state + 4 * fx.S["D"]),
                "target": value(layout.mc.C["T"]),
                "rate_target": value(layout.mc.C["RT"]),
                "rate": value(track_state + 4 * fx.S["R"]),
                "inc": value(layout.mc.C["inc"]),
            })

    fixes = wet.interpreter.Fixups()
    fixes.hooks[mix_pc] = sample
    addr = wet.machines.FRAME + effect.CHAIN_DTIM + 146 * voice
    shift = 16 if addr & 2 else 0
    lane = effect.LANES + voice * 256
    for block in range(BLOCKS_PER_GESTURE * 3):
        row = reference["rows"][block // BLOCKS_PER_GESTURE]
        old = wet.guest.word(state, addr & ~3) or 0
        wet.guest.poke(state, addr & ~3, (old & ~(0xffff << shift)) | (row << (8 + shift)))
        for i in range(64):
            wet.guest.poke(state, lane + i * 4, wet.bits(tone(block * 32 + i % 32)))
        runner.state.pc_sw = wet.dsp.MFX2_SW
        result = wet.interpreter.run(runner, 150000, fixes, stop_at=(effect.RETURN,))
        if result[0] != "stop":
            raise RuntimeError(f"{name} block {block} failed to return: {result[0]}")
    if len(pcm) != 768 or len(halves) != 48:
        raise AssertionError(f"{name} did not render three complete gestures")

    return np.asarray(pcm), halves


def run_motion(memory, mix_pc, name, reference):
    pcm, halves = render_motion(memory, mix_pc, name, reference, math.sin)
    epochs = []
    checks = {"native_time_and_mode": True, "rate": True, "motion": True, "wet_audio": True}
    for i, native in enumerate(reference["epochs"]):
        begin = i * 16
        end = begin + 15
        first, measured = halves[begin], halves[end]
        target = measured["target"] * NATIVE_HZ / OUTPUT_HZ
        # Time in each line scales with its sample rate. The rate and the bend's
        # ±4-frame travel per 16 generated samples have their original units.
        time_matches = abs(target - native["target"]) <= 0.035
        rate_matches = abs(measured["rate_target"] - native["rate_target"]) <= 2e-5
        checks["native_time_and_mode"] &= time_matches
        checks["rate"] &= rate_matches
        start = begin * 16 + (160 if name == "narrow_turn" and i == 0 else 72)
        section = pcm[start:(end + 1) * 16]
        peak = float(np.max(np.abs(section)))
        motion = measured["distance"] - halves[end - 1]["distance"]
        if name != "long_turn":
            matches = (abs(motion - native["step"]) <= 0.003 and
                       abs(measured["inc"] / measured["rate"] - native["inc"] / native["rate"]) < 0.002 and
                       abs(first["inc"] / first["rate"] - native["first_inc"] / native["first_rate"]) < 0.002)
        else:
            # Long DTIM moves the read/write speed, with smoothing matched in
            # wall-clock time across 44.1/48 kHz. At equal *sample* counts the
            # envelopes differ slightly while converging; use the captured rate.
            matches = (abs(motion) <= 0.003 and abs(measured["inc"] - native["inc"]) <= 0.017)
        checks["motion"] &= matches
        finite_wet = all(math.isfinite(x) for x in section) and abs(peak / native["wet_peak"] - 1) < 0.1
        hz = None
        if native["wet_hz"] is not None:
            hz = fitted_pitch(section, native["wet_hz"])
            finite_wet &= abs(hz - native["wet_hz"]) < 4.5
        checks["wet_audio"] &= finite_wet
        epochs.append({"row": native["row"], "target_44100": target, "native_target": native["target"],
                       "rate_target": measured["rate_target"], "native_rate_target": native["rate_target"],
                       "first_read_speed": first["inc"], "native_first_read_speed": native["first_inc"],
                       "read_speed": measured["inc"], "native_read_speed": native["inc"], "travel": motion,
                       "native_travel": native["step"], "wet_hz": hz, "native_wet_hz": native["wet_hz"],
                       "wet_peak": peak, "native_wet_peak": native["wet_peak"]})
    first_bend_hz = None
    if "first_bend_wet_hz" in reference:
        # Compare the first bent half-block in the wet audio itself. Paired
        # 400 Hz sine and cosine renders identify phase even before a full cycle.
        cosine, _ = render_motion(memory, mix_pc, name, reference, math.cos)
        phase = np.unwrap(np.angle(cosine + 1j * pcm))
        first_bend_hz = float((phase[270] - phase[261]) * OUTPUT_HZ / (9 * math.tau))
        checks["wet_audio"] &= abs(first_bend_hz - reference["first_bend_wet_hz"]) < 16
    return {"ok": all(checks.values()), "checks": checks, "epochs": epochs,
            "first_bend_wet_hz": first_bend_hz, "native_first_bend_wet_hz": reference.get("first_bend_wet_hz")}


def main():
    if not __debug__:
        raise RuntimeError("DTIM validation requires assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--json", type=Path, required=True)
    parser.add_argument("--object-dir", type=Path, default=ROOT / "csrc/waverider/sharc")
    args = parser.parse_args()
    raw = REFERENCE.read_bytes()
    reference = json.loads(raw)
    section = (args.build.read_bytes() if args.build.suffix == ".bin"
               else wet.load(wet.read_image(args.build)).container.find(7).unpack())
    kit = Path(os.environ["DNFW_DIGIKIT_SHARC"])
    digikit = wet.renderer.Digikit(kit)
    wet.interpreter.bind(str(kit / "tools"))
    image = digikit.ldr.LoadedMemory.from_stream(section)
    mix = wet.wet_output_address(args.object_dir, image)
    cases = {}
    for name, expected in reference["cases"].items():
        try:
            cases[name] = run_motion(image, mix, name, expected)
        except Exception as error:
            cases[name] = {"ok": False, "error": str(error)}
        print(name, cases[name].get("checks", cases[name]), flush=True)
    ok = all(case["ok"] for case in cases.values())
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps({"ok": ok, "section7_sha256": sha256(section),
                                    "reference_sha256": sha256(raw), "cases": cases}, indent=2) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Exercise the actual return from eight boosted delays using T8's fresh native setup.

The 96-block timing load counts accepted transfers. Its isolated synth fixture
can have a silent return even with valid sends. Reuse this run's validated T8
caller and global controls for the first sixteen blocks of the same passage.
This regression covers delivery and a varying signal, not distortion or hardware.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import tempfile

BLOCKS = 16
GFX = dict(a=40, b=96, c=100, d=10, e=110, f=20, g=127, h=127, srr=0)


def require(ok, label):
    if not ok:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_report(data, *, build_sha256, section7_sha256, global_frame_sha256, snapshot_sha256):
    for name, expected in (("build", build_sha256), ("section7", section7_sha256),
                           ("frame", global_frame_sha256), ("snapshot", snapshot_sha256)):
        require(data[name] == expected, "wrong " + name)
    require(data["config"] == "XM8F" and data["controls"] == GFX, "wrong passage")
    require(len(data["rows"]) == BLOCKS, "incomplete return history")
    channels = [[], []]
    for b, row in enumerate(data["rows"]):
        for name, expected in (("block", b), ("queued", 0xff0 if b else 0),
                               ("received", 8 * max(0, b - 1)), ("resets", 0)):
            require(type(row[name]) is int and row[name] == expected, f"block {b} wrong {name}")
        samples = row["output"]
        require(isinstance(samples, list) and len(samples) == 64, "expected 32 stereo samples")
        require(all(type(v) is int and 0 <= v <= 0xffffffff for v in samples), "bad sample word")
        audio = struct.unpack("<64f", struct.pack("<64I", *samples))
        require(all(math.isfinite(v) and abs(v) < 16 for v in audio), "invalid FX output")
        for side in range(2):
            lane = audio[32 * side:32 * (side + 1)]
            active = max(map(abs, lane)) > 1e-9
            require(active == (b >= 10), f"unexpected last delay activity on side {side} block {b}")
            if active:
                channels[side].extend(lane)
    for lane in channels:
        require(min(lane) < -1e-9 and max(lane) > 1e-9, "return missing one polarity")


def measure(paths):
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "scripts"), str(root / "src")]
    import emu_t8_fx_stress as native
    from emu_t8_fx_frame import validate_report as validate_frame
    from dnfw.firmware.load import load
    from sharc_waverider_m5 import fx, m1, m2, m4, dsp, FR

    fxload, runner = native.E, native.R
    frame = json.loads(paths.global_frame.read_bytes())
    amp = json.loads(paths.amp.read_bytes())
    snap = paths.amp.with_suffix(".native-init.snap")
    image = paths.build.read_bytes()
    container = load(image).container
    compiled = container.find(7).unpack()
    main = container.find(3).unpack()
    ids = dict(build=digest(image), section7=digest(compiled),
               frame=digest(paths.global_frame.read_bytes()), snapshot=digest(snap.read_bytes()))
    require(digest(paths.image.read_bytes()) == native.STOCK_SHA, "unexpected stock image")
    require(amp["ok"] is True and amp["snapshot_sha256"] == ids["snapshot"]
            and amp["section7_sha256"] == ids["section7"] and amp["global_frame_sha256"] == ids["frame"]
            and amp["build_identity"]["build"]["sha256"] == ids["build"], "mismatched native input")
    validate_frame(frame, main_sha256=digest(main), stock_sha256=native.STOCK_SHA,
                   snapshot_sha256=digest(paths.controller.read_bytes()))
    kit = m1.Digikit(paths.digikit)
    fx.bind(str(paths.digikit / "tools"))
    m4.IMAGE = paths.image
    stock = m1.dn2_section7(paths.image)
    require(compiled == dsp.section7(stock), "compiled DSP differs from image")
    sound, machines = m4.init_sound(paths.image)
    runner._fast("t8-fx-stress")
    _, effects, routes, extra = fxload.CONFIGS["XM8F"]
    require(effects == {t: (fxload.P2.MDLY, GFX) for t in range(4, 12)}
            and routes == {0: [4], **{t: [t+1] for t in range(4, 11)}}
            and extra == {t: 0 for t in (1, 2, 3, 12)}, "unexpected XM8F setup")
    before = fxload.frames_for

    def frames(*args, **kwargs):
        base = before(*args, **kwargs)

        def prepare(n):
            f = FR.Frame(bytearray(base(n)))
            for offset, value in frame["globals"]:
                f.put(offset, value)
            f.put(216, 14400)
            f.put(0xA58, 4400)
            return f.to_bytes()

        return prepare

    with tempfile.TemporaryDirectory(dir=runner.OUT) as tmp:
        reader, _, _ = m1.reader_code(False, Path(tmp))
        core = m2.Machine(kit, stock, reader, runner.testtable.table())
        with native.Fixture(), native.NativeInputs() as inputs:
            counts, undo = runner._count_memory()
            try:
                inputs.label("XM8F", "return")
                init = runner.init_on(snap, core, runner.Image(kit, compiled), warm=True)
                fxload.frames_for = frames
                run = fxload.run(init, sound, machines, "XM8F", BLOCKS, True, counts)
            finally:
                fxload.frames_for = before
                undo()
    require(run["ok"] and len(run["lanes"]) == len(run["rows"]) == BLOCKS, "incomplete DSP run")
    rows = []
    for i, (row, lanes) in enumerate(zip(run["rows"], run["lanes"])):
        words = struct.unpack("<64I", struct.pack("<64f", *lanes[11]))
        rows.append(dict(block=i, queued=row["injm"], received=row["ninj"],
                         resets=row["nblown"], output=list(words)))
    return dict(ids, config="XM8F", controls=GFX, rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for key in ("image", "build", "digikit", "controller", "global-frame", "amp", "json"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    evidence = measure(args)
    args.json.write_text(json.dumps(evidence, allow_nan=False) + "\n")
    validate_report(evidence, build_sha256=evidence["build"], section7_sha256=evidence["section7"],
                    global_frame_sha256=evidence["frame"], snapshot_sha256=evidence["snapshot"])
    print("XM8F native return: 112 transfers, six active stereo blocks and both polarities")

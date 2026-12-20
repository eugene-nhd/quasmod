#!/usr/bin/env python3
"""ep/va: what the VA's factory sounds (dnfw.va.presets) are to sound like: each played by the prototype (synth-model)
to a WAV, and how loud it is.

    PYTHONPATH=src python scripts/va_clips.py OUTDIR

The AMP envelope is the prototype's, in seconds and by ear: the unit's AMP page is stock's."""
import pathlib
import sys
import wave

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT.parents[1] / "synth-model" / "src")]
from dnfw.va import presets as PS                                 # noqa: E402
from vasynth import audition as A                                 # noqa: E402
from vasynth.voice import render, render_poly                     # noqa: E402

LINE = [(0, 36, 3, 0), (4, 48, 3, 0), (8, 39, 2, 0), (12, 43, 4, 0)]
HITS = [(0, 36, 1, 0), (4, 36, 1, 0), (8, 36, 1, 0), (10, 36, 1, 0), (12, 36, 1, 0)]
PLAYED = {                                       # tempo, the notes, seconds, AMP (attack decay sustain release, s)
    "INIT": (110, LINE, 2.6, (0.003, 0.4, 0.8, 0.1)), "ACID BASS": (124, A.ACID2, 4.2, (0.002, 0.25, 0.7, 0.05)),
    "SUB BASS": (110, [(0, 33, 3, 0), (4, 33, 1, 0), (6, 36, 2, 0), (8, 31, 3, 0), (12, 31, 1, 0), (14, 38, 2, 0)], 2.4,
                 (0.002, 0.3, 0.8, 0.08)),
    "DRIVE BASS": (124, A.ACID, 2.4, (0.002, 0.25, 0.7, 0.05)),
    "SYNC LEAD": (118, [(s, n, ln, 0) for s, n, ln, _sl in A.LEAD], 4.6, (0.002, 0.4, 0.8, 0.1)),
    "SOFT SYNC": (118, [(s, n, ln, 0) for s, n, ln, _sl in A.LEAD], 4.6, (0.002, 0.4, 0.8, 0.1)),
    "SLOW PAD": (None, A.PAD, 12.0, (1.2, 2.0, 0.8, 2.0)), "PWM STRINGS": (None, A.PAD, 12.0, (0.4, 2.0, 0.85, 1.5)),
    "MINOR CHORD": (100, [(0, 48, 4, 0), (4, 53, 4, 0), (8, 55, 4, 0), (12, 51, 4, 0)], 2.8, (0.003, 0.4, 0.8, 0.25)),
    "METAL BELL": (96, [(0, 60, 2, 0), (3, 67, 2, 0), (6, 63, 2, 0), (8, 70, 4, 0)], 3.0, (0.001, 0.6, 0.0, 0.6)),
    "FDBK KICK": (120, HITS, 2.1, (0.001, 0.45, 0.0, 0.1)),
    "NOISE SNARE": (120, [(4, 50, 1, 0), (12, 50, 1, 0), (14, 50, 1, 0)], 2.2, (0.001, 0.18, 0.0, 0.08)),
    "SELF OSC": (110, LINE, 2.8, (0.002, 1.0, 0.9, 0.5)),
}


def main() -> None:
    out = pathlib.Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for k, name in enumerate(PS.NAMES):
        bpm, notes, secs, amp = PLAYED[name]
        kw = dict(amp=amp, port=True, filt="zdf")
        y = render_poly(PS.panel(k), notes, secs, **kw) if bpm is None else render(PS.panel(k), A.seq(bpm, notes), secs, **kw)
        peak = float(abs(y).max())
        f = out / f"{k:02d}_{name.lower().replace(' ', '_')}.wav"
        with wave.open(str(f), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
            w.writeframes((y / peak * 0.89 * 32767).astype("<i2").tobytes())
        loud = 20 * np.log10(np.sqrt(np.mean(y[: int(1.5 * 48000)] ** 2)))
        print(f"{f.name:24s} peak {peak:.2f}  first 1.5 s {loud:6.1f} dB rms")


if __name__ == "__main__":
    main()

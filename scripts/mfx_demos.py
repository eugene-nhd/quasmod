"""Listen before flashing: each Monomachine effect on a short phrase, rendered by dnfw.mfx.live
(the arithmetic the DSP code is held to, bit for bit), as 48 kHz 16-bit mono WAVs.

    PYTHONPATH=src python scripts/mfx_demos.py OUT_DIR

What is in a file is what the effect leaves in its track's buffer for that input: the track's
amp, overdrive, sends and the master effects come after it on the instrument and are not here.
The phrase is made here (two plucked notes, a noise hit, a held chord): it is not a Digitone
machine. Each file is the phrase dry, then the same phrase through the effect.
"""

from __future__ import annotations

import math
import pathlib
import random
import struct
import sys
import wave

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from dnfw.mfx import live as LV          # noqa: E402
from dnfw.mfx import program as X        # noqa: E402

RATE = 48000


def phrase(seconds: float = 4.0):
    """-> (samples, the blocks a note starts in)."""
    n = int(seconds * RATE) // 32 * 32
    out, rng = [0.0] * n, random.Random(4)
    notes = [(0.0, 110.0, 0.5, "pluck"), (0.5, 165.0, 0.45, "pluck"), (1.0, 0.0, 0.6, "hit"),
             (1.5, 220.0, 0.45, "pluck"), (2.0, 130.81, 0.3, "pad"), (2.0, 164.81, 0.3, "pad"),
             (2.0, 196.0, 0.3, "pad")]
    for at, hz, amp, kind in notes:
        i0 = int(at * RATE)
        for i in range(i0, n):
            t = (i - i0) / RATE
            if kind == "pluck":
                env = math.exp(-t * 5.0)
                v = sum(math.sin(2 * math.pi * hz * k * t) / k for k in (1, 2, 3, 4, 5)) * 0.5
            elif kind == "hit":
                env = math.exp(-t * 28.0)
                v = rng.uniform(-1, 1) * 0.8 + math.sin(2 * math.pi * 180 * math.exp(-t * 30) * t)
            else:
                env = min(1.0, t * 8.0) * (math.exp(-(t - 1.2) * 4.0) if t > 1.2 else 1.0)
                v = math.sin(2 * math.pi * hz * t) + 0.3 * math.sin(2 * math.pi * hz * 2.003 * t)
            if env < 1e-4 and t > 0.1:
                break
            out[i] += amp * env * v
    trig_blocks = sorted({int(at * RATE) // 32 for at, *_ in notes})
    return [LV._f32(0.6 * v) for v in out], trig_blocks


def rec(a=0, b=64, c=0, d=64, e=127, f=0, g=0, h=64, trig=False):
    """The page's cells as the panel shows them -> the record's floats, as the unpack scales them
    (G is the wet filter's TYPE; TRIG, page 2's RESET, an integer)."""
    t, u = 32512.0, 32768.0
    return {X.R_A: LV._f32((a << 8) / t), X.R_B: LV._f32((b << 8) / t), X.R_C: LV._f32((c << 8) / t),
            X.R_D: LV._f32((d << 8) / t), X.R_E: LV._f32((e << 8) / u), X.R_F: LV._f32((f << 8) / u),
            X.R_G: LV._f32((g << 8) / t), X.R_H: LV._f32((h << 8) / u), X.R_TRIG: 1 if trig else 0}


DEMOS = [
    ("01_chorus_default", X.CHORUS, rec(), "CHORUS as it is when chosen: DEL 0 DEP 64 SPD 0 MIX 64"),
    ("02_chorus_wide", X.CHORUS, rec(a=30, b=100, c=70, d=80, h=84), "CHORUS: DEL 30 DEP 100 SPD 70 MIX 80 FB +20"),
    ("03_flanger_jet", X.FLANGER, rec(a=40, b=127, c=45, d=64, h=118), "FLANGER: DEL 40 DEP 127 SPD 45 MIX 64 FB +54"),
    ("04_flanger_hollow", X.FLANGER, rec(a=20, b=90, c=60, d=64, h=14), "FLANGER, feedback inverted: FB -50"),
    ("05_phaser_slow", X.PHASER, rec(a=64, b=100, c=40, d=64, h=100), "PHASER: CNTR 64 DEP 100 SPD 40 MIX 64 FB +36"),
    ("06_phaser_trig_on", X.PHASER, rec(a=64, b=127, c=75, d=64, h=110, trig=True), "PHASER, TRIG ON: every note restarts the sweep"),
    ("07_ringmod_bell", X.RINGMOD, rec(a=0, b=76, c=0, d=90), "RING MOD: WAVE 0 PTCH 76 MIX 90"),
    ("08_ringmod_square_ktrk", X.RINGMOD, rec(a=127, b=57, c=0, d=110, h=127), "RING MOD: WAVE 127 (square), KTRK full"),
    ("09_reverb_default", X.REVERB, rec(), "REVERB as it is when chosen: DEC 0 DAMP 64 MIX 64"),
    ("10_reverb_hall", X.REVERB, rec(a=80, b=50, c=0, d=70), "REVERB: DEC 80 DAMP 50 MIX 70"),
    ("11_reverb_gated", X.REVERB, rec(a=100, b=20, c=30, d=100), "REVERB, gated: DEC 100 GATE 30 MIX 100"),
    ("12_reverb_trig_on", X.REVERB, rec(a=100, b=40, c=0, d=80, trig=True), "REVERB, TRIG ON: each note chokes the old tail"),
    ("13_chorus_wet_bandpass", X.CHORUS, rec(a=30, b=100, c=70, d=100, e=80, f=60, g=64),
     "CHORUS, wet only through its filter: FREQ 80 RESO 60 TYPE 64 (band pass)"),
    ("14_flanger_wet_highpass", X.FLANGER, rec(a=40, b=127, c=45, d=80, e=60, g=127, h=118),
     "FLANGER through a high pass: FREQ 60 TYPE 127"),
]


def render(kind, settings, src, trigs, tail_s=2.5):
    v = LV.Voice()
    v.kind = kind
    blocks = len(src) // 32 + int(tail_s * RATE) // 32
    out = []
    for b in range(blocks):
        buf = src[32 * b:32 * b + 32] if 32 * b < len(src) else [0.0] * 32
        out += LV.block(v, kind, buf, settings, 60.0, b in trigs, fresh=(b == 0))
    return out


def write(path, samples):
    peak = max(1.0, max(abs(s) for s in samples))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s / peak)) * 32767)) for s in samples))
    return peak


def main(argv=None) -> int:
    out = pathlib.Path((argv or sys.argv[1:] or ["out/mfx-demos"])[0])
    out.mkdir(parents=True, exist_ok=True)
    src, trigs = phrase()
    gap = [0.0] * (RATE // 4)
    lines = []
    for name, kind, settings, what in DEMOS:
        wet = render(kind, settings, src, set(trigs))
        peak = write(out / f"{name}.wav", src + gap + wet)
        lines.append(f"{name}.wav  {what}  (peak {max(abs(s) for s in wet):.2f}{', scaled down to fit' if peak > 1 else ''})")
        print(lines[-1], flush=True)
    (out / "README.txt").write_text(__doc__.split("\n\n", 1)[1].split("    PYTHONPATH", 1)[0].strip() + "\n\n"
                                    + __doc__.split("OUT_DIR\n\n", 1)[1] + "\n" + "\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

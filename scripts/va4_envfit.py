"""VA4 step: the A4's envelope times, measured from the purchased pack's demo recordings (notes/VA4.md, 0j).

For each pack sound: its AMP settings (from its .syx), and in its demo the first note (from silence): onset, the time
to rise to its plateau (ATK), and for sounds that fall after the peak, the time to fall 20 dB (DEC). Prints one row a
sound; the fit is done by hand from these rows. Reads the pack and the recordings in place, writes nothing.

    ./dev 'cd kittito/va4 && python scripts/va4_envfit.py'
Never commit what it prints if it quotes the pack (it prints numbers only).
"""
import glob
import os
import sys

import numpy as np
from scipy.io import wavfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from dnfw.va4 import a4  # noqa: E402

ROOT = os.environ.get("AUDIO_REFS", "/work/audio-refs")
SYX = f"{ROOT}/Elektron Analog 4 and Keys Soundbank/Separate SOUNDS syx files"
WAV = f"{ROOT}/elektron-analog-4-soundbank/wav"
HOP = 0.002                                   # envelope resolution, seconds


def envelope(path, seconds=12.0):
    sr, x = wavfile.read(path)
    x = np.asarray(x[: int(sr * seconds)], dtype=np.float64)
    if x.ndim > 1:
        x = x.mean(axis=1)
    h = int(sr * HOP)
    n = len(x) // h
    rms = np.sqrt((x[: n * h].reshape(n, h) ** 2).mean(axis=1) + 1e-20)
    return 20 * np.log10(rms / rms.max())


def first_note(db):
    """onset (first frame above -50 dB), peak of the first note, and the frames in between"""
    on = int(np.argmax(db > -50))
    win = db[on: on + int(8 / HOP)]
    # the first note's peak: the maximum before the level first drops 6 dB below its running maximum (a new note
    # would come back up; the first fall marks the end of the first note's rise)
    run = np.maximum.accumulate(win)
    drop = np.where(win < run - 6)[0]
    end = int(drop[0]) if len(drop) else len(win)
    pk = int(np.argmax(win[:max(end, 1)]))
    return on, pk, win


def main():
    print("num name              ATK DEC SUS REL SHP | rise10-90 s  peak dB  fall20 s")
    for f in sorted(glob.glob(SYX + "/*.syx")):
        num = os.path.basename(f)[:3]
        s = a4.Sound(a4.messages(f)[0])
        b = lambda a: s.byte(a) & 0x7F   # noqa: E731
        atk, dec, sus, rel = (b(a) for a in (164, 171, 177, 184))
        shp = b(191)
        w = glob.glob(f"{WAV}/{int(num):02d} - *.wav")
        if not w:
            continue
        db = envelope(w[0])
        on, pk, win = first_note(db)
        top = win[pk]
        rise = win[: pk + 1]
        t10 = int(np.argmax(rise > top - 20))      # -20 dB: 10% amplitude
        t90 = int(np.argmax(rise > top - 0.9))     # -0.9 dB: 90% amplitude
        after = win[pk:]
        f20 = np.where(after < top - 20)[0]
        fall = f20[0] * HOP if len(f20) else float("nan")
        print(f"{num} {s.name[:17]:17} {atk:3} {dec:3} {sus:3} {rel:3} {shp:3} | {(t90 - t10) * HOP:8.3f}  {top:7.1f}  "
              f"{fall:7.3f}")


if __name__ == "__main__":
    main()

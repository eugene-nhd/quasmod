"""VA4 t47: read filter 2's diagnostic from the unit (dnfw.va.program DG_FIELDS "sr".."2q"), over USB MIDI, read-only.

    Needs a build with dnfw.va.program.DIAG = True: the readouts are left out of the program since t60.

    python3 scripts/va4_f2diag.py            hold a note on a VA4 sound, then run this

Every VA4 voice's block writes what filter 2 read and computed (the last voice's shown): the stock filter number stock set
on the voice's track before VA4 turned it off (sr: the record, sc: the chain's cached copy; 1 = Multimode, 0 = none), then
filter 2's type, FREQ, TRK and DEP as the DSP read them, the filter envelope's level, the F2FRQ route's move, and the
coefficients g (from which the cutoff in Hz) and k. Same transport as scripts/va4_forkdiag.py (tools/dn2diag.py's link).
"""
from __future__ import annotations

import math
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools"))

import va4_forkdiag as F  # noqa: E402

FIELDS = ("sr", "sc", "2t", "2f", "2k", "2d", "2e", "2m", "2g", "2q")
TYPES = ("LP2", "LP1", "BP", "HP1", "HP2", "BS", "PK")
STOCK = {0: "none (off)", 1: "Multimode", 2: "Equalizer", 3: "Lowpass 4", 4: "Comb-", 5: "Legacy LP/HP", 6: "Comb+"}
RATE = 48000.0


def say(f: str, v: int) -> str:
    if f in ("sr", "sc"):
        return f"{v} = {STOCK.get(v, '?')}"
    if f == "2t":
        return f"{v} = {TYPES[v] if v < len(TYPES) else 'PK'}"
    if f == "2f":
        return f"{v} (the FREQ knob, whole steps)"
    if f == "2k":
        return f"{v} (keytrack, 0 = none)"
    if f == "2d":
        return f"{v} (envelope depth as stored, 64 = 0)"
    if f == "2e":
        return f"{v} % (the filter envelope's level now)"
    if f == "2m":
        return f"{(v - 64) / 32 * 127:+.0f} FREQ steps (the routes' move on F2FRQ)"
    if f == "2g":
        g = v / 2000.0
        return f"g {g:.4f}: cutoff about {math.atan(g) * RATE / math.pi:.0f} Hz" + (" or more (capped)" if v >= 126 else "")
    if f == "2q":
        return f"k {v / 32:.2f} (resonance: 2 = none, smaller = more)"
    return str(v)


def main() -> int:
    port_name = sys.argv[sys.argv.index("--port") + 1] if "--port" in sys.argv else "Digitone II"
    if sys.platform == "win32":
        import winmidi  # noqa: PLC0415
        port = winmidi.Port(port_name)
    else:
        import anymidi  # noqa: PLC0415
        port = anymidi.Port(port_name)
    try:
        link = F.D.Link(port)
        a = F.read(link, FIELDS)
        time.sleep(1.0)
        b = F.read(link, FIELDS)
    finally:
        port.close()
    for f in FIELDS:
        x, y = a[f], b[f]
        shown = "never written" if y is None else (say(f, y) if y >= 0 else f"{-y} NaNs (memory not as expected)")
        moved = "" if x == y else f"   (a second ago {x})"
        print(f"{f:3s} {shown}{moved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

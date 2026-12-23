"""VA4 t45: read the tuning fork's diagnostic from the unit (dnfw.va.program DG_*), over USB MIDI, read-only.

    Needs a build with dnfw.va.program.DIAG = True: the readouts are left out of the program since t60.

    python scripts/va4_forkdiag.py            hold a note on a VA4 sound with FORK on, then run this

While a VA4 voice's fork is on, the DSP program writes what it decoded and did into L2 (each field a run of 128 words,
one NaN at 1 + the value). This asks the DSP's own scanner (SysEx 25, as tools/dn2diag.py scan) where each run's NaN is,
and prints the values: nothing found means the DSP never decoded a fork (the frame never said FORK on). Run it twice a few
seconds apart: the counters (pre, gen) move while a forked note plays. Needs mido and python-rtmidi, as dn2diag.py.
"""
from __future__ import annotations

import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
sys.path.insert(0, str(HERE.parent / "src"))

import dn2diag as D  # noqa: E402

# dnfw.va.program's DG_* and MODS, copied so this runs on a computer without the build's files (test_va4_forkdiag
# holds them equal)
DG_FIELDS = ("m", "j", "ia", "ib", "da", "db", "spd", "wav", "mode", "fad", "pre", "ma", "mb", "frq", "f2q", "c1",
             "gen", "flags", "y", "inc",
             "sr", "sc", "2t", "2f", "2k", "2d", "2e", "2m", "2g", "2q")     # t47: filter 2's (scripts/va4_f2diag.py)
FORK_FIELDS = DG_FIELDS[:20]
DG_N = 128
DG_BASE = 0x2009A880
MODS = ("PIT", "PIT1", "PIT2", "DET1", "LEV1", "PW1", "PWM1", "NSH", "NCOL", "NLEV", "SPD1", "SPD2", "DET2", "LEV2",
        "PW2", "PWM2", "SNC", "DRFT", "FRQ", "RES", "OVR", "DEP", "F2FRQ", "F2RES", "F2DEP")


def dga(f: str) -> int:
    return DG_BASE + 4 * DG_N * DG_FIELDS.index(f)

WHAT = {"m": "fork multiplier (1 = x1 .. 12 = x2K)", "j": "which LFO (0 = LFO1, 1 = LFO2)",
        "ia": "route A's index (31 = none)", "ib": "route B's index (31 = none)", "da": "DEP A as stored (64 = 0)",
        "db": "DEP B as stored (64 = 0)", "spd": "SPD as stored (64 = 0)", "wav": "WAVE", "mode": "MODE",
        "fad": "FADE as stored (64 = none)", "pre": "blocks decoded (a counter, wraps at 127)",
        "ma": "depth A now (64 = 0, 32 a unit)", "mb": "depth B now (64 = 0, 32 a unit)",
        "frq": "ladder FRQ depth (64 = 0)", "f2q": "filter 2 depth (64 = 0)", "c1": "pitch depth (64 = 0)",
        "gen": "blocks generated (a counter)", "flags": "the pair pass's fork bits (flags >> 2)",
        "y": "the fork's first value this block (64 = 0, 32 a unit)", "inc": "its rate, x 4096 of a cycle a sample"}


def read(link, fields=FORK_FIELDS) -> dict[str, int | None]:
    out = {}
    for f in fields:
        n, first = D.scan(link, dga(f), DG_N)
        out[f] = None if n == 0 else first - 1 if n == 1 else -n
    return out


def main() -> int:
    port_name = sys.argv[sys.argv.index("--port") + 1] if "--port" in sys.argv else "Digitone II"
    if sys.platform == "win32":
        import winmidi  # noqa: PLC0415
        port = winmidi.Port(port_name)
    else:
        import anymidi  # noqa: PLC0415
        port = anymidi.Port(port_name)
    try:
        link = D.Link(port)
        a = read(link)
        time.sleep(1.0)
        b = read(link)
    finally:
        port.close()
    for f in FORK_FIELDS:
        x, y = a[f], b[f]
        shown = "never written" if y is None else (f"{y}" if y >= 0 else f"{-y} NaNs (memory not as expected)")
        if f in ("ia", "ib") and y is not None and 0 <= y < len(MODS):
            shown += f" ({MODS[y]})"
        moved = "" if x == y else f"   (a second ago {x})"
        print(f"{f:6s} {shown:28s} {WHAT[f]}{moved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

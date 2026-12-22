"""VA4 t51: read the pop readout from the unit (dnfw.va.program TL_* / PD_*), over USB MIDI, read-only.

    python3 scripts/va4_popdiag.py            play the notes that pop on a VA4 sound, then run this

On a VA4 trig the DSP follows four voices for 20 blocks (0.67 ms each, 13 ms in all): the voice that got the trig and the
three voices triggered last before it. For each block it writes, for each of them, whether the VA ran it (played,
rested, or not at all), its trig and note-off, and its gain (AMP x velocity) in steps. The next trig after the 20th block
starts a new capture. This asks the DSP's own scanner (SysEx 25, as tools/dn2diag.py scan) for each value (three base-5
digits, each a run of 5 words with one NaN), prints the table, then reads the header again a second later to say whether
a new note started a new capture meanwhile. Needs mido and python-rtmidi, as dn2diag.py. About 30 s.
"""
from __future__ import annotations

import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
sys.path.insert(0, str(HERE.parent / "src"))

import dn2diag as D  # noqa: E402

# dnfw.va.program's TL_* / PD_* and dnfw.waverider.dsp.VA_STATE_L2, copied so this runs on a computer without the
# build's files (test_va4_popdiag holds them equal)
TL_ROWS = 20
TL_SLOTS = 4
TL_GAIN = (0.005, 0.02, 0.05, 0.10, 0.20, 0.35, 0.50, 0.70, 0.90)
PD_HEAD = tuple(f"s{k}" for k in range(TL_SLOTS)) + tuple(f"n{k}" for k in range(TL_SLOTS)) + ("n",)
TL_ROW = ("bk",) + tuple(f"c{k}" for k in range(TL_SLOTS))
PD_RUN = 15
VA_STATE_L2 = 0x20098400
PD_RUNS = 0x6100 + 0x60
NOTES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
GAINS = ("<0.5%",) + tuple(f"{100 * a:g}-{100 * b:g}%" for a, b in zip(TL_GAIN, TL_GAIN[1:])) + (">90%",)


def value_at(k: int) -> int:
    return VA_STATE_L2 + PD_RUNS + 4 * PD_RUN * k


def read_value(link, k: int) -> int | None:
    """value K, or None if a digit's run is not one NaN (never written, or memory not as expected)"""
    v = 0
    for j, w in enumerate((1, 5, 25)):
        n, first = D.scan(link, value_at(k) + 20 * j, 5)
        if n != 1:
            return None
        v += w * first
    return v


def read_all(link):
    head = {f: read_value(link, k) for k, f in enumerate(PD_HEAD)}
    rows = []
    for r in range(min(head["n"] or 0, TL_ROWS)):
        base = len(PD_HEAD) + r * len(TL_ROW)
        rows.append({f: read_value(link, base + i) for i, f in enumerate(TL_ROW)})
    return head, rows


def note_name(n: int) -> str:
    return f"{NOTES[n % 12]}{n // 12 - 2}"


def cell(c: int | None) -> str:
    """a cell: '-' not run by the VA; rest; play GAIN; T a trig, o a note-off"""
    if c is None:
        return "?"
    if c == 0:
        return "-"
    st, fl, g = c % 3, c % 12 // 3, c // 12
    flags = ("T" if fl & 1 else "") + ("o" if fl & 2 else "")
    if st == 1:
        return ("rest " + flags).strip()
    return f"{flags + ' ' if flags else ''}play {GAINS[g]}"


def show(head, rows) -> None:
    if head["s0"] is None or head["n"] is None:
        print("Nothing recorded yet: play notes on a VA4 track (t51 build), then run this again.")
        return
    voices = [(k, head[f"s{k}"]) for k in range(TL_SLOTS) if head[f"s{k}"]]
    print(f"{head['n']} block(s) recorded (20 is a full capture). Voice A got the trig; B, C, D were triggered before it.")
    print()
    names = "ABCD"
    hdr = "blk  blk#  " + "".join(f"{names[k]}: voice {s:<2d} {note_name(head[f'n{k}']) if head[f'n{k}'] else '':4s}  ".ljust(22)
                                  for k, s in voices)
    print(hdr)
    for r, x in enumerate(rows):
        line = f"{r + 1:3d}  {x['bk'] if x['bk'] is not None else '?':>4}  "
        line += "".join(cell(x[f"c{k}"]).ljust(22) for k, _ in voices)
        print(line)
    print()
    print("Each cell: '-' the VA did not run that voice that block (another machine's, or left out); 'rest' it ran it")
    print("silent (resting); 'play' it played it, with its gain (AMP x velocity) at the block's end. T a trig, o a note-off.")
    print("Row 1: a voice the DSP ran before A in that block shows '-' (the capture starts at A's trig).")
    print("blk#: the DSP's block number (mod 125): rows one apart mean consecutive blocks.")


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
        head, rows = read_all(link)
        time.sleep(1.0)
        again = {f: read_value(link, k) for k, f in enumerate(PD_HEAD)}
    finally:
        port.close()
    show(head, rows)
    if again != head:
        print(f"\n(A second later the header read {again}: a new note started a new capture while this was read; "
              "play one note and run it again.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

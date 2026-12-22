"""VA4 t49: read the pop readout from the unit (dnfw.va.program PD_*), over USB MIDI, read-only.

    python3 scripts/va4_popdiag.py            play ONE note on a VA4 sound (e.g. 004 on a fresh track), then run this

The DSP follows the first VA4 voice that gets a trig for 6 blocks (0.67 ms each) and writes, for each block it plays,
what the frame gave it and what it did: the trig flags, the note and velocity, AMP's settings, the filters' FREQ, the
envelopes' stages and levels, the gain at the block's start and end, and the track's peak. The next trig after the 6th
block starts a new capture. This asks the DSP's own scanner (SysEx 25, as tools/dn2diag.py scan) for each value (three
base-5 digits, each a run of 5 words with one NaN), prints the table, then reads the header again a second later to say
whether a new note started a new capture meanwhile. Needs mido and python-rtmidi, as dn2diag.py. About 30 s.
"""
from __future__ import annotations

import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
sys.path.insert(0, str(HERE.parent / "src"))

import dn2diag as D  # noqa: E402

# dnfw.va.program's PD_* and dnfw.waverider.dsp.VA_STATE_L2, copied so this runs on a computer without the build's
# files (test_va4_popdiag holds them equal)
PD_FIELDS = ("fl", "bk", "rq", "nt", "vl", "aa", "ad", "as", "ar", "ah", "sa", "f1", "f2", "st", "g0", "g1", "e1", "pk")
PD_ROWS = 6
PD_HEAD = ("sl", "n")
PD_RUN = 15
VA_STATE_L2 = 0x20098400
PD_RUNS = 0x6100 + 0x60
STAGES = {0: "off", 1: "atk", 2: "dec", 3: "rel", 4: "end"}
NOTES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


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
    for r in range(min(head["n"] or 0, PD_ROWS)):
        base = len(PD_HEAD) + r * len(PD_FIELDS)
        rows.append({f: read_value(link, base + i) for i, f in enumerate(PD_FIELDS)})
    return head, rows


def note_name(n: int) -> str:
    return f"{NOTES[n % 12]}{n // 12 - 2}"


def half(v: int, bit: int) -> str:
    return f"{v}{'.5' if bit else ''}"


def pct(v: int | None) -> str:
    return "?" if v is None else f"{v / 124 * 100:.0f}%"


def show(head, rows) -> None:
    if head["sl"] is None or head["n"] is None:
        print("Nothing recorded yet: play a note on a VA4 track (t49 build), then run this again.")
        return
    print(f"Voice {head['sl']} was followed; {head['n']} block(s) recorded (6 is a full capture).")
    print()
    print("blk  blk#  trig  quiet  note  vel   AMP A/D/S/R      ATKhi  FRQ  F2  AMP  ENVF  gain start>end  ENVF lvl  peak")
    for r, x in enumerate(rows):
        if any(v is None for v in x.values()):
            print(f"{r + 1:3d}  (a value could not be read: {[f for f, v in x.items() if v is None]})")
            continue
        fl = x["fl"]
        trig = ("T" if fl & 1 else "-") + ("o" if fl & 2 else "-") + ("f" if fl & 4 else "-") + ("w" if fl & 8 else "-")
        ah = x["ah"]
        adsr = "/".join(half(x[f], ah >> k & 1) for k, f in enumerate(("aa", "ad", "as", "ar")))
        st = x["st"]
        print(f"{r + 1:3d}  {x['bk']:4d}  {trig}  {x['rq']:5d}  {note_name(x['nt']):4s}  {x['vl']:3d}   {adsr:15s}  "
              f"{x['sa']:5d}  {x['f1']:3d}  {x['f2']:3d}  {STAGES.get(st // 5, st // 5):3s}  {STAGES.get(st % 5, st % 5):4s}  "
              f"{pct(x['g0']):>5s} > {pct(x['g1']):<5s}    {pct(x['e1']):>5s}   {x['pk'] / 300:.3f}")
    print()
    print("trig: T a trig this block, o a note-off, f the frame's own trig bit, w a note owed from a block left out.")
    print("blk#: the DSP's block number (mod 125): rows one apart mean no block was skipped.")
    print("quiet: blocks the voice has been quiet (64+ = it was resting).  ATKhi: stock's AMP ATK (8 in t48/t49).")
    print("gain: AMP level x velocity at the block's start and end (the DSP ramps between them); peak: the track, 1 = full.")
    if len(rows) >= 2 and all(v is not None for x in rows[:2] for v in x.values()):
        keys = ("nt", "vl", "aa", "ad", "as", "ar", "ah", "sa", "f1", "f2")
        changed = [f for f in keys if rows[0][f] != rows[1][f]]
        print()
        print("Inputs that changed from block 1 to block 2: " + (", ".join(changed) if changed else "none"))
        print(f"Gain: block 1 ended at {pct(rows[0]['g1'])}, block 2 started at {pct(rows[1]['g0'])}"
              + ("  <- a jump" if abs(rows[0]['g1'] - rows[1]['g0']) > 2 else "  (continuous)"))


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

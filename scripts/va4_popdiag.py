"""VA4 t52: read the pop readout from the unit (dnfw.va.program RG_* / PD_*), over USB MIDI, read-only.

    python3 scripts/va4_popdiag.py            run it, then play overlapping notes; stop at the first pop
    python3 scripts/va4_popdiag.py --now      read the recording already there (the last overlap played)

The DSP follows the VA4 voice that got the last trig and keeps its last 10 blocks (0.67 ms each) in a ring: each block,
whether it played or rested, its trig and note-off, the note and velocity, the envelopes' stages, the gain at the
block's start and end, the filter envelope's level and the track's peak. When that same voice gets another trig, the
ring stops 5 blocks later: it then holds the 5 blocks before that trig, the trig's own block and the 4 after. This asks
the DSP's own scanner (SysEx 25, as tools/dn2diag.py scan) for each value (three base-5 digits, each a run of 5 words
with one NaN). Needs mido and python-rtmidi, as dn2diag.py. About 30 s.
"""
from __future__ import annotations

import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
sys.path.insert(0, str(HERE.parent / "src"))

import dn2diag as D  # noqa: E402

# dnfw.va.program's RG_* / PD_* and dnfw.waverider.dsp.VA_STATE_L2, copied so this runs on a computer without the
# build's files (test_va4_popdiag holds them equal)
RG_FIELDS = ("fl", "bk", "nt", "st", "g0", "g1", "e1", "pk", "pp", "dx")
RG_ROWS = 10
PD_HEAD = ("sl", "wr", "tr", "fz")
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
    """the header, and the ring's rows oldest first (as (ring index, row))"""
    head = {f: read_value(link, k) for k, f in enumerate(PD_HEAD)}
    start = head["wr"] or 0
    rows = []
    for j in range(RG_ROWS):
        r = (start + j) % RG_ROWS
        base = len(PD_HEAD) + r * len(RG_FIELDS)
        rows.append((r, {f: read_value(link, base + i) for i, f in enumerate(RG_FIELDS)}))
    return head, rows


def note_name(n: int) -> str:
    return f"{NOTES[n % 12]}{n // 12 - 2}"


def pct(v: int | None) -> str:
    return "?" if v is None else f"{v / 124 * 100:.0f}%"


def show(head, rows) -> None:
    if head["sl"] is None or not head["sl"]:
        print("Nothing recorded yet: play notes on a VA4 track (t52 build), then run this again.")
        return
    if head["fz"] == 1:
        print(f"Voice {head['sl']} got a second trig while followed; the ring stopped 5 blocks later.")
    else:
        print(f"Voice {head['sl']} is followed, but the ring has not stopped: that voice has not had a second trig yet")
        print("(so the second note went to another voice, or came less than 5 blocks after the first). Rows as they are now:")
    print()
    print("row  blk#  trig   note  AMP  ENVF  gain start>end  ENVF lvl  pre-gain  peak   step")
    for n, (r, x) in enumerate(rows):
        if any(v is None for v in x.values()):
            print(f"{n + 1:3d}  (not written yet)")
            continue
        fl = x["fl"]
        trig = (("T" if fl & 1 else "-") + ("o" if fl & 2 else "-") + ("f" if fl & 4 else "-") + ("w" if fl & 8 else "-")
                + ("R" if fl & 16 else "-"))
        st = x["st"]
        mark = "  <- the second trig" if head["fz"] == 1 and r == head["tr"] else ""
        print(f"{n + 1:3d}  {x['bk']:4d}  {trig}  {note_name(x['nt']):4s}  "
              f"{STAGES.get(st // 5, st // 5):3s}  {STAGES.get(st % 5, st % 5):4s}  "
              f"{pct(x['g0']):>5s} > {pct(x['g1']):<5s}    {pct(x['e1']):>5s}    {x['pp'] / 100:5.2f}   "
              f"{x['pk'] / 300:.3f}  {x['dx'] / 500:.3f}{mark}")
    print()
    print("trig: T a trig this block, o a note-off, f the frame's own trig bit, w a note owed, R the voice rested (silent).")
    print("blk#: the guard's clock in frames, mod 125 (a label; rows are the voice's own blocks, one after another).")
    print("gain: the gain at the block's start (what the DSP really had) > AMP x velocity at its end (where it heads).")
    print("pre-gain: the voice's peak before the gain; peak: the track's (1 = full); step: the largest jump from one")
    print("sample to the next (from the last block's last sample on): a click shows as a step much larger than its neighbours'.")


def _head(link):
    return {f: read_value(link, k) for k, f in enumerate(PD_HEAD)}


def _wait(link, want_fz: int, wait: float, t0: float, what: str):
    """read the header until its fz is WANT_FZ; a status line every 10 s. -> the header, or None after WAIT s"""
    last = 0.0
    while True:
        head = _head(link)
        if head["fz"] == want_fz:
            return head
        now = time.time()
        if now - t0 > wait:
            return None
        if now - last > 10.0:
            sl = head["sl"]
            print(f"  ...{what} ({int(now - t0)} s; following voice {sl if sl else 'none yet'}; "
                  f"stopped: {'yes' if head['fz'] == 1 else 'no'}). Ctrl+C to give up.", flush=True)
            last = now
        time.sleep(0.5)


def read_frozen(link, wait: float = 300.0, tries: int = 3, now: bool = False):
    """wait for the ring to stop (a retrig on the followed voice), then read it; read again if the header moved while
    it was read (a note played meanwhile). -> (head, rows, ok)"""
    t0 = time.time()
    head = _head(link)
    if not now and head["fz"] == 1:              # a recording already stopped is an older one: wait for a fresh one
        print("Ready. Play your notes now; stop as soon as you hear a pop.", flush=True)
        if _wait(link, 0, wait, t0, "waiting for a note") is None:
            return head, [], False
    if head["fz"] != 1 or not now:
        print("Recording. Keep playing (a note, then the same note again while it sounds) until you hear a pop...",
              flush=True)
        head = _wait(link, 1, wait, t0, "waiting for the same voice's next note")
        if head is None:
            return _head(link), [], False
    rows = []
    for _ in range(tries):
        print("Reading (about 30 s): play nothing until it is done.", flush=True)
        head, rows = read_all(link)
        again = _head(link)
        if again == head and head["fz"] == 1:
            return head, rows, True
        print("A note was played while reading; reading again once it stops.", flush=True)
        head = _wait(link, 1, wait, time.time(), "waiting for the same voice's next note")
        if head is None:
            break
    return _head(link), rows, False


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
        try:
            head, rows, ok = read_frozen(link, now="--now" in sys.argv)
        except KeyboardInterrupt:
            print("\nStopped. Reading the ring as it is now (about 30 s)...", flush=True)
            (head, rows), ok = read_all(link), False
    finally:
        port.close()
    if not rows:
        print(f"Nothing stopped the recording within 5 minutes (header: {head}); nothing to show.")
        return 1
    print()
    show(head, rows)
    if not ok:
        print("\n(Notes kept being played while this was read: the rows may mix two notes. Play the two notes, stop, run again.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

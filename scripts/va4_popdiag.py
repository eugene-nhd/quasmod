"""VA4 t55: read the pop readout from the unit (dnfw.va.program RG_* / PD_*), over USB MIDI, read-only.

    python3 scripts/va4_popdiag.py            run it, play overlapping notes; stop at the first pop
    python3 scripts/va4_popdiag.py --now      read the latest capture already there

The DSP follows the VA4 voice that got the last trig and records its blocks (0.67 ms each) in one of two rings. Each time
that same voice gets another trig, the ring stops 3 blocks after it (holding the 4 blocks before the trig, its own block
and 3 after) and becomes the latest capture; the other ring records from then on. So the last retrig before the playing
stops is the one read. This waits for a capture, then for 4 s with no new one (the playing stopped), then reads it with
the DSP's own scanner (SysEx 25, as tools/dn2diag.py scan): each value three base-5 digits, each a run of 5 words with
one NaN. Needs mido and python-rtmidi, as dn2diag.py. About 25 s to read.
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
RG_FIELDS = ("fl", "g0", "e1", "pp", "pk", "dx")
RG_ROWS = 8
PD_HEAD = ("sl", "lr", "tr", "wr", "n")
PD_RUN = 15
VA_STATE_L2 = 0x20098400
PD_RUNS = 0x6100 + 0x60
RG_RING = RG_ROWS * len(RG_FIELDS)
QUIET_S = 4.0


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


def read_head(link):
    return {f: read_value(link, k) for k, f in enumerate(PD_HEAD)}


def read_rows(link, head):
    """the latest capture's rows, oldest first, as (row index, row)"""
    ring = head["lr"] or 0
    start = head["wr"] or 0
    rows = []
    for j in range(RG_ROWS):
        r = (start + j) % RG_ROWS
        base = len(PD_HEAD) + ring * RG_RING + r * len(RG_FIELDS)
        rows.append((r, {f: read_value(link, base + i) for i, f in enumerate(RG_FIELDS)}))
    return rows


def read_all(link):
    head = read_head(link)
    return head, read_rows(link, head)


def pct(v: int | None) -> str:
    return "?" if v is None else f"{v / 124 * 100:.0f}%"


def show(head, rows) -> None:
    if not head["sl"] or head["n"] is None:
        print("Nothing captured yet: play a note, then the same note again while it sounds (t55 build).")
        return
    print(f"Voice {head['sl']}: capture {head['n']} (a retrig on that voice; 4 blocks before it, its block, 3 after).")
    print()
    print("row  trig   gain(start)  ENVF  pre-gain  peak   step")
    for n, (r, x) in enumerate(rows):
        if any(v is None for v in x.values()):
            print(f"{n + 1:3d}  (not written yet)")
            continue
        fl = x["fl"]
        trig = (("T" if fl & 1 else "-") + ("o" if fl & 2 else "-") + ("f" if fl & 4 else "-") + ("w" if fl & 8 else "-")
                + ("R" if fl & 16 else "-"))
        mark = "  <- the retrig" if r == head["tr"] else ""
        print(f"{n + 1:3d}  {trig}  {pct(x['g0']):>9s}   {pct(x['e1']):>5s}    {x['pp'] / 100:5.2f}   "
              f"{x['pk'] / 300:.3f}  {x['dx'] / 500:.3f}{mark}")
    print()
    print("trig: T a trig this block, o a note-off, f the frame's own trig bit, w a note owed, R the voice rested (silent).")
    print("gain(start): the gain the block started at (AMP x velocity as the DSP really had it). ENVF: its level.")
    print("pre-gain: the voice's peak before the gain; peak: the track's (1 = full); step: the largest jump from one")
    print("sample to the next (from the last block's last sample on): a click shows as a step much larger than its neighbours'.")


def wait_and_read(link, now: bool = False, wait: float = 300.0):
    """-> (head, rows, ok)"""
    t0 = time.time()
    head = read_head(link)
    if now:
        return head, read_rows(link, head), True
    n0 = head["n"]
    print("Ready. Play your notes (a note, then the same note again while it sounds); stop as soon as you hear a pop.",
          flush=True)
    last_n, last_change, last_say = n0, time.time(), 0.0
    while True:
        head = read_head(link)
        t = time.time()
        if head["n"] != last_n:
            last_n, last_change = head["n"], t
        if last_n != n0 and t - last_change >= QUIET_S:
            break
        if t - t0 > wait:
            return head, [], False
        if t - last_say > 10.0:
            print(f"  ...({int(t - t0)} s; following voice {head['sl'] or 'none yet'}; captures so far "
                  f"{0 if last_n == n0 else 'some'}). Ctrl+C to read what is there.", flush=True)
            last_say = t
        time.sleep(0.5)
    for _ in range(3):
        print("Reading (about 25 s): play nothing until it is done.", flush=True)
        rows = read_rows(link, head)
        again = read_head(link)
        if again == head:
            return head, rows, True
        print("A note was played while reading; reading the newest one.", flush=True)
        head = again
    return head, rows, False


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
            head, rows, ok = wait_and_read(link, now="--now" in sys.argv)
        except KeyboardInterrupt:
            print("\nStopped. Reading the latest capture as it is (about 25 s)...", flush=True)
            (head, rows), ok = read_all(link), False
    finally:
        port.close()
    if not rows:
        print(f"No capture within 5 minutes (header: {head}): the same voice never got a second note.")
        return 1
    print()
    show(head, rows)
    if not ok:
        print("\n(Notes were played while this was read: the rows may mix two captures.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

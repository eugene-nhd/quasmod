"""VA4 t57: read the pop readout from the unit (dnfw.va.program PD_* / SM_*), over USB MIDI, read-only.

    Needs a build with dnfw.va.program.DIAG = True: the readouts are left out of the program since t60.

    python3 scripts/va4_popdiag.py            run it, play a note; stop at the first pop
    python3 scripts/va4_popdiag.py --now      read the latest capture already there

The DSP follows the VA4 voice that got the last trig and keeps that note's first 64 output samples (two blocks,
1.3 ms), the sample before them, and the trig block's flags, gain at its start and ENVF. The last note before the
playing stops is the one read. This waits for a capture, then for 4 s with no new one, then reads it with the DSP's own
scanner (SysEx 25, as tools/dn2diag.py scan): each value three base-5 digits, each a run of 5 words with one NaN. Needs
mido and python-rtmidi, as dn2diag.py. About 20 s to read.
"""
from __future__ import annotations

import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
sys.path.insert(0, str(HERE.parent / "src"))

import dn2diag as D  # noqa: E402

# dnfw.va.program's PD_* / SM_* and dnfw.waverider.dsp.VA_STATE_L2, copied so this runs on a computer without the
# build's files (test_va4_popdiag holds them equal)
PD_HEAD = ("sl", "n", "fl", "g0", "e1")
SM_N = 64
PD_VALUES = len(PD_HEAD) + 1 + SM_N
PD_RUN = 15
VA_STATE_L2 = 0x20098400
PD_RUNS = 0x6100 + 0x60
SM_SCALE, SM_MID = 150.0, 62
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
    return {f: read_value(link, k) for k, f in enumerate(PD_HEAD[:2])}


def read_rows(link, head):
    """the capture: its block values and its samples (the one before the note first), as floats (None: unread)"""
    x = {f: read_value(link, k) for k, f in enumerate(PD_HEAD) if k >= 2}
    q = [read_value(link, k) for k in range(len(PD_HEAD), PD_VALUES)]
    x["samples"] = [None if v is None else (v - SM_MID) / SM_SCALE for v in q]
    return x


def read_all(link):
    head = read_head(link)
    return head, read_rows(link, head)


def pct(v: int | None) -> str:
    return "?" if v is None else f"{v / 124 * 100:.0f}%"


def show(head, x) -> None:
    if not head["sl"] or head["n"] is None:
        print("Nothing captured yet: play a note (t57 build).")
        return
    fl = x["fl"] or 0
    trig = ("T" if fl & 1 else "-") + ("o" if fl & 2 else "-") + ("f" if fl & 4 else "-") + ("w" if fl & 8 else "-")
    print(f"Voice {head['sl']}: capture {head['n']}. Trig block: flags {trig}, gain at its start {pct(x['g0'])}, "
          f"ENVF {pct(x['e1'])}.")
    s = x["samples"]
    print()
    print("The note's first 64 samples (the first number is the sample before the note):")
    for r in range(0, len(s), 13):
        print("  " + " ".join("   ?  " if v is None else f"{v:+.3f}" for v in s[r:r + 13]))
    ok = [v for v in s if v is not None]
    if len(ok) == len(s):
        d = [abs(b - a) for a, b in zip(s, s[1:])]
        print()
        print(f"Jump into the first sample: {d[0]:.3f}. Largest jump in block 1: {max(d[:32]):.3f}, "
              f"in block 2: {max(d[32:]):.3f}. Peak: {max(abs(v) for v in s):.3f}.")
    print("(Samples are rounded to steps of 0.007; +-0.41 is the most shown.)")


def wait_and_read(link, now: bool = False, wait: float = 300.0):
    """-> (head, rows, ok)"""
    t0 = time.time()
    head = read_head(link)
    if now:
        return head, read_rows(link, head), True
    n0 = head["n"]
    print("Ready. Play one note; if it popped, stop. (If not, play another: the last one is read.)", flush=True)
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
        print("Reading (about 20 s): play nothing until it is done.", flush=True)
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
            print("\nStopped. Reading the latest capture as it is (about 20 s)...", flush=True)
            (head, rows), ok = read_all(link), False
    finally:
        port.close()
    if not rows or rows == []:
        print(f"No capture within 5 minutes (header: {head}).")
        return 1
    print()
    show(head, rows)
    if not ok:
        print("\n(Notes were played while this was read: the samples may mix two captures.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

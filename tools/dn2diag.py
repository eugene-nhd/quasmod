"""v0.34: ask the unit what poisons a voice (docs/timing-model.md), over USB MIDI, read-only.

    python tools/dn2diag.py                      DIAG, then the four scans, in plain words
    python tools/dn2diag.py diag                 the guard's record, the DSP load, the counters
    python tools/dn2diag.py scan ADDR WORDS      non-finite words in any DSP memory range
    python tools/dn2diag.py watch [SECONDS]      the four scans again every two seconds
    python tools/dn2diag.py entries              every pool slot's entry, and whether the DSP will play it
    python tools/dn2diag.py guard [SECONDS]      the DSP's load guard, every named word, and over SECONDS (default
                                                 10) how each moved: notes left out, late blocks, the spare time
                                                 (the stereo budget's), notes owed (stereo lane; SysEx 37 GUARDW)

On macOS and Linux it needs mido and python-rtmidi (pip install mido python-rtmidi); on Windows, tools/winmidi.py.

The scans (each the DSP walking the range, 1,024 words a block, about 2 ms):

    voice 1's P-I delay lines   0x82200000  2048 words     voice 4's   0x82206000
    the 16 voices' L2 state     0x200a0000  4096 words     the PERC state  0x2de180  512

Run it right after a power-on, before any note is played, then after the note that kills
voice 1, then `watch` with nothing playing. A non-finite word before any note says the
memory is poisoned at boot (the fill did not land, or something wrote there); one that
appears while nothing plays says something on the unit writes there; one only after a note
says our own voice made it. Needs a v0.34 build (SysEx commands 24 and 25).
"""

from __future__ import annotations

import pathlib
import struct
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "src"))

from dn2samples import HELLO, Link  # noqa: E402

DIAG, SCAN, ENTRY, GUARDW = 24, 25, 27, 37
SCANS = (("voice 1's P-I delay lines (DDR)", 0x82200000, 2048),
         ("voice 4's P-I delay lines (DDR)", 0x82206000, 2048),
         ("the 16 voices' Machinedrum state (L2)", 0x200A0000, 4096),
         ("the 16 voices' PERC state (L1)", 0x2DE180, 512))


def u32s(p: bytes) -> list[int]:
    return list(struct.unpack(f">{len(p) // 4}I", p[:len(p) // 4 * 4]))


def diag(link: Link) -> dict:
    d = u32s(link.call(DIAG))
    keys = ("wipes", "info", "where", "mask", "since", "load", "load_peak", "skipped", "periods", "frames",
            "scan_count", "scan_first", "scan_done", "scan_seq")
    return dict(zip(keys, d))


def say_diag(d: dict) -> None:
    print(f"DSP load {d['load']} % (peak {d['load_peak'] / 10:.1f} %), {d['frames']:,} audio frames since power-on")
    if d["wipes"]:
        slot, mtype = d["info"] & 0xFF, d["info"] >> 8
        where = d["where"]
        w = ("its delay lines, word %d" % (where & 0x7FFF)) if where & 0x8000 and where != 0xFFFF else "not its delay lines (its own state, its input or the effects)"
        ago = "" if d["since"] == 0xFFFFFFFF else f", the last {d['since'] / 1500:.1f} s ago"
        print(f"the output guard wiped a voice {d['wipes']} time(s){ago}: last voice {slot + 1}, machine type {mtype}, "
              f"the NaN in {w}; voices ever wiped: {[t + 1 for t in range(16) if d['mask'] >> t & 1]}")
    else:
        print("the output guard has wiped no voice since power-on")
    if d["skipped"]:
        print(f"voices left out for DSP time at some point: {[t + 1 for t in range(16) if d['skipped'] >> t & 1]}")


def scan(link: Link, addr: int, words: int, timeout: float = 5.0) -> tuple[int, int]:
    """-> (non-finite words, the first one's index or -1)"""
    p = link.call(SCAN, struct.pack(">II", addr, words))
    seq = struct.unpack(">H", p[:2])[0]
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = diag(link)
        if d["scan_done"] == (seq & 0xFFFF) and d["scan_seq"] == seq:
            first = -1 if d["scan_first"] == 0xFFFFFFFF else d["scan_first"]
            return d["scan_count"], first
        time.sleep(0.05)
    raise TimeoutError("the scan did not finish (is the DSP's link up?)")


def say_scans(link: Link) -> None:
    for name, addr, words in SCANS:
        n, first = scan(link, addr, words)
        if n:
            print(f"  {name}: {n} non-finite word(s), the first at index {first} (address {addr + 4 * first:#010x})")
        else:
            print(f"  {name}: clean")


def entry_verdict(e: bytes, pool: int) -> str:
    """the DSP's entry check (dnfw.sampler.program.entry_check), replayed: '' if it plays"""
    from dnfw.sampler import machines as SM  # noqa: PLC0415
    base, frames, rate, fmt = struct.unpack("<IIII", e)
    if not frames and not base:
        return "empty"
    off = base - pool
    if off < SM.DATA_OFFSET:
        return f"base {off:#x} is before the pool's data ({SM.DATA_OFFSET:#x}): plays as empty"
    if off >= SM.POOL_BYTES:
        return f"base {off:#x} is past the pool ({SM.POOL_BYTES:#x}): plays as empty"
    if frames <= 0 or frames > SM.POOL_BYTES // 4:
        return f"{frames} frames: plays as empty"
    if (fmt & 0xFF) > 1:
        return f"format {fmt & 0xFF}: plays as empty"
    end = off + frames * (2 if fmt & 0xFF else 4)
    if end > SM.POOL_BYTES:
        return f"ends at {end:#x}, past the pool: plays as empty"
    if SM.REC_OFFSET <= off < SM.REC_END:
        return "" if end <= SM.REC_END else f"a recording that runs past the recordings' area ({end:#x} > {SM.REC_END:#x})"
    return ""


def say_entries(link: Link) -> None:
    from dnfw.sampler import machines as SM  # noqa: PLC0415
    for k in range(SM.POOL_SLOTS):
        p = link.call(ENTRY, bytes([k]))
        e, name, pool = p[:16], p[16:24].split(b"\0")[0].decode("ascii", "replace"), struct.unpack(">I", p[24:28])[0]
        base, frames, rate, fmt = struct.unpack("<IIII", e)
        if not frames and not base:
            continue
        v = entry_verdict(e, pool)
        kind = "recording" if SM.REC_OFFSET <= base - pool < SM.REC_END else "sample"
        print(f"slot {k + 1:3d} {name:8s} {kind:9s} at {base - pool:#010x} {frames:9d} frames {rate:6d} Hz "
              f"{'int16' if fmt & 0xFF else 'float32'} slices {fmt >> 8 & 0xFF} flags {fmt >> 16:#x}: {v or 'plays'}")


def _s32(x: int) -> int:
    return x - (1 << 32) if x & 0x80000000 else x


def guard_names() -> dict[int, str]:
    """address -> name of every word the windows carry (dnfw.perc.guard's and dnfw.sampler.stereo's own constants)"""
    from dnfw.perc import guard as G
    from dnfw.sampler import stereo as ST
    lo, hi = G.GUARD, G.GUARD + 64 * 5
    names = {}
    for k, v in vars(G).items():
        if k.isupper() and isinstance(v, int) and lo <= v < hi and v % 4 == 0:
            names.setdefault(v, k)
    for k, v in vars(G).items():              # window 7 (2026-12-24): the plan's words
        if k.isupper() and isinstance(v, int) and G.OWED_L1 <= v < G.OWED_L1 + 0x40 and v % 4 == 0:
            names.setdefault(v, k)
    for base, k in ((G.COST_PERC, "COST_PERC"), (G.COST_SMP, "COST_SMP"), (G.OWED_AGES, "OWED_AGES"),
                    (G.OWED_KEYS, "OWED_KEYS")):
        for t in range(16):
            names[base + 4 * t] = f"{k}[{t + 1}]"
    for k in ("BUDGET", "NEWRES", "STMASK", "FBMASK", "CLAIMS", "REFUSED", "STOFF", "ROOM", "REFWHY"):
        names[getattr(ST, k)] = "ST." + k
    return names


def guard_read(link: Link) -> tuple[dict[int, int], list[int]]:
    """(address -> value, the windows never heard): the windows as the ColdFire last heard them"""
    from dnfw.sampler import machines as SM
    from dnfw.sampler.stereo import guard_win_base
    out, missing = {}, []
    for w in range(SM.GUARD_WINS):
        d = u32s(link.call(GUARDW, bytes([w])))
        if not d or d[0] == 0xFFFFFFFF:
            missing.append(w)
            continue
        base = guard_win_base(w)
        for k, x in enumerate(d[1:1 + SM.GUARD_WIN_WORDS]):
            out[base + 4 * k] = x
    return out, missing


def _voices(mask: int) -> str:
    return ", ".join(str(t + 1) for t in range(16) if mask >> t & 1) or "none"


def say_guard(link: Link, seconds: float) -> None:
    from dnfw.perc import guard as G
    from dnfw.sampler import stereo as ST
    names = guard_names()
    first, missing = guard_read(link)
    for _ in range(20):                       # a moment for every window to come round
        if not missing:
            break
        time.sleep(0.1)
        first, missing = guard_read(link)
    if not first:
        raise SystemExit("no guard window heard yet: is the sequencer's DSP running (the idle packets)?")
    print("the DSP's load guard (cycles; a frame is 666,667):")
    for a in sorted(first):
        if a in names:
            print(f"  {names[a]:<14} {_s32(first[a]):>14,}")
    if missing:
        print(f"  (windows never heard: {missing}: their words are left out above)")
    lo, seen = {}, {"ACTIVE": 0, "STMASK": 0, "FBMASK": 0, "STRUCK": 0}
    hi = {}                                   # ep/stretch (2026-12-24): each sample voice's highest cost word seen
    end = time.time() + seconds
    last = first
    while time.time() < end:
        time.sleep(0.25)
        last = {**last, **guard_read(link)[0]}   # 1.0-t963: a window not heard this time keeps its last words
        for k in ("SPARE", "LIMIT"):
            a = getattr(G, k)
            if a in last:
                lo[k] = min(lo.get(k, 1 << 40), _s32(last[a]))
        for k in seen:
            a = getattr(ST if k in ("STMASK", "FBMASK") else G, k)
            seen[k] |= last.get(a, 0) & 0xFFFF
        for t in range(16):
            x = _s32(last.get(G.COST_SMP + 4 * t, 0))
            if x > hi.get(t, 0):
                hi[t] = x
    print(f"over {seconds:g} s:")
    for k, what in (("SKIPS", "notes left out for time"), ("LATE_BLOCKS", "blocks that ran past their period"),
                    ("MFX_SKIPS", "effect passes left dry")):
        a = getattr(G, k)
        if a in first and a in last:
            print(f"  {what}: {(last[a] - first[a]) & 0xFFFFFFFF:,}")
    for k, what in (("DEMOTES", "stereo notes the guard narrowed to mono (short of time)"),
                    ("STEALS", "notes the guard stole (short of time, oldest first)")):
        a = getattr(G, k)
        if a in first and a in last:
            print(f"  {what}: {(last[a] - first[a]) & 0xFFFFFFFF:,}")
    for k, what in (("CLAIMS", "stereo notes played in stereo"), ("REFUSED", "stereo notes played in mono (no time or no slot)")):
        a = getattr(ST, k)
        if a in first and a in last:
            print(f"  {what}: {(last[a] - first[a]) & 0xFFFFFFFF:,}")
    if ST.REFWHY in first and ST.REFWHY in last:
        d = [((last[ST.REFWHY] >> 8 * k) - (first[ST.REFWHY] >> 8 * k)) & 0xFF for k in range(4)]
        print(f"    why, each: no slot free {d[0]}, no room for time {d[1]}, the block's budget {d[2]}, "
              f"the guard cutting voices {d[3]} (each counts to 255, then wraps)")
    if "SPARE" in lo:
        print(f"  the least spare time seen: {lo['SPARE']:,} cycles ({lo['SPARE'] / G.FRAME_CYCLES:.1%} of a frame;"
              " below 0: a block ran late)")
    if "LIMIT" in lo:
        print(f"  the lowest limit seen: {lo['LIMIT']:,}")
    print("  sample voices seen (a voice is not a track: a retriggered note takes a new voice while the old one fades):")
    print(f"    playing:                {_voices(seen['ACTIVE'])}")
    print(f"    in stereo:              {_voices(seen['STMASK'])}")
    print(f"    a stereo note in mono:  {_voices(seen['FBMASK'])}")
    print(f"    cut for time (struck):  {_voices(seen['STRUCK'])}")
    if ST.STOFF in last:
        print(f"    set MONO (FUNC + D):    {_voices(last[ST.STOFF] & 0xFFFF)}")
    if ST.ROOM in last:
        r = last[ST.ROOM] - (1 << 32) if last[ST.ROOM] & 0x80000000 else last[ST.ROOM]
        print(f"  the last stereo check's room: {r:,} cycles ({'short: played mono' if r < 0 else 'enough: played stereo'})")
    print(f"  each sample voice's highest cost seen (cycles a block, sampled 4 times a second): "
          f"{ {t + 1: f'{x:,}' for t, x in sorted(hi.items())} or 'none'}")
    ages = {t + 1: last.get(G.OWED_AGES + 4 * t, 0) for t in range(16) if last.get(G.OWED_AGES + 4 * t, 0)}
    print(f"  late notes: each voice's last one, the blocks it waited: {ages or 'none since power-on'} (at most "
          f"{G.OWED_LIFE}; a note that would wait longer is dropped)")


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    port_name = "Digitone II"
    if "--port" in args:
        k = args.index("--port")
        port_name = args[k + 1]
        del args[k:k + 2]
    if sys.platform == "win32":
        import winmidi  # noqa: PLC0415
        port = winmidi.Port(port_name)
    else:                                        # macOS, Linux: mido + python-rtmidi (tools/anymidi.py, De-Pattern's)
        import anymidi  # noqa: PLC0415
        port = anymidi.Port(port_name)
    try:
        link = Link(port)
        proto = struct.unpack(">H", link.call(HELLO)[:2])[0]
        if proto < 5:
            raise SystemExit(f"sample link {proto}: a v0.34 build is needed")
        cmd = args[0] if args else "all"
        if cmd == "diag":
            say_diag(diag(link))
        elif cmd == "scan":
            n, first = scan(link, int(args[1], 0), int(args[2], 0))
            print(f"{n} non-finite word(s)" + (f", the first at index {first}" if n else ""))
        elif cmd == "entries":
            if proto < 6:
                raise SystemExit("ENTRY needs a v0.35 build")
            say_entries(link)
        elif cmd == "guard":
            if proto < 8:
                raise SystemExit("GUARDW needs the stereo lane's build (sample link 8)")
            say_guard(link, float(args[1]) if len(args) > 1 else 10.0)
        elif cmd == "watch":
            end = time.time() + (float(args[1]) if len(args) > 1 else 60.0)
            while time.time() < end:
                print(time.strftime("%H:%M:%S"))
                say_scans(link)
                time.sleep(2.0)
        else:
            say_diag(diag(link))
            print("scans:")
            say_scans(link)
    finally:
        port.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

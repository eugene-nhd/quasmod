"""v0.645: the sequencer under load, with an FX route set, in the ColdFire emulator.

    DT2_SECTIONS=../sec111 python scripts/emu_seq_load.py BUILD_DIR [--snapshot SNAP] [--json OUT]

BUILD_DIR holds section_3_MAIN_OS.bin (as ship_gate's work/build). The owner's spec (2026-11-27): "sequencer
checks under load (pattern mode, song mode / Song Edit, Note Edit, arpeggiator ... and routing)"; then "Just do a
sequence test and get the run ready". One fixed scenario through scripts/emu_waverider_menu.py, the audio
interrupt firing on its own at its real rate throughout (digikit's SSI0/eDMA event source: the frame build and the
mod's per-frame work, the route record's sending included, preempting the UI as on the unit), the sequencer's ISR
entered four times a tick (emu_jump.py's measure):

- track 1 a ONESHOT (the sample pool of gate 6h), its arp on; track 9 the FX machine; A01 and A02 16 steps at 1x;
- TRACK ROUTING (the FX page's YES): track 1 routed to track 9 on A01 (hold [TRIG] 1, press [TRIG] 9);
- PLAY; KEYBOARD and a [TRIG] held while it ticks (the arp playing); the FX page, the ARP page and KEYBOARD's
  setup (FUNC + KEYBOARD: its MODE, the note and chord memories NOTE EDIT keeps) each up while it plays;
- pattern mode: A02 cued with PTN + [TRIG] 2 while A01 plays; at A01's end A02 plays; while the live kit is still
  A01's the routes stay A01's; with the live kit A02's (set as stock's pattern change sets it on the unit: what does
  that does not run in this emulator) our routes follow (A02 has none: the DSP's record has none);
- A01 cued through stock's cue routine (0x400d93f0, the way songs, chains and program changes cue): A01 plays again,
  and with its kit live, its route is back, in the record too;
- SONG pressed, then held (its popup), while it plays: the sequencer still going (last: it may set song mode);
- STOP, and the last probe (out of everything, two page keys each change the screen).

Fails (emu_fuzz_ui.judge, as the fuzz step) on a memory fault in the mod's code, a heap free() of a stack address, a
CPU exception, the audio interrupt no longer delivered, more than one audio frame in twenty over its budget, or the
probe; and on any of this scenario's own facts. Prints `seq load: PASS` or `seq load: FAIL`.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import struct
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src"))

import emu_fuzz_ui as FZ                                   # noqa: E402

KIT, SOUND = FZ.KIT, FZ.SOUND
P0, PSTRIDE = 0x4121898C, 122478                           # pattern n at P0 + n * PSTRIDE (emu_jump.py)
K0, KSTRIDE = 0x4210C08C, 23921                            # pattern n's kit at K0 + n * KSTRIDE
KIT_LIVE = 0x800052A0                                      # the live kit: &kits[the active pattern] (route.c)
LEN, MODE, SCALE = 122196, 122201, 122202
SEQ_PAT, SEQ_GLOBAL = 0x42C5A9A0, 0x42C5A9D0               # the playing pattern, the global step (emu_jump.py)
CUE = 0x400D93F0                                           # stock's cue routine (songs, chains, program changes)
CUE_BUF = 0x46A22000                                       # the cue's entry (above the runner's stack, mapped)
ARP_STATE = 0x405984A8                                     # the arp's step counter (emu_fuzz_ui's arp scenario)
ROUTE_WORDS, ROUTE_MASKS = 15, 1                           # dnfw.mfx2.program's (test_route_layout holds them)
FX_TRACK, SRC_TRACK = 8, 0                                 # track 9 the FX machine, track 1 routed to it
# (two [TRIG]s of one group of eight cannot be held at once through emulib.panel's press: [TRIG] 1 and 9 are in
# two groups, so 1 stays held while 9 is pressed, as two fingers would)
TRIG = lambda k: 25 + k                                    # noqa: E731  (codes 25..40)
PLAY, STOP, PTN, SONG, KEYB, FUNC, ARP, FX = 20, 21, 23, 24, 18, 17, 53, 5
# (ARP is 53 here: its page, ARPEGGIATOR > TRACK 1, seen on this run's screen, as emu_fuzz_ui.py has it; 51 is
# claimed by no view on the pages this scenario visits)


def steps(lay) -> list[str]:
    from dnfw.sampler import machines as SMx
    from dnfw.mfx import fxmachine as FXM
    s0, sfx = KIT + 52 + SOUND * SRC_TRACK, KIT + 52 + SOUND * FX_TRACK
    st = ["wait:2", f"poke:{s0 + 0xDE:#x}:{SMx.TYPE_OF['ONESHOT']:02x}", f"poke:{s0 + 0x6A:#x}:0100",
          f"poke:{sfx + 0xDE:#x}:{FXM.FX_TYPE:02x}"]
    for n in (0, 1):                                       # A01, A02: 16 steps, per pattern, 1x
        p = P0 + PSTRIDE * n
        st += [f"poke:{p + LEN:#x}:0010", f"poke:{p + MODE:#x}:00", f"poke:{p + SCALE:#x}:02"]
    st += FZ.pool_steps(lay) + ["wait:6", "tap:2", "wait:8", "alive:start"]
    st += FZ.arp_steps(SRC_TRACK, 2)

    def snap(tag):                                         # what the scenario's facts read, at TAG
        return [f"mem:{lay['rt_mask']:#x}:32", f"mem:{lay['rt_pat_cur']:#x}:4", f"mem:{lay['rt_cur']:#x}:4",
                f"mem:{lay['rt_words']:#x}:{8 * ROUTE_WORDS}", f"mem:{SEQ_PAT:#x}:4", f"mem:{SEQ_GLOBAL:#x}:4",
                f"mem:{ARP_STATE:#x}:4", f"alive:{tag}"]
    # TRACK ROUTING from the FX page (YES), 1 > 5 on A01, NO back
    st += [f"tap:{FX}", "wait:6", "yes", "wait:8", "png:routing", f"press:{TRIG(SRC_TRACK)}", "wait:2",
           f"press:{TRIG(FX_TRACK)}", "wait:2", f"release:{TRIG(FX_TRACK)}", "wait:2", f"release:{TRIG(SRC_TRACK)}",
           "wait:4", "png:routed", "no", "wait:6", "tap:2", "wait:4"]
    st += snap("routed")
    # PLAY; KEYBOARD and [TRIG] 1 held while it ticks (the arp); the pages up while it plays
    st += [f"tap:{PLAY}", "wait:2", "seq:6", f"tap:{KEYB}", "wait:4", f"press:{TRIG(0)}", "wait:2", "seq:12",
           "png:arp_held", f"release:{TRIG(0)}", "seq:6", f"tap:{KEYB}", "wait:4"]
    st += snap("playing")
    st += [f"tap:{FX}", "wait:4", "seq:6", "png:fx_playing", "no", "wait:4",
           f"tap:{ARP}", "wait:6", "seq:6", "png:arp_page", "no", "wait:4",
           f"press:{FUNC}", "wait:2", f"tap:{KEYB}", "wait:2", f"release:{FUNC}", "wait:6", "seq:6",
           "png:keyboard_setup", "no", "wait:4", "tap:2", "wait:4"]
    st += snap("pages")
    # pattern mode: A02 cued with PTN + [TRIG] 2 while A01 plays, then on past A01's end (16 steps, 96 ticks)
    st += [f"press:{PTN}", "wait:3", f"tap:{TRIG(1)}", "wait:3", f"release:{PTN}", "wait:4"]
    st += snap("cued")
    st += ["seq:100", "wait:4"]
    st += snap("a02_pre")
    # (the live kit becomes A02's as stock's pattern change sets it on the unit: the sequencer's ISR switches the
    # pattern, and what then points the live kit at the new pattern's kit does not run in this emulator -- A02 played
    # here on A01's kit, with or without a kit in the cue's entry. Set here as it would be, then the audio interrupt's
    # rt_follow must take A02's routes up and send them)
    st += [f"poke:{KIT_LIVE:#x}:{K0 + KSTRIDE:08x}", "wait:6"]
    st += snap("a02")
    # A01 cued as a song row cues it (stock's cue routine), then on past A02's end
    entry = struct.pack(">IIhhh2xib3x", P0, K0, -1, -1, 0, -1, -1)[:24]
    st += [f"poke:{CUE_BUF:#x}:{entry.hex()}", f"call:{CUE:#x}:{CUE_BUF:#x}:1", "seq:100", "wait:4",
           f"poke:{KIT_LIVE:#x}:{K0:08x}", "wait:6"]
    st += snap("a01")
    # SONG pressed, then held (its popup), while it plays: last, as it may set song mode (an empty song here)
    st += [f"tap:{SONG}", "wait:6", "seq:6", "png:song", f"press:{SONG}", "wait:10", "seq:6", "png:song_held",
           f"release:{SONG}", "wait:4", "seq:6", "no", "wait:4", "tap:2", "wait:4"]
    st += snap("song")
    st += [f"tap:{STOP}", "wait:6", "alive:stopped"]
    st += ["no", "wait:4", "no", "wait:4", "tap:3", "wait:8", "alive:p1", "png:p1", "tap:2", "wait:8", "alive:p2",
           "png:p2"]
    return st


def read(mem: dict, lay) -> dict:
    """the snap() reads, in order, into one record a tag (the runner keys a repeated address by its order)"""
    want = [("mask", lay["rt_mask"]), ("pat_cur", lay["rt_pat_cur"]), ("cur", lay["rt_cur"]),
            ("words", lay["rt_words"]), ("seq_pat", SEQ_PAT), ("global", SEQ_GLOBAL), ("arp", ARP_STATE)]
    keys = list(mem)
    out, i = [], 0
    while i + len(want) <= len(keys):
        rec = {}
        for (name, va), k in zip(want, keys[i:i + len(want)]):
            assert k.split("@")[0] == f"{va:#x}", (k, va)
            rec[name] = bytes.fromhex(mem[k])
        m = struct.unpack(">16H", rec["mask"])
        cur = struct.unpack(">I", rec["cur"])[0] & 1
        w = struct.unpack(f">{2 * ROUTE_WORDS}I", rec["words"])[cur * ROUTE_WORDS:(cur + 1) * ROUTE_WORDS]
        sent = {}
        for s_ in range(16):
            bits = (w[ROUTE_MASKS + s_ // 2] >> (16 * (s_ & 1))) & 0xFFFF
            if bits:
                sent[s_] = [t for t in range(16) if bits >> t & 1]
        out.append({"routes": {s_: [t for t in range(16) if m[s_] >> t & 1] for s_ in range(16) if m[s_]},
                    "sent": sent, "sum_ok": w[-1] == sum(w[:-1]) & 0xFFFFFFFF,
                    "pat_cur": struct.unpack(">i", rec["pat_cur"])[0],
                    "playing": (struct.unpack(">I", rec["seq_pat"])[0] - P0) // PSTRIDE,
                    "global": struct.unpack(">I", rec["global"])[0], "arp": rec["arp"].hex()})
        i += len(want)
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("build_dir", type=pathlib.Path)
    p.add_argument("--venv", default=str(ROOT.parent / "digikit/.venv/bin/python"))
    p.add_argument("--snapshot", default=str(ROOT.parent / "digikit/out/snapshots/dn2-1.11/ui800M-v014.snap"))
    p.add_argument("--isr-frame", type=int, default=75_000, help="as emu_fuzz_ui.py's")
    p.add_argument("--json", type=pathlib.Path)
    a = p.parse_args(argv)
    from dnfw.mods import waverider as W
    lay = W.SPEC["layout"]
    env = {**os.environ, "DT2_MAIN_IMG": str(pathlib.Path(os.environ["DT2_SECTIONS"]) / "section_3_MAIN_OS.bin"),
           "DNFW_EMU_FLAGS": '{"weakptr": false}'}
    work = a.build_dir.parent / "seqload"
    work.mkdir(exist_ok=True)

    def run(name, st):
        js = work / f"{name}.json"
        (work / f"{name}.steps.txt").write_text(",".join(st))
        cmd = [a.venv, "-u", "scripts/emu_waverider_menu.py", "--root", str(ROOT), "--build", str(a.build_dir),
               "--snapshot", a.snapshot, "--steps", "@" + str(work / f"{name}.steps.txt"),
               "--png-dir", str(work / name), "--json", str(js), "--isr-frame", str(a.isr_frame)]
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
        if proc.returncode != 0 or not js.exists():
            return None, proc.stdout[-1500:] + proc.stderr[-1500:]
        return json.loads(js.read_text()), ""

    # the baseline: the same pool, nothing pressed (the pages stock touches anyway), as the fuzz step's
    base, why = run("baseline", FZ.seed_steps(lay, 0, 0, True))
    if base is None:
        print("FAIL: the baseline run did not finish:", why)
        print("\n  seq load: FAIL")
        return 1
    baseline_pages = {f.get("page") for f in base.get("faults", [])}
    r, why = run("seqload", steps(lay))
    if r is None:
        print("FAIL: the scenario did not finish:", why)
        print("\n  seq load: FAIL")
        return 1
    ok, info = FZ.judge(r, lay, baseline_pages, True)
    f = info["facts"]
    tags = [x["name"] for x in r.get("alive", []) if x["name"] in ("routed", "playing", "pages", "cued", "a02_pre", "a02", "a01", "song")]
    recs = dict(zip(tags, read(r.get("memory", {}), lay)))
    g = lambda t, k: recs.get(t, {}).get(k)                # noqa: E731
    want = {SRC_TRACK: [FX_TRACK]}
    f["TRACK ROUTING: 1 > 9 on A01, in the DSP's record too"] = (
        g("routed", "routes") == want and g("routed", "sent") == want and g("routed", "sum_ok") is True)
    f["the sequencer played (the global step went on from PLAY to STOP)"] = (
        (g("routed", "global") or 0) < (g("playing", "global") or 0) < (g("pages", "global") or 0)
        < (g("a02", "global") or 0) < (g("a01", "global") or 0))
    f["the arp ran while KEYBOARD and [TRIG] 1 were held (its step counter changed)"] = (
        g("routed", "arp") is not None and g("routed", "arp") != g("playing", "arp"))
    f["the pages up while it plays (FX, ARP, KEYBOARD's setup): A01 still playing, its route kept"] = (
        g("pages", "playing") == 0 and g("pages", "routes") == want and g("pages", "sent") == want)
    f["pattern mode: A02 cued with PTN + [TRIG] 2 plays at A01's end (stock's sequencer)"] = (
        g("cued", "playing") == 0 and g("a02_pre", "playing") == 1)
    f["while the live kit is still A01's (pattern and kit disagree), the routes stay A01's: no half switch"] = (
        g("a02_pre", "pat_cur") == 0 and g("a02_pre", "routes") == want and g("a02_pre", "sent") == want)
    f["the live kit A02's: the routes follow it at the next periods (A02: none, none sent to the DSP)"] = (
        g("a02", "playing") == 1 and g("a02", "pat_cur") == 1 and g("a02", "routes") == {}
        and g("a02", "sent") == {} and g("a02", "sum_ok") is True)
    f["A01 cued as songs and chains cue (stock's cue routine): it plays again, its route back, in the record too"] = (
        g("a01", "playing") == 0 and g("a01", "pat_cur") == 0 and g("a01", "routes") == want
        and g("a01", "sent") == want and g("a01", "sum_ok") is True)
    f["SONG pressed and held (its popup) while it plays: the sequencer still going"] = (
        (g("song", "global") or 0) > (g("a01", "global") or 0))
    ok = all(f.values())
    isr = r.get("isr") or {}
    notes = {"states": {t: {k: v for k, v in rec.items()} for t, rec in recs.items()},
             "isr": isr, "budget": a.isr_frame, "calls": r.get("direct_calls", [])[:4],
             "screens": sorted(r.get("screens", {})), "new_faults": info.get("new_faults"),
             "exceptions": info.get("exceptions")}
    for k, v in f.items():
        print(f"  {'ok  ' if v else 'FAIL'}  {k}")
    print(f"  audio frames: {isr.get('delivered')} delivered, cost max {isr.get('cost_max')} / mean "
          f"{isr.get('cost_mean')} of {a.isr_frame} instructions, {isr.get('overruns')} over")
    print(json.dumps(notes["states"], default=str))
    if a.json:
        a.json.write_text(json.dumps({"ok": ok, "facts": f, "notes": notes}, indent=1, default=str))
    print(f"\n  seq load: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

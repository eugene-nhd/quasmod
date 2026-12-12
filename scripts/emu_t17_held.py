"""T17 round 2 (owner, 2026-12-10: "tries to reduce dropouts and like audio mutes ... optimized to be more accurate"):
voices held on later tracks while earlier tracks start notes, in the SHARC runner, on emu_fx_load's timed clock. The
case round 2's settled-voice estimate (dnfw.perc.program.settle_check) is for: a Monomachine voice already playing
is left out, and after a second time in its note stolen until its next note, because the voices before it in the
frame started notes and T17 expected it to cost its machine's floor (53,300..60,000) though it costs 7k..21k.

    python scripts/emu_t17_held.py --image ../Digitone_II_OS1.11.syx --digikit DK [--only LN,LS,LM] [--check] --json OUT

Tracks HELD are noted at block 1 only; tracks HIT at block FIRST (17) and every NOTE (24) blocks after; 64 blocks.
  LN   tracks 1..7 GND-NOIS hit, 8..15 GND-NOIS held
  LS   tracks 1..7 GND-NOIS hit, 8..12 SWAVE-SAW held
  LM   tracks 1..4 SWAVE-PULS hit, 5..15 GND-SIN held
Every machine at its defaults, the DN2's middle note; the ONESHOT sample voice as in every emu_fx_load config. Each
block, a track SOUNDS if its buffer after PERC is not all zero (the guard zeroes a voice it leaves out).
--check: emu_fx_load's own checks (no frame overrun, every DDR write in place, every block at most 0.97 of the
frame); in every project at least as many voice-blocks sound as T17 as first delivered (T17_FIRST, Claude's runs of
build 48fd432e, 2026-12-10), held tracks and all tracks.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src")]

import emu_fx_load as E                              # noqa: E402
from dnfw.mnm import machines as MMx                 # noqa: E402

R, FR, SM, dsp, m2 = E.R, E.FR, E.SM, E.dsp, E.m2
BUFFERS = 0x254A60                                   # the track buffers' pointers
HIT, HELD = "hit", "held"
BLOCKS, FIRST, NOTE = 64, 17, 24
N = MMx.NAMES.index
PROJ = {"LN": {t: (N("GND-NOIS"), HIT if t <= 7 else HELD) for t in range(1, 16)},
        "LS": {t: (N("GND-NOIS") if t <= 7 else N("SWAVE-SAW"), HIT if t <= 7 else HELD) for t in range(1, 13)},
        "LM": {t: (N("SWAVE-PULS") if t <= 4 else N("GND-SIN"), HIT if t <= 4 else HELD) for t in range(1, 16)}}
# T17 as first delivered (48fd432e), Claude's runs, 2026-12-10: voice-blocks sounding over the 64 (held tracks, all)
T17_FIRST = {"LN": (171, 493), "LS": (175, 504), "LM": (496, 680)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", type=pathlib.Path, required=True)
    ap.add_argument("--digikit", type=pathlib.Path, default=None)
    ap.add_argument("--only", default="LN,LS,LM")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", type=pathlib.Path, required=True)
    a = ap.parse_args(argv)
    only = [x for x in a.only.split(",") if x]
    assert all(x in PROJ for x in only), only
    for n, tr in PROJ.items():
        E.CONFIGS[n] = (f"ONESHOT + {len(tr)} voices ({n}): later tracks held from block 1, earlier noted from "
                        f"{FIRST} every {NOTE} (T17 round 2)", {}, {})
    E.OVERLOAD = E.OVERLOAD + tuple(PROJ)
    cur = {"name": None}
    rec: dict = {}

    def frames_for(sound, machines, fxt, extra=None, own=None, once=False, self_fx=None):
        tracks = PROJ[cur["name"]]

        def fb(b):
            f = R.base_frame(sound, machines, t0=E.ONE, overrides=R.smp_words({SM.SAMP_REC: 4}),
                             trigger=b % NOTE == 1)
            for t in range(1, 16):
                f.header(FR.MACHINE, t, E.MIDI)
            for t, (k, role) in tracks.items():
                f.header(FR.MACHINE, t, MMx.TYPES[k])
                for slot, w in R.mnm_words(k, None).items():
                    f.param(t, slot, w)
                if (b == 1) if role == HELD else (b >= FIRST and (b - FIRST) % NOTE == 0):
                    f.trigger(t)
            for v in range(16):
                f.put(0xA5A + 2 * v, v)
            return f.to_bytes()
        return fb
    E.frames_for = frames_for
    orig_run, orig_fix = E.run, R.fixups

    def run(init, sound, machines, name, blocks, timed, counts):
        cur["name"] = name
        rec[(name, timed)] = []
        return orig_run(init, sound, machines, name, blocks, timed, counts)
    E.run = run

    def fixups(hooks):
        hooks = dict(hooks)
        prev = hooks.get(dsp.PING_SW)

        def at_ping(r):
            if prev:
                prev(r)
            rows = rec.get((cur["name"], True))
            if rows is None:
                return
            w = lambda x: m2.word(r.state, x) or 0                 # noqa: E731
            row = {}
            for t in PROJ[cur["name"]]:
                p = w(BUFFERS + 4 * t)
                row[t] = int(any(w(p + 4 * i) & 0x7FFFFFFF for i in range(32)))
            rows.append(row)
        hooks[dsp.PING_SW] = at_ping
        return orig_fix(hooks)
    R.fixups = fixups
    fx_json = a.json.with_suffix(".fxload.json")
    argv2 = ["--image", str(a.image), "--blocks", str(BLOCKS), "--only", ",".join(only), "--json", str(fx_json),
             "--check"]
    if a.digikit:
        argv2 += ["--digikit", str(a.digikit)]
    rc = E.main(argv2)
    rep = json.loads(fx_json.read_text()) if fx_json.exists() else {}
    out = {"rc": rc, "blocks": BLOCKS, "first": FIRST, "note": NOTE, "configs": {}}
    checks = [(rc == 0, f"emu_fx_load's own checks (rc {rc})")]
    for n in only:
        c = rep.get("configs", {}).get(n)
        rows = rec.get((n, True), [])
        held = [t for t, x in PROJ[n].items() if x[1] == HELD]
        snd = sum(sum(r.values()) for r in rows)
        hs = sum(r.get(t, 0) for r in rows for t in held)
        per = {t: sum(r.get(t, 0) for r in rows) for t in PROJ[n]}
        out["configs"][n] = {"sounding": snd, "held_sounding": hs, "voice_blocks": sum(len(r) for r in rows),
                             "per_track": per, "rows": rows,
                             **{k: (c or {}).get(k) for k in ("ok", "peak_load", "overruns", "voices_left_out")}}
        was_h, was = T17_FIRST[n]
        print(f"{n}: sounding {snd} voice-blocks (T17 {was}), held tracks {hs} (T17 {was_h}); per track "
              f"{[per[t] for t in sorted(per)]}; peak {(c or {}).get('peak_load')}; left out "
              f"{(c or {}).get('voices_left_out')}")
        checks.append((c is not None and len(rows) == BLOCKS, f"{n}: the passage ran ({len(rows)} of {BLOCKS} blocks)"))
        checks.append((hs >= was_h and snd >= was, f"{n}: at least as many voice-blocks sound as T17's, held tracks "
                                                   f"{hs} >= {was_h} and all {snd} >= {was}"))
    out["checks"] = {msg: ok for ok, msg in checks}
    out["ok"] = all(ok for ok, _ in checks)
    a.json.write_text(json.dumps(out, indent=1))
    for ok, msg in checks:
        print(("ok   " if ok else "FAIL ") + msg)
    print("held:", "PASS" if out["ok"] else "FAIL")
    return 0 if out["ok"] or not a.check else 1


if __name__ == "__main__":
    sys.exit(main())

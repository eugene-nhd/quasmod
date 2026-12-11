"""0.648-t17 (owner, 2026-12-09: "Optimize so no overruns occur, ensure other machines are protected"): SWAVE-SAW,
SWAVE-PULS and SWAVE-ENS pushed past what a frame holds, on emu_fx_load's timed clock (the SHARC emulator; the stock
mixer and its effects are the frame's tail).

    python scripts/emu_t17_swave_overload.py --image ../Digitone_II_OS1.11.syx [--blocks 96] --json OUT

The projects (every note in one block, again every NOTE blocks; the passage's ONESHOT on track 0). HEAVY: each machine's
heaviest knobs on the DN2's top note (emu_voice_costs.HEAVY, TOP_NOTE: every oscillator and sub heard, the most steps a
block); the others at their defaults:
  W4    SWAVE-SAW, 2 SWAVE-PULS and SWAVE-ENS at their defaults: a light project. No voice left out, no effect left dry.
  W15P  15 SWAVE-PULS voices (tracks 1..15), HEAVY. OVERLOAD.
  W15M  15 voices, SAW, PULS and ENS by turns, HEAVY. OVERLOAD.
  W6R   ONESHOT -> 6 x Reverb chained (tracks 4..9), SWAVE-PULS on 1, 2, 3 and SWAVE-ENS on 10, 11, 12, HEAVY: T15's
        XR6F with SWAVE where it had FM Tone. OVERLOAD.
Checked, as emu_fx_load checks its own (emu_fx_load.check): every project runs every block with no frame overrun and
every DDR write of our pass inside the effects' rooms or the tracks' own blocks (ENS's chorus line is its slot's delay
area); an OVERLOAD project's every block at most OVERLOAD_PEAK (0.97) of the frame (the voices the guard leaves out are
reported, not limited); W4 as LIGHT. And every SWAVE voice of W4 plays (its cost word above 0 in some block).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src")]

import emu_fx_load as E                              # noqa: E402
import emu_voice_costs as VC                         # noqa: E402
from dnfw.mnm import machines as MMx                 # noqa: E402

R, FR, SM, G, dsp, m2 = E.R, E.FR, E.SM, E.G, E.dsp, E.m2
NOTE = 8
SAW, PULS, ENS = (MMx.NAMES.index(n) for n in ("SWAVE-SAW", "SWAVE-PULS", "SWAVE-ENS"))
# config -> {track: (machine, heavy)}
SW = {"W4": {1: (SAW, False), 2: (PULS, False), 3: (PULS, False), 10: (ENS, False)},
      "W15P": {t: (PULS, True) for t in range(1, 16)},
      "W15M": {t: ((SAW, PULS, ENS)[t % 3], True) for t in range(1, 16)},
      "W6R": {1: (PULS, True), 2: (PULS, True), 3: (PULS, True), 10: (ENS, True), 11: (ENS, True), 12: (ENS, True)}}
_xf, _xr = E._x_chain(E.P2.REVERB, E.REVERB, (4, 5, 6, 7, 8, 9))
E.CONFIGS["W4"] = ("ONESHOT + SWAVE SAW, 2 PULS, ENS at their defaults (0.648-t17)", {}, {})
E.CONFIGS["W15P"] = ("ONESHOT + 15 SWAVE-PULS voices, heaviest, top note, every note in one block (0.648-t17)", {}, {})
E.CONFIGS["W15M"] = ("ONESHOT + 15 SWAVE voices, SAW, PULS, ENS by turns, heaviest, top note (0.648-t17)", {}, {})
E.CONFIGS["W6R"] = ("ONESHOT -> 6 x Reverb chained, 3 SWAVE-PULS + 3 SWAVE-ENS tracks, heaviest (0.648-t17)", _xf, _xr)
E.OVERLOAD = E.OVERLOAD + ("W15P", "W15M", "W6R")
E.LIGHT = E.LIGHT + ("W4",)
CURRENT: dict = {"name": None}
REC: dict = {}


def install() -> None:
    def frames_for(sound, machines, fxt, extra=None, own=None, once=False, self_fx=None):
        sw = SW[CURRENT["name"]]

        def fb(b):
            noted = b % NOTE == 1
            f = R.base_frame(sound, machines, t0=E.ONE, overrides=R.smp_words({SM.SAMP_REC: 4}), trigger=noted)
            for t in range(1, 16):
                f.header(FR.MACHINE, t, E.MIDI)
            for t, (k, heavy) in sw.items():
                f.header(FR.MACHINE, t, MMx.TYPES[k])
                for slot, w in R.mnm_words(k, VC.HEAVY[MMx.NAMES[k]] if heavy else None).items():
                    f.param(t, slot, w)
                if heavy:
                    f.header(FR.NOTE, t, VC.TOP_NOTE)
                if noted:
                    f.trigger(t)
            for t, (ftype, cells) in fxt.items():
                f.header(FR.MACHINE, t, E.FXM.FX_TYPE)
                f.sound(t, {**machines.get(E.FXM.FX_TYPE, {}), **R.mfx_settings(**cells)})
                f.header(FR.FILTER, t, ftype)
                if noted:
                    f.trigger(t)
            for v in range(16):
                f.put(0xA5A + 2 * v, v)
            return f.to_bytes()
        return fb
    E.frames_for = frames_for
    orig_run, orig_fix = E.run, R.fixups

    def run(init, sound, machines, name, blocks, timed, counts):
        CURRENT["name"] = name
        REC[(name, timed)] = []
        return orig_run(init, sound, machines, name, blocks, timed, counts)
    E.run = run

    def fixups(hooks):
        hooks = dict(hooks)
        prev = hooks.get(dsp.PING_SW)

        def at_ping(r):
            if prev:
                prev(r)
            rows = REC.get((CURRENT["name"], True))
            if rows is not None:
                rows.append([m2.word(r.state, G.COST_PERC + 4 * t) or 0 for t in range(16)])
        hooks[dsp.PING_SW] = at_ping
        return orig_fix(hooks)
    R.fixups = fixups


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", type=pathlib.Path, required=True)
    ap.add_argument("--digikit", type=pathlib.Path, default=None)
    ap.add_argument("--blocks", type=int, default=96)
    ap.add_argument("--only", default="W4,W15P,W15M,W6R")
    ap.add_argument("--json", type=pathlib.Path, required=True)
    a = ap.parse_args(argv)
    install()
    fx_json = a.json.with_suffix(".fxload.json")
    fx_argv = ["--image", str(a.image), "--blocks", str(a.blocks), "--only", a.only, "--json", str(fx_json), "--check"]
    if a.digikit:
        fx_argv += ["--digikit", str(a.digikit)]
    rc = E.main(fx_argv)
    facts = {"emu_fx_load's checks (no overrun; DDR writes in their rooms; OVERLOAD at most 0.97 of the frame; "
             "W4 nothing left out)": rc == 0}
    played, worst = {}, {}
    for name in a.only.split(","):
        rows = REC.get((name, True), [])
        played[name] = {t: sum(1 for row in rows if row[t] > 0) for t in SW[name]}
        worst[name] = {t: max((row[t] for row in rows), default=0) for t in SW[name]}
    if "W4" in played:
        facts[f"W4: every SWAVE voice plays (blocks with a cost, by track: {played['W4']})"] = (
            bool(played["W4"]) and all(v > 0 for v in played["W4"].values()))
    report = {"blocks": a.blocks, "note_every": NOTE, "played_blocks": played, "worst_cost": worst, "checks": facts,
              "fxload": json.loads(fx_json.read_text()) if fx_json.is_file() else None}
    a.json.write_text(json.dumps(report, indent=1))
    for name, v in played.items():
        print(f"{name}: blocks each SWAVE voice played {v}; its worst cost word {worst[name]}")
    for k, v in facts.items():
        print(f"  {'ok  ' if v else 'FAIL'}  {k}")
    ok = all(facts.values())
    print(f"\n  swave overload: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

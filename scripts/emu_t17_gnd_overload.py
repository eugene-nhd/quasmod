"""0.648-t17 (owner, 2026-12-09: "Optimize so no overruns occur, ensure other machines are protected"): GND-SIN and
GND-NOIS pushed past what a frame holds, on emu_fx_load's timed clock (the SHARC emulator; the stock mixer and its
effects are the frame's tail).

    python scripts/emu_t17_gnd_overload.py --image ../Digitone_II_OS1.11.syx [--blocks 96] --json OUT

The projects (every note in one block, again every NOTE blocks; the passage's ONESHOT on track 0):
  G4    2 GND-SIN + 2 GND-NOIS: a light project. No voice left out, no effect left dry.
  G15N  15 GND-NOIS voices (tracks 1..15). OVERLOAD.
  G15M  15 voices, GND-SIN and GND-NOIS by turns. OVERLOAD.
  G6R   ONESHOT -> 6 x Reverb chained (tracks 4..9), GND-NOIS on 1, 2, 3 and GND-SIN on 10, 11, 12: T15's XR6F with
        GND where it had FM Tone. OVERLOAD.
Checked, as emu_fx_load checks its own (emu_fx_load.check): every project runs every block with no frame overrun and
every DDR write of our pass inside the effects' rooms or the tracks' own blocks; an OVERLOAD project's every block at
most OVERLOAD_PEAK (0.97) of the frame (the voices the guard leaves out are reported, not limited); G4 as LIGHT. And
every GND voice of G4 plays (its cost word above 0 in some block).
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

R, FR, SM, G, dsp, m2 = E.R, E.FR, E.SM, E.G, E.dsp, E.m2
NOTE = 8
SIN, NOIS = MMx.NAMES.index("GND-SIN"), MMx.NAMES.index("GND-NOIS")
GND = {"G4": {1: SIN, 2: SIN, 3: NOIS, 10: NOIS},
       "G15N": {t: NOIS for t in range(1, 16)},
       "G15M": {t: (SIN if t % 2 else NOIS) for t in range(1, 16)},
       "G6R": {1: NOIS, 2: NOIS, 3: NOIS, 10: SIN, 11: SIN, 12: SIN}}
_xf, _xr = E._x_chain(E.P2.REVERB, E.REVERB, (4, 5, 6, 7, 8, 9))
E.CONFIGS["G4"] = ("ONESHOT + 2 GND-SIN + 2 GND-NOIS (0.648-t17)", {}, {})
E.CONFIGS["G15N"] = ("ONESHOT + 15 GND-NOIS voices, every note in one block (0.648-t17)", {}, {})
E.CONFIGS["G15M"] = ("ONESHOT + 15 GND voices, SIN and NOIS by turns, every note in one block (0.648-t17)", {}, {})
E.CONFIGS["G6R"] = ("ONESHOT -> 6 x Reverb chained, 3 GND-NOIS + 3 GND-SIN tracks (0.648-t17)", _xf, _xr)
E.OVERLOAD = E.OVERLOAD + ("G15N", "G15M", "G6R")
E.LIGHT = E.LIGHT + ("G4",)
CURRENT: dict = {"name": None}
REC: dict = {}


def install() -> None:
    def frames_for(sound, machines, fxt, extra=None, own=None, once=False, self_fx=None):
        gnd = GND[CURRENT["name"]]

        def fb(b):
            noted = b % NOTE == 1
            f = R.base_frame(sound, machines, t0=E.ONE, overrides=R.smp_words({SM.SAMP_REC: 4}), trigger=noted)
            for t in range(1, 16):
                f.header(FR.MACHINE, t, E.MIDI)
            for t, k in gnd.items():
                f.header(FR.MACHINE, t, MMx.TYPES[k])
                for slot, w in R.mnm_words(k).items():
                    f.param(t, slot, w)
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
    ap.add_argument("--only", default="G4,G15N,G15M,G6R")
    ap.add_argument("--json", type=pathlib.Path, required=True)
    a = ap.parse_args(argv)
    install()
    fx_json = a.json.with_suffix(".fxload.json")
    fx_argv = ["--image", str(a.image), "--blocks", str(a.blocks), "--only", a.only, "--json", str(fx_json), "--check"]
    if a.digikit:
        fx_argv += ["--digikit", str(a.digikit)]
    rc = E.main(fx_argv)
    facts = {"emu_fx_load's checks (no overrun; DDR writes in their rooms; OVERLOAD at most 0.97 of the frame; "
             "G4 nothing left out)": rc == 0}
    played = {}
    for name in a.only.split(","):
        rows = REC.get((name, True), [])
        played[name] = {t: sum(1 for row in rows if row[t] > 0) for t in GND[name]}
    if "G4" in played:
        facts[f"G4: every GND voice plays (blocks with a cost, by track: {played['G4']})"] = (
            bool(played["G4"]) and all(v > 0 for v in played["G4"].values()))
    report = {"blocks": a.blocks, "note_every": NOTE, "played_blocks": played, "checks": facts,
              "fxload": json.loads(fx_json.read_text()) if fx_json.is_file() else None}
    a.json.write_text(json.dumps(report, indent=1))
    for name, v in played.items():
        print(f"{name}: blocks each GND voice played {v}")
    for k, v in facts.items():
        print(f"  {'ok  ' if v else 'FAIL'}  {k}")
    ok = all(facts.values())
    print(f"\n  gnd overload: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

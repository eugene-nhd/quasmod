"""0.648-t11 (owner, 2026-12-07, option A2; C2 measured and not taken): each voice's worst block cost, as the frame guard itself records it
(guard.COST_PERC / COST_SMP), on emu_fx_load's timed clock, and the guard's floors held against it.

    python scripts/emu_voice_costs.py --image ../Digitone_II_OS1.11.syx --group mnmA|mnmB|mnmC|mnmD|mnmDX|smpA|smpB [--check] [--json OUT]

Every Monomachine machine (groups mnmA, mnmB: four voices each; 0.648-t17, mnmC: GND-SIN and GND-NOIS; mnmD: SWAVE-SAW,
SWAVE-PULS, SWAVE-ENS at their defaults; mnmDX: the three at their heaviest knobs on the DN2's top note, 127 and its
finest fine tune, TUNE 127: every oscillator and sub heard, the most steps a block) and every sample machine (smpA: three, smpB: two,
each with the passage's ONESHOT on track 0) plays on its own track and voice, a note every NOTE blocks, so note-on blocks are
measured as well as the steady ones. A voice's cost word holds what its last played block cost (the guard measures
it around the render, EMUCLK on the cost clock). --check: guard.FLOOR_MNM's floor of each Monomachine machine is at
least 1.25 x its worst block (they were set at 1.5 x). A sample voice: its note's first block and its steady blocks
within guard.FLOOR_SMP, and a retrigger's block (a note while it sounds: its cost word holds half, the settle hook's)
within FLOOR_SMP x 1.25, what t10 held it to. No voice may be left out. (Five or six sample voices retriggered in one
block outgrow the frame next to the stock's tail and one is left out for that block, as in t10: groups of up to four.)
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src")]

import emu_fx_load as E                              # noqa: E402
from dnfw.mnm import machines as MMx                 # noqa: E402
from dnfw.perc import program as PP                  # noqa: E402
from dnfw.va import bench as VAB, machines as VAM, program as VAP      # noqa: E402  (ep/va)

R, FR, SM, G, dsp, m2 = E.R, E.FR, E.SM, E.G, E.dsp, E.m2
NOTE = 8
SMP_NAMES = ("WERP", "STRETCH", "REPITCH", "GRID", "SLICE")
# 0.648-t17, mnmDX: each SWAVE machine's heaviest knobs (every oscillator and sub heard, the widest detune, TUNE 127)
# and the DN2's top note (127 and fine 255/256)
HEAVY = {"SWAVE-SAW": (127, 127, 127, 0, 127, 127, 127, 127), "SWAVE-PULS": (127, 127, 127, 127, 64, 127, 0, 127),
         "SWAVE-ENS": (127, 127, 127, 64, 64, 127, 127, 127)}
TOP_NOTE = 0x7FFF


def group_tracks(group: str) -> dict:
    if group == "mnmA":
        return {4 + i: ("mnm", k) for i, k in enumerate(range(0, 4))}
    if group == "mnmB":
        return {4 + i: ("mnm", k) for i, k in enumerate(range(4, 8))}       # VO-6, FM+ (0.648-t17: to 8, as before GND)
    if group == "mnmC":                                                     # 0.648-t17: GND-SIN, GND-NOIS
        return {4 + i: ("mnm", k) for i, k in enumerate(range(8, 10))}
    if group == "mnmD":                                                     # 0.648-t17: SWAVE SAW, PULS, ENS
        return {4 + i: ("mnm", k) for i, k in enumerate(range(10, 13))}
    if group == "mnmDX":                                                    # 0.648-t17: the same, heaviest, top note
        return {4 + i: ("mnmx", k) for i, k in enumerate(range(10, 13))}
    if group == "mix3":                                                     # ep/va, Eugene 2026-12-19: 3 VAs, a
        return {1: ("va", "va"), 2: ("va", "va"), 3: ("va", "va"), 4: ("smp", "ONESHOT"),   # second ONESHOT (track 0
                5: ("stock", 0)}                                            # holds one), an FM Tone
    if group == "mix3p":                                                    # the same with the heavier VA panel
        return {1: ("va", "vap"), 2: ("va", "vap"), 3: ("va", "vap"), 4: ("smp", "ONESHOT"), 5: ("stock", 0)}
    if group in ("big", "bigx", "big0"):                                    # ep/va, Eugene 2026-12-19 (va-batch5: a
        va = {} if group == "big0" else {t: ("va", "vax" if group == "bigx" else "vap") for t in range(1, 5)}  # runaway at 13)
        return {**va, 5: ("smp", "ONESHOT"), 6: ("smp", "ONESHOT"), **{t: ("stock", 0) for t in range(7, 11)},
                11: ("stock", 3), 12: ("stock", 3), 13: ("stock", 2)}  # 4 VAs, 3 ONESHOTs, 4 FM Tone, 2 SWARMER, FM DRUM
    if group.startswith("va"):                                              # ep/va: N VA voices of a panel of VA_PANELS
        return {t: ("va", group.rstrip("0123456789")) for t in range(1, 1 + int(group.lstrip("vapxi")))}
    if group == "smpA":
        return {4 + i: ("smp", n) for i, n in enumerate(SMP_NAMES[:3])}
    if group == "smpB":
        return {4 + i: ("smp", n) for i, n in enumerate(SMP_NAMES[3:])}
    raise SystemExit(f"unknown group {group}")


VA_PANELS = {                                           # one oscillator; a usual full sound; every part at its dearest
    "va": dict(PW1=30, RES=100, DEP=40, FRQ=90, DST2="FRQ", DEP2=30),   # (2026-12-18: ENV2 for SHP)
    "vai": dict(),                                      # never played: what idle VA tracks cost
    "vap": dict(PW1=30, RES=100, DEP=40, DST2="PW1", DEP2=30, FRQ=70, WAV2="PULS", LEV2=100, FIN2=8, SUB1="1OCT", DRFT=30, PWM2=30),
    "vax": dict(WAV1="PULS", WAV2="SAW", PW2=30, LEV2=100, SUB1="2PUL", SUB2="2PUL", PWM1=60, PWM2=60, SMD="METAL",
                AM1=1, AM2=1, NLEV=80, NCOL=-30, NFAD=20, NSH=127, OVR=40, RES=100, FRQ=90, DEP=40, DST2="PIT", DEP2=40, DRFT=64, BND=30,
                SLI=60, DET1=20, DET2=40, TUN2=19),
}


def install(tracks: dict, rec: list) -> None:
    def frames_for(sound, machines, fxt, extra=None, own=None, once=False, self_fx=None):
        def fb(b):
            noted = b % NOTE == 1
            f = R.base_frame(sound, machines, t0=E.ONE, overrides=R.smp_words({SM.SAMP_REC: 4}), trigger=noted)
            for t in range(1, 16):
                f.header(FR.MACHINE, t, E.MIDI)
            for t, (kind, k) in tracks.items():
                if kind == "va":
                    ws = VAB.words(**VA_PANELS[k])
                    f.header(FR.MACHINE, t, VAP.TYPE)
                    f.header(FR.NOTE, t, (36 + 5 * t) << 8)
                    for c, w in ws.items():
                        f.param(t, VAM.SLOTS[c][1], w)
                elif kind in ("mnm", "mnmx"):
                    f.header(FR.MACHINE, t, MMx.TYPES[k])
                    for slot, w in R.mnm_words(k, HEAVY[MMx.NAMES[k]] if kind == "mnmx" else None).items():
                        f.param(t, slot, w)
                    if kind == "mnmx":
                        f.header(FR.NOTE, t, TOP_NOTE)
                elif kind == "stock":
                    f.header(FR.MACHINE, t, k)
                    f.header(FR.NOTE, t, (48 + 3 * t) << 8)
                else:
                    f.header(FR.MACHINE, t, SM.TYPE_OF[k])
                    f.sound(t, {**machines.get(1, {}), R.TUN1: R.TUN1_ZERO, **R.smp_words({SM.SAMP_REC: 4})})
                if noted and not (kind == "va" and k == "vai"):
                    f.trigger(t)
            for v in range(16):
                f.put(0xA5A + 2 * v, v)
            return f.to_bytes()
        return fb
    E.frames_for = frames_for
    orig = R.fixups

    def fixups(hooks):
        hooks = dict(hooks)
        prev = hooks.get(dsp.PING_SW)

        def at_ping(r):
            if prev:
                prev(r)
            rec.append({"perc": [m2.word(r.state, G.COST_PERC + 4 * t) or 0 for t in range(16)],
                        "va": [m2.word(r.state, VAP.layout().cost + 4 * t) or 0 for t in range(16)],
                        "smp": [m2.word(r.state, G.COST_SMP + 4 * t) or 0 for t in range(16)],
                        "skips": m2.word(r.state, G.SKIPS) or 0})
        hooks[dsp.PING_SW] = at_ping
        return orig(hooks)
    R.fixups = fixups


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", type=pathlib.Path, required=True)
    ap.add_argument("--digikit", type=pathlib.Path, default=None)
    ap.add_argument("--group", required=True)
    ap.add_argument("--blocks", type=int, default=41)
    ap.add_argument("--json", type=pathlib.Path, required=True)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    tracks = group_tracks(a.group)
    rec: list = []
    install(tracks, rec)
    E.CONFIGS["VC"] = (f"voice costs, {a.group}", {}, {})
    fx_argv = ["--image", str(a.image), "--blocks", str(a.blocks), "--only", "VC",
               "--json", str(a.json.with_suffix(".fxload.json"))]
    if a.digikit:
        fx_argv += ["--digikit", str(a.digikit)]
    rc = E.main(fx_argv)
    if rc or len(rec) < 2 * a.blocks:
        print(f"FAIL: the passage did not run ({rc}, {len(rec)} blocks)")
        return 1
    timed = rec[a.blocks:2 * a.blocks]                  # emu_fx_load runs the clock still, then timed
    res = {"group": a.group, "note_every": NOTE, "blocks": a.blocks, "voices": {}}
    for t, (kind, k) in sorted(tracks.items()) + [(0, ("smp", "ONESHOT"))]:
        key = "va" if kind == "va" else "perc" if kind in ("mnm", "mnmx") else "smp"
        name = MMx.NAMES[k] if kind in ("mnm", "mnmx") else f"{k} {t}" if kind == "va" else k
        seq = [row[key][t] for row in timed]
        res["voices"][name] = {"slot": t, "kind": "mnm" if kind == "mnmx" else kind, "worst": max(seq),
                               "per_block": seq}
    res["voices_left_out"] = timed[-1]["skips"] - timed[0]["skips"]
    floors = PP.mnm_floors()
    facts = {}
    for name, v in res["voices"].items():
        if v["kind"] == "mnm":
            fl = floors[MMx.TYPES[MMx.NAMES.index(name)]]
            if name == "VO-6":
                # Preserve the original default-patch ceiling independently of
                # the new admission reserve for the full-control sweep.
                facts["VO-6: default patch still within the T17 budget"] = 0 < v["worst"] * 5 <= 60_000 * 4
            facts[f"{name}: worst block {v['worst']} x 1.25 within its floor {fl}"] = v["worst"] * 5 <= fl * 4 and v["worst"] > 0
        elif v["kind"] == "va":
            facts[f"{name}: worst block {v['worst']}, x 1.25, within its own floor {VAP.OWN_FLOOR} (the guard adds a pair's {VAP.FLUSH})"] = (
                v["worst"] > 0 and v["worst"] * 5 <= VAP.OWN_FLOOR * 4)
        else:
            seq = v["per_block"]
            retrig = [b for b in range(len(seq)) if b % NOTE == 1 and b > 1]
            single = max(c for b, c in enumerate(seq) if b not in retrig)
            twice = 2 * max(seq[b] for b in retrig)
            v["worst_single"], v["worst_retrigger"] = single, twice
            facts[f"{name}: worst single-note block {single} within FLOOR_SMP {G.FLOOR_SMP}"] = 0 < single <= G.FLOOR_SMP
            facts[f"{name}: worst retrigger block {twice} within FLOOR_SMP x 1.25"] = 0 < twice * 4 <= G.FLOOR_SMP * 5
    facts[f"no voice left out ({res['voices_left_out']})"] = res["voices_left_out"] == 0
    res["checks"] = facts
    a.json.write_text(json.dumps(res, indent=1))
    for name, v in res["voices"].items():
        print(f"{name}: worst {v['worst']}  first blocks {v['per_block'][:10]}", flush=True)
    if not a.check:
        return 0
    for k, ok in facts.items():
        print(f"  {'ok  ' if ok else 'FAIL'}  {k}")
    ok = all(facts.values())
    print(f"\n  voice costs: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

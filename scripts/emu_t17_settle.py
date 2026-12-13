"""T17 round 2 (owner, 2026-12-10: "tries to reduce dropouts and like audio mutes ... optimized to be more accurate"): the
frame guard's settled-voice estimate (dnfw.perc.program.settle_check) against every Monomachine voice's real cost, in
the SHARC runner, on emu_fx_load's timed clock.

    python scripts/emu_t17_settle.py --image ../Digitone_II_OS1.11.syx --digikit DK --group mnmA|mnmB|mnmC|mnmD|mnmDX
                                     [--sweep] [--check] --json OUT

The passage is scripts/emu_voice_costs.py's (a group's voices, a note every 8 blocks). --sweep: every 5 blocks the
note cell swings between the middle and the DN2's top note and the knobs between the defaults and every knob at 127
(SWAVE: its heaviest), with no note between (notes every 16 blocks): the changes the estimate must see. Each block the guard's own
words are read: the voice's cost (guard.COST_PERC) and its settle words. For every played block N the guard expected
max(1.5 x c[N-1], floor), the floor min(1.5 x c[N-2], the machine's floor) once the voice had settled (SET_CAND >=
SETTLE_AFTER), else the machine's: T17's estimate, max(1.5 x c[N-1], the machine's floor), in every block not settled;
so never more than T17's. --check: no block where round 2 expected less than T17 did cost more than round 2 expected
(round 2's own miss); each voice settled in
at least MIN_SETTLED of its blocks (a sweep: at least one block each); no more voices left out than T17 as first
delivered leaves out of the same passage (T17_LEFT_OUT: none but the VO-6/FM+ sweep's 8, every knob of VO-6 at 127
there costing up to 96k a block with this passage's tail); the passage ran. A block that cost more than T17's own
estimate where round 2 expects the same (not settled, or settled with the machine's floor the cap) is listed, with how
far over, as T17's: not this change's (VO-6 at 127: up to 28k over the 60k floor T17 assumes; T17 as first delivered,
4, 8 and 15 such voices noted together every 8 blocks: no overrun, peak 0.864..0.909 of the frame).
T19 checks VO-6 against its larger bound and reconstructs FM+DYN's live state from the previous ping.
No omissions are allowed in the group B sweep.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src")]

import emu_voice_costs as V                         # noqa: E402
from dnfw.mnm import machines as MMx                # noqa: E402
from dnfw.perc import program as PP                 # noqa: E402
from dnfw.perc import live as PL, machines as M     # noqa: E402
from dnfw.md import core as K, voice as MDV         # noqa: E402

E, G, m2, dsp, R, FR, SM = V.E, V.G, V.m2, V.dsp, V.R, V.FR, V.SM
SWEEP_EVERY, SWEEP_NOTE = 5, 16
MID_NOTE = 0x3C00
MIN_SETTLED = 0.5          # of a plain passage's blocks (notes every 8: 5 of 8 blocks can settle)
# voices T17 as first delivered (48fd432e) leaves out of the same passage (Claude's runs, 2026-12-10): (group, sweep)
T17_LEFT_OUT = {("mnmB", True): 8}


def settle_word(t: int, w: int) -> int:
    return PP.MNM_SCRATCH + PP.SETTLE_OFF + PP.SETTLE_STRIDE * t + 4 * w


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", type=pathlib.Path, required=True)
    ap.add_argument("--digikit", type=pathlib.Path, default=None)
    ap.add_argument("--group", required=True, choices=("mnmA", "mnmB", "mnmC", "mnmD", "mnmDX"))
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--blocks", type=int, default=None)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", type=pathlib.Path, required=True)
    a = ap.parse_args(argv)
    blocks = a.blocks or (61 if a.sweep else 41)
    tracks = V.group_tracks(a.group)
    layout = PL.layout()
    dyn = MMx.NAMES.index("FM+DYN")

    def live_dyn(w, t):
        base = layout.md.state + 1024 * t
        return (w(layout.state + 128*t + 4*M.V["on"]) == 1
                and all(w(base + 4*K.VW[k]) == MDV.N + dyn for k in ("mach", "want"))
                and w(base + 4*K.VW["chg"]) == 0)
    rows: list = []
    orig = R.fixups

    def fixups(hooks):
        hooks = dict(hooks)
        prev = hooks.get(dsp.PING_SW)

        def at_ping(r):
            if prev:
                prev(r)
            w = lambda x: m2.word(r.state, x) or 0          # noqa: E731
            rows.append({t: (w(G.COST_PERC + 4 * t), w(settle_word(t, PP.SET_CAND)),
                             k == dyn and live_dyn(w, t)) for t, (_, k) in tracks.items()})
        hooks[dsp.PING_SW] = at_ping
        return orig(hooks)
    R.fixups = fixups                                      # emu_voice_costs.install wraps it (its own record first)
    if a.sweep:
        def frames_for(sound, machines, fxt, extra=None, own=None, once=False, self_fx=None):
            def fb(b):
                noted = b % SWEEP_NOTE == 1
                swung = (b // SWEEP_EVERY) % 2 == 1
                f = R.base_frame(sound, machines, t0=E.ONE, overrides=R.smp_words({SM.SAMP_REC: 4}), trigger=noted)
                for t in range(1, 16):
                    f.header(FR.MACHINE, t, E.MIDI)
                for t, (kind, k) in tracks.items():
                    f.header(FR.MACHINE, t, MMx.TYPES[k])
                    knobs = V.HEAVY.get(MMx.NAMES[k], (127,) * 8) if swung or kind == "mnmx" else None
                    for slot, wd in R.mnm_words(k, knobs).items():
                        f.param(t, slot, wd)
                    f.header(FR.NOTE, t, V.TOP_NOTE if swung else MID_NOTE)
                    if noted:
                        f.trigger(t)
                for v in range(16):
                    f.put(0xA5A + 2 * v, v)
                return f.to_bytes()
            return fb
        vc_install = V.install

        def install(tr, rec):                              # emu_voice_costs.main's own install, then this passage
            vc_install(tr, rec)
            E.frames_for = frames_for
        V.install = install
    vc_json = a.json.with_suffix(".vc.json")
    rc = V.main(["--image", str(a.image), "--blocks", str(blocks), "--group", a.group, "--json", str(vc_json)]
                + (["--digikit", str(a.digikit)] if a.digikit else []))
    ran = rc == 0 and len(rows) >= 2 * blocks
    timed = rows[len(rows) // 2:] if ran else []
    vc = json.loads(vc_json.read_text()) if vc_json.exists() else {}
    floors = PP.mnm_floors()
    res = {"group": a.group, "sweep": a.sweep, "blocks": blocks, "rc": rc, "voices": {}, "under": [], "as_t17": []}
    least_share = 1.0
    for t, (kind, k) in tracks.items():
        name, F = MMx.NAMES[k], floors[MMx.TYPES[k]]
        c = [x[t][0] for x in timed]
        cand = [x[t][1] for x in timed]
        n = settled = 0
        exp_t17 = exp_now = 0
        worst = 0.0
        least = None
        for N in range(2, len(timed)):
            n += 1
            last = c[N - 1] + (c[N - 1] >> 1)
            on = cand[N] >= PP.SETTLE_AFTER
            floor = G.FM_DYN_RUNNING if timed[N-1][t][2] else F
            exp = max(last, min(F, c[N - 2] + (c[N - 2] >> 1))) if on else max(last, floor)
            t17 = max(last, 60_000 if name == "VO-6" else F)
            if on:
                settled += 1
                worst = max(worst, c[N] / max(c[N - 1], c[N - 2], 1))
            exp_t17 += t17
            exp_now += exp
            least = exp - c[N] if least is None else min(least, exp - c[N])
            if c[N] > exp:
                row = {"voice": name, "block": N, "cost": c[N], "expected": exp, "t17": t17, "settled": on}
                (res["under"] if exp < t17 or name in ("VO-6", "FM+DYN") else res["as_t17"]).append(row)
        share = settled / n if n else 0.0
        least_share = min(least_share, share)
        res["voices"][name] = {"settled": settled, "of": n, "least_margin": least, "costs": c, "cand": cand,
                               "worst_cost_over_last_two": round(worst, 3),
                               "mean_expected": round(exp_now / n) if n else None,
                               "mean_expected_t17": round(exp_t17 / n) if n else None, "floor": F}
        print(f"{name}: settled {settled} of {n} blocks; expected on average {res['voices'][name]['mean_expected']} "
              f"(T17: {res['voices'][name]['mean_expected_t17']}); least margin {least}; worst cost over its last "
              f"two {worst:.3f}")
    left = vc.get("voices_left_out")
    was = T17_LEFT_OUT.get((a.group, a.sweep), 0)
    least_settled = min((v["settled"] for v in res["voices"].values()), default=0)
    over = max((u["cost"] - u["expected"] for u in res["as_t17"]), default=0)
    print(f"blocks over T17's own estimate where round 2 expects the same: {len(res['as_t17'])}"
          + (f", the most {over} cycles over: " + ", ".join(f"{u['voice']} block {u['block']} {u['cost']} > "
                                                           f"{u['expected']}" for u in res["as_t17"][:6])
             if res["as_t17"] else ""))
    checks = [(ran, f"the passage ran ({rc}, {len(rows)} of {2 * blocks} blocks)"),
              (not res["under"], f"no block round 2 expected less of than T17 cost more than round 2 expected "
                                 f"({len(res['under'])} did)"),
              ((least_settled >= 1) if a.sweep else (least_share >= MIN_SETTLED),
               f"every voice settled in at least one block (least {least_settled})" if a.sweep else
               f"every voice settled in at least {MIN_SETTLED:.0%} of its blocks (least {least_share:.0%})"),
              (left == 0, f"zero voices left out ({left}; T17 {was})")]
    res["checks"] = {msg: ok for ok, msg in checks}
    res["ok"] = all(ok for ok, _ in checks)
    a.json.write_text(json.dumps(res, indent=1))
    for ok, msg in checks:
        print(("ok   " if ok else "FAIL ") + msg)
    print("settle:", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] or not a.check else 1


if __name__ == "__main__":
    sys.exit(main())

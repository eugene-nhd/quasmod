"""0.648-t17 (gate step swave-exact): the assembled SWAVE code in the SHARC runner, bit-exact to its model.

    pypy scripts/emu_t17_swave_exact.py --image ../Digitone_II_OS1.11.syx --digikit ../digikit-wt-sharcemu [--json F]

sharc_waverider_m5's own machinery (run_blocks: dnfw.perc.program run on the DSP's memory at PERC's entry, every
block, every type-5 track's buffer and state compared word for word). Runs: each SWAVE machine at its defaults
beside the next machine, every knob up, the heaviest knobs at the top note with a retrigger and knobs turning every
block; the kernel copied at power-on (SW_K empty, the copy flag clear); the kernel lost (SW_K empty, the flag set:
a SWAVE init copies it). --decode adds step 1 (every instruction as its source to digikit and selmap; the gate
runs that in its SHARC runner). This is the check that found selas's add-with-carry packed into a 16-bit compute the
runner executes as a multiply (dnfw.perc.dsl.add_if_carry): the decode step reads it as its source."""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path.cwd()
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import sharc_waverider_m5 as M5          # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--image", type=pathlib.Path, required=True)
ap.add_argument("--digikit", type=pathlib.Path, required=True)
ap.add_argument("--blocks", type=int, default=8)
ap.add_argument("--decode", action="store_true")
ap.add_argument("--only", default="")
ap.add_argument("--json", type=pathlib.Path)
a = ap.parse_args()

from dnfw.mnm import machines as MM, swave            # noqa: E402
from dnfw.perc import program as PP                    # noqa: E402
from dnfw.waverider import dsp                         # noqa: E402

dk = M5.m1.Digikit(a.digikit)
M5.fx.bind(str(a.digikit / "tools"))
M5.m4.IMAGE = a.image
stock = M5.m1.dn2_section7(a.image)
sound, machines = M5.m4.init_sound(a.image)
m5 = M5.Image(dk, dsp.section7(stock))
fails, said = [], []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    said.append(("ok" if ok else "FAIL", what))
    if not ok:
        fails.append(what)


HEAVY = {"SWAVE-SAW": (127, 127, 127, 0, 127, 127, 127, 127), "SWAVE-PULS": (127, 127, 127, 127, 64, 127, 0, 127),
         "SWAVE-ENS": (127, 127, 127, 64, 64, 127, 127, 127)}
types = {k: typ for typ, k in PP.MNM_TYPES.items()}
SW = [MM.NAMES.index(n) for n in ("SWAVE-SAW", "SWAVE-PULS", "SWAVE-ENS")]

with tempfile.TemporaryDirectory(dir=M5.OUT) as tmp:
    work = pathlib.Path(tmp)
    snap, m2mach = M5.snapshot_path(dk, stock, work)
    if a.decode:
        M5._fast("decode")
        t0 = time.perf_counter()
        s1 = M5.decode_check(dk, m5, work, True, stock)
        for name, _ in M5.DECODE_BLOCKS:
            for d in s1["detail"][name]["disagreements"][:20]:
                print(f"      {name}: {d}")
        check(s1["ok"], f"step 1: every instruction reads as its source to digikit and selmap ({round(time.perf_counter() - t0)} s)")
    M5._fast("mnm")
    warm = M5.init_on(snap, m2mach, m5, warm=True)

    def frames(k, note=0x3C00, trig=(1,), knobs=None, other=None, turn=False, retrig=()):
        def fb(b):
            kn = knobs
            if turn and kn is not None:
                kn = [min(127, max(0, x - (b * 13 + 7 * i) % 64)) for i, x in enumerate(kn)]
            others = {1: types[other]} if other is not None else None
            f = M5.base_frame(sound, machines, t0=types[k], overrides=M5.mnm_words(k, kn), note=note,
                              trigger=b in trig or b in retrig, others=others, trigger_others=True)
            if other is not None:
                f.header(M5.FR.NOTE, 1, note)
                for slot, w in M5.mnm_words(other).items():
                    f.param(1, slot, w)
            return f.to_bytes()
        return fb

    def verdict(tag, run, sound_needed=True):
        if not run["ok"]:
            check(False, f"{tag}: the run returns every block ({run.get('halt')})")
            return
        n, o, s = M5.perc_exact(run)
        pk = M5.V.peak(M5.perc_series(run, 0))
        fin = all(math.isfinite(x) and abs(x) <= 4.0 for blk in run["perc"] for v in blk.values() for x in v["out"])
        steps = max((v["model_steps"] for blk in run["perc"] for v in blk.values()), default=0)
        check(n > 0 and o == 0 and s == 0 and fin and (pk > 0.005 or not sound_needed),
              f"{tag}: {n} voice-blocks bit-exact (out {o}, state {s} differ), peak {pk:.3f}, finite and within 4.0; "
              f"model's most steps a voice-block {steps}; {round(run['instructions'] / run['blocks'])} instr a block")

    runs = []
    for k in SW:
        nm = MM.NAMES[k]
        runs += [(f"{nm} at its defaults beside {MM.NAMES[(k + 1) % len(MM.NAMES)]}",
                  warm, frames(k, other=(k + 1) % len(MM.NAMES))),
                 (f"{nm} every knob up", warm, frames(k, knobs=[127] * 8)),
                 (f"{nm} heaviest knobs, top note, retriggered at block 4, knobs turning every block",
                  warm, frames(k, note=0x7FFF, knobs=list(HEAVY[nm]), turn=True, retrig=(4,))),
                 (f"{nm} lowest note, every knob down", warm, frames(k, note=0, knobs=[0] * 8))]
    if a.only:
        runs = [r for r in runs if a.only in r[0]]
    for tag, init, fr in runs:
        t0 = time.perf_counter()
        r = M5.run_blocks(init, fr, a.blocks)
        verdict(tag + f" ({round(time.perf_counter() - t0)} s)", r)
        r.pop("state", None)

    # the kernel copied at power-on: SW_K empty and the flag clear (as at the block the tables are whole); and lost
    L = M5.PERC_L.md.mnm
    k0 = swave.sw_k(L)
    for tag, flag in (("the kernel copied by the power-on build (SW_K empty, copy flag clear)", 0),
                      ("the kernel lost (SW_K empty, copy flag set): SAW's init copies it", 1)):
        if a.only and a.only not in tag:
            continue
        init = M5.init_on(snap, m2mach, m5, warm=True)
        for j in range(swave.K_WORDS + 1):
            M5.m2.poke(init.state, k0 + 4 * j, 0)
        M5.m2.poke(init.state, L.DG["c"], flag)
        from dnfw.mnm import dpro as MNP
        want = {a_: w for a_, w in MNP.bench_words(L).items() if k0 <= a_ <= k0 + 4 * swave.K_WORDS}
        sid = SW[0]
        r = M5.run_blocks(init, frames(sid, note=0x7FFF, knobs=list(HEAVY["SWAVE-SAW"]), other=SW[1]), a.blocks)
        verdict(tag, r)
        if r["ok"]:
            st = r["state"].state
            got = {a_: M5.m2.word(st, a_) or 0 for a_ in want}
            check(got == want and (M5.m2.word(st, L.DG["c"]) or 0) == 1,
                  f"{tag}: SW_K holds the kernel and its magic word after the run, the copy flag 1")
        r.pop("state", None)

if a.json:
    a.json.write_text(json.dumps({"pass": not fails, "checks": said}, indent=1))
print("\n  swave exact (emulator): " + ("PASS" if not fails else f"FAIL ({len(fails)})"))
sys.exit(1 if fails else 0)

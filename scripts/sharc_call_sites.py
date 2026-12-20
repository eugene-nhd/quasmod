"""Every call the stock voice body makes, traced at the callee's entry: its state pointer, stride and block (docs/stereo-lanes.md). Workspace paths.

    python measure.py TREE STOCK.syx [--blocks N] [--only NAME,...]

TREE is a source tree with scripts/sharc_waverider_m5.py (kittito's or De-Pattern's); the mod's section 7 is
built from it as the harness does. For each scenario (ONESHOT notes on chosen voice records, the KICK test sample
as int16 mono or as int16 stereo with R = -L/2), per block after the attack:
  - the whole block's instructions,
  - the stock voice body (sw 0x1c8ef1, entry to its return at sw 0x1c304d), which holds the stage wrappers,
  - the sample machines (dsp.SMP_SW .. dsp.PING_SW), which hold the L and R reads,
each with its memory accesses (L1, L2, DDR) and the harness's cycle estimate: instructions + 4 L2 + 10 DDR.
"""
from __future__ import annotations

import json
import os
import pathlib
import struct
import sys
import tempfile

TREE = pathlib.Path(sys.argv[1]).resolve()
STOCK = pathlib.Path(sys.argv[2]).resolve()
ARGS = sys.argv[3:]
BLOCKS = int(ARGS[ARGS.index("--blocks") + 1]) if "--blocks" in ARGS else 8
ONLY = ARGS[ARGS.index("--only") + 1].split(",") if "--only" in ARGS else []
os.chdir(TREE)
sys.path.insert(0, str(TREE / "scripts"))
sys.path.insert(0, str(TREE / "src"))
import sharc_waverider_m5 as M                     # noqa: E402
from dnfw.waverider import dsp, frame as FR       # noqa: E402
from dnfw.sampler import machines as SM, live as SL   # noqa: E402

BODY, BODY_RET = 0x1C8EF1, 0x1C304D
P = 666_667
DIGIKIT = pathlib.Path(os.environ.get("DNFW_DIGIKIT_SHARC", "/work/kittito/digikit-wt-sharcemu"))

dk = M.m1.Digikit(DIGIKIT)
M.fx.bind(str(DIGIKIT / "tools"))
M.m4.IMAGE = STOCK
stock = M.m1.dn2_section7(STOCK)
sound, machines = M.m4.init_sound(STOCK)
img = M.Image(dk, dsp.section7(stock))
ONE = SM.TYPE_OF["ONESHOT"]
kpcm = [max(-32767, min(32767, round(x * 32767))) for x in SL.test_samples()[0]]
rate_w = struct.unpack("<I", struct.pack("<f", SL.test_rates()[0]))[0]
AT = dsp.SMP_POOL_DDR + 0x100000


def mono(pcm):
    pcm = pcm + [0] * (len(pcm) & 1)
    return [(pcm[k] & 0xFFFF) | (pcm[k + 1] & 0xFFFF) << 16 for k in range(0, len(pcm), 2)]


def st(lp, rp):
    return [(a & 0xFFFF) | (b & 0xFFFF) << 16 for a, b in zip(lp, rp)]


def frames_for(voices, trig_block=1):
    def fb(b):
        trig = b == trig_block
        sw = M.smp_words()
        if 0 in voices:
            f = M.base_frame(sound, machines, t0=ONE, overrides=sw, trigger=trig)
        else:
            f = M.base_frame(sound, machines, t0=ONE, overrides=sw, trigger=False) if not voices else \
                M.base_frame(sound, machines, t0=4)
        for v in voices:
            if v == 0:
                continue
            f.header(FR.MACHINE, v, ONE)
            f.sound(v, sound)
            for slot, w in {**machines.get(1, {}), M.TUN1: M.TUN1_ZERO, **sw}.items():
                f.param(v, slot, w)
            f.header(FR.NOTE, v, 0x3C00)
            if trig:
                f.trigger(v)
        return f.to_bytes()
    return fb


def count_memory():
    """M._count_memory, with the write wrapper taking the runner's keyword arguments (normal_word=)."""
    counts = {"L1": 0, "L2": 0, "DDR": 0, "on": False}
    conc = sys.modules["sharc_core.memory"]._concrete_address

    def region(a):
        a = conc(a)
        if a is None:
            return None
        if a >= 0x80000000:
            return "DDR"
        return "L2" if 0x20000000 <= a < 0x20200000 else "L1"
    orig_r, orig_w = M.fx._dm_read, M.fx._dm_write

    def rd(state, address, width, *a, **k):
        if counts["on"]:
            g = region(address)
            if g:
                counts[g] += 1
        return orig_r(state, address, width, *a, **k)

    def wr(state, address, width, value, *a, **k):
        if counts["on"]:
            g = region(address)
            if g:
                counts[g] += 1
        return orig_w(state, address, width, value, *a, **k)
    patched = []
    for m in list(sys.modules.values()):
        for name, orig, new in (("_dm_read", orig_r, rd), ("_dm_write", orig_w, wr)):
            if getattr(m, name, None) is orig:
                patched.append((m, name, orig))
                setattr(m, name, new)

    def undo():
        for m, name, f in patched:
            setattr(m, name, f)
    return counts, undo


def run(init, voices, stereo):
    words = st(kpcm, [-(x // 2) for x in kpcm]) if stereo else mono(kpcm)
    fmt = SM.FMT_I16S if stereo else SM.FMT_I16
    counts, undo = count_memory()
    counts["on"] = True
    marks, blocks, done = {}, [], []

    def snap(r):
        return (r.steps_n, counts["L1"], counts["L2"], counts["DDR"])

    def mark(name):
        def h(r):
            marks.setdefault(name, snap(r))
            if name == "poke" and not done:
                for k, w in enumerate(words):
                    M.m2.poke(r.state, AT + 4 * k, w)
                done.append(1)
            if name == "poke":
                for k, w in enumerate((AT, len(kpcm), rate_w, fmt)):
                    M.m2.poke(r.state, dsp.SMP_POOL_DDR + 8 + 4 * k, w)
        return h

    def end_block(r):                                   # the last hook a block reaches: none; use the unpack's
        pass
    hooks = {dsp.PERC_SW: mark("poke"), dsp.SMP_SW: mark("smp_in"), dsp.PING_SW: mark("smp_out"),
             **({} if os.environ.get("NOBODY") else {BODY: mark("body_in"), BODY_RET: mark("body_out")})}
    per = []
    state = init
    try:
        for b in range(BLOCKS):
            marks.clear()
            for k in ("L1", "L2", "DDR"):
                counts[k] = 0
            rr = M.run_blocks(state, lambda _b, b=b: frames_for(voices)(b), 1, extra_hooks=hooks)
            if not rr["ok"]:
                return {"ok": False, "halt": rr.get("halt"), "block": b}
            state = rr["state"]
            tot = (rr["instructions"], counts["L1"], counts["L2"], counts["DDR"])

            def seg(a, z):
                if a not in marks or z not in marks:
                    return None
                return tuple(y - x for x, y in zip(marks[a], marks[z]))
            per.append({"total": tot, "body": seg("body_in", "body_out"), "smp": seg("smp_in", "smp_out"),
                        "order": sorted((v[0], k) for k, v in marks.items())})
    finally:
        undo()
    return {"ok": True, "blocks": per}


def est(t):
    return None if t is None else t[0] + 4 * t[2] + 10 * t[3]


def summary(res, skip=3):
    rows = res["blocks"][skip:]
    out = {}
    for k in ("total", "body", "smp"):
        vals = [r[k] for r in rows if r[k] is not None]
        if not vals:
            out[k] = None
            continue
        n = len(vals)
        avg = [sum(v[i] for v in vals) // n for i in range(4)]
        out[k] = {"instr": avg[0], "L1": avg[1], "L2": avg[2], "DDR": avg[3], "estimate": est(avg),
                  "pct": round(100 * est(avg) / P, 2)}
    return out



import collections
CALLS = [(int(a, 16), int(b, 16)) for a, b in (l.split() for l in open("/work/builds/wip/stereo-probe/body_calls.txt"))]
VOICE_BLOCK = 0x254A60
hits = collections.defaultdict(list)
def mk(site):
    def h(r):
        w = lambda n: M.m2.word_reg(r, n) & 0xffffffff
        blocks = [M.m2.word(r.state, VOICE_BLOCK + 4 * v) or 0 for v in range(16)]
        hits[site].append({"R4": w("R4"), "R8": w("R8"), "R12": w("R12"), "R2": w("R2"),
                           "blk8": blocks.index(w("R8")) if w("R8") in blocks else None,
                           "blk12": blocks.index(w("R12")) if w("R12") in blocks else None})
    return h
def mk_entry(target):
    def h(r):
        w = lambda n: M.m2.word_reg(r, n) & 0xffffffff
        i7 = w("I7")
        ret = [(M.m2.word(r.state, i7 + 4 * k) or 0) for k in range(1, 4)]
        site = next((x for x in ret if 0x1C8EF1 <= x < 0x1C9C70), None)
        blocks = [M.m2.word(r.state, VOICE_BLOCK + 4 * v) or 0 for v in range(16)]
        key = (target, site)
        hits[key].append({"R4": w("R4"), "R8": w("R8"), "R12": w("R12"),
                          "blk8": blocks.index(w("R8")) if w("R8") in blocks else None,
                          "blk12": blocks.index(w("R12")) if w("R12") in blocks else None})
    return h
hooks = {t: mk_entry(t) for t in sorted({t for _, t in CALLS})}
with tempfile.TemporaryDirectory(dir=M.OUT) as tmp:
    snapp, m2mach = M.snapshot_path(dk, stock, pathlib.Path(tmp))
    init = M.init_on(snapp, m2mach, img)
    res = {}
    for cf in range(len(FR.FILTER_TO_DSP)):
        def fb(b, cf=cf):
            f = M.base_frame(sound, machines, t0=ONE, overrides=M.smp_words(), trigger=b == 1)
            f.header(FR.FILTER, 0, FR.FILTER_TO_DSP[cf])
            if b == 3:                                   # a filter type change mid-run
                f.header(FR.FILTER, 0, FR.FILTER_TO_DSP[(cf + 1) % len(FR.FILTER_TO_DSP)])
            return f.to_bytes()
        state = init
        for b in range(5):
            hits.clear()
            rr = M.run_blocks(state, lambda _b, b=b: fb(b), 1, extra_hooks=hooks)
            state = rr["state"]
            for site, hs in hits.items():
                d = res.setdefault(site, {"n": set(), "r4": set(), "stride": set(), "blk": set()})
                d["n"].add(len(hs)); d["r4"].add(hs[0]["R4"])
                if len(hs) > 1:
                    d["stride"].add((hs[1]["R4"] - hs[0]["R4"]) & 0xffffffff)
                d["blk"].add((hs[0]["blk8"], hs[0]["blk12"]))
for key in sorted(res, key=lambda k: (k[1] or 0, k[0])):
    d = res[key]; site = key
    print(f"ret {key[1] or 0:#x} -> {key[0]:#x}  hits/block {sorted(d['n'])}  R4[v0] {sorted(hex(x) for x in d['r4'])[:3]}  stride {sorted(hex(x) for x in d['stride'])}  block(R8,R12) {sorted(d['blk'], key=str)}")

"""Who writes each word of the stock stages' state (voice 0), every filter type, moving parameters (docs/stereo-lanes.md). Workspace paths (/work).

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
sys.path.insert(0, str(TREE / "src"))
from dnfw.sampler import stereo as STM
CALLS = [(int(a, 16), int(b, 16)) for a, b in (l.split() for l in open(os.environ.get("BODY_CALLS", "/work/builds/wip/stereo-probe/body_calls.txt")))]
TABLES = [(f"{st[1]:#x}", st[2], st[3], sz) for st, sz in zip(STM.STAGES, STM.SIZES)] + [("0xb81526 comb", 0x253A60, 0xD4, 0xD4)]
def where(a):
    for name, base, stride, size in TABLES:
        if base <= a < base + size:            # voice 0's state only
            return name, a - base
    return None
ctx = {"c": "body"}
writes = collections.defaultdict(lambda: collections.defaultdict(set))   # table -> offset -> {writer}
conc = sys.modules["sharc_core.memory"]._concrete_address
orig_w = M.fx._dm_write
on = {"v": False}
def wr(state, address, width, value, *a, **k):
    if on["v"]:
        c = conc(address)
        w = c is not None and where(c)
        if w:
            pc = state.pc_sw
            who = "body" if 0x1C8EF1 <= pc < 0x1C9C70 else ctx["c"]
            writes[w[0]][w[1]].add(who)
    return orig_w(state, address, width, value, *a, **k)
for m in list(sys.modules.values()):
    if getattr(m, "_dm_write", None) is orig_w:
        setattr(m, "_dm_write", wr)
def mk(target):
    def h(r):
        ctx["c"] = f"{target:#x}"
    return h
hooks = {site: mk(t) for site, t in CALLS}
hooks[0x1C8EF1] = lambda r: (on.__setitem__("v", True), ctx.__setitem__("c", "body"))
hooks[0x1C304D] = lambda r: on.__setitem__("v", False)
base_snd = {**machines.get(1, {}), **sound}
def moving(b):
    w = {}
    for i in [*range(66, 93), *range(95, 100)]:
        if i in base_snd:
            d = ((i * 7 + b * 3) % 7 - 3) * 0x200
            w[i] = max(0, min(0x7F00, base_snd[i] + d)) & 0xFF00
    return {**w, **M.smp_words({SM.TUNE_REC: 60 + 3 * (b % 5)})}
with tempfile.TemporaryDirectory(dir=M.OUT) as tmp:
    snapp, m2mach = M.snapshot_path(dk, stock, pathlib.Path(tmp))
    init = M.init_on(snapp, m2mach, img)
    for cf in range(len(FR.FILTER_TO_DSP)):
        def fb(b, cf=cf):
            f = M.base_frame(sound, machines, t0=ONE, overrides=moving(b), trigger=b == 1)
            f.header(FR.FILTER, 0, FR.FILTER_TO_DSP[cf])
            return f.to_bytes()
        rr = M.run_blocks(init, fb, 6, extra_hooks=hooks)
        print("filter type", cf, "ok", rr["ok"], flush=True)
out = {t: {f"{o:#x}": sorted(w) for o, w in sorted(d.items())} for t, d in writes.items()}
json.dump(out, open("/work/builds/wip/stereo-probe/results/state_writers.json", "w"), indent=1)
for t, d in out.items():
    print(t, {o: w for o, w in d.items()})

"""0.648-t18: MNM DLY's EQ and SRR (dnfw.mfx2.mnmeqsrr) against the Monomachine, every case.

The golden runs are the Monomachine OS 1.32B DSP code's own words on 227 EQ cases (its EQ, P:$56D..$5BD: in, out and
its allpass words) and 160 SRR cases (P:$912..$97B: in and out, every SRR value and knob changes), made by its
emulator outside this repository (dnfw.mnm.bench.GOLDEN, MDLYEQ.json and MDLYSRR.json; the firmware is Elektron's,
so neither file is ever in the repository). This step requires both, by their SHA-256, so a missing or other file is
a failure and not a skip. The DSL runs in run mode (the program the SHARC runs: the gate's SHARC step holds the two
equal, its mfx2 step) at 44.1 kHz on the chip's own tables (mnmeqsrr.tables at MNM_RATE: every word the chip's),
with LEVEL = OMAX / XMAX, so its bounds are the chip's out word.

1. SRR, every block of every case: the chip's output, within 1e-5 of its full scale (float32 against its 24-bit
   words: the same positions, the same linear reads), but the blocks where the chip reads outside its block's
   streams (a turned-down SRR leaves the phase past the new step: the chip then reads stale words, mnmeqsrr holds
   its oldest value instead): there every output within the values it read, and the next block the chip's again.
2. EQ, every case up to the block where the chip's allpass word first clips at +-1 (the port holds it at XMAX, MNM
   DLY's headroom: mnmeqsrr): the difference above 7 Hz (a one-pole DC block on it: the chip truncates its allpass
   word each sample, and in its lowest bands that bias builds a DC offset the float port does not have) within
   FLOOR dB of a voice's full scale, rms and peak: LOW_FLOOR where the case goes below EQF 32 (centres under 60
   Hz, the bias and the chip's word noise amplified most there), else HIGH_FLOOR. From the clip on (and on the
   cases that clip from the start): every output finite and within the port's bound.
3. Negative controls, which this check must catch: a band's cos w0 off by 1e-3 (EQF 64's table entry), and SRR 64's
   step 1e-4 long.
4. The DSL's steps for one MnM block (a DN2 block is two), the most on any case: within the cost the program charges
   MNM DLY (dnfw.mfx2.program.EST, with the delay's own).

    python3 scripts/t18_eqsrr_ref.py [--json OUT]   exit 0 when every check holds ("mdly eqsrr reference: PASS")
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import pathlib
import struct
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dnfw.mfx2 import mnmeqsrr as E          # noqa: E402
from dnfw.mnm import bench, rom              # noqa: E402
from dnfw.perc import dsl                    # noqa: E402
from dnfw.perc.dsl import Mem, Prog, bits, f32, flt   # noqa: E402

GOLDENS = {"MDLYEQ": ("d083f918b9bb50010aeb933334c1b148d200049f64d76a600d197139a0651c92", 227),
           "MDLYSRR": ("d6dc448674851922583608255ca57b06a7098bb1a921b348b671e737dc7c0eca", 160)}
SRR_TOL = 1e-5
DELAY_EST = 15_000                          # MNM DLY's EST until t18 (t11: the delay alone, 12,000 x 1.25)
LOW_EQF = 32
# dB of a voice's full scale, (rms, peak) of the EQ's difference above 7 Hz (measured 2026-12-11 at their worst:
# low -29.5 / -21.6 (EQF 2 at EQG 127, 200 blocks), high -50.6 / -45.0; the floors 2.5 to 3 dB above)
LOW_FLOOR = (-27.0, -19.0)
HIGH_FLOOR = (-47.5, -42.0)
SCR, TAB, STATE, TB, KN = 0x100000, 0x110000, 0x102000, 0x300000, 0x104000
CHIP_LEVEL = E.OMAX / E.XMAX                 # the port's bounds at the chip's out word


def s24(v: int) -> int:
    v &= 0xFFFFFF
    return v - (1 << 24) if v & 0x800000 else v


def words(b64: str) -> list[int]:
    raw = base64.b64decode(b64)
    return [v & 0xFFFFFF for v in struct.unpack(f"<{len(raw) // 4}I", raw)]


def fr(b64: str) -> list[float]:
    return [s24(v) / 2.0 ** 23 for v in words(b64)]


class Port:
    """mnmeqsrr in run mode on its own memory, one MnM block a call (L and R)"""

    def __init__(self, tabs: list[float]):
        self.mem = Mem()
        self.L = E.Layout(SCR, TAB, level=CHIP_LEVEL)
        for i, v in enumerate(tabs):
            self.mem.put(TAB + 4 * i, bits(v))
        self.p = Prog("run", mem=self.mem)
        self.tabs = tabs

    def phase(self) -> float:
        return flt(self.mem.get(STATE + 4 * E.S["ph"]))

    def block(self, eqf: float, eqg: float, srr: int, left: list[float], right: list[float]):
        m, p = self.mem, self.p
        m.put(KN, bits(f32(eqf)))
        m.put(KN + 4, bits(f32(eqg)))
        p.r[9] = srr
        s0 = p.steps
        E.prepare(p, self.L, {"P5": KN, "P6": KN + 4}, 9)
        for n in range(16):
            m.put(TB + 4 * n, bits(f32(left[n])))
            m.put(TB + 4 * (32 + n), bits(f32(right[n])))
        p.i[0], p.i[2] = TB, STATE
        E.block(p, self.L)
        out = ([flt(m.get(TB + 4 * n)) for n in range(16)], [flt(m.get(TB + 4 * (32 + n))) for n in range(16)])
        return out, p.steps - s0


def srr_case(c: dict, tabs: list[float]) -> dict:
    port = Port(tabs)
    worst, excluded, held_ok, steps = 0.0, [], True, 0
    prev = None
    for bi, b in enumerate(c["blocks"]):
        x, y = fr(b["inp"]), fr(b["out"])
        knob = b["knob"]
        inc = tabs[E.SR_OFF + 2 * knob]
        ph = port.phase()
        if inc <= 1.0:
            ph *= 0.5
        held = (flt(port.mem.get(STATE + 4 * (E.S["L"] + E.H2))), flt(port.mem.get(STATE + 4 * (E.S["L"] + E.H1))),
                flt(port.mem.get(STATE + 4 * (E.S["R"] + E.H2))), flt(port.mem.get(STATE + 4 * (E.S["R"] + E.H1))))
        (ol, orr), st = port.block(64.0, 63.0, knob, x[1:17], x[18:34])
        steps = max(steps, st)
        if ph > inc:                          # the chip reads outside its streams here
            excluded.append(bi)
            lo_l, hi_l = min(held[:2] + tuple(x[0:17])), max(held[:2] + tuple(x[0:17]))
            lo_r, hi_r = min(held[2:] + tuple(x[17:34])), max(held[2:] + tuple(x[17:34]))
            held_ok &= all(lo_l <= v <= hi_l for v in ol) and all(lo_r <= v <= hi_r for v in orr)
            continue
        worst = max(worst, max(abs(a - w) for a, w in zip(ol + orr, y[:16] + y[16:32])))
        prev = bi
    return {"name": c["name"], "blocks": len(c["blocks"]), "excluded": excluded, "worst": worst, "held_ok": held_ok,
            "steps": steps, "last_included": prev}


def _dcblock(d: list[float]) -> list[float]:
    out, xm, ym = [], 0.0, 0.0
    for v in d:
        ym = v - xm + 0.999 * ym
        xm = v
        out.append(ym)
    return out


def eq_case(c: dict, tabs: list[float]) -> dict:
    port = Port(tabs)
    want, got, sat, steps, low = [], [], None, 0, False
    bound = E.XMAX * CHIP_LEVEL * (1 + 2 ** -22)
    bounded = True
    for bi, b in enumerate(c["blocks"]):
        x = fr(b["inp"])
        y = [v * E.OMAX for v in fr(b["out"])]
        if sat is None and any(w in (0x7FFFFF, 0x800000) for w in words(b["ap"])):
            sat = bi
        eqf, eqg = s24(b["eqf"]) / 65536.0, s24(b["eqg"]) / 65536.0
        low |= eqf < LOW_EQF
        (o, _r), st = port.block(eqf, eqg, 0, x, x)
        steps = max(steps, st)
        bounded &= all(math.isfinite(v) and abs(v) <= bound for v in o)
        want += y
        got += o
    n = len(want) - 2 if sat is None else 16 * sat - 2
    res = {"name": c["name"], "blocks": len(c["blocks"]), "clips_at": sat, "low": low, "bounded": bounded,
           "steps": steps, "compared": max(n, 0)}
    if n <= 0:
        res.update(rms_db=None, peak_db=None, ok=bounded)
        return res
    d = _dcblock([g - w for g, w in zip(got[2:2 + n], want[:n])])
    sr = sum(v * v for v in d)
    rms = 20 * math.log10(math.sqrt(sr / n)) if sr else -300.0
    pk = 20 * math.log10(max(abs(v) for v in d)) if sr else -300.0
    fl = LOW_FLOOR if low else HIGH_FLOOR
    res.update(rms_db=round(rms, 1), peak_db=round(pk, 1), ok=bounded and rms <= fl[0] and pk <= fl[1])
    return res


def load(name: str) -> dict:
    return json.loads((bench.GOLDEN / f"{name}.json").read_text())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", type=pathlib.Path, default=None)
    a = ap.parse_args(argv)
    if not rom.available():
        print("FAIL  the owner's Monomachine OS is not here (dnfw.mnm.rom): cannot run")
        print("\n  mdly eqsrr reference: FAIL")
        return 1
    t0 = time.time()
    checks, report = {}, {}
    gold = {}
    for name, (sha, n) in GOLDENS.items():
        path = bench.GOLDEN / f"{name}.json"
        have = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        checks[f"{name}.json is the golden run this step was made against ({sha[:16]}...)"] = have == sha
        if have == sha:
            gold[name] = load(name)["cases"]
            checks[f"{name}: {n} cases"] = len(gold[name]) == n
    if len(gold) != len(GOLDENS):
        for k, v in checks.items():
            print(("ok    " if v else "FAIL  ") + k)
        print("\n  mdly eqsrr reference: FAIL (the golden runs are missing or not these: MNM_GOLDEN, MDLYEQ.json and "
              "MDLYSRR.json)")
        return 1
    tabs = E.tables(rom.words, E.MNM_RATE)
    hits0 = len(dsl.LOOP_GUARD_HITS)
    # 1. SRR
    srr = [srr_case(c, tabs) for c in gold["MDLYSRR"]]
    worst = max(r["worst"] for r in srr)
    excl = sum(len(r["excluded"]) for r in srr)
    statics = [r for r in srr if r["name"].startswith("srr-k")]
    checks[f"SRR: every block the chip's, within {SRR_TOL:g} of full scale ({sum(r['blocks'] for r in srr)} blocks, "
           f"{len(srr)} cases; worst {worst:.2e}), but the {excl} where the chip reads outside its streams "
           "(an SRR turned down past the phase)"] = worst <= SRR_TOL
    checks["SRR: every value 0..127 held still is the chip's in every block (none read outside)"] = \
        len(statics) == 128 and all(not r["excluded"] for r in statics)
    checks["SRR: on those blocks every output within the values it read (held, not stale)"] = \
        all(r["held_ok"] for r in srr)
    # 2. EQ
    eq = [eq_case(c, tabs) for c in gold["MDLYEQ"]]
    cmp_ = [r for r in eq if r["compared"]]
    hi_ = [r for r in cmp_ if not r["low"]]
    lo_ = [r for r in cmp_ if r["low"]]

    def worst_of(rs, k):
        return max((r[k] for r in rs), default=-300.0)
    checks[f"EQ: {len(cmp_)} of {len(eq)} cases compared up to the chip's allpass clip; at EQF {LOW_EQF} and up "
           f"({len(hi_)}) the difference above 7 Hz at most {HIGH_FLOOR[0]} dB rms, {HIGH_FLOOR[1]} dB peak of "
           f"full scale (worst {worst_of(hi_, 'rms_db')} / {worst_of(hi_, 'peak_db')})"] = all(r["ok"] for r in hi_)
    checks[f"EQ: below EQF {LOW_EQF} ({len(lo_)}: the chip's truncation drift) at most {LOW_FLOOR[0]} dB rms, "
           f"{LOW_FLOOR[1]} dB peak (worst {worst_of(lo_, 'rms_db')} / {worst_of(lo_, 'peak_db')})"] = \
        all(r["ok"] for r in lo_)
    checks["EQ: every output finite and within the port's bound, clipped stretches too"] = all(r["bounded"] for r in eq)
    # 3. negative controls
    bad_c = list(tabs)
    idx = int(64 * 1199 / 128)
    bad_c[E.EQ_OFF + 2 * idx] = f32(bad_c[E.EQ_OFF + 2 * idx] + 1e-3)
    case64 = next(c for c in gold["MDLYEQ"] if c["name"] == "eq-f64-g127")
    neg_eq = eq_case(case64, bad_c)
    bad_s = list(tabs)
    bad_s[E.SR_OFF + 2 * 64] = f32(bad_s[E.SR_OFF + 2 * 64] * (1 + 1e-4))
    neg_srr = srr_case(next(c for c in gold["MDLYSRR"] if c["name"] == "srr-k64"), bad_s)
    checks["negative control: EQF 64's cos w0 1e-3 off fails the EQ check"] = not neg_eq["ok"]
    checks["negative control: SRR 64's step 1e-4 long fails the SRR check"] = neg_srr["worst"] > SRR_TOL
    # 4. steps
    from dnfw.mfx2 import program as P2
    steps = max([r["steps"] for r in srr] + [r["steps"] for r in eq])
    checks[f"the DSL's steps for one MnM block at most {steps} (a DN2 block is two: {2 * steps}), within what MNM "
           f"DLY's cost (EST {P2.EST[P2.MDLY]}) charges besides its delay's ({DELAY_EST}, t11's)"] = \
        2 * steps <= P2.EST[P2.MDLY] - DELAY_EST
    checks["no loop guard hit"] = len(dsl.LOOP_GUARD_HITS) == hits0
    report = {"srr": srr, "eq": eq, "negative": {"eq": neg_eq, "srr": {k: neg_srr[k] for k in ("worst", "excluded")}},
              "steps_a_block": steps, "seconds": round(time.time() - t0, 1)}
    ok = all(checks.values())
    for k, v in checks.items():
        print(("ok    " if v else "FAIL  ") + k)
    print(f"\n  mdly eqsrr reference: {'PASS' if ok else 'FAIL'} ({report['seconds']} s)")
    if a.json:
        a.json.write_text(json.dumps({"ok": ok, "checks": checks, **report}, indent=1) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

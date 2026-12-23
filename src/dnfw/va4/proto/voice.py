"""(VA4 fork) Copied from synth-model src/vasynth/voice.py at synth-model commit bb016a4 (the va lane's prototype), for VA4's
DSP program (dnfw.va.program with VA4): VA4's additions are made here, never in synth-model. Original docstring follows.

One voice of the machine, rendered offline.

Runs at 2x the DN2's 48 kHz (96 kHz) and decimates at the end. Parameters, envelopes, LFOs and
drift are updated once per DN2 block (32 samples at 48 kHz); fast values (oscillator increments,
ladder coefficient, levels) are ramped across the block, as a DSP port would.

Signal path: OSC1 + OSC2 (+ subs) -> AM -> + NOISE -> LADDER (drive inside / after) -> DC block
-> AmpEnv (stand-in for the DN2's AMP page). The DN2's own FLTR page is not modelled.
(VA4, 2026-12-21: -> filter 2 -> the A4's AMP envelope (env.A4Env, its law and 12 shapes) x the note's velocity, at 48 kHz,
ramped across each block from the last block's level, as the DSP program's finish does.)

Drift (DRFT, ours): per oscillator a slow wander (seconds) and a faster flutter, plus a small
random offset each note; the ladder's cutoff wanders a little too (temperature). DRFT 0 is exact.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.signal import resample_poly

from . import BLOCK, RATE
from . import dsp
from .env import A4Env, a4_step
from .ladder import OPEN_K, Ladder, ZdfLadder, ZdfLadderPort, coeffs, zdf_coeffs
from .osc import FDB, Osc
from .params import BY_NAME, DST2
from .params import patch as make_patch

OS = 2
FS = RATE * OS
NB = BLOCK * OS
BDT = NB / FS                                  # seconds per block


@dataclass
class Note:
    start: float
    dur: float
    note: float
    slide: bool = False
    vel: int = 0          # 2026-12-15: the trig's velocity 1..127, the note's level vel / 127; 0 (none sent): full


def mtof(m: float) -> float:
    return 440.0 * 2.0 ** ((m - 69.0) / 12.0)


def ktime(v: float, lo: float, hi: float) -> float:
    return lo * (hi / lo) ** (v / 127.0)


class OU:
    """Ornstein-Uhlenbeck noise, unit variance, correlation time tau, stepped per block."""

    def __init__(self, rng, tau: float):
        self.rng, self.x = rng, float(rng.standard_normal())
        self.a = math.exp(-BDT / tau)
        self.b = math.sqrt(1.0 - self.a * self.a)

    def step(self) -> float:
        self.x = self.a * self.x + self.b * float(self.rng.standard_normal())
        return self.x


def _hp_coef(fc: float) -> float:
    return 1.0 - 2.0 * math.pi * fc / FS


DIN_SPAN = 6.0 / ZdfLadderPort.KIN - 1.0           # 59: a negative OVR's reach (B's was 5, at KIN 1)
CLIP = 3.0
# ENV2's destinations: the knob each moves (PIT, PIT2: the oscillators' pitch, apart)
E2_KNOB = {d: {"S&H": "NSH"}.get(d, d) for d in DST2 if not d.startswith("PIT")}

# ---- VA4 (2026-12-20): the A4's ENVF and ENV2 (env.A4Env), their four routes, vibrato, filter 2 -----------------------
# A route's amount is the envelope x DEP / 64 of its destination's whole span (PIT, PIT1, PIT2: x 48 semitones), as the
# VA's ENV2 was. Destinations: the VA's DST2 list (ENV2 A), the A4's routing numbers (VA4's layout.DEST: ENVF A, ENVF B,
# ENV2 B); F2FRQ F2RES F2DEP move filter 2's FREQ, RESO (0..127) and DEP (-64..63).
MODS = tuple({"S&H": "NSH"}.get(d, d) for d in DST2) + ("F2FRQ", "F2RES", "F2DEP")
# VA4's 16 frame-side values (dnfw.va4.layout DSP_SIDE), as stored (0..127; bip 64 = 0), and filter 2's frame values
X0 = {"ENVF DEP A": 64, "ENVF SHP": 2, "ENVF DEP B": 64, "ENVF LEN": 0, "ENV2 SUS": 64, "ENVF DST A": 0x60,
      "ENV2 REL": 8, "ENVF DST B": 0x60, "ENV2 DEP B": 64, "ENV2 SHP": 2, "VIB SPD": 32, "ENV2 LEN": 0, "VIB DEP": 0,
      "ENV2 DST B": 0x60, "VIB FAD": 64, "AMP SHP": 2}
F20 = {"TYPE": 6, "FREQ": 127, "RESO": 0, "DEP": 64, "TRK": 0}       # PK at RES 0: filter 2 passes all, unchanged
# 2026-12-21: the AMP page's ATK DEC SUS REL, the A4's values (0..127, its time law): open by default (instant, held, never
# falling), as the bench's tests had it
AMP0 = {"ATK": 0, "DEC": 127, "SUS": 127, "REL": 127}
AMP_FLOOR = 2.0 ** -16                           # (dnfw.va4.layout.AMP_FLOOR)
GAIN_RISE = 0.25                                 # (dnfw.va.program.GAIN_RISE, t53)
F2_KMIN = 0.05                                   # filter 2's 1/Q at RES 127 (2 at RES 0, exponential between) [Guessing]
F2_TOP = 0.45 * RATE
FK_DT_TOP = 0.45                                 # (program.FK_DT_TOP)
F2_G_TOP = 6.5                                   # t44: the fork's F2FRQ holds filter 2's g under it (tan(0.45 pi) 6.31)
G_FM_TOP = 6.5                                   # and its FRQ the ladder's (g tan(pi f / FS), f to 0.45 FS: 6.31)


def f2_coeffs(typ: int, freq: float, reso: float, dep: float, trk: float, note: float, e: float):
    """filter 2 (the A4's 2-pole multimode; a TPT state-variable filter at 48 kHz, after the ladder): its block's
    (a1, a2, a3, m0, m1, m2), out = m0 x + m1 bp + m2 lp. FREQ the ladder's FRQ law (20 Hz .. 20 kHz) [Guessing], TRK 32
    a semitone a note (unipolar: the A4's KEYT) from C3, DEP (-64..63) ENVF's 8 octaves at 64 as the ladder's DEP.
    LP1 = lp + bp and HP1 = hp + bp are exactly 1-pole filters at RES 0, with a resonant peak above it; BS = x - k bp
    (widest at RES 0); PK = x + (1 - k) bp with k halved (flat at RES 0, its peak 1/k) [Guessing: the A4's curves]"""
    lfc = math.log2(20.0) + freq / 127.0 * math.log2(1000.0) + trk / 32.0 * (note - 48.0) / 12.0 + dep / 64.0 * 8.0 * e
    fc = 2.0 ** min(math.log2(F2_TOP), max(3.0, lfc))
    g = math.tan(math.pi * fc / RATE)
    k = 2.0 ** (1.0 - reso / 127.0 * math.log2(2.0 / F2_KMIN))
    typ = min(int(typ), 6)
    if typ == 6:
        k *= 0.5
    a1 = 1.0 / (1.0 + g * (g + k))
    m = [(0, 0, 1), (0, 1, 1), (0, 1, 0), (1, 1 - k, -1), (1, -k, -1), (1, -k, 0), (1, 1 - k, 0)][typ]
    return (a1, g * a1, g * g * a1) + tuple(float(x) for x in m) + (g, k)     # (t44: g and k for the fork's F2FRQ)


def filter2(y: np.ndarray, coefs: list, fork: list | None = None) -> np.ndarray:
    """filter 2 on the 48 kHz output: block b's coefficients ramped from block b - 1's across its BLOCK samples. FORK
    (t44): a block's factors on g a sample (the fork's F2FRQ), or None: then a1..a3 a sample from g (ramped from the last
    block's) x the factor (held under F2_G_TOP) and the block's k"""
    out = np.array(y, dtype=float)
    s1 = s2 = 0.0
    prev = None
    gp = None
    for b, c in enumerate(coefs):
        a = c[:3]
        prev = a if prev is None else prev
        gp = c[6] if gp is None else gp
        d = [(a[j] - prev[j]) / BLOCK for j in range(3)]
        cur = list(prev)
        ff = fork[b] if fork else None
        for i in range(BLOCK * b, min(len(y), BLOCK * (b + 1))):
            cur = [cur[j] + d[j] for j in range(3)]
            use = cur
            if ff is not None:
                q = i - BLOCK * b + 1
                g = min((gp + (c[6] - gp) * q / BLOCK) * ff[q - 1], F2_G_TOP)
                a1 = 1.0 / (1.0 + g * (g + c[7]))
                use = (a1, g * a1, g * g * a1)
            x = y[i]
            v3 = x - s2
            v1 = use[0] * s1 + use[1] * v3
            v2 = s2 + use[1] * s1 + use[2] * v3
            s1, s2 = 2.0 * v1 - s1, 2.0 * v2 - s2
            out[i] = c[3] * x + c[4] * v1 + c[5] * v2
        prev = a
        gp = c[6]
    return out


def vib_rate(spd: float) -> float:
    """the vibrato's rate in hertz: 0.1 x 2^(SPD / 16) (0.1 .. 24.5 Hz) [Guessing]"""
    return 0.1 * 2.0 ** (spd / 16.0)


def sin2pi(ph: float) -> float:
    return math.sin(2.0 * math.pi * ph)
FDB_HP = True                                    # 2026-12-17: FDB from the highpassed ladder (False: as before)

def render(p: dict | None, notes: list[Note], seconds: float, seed: int = 0,
           ramps: dict | None = None, amp: dict | None = None, port: bool = False,
           filt: str = "huov", lsub: int = 1, iters: int = 0, fltr: dict | None = None, x: dict | None = None,
           f2: dict | None = None, fork: dict | None = None) -> np.ndarray:
    """-> mono float64 at 48 kHz. ramps: {param: [(t, value), ...]} overriding p over time.
    port: use the DSP port's primitives (dsp.py: Pade tanh, LCG noise, halfband decimator).
    filt: "huov" the ladder as shipped (half-sample feedback), "zdf" the solved one (ZdfLadder; LSUB 2 runs it at 4x,
    ITERS its refinements). FLTR (2026-12-15): the DN2 FLTR page's envelope {ATK, DEC, SUS, REL} (0..127) drives the
    ladder (DEP its amount) in place of the machine's own AD envelope (ATK DEC SHP then unused). AMP (VA4, 2026-12-21): the
    AMP page's {ATK, DEC, SUS, REL} (0..127, the A4's), shaped by X's AMP SHP. FORK (t44): the tuning-fork LFO (proto.fork:
    layout.FORK_FIELDS' names as stored, A and B its destinations' names in MODS, None none)"""
    p = dict(p or make_patch())
    ramps = ramps or {}
    rng = np.random.default_rng(seed)
    o1, o2 = Osc(rng), Osc(rng)
    zdf = filt == "zdf"
    lad = (ZdfLadderPort(rng, lsub) if zdf and port else ZdfLadder(rng, math.tanh, iters, lsub) if zdf
           else Ladder(rng, dsp.tanh if port else math.tanh))
    # VA4: ENVF on the FLTR page's ATK DEC SUS REL (0..127), ENV2 on the VA's ATK2 DEC2 and VA4's SUS REL; X VA4's
    # frame-side values (X0's names, as stored), F2 filter 2's (F20's)
    from ..layout import DEST
    fltr = {"ATK": 0, "DEC": 40, "SUS": 0, "REL": 40, **(fltr or {})}
    X = {**X0, **(x or {})}
    F2 = {**F20, **(f2 or {})}
    envf, env2 = A4Env(), A4Env()
    f2c = []
    f2f = []                                   # t44: filter 2's fork factors a 48 kHz sample (None: none that block)
    from .fork import AUDIO, FRQ_OCT, Fork, fade
    fk = Fork(fork) if fork and fork.get("M") else None
    vph = 0.0
    lcg = dsp.Lcg(seed) if port else None
    A = {**AMP0, **(amp or {})}
    aenv = A4Env(AMP_FLOOR)
    gains = []                                 # each block's (velocity, AMP's last level, its level now)
    d1s, d1f, d2s, d2f, dfc = OU(rng, 3.0), OU(rng, 0.08), OU(rng, 3.0), OU(rng, 0.08), OU(rng, 5.0)
    nblocks = int(math.ceil(seconds * FS / NB))
    out = np.zeros(nblocks * NB)

    starts = sorted(notes, key=lambda n: n.start)
    ni = 0
    gate_off_at = -1.0
    cur_note = target = starts[0].note if starts else 48.0
    gliding = False
    bend = 0.0
    nfade_t = 0.0
    off1 = off2 = 0.0                          # per-note pitch offsets, cents
    dt1 = dt2 = 0.0
    g_prev, a_prev = None, 0.0
    hp1x = hp1y = hp2x = hp2y = 0.0
    dcx = dcy = 0.0
    lfo1 = float(rng.random())
    lfo2 = float(rng.random())
    nhold, ncount, nlp = 0.0, 0, 0.0
    fb_last = 0.0
    vg = 1.0                                   # the note's velocity level
    v_prev = vg
    hp_r = _hp_coef(8.0)                       # AC coupling: pulse droop, extreme PW mutes
    dc_r = _hp_coef(10.0)

    for b in range(nblocks):
        t = b * BDT

        def v0(name):
            r = ramps.get(name)
            if not r:
                return p[name]
            if t <= r[0][0]:
                return r[0][1]
            for (ta, va), (tb, vb) in zip(r, r[1:]):
                if t <= tb:
                    return va + (vb - va) * (t - ta) / (tb - ta)
            return r[-1][1]

        def v(name):                           # the knob, ENV2 added where it is the destination
            x = v0(name)
            if mods.get(name):
                q = BY_NAME[name]
                x = min(q.hi, max(q.lo, x + mods[name] * (q.hi - q.lo)))
            return x

        mods: dict[str, float] = {}

        drft = v("DRFT") / 127.0
        sli_t = ktime(v("SLI"), 0.003, 3.0)
        # note events, at block boundaries
        while ni < len(starts) and starts[ni].start <= t:
            n = starts[ni]
            ni += 1
            legato = gate_off_at > t
            target = n.note
            vg = n.vel / 127.0 if n.vel else 1.0
            gliding = n.slide and legato
            if not gliding:
                cur_note = target
            bend = v("BND") / 64.0 * 24.0
            off1 = drft * 2.5 * float(rng.standard_normal())
            off2 = drft * 2.5 * float(rng.standard_normal())
            if v("TRG"):
                o1.retrigger()
                o2.retrigger()
            envf.trig(X["ENVF SHP"])          # VA4: every trig starts both (an odd shape from 0)
            env2.trig(X["ENV2 SHP"])
            vph = 0.0                          # the vibrato's phase starts again
            aenv.trig(X["AMP SHP"])           # VA4: AMP the A4's (an odd shape from 0)
            if fk:
                fk.trig()
            nfade_t = 0.0
            gate_off_at = n.start + n.dur
        if t >= gate_off_at:
            aenv.release()
        if t >= gate_off_at:                   # the note's end lets go of an envelope whose LEN is 0
            if not X["ENVF LEN"]:
                envf.release()
            if not X["ENV2 LEN"]:
                env2.release()

        # ENV2 (2026-12-18): its value times DEP (-1..1 at -64..64) on its destination, in that knob's whole range
        # (PIT / PIT2: +-48 semitones)
        e2 = env2.advance(v0("ATK2") * 127.0 / 100.0, v0("DEC2"), X["ENV2 SUS"] / 127.0, X["ENV2 REL"], X["ENV2 SHP"],
                          X["ENV2 LEN"])
        ef = envf.advance(fltr["ATK"], fltr["DEC"], fltr["SUS"] / 127.0, fltr["REL"], X["ENVF SHP"], X["ENVF LEN"])
        for env, name, dep in ((ef, DEST.get(X["ENVF DST A"]), X["ENVF DEP A"] - 64),
                               (ef, DEST.get(X["ENVF DST B"]), X["ENVF DEP B"] - 64),
                               (e2, MODS[int(v0("DST2"))], v0("DEP2")),
                               (e2, DEST.get(X["ENV2 DST B"]), X["ENV2 DEP B"] - 64)):
            if name:
                mods[name] = mods.get(name, 0.0) + env * dep / 64.0
        # t44: the tuning fork's routes, DEP / 64 of their span (x its fade); a destination it can't move at audio rate
        # takes its value at the block's start
        fm = {}
        if fk:
            fg = fade(fk.f["FAD"], nfade_t, a4_step)
            w0 = fk.now()
            for name, dep in ((fk.f.get("A"), fk.f["DA"] - 64), (fk.f.get("B"), fk.f["DB"] - 64)):
                if not name:
                    continue
                m_ = dep / 64.0 * fg
                if name in AUDIO:
                    fm[name] = fm.get(name, 0.0) + m_
                else:
                    mods[name] = mods.get(name, 0.0) + m_ * w0
        e2_pit1 = 48.0 * (mods.get("PIT", 0.0) + mods.get("PIT1", 0.0))
        e2_pit2 = 48.0 * (mods.get("PIT", 0.0) + mods.get("PIT2", 0.0))
        # vibrato (VA4): a block-rate sine into both oscillators, DEP / 127 x 2 semitones [Guessing]; FAD (bip) the A4
        # manual's: above 0 fades it out, below 0 in, over T(|FAD|) (the envelopes' law) [Guessing]
        vib = 0.0
        if X["VIB DEP"] > 0:
            vph += vib_rate(X["VIB SPD"]) * BDT
            vph -= 1.0 if vph >= 1.0 else 0.0
            vib = sin2pi(vph) * X["VIB DEP"] / 127.0 * 2.0
            fad = X["VIB FAD"] - 64
            if fad:
                r = min(1.0, max(0.0, nfade_t * a4_step(abs(fad)) / BDT))
                vib *= r if fad < 0 else 1.0 - r
        e2_pit1 += vib
        e2_pit2 += vib
        drft = v("DRFT") / 127.0               # (ENV2 may move it; the note's own offsets took it before)

        # pitch
        if gliding:
            cur_note += (target - cur_note) * (1.0 - math.exp(-BDT * 4.0 / sli_t))
        bend *= math.exp(-BDT * 4.0 / sli_t)
        smd = v("SMD")
        bend1 = bend if smd in (0, 2, 3) else 0.0      # with sync, only the synced one bends
        bend2 = bend if smd in (0, 1, 3) else 0.0
        c1 = drft * (6.0 * d1s.step() + 1.2 * d1f.step()) + off1
        c2 = drft * (6.0 * d2s.step() + 1.2 * d2f.step()) + off2
        ktrk = int(v("KTRK"))                  # 0 both follow the keys, 1 OSC2 fixed, 2 both fixed (at C3, 48)
        n1 = (48.0 if ktrk == 2 else cur_note) + v("TUN1") + v("FIN1") / 64.0 + bend1 + c1 / 100.0 + e2_pit1
        n2 = (48.0 if ktrk else cur_note) + v("TUN2") + v("FIN2") / 64.0 + bend2 + c2 / 100.0 + e2_pit2
        f1 = mtof(n1) + 8.0 * (v("DET1") / 127.0) ** 2
        f2 = mtof(n2) + 8.0 * (v("DET2") / 127.0) ** 2
        ndt1, ndt2 = min(f1 / FS, 0.45), min(f2 / FS, 0.45)
        if b == 0:
            dt1, dt2 = ndt1, ndt2
        ddt1, ddt2 = (ndt1 - dt1) / NB, (ndt2 - dt2) / NB
        one = np.ones(NB)
        fk1 = fk2 = lam1 = lam2 = lfm = one
        fw = None
        if fk:                                 # its NB values on its oscillator's increment (LFO1 OSC1, LFO2 OSC2)
            fw = fk.run(*((dt1, ddt1) if not fk.f["J"] else (dt2, ddt2)), NB)
            if v("SMD") == 0:                 # (sync on: no pitch FM, a gap)
                p1 = 48.0 * (fm.get("PIT", 0.0) + fm.get("PIT1", 0.0))
                p2 = 48.0 * (fm.get("PIT", 0.0) + fm.get("PIT2", 0.0))
                fk1 = 2.0 ** (p1 / 12.0 * fw) if p1 else one
                fk2 = 2.0 ** (p2 / 12.0 * fw) if p2 else one
            if "LEV1" in fm:
                lam1 = np.clip(v("LEV1") + 127.0 * fm["LEV1"] * fw, 0.0, 127.0) / 127.0
            if "LEV2" in fm:
                lam2 = np.clip(v("LEV2") + 127.0 * fm["LEV2"] * fw, 0.0, 127.0) / 127.0
            if "FRQ" in fm:
                lfm = 2.0 ** (FRQ_OCT * fm["FRQ"] * fw)
        f2f.append(2.0 ** (FRQ_OCT * fm["F2FRQ"] * fw[1::2]) if fk and "F2FRQ" in fm else None)

        # PWM LFOs (triangle) and shapes
        lfo1 = (lfo1 + ktime(v("SPD1"), 0.05, 25.0) * BDT) % 1.0
        lfo2 = (lfo2 + ktime(v("SPD2"), 0.05, 25.0) * BDT) % 1.0
        pw1 = max(-1.0, min(1.0, v("PW1") / 64.0 + v("PWM1") / 127.0 * (4.0 * abs(lfo1 - 0.5) - 1.0)))
        pw2 = max(-1.0, min(1.0, v("PW2") / 64.0 + v("PWM2") / 127.0 * (4.0 * abs(lfo2 - 0.5) - 1.0)))
        wav1 = int(v("WAV1"))
        wav2 = int(v("WAV2"))
        o1.set_shape(wav1, pw1, f1)
        o2.set_shape(wav2 if wav2 < 4 else 5, pw2, f2)
        sub1, sub2 = int(v("SUB1")), int(v("SUB2"))
        # t45 (Eugene: SNC above ~20..60 changed nothing): the window is SNC's square (out/va4/sncfit.py: spectral change
        # from SNC 0, mean over 8 intervals, was 0.8..0.97 of hard sync's by SNC 64; squared it spreads over the range)
        win = (v("SNC") / 127.0) ** 2
        am1, am2 = v("AM1"), v("AM2")
        l1, l2 = v("LEV1") / 100.0 * 0.5, v("LEV2") / 100.0 * 0.5
        if lam1 is not one:                    # t44: the fork's LEV route: the level a sample (lam), the mix's at 127
            l1 = 127.0 / 100.0 * 0.5
        if lam2 is not one:
            l2 = 127.0 / 100.0 * 0.5
        fdb = wav1 == FDB

        # noise
        nfade_t += BDT
        nfad = v("NFAD")
        nl = v("NLEV") / 127.0 * 0.5
        if nfad:
            tau = 0.01 * 2.0 ** ((64.0 - abs(nfad)) / 64.0 * 9.0)
            e = math.exp(-nfade_t / tau)
            nl *= e if nfad > 0 else 1.0 - e
        hold_n = 1 + int(((127.0 - v("NSH")) / 127.0) ** 2 * 400.0)
        ncol = v("NCOL")
        if ncol < 0:
            nc = 1.0 - math.exp(-2.0 * math.pi * 20000.0 * 2.0 ** (ncol / 64.0 * 9.0) / FS)
        elif ncol > 0:
            nc = 1.0 - math.exp(-2.0 * math.pi * 20.0 * 2.0 ** (ncol / 63.0 * 9.5) / FS)
        else:
            nc = 0.0
        ngain = math.sqrt((2.0 - nc) / nc) * 0.6 if ncol < 0 else 1.0
        white = lcg.block(NB) if port else rng.standard_normal(NB) * 0.35

        # ladder
        lfc = (math.log2(20.0) + v("FRQ") / 127.0 * math.log2(1000.0)
               + v("FTRK") / 32.0 * (cur_note - 48.0) / 12.0
               + v("DEP") / 64.0 * 8.0 * ef + drft * 0.08 * dfc.step())
        fc = min(22000.0, max(8.0, 2.0 ** lfc))
        m = mods.get
        f2c.append(f2_coeffs(F2["TYPE"], min(127.0, max(0.0, F2["FREQ"] + 127.0 * m("F2FRQ", 0.0))),
                             min(127.0, max(0.0, F2["RESO"] + 127.0 * m("F2RES", 0.0))),
                             min(63.0, max(-64.0, F2["DEP"] - 64 + 127.0 * m("F2DEP", 0.0))), F2["TRK"], cur_note, ef))
        g, k = zdf_coeffs(fc, v("RES") / 127.0, FS * lsub) if zdf else coeffs(fc, v("RES") / 127.0, FS)
        if g_prev is None:
            g_prev = g
        dg = (g - g_prev) / NB
        drv = v("OVR")
        # 2026-12-15: the ladder's input is KIN (0.1) gentler, so a negative OVR reaches B's drive (6) at -64 by a
        # wider span; the level given back by B's rule on it (at -64 the same level as B's)
        din = 1.0 + (-drv / 64.0) * DIN_SPAN if drv < 0 else 1.0
        dout = 1.0 / (1.0 + (din - 1.0) * 0.6)
        da = 1.0 + drv / 63.0 * 8.0 if drv > 0 else 0.0
        dbias = 0.2 * drv / 63.0
        dnorm = 1.0 / (1.0 + 0.15 * (da - 1.0)) if drv > 0 else 1.0
        tb = math.tanh(dbias)
        a_now = aenv.advance(A["ATK"], A["DEC"], A["SUS"] / 127.0, A["REL"], X["AMP SHP"], 0.0)
        gains.append((v_prev, vg, a_prev, a_now))   # t48: from the last block's level x ITS velocity (no jump at a
        v_prev = vg                                 # retrig with another velocity)
        thn = dsp.tanh if port else math.tanh
        gi = g_prev
        base = b * NB

        for i in range(NB):
            dt1 += ddt1
            dt2 += ddt2
            gi += dg
            e1, e2 = dt1 * fk1[i], dt2 * fk2[i]
            if fk1 is not one:                   # (the DSP holds a forked increment under FK_DT_TOP)
                e1 = min(e1, FK_DT_TOP)
            if fk2 is not one:
                e2 = min(e2, FK_DT_TOP)
            w1 = o1.wrap_x(e1)
            w2 = o2.wrap_x(e2)
            s1 = o1.step(e1, sub1, w2 if smd in (2, 3) else None, win) * lam1[i]
            s2 = o2.step(e2, sub2, w1 if smd in (1, 3) else None, win) * lam2[i]
            hp1y = s1 - hp1x + hp_r * hp1y
            hp1x = s1
            hp2y = s2 - hp2x + hp_r * hp2y
            hp2x = s2
            a1, a2 = hp1y, hp2y
            if am1:
                a1 = hp1y * (0.5 + 0.5 * thn(6.0 * hp2y))
            if am2:
                a2 = hp2y * (0.5 + 0.5 * thn(6.0 * hp1y))
            if fdb:
                a1 += fb_last * 2.0
            # noise: sample & hold, colour
            if ncount <= 0:
                nhold = white[i]
                ncount = hold_n
            ncount -= 1
            if ncol < 0:
                nlp += nc * (nhold - nlp)
                nz = nlp * ngain
            elif ncol > 0:
                nlp += nc * (nhold - nlp)
                nz = nhold - nlp
            else:
                nz = nhold
            x = (a1 * l1 + a2 * l2 + nz * nl) * din
            y = lad.step(x, gi if lfm is one else min(gi * lfm[i], G_FM_TOP), k, white[i] * 3e-4) * dout
            # 2026-12-17: FDB takes the ladder's output after the feedback's highpass (v3 - hs), so no DC can build
            # in its loop (FDBK KICK latched at the clip once the filter closed, then sounded nothing)
            fb_last = ((lad.v3 - lad.hs) / lad.KIN * (1.0 + lad.COMP * k) * OPEN_K * dout
                       if FDB_HP and hasattr(lad, "hs") else y)  # the step's own gain, the last sample
            y = max(-CLIP, min(CLIP, y))                 # 2026-12-15: a safety clip, far above playing levels
            if da:
                y = (thn(da * y + dbias) - tb) * dnorm
            dcy = y - dcx + dc_r * dcy
            dcx = y
            out[base + i] = dcy
        dt1, dt2 = ndt1, ndt2
        g_prev, a_prev = g, a_now

    y = dsp.decimate2(out) if port else resample_poly(out, 1, OS)
    y = filter2(y, f2c, f2f)
    ge = None                                  # t53: the gain the last block really ended at
    for b, (gp, g, a0, a1) in enumerate(gains):    # VA4: AMP and the velocity, after filter 2 (the A4's VCA is last)
        start = gp * a0 if ge is None else ge
        end = g * a1
        if start > 0.0:                        # t53: a sounding voice's gain rises at most GAIN_RISE a block
            end = min(end, start + GAIN_RISE)
        if gp == g and ge is None or (start == g * a0 and end == g * a1):
            y[BLOCK * b:BLOCK * (b + 1)] *= g * (a0 + (a1 - a0) / BLOCK * np.arange(1, BLOCK + 1))
        else:                                  # t48: a new velocity: from the last block's gain to this one's
            y[BLOCK * b:BLOCK * (b + 1)] *= start + (end - start) / BLOCK * np.arange(1, BLOCK + 1)
        ge = end
    return y[: int(seconds * RATE)]


def render_poly(p: dict, chords: list[tuple[float, float, list[float]]], seconds: float,
                seed: int = 0, **kw) -> np.ndarray:
    """chords: [(start, dur, [notes])]: one voice per chord note, each with its own drift."""
    width = max(len(c[2]) for c in chords)
    acc = None
    for vi in range(width):
        ns = [Note(s, d, n[vi]) for s, d, n in chords if vi < len(n)]
        y = render(p, ns, seconds, seed=seed * 101 + vi, **kw)
        acc = y if acc is None else acc + y
    return acc

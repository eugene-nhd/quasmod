"""0.648-t13: a routed track clicks on a trig (owner, 2026-12-07: "no matter the attack and release status, a
routed track will click"; "Happens on a trigger").

_gather sums every other voice of an involved track onto its carrier. Until T12 the carrier's own fade (stock's
fade-out of a retriggered voice, FLAG_A) ran when the voice loop reached the carrier, so every voice of a lower
number, already summed in, was faded with it: for one block (0.67 ms) the track's other notes dipped to nothing.
T13 runs the carrier's flags first (_carrier_first), before the loop. Held here, against T12's _gather
(test/data/t13/gather_t12.py, verbatim):
- every memory word T12 writes, T13 writes alike, except the carrier's lanes in the one case the fix is for
  (the carrier flagged, a full track, a voice of a lower number summed in);
- in that case the carrier's lanes are each voice as stock fades it (the carrier's own old note only), summed;
- the click: a ringing lower voice through a carrier retrigger. T12 dips it (the negative control), T13 does not;
- end to end in the test_mfx2_tracks model: a source's routed audio (its target's INJ) through the same trig;
- the carrier is always one of the track's voices when _gather runs (T13 acts on it before the loop's check)."""
from __future__ import annotations

import importlib.util
import math
import random
from pathlib import Path

import pytest

from dnfw.mfx2 import program as P
from dnfw.perc import program as PP
from dnfw.perc.dsl import Mem, Prog, bits, f32, flt

ROOT = Path(__file__).resolve().parents[1]
_ns = dict(P.__dict__)
exec(compile((ROOT / "test/data/t13/gather_t12.py").read_text(), "gather_t12.py", "exec"), _ns)
GATHER_T12 = _ns["_gather"]

_spec = importlib.util.spec_from_file_location("_t13_tracks", ROOT / "test/test_mfx2_tracks.py")
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)
L = T.L
BLK = T.BLK                                    # the model's mono blocks (PP.BUFFERS): voice v's at BLK + 0x80 v
ALT = BLK + 0x800                              # a second set: VOICE_BLOCKS pointing elsewhere than PP.BUFFERS
K_A = f32(P.FADE_A)

FINITE = [0.0, -0.0, 1e-30, -1e-30, 0.05, -0.05, 0.3, -0.3, 1e-4]
SPECIAL = [math.inf, -math.inf, math.nan]


def test_the_model_blocks_do_not_overlap_the_layout():
    for name, table in (("X", L.X), ("A", L.A)):
        for k, a in table.items():
            assert not BLK <= a < ALT + 0x800, (name, k, hex(a))


def _word(rng, pool):
    x = rng.choice(pool) if rng.random() < 0.3 else rng.uniform(-0.2, 0.2)
    return bits(f32(x)) if not math.isnan(x) else 0x7FC00000


def _flags(rng):
    return [rng.choice([0, 0, 0, 1, 1, 0x80, 0xFF]) for _ in range(16)]


def _put_bytes(m, base, bs):
    for k in range(4):
        m.put(base + 4 * k, sum(bs[4 * k + j] << (8 * j) for j in range(4)))


def _gather_mem(rng, t, own, c, full, isfx, flag_a, flag_s, alt, pool):
    m = Mem()
    m.put(L.X["t"], t)
    m.put(L.A["CAR"] + 4 * t, c)
    m.put(L.A["OWN"] + 4 * t, own)
    m.put(L.X["fxm"], ((1 << t) if isfx else 0) | (rng.getrandbits(16) & ~(1 << t)))
    m.put(L.X["full"], 1 if full else 0)
    _put_bytes(m, P.FLAG_A, flag_a)
    _put_bytes(m, P.FLAG_S, flag_s)
    for v in range(16):
        m.put(PP.BUFFERS + 4 * v, BLK + 0x80 * v)
        m.put(P.VOICE_BLOCKS + 4 * v, (ALT if alt else BLK) + 0x80 * v)
        for k in range(64):
            m.put(P.LANES + 256 * v + 4 * k, _word(rng, pool))
        for k in range(32):
            m.put(BLK + 0x80 * v + 4 * k, _word(rng, pool))
            m.put(ALT + 0x80 * v + 4 * k, _word(rng, pool))
    return m


def _run(fn, initial):
    m = Mem(initial.w.get)
    p = Prog("run", mem=m, prefix="m2", fast=False)
    fn(p, L)
    return m


def _faded(xs):
    """64 lane words (L then R) x (1 - k j), as _fade computes them"""
    out, g = list(xs), 1.0
    for j in range(32):
        out[32 + j] = f32(out[32 + j] * g)
        out[j] = f32(out[j] * g)
        g = f32(g - K_A)
    return out


def _lane_addrs(v):
    return {P.LANES + 256 * v + 4 * k for k in range(64)}


def _lanes_of(m, v):
    return [flt(m.get(P.LANES + 256 * v + 4 * k)) for k in range(64)]


def _case(rng, pool, c=None, own=None, full=None, isfx=None, flag_c=None):
    t = rng.randrange(16)
    own = own if own is not None else (rng.getrandbits(16) or 1)
    if c is None:
        c = rng.choice([v for v in range(16) if own >> v & 1])
    isfx = rng.random() < 0.25 if isfx is None else isfx
    full = (isfx or rng.random() < 0.75) if full is None else full
    flag_a, flag_s = _flags(rng), _flags(rng)
    if flag_c is not None:
        flag_a[c] = flag_c
    return dict(t=t, own=own, c=c, full=full, isfx=isfx, flag_a=flag_a, flag_s=flag_s, alt=rng.random() < 0.3)


def _check(rng, case, pool):
    initial = _gather_mem(rng, pool=pool, **case)
    old, new = _run(GATHER_T12, initial), _run(P._gather, initial)
    c, own = case["c"], case["own"]
    lower = any(own >> v & 1 for v in range(c))
    changed = case["flag_a"][c] != 0 and case["full"] and lower
    if not changed:
        assert old.w == new.w, case
        return False
    car = _lane_addrs(c)
    assert set(old.w) == set(new.w), case
    assert {a: w for a, w in old.w.items() if a not in car} == {a: w for a, w in new.w.items() if a not in car}, case
    if pool is FINITE:
        y = _faded(_lanes_of(initial, c))
        for v in range(16):
            if v != c and own >> v & 1:
                x = _lanes_of(initial, v)
                if case["flag_a"][v]:
                    x = _faded(x)
                y = [f32(a + b) for a, b in zip(y, x)]
        assert [bits(f32(a)) for a in y] == [new.get(a) for a in sorted(car)], case
    return True


@pytest.mark.parametrize("pool", ["finite", "special"])
def test_t13_gather_writes_what_t12_wrote_except_the_fixed_case(pool):
    words = FINITE if pool == "finite" else FINITE + SPECIAL
    rng = random.Random(64813 if pool == "finite" else 64814)
    changed = 0
    for _ in range(400):
        changed += _check(rng, _case(rng, words), words)
    assert 40 < changed < 400                   # both kinds of case were met


def test_every_carrier_position_on_a_full_track_of_sixteen():
    """the carrier at each of 0..15, flagged, every voice of the track sounding: lower voices summed in"""
    rng = random.Random(64815)
    for c in range(16):
        for isfx in (False, True):
            case = _case(rng, FINITE, c=c, own=0xFFFF, full=True, isfx=isfx, flag_c=1)
            assert _check(rng, case, FINITE) == (c > 0)


def test_unflagged_carrier_or_lone_voice_or_dry_track_is_bit_identical():
    rng = random.Random(64816)
    for _ in range(120):
        case = _case(rng, FINITE + SPECIAL, flag_c=0)
        assert not _check(rng, case, FINITE + SPECIAL)
        lone = _case(rng, FINITE + SPECIAL, flag_c=1)
        lone["own"] = 1 << lone["c"]
        assert not _check(rng, lone, FINITE + SPECIAL)
        dry = _case(rng, FINITE + SPECIAL, full=False, isfx=False, flag_c=1)
        assert not _check(rng, dry, FINITE + SPECIAL)


def _click_mem(c, ring):
    """track 0: voices c (the carrier, retriggered: FLAG_A and FLAG_S set, its old note silent) and RING (still
    sounding, a steady 0.05 on both lanes); a full track (it routes out)"""
    m = Mem()
    m.put(L.X["t"], 0)
    m.put(L.A["CAR"], c)
    m.put(L.A["OWN"], (1 << c) | (1 << ring))
    m.put(L.X["fxm"], 0)
    m.put(L.X["full"], 1)
    fa = [0] * 16
    fa[c] = 1
    _put_bytes(m, P.FLAG_A, fa)
    _put_bytes(m, P.FLAG_S, fa)
    for v in range(16):
        m.put(PP.BUFFERS + 4 * v, BLK + 0x80 * v)
        m.put(P.VOICE_BLOCKS + 4 * v, BLK + 0x80 * v)
        for k in range(64):
            m.put(P.LANES + 256 * v + 4 * k, bits(f32(0.05)) if v == ring else 0)
    return m


def test_the_click_a_ringing_lower_voice_through_a_carrier_retrigger():
    """the owner's click, at its source: carrier 5 retriggered while voice 2 of its track rings on. T12 (the
    negative control): voice 2 faded out with the carrier's old note, to nothing at the block's end, back at full
    the next block. T13: voice 2 untouched, the carrier's own (silent) old note faded"""
    m = _click_mem(5, 2)
    old, new = _run(GATHER_T12, m), _run(P._gather, m)
    steady = f32(0.05)
    assert _lanes_of(new, 5) == [steady] * 64
    t12 = _lanes_of(old, 5)
    g = 1.0
    for j in range(32):
        assert t12[j] == t12[32 + j] == f32(steady * g), j
        g = f32(g - K_A)
    assert abs(t12[31]) < 0.001 * steady and abs(t12[63]) < 0.001 * steady       # the dip: to nothing
    for out in (old, new):
        assert _lanes_of(out, 2) == [0.0] * 64                                 # summed, then zeroed
        assert out.get(P.FLAG_A + 4) & 0xFF00 == 0 and out.get(P.FLAG_S + 4) & 0xFF00 == 0    # flags of voice 5


def test_a_higher_ringing_voice_was_never_dipped():
    """carrier 2, voice 5 ringing: summed after the carrier's fade in T12 too, so both are the same, bit for bit"""
    m = _click_mem(2, 5)
    old, new = _run(GATHER_T12, m), _run(P._gather, m)
    assert old.w == new.w
    assert _lanes_of(new, 2) == [f32(0.05)] * 64


@pytest.mark.parametrize("version", ["t12", "t13"])
def test_routed_audio_through_a_source_carrier_retrigger(monkeypatch, version):
    """end to end, the test_mfx2_tracks model: track 0 (voices 2 and 5, carrier 5) routed into track 3. Voice 2
    holds a steady tone, voice 5 is retriggered in block 3 (stock sets its FLAG_A and FLAG_S for that block).
    What track 3 receives (its INJ, added before its chain next block): T13 the same in block 3 as in block 2,
    T12 (the negative control) faded to nothing across block 3: the click the target then plays"""
    if version == "t12":
        monkeypatch.setattr(P, "_gather", GATHER_T12)
    vt = list(range(16))
    vt[0], vt[2], vt[5] = 2, 0, 0
    mem = T._mem(vt, {}, silent=tuple(range(16)))
    T._blocks(mem)
    T._routes(mem, {0: [3]})
    mem.put(L.A["CAR"], 5)                      # kept while it is track 0's (_voices)
    injs = []
    for f in range(6):
        mem.put(PP.TRIG_WORD, (1 << (16 + 3)) if f == 0 else (1 << (16 + 5)) if f == 3 else 0)
        flag = 1 << 8 if f == 3 else 0          # voice 5: byte 1 of the second word
        for k in range(4):
            mem.put(P.FLAG_A + 4 * k, flag if k == 1 else 0)
            mem.put(P.FLAG_S + 4 * k, flag if k == 1 else 0)
        T._cycle(mem, {2: [0.05] * 32, 5: [0.0] * 32})
        assert mem.get(L.A["CAR"]) == 5
        injs.append(T._inj(mem, 3))
    steady = injs[2]
    assert all(abs(x) > 1e-3 for x in steady) and len(set(steady)) == 1
    assert injs[4] == injs[5] == steady
    if version == "t13":
        assert injs[3] == steady
    else:
        assert abs(injs[3][0] - steady[0]) == 0 and abs(injs[3][31]) < 0.001 * abs(steady[31])


def test_the_carrier_is_always_one_of_the_tracks_voices_when_gathered(monkeypatch):
    """T13 acts on X c before the voice loop, where T12 reached it only through the loop's ownership test. Over
    random voice moves, routes, effects, FX-machine voices, notes, flags and garbage left in CAR (NONE, out of
    range, a voice another track now plays), X c is a voice of X t each time _carrier_first runs"""
    real, seen = P._carrier_first, []

    def check(p, layout):
        t, c = p.mem.get(layout.X["t"]), p.mem.get(layout.X["c"])
        own = p.mem.get(layout.A["OWN"] + 4 * t)
        assert 0 <= c <= 15 and own >> c & 1, (t, c, hex(own))
        seen.append((t, c))
        real(p, layout)
    monkeypatch.setattr(P, "_carrier_first", check)
    rng = random.Random(64817)
    for scenario in range(16):
        vt = [rng.randrange(16) for _ in range(16)]
        ftypes = {t: rng.choice([0, 0, 0, P.CHORUS, P.PHASER]) for t in range(16)}
        fx = {v: P.FX_TYPE for v in rng.sample(range(16), 2)}
        mem = T._mem(vt, ftypes, types=fx, tone=tuple(range(16)))
        T._blocks(mem)
        srcs = rng.sample(range(12), 3)
        T._routes(mem, {s: sorted(rng.sample(range(s + 1, 16), rng.randint(1, 3))) for s in srcs})
        for frame in range(4):
            for t in range(16):
                if rng.random() < 0.4:
                    mem.put(L.A["CAR"] + 4 * t, rng.choice([P.NONE, 0xFFFFFFFF, 99, 17, rng.randrange(16)]))
            v = rng.randrange(16)
            T.T._put16(mem, P.ROUTE16 + 2 * v, rng.randrange(16))
            mem.put(PP.TRIG_WORD, rng.getrandbits(16) << 16)
            for k in range(4):
                mem.put(P.FLAG_A + 4 * k, rng.getrandbits(32) & 0x01010101)
                mem.put(P.FLAG_S + 4 * k, rng.getrandbits(32) & 0x01010101)
            P.run_frame(L, mem)
    assert len(seen) > 100 and len({c for _, c in seen}) > 8

"""The Monomachine machines (docs/mnm.md) against the Monomachine's own output.

The golden runs are the Monomachine's DSP code run in an emulator, outside the repository
(`MNM_GOLDEN`; the firmware is Elektron's): every case of every machine, in run mode, with
the increments exactly the Monomachine's, within 60 dB signal-to-error. And each machine's
`pitch` (the increments from the DN2's pitch, in float) against the exact ones."""

from __future__ import annotations

import pytest

from dnfw.mnm import bench, ddrw, dens, fm, gnd, rom, sid, swave, vo6, wave
from dnfw.mnm import core as C

MACHINES = {"WAVE": wave, "SID": sid, "DENS": dens, "DDRW": ddrw, "VO6": vo6,
            "FMSTAT": fm.Stat, "FMPAR": fm.Par, "FMDYN": fm.Dyn,      # v0.59: FM+
            "GNDSIN": gnd.Sin, "GNDNOIS": gnd.Nois,                    # 0.648-t17: GND
            # 0.648-t17: SWAVE (each its cases and its cases at the DN2's pitch extremes; ENS with its chorus)
            "SWSAW": swave.Saw, "SWPULS": swave.Puls, "SWENS": swave.EnsDry, "SWENSCHR": swave.Ens}
EXACT = (gnd.Sin, gnd.Nois, swave.Saw, swave.Puls, swave.EnsDry, swave.Ens)    # 0.648-t17: every word
pytestmark = pytest.mark.skipif(not (rom.available() and bench.GOLDEN.is_dir()),
                                reason="needs the owner's Monomachine OS and the golden runs")


def _cases():
    out = []
    for name in MACHINES:
        if (bench.GOLDEN / f"{name}.json").exists():
            out += [(name, c["name"]) for c in bench.golden(name)["cases"]]
    return out


_G = {}


def _golden(name):
    if name not in _G:
        _G[name] = {c["name"]: c for c in bench.golden(name)["cases"]}
    return _G[name]


def _trimmed(M) -> bool:
    """v0.51: a machine re-made lighter, not bit for bit: SID below 12x (sid.OS), DDRW and DENS
    below 2x (dpro.OS), VO-6's series formants in float (vo6.SER_EXACT)"""
    from dnfw.mnm import dpro
    if M is sid:
        return sid.OS != 12
    if M in (ddrw, dens):
        return dpro.OS != 2
    if M is vo6:
        return not vo6.SER_EXACT
    return False


@pytest.mark.parametrize("name,case", _cases())
def test_against_the_monomachine(name, case):
    M = MACHINES[name]
    g = _golden(name)[case]
    ours, theirs = bench.run_case(M, g)
    if _trimmed(M):
        # v0.51: held by its level and spectrum (bench.likeness); NOIS by its level
        noise = name == "SID" and any(e[1] and e[1][3] >= 103 for e in g["events"])
        r = bench.likeness(ours, theirs, noise)
        assert r["ok"], {k: v for k, v in r.items() if k != "ok"}
        return
    r = bench.compare(ours, theirs)
    if _chaotic(M, g):
        # v0.59: FM+'s self feedback at 32 and above (dnfw.mnm.fm): within 60 dB, or held by its
        # level and spectrum as the trimmed machines are
        assert r["snr_db"] >= 60.0 or bench.likeness(ours, theirs)["ok"], r
        return
    assert r["snr_db"] >= 60.0 or r["rms_err"] < 2.0 ** -20, r
    if M in EXACT:
        # 0.648-t17: the GND and SWAVE machines are the Monomachine's words, every one (dnfw.mnm.gnd, swave)
        assert ours == theirs, next(k for k, (a, b) in enumerate(zip(ours, theirs)) if a != b)


def _chaotic(M, g) -> bool:
    k = getattr(M, "FB_KNOB", None)
    return k is not None and any(e[1] and e[1][k] >= 32 for e in g["events"])


def test_fm_chaotic_cases_are_only_the_self_feedback_ones():
    """the negative control for the FM+ rule: the likeness test refuses a chaotic case 6 dB
    down, and a case without self feedback (FM+ PAR's all; STAT's, DYN's at FB 0) is held to
    60 dB"""
    for name in ("FMSTAT", "FMDYN"):
        M = MACHINES[name]
        cases = bench.golden(name)["cases"]
        hot = [c for c in cases if _chaotic(M, c)]
        cold = [c for c in cases if not _chaotic(M, c)]
        assert hot and cold
        ours, theirs = bench.run_case(M, hot[-1])
        assert not bench.likeness([v * 0.5 for v in ours], theirs)["ok"]
    assert not any(_chaotic(fm.Par, c) for c in bench.golden("FMPAR")["cases"])


@pytest.mark.parametrize("name", [n for n, M in MACHINES.items() if _trimmed(M)])
def test_trimmed_likeness_fails_a_wrong_level(name):
    """the negative control: the likeness test refuses the same output 6 dB down (a trimmed
    machine's decimator shift one bit off: v0.51's first measurement of SID at 4x)"""
    g = bench.golden(name)["cases"][0]
    ours, theirs = bench.run_case(MACHINES[name], g)
    assert bench.likeness(ours, theirs)["ok"]
    assert not bench.likeness([v * 0.5 for v in ours], theirs)["ok"]


# 0.648-t17: NOIS has no pitch; SWAVE's increments are the Monomachine's own from F, word for word (test_t17_swave)
@pytest.mark.parametrize("name", [n for n in MACHINES if n != "GNDNOIS" and not n.startswith("SW")])
def test_pitch(name):
    """the float increments within 1e-4 of the integer ones (a fraction of a cent)"""
    from dnfw.mnm import exact as X
    from dnfw.perc.dsl import Prog
    M = MACHINES[name]
    knobs = [0, 0, 0, 0, 0, 0, 64, 64]
    for F in range(0x800, 0x5000, 0x377):
        A = X.increment(F)
        b = bench.Bench(M)
        p = b._prog()
        for k, x in enumerate(knobs):
            p.fconst(0, x / 128.0)
            p.sti(C.P0 + k, 3, 0)
        p.fconst(0, A / 2.0 ** 24)
        C.vws(p, "A", 0)
        M.pitch(p, b.L)
        want = M.exact(A, F, knobs)
        got = b.mem.get(b.L.md.state + 4 * C.VW["i1"])
        assert abs(got - want["i1"]) <= max(2, 1e-4 * want["i1"]), (F, got, want)


def test_vo6_tables_where_the_layout_says():
    """VO-6's tables (rom.vo6_words) sit in rom.table_words where core.Layout addresses them"""
    L = bench.layout()
    words = rom.table_words()
    at = (L.VO["c1"] - L.tables) // 4
    assert words[at:at + len(rom.vo6_words())] == rom.vo6_words()
    assert sum(n for _, n in C.VO_TABLES) == len(rom.vo6_words())


def test_ddrw_reciprocal_after_vo6():
    import hashlib
    import struct
    L = bench.layout()
    words = rom.table_words()
    at = (L.TIME_RECIP - L.tables) // 4
    original = words[at:at + C.TIME_WORDS]
    # The independently emulated original X:$144C49..$144CC8 table.
    assert len(original) == 128
    assert hashlib.sha256(struct.pack("<128I", *original)).hexdigest() == (
        "df0c13bd6aad7cba68f9eb6b999ce008b6eb05006434912d4a26b953cdb08f1d"
    )
    # v0.637: after FM+'s (v0.59), which follow VO-6's
    assert at == (L.FM["sine"] - L.tables) // 4 + len(rom.fm_words())
    assert L.TIME_RECIP + 4 * C.TIME_WORDS <= L.DIGI


def test_digibank_room():
    """DPRO's stand-in (built by the DSP, 256 KB at the Monomachine tables + DIGI_OFF) lies past
    the Machinedrum/Monomachine tables' end and below the Machinedrum voices (1 MB on)."""
    from dnfw.md import core as K
    mnm = K.TABLE_LAYOUT["mnm"][0]
    lo, hi = mnm + C.DIGI_OFF, mnm + C.DIGI_OFF + 4 * C.DIGI_WORDS
    assert lo >= K.TABLE_LAYOUT["_end"][0] and hi <= 0x100000, (hex(lo), hex(hi))


# The BR mapping is retained; TIME now uses original packet42 tempo, not the
# former custom quadratic host curve. The original golden fixtures stay intact.
def _ddrw_host(inputs, tempo_word=None):
    from dnfw.md import core as K
    from dnfw.mnm import machines as MM
    from dnfw.perc import machines as PM
    from dnfw.perc.dsl import flt
    b = bench.Bench(ddrw)
    L = b.L.md
    p = b._prog()
    for k, x in enumerate(inputs):
        p.iconst(0, x)
        p.sti(K.INP0 + k, 3, 0)
    MM._host_ddrw(p, L)
    if tempo_word is not None:
        b.mem.put(PM.FRAME + 216, tempo_word)
        MM._tempo_ddrw(p, L)
    knobs = [round(flt(b.mem.get(L.state + 4 * (K.W0 + C.P0 + k))) * 128) for k in range(8)]
    return knobs, flt(b.mem.get(L.state + 4 * (K.W0 + ddrw.HOST_GLIDE)))


@pytest.mark.parametrize("br,want", [(0, 0), (1, 64), (64, 95), (127, 127)])
def test_ddrw_br_mapped(br, want):
    knobs, _ = _ddrw_host([5 << 7, 64 << 7, 9 << 7, 0, br << 7, 3 << 7, br << 7, 64 << 7])
    assert knobs == [5, 64, 9, 0, want, 3, want, 64]


@pytest.mark.parametrize("raw,original_word", [(0, 2880), (7200, 1440), (14400, 2880),
                                               (14460, 2892), (14461, 2892.2),
                                               (21600, 4320), (36000, 7200)])
def test_ddrw_tempo_multiplier(raw, original_word):
    _, g = _ddrw_host([0, 0, 0, 16 << 7, 0, 0, 0, 64 << 7], raw)
    assert g == pytest.approx(original_word * C.Q23, rel=1e-7)


# Actual original OS1.32B HI08/DMA -> DDRW render observations, not values
# generated from this implementation. Original SysEx SHA256:
# fe13c09f661cdba5fe57813240fa1574de1ee0a3ddd7047fc39d0318cba1a710.
# (integer BPM, TIME, retained Q23 increment, 16-sample halves to saturation)
_DDRW_ORIGINAL_TIMING = [
    (60, 0, 8388607, 1), (60, 16, 2864, 2929),
    (60, 64, 749, 11200), (60, 127, 380, 22076),
    (120, 0, 8388607, 1), (120, 16, 5728, 1465),
    (120, 64, 1498, 5600), (120, 127, 760, 11038),
    (180, 0, 8388607, 1), (180, 16, 8593, 977),
    (180, 64, 2247, 3734), (180, 127, 1141, 7352),
    (300, 0, 8388607, 1), (300, 16, 14322, 586),
    (300, 64, 3745, 2240), (300, 127, 1902, 4411),
]


@pytest.mark.parametrize("bpm,time,step,halves", _DDRW_ORIGINAL_TIMING)
@pytest.mark.parametrize("mask", [1, 2, 3])
def test_ddrw_retains_original_fade_step(bpm, time, step, halves, mask):
    import math
    from dnfw.md import core as K
    from dnfw.perc.dsl import bits, flt
    c = bench.golden("DDRW")["cases"][0]
    b = bench.Bench(ddrw)
    A, F = c["A"][0], c["F"][0]
    b.block(A, F, [0, 64, 0, 0, 0, 0, 0, 64], True)
    b.mem.put(b.L.md.state + 4 * (K.W0 + ddrw.HOST_GLIDE), bits(bpm * 24 * C.Q23))
    knobs = [40 if mask & 1 else 0, 64, 40 if mask & 2 else 0, time, 0, 0, 0, 64]
    for n in range(1, 4):
        b.block(A, F, knobs if n == 1 else None)
        for oscillator in range(2):
            address = b.L.md.state + 4 * (K.S0 + 4 * oscillator + ddrw.S_FD)
            expected = min(8388607, n * step) if mask & (1 << oscillator) else 8388607
            assert flt(b.mem.get(address)) == expected * C.Q23
    # Full interpolation slope is preserved; only the retained increment loses
    # its fractional part. Testing this prevents quantization in the wrong place.
    rate = flt(b.mem.get(b.L.W["rate"])) * 2 ** 23
    assert step <= rate < step + 1
    assert math.ceil(8388607 / step) == halves


# Original HI08/DMA rate observations near an integer carry. A direct float
# product using even the exact reciprocal table produces the wrong high word
# in the first three cases. The previous continuous reciprocal misses the last.
@pytest.mark.parametrize("bpm,time,hi,lo", [
    (187, 1, 75883, 16734208),
    (209, 8, 18846, 16762880),
    (275, 20, 10627, 16766976),
    (300, 66, 3633, 16756736),
])
def test_ddrw_fixed_point_rate_preserves_the_original_words(bpm, time, hi, lo):
    from dnfw.md import core as K
    from dnfw.perc.dsl import bits, f32, flt
    b = bench.Bench(ddrw)
    p = b._prog()
    b.mem.put(p.i[3] + 4 * (K.W0 + C.P0 + 3), bits(time / 128.0))
    b.mem.put(p.i[3] + 4 * (K.W0 + ddrw.HOST_GLIDE), bits(bpm * 24 * C.Q23))
    ddrw._rates(p, b.L)
    assert flt(p.r[2]) == f32((hi * 2 ** 24 + lo) / 2 ** 47)
    assert flt(p.r[3]) == hi * C.Q23


def test_ddrw_original_fixture_zero_multiplier_is_separate():
    from dnfw.md import core as K
    from dnfw.perc.dsl import bits
    c = bench.golden("DDRW")["cases"][0]
    def render(explicit):
        b = bench.Bench(ddrw)
        b.mem.put(b.L.md.state + 4 * (K.W0 + ddrw.HOST_GLIDE), bits(explicit))
        out = []
        for n in range(4):
            out += b.block(c["A"][n], c["F"][n],
                           [0 if n == 0 else 40, 64, 0, 127, 0, 0, 0, 64], n == 0)
        return out
    assert render(0.0) == render(C.TOP)


def test_ddrw_complete_perc_voice_uses_source_clock(monkeypatch):
    """1465 original source halves must span ~0.5315 seconds at the DN2 output.
    A half-render per48kHz frame or the old quadratic curve cannot pass this.
    """
    from dnfw.md import core as K
    from dnfw.mnm import dpro, machines as MM
    from dnfw.perc import live as PL
    from dnfw.perc.dsl import flt
    h = PL.Harness()
    h.words.update(dpro.bench_words(h.L.md.mnm))
    h.mem.put(PL.M.FRAME + 216, 14400)
    typ = MM.TYPES[MM.NAMES.index(ddrw.NAME)]
    h.set_mnm(typ, [0, 64, 0, 0, 0, 0, 0, 64])
    h.block(60.0, True)
    for _ in range(3):
        h.block()
    count, completed = 0, None
    original = ddrw.half
    def observed(p, L):
        nonlocal count, completed
        original(p, L)
        count += 1
        fade = flt(p.mem.get(p.i[3] + 4 * (K.S0 + ddrw.S_FD)))
        if completed is None and fade >= C.TOP:
            completed = count
    monkeypatch.setattr(ddrw, "half", observed)
    h.set_mnm(typ, [40, 64, 0, 16, 0, 0, 0, 64])
    for n in range(900):
        h.block()
        if completed is not None:
            break
    assert completed == 1465, completed
    assert abs((n + 1) * 32 / 48000 - 1465 * 16 / 44100) < 32 / 48000

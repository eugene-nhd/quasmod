"""0.648-t17 (owner, 2026-12-09: "I want to add: ... SWAVE-SAW ... SWAVE-PUL (or SWAVE-PULSE) ... SWAVE-ENS — Ensemble
machine generating up to four-note chords with chorus", "NEW ADDED DSPS MUST MATCH MONOMACHINE DSP IN THE SHARQ FOLDER
IN TERMS OF ACCURACY", "Optimize so no overruns occur, ensure other machines are protected", "image 2 to be the second
image (superwave)"; 2026-12-10: "all in one, dont worry about bbox").

- SWAVE-SAW, SWAVE-PULS and SWAVE-ENS (dnfw.mnm.swave) are Monomachine machines 11..13, machine types 24, 25, 26,
  after every type T16 had and GND's 22, 23, which keep their numbers.
- Their sound is the Monomachine's word for word on its golden runs (SWSAW, SWPULS, SWENS: each machine's cases and its
  cases at the DN2's pitch extremes, F 0 to 0x5800; SWENSCHR: ENS with its chorus, the chorus's left output), held by
  test_mnm and the gate's swave-ref step (scripts/t17_swave_ref.py); the golden runs are never in the repository.
- Here what the golden runs do not reach: the pitch (the increment A from F, word for word, at every F the DN2 plays);
  a render through PERC's whole voice (its two blocks, the kernel copied to L1 from KCOPY_F) word for word the bench's;
  the ring words' bound, which the port's leaving out the Monomachine's limiter rests on; the event loop's periods at
  every knob; every memory read and write inside its own table or area, at every corner and from garbage state; the
  output bounded and finite; the chorus's line, in the slot's own delay area, never heard before it is written.
- MACHINE SEL's picture for the three is the owner's SuperWave (image 2), in the picture area; the pages name them.
"""
from __future__ import annotations

import math
import pathlib
import random
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAMES = ("SWAVE-SAW", "SWAVE-PULS", "SWAVE-ENS")


def _rom():
    from dnfw.mnm import rom
    if not rom.available():
        pytest.skip("needs the owner's Monomachine OS")


def _M(which: str):
    from dnfw.mnm import swave
    return {"SAW": swave.Saw, "PULS": swave.Puls, "ENS": swave.Ens, "ENSD": swave.EnsDry}[which]


def test_swave_is_types_24_to_26_after_everything_before():
    from dnfw.mnm import machines as MM
    from dnfw.perc import program as PP
    from dnfw.waverider import pages
    assert MM.NAMES[-3:] == NAMES
    assert MM.TYPES == (6, 7, 14, 15, 16, 18, 19, 20, 22, 23, 24, 25, 26)
    assert {t: k for t, k in PP.MNM_TYPES.items() if t < 24} == {6: 0, 7: 1, 14: 2, 15: 3, 16: 4, 18: 5, 19: 6,
                                                                 20: 7, 22: 8, 23: 9}
    assert (PP.MNM_TYPES[24], PP.MNM_TYPES[25], PP.MNM_TYPES[26]) == (10, 11, 12)
    assert MM.LIST_NAMES["SWAVE-SAW"] == ("SWAVE Saw", "SAW")
    assert MM.LIST_NAMES["SWAVE-PULS"] == ("SWAVE Puls", "PLS")
    assert MM.LIST_NAMES["SWAVE-ENS"] == ("SWAVE Ens", "ENS")
    assert len(pages.MNM_KINDS) == len(MM.TYPES) == 13
    # the parameters as the Monomachine's manual lists them (Appendix A); SAW's fourth place is unused
    assert [M.PNAMES for M in MM.MODULES[-3:]] == [
        ("UNIL", "UNIW", "UNIX", "---", "SUBX", "SUB1", "SUB2", "TUNE"),
        ("UNIL", "UNIW", "SUB1", "SUB2", "PW", "PWAD", "PWRS", "TUNE"),
        ("PCH2", "PCH3", "PCH4", "WAVE", "PW", "CHRL", "CHRW", "TUNE")]


def test_their_cost_and_floor():
    """the model's cost (test_perc_live holds it to the steps; here the most a DN2 block took at the DN2's top pitch,
    every knob, its first block: SAW 42,370, PULS 46,014, ENS 36,047, x 1.5) and the guard's floor, FLOOR"""
    from dnfw.perc import guard as G
    from dnfw.perc import program as PP
    assert (PP.MNM_COST["SWAVE-SAW"], PP.MNM_COST["SWAVE-PULS"], PP.MNM_COST["SWAVE-ENS"]) == (64_000, 70_000, 55_000)
    for worst, name in ((42_370, "SWAVE-SAW"), (46_014, "SWAVE-PULS"), (36_047, "SWAVE-ENS")):
        assert worst * 3 // 2 <= PP.MNM_COST[name]
    assert all(G.FLOOR_MNM[n] == G.FLOOR == 60_000 for n in NAMES)
    floors = PP.mnm_floors()
    assert floors[24] == floors[25] == floors[26] == G.FLOOR
    assert {t: v for t, v in floors.items() if t < 24} == {6: 53300, 7: 53300, 14: 53300, 15: 53300, 16: 144000,
                                                            18: 53400, 19: 53400, 20: 53400, 22: 60000, 23: 60000}


def test_the_pitch_is_the_monomachines_increment_at_every_F():
    """pitch(): VW i1, i2 = exact.increment(F), word for word, for every F 0..0x5800 (the DN2's whole range: F_TOP);
    i3 2 (a render's two blocks); i4 1 (the kernel copied to L1) from KCOPY_F, the copy SW_K's every word"""
    _rom()
    from dnfw.mnm import bench, exact, swave
    from dnfw.mnm import core as C
    b = bench.Bench(swave.Saw)
    p = b._prog()
    swave.kernel_once(p, b.L)
    sc = swave.Sc(b.L)
    k = swave.sw_k(b.L)
    kern = [b.mem.get(k + 4 * j) for j in range(swave.K_WORDS)]
    assert any(kern) and b.mem.get(k + 4 * swave.K_WORDS) == swave.K_MAGIC
    for F in range(0, 0x5801):
        p = b._prog()
        p.iconst(0, F)
        C.vws(p, "F", 0)
        swave._pitch(p, b.L)
        A = exact.increment(F)
        g = lambda n: b.mem.get(b.L.md.state + 4 * C.VW[n])
        assert (g("i1"), g("i2")) == ((A >> 24) & 0xFFFFFFFF, A & 0xFFFFFF), F
        assert g("i3") == 2 and g("i4") == (1 if F >= swave.KCOPY_F else 0), F
    assert [b.mem.get(sc.KL1 + 4 * j) for j in range(swave.K_WORDS)] == kern


@pytest.mark.parametrize("which", ["SAW", "PULS", "ENS"])
def test_a_render_through_the_voice_is_the_benchs(which):
    """PERC's whole voice (dnfw.perc.live, run mode): the note's F, pitch() (A, the kernel to L1 from KCOPY_F), two
    blocks a render (VW i3) -- every word the bench's, which runs each block as a render of its own with A =
    exact.increment(F) and the kernel in L2. Notes from the DN2's top down, a note change every block"""
    _rom()
    from dnfw.md import core as MDK
    from dnfw.mnm import bench, dpro, exact
    from dnfw.mnm import core as C
    from dnfw.mnm import machines as MM
    from dnfw.perc import live as PL
    from dnfw.perc import program as PP
    from dnfw.perc.dsl import flt
    M = _M(which)
    typ = next(t for t, k in PP.MNM_TYPES.items() if MM.NAMES[k] == M.NAME)
    rnd = random.Random(24)
    for knobs in (list(M.DEFAULTS), [127] * 8, [rnd.randrange(128) for _ in range(8)]):
        log = []
        half0, pitch0 = M.half, M.pitch

        def half(p, L):
            out = p.i[4]
            half0(p, L)
            kn = [int(flt(p.mem.get(p.i[3] + 4 * (MDK.W0 + C.P0 + j))) * 128) for j in range(8)]
            log.append(("h", [flt(p.mem.get(out + 4 * j)) for j in range(16)], kn))

        def pitch(p, L):
            pitch0(p, L)
            log.append(("p", p.mem.get(p.i[3] + 4 * C.VW["F"]), p.mem.get(p.i[3] + 4 * C.VW["i4"])))
        M.half, M.pitch = staticmethod(half), staticmethod(pitch)
        try:
            h = PL.Harness()
            h.words.update(dpro.bench_words(h.L.md.mnm))
            h.words[h.L.md.C["fill"]] = MDK.Z_N
            h.set_mnm(typ, knobs)
            for blk, note in enumerate((131, 127, 120, 108, 96, 60, 24, 131)):
                h.block(note=note, trig=blk == 0)
        finally:
            M.half, M.pitch = half0, pitch0
        b = bench.Bench(M)
        kinds = [e[0] for e in log]
        assert kinds == ["p", "h", "h"] * (len(log) // 3) and len(log) >= 18, kinds
        l1 = 0
        for j in range(0, len(log), 3):
            F, i4 = log[j][1], log[j][2]
            l1 += i4
            for jj in (1, 2):
                _, ours, kn = log[j + jj]
                assert ours == b.block(exact.increment(F), F, kn, trig=j == 0 and jj == 1), (knobs, j, F)
        assert l1 >= 2                                    # renders with the kernel in L1 among them


def _kernel_m() -> list[int]:
    """M_r, r = 0..31: the largest kernel word a step at sample s puts into the ring word s + r, over its 32 phases
    (b-words r < 16: K[0x21 - p + 32 r], K[0x22 - p + 32 r]; a-words r = 16 + n: K[0x1E1 + p - 32 n], K[0x1E0 + ...])"""
    from dnfw.mnm import rom
    _X, Y = rom.kernel_xy()
    K = [((v & 0xFFFFFF) ^ 0x800000) - 0x800000 for v in (Y.get(0x131 + i, 0) for i in range(515))]
    out = []
    for r in range(32):
        m = 0
        for ph in range(32):
            if r < 16:
                a, b = 0x21 - ph + 32 * r, 0x22 - ph + 32 * r
            else:
                a, b = 0x1E1 + ph - 32 * (r - 16), 0x1E0 + ph - 32 * (r - 16)
            m = max(m, abs(K[a]), abs(K[b]))
        out.append(m)
    return out


def test_no_add_with_carry_in_any_of_our_dsp_code():
    """0.648-t17: selas packs Rn = Rx + Ry + CI (and Rn = Rx - Ry + CI - 1) into a 16-bit compute (Type 2c) whose opcode
    7 the manual's Short Compute table (PRM Table 18-2) makes the integer multiply; selmap reads it back as the add, so
    the gate's decode step passes it, and the SHARC runner executes the multiply. None in any SHARC source of ours
    (SWAVE's carry is dnfw.perc.dsl.add_if_carry's IF AC Rd = Rd + 1)"""
    found = []
    for f in sorted((ROOT / "csrc" / "waverider" / "sharc").glob("*.asm")):
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"[+-]\s*CI\b", line.split("//", 1)[0], re.IGNORECASE):
                found.append(f"{f.name}:{n}: {line.strip()}")
    assert not found, found
    from dnfw.perc import dsl
    assert not hasattr(dsl.Prog, "add_carry")


def test_the_kernel_reaches_sw_k_at_power_on_once_and_bench_words_is_that():
    """0.648-t17: the stand-in build's one-time copy (dnfw.mnm.dpro.build, in the block the tables are whole) puts the
    step kernel in SW_K as integers with its magic word, beside the DPRO tables' copy, once; a second block copies
    nothing; bench_words (the warm runs' memory) is exactly what it leaves"""
    _rom()
    from dnfw.md import core as MDK
    from dnfw.mnm import dpro as MNP, swave
    from dnfw.perc import live as PL
    from dnfw.perc.dsl import Mem, Prog
    L = PL.layout()
    mL = L.md.mnm
    assert mL.DT_AT is not None, "the copy runs only with the DPRO tables in L2"
    tw = PL.table_words(L)
    k = swave.sw_k(mL)
    span = range(k, k + 4 * (swave.K_WORDS + 1), 4)
    assert not any(a in tw for a in span)
    mem = Mem(lambda a: tw.get(a, 0))
    mem.put(L.md.C["fill"], MDK.Z_N)
    p = Prog("run", mem=mem)
    MNP.build(p, mL)
    want = MNP.bench_words(mL)
    assert mem.get(mL.DG["c"]) == 1
    assert [mem.get(a) for a in span] == [want[a] for a in span]
    assert mem.get(k + 4 * swave.K_WORDS) == swave.K_MAGIC
    kv = (mL.VO["blit"] - mL.tables) // 4
    from dnfw.mnm import rom
    words = rom.table_words()
    assert [mem.get(k + 4 * j) for j in range(swave.K_WORDS)] == [words[kv + j] & 0xFFFFFFFF for j in range(swave.K_WORDS)]
    for a in range(mL.DT_AT, mL.DT_AT + 4 * mL.DT_WORDS, 4):
        assert mem.get(a) == want[a]
    first = p.steps
    before = {a: mem.get(a) for a in span}
    p2 = Prog("run", mem=mem)
    MNP.build(p2, mL)
    assert {a: mem.get(a) for a in span} == before
    assert p2.steps < first - 2 * swave.K_WORDS, (p2.steps, first)


def test_swave_tables_ride_the_chunk_at_their_own_place_and_nothing_before_them_moved():
    """0.648-t17: SWAVE's tables are the table chunk's last part, at SW_TABLES_DDR (after DYNAMIX's), FLOAT w BY -23
    of rom.swave_words; the Machinedrum's tables and the effects' (EFX_TABLES_OFF, T16's 0x13000) as T16 ships them,
    so no effect's code or table address changes; the layout reads SWAVE's there; the chunk fits its room"""
    _rom()
    import struct
    from dnfw.md import core as MDK
    from dnfw.mnm import core as MNC, rom
    from dnfw.mods import waverider as MW
    from dnfw.perc import live as PL
    from dnfw.sampler import machines as SM
    from dnfw.waverider import dsp
    load, blob, _ = MW._tables()
    assert load == SM.TABLE_LOAD
    magic, n = struct.unpack_from("<II", blob, 0)
    data = blob[8:]
    assert magic == SM.TABLE_MAGIC and n == len(data) <= SM.TABLE_ROOM - 512
    assert dsp.EFX_TABLES_OFF == 0x13000
    md = MDK.tables_bytes()
    efx = dsp.efx_tables_bytes()
    off = dsp.EFX_TABLES_OFF + dsp.SW_TABLES_DDR - dsp.MFX2_TABLES_DDR
    assert data[:len(md)] == md and not any(data[len(md):dsp.EFX_TABLES_OFF])
    assert data[dsp.EFX_TABLES_OFF:dsp.EFX_TABLES_OFF + len(efx)] == efx
    assert dsp.EFX_TABLES_OFF + len(efx) <= off and not any(data[dsp.EFX_TABLES_OFF + len(efx):off])
    sw = dsp.sw_tables_bytes()
    # 0.648-t18: then zeros and MNM DLY's EQ and SRR tables at EQS_TABLES_DDR, the chunk's last part now
    eq_off = dsp.EFX_TABLES_OFF + dsp.EQS_TABLES_DDR - dsp.MFX2_TABLES_DDR
    assert data[off:off + len(sw)] == sw and off + len(sw) <= eq_off and not any(data[off + len(sw):eq_off])
    assert data[eq_off:] == dsp.eqs_tables_bytes()
    want = [struct.unpack("<I", struct.pack("<f", w * 2.0 ** -23))[0] for w in rom.swave_words()]
    assert list(struct.unpack_from(f"<{len(want)}I", data, off)) == want
    mL = PL.layout().md.mnm
    u = dsp.SW_TABLES_DDR
    for name, nw in MNC.SW_TABLES:
        assert mL.SW[name] == u
        u += 4 * nw
    assert u == dsp.SW_TABLES_DDR + len(dsp.sw_tables_bytes())


def _tables(M, F: int, knobs, nosc: int, b=None):
    """after a block at F: each oscillator's (period X in samples, its largest level) from its table"""
    from dnfw.mnm import bench, exact, swave
    from dnfw.perc.dsl import s32
    b = b or bench.Bench(M)
    b.block(exact.increment(F), F, knobs, True)
    sc = swave.Sc(b.L)
    out = []
    for k in range(nosc):
        w = [s32(b.mem.get(sc.tab(k) + 4 * j)) for j in range(6)]
        out.append((w[0] + w[1] / 2.0 ** 24 + w[3] + w[4] / 2.0 ** 24, max(abs(w[2]), abs(w[5]))))
    return out


_GRIDS = {"SAW": (5, [[lv, w, x, 0, s, 0, 0, 64] for lv in (0, 127) for w in range(128) for x in (0, 127)
                      for s in (0, 127)]),
          "PULS": (3, [[lv, w, 0, 0, pw, 0, 0, 64] for lv in (0, 127) for w in range(128) for pw in (0, 64, 127)]),
          "ENSD": (4, [[n, n, n, wv, pw, 0, 0, 64] for n in range(128) for wv in (0, 64, 127) for pw in (0, 127)])}


@pytest.mark.parametrize("which", ["SAW", "PULS", "ENSD"])
def test_the_ring_words_bound(which):
    """The Monomachine limits each step's add to a ring word (to 24 bits); the port leaves the limiter out
    (swave._word), so no ring word may ever reach full scale. A ring word sums the steps of the 32 samples before it;
    an oscillator's steps a sample are at most 2 (floor(1 / X) + 1) (X its period, both edges' sum: two edges span a
    period), each at most M_r x its level. At the DN2's top pitch (the shortest periods) at every UNIW (SAW, PULS) or
    PCH (ENS), the levels at their largest and least: the bound under swave.STEP_BOUND (0.93) of full scale, with
    each step's two floors. Run mode's STRICT asserts (every period, phase and ring word) hold on every block"""
    _rom()
    from dnfw.mnm import swave
    sm = sum(_kernel_m())
    assert 1.70 < sm / 2.0 ** 23 < 1.74
    nosc, grid = _GRIDS[which]
    worst = 0.0
    for knobs in grid:
        tot = sum(2 * (int(1 / X) + 1) * lev for X, lev in _tables(_M(which), swave.F_MAX, knobs, nosc))
        worst = max(worst, (tot * sm / 2.0 ** 23 + 2 * 32 * 2 * nosc) / 2.0 ** 23)
    assert worst <= swave.STEP_BOUND, worst
    assert worst > 0.3                                    # the levels were read (SAW 0.64, PULS 0.56, ENS 0.62)


@pytest.mark.parametrize("which", ["PULS"])
def test_the_pulse_width_lfo_at_its_ends(which):
    """PULS's width LFO (PWAD) wraps its 24 bits; at each end and around its wrap, with PW at its ends, the periods
    hold (STRICT run mode: each period >= 0, both >= 1 sample) and the output stays bounded"""
    _rom()
    from dnfw.md import core as K
    from dnfw.mnm import bench, exact, swave
    M = swave.Puls
    for F in (0, swave.F_MAX):
        for pw in (0, 64, 127):
            for lfo in (0, 0x7FFF80, -0x800000, 0x7FFFFF, -1):
                b = bench.Bench(M)
                b.block(exact.increment(F), F, [127, 127, 64, 64, pw, 127, 0, 64], True)
                b.mem.put(b.L.md.state + 4 * (K.S0 + M.S_LFO), lfo & 0xFFFFFFFF)
                for _ in range(4):
                    out = b.block(exact.increment(F), F)
                    assert all(math.isfinite(v) and abs(v) <= 1.0 for v in out)


class _Watch:
    """run mode's memory, every word it reads or writes held to the areas a SWAVE voice may touch"""

    def __init__(self, mem, areas):
        self.mem, self.areas, self.bad = mem, areas, []
        self.w = mem.w

    def _ok(self, a):
        a &= 0xFFFFFFFF
        if not any(lo <= a < hi for lo, hi in self.areas) and len(self.bad) < 8:
            self.bad.append(hex(a))

    def get(self, a):
        self._ok(a)
        return self.mem.get(a)

    def put(self, a, v):
        self._ok(a)
        self.mem.put(a, v)


def _areas(b, M):
    """the slot's 1 KB, the PERC words, the render scratch's 4 KB, SW_K, each table the machine reads (by its own
    length), the slot's delay area's first 4 KB (ENS's line)"""
    from dnfw.md import core as K
    from dnfw.mnm import core as C
    from dnfw.mnm import swave
    L = b.L
    a = [(L.md.state, L.md.state + K.MD_STRIDE), (L.render, L.render + 0x1000),
         (swave.sw_k(L), swave.sw_k(L) + 4 * (swave.K_WORDS + 1))]
    a += [(v, v + 4) for v in L.md.C.values() if isinstance(v, int)]
    a += [(L.SW[n], L.SW[n] + 4 * k) for n, k in C.SW_TABLES]
    a += [(L.DT["pch"], L.DT["pch"] + 4 * 128), (L.DT["wid"], L.DT["wid"] + 4 * 256),
          (L.VO["blit"], L.VO["blit"] + 4 * swave.K_WORDS), (L.FM["sine"], L.FM["sine"] + 4 * 8193)]
    if M is swave.Ens:
        a.append((L.md.delay, L.md.delay + 4096))
    return a


def _corners(M):
    c = [[0] * 8, [127] * 8, list(M.DEFAULTS)]
    return c + [[127 if j == k else M.DEFAULTS[j] for j in range(8)] for k in range(8)]


@pytest.mark.parametrize("which", ["SAW", "PULS", "ENS"])
def test_bounded_finite_and_in_its_own_memory_at_every_corner(which):
    """at the lowest, middle and highest pitch, every knob's corner: the output finite and within full scale, sounding,
    and every word read or written inside the voice's own areas and its tables (no index from the state or a knob
    past its table)"""
    _rom()
    from dnfw.mnm import bench, exact, swave
    M = _M(which)
    peaks = []
    for F in (0, 0x2C00, swave.F_MAX):
        for kn in _corners(M):
            b = bench.Bench(M)
            b.mem = _Watch(b.mem, _areas(b, M))
            out = []
            for blk in range(10):
                out += b.block(exact.increment(F), F, kn if blk == 0 else None, blk in (0, 6))
            assert not b.mem.bad, (which, F, kn, b.mem.bad)
            assert all(math.isfinite(v) and abs(v) <= 1.0 for v in out), (which, F, kn)
            peaks.append(max(abs(v) for v in out))
    assert min(peaks) > 0.001


@pytest.mark.parametrize("which", ["SAW", "PULS", "ENS"])
@pytest.mark.parametrize("fill", [0xFFFFFFFF, 0x7FFFFFFF, 0x80000000, "random"])
def test_garbage_state_stays_bounded_and_in_its_own_memory(which, fill):
    """power-on memory: every state word garbage, no init (PERC always inits a voice before its first render: this is
    the margin beyond it), and the delay area garbage too (ENS: NaN, infinities). Run mode as the DSP runs (STRICT off;
    the event loop's own bound, EV_GUARD, still asserted): no word read or written outside the voice's areas, the
    output finite and within full scale"""
    _rom()
    from dnfw.md import core as K
    from dnfw.mnm import bench, exact, swave
    M = _M(which)
    g = random.Random(17)
    strict = swave.STRICT
    swave.STRICT = False
    try:
        for F in (0x2C00, swave.F_MAX):
            b = bench.Bench(M)
            b.first = False                                    # no init: the garbage stays
            for k in range(K.NS):
                b.mem.put(b.L.md.state + 4 * (K.S0 + k), g.getrandbits(32) if fill == "random" else fill)
            for k in range(1024):
                b.mem.put(b.L.md.delay + 4 * k, g.getrandbits(32) if fill == "random" else fill)
            b.mem = _Watch(b.mem, _areas(b, M))
            out = []
            for blk in range(12):
                out += b.block(exact.increment(F), F, list(M.DEFAULTS) if blk == 0 else None)
            assert not b.mem.bad, (which, fill, b.mem.bad)
            assert all(math.isfinite(v) and abs(v) <= 1.0 for v in out), (which, fill)
    finally:
        swave.STRICT = strict


def test_the_chorus_line_is_never_heard_before_it_is_written():
    """ENS's chorus line is 1,024 words of the slot's delay area (what another machine left there, or power-on
    garbage: no clear at ENS's init). Its gate stays shut 64 blocks (the taps' gains 0) while every word is written:
    with the area full of NaN, infinities or garbage, every output word is the same as with it all zeros, from the
    first block on, the chorus at its widest and fullest"""
    _rom()
    from dnfw.mnm import bench, exact, swave
    M = swave.Ens
    knobs = [60, 70, 80, 64, 30, 127, 127, 64]
    F = 0x3000
    runs = []
    for fill in (0, 0x7FC00000, 0x7F800000, 0xFF800000, "random"):
        g = random.Random(5)
        b = bench.Bench(M)
        for k in range(1024):
            b.mem.put(b.L.md.delay + 4 * k, g.getrandbits(32) if fill == "random" else fill)
        out = []
        for blk in range(80):
            out += b.block(exact.increment(F), F, knobs if blk == 0 else None, blk == 0)
        runs.append(out)
    assert all(r == runs[0] for r in runs[1:])
    assert max(abs(v) for v in runs[0][64 * 16:]) > 0.01


SUPERWAVE = ("Super", "Wave")


def _logo(text: str, name: str):
    m = re.search(rf"static const unsigned int {name}\[(\d+)\] = \{{([^}}]*)\}};", text)
    cols = tuple(int(w, 16) for w in re.findall(r"0x[0-9a-f]+", m.group(2)))
    e = re.search(rf"\{{(\d+), (\d+), (\d+), (\d+), {name}\}}", text)
    return int(m.group(1)), cols, tuple(int(e.group(k)) for k in range(1, 5))


def test_machine_sel_shows_the_superwave_logo_for_the_three():
    """the owner's image 2: "Super" over "Wave", a three-arch pulse wave on the right, in MACHINE SEL's picture area,
    centred where the ghost is; md_page.c gives it to types 24, 25, 26 only"""
    text = (ROOT / "csrc" / "waverider" / "msel_logos.h").read_text()
    n, cols, (x, row, w, h) = _logo(text, "MSEL_SWAVE")
    assert n == len(cols) == w == 37 and h == 17
    assert all(c >> h == 0 for c in cols) and all(cols[:20]) and cols[-1]
    assert 0 <= x and x + w <= 47 and 7 <= row and row + h <= 44
    assert abs((x + w / 2) - 24) <= 1 and abs((row + h / 2) - 26) <= 1
    # the wave (round 2, 2026-12-11: "a taper here, and more accurate spacing"): six legs every 3 columns, rows 1..15,
    # three arches (their tops on row 0) and two troughs (row 16) between them, all the same width; the last leg full
    # height; the first tapered, its foot the column before it on row 16 and nothing else there
    wave = cols[21:]
    assert len(wave) == 16
    legs = [c for c in range(16) if wave[c] & 0xfffe == 0xfffe]
    assert legs == [0, 3, 6, 9, 12, 15] and all(wave[c] & 0xfffe == 0 for c in range(16) if c not in legs)
    assert [c for c in range(16) if wave[c] & 1] == [1, 2, 7, 8, 13, 14]
    assert [c for c in range(16) if wave[c] >> 16 & 1] == [4, 5, 10, 11, 15]
    assert cols[20] == 1 << 16 and not wave[0] >> 16 & 1
    assert all(cols[c] >> 16 == 0 for c in range(17, 20))   # the foot stands apart from "Wave"
    page = (ROOT / "csrc" / "waverider" / "md_page.c").read_text()
    assert "case 24: case 25: case 26: return &msel_logos[MSEL_L_SWAVE];" in page
    assert page.count("MSEL_L_SWAVE") == 1


def test_the_pages_name_them():
    """their manual's names; ENS's chorus (CHRL, CHRW) shown, as it runs here (DENS's still "-": its chorus is not
    run); PULS's PWRS a switch (OFF, ON); ENS's PCH2..4 DENS's pitch names and needle"""
    from dnfw.mnm import machines as MM
    from dnfw.waverider import pages
    lab = dict(zip(MM.NAMES, pages.MNM_LABELS))
    pid = pages.PARAM_IDS
    assert [lab["SWAVE-SAW"][r] for r in pid] == ["UNIL", "UNIW", "UNIX", "-", "SUBX", "SUB1", "SUB2", "TUNE"]
    assert [lab["SWAVE-ENS"][r] for r in pid] == ["PCH2", "PCH3", "PCH4", "WAVE", "PW", "CHRL", "CHRW", "TUNE"]
    assert [lab["DPRO-DENS"][r] for r in pid][5:7] == ["-", "-"]
    assert pages.MNM_CHOICES["SWAVE-PULS"] == {"PWRS": ("OFF", "ON")}
    assert all(pages.MNM_CHOICES["SWAVE-ENS"][f"PCH{k}"] == "pch" for k in (2, 3, 4))
    assert pages.MNM_WIDGET[("SWAVE-PULS", "PWRS")] == 5
    assert all(pages.MNM_WIDGET[("SWAVE-ENS", f"PCH{k}")] == 4 for k in (2, 3, 4))
    k = MM.NAMES.index("SWAVE-ENS")
    assert pages.mnm_named(k)[pid[5]] == ("Chorus Level", "CHRL")
    for sh in ("UNIL", "UNIW", "UNIX", "SUBX", "SUB1", "SUB2", "CHRL", "CHRW"):
        assert 0 < len(pages.MNM_LONG[sh]) <= 12
    page = (ROOT / "csrc" / "waverider" / "md_page.c").read_text()
    assert '"SWAVE", "SWAVE", "SWAVE"}' in page and '"SWAV", "SWAV", "SWAV"}' in page
    assert '"SAW", "PULS", "ENS"}' in page


def _chain_run(lines: list[str], r2: int) -> tuple[int, int]:
    """execute an emitted type chain (constant loads, COMP, conditional and plain jumps to labels) with R2 = r2,
    to its IDLE (the out-of-line blocks are placed after it): (R0 there, the instructions executed before it)"""
    code, at = [], {}
    for ln in lines:
        s = ln.split("//", 1)[0].strip()
        m = re.match(r"^([\w.]+)\.:$", s)
        if m:
            at[m.group(1)] = len(code)
        elif s and not s.startswith(".GLOBAL"):
            tgt = ln.split("// -> ", 1)[1].strip().rstrip(".") if "JUMP" in s else None
            code.append((s, tgt))
    r = {0: 0, 2: r2, 12: 0}
    flags = 0
    pc = n = 0
    while True:
        assert pc < len(code) and n < 10_000
        s, tgt = code[pc]
        if s == "IDLE;":
            break
        n += 1
        pc += 1
        m = re.match(r"^R(\d+) = (-?(?:0x[0-9a-f]+|\d+));$", s)
        if m:
            r[int(m.group(1))] = int(m.group(2), 0)
            continue
        m = re.match(r"^COMP\(R(\d+), R(\d+)\);$", s)
        if m:
            a, b = r[int(m.group(1))], r[int(m.group(2))]
            flags = (a > b) - (a < b)
            continue
        m = re.match(r"^(?:IF (\w+) )?JUMP 0x0;$", s)
        assert m, s
        cond = m.group(1)
        if cond is None or {"EQ": flags == 0, "NE": flags != 0, "LT": flags < 0, "GT": flags > 0,
                            "LE": flags <= 0, "GE": flags >= 0}[cond]:
            pc = at[tgt]
    return r[0], n


def test_voice_type_chain_runs_t16s_instructions_for_t16s_types_and_the_new_ones_out_of_line():
    """voice()'s slot type -> Monomachine machine (index + 1) chain (perc/cold.py scan): for every type up to the
    FX machine's, the instructions T16's chain (T16's eight types, one comparison each) executes, but FM+DYN's 20
    one more (its GT test, not taken); every type, the same machine as a plain comparison of every type; the new
    types (GND's and SWAVE's) only in the block after the subroutines. Found with the SHARC runner: T17's first
    chain took the five new types in line, 15 instructions in every PERC voice's every block."""
    import inspect
    from dnfw.perc import cold as CO
    from dnfw.perc import program as PP
    from dnfw.perc.dsl import Prog
    lo, hi = CO.split(PP.MNM_TYPES)
    assert lo == (6, 7, 14, 15, 16, 18, 19, 20) and hi == (22, 23, 24, 25, 26)

    def emit(chain) -> list[str]:
        p = Prog("emit", prefix="t")
        chain(p)
        CO.emit(p)
        return p.lines

    def t16(p):                                  # T16's voice(): every T16 type compared in line
        for typ in lo:
            p.iconst(12, typ)
            p.if_(2, "EQ", 12, lambda typ=typ: p.iconst(0, PP.MNM_TYPES[typ] + 1), kind="i")
        p.e("IDLE;")
    new = emit(lambda p: (CO.scan(p, 2, PP.MNM_TYPES, lambda typ: p.iconst(0, PP.MNM_TYPES[typ] + 1)),
                          p.e("IDLE;")))
    old = emit(t16)
    assert any("IF GT JUMP" in ln and "cold" in ln for ln in new)
    for r2 in [*range(-2, 40), 0x7FFFFFFF, -0x80000000]:
        got, n_new = _chain_run(new, r2)
        want = PP.MNM_TYPES[r2] + 1 if r2 in PP.MNM_TYPES else 0
        assert got == want, (r2, got, want)
        if r2 <= max(lo):
            t16_r0, n_old = _chain_run(old, r2)
            assert t16_r0 == got
            assert n_new == n_old + (r2 == max(lo)), (r2, n_new, n_old)
    # and the program's voice() is this chain: no new type's comparison in line in the slot's block
    src = inspect.getsource(PP.voice)
    assert "CO.scan(p, 2, MNM_TYPES" in src and "for typ, k in MNM_TYPES.items()" not in src
    # run mode, as the model runs it: the same machine for every type
    for r2 in [*range(-2, 40), 0x7FFFFFFF]:
        p = Prog("run", prefix="t")
        p.setR(2, r2 & 0xFFFFFFFF)
        p.setR(0, 0)
        CO.scan(p, 2, PP.MNM_TYPES, lambda typ: p.setR(0, PP.MNM_TYPES[typ] + 1))
        assert p.r[0] == (PP.MNM_TYPES[r2] + 1 if r2 in PP.MNM_TYPES else 0), r2

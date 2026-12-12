"""0.648-t18: MNM DLY's EQ and SRR (dnfw.mfx2.mnmeqsrr; owner, 2026-12-11: "add EQF, EQG, and SRR for the delay
parameters"; option 2: MnM Delay back in the FX list, its knobs where they are, EQF on F, EQG on G, SRR on page 2).

The SHARC runner holds the assembled code (mfx2e.asm) to the DSL's run, bit for bit (its mfx2 step). The gate's T18
step (scripts/t18_eqsrr_ref.py) holds the DSL to the Monomachine's own EQ and SRR on 387 golden cases. Here:

- the tables: at 44.1 kHz every word the chip's (the owner's Monomachine OS, dnfw.mnm.rom; never stored); at 48 kHz
  the centre, the width and the SRR's rate in Hz kept; SRR 0 a step of one sample at both;
- EQG 63 (flat) at SRR 0 is the input two samples late, exactly (the Monomachine's own SRR latency);
- every corner of EQF, EQG and SRR (and SRR words no page gives) on inputs up to 1e30, at 48 kHz: every output
  finite and within +-8 x a voice's full scale (MNM DLY's headroom), the state too; a state that is not finite
  (NaN, infinities) starts its channel over at the next block; a phase out of range is put back in range;
- an SRR turned down past its phase holds what it read (no stale or out-of-buffer read);
- in the program: F, G and page 2's A are what the EQ and SRR read; without their tables (magic word) MNM DLY is
  the delay as it was, word for word; with them every other effect is as it was;
- the page, the start values, the layout (no overlap), the cost.
"""
from __future__ import annotations

import math
import pathlib
import random
import struct

import pytest

from dnfw.mfx import coldfire as CF
from dnfw.mfx import pages as PG
from dnfw.mfx2 import mnmeqsrr as E
from dnfw.mfx2 import program as P2
from dnfw.perc.dsl import Mem, Prog, bits, f32, flt

ROOT = pathlib.Path(__file__).resolve().parents[1]

SCR, TAB, STATE, TB, KN = 0x100000, 0x110000, 0x102000, 0x300000, 0x104000
R48 = E.MNM_RATE / 48000.0


def _rom():
    from dnfw.mnm import rom
    if not rom.available():
        pytest.skip("the owner's Monomachine OS is not here (dnfw.mnm.rom)")
    return rom


class Port:
    """mnmeqsrr in run mode on its own memory: one MnM block (16 stereo samples) a call"""

    def __init__(self, rate=48000.0, level=None):
        rom = _rom()
        self.mem = Mem()
        self.L = E.Layout(SCR, TAB, level=P2.LANE_LEVEL if level is None else level)
        self.tabs = E.tables(rom.words, rate)
        for i, v in enumerate(self.tabs):
            self.mem.put(TAB + 4 * i, bits(v))
        self.p = Prog("run", mem=self.mem)

    def state(self, k):
        return flt(self.mem.get(STATE + 4 * k))

    def poke(self, k, v):
        self.mem.put(STATE + 4 * k, v if isinstance(v, int) else bits(f32(v)))

    def block(self, eqf, eqg, srr, left, right):
        m, p = self.mem, self.p
        m.put(KN, bits(f32(eqf)))
        m.put(KN + 4, bits(f32(eqg)))
        p.r[9] = srr & 0xFFFFFFFF
        E.prepare(p, self.L, {"P5": KN, "P6": KN + 4}, 9)
        for n in range(16):
            m.put(TB + 4 * n, bits(f32(left[n])))
            m.put(TB + 4 * (32 + n), bits(f32(right[n])))
        p.i[0], p.i[2] = TB, STATE
        E.block(p, self.L)
        return [flt(m.get(TB + 4 * n)) for n in range(16)], [flt(m.get(TB + 4 * (32 + n))) for n in range(16)]


def _w24(v):
    v &= 0xFFFFFF
    return (v - (1 << 24) if v & 0x800000 else v) / 2.0 ** 23


def _s24(v):
    v &= 0xFFFFFF
    return v - (1 << 24) if v & 0x800000 else v


def test_tables_at_44k_are_the_chips_words():
    rom = _rom()
    t = E.tables(rom.words, E.MNM_RATE)
    assert len(t) == E.TABLE_WORDS == 3169 and t[E.MAGIC_OFF] == E.MAGIC and bits(E.MAGIC) == E.MAGIC_BITS
    c, f = rom.words(E.C_EQ[0], E.EQ_N), rom.words(E.C_EQ[1], E.EQ_N)
    for i in range(E.EQ_N):
        assert t[E.EQ_OFF + 2 * i:E.EQ_OFF + 2 * i + 2] == [_w24(c[i]), _w24(f[i])], i
    g1, g2, g3 = (rom.words(a, E.G_N) for a in E.C_G)
    for k in range(E.G_N):
        assert t[E.G_OFF + 4 * k:E.G_OFF + 4 * k + 4] == [_w24(g1[k]), f32(_s24(g2[k]) / E.U),
                                                          f32(_s24(g3[k]) / E.U), 0.0], k
    a, b = (rom.words(x, E.SR_N) for x in E.C_SR)
    for k in range(E.SR_N):
        assert t[E.SR_OFF + 2 * k:E.SR_OFF + 2 * k + 2] == [b[k] / 65536.0, a[k] / 2.0 ** 22], k
    # EQG 63 is flat (G2 U, G3 0); SRR 0 a step of one sample
    assert t[E.G_OFF + 4 * 63 + 1:E.G_OFF + 4 * 63 + 3] == [1.0, 0.0]
    assert t[E.SR_OFF:E.SR_OFF + 2] == [1.0, 1.0]
    # the tables' index range: EQF 127.99 is idx 1189 (the knob stops there), within the 1200 rows
    assert E.IDX_MAX < E.EQ_N


def test_tables_at_48k_keep_the_hz():
    rom = _rom()
    a, b = E.tables(rom.words, E.MNM_RATE), E.tables(rom.words, 48000.0)
    assert a[E.G_OFF:E.SR_OFF] == b[E.G_OFF:E.SR_OFF] and b[E.MAGIC_OFF] == E.MAGIC
    for i in range(E.EQ_N):
        c44, f44 = a[2 * i], a[2 * i + 1]
        c48, f48 = b[2 * i], b[2 * i + 1]
        assert c48 == f32(math.cos(math.acos(max(-1.0, min(1.0, c44))) * R48)) and f48 == f32(math.tan(math.atan(f44) * R48))
        # the centre in Hz: w0 x rate the same
        assert abs(math.acos(c48) * 48000.0 - math.acos(c44) * E.MNM_RATE) <= 1e-4 * E.MNM_RATE * max(math.acos(c44), 1e-3) + 0.5
    for k in range(E.SR_N):
        i44, s44 = a[E.SR_OFF + 2 * k:E.SR_OFF + 2 * k + 2]
        i48, s48 = b[E.SR_OFF + 2 * k:E.SR_OFF + 2 * k + 2]
        if i44 <= 1.0:
            assert (i48, s48) == (1.0, 1.0), k
        else:                                   # the held samples' rate in Hz the chip's: rate / inc
            assert i48 == f32(i44 / R48) and s48 == f32(s44 * R48), k
            assert abs(48000.0 / i48 - E.MNM_RATE / i44) <= 1e-4 * E.MNM_RATE / i44


@pytest.mark.parametrize("rate", [E.MNM_RATE, 48000.0])
def test_flat_eq_at_srr_0_is_the_input_two_samples_late(rate):
    port = Port(rate)
    rnd = random.Random(18)
    xl = [rnd.uniform(-1, 1) * P2.LANE_LEVEL for _ in range(16 * 24)]
    xr = [rnd.uniform(-1, 1) * P2.LANE_LEVEL for _ in range(16 * 24)]
    gl, gr = [], []
    for b in range(24):
        ol, orr = port.block(64.0, 63.0, 0, xl[16 * b:16 * b + 16], xr[16 * b:16 * b + 16])
        gl += ol
        gr += orr
    assert gl[:2] == [0.0, 0.0] and gr[:2] == [0.0, 0.0]
    assert gl[2:] == [f32(v) for v in xl[:-2]] and gr[2:] == [f32(v) for v in xr[:-2]]


EQFS = (0.0, 0.5, 1.0, 2.0, 16.0, 32.0, 64.0, 100.0, 126.0, 127.0, 127.99609375)
EQGS = (0.0, 1.0, 32.0, 62.0, 63.0, 64.0, 65.0, 100.0, 126.0, 127.0, 127.99609375)
SRRS = (0, 1, 2, 3, 16, 64, 100, 126, 127, 128, 255, 256, 0x7FFFFFFF, -1, -128)


def _inputs(kind, b, rnd):
    lv = P2.LANE_LEVEL
    if kind == "sine4":                           # INP 127 on a full-scale tone: x3.94
        return [4.0 * lv * math.sin(0.37 * (16 * b + n)) for n in range(16)]
    if kind == "square8":                         # the band's worst: a full-scale square at 8 x
        return [8.0 * lv * (1 if (16 * b + n) // 23 % 2 else -1) for n in range(16)]
    if kind == "noise":
        return [rnd.uniform(-8, 8) * lv for _ in range(16)]
    if kind == "huge":
        return [rnd.choice((1e30, -1e30, 3e38, -3e38, 1e-38, 0.0)) for _ in range(16)]
    return [0.0] * 16


def _check_bounded(port, outs):
    bound = 8.0 * P2.LANE_LEVEL * (1 + 2 ** -22)
    assert all(math.isfinite(v) and abs(v) <= bound for v in outs), max(abs(v) for v in outs)
    words = [port.state(k) for k in range(E.S["L"], E.S["ph"] + 1)]
    assert all(math.isfinite(w) for w in words)
    ph = port.state(E.S["ph"])
    assert 0.0 <= ph <= 32.0


def test_every_corner_bounded_and_finite():
    rnd = random.Random(1800)
    for kind in ("sine4", "square8", "noise", "huge"):
        port = Port()
        for b in range(len(EQFS) * 6):
            eqf, eqg, srr = EQFS[b % len(EQFS)], EQGS[(b * 7) % len(EQGS)], SRRS[(b * 5) % len(SRRS)]
            ol, orr = port.block(eqf, eqg, srr, _inputs(kind, b, rnd), _inputs(kind, b + 1, rnd))
            _check_bounded(port, ol + orr)
        # and each corner held for a while (a boost rings in)
        for eqf in (0.0, 2.0, 127.99609375):
            for eqg in (0.0, 127.99609375):
                for srr in (0, 127):
                    port = Port()
                    for b in range(12):
                        ol, orr = port.block(eqf, eqg, srr, _inputs(kind, b, rnd), _inputs(kind, b, rnd))
                        _check_bounded(port, ol + orr)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_state_not_finite_starts_its_channel_over(bad):
    rnd = random.Random(7)
    x = [[rnd.uniform(-1, 1) * P2.LANE_LEVEL for _ in range(16)] for _ in range(6)]
    ref = Port()
    want = [ref.block(64.0, 100.0, 0, x[b], x[b]) for b in range(6)]
    for word in range(E.CH_WORDS):
        port = Port()
        port.poke(E.S["L"] + word, bad)
        port.poke(E.S["R"] + word, bad)
        got = [port.block(64.0, 100.0, 0, x[b], x[b]) for b in range(6)]
        assert got == want, word                    # from a fresh state: the same as a fresh port's
        _check_bounded(port, got[-1][0] + got[-1][1])


@pytest.mark.parametrize("ph", [float("nan"), float("inf"), -5.0, -1e30, 33.0, 1e9, 0x7FFFFFFF, 0xFFFFFFFF])
def test_a_phase_out_of_range_is_put_back(ph):
    rnd = random.Random(9)
    for srr in (0, 1, 64, 127):
        port = Port()
        port.poke(E.S["ph"], ph)
        for b in range(4):
            x = [rnd.uniform(-1, 1) * P2.LANE_LEVEL for _ in range(16)]
            ol, orr = port.block(64.0, 63.0, srr, x, x)
            _check_bounded(port, ol + orr)
            assert all(abs(v) <= P2.LANE_LEVEL * (1 + 2 ** -20) for v in ol + orr)   # flat: within what came in


def test_srr_turned_down_holds_what_it_read():
    rnd = random.Random(5)
    for hi_, lo_ in ((127, 0), (127, 1), (100, 2), (64, 1), (127, 64)):
        port = Port()
        seen = [0.0]
        for b in range(10):
            x = [rnd.uniform(-1, 1) * P2.LANE_LEVEL for _ in range(16)]
            seen += x
            ol, orr = port.block(64.0, 63.0, hi_ if b < 5 else lo_, x, x)
            assert min(seen) <= min(ol) and max(ol) <= max(seen), (hi_, lo_, b)
            assert ol == orr


# -- the program: run_frame on one voice (test_mnmchain's frame) -----------------------------------------------------

def _frame(kind, cells, words, lanes, eqs=True, layout=None):
    from test.test_mnmchain import _frame_mem, _layout
    L = layout or _layout()
    mem = _frame_mem(L, 3, kind, cells, words, lanes)
    if eqs:
        for i, v in enumerate(E.tables(_rom().words, 48000.0)):
            mem.put(L.eqs.eq + 4 * i, bits(v))
    return L, mem


def _lanes_of(mem, v=3):
    return [mem.get(P2.LANES + 256 * v + 4 * k) for k in range(64)]


def _run(kind, cells, words, blocks=12, eqs=True, seed=3):
    from test.test_mnmchain import _layout
    L = _layout()
    rnd = random.Random(seed)
    first = ([rnd.uniform(-1, 1) * 0.3 for _ in range(32)], [rnd.uniform(-1, 1) * 0.3 for _ in range(32)])
    L, mem = _frame(kind, cells, words, first, eqs=eqs, layout=L)
    outs, states = [], []
    for b in range(blocks):
        if b:
            for k in range(64):
                mem.put(P2.LANES + 256 * 3 + 4 * k, bits(f32(rnd.uniform(-1, 1) * 0.3)))
        P2.run_frame(L, mem)
        outs.append(_lanes_of(mem))
        states.append([mem.get(L.state + P2.STATE_STRIDE * 3 + 4 * k) for k in range(64)])
    return L, mem, outs, states


CELLS = (40, 96, 100, 10, 110, 20, 127, 64)          # DTIM DSND DFB DBAS DWID EQF EQG INP


def test_the_program_reads_f_g_and_page_2s_a():
    for eqf, eqg, srr in ((20, 127, 0), (0, 0, 127), (127, 63, 64), (64, 64, 1)):
        cells = CELLS[:5] + (eqf, eqg, 64)
        L, mem, _o, _s = _run(P2.MDLY, cells, {P2.EQS_SRR_WORD: srr}, blocks=1)
        t = E.tables(_rom().words, 48000.0)
        C = L.eqs.C
        assert (flt(mem.get(C["inc"])), flt(mem.get(C["step"]))) == tuple(t[E.SR_OFF + 2 * srr:E.SR_OFF + 2 * srr + 2])
        assert (flt(mem.get(C["g2"])), flt(mem.get(C["g3"]))) == tuple(t[E.G_OFF + 4 * eqg + 1:E.G_OFF + 4 * eqg + 3])
        idx = min(int(eqf * 1199 / 128), E.IDX_MAX)
        cw, fw = t[2 * idx], t[2 * idx + 1]
        g1 = t[E.G_OFF + 4 * eqg]
        c1 = flt(mem.get(C["c1"]))
        assert abs(c1 - (g1 - fw) / (g1 + fw)) <= 1e-6
        assert abs(flt(mem.get(C["c0x2"])) + cw * (1 + c1)) <= 1e-6


def test_without_its_tables_mnm_dly_is_the_delay_as_it_was(monkeypatch):
    got = _run(P2.MDLY, CELLS, {P2.EQS_SRR_WORD: 0}, eqs=False)
    on = _run(P2.MDLY, CELLS, {P2.EQS_SRR_WORD: 0}, eqs=True)
    monkeypatch.setattr(P2, "_eqsrr", lambda p, L: None)
    want = _run(P2.MDLY, CELLS, {P2.EQS_SRR_WORD: 0}, eqs=False)
    assert got[2] == want[2] and got[3] == want[3]
    assert on[2] != want[2]                          # and with them it is not (EQG 127 at EQF 20)



@pytest.mark.parametrize("cells,srr", [(CELLS, 0), ((0, 32, 28, 0, 127, 64, 64, 64), 0), ((127, 127, 127, 127, 0, 0, 0, 127), 127),
                                       ((64, 96, 60, 10, 110, 127, 63, 64), 64)])
def test_the_delay_reads_every_register_as_track_left_it(monkeypatch, cells, srr):
    """0.648-t18 round 3: the EQ and SRR (a call into mfx2e.asm) leave MNM DLY's delay every register it reads as
    track() set them, I4 (the newest voice's record, where the delay reads DTIM) among them: the run as shipped
    equals the run with every register put back after the EQ and SRR (their buffer and state as they left them),
    lanes and state, bit for bit. (Round 2's build read DTIM through the EQ/SRR's last I4: caught by the gate's
    dtim-control-audio step, MNM DLY's DTIM targets thousands of samples off)"""
    shipped = _run(P2.MDLY, cells, {P2.EQS_SRR_WORD: srr}, blocks=8)
    real = P2._eqsrr

    def put_back(p, L):
        r, i = list(p.r), list(p.i)
        real(p, L)
        p.r[:], p.i[:] = r, i

    monkeypatch.setattr(P2, "_eqsrr", put_back)
    back = _run(P2.MDLY, cells, {P2.EQS_SRR_WORD: srr}, blocks=8)
    assert shipped[2] == back[2] and shipped[3] == back[3]
    assert shipped[2][-1] != _run(P2.MDLY, cells, {P2.EQS_SRR_WORD: srr}, blocks=8, eqs=False)[2][-1] or srr == 0


@pytest.mark.parametrize("kind", [k for k in CF.NEW_FILTERS if k != P2.MDLY])
def test_every_other_effect_is_as_it_was_with_the_tables_in(kind):
    a = _run(kind, (64, 90, 100, 100, 110, 64, 40, 90), {P2.EQS_SRR_WORD: 127}, blocks=6, eqs=False)
    b = _run(kind, (64, 90, 100, 100, 110, 64, 40, 90), {P2.EQS_SRR_WORD: 127}, blocks=6, eqs=True)
    assert a[2] == b[2] and a[3] == b[3]


def test_the_page_and_its_start():
    names = PG.SETS[P2.MDLY]
    assert names[PG.RESO] == ("EQ Frequency", "EQF") and names[PG.TYPE] == ("EQ Gain", "EQG")
    assert names[PG.EDEL] == ("Sample Rate Red", "SRR")
    assert [names[r][1] for r in (PG.ATK, PG.DEC, PG.SUS, PG.REL, PG.FREQ)] == ["DTIM", "DSND", "DFB", "DBAS", "DWID"]
    d = PG.defaults(P2.MDLY)
    assert (d[PG.RESO], d[PG.TYPE], d[PG.EDEL]) == (64, 64, 0)       # the Monomachine's: EQF 64, EQG 64, SRR 0
    assert (d[PG.ATK], d[PG.DEC], d[PG.SUS], d[PG.REL], d[PG.FREQ]) == (64, 32, 28, 0, 127)   # as before
    assert P2.MDLY in CF.LISTED and CF.LISTED.index(P2.MDLY) == CF.LISTED.index(P2.REVERB) + 1


def test_the_layout():
    from dnfw.waverider import dsp
    L = P2.dsp_layout()
    E_ = L.eqs
    assert min(E_.C.values()) > max(L.mc.C.values()) and E_.end <= L.state
    assert E_.eq == dsp.EQS_TABLES_DDR and E_.magic == dsp.EQS_TABLES_DDR + 4 * E.MAGIC_OFF
    ends = {"SW": dsp.SW_TABLES_DDR + len(dsp.sw_tables_bytes()),
            "DX": dsp.DX_TABLES_DDR + len(dsp._dx_tables()) if hasattr(dsp, "_dx_tables") else dsp.DX_TABLES_DDR}
    assert ends["SW"] <= dsp.EQS_TABLES_DDR
    assert len(dsp.eqs_tables_bytes()) == 4 * E.TABLE_WORDS
    assert struct.unpack_from("<f", dsp.eqs_tables_bytes(), 4 * E.MAGIC_OFF)[0] == E.MAGIC
    P2.regions(L) if hasattr(P2, "regions") else None
    # its code: a leaf in its own L2 span, entered and left as mfx2.asm expects
    asm = P2.eqs_program(L)
    assert "CALL" not in asm and asm.rstrip().splitlines()[-1].strip().startswith("JUMP (M14, I12)")
    code = dsp.objects()["mfx2e"]
    assert len(code) + 64 <= dsp.MFX2E_L2_SPAN


def test_mfx2_is_t16s_but_the_eqsrr_call(monkeypatch, tmp_path):
    """mfx2.asm without MNM DLY's call into mfx2e.asm and with its old estimate (15,000) is T16's file, byte for byte:
    the delay (DTIM) and every other effect's code are as they were"""
    import hashlib
    import json
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import sharc_resolve_jumps as RJ
    from dnfw.mfx2 import program as P
    from dnfw.waverider import dsp
    want = json.loads((ROOT / "test" / "data" / "t17" / "t16_pins.json").read_text())["sharc_files"]["mfx2.asm"]
    assert hashlib.sha256((ROOT / "csrc" / "waverider" / "sharc" / "mfx2.asm").read_bytes()).hexdigest() != want
    import gen_ping_asm
    import gen_smp_asm
    from gen_waverider_sharc import TOOLCHAIN
    from dnfw.sampler import program as sampler

    def historical(name, sw, src, asm_hash, obj_hash):
        resolved, be, offsets = RJ.resolve(src, sw, tmp_path)
        assert hashlib.sha256(resolved.encode()).hexdigest() == asm_hash
        obj = {"source": f"csrc/waverider/sharc/{name}.asm", "source_sha256": asm_hash,
               "toolchain": TOOLCHAIN, "section": "seg_pmco", "load_sw": hex(sw),
               "object_parcels_be": be.hex(), "instruction_offsets": offsets}
        assert hashlib.sha256((json.dumps(obj, indent=2) + "\n").encode()).hexdigest() == obj_hash

    pins = json.loads((ROOT / "test/data/t17/t16_pins.json").read_text())["sharc_files"]
    # Check the current emitters and their actual assembled objects before
    # any historical substitutions. These pins are independent of the DSL.
    historical("smp", dsp.SMP_SW, gen_smp_asm.build(),
               "68b3b2521727e51d5578569eb3e1c1a693de053fc858be1719c7625f0a469969",
               "4d5bab3b4092f012e8432dd1f9aa32914a5c3ccde01e5fb6831fbe8949278a01")
    historical("mfx2", dsp.MFX2_SW, P.program(P.dsp_layout()),
               "34042a5bf4e60c347393370ad2b7f94a14233167d4db7c1f0852ca237cf45064",
               "5635937de3b61a15eb615ffeea44a8b09bcb2e175fc8ebd88f866d01bcc6e2ae")
    # Only the final FX feed gain operation was added in T24. Removing this
    # call must produce the original T20 object, including every delay opcode.
    monkeypatch.setattr(P, "_finish_fx_feed", lambda p, L: None)
    historical("mfx2", dsp.MFX2_SW, P.program(P.dsp_layout()),
               "f54093379ee1ee1e99222027fa970d0bee277d8caa436f452e2a5be0e41eca6c",
               "24663985aa9cc0b92f2beefdd82af303992aa7581126fc469f0e4924818702aa")
    with monkeypatch.context() as undo:
        fixture = ROOT / "test/data/t25/reader_t24.py"
        old = vars(sampler).copy()
        exec(compile(fixture.read_text(), str(fixture), "exec"), old)
        undo.setattr(sampler, "render", old["render"])
        historical("smp", dsp.SMP_SW, gen_smp_asm.build(),
                   "48f997878b8658f5cb071e33c4428190ad3eb1795ba34f7bfd56599fa4e4501c",
                   "697bb985fd828cef23cc8edb5047d4491bc4682a96c7a687c9ade106c2d5b2ee")
    with monkeypatch.context() as undo:
        fixture = ROOT / "test/data/t20/reader_t19.py"
        old = vars(sampler).copy()
        exec(compile(fixture.read_text(), str(fixture), "exec"), old)
        undo.setattr(sampler, "render", old["render"])
        historical("smp", dsp.SMP_SW, gen_smp_asm.build(), pins["smp.asm"], pins["smp.json"])

    def t19_inj(p, L, i, ru):
        p.lsh(13, ru, P.BUF_SHIFT)
        p.iconst(12, L.bufs + P.INJ_OFF)
        p.iop(13, 12, "+", 13)
        p.seti(i, 13)

    def t19_quiet(p, L):
        p.ld(8, L.W["kind"])
        p.iconst(12, P.REVERB)
        p.if_(8, "NE", 12, lambda: P._scan(p, L, 2), kind="i")

    monkeypatch.setattr(P, "_inj", t19_inj)
    monkeypatch.setattr(P, "_gather_owned", lambda p, L, fn: p.loop(L.X["i"], 16, fn, fast=True))
    monkeypatch.setattr(P, "_quiet_exponent", t19_quiet)
    historical("ping", dsp.PING_SW, gen_ping_asm.build(),
               "fdb2085c2348a324ef7c16a13a36c4fc715ac68e14a48c1c162f8fe1b3381ca1",
               "3c9abf0ce80f9ebee535dd3203113365e1776b264001b69379b118c382db7432")
    historical("mfx2", dsp.MFX2_SW, P.program(P.dsp_layout()),
               "a75537ee9bc11f579f98c3547e778e91fc7096161b02617d0b17288e932537af",
               "4720bff6838498f42e239ec596bd2c4490cb29cc23c81f1d0be3dbf5c2c8f05f")

    # Undo only the T19 envelope/dispatch functions before applying the
    # original T18 EQ negative control. Both old hashes remain mandatory.
    old = vars(P).copy()
    fixture = ROOT / "test/data/t19/fx_t18.py"
    exec(compile(fixture.read_text(), str(fixture), "exec"), old)
    for helper in ("_effects_mask", "_effects_scan", "_fx_amp"):
        monkeypatch.setattr(P, helper, old[helper])
    ping = tmp_path / "ping.asm"
    ping.write_text(gen_ping_asm.build(), encoding="utf-8", newline="\n")
    RJ.main([str(ping), hex(dsp.PING_SW)])
    assert hashlib.sha256(ping.read_bytes()).hexdigest() == pins["ping.asm"]
    monkeypatch.setattr(P, "_eqsrr", lambda *a: None)
    monkeypatch.setitem(P.EST, P.MDLY, 15_000)
    out = tmp_path / "mfx2.asm"
    out.write_text(P.program(P.dsp_layout()), encoding="utf-8", newline="\n")
    RJ.main([str(out), hex(dsp.MFX2_SW)])
    assert hashlib.sha256(out.read_bytes()).hexdigest() == want

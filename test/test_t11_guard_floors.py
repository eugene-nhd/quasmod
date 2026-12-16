"""0.648-t11 (owner, 2026-12-07, option A2): the guard's per-machine Monomachine floors. Each Monomachine machine
is expected to cost at least its own floor (1.5 x its measured worst block, never over guard.FLOOR), not the one
FLOOR every machine had. Option C2 (sample voices at x 1.25) was measured and not taken: the sample voices'
expectation stays t10's."""
from types import SimpleNamespace

from dnfw.mnm import machines as MMx
from dnfw.perc import guard as G
from dnfw.perc import program as PP
from dnfw.perc.dsl import Mem, Prog

L = SimpleNamespace(md=SimpleNamespace(mnm=SimpleNamespace(scratch=PP.MNM_SCRATCH)))
WORD = PP.MNM_SCRATCH + PP.FLOOR_OFF


def _floor_of(typ: int) -> tuple[int, Prog]:
    mem = Mem()
    mem.put(WORD, 0xDEAD)
    p = Prog("run", mem=mem)
    for r in range(16):
        p.iconst(r, 1000 + r)
    p.iconst(2, typ)
    PP._machine_floor(p, L)
    return mem.get(WORD), p


def test_every_machine_has_a_measured_floor_and_vo6_covers_full_controls():
    assert set(G.FLOOR_MNM) == set(MMx.NAMES), "a Monomachine machine without a measured floor"
    for name, fl in G.FLOOR_MNM.items():
        if name == "VO-6":
            assert fl == G.VO6_FLOOR == 96_000 * 3 // 2
        else:
            assert 0 < fl <= G.FLOOR, (name, fl)
    floors = PP.mnm_floors()
    assert set(floors) == set(MMx.TYPES) == set(PP.MNM_TYPES)
    for ty, name in zip(MMx.TYPES, MMx.NAMES):
        assert floors[ty] == G.FLOOR_MNM[name]


def test_machine_floor_word_for_every_type_word():
    floors = PP.mnm_floors()
    for typ in list(range(64)) + [0x7FFF, 0x8000, 0xFFFF]:
        got, p = _floor_of(typ)
        assert got == floors.get(typ, G.FLOOR), typ
        # clobbers R10 and R12 only: R2 (the type) and every other register kept for _render_type
        for r in range(16):
            if r not in (10, 12):
                assert p.r[r] == (typ if r == 2 else 1000 + r), (typ, r)


def test_machine_drum_keeps_FLOOR():
    assert _floor_of(PP.MACHINE_TYPE)[0] == G.FLOOR


def test_floor_word_in_its_own_scratch_words():
    offs = (PP.MNM_KEYS_OFF, PP.MNM_COSTS_OFF, PP.ORDER_OFF, PP.RESTS_OFF, PP.STRIKES_OFF, PP.GATE_OFF)
    assert PP.FLOOR_OFF >= PP.GATE_OFF + 4 * 16
    assert all(PP.FLOOR_OFF > o for o in offs)
    from dnfw.waverider import dsp
    assert PP.FLOOR_OFF + 4 <= dsp.MNM_SCRATCH_BYTES


def test_sample_expectation_is_t10s():
    # C2 measured and not taken: a retrigger's block costs 30k..37.7k, so x 1.5 and FLOOR_SMP 30,000 stay
    assert G.SMP_MARGIN_SHIFT == 1                         # x 1.5
    assert G.FLOOR_SMP == 30_000


def test_perc_guard_reads_the_floor_word():
    import inspect
    src = inspect.getsource(PP)
    assert "floor_word=L.md.mnm.scratch + FLOOR_OFF" in src
    import re
    assert re.search(r"raw_type\(p, 2\)\n\s+_machine_floor\(p, L\)[^\n]*\n\s+_render_type\(p\)", src)
    from dnfw.sampler import program as SP
    assert "margin_shift=G.SMP_MARGIN_SHIFT" in inspect.getsource(SP)

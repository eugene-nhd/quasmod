"""stereo lane (2026-12-19, Eugene: take De-Pattern's guard work): owed notes, his v1.02 (F21), v1.03 (F24), v1.10 (F40)
and v1.11 (F51) on quasmod's sample machines. A note the guard leaves out on its strike block is owed to the next block
(perc.guard._owe, from guard.around's skip path); the front door builds TRIG_EFF = the frame's triggers | OWED
(perc.program.build_trig_eff), dropping a note whose track's machine changed. Run here in the model (dnfw.perc.dsl's
run mode), the same calls that emit the DSP's code; the DSP itself: the runner's owed step (sharc:owed)."""
from __future__ import annotations

import pytest

from dnfw.perc import guard as G
from dnfw.perc import machines as M
from dnfw.perc import program as PP
from dnfw.perc.dsl import Mem, Prog
from dnfw.sampler import machines as SM

T_WORD = 0x2E2BF0                     # a scratch word for the slot (inside the owed area's free words)
ONESHOT, REPITCH = SM.TYPE_OF["ONESHOT"], SM.TYPE_OF["REPITCH"]


def _half(mem: Mem, at: int, v: int) -> None:
    w = mem.get(at & ~3)
    mem.put(at & ~3, (w & 0xFFFF) | (v << 16) if at & 2 else (w & 0xFFFF0000) | v)


def _machine(mem: Mem, t: int, typ: int) -> None:
    _half(mem, M.FRAME + 148 + 2 * t, typ)


def _owe(mem: Mem, t: int) -> None:
    mem.put(T_WORD, t)
    p = Prog("run", mem=mem)
    G._owe(p, T_WORD, G.TRIG_EFF, lambda: PP.owed_key(p))


def _front(mem: Mem) -> None:
    PP.build_trig_eff(Prog("run", mem=mem))


def test_words_sit_after_the_stereo_slot_lists_in_the_effects_old_l1():
    from dnfw.sampler import stereo as ST
    from dnfw.waverider import dsp
    assert ST.SLOT_L1 + ST.SLOT_BYTES <= G.OWED_L1 < G.OWED_END <= dsp.MFX_STATE_DM
    assert G.OWED_AGES + 64 <= G.OWED_KEYS and G.OWED_KEYS + 64 <= G.OWED_END and G.OWED_I + 4 <= G.OWED_AGES
    assert G.OWED_L1 <= T_WORD < G.OWED_L1 + 0x100 and not G.OWED_AGES <= T_WORD < G.OWED_END
    chunks = [(a - dsp.LOAD_ALIAS, data) for _, a, data in dsp.spans()]
    lo, hi = G.OWED_L1, G.OWED_END
    held = [(a, d) for a, d in chunks if a <= lo and hi <= a + len(d)]
    assert len(held) == 1 and held[0][1][lo - held[0][0]:hi - held[0][0]] == bytes(hi - lo)   # zeros at load


def test_a_note_left_out_on_its_strike_block_is_owed_with_age_1_and_its_machine():
    mem = Mem()
    _machine(mem, 6, ONESHOT)
    mem.put(PP.TRIG_WORD, 1 << (16 + 6))
    _front(mem)
    assert mem.get(G.TRIG_EFF) == 1 << 22
    _owe(mem, 6)
    assert mem.get(G.OWED) == 1 << 22
    assert mem.get(G.OWED_AGES + 24) == 1
    assert mem.get(G.OWED_KEYS + 24) == ONESHOT


def test_a_voice_not_struck_this_block_owes_nothing():
    mem = Mem()
    _machine(mem, 6, ONESHOT)
    mem.put(PP.TRIG_WORD, 1 << (16 + 5))          # another track's note
    _front(mem)
    _owe(mem, 6)
    assert mem.get(G.OWED) == 0


def test_the_next_block_has_the_owed_note_in_trig_eff_and_owed_cleared():
    mem = Mem()
    _machine(mem, 6, ONESHOT)
    mem.put(PP.TRIG_WORD, 1 << 22)
    _front(mem)
    _owe(mem, 6)
    mem.put(PP.TRIG_WORD, 1 << (16 + 3))          # next block: the frame strikes track 3 only
    _front(mem)
    assert mem.get(G.TRIG_EFF) == (1 << 22) | (1 << 19)
    assert mem.get(G.OWED) == 0


@pytest.mark.parametrize("left_out", [G.OWED_LIFE, G.OWED_LIFE + 1])
def test_an_owed_note_lives_owed_life_blocks_then_is_dropped(left_out):
    mem = Mem()
    _machine(mem, 9, ONESHOT)
    mem.put(PP.TRIG_WORD, 1 << 25)
    for b in range(left_out):
        _front(mem)
        _owe(mem, 9)
        mem.put(PP.TRIG_WORD, 0)                  # the frame's trigger: the strike block only
    _front(mem)
    owed = mem.get(G.TRIG_EFF) & (1 << 25)
    assert bool(owed) == (left_out <= G.OWED_LIFE)


def test_a_new_frame_trigger_restarts_the_age():
    mem = Mem()
    _machine(mem, 2, ONESHOT)
    mem.put(PP.TRIG_WORD, 1 << 18)
    for _ in range(5):
        _front(mem)
        _owe(mem, 2)
        mem.put(PP.TRIG_WORD, 0)
    assert mem.get(G.OWED_AGES + 8) == 5
    mem.put(PP.TRIG_WORD, 1 << 18)                # a new note, struck by the frame, left out too
    _front(mem)
    _owe(mem, 2)
    assert mem.get(G.OWED_AGES + 8) == 1


@pytest.mark.parametrize("now, kept", [(ONESHOT, True), (REPITCH, False)])
def test_an_owed_note_is_kept_only_on_its_machine(now, kept):
    mem = Mem()
    for t in (2, 7):
        _machine(mem, t, ONESHOT)
    mem.put(PP.TRIG_WORD, (1 << 18) | (1 << 23))
    _front(mem)
    _owe(mem, 2)
    _owe(mem, 7)
    _machine(mem, 7, now)                         # track 7's machine on the next block; track 2 keeps its own
    mem.put(PP.TRIG_WORD, 0)
    _front(mem)
    want = (1 << 18) | ((1 << 23) if kept else 0)
    assert mem.get(G.TRIG_EFF) == want


def test_the_sample_machines_read_the_effective_trigger_word():
    """every sample-voice reader of a note's start (the voice, the stereo claim and slot code) reads TRIG_EFF; the
    recorder's R.STRT PLAY keeps the frame's own trigger word"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "src/dnfw/sampler/program.py").read_text()
    assert src.count("p.ld(0, G.TRIG_EFF)") == 5
    assert src.count("PP.TRIG_WORD)") == 2           # again()'s frame-trigger test, R.STRT PLAY's

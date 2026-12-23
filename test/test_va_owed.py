"""ep/va (2026-12-20, Eugene: the VA's dropped notes): a VA voice the guard leaves out on its note's block owes the note
(quasmod's owed notes, perc.guard._owe, as the sample voices) and its note-off (va.program.owe_off, OFFS), so the next
block it plays starts or ends the note. Run in the model (dnfw.perc.dsl's run mode), the same calls that emit the code."""
from __future__ import annotations


import pytest


from dnfw.perc import guard as G
from dnfw.perc import program as PP
from dnfw.perc.dsl import Prog
from dnfw.va import bench as B
from dnfw.va import machines as VM
from dnfw.va import program as P

T = 5


def _skip(d: B.Dsp, trig: bool, off: bool) -> None:
    """block with slot T left out: the frame's words as bench.block sets them, then the guard's skip path"""
    d.half(148 + 2 * T, VM.TYPE)
    d.frame[PP.TRIG_WORD] = 1 << (16 + T) if trig else 0
    d.frame[PP.TRIG_WORD + 4] = 1 << T if off else 0
    PP.build_trig_eff(Prog("run", mem=d.mem))
    d.mem.put(d.L.t, T)
    p = Prog("run", mem=d.mem)
    G._owe(p, d.L.t, G.TRIG_EFF, lambda: PP.owed_key(p))
    P.owe_off(p, d.L)


def _play(d: B.Dsp, note: float = 48.0) -> None:
    """the next block, no new trigger: the front door's TRIG_EFF (with what is owed), then the voice"""
    d.frame[PP.TRIG_WORD] = 0
    d.frame[PP.TRIG_WORD + 4] = 0
    PP.build_trig_eff(Prog("run", mem=d.mem))
    d.half(P.NOTE_OFFSET + 2 * T, int(round(note * 256)))
    for c, w in B.words().items():
        d.half(168 + 2 * VM.SLOTS[c][1] + 146 * T, w)
    for c, v in B.FL0.items():
        d.half(168 + 2 * B.FL_SLOTS[c] + 146 * T, v << 8)
    P.run_voice(d.L, d._read, T, d.mem)


def test_offs_word_sits_in_the_va_state_area_after_the_loop_index():
    from dnfw.waverider import dsp
    L = P.layout()
    assert L.offs == L.order_i + 4 and L.offs + 4 <= dsp.VA_STATE_L2 + dsp.VA_STATE_BYTES


def test_a_note_left_out_on_its_block_starts_on_the_next():
    d = B.Dsp()
    _skip(d, trig=True, off=False)
    assert d.mem.get(G.OWED) == 1 << (16 + T)
    assert d.mem.get(G.OWED_KEYS + 4 * T) == VM.TYPE
    _play(d)
    assert d.mem.get(G.OWED) == 0                  # taken
    _play(d)                                       # (t58: a note starts a block after its trig)
    assert d.state(T, "gate", raw=True) != 0       # the owed note was struck


def test_a_note_off_left_out_on_its_block_ends_the_note_on_the_next():
    d = B.Dsp()
    d.block(T, B.words(), 48.0, trig=True)
    d.block(T, B.words(), 48.0, trig=False)        # (t58: a note and its note-off start a block after their trig)
    assert d.state(T, "gate", raw=True) != 0
    _skip(d, trig=False, off=True)
    assert d.mem.get(d.L.offs) == 1 << T
    assert d.mem.get(G.OWED) == 0                  # no note owed: only its end
    _play(d)
    assert d.mem.get(d.L.offs) == 0                # taken
    _play(d)
    assert d.state(T, "gate", raw=True) == 0


def test_an_owed_note_off_is_dropped_by_a_new_note():
    d = B.Dsp()
    d.block(T, B.words(), 48.0, trig=True)
    _skip(d, trig=False, off=True)
    d.block(T, B.words(), 50.0, trig=True)         # a new note on the block it plays: the new note wins, the off is used up
    assert d.state(T, "gate", raw=True) != 0
    assert d.mem.get(d.L.offs) == 0
    d.block(T, B.words(), 50.0, trig=False)
    assert d.state(T, "gate", raw=True) != 0       # still held


def test_a_note_owed_past_its_life_is_dropped():
    d = B.Dsp()
    _skip(d, trig=True, off=False)
    for _ in range(G.OWED_LIFE):
        d.frame[PP.TRIG_WORD] = 0
        PP.build_trig_eff(Prog("run", mem=d.mem))
        p = Prog("run", mem=d.mem)
        G._owe(p, d.L.t, G.TRIG_EFF, lambda: PP.owed_key(p))
    assert d.mem.get(G.OWED) == 0


def test_an_owed_note_on_a_voice_stolen_while_it_waited_clears_its_rest():
    """SHARC runner, 2026-12-20: left out 8 blocks, the voice was stolen (rests = MNM_QUIET_BLOCKS); its owed note
    started on block 9 and rested again on block 10, as mnm_ages clears a rest on the frame's own triggers only"""
    d = B.Dsp()
    _skip(d, trig=True, off=False)
    for off in (PP.RESTS_OFF, PP.STRIKES_OFF):
        d.mem.put(PP.MNM_SCRATCH + off + 4 * T, PP.MNM_QUIET_BLOCKS if off == PP.RESTS_OFF else PP.STEAL_STRIKES)
    _play(d)                                       # the owed note's trig block
    _play(d)                                       # (t58: the note starts a block after its trig, and clears the rest)
    assert d.state(T, "gate", raw=True) != 0
    assert d.mem.get(PP.MNM_SCRATCH + PP.RESTS_OFF + 4 * T) == 0
    assert d.mem.get(PP.MNM_SCRATCH + PP.STRIKES_OFF + 4 * T) == 0
    _play(d)                                       # the next block, no note: it keeps playing (gate held)
    assert d.state(T, "gate", raw=True) != 0

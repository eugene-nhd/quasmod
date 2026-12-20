"""T17 round 2 (owner, 2026-12-10: "tries to reduce dropouts and like audio mutes ... optimized to be more accurate"):
the frame guard's settled-voice estimate (dnfw.perc.program.settle_check / settle_played).

A Monomachine voice that played (and rendered) its last three blocks (SETTLE_AFTER) with nothing it reads changed since
-- no note, the same knobs and effect knobs, type and note cell -- has its floor set to 1.5 x the cost of the block
before its last, if that is less than its machine's floor (never more than T17 expected of it); guard.around then
expects max(1.5 x the last block's cost, that). Any change, a note, a frame it did not play (left out, not ours, or a
Machinedrum machine's: its stamp is not the frame before), a block it rested in or was wiped in, holds it to its
machine's floor for that block and the next two, as in T17. A Machinedrum voice keeps T17's floor and leaves the words
alone (SETTLE_ME clear), and so does a slot not ACTIVE this block (resting, not noted): its check is skipped. The code
is run here in the DSL's run mode (the instructions the DSP runs);
scripts/emu_t17_settle.py holds the same estimate against every Monomachine machine's real costs in the SHARC runner.
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dnfw.perc import guard as G                     # noqa: E402
from dnfw.perc import live as PL                     # noqa: E402
from dnfw.perc import machines as M                  # noqa: E402
from dnfw.perc import program as PP                  # noqa: E402
from dnfw.perc.dsl import Mem, Prog                  # noqa: E402

L = PL.layout()
FLOOR_WORD = L.md.mnm.scratch + PP.FLOOR_OFF
FRAMES = L.md.mnm.scratch + PP.SETTLE_FRAMES_OFF
ME = L.md.mnm.scratch + PP.SETTLE_ME_OFF
F = 60_000


def knob_addrs(t):
    base = (M.FRAME + PP.SET_FROM + 146 * t) & ~3
    return [base + 4 * k for k in range(PP.SET_WORDS)]


def type_addr(t):
    return (M.FRAME + 148 + 2 * t) & ~3


def settle(t, w):
    return L.md.mnm.scratch + PP.SETTLE_OFF + PP.SETTLE_STRIDE * t + 4 * w


class Slot:
    """one slot's blocks through settle_check, the voice (its cost word set as guard.around would) and
    settle_played (only for a played block)"""

    def __init__(self, t, mem=None):
        self.t, self.mem = t, mem or Mem()
        self.knobs = [0x0400_0000 + 0x1111 * k for k in range(PP.SET_WORDS)]
        self.type, self.note = 0x0017_0016, 0x4270_0000
        self.sbase = L.state + 128 * t

    def block(self, cost, trig=False, played=True, rendered=True, on=True, floor=F, tick=True, md=False, active=True):
        m, t = self.mem, self.t
        act = m.get(G.ACTIVE)                        # the guard's ACTIVE, set once a frame: bit t sounding or noted
        m.put(G.ACTIVE, (act | 1 << t) if active else (act & ~(1 << t)))
        for a, v in zip(knob_addrs(t), self.knobs):
            m.put(a, v)
        m.put(type_addr(t), self.type)
        m.put(PP.NOTE_CELLS + 4 * t, self.note)
        m.put(PP.TRIG_WORD, (1 << (16 + t)) if trig else 0)
        if tick:
            m.put(FRAMES, m.get(FRAMES) + 1)         # the slot loop's start: one frame more (once a frame)
        p = Prog("run", mem=m)
        p.iconst(9, t)
        p.st(L.C["t"], 9)
        p.iconst(0, floor)
        p.st(FLOOR_WORD, 0)
        if md:                                       # the slot loop's Machinedrum branch
            p.iconst(0, 0)
            p.st(ME, 0)
        else:
            PP.settle_check(p, L)
        got = m.get(FLOOR_WORD)
        if played:                                   # guard.around: the voice, its cost stored, the hook
            m.put(G.COST_PERC + 4 * t, cost)
            m.put(L.C["mskip"], 0 if rendered else 1)
            m.put(L.C["sbase"], self.sbase)
            m.put(self.sbase + 4 * M.V["on"], 1 if on else 0)
            q = Prog("run", mem=m)
            q.iconst(9, t)
            q.st(L.C["t"], 9)
            q.iconst(8, cost)                        # guard.around: R8, what the voice cost
            PP.settle_played(q, L)
        else:                                        # left out: its cost word eased by a quarter
            c = m.get(G.COST_PERC + 4 * t)
            m.put(G.COST_PERC + 4 * t, c - (c >> 2))
        return got

    def not_ours(self):
        """a frame the slot is not ours (the slot loop's other path): only the frame count moves"""
        self.mem.put(FRAMES, self.mem.get(FRAMES) + 1)


def warm(s, costs=(35_500, 10_000, 3_700)):
    """three blocks after a change, each held to the floor: settled from the fourth"""
    for c in costs:
        assert s.block(c) == F


def test_fm_dyn_running_floor_requires_the_exact_live_assignment():
    from dnfw.md import core as K, voice as MDV
    from dnfw.mnm import machines as MM
    typ = MM.TYPES[MM.NAMES.index("FM+DYN")]
    machine = MDV.N + PP.MNM_TYPES[typ]
    cold = G.FLOOR_MNM["FM+DYN"]
    assert cold == 53_400 and G.FM_DYN_RUNNING == 30_000
    for t in (0, 1, 4, 5, 14, 15):
        for bad in (None, "on", "mach", "want", "chg", "type"):
            s = Slot(t)
            shift = 16 * (t & 1)
            s.type = ((typ + (bad == "type")) << shift) | (typ << (16 - shift))
            s.mem.put(s.sbase + 4*M.V["on"], int(bad != "on"))
            base = L.md.state + 1024*t
            for word, value in (("mach", machine), ("want", machine), ("chg", 0)):
                s.mem.put(base + 4*K.VW[word], value + (bad == word))
            assert s.block(17_500, floor=cold, trig=True) == (cold if bad else G.FM_DYN_RUNNING), (t, bad)


def test_vo6_full_controls_across_the_short_resampler_block():
    # T17 sweep shape. On a quiet frame the prior render must survive.
    s = Slot(4)
    for c in (36_000, 69_000, 83_000):
        assert s.block(c, floor=G.VO6_FLOOR) == 144_000
    assert s.block(3_700, floor=G.VO6_FLOOR) == 103_500
    assert s.block(96_000, floor=G.VO6_FLOOR) == 124_500
    s.knobs[0] ^= 1
    assert s.block(96_000, floor=G.VO6_FLOOR) == 144_000


def test_the_settle_words_sit_in_the_monomachine_scratch_after_the_floor_word():
    assert PP.FLOOR_OFF + 4 <= PP.SETTLE_OFF
    assert PP.SETTLE_OFF + 16 * PP.SETTLE_STRIDE <= PP.SETTLE_FRAMES_OFF < PP.SETTLE_ME_OFF
    assert PP.SETTLE_ME_OFF + 4 <= 0x4000                            # dsp.MNM_SCRATCH_BYTES
    assert {PP.SET_TYPE, PP.SET_NOTE, PP.SET_RUN, PP.SET_PREV, PP.SET_CAND, PP.SET_STAMP, PP.SET_LAST} == \
        set(range(PP.SET_WORDS, PP.SET_WORDS + 7))
    assert 4 * (PP.SET_LAST + 1) <= PP.SETTLE_STRIDE and PP.SETTLE_AFTER == 3
    # every knob and effect knob (and the record's type copy) inside the words compared, for an even and an odd slot
    offs = [M.frame_offset(slot) for _r, slot, _lo, _top in M.PARAMS + M.FX_PARAMS] + [M.frame_offset(M.TYPE_REC[1])]
    for t in (0, 1, 14, 15):
        lo = knob_addrs(t)[0]
        hi = knob_addrs(t)[-1] + 4
        assert all(lo <= M.FRAME + o + 146 * t and M.FRAME + o + 146 * t + 2 <= hi for o in offs)
        assert type_addr(t) <= M.FRAME + 148 + 2 * t < type_addr(t) + 4


def test_a_settled_voice_is_held_to_its_own_cost_below_its_floor_and_never_above_t17s_estimate():
    for t in (4, 5):                                 # an even and an odd slot (the frame's 146-byte stride)
        s = Slot(t)
        warm(s)                                      # blocks: 35,500, 10,000, then 3,700 (the read position's quiet one)
        assert s.block(9_000) == 15_000              # 1.5 x the block before the last (10,000)
        assert s.block(10_000) == 5_550              # 1.5 x 3,700; guard.around: max(1.5 x 9,000, it) = 13,500
        assert s.block(10_000) == 13_500
        assert s.block(80_000) == 15_000
        assert s.block(80_000) == 15_000             # 1.5 x 10,000 (guard.around: max(1.5 x 80,000, it))
        assert s.block(3_700) == F                   # 1.5 x 80,000 is above the machine's floor: the floor, as T17
        assert s.block(80_000) == F                  # the block after the quiet one: T17's max(1.5 x 3,700, floor)
        assert s.block(80_000) == 5_550              # 1.5 x 3,700 (guard.around: max(1.5 x 80,000, it), as T17)
        assert s.block(30_000) == F                  # 1.5 x 80,000: capped
        assert s.block(30_000) == F
        assert s.block(30_000) == 45_000             # 1.5 x 30,000: under the floor again
        assert s.block(30_000, floor=40_000) == 40_000   # a machine whose floor is lower: its floor (53,300 ...)


def test_any_change_or_note_holds_the_voice_to_its_floor_for_three_blocks():
    cases = [("knob word %d" % k, lambda s, k=k: s.knobs.__setitem__(k, s.knobs[k] ^ 0x0100)) for k in range(PP.SET_WORDS)]
    cases += [("type", lambda s: setattr(s, "type", s.type ^ 1)), ("note cell", lambda s: setattr(s, "note", s.note + 1))]
    for name, change in cases:
        for t in (4, 5):
            s = Slot(t)
            warm(s)
            assert s.block(9_000) == 15_000, name
            change(s)
            assert s.block(9_000) == F, name         # the block it changes in
            assert s.block(9_000) == F, name         # and the next two
            assert s.block(9_000) == F, name
            assert s.block(9_000) == 13_500, name    # settled again
    s = Slot(6)
    warm(s)
    assert s.block(9_000, trig=True) == F            # a note
    assert s.block(9_000) == F
    assert s.block(9_000) == F
    assert s.block(9_000) == 13_500


def test_a_block_not_played_rested_or_wiped_or_a_frame_not_ours_starts_the_count_again():
    for kw in (dict(played=False), dict(rendered=False), dict(on=False), "other", "md"):
        s = Slot(7)
        warm(s)
        assert s.block(9_000) == 15_000
        if kw == "other":
            s.not_ours()                             # a frame on a stock machine (its knobs and note as they were)
        elif kw == "md":
            assert s.block(9_000, md=True) == F      # a frame on a Machinedrum machine: T17's floor
        else:
            s.block(9_000, **kw)                     # left out / resting (mskip) / wiped by the output guard
        assert s.block(9_000) == F, kw
        assert s.block(9_000) == F, kw
        assert s.block(9_000) == F, kw
        assert s.block(9_000) == 13_500, kw


def test_a_machinedrum_voice_keeps_t17s_floor_and_leaves_the_words_alone():
    s = Slot(9)
    warm(s)
    words = {w: s.mem.get(settle(9, w)) for w in range(PP.SET_LAST + 1)}
    for c in (9_000, 3_700, 9_000, 9_000, 9_000):
        assert s.block(c, md=True) == F
        assert {w: s.mem.get(settle(9, w)) for w in range(PP.SET_LAST + 1)} == words


def test_two_slots_in_the_same_frames_keep_their_own_words():
    mem = Mem()
    a, b = Slot(4, mem), Slot(5, mem)
    assert a.block(35_500) == F and b.block(35_500, tick=False) == F
    assert a.block(10_000) == F and b.block(20_000, tick=False) == F
    assert a.block(3_700) == F and b.block(20_000, tick=False) == F
    before = {w: mem.get(settle(5, w)) for w in range(PP.SET_LAST + 1)}
    assert a.block(9_000) == 15_000                  # 1.5 x its own block before the last
    assert {w: mem.get(settle(5, w)) for w in range(PP.SET_LAST + 1)} == before
    assert b.block(20_000, tick=False) == 30_000     # 1.5 x its own
    assert a.block(9_000) == 5_550 and b.block(20_000, tick=False) == 30_000


def test_the_slot_loop_counts_frames_checks_monomachine_slots_before_the_guard_and_leaves_other_slots_as_t17():
    src = (ROOT / "src" / "dnfw" / "perc" / "program.py").read_text()
    loop = src[src.index("    p.ifz(3, \"NE\", mnm_wait)"):src.index("    p.place(nxt)")]
    assert "p.ifz(3, \"NE\", lambda: settle_check(p, L), not_mnm)" in loop     # R3: _render_type's Monomachine flag
    assert loop.index("settle_check(p, L)") < loop.index("G.around(")
    assert "settle=lambda: settle_played(p, L)" in loop
    other = loop[loop.index("p.place(other)"):]
    assert "SET_" not in other and "settle" not in other       # a slot not ours: T17's instructions
    head = src[src.index("    MNP.build(p, L.md.mnm)"):src.index("    top = p.label(\"slot\")")]
    assert re.search(r"p\.ld\(0, L\.md\.mnm\.scratch \+ SETTLE_FRAMES_OFF\).*\n\s+p\.iconst\(12, 1\)\n"
                     r"\s+p\.iop\(0, 12, \"\+\", 0\)\n\s+p\.st\(L\.md\.mnm\.scratch \+ SETTLE_FRAMES_OFF, 0\)", head)


def test_the_costs_are_the_guards_own_measure_never_an_eased_cost_word():
    s = Slot(8)
    warm(s)
    assert s.block(9_000) == 15_000
    s.mem.put(G.COST_PERC + 4 * 8, 1)                # the cost word anything but the voice's cost
    assert s.block(9_000) == 5_550                   # 1.5 x 3,700: settle_played's own record
    assert s.mem.get(settle(8, PP.SET_PREV)) == 9_000 and s.mem.get(settle(8, PP.SET_LAST)) == 9_000


def test_no_address_register_is_used_within_four_instructions_of_its_write():
    """PRM table 4-38: Ix = Rn (or a load into Ix), then an access through Ix within 4 instructions stalls 4 cycles
    (manual_evidence's DAG spots): the settle code has none"""
    for emit in (PP.settle_check, PP.settle_played):
        p = Prog("emit")
        emit(p, L)
        ins = [ln.split("//")[0].strip() for ln in p.lines]
        ins = [x for x in ins if x and not x.endswith(":") and not x.startswith(".")]
        for k, x in enumerate(ins):
            m = re.match(r"(I\d+)\s*=(?!=)", x)
            if not m:
                continue
            use = re.compile(rf"\([^)]*\b{m.group(1)}\b[^)]*\)")
            near = [y for y in ins[k + 1:k + 5] if use.search(y)]
            assert not near, (emit.__name__, x, near)


def test_a_slot_not_active_skips_the_check_its_floor_its_machines_and_its_words_alone():
    for t in (4, 5):
        s = Slot(t)
        warm(s)
        assert s.block(9_000) == 15_000
        words = {w: s.mem.get(settle(t, w)) for w in range(PP.SET_LAST + 1)}
        for c in (2_000, 2_000, 2_000):              # resting, not noted (guard.ACTIVE's bit clear)
            assert s.block(c, active=False, rendered=False) == F
            assert s.mem.get(ME) == 0
            assert {w: s.mem.get(settle(t, w)) for w in range(PP.SET_LAST + 1)} == words
        assert s.block(9_000, trig=True) == F        # the note that wakes it: a change (and its stamp is old)
        assert s.block(9_000) == F
        assert s.block(9_000) == F
        assert s.block(9_000) == 13_500
    s = Slot(6)                                      # an idle slot whose knobs changed meanwhile: woken by a note
    warm(s)
    assert s.block(9_000) == 15_000
    assert s.block(2_000, active=False, played=False) == F
    s.knobs[3] ^= 0x0100
    assert s.block(2_000, active=False, played=False) == F
    assert s.block(9_000, trig=True) == F
    assert s.block(9_000) == F and s.block(9_000) == F and s.block(9_000) == 13_500


def test_an_active_slot_checked_sets_settle_me_to_its_bit():
    for t in (0, 4, 15):
        s = Slot(t)
        s.block(9_000)
        assert s.mem.get(ME) == 1 << t

"""stereo lane (2026-12-19): a stereo note takes a slot only in its first block and only within the block's
budget (the guard's spare time, perc.guard.SPARE; stereo.BUDGET, CLAIM_NEED, CLAIM_COST); otherwise it plays its
mix (mono) to its end, as past the slot cap. Source model (dnfw.sampler.live.Harness), as test_v0647_fr02_stereo."""
import struct

from dnfw.perc import guard as G, machines as PM
from dnfw.sampler import live as SL, machines as SM, program as P, stereo as ST

SAMPLE = [(0.25, -0.125)] * 4096


def _tempo(h, bpm):
    at = PM.FRAME + P.TEMPO_OFFSET
    w = h.mem.get(at & ~3)
    h.mem.put(at & ~3, (w & 0xFFFF0000) | int(bpm * 120))


def _stereo(voice=0):
    h = SL.Harness(samples=[SAMPLE], rates=[1.0], fmts=[SM.FMT_I16S])
    h.stereo = True
    h.t = voice
    h.defaults()
    _tempo(h, 120)
    return h


def _mono_mix():
    """what a stereo note past the cap plays: the slotless voice (its mix)"""
    f = SL.Harness(ST.SLOTS, samples=[SAMPLE], rates=[1.0], fmts=[SM.FMT_I16S])
    f.defaults()
    _tempo(f, 120)
    return f


def _bits(xs):
    return [struct.pack("<f", x) for x in xs]


def test_spare_not_measured_claims_a_slot():
    h = _stereo()
    h.mem.put(G.SPARE, 0)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.ANY) == 1 and h.mem.get(ST.STSL) == 0


def test_enough_spare_claims_and_charges_the_budget():
    h = _stereo()
    h.mem.put(G.SPARE, ST.CLAIM_NEED)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.ANY) == 1
    assert h.mem.get(ST.BUDGET) == ST.CLAIM_NEED - ST.CLAIM_COST


def test_too_little_spare_plays_the_mix_and_takes_no_slot():
    h, f = _stereo(), _mono_mix()
    outs, wants = [], []
    for b in range(3):
        h.mem.put(G.SPARE, ST.CLAIM_NEED - 1)
        outs.append(h.block(SM.TYPE_OF["ONESHOT"], 60.0, b == 0))
        wants.append(f.block(SM.TYPE_OF["ONESHOT"], 60.0, b == 0))
    assert h.mem.get(ST.ANY) == 0 and h.mem.get(ST.STSL) == 0xFFFFFFFF
    assert [_bits(o) for o in outs] == [_bits(w) for w in wants]


def test_an_overrun_frame_takes_no_slot():
    h = _stereo()
    h.mem.put(G.SPARE, (-5000) & 0xFFFFFFFF)            # the last frame ran past this one's start
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.ANY) == 0


def test_spare_returning_mid_note_never_widens_it():
    """slotless at its first block (no spare); spare back on later blocks, no new trigger: still its mix"""
    h, f = _stereo(), _mono_mix()
    h.mem.put(G.SPARE, 1000)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    f.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    for _ in range(3):
        h.mem.put(G.SPARE, 0)                            # unlimited from here
        out = h.block(SM.TYPE_OF["ONESHOT"], 60.0, False)
        want = f.block(SM.TYPE_OF["ONESHOT"], 60.0, False)
        assert h.mem.get(ST.ANY) == 0
        assert _bits(out) == _bits(want)


# -- stereo lane (t956's readings on the unit: the budget asks the guard too) ------------------------------------------
# room = LIMIT - (START - MARK0) - NEW_EST - CLAIM_COST (t960: the block's other new notes no longer reserved for)

def _room(h, began, limit=400_000, others=0):
    h.mem.put(G.SPARE, 0)                                # the budget unlimited: only the room decides
    h.mem.put(G.LIMIT, limit)
    h.mem.put(G.MARK0, 1_000_000)
    h.mem.put(G.START, 1_000_000 + began)
    h.other_trigs = others


def _fits(others=0, limit=400_000):
    return limit - ST.NEW_EST - ST.CLAIM_COST


def test_room_for_the_r_pass_claims_marks_and_counts():
    h = _stereo(voice=3)
    _room(h, _fits())
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.ANY) == 1
    assert h.mem.get(ST.STMASK) == 1 << 3 and h.mem.get(ST.FBMASK) == 0
    assert (h.mem.get(ST.CLAIMS), h.mem.get(ST.REFUSED)) == (1, 0)


def test_one_cycle_short_of_room_plays_the_mix_bit_for_bit():
    h, f = _stereo(voice=3), _mono_mix()
    outs, wants = [], []
    for b in range(3):
        _room(h, _fits() + 1)
        outs.append(h.block(SM.TYPE_OF["ONESHOT"], 60.0, b == 0))
        wants.append(f.block(SM.TYPE_OF["ONESHOT"], 60.0, b == 0))
    assert h.mem.get(ST.ANY) == 0 and h.mem.get(ST.STMASK) == 0
    assert h.mem.get(ST.FBMASK) == 1 << 3 and (h.mem.get(ST.CLAIMS), h.mem.get(ST.REFUSED)) == (0, 1)
    assert [_bits(o) for o in outs] == [_bits(w) for w in wants]


def test_other_new_notes_of_the_block_are_counted_but_not_reserved_for():
    """t960 (t959 on the unit: every stereo note refused, short by up to 50k with 135k spare)"""
    others = 0b1011_0000_0000                           # three other voices start a note this block
    h = _stereo()
    _room(h, _fits(others), others=others)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.ANY) == 1
    assert h.mem.get(ST.NEWRES) == 3 * ST.NEW_EST       # its own off, the others' counted (readout)
    h = _stereo()
    _room(h, _fits(others) + 1, others=others)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.ANY) == 0 and h.mem.get(ST.REFUSED) == 1


def test_limit_not_measured_skips_the_room_check():
    h = _stereo()
    _room(h, 10 ** 6, limit=0)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.ANY) == 1


def test_a_freed_slot_clears_its_voices_stereo_bit():
    from dnfw.perc.dsl import Prog
    h = _stereo(voice=5)
    h.mem.put(G.SPARE, 0)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.STMASK) == 1 << 5
    h.mem.put(ST.STSL, 0)
    P._free(Prog("run", mem=h.mem))
    assert h.mem.get(ST.STMASK) == 0 and h.mem.get(ST.ANY) == 0


def test_the_room_the_check_found_is_kept_for_the_readout():
    """t959: ST.ROOM holds the last check's room, signed: what was left, or how short (below 0)"""
    for began, want in ((_fits() - 5000, 5000), (_fits() + 7000, -7000)):
        h = _stereo(voice=3)
        _room(h, began)
        h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
        assert h.mem.get(ST.ROOM) == want & 0xFFFFFFFF, began


def test_eight_notes_together_on_t958s_numbers_get_stereo():
    """t958 on the unit: LIMIT ~340k, every voice's note on one block; with a note reserved at its measured cost the
    first of eight claims if it begins within the first ~300k cycles of the frame (t960; FLOOR_SMP's 30k reserve for
    the other seven: within ~84k)"""
    others = 0xFF & ~(1 << 3)
    h = _stereo(voice=3)
    _room(h, 290_000, limit=340_000, others=others)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.CLAIMS) == 1


def test_no_stereo_within_half_a_second_of_a_cut():
    """t961 (Eugene: never cut a note for width): the guard's SKIPS moved this block, or fewer than CUT_QUIET blocks
    ago: the note plays mono (refused); CUT_QUIET quiet blocks later it claims"""
    h = _stereo(voice=3)
    _room(h, _fits())
    h.mem.put(G.SKIPS, 5)                                # a voice left out
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.CUT_AGE) == 0 and h.mem.get(ST.ANY) == 0 and h.mem.get(ST.REFUSED) == 1
    h = _stereo(voice=3)
    _room(h, _fits())
    h.mem.put(G.SKIPS, 5)
    h.mem.put(ST.SKIPS_SEEN, 5)
    h.mem.put(ST.CUT_AGE, ST.CUT_QUIET - 1)              # this block makes it CUT_QUIET
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.CUT_AGE) == ST.CUT_QUIET and h.mem.get(ST.CLAIMS) == 1


def test_each_refusal_counts_its_reason():
    """1.0-t963: REFWHY, a byte a reason (no slot, no room, the budget, the guard cutting), so the readout says which"""
    def why(h):
        w = h.mem.get(ST.REFWHY)
        return [w >> 8 * k & 0xFF for k in range(4)]
    h = _stereo(voice=3)                                  # no room: one cycle short
    _room(h, _fits() + 1)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert why(h) == [0, 1, 0, 0] and h.mem.get(ST.REFUSED) == 1
    h = _stereo()                                         # the budget: one cycle short of CLAIM_NEED
    h.mem.put(G.SPARE, ST.CLAIM_NEED - 1)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert why(h) == [0, 0, 1, 0]
    h = _stereo(voice=3)                                  # the guard cut a voice this block
    _room(h, _fits())
    h.mem.put(G.SKIPS, 5)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert why(h) == [0, 0, 0, 1]
    h = _stereo()                                         # every slot taken, by voices of other tracks
    h.mem.put(G.SPARE, 0)
    _tracks(h, {v: v for v in range(16)})
    for sl in range(ST.SLOTS):                            # each slot's L column set: in use
        h.mem.put(ST.laddr(sl, 0), 0x1234)
        h.mem.put(ST.VOICE + 4 * sl, 4 + sl)
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert why(h) == [1, 0, 0, 0] and h.mem.get(ST.CLAIMS) == 0
    h = _stereo(voice=3)                                  # a claim counts no reason
    _room(h, _fits())
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert why(h) == [0, 0, 0, 0] and h.mem.get(ST.CLAIMS) == 1


def test_the_reasons_word_is_in_the_readouts_window():
    from dnfw.sampler import machines as SM2
    assert ST.STATUS_WIN <= ST.REFWHY < ST.STATUS_WIN + 4 * SM2.GUARD_WIN_WORDS


def _tracks(h, of):
    """VOICE_TRACK: voice v on track of[v] (packed u16, two voices a word)"""
    for w in range(8):
        h.mem.put(ST.VOICE_TRACK + 4 * w, of.get(2 * w, 0) | of.get(2 * w + 1, 0) << 16)


def _full(h, voices):
    for sl, v in enumerate(voices):
        h.mem.put(ST.laddr(sl, 0), 0x1234)
        h.mem.put(ST.VOICE + 4 * sl, v)
    h.mem.put(ST.ANY, len(voices))


def test_a_retrigger_takes_its_tracks_older_slot_when_none_is_free():
    """1.0-t964 (t963 on the unit: 15 of 47 stereo notes mono for want of a slot): voice 3 on track 5; voice 9, in
    slot 6, plays track 5's older note. Every slot taken: voice 3 claims slot 6, voice 9 loses its stereo bit"""
    h = _stereo(voice=3)
    h.mem.put(G.SPARE, 0)
    of = {v: v for v in range(16)}
    of[3] = of[9] = 5
    _tracks(h, of)
    voices = [4, 5, 6, 7, 8, 10, 9, 11]
    _full(h, voices)
    h.mem.put(ST.STMASK, sum(1 << v for v in voices))
    h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert h.mem.get(ST.STSL) == 6 and h.mem.get(ST.VOICE + 4 * 6) == 3
    assert (h.mem.get(ST.CLAIMS), h.mem.get(ST.REFUSED), h.mem.get(ST.REFWHY)) == (1, 0, 0)
    assert h.mem.get(ST.STMASK) == sum(1 << v for v in voices if v != 9) | 1 << 3
    assert h.mem.get(ST.ANY) == ST.SLOTS
    assert [h.mem.get(ST.VOICE + 4 * sl) for sl in range(ST.SLOTS)] == [4, 5, 6, 7, 8, 10, 3, 11]


def test_no_handover_from_another_track_or_without_a_track():
    for t3, t_other in ((15, 14), (0xFFFF, 0xFFFF)):     # track 15: no slot's voice plays it
        h = _stereo(voice=3)
        h.mem.put(G.SPARE, 0)
        of = {v: v for v in range(16)}
        of[3], of[9] = t3, t_other
        _tracks(h, of)
        _full(h, [4, 5, 6, 7, 8, 10, 9, 11])
        h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
        assert h.mem.get(ST.CLAIMS) == 0 and h.mem.get(ST.REFWHY) == ST.WHY_SLOT, t3
        assert h.mem.get(ST.VOICE + 4 * 6) == 9

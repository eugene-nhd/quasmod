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

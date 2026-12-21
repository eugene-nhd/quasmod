"""stereo lane (2026-12-21, the guard for quasmod, step 2b): a stereo note the plan narrows (PLAN_DEMOTE) fades to its
mix over FADE_BLOCKS blocks, one straight ramp, then gives its slot back and plays the mix. Source model
(dnfw.sampler.live.Harness): the voice's own block (L), against the same note kept stereo and a mono sample of its
mix. (What the stock chain makes of it after the slot is freed is the emulator's, step 3sh; O-24.)"""
from dnfw.perc import guard as G
from dnfw.sampler import live as SL, machines as SM, stereo as ST

KICK = [max(-32767, min(32767, round(x * 32767))) / 32767 for x in SL.test_samples()[0]]
STEREO = [(a, -a / 2) for a in KICK]
MIX = [(a + (-a / 2)) / 2 for a in KICK]
D, NB = 4, 15
ONE = SM.TYPE_OF["ONESHOT"]


def _h(samples, fmt):
    h = SL.Harness(samples=[samples], rates=[0.5], fmts=[fmt])
    h.stereo = True
    h.t = 0
    h.defaults()
    h.mem.put(G.SPARE, 0)
    return h


def test_the_fade_is_one_straight_ramp_to_the_mix_then_the_mix():
    keep, fade, mix = _h(STEREO, SM.FMT_I16S), _h(STEREO, SM.FMT_I16S), _h(MIX, SM.FMT_I16)
    tol = 2.0 ** -12
    anys = []
    for b in range(NB):
        if b == D:
            fade.mem.put(G.PLAN_DEMOTE, 1)               # as the plan marks it, once
        k = keep.block(ONE, 60.0, b == 0)
        x = fade.block(ONE, 60.0, b == 0)
        m = mix.block(ONE, 60.0, b == 0)
        fade.mem.put(G.PLAN_DEMOTE, 0)
        anys.append(fade.mem.get(ST.ANY))
        if b < D:
            assert x == k, b                             # untouched before
        elif b < D + ST.FADE_BLOCKS:
            for i in range(ST.BLOCK):
                r = 1 - ((b - D) * ST.BLOCK + i + 1) / (ST.FADE_BLOCKS * ST.BLOCK)
                assert abs((x[i] - m[i]) - r * (k[i] - m[i])) <= tol, (b, i)
        elif b > D + ST.FADE_BLOCKS:
            assert max(abs(p - q) for p, q in zip(x, m)) <= tol, b
    assert anys[:D + ST.FADE_BLOCKS] == [1] * (D + ST.FADE_BLOCKS)
    assert set(anys[D + ST.FADE_BLOCKS:]) == {0}         # the slot given back
    assert fade.mem.get(G.DEMOTES) == 1
    assert (fade.mem.get(ST.FADEN), fade.mem.get(ST.FADEMASK), fade.mem.get(ST.STMASK)) == (0, 0, 0)

"""stereo lane DSP speed-ups (2026-12-19, ../../notes/STEREO.md): the reader's coefficients in L1, the frames'
cache, the block-wide decimator, the stereo mix without its zero weights. Every output word as before."""
import random

import pytest

from dnfw.perc import dsl
from dnfw.perc.dsl import Mem, Prog, bits
from dnfw.sampler import live as SL, machines as SM, program as P


def test_decim_block_is_32_calls_of_the_per_sample_decimator():
    rng = random.Random(7)
    L = SL.layout()
    for trial in range(6):
        coef = [bits(rng.uniform(-0.6, 0.6)) for _ in range(4)]
        state = [bits(rng.uniform(-0.3, 0.3)) for _ in range(12)]
        ticks = [bits(rng.uniform(-0.9, 0.9)) for _ in range(64)]
        ref = Prog("run")
        for k in range(4):
            ref.mem.put(L.T["decim"] + 4 * k, coef[k])
        for k in range(12):
            ref.mem.put(L.dec + 4 * k, state[k])
        ref.i[5] = L.dec
        outs = []
        for i in range(32):
            ref.mem.put(L.C["x"], ticks[2 * i])
            ref.mem.put(L.C["y"], ticks[2 * i + 1])
            P._decimate(ref, L, "x", "y", 0)
            outs.append(ref.r[0])
        new = Prog("run")
        for k in range(4):
            new.mem.put(L.T["decim"] + 4 * k, coef[k])
        for k in range(12):
            new.mem.put(L.dec + 4 * k, state[k])
        for k in range(64):
            new.mem.put(P.TB + 32 + 4 * k, ticks[k])
        new.mem.put(L.C["t"], 0)
        P.decim_block(new, L, P.TB, P.DB, False)
        assert [new.mem.get(P.DB + 4 * i) for i in range(32)] == outs
        assert [new.mem.get(L.dec + 4 * k) for k in range(12)] == [ref.mem.get(L.dec + 4 * k) for k in range(12)]
        assert new.steps < ref.steps


ST_SAMPLE = [(0.3 * ((k * 7 % 101) / 101 - 0.5), -0.25 * ((k * 3 % 53) / 53 - 0.5)) for k in range(3000)]


def _play(kind, note, play, monkeypatch, cache):
    if not cache:
        monkeypatch.setattr(P, "CACHE_MAX_FILL", 0)    # CN 0 every block: every tick reads DDR, as before
    if kind == "stereo":
        h = SL.Harness(samples=[ST_SAMPLE], rates=[1.0], fmts=[SM.FMT_I16S])
        h.stereo = True
    else:
        h = SL.Harness(samples=[[a for a, _ in ST_SAMPLE]], rates=[1.0], fmts=[SM.FMT_I16 if kind == "i16" else 0])
    h.defaults()
    h.set(SM.PLAY_REC, play)
    reads = []
    get = dsl.Mem.get

    def counting(self, a):
        if (a & 0xFFFFFFFF) >= 0x80000000:
            reads.append(a)
        return get(self, a)
    monkeypatch.setattr(dsl.Mem, "get", counting)
    out = [h.block(SM.TYPE_OF["ONESHOT"], note, b in (0, 7)) for b in range(12)]
    return out, len(reads)


@pytest.mark.parametrize("kind", ("i16", "f32", "stereo"))
@pytest.mark.parametrize("play", (127, 0, 64))
@pytest.mark.parametrize("note", (61.0, 75.0))
def test_the_frames_cache_changes_no_output_and_saves_ddr_reads(kind, play, note, monkeypatch):
    with monkeypatch.context() as m:
        slow, slow_reads = _play(kind, note, play, m, cache=False)
    with monkeypatch.context() as m:
        fast, fast_reads = _play(kind, note, play, m, cache=True)
    assert [[bits(x) for x in b] for b in fast] == [[bits(x) for x in b] for b in slow]
    assert any(any(b) for b in fast)
    assert fast_reads * 3 < slow_reads


def test_the_buffers_fit_the_l1_region_after_the_coefficients():
    from dnfw.waverider import dsp
    assert dsp.SMP_TABLES_DM + len(P.tables_bytes()) <= P.SMP_FAST_DM < P.SMP_FAST_END <= dsp.REGION[1]
    assert dsp.MFX_STATE_DM + 16 * dsp.MFX_STATE_STRIDE <= dsp.SMP_TABLES_DM      # after RING MOD's state
    assert SL.layout().T["poly"] == dsp.SMP_TABLES_DM

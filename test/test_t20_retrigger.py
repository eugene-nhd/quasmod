"""Check the T20 reader, temporary storage, one-voice gather and silent tails."""
import random
from pathlib import Path
import pytest

from dnfw.mfx2 import program as fx
from dnfw.perc import program as pp
from dnfw.perc.dsl import Mem, Prog, bits
from dnfw.sampler import live as sl, machines as sm, program as s
from dnfw.waverider import dsp


def test_l1_ranges():
    assert dsp.REGION[0] == fx.INJ_BASE == 0x2dd600
    assert [fx.injection_address(t) for t in range(16)] == list(range(fx.INJ_BASE, dsp.STATE_DM, 128))
    for n in (-1, 16):
        with pytest.raises(ValueError):
            fx.injection_address(n)
    assert s.RELATCH + 16 * s.RELATCH_WORDS * 4 == s.PHASE_ROWS == 0x2e0200
    assert s.PHASE_TICKS == s.PHASE_ROWS + 8 * 6 * 4
    assert s.PHASE_END == s.PHASE_TICKS + 64 * 4 <= dsp.PING_CODE_DM
    spans = dsp.spans()
    for lo, hi in [(fx.INJ_BASE, dsp.STATE_DM), (s.PHASE_ROWS, s.PHASE_END)]:
        start, end = map(dsp.dm_to_load, (lo, hi))
        found = [data[start-at:end-at] for _, at, data in spans if at <= start < end <= at+len(data)]
        assert found == [bytes(hi-lo)]


@pytest.mark.parametrize("step", [0.125, 0.25, 0.5, 1.0])
@pytest.mark.parametrize("pos", [2, 3])
@pytest.mark.parametrize("mode", [2, 3])
@pytest.mark.parametrize("delta", [-1, 0, 50])
def test_tap_words(step, pos, mode, delta):
    """Both halfword alignments, every coefficient row used, including exact
    window ends. One frame shorter must fall back without a partial update."""
    L = sl.layout()
    base = L.pool + sm.DATA_OFFSET
    hi = pos + int(64 * step) + 5 + delta
    rng = random.Random(470 + int(step * 8) + pos)
    data = {base+4*k:rng.getrandbits(32) for k in range((hi+1)//2)}
    data[base+4] = 0x7fff8000
    data.update({L.T["poly"]+4*k:bits(rng.uniform(-0.16, 0.16)) for k in range(256*6)})
    data.update({L.state + 4*k:rng.getrandbits(32) for k in s.V.values()})
    data.update({L.state + 4*s.V[k]:v for k,v in dict(pos=pos, frac=0, base=base,
                 mode=mode, fmt=sm.FMT_I16, lo=0, hi=hi, on=1, loop=1).items()})
    data.update({L.C["b"]:1, L.C["c"]:hi, L.C["rate"]:bits(step)})
    def read(a):
        assert a in data, hex(a)
        return data[a]
    p = Prog("run", mem=Mem(read))
    p.i[2], p.i[4], p.i[5] = L.state, sl.BUF, L.dec
    s._batch_i16(p,L)
    assert (p.i[2],p.i[4],p.i[5]) == (L.state,sl.BUF,L.dec)
    if delta < 0:
        assert p.r[8] == 0 and not p.mem.w
        return
    assert p.r[8] == 1
    ref = Prog("run", mem=Mem(lambda a:data.get(a,0)))
    ref.i[2] = L.state
    for k in range(64):
        s._tick(ref,L)
        assert p.mem.get(s.TB+32+4*k) == ref.r[7]   # (stereo lane speed-ups: TB, was PHASE_TICKS)
        s.advance(ref,L)
    for k in s.V.values():
        assert p.mem.get(L.state+4*k) == ref.mem.get(L.state+4*k)
    assert all(s.PHASE_ROWS <= a < s.PHASE_TICKS or s.TB + 32 <= a < s.TB + 32 + 256 or a == L.state+4*s.V["pos"]
               for a in p.mem.w)
    assert p.steps < ref.steps


@pytest.mark.parametrize("key,value", [("frac",bits(0.5)), ("mode",0), ("mode",1),
    ("fmt",0), ("fmt",sm.FMT_I16S), ("on",0), ("pos", 0), ("step",bits(0.125)+1),
    ("step",bits(2.0)), ("step",bits(0.49999)), ("step",0)])
def test_unsupported_input_never_attempts_a_batch(key,value):
    L = sl.layout()
    d = dict(pos=5, frac=0, mode=3, fmt=sm.FMT_I16, on=1, step=bits(0.5))
    d[key] = value
    data={L.C["rate"]:d.pop("step"), L.C["b"]:1, L.C["c"]:128}
    data.update({L.state+4*s.V[k]:v for k,v in d.items()})
    p = Prog("run", mem=Mem(data.__getitem__))
    p.i[2] = L.state
    s._batch_i16(p,L)
    assert not p.mem.w and p.r[8] == 0


@pytest.mark.parametrize("rate", [0.25, 0.5, 1.0, 2.0])
def test_linear_pcm_reader_through_retrigger(monkeypatch, rate):
    """Exercise the real render and the scalar fallback, including the second fade pass."""
    rng = random.Random(25)
    pcm = [rng.randint(-32768, 32767) / 32768 for _ in range(2048)]
    fast = sl.Harness(0, [pcm], [rate], [sm.FMT_I16])
    slow = sl.Harness(0, [pcm], [rate], [sm.FMT_I16])
    for voice in fast, slow:
        voice.defaults()
    hits = []
    original = s._batch_i16

    def observe(p, layout):
        original(p, layout)
        if p.r[8]:
            hits.append(tuple(p.mem.get(s.TB + 32 + 4*k) for k in range(64)))

    def state(voice):
        return tuple(voice.mem.get(base + k) for base, size in
                     ((voice.L.state, s.STATE_STRIDE), (voice.L.dec, s.DEC_STRIDE), (sl.BUF, 128))
                     for k in range(0, size, 4))

    for block in range(9):
        with monkeypatch.context() as m:
            m.setattr(s, "_batch_i16", observe)
            fast.block(sm.TYPE_OF["ONESHOT"], 60.0, block in (1, 5))
        with monkeypatch.context() as m:
            m.setattr(s, "_batch_i16", lambda p, L: p.iconst(8, 0))
            slow.block(sm.TYPE_OF["ONESHOT"], 60.0, block in (1, 5))
        assert state(fast) == state(slow), block
    assert len(hits) >= 2 and any(any(ticks) for ticks in hits)
    assert fast.steps < slow.steps


@pytest.mark.parametrize("kind", [0, 1])
def test_single_owner_as_full_scan(monkeypatch,kind):
    L = fx.dsp_layout()
    rng = random.Random(978)
    for v in range(16):
        for flags in (0,1):
            track = (v+7)%16
            adr = sl.BUF + 128*v
            data = {L.X["t"]:track, L.X["full"]:1, L.X["fxm"]:kind<<track,
                    L.A["OWN"]+4*track:1<<v, L.A["CAR"]+4*track:v,
                    pp.BUFFERS+4*v:adr, fx.VOICE_BLOCKS+4*v:adr,
                    fx.FLAG_A+(v&~3):flags << ((v&3)*8), fx.FLAG_S+(v&~3):0x01010101}
            data.update({adr+4*k:bits(rng.uniform(-1,1)) for k in range(32)})
            data.update({fx.LANES+256*v+4*k:bits(rng.uniform(-1,1)) for k in range(64)})
            new,old = [Prog("run",mem=Mem(data.get),fast=False) for _ in range(2)]
            fx._gather(new,L)
            with monkeypatch.context() as m:
                m.setattr(fx,"_gather_owned",lambda p,l,fn:p.loop(l.X["i"],16,fn,fast=True))
                fx._gather(old,L)
            assert new.mem.w == old.mem.w
            assert new.steps < old.steps


@pytest.mark.parametrize("w", [0,0x80000000,0x7f800000,0xff800000,0x7fc12345,1,0x007fffff,bits(16),bits(-15.9)])
def test_reusing_guard_exponent(w):
    L=fx.dsp_layout()
    for k in (0,31,32,63):
        p=Prog("run",mem=Mem({fx.LANES+4*k:w}.get),fast=False)
        fx._guard(p,L,True)
        expected=p.r[2]
        fx._scan(p,L,2)
        assert expected == p.r[2]


@pytest.mark.parametrize("request_jobs,cores,gb,want", [
    (None, 16, 30, 1), ("", 16, 30, 1), ("bad", 16, 30, 1),
    ("-1", 16, 30, 1), ("8", 1, 30, 1), ("8", 4, 30, 3),
    ("8", 16, 3, 1), ("8", 16, 10.49, 2), ("8", 16, 10.5, 3),
    ("4", 16, 30, 4), ("8", 16, 23, 8), ("99", 16, 30, 8)])
def test_sharc_worker_budget(monkeypatch, request_jobs, cores, gb, want):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import ship_gate as gate
    if request_jobs is None:
        monkeypatch.delenv("DNFW_SHARC_STEP_JOBS", raising=False)
    else:
        monkeypatch.setenv("DNFW_SHARC_STEP_JOBS", request_jobs)
    monkeypatch.setattr(gate.os, "sched_getaffinity", lambda pid: set(range(cores)), raising=False)
    monkeypatch.setattr(gate, "mem_available_gb", lambda: gb)
    assert gate.side_jobs() == want
    assert gate.SIDE_WIDE == {"dtim-github"}
    assert not gate.SIDE_STEPS.intersection(gate.SIDE_ALONE)


def test_overload_ceiling_cannot_hide_a_dry_retrigger(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import emu_fx_load as load
    rows = [dict(end=610000, effects=151000, mfx_skips=1, skips=0) for _ in range(48)]

    def checks():
        return load.check({"XM8F": {"ok": True, "artifact": {"blocks": 0}, **load.loads(rows)}})

    assert all(checks().values())
    assert load.loads(rows)["initial_mfx_skips"] == 1
    for i, n in enumerate((2, 2, 1, 0, 1, 0, 0), start=41):
        rows[i]["mfx_skips"] = rows[i-1]["mfx_skips"] + n
    result = load.loads(rows)
    assert result["first_dry_block"] == 41 and result["tracks_left_dry"] == 6
    assert result["overruns"] == 0 and not all(checks().values())
    for row in rows:
        row["mfx_skips"] = 1
    rows[-1]["skips"] = 1
    assert not all(checks().values())
    rows[-1]["skips"] = 0
    assert not all(load.check({"XM8F": {"ok": True, "artifact": {"blocks": 1}, **load.loads(rows)}}).values())

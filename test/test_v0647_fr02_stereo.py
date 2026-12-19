"""FR-02 source-model regressions. Authored for M4; no firmware/generators required.

The channel-identity case is ported from upstream 8f68a9244a944f11587f2d84881e3262acb0fd70.
These do not establish assembled-code or hardware safety; those remain gate/hardware work.
"""
from pathlib import Path
import struct
from dnfw.perc import machines as PM
from dnfw.perc.dsl import flt
from dnfw.sampler import machines as SM, live as SL, program as P, stereo as ST
from dnfw.waverider import dsp


def _tempo(h, bpm):
    at = PM.FRAME + P.TEMPO_OFFSET
    w = h.mem.get(at & ~3)
    h.mem.put(at & ~3, (w & 0xFFFF0000) | int(bpm * 120))


def test_FR_02_a_stereo_voice_renders_l_and_r_each_as_its_own_mono_sample():
    """stereo stage 2b (dnfw.sampler.program.stereo_voice): a format-2 sample on a voice with a
    stereo slot renders L into the voice's block and R into the slot's R block, each bit for bit
    what an int16 mono sample of that channel alone renders (every reader: ONESHOT fast and
    edge taps, REPITCH, STRETCH, WERP, GRID), block after block, with R's own decimator. The
    slot is taken on the note's first block (rendered again as L), freed when the voice plays
    a mono sample. The negative: the same stereo sample without the wrapper is the mix."""
    from dnfw.sampler import stereo as ST
    n = 6000
    pairs = [(((k * 37) % 4001 - 2000) * 7, -(((k * 11) % 3001) - 1500) * 9) for k in range(n)]
    st = [(l / 32768, r / 32768) for l, r in pairs]
    left = [l / 32768 for l, _ in pairs]
    right = [r / 32768 for _, r in pairs]

    def run(sample, fmt, mtype, note, play, stereo, blocks=24):
        h = SL.Harness(0, samples=[sample], rates=[1.0], fmts=[fmt],
                       slices=[[(0, 2000, 0), (2000, n, 2000)]])
        h.stereo = stereo
        h.defaults()
        h.set(SM.PLAY_REC, play)
        _tempo(h, 120)
        out, rb, slots = [], [], []
        for b in range(blocks):
            out += h.block(mtype, note, b == 0)
            rb += [struct.unpack("<f", struct.pack("<I", h.mem.get(ST.RBLK + 4 * k)))[0] for k in range(32)]
            slots.append(h.mem.get(ST.laddr(0, 0)))
        return out, rb, slots, h
    bits = lambda xs: [struct.pack("<f", x) for x in xs]          # noqa: E731
    for name, note, play in (("ONESHOT", 67.0, 127), ("ONESHOT", 55.0, 40), ("REPITCH", 60.0, 127),
                             ("STRETCH", 60.0, 127), ("WERP", 60.0, 127), ("GRID", 60.0, 127), ("SLICE", 60.0, 127)):
        mt = SM.TYPE_OF[name]
        lo, ro, slots, _h = run(st, SM.FMT_I16S, mt, note, play, True)
        lm, *_ = run(left, SM.FMT_I16, mt, note, play, False)
        rm, *_ = run(right, SM.FMT_I16, mt, note, play, False)
        assert max(abs(x) for x in lm) > 0.01 and max(abs(x) for x in rm) > 0.01, name
        assert bits(lo) == bits(lm), (name, "L")
        assert bits(ro) == bits(rm), (name, "R")
        # the slot held until the voice's sample ends, then free for good (v0.76-t2: an ended note
        # kept it); every block after the slot is freed silent on both sides
        held = [bool(x) for x in slots]
        k = held.index(False) if False in held else len(held)
        assert k > 0 and not any(held[k:]), (name, held)
        assert all(x == 0.0 for x in lo[32 * (k + 1):] + ro[32 * (k + 1):]), (name, "after the slot")
    # a mono sample on the wrapper: one run, as voice() alone, no slot
    mo, _, mslots, _ = run(left, SM.FMT_I16, SM.TYPE_OF["ONESHOT"], 60.0, 127, True)
    mv, *_ = run(left, SM.FMT_I16, SM.TYPE_OF["ONESHOT"], 60.0, 127, False)
    assert bits(mo) == bits(mv) and not any(mslots)
    # the negative: without the wrapper a stereo sample is the mix, not L
    mix, *_ = run(st, SM.FMT_I16S, SM.TYPE_OF["ONESHOT"], 60.0, 127, False)
    lone, *_ = run(left, SM.FMT_I16, SM.TYPE_OF["ONESHOT"], 60.0, 127, False)
    assert bits(mix) != bits(lone)


def test_FR_02_memory_ranges_preserve_fx_routing_and_sample_bank_a():
    # Source constants only: this must run before generation. The payload-level and
    # section-size checks remain mandatory once a candidate is built on the M4.
    regions = [("MnM FX", dsp.MFX2_L2_LOAD, dsp.MFX2_L2_LOAD + dsp.MFX2_L2_SPAN),
               ("route zero", dsp.MFX2Z_L2_LOAD, dsp.MFX2Z_L2_LOAD + dsp.MFX2Z_L2_SPAN),
               ("stereo code", ST.CODE_L2, ST.DATA_L2),
               ("stereo data", ST.DATA_L2, ST.DATA_L2 + ST.DATA_BYTES),
               ("sample code", dsp.SMP_L2_LOAD, dsp.SMP_L2_LOAD + dsp.SMP_L2_SPAN),
               ("PERC", dsp.PERC_L2_LOAD, dsp.PERC_L2_LOAD + dsp.PERC_L2_SPAN)]
    for index, (name, lo, hi) in enumerate(regions):
        assert dsp.L2_IMAGE_END + 0x10000 <= lo < hi <= dsp.L2_NOCACHE - 0x10000, name
        for other, other_lo, other_hi in regions[index + 1:]:
            assert hi <= other_lo or other_hi <= lo, (name, other)
    assert dsp.SMP_POOL_DDR == 0x84000000, "FR-02 must not move protected sample bank A"
    # Every emitted instruction fits in at most three 16-bit parcels on SHARC+.
    # Retain the same 64-byte reserve enforced on assembled bytes by dsp.py.
    emitted = sum(line.startswith("      ") for line in ST.program().splitlines())
    assert 6 * emitted + 64 <= ST.DATA_L2 - ST.CODE_L2
    layout = SL.layout()
    assert layout.C["pvw"] > SM.REC_MON
    assert layout.C["segnext"] > SM.REC_MON
    assert len(set(layout.C.values())) == len(layout.C)
    assert max(layout.C.values()) + 4 <= P.RELATCH
    for word in ("pvsm", "pvsk", "pvsl"):
        assert SM.REC_MON < layout.C[word] < P.RELATCH
    assert ST.RST + ST.SLOTS * ST.SLOT_STRIDE <= ST.RARGS and ST.RARGS + 16 <= ST.DATA_L2 + ST.DATA_BYTES


def test_FR_02_render_never_writes_sample_pool_or_fx_routing_record():
    sample = [(0.25 if k % 11 else -0.25, -0.125 if k % 7 else 0.125) for k in range(2048)]
    h = SL.Harness(samples=[sample], rates=[1.0], fmts=[SM.FMT_I16S])
    h.stereo = True
    h.defaults()
    _tempo(h, 120)
    route = dsp.MFX2_ROUTES_DDR
    for k in range(16):
        h.mem.put(route + 4*k, 0x5A000000 + k)
    h.mem.put(SM.REC_MON, 0x3F000000)
    protected = {a: h.mem.get(a) for a in h.words if h.L.pool <= a < h.L.pool + SM.POOL_BYTES}
    protected.update({route + 4*k: 0x5A000000 + k for k in range(16)})
    for b in range(8):
        h.block(SM.TYPE_OF["ONESHOT"], 60.0, b == 0)
    assert h.mem.get(SM.REC_MON) == 0x3F000000, "FR-02 scratch must not overwrite MON"
    assert all(h.mem.get(a) == value for a, value in protected.items()), "FR-02 modified bank A / routing"
    assert not any(h.L.pool <= a < h.L.pool + SM.POOL_BYTES and a not in protected for a in h.mem.w),         "FR-02 renderer made a new write in the pool"


def test_FR_02_four_slot_cap_falls_back_without_claiming_or_overwriting_a_fifth_slot():
    sample = [(0.25, -0.125)] * 2048
    h = SL.Harness(samples=[sample], rates=[1.0], fmts=[SM.FMT_I16S])
    h.stereo = True
    for voice in range(ST.SLOTS + 1):
        h.t = voice
        h.defaults()
        _tempo(h, 120)
        output = h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
        assert h.mem.get(ST.ANY) == min(voice + 1, ST.SLOTS)
    fallback = SL.Harness(ST.SLOTS, samples=[sample], rates=[1.0], fmts=[SM.FMT_I16S])
    fallback.defaults()
    _tempo(fallback, 120)
    wanted = fallback.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
    assert [struct.pack("<f", x) for x in output] == [struct.pack("<f", x) for x in wanted]
    assert h.mem.get(ST.STSL) == 0xFFFFFFFF
    assert [h.mem.get(ST.VOICE + 4*k) for k in range(ST.SLOTS)] == list(range(ST.SLOTS))


def _half(mem, at, value):
    old = mem.get(at & ~3)
    shift = 16 if at & 2 else 0
    mem.put(at & ~3, (old & ~(0xFFFF << shift)) | value << shift)


def test_FR_02_ring_and_injected_carriers_allocate_stereo_without_mutating_pending_routes():
    from dnfw.mfx import program as FX
    from dnfw.mfx2 import program as FX2
    sample = [(0.3, -0.125)] * 2048
    for reason in ("ring", "injection"):
        h = SL.Harness(9, samples=[sample], rates=[1.0], fmts=[SM.FMT_I16S])
        h.stereo = True
        h.defaults()
        fx = FX2.dsp_layout()
        if reason == "ring":
            _half(h.mem, PM.FRAME + FX.FILTER_WORD + 2*h.t, FX.RINGMOD)
        else:
            _half(h.mem, FX2.ROUTE16 + 2*h.t, 7)
            h.mem.put(fx.X["injm"], 1 << 7)
            h.mem.put(fx.X["injv7"], h.t)
        before = [h.mem.get(fx.X[k]) for k in ("injm", "injv7")]
        got = h.block(SM.TYPE_OF["ONESHOT"], 60, True)
        right = [flt(h.mem.get(ST.RBLK+4*k)) for k in range(32)]
        assert max(got) > 0.1 and min(right) < -0.05, reason
        assert h.mem.get(ST.ANY) == 1 and h.mem.get(ST.VOICE) == 9
        assert [h.mem.get(fx.X[k]) for k in ("injm", "injv7")] == before


def test_FR_02_ring_matches_two_mono_voices_without_advancing_carrier_twice():
    from dnfw.mfx import rig as rig, program as fx
    from dnfw.perc.dsl import bits
    import math
    stereo, left, right = [rig.Rig() for _ in range(3)]
    slot, v = 2, 15
    stereo.mem.put(ST.ANY, 1)
    stereo.mem.put(ST.VOICE+4*slot, v)
    stereo.mem.put(ST.laddr(slot, 0), ST.voice_laddr(v)[0])
    protected = [0x3e789012+k for k in range(32)]
    for k,w in enumerate(protected): stereo.mem.put(ST.RBLK+4*k, w)
    for block in range(12):
        rec = {fx.R_A: 0.5, fx.R_B: 0.6, fx.R_C: 0.15, fx.R_D: (0.0,0.45,1.0)[block%3],
               fx.R_E: 0.7, fx.R_F: 0.42, fx.R_G: 0.125, fx.R_H: 0.5, fx.R_TRIG: 1}
        for r in (stereo,left,right):
            r.set_kind(v, fx.RINGMOD if block != 6 else 0)
            r.set_rec(v,rec)
        a = [0.3*math.sin(0.13*(32*block+k)) for k in range(32)]
        b = [-0.2*math.cos(0.37*(32*block+k)) for k in range(32)] if block<5 or block>9 else [0.0]*32
        for k,x in enumerate(b):stereo.mem.put(ST.RBLK+128*slot+4*k,bits(x))
        trig = (1 << v) if block in (0,4,9) else 0
        gl = stereo.step({v:a}, {v:60.0}, trig)[v]
        gr = [stereo.mem.get(ST.RBLK+128*slot+4*k) for k in range(32)]
        assert gl == left.step({v:a},{v:60.0},trig)[v], ("L",block)
        assert gr == right.step({v:b},{v:60.0},trig)[v], ("R",block)
        assert stereo.word(v, "osc") == left.word(v, "osc") == right.word(v, "osc"), block
        assert [stereo.mem.get(ST.RBLK+4*k) for k in range(32)] == protected


def test_FR_02_one_guarded_routing_injection_reaches_both_halves_of_only_its_stereo_carrier():
    from dnfw.mfx2 import program as fx
    from dnfw.perc import program as pp
    from dnfw.perc.dsl import Mem, bits, f32
    v, target, slot = 9, 6, 2
    L=fx.dsp_layout()
    for reason in ("valid", "moved", "bad_input"):
        mem=Mem()
        mem.put(ST.ANY,1)
        mem.put(ST.VOICE+4*slot,v)
        mem.put(ST.laddr(slot,0),ST.voice_laddr(v)[0])
        mem.put(L.X["injm"],1<<target)
        mem.put(L.X[f"injv{target}"],v)
        _half(mem, fx.ROUTE16+2*v, target if reason!="moved" else 7)
        mem.put(pp.BUFFERS+4*v, 0x260000)
        left = [-0.25+0.01*k for k in range(32)]
        right = [0.11-0.003*k for k in range(32)]
        send = [(-1)**k*0.18 for k in range(32)]
        for k,(a,b,incoming) in enumerate(zip(left,right,send)):
            mem.put(0x260000+4*k,bits(a))
            mem.put(ST.RBLK+128*slot+4*k,bits(b))
            mem.put(fx.injection_address(target)+4*k,bits(80 if reason=="bad_input" and k==17 else incoming))
            mem.put(ST.RBLK+4*k,0x3e781234+k)
        # Force a matching old signature. A freshly rendered constant L is still audio.
        sa=sb=0
        for val in left:
            sa=(sa+bits(val))&0xffffffff; sb=(sb+sa)&0xffffffff
        mem.put(L.X[f"sa{target}"],sa); mem.put(L.X[f"sb{target}"],sb)
        fx.run_inject(L,mem)
        for k,(a,b,incoming) in enumerate(zip(left,right,send)):
            add=f32(incoming) if reason=="valid" else 0.0
            assert mem.get(0x260000+4*k)==bits(f32(a)+add),(reason,"L",k)
            assert mem.get(ST.RBLK+128*slot+4*k)==bits(f32(b)+add),(reason,"R",k)
            assert mem.get(ST.RBLK+4*k)==0x3e781234+k
        assert mem.get(L.X["injm"])==0 and mem.get(L.X["ninj"])==(reason=="valid")


def test_FR_02_final_partial_block_keeps_its_stereo_slot_through_the_chain():
    sample = [(0.4, -0.2)] * 45
    h = SL.Harness(samples=[sample], rates=[1.0], fmts=[SM.FMT_I16S])
    h.stereo = True
    h.defaults()
    terminal = False
    for b in range(16):
        left = h.block(SM.TYPE_OF["ONESHOT"], 60, b == 0)
        right = [flt(h.mem.get(ST.RBLK + 4*k)) for k in range(32)]
        if h.mem.get(h.L.state + 4*P.V["on"]) == 0 and any(left):
            assert any(right), "terminal R block must be rendered"
            assert h.mem.get(ST.ANY) == 1 and h.mem.get(ST.laddr(0, 0)), "chain needs terminal slot"
            terminal = True
            break
    assert terminal, "fixture must actually render a final partial block"
    assert not any(h.block(SM.TYPE_OF["ONESHOT"], 60, False))
    assert h.mem.get(ST.ANY) == 0 and not h.mem.get(ST.laddr(0, 0)), "ended slot must be reusable next block"
    assert not any(h.mem.get(ST.RBLK + 4*k) for k in range(32)), "idle R block must be silent"


def test_FR_02_BUG_06_repeated_stereo_taps_preserve_cached_format_and_channel_weights():
    import inspect
    from dnfw.perc.dsl import Mem, Prog, bits
    pairs = [(1234, -4321), (-32768, 32767), (0, 9123), (321, 0), (-6000, -90), (22222, -11111)]
    has_cache = "fmt_loaded" in inspect.signature(P.fetch).parameters
    state, samples = 0x1000, 0x2000
    for weights, channel in (((0.0, 0.0), "mix"), ((1.0, -1.0), "L"), ((-1.0, 1.0), "R")):
        mem = Mem()
        mem.put(state + 4*P.V["fmt"], SM.FMT_I16S)
        for k, (l, r) in enumerate(pairs):
            mem.put(samples + 4*k, (l & 0xFFFF) | (r & 0xFFFF) << 16)
        p = Prog("run", mem=mem)
        p.iconst(12, state)
        p.seti(2, 12)
        p.iconst(10, samples)
        p.iconst(8, SM.FMT_I16S)
        P._weights(p, *weights)
        for k, (l, r) in enumerate(pairs):
            p.iconst(9, k)
            P.fetch(p, 0, 9, **({"fmt_loaded": True} if has_cache else {}))
            expected = l / 32768 if channel == "L" else r / 32768 if channel == "R" else (l + r) / 65536
            assert p.r[0] == bits(expected), (channel, k, "stereo tap")
            if has_cache:
                assert p.r[8] == SM.FMT_I16S, "BUG-06 cached format was overwritten by FR-02 weighted sum"


def test_FR_02_reassigned_slot_clears_filter_and_gain_history_without_touching_other_slots():
    from dnfw.perc.dsl import Mem, Prog
    mem = Mem()
    layout = SL.layout()
    kept = {}
    for slot in range(ST.SLOTS):
        for base, stride, words in ((ST.RST, ST.SLOT_STRIDE, ST.SLOT_STRIDE // 4),
                                    (ST.LPOST, ST.SLOT_STRIDE, ST.SLOT_STRIDE // 4),
                                    (ST.DMEM, 64, 16)):
            for k in range(words):
                at = base + slot*stride + 4*k
                value = 0x3F000000 + slot*0x1000 + k
                mem.put(at, value)
                if slot: kept[at] = value
        mem.put(ST.laddr(slot, 0), ST.voice_laddr(slot)[0])
    mem.put(ST.ANY, ST.SLOTS)
    mem.put(ST.STSL, 0)
    p = Prog("run", mem=mem)
    P._free(p)
    mem.put(ST.STSL, 0xFFFFFFFF)
    mem.put(layout.C["t"], 5)
    mem.put(ST.DUP, 1)
    mem.put(ST.MONO, 1)
    dec = [0x3E000000 + k for k in range(P.DEC_WORDS)]
    for k, value in enumerate(dec):
        mem.put(ST.SNAP_PRE + 4*P.VOICE_WORDS + 4*k, value)
    P._assign(p, layout)
    assert mem.get(ST.ANY) == ST.SLOTS and mem.get(ST.VOICE) == 5
    assert mem.get(ST.laddr(0, 0)) == ST.voice_laddr(5)[0]
    assert not mem.get(ST.DUP) and not mem.get(ST.MONO)
    for base, words in ((ST.RST, ST.SLOT_STRIDE // 4), (ST.LPOST, ST.SLOT_STRIDE // 4), (ST.DMEM, 16)):
        assert all(mem.get(base + 4*k) == 0 for k in range(words)), "old voice history survived slot reuse"
    assert [mem.get(ST.RDEC + 4*k) for k in range(P.DEC_WORDS)] == dec
    assert all(mem.get(at) == value for at, value in kept.items()), "another live slot was modified"


def test_FR_02_sum_hook_decodes_packed_routes_and_rejects_out_of_range_destinations():
    from dnfw.perc.dsl import Mem, Prog
    # Nonidentity routes exercise both halves of every packed word, including voice 15.
    routes = [(voice*7 + 3) % 16 for voice in range(16)]
    for bad_voice, bad_route in ((None, None), (0, 16), (1, 0xFFFF), (14, 0x8000), (15, 0xFFFF)):
        current = routes.copy()
        if bad_voice is not None: current[bad_voice] = bad_route
        mem = Mem()
        for voice in range(0, 16, 2):
            mem.put(ST.VOICE_TRACK + 2*voice, current[voice] | current[voice+1] << 16)
        before = dict(mem.w)
        for voice in range(16):
            p = Prog("run", mem=mem)
            p.iconst(14, voice)
            p.iconst(12, voice*4)
            ST.sum_route(p)  # the same DSL fragment emitted into each slot's sum hook
            wanted = ST.TRACK_BUF + 128 + 256*current[voice] if current[voice] < 16 else 0
            assert p.r[0] == wanted, (voice, current[voice])
            assert p.r[12] == voice*4, "fade-word offset must survive route decode"
        assert mem.w == before, "route decode must not write routing or audio buffers"


def test_FR_02_sum_hook_rejects_malformed_voice_before_any_memory_read():
    from dnfw.perc.dsl import Mem, Prog
    for voice in (-1, 16, 0x80000000, 0x7FFFFFFF, 0xFFFFFFFF, 0x100000):
        reads = []
        mem = Mem(lambda address: reads.append(address) or 0)
        p = Prog("run", mem=mem)
        p.iconst(14, voice)
        p.iconst(12, 0x12345678)
        ST.sum_route(p)
        assert p.r[0] == 0, voice
        assert not reads and not mem.w, (voice, "malformed slot accessed memory")
        assert p.r[12] == 0x12345678


def test_FR_02_shared_track_preserves_independent_retrigger_flags_for_all_voices():
    from dnfw.perc.dsl import Mem, Prog, bits, f32
    mem = Mem()
    track = 11
    for v in range(0, 16, 2):
        mem.put(ST.VOICE_TRACK + 2*v, track | track << 16)
    for voice in range(16):
        left, right = [0.125, -0.25], [-0.25, 0.0625]
        # A neighbor in the very same packed word has its opposite retrigger state.
        voices = [voice, voice ^ 1]
        for flags in ((0, 1), (1, 0), (1, 0x80)):
            for k in range(4):
                mem.put(ST.VOICE_FADE + 4*k, 0)
                mem.put(ST.VOICE_FADE + 16 + 4*k, 0xFFFFFFFF)
            for sl, (v, flag) in enumerate(zip(voices, flags)):
                at = ST.VOICE_FADE + (v & ~3)
                mem.put(at, mem.get(at) | flag << (8*(v & 3)))
                base = 0x400000 + 128*v
                # The stock pan table and the older sum table disagree for high voices.
                mem.put(0x254A60 + 4*v, base)
                mem.put(0x257EA8 + 4*v, 0x500000 + 128*(v^4))
                for k in range(32):
                    mem.put(base + 4*k, bits(left[sl]))
                    mem.put(ST.RBLK + 128*sl + 4*k, bits(right[sl]))
            at = ST.TRACK_BUF + track*256
            gains = [flt(ST.SUM_GAIN)] * 2
            want = []
            for k in range(32):
                stock = f32(sum(f32(g*x) for g, x in zip(gains, left)))
                mem.put(at + 128 + 4*k, bits(stock))
                want.append(f32(sum(f32(g*x) for g, x in zip(gains, right))))
                gains = [f32(g-flt(ST.SUM_STEP)) if flag else g for g, flag in zip(gains, flags)]
            before = dict(mem.w)
            for sl, v in enumerate(voices):
                p = Prog("run", mem=mem)
                p.iconst(14, v)
                ST.sum_slot(p, sl)
            actual = [flt(mem.get(at + 128 + 4*k)) for k in range(32)]
            assert max(abs(a-b) for a,b in zip(actual,want)) < 1e-6, (voices, flags)
            changed = {addr for addr in mem.w if before.get(addr) != mem.w[addr]}
            assert changed <= set(range(at+128,at+256,4)) | {ST.TAIL, ST.TAIL+4}


def test_FR_02_ended_source_retains_right_chain_tail_through_silence():
    from dnfw.perc.dsl import Prog, bits
    h = SL.Harness(samples=[[(0.25, -0.25)] * 45], rates=[1.0], fmts=[SM.FMT_I16S])
    h.stereo = True
    h.defaults()
    for b in range(16):
        left = h.block(SM.TYPE_OF["ONESHOT"], 60, b == 0)
        if h.mem.get(h.L.state + 4*P.V["on"]) == 0 and any(left):
            break
    else:
        assert False, "fixture needs a terminal block"
    def finish(right):
        h.mem.put(ST.VOICE_BLOCK, SL.BUF)
        h.mem.put(ST.VOICE_TRACK, 0)
        h.mem.put(ST.RBLK, bits(right))
        p = Prog("run", mem=h.mem)
        p.iconst(14, 0)
        ST.sum_slot(p, 0)
    finish(0.25)  # previous real post-chain output, then right-only tail fixture
    for signal in (-0.125, 0.0625, -0.00001, -0.0):
        assert not any(h.block(SM.TYPE_OF["ONESHOT"], 60, False))
        assert h.mem.get(ST.ANY) == 1
        finish(signal)
        assert bool(h.mem.get(ST.TAIL)) == bool(signal)
    h.block(SM.TYPE_OF["ONESHOT"], 60, False)
    assert not h.mem.get(ST.ANY)


def test_FR_02_stereo_pool_preview_starts_on_exact_frame_and_keeps_both_channels():
    from dnfw.perc.dsl import bits
    pairs = [(100+k, -280+k) for k in range(65)]
    sample = [(l/32768, r/32768) for l,r in pairs]
    for start, end in ((1, 34), (32, 65), (64, 65), (65, 70)):
        h = SL.Harness(samples=[sample], rates=[1.0], fmts=[SM.FMT_I16S])
        h.link(SM.CMD_PREVIEW, 0, start, end)
        h.recorder()
        out = [[], []]
        for _ in range(3):
            for k in range(64):
                h.mem.put(SM.MIX_BUF+4*k, bits(0.0))
            P.pvmix_run(h.L, h.mem)
            for side in range(2):
                out[side].extend(h.mem.get(SM.MIX_BUF + 128*side + 4*k) for k in range(32))
        span = pairs[start:end]
        for side in range(2):
            want = [bits(pair[side]/131072) for pair in span]
            assert out[side] == want + [bits(0.0)]*(96-len(want)), (start, end, side)


def test_FR_02_stage_cache_tracks_each_voice_through_release_and_steal():
    from dnfw.perc.dsl import Mem, Prog
    mem = Mem()
    layout = SL.layout()
    for slot, voice in enumerate((15, 0, 9, 6)):
        mem.put(ST.STSL, 0xffffffff)
        mem.put(layout.C['t'], voice)
        P._assign(Prog('run', mem=mem), layout)
        assert mem.get(ST.STSL) == slot
        assert [mem.get(ST.laddr(slot, stage)) for stage in range(len(ST.STAGES))] == ST.voice_laddr(voice)
    # A fifth request cannot alter the four published rows. A free row clears all
    # dispatch pointers, including filter variants that a particular voice never used.
    mem.put(ST.STSL, 0xffffffff)
    mem.put(layout.C['t'], 3)
    P._assign(Prog('run', mem=mem), layout)
    assert mem.get(ST.STSL) == 0xffffffff
    mem.put(ST.STSL, 2)
    P._free(Prog('run', mem=mem))
    assert [mem.get(ST.laddr(2, s)) for s in range(len(ST.STAGES))] == [0] * len(ST.STAGES)
    mem.put(ST.STSL, 0xffffffff)
    P._assign(Prog('run', mem=mem), layout)
    for slot, voice in enumerate((15, 0, 3, 6)):
        assert [mem.get(ST.laddr(slot, s)) for s in range(len(ST.STAGES))] == ST.voice_laddr(voice)



def test_routed_pan_scatter_uses_the_central_modify_fix_once(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import sharc_dn2_fixups as fx
    import sharc_waverider_m5 as bench

    # These instructions read byte-address modifiers in the stock voice pan loop.
    # The old independent harness hook divided M4 by four before the G12 fix
    # handled the same instruction, so the effects read silent mixer lanes.
    for pc in (0x1C9AEF, 0x1C9AFC, 0x1C9B15, 0x1C9B27):
        assert fx.G12_LO <= pc <= fx.G12_HI
        assert pc not in bench.lane_fix_hooks()

"""ep/stretch: TSTRETCH (type 14, heavylight's keyframe stretch: csrc/tstretch, notes/STRETCH.md).

The engine itself is held bit for bit to the DSP's build on the SHARC runner (sharc_waverider_m5's smp step renders
every sample machine, TSTRETCH's through dnfw.tstretch.host); these check the machine's tables, the screen's SIZE
and the host engine's mailbox."""
from __future__ import annotations

import math
import struct

from dnfw.perc.dsl import Mem
from dnfw.sampler import machines as SM
from dnfw.tstretch import host as TH
from dnfw.waverider import dsp


def test_the_machine_is_type_14_with_its_two_pages():
    assert SM.TYPE_OF["TSTRETCH"] == 14 and 14 not in SM.RETIRED_TYPES   # (15 until SMEAR, 14, was dropped)
    page = [r for r, _sh, _lo in SM.PAGES["TSTRETCH"]]
    assert page == [SM.TUNE_REC, SM.PLAY_REC, SM.TST_SIZE_REC, SM.SAMP_REC, SM.STRT_REC, SM.LEN_REC,
                    SM.BARS_REC, SM.LEV_REC]
    # page 2: MODE, then its modes' controls (2026-12-20)
    page2 = [r for r, _sh, _lo in SM.PAGES2["TSTRETCH"]]
    assert page2 == [SM.TST_MODE_REC, SM.TST_CUT_REC, SM.TST_DCAY_REC, SM.TST_SENS_REC, SM.TST_FLUX_REC,
                     SM.TST_SPRD_REC, SM.TST_SRCH_REC, 0]
    assert not set(page2) & set(page) - {0}
    # MODE and CUT a detent a choice; BARS as STRETCH's
    for rec, q in ((SM.TST_MODE_REC, SM.TST_MODE_Q), (SM.TST_CUT_REC, SM.TST_CUT_Q)):
        assert any("TSTRETCH" in x[0] and x[1] == rec and (x[2], x[3]) == q for x in SM.QUANT)
    assert any("TSTRETCH" in q[0] and q[1] == SM.BARS_REC for q in SM.QUANT)
    # each choice's value lies in its own zone; every page-2 record has a widget and a frame slot of its own
    for th, vals in (SM.TST_MODE_Q, SM.TST_CUT_Q):
        assert [sum(v >= x for x in th) for v in vals] == list(range(len(vals)))
    slots = [SM.RECORDS[r][0] for r in page + page2 if r]
    assert len(slots) == len(set(slots))
    assert all(r in SM.WIDGETS for r in page2 if r)
    assert sum(SM.TST_DEFAULTS[SM.TST_CUT_REC] >= x for x in SM.TST_CUT_Q[0]) == 1      # CUT: HITS
    assert SM.TST_DEFAULTS[SM.TST_MODE_REC] == 0                                         # MODE: BEAT


def _f_tsize(k: int) -> int:                  # csrc/sampler/fmt.c f_tsize
    frac = (1000, 1072, 1149, 1231, 1320, 1414, 1516, 1625, 1741, 1866)
    x = ((frac[k % 10] << (k // 10)) + 500) // 1000
    return 1536 if x > 1536 or k // 10 > 11 else max(1, x)


def test_size_shows_the_leash_the_engine_plays():
    for k in range(128):
        want = min(1536, 2 ** (k / 10))
        assert abs(_f_tsize(k) - want) <= max(1, want * 0.004), k
    assert (_f_tsize(60), _f_tsize(70), _f_tsize(80)) == (64, 128, 256)
    assert _f_tsize(SM.TST_SIZE_DEFAULT) == 128


def _note(mem, mb, op, frames, n, stretch=1.0, pitch=1.0, mode=0, size=70, stereo=True, blk=0, **page2):
    f = lambda x: struct.unpack("<I", struct.pack("<f", x))[0]       # noqa: E731
    p2 = dict(xmode=TH.TONE, cut=0, dcay=127, sens=127, flux=0, sprd=0, srch=2, bars=0) | page2
    for k, x in ((TH.MB_OP, op), (TH.MB_T, 0), (TH.MB_PCM, frames | (1 if stereo else 0)), (TH.MB_N, n),
                 (TH.MB_S, 0), (TH.MB_E, n), (TH.MB_POS, 0), (TH.MB_MODE, mode), (TH.MB_STRETCH, f(stretch)),
                 (TH.MB_PITCH, f(pitch)), (TH.MB_SIZE, size << 8), (TH.MB_SLOT, 1), (TH.MB_BLK, blk),
                 (TH.MB_XMODE, p2["xmode"]), (TH.MB_CUT, p2["cut"]), (TH.MB_DCAY, p2["dcay"]), (TH.MB_SENS, p2["sens"]),
                 (TH.MB_FLUX, p2["flux"]), (TH.MB_SPRD, p2["sprd"]), (TH.MB_SRCH, p2["srch"]), (TH.MB_BARS, p2["bars"])):
        mem.put(mb + 4 * k, x)


def _block(mem, mb, syms):
    TH.block(mem, mb, syms)
    out = mem.get(mb + 4 * TH.MB_OUT)
    return [struct.unpack("<f", struct.pack("<I", mem.get(out + 4 * i)))[0] for i in range(64)]


def test_the_host_engine_plays_a_stereo_note_and_its_r_run_reuses_it():
    TH.reset()
    syms = dsp.tst_object()["symbols"]
    mb, frames, n = syms["tst_mb"], 0x10000000, 4800
    mem = Mem()
    for i in range(n):                         # L a 220 Hz sine, R a 330 Hz one, int16
        l_ = int(12000 * math.sin(2 * math.pi * 220 * i / 48000))
        r_ = int(12000 * math.sin(2 * math.pi * 330 * i / 48000))
        mem.put(frames + 4 * i, (l_ & 0xFFFF) | (r_ & 0xFFFF) << 16)
    _note(mem, mb, TH.OP_TRIG, frames, n, stretch=0.75)
    first = _block(mem, mb, syms)
    assert all(math.isfinite(x) for x in first)
    _note(mem, mb, TH.OP_REUSE, frames, n, stretch=0.75)
    assert _block(mem, mb, syms) == first      # the R run: the L run's block, not a second render
    peak = 0.0
    for _ in range(20):
        _note(mem, mb, 0, frames, n, stretch=0.75)
        blk = _block(mem, mb, syms)
        peak = max(peak, max(abs(x) for x in blk))
    assert 0.1 < peak < 1.0                    # sounding, at the sample's level (12000 / 32768)
    assert mem.get(mb + 4 * TH.MB_ENDED) == 0  # (a looping note never ends)
    TH.reset()


def test_every_sample_machine_has_two_syn_pages():
    """wr_count gave two pages only up to kind 9 (SLICE), so TSTRETCH (10) had one: its page 2
    was unreachable. The bound now follows the machine list (is_wr: kind = type - 4; wr_count compares kind - 1)."""
    from dnfw.waverider import pages as P
    src = P.source(0)
    body = src[src.index("wr_count:"):src.index("rts", src.index("5:  moveq   #2,%d0"))]
    last_kind = P.SMP_FIRST_KIND + len(SM.NAMES) - 1
    assert last_kind == SM.TYPE_OF["TSTRETCH"] - 4
    assert f"moveq   #{last_kind - 1},%d1" in body


def test_hits_and_freeze_off_the_stereo_record():
    """2026-12-20 (Eugene's unit: HITS on, a burst, then silence): HITS (and SMEAR's FRZ, SMEAR since dropped) sat on record 246, the
    stereo lane's STEREO/MONO (ST_REC) on every sample machine's track. No control of a sample machine's pages
    may share a record or a frame slot with it"""
    from dnfw.sampler import machines as SM
    st_slot = SM.ST_SLOT
    pages = [r for page in (*SM.PAGES.values(), *SM.PAGES2.values()) for r, _s, _l in page if r]
    assert SM.ST_REC not in pages
    assert st_slot not in {SM.RECORDS[r][0] for r in pages if r in SM.RECORDS}
    assert SM.ST_REC not in SM.TST_DEFAULTS


# -- MODE (2026-12-20): BEAT, TONE, TEXT, MLDY on the host's build of the engine --------------------------------------
def _beats(n=48000 * 2):
    """a 120 BPM bar of eighth-note hits (decaying noise bursts over a quiet 110 Hz hum), stereo int16 words"""
    import random
    rnd = random.Random(7)
    words, hits = [], [k * 6000 for k in range(16)]
    for i in range(n):
        k = i % 6000
        a = (0.9 if (i // 6000) % 4 == 0 else 0.45) * math.exp(-k / 600.0)
        x = a * (rnd.random() * 2 - 1) + 0.05 * math.sin(2 * math.pi * 110 * i / 48000)
        v_ = max(-32768, min(32767, int(x * 30000)))
        words.append((v_ & 0xFFFF) | (v_ & 0xFFFF) << 16)
    return words, hits


def _render(words, blocks, stretch=0.75, pitch=1.0, **page2):
    TH.reset()
    syms = dsp.tst_object()["symbols"]
    mb, frames, n = syms["tst_mb"], 0x10000000, len(words)
    mem = Mem()
    for i, w in enumerate(words):
        mem.put(frames + 4 * i, w)
    out = []
    for b in range(blocks):
        _note(mem, mb, TH.OP_TRIG if b == 0 else 0, frames, n, stretch=stretch, pitch=pitch, blk=b, **page2)
        out += _block(mem, mb, syms)[:32]
    TH.reset()
    return out


def test_beat_without_cuts_is_tone():
    words, _h = _beats()
    tone = _render(words, 200)
    assert max(abs(x) for x in tone) > 0.1
    assert _render(words, 200, xmode=TH.BEAT, cut=0, dcay=127) == tone


def _db(y, ref):
    return 10 * math.log10(sum((a - b) ** 2 for a, b in zip(y, ref)) / sum(x * x for x in ref) + 1e-12)


def test_text_at_no_spread_or_flux_plays_the_sample_as_it_is_at_its_own_rate():
    words, _h = _beats(48000)
    y = _render(words, 400, stretch=1.0, xmode=TH.TEXT)
    want = [((w & 0xFFFF) ^ 0x8000) - 0x8000 for w in words[:len(y)]]
    assert max(abs(a - b / 32768.0) for a, b in zip(y, want)) < 1e-3


def test_text_spreads_and_fluxes_its_grains_even_at_the_samples_own_tempo():
    """2026-12-21, Eugene: TEXT on the keyframe engine barely changed a pad (and not at all at its own tempo): its
    grains now run on their own clock"""
    words, _h = _beats()
    for st in (1.0, 0.75):
        plain = _render(words, 300, stretch=st, xmode=TH.TEXT)
        for kw in (dict(sprd=127), dict(sprd=40), dict(flux=127, sprd=10)):
            y = _render(words, 300, stretch=st, xmode=TH.TEXT, **kw)
            assert all(math.isfinite(x) for x in y) and 0.1 < max(abs(x) for x in y) < 1.5, kw
            assert _db(y, plain) > -6.0, (st, kw)          # a different sound, not a nuance (the first grain is the same)
        # SIZE: another grain, another sound (with spread)
        assert _db(_render(words, 300, stretch=st, xmode=TH.TEXT, sprd=60, size=20),
                   _render(words, 300, stretch=st, xmode=TH.TEXT, sprd=60, size=110)) > -6.0


def test_beat_cuts_hits_and_grids_and_decays():
    words, _h = _beats()
    tone = _render(words, 600)                 # (the detector: 2 s at 256 frames a block, ~380 blocks)
    hits = _render(words, 600, xmode=TH.BEAT, cut=1)
    grid = _render(words, 600, xmode=TH.BEAT, cut=2)
    assert hits != tone and grid != tone and hits != grid
    for y in (hits, grid):
        assert all(math.isfinite(x) for x in y) and max(abs(x) for x in y) > 0.1
    # SENS 0 keeps the loudest hits only: fewer borders than every hit's
    assert _render(words, 600, xmode=TH.BEAT, cut=1, sens=0) != hits
    # DCAY: each hit fades: less energy late in each beat, about as much at its start
    dec = _render(words, 600, xmode=TH.BEAT, cut=2, dcay=20)
    e = lambda y: sum(x * x for x in y)                                  # noqa: E731
    assert e(dec) < 0.8 * e(grid)
    assert all(math.isfinite(x) for x in dec)


def test_mldy_at_the_samples_own_rate_plays_it_as_it_is():
    words, _h = _beats(48000)
    y = _render(words, 400, stretch=1.0, pitch=1.0, xmode=TH.MLDY)
    want = [((w & 0xFFFF) ^ 0x8000) - 0x8000 for w in words[:len(y)]]
    err = max(abs(a - b / 32768.0) for a, b in zip(y, want))
    assert err < 1e-3                          # each window starts where the reference is: the same frames


def test_mldy_stretches_finite_and_sounding_at_every_srch_and_both_ways():
    words, _h = _beats()
    for srch in (0, 1, 2):
        for st, pi in ((0.5, 1.0), (1.5, 1.0), (0.75, 1.5), (-0.75, -1.0)):
            y = _render(words, 300, stretch=st, pitch=pi, xmode=TH.MLDY, srch=srch)
            assert all(math.isfinite(x) for x in y) and 0.1 < max(abs(x) for x in y) < 1.5, (srch, st, pi)


def test_mode_moves_mid_note_carry_the_play_head():
    """MODE turned while a note plays: the other engine takes over where the play head is, no silence, no jump to the
    note's start"""
    TH.reset()
    words, _h = _beats()
    syms = dsp.tst_object()["symbols"]
    mb, frames, n = syms["tst_mb"], 0x10000000, len(words)
    mem = Mem()
    for i, w in enumerate(words):
        mem.put(frames + 4 * i, w)
    heads = []
    for b in range(120):
        xm = TH.TONE if b < 40 else TH.MLDY if b < 80 else TH.TEXT
        _note(mem, mb, TH.OP_TRIG if b == 0 else 0, frames, n, stretch=1.0, blk=b, xmode=xm)
        y = _block(mem, mb, syms)
        assert all(math.isfinite(x) for x in y)
        heads.append(mem.get(mb + 4 * TH.MB_HEAD))
    for b in (40, 80):
        assert abs(heads[b] - heads[b - 1] - 32) < 600, (b, heads[b - 2:b + 2])
    TH.reset()

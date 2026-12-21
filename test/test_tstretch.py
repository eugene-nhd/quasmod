"""ep/stretch: TSTRETCH (type 15, heavylight's keyframe stretch: csrc/tstretch, notes/STRETCH.md).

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


def test_the_machine_is_type_15_with_its_two_pages():
    assert SM.TYPE_OF["TSTRETCH"] == 15 and 15 not in SM.RETIRED_TYPES
    page = [r for r, _sh, _lo in SM.PAGES["TSTRETCH"]]
    assert page == [SM.TUNE_REC, SM.PLAY_REC, SM.TST_SIZE_REC, SM.SAMP_REC, SM.STRT_REC, SM.LEN_REC,
                    SM.BARS_REC, SM.LEV_REC]
    page2 = [r for r, _sh, _lo in SM.PAGES2["TSTRETCH"]]
    assert page2[0] == SM.TST_HITS_REC and page2[1:] == page[1:]
    # HITS: OFF / ON as SMEAR's FRZ (one detent a choice); BARS as STRETCH's
    assert any("TSTRETCH" in q[0] and q[1] == SM.TST_HITS_REC for q in SM.QUANT)
    assert any("TSTRETCH" in q[0] and q[1] == SM.BARS_REC for q in SM.QUANT)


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


def _note(mem, mb, op, frames, n, stretch=1.0, pitch=1.0, mode=0, size=70):
    f = lambda x: struct.unpack("<I", struct.pack("<f", x))[0]       # noqa: E731
    for k, x in ((TH.MB_OP, op), (TH.MB_T, 0), (TH.MB_PCM, frames | 1), (TH.MB_N, n), (TH.MB_S, 0), (TH.MB_E, n),
                 (TH.MB_POS, 0), (TH.MB_MODE, mode), (TH.MB_STRETCH, f(stretch)), (TH.MB_PITCH, f(pitch)),
                 (TH.MB_SIZE, size << 8), (TH.MB_SLOT, 1), (TH.MB_BLK, 0)):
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
    """wr_count gave two pages only up to kind 9 (SLICE), so SMEAR (10) and TSTRETCH (11) had one: their page 2
    was unreachable. The bound now follows the machine list (is_wr: kind = type - 4; wr_count compares kind - 1)."""
    from dnfw.waverider import pages as P
    src = P.source(0)
    body = src[src.index("wr_count:"):src.index("rts", src.index("5:  moveq   #2,%d0"))]
    last_kind = P.SMP_FIRST_KIND + len(SM.NAMES) - 1
    assert last_kind == SM.TYPE_OF["TSTRETCH"] - 4
    assert f"moveq   #{last_kind - 1},%d1" in body


def test_hits_and_freeze_off_the_stereo_record():
    """2026-12-20 (Eugene's unit: HITS on, a burst, then silence): HITS and SMEAR's FRZ sat on record 246, the
    stereo lane's STEREO/MONO (ST_REC) on every sample machine's track. No control of a sample machine's pages
    may share a record or a frame slot with it"""
    from dnfw.sampler import machines as SM
    st_slot = SM.RECORDS[SM.ST_REC][0]
    pages = [r for page in (*SM.PAGES.values(), *SM.PAGES2.values()) for r, _s, _l in page if r]
    assert SM.ST_REC not in pages
    assert st_slot not in {SM.RECORDS[r][0] for r in pages if r in SM.RECORDS}
    assert SM.TST_HITS_REC != SM.ST_REC and SM.SMEAR_RECORDS["FRZ"] != SM.ST_REC

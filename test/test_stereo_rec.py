"""Stereo recording (stereo lane, ../../notes/STEREO.md): CHAN STEREO (3) records L and R apart as
format 2 (int16 L in a word's low half, R in its high), the format stereo playback reads. The model
is the DSP program itself (dnfw.sampler.program run as the DSP runs it)."""
import math
import struct

from dnfw.sampler import live as SL, machines as SM

ONE = SM.TYPE_OF["ONESHOT"]
ST = SM.REC_CHAN_STEREO


def i16(x):
    """the frame as the recorder stores it: clipped to [-1, 0.999969], x 32768, truncated"""
    x = max(-1.0, min(0.999969, x))
    return int(math.trunc(struct.unpack("<f", struct.pack("<f", x * 32768.0))[0])) & 0xFFFF


def _take(h, dest):
    ent = h.L.pool + 8 + 16 * dest
    return ent, h.mem.get(ent), h.mem.get(ent + 4), h.mem.get(ent + 12)


def test_stereo_in_records_l_and_r_apart_as_format_2():
    h = SL.Harness(0)
    h.defaults()
    n = 6
    L = [0.5 * math.sin(2 * math.pi * 440 * k / 48000) for k in range(32 * n)]
    R = [-0.25 * math.sin(2 * math.pi * 1000 * k / 48000) for k in range(32 * n)]
    dest = SM.REC_FIRST + 1
    h.command(SM.CMD_NOW, src=0, chan=ST, dest=dest, place=0x40)
    for b in range(n):
        h.recorder(inp=(L[32 * b:32 * b + 32], R[32 * b:32 * b + 32]))
    ent, addr, frames, fmt = _take(h, dest)
    assert addr == h.L.pool + SM.REC_OFFSET + 0x40 * 512
    assert frames == 32 * n and fmt == SM.FMT_I16S
    words = [h.mem.get(addr + 4 * k) for k in range(32 * n)]
    assert [w & 0xFFFF for w in words] == [i16(x) for x in L]
    assert [w >> 16 for w in words] == [i16(x) for x in R]
    # nothing past the take's frames (a mono take's two frames a word would end at half)
    assert h.mem.get(addr + 4 * 32 * n) == 0
    # the meter's peak is the louder side's
    assert abs(h.status()[3] / 32767 - max(map(abs, L[-32:]))) < 0.01


def test_stereo_main_and_a_track_and_clipping():
    h = SL.Harness(0)
    h.defaults()
    g = SM.TRK_GAIN
    dest = 7
    h.command(SM.CMD_NOW, src=2 + 3, chan=ST, dest=dest)            # TRK4
    h.recorder(trk={3: ([0.25 * g] * 32, [-0.5 * g] * 32)})
    _, addr, frames, fmt = _take(h, dest)
    w = h.mem.get(addr)
    assert fmt == SM.FMT_I16S and frames == 32
    assert abs((w & 0xFFFF) - 8192) <= 1 and abs((w >> 16) - ((-16384) & 0xFFFF)) <= 1
    h.command(SM.CMD_NOW, src=1, chan=ST, dest=dest)                # MAIN, clipped both ways
    h.recorder(main=([2.0] * 32, [-3.0] * 32))
    _, addr, _, _ = _take(h, dest)
    assert h.mem.get(addr) == (0x8000 << 16) | i16(2.0)


def test_mono_channels_are_unchanged_by_stereo():
    # L+R, L, R: format 1, two frames a word, (L + R) / 2 or one side (the existing tests cover the
    # values; here: the same take with STEREO beside it differs only where it must)
    L, R = [0.3] * 32, [-0.1] * 32
    for chan, want in ((0, (0.3 - 0.1) / 2), (1, 0.3), (2, -0.1)):
        h = SL.Harness(0)
        h.defaults()
        h.command(SM.CMD_NOW, src=0, chan=chan, dest=9)
        h.recorder(inp=(L, R))
        _, addr, frames, fmt = _take(h, 9)
        assert fmt == SM.FMT_I16 and frames == 32
        assert h.mem.get(addr) == i16(want) | i16(want) << 16
        assert h.mem.get(addr + 4 * 16) == 0


def test_stereo_stops_at_the_areas_end_in_frame_pairs():
    h = SL.Harness(0)
    h.defaults()
    last = (SM.REC_BYTES - SM.REC_MIN_BYTES) // SM.REC_UNIT
    h.command(SM.CMD_NOW, chan=ST, dest=40, place=0xFFFF)           # the last place: REC_MIN_BYTES left
    blocks = SM.REC_MIN_BYTES // 128 + 4                            # 32 frames, 128 bytes a block
    for _ in range(blocks):
        h.recorder(inp=([0.3] * 32, [0.2] * 32))
    _, addr, frames, fmt = _take(h, 40)
    assert addr == h.L.pool + SM.REC_OFFSET + last * SM.REC_UNIT
    assert fmt == SM.FMT_I16S and frames == SM.REC_MIN_BYTES // 4
    assert h.status()[0] == SM.STATUS_MAGIC | 3
    assert addr + 4 * frames <= h.L.pool + SM.REC_OFFSET + SM.REC_BYTES

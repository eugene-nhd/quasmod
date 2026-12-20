"""stereo lane (2026-12-19, Eugene): each track's STEREO / MONO (FUNC + SAMP's knob pushed on a sample machine's SRC
page; machines.ST_REC: MONO only at its top) and the +Drive's preview in stereo (CMD_PREVIEW at PREVIEW_AT, the last
word's PV_STEREO). Source model (dnfw.sampler.live.Harness); the key and the screen are the ColdFire's (emulator)."""
import pathlib
import struct

from dnfw.perc import guard as G, machines as PM
from dnfw.perc.dsl import bits
from dnfw.sampler import live as SL, machines as SM, program as P, stereo as ST

SAMPLE = [(0.25, -0.125)] * 4096
ROOT = pathlib.Path(__file__).resolve().parents[1]


def _st_word(h, t, value):
    """the frame's ST_REC half for slot t (as PP.half reads it: bit 1 of the address picks the high half)"""
    a = PM.FRAME + PM.frame_offset(SM.ST_SLOT) + 146 * t
    w = h.mem.get(a & ~3)
    w = (w & 0xFFFF) | value << 16 if a & 2 else (w & 0xFFFF0000) | value
    h.mem.put(a & ~3, w)


def _stereo(voice, st_value):
    h = SL.Harness(samples=[SAMPLE], rates=[1.0], fmts=[SM.FMT_I16S])
    h.stereo = True
    h.t = voice
    h.defaults()
    _st_word(h, voice, st_value)
    h.mem.put(G.SPARE, 0)
    return h


def test_the_record_is_free_on_every_sample_machine_page():
    for page in SM.PAGES.values():
        assert SM.ST_REC not in [r for r, _s, _l in page]
    assert SM.ST_REC not in SM.RECORDS and SM.ST_REC not in [r for r, _s, _l in SM.REC_PAGE]
    assert SM.ST_ON_VALUE >> 8 < SM.ST_TOP <= SM.ST_MONO_VALUE >> 8


def test_mono_at_the_top_claims_no_slot_and_is_marked():
    for voice in (0, 5, 15):
        h = _stereo(voice, SM.ST_MONO_VALUE)
        h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
        assert h.mem.get(ST.ANY) == 0 and h.mem.get(ST.STOFF) == 1 << voice
        assert (h.mem.get(ST.CLAIMS), h.mem.get(ST.REFUSED)) == (0, 0)   # a choice, not a refusal


def test_the_default_and_zero_are_stereo():
    for value in (SM.ST_ON_VALUE, 0, SM.ST_MONO_VALUE - 0x100):
        h = _stereo(7, value)
        h.block(SM.TYPE_OF["ONESHOT"], 60.0, True)
        assert h.mem.get(ST.ANY) == 1 and h.mem.get(ST.STOFF) == 0, hex(value)


def test_mono_plays_the_mix_bit_for_bit():
    h = _stereo(3, SM.ST_MONO_VALUE)
    f = SL.Harness(ST.SLOTS, samples=[SAMPLE], rates=[1.0], fmts=[SM.FMT_I16S])
    f.defaults()
    for b in range(3):
        out = h.block(SM.TYPE_OF["ONESHOT"], 60.0, b == 0)
        want = f.block(SM.TYPE_OF["ONESHOT"], 60.0, b == 0)
        assert [struct.pack("<f", x) for x in out] == [struct.pack("<f", x) for x in want]


def _drive_preview(last):
    """+DRIVE's preview at a free stretch: 40 frames L R (int16) at DATA_OFFSET + 0x10000; two blocks of pvmix"""
    h = SL.Harness(samples=[SAMPLE], rates=[1.0], fmts=[SM.FMT_I16S])
    off = SM.DATA_OFFSET + 0x10000
    pairs = [(700 * (k + 1), -300 * (k + 1)) for k in range(40)]   # within int16
    for k, (l, r) in enumerate(pairs):
        h.mem.put(h.L.pool + off + 4 * k, (l & 0xFFFF) | (r & 0xFFFF) << 16)
    h.link(SM.CMD_PREVIEW, P.PREVIEW_AT, off, len(pairs), last)
    h.recorder()
    out = [[], []]
    for _ in range(2):
        for k in range(64):
            h.mem.put(SM.MIX_BUF + 4 * k, bits(0.0))
        P.pvmix_run(h.L, h.mem)
        for side in range(2):
            out[side].extend(h.mem.get(SM.MIX_BUF + 128 * side + 4 * k) for k in range(32))
    return pairs, out


def test_a_drive_preview_marked_stereo_plays_l_and_r_on_their_sides():
    pairs, out = _drive_preview(P.PV_STEREO)
    for side in range(2):
        want = [bits(pair[side] / 262144) for pair in pairs]
        assert out[side] == want + [bits(0.0)] * (64 - len(want)), side


def test_a_drive_preview_unmarked_reads_mono_words_as_before():
    pairs, out = _drive_preview(0)
    assert out[0] == out[1]                               # the same frames on both sides
    assert out[0] != [bits(pair[0] / 262144) for pair in pairs] + [bits(0.0)] * 24


def test_the_coldfire_toggle_is_scoped_to_the_sample_machines_src_page():
    """source: the key is ours only with FUNC held, on a sample machine's SRC page and nothing over it"""
    src = (ROOT / "csrc/sampler/rec.c").read_text()
    here = src[src.index("static int st_toggle_here(void)"):src.index("static void st_toggle(int track)")]
    for need in ("SAMP_MACHINE(SOUND_TYPE(track))", "!rec_overlay", "!smp_fb_open", "!smp_lst_open", "!slc_visible()",
                 "!tn_visible()", "!smp_question_up()", "smp_src_on_screen(track)"):
        assert need in here, need
    hook = src[src.index("if (it[0] == IT_KEY && code == K_ENC_A + 3) {"):]
    hook = hook[:hook.index("if (it[0] == IT_KEY && !down && code == rpt_code)")]
    assert "smp_func_held" in hook and "st_toggle_here()" in hook and "F_REPEAT" in hook

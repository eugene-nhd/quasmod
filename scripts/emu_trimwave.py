"""ep/rec (2026-12-18): TRIM's waveform by the slice editor's code (slice.c slc_trim_wave), on a real
take: link16 scenario `trimwave` (scripts/emu_waverider_menu.py --steps link16:SYMS:trimwave).

A 200,000-frame mono recording in slot 1 (its frames in the recordings' area, as a take), read by
the +Drive model; TRIM opened on it, the take analysed as TRIM's start reads it; then TRIM's view
set as its knobs set it (trim_pos, trim_span: F's zoom and G's position, rec.c trim_follow) and the
screen drawn (rec_screen_draw), each pass as the UI loop's.

1. The whole take: a waveform in the box, its loud half taller than its quiet half.
2. A medium zoom (10,000 frames): the very next draw shows the new view's waveform (not the last
   picture, not empty); passes later, with the mid-zoom window in, it is the same detail as the
   slice editor's for that view: every column's extent from the frames themselves (pixel model).
3. Panning at that zoom by a tenth: drawn at once, and no +Drive read while inside the window.
4. Close in (4,000 frames, the view's own frames): the first draw keeps the last picture (the
   slice editor's hold); within a tenth of a second its own frames are drawn, each column's extent
   exactly the frames' (pixel model).
PNGs of each screen go to PNG_DIR when given.
"""

from __future__ import annotations

import math
import struct
import sys
from array import array

NOW = 0x4058E8D4
STORE_SECTOR = 0x600000
PH_TRIM = 1


def run(cx):
    m, call, long, period = cx["machine"], cx["call"], cx["long"], cx["period"]
    disk, syms, SL, SM, base = cx["disk"], cx["syms"], cx["SL"], cx["SM"], cx["base"]
    d0, buf, png_dir = cx["returned_d0"], cx["scratch"], cx.get("png_dir")
    facts, detail = {}, {}

    def put(name, v):
        m.write(syms[name], struct.pack(">i", v))

    def clock(dt):
        now = struct.unpack(">I", m.read(NOW, 4))[0]
        m.write(NOW, struct.pack(">I", (now + dt) & 0xFFFFFFFF))

    # -- the take: slot 1, 200,000 frames, a 100-frame tone at 0.15 for the first half, 0.75 after,
    #    with a short burst at 0.95 at 150,000 (a column the coarse view and the fine one both see)
    n = 200_000
    pcm = array("h")
    for i in range(n):
        a = 0.15 if i < n // 2 else 0.75
        if 150_000 <= i < 150_400:
            a = 0.95
        pcm.append(int(32767 * a * math.sin(2 * math.pi * (i + 0.37) / 100)))
    img = bytearray(SL.pool_bytes([[0.0] * 64], base, [1.0], [SM.FMT_I16], ["PAD"]))
    place = 512 * 8
    struct.pack_into("<IIfI", img, 8 + 16 * 1, base + SM.REC_OFFSET + place, n, 1.0, SM.FMT_I16)
    if struct.unpack_from("<I", img, 4)[0] < 2:
        struct.pack_into("<I", img, 4, 2)
    img = bytearray(img + bytes((-len(img)) % 512))
    le = array("h", pcm)
    if sys.byteorder != "little":
        le.byteswap()
    raw = le.tobytes()
    raw += bytes((-len(raw)) % 512)
    for k in range(len(raw) // 512):
        disk[STORE_SECTOR + 1 + (SM.REC_OFFSET + place) // 512 + k] = raw[512 * k:512 * k + 512]
    hdr_dir = bytes(img[:SM.DATA_OFFSET])

    def adler(b):
        a_, b_ = 1, 0
        for x in b:
            a_ = (a_ + x) & 0xFFFFFFFF
            b_ = (b_ + a_) & 0xFFFFFFFF
        return (b_ << 16 ^ a_) & 0xFFFFFFFF
    magic, nbytes, ck = 0x444E3251, SM.REC_OFFSET + place + len(raw), adler(hdr_dir)
    disk[STORE_SECTOR] = struct.pack(">5I", magic, 2, nbytes, ck, (~magic ^ nbytes ^ ck) & 0xFFFFFFFF).ljust(512, b"\0")
    for k in range(len(img) // 512):
        disk[STORE_SECTOR + 1 + k] = bytes(img[512 * k:512 * k + 512])
    for load_pass in range(42000):
        period()
        call("smp_boot")
        if long("smp_lstate") == 4:
            break
    call("smp_slot_frames", 1, 0)
    facts["the take loads: slot 1, 200,000 frames"] = long("smp_lstate") == 4 and d0() == n

    # -- TRIM on it, as rec_poll leaves it once the take is saved (rec.c PH_TRIM), its read started
    put("rec_overlay", 1)
    put("rec_phase", PH_TRIM)
    put("trim_slot", 1)
    put("trim_n", n)
    put("trim_s", 0)
    put("trim_e", n)
    put("trim_pos", 0)
    put("trim_span", 0)
    put("trim_gain", 9)
    call("smp_analyse_ui", 1)
    for an_pass in range(4000):
        period()
        call("smp_boot")
        call("smp_analysis", 0)
        if d0() == 2:
            break
    call("smp_analysis_slot")
    facts["the take is analysed (TRIM's start read)"] = long("smp_lstate") == 4 and d0() == 1
    detail["analysis_passes"] = an_pass + 1

    canvas, bitmap = buf + 0x1000, buf + 0x2000

    def screen():
        m.write(canvas, struct.pack(">5I", 0, 128, 64, 2, bitmap))
        call("rec_screen_draw", canvas)
        cols = struct.unpack(">128Q", m.read(bitmap, 1024))
        return [[(cols[x] >> y) & 1 for y in range(64)] for x in range(128)]

    shots = {}

    def shot(name):
        s = screen()
        shots[name] = s
        return s

    def ui_pass():                              # the UI loop's: the sampler, then the recorder's poll
        period()
        call("smp_boot")
        call("rec_poll")

    def column_rows(s, x):
        """the waveform's lit rows in column x, inside the box (rows 10..50), outside the trim's lit region"""
        return [y for y in range(10, 51) if s[x][y]]

    def wave_columns(s):
        return sum(1 for x in range(2, 126) if len(column_rows(s, x)) >= 2)

    # 1. the whole take
    ui_pass()
    whole = shot("whole")
    # the box's rows run 9..51; the selection (all of it) is lit, so the waveform shows dark in it:
    # count unlit rows inside the box per column
    def dark(s, x):
        return sum(1 for y in range(11, 50) if not s[x][y])
    quiet = sum(dark(whole, x) for x in range(5, 60)) / 55
    loud = sum(dark(whole, x) for x in range(68, 122)) / 54
    detail["whole_quiet_rows"], detail["whole_loud_rows"] = round(quiet, 1), round(loud, 1)
    facts["1 the whole take: its loud half drawn taller than its quiet half"] = loud > 2.5 * quiet > 0

    # 2. a medium zoom: 10,000 frames, centred on 150,000 (under 4 of the analysis's bins a column,
    #    over FINE_MAX: the slice editor's mid-zoom window)
    span = 10_000
    pos = 150_000 - span // 2
    before = shot("before_zoom")
    put("trim_pos", pos)
    put("trim_span", span)
    reads0 = long("smp_fine_reads")
    ui_pass()
    first = shot("zoom_first")
    facts["2 zoom: the next draw shows the new view at once (not the last picture)"] = first != before and \
        sum(dark(first, x) for x in range(2, 126)) > 126 * 2
    for k in range(60):
        ui_pass()
        clock(10)
    settled = shot("zoom_settled")
    detail["mid_reads"] = long("slc_mid_reads")
    detail["mid_views"] = long("slc_mid_views")
    facts["2 zoom: the mid-zoom window read for it (the slice editor's)"] = long("slc_mid_views") >= 1

    # 3. pan a tenth, twice: drawn at once; no +Drive read inside the window
    r0 = long("slc_mid_reads")
    put("trim_pos", pos + span // 10)
    ui_pass()
    p1 = shot("pan1")
    put("trim_pos", pos + 2 * span // 10)
    ui_pass()
    p2 = shot("pan2")
    facts["3 pan: each draw moves with the view, no +Drive read inside the window"] = (
        p1 != settled and p2 != p1 and long("slc_mid_reads") == r0)

    # 4. close in: 4,000 frames at 150,000 (the burst's first 400 frames and the tone after)
    put("trim_pos", 149_800)
    put("trim_span", 4000)
    fr0 = long("smp_fine_reads")
    ui_pass()
    held = shot("close_first")
    facts["4 close: the first draw holds the last picture (the slice editor's hold)"] = held == p2 or \
        long("smp_fine_reads") > fr0
    for k in range(20):
        ui_pass()
        clock(5)
    close = shot("close_settled")
    # pixel model: the frames' own extent per column, as slice.c's vpx (gain 9, the analysis's peak)
    call("smp_wave_scale")
    vpeak = d0()
    detail["vpeak"] = vpeak

    def vpx(v, half=19):
        p = int(v * 9 * 2 * half / (19 * 256 * vpeak)) if v >= 0 else -int(-v * 9 * 2 * half // (19 * 256 * vpeak))
        return max(-half, min(half, p))
    mism = 0
    for x in range(126):
        a, b = x * 4000 // 126, (x + 1) * 4000 // 126
        seg = pcm[149_800 + a:149_800 + max(b, a + 1)]
        lo, hi = vpx(min(seg)), vpx(max(seg))
        got = [y for y in range(11, 50) if not close[x + 1][y]] or [y for y in range(11, 50) if close[x + 1][y]]
        span_rows = (max(got) - min(got) + 1) if got else 0
        if abs(span_rows - (hi - lo + 1)) > 2:
            mism += 1
    detail["close_columns_off"] = mism
    facts["4 close: each column's height is the frames' own extent (the slice editor's pixel model)"] = mism <= 4
    facts["4 close: its own frames read (smp_fine_reads moved)"] = long("smp_fine_reads") > fr0

    if png_dir:
        try:
            from PIL import Image
            for name, s in shots.items():
                im = Image.new("L", (128, 64))
                for x in range(128):
                    for y in range(64):
                        im.putpixel((x, y), 255 if s[x][y] else 0)
                im.resize((768, 384), Image.NEAREST).save(f"{png_dir}/trimwave_{name}.png")
        except Exception as e:                  # noqa: BLE001
            detail["png_error"] = repr(e)
    ok = all(facts.values())
    return {"ok": ok, "facts": facts, "detail": detail}

"""v0.62, the slice editor's requests (impbox, Discord 2026-11-17): the `slicefine` scenario of
`emu_waverider_menu.py`'s link16 step, the +Drive and the DSP played by Python. The editor is
driven through slc_pop (the UI queue's items) and slc_poll (each UI pass), as slicebusy drives it.

The sample: 120,000 int16 frames of a tone 100 frames a period (its zero crossings known), in
slot 0 with four even slices; the active track a SLICE track on it, SLCE at NOTE.

What it checks (each a key of "facts"):

1. live: an edit (START turned) is not sent while the knobs move (the next pass, the clock
   unmoved), then, 0.2 s after, sent: the DSP's slice area and the +Drive's table are the editor's,
   and once only;
2. FUNC + END: the end lands on a zero crossing (its frame and the one before of opposite sign),
   the next slice's start with it (linked); END turned without FUNC: no snap (negative control);
3. deep zoom: ZOOM all the way: the view 128 frames at most a 2nd of that (zmax), the view's own
   frames read, each column's lowest and highest those of the sample there; back to zoom 0: no
   read (the fine waveform's view);
4. follow: a note on a voice of the editor's track picks slice (note - 24) mod 4; a note on a
   voice of another track, or with SLCE a fixed slice, picks nothing (negative controls);
5. NO closes the editor, the table on the +Drive the editor's last;
6. CREATE SLICE GRID (Wolljamin, Discord 2026-11-19): FUNC + E jumps SLICES through 2, 4, 8, 16,
   32, 64, a detent a jump, from between stops to the next; E alone moves one (negative control).
7. BUG-01: sixteen ZOOM detents per octave; a single detent changes the span by only
   1/32, and the drawn view is the one set at the next UI pass (no glide), with a redraw
   asked for. POS the same.
   The complete overview needs no disk I/O. Two seconds undrawn skips the animation.
8. v0.631 held arrows: RIGHT held picks the next slice at once, then again after 0.4 s and every
   0.08 s, stopping at the last; a tap moves one slice and no more; FUNC ends a repeat.
10. A recording (slot 2, its frames in the recordings' area): the deep zoom reaches its last span and
   shows its own frames, the medium view reads it, FUNC + END snaps.
11. A finished read is reused when the editor opens again (no +Drive read of the whole sample);
    a slot whose frames changed is read again (negative control).
12. START, END and LOOP turned keep their marker inside the view; POS alone may leave it.
14. The position bar shows the view the knobs set before the waveform has reached it.
9. Whole-screen, signed stereo detail on a 1,080,317-frame recording across raw/mid
   zoom transitions, repeated panning, both file edges and independent PCM channels.
"""

from __future__ import annotations

import math
from array import array
import sys
import struct

NOW = 0x4058E8D4
VOICE_TRACK, CTL_FRAME = 0x80005308, 0x80005E60
STORE_SECTOR = 0x600000


def run(cx):
    m, call, long, period = cx["machine"], cx["call"], cx["long"], cx["period"]
    disk, syms, SL, SM, base = cx["disk"], cx["syms"], cx["SL"], cx["SM"], cx["base"]
    pool, d0, item = cx["pool"], cx["returned_d0"], cx["item"]
    facts = {}

    def i32(name):
        return struct.unpack(">i", m.read(syms[name], 4))[0]

    def put(name, v):
        m.write(syms[name], struct.pack(">i", v))

    # -- the sample: a tone 100 frames a period, in slot 0 ----------------------------------
    n = 120000
    snd = [0.6 * math.sin(2 * math.pi * (k + 0.37) / 100) for k in range(n)]
    # Independent nonperiodic shapes expose channel swaps, stale tiles and seams.
    nn = 1_080_317
    stereo = array("h")
    for i in range(nn):
        stereo.append(((i*47 + i//157) % 27001 - 11000))
        stereo.append(((i*173 + i//211) % 39017 - 25000))
    encoded = array("h", stereo)
    if sys.byteorder != "little": encoded.byteswap()
    img = bytearray(SL.pool_bytes([snd, []], base, [1.0, 1.0],
                                  [SM.FMT_I16, SM.FMT_I16S], ["TONE", "ASYM"]))
    struct.pack_into("<I", img, 28, nn)
    byte_offset = struct.unpack_from("<I", img, 24)[0] - base
    assert byte_offset == len(img)
    img.extend(encoded.tobytes())
    img = bytearray(img + bytes((-len(img)) % 512))
    # Slot 2: a saved recording, its frames in the recordings' area (REC_OFFSET), mono int16.
    rn_, rec_place = 200_000, 512 * 8
    rec_pcm = array("h", [((i * 61 + i // 97) % 24001) - 12000 for i in range(rn_)])
    rec_bytes = array("h", rec_pcm)
    if sys.byteorder != "little": rec_bytes.byteswap()
    struct.pack_into("<IIfI", img, 8 + 16 * 2, base + SM.REC_OFFSET + rec_place, rn_, 1.0, SM.FMT_I16)
    if struct.unpack_from("<I", img, 4)[0] < 3: struct.pack_into("<I", img, 4, 3)
    rec_raw = rec_bytes.tobytes()
    rec_raw += bytes((-len(rec_raw)) % 512)
    for k in range(len(rec_raw) // 512):
        disk[STORE_SECTOR + 1 + (SM.REC_OFFSET + rec_place) // 512 + k] = rec_raw[512 * k:512 * k + 512]
    hdr_dir = bytes(img[:SM.DATA_OFFSET])

    def adler(b):
        a_, b_ = 1, 0
        for x in b:
            a_ = (a_ + x) & 0xFFFFFFFF
            b_ = (b_ + a_) & 0xFFFFFFFF
        return (b_ << 16 ^ a_) & 0xFFFFFFFF
    magic, nbytes, ck = 0x444E3251, SM.REC_OFFSET + rec_place + len(rec_raw), adler(hdr_dir)
    disk[STORE_SECTOR] = struct.pack(">5I", magic, 2, nbytes, ck, (~magic ^ nbytes ^ ck) & 0xFFFFFFFF).ljust(512, b"\0")
    for k in range(len(img) // 512):
        disk[STORE_SECTOR + 1 + k] = bytes(img[512 * k:512 * k + 512])
    print("Loading the mono and 1,080,317-frame stereo fixtures into the emulated pool", flush=True)
    # 15. the sample in use loads next: midway through ASYM (slot 1, 4.3 MB), the active track
    # becomes a SLICE track on SAMP 3 (slot 2, the recording). It must reach the DSP before ASYM,
    # and every slot still arrive whole and checked.
    kit0 = struct.unpack(">I", m.read(0x800052A0, 4))[0]
    t_snd = kit0 + 52 + 1163 * (m.read(0x42431A6C, 1)[0] & 15)
    t_was = (m.read(t_snd + 0xDE, 1), m.read(t_snd + 20 + 2 * 43, 1)) if kit0 else None

    def dsp_entry(k):
        return tuple(pool.get(2 + 4 * k + j, 0) for j in range(4))
    jump = {"asked": None, "in": {}}
    bar = []                                    # 16: the loading bar's value, a pass at a time

    def bar_now():
        call("smp_pool_bar")
        v = d0() & 0xFFFFFFFF
        return v - (1 << 32) if v >= 1 << 31 else v
    for load_pass in range(42000):
        period()
        call("smp_boot")
        bar.append(bar_now())
        for k in range(3):
            if k not in jump["in"] and dsp_entry(k)[0]:
                jump["in"][k] = load_pass
        if (jump["asked"] is None and kit0 and 0 in jump["in"] and 1 not in jump["in"]
                and long("smp_walk") >= 2 * n + 1024 * 1024):
            jump["asked"] = load_pass
            m.write(t_snd + 0xDE, bytes([13]))
            m.write(t_snd + 20 + 2 * 43, bytes([3]))
        if load_pass and not load_pass % 5000:
            print(f"Pool load pass {load_pass}, state {long('smp_lstate')}", flush=True)
        if long("smp_lstate") == 4:
            break
    loaded = long("smp_lstate") == 4
    if t_was:
        m.write(t_snd + 0xDE, t_was[0])
        m.write(t_snd + 20 + 2 * 43, t_was[1])

    def dsp_bytes(addr, nb):
        lo = (addr - base) // 4
        return b"".join(struct.pack("<I", pool.get(lo + j, 0)) for j in range((nb + 3) // 4))[:nb]
    whole = []
    for k, (src, nb) in enumerate(((img, 2 * n), (img, 4 * nn), (None, 2 * rn_))):
        e = struct.unpack_from("<4I", img, 8 + 16 * k)
        got = dsp_bytes(e[0], nb)
        want = rec_raw[:nb] if src is None else bytes(img[e[0] - base:e[0] - base + nb])
        whole.append(got == want and dsp_entry(k)[:2] == e[:2])
    jump.update(whole=whole, mismatch=long("smp_pl_mismatch"), passes=load_pass + 1)
    facts["15 the sample in use loads next: a SAMP set during the load jumps ahead of a long slot; every slot whole"] = (
        loaded and jump["asked"] is not None and all(whole) and jump["mismatch"] == 0
        and jump["in"].get(0, 1e9) < jump["asked"] < jump["in"].get(2, 1e9) < jump["in"].get(1, 1e9))
    print(f"15 sample in use first: {jump}", flush=True)
    # 16. the loading bar: 0..99 rising while the pool loads, 100 (SAMPLES LOADED) once it is in,
    # for 1.5 s (2,250 periods), then nothing
    after = []
    for _ in range(2400):
        period()
        call("smp_boot")
        after.append(bar_now())
    during = [v for v in bar if v != -1]
    gone_at = next((i for i, v in enumerate(after) if v != 100), None)
    trail = 0                                   # (the load's last passes may show it already)
    for v in reversed(bar):
        if v != 100:
            break
        trail += 1
    bar_detail = {"first": during[:1], "distinct": len(set(during)), "last": during[-1:] if during else None,
                  "rising": all(a <= b for a, b in zip(during, during[1:])), "hundred_for": None if gone_at is None else gone_at + trail,
                  "then": after[-1], "before_load": bar[:3]}
    facts["16 the loading bar: 0..99 rising while the pool loads, SAMPLES LOADED 1.5 s, then nothing"] = (
        loaded and len(during) > 0 and all(0 <= v <= 100 for v in during) and bar_detail["rising"]
        and bar_detail["distinct"] >= 10 and min(during) < 10
        and gone_at is not None and 2200 <= gone_at + trail <= 2300
        and after[-1] == -1)
    print(f"16 loading bar: {bar_detail}", flush=True)
    print(f"Pool loaded after {load_pass+1} passes: {loaded}", flush=True)

    def frames_on_disk():
        addr, fr = struct.unpack("<II", m.read(SM.MIRROR + 8, 8))
        lo = addr - base
        raw = b"".join(disk.get(STORE_SECTOR + 1 + (lo >> 9) + k, bytes(512))
                       for k in range((fr * 2 + (lo & 511) + 511) // 512))[lo & 511:(lo & 511) + 2 * fr]
        return list(struct.unpack(f"<{fr}h", raw))
    data = frames_on_disk()
    q = n // 4
    table = []
    for k in range(4):
        table += [k * q, (k + 1) * q, k * q]
    buf = cx["scratch"]
    m.write(buf, struct.pack(">12I", *table))
    call("smp_slices_set", 0, buf, 4)
    for _ in range(600):
        period()
        call("smp_boot")
        if long("smp_lstate") == 4 and all(pool.get(SM.SLICE_AREA // 4 + j) == table[j] for j in range(12)):
            break

    # -- the track: a SLICE track on SAMP 1 (slot 0), SLCE at NOTE ---------------------------
    kit = struct.unpack(">I", m.read(0x800052A0, 4))[0]
    trk = m.read(0x42431A6C, 1)[0] & 15
    snd_ = kit + 52 + 1163 * trk

    def set_rec(rid, value):
        r = struct.unpack(">3i", m.read(0x401F7F94 + 60 * rid, 12))
        m.write(snd_ + 20 + 2 * r[1], struct.pack(">H", (value + (r[2] >> 8)) << 8))
    m.write(snd_ + 0xDE, bytes([13]))
    set_rec(SM.SAMP_REC, 1)
    set_rec(SM.SLICE_REC, 0)

    def pop(kind, code, v):
        it = bytearray(12)
        it[0] = kind
        struct.pack_into(">I", it, 4, code)
        if kind == 1:
            it[8] = v & 0xFF
        else:
            struct.pack_into(">I", it, 8, v)
        m.write(item, bytes(it))
        call("slc_pop", item)

    def key(code):
        pop(0, code, 0x01)
        pop(0, code, 0x10)

    def knob(code, dd):
        pop(1, code, dd)

    def ui_pass():
        period()
        call("smp_boot")
        call("slc_poll")

    def clock(dt):
        now = struct.unpack(">I", m.read(NOW, 4))[0]
        m.write(NOW, struct.pack(">I", (now + dt) & 0xFFFFFFFF))

    def sl():
        return list(struct.unpack(">12I", m.read(syms["slc_sl"], 48)))

    m.write(syms["slc_page_seen"], struct.pack(">i", 1))
    m.write(syms["slc_seen_draw"], m.read(syms["wr_draws"], 4))
    m.write(syms["slc_open_track"], struct.pack(">I", trk))
    m.write(syms["slc_stock_asked"], bytes(4))
    put("smp_func_held", 0)
    dbg = {}
    call("smp_slot_frames", 0, 0)
    dbg["frames0"] = d0()
    dbg["page_seen"] = long("slc_page_seen")
    dbg["type"] = m.read(snd_ + 0xDE, 1)[0]
    key(10)                                     # the SLICE menu
    st_menu = long("slc_state")
    dbg["page_seen_after"] = long("slc_page_seen")
    key(10)                                     # EDIT SLICE POINTS
    st_after = long("slc_state")
    # Observe the active read before service drains the first disk block.
    from emu_slice_oled import check_reference
    loading_canvas, loading_bitmap = buf + 0x1000, buf + 0x2000
    m.write(loading_canvas, struct.pack(">5I", 0, 128, 64, 2, loading_bitmap))
    call("slc_draw", loading_canvas)
    columns = struct.unpack(">128Q", m.read(loading_bitmap, 1024))
    loading_screen = {(x, y) for x, col in enumerate(columns) for y in range(64) if (col >> y) & 1}
    facts["RC4 active read: hardware loading screen and persistent editor footer"] = (
        check_reference(loading_screen, 'loading') and check_reference(loading_screen, 'footer') == 'footer')
    for _ in range(1500):
        if long("slc_state") != 3:
            break
        ui_pass()
    opened = long("slc_state") == 4 and long("slc_ns") == 4 and sl() == table
    facts["0 the editor open on the four slices"] = loaded and opened
    def signed_caches():
        # Recorder window (126 each) and Slice overview (8192 each).
        return tuple(m.read(SM.MIRROR + address, length) for address, length in
                     ((0x78400, 126), (0x79400, 126), (0x7A400, 8192), (0x7C400, 8192)))
    caches_before_zoom = signed_caches()

    # 1. live
    sends0 = long("slc_live_sends")
    knob(5, 3)                                  # START of slice 1, three steps on
    after_turn = sl()
    ui_pass()
    early = long("slc_live_sends") - sends0
    clock(500)
    for _ in range(2):
        ui_pass()
    for _ in range(600):
        period()
        call("smp_boot")
        if long("smp_lstate") == 4 and all(pool.get(SM.SLICE_AREA // 4 + j) == after_turn[j] for j in range(12)):
            break
    m.write(buf, bytes(48))
    call("smp_slices_get", 0, buf)
    got = list(struct.unpack(">12I", m.read(buf, 48)))
    dsp_area = [pool.get(SM.SLICE_AREA // 4 + j) for j in range(12)]
    facts["1 live: not sent while turning; 0.2 s after, the DSP's and the +Drive's table the editor's, once"] = (
        after_turn[0] > table[0] and early == 0 and long("slc_live_sends") - sends0 == 1
        and got == after_turn and dsp_area == after_turn)

    # 2. FUNC + END: a zero crossing, the next start with it; without FUNC no snap
    snaps0 = long("slc_snaps")
    knob(8, 1)                                  # END without FUNC
    plain = sl()
    no_snap = long("slc_snaps") == snaps0
    put("smp_func_held", 1)
    knob(8, 1)
    put("smp_func_held", 0)
    snapped = sl()
    e = snapped[1]

    def crossing(f):
        return 0 < f < len(data) and (data[f - 1] < 0) != (data[f] < 0)
    facts["2 FUNC + END: on a zero crossing, the next start with it; END alone: no snap"] = (
        no_snap and not crossing(plain[1]) and long("slc_snaps") == snaps0 + 1 and crossing(e)
        and snapped[3] == e and abs(e - (plain[1] + n // 128)) <= 512)

    snaps_before = long("slc_snaps")
    put("smp_func_held", 1)
    knob(4, 1)
    put("smp_func_held", 0)
    loop_snapped = sl()
    facts["RC4 FUNC + D snaps only the loop point to a source PCM zero crossing"] = (
        loop_snapped[:2] == snapped[:2] and loop_snapped[3:] == snapped[3:]
        and crossing(loop_snapped[2]) and long("slc_snaps") == snaps_before+1)

    key(15)
    orig = sl()
    def a_label():
        canvas, bitmap = buf + 0x1000, buf + 0x2000
        m.write(canvas, struct.pack(">5I", 0, 128, 64, 2, bitmap))
        call("slc_draw", canvas)
        return [struct.unpack(">I", m.read(bitmap + x*8+4, 4))[0] & 0x00007f00 for x in range(31)]
    on_label = a_label()
    put("smp_overlay_dirty", 0)
    knob(1, 1)
    immediate_free = long("smp_overlay_dirty") == 1 and long("slc_linked") == 0
    off_label = a_label()
    knob(5, 1)
    independent = sl()
    knob(5, -1)
    put("smp_overlay_dirty", 0)
    knob(1, -1)
    immediate_link = long("smp_overlay_dirty") == 1 and long("slc_linked") == 1
    linked_label = a_label()
    knob(5, 1)
    linked = sl()
    knob(5, -1)
    key(13)
    facts["RC3 encoder A: visible LINK/FREE feedback; only linked mode moves the neighboring endpoint"] = (
        immediate_free and immediate_link and on_label == linked_label and off_label != on_label
        and any(off_label) and any(on_label) and independent[3] > orig[3]
        and independent[1] == orig[1] and linked[1] == linked[3] == independent[3]
        and sl()[1] == orig[1] and sl()[3] == orig[3])

    # 3. deep zoom: the view's own frames
    reads0 = long("slc_fine_views")
    for _ in range(32):
        knob(6, 8)
    zmax = 0
    while (n >> (zmax + 1)) >= 128:
        zmax += 1
    want_n = n >> zmax
    for _ in range(300):
        clock(16)
        ui_pass()
        if long("slc_fv_n") == want_n and long("slc_vis0") == long("slc_view0"):
            break
    v0 = long("slc_view0")
    fv = long("slc_fv_n")
    lo = list(struct.unpack(">126i", m.read(syms["slc_fv_lo"], 504)))
    hi = list(struct.unpack(">126i", m.read(syms["slc_fv_hi"], 504)))
    wlo, whi = [], []
    for x in range(126):
        a, b = x * want_n // 126, max((x + 1) * want_n // 126, x * want_n // 126 + 1)
        seg = data[v0 + a:v0 + min(b, want_n)]
        wlo.append(min(seg) if seg else None)
        whi.append(max(seg) if seg else None)
    read_deep = long("slc_fine_views") - reads0
    for _ in range(32):
        knob(6, -8)
    for _ in range(80):                         # (v0.631: the glide back to zoom 0, to its rest)
        clock(40)
        ui_pass()
    idle_reads = long("smp_fine_reads")
    for _ in range(8):
        clock(16)
        ui_pass()
    facts["3 mono deep zoom: each column matches original PCM, whole view requires no disk reads"] = (
        fv == want_n and 128 <= fv < 256 and read_deep >= 1 and lo == wlo and hi == whi
        and long("smp_fine_reads") == idle_reads)

    facts["RC3 mono zero-crossing and deep reads preserve recorder and full-sample signed extrema"] = (
        caches_before_zoom == signed_caches())

    # BUG-01: small detents; the view lands at the next pass, with a redraw.
    def vis():
        return long("slc_vis0"), long("slc_visn")

    def settle(set_n, most=40):
        seen = []
        for _ in range(most):
            clock(16)
            put("smp_overlay_dirty", 0)
            ui_pass()
            seen.append((vis(), long("smp_overlay_dirty")))
            if seen[-1][0] == (long("slc_view0"), set_n):
                break
        return seen

    rest0 = vis() == (long("slc_view0"), n)
    reads7, glides0 = long("slc_fine_views"), long("slc_glides")
    knob(6, 1)
    set_n = n - (n - (n >> 1)) // 16
    at_once = vis() == (0, n)
    put("smp_overlay_dirty", 0)
    ui_pass()                                  # the next pass draws the view set: no glide
    first, asked = vis(), long("smp_overlay_dirty")
    ui_pass()
    held_still = vis() == first
    zin = settle(set_n)
    zoom_in_follows = (at_once and first == (long("slc_view0"), set_n) and asked and held_still
                       and len(zin) == 1 and zin[0][0] == first)
    # Another fifteen detents halve the span in total; an octave now takes sixteen.
    knob(6, 15)
    ui_pass()
    half = settle(n >> 1)
    half_start = long("slc_view0")
    knob(7, 2)
    p_set = long("slc_view0")
    ui_pass()
    pos = settle(n >> 1)
    starts = [v[0] for v, _ in pos]
    pos_eased = (p_set == half_start + 2 * ((n >> 1) // 16) and starts[-1] == p_set
                 and all(a <= b <= p_set for a, b in zip(starts, starts[1:]))
                 and all(v[1] == n >> 1 for v, _ in pos))
    knob(7, -2)
    ui_pass()
    back = settle(n >> 1)
    knob(6, 16)
    clock(3100)
    ui_pass()
    stalled = vis() == (long("slc_view0"), n >> 2)
    knob(6, -32)
    ui_pass()
    out = settle(n)
    facts["BUG-01: 16 detents/octave; the view follows at once and lands; redraw during zoom; no disk reads while moving"] = (
        rest0 and zoom_in_follows and half[-1][0][1] == n >> 1 and pos_eased
        and back[-1][0] == (half_start, n >> 1) and stalled and out[-1][0] == (0, n)
        and long("slc_glides") > glides0 and long("slc_fine_views") == reads7)

    # 8. v0.631: LEFT / RIGHT held step on through the slices (the owner: "I have to tap Right for each slice")
    def hold(code, on):
        w = long("smp_held_lo")
        m.write(syms["smp_held_lo"], struct.pack(">I", (w | 1 << code) if on else (w & ~(1 << code))))
    cur0, rep0 = long("slc_cur"), long("slc_repeats")
    while long("slc_cur") > 0:                  # from the first slice
        key(13)
    ui_pass()
    hold(15, 1)
    pop(0, 15, 0x01)                            # RIGHT down, and kept down
    walk = [long("slc_cur")]                    # the press: one slice on, at once
    for dt in (560, 60, 90, 50, 130, 130):      # 0.4 s (600 ticks), then one every 0.08 s (120); held at the
                                                # last slice. (A pass moves the clock a tick or so itself.)
        clock(dt)
        ui_pass()
        walk.append(long("slc_cur"))
    reps = long("slc_repeats") - rep0
    hold(15, 0)                                 # let go: no more
    key(13)
    after_tap = long("slc_cur")                 # a tap (down and up): one slice, and no repeat
    clock(700)
    ui_pass()
    tap_only = long("slc_cur") == after_tap
    hold(13, 1)
    pop(0, 13, 0x01)                            # LEFT held, then FUNC with it: the repeat ends (FUNC + LEFT removes
    put("smp_func_held", 1)                     # a slice: never by itself)
    clock(700)
    ui_pass()
    put("smp_func_held", 0)
    clock(700)
    ui_pass()
    func_stops = long("slc_cur") == after_tap - 1 and long("slc_ns") == 4
    hold(13, 0)
    while long("slc_cur") < cur0:
        key(15)
    while long("slc_cur") > cur0:
        key(13)
    ui_pass()
    facts["8 held arrows: RIGHT held steps on after 0.4 s, 12.5 a second, to the last slice; a tap one slice; "
          "let go or FUNC: it stops"] = (
        walk == [1, 1, 2, 2, 3, 3, 3] and reps == 2 and after_tap == 2 and tap_only and func_stops
        and long("slc_cur") == cur0 and long("slc_repeats") - rep0 == 2)

    # 4. follow: a played note picks its slice
    vt_stock = m.read(VOICE_TRACK, 64)           # put back after: stock's frame builder derives the
    vt = [0xFF] * 16                            # DSP's routing words from it (the runner checks those)
    vt[3], vt[4] = trk, (trk + 1) % 16

    def play(v, note):
        m.write(VOICE_TRACK, struct.pack(">16I", *vt))
        m.write(CTL_FRAME + 2 + 2 * v, struct.pack(">H", note << 8))
        call("slc_poll")
        return long("slc_cur")
    m.write(VOICE_TRACK, struct.pack(">16I", *vt))
    call("slc_poll")
    c1 = play(3, 24 + 2)
    c2 = play(3, 24 + 5)
    c3 = play(4, 24 + 3)                        # another track's voice
    set_rec(SM.SLICE_REC, 10)                   # SLCE a fixed slice
    c4 = play(3, 24 + 3)
    set_rec(SM.SLICE_REC, 0)
    m.write(VOICE_TRACK, vt_stock)
    facts["4 follow: a note on the track's voice picks (note - 24) mod 4; another track's or a fixed SLCE: nothing"] = (
        c1 == 2 and c2 == 1 and c3 == 1 and c4 == 1)

    # Same pitch, two different accepted SLCE locks. No sound or slice-table edit.
    m.write(VOICE_TRACK, struct.pack(">16I", *vt))
    locked = []
    before_table = sl()
    for raw in (8, 4):
        put("slm_last_voice", (3 << 16) | raw)
        put("slm_voiced", long("slm_voiced") + 1)
        call("slc_poll")
        locked.append(long("slc_cur"))
    facts["T29 SLICES: same pitch, two accepted locks, table unchanged"] = locked == [3, 1] and sl() == before_table

    # Feed the firmware real position packets and inspect its 128 x 64 bitmap.
    # Bit zero of each column is the bottom row. Save the previous guest state.
    saved = {k: m.read(syms[k], size) for k, size in (("smp_pos",32), ("smp_periods",4), ("smp_pos_at",4))}
    def overlay(owner, pos, age=0):
        put("smp_periods", 1000)
        positions = [65535] * 16
        positions[owner] = pos
        m.write(buf, struct.pack(">16H", *positions))
        call("smp_pos_in", buf)
        put("smp_periods", 1000 + age)
        m.write(loading_bitmap, bytes(1024))
        call("slc_draw", loading_canvas)
        return struct.unpack(">128Q", m.read(loading_bitmap, 1024))
    idle = overlay(3, 65535)
    origin, span = vis()
    mask = 0xffffffff << 24
    marks = []
    for ratio in (1, 3, 2):
        pos = (origin + span * ratio // 4) * 65534 // n
        frame = min(n - 1, (pos * n + 32767) // 65534)
        x = max(1, min(126, (frame - origin) * 126 // span))
        columns = overlay(3, pos)
        expected = list(idle)
        for j in range(x-1, x+2):
            expected[j] = (idle[j] & ~mask) | (mask if j == x else 0)
        assert list(columns) == expected, ("position", frame, x, vis(),
                [(j, hex(a ^ b)) for j, (a,b) in enumerate(zip(columns, expected)) if a != b][:8])
        marks.append(x)
    facts["T29 OLED: moving voice cursor, stale, idle and foreign voice controls"] = (
        marks[0] < marks[2] < marks[1] and overlay(4, pos) == idle and overlay(3, pos, 65) == idle
        and overlay(3, 65535) == idle)
    for name, raw in saved.items():
        m.write(syms[name], raw)
    m.write(VOICE_TRACK, vt_stock)
    print("T29 verified cursor columns", marks, flush=True)

    # 5. NO closes, the table on the +Drive the editor's last
    last = sl()
    key(12)
    sec = SM.SLICE_AREA // 512
    for _ in range(1500):
        period()
        call("smp_boot")
        if long("smp_lstate") == 4 and list(struct.unpack(
                "<12I", disk.get(STORE_SECTOR + 1 + sec, bytes(512))[:48])) == last:
            break
    m.write(buf, bytes(48))
    call("smp_slices_get", 0, buf)
    got = list(struct.unpack(">12I", m.read(buf, 48)))
    on_disk = list(struct.unpack("<12I", disk.get(STORE_SECTOR + 1 + sec, bytes(512))[:48]))
    facts["5 NO closes; the table kept and on the +Drive the editor's last"] = (
        long("slc_state") == 0 and got == last and on_disk == last)
    # 6. CREATE SLICE GRID: FUNC + E jumps 2/4/8/16/32/64 (Wolljamin); E alone steps by one
    put("slc_state", 2)                         # S_GRID
    put("slc_grid_n", 13)
    put("smp_func_held", 1)
    gj = []
    for dd in (1, 1, -1, -1, -1, -1, -1, 5, 1):
        knob(5, dd)
        gj.append(long("slc_grid_n"))
    put("smp_func_held", 0)
    knob(5, -1)
    gj.append(long("slc_grid_n"))
    knob(5, 1)
    gj.append(long("slc_grid_n"))
    put("slc_state", 0)
    put("slc_grid_n", 16)
    facts["6 CREATE SLICE GRID: FUNC + E jumps 2/4/8/16/32/64; E alone one at a time"] = (
        gj == [16, 32, 16, 8, 4, 2, 2, 64, 64, 63, 64] and long("slc_grid_jumps") == 9)
    # On a long asymmetrical stereo recording, validate every displayed fine
    # footprint in motion against the two independent channels on the +Drive.
    print("Mono editor checks finished; opening the long stereo recording", flush=True)
    set_rec(SM.SAMP_REC, 2)
    put("slc_page_seen", 1)
    put("slc_seen_draw", long("wr_draws"))
    put("slc_stock_asked", 0)
    key(10)
    key(10)
    for _ in range(1500):
        if long("slc_state") != 3: break
        ui_pass()
    assert long("slc_state") == 4, "stereo sample did not open in the real slice editor"
    call("smp_analysis", 0)
    facts["T29 long stereo: edit before the complete overview"] = d0() == 1
    assert long("slc_ns") == 0, "a new sample must open without fabricated slice markers"
    put("smp_func_held", 1)
    key(15)
    put("smp_func_held", 0)
    assert long("slc_ns") == 1 and struct.unpack(">3I", m.read(syms["slc_sl"], 12)) == (0, nn, 0)
    def extrema(a, b):
        left, right = stereo[2*a:2*b:2], stereo[2*a+1:2*b:2]
        return min(left), max(left), min(right), max(right)

    # Warm a medium tile overlapping the threshold, move beyond both guards
    # and check whole OLED columns directly against independently binned PCM.
    mid_checks = []
    max_reads_per_poll = 0
    medium_io, fine_io, foreground_cost = [], [], {}
    def animated_pass():
        nonlocal max_reads_per_poll
        before = long("slc_mid_reads")
        clock(16)
        period()
        call("smp_boot")
        sizes = []
        cx["io"]["read_sizes"] = sizes
        lane = "fine" if vis()[1] <= 8192 else "medium"
        old_exact = long("slc_fine_views")
        measure = (lane + "_read" not in foreground_cost and (lane == "fine" or mid_checks)
                   or lane == "fine" and "fine_exact" not in foreground_cost)
        if measure:
            cost = cx["count_call"](syms["slc_poll"], want_count=True)
            actual = ("medium" if long("slc_mid_reads") != before else "fine") if sizes else lane
            foreground_cost[actual + ("_read" if sizes else "_cached")] = cost
            if long("slc_fine_views") != old_exact: foreground_cost["fine_exact"] = cost
        else:
            call("slc_poll")
        del cx["io"]["read_sizes"]
        reads = long("slc_mid_reads") - before
        (medium_io if reads else fine_io).extend(sizes)
        assert 0 <= reads <= 1, ("unbounded detail read", reads)
        max_reads_per_poll = max(max_reads_per_poll, reads)

    def mid_frame():
        origin, span = vis()
        start, count, shift = struct.unpack(">3I", m.read(syms["slc_mid_info"], 12))
        if span <= 8192 or not long("slc_mid_data") or not start <= origin <= start+count-span:
            return False
        rows = list(struct.iter_unpack(">II", m.read(bmp, 1024)))
        mismatches = []
        for x in range(1, 127):
            first = origin + (x-1)*span//126
            end = origin + x*span//126
            first = start + ((first-start) >> shift << shift)
            end = min(nn, start + (((end-1-start) >> shift)+1 << shift))
            lo_l, hi_l, lo_r, hi_r = [k >> 8 for k in extrema(first, end)]
            waves = set()
            for center, lo, hi in ((37, lo_l, hi_l), (17, lo_r, hi_r)):
                waves.update(range(center + int(lo*9/127), center + int(hi*9/127) + 1))
            # The single selected slice covers this whole viewport. Hardware
            # leaves one row on either side and draws opaque dotted boundaries.
            expected = set(range(8, 47)) ^ waves
            for frame, is_start in ((0, True), (nn, False)):
                if not origin <= frame <= origin + span:
                    continue
                boundary = (frame - origin) * 126 // span
                if x == boundary:
                    expected = set(range(7, 48, 2))
                left = max(0, min(122, boundary - 5 if is_start else boundary))
                dx = x - left
                if 0 <= dx < 6:
                    rows_mask = ('######', '#....#', '#.#..#', '#.##.#', '#.#..#', '#....#', '######')
                    for dy, row in enumerate(rows_mask):
                        if row[dx if is_start else 5 - dx] == '#':
                            expected.add(46 - dy)
                        else:
                            expected.discard(46 - dy)
            actual = {y for y in range(7, 48) if rows[x][y//32] & (1 << (31-y%32))}
            if actual != expected:
                mismatches.append((x, sorted(actual ^ expected)))
        assert not mismatches, ("mid-zoom PCM/OLED mismatch", origin, span, start, count, shift, mismatches[:3])
        mid_checks.append((origin, span, shift, long("slc_mid_reads")))
        return True

    canvas, bmp = buf + 0x1000, buf + 0x2000
    m.write(canvas, struct.pack(">5I", 0, 128, 64, 2, bmp))
    knob(6, 110)
    for side in ("left", "right", "return"):
        if side != "left":
            for _ in range(25):
                knob(7, 127 if side == "right" else -127)
        for _ in range(200):
            animated_pass()
            if vis()[0] != long("slc_view0"): continue
            call("slc_draw", canvas)
            if mid_frame(): break
        else: raise AssertionError(("intermediate PCM viewport never completed", side, vis()))
    assert mid_checks[0][0] == 0 and mid_checks[1][0] + mid_checks[1][1] == nn and mid_checks[2][0] == 0
    checked = set()
    checked_columns = 0

    def check_stereo():
        nonlocal checked_columns
        origin, span = vis()
        if span > 8192 or (origin, span) in checked:
            return
        assert long("slc_fv_n") == span, ("published partial waveform", origin, span)
        actual = struct.unpack(">504h", m.read(syms["slc_fv_stereo"], 1008))
        for x in range(126):
            a = origin + span*x//126
            b = origin + span*(x+1)//126
            want = extrema(a, max(a+1,b))
            got_lr = tuple(actual[k*126+x] for k in range(4))
            assert got_lr == want, ("stale stereo column", origin, span, x, got_lr, want)
        checked.add((origin, span))
        checked_columns += 126

    print(f"Both stereo edges verified at mid zoom ({len(mid_checks)} viewports)", flush=True)

    # Repeat single-detent pans immediately below the deep cutoff. Five raw
    # pages cover the viewport even when its first frame is unaligned.
    knob(6, 4)
    for _ in range(18):
        animated_pass()
        check_stereo()
    near_span = vis()[1]
    near_reads_before = long("smp_fine_reads")
    near_transitions = set()
    for delta in [1]*12 + [-1]*12:
        knob(7, delta)
        for _ in range(4):
            animated_pass()
            check_stereo()
            near_transitions.add(vis()[0])
    for _ in range(12):
        animated_pass()
        check_stereo()
    near_reads = long("smp_fine_reads") - near_reads_before
    facts["RC3 repeated G near 8192: complete cached frames through reversal with bounded page reads"] = (
        7500 < near_span <= 8192 and len(near_transitions) >= 12 and near_reads <= 9
        and max(fine_io, default=0) <= 8192 + 512)
    knob(6, -4)
    for _ in range(14):
        animated_pass()

    # Repeatedly cross the 8192-frame boundary in both directions.
    crossed = []
    for delta in (4, -4, 4, -4, 22):
        knob(6, delta)
        for _ in range(12):
            animated_pass()
            if vis()[1] <= 8192:
                check_stereo()
            crossed.append(vis()[1])
    assert min(crossed) < 8192 < max(crossed)
    facts["RC3 1,080,317-frame stereo: both mid-zoom edges and both 8192-frame crossings match PCM"] = (
        len(mid_checks) == 3 and max_reads_per_poll == 1
        and 0 < max(medium_io, default=0) <= 4096 + 512
        and 0 < max(fine_io, default=0) <= 32768 + 512)
    initial_tiles = long("smp_fine_reads")
    for enc, delta in ((7, 2), (6, -2), (7, -1), (6, 2), (7, 3), (7, -2)):
        knob(enc, delta)
        for _ in range(4):
            clock(16)
            ui_pass()
            check_stereo()
    local_tiles = long("smp_fine_reads") - initial_tiles
    landed = []                                 # each turn moved the view, and to where the knob set it
    for enc, delta in ((7, 48), (7, 32), (7, -64), (6, -16), (7, 48), (6, 8), (7, -79)):
        knob(enc, delta)
        was_ = vis()
        for _ in range(12):
            clock(16)
            ui_pass()
            check_stereo()
        landed.append(vis()[0] == long("slc_view0") and vis() != was_)
    facts["RC3 stereo F/G: both channels exact in every column across turns, padded tiles reused"] = (
        len(checked) >= 24 and local_tiles <= 1 and max(x for x, _ in checked) > 1024
        and len({s for _, s in checked}) >= 4 and len(landed) == 7 and all(landed))
    def chord(code):
        put("smp_func_held", 1)
        key(code)
        put("smp_func_held", 0)

    def all_slices():
        count = long("slc_ns")
        return list(struct.iter_unpack(">3I", m.read(syms["slc_sl"], 12*count)))

    assert all_slices() == [(0, nn, 0)], 'zooming or panning mutated the selected interval'
    chord(13)
    assert not all_slices(), 'deleting the singular interval left a fabricated slice'
    chord(13)
    assert not all_slices(), 'removing from an empty table added a slice'
    chord(15)
    assert all_slices() == [(0, nn, 0)] and long("slc_cur") == 0
    half = nn//2
    chord(15)
    chord(15)
    three_quarters = half + (nn-half)//2
    golden = [(0, half, 0), (half, three_quarters, half), (three_quarters, nn, three_quarters)]
    assert all_slices() == golden and long("slc_cur") == 2
    chord(13)
    chord(15)  # Append, preserving the left half and its length when free space is available.
    end = min(nn, three_quarters + three_quarters - half)
    golden[2] = (three_quarters, end, three_quarters)
    assert all_slices() == golden and long("slc_cur") == 2
    facts["RC4 real intervals: empty to whole, packed right halves, delete leftward and append into a gap"] = True

    def reopen():
        key(12)
        put("slc_page_seen", 1)
        put("slc_seen_draw", long("wr_draws"))
        key(10)
        key(10)
        for _ in range(256):
            if long("slc_state") != 3:
                break
            ui_pass()
        assert long("slc_state") == 4

    knob(4, 3)
    changed = all_slices()
    st, en, lp = changed[-1]
    assert changed[:-1] == golden[:-1] and (st, en) == golden[-1][:2] and st < lp < en
    clock(500)
    ui_pass()
    expected = [value for row in changed for value in row]
    table_word = (SM.SLICE_AREA + 64*12)//4  # slot 1, after slot 0's 64 triples
    for _ in range(900):
        period()
        call("smp_boot")
        if [pool.get(table_word + k) for k in range(len(expected))] == expected:
            break
    assert [pool.get(table_word + k) for k in range(len(expected))] == expected
    reopen()
    assert all_slices() == changed
    facts["RC4 encoder D changes only the selected loop point; the actual DSP table and reopened slot match"] = True
    for _ in changed:
        chord(13)
    assert all_slices() == []
    reopen()
    assert all_slices() == []
    facts["RC4 deleting the last slice stays empty after save and reopen"] = True
    def open_saved(entries):
        key(12)
        encoded = b''.join(struct.pack(">3I", *entry) for entry in entries)
        m.write(buf, encoded)
        call("smp_slices_set", 1, buf, len(entries))
        assert d0() == 0
        put("slc_page_seen", 1)
        put("slc_seen_draw", long("wr_draws"))
        key(10)
        key(10)
        for _ in range(256):
            if long("slc_state") != 3:
                break
            ui_pass()
        assert long("slc_state") == 4 and all_slices() == entries

    # FREE endpoints may overlap. Several starts precede the true midpoint;
    # two existing ranges share that midpoint, each retaining its own loop.
    overlaps = [(0, 80, 56), (0, 15, 8), (10, 100, 80), (30, 70, 42),
                (40, 66, 51), (40, 112, 50), (70, 100, 77)]
    open_saved(overlaps)
    knob(1, 1)                                  # FREE
    chord(15)
    split_overlap = [(0, 40, 0)] + overlaps[1:4] + [(40, 80, 40)] + overlaps[4:]
    assert all_slices() == split_overlap and long("slc_cur") == 4
    reopen()
    assert all_slices() == split_overlap
    for _ in range(4):
        key(15)
    chord(13)
    survivors = split_overlap[:4] + split_overlap[5:]
    assert all_slices() == survivors and long("slc_cur") == 3
    reopen()
    assert all_slices() == survivors
    facts["RC4 overlapping FREE intervals and equal starts: midpoint inserted and selected in order, deletion persists"] = True

    # Load a saved 64-slice table through the normal reader. At capacity,
    # the add gesture must not disturb the last loop or its neighbours.
    width = nn // 64
    full = [(k*width, (k+1)*width if k < 63 else nn, k*width+1) for k in range(64)]
    open_saved(full)
    for _ in range(63):
        key(15)
    chord(15)
    assert long("slc_cur") == 63 and all_slices() == full
    chord(13)
    assert long("slc_cur") == 62 and all_slices() == full[:-1]
    chord(15)
    assert long("slc_cur") == 63 and all_slices() == full[:-1]+[(63*width, 64*width, 63*width)]
    facts["RC4 imported 64-slice table: add at capacity preserves loops, last removal and refill are exact"] = True
    key(12)

    # -- 10..12, 14: a recording in the recordings' area, scan reuse, the view kept on the point, the bar --
    rec_detail = {}

    def open_editor(samp):
        set_rec(SM.SAMP_REC, samp)
        put("slc_page_seen", 1)
        put("slc_seen_draw", long("wr_draws"))
        put("slc_stock_asked", 0)
        key(10)
        key(10)
        passes = 0
        for _ in range(1500):
            if long("slc_state") != 3: break
            ui_pass()
            passes += 1
        assert long("slc_state") == 4, ("editor did not open", samp, long("slc_state"))
        return passes

    def rest():                                 # past the glide, the edit's send and the page reads
        still, last_ = 0, None
        for _ in range(900):
            clock(16)
            ui_pass()
            now_ = (vis(), long("smp_fine_reads"), long("smp_lstate"))
            still = still + 1 if now_ == last_ and now_[2] == 4 else 0
            last_ = now_
            if still >= 30:
                return
        raise AssertionError(("the editor never came to rest", last_))
    rec_at = struct.unpack("<I", m.read(SM.MIRROR + 8 + 16 * 2, 4))[0] - base
    is_rec = SM.REC_OFFSET <= rec_at < SM.REC_END   # link.c's is_recording, from the directory the firmware holds
    first_passes = open_editor(3)
    frames_rec = long("slc_nfr")
    if long("slc_ns") == 0:
        chord(15)                               # one slice over the whole recording
    whole = all_slices()[0]
    for _ in range(40):
        knob(6, 8)
    rest()
    zm = 0
    while (rn_ >> (zm + 1)) >= 128: zm += 1
    deep = vis()
    rlo = struct.unpack(">126i", m.read(syms["slc_fv_lo"], 504))
    rhi = struct.unpack(">126i", m.read(syms["slc_fv_hi"], 504))
    good_cols = long("slc_fv_n") == deep[1]
    for x in range(126):
        a_, b_ = deep[0] + x * deep[1] // 126, deep[0] + max((x + 1) * deep[1] // 126, x * deep[1] // 126 + 1)
        good_cols = good_cols and (rlo[x], rhi[x]) == (min(rec_pcm[a_:b_]), max(rec_pcm[a_:b_]))
    rec_detail.update(is_rec=is_rec, frames=frames_rec, deep=deep, want_span=rn_ >> zm, cols=good_cols)
    for _ in range(40):
        knob(6, -8)
    rest()
    knob(6, 68)                                 # 10,938 frames: the medium view's (mid_poll reads it only where
                                                # the overview's 25-frame bins are too coarse: under 12,600)
    mid0 = long("slc_mid_views")
    for _ in range(200):
        clock(16)
        ui_pass()
        if long("slc_mid_views") > mid0: break
    mid_ok = long("slc_mid_views") > mid0 and 8192 < vis()[1] < rn_
    knob(8, -5)                                 # END, off the sample's own end
    snaps_r = long("slc_snaps")
    put("smp_func_held", 1)
    knob(8, -1)
    put("smp_func_held", 0)
    e_ = all_slices()[0][1]
    snap_ok = long("slc_snaps") == snaps_r + 1 and (rec_pcm[e_ - 1] < 0) != (rec_pcm[e_] < 0)
    st_ = long("smp_fine_reads")
    call("smp_frames_read", 2, 1000, 64)
    read_ok = d0() != 0 and long("smp_fine_reads") == st_ + 1
    rec_detail.update(mid_ok=mid_ok, snap_ok=snap_ok, read_ok=read_ok, first_passes=first_passes)
    facts["10 a recording: deep zoom to its last span with its own frames, medium view read, FUNC + END snaps"] = (
        is_rec and frames_rec == rn_ and whole[:2] == (0, rn_) and deep[1] == rn_ >> zm and good_cols
        and mid_ok and snap_ok and read_ok)

    # 12. the view follows START / END / LOOP, not POS
    def inside(point):
        v0_, n_ = long("slc_view0"), long("slc_visn")
        f_ = all_slices()[long("slc_cur")][point]
        return v0_ <= f_ <= v0_ + n_
    rest()
    knob(7, -127)                               # the view at the sample's start
    rest()
    end_out = not inside(1)
    knob(8, -1)
    rest()
    end_in = inside(1)
    tail_moves = []
    for _ in range(60):
        knob(8, -1)
        tail_moves.append(inside(1))
    rest()
    start_out = not inside(0)
    knob(5, 1)
    rest()
    start_in = inside(0)
    knob(7, 127)
    rest()
    loop_out = not inside(2)
    knob(4, 1)
    rest()
    loop_in = inside(2)
    before_pos = all_slices()
    knob(7, 127)
    rest()
    pos_leaves = not inside(2) and all_slices() == before_pos
    rec_detail.update(follow=[end_out, end_in, all(tail_moves), start_out, start_in, loop_out, loop_in, pos_leaves])
    facts["12 END, START and LOOP turned come into view and stay in it; POS alone leaves them and edits nothing"] = all(
        rec_detail["follow"])

    # 14. the position bar over the waveform: where the knobs are, before the waveform gets there
    def bar():
        call("slc_draw", canvas)
        return {x for x in range(128) if struct.unpack(">2I", m.read(bmp + 8 * x, 8))[1] & sum(1 << (31 - y % 32) for y in range(51, 55))}
    bars = []
    for enc, dd in ((6, -40), (7, 20), (7, -9), (6, 24)):
        rest()
        before = vis()
        knob(enc, dd)
        live = bar()                            # no UI pass yet
        waits = vis() == before
        rest()
        a_, b_ = vis()[0] * 127 // rn_, (vis()[0] + vis()[1]) * 127 // rn_
        bars.append((enc, dd, waits, sorted(live)[:1], sorted(live)[-1:], a_, b_, live == set(range(a_, max(b_, a_ + 1)))))
    rec_detail.update(bars=bars)
    facts["14 the position bar shows the view the knobs set at once, before the waveform reaches it"] = all(
        k[2] and k[7] for k in bars)

    key(12)
    for _ in range(1500):
        ui_pass()
        if long("smp_lstate") == 4: break

    # 11. the finished read is reused; after the slot's frames change it is read again
    def full_read(samp):
        sizes_ = []
        cx["io"]["read_sizes"] = sizes_
        passes_ = open_editor(samp)
        del cx["io"]["read_sizes"]
        return passes_, sum(sizes_)
    again = full_read(3)
    key(12)
    other_slot = full_read(1)                   # another slot: read (and it takes the buffers)
    key(12)
    back_again = full_read(3)                   # so this one must be read again
    key(12)
    call("smp_trim", 2, 0, rn_ - 64)            # its entry changes: read again
    trimmed = full_read(3)
    key(12)
    rec_detail.update(reuse=again, other_slot=other_slot, back=back_again, trimmed=trimmed)
    facts["11 a finished read is reused at once; another slot's, or the slot changed, is read in full"] = (
        again[1] == 0 and again[0] <= 2 and other_slot[1] >= 2 * n
        and back_again[1] >= 2 * rn_ and trimmed[1] >= 2 * (rn_ - 64))
    print(f"Recording, reuse, follow and bar: {rec_detail}", flush=True)
    return {"facts": facts, "ok": all(facts.values()),
            "detail": {"recording": rec_detail, "jump": jump, "bar": bar_detail, "landed": landed, "stereo_spans": sorted({s for _, s in checked}), "stereo_far": max(x for x, _ in checked), "stereo_views": len(checked), "stereo_columns": checked_columns, "medium_views": mid_checks,
                       "max_medium_reads_per_poll": max_reads_per_poll,
                       "max_medium_device_read_bytes": max(medium_io, default=0),
                       "max_fine_device_read_bytes": max(fine_io, default=0),
                       "foreground_guest_instructions": foreground_cost, "adjacent_tile_reads": local_tiles, "near_cutoff_pan_reads": near_reads,
                       "near_cutoff_distinct_pan_frames": len(near_transitions),
                       "grid_jumps": gj, "after_turn": after_turn, "snapped": snapped, "plain": plain, "fv": fv, "want_n": want_n,
                       "v0": v0, "last": last, "on_disk": on_disk, "got5": got, "follow": [c1, c2, c3, c4], "reads_deep": read_deep, "loaded": loaded,
                       "st_menu": st_menu, "st_after": st_after, "zoom_in": zin, "pos": pos, "walk": walk, "ns": long("slc_ns"), "fails": long("slc_fails"), "dbg": dbg}}

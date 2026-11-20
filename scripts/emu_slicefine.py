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
7. v0.631 glide: a ZOOM detent sets the view at once and the view DRAWN (slc_vis0, slc_visn) eases
   to it: unmoved until the next pass, nearer every 40 ticks, never past it, on it exactly within
   18..40 steps (v0.633: a sixth of the way a step, about 0.7 s; v0.631: half, 4..12); the same
   for POS (8..30 steps); a second pass with the clock unmoved steps nothing (it is timed);
   after two seconds undrawn it is on the view at once; nothing read from the +Drive on the way.
8. v0.631 held arrows: RIGHT held picks the next slice at once, then again after 0.4 s and every
   0.08 s, stopping at the last; a tap moves one slice and no more; FUNC ends a repeat.
"""

from __future__ import annotations

import math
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
    img = SL.pool_bytes([snd], base, [1.0], [SM.FMT_I16], ["TONE"])
    img = bytearray(img + bytes((-len(img)) % 512))
    hdr_dir = bytes(img[:SM.DATA_OFFSET])

    def adler(b):
        a_, b_ = 1, 0
        for x in b:
            a_ = (a_ + x) & 0xFFFFFFFF
            b_ = (b_ + a_) & 0xFFFFFFFF
        return (b_ << 16 ^ a_) & 0xFFFFFFFF
    magic, nbytes, ck = 0x444E3251, len(img), adler(hdr_dir)
    disk[STORE_SECTOR] = struct.pack(">5I", magic, 2, nbytes, ck, (~magic ^ nbytes ^ ck) & 0xFFFFFFFF).ljust(512, b"\0")
    for k in range(len(img) // 512):
        disk[STORE_SECTOR + 1 + k] = bytes(img[512 * k:512 * k + 512])
    for _ in range(3000):
        period()
        call("smp_boot")
        if long("smp_lstate") == 4:
            break
    loaded = long("smp_lstate") == 4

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
    for _ in range(1500):
        if long("slc_state") != 3:
            break
        ui_pass()
    opened = long("slc_state") == 4 and long("slc_ns") == 4 and sl() == table
    facts["0 the editor open on the four slices"] = loaded and opened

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

    # 3. deep zoom: the view's own frames
    reads0 = long("slc_fine_views")
    for _ in range(4):
        knob(6, 8)
    for _ in range(300):                        # (a read waits for the link to be idle; v0.631: and
        clock(40)                               # for the view's glide to rest, which takes time)
        ui_pass()
        if long("slc_fv_n") and long("slc_fine_views") > reads0:
            break
    v0 = long("slc_view0")
    fv = long("slc_fv_n")
    zmax = 0
    while (n >> (zmax + 1)) >= 128:
        zmax += 1
    want_n = n >> zmax
    lo = list(struct.unpack(">126i", m.read(syms["slc_fv_lo"], 504)))
    hi = list(struct.unpack(">126i", m.read(syms["slc_fv_hi"], 504)))
    wlo, whi = [], []
    for x in range(126):
        a, b = x * want_n // 126, max((x + 1) * want_n // 126, x * want_n // 126 + 1)
        seg = data[v0 + a:v0 + min(b, want_n)]
        wlo.append(min(seg) if seg else None)
        whi.append(max(seg) if seg else None)
    read_deep = long("slc_fine_views") - reads0
    for _ in range(4):
        knob(6, -8)
    for _ in range(80):                         # (v0.631: the glide back to zoom 0, to its rest)
        clock(40)
        ui_pass()
    facts["3 deep zoom: the view 128..255 frames, its own frames read, each column the sample's lowest and highest; zoom 0: no read"] = (
        fv == want_n and 128 <= fv < 256 and read_deep == 1 and lo == wlo and hi == whi
        and long("slc_fine_views") - reads0 == 1)

    # 7. v0.631: the view glides (the owner: "It cannot be snappy. It needs to zoom in with ease")
    def vis():
        return long("slc_vis0"), long("slc_visn")

    def settle(most=80):                        # a pass every 40 ticks until the view drawn is the view set
        seen = []
        for _ in range(most):
            clock(40)
            ui_pass()
            seen.append(vis())
            if seen[-1][1] == set_n and seen[-1][0] == long("slc_view0"):
                break
        return seen
    set_n = n
    rest0 = vis() == (long("slc_view0"), n)     # at rest on zoom 0: the whole sample drawn
    reads7, glides0 = long("slc_fine_views"), long("slc_glides")
    knob(6, 1)                                  # ZOOM a detent: the view SET halves at once ...
    set_n = n >> 1
    at_once = vis() == (0, n)                   # ... the view drawn has not moved yet
    ui_pass()                                   # its first step comes with the next pass
    first = vis()
    ui_pass()                                   # the clock unmoved: no second step (it is timed)
    held_still = vis() == first
    zin = [first] + settle()
    widths = [w for _, w in zin]
    zoom_in_eased = (at_once and held_still and n > widths[0] > set_n          # not there in one step
                     and all(a > b for a, b in zip(widths, widths[1:]))        # nearer every step
                     and all(w >= set_n for w in widths) and widths[-1] == set_n     # never past it; lands on it
                     and 18 <= len(widths) <= 40                               # v0.633: ~0.5 .. 1.1 s at 37 steps a second
                     and zin[-1][0] == long("slc_view0"))
    knob(7, 2)                                  # POS two detents: the view set moves an eighth on
    p_set = long("slc_view0")
    pos = settle()
    starts = [a for a, _ in pos]
    pos_eased = (p_set == 2 * (set_n // 16) and 0 < starts[0] < p_set
                 and all(a < b for a, b in zip(starts, starts[1:])) and starts[-1] == p_set
                 and all(w == set_n for _, w in pos) and 8 <= len(starts) <= 30)
    knob(7, -2)
    back = settle()
    knob(6, 1)                                  # two seconds undrawn (another screen over it): no glide
    set_n = n >> 2
    clock(3100)
    ui_pass()
    stalled = vis() == (long("slc_view0"), set_n)
    knob(6, -2)
    set_n = n
    out = settle()
    facts["7 glide: ZOOM and POS ease to the view set (nearer every 40 ticks, never past, landing on it in 18..40 steps); "
          "timed, not per pass; two seconds undrawn: no glide; no +Drive read on the way"] = (
        rest0 and zoom_in_eased and pos_eased and back[-1] == (0, n >> 1) and stalled
        and out[-1] == (0, n) and long("slc_glides") > glides0 and long("slc_fine_views") == reads7)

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
    return {"facts": facts, "ok": all(facts.values()),
            "detail": {"grid_jumps": gj, "after_turn": after_turn, "snapped": snapped, "plain": plain, "fv": fv, "want_n": want_n,
                       "v0": v0, "last": last, "on_disk": on_disk, "got5": got, "follow": [c1, c2, c3, c4], "reads_deep": read_deep, "loaded": loaded,
                       "st_menu": st_menu, "st_after": st_after, "zoom_in": zin, "pos": pos, "walk": walk, "ns": long("slc_ns"), "fails": long("slc_fails"), "dbg": dbg}}

"""0.648-t27: TRIG MODE SLICES through the panel, the audio ISR and the sequencer (ColdFire; gate step slicemode).

One coupled run (the ColdFire's UI, its audio ISR and the sequencer; no DSP: what is checked is the frame the
ColdFire sends) on track 4 of the gate snapshot, made a GRID and then a SLICE machine by MACHINE SEL's own commit:

- TRIG MODE (FUNC + UP): five entries on a SLICE or GRID track, four on an FM track; DOWN x 4 picks SLICES (1024).
- [TRIG k] plays slice (page x 16 + k): the note-on frame of the track's voice carries SLCE = that slice, the
  sound's own SLCE untouched; keys past the last slice send nothing (GRID 8; SLICE 20 on its second page; SAMP OFF).
- [PAGE] steps 16 slices and wraps (GRID 64: 1, 17, 33, 49, back to 1; SLICE 20: two pages); a page past the
  slices shows the first.
- A held key: one note and one slice; a second key while it is held: its own slice.
- The lights, as the LED pass writes them (the first write per LED wins): slices blue (2, 49), keys past them dark
  (1, 1); PAGE 33 the shown page, 10 other pages with slices, 2 the rest.
- An FM track: TRACKS (the getter reads 0), its key plays its own track, nothing queued; back on the GRID track,
  SLICES again.
- LIVE RECORDING: new trigs early and late in a step, a key over a trig holding SLCE and SLEN locks, two keys in
  one step, the same step again on the next loop. Each key's trig is the step stock's recorder chose and holds
  that key's SLCE lock (the last one on a step wins); SLEN's lock and the sound's SLCE stay. Played back, every
  note-on frame carries its step's slice.

T28 also dispatches a key and an unlocked step on the same track in both orders, with the frame counter
frozen. It inspects the guest's actual parameter writes on a held key's voice, including dropped keys.

Writes --json: {"ok", "facts", "main_sha256", ...}."""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dnfw.cli.files import read_image                                   # noqa: E402
from dnfw.firmware.load import load                                     # noqa: E402
from dnfw.sampler import machines as SM                                 # noqa: E402
from emu_coupled import Coupled, SENTINEL                               # noqa: E402
from emu_fine_seq import KIT, PAT_LENGTH, SEQ_PATTERN, STRIDE, TRACK_CUR, UI_TRACK   # noqa: E402
from emu_live_record import FRAME_VOICE_TRACKS, LIVE_ENABLED, NOTE_ON_MASK, RECORDER  # noqa: E402
from emu_slides_paths import key                                        # noqa: E402
from emulib.live_record_machine import select_machine                   # noqa: E402
# what each negative control must break: the facts that must read False with that function made a bare rts
from emulib.slice_mode_verify import CONTROLS as CAUGHT, REQUIRED       # noqa: E402

TRACK, FM_TRACK = 3, 0
K_YES, K_UP, K_DOWN, K_TRK, K_FUNC, K_REC, K_PLAY, K_STOP, K_PAGE, TRIG = 10, 11, 14, 16, 17, 19, 20, 21, 22, 25
SLCE = SM.RECORDS[SM.SLICE_REC][0]
GRID = SM.RECORDS[SM.GRID_REC][0]
SAMP = SM.RECORDS[SM.SAMP_REC][0]
SLEN = SM.RECORDS[SM.SLEN_REC][0]
APP, SETTINGS, MODE_GET, PAGE_GET = 0x4018A97A, 0x4003E40E, 0x40049068, 0x400490E6
LOCK_GET, LOCK_SET = 0x40037C52, 0x40037CB6      # (_, record, step) -> value or -1; (_, record, value, step)
LED_SET, TRIG_LED, PAGE_LED = 0x4002C318, 0x4002C42E, 0x4002C45E
CONTROLS = {"voice": "slm_voice", "rec": "slm_rec"}      # negative controls: that function made a bare rts


class Enough(Exception):
    """A negative control's run has evaluated every fact it must break; the rest would only repeat the main run."""


def raw(slice_):
    return 127 if slice_ >= 64 else 2 * slice_


def wire_offset(voice, slot):
    return 218 + 146 * voice + 2 * (slot - 25)


class Run:
    def __init__(self, args, control=None):
        self.lay = json.loads(args.layout.read_bytes())["layout"]
        self.c = c = Coupled(str(args.build), str(args.snapshot), str(args.stock), dsp=False,
                             png_dir=str(args.json.parent / (args.json.stem + (f"-{control}" if control else "")
                                                             + "-screens")))
        self.m, self.p = c.machine, c.panel
        self.masks = [0] * 8
        self.hits = []                          # every note-on: block, voice, track, SLCE wire, track 4's step
        self.cursor = []                        # (block, step) at each change of track 4's step
        self.passes = []                        # slm_leds' writes, a dict a call: {led id: (mode, colour)}
        self.facts = {}
        self.screens = {}
        self.control = control
        lo = self.lay["slm_leds"]
        from unicorn import UC_HOOK_CODE
        K = c.K

        def on_pass(uc, ad, sz, us):
            self.passes.append({})
            del self.passes[:-6]
            self.led_calls += 1

        def on_led(uc, ad, sz, us):
            sp = uc.reg_read(K.UC_M68K_REG_A7)
            ret, _leds, led, mode, colour = struct.unpack(">5I", bytes(uc.mem_read(sp, 20)))
            if self.passes and lo <= ret < lo + 0x200:
                self.passes[-1].setdefault(led, (mode, colour))
        self.led_calls = 0
        c.uc.hook_add(UC_HOOK_CODE, on_pass, begin=lo, end=lo)
        c.uc.hook_add(UC_HOOK_CODE, on_led, begin=LED_SET, end=LED_SET)
        if control:
            c.poke(self.lay[CONTROLS[control]], bytes.fromhex("4e75"))
        self.m.flush()
        self.sound = c.long(KIT) + 52 + STRIDE * TRACK

    # -- the machine --------------------------------------------------------------------------------------------
    def call(self, fn, *args):
        d0, pc = self.c.call(fn, *args)
        if pc != SENTINEL:
            raise AssertionError(f"guest call {fn:#x} stopped at {pc:#x}")
        return d0

    def advance(self, n):
        c = self.c
        for _ in range(n):
            if not c.period(ui=7000):
                raise AssertionError(f"CPU halted: {c.halt}")
            step = c.read(TRACK_CUR + TRACK, 1)[0]
            if not self.cursor or self.cursor[-1][1] != step:
                self.cursor.append((c.blocks, step))
                del self.cursor[:-400]
            frame = c.last_frame
            on = struct.unpack_from(">H", frame, NOTE_ON_MASK)[0]
            if not on:
                continue
            owners = struct.unpack_from(">16H", frame, FRAME_VOICE_TRACKS)
            for v, t in enumerate(owners):
                if on & (1 << v):
                    self.hits.append({"block": c.blocks, "voice": v, "track": t,
                                      "slce": struct.unpack_from(">H", frame, wire_offset(v, SLCE))[0],
                                      "step": c.read(TRACK_CUR + TRACK, 1)[0]})

    def edge(self, code, down, settle=None):
        row, bit = key(code)
        if down:
            self.masks[row] |= 1 << bit
        else:
            self.masks[row] &= ~(1 << bit)
        self.m.pc = self.p.panelin.buttons(self.m.m, self.p.profile, row, self.masks[row])
        self.p.settle(settle or (1_500_000 if down else 2_000_000))
        self.advance(3)

    def tap(self, code):
        self.edge(code, True)
        self.edge(code, False)

    def png(self, name):
        self.screens[name] = str(self.p.screen(name))

    def word(self, va):
        return self.m.word(va)

    def counter(self, name):
        return self.c.long(self.lay[name])

    def enough(self):
        """a control run stops once its facts are in (the main run never does)"""
        if self.control and all(k in self.facts for k in CAUGHT[self.control]):
            raise Enough

    def settings(self):
        return self.call(SETTINGS, self.call(APP))

    def mode(self):
        return self.call(MODE_GET, self.settings())

    def page(self):
        return self.call(PAGE_GET, self.settings())

    def select_track(self, t):
        self.edge(K_TRK, True)
        self.tap(TRIG + t)
        self.edge(K_TRK, False)
        assert self.c.read(UI_TRACK, 1)[0] == t, f"track {t + 1} not selected"

    def set_value(self, slot, value):
        self.c.poke(self.sound + 20 + 2 * slot, struct.pack(">H", value << 8))
        self.advance(2)

    def set_slices(self, n):                      # pool slot 4 (SAMP 4, k = 3): N slices, in the slice area
        self.c.poke(SM.MIRROR + 8 + 16 * 3 + 13, bytes([n, 1]))
        self.c.put32(self.lay["smp_dir_ok"], 1)
        self.advance(2)

    # -- a key and what it sent ---------------------------------------------------------------------------------
    def press(self, k, hold=12, after=10):
        before = len(self.hits)
        self.edge(TRIG + k, True)
        self.advance(hold)
        self.edge(TRIG + k, False)
        self.advance(after)
        return [h for h in self.hits[before:] if h["track"] == TRACK]

    def plays(self, k, want, label):
        """[TRIG k+1] sends WANT's slice (0: nothing) on track 4's note-on, every voice of it"""
        n0 = self.counter("slm_plays")
        got = self.press(k)
        base = self.word(self.sound + 20 + 2 * SLCE)
        if want:
            ok = bool(got) and all(h["slce"] == raw(want) << 8 for h in got) and self.counter("slm_plays") == n0 + 1
        else:
            ok = not got and self.counter("slm_plays") == n0
        self.facts[label] = ok and base == self.base_slce
        if not self.facts[label]:
            self.facts[label + " (seen)"] = {"hits": got, "plays": self.counter("slm_plays") - n0, "base": base}
        self.enough()
        return got

    def last_pass(self):
        self.advance(40)
        return dict(self.passes[-1]) if self.passes else {}

    def lights(self, n, shown, label):
        ids_t = [self.call(TRIG_LED, k) for k in range(16)]
        ids_p = [self.call(PAGE_LED, k) for k in range(8)]
        got = self.last_pass()
        want_t = [(2, 49) if shown * 16 + k < n else (1, 1) for k in range(16)]
        want_p = [(2, 33 if k == shown and n > 0 else 10 if k * 16 < n else 2) for k in range(8)]
        seen_t, seen_p = [got.get(i) for i in ids_t], [got.get(i) for i in ids_p]
        self.facts[label] = seen_t == want_t and seen_p == want_p
        if not self.facts[label]:
            self.facts[label + " (seen)"] = {"trig": seen_t, "page": seen_p}

    # -- the run ------------------------------------------------------------------------------------------------
    def run(self):
        c, f = self.c, self.facts
        self.p.settle(3_000_000)
        self.select_track(TRACK)
        self.tap(3)
        select_machine(c, self.lay, TRACK, "GRID")
        self.tap(2)
        self.set_value(GRID, 48)                                                      # 16 slices
        self.base_slce = self.word(self.sound + 20 + 2 * SLCE)
        f["starts at TRACKS"] = self.mode() == 0

        # TRIG MODE: SLICES offered on the GRID track; DOWN steps the list, SLICES its fifth entry
        self.edge(K_FUNC, True)
        self.tap(K_UP)
        self.advance(10)
        self.png("menu-grid-open")
        f["TRIG MODE lists five entries on a GRID track"] = self.counter("slm_menu_n") == 5
        seen = [self.mode()]
        for _ in range(6):
            self.tap(K_DOWN)
            self.advance(6)
            seen.append(self.mode())
            if seen[-1] == 1024:
                break
        self.png("menu-grid-slices")
        self.tap(K_DOWN)                                                              # past the end: stays
        self.advance(6)
        seen.append(self.mode())
        self.edge(K_FUNC, False)
        self.advance(20)
        self.menu_modes = seen
        f["DOWN walks TRACKS .. the stock modes .. SLICES (1024), the last entry"] = (
            seen[0] == 0 and 1024 in seen and seen[-1] == 1024 and seen.index(1024) == 4)
        f["SLICES (1024) once FUNC is let go"] = self.mode() == 1024

        # GRID 16: each key its slice, page 1
        for k in (0, 1, 7, 15):
            self.plays(k, k + 1, f"GRID 16: [TRIG {k + 1}] plays slice {k + 1}")
        self.lights(16, 0, "GRID 16 lights: 16 blue keys, PAGE 1 shown, no other page")
        # GRID 8: keys 9..16 nothing
        self.set_value(GRID, 24)
        self.plays(7, 8, "GRID 8: [TRIG 8] plays slice 8")
        for k in (8, 12, 15):
            self.plays(k, 0, f"GRID 8: [TRIG {k + 1}] past the last slice sends nothing")
        self.lights(8, 0, "GRID 8 lights: 8 blue, 8 dark")
        # GRID 64: four pages, PAGE wraps
        self.set_value(GRID, 96)
        self.plays(0, 1, "GRID 64 page 1: [TRIG 1] slice 1")
        pages = []
        for _ in range(4):
            self.tap(K_PAGE)
            self.advance(6)
            pages.append(self.page())
        f["GRID 64: PAGE steps 1, 2, 3, then back to 0"] = pages == [1, 2, 3, 0]
        for want_page, k, s in ((1, 0, 17), (1, 15, 32), (2, 0, 33), (3, 15, 64), (0, 0, 1)):
            while self.page() != want_page:
                self.tap(K_PAGE)
                self.advance(6)
            where = f"page {want_page + 1}" if want_page else "back on page 1 after the wrap"
            self.plays(k, s, f"GRID 64 {where}: [TRIG {k + 1}] slice {s}")
            if want_page == 1 and k == 0:
                self.lights(64, 1, "GRID 64 lights on page 2: all blue; PAGE 2 shown, 1, 3, 4 with slices, 5..8 none")
        # a held key: one note; a second key while held: its own slice
        n0 = self.counter("slm_plays")
        h0 = len(self.hits)
        self.edge(TRIG + 2, True)
        self.advance(300)
        held = [h for h in self.hits[h0:] if h["track"] == TRACK]
        self.edge(TRIG + 5, True)
        self.advance(20)
        both = [h for h in self.hits[h0:] if h["track"] == TRACK]
        self.edge(TRIG + 5, False)
        self.edge(TRIG + 2, False)
        self.advance(10)
        f["a key held 0.2 s: one note, slice 3"] = (len({h["block"] for h in held}) == 1
                                                     and all(h["slce"] == raw(3) << 8 for h in held))
        f["a second key while one is held: slice 6"] = (len({h["block"] for h in both}) == 2
                                                         and all(h["slce"] == raw(6) << 8 for h in both[len(held):])
                                                         and self.counter("slm_plays") == n0 + 2)

        # SLICE, 20 slices of pool slot 4
        select_machine(c, self.lay, TRACK, "SLICE")
        self.tap(2)
        self.set_slices(20)
        self.base_slce = self.word(self.sound + 20 + 2 * SLCE)
        f["SLICE: SLICES kept after MACHINE SEL"] = self.mode() == 1024
        while self.page() != 0:
            self.tap(K_PAGE)
            self.advance(6)
        self.plays(15, 16, "SLICE 20 page 1: [TRIG 16] slice 16")
        self.tap(K_PAGE)
        self.advance(6)
        f["SLICE 20: PAGE to page 2"] = self.page() == 1
        self.plays(3, 20, "SLICE 20 page 2: [TRIG 4] slice 20")
        self.plays(4, 0, "SLICE 20 page 2: [TRIG 5] past the last slice sends nothing")
        self.lights(20, 1, "SLICE 20 lights on page 2: 4 blue; PAGE 2 shown, 1 with slices")
        self.set_slices(5)
        self.plays(0, 1, "SLICE 5 with page 2 stored: page 1 shown, [TRIG 1] slice 1")
        self.plays(5, 0, "SLICE 5: [TRIG 6] sends nothing")
        self.tap(K_PAGE)
        self.advance(6)
        f["SLICE 5: PAGE stays on page 1"] = self.page() == 0
        self.set_value(SAMP, 0)
        self.plays(0, 0, "SLICE, SAMP OFF: [TRIG 1] sends nothing")
        self.set_value(SAMP, 4)
        self.set_slices(20)

        # an FM track: TRACKS; back: SLICES
        self.select_track(FM_TRACK)
        f["FM track: the mode reads TRACKS"] = self.mode() == 0
        self.edge(K_FUNC, True)
        self.tap(K_UP)
        self.advance(10)
        self.png("menu-fm-open")
        f["TRIG MODE lists four entries on an FM track"] = self.counter("slm_menu_n") == 4
        self.edge(K_FUNC, False)
        self.advance(20)
        f["FM track: still TRACKS after the menu"] = self.mode() == 0
        leds0 = self.led_calls
        n0 = self.counter("slm_plays")
        h0 = len(self.hits)
        self.edge(TRIG + 1, True)
        self.advance(12)
        self.edge(TRIG + 1, False)
        self.advance(10)
        fm = self.hits[h0:]
        f["FM track: [TRIG 2] plays track 2 as TRACKS, nothing queued"] = (
            self.counter("slm_plays") == n0 and any(h["track"] == 1 for h in fm)
            and not any(h["track"] == TRACK for h in fm))
        self.advance(40)
        f["FM track: no SLICES lights (slm_leds not called)"] = self.led_calls == leds0
        self.select_track(TRACK)
        f["back on the SLICE track: SLICES"] = self.mode() == 1024

        self.record()
        f["no processor faults, no halt"] = not c.faults() and not c.halt
        return f

    def ownership(self):
        """Exercise both dispatch orders in one frozen audio frame on a dedicated snapshot.
        Keep the actual key held to bind a real voice. Reuse a scratch note between calls, as
        stock reuses its voice-start records. Inspect the actual ColdFire parameter-writer ABI.
        This deliberately includes the no-lock-pointer case, even on OS builds that allocate
        an empty lock table for an ordinary step. No manual edit of an existing step or sound.
        """
        from emu_coupled import STACK_TOP
        from unicorn import UC_HOOK_CODE
        c, f = self.c, self.facts
        h0 = len(self.hits)
        self.edge(TRIG + 2, True)
        self.advance(6)
        live = [h for h in self.hits[h0:] if h["track"] == TRACK]
        if not live or any(h["slce"] != raw(3) << 8 for h in live):
            raise AssertionError(f"no live slice 3 for the overlap test: {live}")
        v = live[0]["voice"]
        if c.long(0x80005308 + 4 * v) != TRACK:
            raise AssertionError("overlap probe has no live track owner")
        note = STACK_TOP - 0x100  # between the synthetic guest call's SP and the top of its scratch stack
        initial = c.read(note, 216)
        frame = c.long(0x4058E8D4)
        writes, calls = [], []
        def value(uc, ad, sz, user):
            sp = uc.reg_read(c.K.UC_M68K_REG_A7)
            writes.append(struct.unpack(">3I", c.read(sp + 4, 12)))
        handle = c.uc.hook_add(UC_HOOK_CODE, value, begin=0x400DB072, end=0x400DB072)

        def key(s):
            return self.call(self.lay["slm_play"], TRACK, s)

        def deliver(kind, tag, want, *, origin=2, track=TRACK, locks=0, event=1):
            record = [0] * 27
            record[1], record[4], record[5], record[21], record[25] = event, track, origin, locks, tag
            addr = note + (108 if origin == 1 else 0)
            c.poke(addr, struct.pack(">27I", *record))
            n, before = len(writes), self.counter("slm_voiced")
            self.call(self.lay["slm_voice"], v, addr)
            expected = [] if want is None else [(101 * v + 17 + SLCE, raw(want) << 8, 0x80003AF0)]
            seen = writes[n:]
            ok = seen == expected and self.counter("slm_voiced") - before == len(expected)
            calls.append(dict(order=kind, expected=expected, actual=seen, ok=ok))
            return ok

        try:
            ordinary = 0xFFFFFFFF
            a = key(12)
            seq = deliver("unlocked first", ordinary, None, origin=1)
            hand = deliver("key second", a, 12)
            f["overlap: unlocked sequencer first, slice key second"] = seq and hand
            b = key(7)
            hand = deliver("key first", b, 7)
            seq = deliver("unlocked second", ordinary, None, origin=1)
            f["overlap: slice key first, unlocked sequencer second"] = hand and seq
            key(4)  # no voice allocated, even briefly
            seq = deliver("no voice then unlocked", ordinary, None, origin=1)
            normal = deliver("no voice then keyboard", ordinary, None)
            f["overlap: a dropped key leaves no slice for the next trig or key"] = seq and normal
            a, b = key(5), key(14)
            f["overlap: reversed manual dispatch and repeated unison voice"] = all([
                deliver("second key", b, 14), deliver("first key", a, 5),
                deliver("unison second key", b, 14)])
            f["overlap: sequenced, locked, other-track and release events rejected"] = all([
                deliver("source even with copied tag", a, None, origin=1),
                deliver("prior lock table", a, None, locks=note),
                deliver("other track", a, None, track=TRACK + 1),
                deliver("mismatched tag", a ^ 0x100, None),
                deliver("release", a, None, event=2)])
            f["overlap: same audio frame and unchanged sound"] = (
                c.long(0x4058E8D4) == frame and self.word(self.sound + 20 + 2 * SLCE) == self.base_slce)
        finally:
            c.uc.hook_del(handle)
            c.poke(note, initial)
            self.overlap = dict(frame=frame, voice=v, checks=calls)
            self.edge(TRIG + 2, False)

    def record(self):
        c, f = self.c, self.facts
        while self.page() != 0:
            self.tap(K_PAGE)
            self.advance(6)
        length = 8
        c.poke(c.long(SEQ_PATTERN) + PAT_LENGTH, struct.pack(">H", length))
        ptrack = self.call(0x4003B2EA, self.call(0x4003EFA8, self.call(APP)), TRACK)
        flags = self.call(c.long(c.long(ptrack) + 40), ptrack)

        def notes():
            return {i for i, (w,) in enumerate(struct.iter_unpack(">H", c.read(flags, length * 2))) if w & 1}

        def lock(rec, step):
            v = self.call(LOCK_GET, 0, rec, step)
            return None if v == 0xFFFFFFFF else v
        f["the track starts empty"] = not notes()
        # trigs on steps 5 and 6 (grid recording), with SLCE slice 5 and a SLEN lock on step 5
        self.tap(K_REC)
        self.tap(TRIG + 4)
        self.tap(TRIG + 5)
        self.tap(K_REC)
        self.call(LOCK_SET, 0, SM.SLICE_REC, raw(5) << 8, 4)
        self.call(LOCK_SET, 0, SM.SLEN_REC, 3 << 9, 4)
        self.call(LOCK_SET, 0, SM.SLICE_REC, raw(5) << 8, 5)
        slen0 = lock(SM.SLEN_REC, 4)
        f["placed: trigs on steps 5 and 6, their locks"] = (notes() == {4, 5} and lock(SM.SLICE_REC, 4) == raw(5) << 8
                                                            and slen0 == 3 << 9)
        recorder = c.long(RECORDER)
        self.edge(K_REC, True)
        self.edge(K_PLAY, True)
        self.edge(K_PLAY, False)
        self.edge(K_REC, False)
        f["REC + PLAY: live recording"] = bool(self.call(LIVE_ENABLED, recorder) & 255)

        def now_step():
            return c.read(TRACK_CUR + TRACK, 1)[0]

        def wait_step(s):
            for _ in range(6000):
                if now_step() == s and self.cursor and self.cursor[-1][1] == s:
                    return
                self.advance(1)
            raise AssertionError(f"the playhead did not reach step {s + 1}")

        def started(s):                         # the block track 4's step S began, this pass
            return next(b for b, x in reversed(self.cursor) if x == s)
        # the step length in periods, measured
        wait_step(2)
        wait_step(3)
        step_len = self.cursor[-1][0] - started(2)
        presses = []

        def key_at(step, frac, k, label):
            if now_step() != step:
                wait_step(step)
            target = started(step) + int(step_len * frac) if frac is not None else c.blocks
            self.advance(max(0, target - c.blocks - 1))
            r0, v0, n0 = self.counter("slm_recorded"), self.counter("slm_voiced"), set(notes())
            at = (now_step(), c.blocks - started(now_step()))
            got = self.press(k, hold=6, after=6)
            rec, voice = self.counter("slm_last_rec"), self.counter("slm_last_voice")
            presses.append({"label": label, "slice": k + 1, "pressed": at,
                            "recorded": self.counter("slm_recorded") - r0, "rec_step": rec >> 16,
                            "rec_track": rec >> 8 & 255, "rec_raw": rec & 255, "new_notes": sorted(set(notes()) - n0),
                            "voiced": self.counter("slm_voiced") - v0, "voice_raw": voice & 0xFFFF,
                            "heard": [h["slce"] for h in got]})
        key_at(0, 0.15, 2, "new trig, early in step 1")
        key_at(1, 0.80, 3, "new trig, late in step 2")
        key_at(4, 0.15, 6, "over step 5's trig (SLCE 5, SLEN), early")
        key_at(4, 0.80, 8, "late in step 5, before step 6's trig (SLCE 5)")
        key_at(6, 0.10, 10, "two keys in step 7: the first")
        key_at(6, None, 11, "two keys in step 7: the second")
        key_at(0, 0.15, 1, "step 1 again on the next loop")
        self.tap(K_STOP)
        self.advance(20)
        f["STOP ends live recording"] = not (self.call(LIVE_ENABLED, recorder) & 255)
        steps = notes()
        for pr in presses:
            f[f"rec: {pr['label']}: one SLCE lock (slice {pr['slice']}) on the recorder's step, and heard"] = (
                pr["recorded"] == 1 and pr["rec_track"] == TRACK and pr["rec_raw"] == raw(pr["slice"])
                and pr["rec_step"] in steps and pr["voiced"] >= 1 and pr["voice_raw"] == raw(pr["slice"])
                and raw(pr["slice"]) << 8 in pr["heard"])
        final = {}
        for pr in presses:
            final[pr["rec_step"]] = pr["slice"]
        stored = {s: lock(SM.SLICE_REC, s) for s in range(length)}
        f["each recorded step holds its last key's SLCE lock"] = all(stored[s] == raw(v) << 8 for s, v in final.items())
        f["step 1 overdubbed: the next loop's key replaced the first loop's"] = (
            presses[0]["rec_step"] == presses[-1]["rec_step"] and stored[presses[-1]["rec_step"]] == raw(2) << 8)
        f["step 5's SLEN lock survives the overdub"] = lock(SM.SLEN_REC, 4) == slen0
        f["the sound's SLCE is untouched"] = self.word(self.sound + 20 + 2 * SLCE) == self.base_slce
        f["no SLCE lock on a step no key reached (step 6 keeps its own)"] = all(
            stored[s] == (raw(5) << 8 if s in (4, 5) else None) for s in range(length) if s not in final)
        self.record_facts = {"presses": presses, "stored": {str(k): v for k, v in stored.items()},
                             "steps": sorted(steps), "step_periods": step_len}
        self.enough()
        # playback: every note-on on its step's slice (a note goes to the nearest step start: microtiming)
        h0, c0 = len(self.hits), len(self.cursor)
        self.tap(K_PLAY)
        self.advance(int(step_len * length * 2.2))
        # the step starts, taken before STOP (its reset to step 1 is no step start); a note after the last start
        # seen may belong to a start that never came, so only notes up to it are judged (two whole loops)
        starts = list(self.cursor[max(0, c0 - 1):])
        h1, last = len(self.hits), starts[-1][0]
        self.tap(K_STOP)
        heard = []
        for h in self.hits[h0:h1]:
            if h["track"] == TRACK and h["block"] <= last:
                b, s = min(starts, key=lambda x: abs(x[0] - h["block"]))
                heard.append(dict(h, owner_step=s))
        want = {s: (stored[s] if stored[s] is not None else self.base_slce) for s in steps}
        f["playback: every step with a trig sounds, twice"] = all(
            len({h["block"] for h in heard if h["owner_step"] == s}) >= 2 for s in steps)
        f["playback: each note-on frame carries its step's slice"] = bool(heard) and all(
            h["slce"] == want.get(h["owner_step"]) for h in heard)
        self.record_facts["playback"] = heard[:64]


MIN_FACTS = len(REQUIRED)


def overlap_probe(args, machine):
    """Do not borrow a held voice from the panel run after transport stop.
    Start from the pinned snapshot for each machine and bind the actual note-on.
    """
    r = Run(args)
    c = r.c
    r.p.settle(3_000_000)
    r.select_track(TRACK)
    r.tap(3)
    select_machine(c, r.lay, TRACK, machine)
    r.tap(2)
    if machine == "SLICE":
        r.set_value(SAMP, 4)
        r.set_slices(20)
    else:
        r.set_value(GRID, 96)
    r.set_value(SLCE, 4)
    r.base_slce = r.word(r.sound + 20 + 2 * SLCE)
    r.call(0x40049098, r.settings(), 1024)
    if r.mode() != 1024 or r.base_slce != 4 << 8:
        raise AssertionError(f"{machine} overlap fixture did not start in SLICES")
    r.ownership()
    if c.faults() or c.halt:
        raise AssertionError(f"{machine} overlap guest fault: {c.faults()}, {c.halt}")
    return dict(machine=machine, main_sha256=hashlib.sha256(c.sec3).hexdigest(),
                facts=r.facts, trace=r.overlap)


def one(args, control=None, probes=None):
    out = {"ok": False, "facts": {}}
    try:
        r = Run(args, control)
        out["main_sha256"] = hashlib.sha256(r.c.sec3).hexdigest()
        try:
            r.run()
            if control is None:
                out["post_stop"] = dict(mode=r.mode(), page=r.page(), slices=r.call(r.lay["slm_count"], TRACK),
                                        track=r.c.read(UI_TRACK, 1)[0])
                r.overlap = {name: job.result() for name, job in probes.items()}
                if set(r.overlap) != {"GRID", "SLICE"} or any(
                        data["machine"] != name or data["main_sha256"] != out["main_sha256"]
                        for name, data in r.overlap.items()):
                    raise AssertionError("two matching overlap guests required")
                for fact in REQUIRED:
                    if fact.startswith("overlap:"):
                        r.facts[fact] = all(p["facts"].get(fact) is True for p in r.overlap.values())
        except Enough:
            out["stopped_after_control_facts"] = True
        finally:
            out["facts"] = r.facts
            out["menu_modes"] = getattr(r, "menu_modes", None)
            out["overlap"] = getattr(r, "overlap", None)
            out["record"] = getattr(r, "record_facts", None)
            out["screens"] = r.screens
            out["faults"] = [str(x) for x in r.c.faults()]
            out["halt"] = r.c.halt
        checks = {k: v for k, v in r.facts.items() if not k.endswith("(seen)")}
        out["checks"] = len(checks)
        out["missing"] = [k for k in REQUIRED if k not in checks]
        out["ok"] = (len(checks) >= MIN_FACTS and not out["missing"] and all(v is True for v in checks.values())
                     and not out["faults"] and not out["halt"])
    except Exception:                           # noqa: BLE001 (the report says what stopped it)
        import traceback
        out["error"] = traceback.format_exc()
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for a in ("build", "stock", "snapshot", "layout", "json"):
        ap.add_argument("--" + a, type=Path, required=True)
    ap.add_argument("--control", choices=sorted(CONTROLS), action="append", default=[],
                    help="also run with this function made a bare rts; the facts in CAUGHT must then fail")
    args = ap.parse_args()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    image = read_image(args.build)
    report = {"image_sha256": hashlib.sha256(image).hexdigest(),
              "main_sha256_image": hashlib.sha256(load(image).container.find(3).unpack()).hexdigest()}
    # Independent snapshots only. The panel sequence itself stays serial. Each negative
    # control and overlap trial starts with unmodified process state and a separate guest.
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        controls_run = {name: pool.submit(one, args, name) for name in args.control}
        overlap = {name: pool.submit(overlap_probe, args, name) for name in ("GRID", "SLICE")}
        report.update(one(args, probes=overlap))
    for k, v in report["facts"].items():
        print(("PASS " if v is True else "FAIL " if v is False else "     ") + k + ("" if isinstance(v, bool) else f": {v}"))
    if report.get("error"):
        print(report["error"])
    controls = {}
    for name in args.control:
        got = controls_run[name].result()
        facts = got.get("facts", {})
        caught = (not got.get("error") and not got.get("faults") and not got.get("halt")
                  and got.get("main_sha256") == report["main_sha256_image"]
                  and all(facts.get(k) is False for k in CAUGHT[name]))
        controls[name] = {"caught": caught, "must_fail": list(CAUGHT[name]),
                          "failed": [k for k, v in facts.items() if v is False], "error": got.get("error")}
        print(f"control {name}: {'caught' if caught else 'NOT CAUGHT'} ({len(controls[name]['failed'])} facts failed)",
              flush=True)
    report["controls"] = controls
    report["passed"] = bool(report["ok"]) and all(x["caught"] for x in controls.values())
    args.json.write_text(json.dumps(report, indent=2, default=str) + "\n")
    print("slicemode:", "ok" if report["passed"] else "FAILED", flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

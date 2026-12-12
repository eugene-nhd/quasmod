"""Every machine through MACHINE SEL's own list, and every track of ours drawn: the check
v0.44's BOUNCE freeze went through.

    DT2_SYX=.. DT2_SECTIONS=../sec111 DT2_MAIN_IMG=../sec111/section_3_MAIN_OS.bin \\
    DNFW_EMU_FLAGS='{"weakptr": false}' ../digikit/.venv/bin/python -u \\
        scripts/emu_machine_sweep.py --snapshot BOOTED.snap --stock ../sec111/section_3_MAIN_OS.bin \\
        --mod-types 5,...,18 --list 0,2,1,3,5,...,4 [--png-dir DIR] [--json OUT]

**The snapshot is the build's own boot, not ui800M-v014.** MACHINE SEL builds its rows once,
at boot (constructor 0x4005b6de -> row builder 0x4005b2c0), so a snapshot booted on another
build shows that build's list whatever is installed over it: ui800M-v014 shows v0.14's rows, no
SLICE, no BOUNCE, and no emulator step ever picked BOUNCE through the real list. BOOTED.snap is
scripts/emu_machine_boot.py's: `boot400M` with this build installed before the views are built,
our machine types put on the kit's tracks at the UI's first draw, saved at 800M.

**The unit's freeze, made visible.** v0.44 froze the unit with no EXCEPTION screen: on a BOUNCE
track the label lookup (pages.py wr_label) indexed past the Monomachine's label tables and
walked absolute address 0x000000EE as a table. The emulator maps low memory as zero RAM, so
there the walk met a 0 at once and the page drew; the unit has no RAM there, and hung. So here
**any read below 0x40000000 by code that is not stock's** (our chunks, an edited stock site)
fails, with its PC and callers (stock's one boot-time byte read at 0x400cecf2 is stock's); so
does the firmware's EXCEPTION reporter, and a page or menu that does not change the screen.

- **tracks** (`--mod-types`): each track whose machine is one of ours made active ([TRK] +
  [TRIG n]) and its FLTR page (stock cells: every label through wr_label) and SYN page drawn.
- **sweep** (`--list`, coldfire.LIST_NEW): MACHINE SEL on the active track, the cursor walked to
  the top, then each row in order picked with YES (the track's sound+0xDE must become that
  type), NO (the menu must close), FLTR and SYN drawn.
- **filters** (`--filters`, dnfw.mfx.coldfire.LIST_NEW; v0.632): the same through the FLTR column:
  stock's six filters and the Monomachine effects after them, each picked, its page's names read.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import struct
import sys

HERE = pathlib.Path(os.environ.get("DNFW_SCRIPTS", pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(HERE))

from emulib.machine import Machine                              # noqa: E402
from emulib.panel import DOWN, NO, RIGHT, UP, YES, Panel        # noqa: E402

FUNC, SRC, FLTR = (2, 0), (0, 1), (0, 2)    # codes 17, 2, 3
TRK, TRIG1 = (1, 7), 25                     # [TRK] code 16; [TRIG 1..16] codes 25..40
KIT = 0x800052A0                            # the live kit; sound t at + 52 + 1163 t
SOUND_TYPE = 0xDE
ACTIVE = 0x42431A6C                         # the UI's active track (byte)
REDRAW = 0x4011D32A                         # the UI loop's draw of every view on its screen
REPORTER = 0x4011EA6A                       # the firmware's EXCEPTION reporter
LOW_END = 0x3FFFFFFF                        # below DDR: nothing of ours may read here
# v0.637: VOICE SETUP, 5 bytes a track in the live kit (+1 VOICES, 0 = DYN; +2 unison; +3 spread)
VOICE_SETUP = 0x5D20
VOICE = (6, 0)                              # [VOICE], code 49
# v0.640 (owner, 2026-11-24: "all instruments added should have unison set to 1"): every machine picked,
# stock's, the Machinedrum's and the FX machine's (21) included (0.648-t18: and T17's five, 22-26, missing from
# this table: the first gate run called SWAVE-SAW's VOICES 1 wrong on a track that was at DYN before the pick)
VOICES_START = {t: 1 for t in (*range(17), *range(18, 27))}
# v0.645 (owner, 2026-11-27, on rc4's M4 run, where the FX machine (21) picked from its new place in the list left
# VOICES at DYN: "i wouldnt consider that a fail. i think that has no effect"): the FX machine's VOICES is not checked
VOICES_ANY = {21}
VOICE_SHOTS = (5, 6, 8)


class Run:
    def __init__(self, snapshot, stock, png_dir):
        self.m = Machine(snapshot)
        self.uc = self.m.uc
        # a saved snapshot keeps only the regions the emulator mapped itself: the platform
        # loader's RAM copies (our CODE chunks) are not in it, so they go back where the loader
        # put them, as every snapshot harness does (emu_waverider_menu.py); their data and BSS
        # start again from the image
        image = pathlib.Path(snapshot + ".section_3_MAIN_OS.bin").read_bytes()
        if len(image) > len(stock):
            sys.path.insert(0, str(HERE.parent / "src"))
            from dnfw.mods import platform       # noqa: PLC0415
            for va, blob in platform.runtime(image):
                self.m.write(va, blob)
            self.m.flush()
        self.stock = stock
        self.panel = Panel(self.m, png_dir=png_dir)
        self.low, self.faults, self.poke, self.low_steps = [], [], None, {}
        from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
        from unicorn import m68k_const as K
        self.K = K
        self.uc.hook_add(UC_HOOK_MEM_READ, self._low, begin=0, end=LOW_END)
        self.uc.hook_add(UC_HOOK_CODE, self._reporter, begin=REPORTER, end=REPORTER)
        self.uc.hook_add(UC_HOOK_CODE, self._redraw, begin=REDRAW, end=REDRAW)

    def _low(self, uc, access, address, size, value, user):
        pc = uc.reg_read(self.K.UC_M68K_REG_PC)
        off = pc - 0x40000400
        if 0 <= off < len(self.stock) - 8 and bytes(uc.mem_read(pc, 8)) == self.stock[off:off + 8]:
            return                                  # stock's own (its boot-time byte at 0)
        self.low_steps[self.step] = self.low_steps.get(self.step, 0) + 1
        if len(self.low) < 8:
            sp = uc.reg_read(self.K.UC_M68K_REG_A7)
            words = struct.unpack(">32I", bytes(uc.mem_read(sp, 128)))
            callers = [f"{v:#010x}" for v in words if 0x40000400 <= v < 0x40220000][:6]
            self.low.append({"address": f"{address:#010x}", "pc": f"{pc:#010x}", "callers": callers,
                             "step": self.step})

    def _reporter(self, uc, address, size, user):
        a2 = uc.reg_read(self.K.UC_M68K_REG_A2)
        self.faults.append({"record": bytes(uc.mem_read(a2, 16)).hex(), "step": self.step})

    def _redraw(self, uc, address, size, user):
        if self.poke is None or self.poke.get("done"):
            return
        kit = struct.unpack(">I", bytes(uc.mem_read(KIT, 4)))[0]
        if not 0x40000000 <= kit < 0x50000000:
            return
        for t in range(16):
            uc.mem_write(kit + 52 + 1163 * t + SOUND_TYPE, bytes([self.poke["type"] & 0xFF]))
        self.poke["done"] = True

    step = "start"

    def types(self):
        kit = self.m.long(KIT)
        return [struct.unpack(">b", self.m.read(kit + 52 + 1163 * t + SOUND_TYPE, 1))[0] for t in range(16)]

    def frame(self):
        f = self.panel.capture.frames
        return bytes(f[-1]) if f else b""

    def tap(self, key, after=None):
        n = self.panel.frames()
        self.panel.tap(key) if after is None else self.panel.tap(key, after=after)
        return self.panel.frames() - n

    def machine_sel(self):
        self.panel.hold(FUNC, 3_000_000)
        self.panel.tap(SRC, after=3_000_000)
        self.panel.let_go(FUNC)
        self.panel.settle(10_000_000)


def code_key(code):
    return ((code - 1) // 8, (code - 1) % 8)


def tracks(a, stock, mod_types) -> dict:
    """Each track whose machine is one of ours, made the active track ([TRK] + [TRIG n]) and its
    FLTR and SYN pages drawn: every cell of a stock page (FLTR) asks wr_label, the SYN page is
    ours or stock's by machine."""
    r = Run(a.snapshot, stock, a.png_dir)
    r.step = "settle"
    r.panel.settle(20_000_000)
    rows, ok = [], True
    kinds = r.types()
    for t in range(16):
        if kinds[t] not in mod_types:
            continue
        r.step = f"track {t + 1} (type {kinds[t]})"
        r.panel.hold(TRK, 3_000_000)
        r.panel.tap(code_key(TRIG1 + t), after=3_000_000)
        r.panel.let_go(TRK)
        active = r.m.read(ACTIVE, 1)[0]
        before = r.frame()
        r.tap(FLTR)
        fltr = r.frame()
        r.tap(SRC)
        syn = r.frame()
        r.panel.screen(f"track{t + 1:02d}_type{kinds[t]}_syn")
        row = {"track": t + 1, "type": kinds[t], "active": active == t,
               "fltr_drawn": fltr != before, "syn_drawn": syn != fltr}
        row["ok"] = all(v for k, v in row.items() if k not in ("track", "type"))
        ok = ok and row["ok"]
        rows.append(row)
        print(f"  {'ok  ' if row['ok'] else 'FAIL'}  track {t + 1}, type {kinds[t]}: "
              f"{'active' if row['active'] else 'NOT made active'}; FLTR {'drawn' if row['fltr_drawn'] else 'NOT drawn'}, "
              f"SYN {'drawn' if row['syn_drawn'] else 'NOT drawn'}", flush=True)
    facts = {"every track of ours drawn": ok and bool(rows), "no read below 0x40000000 by our code": not r.low,
             "no EXCEPTION": not r.faults}
    return {"ok": all(facts.values()), "facts": facts, "rows": rows, "low": r.low, "low_steps": r.low_steps,
            "faults": r.faults}


def _range(spec, n):
    """v0.644: "A:B" (picks A..B-1 of N), or all of them"""
    if not spec:
        return 0, n
    lo, hi = (int(x) for x in spec.split(":"))
    if not 0 <= lo < hi <= n:
        raise SystemExit(f"range {spec} is not inside 0:{n}")
    return lo, hi


def sample_selector_icon(panel, frame):
    """Compare the completed panel with the seven capsule extents measured on DT2 OS 1.17."""
    lit = set(panel.panel.lit(frame))
    observed = {(x, y) for x, y in lit if 6 <= x < 44 and 15 <= y < 40}
    expected = set()
    for left, radius in ((8, 7), (13, 9), (18, 5), (23, 7), (28, 3), (33, 2), (38, 1)):
        for offset in range(4):
            extent = radius - int(offset in (0, 3))
            expected.update((left + offset, y) for y in range(27 - extent, 28 + extent))
    return observed == expected


MNM_ICON_TYPES = (22, 23)                   # 0.648-t18: GND SIN, NOIS: MACHINE SEL shows the Monomachine's logo


def mnm_logo() -> set:
    """0.648-t18: the Monomachine's logo as MACHINE SEL draws it, its lit pixels (x, row from the top): msel_logos.h's
    MSEL_MNM at its own x and row (md_page.c's msel_picture: bit r of column c lit at x + c, row + r)"""
    import re
    text = (pathlib.Path(__file__).resolve().parents[1] / "csrc" / "waverider" / "msel_logos.h").read_text()
    cols = [int(v, 16) for v in re.search(r"MSEL_MNM\[\d+\] = \{([^}]*)\}", text).group(1).replace(",", " ").split()]
    x, row, w, h = (int(v) for v in re.search(r"\{(\d+), (\d+), (\d+), (\d+), MSEL_MNM\}", text).groups())
    assert len(cols) == w and all(c >> h == 0 for c in cols)
    return {(x + c, row + r) for c in range(w) for r in range(h) if cols[c] >> r & 1}


def mnm_selector_icon(panel, frame):
    """0.648-t18: MACHINE SEL's picture area (columns 0..46, rows 12..41, around the logo's 4..43 and 17..36) lit
    exactly as the Monomachine's logo: every pixel of it and nothing else (stock's picture or another logo fails)"""
    lit = set(panel.panel.lit(frame))
    observed = {(x, y) for x, y in lit if 0 <= x < 47 and 12 <= y < 42}
    return observed == mnm_logo()


def sweep(a, stock, order, lo=0, hi=None) -> dict:
    """v0.644: picks LO..HI-1 of ORDER (all by default). A shard that starts past the first pick picks the row
    before its first one again (a lead-in, checked as any pick): every change from one row to the next is still
    made somewhere, as the one process walking the whole list made it (ship_gate's machines step runs the
    shards at once, each from the same power-on)"""
    hi = len(order) if hi is None else hi
    start = max(lo - 1, 0)
    r = Run(a.snapshot, stock, a.png_dir)
    r.step = "settle"
    r.panel.settle(20_000_000)
    track = r.m.read(ACTIVE, 1)[0]
    # The constructor uses a separate guest sound so an edited kit remains intact.
    from emu_encoder_trace import guest
    fresh_sound = r.m.alloc(1163)
    atk_slot = 20 + 2 * 81
    picks, ok = [], True
    prev_voices = r.m.read(r.m.long(KIT) + VOICE_SETUP + 5 * track + 1, 1)[0]
    r.step = "MACHINE SEL"
    r.machine_sel()
    for _ in range(len(order) + 4):           # to the top (dividers are skipped)
        r.panel.tap(UP)
    for i in range(start, hi):
        t = order[i]
        r.step = f"pick {i} (type {t})"
        if i > start:
            r.machine_sel()
            r.panel.tap(DOWN)
        else:                                 # v0.644: a shard's first row, from the top
            for _ in range(i):
                r.panel.tap(DOWN)
        menu = r.frame()
        sample_icon_matches = True
        if 8 <= t <= 13:
            sample_icon_matches = sample_selector_icon(r.panel, menu)
            r.panel.screen(f"sample-selector-{t}")
        mnm_icon = mnm_selector_icon(r.panel, menu)  # 0.648-t18: every row's, required of GND's (MNM_ICON_TYPES)
        if t in MNM_ICON_TYPES:
            r.panel.screen(f"mnm-selector-{t}")
        r.panel.tap(YES)
        r.panel.settle(10_000_000)
        got = r.types()[track]
        shot = r.panel.screen(f"pick{i:02d}_{t}")
        r.panel.tap(NO)
        closed = r.frame()
        r.tap(FLTR)
        fltr = r.frame()
        r.tap(SRC)
        syn = r.frame()
        row = {"i": i, "want": t, "got": got, "menu_closed": closed != menu,
               "fltr_drawn": fltr != closed, "syn_drawn": syn != fltr, "screen": shot, "lead_in": i < lo}
        # v0.637 (owner): one of our instruments starts with VOICE SETUP's VOICES at 1 (the
        # Monomachine's, the sample machines) or 2 (the Machinedrum's); a stock pick leaves it
        voices = r.m.read(r.m.long(KIT) + VOICE_SETUP + 5 * track + 1, 1)[0]
        want_v = VOICES_START.get(t)
        # FR-04: stock preserves a live track's common AMP parameters when its
        # machine changes. Exercise the sound constructor to check fresh defaults.
        r.m.write(fresh_sound + atk_slot, bytes.fromhex("3300"))
        guest(r.m, 0x400E7D4C, fresh_sound, 0, t, 0)
        row["attack"] = r.m.word(fresh_sound + atk_slot)
        row["attack_ok"] = t == 4 or row["attack"] == 0  # MIDI has no AMP envelope
        row["voices"] = voices
        row["voices_ok"] = (True if t in VOICES_ANY else
                            voices == want_v if want_v is not None else voices == prev_voices)
        prev_voices = voices
        if t in VOICE_SHOTS:
            r.tap(VOICE)
            r.panel.screen(f"voice_setup_{t}")
            r.panel.tap(NO)
            r.panel.settle(10_000_000)
        row["sample_icon_matches"] = sample_icon_matches
        row["mnm_icon"] = mnm_icon
        row["mnm_icon_ok"] = mnm_icon if t in MNM_ICON_TYPES else True
        row["ok"] = got == t and sample_icon_matches and row["menu_closed"] and row["fltr_drawn"] and row["syn_drawn"] and row["voices_ok"] and row["attack_ok"] and row["mnm_icon_ok"]
        ok = ok and row["ok"]
        picks.append(row)
        print(f"  {'ok  ' if row['ok'] else 'FAIL'}  pick {i:2d}: type {t:2d} -> track {track + 1} has {got}"
              f"{'' if row['menu_closed'] else '; the menu did not close'}"
              f"{'' if row['fltr_drawn'] and row['syn_drawn'] else '; a page did not draw'}"
              f"; VOICES {row['voices'] or 'DYN'}{'' if row['voices_ok'] else ' (WRONG)'}"
              f"; FR-04 ATK {row['attack']:#06x}{'' if row['attack_ok'] else ' (WRONG)'}"
              + (f"; Monomachine logo {'shown' if mnm_icon else 'NOT shown'}" if t in MNM_ICON_TYPES else ""), flush=True)
    facts = {"every row picked, in the list's order": ok and len(picks) == hi - start,
             "0.648-t18: GND-SIN and GND-NOIS show the Monomachine's logo in MACHINE SEL, pixel for pixel":
                 all(p["mnm_icon"] for p in picks if p["want"] in MNM_ICON_TYPES),
             "FR-04: fresh audio sounds created for each machine start with AMP ATK zero":
                 all(p["attack_ok"] for p in picks) and len(picks) == hi - start,
             "v0.640: every machine picked, stock's and ours, starts with VOICE SETUP's VOICES at 1 (v0.645: the FX "
             "machine's not checked, the owner's call)":
                 all(p["voices_ok"] for p in picks) and len(picks) == hi - start,
             "no read below 0x40000000 by our code": not r.low, "no EXCEPTION": not r.faults}
    return {"ok": all(facts.values()), "facts": facts, "track": track, "picks": picks, "range": [start, hi],
            "low": r.low, "low_steps": r.low_steps, "faults": r.faults}


SOUND_FILTER = 0xDF
RECORD_TABLE = 0x401F7F94                   # the parameter records, 60 bytes each; the short name's pointer at +0x30
ENC_E = 4                                   # encoder E: an effect's FB (v0.637; Multi-Mode's FREQ)
ENC_G = 6                                   # encoder G: the FLTR page's TYPE (an effect's LP or nothing, v0.637)
ENC_H = 7                                   # encoder H: page 2's RSET (an effect's TRIG)


def filters(a, stock, order, named, starts=None, lo=0, hi=None) -> dict:
    """v0.632, the Monomachine effects in the filter slot (docs/mfx.md). From the FLTR page, MACHINE
    SEL opens on its FLTR column: the cursor walked to the top, then each row of the list in order
    picked with YES (the track's sound+0xDF must become that type), NO (the menu must close), and
    the FLTR page drawn: on an effect every record of NAMED's carries that effect's name (what the
    page, the LFO destinations and the header show), on a stock filter stock's own; then the first
    row again, and stock's names are back. On each effect its TYPE cell (encoder G: the wet filter's
    low .. high pass, drawn by the page's own curve) follows its knob, and page 2 (FLTR again) shows,
    its TRIG cell (encoder H, the stock RSET) following its knob. NAMED: {type: {record id: short name}}."""
    # v0.645: a -1 in the list is its divider row (the spacer between the stock filters and the effects): drawn,
    # never a pick (the cursor steps over it, as over MACHINE SEL's own dividers): the picks are the rest
    order = [t for t in order if t >= 0]
    r = Run(a.snapshot, stock, a.png_dir)
    # This extended sequence crosses RTOS critical sections. The DMA bytes
    # arrive immediately, but the panel interrupt cannot preempt a masked task.
    r.panel.use_uart_priority()
    r.step = "settle"
    r.panel.settle(20_000_000)
    track = r.m.read(ACTIVE, 1)[0]
    ids = sorted({int(i) for names in named.values() for i in names})

    def cstr(va):
        raw = bytes(r.m.read(va, 24))
        return raw[:raw.index(0)].decode("latin-1") if 0 in raw else "?"

    def shorts():
        return {i: cstr(r.m.long(RECORD_TABLE + 60 * i + 0x30)) for i in ids}

    starts = starts or {}

    def knob_of(rid):
        """v0.637: record RID's value in the active track's sound (its slot, record +4), as 0..127 (an
        ON/OFF record 0/1): (value - min) >> 8, the page's own reading"""
        rec = RECORD_TABLE + 60 * rid
        slot, lo, hi = r.m.long(rec + 4), r.m.long(rec + 8), r.m.long(rec + 12)
        kit = r.m.long(KIT)
        v = struct.unpack(">H", bytes(r.m.read(kit + 52 + 1163 * track + 0x14 + 2 * slot, 2)))[0]
        return (1 if v - lo else 0) if hi <= 0x100 else (v - lo) >> 8

    def filt():
        kit = r.m.long(KIT)
        return struct.unpack(">b", r.m.read(kit + 52 + 1163 * track + SOUND_FILTER, 1))[0]
    r.step = "FLTR page"
    r.tap(FLTR)
    r.panel.settle(10_000_000)
    stock_names, first = shorts(), filt()
    picks, ok = [], True
    # v0.637 (the owner's v0.636 ask: "When Func + Syn is pressed, it should default to the instrument
    # page"): MACHINE SEL opened from the FLTR page shows what it shows from the SYN page (the SYN
    # column, on the track's machine); stock opened the FLTR column there
    r.step = "MACHINE SEL from the FLTR page"
    r.machine_sel()
    from_fltr = r.frame()
    r.panel.screen("msel_from_fltr")
    r.panel.tap(NO)
    r.panel.settle(10_000_000)
    r.tap(SRC)
    r.panel.settle(10_000_000)
    r.step = "MACHINE SEL from the SYN page"
    r.machine_sel()
    from_syn = r.frame()
    r.panel.screen("msel_from_syn")
    r.panel.tap(NO)
    r.panel.settle(10_000_000)
    r.tap(FLTR)
    r.panel.settle(10_000_000)
    syn_first = from_fltr == from_syn
    r.step = "MACHINE SEL"

    def fltr_col():
        """v0.637: FUNC + SRC opens MACHINE SEL on the SYN column on every page (the owner's v0.636
        ask, coldfire.MSEL_OPEN_SITE); RIGHT shows the FLTR column, from its top (gate colsw)"""
        r.machine_sel()
        r.panel.tap(RIGHT)
        r.panel.settle(10_000_000)
    seq = list(order) + [order[0]]
    hi = len(seq) if hi is None else hi             # v0.644: picks LO..HI-1, the row before LO first (sweep())
    start = max(lo - 1, 0)
    for i in range(start, hi):
        t = seq[i]
        r.step = f"filter pick {i} (type {t})"
        fltr_col()                              # each pick from the column's top: UP past it, DOWN i
        for _ in range(len(order) + 4):
            r.panel.tap(UP)
        for _ in range(i if i < len(order) else 0):     # the last pick: the first row again
            r.panel.tap(DOWN)
        menu = r.frame()
        r.panel.tap(YES)
        r.panel.settle(10_000_000)
        got = filt()
        shot = r.panel.screen(f"filter{i:02d}_{t}_menu")
        r.panel.tap(NO)
        r.panel.settle(10_000_000)
        page = r.frame()
        r.panel.screen(f"filter{i:02d}_{t}_page")
        have, want = shorts(), {int(k): v for k, v in named.get(str(t), {}).items()} or stock_names
        row = {"i": i, "want": t, "got": got, "menu_closed": page != menu,
               "names": have == {**stock_names, **want}, "screen": shot, "lead_in": i < lo}
        if str(t) in starts:                    # v0.637: the effect's start values, as the pick left them
            want_s = {int(k): v for k, v in starts[str(t)].items()}
            got_s = {rid: knob_of(rid) for rid in want_s}
            row["start"] = got_s
            row["start_ok"] = got_s == want_s
        if str(t) in named:                     # v0.637: FB (E) down and back; page 2's TRIG off and on
            # (v0.642: each frame read after the screen has had its redraw. A frame read straight after the
            # encoder's let-go is the last one composed, which can still be the one from before the turn: rc3's
            # code is 8 bytes longer than rc2's, the redraw landed after the read, and FLANGER's FB "did not
            # follow" on the M4 bench, 2026-11-26; rc2's read had caught it mid-redraw)
            r.panel.push_and_turn(ENC_E, 40, times=3)
            r.panel.settle(10_000_000)
            up = r.frame()
            r.panel.screen(f"filter{i:02d}_{t}_fb_up")
            r.panel.push_and_turn(ENC_E, -40, times=4)
            r.panel.settle(10_000_000)
            down = r.frame()
            e_retried = down == up                  # (v0.643 rc3: as TRIG's below, a turn that changed nothing
            if e_retried:                           # is made once more and said)
                r.panel.push_and_turn(ENC_E, -40, times=4)
                r.panel.settle(10_000_000)
                down = r.frame()
            r.tap(FLTR)
            r.panel.settle(10_000_000)
            p2 = r.frame()
            r.panel.screen(f"filter{i:02d}_{t}_page2")
            has_trig = named.get(str(t), {}).get("50") == "TRIG"    # (v0.637: MNM FILT / DLY have none)
            # v0.643 rc3 (the M4 bench, 2026-11-27): RING MOD's TRIG stayed ON after this turn on rc2 and rc3
            # alone, every screen before it byte for byte v0.642 rc3's (which turned it OFF), and the pick alone
            # turned it here: the firmware sums an encoder's messages and lets a turn after a rest go, so whether
            # two messages land depends on where the run stands, not on the cell. A turn that changed nothing is
            # made once more (and said in the row); a cell that never follows its knob still fails
            retried = ["E down"] if e_retried else []
            r.panel.push_and_turn(ENC_H, -40, times=2)
            r.panel.settle(10_000_000)
            off = r.frame()
            if has_trig and off == p2:
                retried.append("off")
                r.panel.push_and_turn(ENC_H, -40, times=2)
                r.panel.settle(10_000_000)
                off = r.frame()
            r.panel.screen(f"filter{i:02d}_{t}_trig_off")
            r.panel.push_and_turn(ENC_H, 40, times=2)
            r.panel.settle(10_000_000)
            on = r.frame()
            if has_trig and on == off:
                retried.append("on")
                r.panel.push_and_turn(ENC_H, 40, times=2)
                r.panel.settle(10_000_000)
                on = r.frame()
            row["trig_retried"] = retried
            r.tap(FLTR)
            r.panel.settle(10_000_000)
            # E followed its knob: the screen after turning it up differs from the one after turning it
            # down (v0.642: not "up differs from the page": MNM DELAY's DWID starts at its top, so turning it
            # up changes nothing once the value's pop-up has gone; rc2 and rc3 passed only on the pop-up,
            # read before it went, and with the redraw waited for, the M4 bench's 05:00 run failed it)
            row["trig_cell"] = down != up and p2 != down and (
                off != p2 and on != off if has_trig else True)
        row["ok"] = got == t and row["menu_closed"] and row["names"] and row.get("trig_cell", True) \
            and row.get("start_ok", True)
        ok = ok and row["ok"]
        picks.append(row)
        if row.get("trig_retried"):
            print(f"  note  filter pick {i:2d}: turned again ({', '.join(row['trig_retried'])}): the first turn "
                  "changed nothing")
        print(f"  {'ok  ' if row['ok'] else 'FAIL'}  filter pick {i:2d}: type {t:2d} -> track {track + 1} has {got}"
              f"{'' if row['menu_closed'] else '; the menu did not close'}"
              f"{'' if row['names'] else '; names ' + str(have)}"
              f"{'' if row.get('trig_cell', True) else '; FB or page 2s TRIG did not follow its knob'}"
              f"{'' if row.get('start_ok', True) else '; start values ' + str(row.get('start'))}", flush=True)
    facts = {"the track started on a stock filter": 0 <= first <= 5,
             "v0.637: MACHINE SEL opens on the SYN column from the FLTR page too": syn_first,
             "every row of the FLTR list picked, in its order, and the first again": ok and len(picks) == hi - start,
             "no read below 0x40000000 by our code": not r.low, "no EXCEPTION": not r.faults}
    return {"ok": all(facts.values()), "facts": facts, "track": track, "picks": picks, "stock_names": stock_names,
            "range": [start, hi], "low": r.low, "low_steps": r.low_steps, "faults": r.faults}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--snapshot", required=True, help="scripts/emu_machine_boot.py's saved machine (the build's own boot)")
    p.add_argument("--stock", required=True, help="stock section_3_MAIN_OS.bin (what counts as stock's code)")
    p.add_argument("--list", default="", help="MACHINE SEL's types in order (coldfire.LIST_NEW); empty: no sweep")
    p.add_argument("--mod-types", default="", help="our machine types: each track holding one is drawn")
    p.add_argument("--filters", default="", help="the FLTR list's types in order (dnfw.mfx.coldfire.LIST_NEW); "
                                                 "empty: no filter sweep")
    p.add_argument("--filter-names", default=None, help="JSON: {effect type: {record id: short name}} (dnfw.mfx.pages)")
    p.add_argument("--filter-start", default=None, help="JSON: {effect type: {record id: 0..127}} (dnfw.mfx.pages "
                                                         "START, v0.637): each read after the effect's pick")
    p.add_argument("--list-range", default="", help="v0.644: A:B, picks A..B-1 of --list only (a shard), the row before "
                                                     "A picked first again")
    p.add_argument("--filter-range", default="", help="v0.644: A:B, picks A..B-1 of the FLTR picks (--filters, then the "
                                                       "first again) only, the row before A picked first again")
    p.add_argument("--png-dir", default="out/machine-sweep")
    p.add_argument("--json", default=None)
    a = p.parse_args()
    stock = pathlib.Path(a.stock).read_bytes()
    result = {"tracks": None, "sweep": None, "filters": None}
    mod = {int(x) for x in a.mod_types.split(",") if x.strip()}
    if mod:
        result["tracks"] = tracks(a, stock, mod)
        tr = result["tracks"]
        print(f"  {'ok  ' if tr['ok'] else 'FAIL'}  our machines' pages, track by track"
              + "".join(f"\n        read of {row['address']} at pc {row['pc']} during {row['step']} "
                        f"(callers {' '.join(row['callers'])})" for row in tr["low"][:2]))
    if a.list:
        order = [int(x) for x in a.list.split(",")]
        result["sweep"] = sweep(a, stock, order, *_range(a.list_range, len(order)))
        s = result["sweep"]
        print(f"  {'ok  ' if s['ok'] else 'FAIL'}  MACHINE SEL sweep, {len(s['picks'])} pick(s)"
              + "".join(f"\n        read of {row['address']} at pc {row['pc']} during {row['step']} "
                        f"(callers {' '.join(row['callers'])})" for row in s["low"][:2])
              + "".join(f"\n        {n} read(s) below 0x40000000 during {k}" for k, n in s["low_steps"].items()))
    if a.filters:
        named = json.loads(pathlib.Path(a.filter_names).read_text()) if a.filter_names else {}
        starts = json.loads(pathlib.Path(a.filter_start).read_text()) if a.filter_start else {}
        forder = [int(x) for x in a.filters.split(",")]
        result["filters"] = filters(a, stock, forder, named, starts, *_range(a.filter_range, len(forder) + 1))
        f = result["filters"]
        print(f"  {'ok  ' if f['ok'] else 'FAIL'}  FLTR list sweep, {len(f['picks'])} pick(s)"
              + "".join(f"\n        read of {row['address']} at pc {row['pc']} during {row['step']} "
                        f"(callers {' '.join(row['callers'])})" for row in f["low"][:2]))
    for part, v in result.items():
        for k, ok_ in ((v or {}).get("facts") or {}).items():
            if not ok_:
                print(f"  FAIL  {part}: {k}")
    good = all(v is None or v["ok"] for v in result.values())
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps(result, indent=1))
    print(f"\n  machine sweep: {'PASS' if good else 'FAIL'}")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())

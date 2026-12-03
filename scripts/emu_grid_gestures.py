"""Drive the PAGE loop mask and ordinary held-step parameter locks through the physical panel."""
import argparse
import gc
import hashlib
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src")]
from emu_slides import APPLY, BITMAP_CLEAR, BUILD, LIST_BYTES, LOAD, REC, RECS, SAVE, SRC, SYNC, TABLE_BYTES, idx
from emu_slides_paths import APP, CUR_A, GET_LEN, PAGE, RECORD, SET_LEN, Paths, key
from emu_v0647_locks import prepare


class Gestures:
    def __init__(self, args, report):
        self.layout = json.loads(args.layout.read_text())["layout"]
        self.report = report
        stock = args.stock_sections / "section_3_MAIN_OS.bin"
        self.m, self.panel = prepare(SimpleNamespace(main=args.sections / stock.name, stock=stock,
            snapshot=args.snapshot, png_dir=args.out / "frames"))
        self.panel.use_uart_priority()
        self.paths = Paths(self.m, self.panel, self.layout, lambda *a: None, {})
        self.faults = list(self.m.m.faults)
        self.masks = [0] * 8

    def key(self, code, down, dwell=2_500_000):
        row, bit = key(code)
        if down:
            self.masks[row] |= 1 << bit
        else:
            self.masks[row] &= ~(1 << bit)
        p = self.panel
        self.m.pc = p.panelin.buttons(p.receiver, p.profile, row, self.masks[row])
        p.settle(dwell)

    def tap(self, code):
        self.key(code, True)
        self.key(code, False, 4_000_000)

    def turn(self, encoder, delta):
        p = self.panel
        self.m.pc = p.panelin.encoder(p.receiver, p.profile, encoder, delta)
        p.settle(5_000_000)

    def pages(self):
        m, s = self.m, self.paths
        self.tap(RECORD)
        pat = s.pattern()
        length = 128
        s.call(SET_LEN, pat, length)
        ctx = s.ctx()
        model = s.call(CUR_A, s.call(APP))
        seq = s.call(m.long(m.long(ctx) + 40), ctx)
        recorder = m.long(0x446478C8)
        note_words = bytes(m.read(s.P, 128 * 2))
        prior_locks = s.now()
        assert (s.call(0x40055CCA, m.long(0x446478C8)) & 255) == 1
        from unicorn import UC_HOOK_CODE
        from unicorn.m68k_const import UC_M68K_REG_A2
        edit_model = []
        def on_page_trig(uc, address, size, user):
            if not edit_model:
                view = uc.reg_read(UC_M68K_REG_A2)
                edit_model.append(m.long(view + 0x80))
        handle = m.uc.hook_add(UC_HOOK_CODE, on_page_trig, begin=0x4006BEDC, end=0x4006BEDC)
        m.flush()
        want = 0
        rows = self.report["page_loops"] = []

        def check():
            mask = s.call(0x4003B6A0, model) & 255
            size = m.read(seq + 0x5A4, 1)[0]
            steps = list(struct.unpack(f">{size}H", m.read(seq + 0x5A5, size * 2))) if size else []
            actual = [step for step in range(length) if want & (1 << (step // 16))]
            assert (mask, steps) == (want, actual), ("playback page map", mask, want, steps, actual)
            assert s.call(GET_LEN, pat) & 65535 == length
            assert not any(m.read(recorder + 600, 16)), "PAGE chord also selected a note trig"
            assert bytes(m.read(s.P, 128 * 2)) == note_words, "PAGE chord changed the pattern trigs"
            if edit_model:
                assert s.call(0x40046D9E, edit_model[0]) == 0, "PAGE chord changed the edit page"
        check()
        self.key(PAGE, True, 1_500_000)
        for page in (1, 8, 3, 7, 2, 6, 4, 5):
            self.key(24 + page, True, 40_000_000 if page == 3 else 2_500_000)
            want ^= 1 << (page - 1)
            check()
            if page == 5:
                self.key(PAGE, False)
            self.key(24 + page, False)
            check()
            rows.append({"row": "top", "page": page, "loop_mask": want})
        self.panel.screen("pages-all-eight")
        self.key(PAGE, True, 42_000_000)
        for page in range(1, 9):
            self.key(32 + page, True)
            want ^= 1 << (page - 1)
            self.key(32 + page, False)
            check()
            rows.append({"row": "bottom", "page": page, "loop_mask": want})
        self.key(PAGE, False)
        check()
        self.tap(PAGE)
        assert s.call(0x40046D9E, edit_model[0]) == 1, "bare PAGE failed to advance the edit page"
        s.call(0x40049A96, edit_model[0], 0)
        length = 37
        s.call(SET_LEN, pat, length)
        self.key(PAGE, True)
        self.tap(27)
        want = 4
        check()
        self.tap(27)
        want = 0
        self.key(PAGE, False)
        check()
        self.report["partial_page"] = {"length": 37, "page": 3, "steps": [33, 34, 35, 36, 37]}
        assert s.now() == prior_locks, "PAGE chord changed parameter locks"
        m.uc.hook_del(handle)
        print("PASS all eight playback pages, both rows, unchanged edit page and pattern length", flush=True)

    def locks(self, sampler):
        from dnfw.sampler import machines
        m, s = self.m, self.paths
        if sampler:
            owner = s.call(APP)
            s.call(self.layout["smp_machine_commit"], owner + 0xF4, 0, machines.TYPE_OF["ONESHOT"], 1, 1)
        self.tap(2 if sampler else 3)
        name = "oneshot-start" if sampler else "stock-filter-cutoff"
        slot = 26 if sampler else 67
        sound = m.long(0x800052A0) + 52
        val = sound + 20 + 2 * slot
        # Keep both directions open on START, whose project default is zero.
        if sampler:
            m.write(val, struct.pack(">H", 0x2000))
        base = m.word(val)
        other = 0x4400
        self.tap(30)  # a control on step 6
        assert s.set_stock(slot, 5, other)
        for trig in (26, 34):
            self.tap(trig)
        def values():
            assert m.word(val) == base, "the held edit changed the live sound"
            lane = s.now().get((slot, 0), (65535,) * 128)
            assert lane[5] == other and all(v == 65535 for i, v in enumerate(lane) if i not in (1, 5, 9))
            return [lane[1], lane[9]]
        assert values() == [65535, 65535]
        self.panel.screen(name + "-unlocked")
        self.key(26, True)
        self.turn(4, 0)
        assert values() == [65535, 65535], "zero movement created a parameter lock"
        self.turn(4, 1)
        first = values()
        assert first[0] != 65535 and first[1] == 65535, ("a single detent must create a step lock", first)
        self.panel.screen(name + "-first-held")
        for _ in range(4):
            self.turn(4, 8)
        changed = values()
        assert changed[0] > first[0], (base, first, changed)
        self.key(34, True)
        for _ in range(3):
            self.turn(4, -8)
        multi = values()
        assert multi[0] < changed[0] and multi[1] < base, (first, changed, multi)
        self.panel.screen(name + "-two-held")
        self.key(26, False)
        self.turn(4, -12)
        self.turn(4, -12)
        after = values()
        assert after[0] == multi[0] and after[1] < multi[1], (multi, after)
        self.key(34, False)
        assert values() == after
        self.panel.screen(name)
        stored, restored = m.alloc(REC * RECS), m.alloc(TABLE_BYTES)
        s.call(SAVE, stored, s.tbl)
        s.call(LOAD, restored, stored)
        rendered = {}
        for step, expected in ((1, after[0]), (5, other), (9, after[1]), (13, base)):
            s.call(SYNC, sound, 0)
            s.call(BITMAP_CLEAR, 0)
            entry = m.alloc(LIST_BYTES)
            s.call(BUILD, 0, entry, restored, sound + 48, step, step, 0)
            s.call(APPLY, 0, entry, SRC)
            actual = m.word(SRC + 2 * idx(0, slot))
            assert actual == expected, ("reloaded step to voice", step, expected, actual)
            rendered[str(step + 1)] = actual
        print(f"PASS {name} first detent, multiple held steps and saved voice values {rendered}", flush=True)
        self.report[name] = dict(first_detent=first, solo=changed, two_steps=multi,
                                 released_one=after, track_value=base, voice=rendered)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("sections", "stock-sections", "snapshot", "out"):
        ap.add_argument("--" + name, required=True, type=Path)
    ap.add_argument("--layout", type=Path)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    a.layout = a.layout or a.sections / "waverider_layout.json"
    if not a.layout.is_file():
        a.layout = HERE.parent / "src/dnfw/mods/waverider_code.json"
    result = dict(passed=False, section3_sha256=hashlib.sha256((a.sections / "section_3_MAIN_OS.bin").read_bytes()).hexdigest())
    errors = {}
    for name in ("page_loops", "stock_filter", "oneshot_start"):
        print(f"Running {name} on {result['section3_sha256'][:12]}", flush=True)
        g = None
        try:
            g = Gestures(a, result)
            if name == "page_loops":
                g.pages()
            else:
                g.tap(RECORD)
                g.locks(name == "oneshot_start")
            assert g.faults == g.m.m.faults, "new ColdFire faults"
        except Exception as exc:
            errors[name] = repr(exc)
            print(f"FAIL {name} {exc!r}", flush=True)
        finally:
            del g
            gc.collect()
    result["errors"] = errors
    result["passed"] = not errors
    (a.out / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())

"""Isolated DDRW host-control worker with a synthetic reciprocal fixture.

These exercise generated dispatch and the real DSL host/rate instructions. They
are not a replacement for the assembled SHARC/ColdFire firmware shipping gate.
Run through test_ddrw_dispatch.py. No audio/reference-table test is performed.
"""

import unittest
from unittest import mock
import ast
from pathlib import Path
import sys

# Isolated worker only. These zero-filled, correctly sized tables exist solely
# to satisfy md.core's import-time layout calculation. The parent test
# launches a new process, so the real gate's ROM loaders and golden tests
# cannot inherit these substitutions.
from dnfw.md import rom as _md_rom
from dnfw.mnm import rom as _mnm_rom
_md_rom.host_table = lambda name: (0,) * _md_rom.HOST_TABLES[name][1]
_md_rom.dsp_table = lambda name: (0,) * _md_rom.DSP_TABLES[name][1]
_mnm_rom.available = lambda: False

from dnfw.md import core as K
from dnfw.md import voice
from dnfw.mnm import bench, core as C, ddrw, machines as MM
from dnfw.perc.dsl import Mem, Prog, bits, flt
from dnfw.perc import machines as PM


class _RateReady(Exception):
    pass


class _RateProbe(Prog):
    """Stop only after the production rate prefix has written its result."""

    def __init__(self, mem, rate_address):
        super().__init__("run", mem=mem)
        self.rate_address = rate_address

    def st(self, addr, source, note=""):
        super().st(addr, source, note)
        if addr == self.rate_address:
            raise _RateReady


class TestDdrwDispatch(unittest.TestCase):
    def setUp(self):
        self.layout = bench.layout()
        self.mem = Mem()
        # The production selector reads DDR. Supply controlled monotonic
        # inputs here. The exact original words are tested with the real ROM.
        for time in range(C.TIME_WORDS):
            reciprocal = round(2 ** 23 / (time + 1)) * C.Q23
            self.mem.put(self.layout.TIME_RECIP + 4 * time, bits(reciprocal))
        self.slot_a = self.layout.md.state
        self.slot_b = self.slot_a + K.MD_STRIDE

    def host(self, slot, time, tempo_word=14400):
        p = Prog("run", mem=self.mem)
        p.i[3] = slot
        knobs = (0, 64, 0, time, 0, 0, 0, 64)
        for k, value in enumerate(knobs):
            self.mem.put(slot + 4 * (K.INP0 + k), value << 7)
        MM._host_ddrw(p, self.layout.md)
        self.tempo(slot, tempo_word)

    def tempo(self, slot, raw):
        p = Prog("run", mem=self.mem)
        p.i[3] = slot
        address = PM.FRAME + 216
        self.mem.put(address, (self.mem.get(address) & 0xFFFF0000) | raw)
        MM._tempo_ddrw(p, self.layout.md)

    def rate(self, slot):
        p = _RateProbe(self.mem, self.layout.W["rate"])
        p.i[3] = slot
        with self.assertRaises(_RateReady):
            ddrw._half(p, self.layout)
        return flt(self.mem.get(self.layout.W["rate"]))

    def test_emitted_dispatch_keeps_distinct_ddrw_host(self):
        same = voice._same_code("host")
        index = {m.NAME: k for k, m in enumerate(voice.ALL)}
        d = index["DPRO-DDRW"]
        self.assertEqual(same[d], d)
        self.assertNotEqual(same[d], same[index["SID 6581"]])
        # The four genuinely shared hosts still use a single emitted body.
        ordinary = [index[name] for name in ("SID 6581", "DPRO-WAVE", "DPRO-DENS", "VO-6")]
        self.assertEqual(len({same[k] for k in ordinary}), 1)
        p = Prog("emit", prefix="ddrw_dispatch_test")
        p.spill = self.layout.md.C["ash"]
        voice._each(p, self.layout.md, "host")
        self.assertIn("---- DPRO-DDRW host ----", p.text())
        self.assertNotIn("DPRO-DDRW host: SID 6581's", p.text())

    def test_interleaved_voices_keep_their_time(self):
        self.host(self.slot_a, 16)
        rate_a = self.rate(self.slot_a)
        self.host(self.slot_b, 127, 21600)
        rate_b = self.rate(self.slot_b)
        # Distinct per-voice TIME and tempo snapshots. A subsequent render
        # refreshes each snapshot; one host must not overwrite the other.
        self.assertAlmostEqual(rate_a / rate_b, 128 / 17 * 120 / 180, places=5)
        # Host conversion is skipped on unchanged parameters in voice.advance.
        # Alternating renders must therefore recover each voice's own glide.
        for _ in range(4):
            self.assertEqual(self.rate(self.slot_a), rate_a)
            self.assertEqual(self.rate(self.slot_b), rate_b)

    def test_zero_time_on_another_voice_does_not_cancel_glide(self):
        self.host(self.slot_a, 127)
        slow = self.rate(self.slot_a)
        self.host(self.slot_b, 0)
        self.assertGreater(self.rate(self.slot_b), 0.99)
        self.assertEqual(self.rate(self.slot_a), slow)
        self.assertLess(slow, 0.001)

    def test_all_time_values_have_finite_monotonic_rates(self):
        rates = []
        for value in range(128):
            self.host(self.slot_a, value)
            rates.append(self.rate(self.slot_a))
        self.assertGreater(rates[0], 0.99)
        self.assertTrue(all(0 < rate <= C.TOP for rate in rates))
        self.assertTrue(all(a > b for a, b in zip(rates, rates[1:])))

    def test_glide_survives_machine_initialization(self):
        self.host(self.slot_a, 64)
        before = self.rate(self.slot_a)
        p = Prog("run", mem=self.mem)
        p.i[3] = self.slot_a
        ddrw.init(p, self.layout)
        self.assertEqual(self.rate(self.slot_a), before)
        self.assertGreater(ddrw.HOST_GLIDE, C.P0 + 7)
        self.assertLess(ddrw.HOST_GLIDE, K.NW)

    def test_global_tempo_zero_fine_and_bounds_preserve_adjacent_knob(self):
        slot = self.slot_a + 15 * K.MD_STRIDE
        adjacent = 0x5A3C0000
        self.mem.put(PM.FRAME + 216, adjacent)
        # An erroneous track-relative read sees this poison instead.
        self.mem.put((PM.FRAME + 216 + 146 * 15) & ~3, 0xFFFFFFFF)
        for raw in (0, 1, 3600, 14400, 14460, 14461, 36000, 65535):
            with self.subTest(raw=raw):
                self.tempo(slot, raw)
                got = flt(self.mem.get(slot + 4 * ddrw.HOST_GLIDE))
                want = (raw or 14400) / 5 * C.Q23
                self.assertAlmostEqual(got / want, 1.0, places=6)
                self.assertEqual(self.mem.get(PM.FRAME + 216) & 0xFFFF0000, adjacent)

    def test_live_tempo_refreshes_on_unchanged_voice_advance(self):
        slot = self.slot_b
        self.host(slot, 16, 14400)
        adapter = next(m for m in voice.ALL if m.NAME == ddrw.NAME)
        index = voice.ALL.index(adapter)
        for name, value in (("mach", index), ("dirty", 0), ("trg", 0), ("quiet", 0)):
            self.mem.put(slot + 4 * K.VW[name], value)
        self.mem.put(self.layout.md.C["mdb"], slot)
        seen = []
        def half(p, L):
            seen.append(flt(p.mem.get(slot + 4 * ddrw.HOST_GLIDE)))
            p.fconst(0, 0.25)
            for _ in range(16):
                p.stpost(4, 0)
        # Only waveform/pitch work is stubbed; the production advance,
        # no-dirty host decision, adapter, global read and two halves execute.
        with mock.patch.object(ddrw, "pitch", lambda p, L: None), \
             mock.patch.object(ddrw, "half", half), \
             mock.patch.object(adapter, "host", side_effect=AssertionError("unexpected host conversion")):
            for raw in (14400, 21600, 14461, 0):
                before = len(seen)
                address = PM.FRAME + 216
                self.mem.put(address, (self.mem.get(address) & 0xFFFF0000) | raw)
                p = Prog("run", mem=self.mem)
                p.spill = self.layout.md.C["ash"]
                p.i[3], p.i[4] = slot, 0x300000
                voice.advance(p, self.layout.md)
                self.assertEqual((p.i[3], p.i[4]), (slot, 0x300000))
                self.assertEqual(len(seen) - before, 2)
                want = (raw or 14400) / 5 * C.Q23
                for got in seen[before:]:
                    self.assertAlmostEqual(got / want, 1.0, places=6)
                self.assertEqual(self.mem.get(slot + 4 * K.VW["dirty"]), 0)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--baseline":
        baseline = Path(sys.argv[2])
        del sys.argv[1:3]
        targets = ((voice, "_same_code", "src/dnfw/md/voice.py"),
                   (MM, "_host_ddrw", "src/dnfw/mnm/machines.py"),
                   (ddrw, "_half", "src/dnfw/mnm/ddrw.py"))
        for module, name, path in targets:
            tree = ast.parse((baseline / path).read_text())
            node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
            namespace = dict(module.__dict__)
            if module is MM:
                constants = [n for n in tree.body if isinstance(n, ast.Assign)
                             and any(isinstance(t, ast.Name) and t.id in ("DDRW_FADE", "DDRW_RATE")
                                     for t in n.targets)]
                exec(compile(ast.Module(body=constants, type_ignores=[]), str(baseline / path), "exec"), namespace)
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(baseline / path), "exec"), namespace)
            setattr(module, name, namespace[name])
    unittest.main()

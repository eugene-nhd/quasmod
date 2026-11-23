"""Host-control regressions isolated from the full gate's real ROM loaders.

Each case executes the actual production DSL host/rate and emission code in a
fresh worker. Synthetic zero tables satisfy unrelated import-time layout, and
a controlled reciprocal fixture supplies the TIME selector's reads.
Waveform, original-table, and processor results are checked separately.
"""
from pathlib import Path
import os
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "test/ddrw_host_worker.py"

class TestDdrwDispatch(unittest.TestCase):
    def run_case(self, name):
        # Explicit reads let the gate input tracer account for the worker and
        # source files used by its isolated process.
        WORKER.read_bytes()
        for path in (ROOT / "src/dnfw").rglob("*.py"):
            path.read_bytes()
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT / "src")
        result = subprocess.run([sys.executable, str(WORKER),
            "TestDdrwDispatch." + name, "-v"], cwd=ROOT, env=env,
            text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_emitted_dispatch_keeps_distinct_ddrw_host(self):
        self.run_case(self._testMethodName)
    def test_interleaved_voices_keep_their_time(self):
        self.run_case(self._testMethodName)
    def test_zero_time_on_another_voice_does_not_cancel_glide(self):
        self.run_case(self._testMethodName)
    def test_all_time_values_have_finite_monotonic_rates(self):
        self.run_case(self._testMethodName)
    def test_glide_survives_machine_initialization(self):
        self.run_case(self._testMethodName)
    def test_global_tempo_zero_fine_and_bounds_preserve_adjacent_knob(self):
        self.run_case(self._testMethodName)
    def test_live_tempo_refreshes_on_unchanged_voice_advance(self):
        self.run_case(self._testMethodName)

if __name__ == "__main__":
    unittest.main()

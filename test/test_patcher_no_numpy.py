"""The in-browser patcher (Pyodide 0.27.7) loads no numpy, so the build must not need it.

v0.646's first bundle stopped in the browser: dnfw.mfx2.phaser imported numpy at the top, for a fit the 48 kHz
build never runs. The import now sits inside that fit, and scripts/web_bundle.py's rebuild from the zip alone
runs with numpy blocked, as the browser has it."""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_effect_ports_import_without_numpy():
    prog = ("import sys; sys.modules['numpy'] = None; sys.path.insert(0, 'src')\n"
            "from dnfw.mfx2 import chorus, flanger, phaser, reverb, mnmchain\n"
            "assert phaser.warp_poly(48000.0) == phaser.WARP_48K\n")
    r = subprocess.run([sys.executable, "-c", prog], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]


def test_bundle_rebuild_blocks_numpy():
    src = (ROOT / "scripts" / "web_bundle.py").read_text()
    assert "sys.modules['numpy'] = None" in src

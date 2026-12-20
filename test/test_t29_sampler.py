"""Compare T29's actual firmware helpers against an independent scalar reference."""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

def test_waveform_and_playhead(tmp_path):
    binary = tmp_path / "slice-scan"
    subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Werror", "-I", ROOT / "csrc/sampler",
                    ROOT / "test/t29_scan.c", "-o", binary], check=True)
    subprocess.run([binary], check=True)

def test_dense_position_reference(tmp_path):
    library = tmp_path / "positions.so"
    subprocess.run(["cc", "-std=c11", "-O3", "-fPIC", "-shared", "-I", ROOT / "csrc/sampler",
                    ROOT / "test/t29_scan.c", "-o", library], check=True)
    subprocess.run([sys.executable, "-I", ROOT / "test/t29_positions.py", library], check=True)

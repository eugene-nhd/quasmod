"""Grid generation on quiet, sparse and very short samples, using the firmware C."""
import ctypes
from pathlib import Path
import subprocess

import pytest


@pytest.fixture(scope="module")
def generate(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("slice-grid")
    sampler = Path(__file__).resolve().parents[1] / "csrc" / "sampler"
    wrapper = tmp / "grid.c"
    wrapper.write_text('#include "slice_grid.h"\n'
                       'int grid(unsigned *out, unsigned frames, int count, unsigned *envelope, '
                       'unsigned bins, unsigned hop) {\n'
                       '    return slc_grid_starts(out, frames, count, envelope, bins, hop);\n}\n')
    library = tmp / "grid.so"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-shared",
                    "-fPIC", "-I", str(sampler), str(wrapper), "-o", str(library)], check=True)
    grid = ctypes.CDLL(str(library)).grid
    uint = ctypes.c_uint
    grid.argtypes = [ctypes.POINTER(uint), uint, ctypes.c_int, ctypes.POINTER(uint), uint, uint]
    grid.restype = ctypes.c_int

    def starts(frames, count, energy=None, hop=64):
        buf = (uint * 64)()
        bins = len(energy) if energy is not None else 0
        levels = (uint * bins)(*energy) if bins else None
        n = grid(buf, frames, count, levels, bins, hop)
        return list(buf[:n])
    return starts


@pytest.mark.parametrize("frames,count", [
    (0, 18), (1, 18), (17, 18), (64, 64), (137, 18), (11533166, 18), (0xffffffff, 63),
])
def test_silent_grid_keeps_all_available_slices(generate, frames, count):
    n = min(count, frames)
    expected = [frames * i // n for i in range(n)]
    assert generate(frames, count, [0] * 50) == expected
    assert generate(frames, count) == expected


def test_sparse_attacks_move_nearest_boundaries_and_preserve_the_rest(generate):
    hop, frames, count = 64, 128000, 4
    # These bins produce hits on either side of nominal boundaries. A multi-bin
    # rising attack is placed at its onset, and a remote fourth hit is ignored.
    levels = [0] * (frames // hop)
    for index in [470, 710, 1020]:
        levels[index:index+3] = [15000, 25000, 35000]
    expected = [0, 470 * hop, 1020 * hop, 96000]
    assert generate(frames, count, levels, hop) == expected


def test_tie_prefers_earlier_attack_and_windows_stay_disjoint(generate):
    hop, frames = 8, 32000
    levels = [0] * (frames // hop)
    levels[599] = levels[651] = 20000
    # Nominal 5000 (bin 625); both attacks are 26 bins away.
    actual = generate(frames, 32, levels, hop)
    assert actual[5] == 599 * hop
    assert actual[:5] == [0, 1000, 2000, 3000, 4000]
    assert actual[6:] == list(range(6000, frames, 1000))

def test_stock_60ms_window_includes_lower_bound_excludes_upper(generate):
    frames, hop = 96000, 64
    levels = [0] * (frames // hop)
    levels[(24000 - 2880) // hop] = 20000
    levels[(48000 + 2880) // hop] = 20000
    levels[(72000 + 3072) // hop] = 20000
    assert generate(frames, 4, levels, hop) == [0, 21120, 48000, 72000]


def test_initial_silence_can_place_the_first_start_on_a_nearby_attack(generate):
    levels = [0] * 1000
    levels[10] = 12000
    assert generate(64000, 4, levels) == [640, 16000, 32000, 48000]

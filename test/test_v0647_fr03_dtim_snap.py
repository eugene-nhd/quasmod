"""FR-03: compile the actual UI helper and verify snap positions against OS 1.32B."""
import ctypes
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def dtim(tmp_path_factory):
    cc = shutil.which("cc")
    assert cc, "FR-03: native compiler missing; this check cannot pass"
    d = tmp_path_factory.mktemp("fr03-dtim")
    header = ROOT / "csrc/waverider/mfx_dtim_control.h"
    header.read_bytes()  # explicit input read for the gate's dependency tracer
    source = d / "dtim.c"
    source.write_text('#include "' + str(header) + '"\n'
                      'int turn(int v,int d){return mfx_dtim_turn(v,d); }\n'
                      'int snap(int v,int d){return mfx_dtim_snap(v,d); }\n'
                      'const char *note(int v){return mfx_dtim_note(v); }\n'
                      'int fanchor(int v,int d){return mfx_dtim_func_anchor(v,d); }\n'
                      'int fstep(int a,int acc,int v){return mfx_dtim_func_step(a,acc,v); }\n')
    so = d / "dtim.so"
    subprocess.run([cc, "-std=c99", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror",
                    str(source), "-o", str(so)], check=True)
    lib = ctypes.CDLL(str(so))
    lib.snap.argtypes = [ctypes.c_int, ctypes.c_int]
    lib.snap.restype = ctypes.c_int
    lib.note.argtypes = [ctypes.c_int]
    lib.note.restype = ctypes.c_char_p
    return lib


@pytest.mark.parametrize("raw,delta,want", [
    (0x0700, 1, 0x0800), (0x0700, -1, 0x0600), (0x037f, 1, 0x047f),
    (0x0480, -3, 0x0180), (0x0180, 0, 0x0180), (0x7eff, 1, 0x7f00),
    (0x007f, -1, 0), (0x7f00, 0x7fffffff, 0x7f00), (0, -0x80000000, 0),
])
def test_live_dtim_turn_moves_rom_rows_without_discarding_the_stored_fraction(dtim, raw, delta, want):
    assert dtim.turn(raw, delta) == want


@pytest.mark.parametrize("raw,delta,want", [
    (0, -1, 0), (0, 1, 0x100), (0x100, 1, 0x300),
    (0x700, 1, 0xf00), (0xf00, 1, 0x1f00), (0x1f00, 1, 0x3f00),
    (0x3f00, 1, 0x7f00), (0x7f00, 1, 0x7f00), (0x3f00, -1, 0x1f00),
    (0x3f01, -1, 0x3f00), (0x3eff, 1, 0x3f00),
    (0x380, 1, 0x700), (0x380, -1, 0x300), (0x380, 0, 0x380),
    (0x300, 12, 0x700), (0x700, -12, 0x300),
], ids=lambda x: f"FR-03-{x}")
def test_fr03_directional_note_snap(dtim, raw, delta, want):
    assert dtim.snap(raw, delta) == want, "FR-03: wrong note-length detent"


@pytest.mark.parametrize("raw,note", [(0, b"1/256"), (0x100, b"1/128"),
    (0x300, b"1/64"), (0x700, b"1/32"), (0xf00, b"1/16"),
    (0x1f00, b"1/8"), (0x3f00, b"1/4"), (0x7f00, b"1/2"),
    (0x380, None), (0x4000, None)], ids=lambda x: f"FR-03-{x}")
def test_fr03_note_names_use_actual_delay_time(dtim, raw, note):
    assert dtim.note(raw) == note, "FR-03: note label disagrees with (DTIM + 1)/64 beats"


def test_fr03_all_func_detents_address_mnm_time_rom(dtim):
    from dnfw.mnm import rom
    table = rom.words(0x144BC9, 128)
    v = 0
    for denominator in (256, 128, 64, 32, 16, 8, 4, 2):
        assert dtim.note(v) == f"1/{denominator}".encode()
        index = v >> 8
        # The 24-bit value at index 127 is one ROM LSB below half scale.
        assert abs(table[index] - (256 // denominator) * 0x8000) <= 1
        v = dtim.snap(v, 1)


# 0.648-t3: FUNC + DTIM follows the knob's travel (owner's v0.642 rule): a division per 16 detents,
# the first after 8. fmt.c's dtim_func keeps the gesture (travel()'s, each knob event once) and calls these.

NOTES = [n << 8 for n in (0, 1, 3, 7, 15, 31, 63, 127)]


def _gesture(dtim, v, deltas):
    """fmt.c dtim_func's arithmetic for one gesture: anchored once, the detents summed"""
    a, acc = dtim.fanchor(v, deltas[0]), 0
    for d in deltas:
        acc += d
        got = dtim.fstep(a, acc, v)
    return got


@pytest.mark.parametrize("v,d,want", [(0, 1, 0), (0x100, 1, 1), (0x180, 1, 1), (0xf00, 1, 4), (0x7f00, 1, 7),
                                      (0, -1, 0), (0x100, -1, 1), (0x180, -1, 2), (0x3f01, -1, 7), (0x7f00, -1, 7)])
def test_func_dtim_anchor(dtim, v, d, want):
    assert dtim.fanchor(v, d) == want


@pytest.mark.parametrize("n,want", [(1, 0xf00), (7, 0xf00), (8, 0x1f00), (23, 0x1f00), (24, 0x3f00),
                                    (40, 0x7f00), (200, 0x7f00)])
def test_func_dtim_moves_a_division_per_16_detents(dtim, n, want):
    assert _gesture(dtim, 0xf00, [1] * n) == want


def test_func_dtim_down_and_between_divisions(dtim):
    assert _gesture(dtim, 0x3f00, [-1] * 8) == 0x1f00
    assert _gesture(dtim, 0x380, [1] * 8) == 0x700
    assert _gesture(dtim, 0x380, [-1] * 8) == 0x300
    assert _gesture(dtim, 0x380, [1] * 7) == 0x380              # before the first step: untouched, fine kept
    assert _gesture(dtim, 0, [-1] * 30) == 0 and _gesture(dtim, 0x7f00, [1] * 30) == 0x7f00


def test_func_dtim_counts_acceleration(dtim):
    assert _gesture(dtim, 0xf00, [4, 4]) == 0x1f00
    assert _gesture(dtim, 0xf00, [24]) == 0x3f00


@pytest.mark.parametrize("start", [0, 0x100, 0x180, 0x380, 0xf00, 0x2000, 0x3eff, 0x7e00, 0x7f00])
@pytest.mark.parametrize("d", [1, -1, 3, -5])
def test_func_dtim_results_are_divisions_or_untouched(dtim, start, d):
    a = dtim.fanchor(start, d)
    for k in range(1, 60):
        got = dtim.fstep(a, d * k, start)
        assert got == start or got in NOTES
        assert got == start or (got - start) * d > 0             # never against the turn

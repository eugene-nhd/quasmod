"""BUG-02: compile the exact firmware picker key decoder on the M4."""
import ctypes
import pathlib
import shutil
import struct
import subprocess
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    cc = shutil.which("cc")
    assert cc, "BUG-02: native compiler missing; regression not checked"
    tmp = tmp_path_factory.mktemp("bug02-keys")
    source = tmp / "keys.c"
    source.write_text('#include "' + str(ROOT / "csrc/sampler/sample_lock_keys.h") + '"\n'
                      'int convert(unsigned char *it,int active){return smp_lock_arrow_item(it,active); }\n'
                      'int leaves(unsigned code){return smp_lock_leaves(code); }\n')
    library = tmp / "keys.so"
    subprocess.run([cc, "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror",
                    str(source), "-o", str(library)], check=True)
    lib = ctypes.CDLL(str(library))
    lib.convert.argtypes = [ctypes.POINTER(ctypes.c_ubyte), ctypes.c_int]
    lib.convert.restype = ctypes.c_int
    lib.leaves.argtypes = [ctypes.c_uint]
    lib.leaves.restype = ctypes.c_int
    return lib

@pytest.mark.parametrize("code,flags,active,kind,converted", [
    (11, 1, 1, 0, True), (14, 1, 1, 0, True), (14, 9, 1, 0, True),
    (11, 9, 1, 0, True), (11, 16, 1, 0, False), (14, 17, 1, 0, False),
    (11, 1, 0, 0, False), (14, 1, 1, 1, False),
    (10, 1, 1, 0, False), (12, 1, 1, 0, False), (25, 1, 1, 0, False),
], ids=lambda v:f"BUG-02-{v}")
def test_bug02_picker_event_and_negative_controls(keys, code, flags, active, kind, converted):
    original = bytes([kind, 0, 0, 0]) + struct.pack(">II", code, flags) + bytes([0x91] * 4)
    item = (ctypes.c_ubyte * 16).from_buffer_copy(original)
    direction = keys.convert(item, active)
    assert bool(direction) == converted, "BUG-02: wrong event ownership"
    got = bytes(item)
    if converted:
        assert got == bytes([255]) + original[1:], "BUG-02: expected a consumed key"
        assert direction == (1 if code == 14 else -1), "BUG-02: wrong menu direction"
    else:
        assert got == original, "BUG-02: unrelated key or release consumed"


@pytest.mark.parametrize("code", [1, 2, 3, 4, 5, 6, 7, 8, 9, 16, 18, 22, 23, 24, 49, 50, 51])
def test_bug02_navigation_closes_before_arrow_translation(keys, code):
    assert keys.leaves(code), "BUG-02: navigation leaves a stale lock picker"
    # Once that navigation closes the picker, an arrow must pass through unchanged.
    event = bytes(4) + struct.pack(">II", 14, 1) + bytes(4)
    item = (ctypes.c_ubyte * 16).from_buffer_copy(event)
    assert keys.convert(item, 0) == 0 and bytes(item) == event, "BUG-02: hidden picker owns arrow"

@pytest.mark.parametrize("code", [10, 11, 12, 13, 14, 15, 17, 19, 20, 21, 25, 40, 44, 52, 54])
def test_bug02_non_navigation_keeps_previous_behavior(keys, code):
    assert not keys.leaves(code), "BUG-02: unrelated key closes lock picker"

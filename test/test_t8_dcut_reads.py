"""The compiled DCUT readers preserve stock signed words and lock sentinels."""
import ctypes
from pathlib import Path
import subprocess

import pytest


@pytest.fixture(scope="module")
def readers(tmp_path_factory):
    root = Path(__file__).resolve().parents[1]
    out = tmp_path_factory.mktemp("dcut-readers")
    source = out / "readers.c"
    source.write_text(
        "static unsigned char *test_kit;\n"
        "#define MFX_DCUT_KIT_PTR test_kit\n"
        f'#include "{root / "csrc/waverider/mfx_dcut_reads.c"}"\n'
        "void set_kit(unsigned char *p) { test_kit = p; }\n"
    )
    library = out / "readers.so"
    subprocess.run(["cc", "-shared", "-fPIC", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
                    str(source), "-o", str(library)], check=True)
    lib = ctypes.CDLL(str(library))
    lib.mfx_dcut_sound_value.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    lib.mfx_dcut_sound_value.restype = ctypes.c_int
    lib.mfx_dcut_lock_value.argtypes = [ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
    lib.mfx_dcut_lock_value.restype = ctypes.c_int
    lib.set_kit.argtypes = [ctypes.c_void_p]
    return lib


def test_sound_all_words_preserve_original_lp_and_expose_hp(readers):
    sound = (ctypes.c_ubyte * 1163)()
    sound[0xdf] = 14
    value = ctypes.c_ushort.from_buffer(sound, 20 + 2 * 78)
    for raw in range(65536):
        value.value = raw
        assert readers.mfx_dcut_sound_value(sound, 78) == (raw if raw != 65535 else -1)


def test_every_other_filter_and_slot_keeps_signed_words(readers):
    sound = (ctypes.c_ubyte * 1163)()
    samples = (0, 0x100, 0x7f00, 0x7fff, 0x8000, 0xc800, 0xfe00, 0xff00, 0xffff)
    for filter_type in range(256):
        sound[0xdf] = filter_type
        for slot in (0, 1, 49, 77, 78, 79, 100):
            value = ctypes.c_ushort.from_buffer(sound, 20 + 2 * slot)
            for raw in samples:
                value.value = raw
                expected = raw if filter_type == 14 and slot == 78 and raw != 0xffff else ctypes.c_short(raw).value
                assert readers.mfx_dcut_sound_value(sound, slot) == expected


def test_lock_uses_own_track_and_preserves_missing_values(readers):
    kit = (ctypes.c_ubyte * (52 + 16 * 1163))()
    for track in range(16):
        kit[52 + 1163 * track + 0xdf] = 14 if track == 7 else 13
    readers.set_kit(kit)
    for track in range(18):
        for slot in (77, 78, 79):
            for raw in (0, 0x7f00, 0x7fff, 0x8000, 0xc800, 0xfe00, 0xffff):
                signed = ctypes.c_short(raw).value
                expected = raw if track == 7 and slot == 78 and raw != 0xffff else signed
                assert readers.mfx_dcut_lock_value(signed, slot, track) == expected
    readers.set_kit(None)
    assert readers.mfx_dcut_lock_value(-14336, 78, 7) == -14336
    assert readers.mfx_dcut_lock_value(-1, 78, 7) == -1

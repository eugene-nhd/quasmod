"""High-pass cutoff words remain assigned only in ordinary slot-78 lanes."""
import ctypes
from pathlib import Path
import subprocess

import pytest

@pytest.fixture(scope="module")
def valid(tmp_path_factory):
    source=Path(__file__).resolve().parents[1]/"csrc/waverider/mfx_dcut_reads.c"
    lib=tmp_path_factory.mktemp("dcut-lanes")/"locks.so"
    subprocess.run(["cc","-shared","-fPIC","-O2",str(source),"-o",str(lib)],check=True)
    fn=ctypes.CDLL(str(lib)).mfx_dcut_hp_lock
    fn.argtypes=[ctypes.POINTER(ctypes.c_ubyte),ctypes.c_uint]
    fn.restype=ctypes.c_int
    return fn

@pytest.mark.parametrize("track",[0,15])
def test_every_word_in_ordinary_lane(valid,track):
    header=(ctypes.c_ubyte*2)(78,track)
    for raw in range(65536):
        assert bool(valid(header,raw)) == (0x8000<=raw<=0xfe00)

def test_other_slots_extended_tracks_and_invalid_words(valid):
    for slot in range(256):
        for track in (0,15,16,31,32,47,127,255):
            header=(ctypes.c_ubyte*2)(slot,track)
            for raw in (0,0x7f00,0x7fff,0x8000,0x8200,0xfe00,0xfe01,0xfffe,0xffff,0x10000):
                assert bool(valid(header,raw)) == (slot==78 and track<16 and 0x8000<=raw<=0xfe00)

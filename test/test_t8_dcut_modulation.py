"""Unsigned DCUT modulation arithmetic and actual-sounding-voice scoping."""
import ctypes
from pathlib import Path
import subprocess

import pytest


@pytest.fixture(scope="module")
def modulator(tmp_path_factory):
    root=Path(__file__).resolve().parents[1]
    out=tmp_path_factory.mktemp("dcut-modulation")
    src=out/"mod.c"
    src.write_text('''static unsigned short values[17+101*16];
static unsigned char sounds[16][1163];
static const unsigned char *voice_sounds[16];
#define MFX_DCUT_OUT_BASE ((unsigned long)values)
#define MFX_DCUT_VSOUND(v) voice_sounds[v]
''' + f'#include "{root / "csrc/waverider/mfx_dcut_mod.c"}"\n' + '''
int probe(unsigned v, unsigned slot, int filter, unsigned raw, int delta, int fractional) {
    if(v>=16 || slot>100) return -2;
    sounds[v][0xdf]=(unsigned char)filter;
    voice_sounds[v]=filter<0 ? 0 : sounds[v];
    values[17+101*v+slot]=(unsigned short)raw;
    return mfx_dcut_modulate(&values[17+101*v+slot],delta,fractional);
}
''')
    so=out/"mod.so"
    subprocess.run(["cc","-shared","-fPIC","-std=c99","-O2","-Wall","-Wextra","-Werror",str(src),"-o",str(so)],check=True)
    lib=ctypes.CDLL(str(so))
    lib.probe.argtypes=[ctypes.c_uint,ctypes.c_uint,ctypes.c_int,ctypes.c_uint,ctypes.c_int,ctypes.c_int]
    lib.probe.restype=ctypes.c_int
    return lib.probe


def test_all_words_zero_depth_and_rounding(modulator):
    for raw in range(65536):
        for delta in (-65537,-1,0,1,65537):
            assert modulator(7,78,14,raw,delta,1)==max(0,min(65024,(raw*65536-delta)//65536))
        assert modulator(7,78,14,raw,0,0)==min(raw,65024)


@pytest.mark.parametrize("fractional",[0,1])
def test_actual_sound_filter_and_exact_destination(modulator,fractional):
    for voice in range(16):
        for slot in range(101):
            for filt in (-1,0,8,10,12,13,14,15):
                actual=modulator(voice,slot,filt,0xc800,0,fractional)
                assert actual==(0xc800 if slot==78 and filt==14 else -1)


@pytest.mark.parametrize("fractional",[0,1])
def test_signed_extremes_and_new_range_clamp(modulator,fractional):
    for raw in (0,1,0x1800,0x7eff,0x7f00,0x7fff,0x8000,0x8001,0xc800,0xfe00):
        for delta in (-2147483648,-1000000,-65537,-65536,-1,0,1,65535,65536,1000000,2147483647):
            expected=(raw*65536-delta)//65536 if fractional else raw+delta
            assert modulator(0,78,14,raw,delta,fractional)==max(0,min(65024,expected))

"""BUG-09: production MainScreenView reader, compiled for M4 source checks.

The fixture substitutes memory reads only; it tests the same reader called by
md_page.c and page.c. Panel timing and actual glyph drawing still need the M4
ColdFire/hardware checks; no run is claimed by adding this file.
"""
import ctypes
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MAIN, SCREEN, CONTEXT = 0x44700000, 0x44710000, 0x44720000


@pytest.fixture(scope="module")
def preview(tmp_path_factory):
    cc = shutil.which("cc")
    assert cc, "BUG-09: native C compiler missing; this check did not run"
    code = r"""
#include <string.h>
static unsigned char bytes[552];
static unsigned int main_ptr;
static unsigned int invalid_reads;
static unsigned int read_byte(unsigned int a) {
    if (a < 0x44700000u || a >= 0x44700000u+sizeof bytes) { invalid_reads++; return 0; }
    return bytes[a-0x44700000u];
}
static unsigned int read_word(unsigned int a) {
    if (a == 0x44647980u) return main_ptr;
    return (read_byte(a)<<24)|(read_byte(a+1)<<16)|(read_byte(a+2)<<8)|read_byte(a+3);
}
#define TP_WORD(a) read_word(a)
#define TP_BYTE(a) read_byte(a)
#include "transpose_preview.h"
void byte_at(unsigned int offset,unsigned int value) { bytes[offset]=(unsigned char)value; }
void word_at(unsigned int offset,unsigned int value) {
    bytes[offset]=(unsigned char)(value>>24); bytes[offset+1]=(unsigned char)(value>>16);
    bytes[offset+2]=(unsigned char)(value>>8); bytes[offset+3]=(unsigned char)value;
}
void reset(void) {
    memset(bytes,0,sizeof bytes); invalid_reads=0; main_ptr=0x44700000u;
    word_at(0,0x401E02E0u); word_at(44,0x44710000u); word_at(152,0x44720000u);
}
void pointer(unsigned int p) { main_ptr=p; }
unsigned int bad_reads(void) { return invalid_reads; }
int pending(unsigned int screen,unsigned int context,int *value) { return tp_pending(screen,context,value); }
unsigned int signature(unsigned int screen) { return tp_signature(screen); }
"""
    folder = tmp_path_factory.mktemp("bug09")
    cfile, library = folder / "check.c", folder / "check.so"
    cfile.write_text(code)
    subprocess.run([cc,"-shared","-fPIC","-O2","-Wall","-Wextra","-Werror",
                    "-I",str(ROOT / "csrc/waverider"),str(cfile),"-o",str(library)],check=True)
    dll = ctypes.CDLL(str(library))
    dll.pending.argtypes=[ctypes.c_uint,ctypes.c_uint,ctypes.POINTER(ctypes.c_int)]
    dll.signature.argtypes=[ctypes.c_uint]
    dll.signature.restype=ctypes.c_uint
    for name in ("word_at","byte_at"):
        getattr(dll,name).argtypes=[ctypes.c_uint,ctypes.c_uint]
    dll.pointer.argtypes=[ctypes.c_uint]
    return dll


@pytest.mark.parametrize("semitones",[-48,-12,-1,0,1,12,48])
def test_bug09_live_preview_uses_536_and_545(preview,semitones):
    preview.reset()
    preview.word_at(536,semitones & 0xffffffff)
    preview.byte_at(545,1)
    # Neighbouring fields deliberately disagree; v0.646 read these instead.
    preview.word_at(540,99)
    preview.byte_at(544,1)
    value=ctypes.c_int(999)
    assert preview.pending(SCREEN,CONTEXT,ctypes.byref(value)) == 1
    assert value.value == semitones, "BUG-09: wrong pending transpose field"
    assert preview.signature(SCREEN) != 0


def test_bug09_existing_func_preview_still_works(preview):
    preview.reset()
    preview.word_at(540,12)
    preview.byte_at(544,1)
    value=ctypes.c_int(999)
    assert preview.pending(SCREEN,CONTEXT,ctypes.byref(value)) == 1
    assert value.value == 12
    assert preview.signature(SCREEN) != 0


def test_bug09_every_pending_change_and_release_changes_redraw_signature(preview):
    preview.reset()
    seen=[preview.signature(SCREEN)]
    preview.byte_at(545,1)
    for value in (0,1,2,-1):
        preview.word_at(536,value & 0xffffffff)
        seen.append(preview.signature(SCREEN))
    preview.byte_at(545,0)
    seen.append(preview.signature(SCREEN))
    assert all(a != b for a,b in zip(seen,seen[1:])), "BUG-09: missing redraw transition"


@pytest.mark.parametrize("pointer",[0,0x3ffffffc,MAIN+1,0x48000000-548,0x50000000])
def test_bug09_invalid_pointer_is_never_dereferenced(preview,pointer):
    preview.reset(); preview.pointer(pointer)
    value=ctypes.c_int(999)
    assert preview.pending(SCREEN,CONTEXT,ctypes.byref(value)) == 0
    assert preview.bad_reads() == 0


@pytest.mark.parametrize("field,value",[(0,0),(44,SCREEN+4),(152,CONTEXT+4)])
def test_bug09_stale_or_other_screen_is_not_used(preview,field,value):
    preview.reset(); preview.byte_at(545,1); preview.word_at(field,value)
    out=ctypes.c_int(999)
    assert preview.pending(SCREEN,CONTEXT,ctypes.byref(out)) == 0
    assert out.value == 999

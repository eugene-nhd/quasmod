"""Every committed SHARC source has its branch targets filled.

Generated sources (gen_ping_asm.py, gen_gran_asm.py, ...) write each target as `0x0`
with a `// -> label.` comment and `scripts/sharc_resolve_jumps.py` fills them from
selas's layout. A source committed between the two assembles and decodes cleanly and
then jumps to 0: in the SHARC runner, PING's first block did (2026-10-23, a branch that
was dropped). The runner's decode step refuses such a source too."""

from __future__ import annotations

import ctypes
import pathlib
import re
import subprocess

import pytest

SHARC = pathlib.Path(__file__).resolve().parents[1] / "csrc" / "waverider" / "sharc"


def test_no_committed_source_has_an_unresolved_jump():
    sources = sorted(SHARC.glob("*.asm"))
    assert sources
    for f in sources:
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"JUMP\s+0x0;", text), f.name
        assert not re.search(r"=\s*0x0;\s*// return address", text), f.name


# v0.20: the ColdFire half of the waverider and sampler mods never writes the frame it
# sends the DSP each tick (0x80005e60, 2,748 bytes). v0.14..v0.19 put the sample link's
# packets in its words 2650..2681, which the DSP reads as the per-track routing
# (docs/link-research.md, "Who sets the two tables"): the stock voices buzzed after a
# sample track was used. The frame may be read (the tempo); nothing may be stored there.
CSRC = SHARC.parents[1]
DCUT_MIRROR = CSRC / "waverider" / "mfx_dcut_mirror.h"
FRAME_SOURCES = sorted([*(CSRC / "waverider").glob("*.c"), *(CSRC / "sampler").glob("*.[cS]"), DCUT_MIRROR])
# Exact declarations only, in the shared header only. No whole-file exemption.
# The compiler checks the actual index used by both C paths; the tests below
# reject an index inside the frame and inspect every byte after real C writes.
DCUT_MIRROR_DECLARATIONS = {
    "#define MFX_DCUT_MIRROR_BASE 0x800068e4ul",
    "_Static_assert(MFX_DCUT_MIRROR_BASE + 2ul * MFX_DCUT_FIRST_CELL >= 0x80005e60ul + 2748ul,",
}


def test_no_coldfire_source_writes_the_frame():
    assert FRAME_SOURCES
    for f in FRAME_SOURCES:
        text = f.read_text(encoding="utf-8")
        assert "LINK_OFFSET" not in text, f.name
        assert "smp_feed" not in text, f.name
        # the frame only through CTL_FRAME, and only read: CTL_FRAME[..] never assigned,
        # never taken as a pointer to write through
        for m in re.finditer(r"CTL_FRAME\b(.*)", text):
            rest = m.group(1)
            assert not re.match(r"\s*\[[^\]]*\]\s*(=[^=]|[-+*/|&^]=|\+\+|--)", rest), (f.name, m.group(0))
            assert not re.match(r"\s*\+", rest), (f.name, m.group(0))
        for addr in ("0x80005E6", "0x80005e6", "0x80006", "0x80005F", "0x80005f"):
            for line in text.splitlines():
                if addr in line:
                    # v0.25: the per-voice parameter mirror (smp_mod_apply writes SAMP's cell,
                    # which a static assert in link.c puts past the frame's end)
                    assert ("#define CTL_FRAME ((volatile u16 *)0x80005E60u)" in line
                            or "#define MIRROR_CELL(b, s) ((volatile u16 *)(0x800068E4u" in line
                            or "_Static_assert(0x800068E4u + 34u + 2u * SAMP_SLOT >= 0x80005E60u + 2748u" in line
                            or (f == DCUT_MIRROR and line in DCUT_MIRROR_DECLARATIONS)), (f.name, line)


@pytest.mark.parametrize("filename", ["mfx_dcut_mod.c", "mfx_dcut_smooth.c"])
@pytest.mark.parametrize("first_cell", [0, 17, 27])
def test_dcut_compiler_rejects_destinations_inside_frame(tmp_path, filename, first_cell):
    # Cell 27 is the last word inside the frame; cell 95 is the actual DCUT.
    header = DCUT_MIRROR.read_text().replace(
        "#define MFX_DCUT_FIRST_CELL (17 + 78)",
        f"#define MFX_DCUT_FIRST_CELL {first_cell}")
    (tmp_path / DCUT_MIRROR.name).write_text(header)
    source = tmp_path / filename
    source.write_text((DCUT_MIRROR.parent / filename).read_text())
    result = subprocess.run(["cc", "-std=c11", "-fsyntax-only", str(source)],
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert "DCUT mirror cells must lie past the outgoing DSP frame" in result.stderr


@pytest.fixture(scope="module")
def dcut_memory(tmp_path_factory):
    out = tmp_path_factory.mktemp("dcut-frame-boundary")
    source = out / "boundary.c"
    source.write_text('''#include <string.h>
static union { unsigned int alignment[16384]; unsigned char bytes[65536]; } ram;
static unsigned char sounds[16][1163];
#define MFX_DCUT_OUT_BASE ((unsigned long)(ram.bytes + 0x68e4))
#define MFX_DCUT_SOURCE ((const volatile unsigned short *)(ram.bytes + 0x3af0))
#define MFX_DCUT_SMOOTH_STATE ((volatile unsigned int *)(ram.bytes + 0xde60))
#define MFX_DCUT_SMOOTH_OUT ((volatile unsigned short *)(ram.bytes + 0x68e4))
#define MFX_DCUT_VSOUND(v) sounds[v]
''' + f'#include "{DCUT_MIRROR.parent / "mfx_dcut_mod.c"}"\n'
         + f'#include "{DCUT_MIRROR.parent / "mfx_dcut_smooth.c"}"\n' + '''
unsigned char *memory(void) { return ram.bytes; }
void reset(void) {
    memset(ram.bytes, 0xa5, sizeof ram.bytes);
    memset(sounds, 0, sizeof sounds);
    for (unsigned v = 0; v < 16; ++v) sounds[v][0xdf] = 14;
}
int modulation_at(unsigned offset, int delta, int fractional) {
    return mfx_dcut_modulate((const unsigned short *)(ram.bytes + offset), delta, fractional);
}
''')
    library = out / "boundary.so"
    subprocess.run(["cc", "-shared", "-fPIC", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                    str(source), "-o", str(library)], check=True)
    lib = ctypes.CDLL(str(library))
    lib.memory.restype = ctypes.POINTER(ctypes.c_ubyte * 65536)
    lib.reset.restype = None
    lib.mfx_dcut_smooth_correct.argtypes = [ctypes.c_uint32]
    lib.mfx_dcut_smooth_correct.restype = None
    lib.modulation_at.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_int]
    lib.modulation_at.restype = ctypes.c_int
    return lib


@pytest.mark.parametrize("mask", [0, 0xffff, 0xffff0000, 0xffffffff, 0x5555aaaa]
                         + [1 << bit for bit in range(32)])
def test_dcut_c_writes_only_its_mirror_cells_outside_frame(dcut_memory, mask):
    import sys

    dcut_memory.reset()
    before = bytes(dcut_memory.memory().contents)
    expected = bytearray(before)
    for voice in range(16):
        correction = (0x07ae0000 if mask & (1 << voice) else
                      (-0x07ae0000 & 0xffffffff) if mask & (1 << (voice + 16)) else 0)
        cell = 17 + 78 + 101 * voice
        for address, width, delta in ((0x68e4 + 2 * cell, 2, correction >> 16),
                                      (0xde60 + 4 * cell, 4, correction)):
            assert address >= 0x5e60 + 2748
            value = int.from_bytes(before[address:address + width], sys.byteorder)
            expected[address:address + width] = ((value + delta) % (1 << (8 * width))).to_bytes(
                width, sys.byteorder)
    dcut_memory.mfx_dcut_smooth_correct(mask)
    actual = bytes(dcut_memory.memory().contents)
    assert actual[0x5e60:0x5e60 + 2748] == before[0x5e60:0x5e60 + 2748]
    assert actual == expected, "a non-DCUT byte changed or a DCUT correction was missing"


def test_dcut_modulation_rejects_frame_and_never_writes_memory(dcut_memory):
    dcut_memory.reset()
    before = bytes(dcut_memory.memory().contents)
    # Every protected-frame word and every non-DCUT mirror word is rejected.
    accepted = {0x68e4 + 2 * (17 + 78 + 101 * voice) for voice in range(16)}
    for address in range(0x5e60, 0x68e4 + 2 * (17 + 101 * 16), 2):
        result = dcut_memory.modulation_at(address, 0, 0)
        assert result == (0xa5a5 if address in accepted else -1), hex(address)
    assert bytes(dcut_memory.memory().contents) == before

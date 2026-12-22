"""TSTRETCH's engine on the host (ep/stretch): csrc/tstretch (heavylight's kf.c and tkeo.c, AGPL-3.0, and the glue
tst.c) built with the host's cc as a shared library, for the sample machines' DSL in run mode
(dnfw.sampler.program.render_tstretch) and the tests. gcc -O2 -ffp-contract=off: bit for bit the DSP's build
(selcc), measured on the SHARC runner (notes/STRETCH.md).

The DSL's run mode keeps the DSP's memory as a Mem. `block(mem)` reads the mailbox the program wrote there, gives the
glue a copy of the slot's frames (host memory, the stereo bit kept), runs tst_block, and writes what the DSP's glue
would leave: the pass's 64 samples at the DSP's address of that buffer (tst_out[t][pass], or tst_sil), the mailbox's
out and ended words. The engines' state lives in the library between blocks, as the DSP's in its L2: `reset()`
puts it back as at power-on (each test's, and each runner step's, start).
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import pathlib
import struct
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[3]
SRC = ROOT / "csrc" / "tstretch"
FILES = ("tst.c", "kf.c", "tkeo.c", "wsol.c")   # (kf.c without KF_ASM: its own kf_grow_hi/lo, kf_run in C)

# the mailbox (tst.h): word offsets on the DSP
MB_OP, MB_T, MB_PCM, MB_N, MB_S, MB_E, MB_POS, MB_MODE = 0, 1, 2, 3, 4, 5, 6, 7
MB_STRETCH, MB_PITCH, MB_SIZE, MB_SLOT, MB_BLK, MB_OUT, MB_ENDED, MB_HEAD = 8, 9, 10, 11, 12, 13, 14, 15
MB_XMODE, MB_CUT, MB_DCAY, MB_SENS, MB_FLUX, MB_SPRD, MB_SRCH, MB_BARS = 16, 17, 18, 19, 20, 21, 22, 23
OP_TRIG, OP_REUSE, OP_KILL = 1, 2, 4
MODE_ONCE = 1
BEAT, TONE, TEXT, MLDY = 0, 1, 2, 3
FMT_F32, FMT_I16, FMT_I16S = 0, 1, 2


class _Mbox(ctypes.Structure):                 # tst.h's tst_mbox, host layout
    _fields_ = [("op", ctypes.c_int32), ("t", ctypes.c_int32), ("pcm", ctypes.c_size_t), ("n", ctypes.c_int32),
                ("s", ctypes.c_int32), ("e", ctypes.c_int32), ("pos", ctypes.c_int32), ("mode", ctypes.c_int32),
                ("stretch", ctypes.c_float), ("pitch", ctypes.c_float), ("size_h", ctypes.c_uint32),
                ("slot", ctypes.c_int32), ("blk", ctypes.c_int32), ("out", ctypes.c_void_p),
                ("ended", ctypes.c_int32), ("head", ctypes.c_int32),
                ("xmode", ctypes.c_int32), ("cut", ctypes.c_int32), ("dcay", ctypes.c_int32), ("sens", ctypes.c_int32),
                ("flux", ctypes.c_int32), ("sprd", ctypes.c_int32), ("srch", ctypes.c_int32), ("bars", ctypes.c_int32),
                ("spare", ctypes.c_int32 * 8)]


_lib = None
_frames: dict = {}                             # (base, words) -> the host copy (kept: its address is the note's pcm)


def _build() -> ctypes.CDLL:
    srcs = [SRC / f for f in FILES]
    key = hashlib.sha256(b"".join(p.read_bytes() for p in srcs + [SRC / "kf.h", SRC / "tkeo.h", SRC / "tst.h",
                                                                  SRC / "wsol.h"]))
    cache = pathlib.Path(os.environ.get("TST_HOST_CACHE", tempfile.gettempdir())) / f"libtst_{key.hexdigest()[:16]}.so"
    if not cache.exists():
        tmp = cache.with_suffix(f".{os.getpid()}.tmp")
        subprocess.run(["cc", "-O2", "-ffp-contract=off", "-fPIC", "-shared", "-DTST_HOST", f"-I{SRC}", "-o", str(tmp),
                        *map(str, srcs), "-lm"], check=True)
        tmp.replace(cache)
    return ctypes.CDLL(str(cache))


def lib() -> ctypes.CDLL:
    global _lib
    if _lib is None:
        _lib = _build()
        _lib.tst_block.restype = None
        _lib.tst_host_reset.restype = None
    return _lib


def reset() -> None:
    lib().tst_host_reset()
    _frames.clear()


def det_progress() -> list[int]:
    """the detector's progress: tk_state's i (its next frame) and count (its events), as the m5 runner reads the DSP's
    (2026-12-22: ts8's stale tk_fast.s ran the scan on garbage while every output still matched)"""
    d = ctypes.c_int32.in_dll(lib(), "tst_h_det")
    base = ctypes.addressof(d)
    p = 2 * ctypes.sizeof(ctypes.c_void_p)          # (pcm_l, pcm_r: uintptr_t)
    return [ctypes.c_int32.from_address(base + p + 4).value, ctypes.c_int32.from_address(base + p + 4 + 68).value]


def _host_frames(mem, base: int, n: int, fmt: int) -> int:
    words = n if fmt == FMT_I16S else (n + 1) // 2
    k = (base, words)
    if k not in _frames:
        buf = (ctypes.c_uint32 * (words + 2))()
        for i in range(words):
            buf[i] = mem.get(base + 4 * i)
        _frames[k] = buf
    return ctypes.addressof(_frames[k])


def block(mem, mb: int, syms: dict[str, int]) -> None:
    """tst_block on the mailbox at MB (DSP address) in MEM: the DSP's glue's effects, written to MEM"""
    L = lib()
    m = _Mbox.in_dll(L, "tst_mb")
    w = lambda k: mem.get(mb + 4 * k)                                   # noqa: E731
    f = lambda k: struct.unpack("<f", struct.pack("<I", w(k)))[0]       # noqa: E731
    s32 = lambda x: x - (1 << 32) if x & 0x80000000 else x              # noqa: E731
    m.op, m.t, m.n, m.s, m.e = s32(w(MB_OP)), s32(w(MB_T)), s32(w(MB_N)), s32(w(MB_S)), s32(w(MB_E))
    m.pos, m.mode, m.size_h = s32(w(MB_POS)), s32(w(MB_MODE)), w(MB_SIZE)
    m.stretch, m.pitch = f(MB_STRETCH), f(MB_PITCH)
    m.slot, m.blk = s32(w(MB_SLOT)), s32(w(MB_BLK))
    m.xmode, m.cut, m.dcay, m.sens = s32(w(MB_XMODE)), s32(w(MB_CUT)), s32(w(MB_DCAY)), s32(w(MB_SENS))
    m.flux, m.sprd, m.srch, m.bars = s32(w(MB_FLUX)), s32(w(MB_SPRD)), s32(w(MB_SRCH)), s32(w(MB_BARS))
    pcm = w(MB_PCM)
    if m.op & OP_TRIG and not m.op & (OP_REUSE | OP_KILL) and m.n >= 4:
        fmt = FMT_I16S if pcm & 1 else FMT_I16
        m.pcm = _host_frames(mem, pcm & ~1, m.n, fmt) | (pcm & 1)
    else:
        m.pcm = 0                              # (read only at a note)
    L.tst_block()
    out = m.out
    outs = ctypes.cast(L.tst_out, ctypes.c_void_p).value
    sil = ctypes.cast(L.tst_sil, ctypes.c_void_p).value
    if out == sil:
        dsp_out = syms["tst_sil"]
    else:
        k = (out - outs) // 256                # (t x 2 + pass) blocks of 64 floats
        dsp_out = syms["tst_out"] + 256 * k
    vals = (ctypes.c_uint32 * 64).from_address(out)
    for i in range(64):
        mem.put(dsp_out + 4 * i, vals[i])
    mem.put(mb + 4 * MB_OUT, dsp_out)
    mem.put(mb + 4 * MB_ENDED, m.ended)
    mem.put(mb + 4 * MB_HEAD, m.head)

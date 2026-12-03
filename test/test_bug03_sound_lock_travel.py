"""Run the production raw lock update against v0.646-shaped pattern pools."""
import ctypes
import struct
import subprocess
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def shift(tmp_path_factory):
    src = Path(__file__).resolve().parents[1] / "csrc/slides"
    td = tmp_path_factory.mktemp("bug03-follow")
    (td / "follow.c").write_text('#include "lock_travel.h"\n'
        'int adjust(unsigned char *p,int t,int s,int a,int b,int lo,int hi)'
        '{return sl_follow_record(p,t,s,a,b,lo,hi);}\n')
    subprocess.run(["cc", "-shared", "-fPIC", "-std=c11", "-Wall", "-Wextra", "-Werror",
                    "-I", str(src), str(td / "follow.c"), "-o", str(td / "follow.so")], check=True)
    return ctypes.CDLL(str(td / "follow.so")).adjust


def test_bug03_real_lock_delta_only_touches_existing_matching_words(shift):
    pool = bytearray(b"\xff" * (80 * 258))
    for i, (slot, track) in enumerate(((9, 1), (9, 0x21), (10, 1), (9, 3))):
        pool[258*i:258*i+2] = bytes([slot,track])
        for step, value in ((0,256), (3,1024), (49,3000), (127,480)):
            struct.pack_into("=H", pool, 258*i+2+2*step, value)
    before = bytes(pool)
    buf = (ctypes.c_ubyte * len(pool)).from_buffer(pool)
    assert shift(buf, 1, 9, 0x400, 0x581, 0x100, 0xc00)
    assert [struct.unpack_from("=H",pool,2+2*i)[0] for i in (0,3,49,127)] == [641,1409,3072,865]
    assert pool[258:] == before[258:]
    assert struct.unpack_from("=H",pool,4)[0] == 0xffff
    assert shift(buf, 1, 9, 0x581, 0x100, 0x100, 0xc00)
    assert struct.unpack_from("=H",pool,2)[0] == 0x100
    assert not shift(buf, 1, 10, 0x500, 0x500, 0x100, 0xc00)
    assert not shift(buf, 8, 9, 0x500, 0x700, 0x100, 0xc00)


def test_bug03_signed_boundaries_keep_no_lock_sentinel(shift):
    pool = bytearray(b"\xff" * (80*258))
    pool[0:2] = bytes([3, 1])
    struct.pack_into("=h", pool, 2, -3)
    struct.pack_into("=h", pool, 8, -10)
    buf = (ctypes.c_ubyte * len(pool)).from_buffer(pool)
    assert shift(buf, 1, 3, 25, 27, -100, 100)
    assert struct.unpack_from("=h", pool, 2)[0] == 0
    assert struct.unpack_from("=h", pool, 8)[0] == -8
    assert struct.unpack_from("=H", pool, 4)[0] == 0xffff

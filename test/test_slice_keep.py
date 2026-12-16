"""The slice editor's view kept on the point being turned (slc_keep), from the production header,
compiled for the host."""
import ctypes
import pathlib
import random
import shutil
import subprocess
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    cc = shutil.which("cc")
    assert cc, "native compiler missing; not checked"
    tmp = tmp_path_factory.mktemp("slice-keep")
    src = tmp / "k.c"
    src.write_text(f'#include "{ROOT / "csrc/sampler/slice_view.h"}"\n'
                   "unsigned keep(unsigned s,unsigned n,unsigned f,unsigned m){return slc_keep(s,n,f,m);}\n"
                   )
    so = tmp / "k.so"
    subprocess.run([cc, "-O2", "-shared", "-fPIC", str(src), "-o", str(so)], check=True)
    out = ctypes.CDLL(str(so))
    for name, n in (("keep", 4),):
        getattr(out, name).argtypes = [ctypes.c_uint] * n
        getattr(out, name).restype = ctypes.c_uint
    return out


def test_the_marker_ends_inside_and_the_view_in_the_sample(lib):
    rng = random.Random(1)
    for _ in range(20000):
        frames = rng.choice((200, 8192, 120000, 1_920_000, 0x7FFFFFFF))
        span = rng.randint(128, frames)
        start, marker = rng.randint(0, frames - span), rng.randint(0, frames)
        got = lib.keep(start, span, frames, marker)
        assert got <= frames - span and got <= marker <= got + span, (frames, span, start, marker, got)


def test_no_move_while_the_marker_is_well_inside_even_at_the_centre(lib):
    for marker in (10_100, 10_500, 10_900):
        assert lib.keep(10_000, 1_000, 100_000, marker) == 10_000


def test_the_whole_sample_in_view_stays(lib):
    assert lib.keep(0, 5_000, 5_000, 5_000) == 0

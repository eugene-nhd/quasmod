"""BUG-01: production integer zoom geometry, compiled on the M4 only."""
import ctypes
import pathlib
import shutil
import subprocess
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

@pytest.fixture(scope="module")
def zoom(tmp_path_factory):
    cc = shutil.which("cc")
    assert cc, "BUG-01: native compiler missing; regression not checked"
    tmp = tmp_path_factory.mktemp("bug01-zoom")
    source = tmp / "zoom.c"
    source.write_text('#include "' + str(ROOT / "csrc/sampler/slice_zoom.h") + '"\n'
                      'unsigned span(unsigned f,unsigned z){return slc_zoom_span(f,z); }\n'
                      'unsigned maxzoom(unsigned f){return slc_zoom_max(f); }\n')
    library = tmp / "zoom.so"
    subprocess.run([cc, "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror",
                    str(source), "-o", str(library)], check=True)
    lib = ctypes.CDLL(str(library))
    for name, n in (("span", 2), ("maxzoom", 1)):
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_uint] * n
        fn.restype = ctypes.c_uint
    return lib

@pytest.mark.parametrize("frames", [0, 1, 127, 128, 255, 256, 120000, 144000, 0xffffffff], ids=lambda n:f"BUG-01-{n}")
def test_bug01_zoom_range_and_bounds(zoom, frames):
    limit = zoom.maxzoom(frames)
    spans = [zoom.span(frames, z) for z in range(limit + 1)]
    assert spans[0] == frames, "BUG-01: full view changed"
    assert all(a >= b for a, b in zip(spans, spans[1:])), "BUG-01: zoom reversed"
    assert all(min(128, frames) <= s <= frames for s in spans), "BUG-01: view outside sample"
    assert zoom.span(frames, limit + 1000) == spans[-1], "BUG-01: upper bound escaped"
    if limit >= 16:
        assert spans[16] == frames >> 1, "BUG-01: octave needs sixteen detents"
        assert spans[1] > frames * 0.96, "BUG-01: a single detent is too sensitive"

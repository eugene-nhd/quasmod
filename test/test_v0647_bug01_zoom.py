"""BUG-01: production integer zoom/easing geometry, compiled on the M4 only."""
import ctypes
import pathlib
import shutil
import subprocess
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
class Glide(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint) for name in ("from0", "fromn", "to0", "ton", "start")]

@pytest.fixture(scope="module")
def zoom(tmp_path_factory):
    cc = shutil.which("cc")
    assert cc, "BUG-01: native compiler missing; regression not checked"
    tmp = tmp_path_factory.mktemp("bug01-zoom")
    source = tmp / "zoom.c"
    source.write_text('#include "' + str(ROOT / "csrc/sampler/slice_zoom.h") + '"\n'
                      'unsigned span(unsigned f,unsigned z){return slc_zoom_span(f,z); }\n'
                      'unsigned maxzoom(unsigned f){return slc_zoom_max(f); }\n'
                      'unsigned ease(unsigned t){return slc_ease(t); }\n'
                      'unsigned lerp(unsigned a,unsigned b,unsigned e){return slc_lerp(a,b,e); }\n'
                      'void retarget(struct slc_glide_state *s,unsigned n,unsigned a,unsigned b,unsigned *v,unsigned *w)'
                      '{slc_glide_retarget(s,n,a,b,v,w); }\n')
    library = tmp / "zoom.so"
    subprocess.run([cc, "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror",
                    str(source), "-o", str(library)], check=True)
    lib = ctypes.CDLL(str(library))
    for name, n in (("span", 2), ("maxzoom", 1), ("ease", 1), ("lerp", 3)):
        fn = getattr(lib, name)
        fn.argtypes = [ctypes.c_uint] * n
        fn.restype = ctypes.c_uint
    lib.retarget.argtypes = [ctypes.POINTER(Glide)] + [ctypes.c_uint]*3 + [ctypes.POINTER(ctypes.c_uint)]*2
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


def test_bug01_eases_in_and_out_without_overshoot(zoom):
    curve = [zoom.ease(t) for t in range(0, 145, 4)]
    assert zoom.ease(16) > 0 and zoom.ease(144) == 1024
    speed = [b - a for a, b in zip(curve, curve[1:])]
    assert curve[0] == 0 and curve[-1] == 1024, "BUG-01: transition does not land exactly"
    assert all(s >= 0 for s in speed), "BUG-01: transition reverses"
    assert max(speed) > 5 * speed[0] and max(speed) > 5 * speed[-1], "BUG-01: missing ease-in/out"
    for a, b in ((144000, 139500), (139500, 144000), (0xffffffff, 128), (0, 0xffffffff)):
        values = [zoom.lerp(a, b, e) for e in curve]
        assert values[0] == a and values[-1] == b, "BUG-01: endpoints changed"
        assert all(min(a, b) <= x <= max(a, b) for x in values), "BUG-01: interpolation overflow"


@pytest.mark.parametrize("ticks", [1, 5, 10, 20], ids=lambda n:f"BUG-01-retarget-{n}")
@pytest.mark.parametrize("frames", [256, 512, 120000])
def test_bug01_continuous_retarget_does_not_freeze(zoom, ticks, frames):
    state = Glide(0, frames, 0, frames, 0)
    start, width = ctypes.c_uint(0), ctypes.c_uint(frames)
    seen = []
    for now in range(ticks, 1200, ticks):
        target = frames - now * (frames // 2) // 1200
        zoom.retarget(ctypes.byref(state), now, 0, target, ctypes.byref(start), ctypes.byref(width))
        e = zoom.ease(now - state.start)
        width.value = zoom.lerp(state.fromn, state.ton, e)
        seen.append(width.value)
        assert target <= width.value <= frames, "BUG-01: retarget overshot"
    assert seen[-1] < seen[0], "BUG-01: continuous fast turning froze the waveform"
    assert all(a >= b for a, b in zip(seen, seen[1:])), "BUG-01: zoom-in moved backwards"
    assert zoom.lerp(state.fromn, state.ton, zoom.ease(1200)) == target, "BUG-01: final target never settles"

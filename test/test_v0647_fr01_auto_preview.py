"""FR-01: native tests of production preview scheduling, to run only on the M4."""
import ctypes
import pathlib
import shutil
import subprocess
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
class State(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint) for name in ("key", "at", "tries", "played")]

@pytest.fixture(scope="module")
def preview(tmp_path_factory):
    cc = shutil.which("cc")
    assert cc, "FR-01: native compiler missing; regression not checked"
    tmp = tmp_path_factory.mktemp("fr01-preview")
    source = tmp / "preview.c"
    source.write_text('#include "' + str(ROOT / "csrc/sampler/sample_preview.h") + '"\n'
        'unsigned step(struct fb_auto_state *s,int e,int v,int x,int k,int p,unsigned n)'
        '{return fb_auto_step(s,e,v,x,k,p,n); }\n'
        'void manual(struct fb_auto_state *s,int k,int p,unsigned n){fb_auto_manual(s,k,p,n); }\n')
    library = tmp / "preview.so"
    subprocess.run([cc, "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror",
                    str(source), "-o", str(library)], check=True)
    lib = ctypes.CDLL(str(library))
    lib.step.argtypes = [ctypes.POINTER(State)] + [ctypes.c_int]*5 + [ctypes.c_uint]
    lib.step.restype = ctypes.c_uint
    lib.manual.argtypes = [ctypes.POINTER(State), ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    return lib

def step(lib, s, now, slot=0, store=0, enabled=1, visible=1, eligible=1):
    return lib.step(ctypes.byref(s), enabled, visible, eligible, store, slot, now)


def test_fr01_off_until_enabled_then_debounce_and_once(preview):
    s = State()
    assert step(preview, s, 1, enabled=0) == 0, "FR-01: default OFF plays"
    assert step(preview, s, 2) == 1, "FR-01: new selection must stop old preview"
    assert step(preview, s, 181) == 0, "FR-01: preview before 120 ms rest"
    assert step(preview, s, 182) == 2, "FR-01: settled sample not previewed"
    s.played = 1
    assert step(preview, s, 10000) == 0, "FR-01: preview repeatedly retriggered"
    assert step(preview, s, 10001, store=1) == 1, "FR-01: same slot in other store confused"


def test_fr01_cursor_movement_cancels_and_folder_menu_close_stop(preview):
    s = State()
    for now, slot in ((10,0), (100,1), (200,2), (300,3)):
        assert step(preview, s, now, slot=slot) == 1, "FR-01: cursor move did not cancel"
        assert step(preview, s, now+50, slot=slot) == 0, "FR-01: rapid scrolling started I/O"
    assert step(preview, s, 480, slot=3) == 2
    for kwargs in ({"slot":-1}, {"eligible":0}, {"visible":0}, {"enabled":0}):
        s = State()
        step(preview, s, 0)
        assert step(preview, s, 200, **kwargs) == 1, "FR-01: preview survives ineligible view"
        assert step(preview, s, 500, **kwargs) == 0, "FR-01: ineligible preview retried"


def test_fr01_busy_retries_are_bounded_and_manual_never_doubles(preview):
    s = State()
    step(preview, s, 0)
    assert [step(preview, s, n*180) for n in range(1,9)] == [2]*6+[0]*2, "FR-01: unbounded busy retries"
    step(preview, s, 2000, slot=1)
    preview.manual(ctypes.byref(s), 0, 1, 2001)
    assert step(preview, s, 3000, slot=1) == 0, "FR-01: manual preview duplicated"
    s = State()
    step(preview, s, 0xffffff80)
    assert step(preview, s, (0xffffff80+180)&0xffffffff) == 2, "FR-01: tick wrap stalled preview"

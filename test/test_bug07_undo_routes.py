"""Execute the production route undo implementation with its stock ownership layout."""
import ctypes
from pathlib import Path
import subprocess

import pytest


@pytest.fixture(scope="module")
def routes(tmp_path_factory):
    src = (Path(__file__).resolve().parents[1] / "csrc/waverider/route.c").read_text()
    code = """
#include <stdint.h>
#include <string.h>
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint8_t u8;
#define RL_N 16
#define D
static u16 rt_pat[128][16], rt_mask[16];
static int rt_pat_cur, rt_busy, planned, builds, touches;
static void build(void) { ++builds; }
static void tn_touch(void) { ++touches; }
"""
    code += src[src.index("struct rt_undo {"):src.index("/* every pattern's routes M")]
    code += """
void reset(void) {
    memset(rt_pat,0,sizeof rt_pat); memset(rt_mask,0,sizeof rt_mask);
    memset(route_revision,0,sizeof route_revision); ++route_project;
    rt_pat_cur=2; builds=touches=rt_busy=0; planned=1;
}
void edit(int n,int t,int val) {
    rt_pat[n][t]=val; ++route_revision[n];
    if(n==rt_pat_cur) rt_mask[t]=val;
}
int read_row(int n,int t) { return rt_pat[n][t]; }
int read_live(int t) { return rt_mask[t]; }
void new_project(void) { ++route_project; }
int publications(void) { return builds; }
"""
    folder = tmp_path_factory.mktemp("bug07")
    source, library = folder / "undo.c", folder / "undo.so"
    source.write_text(code)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared",
                    "-fPIC", str(source), "-o", str(library)], check=True)
    r = ctypes.CDLL(str(library))
    r.rt_undo_init.argtypes = [ctypes.c_void_p]
    for fn in (r.rt_sequence_clear, r.rt_sequence_restore):
        fn.argtypes = [ctypes.c_void_p, ctypes.c_int]
    return r


def session(r):
    allocation = (ctypes.c_ubyte * 0x124c)()
    ctypes.memset(allocation, 0xb7, len(allocation))
    r.rt_undo_init(allocation)
    assert bytes(allocation[:56]) == bytes([0xb7]) * 56
    return allocation, ctypes.byref(allocation, 16)


def test_bug07_active_and_selected_rows_restore_independently(routes):
    r = routes
    r.reset()
    alloc, obj = session(r)
    r.edit(2, 0, 2)
    r.edit(127, 1, 4)
    r.edit(6, 3, 16)
    for n in (127, 2, 2):
        r.rt_sequence_clear(obj, n)
    assert (r.read_live(0), r.read_row(2, 0), r.read_row(127, 1), r.read_row(6, 3)) == (0, 0, 0, 16)
    assert r.publications() == 1
    r.rt_sequence_restore(obj, 2)
    r.rt_sequence_restore(obj, 127)
    assert (r.read_live(0), r.read_row(2, 0), r.read_row(127, 1), r.read_row(6, 3)) == (2, 2, 4, 16)
    assert r.publications() == 2


def test_bug07_empty_or_wrong_object_new_edit_and_project_change(routes):
    r = routes
    r.reset()
    alloc, obj = session(r)
    other_alloc, other = session(r)
    r.edit(2, 0, 2)
    r.rt_sequence_clear(obj, 2)
    r.rt_sequence_restore(other, 2)
    assert r.read_live(0) == 0
    r.edit(2, 0, 4)
    r.rt_sequence_restore(obj, 2)
    assert r.read_live(0) == 4
    r.rt_sequence_clear(other, 2)
    r.new_project()
    r.rt_sequence_restore(other, 2)
    assert r.read_live(0) == 0


def test_bug07_independent_nested_objects_and_duplicate_ids(routes):
    r = routes
    r.reset()
    first_alloc, first = session(r)
    second_alloc, second = session(r)
    r.edit(2, 3, 16)
    r.rt_sequence_clear(first, 2)
    r.rt_sequence_clear(second, 2)
    r.rt_sequence_clear(second, 2)
    r.rt_sequence_restore(second, 2)
    r.rt_sequence_restore(first, 2)
    assert r.read_row(2, 3) == r.read_live(3) == 16

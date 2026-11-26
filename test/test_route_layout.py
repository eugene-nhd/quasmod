"""v0.640, ROUTE AUDIO TO's picture (csrc/waverider/route_layout.h), compiled natively: every route on
exactly one bus, no two buses' pixels touching (solid, the worst case), nothing inside a box, the
owner's mockup and the common shapes laid out with no crossing."""
import ctypes, pathlib, random, shutil, subprocess, tempfile
import numpy as np
import pytest

HEADER = pathlib.Path(__file__).resolve().parents[1] / "csrc" / "waverider" / "route_layout.h"
NATIVE = r'''
#include <string.h>
#define RL_DOT(x, y) 0
#define RL_PUT(ctx, x, y) do { int _x = (x), _y = (y); if (_x >= 0 && _x < 128 && _y >= 0 && _y < 64) ((unsigned char *)(ctx))[_y * 128 + _x] = 1; } while (0)
#include "%s"
static rl_t L;
int rl_run(const unsigned short *m, int *info, unsigned short *feet, unsigned short *tips)
{
    memset(&L, 0, sizeof L);
    for (int t = 0; t < 16; t++) L.mask[t] = m[t];
    rl_solve(&L);
    info[0] = L.cost; info[1] = L.crossings; info[2] = L.fits; info[3] = L.nets;
    for (int n = 0; n < L.nets; n++) { feet[n] = L.feet[n]; tips[n] = L.tips[n]; }
    return L.fits;
}
void rl_all(unsigned char *buf) { memset(buf, 0, 128 * 64); rl_draw(&L, -1, buf); }
void rl_nets(int hi, unsigned char *buf)
{
    memset(buf, 0, RL_NETS * 128 * 64);
    for (int n = 0; n < L.nets; n++) rl_draw_net(&L, n, hi, buf + n * 128 * 64);
}
'''


@pytest.fixture(scope="module")
def lib():
    if not shutil.which("gcc"):
        pytest.skip("no native gcc")
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "rl.c").write_text(NATIVE % HEADER)
    subprocess.run(["gcc", "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror", "-o", str(d / "rl.so"), str(d / "rl.c")],
                   check=True)
    return ctypes.CDLL(str(d / "rl.so"))


def run(lib, masks):
    info = (ctypes.c_int * 4)()
    feet, tips = (ctypes.c_ushort * 40)(), (ctypes.c_ushort * 40)()
    lib.rl_run((ctypes.c_ushort * 16)(*masks), info, feet, tips)
    return list(info), list(feet)[:info[3]], list(tips)[:info[3]]


def nets(lib, n, hi):
    buf = (ctypes.c_ubyte * (40 * 128 * 64))()
    lib.rl_nets(hi, buf)
    return np.frombuffer(buf, dtype=np.uint8).reshape(40, 64, 128)[:n].copy()


def M(pairs):
    m = [0] * 16
    for s, ts in pairs.items():
        for t in ts:
            m[s - 1] |= 1 << (t - 1)
    return m


def problems(lib, masks):
    info, feet, tips = run(lib, masks)
    cover = [0] * 16
    for F, T in zip(feet, tips):
        for u in range(16):
            if F >> u & 1:
                assert not cover[u] & T, "a route on two buses"
                cover[u] |= T
    assert cover == [m & ~(1 << i) for i, m in enumerate(masks)], "a route on no bus"
    if not info[2]:
        return info, []
    out = []
    for hi in [-1] + [s for s in range(16) if masks[s]][:3]:
        a = nets(lib, info[3], hi) > 0
        for n in range(info[3]):
            ys, xs = np.nonzero(a[n])
            for x, y in zip(xs, ys):
                c, r = (x - 5) // 15, None
                if 0 <= x - 5 - 15 * c <= 12 and 0 <= c < 8 and (35 <= y <= 43 or 11 <= y <= 19):
                    out.append(f"bus {n} inside a box at {x},{y}")
                if y >= 56:                      # v0.642: the title bar (57..63) and the row under it clear
                    out.append(f"bus {n} in the title bar at {x},{y}")
            dil = a[n].copy()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    dil |= np.roll(np.roll(a[n], dy, 0), dx, 1)
            for m in range(info[3]):
                if m != n and (dil & a[m]).any():
                    out.append(f"buses {n} and {m} touch (held {hi})")
    return info, out


CLEAN = {
    "the owner's mockup": M({1: [2], 4: [5, 6], 11: [10, 12, 13, 16], 13: [15]}),
    "1-15 into 16": M({s: [16] for s in range(1, 16)}),
    "a chain": M({s: [s + 1] for s in range(1, 16)}),
    "1-7 into 8, 9-14 into 15 and 16": M({**{s: [8] for s in range(1, 8)}, **{s: [15, 16] for s in range(9, 15)}}),
    "1-4 into 13, 5-8 into 14": M({**{s: [13] for s in range(1, 5)}, **{s: [14] for s in range(5, 9)}}),
    "1 into 2-6, 7 into 8 and 16, 9 into 1": M({1: [2, 3, 4, 5, 6], 7: [8, 16], 9: [1]}),
    "each into the one below": M({s: [s + 8] for s in range(1, 9)}),
}


@pytest.mark.parametrize("name", list(CLEAN))
def test_clean(lib, name):
    info, out = problems(lib, CLEAN[name])
    assert info[2] and info[1] == 0 and not out, (info, out[:3])


def test_random(lib):
    rng = random.Random(640)
    fit = 0
    for _ in range(300):
        order = list(range(16))
        rng.shuffle(order)
        pos = {t: i for i, t in enumerate(order)}
        masks = [0] * 16
        for s in rng.sample(range(16), rng.randint(1, 12)):
            later = [t for t in range(16) if pos[t] > pos[s]]
            for t in rng.sample(later, rng.randint(0, min(5, len(later)))):
                masks[s] |= 1 << t
        info, out = problems(lib, masks)
        assert not out, (masks, out[:3])
        fit += info[2]
    assert fit > 150


def test_the_route_screen_checks_constants_are_the_programs():
    """scripts/emu_route_screen.py runs without numpy, so it keeps its own copy of the record's shape"""
    import re
    from dnfw.mfx2 import program as P2
    src = (HEADER.parents[2] / "scripts" / "emu_route_screen.py").read_text()
    m = re.search(r"ROUTE_MAGIC, ROUTE_WORDS, ROUTE_MASKS, ROUTE_ORDER = (\w+), (\d+), (\d+), (\d+)", src)
    assert m and tuple(int(x, 0) for x in m.groups()) == (P2.ROUTE_MAGIC, P2.ROUTE_WORDS, P2.ROUTE_MASKS,
                                                            P2.ROUTE_ORDER)

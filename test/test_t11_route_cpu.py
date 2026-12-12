"""0.648-t11 (owner, 2026-12-07, options B1 + B2 + B3; "I can't seem to chain more than four tracks at once ... if a
limit has to be imposed, that it's present"): the routing screen's CPU check (csrc/waverider/route_cpu.h), compiled
natively, against the DSP's own numbers (dnfw.mfx2.program EST and deadline's 5/16 of the frame)."""
import ctypes
import pathlib
import re
import shutil
import subprocess
import tempfile

import pytest

from dnfw.mfx2 import program as P2

ROOT = pathlib.Path(__file__).resolve().parents[1]
HEADER = ROOT / "csrc" / "waverider" / "route_cpu.h"
ROUTE_C = ROOT / "csrc" / "waverider" / "route.c"
NATIVE = r'''
#include "%s"
unsigned int rc_run(const unsigned short *m, const signed char *k) { return rc_cost(m, k); }
int rc_refuse(const unsigned short *m, const signed char *k) { return rc_over(m, k); }
'''
KINDS = {"CHORUS": P2.CHORUS, "FLANGER": P2.FLANGER, "PHASER": P2.PHASER, "REVERB": P2.REVERB,
         "MFILT": P2.MFILT, "MDLY": P2.MDLY, "MCHN": P2.MCHN, "MCHN2": P2.MCHN2,
         "DYNAMIX": P2.DYNAMIX}                                                     # 0.648-t16


def _defines():
    text = HEADER.read_text()
    return {m.group(1): int(m.group(2)) for m in re.finditer(r"#define (RC_\w+) (\d+)u", text)}


def test_estimates_are_the_dsps():
    d = _defines()
    for name, kind in KINDS.items():
        assert d[f"RC_EST_{name}"] == P2.EST[kind], name
    assert set(P2.EST) == set(KINDS.values())


def test_overhead_is_measured():
    assert _defines()["RC_OVERHEAD"] == 8600                 # 6,803 measured x 1.25 (dnfw.mfx2.program.EST)


def test_budget_is_the_dsps_most():
    assert _defines()["RC_BUDGET"] == P2.P_DEFAULT * 5 // 16
    assert P2.DL_MOST_SIXTEENTHS == 5 and P2.DL_LEAST_SIXTEENTHS == 3


def test_route_c_refuses_before_the_layout_and_never_on_removal():
    src = ROUTE_C.read_text()
    body = src[src.index("static const char *toggle_(int s, int t)"):src.index("/* v0.643: under rt_busy")]
    add = body.index("} else {")
    assert body.index('return "CPU";') > add, "only adding a route is refused"
    assert body.index('return "CPU";') < body.index("rl_solve(&cand);")
    assert body.index('return "LOOP";') < body.index('return "CPU";')


@pytest.fixture(scope="module")
def lib():
    if not shutil.which("gcc"):
        pytest.skip("no native gcc")
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "rc.c").write_text(NATIVE % HEADER)
    subprocess.run(["gcc", "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror", "-o", str(d / "rc.so"),
                    str(d / "rc.c")], check=True)
    return ctypes.CDLL(str(d / "rc.so"))


def _chain(n, first=4):
    m = [0] * 16
    m[0] = 1 << first
    for t in range(first, first + n - 1):
        m[t] = 1 << (t + 1)
    return m


def _call(lib, fn, m, kinds):
    return getattr(lib, fn)((ctypes.c_ushort * 16)(*m), (ctypes.c_byte * 16)(*kinds))


def _most(lib, kind):
    """the longest chain of KIND the check takes (the ONESHOT on track 0 into tracks 4..)"""
    n = 0
    while n < 12:
        kinds = [-1] * 16
        for t in range(4, 4 + n + 1):
            kinds[t] = kind
        if _call(lib, "rc_refuse", _chain(n + 1), kinds):
            break
        n += 1
    return n


def test_cost_sums_every_involved_effect_once(lib):
    kinds = [-1] * 16
    for t in (4, 5, 6):
        kinds[t] = P2.MCHN2
    kinds[9] = P2.REVERB                         # not routed: not counted
    got = _call(lib, "rc_run", _chain(3), kinds)
    assert got == _defines()["RC_OVERHEAD"] + 3 * P2.EST[P2.MCHN2]


def test_fan_in_counts_the_target_once(lib):
    m = [0] * 16
    for s in range(4):
        m[s] = 1 << 15
    kinds = [-1] * 16
    kinds[15] = P2.REVERB
    assert _call(lib, "rc_run", m, kinds) == _defines()["RC_OVERHEAD"] + P2.EST[P2.REVERB]


def test_more_than_four_heavy_effects_chain(lib):
    # T10: the DSP left the fifth MNM F+D dry (and ran three of five REVERBs); T11 takes more of each
    # (the measured estimates: seven MNM F+D v2, six REVERBs; the gate's K5 and KR6 chains are within it)
    assert _most(lib, P2.MCHN2) == 7
    assert _most(lib, P2.REVERB) == 6


def test_the_limit_is_there(lib):
    # a long enough chain of the heaviest effect is refused, so it is never left silently dry
    assert _most(lib, P2.REVERB) < 12


def test_no_kit_no_refusal(lib):
    assert not _call(lib, "rc_refuse", _chain(12), [-1] * 16)

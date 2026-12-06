"""The FX-only zero signature must equal the ordinary sample scan.

Compare complete frame memory, including every effect/routing state word,
with the original scan forced only while collecting the final signatures.
"""
import pytest

from dnfw.mfx2 import program as P
from dnfw.perc.dsl import Mem
from test import test_mfx2_tracks as T


@pytest.mark.parametrize("mixed", [False, True])
@pytest.mark.parametrize("bad_route", [False, True])
@pytest.mark.parametrize("effect", [P.CHORUS, P.PHASER, P.REVERB])
def test_fx_signatures_match_full_scan_with_unequal_pointers(
        monkeypatch, mixed, bad_route, effect):
    owners = list(range(16))
    if mixed:
        owners[5:7] = [4, 4]  # FX and ordinary voices share one recipient.
    mem = T._mem(owners, {4: effect}, types={4: P.FX_TYPE}, tone=(0,))
    T._blocks(mem)
    # Deliberately violate pointer equality: FX clearing targets PP.BUFFERS,
    # while the stock fades use VOICE_BLOCKS. Both ordinary and FX tracks
    # have nonzero incoming mono so a shortcut on all tracks would fail.
    for v in range(16):
        mem.put(P.VOICE_BLOCKS + 4 * v, T.BLK + 0x80 * ((v + 7) % 16))
        for k in range(32):
            mem.put(T.BLK + 0x80 * v + 4 * k, 0x3F000000)
    for base in (P.FLAG_A, P.FLAG_S):
        for k in range(4):
            mem.put(base + 4 * k, 0x01010101)
    T._routes(mem, {0: [4, 8]}, bad_sum=bad_route)
    optimized = P._signatures

    def ordinary(p, layout):
        # Only suppress selection of the new shortcut, after all gathering,
        # fades, effect processing and routing have already completed.
        fxm = p.mem.get(layout.X["fxm"])
        p.mem.put(layout.X["fxm"], 0)
        optimized(p, layout)
        p.mem.put(layout.X["fxm"], fxm)

    observed = ordinary_observed = 0
    for _ in range(3):
        T.T._put16(mem, P.PP.TRIG_WORD + 2, 0xFFFF)
        reference = Mem(mem.read)
        reference.w = dict(mem.w)
        with monkeypatch.context() as patch:
            patch.setattr(P, "_signatures", ordinary)
            P.run_frame(T.L, reference)
        P.run_frame(T.L, mem)
        addresses = reference.w.keys() | mem.w.keys()
        assert all(reference.get(a) == mem.get(a) for a in addresses)
        mask = mem.get(T.L.X["injm"])
        for track in range(16):
            if not (mask >> track & 1):
                continue
            a, b = (mem.get(T.L.X[f"{name}{track}"]) for name in ("sa", "sb"))
            if mem.get(T.L.X["fxm"]) >> track & 1:
                voice = mem.get(T.L.X[f"injv{track}"])
                pointer = mem.get(P.PP.BUFFERS + 4 * voice)
                assert pointer != mem.get(P.VOICE_BLOCKS + 4 * voice)
                assert all(mem.get(pointer + 4 * k) == 0 for k in range(32))
                assert (a, b) == (0, 0)
                observed += 1
            else:
                ordinary_observed += (a, b) != (0, 0)
    if not bad_route:
        assert observed and ordinary_observed
    else:
        assert not observed and not ordinary_observed

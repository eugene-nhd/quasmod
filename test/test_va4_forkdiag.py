"""t45: scripts/va4_forkdiag.py's copy of the fork diagnostic's layout is the program's"""
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "scripts"))
sys.path.insert(0, str(HERE / "tools"))

from dnfw.va import program as _P                      # quasmod 1.0-t10: TSTRETCH's data follows the VA's state at +0x2400,
from dnfw.waverider import dsp as _D                   # so the readouts' words have no home until they get their own
pytestmark = pytest.mark.skipif(_P.DG_END > _D.VA_STATE_BYTES, reason="the VA4 readouts (DIAG) have no L2 home since quasmod "
                                "1.0-t10 (notes/VA4.md, 2026-12-22)")


def test_forkdiag_layout_is_the_programs():
    import va4_forkdiag as F
    from dnfw.va import program as P
    assert F.DG_FIELDS == P.DG_FIELDS and F.DG_N == P.DG_N and F.MODS == P.MODS
    assert all(F.dga(f) == P.dga(f) for f in P.DG_FIELDS)

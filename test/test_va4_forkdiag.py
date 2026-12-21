"""t45: scripts/va4_forkdiag.py's copy of the fork diagnostic's layout is the program's"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "scripts"))
sys.path.insert(0, str(HERE / "tools"))


def test_forkdiag_layout_is_the_programs():
    import va4_forkdiag as F
    from dnfw.va import program as P
    assert F.DG_FIELDS == P.DG_FIELDS and F.DG_N == P.DG_N and F.MODS == P.MODS
    assert all(F.dga(f) == P.dga(f) for f in P.DG_FIELDS)

"""BUG-10: full DENS blocks against the frozen v0.646 renderer."""
import struct

import pytest

from dnfw.mnm import bench, dens, rom
from dnfw.mnm import exact as X
from dnfw.md import core as K
from .v0647_reference.dens_render import render as old_render


@pytest.mark.parametrize("freq", (0x1000, 0x2400, 0x4000), ids=lambda v: f"BUG-10-pitch-{v:x}")
@pytest.mark.parametrize("wave", (0, 63, 127))
def test_dens_register_buffer_is_bit_identical_and_cheaper(monkeypatch, freq, wave):
    assert rom.available(), "BUG-10 needs the owner's Monomachine tables on the M4"
    current = dens.render
    old, new = bench.Bench(dens), bench.Bench(dens)
    knobs = [31, 80, 110, wave, 0, 0, 0, 64]
    for block in range(8):
        # Changing wave and pitch mid-note also proves the cache is rebuilt each block.
        knobs[3] = (wave + 17) % 128 if block >= 4 else wave
        f = freq + (37 if block >= 4 else 0)
        with monkeypatch.context() as m:
            m.setattr(dens, "render", old_render)
            want = old.block(X.increment(f), f, knobs, block == 0)
        with monkeypatch.context() as m:
            m.setattr(dens, "render", current)
            got = new.block(X.increment(f), f, knobs, block == 0)
        assert struct.pack("<16f", *got) == struct.pack("<16f", *want), f"BUG-10 block {block} audio"
        # Persistent phases/decimator state must agree, not only this block's output.
        state = old.L.md.state + 4*K.S0
        assert [old.mem.get(state+4*k) for k in range(22)] == [new.mem.get(state+4*k) for k in range(22)], "BUG-10 state"
        assert new.steps < old.steps, "BUG-10 expected fewer executed model instructions"

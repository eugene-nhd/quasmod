"""Dynamic DCUT changes must not alter the protected delay-time trajectory."""
import numpy as np
import pytest

from dnfw.mfx2 import mnmchain as M, program as P
from dnfw.perc import machines as PM
from dnfw.perc.dsl import bits, flt
from test.test_mnmchain import _frame_mem, _lanes, _layout, _put16


@pytest.mark.parametrize("long_delay", [False, True], ids=["time-glide", "long-delay-rate"])
def test_cutoff_sweeps_reversals_and_resonance_leave_dtim_state_exact(long_delay):
    layout, voice = _layout(), 3
    initial_time = 127 if long_delay else 0
    initial = {P.CHAIN_DSND: 32, P.CHAIN_DTIM: initial_time,
               P.CHAIN_DFB: 48, P.CHAIN_PING: 127, 318: 0}
    silent = ([0.0] * 32, [0.0] * 32)
    # Both real frame decoders see the same input, raw 8.8 DTIM and tempo.
    # Only the tested copy receives cutoff/resonance changes. The companion
    # keeps the original neutral cutoff and zero resonance throughout.
    varied, neutral = [
        _frame_mem(layout, voice, P.MCHN2, (0, 127, 0, 0, 0, 127, 64, 64), initial, silent, tempo=14400)
        for _ in range(2)
    ]
    state = layout.state + P.STATE_STRIDE * voice
    timing_state = ("D", "R", "W", "time_key", "time_target", "rate_target")
    timing_scratch = ("D0", "T", "RT", "Rn", "inc", "rs", "pos", "invR")
    # Sweep each half, reverse direction, cross zero both ways, then jump
    # across the full range. Each position is a real two-block control step.
    travel = (0, 32, 64, 96, 126, 127, 128, 160, 192, 224, 254,
              224, 192, 160, 128, 127, 126, 96, 64, 32, 0, 254,
              0, 254, 128, 127, 126, 127, 128, 254, 127, 0)
    short_times = (0, 0x180, 0, 0x700, 0x80, 0x300, 0)
    long_times = (0x7f00, 0x6300, 0x7f00, 0x3f80, 0x7f00, 0x5f00, 0x7f00)
    tempos = (14400, 13200, 18000, 9600, 14400, 6000, 16800)
    words_seen, audio = [], [[], []]
    for block in range(80):
        phase = min(block // 12, 6)
        time_word = (long_times if long_delay else short_times)[phase]
        cutoff = 127 if block < 16 else travel[(block - 16) // 2]
        resonance = (0, 64, 127, 127, 32, 0)[(block // 8) % 6]
        t = (np.arange(32) + 32 * block) / 48000
        source = np.stack((0.009 * np.sin(2 * np.pi * 110 * t) + 0.003 * np.sin(2 * np.pi * 6200 * t),
                           0.007 * np.sin(2 * np.pi * 173 * t + 0.4) - 0.002 * np.sin(2 * np.pi * 3900 * t)), axis=1)
        for index, memory in enumerate((varied, neutral)):
            _put16(memory, PM.FRAME + P.CHAIN_DTIM + 146 * voice, time_word)
            _put16(memory, PM.FRAME + 216, tempos[phase])
            _put16(memory, PM.FRAME + P.CHAIN_PING + 146 * voice, (cutoff if index == 0 else 127) << 8)
            _put16(memory, PM.FRAME + 318 + 146 * voice, (resonance if index == 0 else 0) << 8)
            for channel in range(2):
                for sample in range(32):
                    memory.put(P.LANES + 256 * voice + 128 * channel + 4 * sample,
                               bits(source[sample, channel]))
            P.run_frame(layout, memory)
            assert memory.get(layout.X["nblown"]) == 0, "a cutoff transition triggered the fault guard"
            audio[index].append(np.array(_lanes(memory, voice)).T)
        # Compare the actual float words, after every timestep, rather than
        # accepting a tolerance or checking only the final delay target.
        for name in timing_state:
            address = state + 4 * M.S[name]
            assert varied.get(address) == neutral.get(address), (block, cutoff, resonance, name)
        for name in timing_scratch:
            address = layout.mc.C[name]
            assert varied.get(address) == neutral.get(address), (block, cutoff, resonance, name)
        words_seen.append(tuple(varied.get(state + 4 * M.S[name]) for name in ("D", "R", "W")))
    rendered, opened = map(np.concatenate, audio)
    assert np.isfinite(rendered).all() and np.isfinite(opened).all()
    assert np.max(np.abs(rendered)) < 8 * P.LANE_LEVEL
    assert len({row[2] for row in words_seen}) == 80, "delay write position did not advance"
    if long_delay:
        assert len({row[1] for row in words_seen}) > 10, "long delay never exercised a changing rate"
        assert all(flt(row[1]) < 1 for row in words_seen)
    else:
        distances = np.array([flt(row[0]) for row in words_seen])
        assert np.any(np.diff(distances) > 0) and np.any(np.diff(distances) < 0)
        assert np.max(np.abs(rendered[512:] - opened[512:])) > 1e-4, "the audible echo never saw DCUT"
        assert np.max(np.abs(rendered[:, 0] - rendered[:, 1])) > 1e-3

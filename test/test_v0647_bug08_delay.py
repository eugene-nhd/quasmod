"""BUG-08. Deliver raw F+D controls through the production frame and render stereo."""
import functools

import numpy as np
import pytest

from dnfw.mfx import coldfire as front, pages
from dnfw.mfx2 import mnmchain as M, program as P
from dnfw.perc.dsl import flt
from test.test_mnmchain import _frame_mem, _layout, _lanes


@functools.lru_cache(maxsize=64)
def render(kind, send, cutoff=127, resonance=0, ping=0, dtim=0, count=48, impulse=(0.0125, 0.0), feedback=32):
    layout = _layout()
    voice = 3
    burst = ([0.0] * 32, [0.0] * 32)
    burst[0][4], burst[1][4] = impulse
    controls = {P.CHAIN_DSND: send, P.CHAIN_DTIM: dtim, P.CHAIN_DFB: feedback,
                P.CHAIN_PING: cutoff if kind == P.MCHN2 else ping, 318: resonance}
    mem = _frame_mem(layout, voice, kind, (0, 127, 0, 0, 0, 127, 64, 64), controls, burst, tempo=14400)
    output = []
    for block in range(count):
        if block:
            for i in range(64):
                mem.put(P.LANES + 256 * voice + 4 * i, 0)
        P.run_frame(layout, mem)
        output.append(np.array(_lanes(mem, voice)).T)
    return np.concatenate(output), flt(mem.get(layout.mc.C["snd2"]))


def test_bug08_identity_distinguishes_old_sounds_and_old_locks():
    assert P.MCHN == 13 and P.MCHN2 == 14
    assert P.MCHN2 in front.LISTED and P.MCHN not in front.LISTED
    assert P.MCHN in front.NEW_FILTERS
    assert pages.defaults(14)[pages.WDTH_ID] == 64
    assert pages.defaults(14)[pages.RSET] == 0
    assert pages.defaults(14)[pages.BWRT] == 127
    old = render(P.MCHN, 0)[0]
    new = render(P.MCHN2, 64)[0]
    assert np.array_equal(old, new)


@pytest.mark.parametrize("impulse", [(0.0125, 0), (0, 0.0125), (0.0125, 0.0125),
                                     (0.0125, -0.0125)])
def test_bug08_signed_send_preserves_stereo_and_changes_wet_phase_only(impulse):
    dry, zero = render(P.MCHN2, 64, impulse=impulse)
    neg, neg_gain = render(P.MCHN2, 32, impulse=impulse)
    pos, pos_gain = render(P.MCHN2, 96, impulse=impulse)
    assert zero == 0.0 and neg_gain == -0.25 and pos_gain == 0.25
    assert np.array_equal(dry[:375], neg[:375])
    assert np.array_equal(dry[:375], pos[:375])
    def isolated_repeats(send, full):
        # The high-pass transients of earlier repeats are still decaying.
        # Before the fourth arrival the response is a degree-two polynomial
        # in feedback. Extract each echo pass, including its signed tail.
        off, _ = render(P.MCHN2, send, impulse=impulse, feedback=0)
        half, _ = render(P.MCHN2, send, impulse=impulse, feedback=16)
        return (off - dry, full - off, full - 2 * half + off)
    nw, pw = isolated_repeats(32, neg), isolated_repeats(96, pos)
    for index, (n, pos_echo) in enumerate(zip(nw, pw), 1):
        echo = slice(375 * index, 375 * index + 170)
        assert np.max(np.abs(n[echo])) > 1e-5
        want = -n[echo, ::-1] if index % 2 else -n[echo]
        np.testing.assert_allclose(pos_echo[echo], want, rtol=1e-6, atol=1e-9)


def test_bug08_saved_ping_pong_keeps_the_old_first_echo_and_amount():
    impulse = (0.0125, -0.0125)
    legacy, _ = render(P.MCHN, 127, ping=1, impulse=impulse)
    muted, _ = render(P.MCHN, 0, ping=1, impulse=impulse)
    np.testing.assert_allclose(legacy, muted, atol=1e-9)


@pytest.mark.parametrize("cut,q", [(60, 0), (60, 100), (127, 127)])
def test_bug08_cutoff_and_resonance_work_in_feedback_path(cut, q):
    base, _ = render(P.MCHN2, 32)
    test, _ = render(P.MCHN2, 32, cut, q)
    dry, _ = render(P.MCHN2, 64)
    assert np.array_equal(test[:375], dry[:375])
    assert np.max(np.abs(test - base)) > 1e-5
    assert np.isfinite(test).all() and np.max(np.abs(test)) < 0.11
    if q and cut == 60:
        no_q, _ = render(P.MCHN2, 32, cut, 0)
        assert np.max(np.abs(test - no_q)) > 1e-5


def test_bug08_measured_cutoff_and_resonance_frequency_response():
    dry = render(P.MCHN2, 64, feedback=0)[0]
    def spectrum(cutoff, q):
        wet = render(P.MCHN2, 32, cutoff, q, feedback=0)[0] - dry
        return np.abs(np.fft.rfft(wet[360:, 0], 16384))
    hz = np.fft.rfftfreq(16384, 1 / 48000)
    opened, lowpass, resonant = spectrum(127, 0), spectrum(80, 0), spectrum(80, 100)
    def peak_ratio(a, b, lo, hi):
        band = (hz >= lo) & (hz <= hi)
        return 20 * np.log10(a[band].max() / b[band].max())
    assert abs(peak_ratio(lowpass, opened, 50, 100)) < 0.5
    assert peak_ratio(lowpass, opened, 5000, 10000) < -30
    assert peak_ratio(resonant, lowpass, 450, 1250) > 8


def test_bug08_compiled_effects_fit_between_recorder_and_routing():
    from pathlib import Path
    import json
    from dnfw.waverider import dsp
    from dnfw.sampler import stereo

    sharc = Path(__file__).resolve().parents[1] / "csrc/waverider/sharc"
    assert dsp.MAIN_TAP_L2 + dsp.MAIN_TAP_BYTES <= dsp.MFX2_L2_LOAD
    for name, start, capacity, next_start in (
            ("mfx2", dsp.MFX2_L2_LOAD, dsp.MFX2_L2_SPAN, dsp.MFX2Z_L2_LOAD),
            ("mfx2z", dsp.MFX2Z_L2_LOAD, dsp.MFX2Z_L2_SPAN, stereo.CODE_L2)):
        obj = json.loads((sharc / f"{name}.json").read_text())
        size = len(bytes.fromhex(obj["object_parcels_be"]))
        assert start + size + 64 <= start + capacity <= next_start

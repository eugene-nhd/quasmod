"""Signed DCUT: audible LP/HP, unchanged saved LP words and unsigned lock range."""
import ctypes
import subprocess

import numpy as np
import pytest

from test.test_v0647_bug08_delay import render
from dnfw.mfx2 import program as P


def test_dcut_signed_labels_cover_both_halves(tmp_path):
    from pathlib import Path
    header = Path(__file__).resolve().parents[1] / "csrc/waverider/mfx_dcut_control.h"
    source = tmp_path / "display.c"
    source.write_text('#include "' + str(header) + '"\n'
                      'void display(int v,char *s){mfx_dcut_text(v,s); }\n')
    lib = tmp_path / "display.so"
    subprocess.run(["cc", "-shared", "-fPIC", str(source), "-o", str(lib)], check=True)
    fn = ctypes.CDLL(str(lib)).display
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p]
    for raw, expected in [(0, "-127"), (27, "-100"), (117, "-10"), (126, "-1"),
                          (127, "0"), (128, "+1"), (137, "+10"), (227, "+100"), (254, "+127")]:
        buf = ctypes.create_string_buffer(8)
        fn(raw << 8, buf)
        assert buf.value.decode() == expected


def test_dcut_positive_half_removes_bass_and_keeps_dry_audio():
    dry = render(P.MCHN2, 64, feedback=0)[0]
    neutral = render(P.MCHN2, 32, 127, feedback=0)[0]
    highpass = render(P.MCHN2, 32, 207, feedback=0)[0]
    # Every word before the first echo stays identical, including both lanes.
    assert np.array_equal(highpass[:375], dry[:375])
    hz = np.fft.rfftfreq(16384, 1 / 48000)
    opened = np.abs(np.fft.rfft((neutral - dry)[360:, 0], 16384))
    filtered = np.abs(np.fft.rfft((highpass - dry)[360:, 0], 16384))
    low = (hz >= 50) & (hz <= 100)
    high = (hz >= 5000) & (hz <= 10000)
    assert 20 * np.log10(filtered[low].max() / opened[low].max()) < -25
    assert abs(20 * np.log10(filtered[high].max() / opened[high].max())) < 1
    assert np.isfinite(highpass).all()


@pytest.mark.parametrize("cutoff", [128, 191, 254, 255])
@pytest.mark.parametrize("resonance", [0, 127])
def test_dcut_highpass_extremes_stay_finite_stereo(cutoff, resonance):
    audio, _ = render(P.MCHN2, 32, cutoff, resonance, impulse=(0.0125, -0.009), feedback=64)
    assert np.isfinite(audio).all()
    assert np.max(np.abs(audio)) < 0.2
    assert np.max(np.abs(audio[:, 0] - audio[:, 1])) > 1e-4


def test_existing_delay_sounds_keep_exact_t6_output():
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, str(root / "scripts/t8_dcut_identity.py"), "check",
                    str(root / "test/data/t8/dcut-t6-reference.json")], check=True)

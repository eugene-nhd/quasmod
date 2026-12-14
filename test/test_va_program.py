"""ep/va: the VA's DSP program (dnfw.va.program, run as its model) beside the prototype's own oscillator, ladder
and envelope. The assembled code is held to the model bit for bit by the SHARC runner (its smp step)."""
import pathlib
import sys

import pytest

np = pytest.importorskip("numpy")
SYNTH = pathlib.Path(__file__).resolve().parents[3] / "synth-model" / "src"
if not SYNTH.is_dir():
    pytest.skip("the prototype (synth-model) is not here", allow_module_level=True)
sys.path.insert(0, str(SYNTH))

from dnfw.va import bench as B, machines as VM, program as P      # noqa: E402

CASES = {"saw": ({}, {0: 48}, -50), "saw, second saw": (dict(PW1=30), {0: 60}, -50),
         "pulse": (dict(WAV1=2, PW1=30), {0: 55}, -50), "muted pulse": (dict(WAV1=2, PW1=-64), {0: 48}, -38),
         "pluck": (dict(FRQ=50, RES=90, DEP=40, DEC=50, FTRK=32), {0: 36, 25: 48}, -50),
         "self-oscillation": (dict(FRQ=80, RES=127, LEV1=10), {0: 36}, -42)}


@pytest.mark.parametrize("name", CASES)
def test_the_program_sounds_as_the_prototype(name):
    knobs, notes, most = CASES[name]
    v = {**VM.DEFAULTS, **knobs}
    a, steps = B.play(lambda b: v, notes, 50)
    r = B.prototype(lambda b: v, notes, 50, exact=False)
    db = 10 * np.log10(np.mean((np.array(a) - r) ** 2) / np.mean(r ** 2))
    assert db < most and max(map(abs, a)) < 2.0
    assert steps < P.FLOOR


def test_the_silent_waves_are_silent_but_for_the_ladders_noise():
    v = {**VM.DEFAULTS, "WAV1": VM.CHOICES["WAV1"].index("OFF")}
    a, _ = B.play(lambda b: v, {0: 48}, 12)
    assert max(map(abs, a)) < 2e-3


def test_the_packed_loops_are_their_bodies_and_a_wrong_one_is_refused():
    import copy
    from dnfw.va import kernel as K
    good = P.kernels()                           # (each is held to its body as it loads)
    assert good["ladder"]["length"] < 100 and good["halfband"]["length"] < 36
    for name, f in P.BODIES.items():
        bad = copy.deepcopy(good[name])
        comp = next(c for c, _m in bad["code"] if len(c) == 1 and len(c[0][2]) == 2 and len(set(c[0][2])) == 2)
        comp[0][2][0] = comp[0][2][1]            # an operation reads another register
        with pytest.raises(AssertionError):
            K.check(f(), bad)


def test_each_slot_has_its_own_tolerances():
    v = {**VM.DEFAULTS, "RES": 100}
    a, _ = B.play(lambda b: v, {0: 40}, 6, t=3)
    b, _ = B.play(lambda b: v, {0: 40}, 6, t=4)
    assert a != b and max(map(abs, a)) < 2.0

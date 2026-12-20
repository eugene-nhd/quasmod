"""ep/va: the VA's DSP program (dnfw.va.program, run as its model) beside the prototype's whole voice
(vasynth.voice.render). The assembled code is held to the model bit for bit by the SHARC runner (its smp step)."""
import pathlib
import random
import sys

import pytest

np = pytest.importorskip("numpy")
SYNTH = pathlib.Path(__file__).resolve().parents[3] / "synth-model" / "src"
if not SYNTH.is_dir():
    pytest.skip("the prototype (synth-model) is not here", allow_module_level=True)
sys.path.insert(0, str(SYNTH))

from dnfw.va import bench as B, machines as VM, presets as PS, program as P      # noqa: E402

START = 96                                       # (the prototype's AMP opens over the first block)
FIRST = {0: 48}
CASES = {
    "saw": ({}, FIRST, -50), "saw, second saw": (dict(PW1=30), {0: 60}, -50),
    "pulse": (dict(WAV1="PULS", PW1=30), {0: 55}, -50), "muted pulse": (dict(WAV1="PULS", PW1=-64), FIRST, -38),
    "tpul": (dict(WAV1="TPUL", PW1=-10), FIRST, -50), "triangle": (dict(WAV1="TRI", PW1=40), {0: 60}, -60),
    "two": (dict(WAV2="PULS", LEV2=100, TUN2=7, FIN2=5), FIRST, -50),
    **{f"sub {k}": (dict(SUB1=k), {0: 60}, -48) for k in VM.CHOICES["SUB1"][1:]},
    "pwm": (dict(WAV1="PULS", PWM1=80, SPD1=80), FIRST, -50),
    "osc 2 synced": (dict(SMD="2>1", TUN2=7, LEV1=0, LEV2=100), FIRST, -65),
    "osc 1 synced": (dict(SMD="1>2", TUN1=9), FIRST, -65),
    "soft sync": (dict(SMD="2>1", TUN2=7, SNC=60, LEV2=100, WAV2="PULS"), FIRST, -50),
    "metal and AM": (dict(WAV1="PULS", LEV2=80, TUN2=19, FIN2=23, AM1="ON", SMD="METAL", SNC=90, FRQ=112, RES=20), {0: 60}, -55),
    "AM of the second": (dict(AM2=1, TUN2=7, LEV1=0, LEV2=100), FIRST, -50),
    "noise": (dict(WAV1="OFF", NLEV=100), FIRST, -90), "dark noise": (dict(WAV1="OFF", NLEV=100, NCOL=-40), FIRST, -90),
    "bright noise, held": (dict(WAV1="OFF", NLEV=100, NCOL=30, NSH=60), FIRST, -90),
    "noise fading in": (dict(WAV1="OFF", NLEV=100, NFAD=-50), FIRST, -90),
    "drive after": (dict(OVR=40, FRQ=80), {0: 40}, -55), "drive before": (dict(OVR=-50, FRQ=80, RES=60), {0: 40}, -55),
    "feedback": (dict(WAV1="FDB", LEV1=118, WAV2="TRI", LEV2=110, FRQ=58, RES=84), {0: 36}, -60),
    "bend": (dict(BND=40, SLI=60), FIRST, -55), "slide": (dict(SLI=50), {0: 48, 20: 60}, -50),
    "retrigger": (dict(TRG=1, SUB1="1OCT"), {0: 48, 17: 55}, -50),
    "pluck": (dict(FRQ=50, RES=90, DEP=40, FTRK=32), {0: 36, 25: 48}, -48),   # (2026-12-18: -49.96; the fall stops at 0 a block apart)
    # 2026-12-18: KTRK and ENV2 (its destinations: pitch, a level, a pulse width, the cutoff, drift; rising, falling)
    "ktrk fix2": (dict(WAV2="SAW", LEV2=100, TUN2=7, KTRK="FIX2"), {0: 36, 25: 55}, -50),
    "ktrk fix": (dict(KTRK="FIX", TUN1=5), {0: 36, 25: 60}, -50),
    "env2 pit2 sync": (dict(LEV1=0, LEV2=100, SMD="2>1", DST2="PIT2", DEP2=40, DEC2=40), {0: 48, 25: 55}, -50),
    "env2 pit down": (dict(DST2="PIT", DEP2=-20, ATK2=30, DEC2=50), {0: 48, 25: 43}, -50),
    "env2 pw1": (dict(WAV1="PULS", DST2="PW1", DEP2=50, DEC2=30), FIRST, -50),
    "env2 lev2": (dict(WAV2="TRI", DST2="LEV2", DEP2=63, ATK2=60, DEC2=60), FIRST, -50),
    "env2 frq": (dict(FRQ=40, RES=60, DST2="FRQ", DEP2=50, DEC2=35), {0: 36, 25: 48}, -50),
    "env2 legato": (dict(WAV1="PULS", DST2="PW1", DEP2=50, ATK2=20, DEC2=30), {0: 48, 12: 55, 24: 60}, -50),   # (tied: keeps falling)
    # (ENV2 on DRFT is not compared: the bench gives the prototype no drift numbers, the program draws its own)
    "self-oscillation": (dict(FRQ=80, RES=127, LEV1=10), {0: 36}, -42),
    "all of it": (dict(WAV1="TPUL", WAV2="SAW", LEV2=90, SUB1="1OCT", SUB2="5TH", PWM1=40, PWM2=50, SMD="METAL", AM1=1, AM2=1,
                       NLEV=60, NCOL=-20, OVR=30, FRQ=90, RES=80, DEP=20), {0: 45}, -50)}


def panel(**knobs):
    return {**VM.DEFAULTS, "DRFT": 0, **{c: VM.CHOICES[c].index(x) if isinstance(x, str) else x for c, x in knobs.items()}}


def apart(a, r):
    a, r = np.array(a)[START:], r[START:]
    return 10 * np.log10(np.mean((a - r) ** 2) / np.mean(r ** 2))


@pytest.mark.parametrize("name", CASES)
def test_the_program_sounds_as_the_prototype(name):
    knobs, notes, most = CASES[name]
    v = panel(**knobs)
    a, _steps = B.play(lambda b: v, notes, 50)
    assert apart(a, B.prototype(lambda b: v, notes, 50, exact=False)) < most and max(map(abs, a)) < 2.0


@pytest.mark.parametrize("k", range(len(PS.PRESETS)), ids=PS.NAMES)
def test_each_factory_sound_is_the_prototypes(k):
    v = {**PS.panel(k), "DRFT": 0}
    notes = {0: 43, 25: 48}
    fl = dict(zip(("ATK", "DEC", "SUS", "REL"), PS.fltr(k)))
    a, steps = B.play(lambda b: v, notes, 50, fl=fl)
    db = apart(a, B.prototype(lambda b: v, notes, 50, exact=False, fl=fl))
    top = 3.0 if k >= len(PS.PRESETS) - len(PS.A4) else 2.0     # an A4 port: its own levels, under the clip (3.0)
    assert db < (-30 if PS.NAMES[k] == "SELF OSC" else -45) and 0.02 < max(map(abs, a)) < top and steps < P.FLOOR
    assert all(VM.value(c, w) == x for (c, w), x in zip(PS.words(k).items(), PS.panel(k).values()))


def test_velocity_sets_each_notes_level_at_its_trig():
    """2026-12-15: a note's level is its trig's velocity / 127, held for the note; none sent (0) is full level"""
    v = panel(FRQ=80, RES=40)
    notes = {0: 48, 20: 55}
    full, _ = B.play(lambda b: v, notes, 40)
    top, _ = B.play(lambda b: v, notes, 40, vel={b: 127 for b in range(40)})
    assert top == full
    vel = {b: 64 if b < 20 else 100 for b in range(40)} | {5: 1, 25: 1}     # read at the trig only
    got, _ = B.play(lambda b: v, notes, 40, vel=vel)
    k = P.f32(1.0 / 127.0)
    for i, (g, f) in enumerate(zip(got, full)):
        assert g == P.f32(f * P.f32((64 if i < 20 * P.BLOCK else 100) * k))


@pytest.mark.parametrize("fl", [dict(ATK=60, DEC=50, SUS=64, REL=60), dict(ATK=0, DEC=10, SUS=25, REL=10),
                                dict(ATK=100, DEC=90, SUS=127, REL=100), dict(ATK=8, DEC=50, SUS=64, REL=60, DEL=10)],
                         ids=["slow", "quick", "long", "delayed"])
def test_the_ladder_follows_the_fltr_envelope(fl):
    """2026-12-15: the FLTR page's ATK DEC SUS REL move the ladder (DEP its amount), held then let go"""
    v = panel(FRQ=30, RES=60, DEP=40)
    a, _ = B.play(lambda b: v, {0: 48}, 400, off={250}, fl=fl)
    r = B.prototype(lambda b: v, {0: 48}, 400, exact=False, off={250}, fl=fl)
    assert apart(a, r) < (-42 if fl.get("DEL") else -45)    # (delayed: -43.6, the same envelope; longer at a low cutoff)


def test_the_fltr_envelope_holds_its_sustain_and_falls_when_let_go():
    """2026-12-19: the DN2's own envelope (its record, as the bench plays it): a trig's block sets it, the next rises"""
    d = B.Dsp()
    fl = dict(ATK=0, DEC=10, SUS=64, REL=10)
    seen = []
    for b in range(500):
        d.block(0, B.words(DEP=40), 48.0, b == 0, b == 300, 0, fl)
        seen.append(d.state(0, "ev"))
    assert seen[0] == 0.0 and seen[1] == 1.0 and abs(seen[290] - 64 / 127) < 1e-3 and seen[499] < 0.02
    assert d.fenv[0].stage == 3


def test_fltr_del_holds_the_attack_back_and_rset_restarts_it():
    """2026-12-19: DEL waits (8: 256 samples, 8 blocks, the DN2's table) before the attack (8: 90 blocks); RSET on starts a
    trig's attack from 0, off from where it is"""
    def run(rst):
        d, seen = B.Dsp(), []
        fl = dict(ATK=8, DEC=60, SUS=127, REL=40, DEL=8, RST=rst)
        for b in range(400):
            d.block(0, B.words(DEP=40), 48.0, b in (0, 250), False, 0, fl)
            seen.append(d.state(0, "ev"))
        return seen
    on, off = run(1), run(0)
    assert on[8] == 0.0 and 0.0 < on[10] < 0.1 and 0.3 < on[50] < 0.7 and on[120] == 1.0
    assert on[251] == 0.0 and 0.0 < on[300] < 0.6 and off[251] == 1.0 and off[330] == 1.0


def test_a_voice_does_not_rest_while_the_fltr_envelope_waits():
    """2026-12-19 (Eugene, va-batch2: DEL 40+ often silent): quiet long enough to rest (PERC's count) while the DN2's
    envelope waits: it keeps playing, and sounds as the filter opens (the bench's count stays high, so the test keeps the
    rise long); in release it rests"""
    from dnfw.perc import program as PPm
    rests = PPm.MNM_SCRATCH + PPm.RESTS_OFF
    d = B.Dsp(fill=lambda a: PPm.MNM_QUIET_BLOCKS if a == rests else 0)
    fl = dict(ATK=30, DEC=60, SUS=127, REL=40, DEL=40, RST=1)
    def blk(dd, b, off):                       # (2026-12-20: the count put back each block, as PERC's entry counts on:
        dd.mem.put(rests, PPm.MNM_QUIET_BLOCKS)     # the VA's note now clears it, as mnm_ages does)
        return max(abs(x) for x in dd.block(0, B.words(FRQ=20, DEP=60), 48.0, b == 0, off, 0, fl))
    out = [blk(d, b, False) for b in range(200)]
    assert max(out[180:]) > 0.0
    d2 = B.Dsp(fill=lambda a: PPm.MNM_QUIET_BLOCKS if a == rests else 0)
    seen = [blk(d2, b, b == 10) for b in range(200)]
    assert max(seen[150:]) == 0.0


def test_a_note_let_go_is_not_one_to_slide_from():
    v = panel(SLI=100)
    tied, _ = B.play(lambda b: v, {0: 36, 20: 60}, 30)
    loose, _ = B.play(lambda b: v, {0: 36, 20: 60}, 30, off={10})
    r = B.prototype(lambda b: v, {0: 36, 20: 60}, 30, exact=False, off={10})
    assert apart(loose, r) < -38 and apart(tied, r) > -10


def test_the_silent_waves_are_silent_but_for_the_ladders_noise():
    v = panel(WAV1="OFF")
    a, _ = B.play(lambda b: v, {0: 48}, 12)
    assert max(map(abs, a)) < 2e-3


def test_drift_moves_the_pitch_by_cents():
    d = B.Dsp()
    w = B.words(DRFT=127)
    at = []
    for b in range(200):
        d.block(0, w, 60, b == 0)
        at.append(d.state(0, "dt1") * P.FS)
    cents = 1200 * np.log2(np.array(at) / (440 * 2 ** (-9 / 12)))
    assert 0.5 < np.ptp(cents) < 60 and abs(cents).max() < 60


def test_random_sounds_stay_finite_and_in_level():
    for s in range(12):
        r = random.Random(s)
        v = {c: r.randrange(len(VM.CHOICES[c])) if c in VM.CHOICES else r.choice(
            (-64, 0, 63, r.randint(-64, 63)) if c in VM.BIPOLAR else (0, 127, r.randint(0, 127))) for c in VM.DEFAULTS}
        a, steps = B.play(lambda b: v, {0: r.randint(0, 127), 12: r.randint(0, 127)}, 24, off={8} if s & 1 else ())
        assert np.isfinite(a).all() and max(map(abs, a)) < 4.0, (s, v)
        assert steps < P.FLOOR, s


def test_the_packed_loops_are_their_bodies_and_a_wrong_one_is_refused():
    import copy
    from dnfw.va import kernel as K
    good = P.kernels()                           # (each is held to its body as it loads)
    # 2026-12-14: the solved ladder (Eugene's B), 94 instructions before; its drive in a pass of its own.
    # 2026-12-15: tuned 7's feedback highpass and its saturation, the output's clip
    assert good["ladder"]["length"] < 190 and good["ladder_dr"]["length"] < 190 and good["drive"]["length"] < 30
    assert good["halfband"]["length"] < 36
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


def test_fdbk_kick_sounds_on_every_trig():
    """2026-12-17 (Eugene, va-fenv1: "no sound after that"): FDB fed the ladder's raw output back, so once the filter
    closed its loop latched at the clip and the next trigs were silent; it now takes the highpassed output"""
    k = PS.NAMES.index("FDBK KICK")
    w, fl = PS.words(k), dict(zip(("ATK", "DEC", "SUS", "REL"), PS.fltr(k)))
    d = B.Dsp()
    for note in range(2):
        peak = max(max(abs(x) for x in d.block(0, w, 36.0, b == 0, b == 40, fl=fl)) for b in range(450))
        assert peak > 0.1, (note, peak)
    assert all(abs(d.state(0, s)) < 1.0 for s in ("s0", "s1", "s2", "s3")), "the ladder left at a DC level"

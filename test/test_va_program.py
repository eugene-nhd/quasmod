"""ep/va: the VA's DSP program (dnfw.va.program, run as its model) beside the prototype's whole voice
(VA4, 2026-12-20: dnfw.va4.proto.voice.render, the fork of synth-model's vasynth with VA4's additions). The assembled code
is held to the model bit for bit by the SHARC runner (its smp step)."""
import random

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")

from dnfw.va import bench as B, machines as VM, presets as PS, program as P      # noqa: E402
from dnfw.va4 import layout as X4                                                 # noqa: E402
from dnfw.va4.proto import env as PE                                              # noqa: E402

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


RETRIG = 5                                       # t58/t59: blocks from a later trig the program's own (the old sound faded
                                                 # in the trig block, a sounding voice's rise held over 4), its own tests


def apart(a, r, notes=(), start=START):
    """the program's samples against the prototype's, in dB, from START; NOTES' later trigs' RETRIG blocks left out"""
    keep = np.ones(len(r), bool)
    for b in notes:
        if b:
            keep[b * P.BLOCK:(b + RETRIG) * P.BLOCK] = False
    keep[:start] = False
    a, r = np.array(a)[keep], np.asarray(r)[keep]
    return 10 * np.log10(np.mean((a - r) ** 2) / np.mean(r ** 2))


@pytest.mark.parametrize("name", CASES)
def test_the_program_sounds_as_the_prototype(name):
    knobs, notes, most = CASES[name]
    v = panel(**knobs)
    a, _steps = B.play(lambda b: v, notes, 50)
    assert apart(a, B.prototype(lambda b: v, notes, 50, exact=False), notes) < most and max(map(abs, a)) < 2.0


@pytest.mark.parametrize("k", range(len(PS.PRESETS)), ids=PS.NAMES)
def test_each_factory_sound_is_the_prototypes(k):
    v = {**PS.panel(k), "DRFT": 0}
    notes = {0: 43, 25: 48}
    fl = dict(zip(("ATK", "DEC", "SUS", "REL"), PS.fltr(k)))
    a, steps = B.play(lambda b: v, notes, 50, fl=fl)
    db = apart(a, B.prototype(lambda b: v, notes, 50, exact=False, fl=fl), notes)
    top = 3.0 if k >= len(PS.PRESETS) - len(PS.A4) else 2.0     # an A4 port: its own levels, under the clip (3.0)
    assert db < (-30 if PS.NAMES[k] == "SELF OSC" else -45) and 0.02 < max(map(abs, a)) < top and steps < P.FLOOR
    assert all(VM.value(c, w) == x for (c, w), x in zip(PS.words(k).items(), PS.panel(k).values()))


def test_velocity_sets_each_notes_level_at_its_trig():
    """2026-12-15: a note's level is its trig's velocity / 127, held for the note; none sent (0) is full level. (2026-12-21:
    from the second block: AMP, open, rises over the first, velocity x its ramp)"""
    v = panel(FRQ=80, RES=40)
    notes = {0: 48, 20: 55}
    full, _ = B.play(lambda b: v, notes, 40)
    top, _ = B.play(lambda b: v, notes, 40, vel={b: 127 for b in range(40)})
    assert top == full
    vel = {b: 64 if b < 20 else 100 for b in range(40)} | {5: 1, 25: 1}     # read at the trig only
    got, _ = B.play(lambda b: v, notes, 40, vel=vel)
    k = P.f32(1.0 / 127.0)
    for i, (g, f) in enumerate(zip(got, full)):
        if i >= 2 * P.BLOCK and not 20 * P.BLOCK <= i < (20 + RETRIG) * P.BLOCK:  # (t58: the note a block after its
            # trig; the second's trig block fades the first to 0, then its rise is held to GAIN_RISE a block)
            assert g == P.f32(f * P.f32((64 if i < 20 * P.BLOCK else 100) * k))


def test_a_retrig_at_another_velocity_does_not_jump_the_gain():
    """t48 (Eugene's pops): the trig's block starts where the last block's gain ended (the old velocity x AMP's level),
    then ramps to the new velocity's; up to t47 it started at the new velocity x the old level, a step"""
    w = B.words(FRQ=90, RES=20)
    amp = dict(ATK=0, DEC=64, SUS=127, REL=64)
    for v0, v1 in ((127, 40), (40, 127), (64, 127)):
        d, end = B.Dsp(), None
        for b in range(43):                      # (the velocity word held from its trig, as the unit's table is)
            d.block(0, w, 48.0, b in (0, 40), False, v0 if b < 40 else v1, None, None, None, amp)
            ag, agd = d.state(0, "ag"), d.state(0, "agd")
            if b == 40 + P.NOTE_LATE:            # (t58: the note a block after its trig, which faded the old one to 0)
                assert ag == pytest.approx(end, rel=1e-6)
                assert ag + P.BLOCK * agd == pytest.approx(min(v1 / 127, end + P.GAIN_RISE), rel=1e-5)   # t53
            end = ag + P.BLOCK * agd


# ---- VA4 (2026-12-20): our own ENVF and ENV2 (the A4's law and shapes), their routes, vibrato, filter 2 ----------------
def _env_run(fl, x, blocks, trigs=(0,), offs=(), word="ev", knobs=None):
    """the DSP's envelope word, block by block, and the model's (proto.env.A4Env) for the same events"""
    d, m = B.Dsp(), PE.A4Env()
    xs = {**B.PV.X0, **x}
    f = {**B.FL0, **fl}
    w = B.words(**(knobs or {}))
    got, want = [], []
    for b in range(-P.NOTE_LATE, blocks):        # (t58: the program's note a block after its trig; b the note's blocks)
        d.block(0, w, 48.0, b + P.NOTE_LATE in trigs, b + P.NOTE_LATE in offs, fl=fl, x=x)
        if b < 0:
            continue
        got.append(d.state(0, word))
        if word == "ev":
            if b in trigs:
                m.trig(xs["ENVF SHP"])
            elif b in offs and not xs["ENVF LEN"]:
                m.release()
            want.append(m.advance(f["ATK"], f["DEC"], f["SUS"] / 127, f["REL"], xs["ENVF SHP"], xs["ENVF LEN"]))
        else:
            k = knobs or {}
            if b in trigs:
                m.trig(xs["ENV2 SHP"])
            elif b in offs and not xs["ENV2 LEN"]:
                m.release()
            want.append(m.advance(k.get("ATK2", 0) * 1.27, k.get("DEC2", 40), xs["ENV2 SUS"] / 127, xs["ENV2 REL"],
                                  xs["ENV2 SHP"], xs["ENV2 LEN"]))
    return np.array(got), np.array(want)


@pytest.mark.parametrize("shp", [0, 2, 4, 6, 8, 10], ids=lambda s: X4.SHAPES[s])
def test_envf_is_the_a4s_envelope_in_each_shape(shp):
    """each of the six curves (rise LIN / EXP / FULL, fall LIN / EXP): attack, decay to SUS, release at the note's end, as
    the model block for block; the law's times (T(v) = 1.1e-4 v^2.29 s)"""
    fl = dict(ATK=14, DEC=16, SUS=64, REL=16)
    got, want = _env_run(fl, {"ENVF SHP": shp}, 260, offs={170})
    assert np.abs(got - want).max() < 2e-3, np.abs(got - want).max()
    ta = PE.a4_time(14) / P.BDT                  # the attack's blocks (65)
    top = int(np.argmax(want >= 1.0))
    if shp < 8:
        assert abs(top - ta) <= 2
    else:
        assert want[0] == 1.0 and abs(int(np.argmax(want < 1.0)) - ta) <= 2
    assert abs(want[169] - 64 / 127) < 0.02 and want[259] < 0.02
    if shp in (0, 4, 8):                         # linear falls: done at T x the range
        assert want[169] == pytest.approx(64 / 127, abs=1e-9)
        assert want[170 + int(PE.a4_time(16) * 64 / 127 / P.BDT) + 2] == 0.0


def test_an_odd_shape_restarts_from_0_and_an_even_one_does_not():
    fl = dict(ATK=14, DEC=127, SUS=127, REL=16)
    for shp, first in ((2, 1.0), (3, 0.0)):
        got, want = _env_run(fl, {"ENVF SHP": shp}, 120, trigs=(0, 100))
        assert np.abs(got - want).max() < 2e-3
        assert got[99] == 1.0 and (got[100] < 0.05 if first == 0.0 else got[100] == 1.0)


def test_dec_and_rel_127_never_fall():
    got, want = _env_run(dict(ATK=0, DEC=127, SUS=0, REL=127), {"ENVF SHP": 0}, 60, offs={30})
    assert (got == 1.0).all() and (want == 1.0).all()


def test_len_lets_go_after_its_time_whatever_the_note():
    """LEN 20 (T(20) = 0.105 s, 157 blocks): released then though the note is held; the note's end ignored before it"""
    fl = dict(ATK=0, DEC=127, SUS=127, REL=10)
    got, want = _env_run(fl, {"ENVF SHP": 0, "ENVF LEN": 20}, 200, offs={40})
    assert np.abs(got - want).max() < 2e-3
    n = PE.a4_time(20) / P.BDT
    assert got[int(n) - 2] == 1.0 and 0.0 < got[int(n) + 20] < 0.5 and got[int(n) + 40] == 0.0


def test_env2_is_the_same_envelope_with_its_own_sus_rel_shp():
    got, want = _env_run({}, {"ENV2 SHP": 7, "ENV2 SUS": 40, "ENV2 REL": 18}, 220, offs={150}, word="e2v",
                         knobs=dict(ATK2=12, DEC2=15))
    assert np.abs(got - want).max() < 2e-3 and got[149] == pytest.approx(40 / 127, abs=0.03) and got[219] < 0.05


ENV_CASES = {
    "envf ladder lin": (dict(FRQ=30, RES=60, DEP=40), dict(ATK=20, DEC=30, SUS=50, REL=25), {"ENVF SHP": 0}),
    "envf ladder exp attack": (dict(FRQ=30, RES=60, DEP=40), dict(ATK=20, DEC=30, SUS=50, REL=25), {"ENVF SHP": 7}),
    "envf ladder full": (dict(FRQ=30, RES=60, DEP=-30), dict(ATK=15, DEC=30, SUS=50, REL=25), {"ENVF SHP": 10}),
    "envf len": (dict(FRQ=30, RES=60, DEP=40), dict(ATK=10, DEC=127, SUS=127, REL=25), {"ENVF LEN": 25}),
    "envf A pit": ({}, dict(ATK=10, DEC=25, SUS=0, REL=25), {"ENVF DST A": 0x14, "ENVF DEP A": 70}),
    "envf B lev2 and A pw1": (dict(WAV1="PULS", WAV2="TRI"), dict(ATK=10, DEC=25, SUS=30, REL=25),
                              {"ENVF DST B": 0x07, "ENVF DEP B": 120, "ENVF DST A": 0x0C, "ENVF DEP A": 20}),
    "env2 B frq, A pit2": (dict(FRQ=40, RES=50, DST2="PIT2", DEP2=10, LEV2=90, ATK2=8, DEC2=25),
                           {}, {"ENV2 DST B": 0x22, "ENV2 DEP B": 110, "ENV2 SUS": 30, "ENV2 REL": 20}),
    "env2 B ovr, sustain": (dict(FRQ=90, ATK2=10, DEC2=20), {}, {"ENV2 DST B": 0x24, "ENV2 DEP B": 30,
                                                                  "ENV2 SUS": 100, "ENV2 SHP": 1}),
    "vibrato": ({}, {}, {"VIB DEP": 90, "VIB SPD": 90}),
    "vibrato fading in": ({}, {}, {"VIB DEP": 120, "VIB SPD": 80, "VIB FAD": 64 - 20}),
    "vibrato fading out": ({}, {}, {"VIB DEP": 120, "VIB SPD": 80, "VIB FAD": 64 + 18}),
}


@pytest.mark.parametrize("name", ENV_CASES)
def test_va4s_envelopes_routes_and_vibrato_sound_as_the_prototype(name):
    knobs, fl, x = ENV_CASES[name]
    v = panel(**knobs)
    notes = {0: 48, 200: 43}
    a, steps = B.play(lambda b: v, notes, 260, off={150}, fl=fl, x=x)
    r = B.prototype(lambda b: v, notes, 260, exact=False, off={150}, fl=fl, x=x)
    assert apart(a, r, notes) < -45 and max(map(abs, a)) < 2.0 and steps < P.FLOOR


# ---- 2026-12-21: VA4's AMP envelope (ours, the A4's: proto.env.A4Env with AMP_FLOOR; stock's amp left open) -----------
def _amp_run(amp, shp, blocks, trigs=(0,), offs=()):
    """the DSP's AMP level block by block, the model's for the same events, and each block's samples"""
    d, m = B.Dsp(), PE.A4Env(X4.AMP_FLOOR)
    a = {**B.PV.AMP0, **amp}
    w = B.words()
    got, want, outs = [], [], []
    for b in range(-P.NOTE_LATE, blocks):        # (t58: as _env_run)
        o = d.block(0, w, 48.0, b + P.NOTE_LATE in trigs, b + P.NOTE_LATE in offs, x={"AMP SHP": shp}, amp=amp)
        if b < 0:
            continue
        outs.append(o)
        got.append(d.state(0, "av"))
        if b in trigs:
            m.trig(shp)
        elif b in offs:
            m.release()
        want.append(m.advance(a["ATK"], a["DEC"], a["SUS"] / 127, a["REL"], shp, 0.0))
    return np.array(got), np.array(want), outs


@pytest.mark.parametrize("shp", range(12), ids=lambda s: X4.SHAPES[s])
def test_amp_is_the_a4s_envelope_in_each_shape(shp):
    """attack, decay to SUS, release at the note's end, as the model block for block, in all 12 shapes; the release ends
    in exact silence (a falling level under AMP_FLOOR is 0)"""
    got, want, outs = _amp_run(dict(ATK=14, DEC=16, SUS=64, REL=16), shp, 430, offs={170})
    assert np.abs(got - want).max() < 2e-3, np.abs(got - want).max()
    assert abs(want[169] - 64 / 127) < 0.02 and want[429] == 0.0 and got[429] == 0.0     # (exponential: 2.3 T to -96 dB)
    assert max(abs(x) for x in outs[-1]) == 0.0


def test_amp_restarts_from_0_on_an_odd_shape_only():
    for shp, first in ((2, 1.0), (3, 0.0)):
        got, want, _ = _amp_run(dict(ATK=14, DEC=127, SUS=127, REL=16), shp, 120, trigs=(0, 100))
        assert np.abs(got - want).max() < 2e-3
        assert got[99] == 1.0 and (got[100] < 0.05 if first == 0.0 else got[100] == 1.0)


def test_amp_rel_127_holds_and_a_note_off_starts_the_release_from_where_it_is():
    got, _w, _ = _amp_run(dict(ATK=0, DEC=127, SUS=127, REL=127), 0, 60, offs={30})
    assert (got == 1.0).all()
    got, want, _ = _amp_run(dict(ATK=40, DEC=127, SUS=127, REL=10), 0, 120, offs={20})     # let go mid-attack
    assert np.abs(got - want).max() < 2e-3 and 0.0 < got[19] < 0.5 and got[21] < got[19] and got[119] == 0.0


def test_amp_shapes_the_track_ramped_across_each_block():
    """the samples on their way to the track: velocity x AMP, from the last block's level to this one's in BLOCK steps"""
    amp = dict(ATK=20, DEC=30, SUS=40, REL=20)
    d = B.Dsp()
    w = B.words()
    opened = B.Dsp()
    prev = 0.0
    for b in range(60):
        got = d.block(0, w, 48.0, b == 0, b == 40, vel=100 if b == 0 else 0, x={"AMP SHP": 2}, amp=amp)
        ref = opened.block(0, w, 48.0, b == 0, b == 40, vel=100 if b == 0 else 0, x={"AMP SHP": 2})
        now = d.state(0, "av")
        if b > 2:                                # (the open reference's own ramp over its first block)
            g = [100 / 127 * (prev + (now - prev) * (i + 1) / P.BLOCK) for i in range(P.BLOCK)]
            assert np.allclose(got, [r / (100 / 127) * x for r, x in zip(ref, g)], rtol=1e-4, atol=1e-7)
        prev = now


AMP_CASES = {
    "lin": (dict(ATK=20, DEC=30, SUS=50, REL=25), 0), "exp attack, exp fall": (dict(ATK=25, DEC=35, SUS=40, REL=30), 7),
    "full, restart": (dict(ATK=15, DEC=30, SUS=70, REL=20), 11), "pluck": (dict(ATK=0, DEC=28, SUS=0, REL=10), 3),
}


@pytest.mark.parametrize("name", AMP_CASES)
def test_amp_sounds_as_the_prototype(name):
    amp, shp = AMP_CASES[name]
    v = panel(FRQ=90, RES=30)
    notes = {0: 48, 200: 43}
    x = {"AMP SHP": shp}
    a, steps = B.play(lambda b: v, notes, 300, off={150}, x=x, amp=amp)
    r = B.prototype(lambda b: v, notes, 300, exact=False, off={150}, x=x, amp=amp)
    assert apart(a, r, notes) < -45 and max(map(abs, a)) < 2.0 and steps < P.FLOOR


def test_a_voice_does_not_rest_while_amp_rises_and_rests_once_it_has_closed():
    """an exponential attack starts under -96 dB (PERC's quiet count would rest it): it keeps playing while AMP rises; let
    go, AMP closes to exact silence and the voice rests"""
    from dnfw.perc import program as PPm
    rests = PPm.MNM_SCRATCH + PPm.RESTS_OFF
    amp = dict(ATK=110, DEC=127, SUS=127, REL=8)

    def blk(dd, b, off):                         # (the count put back each block, as PERC's entry counts on)
        dd.mem.put(rests, PPm.MNM_QUIET_BLOCKS)
        return max(abs(x) for x in dd.block(0, B.words(), 48.0, b == 0, off, x={"AMP SHP": 4}, amp=amp))
    d = B.Dsp(fill=lambda a: PPm.MNM_QUIET_BLOCKS if a == rests else 0)
    out = [blk(d, b, False) for b in range(300)]
    assert max(out[280:]) > 0.0 and d.state(0, "ast", raw=True) == 1
    d2 = B.Dsp(fill=lambda a: PPm.MNM_QUIET_BLOCKS if a == rests else 0)
    seen = [blk(d2, b, b == 200) for b in range(300)]
    assert max(seen[190:200]) > 0.0 and max(seen[260:]) == 0.0


def test_a_rested_voice_settles_and_its_next_note_starts_clean():
    """t50 (Eugene's pops): a voice rested while it still sounded came back with its frozen filters and envelopes, a
    one-sample step at the next note's start. Resting now settles it (filters, halfband, AMP / ENVF / ENV2 at 0); the
    oscillators' phases stay. Its next note starts as smoothly as a fresh voice's"""
    from dnfw.perc import program as PPm
    rests = PPm.MNM_SCRATCH + PPm.RESTS_OFF
    w = B.words(FRQ=70, RES=60)
    amp = dict(ATK=0, DEC=54, SUS=0, REL=59)

    def first_step(out):
        return max(abs(b - a) for a, b in zip(out[:4], out[1:5]))
    fresh = B.Dsp()
    clean = first_step(fresh.block(0, w, 60.0, True, amp=amp))
    d = B.Dsp()
    for b in range(30):
        d.block(0, w, 60.0, b == 0, amp=amp)
    assert d.state(0, "av") > 0.05 and d.state(0, "s0") != 0.0
    d.mem.put(rests, PPm.MNM_QUIET_BLOCKS)       # PERC's count says quiet (as the SHARC runner's did, the voice sounding)
    phase = d.state(0, "p1")
    assert d.block(0, w, 60.0, False, amp=amp) == [0.0] * P.BLOCK
    for n in P.SETTLED + ("qg",):
        assert (d.state(0, n, raw=True) if n != "qg" else d.mem.get(d.L.slot(0) + 4 * P.FK_SW["qg"])) == 0, n
    assert all(d.mem.get(d.L.slot(0) + 4 * (P.NS + k)) == 0 for k in range(P.HIST))
    assert d.state(0, "p1") == phase
    again = first_step(d.block(0, w, 60.0, True, amp=amp))
    assert again <= 2 * clean


def test_a_retrig_on_a_sounding_voice_rises_at_most_gain_rise_a_block():
    """t53 (Eugene's overlap pops): a retrig while the voice still sounds (released, AMP at a few %) rises its gain at
    most GAIN_RISE a block, then follows AMP; from silence the first block reaches AMP's level as before"""
    assert B.PV.GAIN_RISE == P.GAIN_RISE                                     # the prototype's the same
    w = B.words(FRQ=90, RES=20)
    amp = dict(ATK=0, DEC=64, SUS=0, REL=64)
    fresh = B.Dsp()
    fresh.block(0, w, 48.0, True, amp=amp)
    fresh.block(0, w, 48.0, False, amp=amp)     # (t58: the note's first block, a block after its trig)
    assert fresh.state(0, "ge") == pytest.approx(fresh.state(0, "av"), rel=1e-6) and fresh.state(0, "av") > 0.9
    d = B.Dsp()
    b = 0
    while b < 30 or d.state(0, "ge") > 0.05:
        d.block(0, w, 48.0, b == 0, b == 20, amp=amp)
        b += 1
    g = d.state(0, "ge")
    assert 0.0 < g <= 0.05
    seen = [g]
    for b in range(6):
        d.block(0, w, 48.0, b == 0, amp=amp)
        seen.append(d.state(0, "ge"))
        assert d.state(0, "ag") == pytest.approx(seen[-2], rel=1e-6)          # continuous block to block
    steps = np.diff(seen)
    assert max(steps) <= P.GAIN_RISE + 1e-6 and seen[-1] == pytest.approx(d.state(0, "av"), rel=1e-6)


def test_a_voice_rests_as_soon_as_amp_has_ended():
    """t54 (optimization 2): once AMP's level and the gain are exactly 0 (and AMP not rising) the voice rests at once,
    without PERC's 64 quiet blocks; a voice still sounding, or rising, does not"""
    w = B.words(FRQ=90, RES=20)
    amp = dict(ATK=0, DEC=64, SUS=127, REL=8)
    d = B.Dsp()
    played = []
    for b in range(400):
        out = d.block(0, w, 48.0, b == 0, b == 20, amp=amp)
        played.append((d.steps, d.state(0, "av"), max(map(abs, out))))
    end = next(b for b, (_, av, _) in enumerate(played) if av == 0.0 and b >= P.NOTE_LATE)   # (t58: the note's)
    assert end > 20 and all(pk > 0 for _, _, pk in played[1:20])
    assert all(st < 2000 and pk == 0.0 for st, _, pk in played[end + 1:])          # resting: ~1,100 steps
    assert all(st > 5000 for st, _, _ in played[P.NOTE_LATE:end])          # (t58: from the note's first block)
    slow = B.Dsp()                                                                # a slow attack starting at 0
    for b in range(5):
        slow.block(0, w, 48.0, b == 0, amp=dict(ATK=100, DEC=64, SUS=127, REL=8), x={"AMP SHP": 1})
        assert slow.steps > 5000 or b < P.NOTE_LATE


F2_CASES = [(t, fr, rs) for t in range(7) for fr, rs in ((40, 20), (85, 100))]


@pytest.mark.parametrize("typ,freq,reso", F2_CASES, ids=[f"{X4.F2_TYPES[t]} {f} {r}" for t, f, r in F2_CASES])
def test_filter2_each_type_sounds_as_the_prototype(typ, freq, reso):
    """(the first blocks differ: the prototype's AMP opens over the first block, and a resonant filter 2 keeps it a while)"""
    v = panel(WAV1="SAW", FRQ=110, DEP=20)
    f2 = dict(TYPE=typ, FREQ=freq, RESO=reso, DEP=64 + 30, TRK=32)
    notes = {0: 40, 40: 52}
    fl = dict(ATK=8, DEC=20, SUS=40, REL=20)
    a, _ = B.play(lambda b: v, notes, 80, fl=fl, f2=f2)
    r = B.prototype(lambda b: v, notes, 80, exact=False, fl=fl, f2=f2)
    assert apart(a, r, notes, start=1200) < -45


def _resp(c, f):
    """filter 2's response at F hertz for the coefficients C (the SVF's own equations, on a 48 kHz complex tone)"""
    a1, a2, a3, m0, m1, m2 = c
    n = 6000
    x = np.exp(2j * np.pi * f / P.RATE * np.arange(n))
    s1 = s2 = 0j
    y = np.zeros(n, complex)
    for i in range(n):
        v3 = x[i] - s2
        v1 = a1 * s1 + a2 * v3
        v2 = s2 + a2 * s1 + a3 * v3
        s1, s2 = 2 * v1 - s1, 2 * v2 - s2
        y[i] = m0 * x[i] + m1 * v1 + m2 * v2
    return abs(y[-1] / x[-1])


def test_filter2_types_respond_as_the_a4_manual_says():
    from dnfw.va4.proto import voice as PV
    fc = 20.0 * 1000.0 ** (64 / 127)             # FREQ 64
    lo, hi = fc / 16, min(fc * 16, 20000)

    def c(t, r):
        return PV.f2_coeffs(t, 64, r, 0, 0, 48, 0)[:6]   # (t44: then g, k)
    lp2, lp1, bp, hp1, hp2, bs, pk = (c(t, 0) for t in range(7))
    assert _resp(lp2, lo) == pytest.approx(1, abs=0.01) and _resp(lp2, hi) < 0.01            # 12 dB/oct
    assert _resp(lp1, lo) == pytest.approx(1, abs=0.01) and 0.04 < _resp(lp1, hi) < 0.1     # 6 dB/oct (1-pole)
    assert _resp(hp2, hi) == pytest.approx(1, abs=0.02) and _resp(hp2, lo) < 0.01
    assert _resp(hp1, hi) == pytest.approx(1, abs=0.02) and 0.04 < _resp(hp1, lo) < 0.1
    assert _resp(bp, fc) == pytest.approx(0.5, abs=0.02) and _resp(bp, lo) < 0.1 and _resp(bp, hi) < 0.1
    assert _resp(bs, fc) < 0.01 and _resp(bs, lo) > 0.95 and _resp(bs, hi) > 0.95
    assert all(abs(_resp(pk, f) - 1) < 1e-6 for f in (lo, fc, hi))                         # PK at RES 0: flat
    pk100, bs100 = c(6, 100), c(5, 100)
    assert _resp(pk100, fc) > 5 and _resp(pk100, lo) == pytest.approx(1, abs=0.05)          # its peak grows with RES
    assert _resp(bs100, fc * 1.2) > _resp(bs, fc * 1.2)                                     # the notch narrows
    assert _resp(c(0, 100), fc) > 5                                                         # resonance


def test_vibrato_moves_both_oscillators_by_its_depth_at_its_rate():
    d = B.Dsp()
    x = {"VIB DEP": 127, "VIB SPD": 96}          # 6.4 Hz, 2 semitones
    w = B.words(WAV2="SAW", LEV2=100, TUN2=7, DRFT=0)
    c1, c2 = [], []
    for b in range(400):
        d.block(0, w, 48.0, b == 0, x=x)
        if b < P.NOTE_LATE:                      # (t58: the note's blocks)
            continue
        c1.append(1200 * np.log2(d.state(0, "dt1") * P.FS / (440 * 2 ** (-21 / 12))))
        c2.append(1200 * np.log2(d.state(0, "dt2") * P.FS / (440 * 2 ** (-14 / 12))))
    c1, c2 = np.array(c1), np.array(c2)
    assert max(c1) == pytest.approx(200, abs=3) and min(c1) == pytest.approx(-200, abs=3)
    assert np.abs(c1 - c2).max() < 0.5
    zs = np.flatnonzero(np.sign(c1[:-1]) != np.sign(c1[1:]))      # half periods
    period = 2 * np.diff(zs).mean() * P.BDT
    assert period == pytest.approx(1 / 6.4, rel=0.02)


def test_carriers_low_bytes_are_not_the_knobs_and_the_borrowed_words_are_not_read():
    """VA4's values ride the low bytes of 16 VA controls' frame words: the program masks them off (here: values that move
    nothing, AMP SHP on SLI's word and the vibrato's rate with its depth 0, and unmapped destinations); stock's 8
    borrowed words (what the ColdFire leaves there, or anything else) change nothing"""
    v = panel(WAV1="PULS", SLI=0, TUN1=5, SPD1=60, PWM1=40, NLEV=30, NSH=40, LEV2=80, WAV2="SAW", SMD="METAL", SNC=100)
    base, _ = B.play(lambda b: v, {0: 48, 10: 55}, 20)
    junk = {"AMP SHP": 0xFF, "VIB SPD": 0xFF, "VIB FAD": 0x13, "ENVF DST A": 0x77, "ENVF DST B": 0xFE, "ENV2 DST B": 0x01,
            "ENV2 LEN": 0, "ENVF LEN": 0}
    other, _ = B.play(lambda b: v, {0: 48, 10: 55}, 20, x=junk)
    assert other == base
    d, e = B.Dsp(), B.Dsp()
    e.borrowed = {s: (0x5A5A + 0x1111 * k) & 0xFFFF for k, s in enumerate(X4.BORROWED)}
    w = B.words(**{c: x for c, x in v.items() if c in VM.SLOTS and c != "DRFT"})
    for b in range(12):
        assert d.block(0, w, 48.0, b == 0, b == 8) == e.block(0, w, 48.0, b == 0, b == 8)


def test_the_stock_filter_is_switched_off_on_our_track():
    from dnfw.perc import program as PPm
    at = PPm.RECORDS + PPm.RECORD_STRIDE * 6 + P.R_DSPFILTER
    d = B.Dsp(fill=lambda a: 3 if a == at else 0)
    d.block(6, B.words(), 48.0, True)
    assert d.mem.get(at) == 0


def test_a_voice_does_not_rest_while_envf_rises():
    """2026-12-19 (Eugene, va-batch2: often silent): quiet long enough to rest (PERC's count) while ENVF rises from a shut
    ladder: it keeps playing, and sounds as the filter opens; let go, it rests"""
    from dnfw.perc import program as PPm
    rests = PPm.MNM_SCRATCH + PPm.RESTS_OFF
    fl = dict(ATK=30, DEC=60, SUS=127, REL=10)

    def blk(dd, b, off):                         # (the count put back each block, as PERC's entry counts on)
        dd.mem.put(rests, PPm.MNM_QUIET_BLOCKS)
        return max(abs(x) for x in dd.block(0, B.words(FRQ=20, DEP=60), 48.0, b == 0, off, 0, fl))
    d = B.Dsp(fill=lambda a: PPm.MNM_QUIET_BLOCKS if a == rests else 0)
    out = [blk(d, b, False) for b in range(200)]
    assert max(out[180:]) > 0.0 and d.state(0, "stage", raw=True) == 1
    d2 = B.Dsp(fill=lambda a: PPm.MNM_QUIET_BLOCKS if a == rests else 0)
    seen = [blk(d2, b, b == 10) for b in range(200)]
    assert max(seen[150:]) == 0.0


def test_a_note_let_go_is_not_one_to_slide_from():
    v = panel(SLI=100)
    tied, _ = B.play(lambda b: v, {0: 36, 20: 60}, 30)
    loose, _ = B.play(lambda b: v, {0: 36, 20: 60}, 30, off={10})
    r = B.prototype(lambda b: v, {0: 36, 20: 60}, 30, exact=False, off={10})
    assert apart(loose, r, {20: 0}) < -38 and apart(tied, r, {20: 0}) > -10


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
        if b >= P.NOTE_LATE:                     # (t58: the note's blocks)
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
    # t60 (optimisation 3): held to their cycles (instructions + stalls, the chip's cost), not instructions alone
    cyc = {n: q["length"] + q["stalls"] for n, q in good.items()}
    assert cyc["ladder"] < 260 and cyc["ladder_dr"] < 260 and cyc["ladder_fm"] < 260 and cyc["ladder_dr_fm"] < 260
    assert good["drive"]["length"] < 30 and cyc["halfband"] < 45 and cyc["mix_am"] < 55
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


# ---- t44: the A4's tuning-fork LFO (one a voice, run per sample by the DSP: proto.fork; layout.FORK_*) -----------------
FORK_CASES = {
    "pitch, triangle": ({}, {"M": 10, "SPD": 96, "DA": 80, "A": "PIT"}),
    "cutoff and filter 2": ({}, {"M": 11, "SPD": 96, "DA": 100, "A": "FRQ", "DB": 90, "B": "F2FRQ"}),
    "random on level 1, B on pitch 2, trig": ({}, {"M": 5, "SPD": 70, "WAV": 6, "DA": 100, "A": "LEV1", "DB": 20,
                                                   "B": "PIT2", "MODE": 1}),
    "LFO2's on OSC2, level 2 and pitch 2": ({}, {"M": 9, "SPD": 40, "WAV": 0, "DA": 30, "A": "LEV2", "DB": 70, "B": "PIT2",
                                                 "J": 1}),
    "a block-rate route, hold": ({}, {"M": 3, "SPD": 80, "WAV": 2, "DA": 100, "A": "PW1", "MODE": 2}),
    "one shot, fading in": ({}, {"M": 12, "SPD": 60, "WAV": 3, "DA": 110, "A": "PIT1", "MODE": 3, "FAD": 40}),
    "half, ramp, slow down": ({}, {"M": 1, "SPD": 20, "WAV": 5, "DA": 127, "A": "FRQ", "MODE": 4, "SPH": 32}),
    "exp, phase, sync on": (dict(SMD="2>1", TUN2=7, LEV2=100), {"M": 8, "SPD": 90, "WAV": 4, "DA": 0, "A": "LEV1",
                                                                "SPH": 64}),
}
FORK_KNOBS = dict(WAV2="SAW", LEV2=80, FRQ=90, RES=30, SUB1="1OCT")


@pytest.mark.parametrize("name", FORK_CASES)
def test_the_tuning_fork_sounds_as_the_prototype(name):
    knobs, fk = FORK_CASES[name]
    v = panel(**{**FORK_KNOBS, **knobs})
    notes, f2 = {0: 48, 30: 55}, {"TYPE": 0, "FREQ": 80, "RESO": 40}
    a, steps = B.play(lambda b: v, notes, 50, fork=fk, f2=f2)
    r = B.prototype(lambda b: v, notes, 50, exact=False, fork=fk, f2=f2)
    assert apart(a, r, notes) < -35 and max(map(abs, a)) < 2.0 and steps < P.FLOOR


def test_no_fork_is_the_program_as_before_bit_for_bit():
    """a fork off (M 0) writes nothing the DSP reads but zeros: the output is the same as with no fork at all"""
    v = panel(**FORK_KNOBS)
    a, _ = B.play(lambda b: v, FIRST, 12)
    b, _ = B.play(lambda b: v, FIRST, 12, fork={"M": 0, "DA": 120, "A": "PIT"})
    assert a == b


def test_the_fork_follows_the_note():
    """the fork's rate is the oscillator's frequency x |SPD - 64| x 2^(M-1) / 32768 (x1k at SPD 96: 1:1 with the note): a
    square there flips twice an oscillator cycle, an octave up twice as often"""
    from dnfw.va4.proto import fork as F
    flips = []
    for hz in (110.0, 220.0):
        f = F.Fork({**B.FORK0, "M": 11, "SPD": 96, "WAV": 2, "DA": 127, "A": "LEV1"})
        assert f.ratio() == 1.0
        w = np.concatenate([f.run(hz / 96000.0, 0.0, 64) for _ in range(150)])
        flips.append(int(np.sum(np.abs(np.diff(np.sign(w))) > 0)))
    assert flips[0] == pytest.approx(2 * 110 * 9600 / 96000, abs=2) and flips[1] == pytest.approx(2 * flips[0], abs=2)


def test_fork_packing_is_its_own_inverse_and_fills_seven_bytes():
    r = random.Random(3)
    for _ in range(200):
        f = {n: r.randrange(1 << sum(w for _, _, w in parts)) for n, parts in X4.FORK_FIELDS.items()}
        bs = X4.fork_pack(f)
        assert len(bs) == 7 and all(0 <= b < 256 for b in bs) and X4.fork_unpack(bs) == f

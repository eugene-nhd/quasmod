"""v0.649 DSP speed-ups (docs/dsp-speedups-v0649.md): the same words out, fewer instructions.

Synthetic memories, as test_bug06_oneshot_dsp.py; the SHARC runner holds the assembled code to
these models, and the old-against-new comparison of whole voices is in the speed-up notes.
"""
import random

import pytest

from dnfw.perc.dsl import Mem, Prog, bits
from dnfw.sampler import program as P


def layout():
    return P.Layout(0x1000, 0x2000, 0x100000, 0x3000, 0x4000, 0x6000)


@pytest.mark.parametrize("seed", range(4), ids=lambda s: f"v0649-decimator-l1-{s}")
def test_decimator_from_its_l1_copy_is_the_ddr_one(seed):
    """render copies c0..c3 to C['dc0'..'dc3'] once a block; the decimator reading that copy
    gives the outputs and state the DDR table gives, word for word"""
    L = layout()
    rng = random.Random(seed)
    coef = [bits(rng.uniform(-0.5, 0.5)) for _ in range(4)]
    words = {L.dec + 4 * k: bits(rng.uniform(-0.2, 0.2)) for k in range(12)}
    words.update({L.T["decim"] + 4 * k: c for k, c in enumerate(coef)})
    ddr_mem, l1_mem = Mem(dict(words).get), Mem(dict(words).get)
    for k in range(4):                                   # what render() does each block
        l1_mem.put(L.C[f"dc{k}"], coef[k])
    for block in range(64):
        for key in ("x", "y"):
            value = bits(rng.uniform(-0.9, 0.9))
            ddr_mem.put(L.C[key], value)
            l1_mem.put(L.C[key], value)
        out = []
        for mem, src in ((ddr_mem, None), (l1_mem, L.C["dc0"])):
            p = Prog("run", mem=mem)
            p.i[5] = L.dec
            P._decimate(p, L, "x", "y", 0, coef=src)
            out.append((p.r[0], tuple(mem.get(L.dec + 4 * k) for k in range(12)), p.steps))
        assert out[0] == out[1], f"seed={seed} block={block}"


def test_dsl_increment_decrement_and_conditional_increment():
    p = Prog("run")
    p.r[3] = 7
    p.inc(3)
    assert p.r[3] == 8
    p.dec(3)
    p.dec(3)
    assert p.r[3] == 6
    p.r[1], p.r[2], p.r[8] = 5, 9, 0
    p.if_inc(1, "LT", 2, 8)                              # 5 < 9: counted
    p.if_inc(2, "LT", 1, 8)                              # 9 < 5: not
    assert p.r[8] == 1
    p.r[12] = 0x1234
    p.if_inc(1, "LT", 2, 8)
    assert p.r[12] == 0x1234, "R12 is left as it was"
    e = Prog("emit")
    e.inc(4)
    e.dec(5)
    e.if_inc(6, "LT", 7, 8)
    text = "\n".join(e.lines)
    for want in ("R4 = R4 + 1;", "R5 = R5 - 1;", "COMP(R6, R7);", "IF LT R8 = R8 + 1;"):
        assert want in text


def test_loop_step_down_off_for_the_effects():
    """FAST off (mfx2, mfx: D-TIM's code among them) keeps v0.648's two-instruction step"""
    for fast, want in ((True, ["R0 = R0 - 1;"]), (False, ["R12 = ", "R0 = R0 - R12;"])):
        p = Prog("emit", fast=fast)
        p.loop(0x2000, 4, lambda: p.iconst(1, 0))
        text = "\n".join(p.lines)
        for w in want:
            assert w in text, (fast, w, text)


# -- v0.649 (DSP-architectural-ideas item 1): sample voices rest once silent after their AMP --------

def _slp():
    from dnfw.sampler import live as SL
    return SL.layout()


@pytest.mark.parametrize("level, stereo, on, walive, want", [
    (0.5, False, 1, 0, 0), (-0.5, False, 1, 0, 0), (2.0 ** -9, False, 1, 0, 0),   # sounding: the count may grow
    (2.0 ** -11, False, 1, 0, 1), (0.0, False, 1, 0, 1),                          # its own block quiet: held at 0
    (0.5, "rloud", 1, 0, 1),                                                      # a stereo slot whose R rang after the chain: held
    (0.5, True, 1, 0, 0),                                                         # stereo lane speed-ups: its R quiet: as a mono voice
    (2.0 ** -11, True, 1, 0, 1),                                                  # ... and its own block quiet: held
    (0.0, False, 0, 1, 1),                                                        # WERP between segments: still a voice
    (0.0, False, 0, 0, 7), (0.5, True, 0, 0, 7),                                  # ended: nothing written (PERC cleared it)
], ids=["loud", "loud-neg", "just-above", "under", "silent", "stereo-r-rang", "stereo-r-quiet", "stereo-under",
        "werp-gap", "ended", "ended-stereo"])
def test_quiet_gate(level, stereo, on, walive, want):
    from dnfw.perc import program as PP
    from dnfw.sampler import stereo as ST
    L = _slp()
    p = Prog("run")
    t, buf = 5, 0x284000
    state = L.state + 128 * t
    p.mem.put(state + 4 * P.V["on"], on)
    p.mem.put(state + 4 * P.V["walive"], walive)
    p.i[2] = state
    p.mem.put(L.C["t"], t)
    p.mem.put(PP.BUFFERS + 4 * t, buf)
    p.mem.put(buf + 4 * 8, bits(level))                            # every fourth sample is looked at
    p.mem.put(ST.STSL, 2 if stereo else 0xFFFFFFFF)
    p.mem.put(P.RLOUD + 4 * 2, 1 if stereo == "rloud" else 0)
    p.mem.put(PP.MNM_SCRATCH + PP.GATE_OFF + 4 * t, 7)
    P.quiet_gate(p, L)
    assert p.mem.get(PP.MNM_SCRATCH + PP.GATE_OFF + 4 * t) == want


@pytest.mark.parametrize("rest", [0, 63, 64, 65])
def test_quiet_retire(rest):
    from dnfw.perc import program as PP
    L = _slp()
    p = Prog("run")
    t = 9
    state = L.state + 128 * t
    p.mem.put(state + 4 * P.V["on"], 1)
    p.mem.put(state + 4 * P.V["walive"], 1)
    p.mem.put(PP.MNM_SCRATCH + PP.RESTS_OFF + 4 * t, rest)
    p.r[9] = t
    p.i[2] = state
    P.quiet_retire(p, L)
    ended = rest >= PP.MNM_QUIET_BLOCKS
    assert p.mem.get(state + 4 * P.V["on"]) == (0 if ended else 1)
    assert p.mem.get(state + 4 * P.V["walive"]) == (0 if ended else 1)


@pytest.mark.parametrize("gate", [0, 1])
def test_quiet_count_held_by_the_gate(gate):
    """PERC's entry: a quiet post-chain block counts only with the slot's gate at 0; a slot whose gate is never
    written (0) counts as before. quasmod 1.0: the Monomachine's machines are gone (type 6 is no engine's now), so
    the second slot is another sample machine's"""
    from dnfw.perc import live, machines, program
    from dnfw.sampler import machines as SM
    p = Prog("run")
    layout = live.layout()
    scratch = layout.md.mnm.scratch
    kinds = [SM.TYPES[0], SM.TYPES[1]]                            # two sample machines; slot 1's gate never written
    for slot, kind in enumerate(kinds):
        word = machines.FRAME + 148 + 2 * slot
        p.mem.put(word & ~3, p.mem.get(word & ~3) | (kind << (16 if word & 2 else 0)))
        p.mem.put(program.BUFFERS + slot * 4, 0x284000 + slot * 128)   # its last block: silent
        p.mem.put(scratch + program.RESTS_OFF + 4 * slot, 10)
    p.mem.put(scratch + program.GATE_OFF + 0, gate)
    program.mnm_ages(p, layout)
    assert p.mem.get(scratch + program.RESTS_OFF + 0) == (0 if gate else 11)
    assert p.mem.get(scratch + program.RESTS_OFF + 4) == 11
    assert p.mem.get(scratch + program.GATE_OFF + 0) == 0                # read once: cleared



def test_a_new_note_clears_a_rested_voices_count():
    """a sample voice that rested (count past MNM_QUIET_BLOCKS) and gets a new note: PERC's entry
    clears its count that block, so quiet_retire never ends the new note"""
    from dnfw.perc import live, machines, program
    from dnfw.sampler import machines as SM
    p = Prog("run")
    layout = live.layout()
    scratch = layout.md.mnm.scratch
    word = machines.FRAME + 148
    p.mem.put(word & ~3, p.mem.get(word & ~3) | (SM.TYPES[0] << (16 if word & 2 else 0)))
    p.mem.put(program.BUFFERS, 0x284000)
    p.mem.put(scratch + program.RESTS_OFF, 200)
    p.mem.put(program.TRIG_WORD, 1 << 16)                          # slot 0's note this block
    program.mnm_ages(p, layout)
    assert p.mem.get(scratch + program.RESTS_OFF) == 0
    L = _slp()
    q = Prog("run", mem=p.mem)
    state = L.state
    q.mem.put(state + 4 * P.V["on"], 1)
    q.r[9] = 0
    q.i[2] = state
    P.quiet_retire(q, L)
    assert q.mem.get(state + 4 * P.V["on"]) == 1

def _run_with_amp(samples, play, gain, blocks):
    """PERC's entry (mnm_ages) + the sample voice (stereo_voice) + a stand-in chain: the voice's
    block times GAIN(block), which is what PERC's entry hears the next block. Returns the block the
    voice ended (None: it played on) and its outputs (after the stand-in AMP)."""
    from dnfw.perc import live as PL, program as PP
    from dnfw.sampler import live as SL, machines as SM
    t, one = 3, SM.TYPE_OF["ONESHOT"]
    h = SL.Harness(t, samples=samples, rates=[1.0] * len(samples), fmts=[0] * len(samples))
    h.stereo = True
    h.defaults()
    h.set(SM.PLAY_REC, play)
    perc_l = PL.layout()
    assert perc_l.md.mnm.scratch == PP.MNM_SCRATCH
    on_word = h.L.state + P.STATE_STRIDE * t + 4 * P.V["on"]
    ended, heard, prev = None, [], None
    for b in range(blocks):
        if prev is not None:
            for k in range(32):
                h.mem.put(SL.BUF + 4 * k, bits(prev[k] * gain(b - 1)))
        h.mem.put(PP.TRIG_WORD, (1 << (16 + t)) if b == 0 else 0)
        h.mem.put(PP.BUFFERS + 4 * t, SL.BUF)
        PP.mnm_ages(Prog("run", mem=h.mem), perc_l)
        was_on = h.mem.get(on_word)
        prev = h.block(one, 60.0, b == 0)
        if b and was_on and not h.mem.get(on_word) and ended is None:
            ended = b
        heard.append(max(abs(x * gain(b)) for x in prev))
    return ended, heard


def test_sample_voice_ends_after_its_amp_closes_not_in_its_own_silence():
    import math
    tone = [0.5 * math.sin(2 * math.pi * 220 * k / 48000) for k in range(48000 * 2)]
    lead = [0.0] * 4800 + tone[:24000]                 # 100 ms of leading silence (150 blocks)
    # released at block 10: 64 quiet blocks after it, then it ends (and nothing is heard after)
    ended, heard = _run_with_amp([tone], 80, lambda b: 1.0 if b < 10 else 0.0, 90)
    assert ended == 10 + 64, ended
    assert max(heard[ended:]) == 0.0
    # held open: it loops on
    assert _run_with_amp([tone], 80, lambda b: 1.0, 90)[0] is None
    # its own silence is never taken for a closed AMP: the sound still comes at block 150
    ended, heard = _run_with_amp([lead], 127, lambda b: 1.0, 160)
    assert ended is None and max(heard[150:]) > 0.01


@pytest.mark.parametrize("peak, tail, want", [(0.5, 1, 1), (-2.0 ** -15, 1, 1), (2.0 ** -17, 1, 0), (0.0, 1, 0),
                                              (0.5, 0, 0)])
def test_rloud_reads_r_after_the_chain(peak, tail, want):
    """stereo lane speed-ups: a stereo slot's R block, as the chain left it, at or over PERC's quiet level (every
    second sample) sets RLOUD; a slot the sum hook saw nothing on (TAIL 0) is not scanned"""
    from dnfw.perc import program as PP
    from dnfw.sampler import stereo as ST
    p = Prog("run")
    sl = 3
    p.mem.put(ST.RBLK + 4 * 32 * sl + 4 * 6, bits(peak))
    p.mem.put(ST.TAIL + 4 * sl, tail)
    for k in range(ST.SLOTS):
        p.mem.put(P.RLOUD + 4 * k, 7)
    P.rloud(p)
    assert [p.mem.get(P.RLOUD + 4 * k) for k in range(ST.SLOTS)] == [want if k == sl else 0 for k in range(ST.SLOTS)]
    assert PP.MNM_QUIET_LEVEL == 2.0 ** -16

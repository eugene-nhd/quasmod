"""FR-05 port guardrails; on local and M4 benches."""
import random

import pytest

from dnfw.md import efm, trx2
from dnfw.perc.dsl import Prog, s32


@pytest.mark.parametrize("seed", range(4), ids=lambda n: f"FR-05-xround-{n}")
def test_xround_rounding_bound_and_cost(monkeypatch, seed):
    rng = random.Random(seed)
    for _ in range(96):
        a, b = rng.randrange(1 << 24), rng.randrange(-(1 << 23), 1 << 23)
        got = []
        for exact in (True, False):
            p = Prog("run")
            p.setF(4, a >> 12)
            p.setF(5, a & 4095)
            p.setR(6, b)
            with monkeypatch.context() as m:
                m.setattr(efm, "EXACT", exact)
                efm.xround(p, 0, 4, 5, 6)
            got.append((s32(p.r[0]), p.steps))
        assert abs(got[0][0] - got[1][0]) <= 1, f"FR-05 xround a={a} b={b}: {got}"
        assert got[1][1] < got[0][1], "FR-05 xround expected instruction saving"


@pytest.mark.parametrize("shift", (22, 23, 21), ids=lambda n: f"FR-05-wmul-shift-{n}")
def test_wmul_rounding_bound_and_cost(monkeypatch, shift):
    rng = random.Random(7200 + shift)
    for _ in range(128):
        a, b = rng.randrange(-(1 << 23), 1 << 23), rng.randrange(-(1 << 23), 1 << 23)
        got = []
        for exact in (True, False):
            p = Prog("run")
            p.setR(5, a)
            p.setR(6, b)
            with monkeypatch.context() as m:
                m.setattr(trx2, "WMUL_EXACT", exact)
                trx2._wmul_body(p, shift)
            got.append((s32(p.r[4]), p.steps))
        # At k=21/22 the intermediate has 25/26 bits, so float32's ULP grows.
        tolerance = 1 << (23 - shift)
        assert abs(got[0][0] - got[1][0]) <= tolerance, f"FR-05 wmul a={a} b={b}: {got}"
        assert got[1][1] < got[0][1], "FR-05 wmul expected instruction saving"


def test_pi_scratch_does_not_reach_sample_bank_or_other_live_scratch():
    from dnfw.md import core
    from dnfw.perc import live
    from dnfw.waverider import dsp
    lo, hi = dsp.PI_SCRATCH_DM, dsp.PI_SCRATCH_DM + dsp.PI_SCRATCH_BYTES
    assert live.layout().md.pi == lo, "FR-05 live machines must use new scratch"
    assert dsp.PI_SCRATCH_BYTES == 4 * core.PI_SCRATCH_WORDS
    assert lo >= dsp.MNM_RENDER_DM + dsp.MNM_RENDER_BYTES
    assert hi <= dsp.REGION[1] <= dsp.DM_CACHE_32K
    assert hi < dsp.SMP_POOL_DDR, "FR-05 sample bank A must remain outside scratch"


def test_standalone_and_live_pitch_tables_do_not_share_incompatible_entries():
    from dnfw.md import bench, core
    from dnfw.perc import live

    standalone, on_unit = bench.layout(), live.layout().md
    assert standalone.tables == on_unit.tables
    assert standalone.T[core.SHIPPED] != on_unit.T[core.SHIPPED]
    expected = core.rom.host_table("P")
    for layout in (on_unit, standalone):
        words = bench.table_mem(layout)
        assert [words.get(layout.T[core.SHIPPED] + 4 * k) for k in range(len(expected))] == list(expected)


def test_vo6_optimized_quantization_retains_v0646_float_words():
    from dnfw.mnm import vo6
    from dnfw.perc.dsl import bits

    rng = random.Random(647)
    fixed = [0.0, -0.0, 2**-23, -2**-23, 0.5*2**-23, -0.5*2**-23, -2**-128, 1.0, -1.0]
    values = fixed + [rng.uniform(-4, 4) for _ in range(512)]
    saved = 0
    for v in values:
        outputs = []
        costs = []
        for optimized in (False, True):
            p = Prog("run")
            vo6._qconsts(p)
            p.setF(2, v)
            before = p.steps
            if optimized:
                vo6._floor(p, 2, 0, 15)
            else:
                # Frozen v0.646. The tiny-value correction is retained on both paths.
                p.fop(0, 2, "*", 8)
                p.trunc(0, 0)
                p.float_(0, 0, 9)
                p.fop(15, 2, "-", 0)
                p.fop(15, 15, "*", 11)
                p.fop(15, 15, "MIN", 14)
                p.fop(15, 15, "MAX", 13)
                p.fop(2, 0, "+", 15)
            outputs.append(p.r[2])
            costs.append(p.steps-before)
        assert outputs[0] == outputs[1], ("FR-05", bits(v), outputs)
        saved += costs[0] - costs[1]
    assert saved > 0


@pytest.mark.parametrize("seed", range(4), ids=lambda n: f"FR-05-voice-order-{n}")
def test_voice_order_and_costs_after_one_complete_slot_scan(seed):
    from dnfw.perc import live, machines, program
    from dnfw.perc.dsl import bits

    p = Prog("run")
    layout = live.layout()
    scratch = layout.md.mnm.scratch
    rng = random.Random(647 + seed)
    # All custom machine types, unknown IDs on both sides of the range, and
    # all four signed/unsigned halfword corners. Odd and even frame lanes differ.
    kinds = list(range(5, 21)) if seed == 0 else [
        0, 4, 5, 6, 7, 0x7FFF, 13, 14, 15, 16, 17, 18, 19, 20, 0x8000, 0xFFFF]
    rng.shuffle(kinds)
    trigger_mask = (0, 0xFFFF, 0x8001, 0x5555)[seed]
    p.mem.put(program.TRIG_WORD, trigger_mask << 16)
    # ep/va: of the Monomachine's only SID (6) is left; 8..13 the sample machines; 18 the VA, whose own guard
    # expects its cost. (t18: 5..16 and 18..20.)
    ours, lookup = (5, 6, 8, 9, 10, 11, 12, 13, 18), {6: 60000}
    expected = {}
    keys = []
    for slot, kind in enumerate(kinds):
        word = machines.FRAME + 148 + 2 * slot
        p.mem.put(word & ~3, p.mem.get(word & ~3) | (kind << (16 if word & 2 else 0)))
        buf = 0x284000 + slot * 128
        p.mem.put(program.BUFFERS + slot * 4, buf)
        level = (0.0, -program.MNM_QUIET_LEVEL, 0.75, program.MNM_QUIET_LEVEL / 2)[slot % 4]
        p.mem.put(buf + 4 * (slot % 32), bits(level))
        age = rng.choice([0, 3, 52, program.MNM_AGE_TOP - 1, program.MNM_AGE_TOP])
        rest = rng.choice([0, 61, 63, 64, 65])
        strikes = rng.randrange(4)
        address = scratch + 4 * slot
        key = (age << 4) | slot
        for offset, value in ((program.MNM_KEYS_OFF, key), (program.RESTS_OFF, rest),
                              (program.STRIKES_OFF, strikes)):
            p.mem.put(address + offset, value)

        cost = lookup.get(kind, 0)
        if kind in ours:
            if trigger_mask & (1 << slot):
                age, strikes, rest = 0, 0, 0
            else:
                age = min(age + 1, program.MNM_AGE_TOP)
                rest = rest + 1 if abs(level) < program.MNM_QUIET_LEVEL else 0
            key = (age << 4) | slot
            if rest >= program.MNM_QUIET_BLOCKS:
                cost = 0
        else:
            key = program.MNM_NONE | slot
        keys.append(key)
        for offset, value in ((program.MNM_KEYS_OFF, key), (program.MNM_COSTS_OFF, cost),
                              (program.RESTS_OFF, rest), (program.STRIKES_OFF, strikes)):
            expected[address + offset] = value

    program.mnm_ages(p, layout)
    assert {addr: p.mem.get(addr) for addr in expected} == expected
    assert [p.mem.get(scratch + program.ORDER_OFF + 4 * n) for n in range(16)] == sorted(
        range(16), key=keys.__getitem__)


@pytest.mark.parametrize(("case_name", "reference_pcm_sha256", "v0646_operations"), [
    ("default", "9f1dcbc35c350d6027f98be0f5c8b43b42ca52b7604459c0c42be3aa88913d47", 1090149),
    ("second_hit", "f714f1a5bd05d93cad6451bd2449c793e80a1918b286f414e84fd7f848a0889a", 1098391),
], ids=["FR-05-PI-ML-default", "FR-05-PI-ML-second-hit"])
def test_pi_ml_matches_prior_pcm_with_less_work(case_name, reference_pcm_sha256, v0646_operations):
    import hashlib
    import struct
    from dnfw.md import bench, machines

    case = next(row for row in bench.golden("PI-ML")["cases"] if row["name"] == case_name)
    events = {block: (knobs, trigger) for block, knobs, trigger in case["events"]}
    instrument = bench.Bench(machines.BY_NAME["PI-ML"])
    samples, operations = [], 0
    for block in range(case["nblocks"]):
        samples.extend(instrument.block(*events.get(block, ())))
        operations += instrument.steps

    pcm = struct.pack(f"<{len(samples)}f", *samples)
    assert hashlib.sha256(pcm).hexdigest() == reference_pcm_sha256
    assert v0646_operations - operations >= 27000
    comparison = bench.compare(samples, bench.unpack(case["out"]))
    if case_name == "default":  # The original default fixture is deliberately silent.
        assert comparison["signal_rms"] == comparison["rms_err"] == 0
    else:
        assert comparison["signal_rms"] > 0.2
        assert comparison["snr_db"] > 90


def test_pi_ml_preserves_the_live_voice_and_output_pointers(monkeypatch):
    from dnfw.md import core, pi_ml
    from dnfw.perc import live, machines

    h = live.Harness(t=5)
    h.set_controls(machines.NAMES.index("PI-ML"), live.defaults("PI-ML"))
    render = pi_ml.PIML.render
    observed = []

    def checked_render(p, layout):
        caller = p.i[3], p.i[4]
        assert caller == (layout.state + 4 * core.MD_WORDS * h.t, live.BUF)
        render(p, layout)
        assert (p.i[3], p.i[4]) == caller, "FR-05 mallet changed its caller's voice/output pointer"
        observed.append(caller)

    monkeypatch.setattr(pi_ml.PIML, "render", staticmethod(checked_render))
    pcm = [sample for n in range(3) for sample in h.block(60.0, n == 0)]
    assert len(observed) >= 2
    assert max(map(abs, pcm)) > 0.1

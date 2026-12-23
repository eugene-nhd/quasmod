"""Run linked FR-02 hooks and the displaced stock instructions with identical CPU inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys


def run_checks(digikit, stock: bytes, candidate: bytes) -> dict:
    from dnfw.sampler import stereo as st
    import sharc_dn2_fixups as fx
    import sharc_waverider_voice as voice

    memories = [digikit.ldr.LoadedMemory.from_stream(raw) for raw in (stock, candidate)]
    gprs = tuple(f"R{i}" for i in range(16))
    secondary = tuple(f"S{i}" for i in range(16))
    status = ("ASTATX", "ASTATY", "MODE1", "MMASK")
    observed = gprs + secondary + ("I0", "I1", "I2", "I3", "I4", "L0", "L1", "L3", "L4",
                                  "I13", "M13", "I15",          # 1.0-t965: the quick entry's
                                  "STKYX", "STKYY") + status
    flags = {"ASTATX": 0x00010029, "ASTATY": 0x00020112, "MMASK": 0x00e0b003,
             "STKYX": 0x01000015, "STKYY": 0x0000002a, "MODE1": 0x01011800}
    buffer = 0x283000
    rows = []

    def make(memory, pc, initial, words, stacked=False):
        registers = {name: 0x49010000 + i for i, name in enumerate(gprs)}
        registers.update({name: 0x38010000 + i for i, name in enumerate(secondary)})
        registers.update(I0=0x28a120, I1=0x28a140, I2=0x28a160, I3=0x28a180, I4=0x28a1a0,
                         I6=0x2dfc00, I7=0x2dfe00, L0=0, L1=0, L3=0, L4=0, L7=0,
                         M5=0, M6=1, M7=0xffffffff, M14=1, I13=0x2412a0, M13=0, I15=0x254b14)
        registers.update(flags)
        registers.update(initial)
        if stacked:
            registers["STKYX"] &= ~(1 << 24)  # SSEM: the hardware stack is nonempty.
        runner = fx.sr.Runner(memory, pc, regs=registers, assume_nw32=True, explicit_memory_model=True)
        runner.abi_irq_drops = 0
        if stacked:
            for previous in ((0x20001, 0x30004, 0x1011800), (0x10008, 0x20020, 0x1211800)):
                runner.state.status_stack.append(tuple(fx.Const(value) for value in previous))
        for address, value in words.items():
            voice.poke(runner.state, address, value)
        # 1.0-t965: what a claim leaves beside a slot's columns, derived from the slots set up here: STMASK has
        # the bit of each slot's voice, SBLK[slot] its voice's block (VOICE_BLOCK[VOICE[slot]])
        mask = 0
        for slot in range(st.SLOTS):
            v = voice.word(runner.state, st.VOICE + 4 * slot) or 0
            if v < 16 and any(voice.word(runner.state, st.laddr(slot, t)) for t in range(len(st.TABLES))):
                mask |= 1 << v
            if v < 16:
                voice.poke(runner.state, st.SBLK + 4 * slot, voice.word(runner.state, st.VOICE_BLOCK + 4 * v) or 0)
        if st.STMASK not in words:
            voice.poke(runner.state, st.STMASK, mask)
        for v in range(16):                  # 1.0-t965: the quick entry's table, as the claims leave it
            voice.poke(runner.state, st.VW + 4 * v, st.VW_D if mask >> v & 1 else 0)
        return runner

    def read(runner, names):
        values = {}
        for key in names:
            value = runner.state.uregs[fx.UREG_CODES[key]]
            if isinstance(value, fx.Const):
                values[key] = [0xffffffff, value.value]
            elif hasattr(value, "mask") and hasattr(value, "bits"):
                values[key] = [value.mask, value.bits & value.mask]
            else:
                raise AssertionError(f"FR-02: unreadable {key}: {value!r}")
        values["status_stack_depth"] = [0xffffffff, len(runner.state.status_stack)]
        values["IRPTEN_drops"] = [0xffffffff, runner.abi_irq_drops]
        for slot, saved in enumerate(runner.state.status_stack):
            for register, value in zip(("ASTATX", "ASTATY", "MODE1"), saved):
                values[f"stack_{slot}_{register}"] = [0xffffffff, value.value]
        return values

    def run_to(runner, destination):
        # Compare the unmodified pinned SHARC core on both images. G1, the
        # audio engine's compatibility layer, is independently checked below.
        for steps in range(1, 20001):
            enabled = voice.word_reg(runner, "MODE1") & 0x1000
            runner.step()
            if enabled and not (voice.word_reg(runner, "MODE1") & 0x1000):
                runner.abi_irq_drops += 1
            if runner.state.pc_sw == destination:
                return steps
        raise RuntimeError(f"FR-02: failed to reach {destination:#x} from guest PC {runner.state.pc_sw:#x}")

    def record(name, site, destination, ticks, control, result):
        # The stock interpreter may only know some bits (e.g. flags after
        # floating arithmetic). Require every stock-known bit on the candidate.
        differences = {}
        for key, (mask, expected) in control.items():
            actual_mask, actual = result.get(key, [0, 0])
            if actual_mask & mask != mask or (expected ^ actual) & mask:
                differences[key] = [control[key], result.get(key)]
        rows.append(dict(case=name, site=hex(site), observed_at=hex(destination),
                         retired=ticks, mismatch=differences))

    def compare(name, site, destination, inputs, words, nested_call=False, stacked=False):
        ticks, results = [], []
        for memory in memories:
            runner = make(memory, site, inputs, words, stacked)
            try:
                ticks.append(run_to(runner, destination))
            except RuntimeError as e:
                raise RuntimeError(f"{name} ({'stock' if memory is memories[0] else 'candidate'}): {e}") from None
            values = read(runner, observed)
            if nested_call:
                # CJUMP sets R2 to this call's parent frame. The stereo call
                # has one extra real frame. Check its saved link on both images.
                frame = voice.word_reg(runner, "I6")
                if voice.word(runner.state, frame) != voice.word_reg(runner, "R2"):
                    raise AssertionError(f"FR-02: invalid parent frame at {destination:#x}")
                del values["R2"]
            results.append(values)
        record(name, site, destination, ticks, *results)

    def fixture(base, any_stereo):
        words = {st.ANY: any_stereo, st.VOICE: 0, st.DUP: 0, st.MONO: 0}
        for i in range(200):
            words[base + 4*i] = 0
        for i in range(32):
            words[buffer + 4*i] = 0
            words[st.RBLK + 4*i] = 0
        return words

    # A real stock CJUMP and its original delay slots run before the wrapper.
    # Stereo lanes: every traced call site (st.CALLS), each with its table's slot entry.
    for site, stage in st.SITES:
        _, target, base, stride = st.STAGES[stage]
        cases = (("inactive", 0, base, 0), ("null", 1, 0, base),
                 ("other", 1, base+stride, base), ("matched-left", 1, base, base))
        for name, any_stereo, state, match in cases:
            words = fixture(base, any_stereo)
            for slot in range(st.SLOTS):
                words[st.laddr(slot, st.TABLE_OF[stage])] = match if slot == 0 else 0
            inputs = {"R4": state, "R12": buffer}
            if stage in st.QUICK:            # 1.0-t965: the body's voice pointer at this site, for voice 0
                reg, vbase = st.QUICK[stage]
                inputs[reg] = vbase
            compare(f"stage{stage}@{site:x}/{name}", site, target, inputs,
                    words, nested_call=name == "matched-left")

    # 1.0-t965: the lane hooks at the ends of the stage loops (no slot in use: every register as stock's)
    for lname, lsite, *_r in st.LANE_HOOKS:
        for active in (0, 1):
            words = {st.ANY: active}
            words.update({st.laddr(i, st.TABLE_OF[0]): 0 for i in range(st.SLOTS)})
            # a hook that does stock's compare again (LANE_REDO) starts at that compare, as the program always runs it
            # just before the site (the flags at the site are its): stock's own 16-bit instruction at site - 1
            start = lsite - 1 if lname in st.LANE_REDO else lsite
            compare(f"{lname}/active-{active}", start, lsite + 3, {"MODE1": 0x01011800}, words)

    # 1.0-t965: the +4 dB hook inside stock's voice loop (I4 = VOICE_BLOCK + 4 (voice + 1), SIMD on: the displaced
    # instruction turns it off): no slot, a slot on another voice (the quick path), and its own voice's (the full one)
    k4 = next(h for h in st.SCALES if h[0] == st.K4DB_QUICK)
    for name, voice_, owner in (("none", 0, None), ("other", 1, 0), ("own", 0, 0)):
        words = fixture(st.STAGES[0][2], 0 if owner is None else 1)
        words.update({st.laddr(i, t): 0 for i in range(st.SLOTS) for t in range(len(st.TABLES))})
        words.update({st.VOICE_BLOCK + 4 * v: buffer for v in range(16)})
        if owner is not None:
            words[st.laddr(0, 0)] = st.STAGES[0][2]
        compare(f"k4db/{name}", k4[1], k4[1] + 3, {"I4": st.VOICE_BLOCK + 4 * (voice_ + 1), "MODE1": 0x01211800,
                                                   "R2": buffer}, words)

    for name, site in (("middle", st.MID_SITE), ("pan", st.PAN_SITE),
                       ("pre", st.SUM_PRE_SITE), ("post", st.SUM_POST_SITE)):
        for active in (0, 1):
            words = {st.ANY: active, st.PANRED: active}
            words.update({st.laddr(i, st.TABLE_OF[0]): 0 for i in range(st.SLOTS)})
            # Stock's displaced pan instruction disables SIMD at this site.
            mode = 0x01211800 if name == "pan" else 0x01013800 if name in ("pre", "post") else 0x01011800
            compare(f"{name}/active-{active}", site, site + 3, {"MODE1": mode}, words)

        # At PAN_SITE the stock ramp loop leaves both PEs enabled, while
        # __start supplies rounding, interrupt and circular-buffer modes.
        # Exercise occupied slot 0, actual mixer work and two saved frames.
        words = fixture(st.STAGES[0][2], 1)
        words.update({st.PANRED: 1, st.VOICE_BLOCK: buffer, st.PAN_GR0: 0x3f000000,
                      st.PAN_STEP_R: 0x3b000000, st.VOICE_TRACK: 0, st.VOICE_FADE: 0})
        for slot in range(st.SLOTS):
            words[st.laddr(slot, st.TABLE_OF[0])] = st.voice_laddr(0)[st.TABLE_OF[0]] if slot == 0 else 0
        for i in range(st.BLOCK):
            for address, value in ((buffer, 0x3f400000), (st.R1RAMP, 0x3f000000), (st.LAMP, 0x3e800000),
                                   (st.RBLK, 0xbe800000), (st.TRACK_BUF + 4*st.BLOCK, 0x3e000000)):
                words[address + 4*i] = value
        compare(f"{name}/occupied-nested", site, site + 3, {"MODE1": mode}, words, stacked=True)

    # The wrapper's documented calling convention preserves the incoming
    # core mode. Exercise it with both PEs and a mask that also includes
    # rounding and circular-buffer mode at the real first stage's CJUMP.
    site, target, base, _ = st.STAGES[0]
    for active in (0, 1):
        words = fixture(base, active)
        words.update({st.laddr(slot, st.TABLE_OF[0]): base if slot == 0 else 0 for slot in range(st.SLOTS)})
        compare(f"stage0/simd-nested-{'matched' if active else 'bypass'}", site, target,
                {"R4": base, "R12": buffer, "MODE1": 0x1211800, "MMASK": 0x01110000},
                words, nested_call=bool(active), stacked=True)

    # The first stock stage is executed for real on both channels. At the
    # first instruction *after its genuine return*, give the caller distinct
    # legal arithmetic-status results, independent of the chosen test sound.
    site, target, base, _ = st.STAGES[0]
    words = fixture(base, 1)
    words.update({st.laddr(i, st.TABLE_OF[0]): base if i == 0 else 0 for i in range(st.SLOTS)})
    reference, wrapped = [make(mem, site, {"R4": base, "R12": buffer}, words) for mem in memories]

    def return_address(runner):
        address = voice.word(runner.state, voice.word_reg(runner, "I6") - 4)
        if address is None:
            raise AssertionError("FR-02: missing stock frame return address")
        return address + 1

    def returned_flags(runner, x, y):
        for register, value in (("ASTATX", x), ("ASTATY", y)):
            runner.state.uregs[fx.UREG_CODES[register]] = fx.Const(value)

    for runner in (reference, wrapped):
        run_to(runner, target)
    left_entry = read(reference, status)
    caller = return_address(reference)
    for runner in (reference, wrapped):
        run_to(runner, return_address(runner))
        returned_flags(runner, 0x00030006, 0x00010012)
    left_return = read(reference, status)
    steps = run_to(wrapped, target)
    record("matched/right-stage-entry", site, target, [steps], left_entry, read(wrapped, status))
    run_to(wrapped, return_address(wrapped))
    returned_flags(wrapped, 0x00020018, 0x00030002)
    steps = run_to(wrapped, caller)
    record("matched/return-left-result", site, caller, [steps], left_return, read(wrapped, status))

    # Cross-check the normal M5 instruction path against the bare pinned
    # core and the documented result. Start each opcode with distinct PEs.
    # Stock reads I3 into complementary R2/S2 and selects R4 into shared I3.
    def one_move(name, memory, pc, mode, inputs, expected):
        if pc is None:
            rows.append(dict(case=name, site=None, retired=[], mismatch={"linked_mode_read": "absent"}))
            return
        mismatch = {}
        for engine in ("native", "m5"):
            cpu = make(memory, pc, dict(inputs, MODE1=mode), {})
            if engine == "native":
                cpu.step()
            else:
                outcome, detail, steps = fx.run(cpu, 1, fx.Fixups())
                if outcome != "max" or steps != 1:
                    raise RuntimeError(f"FR-02: single instruction stopped in {engine} at {pc:#x}: {detail}")
            for reg, want in dict(expected, MODE1=mode).items():
                got = read(cpu, (reg,))[reg]
                if got != [0xffffffff, want]:
                    mismatch[f"{engine}_{reg}"] = [[0xffffffff, want], got]
        rows.append(dict(case=name, site=hex(pc), retired=[1, 1], mismatch=mismatch))

    mode_read = next((pc for pc, _, form, _ in digikit.walk(memories[1], st.CODE_SW, st.CODE_SW + 64)
                      if form == "5b_move" and memories[1].read_sw(pc, 4) == bytes.fromhex("3f773f08")), None)
    for mode in (0x01011800, 0x01211800):
        tag = "simd" if mode & 0x200000 else "scalar"
        one_move(f"mode-read/{tag}", memories[1], mode_read, mode, {"I0": 0x28a120}, {"I0": mode})
        one_move(f"stock/data-copy-{tag}", memories[0], 0x1c09ca, mode,
                 {"R11": 0x41001001, "S11": 0x42002002, "R1": 0x43003003, "S1": 0x44004004},
                 {"R1": 0x41001001, "S1": 0x42002002 if tag == "simd" else 0x44004004})
        one_move(f"stock/shared-to-data-{tag}", memories[0], 0xb82523, mode,
                 {"I3": buffer, "R2": 0x43003003, "S2": 0x44004004},
                 {"R2": buffer, "S2": buffer if tag == "simd" else 0x44004004})
        one_move(f"stock/data-to-shared-{tag}", memories[0], 0xb82525, mode,
                 {"R4": buffer, "S4": 0x28a160, "I3": 0x28a120}, {"I3": buffer, "S4": 0x28a160})

    widths = stereo_width_mismatches(digikit)
    quick = quick_spacing_errors()
    return {"passed": all(not row["mismatch"] for row in rows) and not widths and not quick, "quick_spacing": quick,
            "stock": hashlib.sha256(stock).hexdigest(), "section7": hashlib.sha256(candidate).hexdigest(),
            "cases": rows, "width_mismatches": widths}


def quick_spacing_errors() -> list:
    """1.0-t965: the quick entry jumps VW[voice] short words past wr_st_qb<k>: the sampler writes VW_D for a voice
    with a slot, which must land on wr_st_qs<k> in the assembled code, for every QUICK stage."""
    import json as _json
    import sharc_resolve_jumps as RJ
    from dnfw.sampler import stereo as st
    root = Path(__file__).resolve().parents[1] / "csrc/waverider/sharc"
    offs = _json.loads((root / "stereo.json").read_text())["instruction_offsets"]
    lab = RJ.labels((root / "stereo.asm").read_text())
    bad = [k for k in st.QUICK if (offs[lab[f"wr_st_qs{k}"]] - offs[lab[f"wr_st_qb{k}"]]) // 2 != st.VW_D]
    q = st.K4DB_QUICK
    if (offs[lab[f"{q}_qs"]] - offs[lab[f"{q}_qb"]]) // 2 != st.VW_D:
        bad.append(q)
    return bad


def stereo_width_mismatches(digikit) -> list:
    """1.0-t965: every stereo.asm instruction's length as the runner decodes it (its successor-confidence width
    correction) against the assembler's. A 16-bit add the runner reads as 32 bits stepped it into the middle of the next
    instruction (the slot loop, sp13); the hardware decodes by the encoding, so the two must agree for any run here to
    mean anything."""
    import json as _json
    from dnfw.image import sharc_object
    from sharc_core.sequencer import decode_at
    spec = _json.loads((Path(__file__).resolve().parents[1] / "csrc/waverider/sharc/stereo.json").read_text())
    code = sharc_object.load_bytes(bytes.fromhex(spec["object_parcels_be"]))
    offs = spec["instruction_offsets"] + [len(code)]
    out = []
    for i in range(len(offs) - 1):
        n = decode_at(code, 0, offs[i] // 2).length_bytes
        if n != offs[i + 1] - offs[i]:
            out.append({"index": i, "offset": offs[i], "runner": n, "assembler": offs[i + 1] - offs[i]})
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--section7", type=Path, required=True)
    parser.add_argument("--stock", type=Path, required=True)
    parser.add_argument("--digikit-sharc", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    sys.path[:0] = [str(args.source/"scripts"), str(args.source/"src")]
    import sharc_waverider_render as render
    import sharc_dn2_fixups as fx
    kit = args.digikit_sharc or Path(os.environ["DN2_BENCH_PAYLOAD"])/"digikit-wt-sharcemu"
    digikit = render.Digikit(kit)
    fx.bind(str(kit/"tools"))
    report = run_checks(digikit, args.stock.read_bytes(), args.section7.read_bytes())
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    bad = sum(bool(row["mismatch"]) for row in report["cases"])
    print(f"FR-02 stereo ABI: {bad} mismatches in {len(report['cases'])} physical hook controls")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

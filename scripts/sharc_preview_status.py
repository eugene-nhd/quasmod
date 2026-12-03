"""Check the preview hook's machine state at entry to the displaced stock SPORT call."""

from __future__ import annotations

from dnfw.sampler import live, machines
from dnfw.waverider import dsp
import sharc_dn2_fixups as fx
import sharc_waverider_voice as voice


CALLEE_SW = 0x1C9D3F
STATUS = ("ASTATX", "ASTATY", "STKYX", "STKYY", "MMASK", "MODE1", "IMASK", "IRPTL")
DATA = tuple(f"{bank}{k}" for bank in ("R", "S") for k in range(16))
ADDRESS = ("I1", "I6", "I7", "M7")
PEYEN = 1 << 21
DISPATCH_MODE = 0x01011800  # decoded __start, docs/waverider-dsp-silence.md
STOCK_MASK = 0x00E0B003  # observed in stock startup after SW 0x1c0ecf
STRESS_MASK = 0x00011800  # overlaps the rounding, nesting and interrupt-enable bits


class WatchMode(fx.Fixups):
    """Remember the first instruction at which a caller's protected mode has changed."""

    def __init__(self, mask):
        super().__init__()
        self.mask = mask
        self.first_difference = None

    def pre(self, runner, insn):
        mode = runner.state.uregs[fx.UREG_CODES["MODE1"]]
        mask = runner.state.uregs[fx.UREG_CODES["MMASK"]]
        if self.first_difference is None and (
            not isinstance(mode, fx.Const) or (mode.value & ~PEYEN) != DISPATCH_MODE
            or mask != fx.Const(self.mask)
        ):
            self.first_difference = {"pc_sw": hex(runner.state.pc_sw),
                                     "mode1": str(mode), "mmask": str(mask)}
        return super().pre(runner, insn)


def check_preview_status(stock_memory, candidate_memory):
    """Run both real call sites. Stop before the first instruction can destroy evidence."""
    control = live.layout().C
    pair_addr = dsp.SMP_POOL_DDR + machines.REC_OFFSET + 0x4000
    from itertools import product

    scenarios = (("idle", 0, 16), ("mono", 3, 16), ("stereo", 3, 32))
    cases = {}
    for mask, mode in product((STOCK_MASK, STRESS_MASK), (0, PEYEN)):
        for label, left, width in scenarios:
            regs = {name: 0x48001000 + 0x101 * k for k, name in enumerate(DATA)}
            # STKYX bit 24 reflects an empty status stack. Both an empty stack
            # and a previously interrupted caller are valid incoming states.
            regs.update(I1=0x2DE040, I6=0x2DF000, I7=0x2DF800, L1=0, L7=0, M7=0xFFFFFFFF,
                        MODE1=DISPATCH_MODE | mode, ASTATX=0x00010029, ASTATY=0x00020112,
                        IMASK=0x00060000, IRPTL=0, MMASK=mask,
                        STKYX=0x15 if left else 0x01000015, STKYY=0x2A)
            results = []
            for memory in (stock_memory, candidate_memory):
                runner = fx.sr.Runner(memory, dsp.PVMIX_SITE_SW, regs=regs,
                                      assume_nw32=True, explicit_memory_model=True)
                # Leave an occupied status frame. Returning with the same depth alone
                # would miss overwriting an interrupted caller's saved flags.
                if left:
                    runner.state.status_stack.append(tuple(fx.Const(w) for w in (0x108, 0x214, 0)))
                for address, value in ((control["pva"], pair_addr), (control["pvn"], left),
                                       (control["pvw"], width), (control["pvln"], 0),
                                       (machines.REC_MON, 0)):
                    voice.poke(runner.state, address, value)
                for k in range(64):
                    voice.poke(runner.state, machines.MIX_BUF + 4 * k, 0x3E000000)
                for k in range(left):
                    voice.poke(runner.state, pair_addr + 4 * k, 0x7FFE8001 + k)
                watch = WatchMode(mask)
                outcome, at, retired = fx.run(runner, 30000, watch, stop_at=[CALLEE_SW])
                values = {key: runner.state.uregs.get(fx.UREG_CODES[key])
                          for key in DATA + ADDRESS + STATUS}
                values["status_stack"] = tuple(runner.state.status_stack)
                results.append((outcome == "stop" and at == CALLEE_SW, retired, values,
                                str(at) if outcome != "stop" else None, watch.first_difference))
            stock, actual = results
            diff = {key: {"stock": str(value), "candidate": str(actual[2][key])}
                    for key, value in stock[2].items() if value != actual[2][key]}
            reached = stock[0] and actual[0] and stock[1] == 3 and actual[1] > 100
            name = f"{'simd' if mode else 'scalar'}/{label}"
            if mask == STRESS_MASK:
                name = f"mask-stress/{name}"
            cases[name] = {"ok": reached and not diff and stock[4] is None and actual[4] is None,
                           "before_stock_callee": reached, "entry_mode1": hex(regs["MODE1"]),
                           "entry_mmask": hex(mask),
                           "retired_stock_and_candidate": [stock[1], actual[1]],
                           "halts": [stock[3], actual[3]], "differences": diff,
                           "transient_mode_changes": [stock[4], actual[4]]}
    return {"ok": all(row["ok"] for row in cases.values()), "cases": cases}

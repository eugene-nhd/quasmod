"""Protect the accepted delay feedback from the newly added HP output colour."""
import importlib.util
from pathlib import Path

import numpy as np
import pytest

from dnfw.mfx2 import mnmchain as M, program as P
from dnfw.perc import machines as PM
from dnfw.perc.dsl import bits
from test.test_mnmchain import _frame_mem, _lanes, _put16

ROOT = Path(__file__).resolve().parent

def reference(name):
    spec = importlib.util.spec_from_file_location("dnfw.mfx2." + name, ROOT / "data/t9" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

T6, T8 = reference("mnmchain_t6"), reference("mnmchain_t8")

@pytest.mark.parametrize("cutoff", [128, 207, 254])
@pytest.mark.parametrize("resonance", [0, 100])
@pytest.mark.parametrize("long_delay", [False, True])
def test_hp_changes_audible_wet_only_and_keeps_t6_delay_memory(monkeypatch, cutoff, resonance, long_delay):
    L, voice = P.dsp_layout(), 3
    state = L.state + P.STATE_STRIDE * voice
    room = L.bufs + P.BUF_STRIDE * voice
    memories = []
    for _ in range(3):
        memory = _frame_mem(L, voice, P.MCHN2, (0,127,0,0,0,127,64,64),
            {P.CHAIN_DTIM:127 if long_delay else 0, P.CHAIN_DSND:96,
             P.CHAIN_DFB:48, P.CHAIN_PING:127, 318:0}, ([0.0]*32,[0.0]*32), tempo=14400)
        for key, value in (("D", M.DMAX if long_delay else 375.0), ("R", .4 if long_delay else 1.0), ("W", 1000.0)):
            memory.put(state + 4*M.S[key], bits(value))
        memory.put(state, P.MCHN2)
        memory.put(state + 4*M.S["up"], 1)
        for channel in range(2):
            base = room + channel*4*(M.N+1)
            for i in range(M.N+1):
                k = i % M.N
                memory.put(base+4*i, bits(.008*np.sin(k*.031+channel*.7)+.003*np.sin(k*.17)))
        memories.append(memory)
    historical_changed = False
    output_changed = False
    protected = [k for k in M.S if not k.startswith("dq")]
    for block in range(24):
        row = ((127,63,111) if long_delay else (0,7,1))[block//8]
        for index, (module, memory) in enumerate(zip((T6, T8, M), memories)):
            _put16(memory, PM.FRAME+P.CHAIN_DTIM+146*voice, row << 8)
            _put16(memory, PM.FRAME+P.CHAIN_PING+146*voice, (127 if index==0 else cutoff) << 8)
            _put16(memory, PM.FRAME+318+146*voice, (0 if index==0 else resonance) << 8)
            for channel in range(2):
                for i in range(32):
                    x=block*32+i
                    memory.put(P.LANES+256*voice+128*channel+4*i, bits(.008*np.sin(x*.029+channel)))
            monkeypatch.setattr(P, "MC", module)
            P.run_frame(L, memory)
            assert memory.get(L.X["nblown"]) == 0
        base, previous, candidate = memories
        for key in protected:
            a=state+4*M.S[key]
            assert base.get(a)==candidate.get(a), (block,key)
        # Full ring, including both fractional-write guards, must remain T6.
        for a in range(room, room+8*(M.N+1), 4):
            assert base.get(a)==candidate.get(a), (block,hex(a))
        historical_changed |= any(base.get(state+4*M.S[k])!=previous.get(state+4*M.S[k]) for k in ("liL","liR"))
        output_changed |= _lanes(base,voice)!=_lanes(candidate,voice)
    assert historical_changed, "negative control failed: T8 must alter the feedback"
    assert output_changed, "HP output must remain audible"

"""Routing removes redundant DDR traffic while retaining all audio/state bits."""
import importlib.util
from pathlib import Path
import random

import pytest

from dnfw.mfx2 import program as P
from dnfw.perc import program as PP, machines as PM
from dnfw.perc.dsl import Mem, Prog, bits

ROOT = Path(__file__).resolve().parents[1]
reference_namespace = dict(P.__dict__)
exec(compile((ROOT / 'test/data/t8/route_out_reference.py').read_text(),
             'route_out_reference.py', 'exec'), reference_namespace)
REFERENCE = reference_namespace['_route_out']
route_all_namespace = dict(P.__dict__)
exec(compile((ROOT / 'test/data/t8/route_all_reference.py').read_text(),
             'route_all_reference.py', 'exec'), route_all_namespace)
REFERENCE_ALL = route_all_namespace['_route_all']


class CountMemory(Mem):
    def __init__(self, initial):
        super().__init__(initial.get)
        self.reads, self.writes = [], []
    def get(self, address):
        self.reads.append(address)
        return super().get(address)
    def put(self, address, value):
        self.writes.append(address)
        super().put(address, value)


@pytest.mark.parametrize('mode', ['first', 'fanin', 'missing', 'moved'])
def test_routing_bit_identity_and_redundant_ddr_elimination(mode):
    rng = random.Random(6488)
    L = P.dsp_layout()
    for trial in range(64):
        u, c, v = 3, 2, 6
        initial = {L.X['u']: u, L.X['c']: c,
                   L.A['NEW'] + 4*u: P.NONE if mode == 'missing' else v,
                   L.X['vt0'] + 4*v: u if mode == 'moved' else u+1,
                   L.X['injm']: (1 << u) if mode == 'fanin' else 0,
                   P.TRACKS + P.TRACK_STRIDE*v + P.TRACK_VOL:
                       bits(rng.choice([0.0, P.VOL_FLOOR, .7385, 1.0]))}
        words = [0, 0x80000000, 1, 0x80000001, bits(.2), bits(-.2), bits(1e-20), bits(-1e-20)]
        inj = L.bufs + P.BUF_STRIDE*u + P.INJ_OFF
        for i in range(64):
            initial[P.LANES + 256*c + 4*i] = rng.choice(words)
        for i in range(32):
            initial[inj+4*i] = rng.choice(words) if mode == 'fanin' else rng.getrandbits(32)
        outcomes = []
        for fn in (REFERENCE, P._route_out):
            memory = CountMemory(initial)
            program = Prog('run', mem=memory, fast=False)
            fn(program, L)
            outcomes.append((memory, program.steps))
        (old, old_steps), (new, new_steps) = outcomes
        assert old.w == new.w  # INJ, owner, mask, and all scratch/state writes
        if mode == 'first':
            assert sum(inj <= a < inj+128 for a in old.reads) == 32
            assert sum(inj <= a < inj+128 for a in old.writes) == 64
            assert sum(inj <= a < inj+128 for a in new.reads) == 0
            assert sum(inj <= a < inj+128 for a in new.writes) == 32
            # T8: 134 fewer; 0.648-t10: the 32-sample add loop's count steps by Rn = Rn - 1 (loop_r fast=True),
            # one instruction a sample, 32 more; every memory word read and written as above
            assert old_steps - new_steps == 134 + 32
        elif mode == 'fanin':
            assert old.reads == new.reads and old.writes == new.writes


@pytest.mark.parametrize("function", ["_route_out", "_route_all"])
def test_complete_frames_keep_audio_and_state_through_route_and_owner_changes(monkeypatch, function):
    spec = importlib.util.spec_from_file_location('route_tracks', ROOT / 'test/test_mfx2_tracks.py')
    T = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(T)
    L = T.L
    candidate = getattr(P, function)
    reference = REFERENCE if function == "_route_out" else REFERENCE_ALL
    rng = random.Random(64881)
    for scenario in range(8):
        initial = T._mem(list(range(16)), {3: P.CHORUS, 5: P.MFILT, 7: P.REVERB},
                         types={3: P.FX_TYPE, 5: P.FX_TYPE, 7: P.FX_TYPE}, tone=(0, 1))
        T._blocks(initial)
        for v in range(16):
            initial.put(L.X['vt0'] + 4*v, v+1)
            for k in range(32):
                initial.put(T.BLK + 0x80*v + 4*k, bits(rng.uniform(-.1, .1)))
        memories = [Mem(initial.w.get), Mem(initial.w.get)]
        for frame in range(5):
            # Fan-out, fan-in and a serial hop; remove/reconnect routes and
            # move a voice/carrier while its old tail and fade flags exist.
            routes = ({0: [3, 5], 1: [3], 3: [7]} if frame != 2 else {1: [5]})
            for memory in memories:
                T._routes(memory, routes)
                v = (scenario + 2) % 16
                T.T._put16(memory, P.ROUTE16 + 2*v, 3 if frame in (1, 2) else v)
                memory.put(PP.TRIG_WORD, (1 << (16+v)) if frame in (0, 3) else 0)
                for address in (P.FLAG_A, P.FLAG_S):
                    memory.put(address, 0x01010101 if frame % 2 else 0)
            for fn, memory in zip((reference, candidate), memories):
                monkeypatch.setattr(P, function, fn)
                T._cycle(memory, {0: T._tone(frame, a=.04), 1: T._tone(frame, 1, a=.03)})
            assert memories[0].w == memories[1].w, (scenario, frame)
    monkeypatch.setattr(P, function, candidate)


def test_route_mask_traversal_order_and_complete_state(monkeypatch):
    L = P.dsp_layout()
    rng = random.Random(64882)
    masks = [0, 0xffff, *[1 << bit for bit in range(16)],
             *[0xffff ^ (1 << bit) for bit in range(16)]]
    masks += [rng.getrandbits(32) for _ in range(256)]
    for mask in masks:
        calls = []
        def observe(p, layout):
            calls.append(p.mem.get(layout.X['u']))
            # Simulate every register the routing body may clobber. The mask
            # and cursor must survive the actual callee's R0..R13 contract.
            for reg in range(14):
                p.iconst(reg, 0x12340000 + reg)
        monkeypatch.setattr(P, '_route_out', observe)
        monkeypatch.setitem(route_all_namespace, '_route_out', observe)
        initial = {L.X['t']:3, L.X['c']:5, L.X['nrt']:123,
                   L.A['TGT']+4*3:mask, L.X['zmask']:0x104,
                   L.X['u']:7, L.X['j']:9}
        initial.update({P.LANES+256*5+4*i:rng.getrandbits(32) for i in range(64)})
        states, steps, visits = [], [], []
        for fn in (REFERENCE_ALL, P._route_all):
            calls.clear()
            memory = Mem(initial.get)
            program = Prog('run', mem=memory, fast=False)
            fn(program, L)
            states.append(memory.w); steps.append(program.steps); visits.append(list(calls))
        assert states[0] == states[1]
        assert visits[0] == visits[1] == [i for i in range(16) if mask & (1 << i)]
        assert steps[1] < steps[0]

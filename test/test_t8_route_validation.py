"""Route validation keeps carrier/order checks and lowest-first fan-out exactly."""
import importlib.util
from pathlib import Path
import random
from dnfw.mfx2 import program as P
from dnfw.perc import program as PP
from dnfw.perc.dsl import Mem, Prog, bits
ROOT = Path(__file__).resolve().parents[1]
namespace = dict(P.__dict__)
exec(compile((ROOT/'test/data/t8/routes_reference.py').read_text(), 'routes_reference.py', 'exec'), namespace)
REFERENCE = namespace['_routes']
spec = importlib.util.spec_from_file_location('validation_tracks', ROOT/'test/test_mfx2_tracks.py')
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)


def test_route_masks_orders_carriers_corruption_and_complete_state():
    rng = random.Random(64886)
    masks = [0, 0xffff, *[1 << i for i in range(16)], *[0xffff ^ (1 << i) for i in range(16)]]
    masks += [rng.randrange(65536) for _ in range(256)]
    L = T.L
    savings = []
    for trial, mask in enumerate(masks):
        initial = Mem()
        source = trial % 16
        order = list(range(16)); rng.shuffle(order)
        T._routes(initial, {source: [i for i in range(16) if mask & (1 << i)]}, order)
        if trial % 11 == 0:
            initial.put(L.routes + 4*(P.ROUTE_WORDS-1), initial.get(L.routes + 4*(P.ROUTE_WORDS-1)) ^ 1)
        elif trial % 13 == 0:
            initial.put(L.routes, initial.get(L.routes) ^ 0x10000)
        for k in L.X.values():
            initial.put(k, rng.getrandbits(32))
        for track in range(16):
            initial.put(L.A['OWN']+4*track, rng.choice([0, 1 << track]))
            initial.put(L.A['CAR']+4*track, rng.choice([track, 16]))
            initial.put(L.state + P.STATE_STRIDE*track, rng.randrange(15))
        states, counts = [], []
        for fn in (REFERENCE, P._routes):
            mem = Mem(initial.w.get); p = Prog('run', mem=mem, fast=False)
            fn(p, L); states.append(mem.w); counts.append(p.steps)
        assert states[0] == states[1], (trial, mask)
        savings.append(counts[0]-counts[1])
    assert max(savings) > 100


def test_full_frames_remain_identical_during_route_and_owner_changes(monkeypatch):
    L=T.L; rng=random.Random(64887); candidate=P._routes
    for scenario in range(8):
        initial=T._mem(list(range(16)), {3:P.CHORUS,5:P.MFILT,7:P.REVERB},
                       types={3:P.FX_TYPE,5:P.FX_TYPE,7:P.FX_TYPE},tone=(0,1))
        T._blocks(initial)
        for v in range(16):
            initial.put(L.X['vt0']+4*v,v+1)
            for k in range(32):initial.put(T.BLK+0x80*v+4*k,bits(rng.uniform(-.1,.1)))
        memories=[Mem(initial.w.get),Mem(initial.w.get)]
        for frame in range(5):
            routes={0:[3,5],1:[3],3:[7]} if frame!=2 else {1:[5]}
            for memory in memories:
                T._routes(memory,routes)
                v=(scenario+2)%16
                T.T._put16(memory,P.ROUTE16+2*v,3 if frame in (1,2) else v)
                memory.put(PP.TRIG_WORD,(1<<(16+v)) if frame in (0,3) else 0)
                for address in (P.FLAG_A,P.FLAG_S):memory.put(address,0x01010101 if frame%2 else 0)
            for fn,memory in zip((REFERENCE,candidate),memories):
                monkeypatch.setattr(P,'_routes',fn)
                T._cycle(memory,{0:T._tone(frame,a=.04),1:T._tone(frame,1,a=.03)})
            assert memories[0].w==memories[1].w,(scenario,frame)
    monkeypatch.setattr(P,'_routes',candidate)

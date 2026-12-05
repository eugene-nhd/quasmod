"""Drive the installed candidate's parameter-lock and pattern-clear paths from a DN2 UI snapshot."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"src")]
from emulib.image import differences
from emulib.machine import Machine
from emulib.panel import Panel
from emu_slides_paths import Paths, key


def prepare(a):
    from dnfw.mods import platform
    os.environ["DT2_MAIN_IMG"] = str(a.stock)
    os.environ.setdefault("DNFW_EMU_FLAGS", '{"weakptr":false}')
    # the bench's stock image and digikit beside the tree (ship_gate.py's own default, ROOT.parent / "digikit"),
    # not the Docker bench's /dn2 (absent on the gatekit's bench: every step through here stopped there)
    bench = HERE.parent.parent
    m = Machine(str(a.snapshot), syx=os.environ.get("DT2_SYX", str(bench / "Digitone_II_OS1.11.syx")),
                digikit=os.environ.get("DNFW_DIGIKIT", str(bench / "digikit")), weakptr=False)
    stock, built = a.stock.read_bytes(), a.main.read_bytes()
    old = Path(str(a.snapshot)+".section_3_MAIN_OS.bin").read_bytes()
    base = 0x40000400
    m.apply([(addr,stock[addr-base:addr-base+len(data)]) for addr,data in differences(stock,old)
             if addr+len(data)<=base+len(stock)])
    m.apply(differences(stock,built))
    for addr,blob in platform.runtime(built):
        m.write(addr,blob)
    from dnfw.sampler import machines as sampler
    from unicorn import UC_PROT_ALL, UcError
    for page in range(sampler.MIRROR,sampler.MIRROR+0x500000,0x100000):
        try:
            m.uc.mem_map(page,0x100000,UC_PROT_ALL)
        except UcError:
            pass  # some snapshot revisions already map these DDR pages
    m.flush()
    return m, Panel(m,png_dir=str(a.png_dir))


def sound_locks(m,panel,layout):
    # These are Os1.11 sound parameter and encoder entry points. The candidate
    # must own the dispatch hook and run the actual input handler on every turn.
    assert m.read(0x4002f256,2)==bytes.fromhex("4eb9") and m.long(0x4002f258)!=0x4002c55c
    state = Paths(m,panel,layout,lambda *unused: None,{})
    assert state.set_stock(67,0,4096) and state.set_stock(67,8,24576)
    snd = m.long(0x800052a0)+52+1163*m.long(state.ctx()+60)
    def values():
        cells=state.now()[(67,0)]
        return m.word(snd+20+2*67), list(cells)
    state.tap(3)
    panel.screen("cutoff-before")
    rows=[]
    before,locks=values()
    for event,d in enumerate((-12, 7, -5, 90, 90, 90, 90, 90)):
        state.turn(4,d)
        after,current=values()
        delta=after-before
        expected=[min(32512,max(0,v+delta)) if v!=65535 else 65535 for v in locks]
        assert current==expected, f"BUG-03: FREQ turn {d} moved a lock incorrectly"
        rows.append({"encoder":d,"before":before,"after":after,"locks":[current[0],current[8]]})
        panel.screen(f"cutoff-{event:02}-turn-{d}")
        before,locks=after,current
    assert any(r["after"]>r["before"] for r in rows) and any(r["after"]<r["before"] for r in rows)
    panel.screen("cutoff-after")
    # Save using stock's complete lock-table writer and read it back into a
    # separate model buffer. A move must survive the next load, too.
    from emu_slides import SAVE, LOAD, REC, RECS, TABLE_BYTES
    stored=m.alloc(REC*RECS)
    restored=m.alloc(TABLE_BYTES)
    state.call(SAVE,stored,state.tbl)
    state.call(LOAD,restored,stored)
    saved = state.maps(bytes(m.read(restored,TABLE_BYTES)))
    assert list(saved[(67,0)]) == locks, "edited cutoff locks did not survive stock save/load"
    return {"transactions":rows,"restored_cutoff_locks":[saved[(67,0)][s] for s in (0,8)]}


def clear_routes(m,panel,layout):
    from unicorn import UC_HOOK_CODE
    for a,k in ((0x40198240,"rt_undo_ctor"),(0x400465aa,"rt_clear_call"),(0x400407ea,"rt_restore_call")):
        assert m.long(a)==layout[k],f"BUG-07: candidate hook mismatch at {a:#x}"
    hits=dict.fromkeys(("rt_undo_ctor","rt_clear_call","rt_restore_call"),0)
    for name in hits:
        addr=layout[name]
        m.uc.hook_add(UC_HOOK_CODE,lambda u,a,s,c,n=name:hits.__setitem__(n,hits[n]+1),begin=addr,end=addr)
    panel.settle(4_000_000)
    cur=m.long(layout["rt_pat_cur"])
    assert cur==0,"BUG-07: the supplied UI snapshot must start on A01"
    base=layout["rt_pat"]
    # Seed two distinct routes in the disposable guest. From here on the
    # panel is the sole writer of routes, the packet, and the undo object.
    m.write(base,struct.pack(">H",2));m.write(base+32,struct.pack(">H",16))
    m.write(layout["rt_mask"],struct.pack(">H",2))
    def state():
        return bytes(m.read(base,4096)),bytes(m.read(layout["rt_mask"],32))
    def packet():
        slot=m.long(layout["rt_cur"])
        words=struct.unpack(">15I",m.read(layout["rt_words"]+60*slot,60))
        assert words[0]>>16==0x5254 and (sum(words[:-1])&0xffffffff)==words[-1]
        return list(words)
    def gesture(n):
        masks={}
        for code,on,after in ((23,1,6),(17,1,3),(20,1,3),(20,0,2),(17,0,2),(23,0,8)):
            c,b=key(code)
            mask=masks.get(c,0)
            masks[c]=mask|(1<<b) if on else mask&~(1<<b)
            m.pc=panel.panelin.buttons(m.m,panel.profile,c,masks[c])
            panel.settle(after*1_000_000)
            if code==20 and on:panel.screen(f"BUG-07-{n}")
    initial,live=state()
    gesture("clear")
    cleared,cleared_live=state()
    assert cleared[:32]==bytes(32)==cleared_live and cleared[32:]==initial[32:]
    clear_packet=packet()
    assert not any(clear_packet[1:9])
    gesture("undo")
    assert state()==(initial,live)
    undo_packet=packet()
    assert undo_packet[1]&65535==2
    assert hits["rt_undo_ctor"]==hits["rt_clear_call"]==hits["rt_restore_call"]==1,hits
    return {"hits":hits,"clear_packet":clear_packet,"undo_packet":undo_packet}


def grid_allocator(m, panel, layout):
    """Drive the GRID menus against a 65-note pattern so wrap, 63 and 64 are distinguishable."""
    from dnfw.sampler import machines as sampler

    ui = Paths(m, panel, layout, lambda *unused: None, {})
    owner = ui.call(0x4018a97a)
    pattern = ui.call(0x4003efa8, owner)
    track = ui.call(0x4003b2ea, pattern, 0)
    flags = ui.call(m.long(m.long(track) + 40), track)
    # Stock's pattern length word and 16-bit per-step note-trig flags (0x4004e95a).
    m.write(ui.P + 122196, struct.pack(">H", 65))
    m.write(flags, struct.pack(">H", 1) * 65)
    assert ui.call(0x4004f896, track) == 65 and ui.call(0x4004f0f4, track, 64) & 255
    ui.call(layout["smp_machine_commit"], owner + 0xf4, 0, sampler.TYPE_OF["GRID"], 1, 1)
    sound = m.long(0x800052a0) + 52
    m.write(sound + 20 + 2 * sampler.RECORDS[sampler.GRID_REC][0], struct.pack(">H", 96 << 8))

    def tap(code):
        panel.tap(key(code), after=3_000_000)

    def allocate(tick):
        # Dispatch a YES press through the installed queue handler at a specified frame.
        # RANDOM seeds from that frame; these ticks make its first placed trig slice 64.
        counter, event = 0x4058e8d4, 0x46a20a00
        previous = m.read(counter, 4)
        m.write(counter, struct.pack(">I", tick))
        m.write(event, struct.pack(">3I", 0, 10, 1))
        try:
            assert ui.call(layout["slc_pop"], event) == 1
        finally:
            m.write(counter, previous)
        assert m.long(layout["slc_alloc_n"]) == 65
        return [ui.call(0x40037c52, 0, sampler.SLICE_REC, k) for k in range(65)]

    tap(2)  # SRC
    tap(10)  # Open ALLOCATE SLICE.
    assert m.long(layout["slc_state"]) == 5
    linear = allocate(0x10000)
    expected = [min(127, 2 * (1 + k % 64)) << 8 for k in range(65)]
    assert linear == expected, linear
    tap(10)
    tap(14)  # CREATE RANDOM LOCKS
    random = allocate(0x10027)
    assert random[0] == 127 << 8 and len(set(random)) > 1 and set(random) <= set(expected), random
    return {"linear": linear, "random": random}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--id",choices=("BUG-03","BUG-07","GRID-64"),required=True)
    for arg in ("main","stock","snapshot","layout","json","png-dir"):
        p.add_argument("--"+arg,type=Path,required=True)
    a=p.parse_args()
    report={"id":a.id,"passed":False,"section3_sha256":hashlib.sha256(a.main.read_bytes()).hexdigest()}
    try:
        spec=json.loads(a.layout.read_text())
        layout=spec.get("layout",spec)
        m,panel=prepare(a)
        initial_faults=len(m.m.faults)
        fn={"BUG-03":sound_locks, "BUG-07":clear_routes, "GRID-64":grid_allocator}[a.id]
        report.update(fn(m,panel,layout))
        assert len(m.m.faults)==initial_faults, f"{a.id}: new emulator faults"
        report["passed"]=True
    except Exception as e:
        report["error"]=f"{type(e).__name__}: {e}"
        raise
    finally:
        a.json.parent.mkdir(parents=True,exist_ok=True)
        a.json.write_text(json.dumps(report, indent=2)+"\n")
        print(json.dumps(report),flush=True)
if __name__=="__main__":
    main()

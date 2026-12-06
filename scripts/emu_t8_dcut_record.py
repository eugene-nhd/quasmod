"""Record two actual panel D CUT HP edits and prove their outbound playback words."""
import json
from pathlib import Path
import struct

from emu_coupled import Coupled, SENTINEL
from emu_fine_seq import KIT, STRIDE, SEQ_PATTERN, PAT_LENGTH, SLOT_TRACK, TRACK_CUR, UI_TRACK
from emu_slides_paths import APP, CUR_A, key

TRACK = 1
FREQ = 78  # MnM Flt+Dly page2 D CUT, encoder G
RECORDER = 0x446478C8
LIVE_RECORDING = 0x40055DEC
VOICE_VALUES = 0x80003AF0


def observe_dcut_recording(build, stock, snapshot, output_dir, low_control=False):
    name, replay = "FX", True
    if not __debug__:
        raise RuntimeError("LIVE recording validation requires assertions enabled")
    c = Coupled(str(build), str(snapshot), str(stock), png_dir=str(output_dir), dsp=False)
    machine, panel = c.machine, c.panel
    from unicorn import UC_HOOK_CODE, m68k_const as K
    input_trace, setters, apply_events = [], [], []
    trace_apply = [False]
    def dispatch(uc, address, size, unused):
        event=machine.long(uc.reg_read(K.UC_M68K_REG_A7)+8)
        input_trace.append(list(struct.unpack(">ii",machine.read(event+12,8))))
    def setting(uc,address,size,unused):
        sp=uc.reg_read(K.UC_M68K_REG_A7)
        setters.append(list(struct.unpack(">7I",machine.read(sp+4,28))))
    def applying(uc,address,size,unused):
        if not trace_apply[0] or len(apply_events)>=40: return
        sp=uc.reg_read(K.UC_M68K_REG_A7)
        voice,lst,mirror=struct.unpack(">3I",machine.read(sp+4,12))
        if voice>=16 or machine.long(SLOT_TRACK+4*voice)!=TRACK:return
        count=machine.long(lst+8)
        if count>101:return
        entries=[list(struct.unpack(">2H",machine.read(lst+20+8*j,4))) for j in range(count)]
        apply_events.append({"voice":voice,"step":step(),"entries":entries})
    machine.uc.hook_add(UC_HOOK_CODE,applying,begin=0x400db092,end=0x400db092)
    machine.uc.hook_add(UC_HOOK_CODE,dispatch,begin=0x4002c55c,end=0x4002c55c)
    machine.uc.hook_add(UC_HOOK_CODE,setting,begin=0x40037326,end=0x40037326)
    machine.flush()
    held = [0] * 8

    def guest(address, *args):
        value, pc = c.call(address, *args)
        assert pc == SENTINEL, (hex(address), hex(pc))
        return value

    def periods(count):
        assert c.periods(count, ui=6000), c.halt

    def edge(code, down):
        group, bit = key(code)
        if down:
            held[group] |= 1 << bit
        else:
            held[group] &= ~(1 << bit)
        machine.pc = panel.panelin.buttons(machine.m, panel.profile, group, held[group])
        panel.settle(2_000_000)
        periods(2)

    def tap(code):
        edge(code, True)
        edge(code, False)

    def turn(delta):
        input_trace.clear(); setters.clear()
        machine.pc = panel.panelin.encoder(machine.m, panel.profile, 6, delta)
        panel.settle(1_500_000)
        periods(2)
        print("DCUT turn",delta,"packet",input_trace,"setters",setters,flush=True)

    pattern = c.long(SEQ_PATTERN)
    # Fixture timing only. All note and lock writes below use front-panel events.
    c.poke(pattern + PAT_LENGTH, struct.pack('>H', 4 if name is None else 2))
    table = pattern + 97872

    def cutoff_locks():
        memory = c.read(table, 80 * 258)
        for off in range(0, len(memory), 258):
            if memory[off:off + 2] == bytes((FREQ, TRACK)):
                return {s:v for s, (v,) in enumerate(struct.iter_unpack('>H', memory[off + 2:off + 258]))
                        if v != 0xffff}
        return {}

    def step():
        return c.read(TRACK_CUR + TRACK, 1)[0]

    def reach(target):
        for _ in range(900):
            if step() == target:
                return
            periods(1)
        raise AssertionError(f"Sequencer never reached step {target + 1}")

    recorder = c.long(RECORDER)
    model = guest(CUR_A, guest(APP))
    track = guest(0x4003B2EA, model, TRACK)
    flags = guest(c.long(c.long(track) + 40), track)
    target_steps = (0, 2 if name is None else 1)
    panel.settle(3_000_000)
    edge(16, True)
    tap(25 + TRACK)
    edge(16, False)
    assert c.read(UI_TRACK, 1)[0] == TRACK
    if name is not None:
        from emulib.live_record_machine import select_machine
        spec = Path(__file__).resolve().parents[1] / 'src/dnfw/mods/waverider_code.json'
        layout = json.loads(spec.read_bytes())['layout'] if c.sec3 != c.stock3 else {}
        select_machine(c, layout, TRACK, name)
        guest(layout["mfx_filter_commit"], guest(APP)+0xf4, TRACK, 14, 1, 1)
        # A routed FX track owns a locked voice before any of its own trigs.
        route = machine.alloc(32)
        c.poke(route, struct.pack(">16H", 1 << TRACK, *([0]*15)))
        guest(layout["rt_pat_set"], guest(layout["rt_pattern"]), route)
        guest(layout["rt_follow"])
        tap(20)
        edge(25, True)  # source track1; receiver track2 receives no own pad
        periods(32)
        edge(25, False)
        automatic = []
        for voice, owner in enumerate(struct.unpack(">16I", c.read(SLOT_TRACK,64))):
            if owner == TRACK:
                actual_sound = c.long(0x800052a8+4*voice)
                assert actual_sound, "Untriggered routed FX carrier lacks a sound pointer"
                automatic.append({"voice":voice,"sound":actual_sound,
                                  "machine":c.read(actual_sound+0xde,1)[0],
                                  "filter":c.read(actual_sound+0xdf,1)[0]})
        assert all(r["machine"]==21 and r["filter"]==14 for r in automatic), automatic
        tap(21)
        print("DCUT: automatic routed FX voice context", automatic, flush=True)
        assert automatic, "No carrier for the active routed FX track"
        edge(16, True)
        tap(25+TRACK)
        edge(16, False)
        assert c.read(UI_TRACK,1)[0] == TRACK
    tap(2)  # establish SRC before selecting FLTR page1 then page2
    tap(3)
    tap(3)
    tap(19)
    for target in target_steps:
        if not (machine.word(flags + target * 2) & 1):
            tap(25 + target)
        assert machine.word(flags + target * 2) & 1
    tap(19)

    sound_word = c.long(KIT) + 52 + STRIDE * TRACK + 20 + FREQ * 2
    if low_control:
        c.poke(sound_word,struct.pack(">H",0x4000))
    turn(16)
    print("DCUT stopped live value", machine.word(sound_word), flush=True)
    initial = cutoff_locks()
    print("DCUT setup", {"filter":c.read(sound_word-20-FREQ*2+0xdf,1)[0], "page":machine.long(layout["mfx_page_shown"]), "value":machine.word(sound_word)}, flush=True)
    assert machine.long(layout["mfx_page_shown"]) == 1, "D CUT must be on FLTR page2"
    edge(19, True)
    edge(20, True)
    edge(20, False)
    edge(19, False)
    assert guest(LIVE_RECORDING, recorder) & 255, "REC + PLAY did not start LIVE RECORDING"
    recorded = {}
    print("DCUT: entered live recording; writing two cutoff locks through the panel", flush=True)
    for target, delta in zip(target_steps, (4, 4)):
        reach(target)
        for _ in range(3):
            turn(delta)
        value = machine.word(sound_word)
        actual = cutoff_locks()
        assert actual.get(target) == value, (target, value, actual)
        recorded[target] = value
        print(f"DCUT: recorded step {target+1}, raw {value:#06x}", flush=True)
        assert all(actual[s] == v for s, v in recorded.items()), (
            f"A later LIVE encoder turn changed an earlier cutoff lock. Captured {recorded}, stored {actual}")
    assert len(set(recorded.values())) == len(target_steps), recorded
    assert all((0 <= value <= 0x7f00 if low_control else 0x7f00 < value <= 0xfe00) for value in recorded.values()), recorded
    tap(21)
    assert not (guest(LIVE_RECORDING, recorder) & 255)
    after = cutoff_locks()
    assert after == {**initial, **recorded}, (initial, recorded, after)
    if not replay:
        assert not c.faults() and not c.halt, (name, c.faults()[:3], c.halt)
        return {'machine':name, 'passed':True, 'recorded':recorded}

    # Compare actual per-frame smoothing against the same native arithmetic
    # on an ordinary companion slot of another voice. Lock targets can
    # change before the smoother arrives; exact wire equality to a target is
    # therefore not the playback contract.
    owners=struct.unpack(">16I", c.read(SLOT_TRACK,64))
    def ordinary_voice(v):
        sound=c.long(0x800052a8+4*v)
        return owners[v]!=TRACK and (not sound or c.read(sound+0xdf,1)[0]!=14)
    peer=next(v for v in reversed(range(16)) if ordinary_voice(v))
    peer_index=17+101*peer+FREQ
    peer_src=VOICE_VALUES+2*peer_index
    peer_out=0x800068e4+2*peer_index
    peer_state=0x8000de60+4*peer_index
    peer_sound=0x800052a8+4*peer
    peer_saved=[(ad,c.read(ad,size)) for ad,size in ((peer_src,2),(peer_out,2),(peer_state,4),(peer_sound,4))]
    pending,oracle_frame,oracle_errors,oracle_rows=[],{},{},[]
    def before_smooth(uc,address,size,unused):
        pending.clear(); oracle_frame.clear()
        current=struct.unpack(">16I",c.read(SLOT_TRACK,64))
        voices=[v for v,owner in enumerate(current) if owner==TRACK]
        if len(voices)!=1:
            return
        v=voices[0]; index=17+101*v+FREQ
        target=machine.word(VOICE_VALUES+2*index)
        state=machine.long(0x8000de60+4*index)
        c.poke(peer_src,struct.pack(">H",target^0x8000))
        c.poke(peer_state,struct.pack(">I",state^0x80000000))
        pending.append((v,index,target))
    def after_smooth(uc,address,size,unused):
        for v,index,target in pending:
            raw=machine.word(0x800068e4+2*index)
            state=machine.long(0x8000de60+4*index)
            expected=[machine.word(peer_out)^0x8000,machine.long(peer_state)^0x80000000]
            if [raw,state]!=expected:
                oracle_errors.setdefault("smoothing",[target,raw,state,expected])
            oracle_frame[v]=raw
            oracle_rows.append([target,raw,state])
    hooks=[machine.uc.hook_add(UC_HOOK_CODE,before_smooth,begin=0x400db12a,end=0x400db12a),
           machine.uc.hook_add(UC_HOOK_CODE,after_smooth,begin=0x40027184,end=0x40027184)]
    machine.flush()
    sent,observations={},[]
    try:
        trace_apply[0]=True
        tap(20)
        print("DCUT: replaying cutoff targets and comparing the native smoother/wire",flush=True)
        for t in range(1500):
            periods(1)
            s=step()
            for voice,owner in enumerate(struct.unpack(">16I",c.read(SLOT_TRACK,64))):
                if owner!=TRACK:
                    continue
                src=machine.word(VOICE_VALUES+2*(17+101*voice+FREQ))
                wire=struct.unpack_from(">H",c.last_frame,218+146*voice+2*(FREQ-25))[0]
                if voice in oracle_frame and wire!=oracle_frame[voice]:
                    oracle_errors.setdefault("wire",[t,voice,wire,oracle_frame[voice]])
                row=[s,voice,src,wire]
                if not observations or observations[-1]!=row:
                    observations.append(row)
                if s in recorded and src==recorded[s] and voice in oracle_frame:
                    sent[s]={"voice":voice,"period":t,"target":src,"cutoff":wire}
            if set(sent)==set(recorded) and len(oracle_rows)>=64:
                break
        assert not oracle_errors,oracle_errors
        assert set(sent)==set(recorded),(recorded,sent,observations[:12],observations[-12:],apply_events)
        assert len(oracle_rows)>=64,len(oracle_rows)
    except AssertionError as error:
        Path(output_dir).with_suffix(".failure.json").write_text(json.dumps({
            "range":"LP" if low_control else "HP", "main_sha256":__import__("hashlib").sha256(c.sec3).hexdigest(),
            "recorded":recorded,"stored":cutoff_locks(),"sent":sent,"observations":observations,
            "native_apply":apply_events,"pool_index":c.read(table+20640+101*TRACK+FREQ,1)[0],
            "step_lock_counts":list(c.read(table+22256+128*TRACK,128)),
            "oracle_errors":oracle_errors,"error":str(error)},indent=2)+"\n")
        raise
    finally:
        for hook in hooks: machine.uc.hook_del(hook)
        for ad,data in peer_saved: c.poke(ad,data)
        machine.flush()
    tap(21)
    assert cutoff_locks()==after,"Playback altered recorded cutoff values"
    assert not c.faults() and not c.halt,(c.faults()[:3],c.halt)
    return {"passed":True,"range":"LP" if low_control else "HP","recorded":recorded,"outbound":sent,
            "native_apply":apply_events,
            "step_lock_counts":list(c.read(table+22256+128*TRACK,128)),
            "frame_oracle":{"ok":True,"frames":len(oracle_rows),"rows":oracle_rows,"faults":oracle_errors},
            "faults":c.faults(),"halt":c.halt,
            "main_sha256":__import__("hashlib").sha256(c.sec3).hexdigest(),
            "automatic_voice_context":automatic}


def main():
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("build","stock","snapshot","json"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--low-control",action="store_true")
    a=p.parse_args()
    a.json.parent.mkdir(parents=True,exist_ok=True)
    report=observe_dcut_recording(a.build,a.stock,a.snapshot,a.json.with_suffix(""),a.low_control)
    a.json.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({key:value for key,value in report.items() if key!="frame_oracle"}),flush=True)
    print("native smoother/wire frames:",report["frame_oracle"]["frames"],flush=True)
    return 0

if __name__=="__main__":
    raise SystemExit(main())

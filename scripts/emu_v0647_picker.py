"""Prove each held-trig sample-picker arrow edits a real stock lock and rendered selection."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
from types import SimpleNamespace


MACHINES = ("ONESHOT", "WERP", "STRETCH", "REPITCH", "GRID", "SLICE")


def parameters():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path(__file__).resolve().parent.parent)
    parser.add_argument('--build','--sections',dest='sections',type=Path,required=True)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--stock',type=Path,help='OS 1.11 section_3_MAIN_OS.bin')
    group.add_argument('--stock-sections',type=Path)
    parser.add_argument('--layout',type=Path,help='optional waverider_layout.json')
    parser.add_argument('--snapshot',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--case',choices=('single','short','choices','boundary','multi','repeat','all'),default='all')
    parser.add_argument('--page',choices=(1,2),type=int,default=1)
    parser.add_argument('--machine',choices=(*MACHINES,'all'),default='all',
                        help='all tests each sample machine; repeated and multi-trig cases run on ONESHOT')
    return parser.parse_args()


def playback_check(m, state, track_sample_address):
    """Reload the edited lock table and drive stock's trig lock builder and applier."""
    from emu_slides import (APPLY, BITMAP_CLEAR, BUILD, LIST_BYTES, LOAD, REC, RECS,
                            SAVE, SAMP_SLOT, SRC, SYNC, TABLE_BYTES, idx)
    sound=track_sample_address-20-2*SAMP_SLOT
    stored=m.alloc(REC*RECS)
    restored=m.alloc(TABLE_BYTES)
    state.call(SAVE,stored,state.tbl)
    state.call(LOAD,restored,stored)
    locks=state.now()[(SAMP_SLOT,0)]
    assert state.maps(bytes(m.read(restored,TABLE_BYTES)))[(SAMP_SLOT,0)]==locks
    results=[]
    for step in (1,5,7,9):
        target=locks[step] if locks[step]!=0xffff else m.word(track_sample_address)
        state.call(SYNC,sound,0)
        state.call(BITMAP_CLEAR,0)
        locklist=m.alloc(LIST_BYTES)
        state.call(BUILD,0,locklist,restored,sound+48,step,step,0)
        state.call(APPLY,0,locklist,SRC)
        applied=m.word(SRC+2*idx(0,SAMP_SLOT))
        assert applied==target,('wrong sample applied to voice after reload',step+1,applied,target)
        results.append(dict(step=step+1,locked=locks[step]!=0xffff,sample=applied>>8))
    return results


def run(args, report):
    src=args.source.resolve()
    sys.path[:0]=[str(src/'scripts'),str(src/'src')]
    from dnfw.sampler import machines as sm
    from emu_slides_paths import Paths,key
    from emu_v0647_locks import prepare
    from unicorn import UC_HOOK_CODE,m68k_const as K
    stock=args.stock or args.stock_sections/'section_3_MAIN_OS.bin'
    firmware=args.sections/'section_3_MAIN_OS.bin'
    layout=json.loads((args.layout or args.sections/'waverider_layout.json').read_text())['layout']
    report['section3_sha256']=hashlib.sha256(firmware.read_bytes()).hexdigest()
    fdir=args.out/(args.case+'-frames')
    os.environ.setdefault('DNFW_EMU_FLAGS','{"weakptr":false}')
    m,p=prepare(SimpleNamespace(stock=stock,main=firmware,snapshot=args.snapshot,png_dir=fdir))
    s=Paths(m,p,layout,lambda *unused:None,{})
    initial_faults=len(m.m.faults)
    names=['KICK','CLAP','SNARE','TOM','HAT','SHAKER','BELL','RIM','BASS','VOICE','TAMB','CRASH']
    bank=bytearray(4096)
    struct.pack_into('<II',bank,0,0x31504d53,len(names))
    meta=bytearray(sm.META_BYTES)
    struct.pack_into('<III',meta,0,sm.META_MAGIC,1,0)
    for i in range(128):
        off=12+sm.META_FOLDERS*sm.META_FOLDER_BYTES+i*sm.META_SLOT_BYTES
        meta[off]=255
        if i<len(names):
            n=names[i].encode()
            struct.pack_into('<IIfI',bank,8+16*i,0x84001000+0x40000*i,48000,1.,1)
            bank[0x808+i*8:0x808+i*8+len(n)]=n
            meta[off+4:off+4+len(n)]=n
    m.write(sm.MIRROR,bytes(bank))
    m.write(sm.MIRROR+0x80000,bytes(meta))
    for field in ('smp_dir_ok','smp_meta_ok'):
        m.write(layout[field],struct.pack('>I',1))
    if args.case=='choices':
        from emu_sample_picker_flow import LDATA, STORE_SECTOR, SAMPLES, drive, project
        names = SAMPLES
        project(m, layout)
        disk, disk_reads = drive(m, layout, s)
    owner=s.call(0x4018a97a)
    s.call(layout['smp_machine_commit'],owner+0xf4,0,sm.TYPE_OF[args.machine],1,1)
    base=m.long(0x800052a0)+52+20+2*43
    m.write(base,struct.pack('>H',3<<8))
    view=[None]
    painted={}
    def selected_text():
        if not p.capture.frames:
            return None,None
        # The selected strip is inverted in the actual final OLED buffer.
        # Fixture sample names are short, so its rightmost columns have no glyphs.
        from emu.panel import lit
        pixels=lit(p.capture.frames[-1])
        rows=[y for y in range(0,36,7)
              if all((x,63-(y+dy)) in pixels for x in range(118,122) for dy in (1,3,5))]
        if len(rows)!=1:
            return None,None
        return painted.get(rows[0], (None,None))
    def get_value(uc,address,size,unused):
        sp=uc.reg_read(K.UC_M68K_REG_A7)
        if m.long(sp+8)==sm.SAMP_REC:
            view[0]=m.long(sp+4)
    def draw_text(uc,address,size,unused):
        sp=uc.reg_read(K.UC_M68K_REG_A7)
        font,x,y=struct.unpack('>III',m.read(sp+8,12))
        if font!=0x44507ee0 or x!=48 or y not in range(0,36,7):
            return
        fmt,number,name=struct.unpack('>III',m.read(sp+24,12))
        if m.read(fmt,11)!=b'%03d %.16s\0':
            return
        painted[y]=(f'{number:03}',bytes(m.read(name,16)).split(b'\0',1)[0].decode('ascii','replace'))
    m.uc.hook_add(UC_HOOK_CODE,get_value,begin=0x4006538e,end=0x4006538e)
    m.uc.hook_add(UC_HOOK_CODE,draw_text,begin=0x4011545c,end=0x4011545c)
    if args.case=='repeat':
        # Observe the stock keyboard service's own event and flags immediately after receive.
        queue_entry=m.long(0x4002f180)
        chunk=bytes(m.read(queue_entry,256))
        call=chunk.index(bytes.fromhex('4eb940001928'))
        after=queue_entry+call+6
        events=[]
        report['queue_events']=events
        def received(uc,address,size,unused):
            ptr=uc.reg_read(K.UC_M68K_REG_D0)
            if ptr and m.read(ptr,1)==b'\0':
                code,flags=struct.unpack('>II',m.read(ptr+4,8))
                if code in (11,14):
                    events.append(dict(code=code,flags=flags,clock=m.long(0x4058e8d4)))
        m.uc.hook_add(UC_HOOK_CODE,received,begin=after,end=after)
    m.flush()
    def tick(n):
        p.settle(n)
    def tap(n):
        p.tap(key(n),after=10_000_000 if args.case=='choices' else 3_000_000)
    def turn(delta=1):
        # The first detent opens the picker. Subsequent rows take four raw counts:
        # 0.648-t8's quarter-count sample drawer (smp_page.c smp_src_travel, code 4),
        # kept by the owner (2026-12-08). Four counts are one row whatever the
        # carry (0..3) left by the turn before. The panel clamps a packet to 30
        # counts, so an open list's turn goes in packets of at most 7 rows (28).
        if not m.long(layout['smp_lst_open']):
            m.pc=p.panelin.encoder(m.m,p.profile,3,delta)
            tick(5_000_000 if args.case=='choices' else 2_000_000)
            return
        while delta:
            rows=max(-7,min(7,delta))
            m.pc=p.panelin.encoder(m.m,p.profile,3,4*rows)
            tick(5_000_000 if args.case=='choices' else 2_000_000)
            delta-=rows
    def hold(n):
        p.hold(key(n),6_000_000 if args.case=='choices' else 5_000_000)
    def release(n):
        # With the drive mounted, the scheduler also services background
        # storage. Give the stock panel its ordinary post-release settling time.
        p.let_go(key(n),10_000_000 if args.case=='choices' else 4_000_000)
    def read():
        lane=s.now().get((43,0),(65535,)*128)
        obj=m.long(0x446478c8)+600
        stored=[lane[i] for i in (1,9)]
        api=[s.call(0x40037c52,0,sm.SAMP_REC,i)&65535 for i in (1,9)]
        number,name=selected_text()
        return dict(stored=stored,stock_get=api,base=m.word(base),held=[s.call(0x4019c40c,obj,i)&255 for i in (1,9)],
                    view=(s.call(0x4006538e,view[0],sm.SAMP_REC,0x46a1fc00)&65535) if view[0] else None,
                    open=m.long(layout['smp_lst_open']),lock_picker=m.long(layout['smp_lst_lock']),
                    files=m.long(layout['smp_fb_open']),quick=m.long(layout['smp_fb_quick']),
                    drawn_number=number,drawn_name=name,
                    nonheld_slot=lane[5],other_locks=[i for i,v in enumerate(lane) if i not in (1,5,9) and v!=65535])
    def capture(name,expected=None,visible=None):
        row=read()
        for _ in range(4):
            if visible is None or row['drawn_number']==f'{visible:03}':
                break
            tick(1_500_000)
            row=read()
        row['label']=name
        screen=Path(p.screen(name))
        row['screen']=str(screen.relative_to(args.out))
        row['screen_sha256']=hashlib.sha256(screen.read_bytes()).hexdigest()
        report['rows'].append(row)
        print(name,row['stored'],row['view'],row['drawn_number'],row['drawn_name'],row['open'],row['lock_picker'],flush=True)
        expected_control = 0xffff if args.case in ('single','short') else 9<<8
        assert row['base']==3<<8 and row['nonheld_slot']==expected_control and not row['other_locks'],('track or unrelated step changed',row)
        assert s.now().get((67,0),())[5]==0x5400,('unrelated filter lock changed',row)
        assert row['stock_get']==row['stored'],('stock getter and table disagree',row)
        if expected is not None:
            values=[0xffff if v is None else v<<8 for v in expected]
            assert row['stored']==values,('per-tap stored slot',values,row)
        if visible is not None:
            assert row['open']==row['lock_picker']==1 and row['held'][0]==1,('visible held picker',visible,row)
            assert row['drawn_number']==f'{visible:03}',('visible selected row',visible,row)
            name='OFF' if visible==0 else names[visible-1] if visible<=len(names) else '---'
            assert row['drawn_name']==name,('selected name',visible,row)
        return row
    tick(5_000_000)
    tap(2)
    if args.page==2:
        tap(2)
    tap(19)
    if args.case=='boundary':
        from emu_slides_paths import SET_LEN, GET_LEN
        pattern=s.pattern()
        s.call(SET_LEN,pattern,128)
        assert (s.call(GET_LEN,pattern)&65535)==128
        edges={}
        report['page_edges']=[]
        for page_number in range(1,9):
            if page_number in (1,2,8):
                for button in (25,40):
                    tap(button)
                hold(25)
                hold(40)
                turn(1)
                first=16*(page_number-1)
                last=first+15
                edges.update({first:3<<8,last:3<<8})
                selected=[i for i in range(128) if s.call(0x4019c40c,m.long(0x446478c8)+600,i)&255]
                slots=s.now().get((43,0),())
                assert selected==[first,last],('wrong held boundary steps',page_number,selected)
                assert {k:v for k,v in enumerate(slots) if v!=0xffff}==edges,('boundary D',page_number,edges,slots)
                release(40)
                release(25)
                slots=s.now().get((43,0),())
                assert {k:v for k,v in enumerate(slots) if v!=0xffff}==edges,('boundary release',page_number,edges,slots)
                screen=Path(p.screen(f'page-{page_number}-boundaries')).relative_to(args.out)
                report['page_edges'].append(dict(page=page_number,steps=[first+1,last+1],sample=3,screen=str(screen)))
            if page_number!=8:
                tap(22)
        assert len(m.m.faults)==initial_faults
        return
    if args.case=='short':
        pattern=m.long(0x42C5A9A0)
        prior=bytes(m.read(pattern,1701))
    tap(26)   # step 2
    if args.case=='short':
        placed=bytes(m.read(pattern,1701))
        note_bytes=[off for off,(a,b) in enumerate(zip(prior,placed)) if a!=b]
        assert note_bytes,'note was not placed'
        report['trig_placement_bytes']={str(i):[prior[i],placed[i]] for i in note_bytes}
    tap(30)   # step 6 is an unrelated, nonheld control lock
    assert s.set_stock(67,5,0x5400)  # distinct parameter lane, independent of SAMP
    if args.case in ('single','short'):
        assert (43,0) not in s.now(), "first SAMP lock must allocate its lane"
    else:
        assert s.set_stock(43,5,9<<8)
    if args.case in ('multi','choices'):
        tap(34)   # step 10, different button matrix column
    capture('00-unlocked-step', [None,None])
    if args.case in ('multi','choices'):
        assert s.set_stock(43,9,126<<8)
    hold(26)
    turn()
    second=126 if args.case in ('multi','choices') else None
    capture('01a-first-detent-locks-current-three',[3,second],3)
    if args.case!='short':
        turn()
        capture('01b-second-detent-selects-four',[4,second],4)
    if args.case=='choices':
        def closed(label,expected):
            row=capture(label,expected)
            assert row['open']==row['lock_picker']==0,('drawer did not close',label,row)
            assert not m.long(layout['smp_fb_open']) and not m.long(layout['slc_state'])
        hold(34)
        tap(14)
        capture('02-two-edits',[5,127],5)
        release(34)
        tap(12)
        closed('03-held-no-keeps-both-edited-steps',[5,127])
        turn()
        capture('04-existing-lock-opens-at-five',[5,127],5)
        tap(10)
        closed('05-yes-keeps-lock',[5,127])
        turn()
        capture('06-third-session',[5,127],5)
        tap(44)  # stock held-D push clears a p-lock
        closed('07-push-clears-and-closes',[None,127])
        # The stock panel task suppresses turns immediately after an encoder
        # push. Let it accept a new detent before testing a fresh session.
        tick(35_000_000)
        turn()
        capture('09-fourth-session',[3,127],3)
        hold(17)
        tap(10)
        release(17)
        def manager(label, expected):
            row=capture(label,expected)
            assert row['files']==1 and row['quick']==0 and not row['open'] and not row['lock_picker']
        def files(label, expected):
            row=capture(label,expected)
            assert row['files']==row['quick']==1 and not row['open'] and not row['lock_picker']
        manager('10-func-yes-held-opens-manager',[None,127])
        assert m.long(layout['smp_fb_store'])==0xffffffff
        release(26)
        manager('11-manager-after-trig-release',[None,127])
        tap(12)
        closed('12-manager-exit-preserves-absent',[None,127])

        hold(26)
        hold(34)
        turn()
        capture('12a-both-reopen-at-own-values',[3,127],3)
        turn(4)
        capture('13-two-held-on-existing-source',[7,127],7)
        hold(17); tap(10); release(17)
        manager('14-manager-restores-both-trigs',[None,127])
        assert m.long(layout['smp_fb_store'])==0xffffffff
        release(34); release(26)
        if m.long(layout['smp_fb_cur']):
            tap(11)
        tap(10); tap(10)  # +DRIVE / INCOMING
        tap(10); tap(10)
        manager('15-manager-marks-two-files',[None,127])
        assert s.call(layout['smp_fb_mark_count'])==2
        assert [s.call(layout['smp_fb_marked'],k)&1 for k in range(3)]==[1,1,0]
        tap(12); tap(12); tap(12)
        closed('15a-manager-exit-retains-both-trigs',[None,127])

        # Plain YES on an explicitly chosen empty slot captures just step 2.
        old_entries=bytes(m.read(sm.MIRROR+8,13*16))
        hold(26); turn(); turn(11)
        capture('16-empty-fourteen',[14,127],14)
        tap(10); release(26)
        files('17-empty-yes-opens-files',[14,127])
        tap(10); tap(14); tap(14); tap(10)  # INCOMING / FILL SLOT
        for _ in range(20):
            if not m.long(layout['smp_fb_open']):
                break
            tick(1_000_000)
        closed('18-file-fills-target-only',[14,127])
        assert bytes(m.read(sm.MIRROR+8,13*16))==old_entries
        assert s.call(layout['smp_lib_slot_of'],2)==13 and disk_reads
        address, frames=struct.unpack('<II',m.read(sm.MIRROR+8+13*16,8))
        assert frames==192 and disk[STORE_SECTOR+1+(address-0x84000000)//512]==disk[LDATA+512]
        report['storage_reads']=len(disk_reads)

        hold(26); turn(); turn(1); tap(10); release(26)
        files('19-unassigned-new-target',[15,127])
        # Switch tracks through the physical TRK modifier and a trig.
        hold(16); tap(26); release(16)
        assert m.read(0x42431a6c,1)==b'\x01'
        assert not m.long(layout['smp_fb_quick']) and not m.long(layout['smp_fb_open'])
        assert (43,1) not in s.now() or all(x==65535 for x in s.now()[(43,1)])
        hold(16); tap(25); release(16)
        assert m.read(0x42431a6c,1)==b'\x00'
        closed('20-context-change-cancelled',[14,127])
        tap(3); tap(14)
        closed('21-down-on-filter',[14,127])
        report['restored_trig_playback']=playback_check(m,s,base)
        assert len(m.m.faults)==initial_faults
        return
    if args.case=='short':
        release(26)
        closed=capture('99-trig-release',[3,None])
        assert closed['open']==closed['lock_picker']==0
        assert all(m.read(pattern+i,1)[0]==placed[i] for i in note_bytes),'quick release removed edited note'
        report['restored_trig_playback']=playback_check(m,s,base)
        tap(26)  # An unedited, ordinary tap still removes an existing trig and its lock.
        # Step 2's trig-enable bit is bit zero of its stock word. Toggling
        # a note off preserves its pitch and velocity bytes for the next tap.
        assert not (int.from_bytes(prior[2:4],'big')&1) and (int.from_bytes(placed[2:4],'big')&1)
        assert not (m.word(pattern+2)&1),'plain tap did not toggle the trig'
        assert (43,0) not in s.now() or s.now()[(43,0)][1]==0xffff
        tap(19)  # Outside GRID RECORDING a playing-key hold must not start the held step editor.
        assert not (s.call(0x40055cca,m.long(0x446478c8))&255)
        previous=s.now()
        stock_d=[]
        def dispatched(uc,address,size,user):
            stack=uc.reg_read(K.UC_M68K_REG_A7)
            event=m.long(stack+8)
            if m.long(event+12)==4:
                stock_d.append(m.long(event+16))
        m.uc.hook_add(UC_HOOK_CODE,dispatched,begin=0x4002c55c,end=0x4002c55c)
        hold(25)
        turn(3)
        assert stock_d,'ordinary D was swallowed outside grid recording'
        assert s.now()==previous and not m.long(layout['smp_lst_lock']),'locked in normal play'
        release(25)
        report['controls']={'unchanged_note_on_quick_release':True,'plain_tap_removes_note':True,
                            'normal_play_stock_D':stock_d,'normal_play_unchanged_lock_table':s.now()==previous}
        assert report['controls']['normal_play_unchanged_lock_table']
        assert len(m.m.faults)==initial_faults
        return
    turn()
    capture('01c-third-detent-selects-five',[5,second],5)
    if args.case in ('single','short'):
        for label,button,value in [('02-down-six',14,6),('03-down-seven',14,7),('04-up-six',11,6),('05-up-five',11,5)]:
            tap(button)
            capture(label,[value,None],value)
    if args.case=='multi':
        hold(34)
        for label,button,v0,v1 in [('02-down-both',14,6,127),('03-down-at-upper-limit',14,7,127),
                                  ('04-up-both',11,6,126),('05-up-again',11,5,125)]:
            tap(button)
            datum=capture(label,[v0,v1],v0)
            assert datum['held']==[1,1]
        release(34)
        release(26)
        # Reset only initial conditions between independent boundary scenarios.
        assert s.set_stock(43,1,1<<8) and s.set_stock(43,9,0)
        hold(26)
        turn(1)
        capture('06-reopen-at-one',[1,0],1)
        hold(34)
        tap(11)
        capture('07-up-at-lower-limit',[0,0],0)
        tap(11)
        capture('08-up-while-both-zero',[0,0],0)
        tap(14)
        capture('09-down-from-zero',[1,1],1)
        release(34)
        release(26)
        # An existing lock adjacent to an empty sample and a held, previously unlocked step.
        assert s.set_stock(43,1,12<<8)
        s.call(0x40037d22,0,sm.SAMP_REC,9)
        assert s.now()[(43,0)][9]==0xffff
        hold(26)
        turn(1)
        capture('10-reopen-at-twelve',[12,None],12)
        hold(34)
        tap(14)
        capture('11-sparse-and-create-from-base',[13,4],13)
        tap(11)
        capture('12-return-from-sparse',[12,3],12)
        release(34)
    if args.case=='repeat':
        hold(14)
        capture('02-held-down-initial',[6,None],6)
        # Restore the device's 1500-Hz audio clock between UI iterations. The UI-only snapshot
        # leaves it stopped; no sample, key, lock or selection state is changed by the fixture.
        for _ in range(30):
            a=0x4058e8d4
            m.write(a,struct.pack('>I',(m.long(a)+50)&0xffffffff))
            tick(1_000_000)
        repeated=capture('03-held-down-after-one-second')
        repeats=sum(1 for item in events if item['code']==14 and item['flags'] & 9==9 and not item['flags'] & 16)
        assert repeats>=1 and repeated['stored'][0]==min(127,6+repeats)<<8,('one discrete slot per actual stock repeat',repeats,repeated)
        assert repeated['drawn_number']==f"{repeated['stored'][0]>>8:03}",('repeated selected row',repeated)
        report['stock_repeats_observed']=repeats
        release(14)
        after=capture('04-down-released')
        assert after['stored']==repeated['stored']
    before=read()
    release(26)
    closed=capture('99-trig-release')
    assert closed['open']==closed['lock_picker']==0 and closed['stored']==before['stored'],('close/retain',closed)
    report['restored_trig_playback']=playback_check(m,s,base)
    assert len(m.m.faults)==initial_faults,('faults',m.m.faults)
    report['faults_added']=len(m.m.faults)-initial_faults


if __name__=='__main__':
    args=parameters()
    args.out=args.out.resolve()
    args.out.mkdir(exist_ok=True,parents=True)
    import copy
    requested=('short','choices','multi','single','repeat','boundary') if args.case=='all' else (args.case,)
    failures=[]
    machines = MACHINES if args.machine == 'all' else (args.machine,)
    for machine in machines:
        cases = [(case,args.page) for case in requested] if len(machines) == 1 or machine == 'ONESHOT' else [('single',args.page)]
        if len(machines)>1 and args.page==1:
            cases.append(('single',2))
        for name,page in cases:
            case=copy.copy(args)
            case.case=name
            case.machine=machine
            case.page=page
            case.out=args.out / machine / f"src{page}"
            case.out.mkdir(parents=True,exist_ok=True)
            report=dict(id='held-SAMP',case=name,machine=machine,page=page,passed=False,rows=[])
            try:
                run(case,report)
                report['passed']=True
            except Exception as e:
                report['error']=str(e)
                failures.append((machine,page,name,str(e)))
            finally:
                (case.out/(name+'.json')).write_text(json.dumps(report,indent=2)+'\n')
    if failures:
        raise SystemExit('FAIL held SAMP '+repr(failures))
    print('PASS held SAMP '+', '.join(machines))

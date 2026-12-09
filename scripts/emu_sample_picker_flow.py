"""Drive a sample-track picker, assignment and cancellation through the real panel."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
from types import SimpleNamespace

from emulib.picker_pixels import check_picker_artwork
from emu_slides_paths import Paths, key
from emu_drive_nest import lent, LDATA, LRAM
from emu_waverider_menu import BLK_READ, BLK_WRITE, BLK_READY, BLK_SECTORS, STORE_SECTOR
from emu_v0647_locks import prepare
from dnfw.sampler import machines as sm

SAMPLES = ('BD Palak', 'SD Stonk', 'MT Puff', 'CP Tekniklap', 'PC Trunk',
           'Rim', 'Tamb', 'HH Open', 'Ride', 'Clap', 'Stab', 'Bass')


def project(m, layout):
    """Build the same slot names shown in the short recording before applying input."""
    directory = bytearray(4096)
    struct.pack_into('<II', directory, 0, 0x31504d53, len(SAMPLES))
    meta = bytearray(sm.META_BYTES)
    struct.pack_into('<III', meta, 0, sm.META_MAGIC, 1, 0)
    for k in range(128):
        offset = 12 + sm.META_FOLDERS * sm.META_FOLDER_BYTES + k * sm.META_SLOT_BYTES
        meta[offset] = 255
        if k < len(SAMPLES):
            name = SAMPLES[k].encode()
            struct.pack_into('<IIfI', directory, 8 + 16*k, 0x84001000 + 0x40000*k, 48000, 1., 1)
            directory[0x808 + 8*k:0x808 + 8*k + min(len(name),7)] = name[:7].upper()
            meta[offset+4:offset+4+len(name)] = name
    m.write(sm.MIRROR, bytes(directory))
    m.write(sm.MIRROR+0x80000, bytes(meta))
    for name in ('smp_dir_ok','smp_meta_ok'):
        m.write(layout[name], struct.pack('>I',1))


def drive(m, layout, state):
    """Attach a sector-backed fixture to the stock block-device boundary."""
    import zlib
    from unicorn import UC_HOOK_CODE, m68k_const as K
    disk={}
    reads=[]
    def io(uc, address, size, unused):
        sp=uc.reg_read(K.UC_M68K_REG_A7)
        first, n, buf=struct.unpack('>III',m.read(sp+4,12))
        assert n%512==0 and n<=0x20000,(first,n,hex(buf))
        if not n:
            return
        if address==BLK_READ:
            reads.append(first)
            m.write(buf,b''.join(disk.get(first+i,bytes(512)) for i in range(n//512)))
        else:
            data=m.read(buf,n)
            for i in range(n//512):
                disk[first+i]=data[i*512:(i+1)*512]
    for va in (BLK_READ,BLK_WRITE):
        m.write(va,bytes.fromhex('70004e75'))
        m.uc.hook_add(UC_HOOK_CODE,io,begin=va,end=va)
    m.write(BLK_READY,struct.pack('>I',1))
    m.write(BLK_SECTORS,struct.pack('>I',0x3a00000))
    folder=bytearray(64*32)
    folder[:8]=b'INCOMING'
    m.write(LRAM+0x200+2048*64,bytes(folder))
    for i,(name,count) in enumerate(((SAMPLES[6],48000),('NEW LOOP',128),('FILL SLOT',192), ('SKIP ME',64), ('BATCH TWO',256))):
        # Slot A007 is already assigned, for resolving its original +Drive path.
        sec=LDATA+256*i
        data=(bytes((17+i,61-i))*count)
        checksum=zlib.adler32(data)&0xffffffff
        row=bytearray(lent(sec,count,0,name))
        struct.pack_into('<I',row,16,checksum)
        struct.pack_into('<I',row,60,(zlib.adler32(row[:60])&0xffffffff)^0x4c494245)
        m.write(LRAM+0x200+64*i,bytes(row))
        raw=data+bytes((-len(data))%512)
        for off in range(0,len(raw),512):
            disk[sec+off//512]=raw[off:off+512]
        if i==0:
            addr=0x84001000+0x40000*6
            identity=checksum^(addr*0x9e3779b1&0xffffffff)
            m.write(sm.MIRROR+sm.LIBID_OFFSET+4*6,struct.pack('<I',identity or 1))
    m.write(layout['smp_lib_state'],struct.pack('>I',2))
    m.write(layout['smp_booted'],struct.pack('>I',2))
    state.call(layout['smp_lib_refresh'])
    return disk, reads


def drain_sample_transport(machine, layout, state):
    """Clock the real ColdFire audio ISR and the existing link16 peer until every
    queued load and its checksum-verified DSP publication has completed."""
    from dnfw.sampler import live
    from emu_waverider_menu import ISR, ISR_RTE, sample_link_peer
    def audio_isr():
        state.call(ISR, until=ISR_RTE)
    pool, dsp, _, status, period = sample_link_peer(machine, audio_isr, 'panel', live, sm)
    status()
    for count in range(4000):
        period()
        state.call(layout['smp_boot'])
        if not state.call(layout['smp_lib_pending']) and machine.long(layout['smp_lstate']) in (0,4):
            # A finished pool write schedules its own audio transfer on the
            # next poll. Wait for its PCM and entry publication as well.
            if state.call(layout['smp_lib_pending']) == 0:
                state.call(layout['smp_boot'])
                if machine.long(layout['smp_lstate']) in (0,4) and dsp['cmds']:
                    return pool, count + 1
    raise AssertionError(('sample transfer did not finish', state.call(layout['smp_lib_pending']),
                          machine.long(layout['smp_lstate']), dsp['cmds'][-5:]))


def run(args, layout, *, empty=False):
    out = args.out / ("picker-empty" if empty else "picker-flow")
    out.mkdir(parents=True, exist_ok=True)
    m, p = prepare(SimpleNamespace(stock=args.stock, main=args.main, snapshot=args.snapshot, png_dir=out))
    state = Paths(m,p,layout,lambda *unused: None,{})
    faults = len(m.m.faults)
    owner = state.call(0x4018a97a)
    state.call(layout['smp_machine_commit'],owner+0xf4,0,sm.TYPE_OF['ONESHOT'],1,1)
    project(m,layout)
    disk,reads=drive(m,layout,state)
    old_entries=bytes(m.read(sm.MIRROR+8,len(SAMPLES)*16))
    base = m.long(0x800052a0)+52+20+2*43
    m.write(base, struct.pack('>H',(7 if empty else 1) << 8))
    m.flush()
    p.settle(5_000_000)
    p.tap(key(3),after=6_000_000)
    p.tap(key(2),after=6_000_000)
    main_sha=hashlib.sha256(args.main.read_bytes()).hexdigest()
    trace=[]
    index=0
    panel_changes=[]
    panel_timeline=[]
    inputs=[]
    # Decode actual OLED digits with the native row font. Looking up each
    # number in this table is independent of the renderer or parameter state.
    widths,offs,chars=struct.unpack('>III',m.read(0x402941d0+8,12))
    digits={}
    for number in range(128):
        cursor=0
        columns=bytearray(12)
        for glyph in f'{number:03}':
            code=ord(glyph)
            width=m.read(widths+code,1)[0]
            offset=m.word(offs+code*2)
            columns[cursor:cursor+width]=m.read(chars+offset,width)
            cursor+=width+1
        digits[bytes(c & 0x7c for c in columns)] = number
    from emu.panel import lit
    from PIL import Image

    def record_new():
        nonlocal index
        for frame in p.capture.frames[index:]:
            raw=bytes(frame)
            if not panel_changes or panel_changes[-1]['digest'] != hashlib.sha256(raw).hexdigest():
                pts=lit(raw)
                pix=Image.new('1',(128,64))
                pix.putdata([int((x,y) in pts) for y in range(64) for x in range(128)])
                idx=len(panel_changes)
                target=out/f'frame-{idx:04}.png'
                pix.save(target)
                panel_changes.append(dict(index=index,digest=hashlib.sha256(raw).hexdigest(),screen=target.name))
            panel_timeline.append(panel_changes[-1]["screen"])
            index+=1

    def step(tag,action=None):
        before=p.frames()
        ran=0
        start=m.long(0x4058e8d4)
        if action:
            typ,v=action
            if typ=='knob':
                m.pc=p.panelin.encoder(p.receiver,p.profile,3,v)
                ran=p.settle(3_000_000)
            elif typ=='knob-a':
                # The UART feeds PIT2's encoder accumulator. Observe the real
                # queue item before treating time spent awaiting it as a turn.
                from unicorn import UC_HOOK_CODE, m68k_const as K
                entry=m.long(0x4002f180)
                received=entry+m.read(entry,256).index(bytes.fromhex('4eb940001928'))+6
                turns=[]
                def on_receive(uc, address, size, user):
                    item=uc.reg_read(K.UC_M68K_REG_D0)
                    if item and m.read(item,1)==b'\x01':
                        turns.append(struct.unpack('>Ib',m.read(item+4,5)))
                hook=m.uc.hook_add(UC_HOOK_CODE,on_receive,begin=received,end=received)
                m.flush()
                if p.receiver is m.m:
                    p.use_uart_priority()
                m.pc=p.panelin.encoder(p.receiver,p.profile,0,v)
                try:
                    for _ in range(45):
                        ran+=p.settle(1_000_000)
                        if turns:
                            break
                    assert turns==[(1,v)], f'A detent missing from stock queue: {turns}'
                finally:
                    m.uc.hook_del(hook)
                ran+=p.settle(2_000_000)
            elif typ=='audio-ticks':
                from emu_waverider_menu import ISR, ISR_RTE
                for _ in range(v):
                    state.call(ISR, until=ISR_RTE)
                ran=p.settle(3_000_000)
            elif typ=='panel-ticks':
                wheel=0x466758b0
                previous=m.long(wheel)
                for _ in range(45):
                    ran+=p.settle(1_000_000)
                    if ((m.long(wheel)-previous) & 0xffffffff) >= v:
                        break
                else:
                    raise AssertionError('stock panel timer did not advance')
            elif typ=='hold':
                ran=p.hold(key(v),18_000_000)
            elif typ=='press':
                ran=p.hold(key(v),2_000_000)
            elif typ=='release':
                ran=p.let_go(key(v),3_000_000)
            else:
                ran=p.hold(key(v),2_000_000)
                ran+=p.let_go(key(v),3_000_000)
        record_new()
        shot=Path(p.screen(tag))
        screen_open=m.long(layout['smp_lst_open']) and not m.long(layout['smp_fb_open'])
        highlighted=[]
        if screen_open:
            cells=lit(p.capture.last)
            highlighted=[r for r in range(6) if (122,23+7*r) in cells]
        visible={}
        if screen_open and len(highlighted)==1:
            for r in range(6):
                inverted=r==highlighted[0]
                cols=bytes(sum(1<<bit for bit in range(2,7)
                           if ((48+x,22+7*r+bit) in cells) != inverted) for x in range(12))
                visible[r]=digits.get(cols)
        row=dict(tag=tag,action=action,base=m.word(base)>>8,
                 selected=visible.get(highlighted[0]) if len(highlighted)==1 else None,
                 first_visible=visible.get(0) if screen_open else None,
                 quick=m.long(layout['smp_fb_quick']) if 'smp_fb_quick' in layout else 0,
                 folder=m.long(layout['smp_fb_folder']),loaded=m.long(layout['smp_lp_done']),
                 auto=m.long(layout['smp_fb_auto_preview']),action_cursor=m.long(layout['smp_fb_mcur']),
                 pool_count=struct.unpack('<I',m.read(sm.MIRROR+4,4))[0],
                 opened=m.long(layout['smp_lst_open']),locked=m.long(layout['smp_lst_lock']),
                 browser=m.long(layout['smp_fb_open']),menu=m.long(layout['smp_fb_menu']),
                 cursor=m.long(layout['smp_fb_cur']),store=m.long(layout['smp_fb_store']),
                 commands=m.long(layout['smp_cmds']),
                 settled_instructions=ran,
                 start_panel_frame=before,end_panel_frame=p.frames(),start_tick=start,
                 end_tick=m.long(0x4058e8d4),screen=shot.name)
        if action: inputs.append((before,index,action))
        trace.append(row)
        (out/'trace-partial.json').write_text(json.dumps(dict(main_sha256=main_sha,
            states=trace,directory=list(SAMPLES[:5]),passed=False),indent=2)+'\n')
        print(tag,row['base'],row['opened'],row['browser'],row['store'],row['cursor'],flush=True)
        return row

    manager_checks = {}
    if empty:
        step('40-open-for-empty',('knob',1))
        # 0.648-t8's sample drawer moves a row per four raw counts (smp_page.c
        # smp_src_travel, code 4; kept by the owner, 2026-12-08). Twenty counts are
        # five rows whatever the carry (0..3): A007 to A012, then A017.
        step('41a-select-a012',('knob',20))
        step('41-select-empty-a017',('knob',20))
        step('42-yes-on-empty',('tap',10))
        step('43-open-incoming',('tap',10))
        step('44-second-file',('tap',14))
        step('45-third-file',('tap',14))
        step('46-fill-requested-slot',('tap',10))
        for _ in range(20):
            if not m.long(layout['smp_fb_open']):
                break
            p.settle(1_000_000)
        step('47-verify-target')
        step('48-open-for-off',('knob',-1))
        # The panel processor clamps a single encoder packet to 30 counts. At four
        # counts a row (0.648-t8), two packets of 30 are fifteen rows whatever the
        # carry: A017 to A002; eight more counts are two rows: OFF.
        step('49b-turn-toward-a002',('knob',-30))
        step('49a-turn-to-a002',('knob',-30))
        step('49-select-off',('knob',-8))
        step('50-confirm-off',('tap',10))
        step('51-open-at-off',('knob',1))
        step('52-func',('press',17))
        step('53-func-yes-at-off',('tap',10))
        step('54-release-off',('release',17))
    else:
        step('00-a001')
        step('01-open-current',('knob',1))
        step('02-down',('tap',14))
        step('03-down',('knob',1))
        step('04-up',('knob',-1))
        step('05-up',('tap',11))
        step('06-off',('tap',11))
        step('07-no-restore',('tap',12))
        step('08-encoder',('knob',1))
        for i in range(7):
            step(f'09-scroll-{i}',('tap',14))
        step('10-back-one',('tap',11))
        step('11-yes-commit',('tap',10))
        step('12-reopen',('knob',-1))
        step('12a-highlight-a008',('tap',14))
        step('13-func',('press',17))
        step('14-func-yes',('tap',10))
        step('15-func-up',('release',17))
        step('16-exit-manager',('tap',12))
        step('19-reopen',('knob',1))
        for i in range(6):
            step(f'20-select-empty-{i}',('tap',14))
        step('21-empty-quick',('tap',10))
        step('21a-short-root-no',('tap',12))
        step('21b-reopen',('knob',1))
        for i in range(6):
            step(f'21c-select-empty-{i}',('tap',14))
        step('21d-quick',('tap',10))
        step('22-incoming',('tap',10))
        step('22a-quick-a',('tap',41))
        step('30a-quick-actions',('tap',15))
        step('30b-preview-selected',('tap',14))
        step('30c-file-preview',('tap',10))
        step('30d-quick-actions',('tap',15))
        step('30e-preview',('tap',14))
        step('30f-auto-off',('tap',14))
        step('30g-auto-on',('tap',10))
        step('30h-auto-off',('tap',10))
        step('30i-close-options',('tap',13))
        step('23-next-file',('tap',14))
        step('30j-right-assign',('tap',15))
        step('24-assign-new-file',('tap',10))
        for _ in range(20):
            if not m.long(layout['smp_fb_open']):
                break
            p.settle(1_000_000)
        step('25-loaded-new-file')
        step('26-reopen-new',('knob',1))
        step('27-func',('press',17))
        step('28-open-manager',('tap',10))
        step('29-func-up',('release',17))
        if m.long(layout['smp_fb_cur']):
            step('29a-drive',('tap',11))
        step('29b-enter-drive',('tap',10))
        step('29c-incoming',('tap',10))
        step('29d-mark-tamb',('tap',10))
        step('29e-hover-loop')
        step('29f-right',('tap',15))
        step('29g-load-to-track',('tap',14))
        step('31-assign-existing',('tap',10))
        step('32-leave-incoming',('tap',12))
        step('33-stores',('tap',12))
        step('34-exit-manager',('tap',12))
        step('35-open-for-empty',('knob',1))
        for i in range(7):
            step(f'36-select-empty-{i}',('tap',14))
        step('37-empty-quick',('tap',10))
        step('37a-hold-no-manager',('hold',12))
        step('38-release-no-manager',('release',12))
        if 'smp_fb_bank_view' in layout:
            from emulib.sample_manager import check_manager
            manager_checks = check_manager(m, layout, state, step, out, drain_sample_transport)
        step('39-exit-manager',('tap',12))
    report=dict(main_sha256=hashlib.sha256(args.main.read_bytes()).hexdigest(),states=trace,
                directory=list(SAMPLES[:5]),inputs=inputs,panel_states=panel_changes,panel_timeline=panel_timeline,
                drive_reads=reads,faults=len(m.m.faults)-faults)
    wanted=[('00-a001',1,None),('01-open-current',1,0),('02-down',2,0),('03-down',3,0),
            ('04-up',2,0),('05-up',1,0),('06-off',0,0),('07-no-restore',1,None),
            ('08-encoder',1,0),('09-scroll-5',7,2),('09-scroll-6',8,3),('10-back-one',7,3),
            ('11-yes-commit',7,None),('12-reopen',7,2)]
    states = {row['tag']: row for row in trace}

    def matches(label, **expected):
        return all(states[label][field] == value for field, value in expected.items())

    def copied_pcm(pool_index, source_sector, expected_frames):
        address, frames = struct.unpack('<II', m.read(sm.MIRROR + 8 + 16 * pool_index, 8))
        stored_sector = STORE_SECTOR + 1 + (address - 0x84000000) // 512
        return frames == expected_frames and disk.get(stored_sector) == disk[source_sector]

    checks = {}
    if empty:
        checks['YES on a nonzero empty slot opens Quick Assign'] = matches(
            '42-yes-on-empty', quick=1, base=17, folder=0xffffffff)
        checks['empty selection receives its file in the requested slot'] = (
            matches('47-verify-target', base=17, pool_count=17, browser=0)
            and m.read(sm.MIRROR + 8 + 13 * 16, 3 * 16) == bytes(3 * 16)
        )
        checks['requested slot PCM copied into the project pool'] = copied_pcm(16, LDATA + 512, 192)
        checks['OFF closes without requesting a file'] = matches('50-confirm-off', base=0, opened=0, browser=0)
        checks['FUNC+YES on OFF opens the standalone manager'] = matches(
            '54-release-off', base=0, opened=0, quick=0, store=0xffffffff, browser=1)
    else:
        checks = {
            label: matches(label, base=val, selected=val if first is not None else None, first_visible=first)
            for label, val, first in wanted
        }
        checks['FUNC+YES opens standalone SAMPLES and restores the track assignment'] = (
            matches('12a-highlight-a008', base=8, opened=1)
            and matches('15-func-up', quick=0, store=0xffffffff, browser=1, opened=0, base=7)
            and matches('16-exit-manager', browser=0, opened=0, base=7)
        )
        checks['short NO at Quick Assign root restores the track assignment'] = (
            matches('21-empty-quick', quick=1, browser=1, base=13)
            and matches('21a-short-root-no', quick=0, browser=0, opened=0, base=7)
        )
        checks['source file copied and assigned'] = (
            matches('25-loaded-new-file', base=13, pool_count=13, browser=0) and LDATA + 256 in reads
        )
        checks['A click in Quick Assign keeps the file picker and track assignment'] = matches(
            '22a-quick-a', base=13, quick=1, browser=1, cursor=0, menu=0)
        checks['new source resolved'] = state.call(layout['smp_lib_slot_of'],1) == 12
        checks['already loaded marked source reused'] = (
            matches('31-assign-existing', base=7, pool_count=13, browser=1, menu=0, cursor=1)
            and matches('34-exit-manager', base=7, browser=0)
        )
        checks['preview sounded without assigning'] = matches(
            '30c-file-preview', commands=states['30b-preview-selected']['commands'] + 1, base=13, menu=0)
        checks['quick action order and checkbox'] = all(
            matches(label, action_cursor=cursor, auto=enabled)
            for label, cursor, enabled in (('30b-preview-selected', 1, 0), ('30f-auto-off', 2, 0),
                                           ('30g-auto-on', 2, 1), ('30h-auto-off', 2, 0))
        )
        checks['long NO reaches standalone SAMPLES'] = matches('38-release-no-manager', quick=0, store=0xffffffff, browser=1)
        checks['manager NO exits'] = matches('39-exit-manager', browser=0, base=7)

        checks['two nonadjacent marked files copied into separate pool slots'] = (
            copied_pcm(13, LDATA+512, 192) and copied_pcm(14, LDATA+1024, 256)
            and state.call(layout['smp_lib_slot_of'],3) == 0xffffffff
        )
        checks['new audio bytes copied into the project pool'] = copied_pcm(12, LDATA + 256, 128)
        checks.update(check_picker_artwork(out, states, panel_timeline))
    checks['existing project directory entries preserved'] = bytes(m.read(sm.MIRROR+8, len(old_entries))) == old_entries
    checks.update(manager_checks)
    checks['no emulator faults'] = report['faults'] == 0
    report.update(checks=checks,passed=all(checks.values()))
    (out/'trace.json').write_text(json.dumps(report,indent=2)+'\n')
    assert report['passed'],[name for name,passed in checks.items() if not passed]
    return report


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build',type=Path,required=True)
    parser.add_argument('--snapshot',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--layout',type=Path)
    parser.add_argument('--case',choices=['both','track','empty'],default='both')
    a=parser.parse_args()
    a.main=a.build/'section_3_MAIN_OS.bin'
    a.stock=Path(os.environ['DT2_SECTIONS'])/a.main.name
    layout_path=a.layout or a.build/'waverider_layout.json'
    if not layout_path.is_file():
        layout_path=Path(__file__).resolve().parents[1]/'src/dnfw/mods/waverider_code.json'
    layout=json.loads(layout_path.read_text())['layout']
    cases = ('track', 'empty') if a.case == 'both' else (a.case,)
    reports = {}
    failures = {}
    for case in cases:
        try:
            reports[case] = run(a, layout, empty=case == 'empty')
        except Exception as exc:
            failures[case] = f'{type(exc).__name__}: {exc}'
            print(f'{case} failed: {failures[case]}', flush=True)
    if a.case == 'both' and 'track' in reports:
        main = reports['track']
        if 'empty' in reports:
            main['checks'].update(reports['empty']['checks'])
        main['empty_slot_trace'] = '../picker-empty/trace.json'
        main['passed'] = not failures and all(main['checks'].values())
        (a.out/'picker-flow'/'trace.json').write_text(json.dumps(main, indent=2)+'\n')
    if failures:
        raise SystemExit(f'FAIL sample picker {failures}')

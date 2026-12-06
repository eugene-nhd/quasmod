"""Run the installed native D CUT lock eligibility scans and copy loops."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct
from types import SimpleNamespace

BASE=0x40000400
TABLE_SIZE=24304
COUNT=22256
SITES={
    'recount':(0x4003cebc,0x4003cec2,0x4003cec4,'4a701a026d02'),
    'track_copy':(0x4003d618,0x4003d61e,0x4003d632,'35827a026d14'),
    'page_paste':(0x400527ee,0x400527f4,0x4005280a,'3b8218026d16'),
    'page_merge':(0x4005343e,0x40053444,0x4005345a,'398218026d16'),
    'track_paste':(0x40053a72,0x40053a78,0x40053a8e,'398198026d16'),
}

def assigned(slot,track,raw):
    return raw<0x8000 or (slot==78 and track<16 and raw<=0xfe00)


def run_lock_eligibility(m,layout,stock):
    from unicorn import m68k_const as K, UC_HOOK_CODE
    from emulib import bounded
    uc=m.uc
    regs={n:getattr(K,'UC_M68K_REG_'+n) for n in [*(f'D{i}' for i in range(8)),*(f'A{i}' for i in range(8)),'SR','PC']}
    saved={n:uc.reg_read(r) for n,r in regs.items()}
    installed={k:m.read(row[0],6) for k,row in SITES.items()}
    for kind,(start,keep,skip,raw) in SITES.items():
        assert stock[start-BASE:start-BASE+6]==bytes.fromhex(raw)
        assert installed[kind][:2]==bytes.fromhex('4ef9'),(kind,'missing lock-count hook')
    pool=m.alloc(TABLE_SIZE); src=m.alloc(TABLE_SIZE)
    obj=m.alloc(128); dstobj=m.alloc(16); vtable=m.alloc(64); getter=m.alloc(16)
    stack=0x46a1fe00; stop=0x46a20400
    cases=parity=hp=loop_cases=recount_cases=0
    def word(ad,v):m.write(ad,struct.pack('>H',v&65535))
    def long(ad,v):m.write(ad,struct.pack('>I',v&0xffffffff))
    def patch(kind,native):
        start,_,_,raw=SITES[kind]
        m.write(start,bytes.fromhex(raw) if native else installed[kind]);m.flush()
    def run(start,end,values,returning=False):
        initial={n:0x12300000+0x101*i for i,n in enumerate(regs) if n[0] in 'DA'}
        initial.update(A7=stack,SR=0x2010)
        initial.update(values)
        for n,v in initial.items():uc.reg_write(regs[n],v&0xffffffff)
        bounded.run(uc,m.m,start,end,2_000_000)
        result={n:uc.reg_read(r) for n,r in regs.items()}
        assert result['A7']==initial['A7']+(4 if returning else 0),('unbalanced stack',hex(start),result['A7'],initial['A7'])
        return result
    def leaf(kind,slot,track,raw,step,extend,native=False):
        start,keep,skip,_=SITES[kind]
        patch(kind,native)
        lane_index=7; lane=pool+258*lane_index
        m.write(lane,bytes((slot,track))+bytes(256));word(lane+2+2*step,raw)
        values={'SR':0x2000|extend,'D2':raw,'D3':step&~15,'D5':lane+2*(step&~15),'D6':lane+2*(step&~15)}
        if kind=='recount':values.update(A0=pool,A3=258*lane_index,D1=129*lane_index+step,D2=lane_index,D5=step)
        elif kind=='track_copy':values.update(A2=pool,D7=129*lane_index+step,A1=step)
        elif kind=='page_paste':values.update(A5=lane+2*(step&~15),D1=2*(step&15))
        elif kind=='page_merge':values.update(A4=lane+2*(step&~15),D1=2*(step&15))
        else:values.update(A4=lane,A1=2*step,D1=raw)
        hook=uc.hook_add(UC_HOOK_CODE,lambda u,a,s,c:u.emu_stop(),begin=keep,end=keep)
        m.flush()
        try:r=run(start,skip,values)
        finally:uc.hook_del(hook);m.flush()
        assert r['PC'] in (keep,skip),(kind,hex(r['PC']))
        assert m.word(lane+2+2*step)==raw,(kind,'raw lock mutated')
        return r
    try:
        for kind in SITES:
            for slot in (68,77,78,79):
                for track in (0,15,16,32,47,255):
                    for raw in (0,0x1800,0x7f00,0x7fff,0x8000,0x8200,0xfe00,0xfe01,0xfffe,0xffff):
                        for step in (0,15,16,127):
                            for extend in (0,16):
                                actual=leaf(kind,slot,track,raw,step,extend)
                                original=leaf(kind,slot,track,raw,step,extend,True)
                                keep,skip=SITES[kind][1:3]
                                assert actual['PC']==(keep if assigned(slot,track,raw) else skip),(kind,slot,track,raw,step)
                                assert {k:v for k,v in actual.items() if k!='PC'}=={k:v for k,v in original.items() if k!='PC'},('register/CCR change',kind,slot,track,raw,step,actual,original)
                                if actual['PC']==original['PC']:parity+=1
                                else:hp+=1
                                cases+=1
        for kind in SITES:patch(kind,False)
        # Full 80-lane recount, including mixed LP/HP/extended records. The
        # object's actual virtual getter returns this disposable native pool.
        long(obj,vtable);long(vtable+40,getter)
        m.write(getter,bytes.fromhex('203c')+struct.pack('>I',pool)+bytes.fromhex('4e75'))
        m.flush()
        for step in (0,15,16,127):
            m.write(pool,b'\xff'*TABLE_SIZE);m.write(pool+COUNT,bytes(2048))
            lanes=[(78,0,0x8000),(78,0,0xfe00),(77,0,0x1800),(78,15,0x8200),(79,15,0x7f00),
                   (78,32,0x8200),(78,47,0xfe00),(78,0,0xffff),(78,0,0xfe01),(68,0,0x8000)]
            for i,(slot,track,raw) in enumerate(lanes):
                m.write(pool+258*i,bytes((slot,track)));word(pool+258*i+2+2*step,raw)
            for track in (0,15):
                m.write(stack,struct.pack('>4I',stop,obj,track,step))
                result=run(0x4003ce3c,stop,{},returning=True)
                # Native RTS consumes the return address (run checks equal
                # stack below only for inline bodies, so handle call separately).
                assert result['PC']==stop
                expected=sum((tr&~32)==track and assigned(slot,tr,raw) for slot,tr,raw in lanes)
                assert m.read(pool+COUNT+128*track+step,1)[0]==expected
                recount_cases+=1
        # Native entire copy loops: raw words and derived step counts must
        # agree at first/last steps; the stock controls retain every byte.
        raws=(0xffff,0,0x7f00,0x8000,0xfe00,0xfe01,0xfffe,0x1800)
        for kind in ('track_copy','page_paste','page_merge','track_paste'):
            for slot,track in ((78,0),(78,15),(77,0),(68,15),(78,32)):
                for first in ((0,112) if kind.startswith('page_') else (0,)):
                    n=16 if kind.startswith('page_') else 128
                    m.write(pool,b'\xff'*TABLE_SIZE);m.write(pool+COUNT,bytes(2048))
                    m.write(src,b'\xff'*TABLE_SIZE)
                    lane=pool+258*7;source=src+258*3
                    m.write(lane,bytes((slot,track)));m.write(source,bytes((slot,track)))
                    values=[raws[(i+3)%len(raws)] for i in range(128)]
                    for i,v in enumerate(values):word(source+2+2*i,v)
                    long(obj,src);long(obj+4,dstobj);long(dstobj,pool);long(obj+60,track&15)
                    if kind=='track_copy':
                        start,end=0x4003d604,0x4003d63c
                        rv=dict(A0=obj,A1=0,D0=129*7,D5=129*3,D6=128*(track&15))
                    elif kind=='page_paste':
                        start,end=0x400527e6,0x40052814
                        rv=dict(A0=first,A2=obj,A3=pool,D1=0,D3=first,D5=source+2*first,D6=lane+2*first)
                    elif kind=='page_merge':
                        start,end=0x40053438,0x40053464
                        rv=dict(A0=first,A2=obj,A3=pool,A5=source+2*first,D1=0,D3=first,D5=lane+2*first)
                    else:
                        start,end=0x40053a6e,0x40053a9a
                        rv=dict(A1=0,A2=obj,A4=lane,D0=0,D2=pool,D3=source)
                    result=run(start,end,rv)
                    assert result['PC']==end,(kind,hex(result['PC']))
                    expected=[values[i] if first<=i<first+n else 0xffff for i in range(128)]
                    assert list(struct.unpack('>128H',m.read(lane+2,256)))==expected,(kind,'copy words')
                    counts=list(m.read(pool+COUNT+128*(track&15),128))
                    assert counts==[int(first<=i<first+n and assigned(slot,track,values[i])) for i in range(128)],(kind,slot,track,first,counts)
                    loop_cases+=1
    finally:
        for kind,row in SITES.items():m.write(row[0],installed[kind])
        for n,v in saved.items():uc.reg_write(regs[n],v)
        m.pc=saved['PC'];m.flush()
    assert not m.m.faults,m.m.faults
    return dict(ok=True,cases=cases,stock_register_parity=parity,high_half_cases=hp,recount_cases=recount_cases,copy_loop_cases=loop_cases,faults=0)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('stock','main','snapshot','layout','out'):p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    from emu_v0647_locks import prepare
    m,_=prepare(SimpleNamespace(stock=a.stock,main=a.main,snapshot=a.snapshot,png_dir=a.out))
    lay=json.loads(a.layout.read_text());lay=lay.get('layout',lay)
    report=run_lock_eligibility(m,lay,a.stock.read_bytes())
    report['main_sha256']=hashlib.sha256(a.main.read_bytes()).hexdigest()
    (a.out/'locks.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
if __name__=='__main__':main()

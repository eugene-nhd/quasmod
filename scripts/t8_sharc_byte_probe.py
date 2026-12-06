"""Native sixteen-voice byte gate propagation and bounded SIMD exclusions."""
from __future__ import annotations
import hashlib,json,pathlib,random

OPCODES={0x1c9abd:0x413e96b00000,0x1c9ac3:0x48be96b00000,0x1c9ac6:0x487e96b00000,
         0x1c9ac9:0x417e01300000,0x1c9acc:0x60be81300000,0x1c9acf:0x50fe96b00000}
BASE=0x254b94

def run_probes(H,stock,dk,snapshot,machine,fixture_class):
    import t8_sharc_fixture as module
    image=H.R.Image(dk,stock);C=H.fx.Const
    for pc,raw in OPCODES.items():assert dk.st.decode_at(image.memory,None,pc).raw==raw
    cases=[[0]*16,[1]*16]+[[int(i==v) for i in range(16)] for v in range(16)]
    rng=random.Random(83423)
    cases += [[rng.randrange(256) for i in range(16)] for _ in range(8)]
    def run(values,corrected=True,scalar=False):
        with fixture_class() as fix:
            original=module.gate_byte_post
            if not corrected:module.gate_byte_post=lambda *a:None
            try:
                init=H.R.init_on(snapshot,machine,image,warm=True)
                r=init.fresh_call(0x1c9aaf,regs={'I0':BASE,'M5':0,'M13':0,'M14':0x5a,'L0':0,'L4':0,'MODE1':0,'S2':0x79},return_address=0x123456)
                for k in range(-4,100):H.fx._dm_write(r.state,BASE+k,1,C(0xa5))
                for k,v in enumerate(values):H.fx._dm_write(r.state,BASE+k,1,C(v))
                def off(rr):rr.state.uregs[H.fx.UREG_CODES['MODE1']]=C(0)
                result=H.fx.run(r,1000,H.R.fixups({0x1c9aba:off} if scalar else {}),stop_at=[0x1c9ad5])
                assert result[0]=='stop' and r.state.pc_sw==0x1c9ad5,result
                return {'bytes':[H.fx._dm_read(r.state,BASE+k,1).value for k in range(-4,100)],
                        'registers':dict(r.state.uregs),'special':dict(r.state.special),'steps':result[2],
                        'corrections':sum(v for k,v in fix.counts.items() if k.startswith('gate_byte_'))}
            finally:module.gate_byte_post=original
    rows=[]
    for index,values in enumerate(cases):
        old,new=run(values,False),run(values)
        expected=[0xa5]*104
        for offset in (0,32,64,80):expected[4+offset:4+offset+16]=[0]*16
        expected[20:36]=values
        assert new['bytes']==expected,(index,new['bytes'],expected)
        expected_old=expected[:]
        for offset in (0,16,32,64,80):
            for k in range(1,16,2):expected_old[4+offset+k]=values[k] if offset==0 else 0xa5
        assert old['bytes']==expected_old
        assert new['registers'][82]==C(values[15])
        assert {k:v for k,v in old['registers'].items() if k!=82}=={k:v for k,v in new['registers'].items() if k!=82}
        assert old['special']==new['special'] and old['steps']==new['steps']
        assert new['corrections']==48 and old['corrections']==0
        rows.append({'case':index,'input':values,'expected_bytes':expected,'actual_bytes':new['bytes'],
                     'baseline_bytes':old['bytes'],'steps':new['steps'],'companion_operations':48,
                     'registers_exact_except_loaded_s2':True,'s2':values[15],'special_exact':True})
    old,new=run(cases[-1],False,True),run(cases[-1],True,True)
    assert old==new
    # Exact opcodes are checked before any correction; changing one rejects it.
    import dataclasses,types
    rejects=[]
    with fixture_class():
        for pc,raw in OPCODES.items():
            instruction=dk.st.decode_at(image.memory,None,pc)
            try:module.gate_byte_post(types.SimpleNamespace(state=types.SimpleNamespace(pc_sw=pc)),dataclasses.replace(instruction,raw=raw^1))
            except ValueError:rejects.append(pc)
            else:raise AssertionError('mutated byte opcode accepted')
    return {'schema':1,'stock_section7_sha256':hashlib.sha256(stock).hexdigest(),
            'fixture_sha256':hashlib.sha256(pathlib.Path(module.__file__).read_bytes()).hexdigest(),
            'probe_sha256':hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),
            'snapshot_sha256':hashlib.sha256(pathlib.Path(snapshot).read_bytes()).hexdigest(),
            'native_opcodes':{hex(k):hex(v) for k,v in OPCODES.items()},'rows':rows,
            'scalar_unchanged':True,'changed_opcode_rejections':rejects,
            'checks':{'all16_gates_exact':True,'negative_control_misses_odd_gates':True,
                      'registers_special_index_exact':True,'canaries_exact':True,'scalar_unchanged':True,
                      'changed_opcodes_rejected':True},
            'manual':'https://www.analog.com/media/en/dsp-documentation/processor-manuals/SC58x-2158x-prm.pdf',
            'printed_pages':['7-5','14-22/23','14-33/34'],'firmware_changed':False,'pinned_emulator_changed':False}

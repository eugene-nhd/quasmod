"""Native SHARC input publication and routing-buffer clear contracts.

This runs stock instructions against an explicitly supplied initialized snapshot.
It changes neither firmware nor pinned SDK files. The comparison control keeps
Type4b/FM fixture corrections but excludes the newly bounded native corrections.
Importing this module does not initialize the emulator.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import pathlib
import struct
import sys
import tempfile

CLEAR_BEGIN, CLEAR_END = 0x258f68, 0x259f68
INPUT_TABLE = 0x268a40
INPUT_POINTERS = tuple(range(0x268538, 0x268a38, 128))


def valid_publication(words):
    """The real caller publishes exactly five contiguous stereo input pairs."""
    return isinstance(words,(list,tuple)) and tuple(words)==INPUT_POINTERS


def run_probes(H, stock: bytes, dk, snapshot, machine, fixture_class):
    """Run native contracts and return a JSON-safe receipt; failures raise."""
    import t8_sharc_fixture as fixture_module
    R=H.R
    snapshot=pathlib.Path(snapshot)
    image=R.Image(dk,stock)
    assert getattr(fixture_class,'native_modify_fixture',False)
    base_class=fixture_class.__bases__[0]
    assert not getattr(base_class,'native_modify_fixture',False),'nested native fixture'
    originals=(H.fx.Fixups.raw_modify,H.fx.Fixups.pre,H.fx._dm_write)

    def clear(cls,mode):
        with cls() as fix:
            init=R.init_on(snapshot,machine,image,warm=True)
            runner=init.fresh_call(0x1c1f36,regs={
                'M5':0,'M13':0x5a5a5a5a,'MODE1':0,'R15':0x284800,
                'I6':0x2fff00,'I7':0x2ffef0},return_address=0x123456)
            for k in range(-4,1028):
                H.m2.poke(runner.state,CLEAR_BEGIN+4*k,(0x3f000000+k)&0xffffffff)
            def control(r):
                if mode=='scalar':
                    r.state.uregs[H.fx.UREG_CODES['MODE1']]=H.fx.Const(H.m2.word_reg(r,'MODE1')&~(1<<21))
                elif mode=='nonzero':r.state.uregs[44]=H.fx.Const(0x12345678)
            # Count at the same outer writer boundary as the timing harness.
            # Private G1 Y writes count once even when its overlay is discarded;
            # merging that already-counted effect must not count it again.
            original_write=H.fx._dm_write;write_count=[0];patched=[]
            def counted(st,address,width,value):
                av=address.value if isinstance(address,H.fx.Const) else address
                if isinstance(av,int) and CLEAR_BEGIN<=av<CLEAR_END:
                    assert width==4
                    write_count[0]+=1
                return original_write(st,address,width,value)
            for module in list(sys.modules.values()):
                if getattr(module,'_dm_write',None) is original_write:
                    patched.append(module);module._dm_write=counted
            try:result=H.fx.run(runner,5000,R.fixups({0x1c1f4e:control}),stop_at=[0x1c1f99])
            finally:
                for module in patched:module._dm_write=original_write
            assert result[0]=='stop' and runner.state.pc_sw==0x1c1f99,result
            return {
                'words':H.words(runner.state,CLEAR_BEGIN,1024),
                'canaries':H.words(runner.state,CLEAR_BEGIN-16,4)+H.words(runner.state,CLEAR_END,4),
                'registers':{str(k):str(v) for k,v in runner.state.uregs.items()},
                'special':{str(k):str(v) for k,v in runner.state.special.items()},
                'steps':result[2],'counts':dict(fix.counts),'pc':hex(runner.state.pc_sw),'memory_writes':write_count[0]}

    clear_rows=[]
    expected_canaries=[(0x3f000000+k)&0xffffffff for k in list(range(-4,0))+list(range(1024,1028))]
    for mode in ('simd','scalar','nonzero'):
        old,new=clear(base_class,mode),clear(fixture_class,mode)
        assert old['canaries']==new['canaries']==expected_canaries,mode
        assert old['registers']==new['registers'],mode
        assert old['special']==new['special'],mode
        assert old['steps']==new['steps']==537,mode
        corrections=sum(v for k,v in new['counts'].items() if k.startswith('shared_ureg_clear_'))
        if mode=='simd':
            assert all(x==0 for x in new['words'])
            assert sum(x==0 for x in old['words'])==512
            assert all(x==0 for x in old['words'][::2])
            assert all(x!=0 for x in old['words'][1::2])
            assert corrections==512
            assert new['memory_writes']==1024,new['memory_writes']
        else:assert old['words']==new['words'] and corrections==0,(mode,corrections)
        clear_rows.append({
            'mode':mode,'ok':True,'entry_pc':'0x1c1f36','pc':new['pc'],'steps':new['steps'],
            'zero_words':sum(x==0 for x in new['words']),
            'baseline_zero_words':sum(x==0 for x in old['words']),
            'missing_companion_writes':corrections,'registers_equal':True,'special_equal':True,
            'canaries_equal':True,'canaries':new['canaries'],'counts':new['counts'],
            'memory_writes':new['memory_writes'],'baseline_memory_writes':old['memory_writes']})
    assert (H.fx.Fixups.raw_modify,H.fx.Fixups.pre,H.fx._dm_write)==originals

    conversion=[]
    with fixture_class():
        init=R.init_on(snapshot,machine,image,warm=True)
        pointers=H.words(init.state,INPUT_TABLE,10)
        assert valid_publication(pointers),pointers
        assert tuple(fixture_module.validate_input_pointers(pointers))==INPUT_POINTERS
        expected_all=[]
        for pair in range(5):
            src=0x2c0678 if pair==0 else 0x2c18e8+8*(pair-1)
            dest=0x268538+pair*256
            runner=init.fresh_call(0x1c9d00,regs={
                'R4':src,'R8':src+4,'R12':16,'I6':0x2fff00,
                'I7':0x2ffef0,'MODE1':0x01011800},return_address=0x123456)
            # fresh_call sets the emulator call stack, not the native caller's
            # memory frame. The actual return loads I12=DM(I6-4), jumps I12+M14,
            # then RFRAME restores I6 and I7 from the caller's frame.
            assert H.m2.word_reg(runner,'M14')==1
            H.m2.poke(runner.state,0x2ffefc,0x123455)
            H.m2.poke(runner.state,0x2fff00,0x2fff80)
            H.m2.poke(runner.state,0x2fff04,dest)
            saved={name:runner.state.uregs[H.fx.UREG_CODES[name]] for name in ('I2','I3','I5')}
            expected=[]
            for channel in range(2):
                data=[(-1 if channel else 1)*(0x10000000+pair*0x1000000+j*0x10000) for j in range(32)]
                for j,value in enumerate(data):
                    H.m2.poke(runner.state,src+4*channel+64*j,value&0xffffffff)
                expected.extend(struct.unpack('<I',struct.pack('<f',value/(2**31)))[0] for value in data)
            result=H.fx.run(runner,5000,R.fixups(),stop_at=[0x123456])
            assert result[0]=='stop' and runner.state.pc_sw==0x123456,result
            assert all(runner.state.uregs[H.fx.UREG_CODES[name]]==value for name,value in saved.items())
            assert H.m2.word_reg(runner,'I6')==0x2fff80 and H.m2.word_reg(runner,'I7')==0x2fff00
            got=H.words(runner.state,dest,64)
            assert got==expected,(pair,[(i,hex(a),hex(b)) for i,(a,b) in enumerate(zip(got,expected)) if a!=b][:5])
            conversion.append({'pair':pair,'source':src,'dest':dest,'ok':True,
                               'entry_pc':'0x1c9d00','pc':hex(runner.state.pc_sw),
                               'steps':result[2],'got':got,'expected':expected,'callee_saved_exact':True,'native_frame_restored':True})
            expected_all.extend(expected)
        assert len(expected_all)==len(set(expected_all))==320
        runner=init.fresh_call(0x1c9f8d,regs={
            'I2':INPUT_TABLE,'I5':H.m4.UNPACK_LOCAL,'I6':0x2fff00,
            'I7':0x2ffef0,'M5':0,'MODE1':0x01011800},return_address=0x123456)
        # Poison the local publication first, so stale initialized pointers
        # cannot satisfy a copy which failed to execute.
        for k in range(10):H.m2.poke(runner.state,H.m4.UNPACK_LOCAL+4*k,0)
        result=H.fx.run(runner,1000,R.fixups(),stop_at=[0x1c9fa7])
        assert result[0]=='stop' and runner.state.pc_sw==0x1c9fa7,result
        publication=H.words(runner.state,H.m4.UNPACK_LOCAL,10)
        assert valid_publication(publication),publication
        assert tuple(fixture_module.validate_input_pointers(publication))==INPUT_POINTERS
        publication_steps=result[2]
    assert (H.fx.Fixups.raw_modify,H.fx.Fixups.pre,H.fx._dm_write)==originals

    null_controls=[]
    for index in range(10):
        bad=list(INPUT_POINTERS);bad[index]=0
        assert not valid_publication(bad)
        try:fixture_module.validate_input_pointers(bad)
        except ValueError:pass
        else:raise AssertionError('null pointer accepted at index%d'%index)
        null_controls.append({'null_index':index,'rejected':True})
    assert not valid_publication([0]*10)
    try:fixture_module.validate_input_pointers([0]*10)
    except ValueError:pass
    else:raise AssertionError('all-null publication accepted')
    null_controls.append({'null_index':'all','rejected':True})
    return {
        'schema':1,'stock_section7_sha256':hashlib.sha256(stock).hexdigest(),
        'fixture_sha256':hashlib.sha256(pathlib.Path(fixture_module.__file__).read_bytes()).hexdigest(),
        'probe_sha256':hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),
        'harness_sha256':hashlib.sha256(pathlib.Path(H.__file__).read_bytes()).hexdigest(),
        'snapshot_sha256':hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        'clear_rows':clear_rows,'conversion_rows':conversion,'distinct_input_samples':320,
        'publication':publication,'publication_entry_pc':'0x1c9f8d','publication_pc':'0x1c9fa7',
        'publication_steps':publication_steps,'null_publication_controls':null_controls,
        'checks':{'native_clear_all_words':True,'native_clear_negative_control':True,
                  'clear_registers_exact':True,'clear_canaries_exact':True,
                  'clear_scalar_and_nonzero_unchanged':True,'native_conversion_exact':True,
                  'native_pointer_publication':True,'null_publication_rejected':True,
                  'context_restored':True,'clear_memory_writes_counted_once':True,'native_converter_return':True},
        'firmware_changed':False,'pinned_emulator_changed':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('image','digikit','snapshot','json'):parser.add_argument('--'+name,type=pathlib.Path,required=True)
    args=parser.parse_args()
    here=pathlib.Path(__file__).resolve().parent
    sys.path[:0]=[str(here),str(here.parent/'src')]
    from t8_sharc_fixture import extend_fixture
    import emu_t8_fx_stress as H
    H.fx.bind(str(args.digikit/'tools'));dk=H.m1.Digikit(args.digikit)
    H.R._fast('native-fixture-probes')
    stock=H.m1.dn2_section7(args.image)
    fixture=H.Fixture if getattr(H.Fixture,'native_modify_fixture',False) else extend_fixture(H.Fixture)
    args.json.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.json.parent) as td:
        _,machine=H.R.snapshot_path(dk,stock,pathlib.Path(td))
        report=run_probes(H,stock,dk,args.snapshot,machine,fixture)
    args.json.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'clear_cases':len(report['clear_rows']),'conversion_pairs':len(report['conversion_rows']),
                      'distinct_input_samples':report['distinct_input_samples'],
                      'null_controls':len(report['null_publication_controls']),'checks':report['checks']}))
    return 0

if __name__=='__main__':raise SystemExit(main())

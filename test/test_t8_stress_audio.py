"""The native master is planar: channel statistics cannot mix L and R."""
import ast
import hashlib
import math
from pathlib import Path
import struct
import types


def _stats():
    source=Path(__file__).resolve().parents[1]/'scripts/emu_t8_fx_stress.py'
    tree=ast.parse(source.read_text())
    selected=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in ('stats','master_stats')]
    namespace={'hashlib':hashlib,'math':math,'struct':struct,
               'R':types.SimpleNamespace(f32_of=lambda w:struct.unpack('<f',struct.pack('<I',w))[0])}
    exec(compile(ast.Module(body=selected,type_ignores=[]),str(source),'exec'),namespace)
    return namespace['master_stats']


def test_planar_master_detects_flat_or_silent_right_channel():
    bits=lambda f:struct.unpack('<I',struct.pack('<f',f))[0]
    for right in (0.0,0.693):
        raw=[]
        for block in range(6):
            raw.extend(bits(math.sin((block*32+k)*0.17)*0.2) for k in range(32))
            raw.extend([bits(right)]*32)
        result=_stats()(raw,6)
        assert result['channels'][0]['active_blocks_nonconstant']
        assert result['channels'][0]['ac_rms']>0
        assert not result['channels'][1]['active_blocks_nonconstant']
        assert result['channels'][1]['distinct']==1
        assert result['channels'][1]['ac_rms']==0


# This helper is deliberately stdlib-only; test and gate validation need no SDK.
import importlib.util
import copy
import pytest
_spec = importlib.util.spec_from_file_location('t8_native_clip_test', Path(__file__).resolve().parents[1]/'scripts/t8_native_clip.py')
clip = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(clip)


def _scene():
    inputs=[]
    for block in range(6):
        for channel in range(2):
            for sample in range(32):
                phase=0.11*(block*32+sample)+channel*0.7
                value=(2.0 if channel==0 else -2.0) if block==3 else math.sin(phase)*(1.7 if channel==0 else 1.4)
                inputs.append(clip.bits(value))
    return inputs, [clip.transfer(word) for word in inputs]


def _proof(inputs, outputs):
    code=[{'start_sw':a,'end_sw':b,'bytes':2*(b-a),'sha256':h} for a,b,h in clip.CODE_RANGES]
    return clip.make_report(inputs,outputs,len(inputs)//64,code,len(inputs))


def test_native_captured_words_cover_all_transfer_branches():
    # Independent runtime capture, stock 8FM scene, before CLIP and final output.
    for source, actual in [(0xbfa38cc8,0xbf316873),(0xbf7253a0,0xbf273e2d),
                           (0xbe96744a,0xbe52a2ce),(0x3df16139,0x3da8f741),
                           (0x3f67c60c,0x3f21a854),(0x3f9c5069,0x3f316873)]:
        assert clip.transfer(source)==actual


def test_exact_saturated_blocks_are_explained_and_channels_globally_vary():
    inputs,outputs=_scene();report=_proof(inputs,outputs)
    assert report['ok'] and report['different_words']==0
    assert [(r['block'],r['channel'],r['polarity']) for r in report['constant_active_blocks']]==[(3,0,1),(3,1,-1)]
    assert all(r['justified'] and r['samples']==32 for r in report['constant_active_blocks'])
    clip.validate_report(report,master_sha256=clip.digest(outputs),blocks=6,active_end=6)
    channels=_stats()(outputs,6)['channels']
    assert all(r['distinct']>=16 and r['ac_rms']>1e-8 for r in channels)
    assert all(not r['active_blocks_nonconstant'] for r in channels)


@pytest.mark.parametrize('fault',['wrong_clamp','stale_inputs','interleaved_inputs','unsaturated_flat'])
def test_causal_clip_proof_rejects_wrong_audio_or_layout(fault):
    inputs,outputs=_scene()
    if fault=='wrong_clamp':
        outputs[3*64:4*64]=[clip.bits(0.7)]*32+[clip.bits(-0.7)]*32
    elif fault=='stale_inputs':
        inputs=inputs[64:]+inputs[:64]
    elif fault=='interleaved_inputs':
        inputs=[word for block in range(6) for pair in zip(inputs[block*64:block*64+32],inputs[block*64+32:(block+1)*64]) for word in pair]
    else:
        inputs[3*64:4*64]=[clip.bits(0.1)]*64
        outputs=[clip.transfer(word) for word in inputs]
    assert not _proof(inputs,outputs)['ok']


@pytest.mark.parametrize('value',[0x7f800000,0xff800000,0x7fc00000,None,-1,0x100000000,True])
def test_unknown_or_nonfinite_input_cannot_become_a_clip_proof(value):
    inputs,outputs=_scene();inputs[25]=value
    with pytest.raises(ValueError):_proof(inputs,outputs)


def test_missing_channel_is_rejected_and_global_dc_is_not_audibility():
    inputs,outputs=_scene()
    with pytest.raises(ValueError):_proof(inputs[:-32],outputs[:-32])
    inputs=[clip.bits(2.0)]*384;outputs=[clip.transfer(w) for w in inputs]
    assert _proof(inputs,outputs)['ok'] # Correct native saturation is independently true.
    assert all(r['distinct']==1 and r['ac_rms']==0 for r in _stats()(outputs,6)['channels'])


@pytest.mark.parametrize('fault',['hash','code','constants','source','stale_receipt','channel'])
def test_receipt_edits_cannot_replace_observed_evidence(fault):
    inputs,outputs=_scene();r=_proof(inputs,outputs)
    if fault=='hash':r['expected_sha256']='0'*64
    elif fault=='code':r['native_code'][0]['sha256']='0'*64
    elif fault=='constants':r['constants'][0][1]=0
    elif fault=='source':r['source_sha256']='0'*64
    elif fault=='stale_receipt':r['inputs']=r['inputs'][64:]+r['inputs'][:64]
    else:r['outputs']=r['outputs'][:-32]
    with pytest.raises(ValueError):clip.validate_report(r,master_sha256=clip.digest(outputs),blocks=6,active_end=6)


def test_observer_requires_actual_site_known_constants_and_both_channels():
    class Const:
        def __init__(self,value):self.value=value
    state=types.SimpleNamespace(pc_sw=clip.INPUT_SITES[0][0],uregs={reg:Const(word) for reg,word in clip.CONSTANTS.items()})
    state.uregs[2]=Const(clip.bits(.25))
    capture=clip.Capture([])
    capture.observe(state,0,Const)
    with pytest.raises(ValueError):capture.finish_block()
    state.uregs[2]=None
    with pytest.raises(ValueError):capture.observe(state,0,Const)
    state.uregs[2]=Const(clip.bits(.25));state.uregs[14]=None
    with pytest.raises(ValueError):capture.observe(state,0,Const)
    state.uregs[14]=Const(clip.CONSTANTS[14]);state.pc_sw+=1
    with pytest.raises(ValueError):capture.observe(state,0,Const)
    with pytest.raises(ValueError):clip.verify_code(lambda start,end: bytes(2*(end-start)))

"""Synthetic negative controls for the lightweight gate report validator.

These fixtures do not claim to be hardware/emulator evidence: they verify that
corrupt or incomplete receipts cannot pass merely by keeping their booleans true.
"""
from copy import deepcopy
import importlib.util
from pathlib import Path
import struct

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('t8_amp_validation', ROOT/'scripts/t8_amp_validation.py')
V = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(V)


def synthetic_report():
    expected = dict(section7_sha256='1'*64, build_sha256='2'*64, main_sha256='3'*64,
                    global_frame_sha256='4'*64, stock_sha256='5'*64)
    helper = V.digest(ROOT/'scripts/t8_sharc_fixture.py')
    init = dict(ok=True, instructions=5019618, halt='return without followed call at 0x1c1733',
                accelerated=True, stock_sha256='5'*64, helper_sha256=helper,
                snapshot_sha256='6'*64, i7=0x2ffef0,
                additive_entries={'0x1c47be':3212, '0x1c48e2':6395, '0x1c4a0c':3212},
                semantic_corrections={'type4b_normal':778, **{
                    'raw_corrections_'+pc:n for pc,n in V.INIT_CORRECTIONS.items()}})
    report = dict(ok=True, recipient_voices=[0,1], targets={}, section7_sha256='1'*64,
                  build_identity=dict(compiled_section7={'sha256':'1'*64}, build_section7_sha256='1'*64,
                                      build={'sha256':'2'*64}, main={'sha256':'3'*64},
                                      build_main_sha256='3'*64, stock={'sha256':'5'*64}),
                  global_frame_sha256='4'*64, fixture_sha256=helper,
                  script_sha256=V.digest(ROOT/'scripts/emu_t8_reverb_amp.py'),
                  harness_sha256=V.digest(ROOT/'scripts/emu_t8_fx_stress.py'),
                  snapshot_sha256='6'*64, native_init=init,
                  runtime_inputs=dict(input_pointers=V.POINTERS[:], words_per_block=320,
                                      stream='disconnected zero hardware input', runs=[]))
    loud = struct.unpack('<I', struct.pack('<f', 0.25))[0]
    for t in (0,1):
        cases = {}
        for name in ('automatic','triggered'):
            triggered = name == 'triggered'; n = 35 if triggered else 10
            rows = []
            for b in range(n):
                amp = [5,6,7] if triggered and 6 <= b < 27 else V.FORCED[:]
                silent = triggered and 15 <= b < 18
                raw = [0 if silent else loud]*64
                rows.append(dict(b=b, routed=b>=2 and not(triggered and 27<=b<30),
                                 amp_before=amp[:], amp_in_chain=amp[:],
                                 amp_after_chain=amp[:], amp_after_mix=amp[:],
                                 chain_words=raw[:], effect_words=raw[:], chain_finite=True,
                                 effect_finite=True, chain_peak=0.0 if silent else 0.25,
                                 effect_peak=0.0 if silent else 0.25))
            checks = {'every block captured':True, 'every chain and effect sample finite':True,
                      'route without FX trig opens the carrier':True}
            if triggered:
                checks.update({key:True for key in (
                    'explicit FX trig retains stock envelope through injection',
                    'explicit FX envelope survives the effects pass',
                    'gate-off reaches silence while route stays connected',
                    'next FX trig reopens the carrier',
                    'disconnect and reconnect restores automatic routing')})
            cases[name] = dict(ok=True,run_ok=True,recipient=t,blocks=n,halt=None,
                               instructions=1000*n,rows=rows,checks=checks)
            report['runtime_inputs']['runs'].append(dict(config=f'reverb-recipient-{t}',role=name,
                section7_sha256='1'*64,i7=init['i7'],blocks=n,input_pointer_checks=n,
                input_words_refreshed=320*n,fixed_stack=True))
        report['targets'][str(t)] = dict(ok=True,cases=cases)
    report['cases'] = report['targets']['0']['cases']
    return report, expected


def setpath(report,path,value):
    parent = report
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value


def test_complete_synthetic_receipt():
    report, expected = synthetic_report()
    assert V.validate_report(report,**expected,scripts=ROOT/'scripts')


BASE = ('targets','1','cases','triggered')
@pytest.mark.parametrize('path,value',[
    (BASE+('checks','every block captured'),1), (('recipient_voices',),[False,True]),
    (('ok',),False), (('recipient_voices',),[0]), (('targets','1','ok'),False),
    (BASE+('recipient',),0), (BASE+('run_ok',),False), (BASE+('halt',),'PC0'),
    (BASE+('blocks',),34), (BASE+('instructions',),0), (BASE+('rows',6,'b'),5),
    (BASE+('rows',27,'routed'),True), (BASE+('rows',15,'chain_words'),[0x7fc00000]*64),
    (BASE+('rows',6,'effect_words'),[0x7f800000]*64),
    (BASE+('rows',6,'chain_peak'),999.0), (BASE+('rows',6,'amp_in_chain'),V.FORCED[:]),
    (BASE+('rows',6,'amp_after_mix'),[0,0,0]), (BASE+('rows',31,'amp_in_chain'),[0,0,0]),
    (BASE+('rows',6,'amp_before'),[-1,0,0]),
    (('native_init','instructions'),1), (('native_init','cached'),True),
    (('native_init','semantic_corrections','raw_corrections_0x1c8ca6'),14),
    (('native_init','i7'),0), (('native_init','snapshot_sha256'),'7'*64),
    (('runtime_inputs','runs',3,'blocks'),34),
    (('runtime_inputs','runs',3,'input_words_refreshed'),0),
    (('runtime_inputs','runs',3,'i7'),0x2fff00),
    (('runtime_inputs','runs',3,'section7_sha256'),'8'*64),
    (('runtime_inputs','runs',3,'role'),'automatic'),
    (('runtime_inputs','input_pointers',0),0),
    (('build_identity','build_main_sha256'),'9'*64), (('global_frame_sha256',),'0'*64),
    (('fixture_sha256',),'0'*64), (('script_sha256',),'0'*64), (('harness_sha256',),'0'*64),
    (('snapshot_sha256',),'invalid'),
])
def test_corruption_rejected_even_with_true_checks(path,value):
    report, expected = synthetic_report()
    setpath(report,path,value)
    with pytest.raises(ValueError):
        V.validate_report(report,**expected,scripts=ROOT/'scripts')


@pytest.mark.parametrize('where', ['gateoff','retrigger','automatic'])
def test_coherent_raw_audio_lies_rejected(where):
    report, expected = synthetic_report()
    case = report['targets']['1']['cases']['triggered']
    indices = range(15,18) if where=='gateoff' else range(18,23) if where=='retrigger' else range(3,6)
    for i in indices:
        row=case['rows'][i]
        raw,peak = ([0x3e800000]*64,0.25) if where=='gateoff' else ([0]*64,0.0)
        row['chain_words'], row['chain_peak'] = raw,peak
    with pytest.raises(ValueError):
        V.validate_report(report,**expected,scripts=ROOT/'scripts')


@pytest.mark.parametrize('where',['target','case','row','runtime','check','audio'])
def test_missing_coverage_rejected(where):
    report,expected=synthetic_report()
    case=report['targets']['1']['cases']['triggered']
    if where=='target':del report['targets']['1']
    elif where=='case':del report['targets']['1']['cases']['automatic']
    elif where=='row':case['rows'].pop()
    elif where=='runtime':report['runtime_inputs']['runs'].pop()
    elif where=='check':case['checks'].pop('every block captured')
    else:del case['rows'][0]['effect_words']
    with pytest.raises(ValueError):
        V.validate_report(report,**expected,scripts=ROOT/'scripts')

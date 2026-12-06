"""Independent native MODIFY fixture checks; never patches firmware or SDK files.

Imports are intentionally lightweight until run_probes(): ship-gate can inspect
this module without initializing the SHARC emulator. The expected arithmetic
comes from ADI SHARC+ PRM rev1.5, printed6-10 and14-48/50, independently of the
fixture implementation. 32 native words test the complete PC/opcode wrapper;
synthetic decoded ISA words test the actual reusable correction primitive.
"""
from __future__ import annotations
import argparse
import copy
import dataclasses
import hashlib
import json
import pathlib
import struct
import sys
import types

MANUAL = 'https://www.analog.com/media/en/dsp-documentation/processor-manuals/SC58x-2158x-prm.pdf'
MASK = 0xffffffff

# Filled from independently decoded exact OS1.11 stock words, not imported from
# the fixture under test. A changed opcode is an identity failure, never an
# invitation to apply the old correction to new firmware.
NATIVE_OPCODES = {
    0x1c90a2:0x43f003f, 0x1c63a7:0x43f61001cc0, 0x1c63dc:0x43f61082cc2,
    0x1c1b63:0x43ea23f, 0x1c1b71:0x43e923f, 0x1c1b74:0x43e9a130d1f,
    0x1c1b78:0x43e8a130b0f, 0xb849fe:0x43e230811c1, 0xb84a16:0x43e24130201,
    0xb83f47:0x43ee3000000, 0xb83402:0x43f65081101, 0xb83416:0x43f653f,
    0xb83434:0x43f65081110, 0xb83449:0x43f65000000, 0xb80cc5:0x43f1f000000,
    0xb80cd4:0x43ee7000000, 0xb8529c:0x43e99000000, 0xb852b4:0x43ee1000000,
    0xb85332:0x43e543f, 0xb85339:0x43e103f, 0xb849e7:0x43f2002a840,
    0xb83f1e:0x43f203f, 0xb82af0:0x43f70000000, 0xb83241:0x43e742882f0,
    0x1c8ca6:0x43e603f, 0x1c8cb8:0x43e901703f3, 0x1c8dc5:0x43f583f,
    0xb83cf9:0x43f20000000, 0xb83c9c:0x43f613f, 0xb83ca2:0x43f613f,
    0xb83ca8:0x43f613f, 0xb83cae:0x43f613f,
}


def run_probes(harness, stock: bytes, dk, fixture_class):
    """Return a JSON-safe receipt, raising on any failed ISA/native-scope check."""
    import t8_sharc_fixture as fixture_module
    raw_modify_post = fixture_module.raw_modify_post
    from sharc_core.state import State
    from sharc_core.encoding import UREG_CODES
    from sharc_core.forms_dag import _type_7a, _type_7b
    from sharc_core.values import Unknown, Affine
    from sharc_disasm import disassemble
    from sharc_visa_tables import get_type
    H = harness
    C = H.fx.Const
    handlers = {'7a': _type_7a, '7b': _type_7b}
    image = H.R.Image(dk, stock)
    actual, generic, guards, identity_guards, clear_guards = [], [], [], [], []
    originals=(H.fx.Fixups.raw_modify,H.fx.Fixups.pre,H.fx._dm_write)

    def encoded(typ, fields):
        spec = get_type(typ)
        raw = spec['opcode_value']
        for name, value in fields.items():
            hi, lo = spec['fields'][name]
            assert 0 <= value < 1 << (hi-lo+1)
            raw |= value << lo
        words = [raw >> shift & 65535 for shift in range(spec['bits']-16, -1, -16)]
        instructions = list(disassemble(struct.pack('<%dH' % len(words), *words)))
        assert len(instructions) == 1 and instructions[0].type_name == typ
        assert all(instructions[0].fields[name] == value for name,value in fields.items())
        return instructions[0]

    def fields(typ, src, dst, mod, width='', cond=31):
        out = {'g': int(src>=8), 'cond[4:0]': cond, 'is[2:2]': (src%8)>>2,
               'is[1:0]': src%4, 'idis[2:0]': (src%8)^(dst%8), 'm[2:0]': mod%8}
        if typ == '7a':
            out.update({'w': int(width=='nw'), 'l': int(width=='sw'),
                        'compute[22:16]': 0, 'compute[15:0]': 0})
        return out

    def registers(src, mod, base, delta, length=0):
        regs = {k:C(7+k) for k in range(128)}
        regs.update({16+src:C(base), 32+mod:C(delta&MASK),
                     UREG_CODES['L%d'%src]:C(length),
                     UREG_CODES['B%d'%src]:C((base-64)&MASK),
                     UREG_CODES['MODE1']:C(0)})
        return regs

    def step(s, ins):
        results=handlers[ins.type_name](s,ins,ins.fields,ins.type_name)
        assert len(results)==1 and not s.stopped,(hex(s.pc_sw),s.stopped)

    with fixture_class() as fixture:
        # Exact, independently frozen native instruction identities; parallel
        # compute output and every non-destination register must survive.
        for pc, expected_raw in NATIVE_OPCODES.items():
            ins=dk.st.decode_at(image.memory,None,pc)
            assert ins.raw==expected_raw,(hex(pc),hex(ins.raw),hex(expected_raw))
            f=ins.fields;bank=8 if H.fx.F(f,'g') else 0
            low=H.fx.F(f,'is[2:2]')*4+H.fx.F(f,'is[1:0]')
            src=low+bank;dst=(low^H.fx.F(f,'idis'))+bank;mod=H.fx.F(f,'m')+bank
            mutated=dataclasses.replace(ins,raw=ins.raw^1)
            guard_state=State(pc,uregs=registers(src,mod,0x25b668,4),assume_nw32=True)
            before=copy.deepcopy(guard_state.uregs)
            try:
                guard_post=H.fx.Fixups().raw_modify(types.SimpleNamespace(state=guard_state),mutated)
            except (ValueError,AssertionError):
                guard_post=None
            else:
                assert guard_post is None,'changed native opcode was accepted at %#x'%pc
            assert guard_state.uregs==before
            identity_guards.append({'pc':hex(pc),'changed_opcode_rejected':True,'state_unchanged':True})
            for base,delta in ((0x800587e0,1),(0x25b668,-1),(0x800587e0,-248),(0,0x25b668),(0xfffffff0,32)):
                s=State(pc,uregs=registers(src,mod,base,delta),assume_nw32=True)
                runner=types.SimpleNamespace(state=s)
                post=H.fx.Fixups().raw_modify(runner,ins)
                assert callable(post)
                step(s,ins)
                prior=copy.deepcopy(s.uregs);original=s.uregs[16+dst].value
                post(runner)
                want=(base+delta)&MASK
                assert s.uregs[16+dst].value==want
                assert all(s.uregs[k]==v for k,v in prior.items() if k!=16+dst)
                actual.append({'pc':hex(pc),'raw':hex(ins.raw),'type':ins.type_name,
                               'base':hex(base),'delta':delta,'original':hex(original),
                               'expected':hex(want),'observed':hex(s.uregs[16+dst].value),
                               'other_registers_exact':True})

        # A site visit with M=0 is not an applied correction.
        pc=next(iter(NATIVE_OPCODES));ins=dk.st.decode_at(image.memory,None,pc);f=ins.fields
        src=H.fx.F(f,'is[2:2]')*4+H.fx.F(f,'is[1:0]');mod=H.fx.F(f,'m')
        s=State(pc,uregs=registers(src,mod,0x25b668,0),assume_nw32=True)
        runner=types.SimpleNamespace(state=s)
        before_visits=fixture.counts['raw_visits_'+hex(pc)]
        before_corrections=fixture.counts['raw_corrections_'+hex(pc)]
        post=H.fx.Fixups().raw_modify(runner,ins);step(s,ins);post(runner)
        assert fixture.counts['raw_visits_'+hex(pc)]==before_visits+1
        assert fixture.counts['raw_corrections_'+hex(pc)]==before_corrections
        count_check={'zero_delta_visit_increment':1,'zero_delta_correction_increment':0}

        def case(name,typ,src,dst,mod,base,delta,width='',length=0,scope=True,assume=True):
            ins=encoded(typ,fields(typ,src,dst,mod,width))
            s=State(0x1234,uregs=registers(src,mod,base,delta,length),assume_nw32=assume)
            runner=types.SimpleNamespace(state=s)
            # Out-of-scope cases exercise the complete native wrapper, while
            # generic ISA vectors exercise its actual shared primitive.
            post=raw_modify_post(H.fx.Fixups(),runner,ins) if scope else H.fx.Fixups().raw_modify(runner,ins)
            step(s,ins);prior=copy.deepcopy(s.uregs);original=s.uregs[16+dst].value
            if post:post(runner)
            eligible=scope and not width and not length and assume
            scale=(2 if width=='sw' else 4) if assume else 1
            want=(base+delta*(1 if eligible else scale))&MASK
            if length:want=original # excluded circular behavior stays native
            assert s.uregs[16+dst].value==want,(name,hex(s.uregs[16+dst].value),hex(want))
            assert all(s.uregs[k]==v for k,v in prior.items() if k!=16+dst)
            assert bool(post)==eligible,(name,'wrong correction eligibility')
            generic.append({'name':name,'type':typ,'raw':hex(ins.raw),'eligible':eligible,
                            'original':hex(original),'expected':hex(want),
                            'observed':hex(s.uregs[16+dst].value),'other_registers_exact':True})

        for typ in ('7a','7b'):
            for bank in (0,8):
                for delta in (1,-1,128,-248,0x25b668):
                    case(f'{typ}-bank{bank}-m{delta}',typ,4+bank,3+bank,2+bank,0x800587e0,delta)
                case(f'{typ}-inplace-bank{bank}',typ,4+bank,4+bank,2+bank,0x25b668,4)
                case(f'{typ}-wrap32-bank{bank}',typ,4+bank,3+bank,2+bank,0xfffffff0,32)
                case(f'{typ}-outside-pc-bank{bank}',typ,4+bank,3+bank,2+bank,0x25b668,4,scope=False)
                case(f'{typ}-already-unscaled-bank{bank}',typ,4+bank,3+bank,2+bank,0x25b668,4,assume=False)
        for bank in (0,8):
            for width in ('nw','sw'):
                case(f'explicit-{width}-bank{bank}','7a',4+bank,3+bank,2+bank,0x25b668,3,width=width)
        case('nonzero-L-excluded','7a',4,3,2,0x25b668,4,length=128)

        # These do not execute unsupported/unknown instructions. They verify
        # that the primitive declines them before touching any state.
        for typ in ('7a','7b'):
            for change in ('conditional','unknown-index','unknown-modifier','unknown-length', 'symbolic-index','symbolic-modifier','symbolic-length', 'missing-index','missing-modifier','missing-length'):
                ins=encoded(typ,fields(typ,4,3,2,cond=23 if change=='conditional' else 31))
                regs=registers(4,2,0x25b668,4)
                code={'index':20,'modifier':34,'length':UREG_CODES['L4']}.get(change.split('-')[-1])
                if code is not None:
                    if change.startswith('missing-'):regs.pop(code)
                    elif change.startswith('symbolic-'):regs[code]=Affine(constant=0,terms=(('unresolved_probe_value',1),))
                    else:regs[code]=Unknown('deliberate probe guard')
                s=State(0x1234,uregs=regs,assume_nw32=True);before=copy.deepcopy(s.uregs)
                assert raw_modify_post(H.fx.Fixups(),types.SimpleNamespace(state=s),ins) is None,(typ,change)
                assert s.uregs==before
                guards.append({'name':typ+'-'+change,'declined':True,'state_unchanged':True})
        for typ in ('7a','7b'):
            ins=encoded(typ,fields(typ,4,3,2))
            s=State(0x1234,uregs=registers(4,2,4,-1),assume_nw32=True)
            runner=types.SimpleNamespace(state=s)
            post=raw_modify_post(H.fx.Fixups(),runner,ins)
            # The erroneous scaled result would be zero. An unknown result
            # must not be coerced to zero and converted to the expected3.
            s.uregs[19]=Unknown('unknown post-instruction destination')
            before=copy.deepcopy(s.uregs)
            assert post(runner) is False,(typ,'unknown-result')
            assert s.uregs==before
            guards.append({'name':typ+'-unknown-result','declined':True,'state_unchanged':True})
        foreign=dataclasses.replace(encoded('7a',fields('7a',4,3,2)),type_name='19a')
        s=State(0x1234,uregs=registers(4,2,0x25b668,4),assume_nw32=True)
        before=copy.deepcopy(s.uregs)
        assert raw_modify_post(H.fx.Fixups(),types.SimpleNamespace(state=s),foreign) is None
        assert s.uregs==before
        guards.append({'name':'unrelated-form','declined':True,'state_unchanged':True})
    assert (H.fx.Fixups.raw_modify,H.fx.Fixups.pre,H.fx._dm_write)==originals

    # Independent write spies test narrow clear exclusions without running or
    # changing native audio. The full 1,024-word native-clear proof is separate.
    real_write=H.fx._dm_write
    writes=[]
    def spy(st,address,width,value):
        writes.append((address.value if isinstance(address,C) else address,width,value))
    H.fx._dm_write=spy
    try:
        with fixture_class():
            for name in ('unknown-M12','symbolic-M12','missing-M12','other-PC','private-Y-state'):
                pc=0x1c1f4e if name!='other-PC' else 0x1c1f4c
                ins=dk.st.decode_at(image.memory,None,pc)
                regs=registers(4,2,0x258f68,0)
                regs[UREG_CODES['MODE1']]=C(1<<21)
                regs[44]=C(0)
                if name=='unknown-M12':regs[44]=Unknown('unknown M12')
                if name=='symbolic-M12':regs[44]=Affine(constant=0,terms=(('unknown_M12',1),))
                if name=='missing-M12':regs.pop(44)
                s=State(pc,uregs=regs,concrete=image.memory,assume_nw32=True)
                H.fx.Fixups().pre(types.SimpleNamespace(state=s),ins)
                target=dataclasses.replace(s,uregs=dict(s.uregs)) if name=='private-Y-state' else s
                writes.clear()
                H.fx._dm_write(target,0x258f68,4,C(0))
                assert writes==[(0x258f68,4,C(0))],(name,writes)
                clear_guards.append({'name':name,'only_explicit_write':True})
    finally:H.fx._dm_write=real_write
    assert (H.fx.Fixups.raw_modify,H.fx.Fixups.pre,H.fx._dm_write)==originals
    assert len(actual)==160 and len(generic)==41 and len(guards)==23 and len(identity_guards)==32 and len(clear_guards)==5
    return {'schema':1,'reference':{'url':MANUAL,'revision':'1.5 June2023','printed_pages':['6-10','14-48','14-50']},
            'stock_section7_sha256':hashlib.sha256(stock).hexdigest(),
            'fixture_sha256':hashlib.sha256(pathlib.Path(fixture_module.__file__).read_bytes()).hexdigest(),
            'probe_sha256':hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),
            'clear_guard_cases':clear_guards,'counter_check':count_check,
            'native_site_count':len(NATIVE_OPCODES),'native_cases':actual,'generic_cases':generic,'guard_cases':guards,'identity_guards':identity_guards,
            'native_negative_controls':sum(x['original']!=x['expected'] for x in actual),
            'generic_negative_controls':sum(x['original']!=x['expected'] for x in generic),
            'checks':{'native_identity':True,'native_arithmetic':True,'native_other_registers_exact':True,
                      'generic_arithmetic':True,'generic_other_registers_exact':True,'exclusion_guards':True,'changed_opcodes_rejected':True,'clear_exclusions':True,'zero_delta_not_counted_as_correction':True,'context_restored':True},
            'firmware_changed':False,'pinned_emulator_changed':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image',type=pathlib.Path,required=True)
    parser.add_argument('--digikit',type=pathlib.Path,required=True)
    parser.add_argument('--json',type=pathlib.Path,required=True)
    args=parser.parse_args()
    here=pathlib.Path(__file__).resolve().parent
    sys.path[:0]=[str(here),str(here.parent/'src')]
    from t8_sharc_fixture import extend_fixture
    import emu_t8_fx_stress as H
    H.fx.bind(str(args.digikit/'tools'));dk=H.m1.Digikit(args.digikit)
    stock=H.m1.dn2_section7(args.image)
    # Caller supplies the final extended class in integrated stress; standalone
    # supports the original harness class without editing it.
    cls=H.Fixture if getattr(H.Fixture,'native_modify_fixture',False) else extend_fixture(H.Fixture)
    report=run_probes(H,stock,dk,cls)
    args.json.parent.mkdir(parents=True,exist_ok=True)
    args.json.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'native_sites':report['native_site_count'],'native_cases':len(report['native_cases']),
                      'generic_cases':len(report['generic_cases']),'guard_cases':len(report['guard_cases']),
                      'checks':report['checks']}))
    return 0

if __name__=='__main__':raise SystemExit(main())

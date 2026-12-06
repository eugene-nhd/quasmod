"""T8 focused FX load regression with an audible, finite stock-FM control.

This is a targeted emulator test, not a flash-clearance decision. The pinned
SHARC emulator is corrected only in this process: Type4b's 111 width is a
normal word (ADI SHARC+ PRM rev1.5, pp14-31/32), unlike Type3b's 111 long word.
The bare MODIFY corrections are pinned to 32 verified native opcodes and
concrete linear-address registers. Firmware instructions, guard thresholds,
and pinned dependency files are never changed.

A fresh native engine initialization runs under the same bounded corrections
used for audio. Every block receives the native caller's ten refreshed hardware
input buffers and fixed stack. Independent native conversion/publication and
routing-buffer clear controls establish that fixture before any load result.
Every configured FM voice must match stock. This is not device CPU telemetry.
"""
from __future__ import annotations
import argparse
import collections
import hashlib
import json
import math
import os
import pathlib
import struct
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'src')]
import emu_fx_load as E
import t8_native_clip
from sharc_waverider_m5 import fx, m1, m2, m3, m4, dsp, FR
from dnfw.cli.files import read_image
from dnfw.firmware.load import load
R = E.R
STOCK_SHA = '2af43e65e3d8390b41c9f66222620f8cce027d73ed87db00c80b440f628472e0'
MANUAL = 'https://www.analog.com/media/en/dsp-documentation/processor-manuals/sc58x-2158x-prm.pdf'


def words(st, address, n):
    values = [m2.word(st, address + 4*k) for k in range(n)]
    if any(value is None for value in values):
        raise ValueError('uninitialized sample/state word at %#x' % address)
    return values


def stats(raw):
    vals = [R.f32_of(w) for w in raw]
    invalid = sum(not math.isfinite(x) for x in vals)
    finite = [abs(x) for x in vals if math.isfinite(x)]
    return {'words': len(raw), 'invalid': invalid, 'nonzero': sum(x != 0 for x in finite),
            'peak': max(finite, default=0.0),
            'sha256': hashlib.sha256(struct.pack('<%dI' % len(raw), *raw)).hexdigest()}


class Fixture:
    """Restorable process-local semantics; no file or firmware-byte patch."""
    def __init__(self):
        import sharc_core.forms_move as forms
        self.forms = forms
        self.form4 = forms._type_4b
        self.long = fx.Fixups.is_long
        self.counts = collections.Counter()
        self.dictionaries = []

    def __enter__(self):
        def type4(state, insn, fields, name):
            if tuple(fx.F(fields, k) for k in ('l', 'x', 'w')) == (1, 1, 1):
                self.counts['type4b_normal'] += 1
                fields = dict(fields)
                fields['l'] = 0  # reuse core's normal-word transfer; Type3b is untouched
            return self.form4(state, insn, fields, name)
        for mod in list(sys.modules.values()):
            if mod is None:
                continue
            for value in list(vars(mod).values()):
                if isinstance(value, dict) and value.get('4b') is self.form4:
                    value['4b'] = type4
                    self.dictionaries.append(value)
        fx.Fixups.is_long = staticmethod(lambda t, f: False if t == '4b' else self.long(t, f))
        return self

    def __exit__(self, *_):
        for value in self.dictionaries:
            value['4b'] = self.form4
        fx.Fixups.is_long = staticmethod(self.long)


# Keep the base context available for independent negative controls.
BaseFixture = Fixture
from t8_sharc_fixture import extend_fixture, NativeInputs
Fixture = extend_fixture(BaseFixture)


def master_stats(raw, active_end):
    out = stats(raw)
    out['channels'] = []
    for channel in range(2):
        planar=[w for b in range(len(raw)//64) for w in raw[64*b+32*channel:64*b+32*(channel+1)]]
        values = [R.f32_of(w) for w in planar]
        finite = all(math.isfinite(x) for x in values)
        mean = sum(values)/len(values) if values and finite else 0.0
        ac = math.sqrt(sum((x-mean)**2 for x in values)/len(values)) if values and finite else 0.0
        blocks = [raw[64*b+32*channel:64*b+32*(channel+1)] for b in range(2,active_end)]
        out['channels'].append({'distinct':len(set(planar)), 'ac_rms':ac,
                                'active_blocks_nonconstant':all(len(set(x))>1 for x in blocks),
                                'active_blocks':len(blocks),
                                'constant_active_blocks':[b+2 for b,x in enumerate(blocks) if len(set(x))<=1]})
    return out


def capture(st, voices, tap):
    for v in voices:
        ptr = m2.word(st, R.V.TRACK_BUFFERS + 4*v)
        if not ptr:
            raise ValueError('missing FM buffer for voice %d' % v)
        tap['raw'][v].extend(words(st, ptr, 32))
        tap['tuning'][v].append(m2.word(st, 0x2412A0 + 0x240*v + 0x238))
        tap['tempo'][v].append(m2.word(st, 0x2412A0 + 0x240*v + 0x23C))


def sample_admission_site():
    """Instruction after the sampler's EMUCLK read; use emitted offsets."""
    spec = json.loads((R.SHARC / 'smp.json').read_text())
    src = [line.split('//', 1)[0].strip() for line in (R.SHARC / 'smp.asm').read_text().splitlines()]
    src = [line for line in src if line and not line.startswith('.') and not line.endswith(':')]
    at = src.index('DM(0x2de00c) = R8;')
    assert src[at - 1] == 'R8 = EMUCLK;'
    base = int(spec['load_sw'], 0) if isinstance(spec['load_sw'], str) else spec['load_sw']
    return base + spec['instruction_offsets'][at] // 2


def tap_for(voices):
    return {**{name: {v: [] for v in voices} for name in ('raw', 'post', 'tuning', 'tempo')}, 'main': []}


def summarize(tap, voices, blocks):
    return {v: {'raw': stats(tap['raw'][v]), 'post': stats(tap['post'][v]),
                'tuning_correct': tap['tuning'][v] == [0x43DC0000]*blocks,
                'tempo_correct': tap['tempo'][v] == [0x42F00000]*blocks}
            for v in voices}


def width_microprobes():
    """Decode 40 ISA vectors and verify family-specific transfer widths/offsets.

    Transfer spies isolate address/width semantics from the audio fixture;
    genuine 3b/15b long-word forms retain their original handlers.
    """
    from sharc_visa_tables import get_type
    from sharc_disasm import disassemble
    from sharc_core import forms_move as M
    from sharc_core.state import State
    from sharc_core.values import Const
    from sharc_core.encoding import UREG_CODES
    
    def insn(name, fields):
        spec=get_type(name); raw=spec['opcode_value']
        for key,value in fields.items():
            hi,lo=spec['fields'][key];raw|=value<<lo
        b=struct.pack('<HH',raw>>16,raw&65535)
        out=list(disassemble(b));assert len(out)==1 and out[0].type_name==name,(name,out)
        return out[0]
    
    rows=[]
    oldread,oldwrite=M._dm_read,M._dm_write
    try:
     with Fixture():
      for name in ('4b','3b','15b'):
       for write in (0,1):
        for offset in (-2,3):
         for post in ((0,1) if name!='15b' else (0,)):
          for nw32 in (False,True):
           f={'i[2:0]':4,'g':0,'d':write,'l':1}
           if name=='4b':f.update({'u':post,'cond[4:0]':31,'dreg[3:0]':0,'w':1,'x':1,'data[5:5]':(offset&63)>>5,'data[4:0]':offset&31})
           elif name=='3b':f.update({'u':post,'cond[4:0]':31,'ureg[6:0]':0,'w':1,'x':1,'m[2:0]':0})
           else:f.update({'ureg[6:0]':0,'data[6:0]':offset&127})
           i=insn(name,f);ops=[]
           def read(s,a,w,signed=False):ops.append(('read',a.value if hasattr(a,'value') else a,w));return Const(0x12345678)
           def store(s,a,w,v):ops.append(('write',a.value if hasattr(a,'value') else a,w));return True
           M._dm_read,M._dm_write=read,store
           st=State(pc_sw=0x100,assume_nw32=nw32,uregs={20:Const(0x80010000),32:Const(offset&0xffffffff),0:Const(0xaaaa1111),1:Const(0xbbbb2222),UREG_CODES['MODE1']:Const(0)})
           result=M.FORMS[name](st,i,i.fields,name)
           assert len(result)==1 and not result[0].stopped,(name,result)
           scale=(4 if nw32 else 1) if name!='3b' else 8
           address=0x80010000+(0 if post else offset*scale)
           expected=[('write' if write else 'read',address,4 if name!='3b' else 8)]
           if name=='15b':expected.append(('write' if write else 'read',address+4,4))
           assert ops==expected,(name,nw32,write,offset,post,ops,expected)
           assert st.uregs[20].value==(0x80010000+offset*scale if post else 0x80010000),(name,st.uregs[20])
           assert fx.Fixups.is_long(name,i.fields)==(name!='4b'),(name,i.fields)
           if name=='4b':assert st.uregs[1].value==0xbbbb2222
           rows.append({'type':name,'raw':hex(i.raw),'nw32':nw32,'write':write,'offset':offset,'post':post,'memory_operations':ops,'index_after':st.uregs[20].value})
    finally:M._dm_read,M._dm_write=oldread,oldwrite
    out={'ok':True,'cases':len(rows),'manual':MANUAL,'page_type4b':'14-31/32','page_type3b':'14-19','rows':rows}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--image', type=pathlib.Path, required=True)
    ap.add_argument('--build', type=pathlib.Path, required=True)
    ap.add_argument('--global-frame', type=pathlib.Path, required=True,
                    help='verified native ColdFire global-frame JSON for this MAIN image')
    ap.add_argument('--digikit', type=pathlib.Path, default=HERE.parent.parent / 'digikit-wt-sharcemu')
    ap.add_argument('--json', type=pathlib.Path, required=True)
    ap.add_argument('--blocks', type=int, default=160)
    ap.add_argument('--voices', default='4,6,8')
    ap.add_argument('--diagnostic-short', action='store_true', help='short fixture check only; never load clearance')
    a = ap.parse_args(argv)
    if (a.blocks < 160 and not a.diagnostic_short) or a.blocks < 6:
        ap.error('load regression needs at least 160 blocks; short fixture checks require --diagnostic-short')
    requested = [int(v) for v in a.voices.split(',')]
    if not requested or any(v not in (4, 6, 8) for v in requested):
        ap.error('--voices must select 4,6,8')
    if hashlib.sha256(a.image.read_bytes()).hexdigest() != STOCK_SHA:
        ap.error('requires exact stock OS1.11 image')
    if E.MEM_SCALE != 0.9 or E.P != 666667 or os.environ.get('DNFW_FXLOAD_LIMIT'):
        ap.error('requires unchanged calibrated clock and firmware guard')
    dk = m1.Digikit(a.digikit)
    fx.bind(str(a.digikit / 'tools'))
    m4.IMAGE = a.image
    stock = m1.dn2_section7(a.image)
    build = R.Image(dk, dsp.section7(stock))
    clip_code = {}
    for role, stream in (('stock', stock), ('candidate', build.stream)):
        clip_code[role] = t8_native_clip.verify_code(
            lambda start, end: R.bootstream.read_span(stream, dsp.sw_to_load(start), 2*(end-start)))
    report = {'section7_sha256': build.sha, 'stock_sha256': STOCK_SHA, 'frame_cycles': E.P,
              'memory_scale': E.MEM_SCALE, 'guard_override': False, 'blocks': a.blocks,
              'diagnostic_only': a.diagnostic_short, 'manual': MANUAL,
              'fixture': 'fresh native init; bounded ISA fixes; native inputs and fixed caller stack',
              'note_blocks': list(range(1, a.blocks - 32 if a.blocks >= 160 else a.blocks, E.NOTE_EVERY)),
              'release_block': a.blocks - 32 if a.blocks >= 160 else None, 'configs': {}}
    if a.build:
        payload = load(read_image(a.build))
        report['build_sha256'] = hashlib.sha256(a.build.read_bytes()).hexdigest()
        report['main_sha256'] = hashlib.sha256(payload.container.find(3).unpack()).hexdigest()
        if hashlib.sha256(payload.container.find(7).unpack()).hexdigest() != build.sha:
            raise SystemExit('candidate DSP differs from compiled source')
    global_frame = json.loads(a.global_frame.read_text())
    from emu_t8_fx_frame import validate_report
    cf_snapshot = HERE.parent.parent / 'digikit/out/snapshots/dn2-1.11/ui800M-v014.snap'
    validate_report(global_frame, main_sha256=report['main_sha256'], stock_sha256=STOCK_SHA,
                    snapshot_sha256=hashlib.sha256(cf_snapshot.read_bytes()).hexdigest())
    global_words = global_frame['globals']
    report['global_frame_sha256'] = hashlib.sha256(a.global_frame.read_bytes()).hexdigest()
    report['global_frame'] = global_frame
    report['width_microprobes'] = width_microprobes()
    report['fixture_script_sha256'] = hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()
    report['digikit_commit'] = subprocess.check_output(['git', '-C', str(a.digikit), 'rev-parse', 'HEAD'], text=True).strip()
    sound, machines = m4.init_sound(a.image)
    R._fast('t8-fx-stress')
    a.json.parent.mkdir(parents=True, exist_ok=True)
    R.OUT.mkdir(parents=True, exist_ok=True)
    original_frames, original_fixups = E.frames_for, R.fixups
    tail = a.blocks - 32 if a.blocks >= 160 else a.blocks

    def frames_for(*args, **kwargs):
        old = original_frames(*args, **kwargs)
        def frame(b):
            f = FR.Frame(bytearray(old(b)))
            for offset, value in global_words:
                f.put(offset, value)
            f.put(216, 14400)
            f.put(0xA58, 4400)
            if b >= tail:
                for v in range(16):
                    f.trigger(v, on=False)
                    if b == tail:
                        f.trigger(v, masks=(36, 40))
            return f.to_bytes()
        return frame
    E.frames_for = frames_for
    import t8_sharc_fixture as native_module
    import t8_sharc_modify_probe, t8_sharc_native_probe, t8_sharc_byte_probe
    harness = sys.modules[__name__]
    with tempfile.TemporaryDirectory(dir=a.json.parent) as tmp:
        reader, _, _ = m1.reader_code(False, pathlib.Path(tmp))
        snap_machine = m2.Machine(dk, stock, reader, R.testtable.table())
        snap = a.json.with_suffix('.native-init.snap')
        if snap.exists() or snap.with_suffix('.json').exists():
            raise ValueError('fresh native init evidence already exists; use a new output path')
        print('T8 native init: starting fresh stock initialization',flush=True)
        with Fixture() as init_fixture:
            initialized = m2.run_init(snap_machine, snap, True, 0)
            init_meta = {k:v for k,v in initialized.items() if k!='runner'}
            init_meta['semantic_corrections'] = dict(init_fixture.counts)
            stack=initialized['runner'].state.uregs.get(23)
            if not isinstance(stack,fx.Const):raise ValueError('native init stack is not concrete')
            init_meta['i7']=stack.value
        if not init_meta['ok'] or init_meta['halt']!='return without followed call at 0x1c1733':
            raise ValueError('native engine initialization did not complete')
        helper_sha = hashlib.sha256(pathlib.Path(native_module.__file__).read_bytes()).hexdigest()
        init_meta.update(stock_sha256=STOCK_SHA, helper_sha256=helper_sha,
                         snapshot_file=snap.name, snapshot_sha256=hashlib.sha256(snap.read_bytes()).hexdigest())
        metadata = snap.with_suffix('.fixture.json')
        metadata_body={k:v for k,v in init_meta.items() if k not in ('snapshot_file','snapshot_sha256')}
        metadata.write_text(json.dumps(metadata_body, indent=1, allow_nan=False)+'\n')
        init_meta.update(metadata_file=metadata.name, metadata_sha256=hashlib.sha256(metadata.read_bytes()).hexdigest())
        report['native_fixture'] = {'schema':1,'helper_sha256':helper_sha,
                                    'stock_section7_sha256':hashlib.sha256(stock).hexdigest(),'init':init_meta}
        report['snapshot_sha256'] = init_meta['snapshot_sha256']
        print('T8 native init: PASS',init_meta['instructions'],'instructions; checking fixture proofs',flush=True)
        report['native_fixture']['modify_probes'] = t8_sharc_modify_probe.run_probes(harness,stock,dk,Fixture)
        report['native_fixture']['native_probes'] = t8_sharc_native_probe.run_probes(harness,stock,dk,snap,snap_machine,Fixture)
        report['native_fixture']['byte_gate_probes'] = t8_sharc_byte_probe.run_probes(harness,stock,dk,snap,snap_machine,Fixture)
    print('T8 native fixture proofs: PASS',flush=True)
    with Fixture() as fixture, NativeInputs() as native_inputs:
        counts, undo = R._count_memory()
        try:
            for n in requested:
                name = 'T8-%dFM' % n
                free = [9, 10, 11, 12, 1, 2, 3, 5][:n]
                fxt = {4: (E.P2.MFILT, E.FILT), 8: (E.P2.REVERB, E.REVERB)}
                E.CONFIGS[name] = ('ONESHOT -> Filter4 -> Reverb8, plus %d stock FM voices' % n,
                                   fxt, {0: [4], 4: [8]}, {v: 0 for v in free})
                fb = frames_for(sound, machines, fxt, {v: 0 for v in free})
                ctl = tap_for(free)
                ctl_clip = t8_native_clip.Capture(clip_code['stock'])
                native_inputs.label(name,'stock')
                state = R.init_on(snap, snap_machine, R.Image(dk, stock), warm=True)
                for b in range(a.blocks):
                    f = FR.Frame(bytearray(fb(b)))
                    for v in range(16):
                        if v not in free:
                            f.header(FR.MACHINE, v, 4)
                            f.header(FR.FILTER, v, 0)
                    def raw(r):
                        capture(r.state, free, ctl)
                    def post(r):
                        for v in free:
                            ctl['post'][v].extend(words(r.state, E.P2.LANES + 256*v, 64))
                    def main_out(r):
                        ctl_clip.finish_block()
                        ctl['main'].extend(words(r.state, 0x268438, 64))
                    hooks = {R.LOOP_RESUME: raw, m3.DISPATCH_RETURN: post, R.MIX_TO: main_out, **R.lane_fix_hooks()}
                    for channel, (pc, _) in enumerate(t8_native_clip.INPUT_SITES):
                        hooks[pc] = lambda r, ch=channel: ctl_clip.observe(r.state, ch, fx.Const)
                    r = m4.unpack_call(state, f.to_bytes())
                    result = fx.run(r, 8_000_000, original_fixups(hooks))
                    if result[0] != 'halt' or result[1].pc_sw != m4.UNPACK_RETURN:
                        raise RuntimeError('stock control stopped before block %d' % b)
                    state = r
                    if (b+1)%16==0 or b+1==a.blocks:print(name,'stock',b+1,'/',a.blocks,flush=True)
                stock_summary = summarize(ctl, free, a.blocks)
                runs = []
                captured = []
                for timed in (False, True):
                    tap = tap_for(free)
                    clip = t8_native_clip.Capture(clip_code['candidate'])
                    admissions = []
                    def fix(hooks=None):
                        h = dict(hooks or {})
                        old = h.get(R.LOOP_RESUME)
                        def raw(r):
                            if old:
                                old(r)
                            on = counts['on']
                            counts['on'] = False
                            try:
                                capture(r.state, free, tap)
                                completed=len(tap['tuning'][free[0]])
                                if completed%16==0 or completed==a.blocks:
                                    print(name,'timed' if timed else 'untimed',completed,'/',a.blocks,flush=True)
                            finally:
                                counts['on'] = on
                        h[R.LOOP_RESUME] = raw
                        old_main = h.get(R.MIX_TO)
                        def main_out(r):
                            if old_main:
                                old_main(r)
                            on = counts['on']
                            counts['on'] = False
                            try:
                                clip.finish_block()
                                tap['main'].extend(words(r.state, 0x268438, 64))
                            finally:
                                counts['on'] = on
                        h[R.MIX_TO] = main_out
                        for channel, (pc, _) in enumerate(t8_native_clip.INPUT_SITES):
                            previous = h.get(pc)
                            def observe_clip(r, ch=channel, before=previous):
                                if before:
                                    before(r)
                                clip.observe(r.state, ch, fx.Const)
                            h[pc] = observe_clip
                        site = sample_admission_site()
                        before = h.get(site)
                        def admission(r):
                            if before:
                                before(r)
                            on = counts['on']
                            counts['on'] = False
                            try:
                                from dnfw.perc import guard as G
                                v = m2.word(r.state, dsp.SMP_SCRATCH_DM)
                                elapsed = (m2.word_reg(r, 'R8') - m2.word(r.state, G.MARK0)) & 0xFFFFFFFF
                                measured = m2.word(r.state, G.COST_SMP + 4*v)
                                expected = max(measured + (measured >> 1), G.FLOOR_SMP)
                                limit = m2.word(r.state, G.LIMIT)
                                admissions.append({'block': len(tap['tuning'][free[0]]), 'voice': v,
                                                   'elapsed': elapsed if timed else None,
                                                   'last_cost': measured, 'expected_cost': expected,
                                                   'limit': limit,
                                                   'margin': limit - elapsed - expected if timed else None})
                            finally:
                                counts['on'] = on
                        h[site] = admission
                        return original_fixups(h)
                    R.fixups = fix
                    native_inputs.label(name,'timed' if timed else 'untimed')
                    initial = R.init_on(snap, snap_machine, R.Image(dk, build.stream), warm=True)
                    try:
                        run = E.run(initial, sound, machines, name, a.blocks, timed, counts)
                    finally:
                        R.fixups = original_fixups
                    if not run['ok']:
                        raise RuntimeError(str(run))
                    for v in free:
                        tap['post'][v] = [R.bits_of(x) for block in run['lanes_in'] for x in block[v]]
                    summary = summarize(tap, free, a.blocks)
                    master = master_stats(tap['main'], tail)
                    master['native_clip'] = clip.report(tap['main'], tail)
                    runs.append({'timed': timed, 'voices': summary, 'load': E.loads(run['rows']),
                                 'per_block': run['rows'], 'sample_admissions': admissions, 'main': master})
                    captured.append(run)
                control_main = master_stats(ctl['main'],tail)
                control_main['native_clip'] = ctl_clip.report(ctl['main'], tail)
                facts = {'stock master mix complete finite audible': control_main['words'] == 64*a.blocks and control_main['invalid'] == 0 and control_main['peak'] > 1e-8}
                facts['stock master native clip exact and flat blocks justified'] = control_main['native_clip']['ok']
                facts['stock master globally varies in both channels'] = all(c['distinct'] >= 16 and c['ac_rms'] > 1e-8 for c in control_main['channels'])
                for run in runs:
                    facts['%s master native clip exact and flat blocks justified' % run['timed']] = run['main']['native_clip']['ok']
                    facts['%s master globally varies in both channels' % run['timed']] = all(c['distinct'] >= 16 and c['ac_rms'] > 1e-8 for c in run['main']['channels'])
                    facts['%s master mix complete finite audible' % run['timed']] = (run['main']['words'] == 64*a.blocks and run['main']['invalid'] == 0 and run['main']['peak'] > 1e-8)
                for v in free:
                    control = stock_summary[v]
                    for where, expected in (('raw', 32*a.blocks), ('post', 64*a.blocks)):
                        c = control[where]
                        facts['stock v%d %s complete finite audible' % (v, where)] = c['words'] == expected and c['invalid'] == 0 and c['nonzero'] > 0 and c['peak'] > 1e-8
                    facts['stock v%d correct tempo and tuning' % v] = control['tuning_correct'] and control['tempo_correct']
                    for run in runs:
                        voice = run['voices'][v]
                        for where in ('raw', 'post'):
                            c = voice[where]
                            facts['%s v%d %s equals audible finite stock' % (run['timed'], v, where)] = (
                                c['invalid'] == 0 and c['words'] == control[where]['words'] and
                                c['sha256'] == control[where]['sha256'] and c['peak'] > 1e-8)
                        facts['%s v%d correct tempo and tuning' % (run['timed'], v)] = voice['tuning_correct'] and voice['tempo_correct']
                tm, st = captured[1], captured[0]
                for k, run in enumerate(captured):
                    facts['%d all captured source/FX/FM samples finite' % k] = all(math.isfinite(x) for field in ('lanes', 'lanes_in') for block in run[field] for lane in block for x in lane)
                loads = E.loads(tm['rows'])
                facts['zero frame overruns'] = all(row['end'] <= E.P for row in tm['rows'])
                facts['zero omitted voices'] = all(row['skips'] == 0 for row in tm['rows'])
                facts['zero dry bypasses'] = all(row['mfx_skips'] == 0 for row in tm['rows'])
                artifact = E.compare(tm, st)
                facts['timing never changes any captured voice'] = artifact['blocks'] == 0
                facts['ONESHOT is audible before its route'] = any(abs(x) > 1e-8 for b in st['lanes_in'][1:tail] for x in b[0])
                facts['last reverb track is audible'] = any(abs(x) > 1e-8 for b in st['lanes'][2:] for x in b[8])
                if not a.diagnostic_short:
                    facts['reverb release tail is audible'] = any(abs(x) > 1e-8 for b in st['lanes'][tail:] for x in b[8])
                    facts['32 complete release blocks captured'] = len(st['lanes'][tail:]) == 32 and len(tm['lanes'][tail:]) == 32
                report['configs'][name] = {'ok': all(facts.values()), 'checks': facts, 'stock': stock_summary, 'stock_main': control_main,
                                           'runs': runs, 'artifact': artifact}
                report['semantic_corrections'] = dict(fixture.counts)
                report['native_fixture']['runtime'] = native_inputs.report()
                a.json.write_text(json.dumps(report, indent=1, allow_nan=False) + '\n')
                print(name, 'PASS' if all(facts.values()) else 'FAIL', loads,
                      [k for k, v in facts.items() if not v], flush=True)
        finally:
            undo()
            E.frames_for, R.fixups = original_frames, original_fixups
    report['ok'] = all(c['ok'] for c in report['configs'].values())
    a.json.write_text(json.dumps(report, indent=1, allow_nan=False) + '\n')
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

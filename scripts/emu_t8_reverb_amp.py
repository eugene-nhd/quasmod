"""Assembled-SHARC gate regression: routed reverb with real FX note/gate events.

The source tone is injected into source voice 6's stereo lanes, before the real
routing pass. Recipients 0 and 1 exercise both SIMD lanes, using a fresh native
initialization under the verified process-local fixture. No AMP state is
fabricated. This diagnoses the routed recipient's envelope; it is not a full
gate, a hardware timing result, or proof of the FM fixture.

    python scripts/emu_t8_reverb_amp.py --image STOCK.syx --digikit DIGIKIT \\
        --build CANDIDATE.syx --main section_3_MAIN_OS.bin \\
        --global-frame FRAME.json --json RESULT.json

The default runs both automatic routing and explicit FX trigger cases. The
optional build is checked against the exact compiled section 7 being exercised.
--source remains available for a local untouched-source negative control.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import pathlib
import sys
import tempfile


def file_identity(path):
    data = path.read_bytes()
    return {'path': str(path.resolve()), 'bytes': len(data),
            'sha256': hashlib.sha256(data).hexdigest()}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--source', type=pathlib.Path, default=pathlib.Path(__file__).resolve().parents[1])
    ap.add_argument('--image', type=pathlib.Path, required=True)
    ap.add_argument('--digikit', type=pathlib.Path)
    ap.add_argument('--json', type=pathlib.Path, required=True)
    ap.add_argument('--build', type=pathlib.Path, help='candidate SysEx; its section 7 must match the exercised image')
    ap.add_argument('--main', type=pathlib.Path, help='candidate MAIN section, recorded for gate provenance')
    ap.add_argument('--only', default='automatic,triggered')
    ap.add_argument('--targets', default='0,1', help='recipient voices, including both SIMD lanes by default')
    ap.add_argument('--global-frame', type=pathlib.Path, required=True, help='validated native MAIN output/global-frame receipt')
    a = ap.parse_args()
    sys.path[:0] = [str(a.source / 'scripts'), str(a.source / 'src')]
    import t8_sharc_fixture as native_module
    import emu_t8_fx_stress as H
    from t8_sharc_fixture import NativeInputs
    import sharc_waverider_m5 as R
    from sharc_waverider_m5 import fx, m1, m2, m3, m4, dsp, FR
    from dnfw.mfx2 import program as P2, reverb as RV
    from dnfw.perc import program as PP
    from dnfw.perc.dsl import Mem, Prog
    L = P2.dsp_layout()
    digikit = a.digikit or a.source.parent / 'digikit-wt-sharcemu'
    dk = m1.Digikit(digikit)
    fx.bind(str(digikit / 'tools'))
    m4.IMAGE = a.image
    stock = m1.dn2_section7(a.image)
    sound, machines = m4.init_sound(a.image)
    build = R.Image(dk, dsp.section7(stock))
    identity = {'stock': file_identity(a.image),
                'compiled_section7': {'sha256': build.sha, 'bytes': len(build.stream)}}
    if a.build:
        identity['build'] = file_identity(a.build)
        candidate = m1.load(m1.read_image(a.build))
        section = candidate.container.find(7)
        if section is None:
            raise SystemExit('candidate has no section 7')
        identity['build_section7_sha256'] = hashlib.sha256(section.unpack() or section.raw_payload).hexdigest()
        if identity['build_section7_sha256'] != build.sha:
            raise SystemExit('candidate section 7 differs from the compiled image exercised by this regression')
        section = candidate.container.find(3)
        if section is None:
            raise SystemExit('candidate has no MAIN section')
        identity['build_main_sha256'] = hashlib.sha256(section.unpack() or section.raw_payload).hexdigest()
    if a.main:
        identity['main'] = file_identity(a.main)
        if a.build and identity['main']['sha256'] != identity['build_main_sha256']:
            raise SystemExit('provided MAIN section differs from the candidate SysEx')
    R._fast('reverb-fx-amp')
    forced = [w for _, w in P2.AMP_HOLD]
    source = 6
    targets = [int(x) for x in a.targets.split(',')]
    if not targets or len(set(targets)) != len(targets) or any(t not in range(16) or t == source for t in targets):
        raise SystemExit('recipient voices must be distinct 0..15, excluding tone source6')
    global_frame = json.loads(a.global_frame.read_text())
    from emu_t8_fx_frame import validate_report
    cf_snapshot = a.source.parent / 'digikit/out/snapshots/dn2-1.11/ui800M-v014.snap'
    main_sha = identity.get('build_main_sha256') or identity.get('main', {}).get('sha256')
    if main_sha is None:
        raise SystemExit('native globals require --build or --main for exact MAIN identity')
    validate_report(global_frame, main_sha256=main_sha, stock_sha256=H.STOCK_SHA,
                    snapshot_sha256=hashlib.sha256(cf_snapshot.read_bytes()).hexdigest())
    global_words = global_frame['globals']
    on, off, retrig, off2, disconnect, reconnect = 6, 12, 18, 23, 27, 30
    controls = {81: 10 << 8, 82: 0, 83: 0, 84: 64 << 8, 85: 0, 92: 0x7F00}
    effects = R.mfx_settings(a=100, b=40, c=127, d=110, e=10, f=90, h=64)

    def run_case(init, name, target):
        amp_base = P2.AMP_STATE + 0x2c * target
        state_base = L.state + P2.STATE_STRIDE * target
        buffer_base = L.bufs + P2.BUF_STRIDE * target
        lanes = P2.LANES + 256 * target
        triggered = name == 'triggered'
        n = 35 if triggered else 10
        rows = []
        current = [0]

        def routed(b):
            return b >= 2 and not (triggered and disconnect <= b < reconnect)

        def amp(st):
            return [m2.word(st, amp_base + 4 * k) or 0 for k, _ in P2.AMP_HOLD]

        def set_route(st, b):
            for k, w in enumerate(R.route_words({source: [target]} if routed(b) else {})):
                m2.poke(st, L.routes + 4 * k, w)

        def frame(b):
            current[0] = b
            f = R.base_frame(sound, machines, t0=P2.FX_TYPE, overrides={**controls, **effects})
            for v in range(16):
                f.header(FR.MACHINE, v, P2.FX_TYPE if v == target else 4)
                f.header(FR.FILTER, v, P2.REVERB if v == target else 0)
                f.put(0xA5A + 2 * v, v)
            f.sound(target, {**controls, **effects})
            for offset, value in global_words:
                f.put(offset, value)
            f.put(216, 14400)
            f.put(0xA58, 4400)
            # Prime the real stock chain before routing is connected. A real
            # instrument allocates the recipient voice before DSP routing; the
            # synthetic frame otherwise leaves its chain in uninitialized RAM.
            if b == 0:
                f.trigger(target, masks=(34, 38))
            if b == 1:
                f.trigger(target, masks=(36, 40))
            if triggered and b in (on, retrig):
                f.trigger(target, masks=(34, 38))
            if triggered and b in (off, off2):
                f.trigger(target, masks=(36, 40))
            return f.to_bytes()

        def dispatch(r):
            set_route(r.state, current[0])

        def ping(r):
            rows.append({'b': current[0], 'routed': routed(current[0]), 'amp_before': amp(r.state)})

        def resume(r):
            rows[-1].setdefault('amp_in_chain', amp(r.state))

        def entry(r):
            st, b = r.state, current[0]
            if b == 0:
                # Start from an existing initialized effect, beyond the ordinary
                # power-on fade. The envelope itself is never patched.
                for k in range(P2.CLEAR[P2.REVERB]):
                    m2.poke(st, buffer_base + 4 * k, 0)
                mem = Mem(lambda addr: m2.word(st, addr) or 0)
                p = Prog('run', mem=mem)
                p.i[4] = PP.RECORDS + PP.RECORD_STRIDE * target
                P2.params(p, L.ch.C)
                p.i[2] = state_base
                P2._init(p, L, P2.REVERB)
                for addr in sorted(mem.w):
                    m2.poke(st, addr, mem.get(addr))
                m2.poke(st, state_base + 4 * RV.S['count'], 300)
            set_route(st, b)
            left, right = R._tone(b, source, 0.3 * P2.LANE_LEVEL)
            for k, value in enumerate(left + right):
                m2.poke(st, P2.LANES + 256 * source + 4 * k, R.bits_of(value))
            values = m2.floats(st, lanes, 64)
            rows[-1]['chain_peak'] = max(map(abs, values))
            rows[-1]['chain_finite'] = all(math.isfinite(x) for x in values)
            rows[-1]['amp_after_chain'] = amp(st)
            rows[-1]['chain_words'] = [m2.word(st, lanes + 4 * k) or 0 for k in range(64)]

        def back(r):
            values = m2.floats(r.state, lanes, 64)
            rows[-1]['amp_after_mix'] = amp(r.state)
            rows[-1]['effect_peak'] = max(map(abs, values))
            rows[-1]['effect_finite'] = all(math.isfinite(x) for x in values)
            rows[-1]['effect_words'] = [m2.word(r.state, lanes + 4 * k) or 0 for k in range(64)]

        run = R.run_blocks(init, frame, n, extra_hooks={m3.DISPATCH: dispatch, dsp.PING_SW: ping,
            R.LOOP_RESUME: resume, dsp.MFX2_SW: entry, P2.RETURN: back, **R.lane_fix_hooks()})
        complete = run['ok'] and len(rows) == n and all('amp_after_mix' in row for row in rows)
        facts = {'every block captured': complete}
        if complete:
            facts['every chain and effect sample finite'] = all(r['chain_finite'] and r['effect_finite'] for r in rows)
            auto = rows[3:on] if triggered else rows[3:]
            facts['route without FX trig opens the carrier'] = all(r['amp_in_chain'] == forced and r['chain_peak'] > 1e-4 for r in auto)
            if triggered:
                explicit = rows[on:disconnect]
                facts['explicit FX trig retains stock envelope through injection'] = all(r['amp_in_chain'] == r['amp_before'] for r in explicit)
                facts['explicit FX envelope survives the effects pass'] = all(r['amp_after_mix'] == r['amp_after_chain'] for r in explicit)
                facts['gate-off reaches silence while route stays connected'] = all(r['chain_peak'] < 0.5 / 32767 for r in rows[off + 3:retrig])
                facts['next FX trig reopens the carrier'] = max(r['chain_peak'] for r in rows[retrig:off2]) > 1e-4
                facts['disconnect and reconnect restores automatic routing'] = all(r['amp_in_chain'] == forced and r['chain_peak'] > 1e-4 for r in rows[reconnect + 1:])
        return {'ok': all(facts.values()), 'checks': facts, 'blocks': run['blocks'],
                'instructions': run.get('instructions'), 'wall_s': run.get('wall_s'),
                'halt': run.get('halt'), 'run_ok': run['ok'], 'recipient': target, 'rows': rows}

    a.json.parent.mkdir(parents=True, exist_ok=True)
    R.OUT.mkdir(parents=True, exist_ok=True)
    report = {'section7_sha256': build.sha, 'source': str(a.source), 'build_identity': identity,
              'digikit': {'path': str(digikit.resolve()), 'head': dk.head},
              'fixture': 'source tone on voice6; fresh native init; both SIMD recipient lanes',
              'global_frame_sha256': hashlib.sha256(a.global_frame.read_bytes()).hexdigest(),
              'fixture_sha256': hashlib.sha256(pathlib.Path(native_module.__file__).read_bytes()).hexdigest(),
              'script_sha256': hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest(),
              'harness_sha256': hashlib.sha256(pathlib.Path(H.__file__).read_bytes()).hexdigest(),
              'recipient_voices': targets, 'cases': {}, 'targets': {}}
    with tempfile.TemporaryDirectory(dir=a.json.parent) as tmp:
        reader, _, _ = m1.reader_code(False, pathlib.Path(tmp))
        m2mach = m2.Machine(dk, stock, reader, R.testtable.table())
        snap = a.json.with_suffix('.native-init.snap')
        if snap.exists() or snap.with_suffix('.json').exists():
            raise ValueError('fresh native init evidence already exists; use a new output path')
        with H.Fixture() as init_fixture:
            initialized = m2.run_init(m2mach, snap, True, 0)
            init_meta = {k: v for k, v in initialized.items() if k != 'runner'}
            init_meta['semantic_corrections'] = dict(init_fixture.counts)
            stack = initialized['runner'].state.uregs.get(23)
            if not isinstance(stack, fx.Const):
                raise ValueError('fresh native caller stack is not concrete')
            init_meta['i7'] = stack.value
        if not init_meta['ok'] or init_meta['halt'] != 'return without followed call at 0x1c1733':
            raise ValueError('fresh native engine initialization failed')
        report['native_init'] = init_meta
        report['snapshot_sha256'] = hashlib.sha256(snap.read_bytes()).hexdigest()
        init_meta.update(stock_sha256=identity['stock']['sha256'],
                         helper_sha256=report['fixture_sha256'],
                         snapshot_sha256=report['snapshot_sha256'])
        with H.Fixture() as fixture, NativeInputs() as native_inputs:
            for target in targets:
                cases = {}
                report['targets'][str(target)] = {'cases': cases}
                if target == 0:
                    report['cases'] = cases
                for name in a.only.split(','):
                    if name not in ('automatic', 'triggered'):
                        raise SystemExit('unknown case ' + name)
                    native_inputs.label('reverb-recipient-%d' % target, name)
                    init = R.init_on(snap, m2mach, R.Image(dk, build.stream), warm=True)
                    cases[name] = run_case(init, name, target)
                    print(target, name, json.dumps(cases[name]['checks']), flush=True)
                    report['runtime_inputs'] = native_inputs.report()
                    report['semantic_corrections'] = dict(fixture.counts)
                    a.json.write_text(json.dumps(report, indent=1, allow_nan=False) + '\n')
                report['targets'][str(target)]['ok'] = all(case['ok'] for case in cases.values())
    report['ok'] = all(value['ok'] for value in report['targets'].values())
    a.json.write_text(json.dumps(report, indent=1) + '\n')
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

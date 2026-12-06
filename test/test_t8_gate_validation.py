"""Run the actual nested ship-gate validator without an emulator or private firmware.

These reports are synthetic. The native-global fixture uses its real validator;
only the subprocess runner is replaced, so local binding/import/path mistakes in
ship_gate.py and false acceptance of incomplete evidence are exercised directly.
"""
import ast
import copy
import hashlib
import importlib.util
import json
import math
import pathlib
import re
import struct
import sys
from types import SimpleNamespace

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def digest(value):
    return hashlib.sha256(value).hexdigest()


@pytest.fixture
def validator(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("emu_t8_fx_frame", ROOT / "scripts/emu_t8_fx_frame.py")
    frame_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(frame_module)
    monkeypatch.setitem(sys.modules, "emu_t8_fx_frame", frame_module)
    main = bytes(range(256)) * ((frame_module.COPY_END-frame_module.MAIN_BASE)//256+1)
    from test.test_t8_native_fixture_validation import add_native_fixture, load_validator
    monkeypatch.setitem(sys.modules, "t8_stress_validation", load_validator())
    clip_spec = importlib.util.spec_from_file_location("t8_native_clip", ROOT / "scripts/t8_native_clip.py")
    clip = importlib.util.module_from_spec(clip_spec)
    clip_spec.loader.exec_module(clip)
    monkeypatch.setitem(sys.modules, "t8_native_clip", clip)
    native_code = [dict(start_sw=a, end_sw=b, bytes=2*(b-a), sha256=h) for a,b,h in clip.CODE_RANGES]
    inputs = [clip.bits(((i % 127)-63)/100) for i in range(64*160)]
    outputs = [clip.transfer(word) for word in inputs]
    clip_report = clip.make_report(inputs, outputs, 128, native_code, len(inputs))
    dsp, build, stock7 = b"synthetic DSP", b"synthetic build", b"synthetic stock DSP"
    stock, snapshot = tmp_path / "stock.syx", tmp_path / "snapshot.snap"
    stock.write_bytes(b"synthetic stock")
    snapshot.write_bytes(b"synthetic snapshot")
    frame = bytearray(frame_module.FRAME_BYTES)
    for n, offset in enumerate(frame_module.OFFSETS):
        struct.pack_into(">H", frame, offset, (n+1)*256)
    globals_report = frame_module.capture_report(
        bytes(frame), bytes(frame), main, main,
        stock_sha256=digest(stock.read_bytes()), snapshot_sha256=digest(snapshot.read_bytes()),
        blocks=12, faults=[], halt=None)
    globals_path, stress_path = tmp_path / "globals.json", tmp_path / "stress.json"
    globals_path.write_text(json.dumps(globals_report))
    checks = {key: True for key in (
        "stock master mix complete finite audible", "False master mix complete finite audible",
        "True master mix complete finite audible", "zero frame overruns", "zero omitted voices",
        "zero dry bypasses", "timing never changes any captured voice",
        "0 all captured source/FX/FM samples finite", "1 all captured source/FX/FM samples finite",
        "ONESHOT is audible before its route", "last reverb track is audible",
        "reverb release tail is audible", "32 complete release blocks captured",
        "stock master native clip exact and flat blocks justified",
        "False master native clip exact and flat blocks justified",
        "True master native clip exact and flat blocks justified",
        "stock master globally varies in both channels", "False master globally varies in both channels",
        "True master globally varies in both channels")}
    case = {"ok": True, "checks": checks, "runs": [
        {"timed": timed, "per_block": [{"end": 666667, "skips": 0, "mfx_skips": 0} for _ in range(160)],
         "main": {"words": 64*160, "invalid": 0, "nonzero": 100, "peak": .125, "sha256": digest(b"master output")}}
        for timed in (False, True)]}
    configurations = {}
    for n in (4, 6, 8):
        config = copy.deepcopy(case)
        config["stock_main"] = dict(words=64*160, invalid=0, nonzero=100, peak=.125, sha256=digest(b"stock master"))
        config["stock"] = {str(v): dict(tuning_correct=True, tempo_correct=True,
            raw=dict(words=32*160, invalid=0, nonzero=100, peak=.1, sha256=digest(str(v).encode()+b"raw")),
            post=dict(words=64*160, invalid=0, nonzero=100, peak=.1, sha256=digest(str(v).encode()+b"post")))
            for v in (9, 10, 11, 12, 1, 2, 3, 5)[:n]}
        for audio in [config["stock_main"], *[run["main"] for run in config["runs"]]]:
            values = [clip.f32(word) for word in outputs]
            audio.update(words=len(outputs), invalid=0, nonzero=sum(value != 0 for value in values),
                         peak=max(abs(value) for value in values), sha256=clip.digest(outputs),
                         native_clip=copy.deepcopy(clip_report))
            channels = []
            for channel in range(2):
                words = [word for b in range(160) for word in outputs[64*b+32*channel:64*b+32*(channel+1)]]
                values = [clip.f32(word) for word in words]
                mean = sum(values)/len(values)
                channels.append(dict(distinct=len(set(words)),
                    ac_rms=math.sqrt(sum((value-mean)**2 for value in values)/len(values)),
                    active_blocks=126, active_blocks_nonconstant=True, constant_active_blocks=[]))
            audio["channels"] = channels
        for run_report in config["runs"]:
            run_report["voices"] = copy.deepcopy(config["stock"])
        configurations[f"T8-{n}FM"] = config
    report = dict(ok=True, section7_sha256=digest(dsp), stock_sha256=digest(stock.read_bytes()), build_sha256=digest(build),
                  main_sha256=digest(main), global_frame_sha256=digest(globals_path.read_bytes()),
                  global_frame=globals_report, frame_cycles=666667, memory_scale=.9,
                  guard_override=False, diagnostic_only=False, blocks=160,
                  note_blocks=[1,41,81,121], release_block=128, configs=configurations)
    add_native_fixture(report, tmp_path, stock_sha256=digest(stock.read_bytes()),
                       stock7_sha256=digest(stock7), candidate7_sha256=digest(dsp))
    calls = []
    def run(name, cmd, logs, **kwargs):
        calls.append(name)
        return 0, "synthetic runner finished"
    namespace = dict(hashlib=hashlib, json=json, pathlib=pathlib, re=re, run=run,
                     t8_globals_cmd=[], t8_stress_cmd=[], logs=tmp_path, ui_env={},
                     t8_globals_json=globals_path, t8_stress_json=stress_path,
                     sec3=main, sec7=dsp, stock7=stock7, sha=digest(build), a=SimpleNamespace(stock=stock), snap=snapshot)
    tree = ast.parse((ROOT / "scripts/ship_gate.py").read_text())
    bodies = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "t8_stress_body"]
    assert len(bodies) == 1
    exec(compile(ast.Module(body=[bodies[0]], type_ignores=[]), "ship_gate.py", "exec"), namespace)
    def invoke():
        stress_path.write_text(json.dumps(report))
        return namespace["t8_stress_body"](tmp_path / "trace")
    return report, invoke, calls, globals_path


def timed(report):
    return report["configs"]["T8-8FM"]["runs"][1]


def test_real_gate_body_executes_both_runner_calls_and_accepts_complete_report(validator):
    _, invoke, calls, _ = validator
    assert invoke()[0] is True
    assert calls == ["T8 native global FX frame", "T8 FM and FX stress"]


@pytest.mark.parametrize("change", [
    lambda r: r.update(ok=False),
    lambda r: r.pop("native_fixture"),
    lambda r: timed(r)["main"].pop("native_clip"),
    lambda r: timed(r)["main"]["native_clip"]["inputs"].__setitem__(100, 0),
    lambda r: timed(r)["main"]["native_clip"]["outputs"].__setitem__(100, 0),
    lambda r: timed(r)["main"]["native_clip"].update(different_words=1),
    lambda r: timed(r)["main"]["native_clip"].update(constant_checks=1),
    lambda r: timed(r)["main"]["native_clip"]["native_code"][0].update(sha256="0"*64),
    lambda r: timed(r)["main"]["native_clip"]["constants"][0].__setitem__(1, 0),
    lambda r: r["configs"]["T8-8FM"]["checks"].pop("True master native clip exact and flat blocks justified"),
    lambda r: r["native_fixture"]["init"].update(ok=False),
    lambda r: r["native_fixture"]["runtime"]["runs"].pop(),
    lambda r: r["configs"]["T8-8FM"]["stock_main"].pop("channels"),
    lambda r: r["configs"]["T8-8FM"]["stock_main"]["channels"][1].update(active_blocks_nonconstant=False),
    lambda r: timed(r)["main"]["channels"][1].update(ac_rms=0),
    lambda r: timed(r)["main"]["channels"][1].update(distinct=1),
    lambda r: timed(r)["main"]["channels"][1].update(active_blocks=125),
    lambda r: timed(r)["main"]["channels"].pop(),
    lambda r: r.update(stock_sha256="0"*64),
    lambda r: r.update(note_blocks=[1]),
    lambda r: r.update(release_block=160),
    lambda r: r["configs"]["T8-8FM"]["checks"].pop("reverb release tail is audible"),
    lambda r: r["configs"]["T8-8FM"]["checks"].pop("0 all captured source/FX/FM samples finite"),
    lambda r: r["configs"]["T8-8FM"].pop("stock_main"),
    lambda r: r["configs"]["T8-8FM"]["stock_main"].update(invalid=1),
    lambda r: r["configs"]["T8-8FM"]["stock"].pop("9"),
    lambda r: r["configs"]["T8-8FM"]["stock"]["9"]["post"].update(nonzero=0),
    lambda r: r["configs"]["T8-8FM"]["stock"]["9"].update(tuning_correct=False),
    lambda r: timed(r)["voices"].pop("9"),
    lambda r: timed(r)["voices"]["9"].update(tempo_correct=False),
    lambda r: timed(r)["voices"]["9"]["raw"].update(words=32*159),
    lambda r: timed(r)["voices"]["9"]["post"].update(invalid=1),
    lambda r: timed(r)["voices"]["9"]["post"].update(sha256="0"*64),
    lambda r: r["configs"].pop("T8-6FM"),
    lambda r: r["configs"].update(unexpected={}),
    lambda r: r.update(blocks=6),
    lambda r: r.update(guard_override=True),
    lambda r: r.update(diagnostic_only=True),
    lambda r: r.update(frame_cycles=666668),
    lambda r: r.update(memory_scale=.8),
    lambda r: r.update(main_sha256="0"*64),
    lambda r: r.update(section7_sha256="0"*64),
    lambda r: r.update(build_sha256="0"*64),
    lambda r: r.update(global_frame_sha256="0"*64),
    lambda r: r["configs"]["T8-8FM"]["checks"].update({"zero omitted voices": False}),
    lambda r: timed(r)["per_block"].pop(),
    lambda r: timed(r)["per_block"][0].update(skips=1),
    lambda r: timed(r)["per_block"][0].update(mfx_skips=1),
    lambda r: timed(r)["per_block"][0].update(end=666668),
    lambda r: timed(r)["per_block"][0].pop("skips"),
    lambda r: timed(r).update(timed=False),
    lambda r: timed(r).pop("main"),
    lambda r: timed(r)["main"].update(sha256="0"*64),
    lambda r: timed(r)["main"].update(sha256=""),
    lambda r: timed(r)["main"].update(sha256="g"*64),
    lambda r: timed(r)["main"].update(sha256=None),
    lambda r: timed(r)["main"].update(words=64*159),
    lambda r: timed(r)["main"].update(invalid=1),
    lambda r: timed(r)["main"].update(peak=0),
    lambda r: r["configs"]["T8-8FM"]["runs"].pop(),
])
def test_incomplete_or_tampered_stress_reports_fail(change, validator):
    report, invoke, _, _ = validator
    change(report)
    assert invoke()[0] is False


def test_actual_gate_accepts_a_proved_saturated_block_with_global_variation(validator):
    report, invoke, _, _ = validator
    assert invoke()[0] is True
    clip = sys.modules['t8_native_clip']
    audio = report['configs']['T8-8FM']['stock_main']
    inputs = list(audio['native_clip']['inputs'])
    inputs[64*18:64*18+32] = [clip.bits(-2.0)]*32
    outputs = [clip.transfer(word) for word in inputs]
    audio['native_clip'] = clip.make_report(inputs, outputs, 128,
        audio['native_clip']['native_code'], len(inputs))
    values = [clip.f32(word) for word in outputs]
    audio.update(nonzero=sum(value != 0 for value in values), peak=max(abs(value) for value in values),
                 sha256=clip.digest(outputs))
    channels = []
    for channel in range(2):
        words = [word for b in range(160) for word in outputs[64*b+32*channel:64*b+32*(channel+1)]]
        values = [clip.f32(word) for word in words]
        mean = sum(values)/len(values)
        flat = [b for b in range(2,128) if len(set(outputs[64*b+32*channel:64*b+32*(channel+1)])) == 1]
        channels.append(dict(distinct=len(set(words)),
            ac_rms=math.sqrt(sum((value-mean)**2 for value in values)/len(values)),
            active_blocks=126, active_blocks_nonconstant=not flat, constant_active_blocks=flat))
    audio['channels'] = channels
    assert audio['native_clip']['constant_active_blocks'][0]['justified'] is True
    assert invoke()[0] is True
    # A fake global-variation summary cannot justify a saturated DC channel.
    audio['channels'][0]['ac_rms'] = .5
    assert invoke()[0] is False


def test_real_native_global_validator_rejects_stale_input_before_stress(validator):
    _, invoke, calls, globals_path = validator
    report = json.loads(globals_path.read_text())
    report["main_sha256"] = "0"*64
    globals_path.write_text(json.dumps(report))
    good, detail = invoke()
    assert good is False and "invalid native global-FX frame" in detail
    assert calls == ["T8 native global FX frame"]


@pytest.fixture
def dcut_validator(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("t8_dcut_validation", ROOT / "scripts/t8_dcut_validation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setitem(sys.modules, "t8_dcut_validation", module)
    main, stock = b"synthetic main", b"synthetic stock main"
    sequence = [0x7f00,0x8000,0xc800,0x1800,0xfe00,0]
    trajectories = {"crossings":sequence+list(reversed(sequence)),
                    "old_lp":[0,0x1800,0x4000,0x7f00,0x4000,0x1800,0]}
    smooth = dict(ok=True,native_entry=0x400db12a,arithmetic_mode="ColdFire MACSR=0x20",
                  stock_main_sha256=digest(stock),random_full_state_cases=1024,stock_scope_cases=6,
                  dcut_other_cells_stock_exact=True,
                  trajectories={key:[{"target":value,"steps":[[value,value<<16] for _ in range(32)]}
                                     for value in targets] for key,targets in trajectories.items()})
    report = dict(ok=True,faults=0,main_sha256=digest(main),
        labels={"0":"-127","127":"0","128":"+1","254":"+127"},
        native_getter=[[v,v if v!=65535 else 0xffffffff] for v in (0,0x7f00,0x8000,0xc800,0xfe00,0xffff)],
        turns=[{"before":0x7f00,"after":after,"delta":delta} for _ in range(18)
               for after,delta in ((0x8000,1),(0x7e00,-1))],held=[0xc800,0xc700],
        multiple_held={"before":[0xc700,0xfe00],"after":[0xc600,0xfd00]},saved_locks=[0xc600,0xfd00],
        native_loader=[[v,v if v<=0xfe00 else 0xffff] for v in (0x7fff,0x8000,0xfe00,0xfe01,0xfffe,0xffff)],
        neighbor_slots_preserved=[77,79],saved_lp=0x1800,
        modulation=dict(ok=True,cases=18243,stock_register_parity=15203,legacy_lp_cases=1376,high_half_cases=1216,faults=0),
        smoothing=smooth,
        lock_eligibility=dict(ok=True,cases=9600,stock_register_parity=9360,high_half_cases=240,
                              recount_cases=8,copy_loop_cases=30,faults=0))
    recordings={}
    for name, values in (("LP",[0x4300,0x4500]),("HP",[0x8200,0x8400])):
        recordings[name]=dict(passed=True,range=name,main_sha256=digest(main),faults=[],halt=None,
            recorded={str(i):v for i,v in enumerate(values)},
            outbound={str(i):{"target":v,"cutoff":v,"voice":0,"period":i} for i,v in enumerate(values)},
            step_lock_counts=[1,1]+[0]*126,
            native_apply=[{"voice":0,"step":i,"entries":[[78,v]]} for i,v in enumerate(values)],
            automatic_voice_context=[{"voice":0,"sound":0x42100000,"machine":21,"filter":14}],
            frame_oracle={"ok":True,"frames":64,"faults":{},
                          "rows":[[values[i%2],values[i%2],values[i%2]<<16] for i in range(64)]})
    report["recordings"]=recordings
    record_cmds={name:([],tmp_path/f"live-record-{name}.json") for name in ("LP","HP")}
    calls=[]
    def run(name,*args,**kwargs):
        calls.append(name)
        return 0,"synthetic panel finished"
    ns=dict(run=run,t8_dcut_cmd=[],logs=tmp_path,ui_env={},t8_dcut_dir=tmp_path,
            json=json,hashlib=hashlib,sec3=main,stock3=stock,t8_dcut_record_cmds=record_cmds)
    tree=ast.parse((ROOT/"scripts/ship_gate.py").read_text())
    body=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=="t8_dcut_body")
    exec(compile(ast.Module(body=[body],type_ignores=[]),"ship_gate.py","exec"),ns)
    def invoke():
        (tmp_path/"result.json").write_text(json.dumps(report))
        for name, (_, path) in record_cmds.items():
            path.unlink(missing_ok=True)
            if name in report.get("recordings", {}):
                path.write_text(json.dumps(report["recordings"][name]))
        return ns["t8_dcut_body"](tmp_path/"trace")
    return report,invoke,calls


def test_real_dcut_body_requires_complete_native_extensions(dcut_validator):
    _,invoke,calls=dcut_validator
    assert invoke()[0] is True
    assert calls==["T8 D CUT panel","T8 D CUT LP live recording","T8 D CUT HP live recording"]


@pytest.mark.parametrize("change",[
    lambda r:r.pop("modulation"),
    lambda r:r["modulation"].update(ok=False),
    lambda r:r["modulation"].update(cases=18242),
    lambda r:r["modulation"].update(stock_register_parity=0),
    lambda r:r["modulation"].update(legacy_lp_cases=0),
    lambda r:r["modulation"].update(high_half_cases=0),
    lambda r:r["modulation"].update(faults=1),
    lambda r:r.pop("lock_eligibility"),
    lambda r:r["lock_eligibility"].update(ok=False),
    lambda r:r["lock_eligibility"].update(cases=9599),
    lambda r:r["lock_eligibility"].update(stock_register_parity=0),
    lambda r:r["lock_eligibility"].update(high_half_cases=0),
    lambda r:r["lock_eligibility"].update(recount_cases=0),
    lambda r:r["lock_eligibility"].update(copy_loop_cases=29),
    lambda r:r["lock_eligibility"].update(faults=1),
    lambda r:r.pop("recordings"),
    lambda r:r["recordings"].pop("HP"),
    lambda r:r["recordings"].pop("LP"),
    lambda r:r["recordings"]["HP"].update(passed=False),
    lambda r:r["recordings"]["HP"].update(main_sha256="0"*64),
    lambda r:r["recordings"]["HP"].update(faults=["fault"]),
    lambda r:r["recordings"]["HP"].update(halt="halt"),
    lambda r:r["recordings"]["HP"]["recorded"].pop("0"),
    lambda r:r["recordings"]["HP"]["outbound"]["0"].update(target=0),
    lambda r:r["recordings"]["HP"]["step_lock_counts"].__setitem__(0,0),
    lambda r:r["recordings"]["HP"]["native_apply"][0].update(entries=[]),
    lambda r:r["recordings"]["HP"]["frame_oracle"].update(ok=False),
    lambda r:r["recordings"]["HP"]["frame_oracle"].update(faults={"wire":1}),
    lambda r:r["recordings"]["HP"]["frame_oracle"].update(frames=0),
    lambda r:r["recordings"]["HP"]["frame_oracle"]["rows"].pop(),
    lambda r:r["recordings"]["HP"].update(automatic_voice_context=[]),
    lambda r:r["recordings"]["HP"]["automatic_voice_context"][0].update(filter=13),
    lambda r:r.pop("smoothing"),
    lambda r:r["smoothing"].update(ok=False),
    lambda r:r["smoothing"].update(stock_main_sha256="0"*64),
    lambda r:r["smoothing"].update(arithmetic_mode="unknown"),
    lambda r:r["smoothing"].update(random_full_state_cases=1023),
    lambda r:r["smoothing"].update(stock_scope_cases=5),
    lambda r:r["smoothing"].update(dcut_other_cells_stock_exact=False),
    lambda r:r["smoothing"]["trajectories"].pop("old_lp"),
    lambda r:r["smoothing"]["trajectories"]["crossings"].pop(),
    lambda r:r["smoothing"]["trajectories"]["crossings"][0]["steps"].pop(),
    lambda r:r["smoothing"]["trajectories"]["crossings"][0]["steps"][0].__setitem__(0,65536),
    lambda r:r.update(main_sha256="0"*64),
])
def test_dcut_wrapper_rejects_incomplete_or_stale_native_evidence(change,dcut_validator):
    report,invoke,_=dcut_validator
    change(report)
    assert invoke()[0] is False


def test_report_validators_are_loaded_before_gate_setup_snapshot():
    # A fresh process catches late imports even when another test already
    # imported a validator. gate_cache rejects any new repo module in a body.
    import os
    import subprocess
    code = """import sys
from pathlib import Path
sys.path.insert(0, 'scripts')
import ship_gate
owned=ship_gate.repo_modules()
for name in ('emu_t8_fx_frame.py','t8_dcut_validation.py','t8_stress_validation.py','t8_amp_validation.py','t8_native_clip.py'):
    assert str((Path('scripts')/name).resolve()) in owned, name
"""
    subprocess.run([sys.executable,"-c",code],cwd=ROOT,check=True,
                   env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1"})

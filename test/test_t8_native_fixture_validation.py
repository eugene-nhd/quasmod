"""Synthetic receipt controls for the lightweight native-fixture validator.

No emulator, SDK, donor firmware, or executable snapshot is imported or created.
The builder is shared with the actual ship-gate-body tests. Dummy artifacts are
explicitly synthetic; these tests prove validator behavior, not DSP behavior.
"""
from __future__ import annotations
import copy
import hashlib
import importlib.util
import json
import random
from pathlib import Path
import shutil
import struct

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
MASK = 0xffffffff


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_validator():
    spec = importlib.util.spec_from_file_location("t8_native_fixture_validator", SCRIPTS / "t8_stress_validation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def width_rows():
    # Frozen synthetic ISA encodings, checked against the actual microprobe
    # receipt; arithmetic expectations below are independent of its handlers.
    rows = []
    for typ in ("4b", "3b", "15b"):
        for write in (0, 1):
            for offset in (-2, 3):
                for post in ((0, 1) if typ != "15b" else (0,)):
                    if typ == "4b": raw = 0x683e003f | write << 23 | post << 22 | (offset & 63) << 11
                    elif typ == "3b": raw = 0x483e403f | write << 15 | post << 28
                    else: raw = 0x98880000 | write << 24 | (offset & 127)
                    for nw32 in (False, True):
                        scale = 8 if typ == "3b" else (4 if nw32 else 1)
                        address = 0x80010000 + (0 if post else offset * scale)
                        direction = "write" if write else "read"
                        operations = [[direction, address, 8 if typ == "3b" else 4]]
                        if typ == "15b": operations.append([direction, address + 4, 4])
                        rows.append(dict(type=typ,raw=hex(raw),nw32=nw32,write=write,offset=offset,
                                         post=post,memory_operations=operations,
                                         index_after=0x80010000 + (offset * scale if post else 0)))
    return rows


def generic_modify_rows():
    rows = []
    def add(name, typ, bank, base, delta, *, eligible=True, scale=4, inplace=False, width=""):
        raw = (0x43f17000000 if typ == "7a" else 0x43f173f) | ((1 << (38 if typ == "7a" else 22)) if bank else 0)
        if inplace: raw &= ~(7 << (24 if typ == "7a" else 8))
        if width == "nw": raw |= 1 << 39
        if width == "sw": raw |= 1 << 23
        original = (base + scale * delta) & MASK
        expected = (base + delta) & MASK if eligible else original
        rows.append(dict(name=name,type=typ,raw=hex(raw),eligible=eligible,original=hex(original),
                         expected=hex(expected),observed=hex(expected),other_registers_exact=True))
    for typ in ("7a", "7b"):
        for bank in (0, 8):
            for delta in (1, -1, 128, -248, 0x25b668):
                add(f"{typ}-bank{bank}-m{delta}",typ,bank,0x800587e0,delta)
            add(f"{typ}-inplace-bank{bank}",typ,bank,0x25b668,4,inplace=True)
            add(f"{typ}-wrap32-bank{bank}",typ,bank,0xfffffff0,32)
            add(f"{typ}-outside-pc-bank{bank}",typ,bank,0x25b668,4,eligible=False)
            add(f"{typ}-already-unscaled-bank{bank}",typ,bank,0x25b668,4,eligible=False,scale=1)
    for bank in (0, 8):
        for width, scale in (("nw", 4), ("sw", 2)):
            add(f"explicit-{width}-bank{bank}","7a",bank,0x25b668,3,eligible=False,scale=scale,width=width)
    add("nonzero-L-excluded","7a",0,0x25b668,4,eligible=False)
    return rows


def _write_metadata(report, parent):
    init = report["native_fixture"]["init"]
    file_fields = {"snapshot_file", "snapshot_sha256", "metadata_file", "metadata_sha256"}
    metadata = Path(parent) / init["metadata_file"]
    metadata.write_text(json.dumps({k:v for k,v in init.items() if k not in file_fields},sort_keys=True)+"\n")
    init["metadata_sha256"] = digest(metadata.read_bytes())


def add_native_fixture(report, tmp_path, *, stock_sha256, stock7_sha256, candidate7_sha256, scripts=None):
    """Add a complete synthetic receipt; safe for existing AST gate-body tests."""
    scripts = Path(scripts) if scripts is not None else SCRIPTS
    tmp_path = Path(tmp_path); tmp_path.mkdir(parents=True,exist_ok=True)
    validator = load_validator()
    helper_sha = digest((scripts / "t8_sharc_fixture.py").read_bytes())
    harness_sha = digest((scripts / "emu_t8_fx_stress.py").read_bytes())
    snapshot = tmp_path / "synthetic-native-init.snap"
    snapshot.write_bytes(b"SYNTHETIC UNIT FIXTURE: this is not an emulator snapshot\n")
    init = dict(ok=True,instructions=5019618,halt="return without followed call at 0x1c1733",
                accelerated=True,stock_sha256=stock_sha256,helper_sha256=helper_sha,i7=0x2ffef0,
                additive_entries={"0x1c47be":3212,"0x1c48e2":6395,"0x1c4a0c":3212},
                semantic_corrections={"type4b_normal":778,**{"raw_corrections_"+pc:n for pc,n in validator.INIT_CORRECTIONS.items()}},
                snapshot_file=snapshot.name,snapshot_sha256=digest(snapshot.read_bytes()),
                metadata_file="synthetic-native-init.json")
    opcodes = validator.source_opcodes(scripts)
    native = []
    for pc, raw in opcodes.items():
        for base, delta in ((0x800587e0,1),(0x25b668,-1),(0x800587e0,-248),(0,0x25b668),(0xfffffff0,32)):
            expected = (base + delta) & MASK
            native.append(dict(pc=hex(pc),raw=hex(raw),type="7a" if raw > MASK else "7b",base=hex(base),
                               delta=delta,original=hex((base+4*delta)&MASK),expected=hex(expected),
                               observed=hex(expected),other_registers_exact=True))
    guards = [dict(name=typ+"-"+name,declined=True,state_unchanged=True)
              for typ in ("7a","7b") for name in ("conditional","unknown-index","unknown-modifier","unknown-length",
                  "symbolic-index","symbolic-modifier","symbolic-length","missing-index","missing-modifier","missing-length")]
    guards += [dict(name=typ+"-unknown-result",declined=True,state_unchanged=True) for typ in ("7a","7b")]
    guards.append(dict(name="unrelated-form",declined=True,state_unchanged=True))
    modify = dict(schema=1,stock_section7_sha256=stock7_sha256,fixture_sha256=helper_sha,
        probe_sha256=digest((scripts/"t8_sharc_modify_probe.py").read_bytes()),
        native_site_count=32,native_cases=native,generic_cases=generic_modify_rows(),guard_cases=guards,
        identity_guards=[dict(pc=hex(pc),changed_opcode_rejected=True,state_unchanged=True) for pc in opcodes],
        clear_guard_cases=[dict(name=n,only_explicit_write=True) for n in
                           ("unknown-M12","symbolic-M12","missing-M12","other-PC","private-Y-state")],
        counter_check={"zero_delta_visit_increment":1,"zero_delta_correction_increment":0},
        native_negative_controls=160,generic_negative_controls=28,firmware_changed=False,pinned_emulator_changed=False,
        checks={n:True for n in ("native_identity","native_arithmetic","native_other_registers_exact",
             "generic_arithmetic","generic_other_registers_exact","exclusion_guards","changed_opcodes_rejected",
             "clear_exclusions","zero_delta_not_counted_as_correction","context_restored")})
    canaries=[(0x3f000000+k)&MASK for k in list(range(-4,0))+list(range(1024,1028))]
    clear=[]
    fields=("zero_words","baseline_zero_words","missing_companion_writes","memory_writes","baseline_memory_writes")
    for mode, values in (("simd",(1024,512,512,1024,784)),("scalar",(512,512,0,512,512)),("nonzero",(0,0,0,784,784))):
        clear.append(dict(mode=mode,ok=True,entry_pc="0x1c1f36",pc="0x1c1f99",steps=537,
                          registers_equal=True,special_equal=True,canaries_equal=True,canaries=canaries[:],
                          **dict(zip(fields,values))))
    conversion=[]
    for pair in range(5):
        values=[struct.unpack('<I',struct.pack('<f',(-1 if channel else 1)*(0x10000000+pair*0x1000000+j*0x10000)/2**31))[0]
                for channel in range(2) for j in range(32)]
        conversion.append(dict(pair=pair,source=0x2c0678 if pair==0 else 0x2c18e8+8*(pair-1),dest=0x268538+256*pair,
                               ok=True,entry_pc="0x1c9d00",pc="0x123456",steps=200,got=values[:],expected=values,
                               callee_saved_exact=True,native_frame_restored=True))
    pointers=[0x268538+128*k for k in range(10)]
    native_probes=dict(schema=1,stock_section7_sha256=stock7_sha256,fixture_sha256=helper_sha,harness_sha256=harness_sha,
        probe_sha256=digest((scripts/"t8_sharc_native_probe.py").read_bytes()),snapshot_sha256=init["snapshot_sha256"],
        clear_rows=clear,conversion_rows=conversion,distinct_input_samples=320,publication=pointers,
        publication_entry_pc="0x1c9f8d",publication_pc="0x1c9fa7",publication_steps=20,
        null_publication_controls=[dict(null_index=i,rejected=True) for i in [*range(10),"all"]],
        firmware_changed=False,pinned_emulator_changed=False,
        checks={n:True for n in ("native_clear_all_words","native_clear_negative_control","clear_registers_exact",
                "clear_canaries_exact","clear_scalar_and_nonzero_unchanged","native_conversion_exact",
                "native_pointer_publication","null_publication_rejected","context_restored",
                "clear_memory_writes_counted_once","native_converter_return")})
    # Synthetic counterpart of the independent 26-pattern native byte proof.
    patterns = [[0]*16,[1]*16] + [[int(i==voice) for i in range(16)] for voice in range(16)]
    rng=random.Random(83423)
    patterns += [[rng.randrange(256) for _ in range(16)] for _ in range(8)]
    byte_rows=[]
    for case,values in enumerate(patterns):
        expected=[0xa5]*104
        for offset in (0,32,64,80):expected[4+offset:20+offset]=[0]*16
        expected[20:36]=values
        baseline=expected[:]
        for offset in (0,16,32,64,80):
            for index in range(1,16,2):baseline[4+offset+index]=values[index] if offset==0 else 0xa5
        byte_rows.append(dict(case=case,input=values,expected_bytes=expected,actual_bytes=expected[:],
                              baseline_bytes=baseline,steps=63,companion_operations=48,
                              registers_exact_except_loaded_s2=True,s2=values[15],special_exact=True))
    byte_opcodes={0x1c9abd:0x413e96b00000,0x1c9ac3:0x48be96b00000,0x1c9ac6:0x487e96b00000,
                  0x1c9ac9:0x417e01300000,0x1c9acc:0x60be81300000,0x1c9acf:0x50fe96b00000}
    byte_probes=dict(schema=1,stock_section7_sha256=stock7_sha256,fixture_sha256=helper_sha,
        probe_sha256=digest((scripts/"t8_sharc_byte_probe.py").read_bytes()),snapshot_sha256=init["snapshot_sha256"],
        native_opcodes={hex(pc):hex(raw) for pc,raw in byte_opcodes.items()},rows=byte_rows,
        scalar_unchanged=True,changed_opcode_rejections=list(byte_opcodes),
        firmware_changed=False,pinned_emulator_changed=False,
        checks={name:True for name in ("all16_gates_exact","negative_control_misses_odd_gates",
                "registers_special_index_exact","canaries_exact","scalar_unchanged","changed_opcodes_rejected")})
    runtime=dict(input_pointers=pointers,words_per_block=320,stream="disconnected zero hardware input",
        runs=[dict(config=name,role=role,section7_sha256=stock7_sha256 if role=="stock" else candidate7_sha256,
                   i7=init["i7"],blocks=report["blocks"],input_pointer_checks=report["blocks"],
                   input_words_refreshed=320*report["blocks"],fixed_stack=True)
              for name in report["configs"] for role in ("stock","untimed","timed")])
    report.update(fixture_script_sha256=harness_sha,width_microprobes=dict(ok=True,cases=40,rows=width_rows()),
        native_fixture=dict(schema=1,helper_sha256=helper_sha,stock_section7_sha256=stock7_sha256,
                            init=init,modify_probes=modify,native_probes=native_probes,byte_gate_probes=byte_probes,runtime=runtime))
    _write_metadata(report,tmp_path)
    return report


@pytest.fixture
def evidence(tmp_path):
    stock, stock7, candidate7 = b"synthetic stock SysEx", b"synthetic stock DSP", b"synthetic candidate DSP"
    kwargs=dict(stock_sha256=digest(stock),stock_section7_sha256=digest(stock7),candidate_section7_sha256=digest(candidate7))
    report=dict(blocks=160,configs={name:{} for name in ("T8-4FM","T8-6FM","T8-8FM")})
    add_native_fixture(report,tmp_path,stock_sha256=kwargs["stock_sha256"],stock7_sha256=kwargs["stock_section7_sha256"],candidate7_sha256=kwargs["candidate_section7_sha256"])
    assert load_validator().validate_native_fixture(report,tmp_path/"stress.json",**kwargs) is True
    return report,tmp_path,kwargs


def validate(evidence):
    report,parent,kwargs=evidence
    return load_validator().validate_native_fixture(report,parent/"stress.json",**kwargs)


def test_complete_synthetic_receipt_is_accepted(evidence):
    assert validate(evidence) is True


def at(report,path):
    node=report
    for name in path:node=node[name]
    return node


BAD_FIELDS = [
    (("fixture_script_sha256",),"0"*64),
    (("native_fixture","schema"),2),
    (("native_fixture","helper_sha256"),"0"*64),
    (("native_fixture","stock_section7_sha256"),"0"*64),
    (("width_microprobes","ok"),False),
    (("width_microprobes","cases"),39),
    (("width_microprobes","rows",0,"type"),"invalid"),
    (("width_microprobes","rows",0,"raw"),"0x0"),
    (("width_microprobes","rows",0,"offset"),5),
    (("width_microprobes","rows",0,"memory_operations",0,1),0),
    (("width_microprobes","rows",0,"memory_operations",0,2),8),
    (("width_microprobes","rows",0,"index_after"),0),
]
for field,value in (("ok",False),("instructions",5019617),("halt","stopped"),("accelerated",1),
                    ("stock_sha256","0"*64),("helper_sha256","0"*64),("i7",0x2ffef1)):
    BAD_FIELDS.append((("native_fixture","init",field),value))
BAD_FIELDS += [
    (("native_fixture","init","additive_entries","0x1c47be"),3211),
    (("native_fixture","init","semantic_corrections","type4b_normal"),777),
    (("native_fixture","init","semantic_corrections","raw_corrections_0x1c8ca6"),14),
]
for group in ("modify_probes","native_probes","byte_gate_probes"):
    for field,value in (("schema",2),("stock_section7_sha256","0"*64),("fixture_sha256","0"*64),
                        ("probe_sha256","0"*64),("firmware_changed",True),("pinned_emulator_changed",True)):
        BAD_FIELDS.append((("native_fixture",group,field),value))
BAD_FIELDS += [
    (("native_fixture","modify_probes","native_cases",0,"raw"),"0x0"),
    (("native_fixture","modify_probes","native_cases",0,"observed"),"0x0"),
    (("native_fixture","modify_probes","native_cases",0,"original"),"0x0"),
    (("native_fixture","modify_probes","native_cases",0,"other_registers_exact"),False),
    (("native_fixture","modify_probes","native_site_count"),28),
    (("native_fixture","modify_probes","native_negative_controls"),159),
    (("native_fixture","modify_probes","generic_negative_controls"),27),
    (("native_fixture","modify_probes","generic_cases",0,"observed"),"0x0"),
    (("native_fixture","modify_probes","generic_cases",0,"eligible"),False),
    (("native_fixture","modify_probes","generic_cases",0,"name"),"arbitrary replacement"),
    (("native_fixture","modify_probes","generic_cases",0,"raw"),"0x0"),
    (("native_fixture","modify_probes","guard_cases",0,"declined"),False),
    (("native_fixture","modify_probes","guard_cases",0,"name"),"arbitrary replacement"),
    (("native_fixture","modify_probes","identity_guards",0,"state_unchanged"),False),
    (("native_fixture","modify_probes","clear_guard_cases",0,"only_explicit_write"),False),
    (("native_fixture","modify_probes","counter_check","zero_delta_correction_increment"),1),
    (("native_fixture","native_probes","harness_sha256"),"0"*64),
    (("native_fixture","native_probes","snapshot_sha256"),"0"*64),
    (("native_fixture","native_probes","clear_rows",0,"steps"),536),
    (("native_fixture","native_probes","clear_rows",0,"registers_equal"),False),
    (("native_fixture","native_probes","clear_rows",0,"special_equal"),False),
    (("native_fixture","native_probes","clear_rows",0,"canaries",0),0),
    (("native_fixture","native_probes","clear_rows",0,"missing_companion_writes"),0),
    (("native_fixture","native_probes","clear_rows",0,"memory_writes"),512),
    (("native_fixture","native_probes","clear_rows",0,"baseline_memory_writes"),1024),
    (("native_fixture","native_probes","conversion_rows",0,"got",0),0),
    (("native_fixture","native_probes","conversion_rows",0,"source"),0),
    (("native_fixture","native_probes","conversion_rows",0,"dest"),0),
    (("native_fixture","native_probes","conversion_rows",0,"pc"),"0x0"),
    (("native_fixture","native_probes","conversion_rows",0,"steps"),0),
    (("native_fixture","native_probes","conversion_rows",0,"callee_saved_exact"),False),
    (("native_fixture","native_probes","conversion_rows",0,"native_frame_restored"),False),
    (("native_fixture","native_probes","distinct_input_samples"),319),
    (("native_fixture","native_probes","publication",0),0),
    (("native_fixture","native_probes","publication_pc"),"0x0"),
    (("native_fixture","native_probes","null_publication_controls",0,"rejected"),False),
    (("native_fixture","runtime","input_pointers",0),0),
    (("native_fixture","runtime","words_per_block"),319),
    (("native_fixture","runtime","stream"),"invented input"),
]
for field,value in (("role","unknown"),("config","unknown"),("section7_sha256","0"*64),("i7",0x2fff00),
                    ("blocks",159),("input_pointer_checks",159),("input_words_refreshed",51199),("fixed_stack",1)):
    BAD_FIELDS.append((("native_fixture","runtime","runs",0,field),value))


BAD_FIELDS += [
    (("native_fixture","byte_gate_probes","snapshot_sha256"),"0"*64),
    (("native_fixture","byte_gate_probes","scalar_unchanged"),False),
    (("native_fixture","byte_gate_probes","native_opcodes","0x1c9abd"),"0x0"),
    (("native_fixture","byte_gate_probes","changed_opcode_rejections",0),0),
    (("native_fixture","byte_gate_probes","rows",0,"case"),1),
    (("native_fixture","byte_gate_probes","rows",0,"input",0),1),
    (("native_fixture","byte_gate_probes","rows",0,"expected_bytes",0),0),
    (("native_fixture","byte_gate_probes","rows",0,"actual_bytes",5),1),
    (("native_fixture","byte_gate_probes","rows",0,"baseline_bytes",21),0),
    (("native_fixture","byte_gate_probes","rows",0,"steps"),62),
    (("native_fixture","byte_gate_probes","rows",0,"companion_operations"),47),
    (("native_fixture","byte_gate_probes","rows",0,"registers_exact_except_loaded_s2"),False),
    (("native_fixture","byte_gate_probes","rows",0,"special_exact"),False),
    (("native_fixture","byte_gate_probes","rows",0,"s2"),1),
]


@pytest.mark.parametrize("path,value",BAD_FIELDS,ids=["/".join(map(str,p)) for p,_ in BAD_FIELDS])
def test_bad_values_flags_counters_and_identities_are_rejected(evidence,path,value):
    report,parent,_=evidence
    at(report,path[:-1])[path[-1]]=value
    if path[:2]==("native_fixture","init"):_write_metadata(report,parent)
    with pytest.raises(ValueError):validate(evidence)


@pytest.mark.parametrize("path",[
    ("native_fixture",),("width_microprobes",),("fixture_script_sha256",),
    *(("native_fixture",k) for k in ("init","modify_probes","native_probes","byte_gate_probes","runtime")),
    *(("native_fixture","modify_probes",k) for k in ("native_cases","generic_cases","guard_cases","identity_guards","clear_guard_cases")),
    *(("native_fixture","native_probes",k) for k in ("clear_rows","conversion_rows","null_publication_controls")),
    ("native_fixture","byte_gate_probes","rows"),
    ("native_fixture","byte_gate_probes","changed_opcode_rejections"),
    ("native_fixture","runtime","runs"),
])
def test_missing_proof_sections_fail(evidence,path):
    at(evidence[0],path[:-1]).pop(path[-1])
    with pytest.raises(ValueError):validate(evidence)


@pytest.mark.parametrize("group",["modify_probes","native_probes","byte_gate_probes"])
def test_each_missing_or_false_check_fails(evidence,group):
    checks=evidence[0]["native_fixture"][group]["checks"]
    for name in list(checks):
        checks.pop(name)
        with pytest.raises(ValueError):validate(evidence)
        checks[name]=False
        with pytest.raises(ValueError):validate(evidence)
        checks[name]=True


@pytest.mark.parametrize("key",["stock_sha256","stock_section7_sha256","candidate_section7_sha256"])
def test_expected_stock_and_candidate_image_must_match(evidence,key):
    evidence[2][key]="0"*64
    with pytest.raises(ValueError):validate(evidence)


@pytest.mark.parametrize("artifact",["snapshot","metadata"])
@pytest.mark.parametrize("action",["missing","tampered","traversal","absolute","symlink"])
def test_artifacts_are_present_hash_bound_and_local(evidence,artifact,action):
    report,parent,_=evidence;init=report["native_fixture"]["init"]
    path=parent/init[artifact+"_file"]
    if action=="missing":path.unlink()
    elif action=="tampered":path.write_bytes(b"tampered synthetic artifact")
    else:
        outside=parent.parent/(parent.name+"-outside");outside.write_bytes(path.read_bytes())
        if action=="traversal":init[artifact+"_file"]="../"+outside.name
        elif action=="absolute":init[artifact+"_file"]=str(outside)
        else:path.unlink();path.symlink_to(outside)
    with pytest.raises(ValueError):validate(evidence)


def test_hash_consistent_metadata_cannot_disagree_with_report(evidence):
    report,parent,_=evidence;init=report["native_fixture"]["init"];path=parent/init["metadata_file"]
    metadata=json.loads(path.read_text());metadata["instructions"]-=1
    path.write_text(json.dumps(metadata));init["metadata_sha256"]=digest(path.read_bytes())
    with pytest.raises(ValueError):validate(evidence)


def test_cached_initialization_is_rejected(evidence):
    evidence[0]["native_fixture"]["init"]["cached"]=False
    _write_metadata(evidence[0],evidence[1])
    with pytest.raises(ValueError):validate(evidence)


@pytest.mark.parametrize("source",["t8_sharc_fixture.py","t8_sharc_modify_probe.py","t8_sharc_native_probe.py","t8_sharc_byte_probe.py","emu_t8_fx_stress.py"])
def test_current_sources_must_match_proof(evidence,source):
    report,parent,kwargs=evidence;scripts=parent/"scripts";scripts.mkdir()
    for name in ("t8_sharc_fixture.py","t8_sharc_modify_probe.py","t8_sharc_native_probe.py","t8_sharc_byte_probe.py","emu_t8_fx_stress.py"):
        shutil.copyfile(SCRIPTS/name,scripts/name)
    with (scripts/source).open("a") as stream:stream.write("\n# synthetic source tampering\n")
    with pytest.raises(ValueError):
        load_validator().validate_native_fixture(report,parent/"stress.json",scripts=scripts,**kwargs)


def test_duplicate_native_vectors_cannot_replace_signed_and_wrap_coverage(evidence):
    rows=evidence[0]["native_fixture"]["modify_probes"]["native_cases"]
    for i in range(0,len(rows),5):rows[i:i+5]=[copy.deepcopy(rows[i]) for _ in range(5)]
    with pytest.raises(ValueError):validate(evidence)


def test_jointly_tampered_generic_expected_and_observed_are_rejected(evidence):
    row=evidence[0]["native_fixture"]["modify_probes"]["generic_cases"][0]
    row.update(expected="0x1",observed="0x1")
    with pytest.raises(ValueError):validate(evidence)


def test_duplicate_width_vectors_cannot_replace_required_axes(evidence):
    rows=evidence[0]["width_microprobes"]["rows"]
    for typ in ("4b","3b","15b"):
        first=next(row for row in rows if row["type"]==typ)
        rows[:]=[copy.deepcopy(first) if row["type"]==typ else row for row in rows]
    with pytest.raises(ValueError):validate(evidence)


def test_duplicate_runtime_role_is_rejected(evidence):
    rows=evidence[0]["native_fixture"]["runtime"]["runs"]
    rows[1]=copy.deepcopy(rows[0])
    with pytest.raises(ValueError):validate(evidence)


@pytest.mark.parametrize("path",[
    ("width_microprobes","rows"),
    *(("native_fixture","modify_probes",k) for k in
      ("native_cases","generic_cases","guard_cases","identity_guards","clear_guard_cases")),
    *(("native_fixture","native_probes",k) for k in
      ("clear_rows","conversion_rows","null_publication_controls")),
    ("native_fixture","byte_gate_probes","rows"),
    ("native_fixture","byte_gate_probes","changed_opcode_rejections"),
    ("native_fixture","runtime","runs"),
])
def test_missing_one_required_case_is_rejected(evidence,path):
    at(evidence[0],path).pop()
    with pytest.raises(ValueError):validate(evidence)


@pytest.mark.parametrize("stack",[0,0x2efffc,0x300000])
def test_out_of_range_native_stack_is_rejected(evidence,stack):
    evidence[0]["native_fixture"]["init"]["i7"]=stack
    _write_metadata(evidence[0],evidence[1])
    with pytest.raises(ValueError):validate(evidence)


def test_jointly_tampered_converter_expected_and_output_are_rejected(evidence):
    row=evidence[0]["native_fixture"]["native_probes"]["conversion_rows"][0]
    row["got"][0]=row["expected"][0]=0
    with pytest.raises(ValueError):validate(evidence)


def test_validator_import_and_builder_do_not_initialize_emulators(tmp_path):
    import subprocess
    import sys
    code = '''import importlib.abc, importlib.util, pathlib, sys
class NoEmulator(importlib.abc.MetaPathFinder):
 def find_spec(self,name,path=None,target=None):
  if name.startswith(('sharc','emu_','emulib','unicorn','numpy','dnfw')):
   raise AssertionError('heavy emulator import: '+name)
sys.meta_path.insert(0,NoEmulator())
spec=importlib.util.spec_from_file_location('synthetic_native_test',sys.argv[1])
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
report={'blocks':160,'configs':{'T8-4FM':{},'T8-6FM':{},'T8-8FM':{}}}
m.add_native_fixture(report,pathlib.Path(sys.argv[2]),stock_sha256='a'*64,stock7_sha256='b'*64,candidate7_sha256='c'*64)
assert m.load_validator().validate_native_fixture(report,pathlib.Path(sys.argv[2])/'stress.json',stock_sha256='a'*64,stock_section7_sha256='b'*64,candidate_section7_sha256='c'*64)
'''
    subprocess.run([sys.executable,"-c",code,str(Path(__file__).resolve()),str(tmp_path)],check=True)


def test_duplicate_byte_pattern_cannot_replace_random_coverage(evidence):
    rows=evidence[0]["native_fixture"]["byte_gate_probes"]["rows"]
    rows[-1]=copy.deepcopy(rows[-2]);rows[-1]["case"]=25
    with pytest.raises(ValueError):validate(evidence)


def test_joint_byte_expected_output_tampering_is_rejected(evidence):
    row=evidence[0]["native_fixture"]["byte_gate_probes"]["rows"][0]
    row["expected_bytes"][5]=row["actual_bytes"][5]=9
    with pytest.raises(ValueError):validate(evidence)


def test_byte_negative_control_must_actually_miss_odd_lanes(evidence):
    row=evidence[0]["native_fixture"]["byte_gate_probes"]["rows"][0]
    row["baseline_bytes"]=row["actual_bytes"][:]
    with pytest.raises(ValueError):validate(evidence)


def test_missing_byte_opcode_is_rejected(evidence):
    evidence[0]["native_fixture"]["byte_gate_probes"]["native_opcodes"].pop("0x1c9abd")
    with pytest.raises(ValueError):validate(evidence)


def test_hash_consistent_byte_source_opcode_drift_is_rejected(evidence):
    report,parent,kwargs=evidence;scripts=parent/"changed-byte-source";scripts.mkdir()
    for name in ("t8_sharc_fixture.py","t8_sharc_byte_probe.py"):
        source=(SCRIPTS/name).read_text()
        assert "0x413e96b00000" in source
        (scripts/name).write_text(source.replace("0x413e96b00000","0x413e96b00001"))
    proof=report["native_fixture"]["byte_gate_probes"]
    proof["fixture_sha256"]=digest((scripts/"t8_sharc_fixture.py").read_bytes())
    proof["probe_sha256"]=digest((scripts/"t8_sharc_byte_probe.py").read_bytes())
    proof["native_opcodes"]["0x1c9abd"]="0x413e96b00001"
    with pytest.raises(ValueError,match="source opcode table changed"):
        load_validator().validate_byte_gate_probes(proof,scripts,proof["fixture_sha256"],
            kwargs["stock_section7_sha256"],report["native_fixture"]["init"]["snapshot_sha256"])

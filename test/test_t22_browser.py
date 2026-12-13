"""Cross-check the compiled +Drive index and mark accounting against plain scans."""
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def between(source, begin, end):
    i = source.index(begin)
    return source[i:source.index(end, i)]


def test_full_library_and_nested_marks(tmp_path):
    lib = (ROOT / "csrc/sampler/lib.c").read_text()
    ui = (ROOT / "csrc/sampler/smp_page.c").read_text()
    # Production checksum, folder tree, index build, list and mark helpers.
    # The backing arrays replace only the fixed RAM addresses.
    body = between(lib, "static u32 lget(", "/* the region, or nothing */")
    body += between(lib, "#define E(k)", "/* v0.43: folders 64..127")
    body += between(lib, "int smp_lib_count(", "const char *smp_lib_name(")
    body += between(lib, "int smp_lib_folder_parent(", "int smp_lib_folder_room(")
    body += lib[lib.index("int smp_lib_folder_count("):]
    body += between(ui, "static u32 fb_marks[4]", "extern int smp_lib_used(")
    body += between(ui, "static int lb_has(", "static int fb_in(")
    body += between(ui, "int smp_fb_marked(int k)\n{", "/* v0.45: SELECT UNUSED")
    body += between(ui, "static void lb_count_marks(", "static int fb_size(int folder")
    body += between(ui, "static int lb_list_n ", "/* the item that is folder F")
    fixture = tmp_path / "folder_test.c"
    fixture.write_text(r"""
#include <stdint.h>
#include <string.h>
#include <assert.h>
#include <stdio.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define LIB_DATA 0x700200u
#define LIB_CAP 16384
#define LIB_CAP_LO 2048
#define LIB_ENTRY 64u
#define LIB_FOLDERS 128
#define LIB_FOLDER_BYTES 32u
#define LIB_DEPTH 6
#define FTAG(f) FOLD[(f)*32+31]
#define FNAMED(f) FOLD[(f)*32]
static u8 IDX[LIB_ENTRY*LIB_CAP_LO],IDXH[LIB_ENTRY*(LIB_CAP-LIB_CAP_LO)],FOLD[32*128];
static u16 guard[LIB_CAP+2];
#define FOLDER_ROWS (guard+1)
#define FB_BANK_OFF (-6)
#define FB_INCOMING (-3)
#define FB_RECORDED (-2)
int smp_lib_state=2, smp_fb_folder=-1, smp_fb_cur=0, smp_fb_moving;
int smp_slot_empty(int k) {return k==7;}
int smp_folder_count(void) {return 0;}
int fb_has(int f) {return 0;}
int fb_in(int k, int f) {return 0;}
static int source_entry;
int smp_lib_source_of(int slot) {return source_entry;}
""" + body + r"""
static int expected[LIB_CAP];
static void set_record(int k,int f) {
    u8 *e=E(k);
    memset(e,0,64);
    if(f>=0) {
        lput(e,LIB_DATA+k);
        e[13]=f;
        lput(e+60,entry_check(e));
    }
    expected[k]=(f>=0 && f<128)? f:-1;
}
static void check_all(void) {
    int total=0;
    used_all();
    assert(guard[0]==0x2222 && guard[LIB_CAP+1]==0x7777);
    assert(smp_lib_folder_slots(-1)==0 && smp_lib_folder_slots(128)==0);
    for(int f=0; f<128; ++f) {
        int n=0,slot,sub=0;
        smp_fb_folder=f;
        const u16 *span=smp_lib_folder_slots(f);
        for(int g=0; g<128; ++g) if(smp_lib_folder_parent(g)==f) {
            assert(smp_fb_item(sub++,&slot)==g && slot==-1);
        }
        for(int k=0; k<LIB_CAP; ++k) if(expected[k]==f) {
            assert(span[n]==k);
            assert(smp_fb_item(sub+n,&slot)==-1 && slot==k);
            n++;
        }
        assert(smp_lib_folder_count(f)==n);
        assert(smp_fb_count()==sub+n);
        assert(smp_fb_item(sub+n,&slot)==-1 && slot==-1);
        total+=n;
    }
    assert(smp_lib_count()==total);
}
static void marks(int f, int deep) {
    int total=0, n=0, m=0, got=-1, last=-77, actual=-77;
    for(int k=0;k<LIB_CAP;++k) if(expected[k]>=0) {
        int selected=smp_fb_marked(k);
        if(selected) { total++;last=k; }
        int g=expected[k];
        do {
            if(g==f) { n++;m+=selected;break; }
            g=deep?smp_lib_folder_parent(g):-1;
        } while(g>=0);
    }
    assert(fb_count_marked(&actual)==total && last==actual);
    assert(fb_size_d(f,&got,deep)==n && got==m);
    assert(fb_size_d(f,NULL,deep)==n);
}
int main(void) {
    smp_fb_store=1;
    guard[0]=0x2222;guard[LIB_CAP+1]=0x7777;
    for(int f=0;f<128;f++) FOLD[32*f]='A';
    FTAG(127)=0x80|3; FTAG(10)=0xc0|63;
    for(int k=0;k<LIB_CAP;k++) set_record(k,-1);
    check_all();
    for(int k=0;k<LIB_CAP;k++) set_record(k,127);
    check_all();
    source_entry=16383;
    smp_fb_quick_start(0);
    assert(smp_fb_folder==127 && smp_fb_cur==16384); /* one child above the samples */
    for(int k=0;k<LIB_CAP;k++) smp_fb_mark(k,1);
    marks(127,0);marks(3,1);
    for(int k=0;k<LIB_CAP;k++) set_record(k,(k%7==0)?-1:(k*97)%128);
    set_record(2047,10);set_record(2048,3);set_record(16383,127);
    set_record(0,255);set_record(1,128);set_record(2,3);
    E(2)[60]^=1;expected[2]=-1; /* corrupt checksum */
    set_record(3,7);lput(E(3),1);lput(E(3)+60,entry_check(E(3)));expected[3]=-1;
    check_all();marks(3,1);marks(127,1);
    smp_fb_unmark_all();marks(3,1);
    for(int k=0;k<LIB_CAP;k+=5) smp_fb_mark(k,1);
    smp_fb_mark(2047,1);smp_fb_mark(2048,1);smp_fb_mark(16383,1);
    marks(3,0);marks(3,1);marks(10,0);marks(127,1);
    set_record(2047,-1);set_record(2048,127);set_record(16383,10);
    check_all();marks(3,0);marks(3,1);marks(10,0);marks(127,0);
    for(int k=0;k<LIB_CAP;k+=5) smp_fb_mark(k,0);
    marks(3,1);marks(10,0);
    smp_fb_unmark_all();marks(3,1);
    smp_lib_state=1;
    assert(!smp_lib_count() && !smp_lib_folder_slots(3) && !smp_lib_folder_count(3));
    smp_fb_store=0;smp_fb_bank_view=1;
    assert(smp_fb_count()==128);
    smp_fb_mark(7,1);smp_fb_mark(1,1);
    assert(smp_fb_mark_count()==1);
    for(int k=0;k<128;k++) {
        int slot;
        assert(smp_fb_item(k,&slot)==(k?-1:FB_BANK_OFF) && slot==k-1);
    }
    puts("full, empty, sparse, corrupted, moved, nested, selection, quick start, bank A: OK");
}
""", encoding="utf8")
    program = tmp_path / "folder_test"
    subprocess.run(["cc", "-O2", "-std=c11", "-Werror", str(fixture), "-o", str(program)], check=True)
    subprocess.run([str(program)], check=True, timeout=15)


def test_wofs_needs_matched_endpoints_and_stable_base(monkeypatch):
    from copy import deepcopy
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import emu_plock_detents as d

    assert set(d.WOFS) == {"fx:11:FLTR:7", "fx:14:FLTR:7"} <= set(d.CASES)
    for spec in d.WOFS:
        live = dict(mode="track", filter=d.parse(spec)[0][1], start=[64 << 8] * 101,
                    steps=[], wofs_endpoints=[], faults=[], halt=None)
        held = dict(live, mode="lock", steps=[], wofs_endpoints=[])
        pos = 0
        for pace, _ in d.PACES:
            for sign, count in d.TURNS:
                for _ in range(count):
                    pos += sign
                    value = (64 + round(pos / 3)) << 8
                    live["steps"].append(dict(sign=sign, pace=pace,
                                              moved={"69": value} if value != 64 << 8 else {}))
                    held["steps"].append(dict(sign=sign, pace=pace, moved={}, locks={"69": value}))
                for rep in live, held:
                    rep["wofs_endpoints"].append(value)
        assert d.judge(live, held, spec=spec)[0]
        for index in range(6):
            bad = deepcopy(held)
            bad["wofs_endpoints"][index] += 256
            assert not d.judge(live, bad, spec=spec)[0]
        moved = deepcopy(held)
        moved["steps"][42]["moved"] = {"69": 1}
        assert not d.judge(live, moved, spec=spec)[0]
        assert not d.judge(live, dict(held, filter=12), spec=spec)[0]


def test_controller_parallelism_preserves_order_and_does_not_share_emac(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import ship_gate as gate

    todo = [sid for sid, name in gate.EMU]
    assert gate.parallel_steps(todo, 1, True) == ([], [])
    normal, queue = gate.parallel_steps(todo, 8, False)
    assert normal == queue == [k for k in todo if k in gate.SIDE_STEPS]
    report, queue = gate.parallel_steps(todo, 8, True)
    assert len(queue) == len(report) == len(set(report))
    assert set(queue) == set(report) == gate.SIDE_STEPS | set(gate.INDEPENDENT_CF)
    assert not set(queue).intersection(gate.SIDE_ALONE)
    assert not set(queue).intersection({"dtim-control-audio", "fx-level", "slice-length-panel", "t8-dcut-frame"})
    assert [s for s in todo if s in queue] == report
    subset = ["dsp-upload", "drive", "fx-level", "boot", "plock-detents"]
    assert gate.parallel_steps(subset, 3, True) == (["dsp-upload", "drive", "boot"],
                                                    ["boot", "drive", "dsp-upload"])

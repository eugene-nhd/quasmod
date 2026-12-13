"""Run the actual directory code against an independent row-by-row oracle."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def test_smp_boot_checksum_clear_is_inside_the_coldfire_mirror():
    """0x46d2c000 is the first 20-byte slot checksum record, touched on boot."""
    import json
    from dnfw.sampler import machines as SM
    data = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())
    body = data["c_chunk"]
    at = data["layout"]["smp_boot"] - body["load"]
    assert at >= 0
    start = SM.MIRROR + 0x22C000
    end = start + 20 * SM.POOL_SLOTS
    assert SM.MIRROR <= start == 0x46D2C000 < end == 0x46D2CA00 <= SM.MIRROR + SM.MIRROR_BYTES
    code = bytes.fromhex(body["code"])[at:at+128]
    # movea.l #start,a0, then clr.l (a0), lea 20(a0),a0, cmpa.l #end,a0.
    init = bytes.fromhex("207c") + start.to_bytes(4, "big")
    loop = bytes.fromhex("429041e80014b1fc") + end.to_bytes(4, "big")
    assert init in code and loop in code and code.index(init) < code.index(loop)


def test_browser_directory_cost_order_invalidation_and_bank_a(tmp_path):
    code = (ROOT / "csrc/sampler/smp_page.c").read_text(encoding="utf8")
    # Exercise exactly the code compiled by the firmware, with counters on the library queries.
    source = code[code.index("static int lb_has("):code.index("static int lb_marked(")]
    start = code.index("static int lb_list_n ")
    end = code.index("\n}", code.index("int smp_fb_item(", start)) + 2
    source += code[start:end]
    test = tmp_path / "browser.c"
    test.write_text(r"""
#include <assert.h>
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define SMP_LIB_FOLDERS 128
enum { FB_BANK_OFF=-6, FB_DRIVE=-5, FB_RAM=-4, FB_INCOMING=-3, FB_RECORDED=-2 };
int smp_fb_store, smp_fb_bank_view, smp_fb_folder, visits, scans;
u32 smp_lib_rev;
u16 ordered[16384], offset[128];
const u16 *smp_lib_folder_slots(int f) { return ordered + offset[f]; }
int parent[128], count[128], named[128], folder[16384];
int smp_lib_folder_parent(int f) { visits++; return parent[f]; }
int smp_lib_folder_count(int f) { return count[f]; }
const char *smp_lib_folder_name(int f) { return named[f] ? "dir" : ""; }
int smp_lib_next_used(int k) { scans++; while (k < 16384 && folder[k] < 0) ++k; return k == 16384 ? -1 : k; }
int smp_lib_folder_of(int k) { return folder[k]; }
int smp_folder_count(void) { return 0; }
int fb_has(int f) { return 0; }
int fb_in(int k,int f) { return 0; }
int smp_slot_empty(int k) { return 1; }
""" + source + r"""
void check(int p) {
    int i = 0, slot, f, k;
    /* Independent fixture for the T22 per-folder spans. The actual
       validation and index builder have their own test. */
    int at = 0;
    for (f=0; f<128; f++) {
        offset[f] = at;
        for (k=0; k<16384; k++) if (folder[k]==f) ordered[at++] = k;
        assert(at-offset[f] == count[f]);
    }
    smp_fb_folder = p;
    visits = scans = 0;
    int n = smp_fb_count();
    for (f=0; f<128; f++) if ((named[f] || count[f]) && parent[f]==p) {
        assert(smp_fb_item(i++, &slot)==f && slot==-1);
    }
    if (p>=0) for (k=0; k<16384; k++) if (folder[k]==p) {
        assert(smp_fb_item(i++, &slot)==-1 && slot==k);
    }
    assert(i==n);
    assert(smp_fb_item(n, &slot)==-1 && slot==-1);
    assert(smp_fb_item(-1, &slot)==-1 && slot==-1);
    assert(visits<=128);
    assert(!scans);
    visits = scans = 0;
    for (k=0; k<128; k++) {
        assert(smp_fb_count()==n);
        for (i=0; i<7 && i<n; i++) smp_fb_item((k+i)%n, &slot);
    }
    assert(!visits && !scans);
}
int main(void) {
    smp_fb_store=1;
    for (int f=0; f<128; f++) {parent[f]=-1; named[f]=1;}
    for (int k=0; k<16384; k++) folder[k]=k%2 ? 3 : -1;
    count[3]=8192;
    check(-1);
    named[12]=0; parent[16]=3; parent[127]=3; smp_lib_rev++;
    check(-1); check(3);
    parent[17]=3; named[16]=0; folder[16383]=7; count[7]++; count[3]--; smp_lib_rev++;
    check(3); check(7); check(-1);
    smp_fb_store=0; smp_fb_bank_view=1;
    assert(smp_fb_count()==128);
    int slot;
    for (int i=0; i<=128; i++) {
        assert(smp_fb_item(i,&slot)==(i==0 ? FB_BANK_OFF : -1));
        assert(slot==(i>0 && i<128 ? i-1 : -1));
    }
    assert(!visits && !scans);
}
""", encoding="utf8")
    exe = tmp_path / "browser"
    subprocess.run(["cc", "-std=c11", "-O2", test, "-o", exe], check=True)
    subprocess.run([exe], check=True, timeout=10)

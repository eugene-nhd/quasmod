"""tst_mkpatch.py: TSTRETCH's engine sources (csrc/tstretch/) from heavylight's keyframer-lab (AGPL-3.0,
github.com/heavylight-industries/keyframer-lab, kf/), with ep/stretch's changes. Run it once per upstream update:

    python scripts/tst_mkpatch.py KEYFRAMER_LAB/kf

kf.c: four changes (the third: under KF_ASM kf_init clears the voice by words, tk_fast.s's tk_zero; the fourth: under KF_ASM kseek is kf_seek.s's), 1. KX reads a stereo frame's mid when bit 0 of the pcm address is set (the address itself less
that bit: frames of one word, L the low half, R the high): (L + R) >> 1, so the analyzer and every decision run on the
mid; 2. kone's (and the C kf_run's) reads give both channels at the same heads: L to out[i], R to out[i + 32]. A mono
sample's R is its L. kf_run.s (scripts/gen_tst_asm.py) does the same between events.
kf_grow_lo.c: the analyzer's left side apart (the right side is kf_grow_hi.s).
tkeo.c: three changes (the third: tk_zc reads each sample once, by TK_SUM), a channel's address with bit 0 set reads frames of one word (4 bytes apart), as kf.c's; under\nKF_ASM tk_init clears the envelope by tk_zero (tk_fast.s, scripts/gen_tk_asm.py), not its C loop.
kf.h, tkeo.h: unchanged."""
import pathlib, sys
up = pathlib.Path(sys.argv[1])
dst = pathlib.Path(__file__).resolve().parent.parent / "csrc" / "tstretch"
src = (up / "kf.c").read_text()
old_kx = src[src.index("#define KX(pcm_, r_, x_) do {"):src.index("static int32_t kx(")]
new_kx = '''#define KX(pcm_, r_, x_) do { \\
        if (((pcm_) & 1u) != 0u) {   /* ep/stretch (TSTRETCH): a stereo frame's mid */ \\
            const uintptr_t s_ = ((pcm_) & ~(uintptr_t)1) + 4u * (uint32_t)(r_); \\
            const int32_t sw_ = *(const int32_t *)s_; \\
            x_ = (((int32_t)((uint32_t)sw_ << 16) >> 16) + (sw_ >> 16)) >> 1; \\
        } else { \\
        const uintptr_t a_ = (pcm_) + 2u * (uint32_t)(r_); \\
        const uint32_t w_ = *(const uint32_t *)(a_ & ~(uintptr_t)3); \\
        if ((a_ & 2u) != 0u) x_ = (int32_t)w_ >> 16; \\
        else x_ = (int32_t)(w_ << 16) >> 16; \\
        } \\
    } while (0)

/* ep/stretch (TSTRETCH): x_l, x_r = sample r's channels (a mono sample: both its one) */
#define KX2(pcm_, r_, xl_, xr_) do { \\
        if (((pcm_) & 1u) != 0u) { \\
            const uintptr_t s_ = ((pcm_) & ~(uintptr_t)1) + 4u * (uint32_t)(r_); \\
            const int32_t sw_ = *(const int32_t *)s_; \\
            xl_ = (int32_t)((uint32_t)sw_ << 16) >> 16; \\
            xr_ = sw_ >> 16; \\
        } else { KX(pcm_, r_, xl_); xr_ = xl_; } \\
    } while (0)

'''
assert old_kx in src
src = src.replace(old_kx, new_kx)
# KREAD2: both channels at one head
anchor = "/* 1/d for a whole d >= 1"
kread2 = '''/* ep/stretch (TSTRETCH): KREAD for both channels, the same fraction */
#define KREAD2(h_, pcm_, n_, gain_, yl_, yr_) do { \\
        int32_t r1_ = (h_).ri + 1; \\
        if (r1_ >= (n_)) r1_ -= (n_); \\
        int32_t al_, ar_, bl_, br_; \\
        KX2(pcm_, (h_).ri, al_, ar_); \\
        KX2(pcm_, r1_, bl_, br_); \\
        const float f_ = KFP(h_); \\
        const float pl_ = (float)al_, ql_ = (float)bl_; \\
        const float pr_ = (float)ar_, qr_ = (float)br_; \\
        yl_ = (pl_ + f_ * (ql_ - pl_)) * (gain_); \\
        yr_ = (pr_ + f_ * (qr_ - pr_)) * (gain_); \\
    } while (0)

'''
src = src.replace(anchor, kread2 + anchor, 1)
old_kone = '''    float y;
    if (v->splicing) {
        float a, b;
        KREAD(v->temp, pcm, n, gain, a);
        KREAD(v->play, pcm, n, gain, b);
        y = b + v->t * (a - b);'''
new_kone = '''    float y, yr;   /* ep/stretch (TSTRETCH): both channels */
    if (v->splicing) {
        float a, b, ar, br;
        KREAD2(v->temp, pcm, n, gain, a, ar);
        KREAD2(v->play, pcm, n, gain, b, br);
        y = b + v->t * (a - b);
        yr = br + v->t * (ar - br);'''
assert old_kone in src
src = src.replace(old_kone, new_kone)
old2 = '''    } else {
        KREAD(v->play, pcm, n, gain, y);
        KF_HOOK_READ(v, v->play, v->temp, 0, 0.0f);'''
new2 = '''    } else {
        KREAD2(v->play, pcm, n, gain, y, yr);
        KF_HOOK_READ(v, v->play, v->temp, 0, 0.0f);'''
assert old2 in src
src = src.replace(old2, new2)
old3 = "    *y_out = y;\n}"
assert src.count(old3) == 1
src = src.replace(old3, "    *y_out = y;\n    y_out[32] = yr;   /* ep/stretch (TSTRETCH): R, a block after L */\n}")
src = src.replace("kf.c -- the keyframe engine (see kf.h). GNU AGPL-3.0-or-later.",
                  "kf.c -- the keyframe engine (see kf.h). GNU AGPL-3.0-or-later.\n * ep/stretch (TSTRETCH): heavylight's kf/kf.c with scripts/tst_mkpatch.py's two changes (a stereo frame's mid; both channels out).")
# kf_run's C (the host's; the SHARC's is kf_run.s): both channels too
old4 = """        float y;
        if (splicing) {
            float a, b;
            KREAD(temp, pcm, n, gain, a);
            KREAD(play, pcm, n, gain, b);
            y = b + t * (a - b);"""
new4 = """        float y, yr;   /* ep/stretch (TSTRETCH): both channels */
        if (splicing) {
            float a, b, ar, br;
            KREAD2(temp, pcm, n, gain, a, ar);
            KREAD2(play, pcm, n, gain, b, br);
            y = b + t * (a - b);
            yr = br + t * (ar - br);"""
assert old4 in src
src = src.replace(old4, new4)
old5 = """        } else {
            KREAD(play, pcm, n, gain, y);"""
assert old5 in src
src = src.replace(old5, """        } else {
            KREAD2(play, pcm, n, gain, y, yr);""")
old6 = "        out[i] = y;\n    }"
assert old6 in src
src = src.replace(old6, "        out[i] = y;\n        out[i + 32] = yr;   /* ep/stretch (TSTRETCH) */\n    }")
out = dst / "kf.c"
old_ki = "    for (i = 0; i < nb; i++) b[i] = 0;\n    v->ring = ring;"
assert src.count(old_ki) == 1
src = src.replace(old_ki, "#ifdef KF_ASM   /* ep/stretch: by words (tk_fast.s's tk_zero), not bytes: 16,000 instructions -> ~1,300 */\n"
                  "    (void)i;\n    (void)b;\n    tk_zero((float *)v, (int32_t)(nb >> 2));\n#else\n"
                  "    for (i = 0; i < nb; i++) b[i] = 0;\n#endif\n    v->ring = ring;")
old_kd = "void kf_init(kf_voice *v, int32_t *ring, int32_t ring_size)\n{"
assert src.count(old_kd) == 1
src = src.replace(old_kd, "#ifdef KF_ASM\nvoid tk_zero(float *p, int32_t n);   /* ep/stretch: tk_fast.s's, n words to 0 */\n"
                  "typedef char kf_voice_words[(sizeof(kf_voice) % 4u) == 0u ? 1 : -1];\n#endif\n" + old_kd)
k0 = src.index("static void kbisect(const kf_voice *v, kf_head *h, int32_t a, int32_t b)")
k1 = src.index("    h->m = m;\n}\n", k0) + len("    h->m = m;\n}\n")
src = (src[:k0] + "#ifdef KF_ASM   /* ep/stretch: kseek and its bisection by hand (kf_seek.s, scripts/gen_tst_asm.py): the same "
       "steps, ~250 instructions a call -> ~40 */\nvoid kseek(const kf_voice *v, kf_head *h);\n#else\n" + src[k0:k1]
       + "#endif\n" + src[k1:])
out.write_text(src)
# the analyzer's left side apart
a = src.index("/* ---- the PCM"); b = src.index("/* ---- the analyzer")
g0 = src.index("/* Is position c a keyframe?"); g1 = src.index("static void kcover")
grow = src[g0:g1]
grow = grow.replace("#ifdef KF_ASM\nvoid kf_grow_hi(kf_voice *v, int32_t hi_need, int32_t eps);\nvoid kf_grow_lo(kf_voice *v, int32_t lo_need, int32_t eps);\n#else\n", "")
grow = grow[:grow.rindex("#endif")]
lo = grow[grow.index("static void kf_grow_lo"):].replace("static void kf_grow_lo", "void kf_grow_lo")
hi = grow[:grow.index("static void kf_grow_hi")]
out.with_name("kf_grow_lo.c").write_text("/* kf_grow_lo.c: kf.c's analyzer, left side, apart (the right: kf_grow_hi.s). ep/stretch; heavylight's, AGPL-3.0 */\n#include \"kf.h\"\n" + src[a:b] + hi + lo)
for name in ("kf.h", "tkeo.h"):
    (dst / name).write_text((up / name).read_text())
tk = (up / "tkeo.c").read_text()
old_a = "    const uintptr_t a = pcm + 2u * (uint32_t)j;\n"
assert tk.count(old_a) == 1
tk = tk.replace(old_a, "    const uintptr_t a = TK_A16(pcm, j);\n")
old_w = "#define TK_W16(pcm, j)  (*(const uint32_t *)(((pcm) + 2u * (uint32_t)(j)) & ~(uintptr_t)3))\n"
old_x = "#define TK_X16(pcm, j)  ((((pcm) + 2u * (uint32_t)(j)) & 2u) ?"
assert tk.count(old_w) == 1 and tk.count(old_x) == 1
tk = tk.replace(old_w, "#define TK_W16(pcm, j)  (*(const uint32_t *)(TK_A16(pcm, j) & ~(uintptr_t)3))\n")
tk = tk.replace(old_x, "#define TK_X16(pcm, j)  ((TK_A16(pcm, j) & 2u) ?")
anchor = "/* sample j of the mono sum"
a16 = ("/* ep/stretch (TSTRETCH): sample j's address; bit 0 set: frames of one word (a stereo sample's channel: L at the frame,\n"
       "   R 2 bytes on), as kf.c's KX */\n"
       "#define TK_A16(pcm, j) ((((pcm) & 1u) != 0u) ? (((pcm) & ~(uintptr_t)1) + 4u * (uint32_t)(j)) : ((pcm) + 2u * (uint32_t)(j)))\n\n")
tk = tk.replace(anchor, a16 + anchor, 1)
old_z = "    while (k < TK_ENV_N && k >= 0) { s->env[k] = 0.0f; k++; }   /* (two tests: no constant-count loop) */\n"
assert tk.count(old_z) == 1
tk = tk.replace(old_z, "#ifdef KF_ASM   /* ep/stretch: the C took ~180 instructions a word here, 377,000 in one block (tk_fast.s) */\n"
                "    (void)k;\n    tk_zero(s->env, TK_ENV_N);\n#else\n" + old_z + "#endif\n")
old_on = """        const float lim = val * TK_ON_FRAC;
        float lo = val;
        int32_t klo = k;
        while (k < kmax) {   /* back to silence (TK_ON_FRAC of the peak) or a valley, its lowest point kept */
            const float ek = tk_env(s, k);
            if (ek < lo) { lo = ek; klo = k; }
            if (ek <= lim) break;
            if (ek > lo * TK_VALLEY) break;   /* well up again going back: the valley */
            k++;
        }
        {   /* then forward from the lowest to where the hump had risen TK_ON_FRAC of the way from it to the
               peak: a hit over a bed (a pad, a violin) starts where it leaves the bed, not where the bed dipped */
            const float rise = lo + (val - lo) * TK_ON_FRAC;
            k = klo;
            while (k > li + 1 && tk_env(s, k - 1) <= rise) k--;
        }
        s->lo = lo;
"""
assert tk.count(old_on) == 1
new_on = """#ifdef KF_ASM   /* ep/stretch: both walks by tk_onset (tk_fast.s), the same operations: ~18 instructions a step -> ~13 */
        tk_onio o;
        o.env = s->env;
        o.ew = s->env_w;
        o.mask = TK_MASK;
        o.k = k;
        o.kmax = kmax;
        o.li1 = li + 1;
        o.lim = val * TK_ON_FRAC;
        o.lo = val;
        o.val = val;
        o.valley = TK_VALLEY;
        o.frac = TK_ON_FRAC;
        tk_onset(&o);
        k = o.k;
        s->lo = o.lo;
#else
""" + old_on + "#endif\n"
tk = tk.replace(old_on, new_on)
old_i = "void tk_init(tk_state *s, uintptr_t pcm_l, uintptr_t pcm_r, int32_t n, tk_event *ev)\n{"
tk = tk.replace(old_i, """#ifdef KF_ASM
typedef struct {   /* ep/stretch: tk_onset's (tk_fast.s, scripts/gen_tk_asm.py: its word offsets) */
    const float *env;
    int32_t ew, mask, k, kmax, li1;
    float   lim, lo, val, valley, frac;
} tk_onio;
void tk_onset(tk_onio *o);
#endif
""" + old_i, 1)
assert tk.count(old_i) == 1
tk = tk.replace(old_i, "#ifdef KF_ASM\nvoid tk_zero(float *p, int32_t n);   /* ep/stretch: tk_fast.s's, n words to 0 */\n#endif\n" + old_i)
# tk_zc: each sample read once, without calls (ep/stretch 2026-12-20; the same cut)
for _o, _n in (('    while (j >= lo) {\n        const int32_t a = tk_sum(s, j - 1), b = tk_sum(s, j);\n        if (b == 0) return j;', '    int32_t b = (j >= lo) ? TK_SUM(s, j) : 0;   /* ep/stretch: each sum read once, carried to the next step */\n    while (j >= lo) {\n        const int32_t a = TK_SUM(s, j - 1);\n        if (b == 0) return j;'), ('        j--;\n    }\n    j = t + 1;', '        j--;\n        b = a;\n    }\n    j = t + 1;'), ('    while (j <= hi) {\n        const int32_t a = tk_sum(s, j - 1), b = tk_sum(s, j);\n        if (b == 0) return j;', '    int32_t a = (j <= hi) ? TK_SUM(s, j - 1) : 0;\n    while (j <= hi) {\n        b = TK_SUM(s, j);\n        if (b == 0) return j;'), ('        j++;\n    }\n    if (t < 0) return 0;', '        j++;\n        a = b;\n    }\n    if (t < 0) return 0;'), ('/* the best cut at or near t: the zero crossing', "/* ep/stretch (TSTRETCH): tk_sum's value without its calls (TK_X16, the hot loop's); tk_zc below reads each sample\n   once (it read each twice, by two calls: up to ~23,000 instructions in the block a hit was found) */\n#define TK_SUM(s, j) (TK_X16((s)->pcm_l, j) + TK_X16((s)->pcm_r, j))\n\n/* the best cut at or near t: the zero crossing")):
    assert tk.count(_o) == 1, _o
    tk = tk.replace(_o, _n)
tk = tk.replace("tkeo.c -- transient detection for slicing (tkeo.h). GNU AGPL-3.0-or-later.",
                "tkeo.c -- transient detection for slicing (tkeo.h). GNU AGPL-3.0-or-later.\n * ep/stretch (TSTRETCH): heavylight's kf/tkeo.c with scripts/tst_mkpatch.py's two changes (TK_A16; tk_init's clear by "
                "tk_zero, tk_peak's onset walks by tk_onset, both under KF_ASM).")
(dst / "tkeo.c").write_text(tk)
print("wrote", ", ".join(str((dst / n).relative_to(dst.parent.parent)) for n in ("kf.c", "kf_grow_lo.c", "kf.h", "tkeo.c", "tkeo.h")))

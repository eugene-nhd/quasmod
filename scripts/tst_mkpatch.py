"""tst_mkpatch.py: TSTRETCH's engine sources (csrc/tstretch/) from heavylight's keyframer-lab (AGPL-3.0,
github.com/heavylight-industries/keyframer-lab, kf/), with ep/stretch's changes. Run it once per upstream update:

    python scripts/tst_mkpatch.py KEYFRAMER_LAB/kf

kf.c: two changes, 1. KX reads a stereo frame's mid when bit 0 of the pcm address is set (the address itself less
that bit: frames of one word, L the low half, R the high): (L + R) >> 1, so the analyzer and every decision run on the
mid; 2. kone's (and the C kf_run's) reads give both channels at the same heads: L to out[i], R to out[i + 32]. A mono
sample's R is its L. kf_run.s (scripts/gen_tst_asm.py) does the same between events.
kf_grow_lo.c: the analyzer's left side apart (the right side is kf_grow_hi.s).
tkeo.c: one change, a channel's address with bit 0 set reads frames of one word (4 bytes apart), as kf.c's.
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
tk = tk.replace("tkeo.c -- transient detection for slicing (tkeo.h). GNU AGPL-3.0-or-later.",
                "tkeo.c -- transient detection for slicing (tkeo.h). GNU AGPL-3.0-or-later.\n * ep/stretch (TSTRETCH): heavylight's kf/tkeo.c with scripts/tst_mkpatch.py's one change (TK_A16).")
(dst / "tkeo.c").write_text(tk)
print("wrote", ", ".join(str((dst / n).relative_to(dst.parent.parent)) for n in ("kf.c", "kf_grow_lo.c", "kf.h", "tkeo.c", "tkeo.h")))

/* TEST BUILD ONLY (drive lane, notes/DRIVE-LINK.md step 5): 4 KB pages to the sound chip over the parallel lines
 * (RGPIO -> link port 0), as the Digitakt II sends them, with waits that give up. Stock's own sender (0x400cf9aa)
 * waits for ever and is not used. All multi-byte fields big-endian.
 *
 *  32 LINK DSP   u8 operation (dnfw.sampler.linktest) -> u16 the command's sequence
 *  33 LINK READ  -> u16 direction, enable, samples taken, how many had ready set, the last sample whole, the DSP's
 *                status checks out, its halves 1 and 10..14
 *  34 LINK SEND  u32 seed, u16 first page (0..255), u16 pages (1..8), u16 gap in us (20..1000), u8 line
 *                -> u16 pages sent, u16 words sent of a page given up (0xFFFF: none given up), u32 ticks with the
 *                gaps, u32 without, u32 the longest wait for ready. 132 ticks a us. Status 1 (refused, nothing
 *                written) on a bad field, an unexpected port setting, a busy loader or a sample image reaching the pages
 *  35 LINK CHECK u32 first word of the test's area, u32 words -> u16 sequence (the DSP sums them: VERIFY)
 *  36 LINK SUMS  u32 seed, u16 first page, u16 pages (1..8), u8 line -> u32, u32 the sums VERIFY should give
 *
 * A page's words are a pseudo-random run of (seed, page); line 1..8 lets only that data line move, 0 all. */

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define RGPIO_DIR  (*(const volatile u16 *)0x8C000000u)
#define RGPIO_DATA (*(volatile u16 *)0x8C000002u)
#define RGPIO_ENB  (*(const volatile u16 *)0x8C000004u)
#define TICKS      (*(const volatile u32 *)0xFC07000Cu)
#define US 132u
#define READY 1u
#define CLOCK 0x80u
#define LINES 0xFF81u
#define GIVE_UP (2000u * US)
#define FIRST_PAGE 0x18E00u                     /* dnfw.sampler.linktest.FIRST_PAGE, PAGES */
#define PAGES 256u
#define PAGE_WORDS 1024u
#define MAX_BURST 8u
#define LINE_SAMPLES 256u

extern u32 smp_command(u32 cmd, u32 src, u32 chan, u32 thres, u32 dest_frames);
extern int smp_status(u16 *out);
extern u32 smp_hi;
extern int smp_lstate, smp_pv_state;           /* link.c: the loader (0 idle, 4 done), a preview (0 none) */
extern int smp_pl_busy(void);

static int loader_idle(void)
{
    return (smp_lstate == 0 || smp_lstate == 4) && !smp_pv_state && !smp_pl_busy();
}

static u32 put(u8 *rp, u32 r, u32 v)
{
    rp[r] = (u8)(v >> 8);
    rp[r + 1] = (u8)v;
    return r + 2;
}

static u32 put4(u8 *rp, u32 r, u32 v)
{
    return put(rp, put(rp, r, v >> 16), v);
}

static u32 u16_at(const u8 *p) { return (u32)p[0] << 8 | p[1]; }
static u32 u32_at(const u8 *p) { return u16_at(p) << 16 | u16_at(p + 2); }

static u32 page_seed(u32 seed, u32 page) { return seed + page * 0x9E3779B9u; }
static u32 next(u32 *s)
{
    *s = *s * 1664525u + 1013904223u;
    return *s ^ *s >> 15;
}
static u32 line_mask(u32 line) { return line ? 0x01010101u << (line - 1u) : 0xFFFFFFFFu; }

/* one word, low byte first: each byte is put out with the clock high, and taken as the clock falls.
 * 0: the sound chip was not ready within GIVE_UP, and nothing was sent */
static int send_word(u32 w, u32 *longest)
{
    if (!(RGPIO_DATA & READY)) {
        u32 t0 = TICKS, t;
        do {
            t = TICKS - t0;
            if (RGPIO_DATA & READY)
                break;
            if (t > GIVE_UP)
                return 0;
        } while (1);
        if (t > *longest)
            *longest = t;
    }
    for (u32 k = 0; k < 4; k++, w >>= 8) {
        u32 b = (w & 0xFFu) << 8;
        RGPIO_DATA = (u16)(b | CLOCK);
        RGPIO_DATA = (u16)b;
    }
    return 1;
}

static u32 send(const u8 *rq, u8 *rp, u32 r)
{
    u32 seed = u32_at(rq), first = u16_at(rq + 4), count = u16_at(rq + 6), gap = u16_at(rq + 8) * US;
    u32 mask = line_mask(rq[10]), sent = 0, words = 0xFFFFu, longest = 0, busy = 0, start = TICKS;
    for (; sent < count; sent++) {
        u32 s = page_seed(seed, first + sent), t0 = TICKS, k = 0;
        int ok = send_word(FIRST_PAGE + first + sent, &longest);
        for (; ok && k < PAGE_WORDS; k += (u32)ok)
            ok = send_word(next(&s) & mask, &longest);
        u32 t1 = TICKS;
        busy += t1 - t0;
        if (!ok) {
            words = k;
            break;
        }
        while (TICKS - t1 < gap)                /* the sound chip files the page and arms the next transfer */
            ;
    }
    r = put(rp, r, sent);
    r = put(rp, r, words);
    r = put4(rp, r, TICKS - start);
    r = put4(rp, r, busy);
    return put4(rp, r, longest);
}

static u32 look(u8 *rp, u32 r)
{
    u32 ones = 0, v = 0;
    for (u32 k = 0; k < LINE_SAMPLES; k++) {
        v = RGPIO_DATA;
        ones += v & READY;
    }
    u16 h[16];
    int ok = smp_status(h);
    r = put(rp, r, RGPIO_DIR);
    r = put(rp, r, RGPIO_ENB);
    r = put(rp, r, LINE_SAMPLES);
    r = put(rp, r, ones);
    r = put(rp, r, v);
    r = put(rp, r, (u32)ok);
    r = put(rp, r, h[1]);
    for (int k = 10; k <= 14; k++)
        r = put(rp, r, h[k]);
    return r;
}

static int span_ok(u32 first, u32 count, u32 line)
{
    return first < PAGES && count >= 1u && count <= MAX_BURST && first + count <= PAGES && line <= 8u;
}

/* rq: the whole request (its fields from rq + 3) */
u32 smp_link_rx(u32 cmd, const u8 *rq, u32 n, u8 *rp, u32 r, u8 *st)
{
    const u8 *q = rq + 3;
    if (cmd == 33)
        return look(rp, r);
    if (cmd == 32) {
        if (n >= 4 && q[0] <= 5u)
            return put(rp, r, smp_command(CMD_LINK, q[0], 0, 0, 0) & 0xFFFFu);
    } else if (cmd == 34) {
        if (n >= 14 && span_ok(u16_at(q + 4), u16_at(q + 6), q[10]) && u16_at(q + 8) >= 20u && u16_at(q + 8) <= 1000u
            && (RGPIO_DIR & LINES) == 0xFF80u && (RGPIO_ENB & LINES) == LINES
            && smp_hi <= FIRST_PAGE * 4096u && loader_idle())
            return send(q, rp, r);
    } else if (cmd == 35) {
        if (n >= 11) {
            u32 at = u32_at(q), words = u32_at(q + 4);
            if (at < PAGES * PAGE_WORDS && words >= 1u && words <= PAGES * PAGE_WORDS - at && loader_idle())
                return put(rp, r, smp_command(CMD_VERIFY, FIRST_PAGE * PAGE_WORDS + at, words, 0, 0) & 0xFFFFu);
        }
    } else if (cmd == 36) {
        if (n >= 12 && span_ok(u16_at(q + 4), u16_at(q + 6), q[8])) {
            u32 a = 0, b = 0, first = u16_at(q + 4), mask = line_mask(q[8]);
            for (u32 p = first; p < first + u16_at(q + 6); p++) {
                u32 s = page_seed(u32_at(q), p);
                for (u32 k = 0; k < PAGE_WORDS; k++) {
                    a += next(&s) & mask;
                    b += a;
                }
            }
            return put4(rp, put4(rp, r, a), b);
        }
    }
    *st = 1;
    return r;
}

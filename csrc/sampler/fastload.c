/* The fast link (drive lane, ../../notes/DRIVE-LINK.md "Design: loading samples over the fast link"): the loader's
 * sample frames go to the sound chip as 4 KB pages over RGPIO -> link port 0, as the Digitakt II sends them, instead
 * of 496 bytes an audio period over the TDM link. Everything else stays on the TDM link: commands, the directory,
 * and the check of every chunk (CMD_VERIFY), which is unchanged.
 *
 * At power-on, after the RAM check, a self-test (smp_fl_poll) decides: the pins as found on the unit, the receiver
 * started (dnfw.sampler.fastlink), the ready line up, and one test page at 398 MB in that checks out. Anything else
 * leaves the fast link off until power-off, and loading is exactly today's. A chunk whose check fails after a fast
 * send goes again over the TDM link (link.c's load_poll), and turns the fast link off.
 *
 * The sender never waits for ever: each wait for the ready line gives up after GIVE_UP (stock's own sender,
 * 0x400cf9aa, waits for ever and is not used). Wires and speed: seen on one unit (Eugene's, 2026-12-14). */

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define RGPIO_DIR  (*(const volatile u16 *)0x8C000000u)
#define RGPIO_DATA (*(volatile u16 *)0x8C000002u)
#define RGPIO_ENB  (*(const volatile u16 *)0x8C000004u)
#define TICKS      (*(const volatile u32 *)0xFC07000Cu)            /* 132 MHz */
#define US 132u
#define READY 1u
#define CLOCK 0x80u
#define LINES 0xFF81u                           /* ready, clock and the 8 data lines */
#define GIVE_UP (2000u * US)
#define GAP (100u * US)                         /* between pages: the receiver files one and arms the next */
#define TAG_MAGIC 0xA5u                         /* dnfw.sampler.fastlink */
#define SECTORS (0x19000000u / 512u)
#define TEST_SECTOR (398u * 2048u)
#define PAGE_WORDS 1024u
#define START 1u
#define WAIT 3000u                              /* periods (2 s) for the sound chip to answer */
#define WAIT_TICKS (2000000u * US)              /* and the same on the main chip's timer, whichever ends first */

extern u32 smp_command(u32 cmd, u32 src, u32 chan, u32 thres, u32 dest_frames);
extern int smp_status(u16 *out);
extern volatile u32 smp_periods;

/* the state, for the test page and the gate: 0 not tried yet, 1..3 the self-test, 4 on, -1 off (why: smp_fl_why) */
int smp_fl_state __attribute__((section(".data"))) = 0;
u32 smp_fl_why __attribute__((section(".data"))) = 0;
u32 smp_fl_chunks __attribute__((section(".data"))) = 0;       /* chunks sent fast */
u32 smp_fl_pages __attribute__((section(".data"))) = 0;
u32 smp_fl_ticks __attribute__((section(".data"))) = 0;        /* sending them, in all */
u32 smp_fl_fallbacks __attribute__((section(".data"))) = 0;    /* fast chunks whose check failed */
u32 smp_fl_spoil __attribute__((section(".data"))) = 0;        /* the test page's: spoil the next page sent */
static u32 fl_seq __attribute__((section(".data"))) = 0;
static u32 fl_since __attribute__((section(".data"))) = 0, fl_t0 __attribute__((section(".data"))) = 0;
static u32 fl_a __attribute__((section(".data"))) = 0, fl_b __attribute__((section(".data"))) = 0;

enum { WHY_PINS = 1, WHY_DRIVER, WHY_SILENT, WHY_READY, WHY_SEND, WHY_SUMS, WHY_NO_CHECK, WHY_CHECK_FAILED, WHY_ASKED };

static void fl_off(u32 why)
{
    smp_fl_state = -1;
    smp_fl_why = why;
}

static u32 le32(const u8 *p) { return p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24; }

/* one word, low byte first, each byte put out with the clock high and taken as it falls. 0: not ready in time */
static int send_word(u32 w)
{
    if (!(RGPIO_DATA & READY)) {
        u32 t0 = TICKS;
        while (!(RGPIO_DATA & READY))
            if (TICKS - t0 > GIVE_UP)
                return 0;
    }
    for (u32 k = 0; k < 4; k++, w >>= 8) {
        u32 b = (w & 0xFFu) << 8;
        RGPIO_DATA = (u16)(b | CLOCK);
        RGPIO_DATA = (u16)b;
    }
    return 1;
}

static int send_pages(const u8 *buf, u32 off, u32 bytes)
{
    u32 t0 = TICKS;
    for (u32 at = 0; at < bytes; at += 4096u) {
        u32 n = bytes - at >= 4096u ? 8u : (bytes - at) / 512u, s = (off + at) / 512u;
        if (!send_word(TAG_MAGIC << 24 | n << 20 | s))
            return -1;
        for (u32 k = 0; k < PAGE_WORDS; k++) {
            u32 w = k < n * 128u ? le32(buf + at + 4u * k) : 0u;
            if (smp_fl_spoil && k == 7u) {
                smp_fl_spoil = 0;
                w ^= 1u << 9;
            }
            if (!send_word(w))
                return -1;
        }
        smp_fl_pages++;
        u32 t1 = TICKS;
        while (TICKS - t1 < GAP)
            ;
    }
    smp_fl_ticks += TICKS - t0;
    return 0;
}

/* the loader's chunk, BYTES at pool offset OFF (both multiples of 512, at most 64 KB) -> 0 sent fast; -1 not
 * (the fast link off, or it gave up: then off, and the caller sends it over the TDM link) */
int smp_fl_send(const u8 *buf, u32 off, u32 bytes)
{
    if (smp_fl_state != 4 || ((off | bytes) & 511u) || !bytes || bytes > 0x10000u || off / 512u + bytes / 512u > SECTORS)
        return -1;
    if (send_pages(buf, off, bytes) != 0) {
        fl_off(WHY_SEND);
        return -1;
    }
    smp_fl_chunks++;
    return 0;
}

void smp_fl_failed(void)                        /* a fast chunk's check failed: the rest over the TDM link */
{
    smp_fl_fallbacks++;
    if (smp_fl_state == 4)
        fl_off(WHY_CHECK_FAILED);
}

static int late(void)
{
    return smp_periods - fl_since > WAIT || TICKS - fl_t0 > WAIT_TICKS;
}

static int answered(u16 *h)
{
    return smp_status(h) && h[1] == (u16)fl_seq && h[14] == (u16)fl_seq;
}

/* from smp_boot, each UI pass after the RAM check, until it returns 1 (the self-test over, whatever it found).
 * SCRATCH: 4 KB nobody uses yet (the loader's stage, idle until loading starts) */
int smp_fl_poll(u8 *scratch)
{
    u16 h[16];
    if (smp_fl_state == 0) {
        if ((RGPIO_DIR & LINES) != 0xFF80u || (RGPIO_ENB & LINES) != LINES) {
            fl_off(WHY_PINS);
            return 1;
        }
        if (!smp_status(h)) {                   /* the sound chip isn't answering (the RAM check gave up): no test */
            fl_off(WHY_SILENT);
            return 1;
        }
        fl_seq = smp_command(CMD_LINK, START, 0, 0, 0);
        fl_since = smp_periods;
        fl_t0 = TICKS;
        smp_fl_state = 1;
        return 0;
    }
    if (smp_fl_state == 1) {
        if (!answered(h))
            return late() ? (fl_off(WHY_SILENT), 1) : 0;
        if (h[10] || h[11] != 1u) {              /* the driver's answer, and whether the receiver started */
            fl_off(WHY_DRIVER);
            return 1;
        }
        for (u32 k = 0; k < 64u; k++)
            if (!(RGPIO_DATA & READY)) {
                fl_off(WHY_READY);
                return 1;
            }
        u32 s = smp_periods * 2654435761u | 1u, a = 0, b = 0;
        for (u32 k = 0; k < 4096u; k += 4u) {
            s ^= s << 13;
            s ^= s >> 17;
            s ^= s << 5;
            for (u32 j = 0; j < 4u; j++)
                scratch[k + j] = (u8)(s >> (8u * j));
            a += s;
            b += a;
        }
        fl_a = a;
        fl_b = b;
        if (send_pages(scratch, TEST_SECTOR * 512u, 4096u) != 0) {
            fl_off(WHY_SEND);
            return 1;
        }
        fl_seq = smp_command(CMD_VERIFY, TEST_SECTOR * 128u, PAGE_WORDS, 0, 0);
        fl_since = smp_periods;
        fl_t0 = TICKS;
        smp_fl_state = 2;
        return 0;
    }
    if (smp_fl_state == 2) {
        if (!answered(h))
            return late() ? (fl_off(WHY_NO_CHECK), 1) : 0;
        if ((h[10] | (u32)h[11] << 16) != fl_a || (h[12] | (u32)h[13] << 16) != fl_b) {
            fl_off(WHY_SUMS);
            return 1;
        }
        smp_fl_state = 4;
    }
    return 1;
}

static u32 put4(u8 *rp, u32 r, u32 v)
{
    for (u32 k = 0; k < 4; k++)
        rp[r + k] = (u8)(v >> (24u - 8u * k));
    return r + 4;
}

/* SysEx 32 (link.c): u8 operation: 0 report, 1 off until power-off, 2 spoil the next page sent (one bit), 3 reload
 * every sample (link.c does it) -> u32 state, why, chunks, pages, ticks sending, fallbacks, periods now */
u32 smp_fl_rx(const u8 *rq, u32 n, u8 *rp, u32 r, u8 *st)
{
    u32 op = n >= 4 ? rq[3] : 0xFFu;
    if (op > 3u) {
        *st = 1;
        return r;
    }
    if (op == 1u && smp_fl_state == 4)
        fl_off(WHY_ASKED);
    if (op == 2u)
        smp_fl_spoil = 1;
    r = put4(rp, r, (u32)smp_fl_state);
    r = put4(rp, r, smp_fl_why);
    r = put4(rp, r, smp_fl_chunks);
    r = put4(rp, r, smp_fl_pages);
    r = put4(rp, r, smp_fl_ticks);
    r = put4(rp, r, smp_fl_fallbacks);
    return put4(rp, r, smp_periods);
}

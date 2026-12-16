/* The fast link (drive lane, ../../notes/DRIVE-LINK.md "Design: loading samples over the fast link"): the loader's
 * sample frames go to the sound chip as 4 KB pages over RGPIO -> link port 0, as the Digitakt II sends them, instead
 * of 496 bytes an audio period over the TDM link. Everything else stays on the TDM link: commands and the directory.
 * fl4: a fast chunk is checked by the receiver's running sums (lp0_rx.asm: a += w, b += a over each page's tag and kept
 * words, since power-on), asked for with CMD_LINK op SUMS and compared with this side's (smp_fl_match), instead of a
 * separate CMD_VERIFY pass over the pool. The self-test checks both: VERIFY of its page, then the sums.
 * fl5: a lost answer (another command's report took its place, or none came) is asked for again, and a wrong one once
 * more, before a chunk counts as failed (smp_fl_check); the sums run over everything sent, so it is the same question.
 *
 * At power-on, after the RAM check, a self-test (smp_fl_poll) decides: the pins as found on the unit, the receiver
 * started (dnfw.sampler.fastlink), the ready line up, and one test page at 398 MB in that checks out. Anything else
 * leaves the fast link off until power-off, and loading is exactly today's. A chunk whose check fails after a fast
 * send goes again over the TDM link (link.c's load_poll), and turns the fast link off.
 *
 * fl6 (option B, as the Digitakt II: its loader is a task of its own, entry 0x40153f34 at priority 5, below the UI's 6):
 * once the fast link is on, a chunk of sample frames is sent by a task of ours at priority 5 (bg_main), which runs
 * only while the UI task waits; load_poll keeps every decision and hands it a chunk in STAGE(0), untouched until sent.
 * Previews and the self-test still send from the UI task. Until the task has run once, everything is sent as before.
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
#define SUMS 6u                                 /* dnfw.sampler.fastlink */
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
u32 smp_fl_us __attribute__((section(".data"))) = 0;           /* sending them, in all (us) */
u32 smp_fl_fallbacks __attribute__((section(".data"))) = 0;    /* fast chunks whose check failed */
u32 smp_fl_spoil __attribute__((section(".data"))) = 0;        /* the test page's: spoil the next page sent */
static u32 fl_seq __attribute__((section(".data"))) = 0;
static u32 fl_since __attribute__((section(".data"))) = 0, fl_t0 __attribute__((section(".data"))) = 0;
static u32 fl_a __attribute__((section(".data"))) = 0, fl_b __attribute__((section(".data"))) = 0;
static u32 fl_sa __attribute__((section(".data"))) = 0, fl_sb __attribute__((section(".data"))) = 0;  /* the receiver's sums, as they should be */

enum { WHY_PINS = 1, WHY_DRIVER, WHY_SILENT, WHY_READY, WHY_SEND, WHY_SUMS, WHY_NO_CHECK, WHY_CHECK_FAILED, WHY_ASKED, WHY_RX_SUMS,
       WHY_NO_ANSWER };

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
            if (TICKS - t0 > GIVE_UP && !(RGPIO_DATA & READY))
                return 0;                       /* fl6: (read again: a task can be preempted past GIVE_UP) */
    }
    for (u32 k = 0; k < 4; k++, w >>= 8) {
        u32 b = (w & 0xFFu) << 8;
        RGPIO_DATA = (u16)(b | CLOCK);
        RGPIO_DATA = (u16)b;
    }
    return 1;
}

#define OS_SLEEP_US ((void (*)(u32))0x4013464cu)    /* stock's (the DT2's 0x40136544): DTIM1, the task waits */

static int send_pages(const u8 *buf, u32 off, u32 bytes, int bg)
{
    u32 t0 = TICKS;
    for (u32 at = 0; at < bytes; at += 4096u) {
        u32 n = bytes - at >= 4096u ? 8u : (bytes - at) / 512u, s = (off + at) / 512u, tag = TAG_MAGIC << 24 | n << 20 | s;
        if (!send_word(tag))
            return -1;
        fl_sa += tag;
        fl_sb += fl_sa;
        for (u32 k = 0; k < PAGE_WORDS; k++) {
            u32 w = k < n * 128u ? le32(buf + at + 4u * k) : 0u;
            if (k < n * 128u) {                 /* the sums of what should arrive (not of the spoiled word) */
                fl_sa += w;
                fl_sb += fl_sa;
            }
            if (smp_fl_spoil && k == 7u) {
                smp_fl_spoil = 0;
                w ^= 1u << 9;
            }
            if (!send_word(w))
                return -1;
        }
        smp_fl_pages++;
        if (bg) {
            OS_SLEEP_US(GAP / US);              /* fl6: as the DT2's loader, the CPU to the other tasks */
            continue;
        }
        u32 t1 = TICKS;
        while (TICKS - t1 < GAP)
            ;
    }
    smp_fl_us += (TICKS - t0) / US;
    return 0;
}

/* -- fl6: the task that sends (option B) ------------------------------------------------------------------- */
#define OS_TASK_CREATE ((void (*)(void *, void (*)(void), u32, void *, u32))0x400012c8u)    /* tcb, entry, priority, stack, bytes */
#define OS_TASK_START ((void (*)(void *))0x40001314u)
#define OS_SEM_INIT ((void (*)(volatile u32 *, u32))0x40001398u)     /* a binary semaphore: count, waiter */
#define OS_SEM_TAKE ((void (*)(volatile u32 *))0x4000141au)          /* waits (the DT2's microsecond wait's own) */
#define OS_SEM_GIVE ((void (*)(volatile u32 *))0x4000155cu)          /* from a task or an interrupt */
#define BG_TCB ((u32 *)(SMP_MIRROR + 0x4FBF00u))     /* the mirror's top: unused above + 0x408000 (lib.c's EXT) */
#define BG_STACK ((void *)(SMP_MIRROR + 0x4FC000u))
#define BG_STACK_BYTES 0x4000u
#define BG_PRIORITY 5u                                  /* the DT2's loader's; the UI task's is 6 */
static volatile u32 bg_sem[2] __attribute__((section(".data"))) = {0, 0};
volatile u32 smp_fl_bg_alive __attribute__((section(".data"))) = 0;   /* the task has run */
u32 smp_fl_bg_use __attribute__((section(".data"))) = 1;              /* SysEx 32 op 6: 0 sends from the UI task */
static volatile u32 bg_state __attribute__((section(".data"))) = 0;   /* 0 idle, 1 a chunk handed over, 2 sent, 3 failed */
static const u8 *volatile bg_buf __attribute__((section(".data"))) = 0;
static volatile u32 bg_off __attribute__((section(".data"))) = 0, bg_bytes __attribute__((section(".data"))) = 0;
static volatile u32 bg_t0 __attribute__((section(".data"))) = 0;
u32 smp_fl_bg_n __attribute__((section(".data"))) = 0, smp_fl_bg_us __attribute__((section(".data"))) = 0;  /* handed over to sent */

void smp_fl_bg_step(void)                       /* one chunk, if one was handed over (the emulator calls it too) */
{
    if (bg_state != 1)
        return;
    int r = send_pages(bg_buf, bg_off, bg_bytes, 1);
    smp_fl_bg_us += (TICKS - bg_t0) / US;
    smp_fl_bg_n++;
    bg_state = r ? 3u : 2u;
}

static void bg_main(void)
{
    smp_fl_bg_alive = 1;
    for (;;) {
        OS_SEM_TAKE(bg_sem);
        smp_fl_bg_step();
    }
}

static void bg_start(void)                      /* once, when the self-test has passed (the UI task) */
{
    for (u32 k = 0; k < 64u; k++)
        BG_TCB[k] = 0;
    OS_SEM_INIT(bg_sem, 0);
    OS_TASK_CREATE(BG_TCB, bg_main, BG_PRIORITY, BG_STACK, BG_STACK_BYTES);
    OS_TASK_START(BG_TCB);
}

int smp_fl_bg_busy(void)
{
    return bg_state == 1u;
}

/* link.c's L_SEND, a chunk sent fast: 1 sent (or sent by the UI task), 0 not yet, -1 the task gave up (the fast link
 * now off: the caller sends it over the TDM link) */
int smp_fl_sent(void)
{
    u32 st = bg_state;
    if (st == 1u)
        return 0;
    bg_state = 0;
    if (st == 3u) {
        fl_off(WHY_SEND);
        return -1;
    }
    return 1;
}

/* the loader's chunk, BYTES at pool offset OFF (both multiples of 512, at most 64 KB) -> 0 sent fast, or handed to
 * the task (fl6; NOW: from this task, as a preview's); -1 not (the fast link off, or it gave up: then off, and the
 * caller sends it over the TDM link) */
int smp_fl_send(const u8 *buf, u32 off, u32 bytes, int now)
{
    if (smp_fl_state != 4 || bg_state == 1u || ((off | bytes) & 511u) || !bytes || bytes > 0x10000u
        || off / 512u + bytes / 512u > SECTORS)
        return -1;
    smp_fl_chunks++;
    if (!now && smp_fl_bg_alive && smp_fl_bg_use) {
        bg_buf = buf;
        bg_off = off;
        bg_bytes = bytes;
        bg_t0 = TICKS;
        bg_state = 1;
        OS_SEM_GIVE(bg_sem);
        return 0;
    }
    if (send_pages(buf, off, bytes, 0) != 0) {
        smp_fl_chunks--;
        fl_off(WHY_SEND);
        return -1;
    }
    return 0;
}

/* fl4: ask the receiver for its sums (CMD_LINK op SUMS) -> the command's sequence; then, given its status words,
 * whether every page sent fast so far arrived as sent (a refused page is missing from its sums too) */
static u32 ck_seq __attribute__((section(".data"))) = 0, ck_t __attribute__((section(".data"))) = 0;
static u32 ck_asks __attribute__((section(".data"))) = 0, ck_wrong __attribute__((section(".data"))) = 0;
static int ck_lost __attribute__((section(".data"))) = 0;      /* the last failure: no answer (1) or wrong twice (0) */
u32 smp_fl_reasked __attribute__((section(".data"))) = 0;     /* fl5: asked again, an answer lost */
u32 smp_fl_rewrong __attribute__((section(".data"))) = 0;     /* fl5: asked again after a wrong answer */
#define ASK_AGAIN 150u                          /* periods (100 ms) without its answer: ask again */
#define ASKS 10u                                /* and at most this many times (about 1 s, as the TDM link's wait) */

u32 smp_fl_ask(void)
{
    ck_seq = smp_command(CMD_LINK, SUMS, 0, 0, 0);
    ck_t = smp_periods;
    ck_asks = 0;
    ck_wrong = 0;
    return ck_seq;
}

static int ask_again(void)
{
    if (++ck_asks > ASKS) {
        ck_lost = 1;
        return -1;
    }
    ck_seq = smp_command(CMD_LINK, SUMS, 0, 0, 0);
    ck_t = smp_periods;
    return 0;
}

int smp_fl_match(const u16 *h)
{
    return (h[10] | (u32)h[11] << 16) == fl_sa && (h[12] | (u32)h[13] << 16) == fl_sb;
}

/* fl5: link.c's L_VERIFY of a fast chunk, each step: 1 it arrived as sent, 0 not known yet, -1 it failed. The status
 * words carry the latest command's report: another command after ours (a preview started or stopped) replaces it.
 * A later sequence there, or nothing in ASK_AGAIN, asks again; a wrong answer is asked once more (a report taken
 * before the last page was filed would be right the second time; a changed page stays in the sums). */
int smp_fl_check(void)
{
    u16 h[16];
    if (!smp_status(h))
        return smp_periods - ck_t < ASK_AGAIN ? 0 : (smp_fl_reasked++, ask_again());
    u16 d = (u16)(h[14] - (u16)ck_seq);
    if (d == 0) {
        if (smp_fl_match(h))
            return 1;
        if (++ck_wrong > 1) {
            ck_lost = 0;
            return -1;
        }
        smp_fl_rewrong++;
        return ask_again();
    }
    if (d < 0x8000u || smp_periods - ck_t >= ASK_AGAIN) {      /* overtaken by a later command, or nothing yet */
        smp_fl_reasked++;
        return ask_again();
    }
    return 0;
}

/* fl4: preview start times (smp_lib_preview asks; link.c's pv_poll starts it playing), fast and over TDM */
static u32 pv_t0 __attribute__((section(".data"))) = 0;
static int pv_fast __attribute__((section(".data"))) = 0;
static u32 pv_n[2] __attribute__((section(".data"))) = {0, 0}, pv_us[2] __attribute__((section(".data"))) = {0, 0};
static u32 pv_last __attribute__((section(".data"))) = 0;
static u32 pv_at[3] __attribute__((section(".data"))) = {0, 0, 0};     /* fl5: this one's loading began, read, sent */
static u32 pv_ph[4] __attribute__((section(".data"))) = {0, 0, 0, 0};  /* fl5: fast ones in all, us, by phase */
static u32 pv_lph[4] __attribute__((section(".data"))) = {0, 0, 0, 0}; /* fl5: the last one's */

void smp_fl_pv_asked(void)
{
    pv_t0 = TICKS;
    pv_fast = smp_fl_state == 4;
    for (int k = 0; k < 3; k++)
        pv_at[k] = 0;
}

/* fl5: link.c marks the preview's first chunk: 0 its loading began, 1 read from the +Drive, 2 sent */
void smp_fl_pv_mark(int k)
{
    if (k >= 0 && k < 3 && !pv_at[k])
        pv_at[k] = TICKS | 1u;
}

void smp_fl_pv_started(void)
{
    u32 t = (TICKS - pv_t0) / US;
    pv_n[pv_fast && smp_fl_state == 4]++;
    pv_us[pv_fast && smp_fl_state == 4] += t;
    pv_last = t;
    u32 at[5] = {pv_t0 | 1u, pv_at[0], pv_at[1], pv_at[2], TICKS | 1u};
    for (int k = 0; k < 4; k++) {               /* waiting to begin, reading, sending, the check and the play */
        pv_lph[k] = at[k] && at[k + 1] ? (at[k + 1] - at[k]) / US : 0u;
        if (pv_fast && smp_fl_state == 4)
            pv_ph[k] += pv_lph[k];
    }
}

void smp_fl_failed(void)                        /* a fast chunk's check failed: the rest over the TDM link */
{
    smp_fl_fallbacks++;
    if (smp_fl_state == 4)
        fl_off(ck_lost ? WHY_NO_ANSWER : WHY_CHECK_FAILED);
    ck_lost = 0;
}

static int late(void)
{
    return smp_periods - fl_since > WAIT || TICKS - fl_t0 > WAIT_TICKS;
}

/* -- the loader's turn (link.c's smp_boot calls this instead of load_poll): while the fast link carries the
 * chunks, load_poll's steps go on in the same UI pass until BUDGET has passed (the step that crosses it ends;
 * a chunk's read and send are one step, about 24 ms on the unit; fl4: one is not begun if, by the last one's time,
 * it would end past the budget, so a turn stays near it). Budget 0: one step a pass, as before. Anything else
 * (the TDM link, the directory, a retry): one step a pass, as before. And the numbers to find where the time goes. */
u32 smp_fl_budget_us __attribute__((section(".data"))) = 8000u;    /* fl6: reading in 16 KB bites, the send in the task */
static u32 st_turns __attribute__((section(".data"))) = 0, st_steps __attribute__((section(".data"))) = 0;
static u32 st_us[5] __attribute__((section(".data"))) = {0, 0, 0, 0, 0};     /* by the loader's state at the step */
static u32 st_turn_max __attribute__((section(".data"))) = 0;
static u32 st_gaps __attribute__((section(".data"))) = 0, st_gap_us __attribute__((section(".data"))) = 0;
static u32 st_gap_max __attribute__((section(".data"))) = 0, st_last __attribute__((section(".data"))) = 0;
static int st_was __attribute__((section(".data"))) = 0;
static u32 st_rs __attribute__((section(".data"))) = 0;          /* the last read-and-send step, in ticks */

void smp_fl_turn(void (*step)(void))
{
    extern int smp_lstate;
    extern int smp_load_fast_busy(void);
    if (smp_lstate < 1 || smp_lstate > 3) {     /* idle or done: as before */
        step();
        st_was = 0;
        return;
    }
    u32 t0 = TICKS, ticks[5];
    for (int k = 0; k < 5; k++)              /* (a loop: no memset in this build) */
        ticks[k] = 0;
    if (st_was) {                               /* the rest of the UI pass, between two turns */
        u32 g = (t0 - st_last) / US;
        st_gaps++;
        st_gap_us += g;
        if (g > st_gap_max)
            st_gap_max = g;
    }
    for (;;) {
        int s = smp_lstate;
        u32 a = TICKS;
        step();
        u32 b = TICKS;
        if (s >= 0 && s < 5)
            ticks[s] += b - a;
        if (s == 1)
            st_rs = b - a;
        st_steps++;
        if (smp_fl_state != 4 || !smp_load_fast_busy() || bg_state == 1u || b - t0 >= smp_fl_budget_us * US)
            break;
        if (smp_lstate == 1 && b - t0 + st_rs > smp_fl_budget_us * US)
            break;                              /* fl4: a read and send that would end past the budget waits */
    }
    for (int k = 0; k < 5; k++)
        st_us[k] += ticks[k] / US;
    st_last = TICKS;
    u32 t = (st_last - t0) / US;
    st_turns++;
    if (t > st_turn_max)
        st_turn_max = t;
    st_was = smp_lstate >= 1 && smp_lstate <= 3;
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
        if (send_pages(scratch, TEST_SECTOR * 512u, 4096u, 0) != 0) {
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
        fl_seq = smp_fl_ask();                  /* fl4: and the receiver's running sums over that page */
        fl_since = smp_periods;
        fl_t0 = TICKS;
        smp_fl_state = 3;
        return 0;
    }
    if (smp_fl_state == 3) {
        if (!answered(h))
            return late() ? (fl_off(WHY_NO_CHECK), 1) : 0;
        if (!smp_fl_match(h)) {
            fl_off(WHY_RX_SUMS);
            return 1;
        }
        smp_fl_state = 4;
        bg_start();                             /* fl6 */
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
 * every sample (link.c does it), 5 u8 ms: the turn's budget (0..200) -> u32 state, why, chunks, pages, us sending,
 * fallbacks, periods now, budget us, turns, steps, us in read (and send), us waiting to file, us waiting for the
 * check, the longest turn us, gaps, us between turns, the longest gap us; fl4: previews started fast, their us in all,
 * previews started over TDM, their us in all, the last one's us (from FUNC + YES to playing); fl5: checks asked again
 * (an answer lost), asked again (a wrong answer), the fast previews' us in all by phase (waiting to begin, reading
 * the first chunk, sending it, its check and the play), the last preview's four phases (0: a phase not reached);
 * fl6: the task (bit 0 it has run, bit 1 in use), chunks it sent, their us from handed over to sent. 6 u8: the
 * task's sending on (1) or off (0) */
u32 smp_fl_rx(const u8 *rq, u32 n, u8 *rp, u32 r, u8 *st)
{
    u32 op = n >= 4 ? rq[3] : 0xFFu;
    if (op == 4u || op > 6u || (op >= 5u && n < 5) || (op == 5u && rq[4] > 200u)) {
        *st = 1;
        return r;
    }
    if (op == 5u)
        smp_fl_budget_us = rq[4] * 1000u;
    if (op == 6u)
        smp_fl_bg_use = rq[4] != 0;             /* fl6: the task's sending on or off (to compare) */
    if (op == 1u && smp_fl_state == 4)
        fl_off(WHY_ASKED);
    if (op == 2u)
        smp_fl_spoil = 1;
    r = put4(rp, r, (u32)smp_fl_state);
    r = put4(rp, r, smp_fl_why);
    r = put4(rp, r, smp_fl_chunks);
    r = put4(rp, r, smp_fl_pages);
    r = put4(rp, r, smp_fl_us);
    r = put4(rp, r, smp_fl_fallbacks);
    r = put4(rp, r, smp_periods);
    r = put4(rp, r, smp_fl_budget_us);
    r = put4(rp, r, st_turns);
    r = put4(rp, r, st_steps);
    r = put4(rp, r, st_us[1]);
    r = put4(rp, r, st_us[2]);
    r = put4(rp, r, st_us[3]);
    r = put4(rp, r, st_turn_max);
    r = put4(rp, r, st_gaps);
    r = put4(rp, r, st_gap_us);
    r = put4(rp, r, st_gap_max);
    r = put4(rp, r, pv_n[1]);
    r = put4(rp, r, pv_us[1]);
    r = put4(rp, r, pv_n[0]);
    r = put4(rp, r, pv_us[0]);
    r = put4(rp, r, pv_last);
    r = put4(rp, r, smp_fl_reasked);            /* fl5 */
    r = put4(rp, r, smp_fl_rewrong);
    for (int k = 0; k < 4; k++)
        r = put4(rp, r, pv_ph[k]);
    for (int k = 0; k < 3; k++)
        r = put4(rp, r, pv_lph[k]);
    r = put4(rp, r, pv_lph[3]);
    r = put4(rp, r, smp_fl_bg_alive | smp_fl_bg_use << 1);   /* fl6 */
    r = put4(rp, r, smp_fl_bg_n);
    return put4(rp, r, smp_fl_bg_us);
}

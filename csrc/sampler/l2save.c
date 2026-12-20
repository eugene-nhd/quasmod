/* L2 (drive lane, TEST BUILD ONLY, ../../notes/DRIVE-LINK.md "L2 the DT2's way"): a recording's save reads the take
 * back over the second link (this chip's DSPI1 -> the sound chip's SPI1, PA_3 -> IRQ1: seen working on Eugene's unit,
 * L1) instead of the TDM way back (29 words a period), as the Digitakt II reads its recordings. link.c's save_window
 * offers each 64 KB window here first:
 *   ARM   once a power-on (CMD_L1 op 1 on TDM, csrc/l1/l1.asm): the sound chip opens SPI1 and starts its request
 *         task (the DT2's "RPC dispatcher"); then this chip starts L2's task.
 *   L2's task (as the DT2's save runs in a task): the window in 2 KB pieces, each the DT2's request 4. A 12-byte
 *         request goes out on DSPI1 by eDMA (channels 15 and 14: the DT2's 0x400cd5ee, register for register); when it
 *         is out, the ch14 interrupt pulses port B bit 4 (stock 0x400cf318, the DT2's 0x400cd0a4: the sound chip's
 *         PB_00); the sound chip's task copies the piece and flips PA_3; IRQ1 (stock's slot; the DT2's 0x40012500)
 *         starts the answer's eDMA (2 KB and, drive-l2i, the 32-bit sum of its words); its ch14 interrupt says it is
 *         in. The task copies it into its own 64 KB, adding up the words as it goes, and checks the sum (CHECK on).
 *         Then the copy goes to link.c's buffer, from the UI task (L2's task never writes link.c's memory).
 * A window that comes while the loader is busy goes the old way at once. Anything wrong (no answer to a piece in
 * 100 ms, a piece's sum wrong): the window goes back to link.c, which fetches it the old way.
 * Three such in a row, or ARM failing: the old way until power-off.
 * Differences from the DT2 (../../notes/DRIVE-LINK.md "L2 the DT2's way"): the task waits for each answer on a
 * semaphore as the DT2's does, but with a 100 ms limit (the UI task gives the semaphore when a piece runs past it; the
 * DT2 waits with no limit); the sum after each answer (the DT2's answers are the data alone); ARM comes from here; our
 * buffers are in our own RAM (its uncached view, as stock's DMA buffers are); 64 KB windows of 2 KB pieces (the DT2:
 * 32 KB blocks). SysEx 33 reports the counts and turns it, or the check, off or on. */

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#if !defined(SMP_MIRROR)
#error "build through cpage.py, which defines SMP_MIRROR"
#endif

#define TICKS (*(const volatile u32 *)0xFC07000Cu)                 /* 132 MHz */
#define MS 132000u
#define R8(a) (*(volatile u8 *)(a))
#define R16(a) (*(volatile u16 *)(a))
#define R32(a) (*(volatile u32 *)(a))
#define DSPI1_MCR R32(0xFC03C000u)
#define DSPI1_SR R32(0xFC03C02Cu)
#define DSPI1_PUSHR 0xFC03C034u
#define DSPI1_POPR_LO 0xFC03C03Au                /* the received frame's half */
#define TCD15 0xFC0451E0u                        /* DSPI1 send */
#define TCD14 0xFC0451C0u                        /* DSPI1 receive */
#define EDMA_SERQ R8(0xFC044018u)
#define EDMA_CERQ R8(0xFC044019u)
#define VEC_CH14 R32(0x40000158u)                /* vector 86: INTC0 source 22, eDMA ch14 (stock never sets it) */
#define INTC0_ICR22 R8(0xFC048056u)
#define INTC0_CIMR R8(0xFC04801Du)
#define FRAME_CONT 0x80010000u                   /* CONT, CTAR0, PCS0: the DT2's 0x8001 */
#define FRAME_EOQ 0x08000000u
#define IRQ1_SLOT R32(0x42440960u)               /* stock 0x400cf120 runs it once, then clears it */
#define SET_IRQ1 ((void (*)(void (*)(void)))0x400cf300u)          /* the DT2's 0x400cd08c */
#define PULSE ((void (*)(void))0x400cf318u)      /* port B bit 4 up, four nops, down: the DT2's 0x400cd0a4 */
#define OS_TASK_CREATE ((void (*)(void *, void (*)(void), u32, void *, u32))0x400012c8u)
#define OS_TASK_START ((void (*)(void *))0x40001314u)
#define OS_SEM_INIT ((void (*)(volatile u32 *, u32))0x40001398u)
#define OS_SEM_TAKE ((void (*)(volatile u32 *))0x4000141au)
#define OS_SEM_GIVE ((void (*)(volatile u32 *))0x4000155cu)

/* our RAM: the mirror's free part between lib.c's EXT (to + 0x408000) and fastload.c's (from + 0x4C0000). The DMA
 * buffers are used only through the uncached view (+ 0x08000000), as stock's own are (0x4E6DF100: BSS's end + that). */
#define UNCACHED 0x08000000u
#define T_TCB ((u32 *)(SMP_MIRROR + 0x480000u))
#define T_STACK ((void *)(SMP_MIRROR + 0x481000u))
#define STACK_BYTES 0x2000u
#define TXS (SMP_MIRROR + UNCACHED + 0x484000u)  /* 1,026 frames to send, a 32-bit PUSHR word each */
#define RXS (SMP_MIRROR + UNCACHED + 0x486000u)  /* 1,026 frames received: 2 KB and the sum */
#define WIN ((u8 *)(SMP_MIRROR + 0x490000u))     /* the window the task reads, 64 KB */
_Static_assert(0x408000u <= 0x480000u && 0x481000u + STACK_BYTES <= 0x484000u && 0x484000u + 2u * 0x804u <= 0x486000u
               && 0x486000u + 0x804u <= 0x490000u
               && 0x490000u + 0x10000u <= 0x4C0000u, "L2's RAM between lib.c's and fastload.c's");
#define PRIORITY 3u                              /* fastload.c's worker's (the UI task's is 6) */

#define CMD_L1 12u                               /* dnfw.sampler.l1probe */
#define OP_ARM 1u
#define PEEK_ARM 0x200E9794u                     /* ERROR, HANDLE (l1probe.PEEKS[1]) */
#define WINMAX 0x4000u                           /* words: link.c CHUNK / 4 */
#define ANSWER 0x800u                            /* bytes: l1probe.ANSWER, the DT2's request 4 */
#define ANSWER_IN (ANSWER + 4u)                  /* l1probe.ANSWER_IN: the 2 KB and its 32-bit sum after it (not the DT2's) */
#define REQ_SAVE 4u                              /* l1probe.REQ_SAVE */
#define PIECE_LIMIT 100u                         /* ms */
enum { S_IDLE, S_ARM, S_RUN };
enum { T_IDLE, T_RUN, T_DONE, T_FAILED };

extern u32 smp_command(u32 cmd, u32 src, u32 chan, u32 thres, u32 dest_frames);
extern int smp_status(u16 *out);
extern volatile u32 smp_periods;                 /* link.c: 1,500 a second */
extern int smp_lstate;                           /* link.c: L_IDLE 0, L_DONE 4 */

static int on __attribute__((section(".data"))) = 1, check __attribute__((section(".data"))) = 1;
static int up __attribute__((section(".data")));             /* 1 armed (the task started), -1 given up */
static u32 st __attribute__((section(".data"))), seq __attribute__((section(".data")));
static u32 t0 __attribute__((section(".data"))), p0 __attribute__((section(".data")));
static u32 w_off __attribute__((section(".data"))), w_n __attribute__((section(".data")));
static u32 fails __attribute__((section(".data"))), t_win __attribute__((section(".data")));
static u8 *dst __attribute__((section(".data")));
/* windows read over the link, windows given back, sums wrong, the last reason given back, pieces, us all told (the
 * windows read), us the slowest piece */
static u32 stat[7] __attribute__((section(".data")));
/* where a piece's time goes, us all told and the longest (for the page): the request out (its eDMA), the sound chip's
 * turn (the pulse to its ready edge), the answer in (its eDMA), the task's notice (the answer in to its wake), the copy
 * and the sum */
static volatile u32 t_sent __attribute__((section(".data"))), t_ready __attribute__((section(".data")));
static volatile u32 t_in __attribute__((section(".data")));
static u32 tsum[5] __attribute__((section(".data"))), tmax[5] __attribute__((section(".data")));

/* the task's side: its job and its state (the UI task gives a job only while the task is not running one) */
static volatile u32 sem[2] __attribute__((section(".data"))) = {0, 0};
/* a piece's answer (the DT2's 0x40965b84: the interrupt gives it, the task waits on it); the UI task gives it too when
 * the piece has run past its limit (p_t0: its start, 0 when none runs), so the task's wait has one */
static volatile u32 psem[2] __attribute__((section(".data"))) = {0, 0};
static volatile u32 p_t0 __attribute__((section(".data")));
static volatile u32 t_state __attribute__((section(".data"))), t_why __attribute__((section(".data")));
static volatile u32 t_cancel __attribute__((section(".data")));
static volatile u32 want __attribute__((section(".data"))), done __attribute__((section(".data")));
void (*volatile l2_cb)(void) __attribute__((section(".data"))) = 0;

/* eDMA ch14 done (vector 86): the DT2's 0x400cced8, instruction for instruction */
extern void l2_ch14(void);
__asm__(".text\n"
        ".globl l2_ch14\n"
        "l2_ch14:\n"
        "  lea %sp@(-16),%sp\n"
        "  moveml %d0-%d1/%a0-%a1,%sp@\n"
        "  moveq #14,%d0\n"
        "  moveal l2_cb,%a0\n"
        "  moveb %d0,0xfc04401c\n"              /* CINT 14 */
        "  tstl %a0\n"
        "  beqs 1f\n"
        "  clrl l2_cb\n"
        "  jsr %a0@\n"
        "1:\n"
        "  moveml %sp@,%d0-%d1/%a0-%a1\n"
        "  lea %sp@(16),%sp\n"
        "  rte\n");

/* N bytes both ways on DSPI1, sending SRC (0: dummy frames); CB runs when the last frame is in. The DT2's 0x400cd5ee,
 * in its order. */
static void dma(u32 n, const u16 *src, void (*cb)(void))
{
    u32 f = n >> 1;
    volatile u32 *tx = (volatile u32 *)TXS;
    R32(TCD15 + 0x10) = DSPI1_PUSHR;
    R16(TCD15 + 0x04) = 0x0202;
    R16(TCD15 + 0x06) = 4;
    R32(TCD15 + 0x18) = 0;
    R32(TCD15 + 0x00) = TXS;
    R32(TCD15 + 0x0C) = 0;
    R32(TCD15 + 0x08) = 4;
    R16(TCD15 + 0x16) = 0;
    R16(TCD15 + 0x14) = (u16)f;
    R16(TCD15 + 0x1C) = (u16)f;
    R16(TCD15 + 0x1E) = 8;                       /* DREQ */
    R32(TCD14 + 0x10) = RXS;
    R32(TCD14 + 0x18) = 0;
    R32(TCD14 + 0x00) = DSPI1_POPR_LO;
    R32(TCD14 + 0x0C) = 0;
    R16(TCD14 + 0x04) = 0x0101;
    R16(TCD14 + 0x06) = 0;
    R32(TCD14 + 0x08) = 2;
    R16(TCD14 + 0x16) = 2;
    R16(TCD14 + 0x14) = (u16)f;
    R16(TCD14 + 0x1C) = (u16)f;
    R16(TCD14 + 0x1E) = 0x0A;                    /* DREQ, INTMAJOR */
    for (u32 k = 0; k < f; k++)
        tx[k] = FRAME_CONT | (src ? src[k] : 0u);
    tx[f - 1u] = (tx[f - 1u] & 0x7FFFFFFFu) | FRAME_EOQ;
    l2_cb = cb;
    EDMA_CERQ = 15;
    EDMA_CERQ = 14;
    DSPI1_MCR |= 1u << 11;                       /* clear both FIFOs */
    DSPI1_MCR |= 1u << 10;
    DSPI1_SR |= 1u << 28;                        /* EOQF */
    VEC_CH14 = (u32)l2_ch14;
    INTC0_ICR22 = 2;
    INTC0_CIMR = 22;
    EDMA_SERQ = 15;
    EDMA_SERQ = 14;
}

static void on_answer(void)                     /* ch14: the answer is in (the DT2's 0x40012532 gives its semaphore) */
{
    t_in = TICKS;
    done = 1;
    OS_SEM_GIVE(psem);
}

static void on_sent(void)                       /* ch14: the request is out: the pulse (the DT2's 0x400124fa) */
{
    t_sent = TICKS;
    PULSE();
}

static void on_ready(void)                      /* IRQ1, the sound chip's PA_3 edge: the DT2's 0x40012500 */
{
    if (want) {
        t_ready = TICKS;
        u32 n = want;
        dma(n, 0, on_answer);
        want = 0;
    } else {
        done = 1;
        OS_SEM_GIVE(psem);
    }
}

static void stop(void)                          /* a piece given up: nothing of it may run on */
{
    IRQ1_SLOT = 0;
    want = 0;
    l2_cb = 0;
    EDMA_CERQ = 15;
    EDMA_CERQ = 14;
}

/* the DT2's request 4: FRAMES 16-bit frames at pool byte ADDR into OUT; 0 if no answer in PIECE_LIMIT */
static void spent(u32 k, u32 from, u32 to)
{
    u32 us = (to - from) / 132u;
    tsum[k] += us;
    if (us > tmax[k])
        tmax[k] = us;
}

/* one 2 KB piece: 1 in (and its sum right, when checked), 0 no answer in time, -1 the sum wrong */
static int piece(u32 addr, u32 frames, u8 *out)
{
    const u16 rq[6] = {REQ_SAVE, 0, (u16)(addr >> 16), (u16)addr, (u16)(frames >> 16), (u16)frames};
    u32 t = TICKS;
    done = 0;
    want = ANSWER_IN;
    SET_IRQ1(on_ready);
    p_t0 = t | 1u;
    dma(sizeof rq, rq, on_sent);
    for (;;) {                                   /* the DT2's wait (0x400124a0), with a limit: a give from the UI task */
        OS_SEM_TAKE(psem);                       /* with no answer, or one left from a piece before, only looks again */
        if (done)
            break;
        if (TICKS - t > PIECE_LIMIT * MS) {
            p_t0 = 0;
            stop();
            return 0;
        }
    }
    p_t0 = 0;
    u32 t_seen = TICKS;
    /* two frames a 32-bit read of the uncached buffer: frame 2j in the high half (as the eDMA stored them); a
     * frame's low byte first in the pool's order, and the sound chip's word the first frame in its low half */
    const volatile u32 *rx = (const volatile u32 *)RXS;
    u32 *o = (u32 *)out, sum = 0;
    for (u32 j = 0; j < frames / 2u; j++) {
        u32 x = rx[j];
        o[j] = (x & 0x00FF00FFu) << 8 | (x >> 8 & 0x00FF00FFu);
        sum += x << 16 | x >> 16;
    }
    u32 t_end = TICKS;
    spent(0, t, t_sent);
    spent(1, t_sent, t_ready);
    spent(2, t_ready, t_in);
    spent(3, t_in, t_seen);
    spent(4, t_seen, t_end);
    u32 us = (t_end - t) / 132u;
    if (us > stat[6])
        stat[6] = us;
    stat[4]++;
    u32 x = rx[ANSWER / 4u];
    if (check && sum != (x << 16 | x >> 16)) {
        stat[2]++;
        return -1;
    }
    return 1;
}

/* the task's job: the window, piece by piece (a step of its own so the emulator, which has no RTOS, can run it) */
void smp_l2_step(void)
{
    if (t_state != T_RUN)
        return;
    u32 bytes = 4u * w_n, at = 0;
    int ok = 1;
    while (at < bytes && ok == 1) {
        u32 n = bytes - at > ANSWER ? ANSWER : bytes - at;
        ok = t_cancel ? 0 : piece(4u * w_off + at, n / 2u, WIN + at);
        at += n;
    }
    t_why = ok == 1 ? 0u : t_cancel ? 9u : ok < 0 ? 6u : 3u;
    t_state = ok == 1 ? T_DONE : T_FAILED;
}

static void t_main(void)
{
    for (;;) {
        OS_SEM_TAKE(sem);
        smp_l2_step();
    }
}

/* MS_ milliseconds since t0/p0, on the main chip's timer or in audio periods, whichever ends first (a timer that does
 * not move, as in the link16 emulator, never leaves a wait open) */
static int late(u32 ms_)
{
    return TICKS - t0 > ms_ * MS || smp_periods - p0 > ms_ * 3u / 2u;
}

static void begin(void)
{
    t_cancel = 0;
    t_state = T_RUN;
    OS_SEM_GIVE(sem);
    st = S_RUN;
    t0 = TICKS;
    p0 = smp_periods;
}

static int answered(u16 *h)
{
    return smp_status(h) && h[1] == (u16)seq && h[14] == (u16)seq;
}

static int fail(u32 why)
{
    st = S_IDLE;
    if (++fails >= 3u)
        up = -1;
    stat[1]++;
    stat[3] = why;
    return -1;
}

/* the window at pool word OFF, N words, into BUF: 1 if this takes it (then smp_l2_poll until it is done) */
int smp_l2_start(u32 off, u32 n, u8 *buf)
{
    if (st) {                                    /* a window a cut save left (smp_pl_idle's force): dropped */
        t_cancel = 1;
        st = S_IDLE;
    }
    if (!on || up < 0 || !n || n > WINMAX || t_state == T_RUN || (smp_lstate != 0 && smp_lstate != 4))
        return 0;                                /* (the loader, or a dropped window, busy: the old way, not a failure) */
    w_off = off;
    w_n = n;
    dst = buf;
    t_win = t0 = TICKS;
    p0 = smp_periods;
    if (up) {
        t_state = T_IDLE;
        begin();
    } else {
        seq = smp_command(CMD_L1, OP_ARM, 0, 0, PEEK_ARM);
        st = S_ARM;
    }
    return 1;
}

static void done_window(void)
{
    for (u32 k = 0; k < 4u * w_n; k++)
        dst[k] = WIN[k];
    st = S_IDLE;
    fails = 0;
    stat[0]++;
    stat[5] += (TICKS - t_win) / 132u;
}

/* 2: no window here; 0: still going; 1: the window is in BUF; -1: given back (fetch it the old way) */
int smp_l2_poll(void)
{
    u16 h[16];
    if (!st)
        return 2;
    if (st == S_ARM) {
        if (answered(h)) {
            if (h[10] | h[11] || !(h[12] | h[13])) {
                up = -1;                         /* SPI1 or the sound chip's task did not start: never this power-on */
                return fail(1);
            }
            up = 1;
            OS_SEM_INIT(sem, 0);
            OS_SEM_INIT(psem, 0);
            for (u32 k = 0; k < 64u; k++)
                T_TCB[k] = 0;
            OS_TASK_CREATE(T_TCB, t_main, PRIORITY, T_STACK, STACK_BYTES);
            OS_TASK_START(T_TCB);
            begin();
            return 0;
        }
        if (late(200u)) {
            up = -1;
            return fail(2);
        }
        return 0;
    }
    if (st == S_RUN) {
        if (t_state == T_RUN) {
            u32 pt = p_t0;
            if (pt && TICKS - pt > PIECE_LIMIT * MS)
                OS_SEM_GIVE(psem);               /* the piece's limit: wake the task to give it up */
            if (late(5000u)) {                   /* the task's own limits end it well before this */
                t_cancel = 1;
                up = -1;
                return fail(8);
            }
            return 0;
        }
        if (t_state == T_FAILED)
            return fail(t_why);
        done_window();                           /* each piece's sum checked as it came in (drive-l2i) */
        return 1;
    }
    return 0;
}

/* SysEx 33 (link.c smp_rx): op 0 report; op 1 on/off (byte 4) and the check on/off (byte 5, if sent), the counts
 * cleared. Reply: on, up, the seven counts, the check, then the five times of a piece all told and their longest, us. */
u32 smp_l2_rx(const u8 *rq, u32 n, u8 *rp, u32 r, u8 *st_)
{
    u32 op = n >= 4 ? rq[3] : 0xFFu;
    if (op > 1u || (op == 1u && n < 5)) {
        *st_ = 1;
        return r;
    }
    if (op == 1u) {
        on = rq[4] != 0;
        if (n >= 6)
            check = rq[5] != 0;
        for (u32 j = 0; j < 7u; j++)
            stat[j] = 0;
        for (u32 j = 0; j < 5u; j++)
            tsum[j] = tmax[j] = 0;
    }
    const u32 v[20] = {(u32)on, (u32)up, stat[0], stat[1], stat[2], stat[3], stat[4], stat[5], stat[6], (u32)check,
                       tsum[0], tsum[1], tsum[2], tsum[3], tsum[4], tmax[0], tmax[1], tmax[2], tmax[3], tmax[4]};
    for (u32 j = 0; j < 20u; j++) {
        rp[r++] = v[j] >> 24;
        rp[r++] = v[j] >> 16;
        rp[r++] = v[j] >> 8;
        rp[r++] = v[j];
    }
    return r;
}

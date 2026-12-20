/* The fast link (drive lane, ../../notes/DRIVE-LINK.md "Design: loading samples over the fast link"): the loader's
 * sample frames go to the sound chip as 4 KB pages over RGPIO -> link port 0, as the Digitakt II sends them, instead
 * of 496 bytes an audio period over the TDM link. Everything else stays on the TDM link: commands and the directory.
 * fl4: a fast chunk is checked by the receiver's running sums (lp0_rx.asm: a += w, b += a over each page's tag and kept
 * words, since power-on), asked for with CMD_LINK op SUMS and compared with this side's (smp_fl_match), instead of a
 * separate CMD_VERIFY pass over the pool. The self-test checks both: VERIFY of its page, then the sums.
 * fl7 (Eugene, 2026-12-16: "id rather not do it if elektron doesnt"): no check after each chunk, as the Digitakt II's
 * loader: the self-test's check at power-on stays, and a send that gives up still turns the link off (TDM from there).
 *
 * At power-on, after the RAM check, a self-test (smp_fl_poll) decides: the pins as found on the unit, the receiver
 * started (dnfw.sampler.fastlink), the ready line up, and one test page at 398 MB in that checks out. Anything else
 * leaves the fast link off until power-off, and loading is exactly today's. A chunk whose send gives up goes again
 * over the TDM link (link.c's load_poll), and turns the fast link off.
 *
 * fl9 (Eugene, 2026-12-16: "i want to get as close to how elektron does it"): loading in the Digitakt II's shape,
 * read in its OS 1.17 (notes/DRIVE-LINK.md "fl9"). A project's samples load in a task of their own at priority 3 (the
 * DT2 loads them in its worker at 3, 0x4004e8be via 0x400f0e94), one whole sample at a time, 32 KB read then sent
 * (its 0x4015481c); link.c's load_poll keeps the order and the small pages and hands each sample's frames over whole.
 * A +Drive preview streams from a second task at priority 5 (the DT2's 0x40153f34), 32 KB at a time, a new preview
 * stopping the old. A page and the 100 us after it are sent whole by one task at a time (the DT2's page sender holds
 * its mutex over both). The UI task (6) is above both. Until the tasks run, everything is sent as before.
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

/* the state, for the gate: 0 not tried yet, 1..3 the self-test, 4 on, -1 off (why: smp_fl_why) */
int smp_fl_state __attribute__((section(".data"))) = 0;
u32 smp_fl_why __attribute__((section(".data"))) = 0;
u32 smp_fl_chunks __attribute__((section(".data"))) = 0;       /* 32 KB pieces of samples sent fast */
u32 smp_fl_fallbacks __attribute__((section(".data"))) = 0;    /* fast chunks whose send gave up */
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

#define OS_TASK_CREATE ((void (*)(void *, void (*)(void), u32, void *, u32))0x400012c8u)    /* tcb, entry, priority, stack, bytes */
#define OS_TASK_START ((void (*)(void *))0x40001314u)
#define OS_SEM_INIT ((void (*)(volatile u32 *, u32))0x40001398u)     /* a binary semaphore: count, waiter */
#define OS_SEM_TAKE ((void (*)(volatile u32 *))0x4000141au)          /* waits (the DT2's microsecond wait's own) */
#define OS_SEM_GIVE ((void (*)(volatile u32 *))0x4000155cu)          /* from a task or an interrupt */
static volatile u32 pg_sem[2] __attribute__((section(".data"))) = {0, 0};   /* fl9: one page at a time */
static int pg_on __attribute__((section(".data"))) = 0;                    /* (once the tasks exist) */

/* one page: its tag and 1,024 words, then the receiver's 100 us; BG: sleeping, else spinning (the UI task's sends) */
static int send_page(const u8 *buf, u32 off, u32 at, u32 bytes, int bg)
{
    u32 n = bytes - at >= 4096u ? 8u : (bytes - at) / 512u, s = (off + at) / 512u, tag = TAG_MAGIC << 24 | n << 20 | s;
    if (!send_word(tag))
        return -1;
    fl_sa += tag;
    fl_sb += fl_sa;
    for (u32 k = 0; k < PAGE_WORDS; k++) {
        u32 w = k < n * 128u ? le32(buf + at + 4u * k) : 0u;
        if (k < n * 128u) {                     /* the sums of what should arrive (the self-test's check) */
            fl_sa += w;
            fl_sb += fl_sa;
        }
        if (!send_word(w))
            return -1;
    }
    if (bg) {
        OS_SLEEP_US(GAP / US);                  /* as the DT2's page sender: the CPU to the other tasks */
    } else {
        u32 t1 = TICKS;
        while (TICKS - t1 < GAP)
            ;
    }
    return 0;
}

static int send_pages(const u8 *buf, u32 off, u32 bytes, int bg)
{
    for (u32 at = 0; at < bytes; at += 4096u) {
        if (pg_on)
            OS_SEM_TAKE(pg_sem);
        int r = send_page(buf, off, at, bytes, bg);
        if (pg_on)
            OS_SEM_GIVE(pg_sem);
        if (r)
            return -1;
    }
    return 0;
}

/* -- fl9: the two tasks ----------------------------------------------------------------------------------- */
#define P_TCB ((u32 *)(SMP_MIRROR + 0x4FBF00u))      /* the mirror's top: unused above + 0x408000 (lib.c's EXT) */
#define P_STACK ((void *)(SMP_MIRROR + 0x4FC000u))
#define V_TCB ((u32 *)(SMP_MIRROR + 0x4FBE00u))
#define V_STACK ((void *)(SMP_MIRROR + 0x4F0000u))
#define P_BUF ((u8 *)(SMP_MIRROR + 0x4C0000u))       /* a project piece, 32 KB */
#define V_BUF ((u8 *)(SMP_MIRROR + 0x4D0000u))       /* a preview piece, 64 KB (a stereo one is read at twice) */
#define STACK_BYTES 0x4000u
#define PIECE 0x8000u                                /* the DT2's: 32 KB read, then sent */
#define P_PRIORITY 3u                                /* the DT2's project load (its worker); the UI task's is 6 */
#define V_PRIORITY 5u                                /* the DT2's preview streamer */
_Static_assert(0x4C0000u + PIECE <= 0x4D0000u && 0x4D0000u + 2u * PIECE <= 0x4F0000u && 0x4F0000u + STACK_BYTES <= 0x4FBE00u,
               "the buffers and the stacks fit below the TCBs");
enum { T_IDLE, T_RUN, T_DONE, T_SEND_FAILED, T_READ_FAILED, T_STOPPED };
volatile u32 smp_fl_tasks __attribute__((section(".data"))) = 0;      /* bit 0 the project task has run, bit 1 the preview's */

/* the project task: one sample's frames, [p_off, p_off + p_bytes) of the pool, read and sent 32 KB at a time; with
 * P_FOLD, its slot sum run on over them (link.c's fold, from p_a, p_b) */
static volatile u32 p_sem[2] __attribute__((section(".data"))) = {0, 0};
static volatile u32 p_state __attribute__((section(".data"))) = 0, p_stop __attribute__((section(".data"))) = 0;
static volatile u32 p_off __attribute__((section(".data"))) = 0, p_bytes __attribute__((section(".data"))) = 0;
static volatile u32 p_done __attribute__((section(".data"))) = 0, p_fold __attribute__((section(".data"))) = 0;
static volatile u32 p_a __attribute__((section(".data"))) = 0, p_b __attribute__((section(".data"))) = 0;

void smp_fl_p_step(void)                        /* the job, if one was handed over (the emulator calls it too) */
{
    extern int smp_image_read(u32 off, u32 bytes, void *buf);
    extern void smp_frames_seen(u32 off, u32 bytes, const u8 *buf);
    if (p_state != T_RUN)
        return;
    while (p_done < p_bytes) {
        if (p_stop) {
            p_state = T_STOPPED;
            return;
        }
        u32 n = p_bytes - p_done < PIECE ? p_bytes - p_done : PIECE, at = p_off + p_done;
        if (smp_image_read(at, n, P_BUF) != 0) {
            p_state = T_READ_FAILED;            /* (link.c stops, as for its own read) */
            return;
        }
        u32 a = p_a, b = p_b;
        if (p_fold)
            for (u32 i = 0; i < n; i++) {
                a += P_BUF[i];
                b += a;
            }
        smp_frames_seen(at, n, P_BUF);          /* the overview and the slices' columns (link.c) */
        if (send_pages(P_BUF, at, n, 1) != 0) {
            smp_fl_fallbacks++;
            fl_off(WHY_SEND);                   /* the rest of it over the TDM link (link.c), and the link off */
            p_state = T_SEND_FAILED;
            return;
        }
        smp_fl_chunks++;
        p_a = a;
        p_b = b;
        p_done += n;
    }
    p_state = T_DONE;
}

static void p_main(void)
{
    smp_fl_tasks |= 1u;
    for (;;) {
        OS_SEM_TAKE(p_sem);
        smp_fl_p_step();
    }
}

int smp_fl_p_ready(void)                        /* a sample's frames can go to the task */
{
    return smp_fl_state == 4 && (smp_fl_tasks & 1u) && p_state != T_RUN;
}

int smp_fl_p_busy(void)
{
    return p_state == T_RUN;
}

void smp_fl_p_stop(void)                        /* the load it belongs to is over (link.c's smp_load): stop at a piece */
{
    if (p_state == T_RUN)
        p_stop = 1;
}

/* OFF, BYTES: 512-aligned -> 0 handed over, -1 not (the caller reads and sends it as before) */
int smp_fl_p_load(u32 off, u32 bytes, int fold, u32 a, u32 b)
{
    if (!smp_fl_p_ready() || ((off | bytes) & 511u) || !bytes || off / 512u + bytes / 512u > SECTORS)
        return -1;
    p_off = off;
    p_bytes = bytes;
    p_done = 0;
    p_fold = (u32)fold;
    p_a = a;
    p_b = b;
    p_stop = 0;
    p_state = T_RUN;
    OS_SEM_GIVE(p_sem);
    return 0;
}

/* -> 0 still going, 1 done, -1 its send gave up (the fast link off: the rest from *DONE over the TDM link), -2 a
 * read failed; *DONE the bytes sent, *A *B the sum over them */
int smp_fl_p_result(u32 *done, u32 *a, u32 *b)
{
    u32 st = p_state;
    if (st == T_RUN)
        return 0;
    *done = p_done;
    *a = p_a;
    *b = p_b;
    p_state = T_IDLE;
    return st == T_DONE ? 1 : st == T_SEND_FAILED ? -1 : -2;
}

/* the preview task: library entry v_k's frames from byte v_src (a stereo one's at twice, summed to mono as link.c's
 * K_PREVIEW does) to the pool at v_off, v_bytes of it, 32 KB at a time */
static volatile u32 v_sem[2] __attribute__((section(".data"))) = {0, 0};
static volatile u32 v_state __attribute__((section(".data"))) = 0, v_stop __attribute__((section(".data"))) = 0;
static volatile int v_k __attribute__((section(".data"))) = -1;
static volatile u32 v_off __attribute__((section(".data"))) = 0, v_bytes __attribute__((section(".data"))) = 0;
static volatile u32 v_st __attribute__((section(".data"))) = 0, v_sbytes __attribute__((section(".data"))) = 0;
volatile u32 smp_fl_v_done __attribute__((section(".data"))) = 0;     /* bytes of it in the DSP */

static void v_run(u32 upto)                      /* to UPTO bytes of it in the DSP */
{
    extern int smp_lib_read(int k, u32 off, u32 bytes, void *buf);
    while (smp_fl_v_done < upto) {
        if (v_stop) {
            v_state = T_STOPPED;
            return;
        }
        u32 n = upto - smp_fl_v_done < PIECE ? upto - smp_fl_v_done : PIECE, at = v_off + smp_fl_v_done;
        u32 rn = v_st ? 2u * n : n, ro = v_st ? 2u * smp_fl_v_done : smp_fl_v_done;
        if (v_st && ro + rn > v_sbytes) {       /* the file's end inside the piece: zeros past it */
            for (u32 j = ro < v_sbytes ? v_sbytes - ro : 0u; j < rn; j++)
                V_BUF[j] = 0;
            rn = ro < v_sbytes ? v_sbytes - ro : 0u;
        }
        if (rn && smp_lib_read(v_k, ro, rn, V_BUF) != 0) {
            v_state = T_READ_FAILED;
            return;
        }
        if (v_st)                               /* L R -> (L + R) / 2, in place */
            for (u32 i = 0; i < n / 2u; i++) {
                int l = (short)(V_BUF[4u * i] | V_BUF[4u * i + 1u] << 8);
                int r = (short)(V_BUF[4u * i + 2u] | V_BUF[4u * i + 3u] << 8);
                int m = (l + r) >> 1;
                V_BUF[2u * i] = (u8)m;
                V_BUF[2u * i + 1u] = (u8)(m >> 8);
            }
        if (send_pages(V_BUF, at, n, 1) != 0) {
            smp_fl_fallbacks++;
            fl_off(WHY_SEND);                   /* the preview stops; the link off */
            v_state = T_SEND_FAILED;
            return;
        }
        smp_fl_v_done += n;
    }
}

void smp_fl_v_step(void)                        /* the rest, in the task (the emulator calls it too) */
{
    if (v_state != T_RUN)
        return;
    v_run(v_bytes);
    if (v_state == T_RUN)
        v_state = T_DONE;
}

static void v_main(void)
{
    smp_fl_tasks |= 2u;
    for (;;) {
        OS_SEM_TAKE(v_sem);
        smp_fl_v_step();
    }
}

int smp_fl_v_ready(void)                        /* the task can take a preview now (none of its own under way) */
{
    return smp_fl_state == 4 && (smp_fl_tasks & 2u) && v_state != T_RUN;
}

void smp_fl_v_stop(void)                        /* a newer preview, or the preview stopped: the old stops at a piece */
{
    if (v_state == T_RUN)
        v_stop = 1;
}

int smp_fl_v_busy(void)
{
    return v_state == T_RUN;
}

/* library entry K, BYTES of it (STEREO: its SBYTES at twice, summed to mono) to the pool at OFF: its first FIRST
 * bytes sent now, by the caller (the UI task: the DT2's preview builder, 0x40154112, sends its first 128 KB itself),
 * the rest by the task -> 0 under way, -1 not (the caller's preview stops) */
int smp_fl_v_load(int k, u32 off, u32 bytes, int stereo, u32 sbytes, u32 first)
{
    if (!smp_fl_v_ready() || (off & 511u) || !bytes || off / 512u + (bytes + 511u) / 512u > SECTORS)
        return -1;
    v_k = k;
    v_off = off;
    v_bytes = bytes;
    v_st = (u32)stereo;
    v_sbytes = sbytes;
    smp_fl_v_done = 0;
    v_stop = 0;
    v_state = T_RUN;
    v_run(first < bytes ? first : bytes);
    if (v_state != T_RUN)
        return -1;
    OS_SEM_GIVE(v_sem);
    return 0;
}

int smp_fl_v_failed(void)                       /* its read or send failed (link.c stops the preview) */
{
    return v_state == T_READ_FAILED || v_state == T_SEND_FAILED;
}

static void task_start(u32 *tcb, void (*entry)(void), u32 priority, void *stack, volatile u32 *sem)
{
    for (u32 k = 0; k < 64u; k++)
        tcb[k] = 0;
    OS_SEM_INIT(sem, 0);
    OS_TASK_CREATE(tcb, entry, priority, stack, STACK_BYTES);
    OS_TASK_START(tcb);
}

static void tasks_start(void)                   /* once, when the self-test has passed (the UI task) */
{
    OS_SEM_INIT(pg_sem, 1);
    pg_on = 1;
    task_start(P_TCB, p_main, P_PRIORITY, P_STACK, p_sem);
    task_start(V_TCB, v_main, V_PRIORITY, V_STACK, v_sem);
}

int smp_fl_match(const u16 *h)                  /* the receiver's running sums: everything sent so far, as sent */
{
    return (h[10] | (u32)h[11] << 16) == fl_sa && (h[12] | (u32)h[13] << 16) == fl_sb;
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
        fl_seq = smp_command(CMD_LINK, SUMS, 0, 0, 0);     /* fl4: and the receiver's running sums over that page */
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
        tasks_start();                          /* fl9 */
    }
    return 1;
}

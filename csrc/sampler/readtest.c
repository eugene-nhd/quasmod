/* TEST BUILD ONLY (drive lane, notes/DRIVE-LINK.md step 6): how fast does the +Drive read? Nothing here writes to it.
 *
 *  32 READ TIME  u32 offset in the sample image (512-aligned), u32 bytes a request (512..65536, 512-aligned),
 *                u8 requests (1..8; 256 KB at most in all), one after another
 *                -> u16 requests done, u16 (0: all read; 1: the +Drive refused the next), u32 ticks in the reads,
 *                u32 the slowest one, u32 the sum of all the words read, u32 how many differ from the one before
 * 132 ticks a us. Status 1 (refused, nothing read): a bad field, or an upload, a load, a preview, a project switch or
 * ERASE under way. From the MIDI input task, as an upload's writes; BUF is the upload's stage (64 KB). */

typedef unsigned int u32;
typedef unsigned char u8;

#define TICKS (*(const volatile u32 *)0xFC07000Cu)
#define MOST 0x40000u

extern int smp_pl_image_read(u32 off, u32 bytes, void *buf);      /* link.c's image_read: inside the image only */
extern int smp_lstate, smp_pv_state, smp_er_lock;                  /* the loader (0 idle, 4 done), a preview, ERASE */
extern int smp_pl_busy(void);

static u32 get4(const u8 *p) { return (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3]; }
static u32 put4(u8 *rp, u32 r, u32 v)
{
    for (u32 k = 0; k < 4; k++)
        rp[r + k] = (u8)(v >> (24u - 8u * k));
    return r + 4;
}

u32 smp_read_rx(const u8 *rq, u32 n, u8 *rp, u32 r, u8 *st, u32 *buf, u32 uploading)
{
    u32 at = n >= 12 ? get4(rq + 3) : 1u, bytes = n >= 12 ? get4(rq + 7) : 0, count = n >= 12 ? rq[11] : 0;
    if (((at | bytes) & 511u) || !bytes || bytes > 0x10000u || !count || count > 8u || bytes * count > MOST
        || uploading || smp_er_lock || smp_pv_state || (smp_lstate != 0 && smp_lstate != 4) || smp_pl_busy()) {
        *st = 1;
        return r;
    }
    u32 done = 0, ticks = 0, slowest = 0, sum = 0, change = 0, last = 0;
    for (; done < count; done++, at += bytes) {
        u32 t = TICKS;
        int bad = smp_pl_image_read(at, bytes, buf);
        t = TICKS - t;
        if (bad)
            break;
        ticks += t;
        if (t > slowest)
            slowest = t;
        for (u32 k = 0; k < bytes / 4u; k++) {
            sum += buf[k];
            change += buf[k] != last;
            last = buf[k];
        }
    }
    r = put4(rp, r, done << 16 | (done < count));
    r = put4(rp, r, ticks);
    r = put4(rp, r, slowest);
    r = put4(rp, r, sum);
    return put4(rp, r, change);
}

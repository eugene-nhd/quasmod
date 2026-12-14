/* TEST BUILD ONLY (drive lane, notes/DRIVE-LINK.md step 4): is the sound chip's LP0_ACK pin wired to the
 * ColdFire's RGPIO bit 0? Two SysEx commands; link.c hands them over. The computer sets the pace: nothing
 * here waits for the line, and nothing here writes the port.
 *
 *  32 LINE SET   u8 operation (dnfw.sampler.linetest) -> u16 the command's sequence. Status 1 (refused) if the
 *                operation is unknown, or would drive the line (1..3) while our end is not an enabled input
 *  33 LINE READ  -> u16 direction, u16 enable, u16 samples taken, u16 how many had bit 0 set, u16 the last
 *                sample whole, u16 the DSP's status checks out, u16 halves 1 and 10..14 of it */

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define RGPIO_DIR  (*(const volatile u16 *)0x8C000000u)
#define RGPIO_DATA (*(const volatile u16 *)0x8C000002u)
#define RGPIO_ENB  (*(const volatile u16 *)0x8C000004u)
#define LINE_SAMPLES 256u

extern u32 smp_command(u32 cmd, u32 src, u32 chan, u32 thres, u32 dest_frames);
extern int smp_status(u16 *out);

static u32 put(u8 *rp, u32 r, u32 v)
{
    rp[r] = (u8)(v >> 8);
    rp[r + 1] = (u8)v;
    return r + 2;
}

u32 smp_line_rx(u32 cmd, const u8 *rq, u32 n, u8 *rp, u32 r, u8 *st)
{
    if (cmd == 32) {
        u32 op = n >= 4 ? rq[3] : 0xFFu;
        int input = !(RGPIO_DIR & 1u) && (RGPIO_ENB & 1u);
        if (op > 5u || (op >= 1u && op <= 3u && !input)) {
            *st = 1;
            return r;
        }
        return put(rp, r, smp_command(CMD_LINE, op, 0, 0, 0) & 0xFFFFu);
    }
    u32 ones = 0, v = 0;
    for (u32 k = 0; k < LINE_SAMPLES; k++) {
        v = RGPIO_DATA;
        ones += v & 1u;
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

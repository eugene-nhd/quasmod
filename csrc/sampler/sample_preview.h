/* FR-01: bounded auto-preview scheduling; no I/O in this policy. */
#ifndef DN2_SAMPLE_PREVIEW_H
#define DN2_SAMPLE_PREVIEW_H
#define FB_AUTO_STOP 1u
#define FB_AUTO_PLAY 2u
#define FB_AUTO_WAIT 180u /* 120 ms, after the cursor rests */
#define FB_AUTO_TRIES 6u
struct fb_auto_state { unsigned key, at, tries, played; };
static unsigned fb_auto_key(int store, int slot)
{
    return ((unsigned)store << 16) | (unsigned)(slot + 1);
}
static unsigned fb_auto_step(struct fb_auto_state *s, int enabled, int visible,
                             int eligible, int store, int slot, unsigned now)
{
    if (!enabled || !visible || !eligible || slot < 0 || store < 0 || store > 1) {
        unsigned stop = s->key ? FB_AUTO_STOP : 0u;
        s->key = s->at = s->tries = s->played = 0;
        return stop;
    }
    unsigned key = fb_auto_key(store, slot);
    if (key != s->key) {
        s->key = key; s->at = now; s->tries = s->played = 0;
        return FB_AUTO_STOP;
    }
    if (s->played || s->tries >= FB_AUTO_TRIES || now - s->at < FB_AUTO_WAIT)
        return 0;
    s->at = now;
    ++s->tries;
    return FB_AUTO_PLAY;
}
static void fb_auto_manual(struct fb_auto_state *s, int store, int slot, unsigned now)
{
    s->key = fb_auto_key(store, slot); s->at = now; s->played = 1;
}
#endif

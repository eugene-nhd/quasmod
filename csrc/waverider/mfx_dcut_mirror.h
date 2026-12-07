/* DCUT uses the per-voice parameter mirror, never the outgoing DSP frame.
 * The mirror base overlaps the tail of that frame; only the indexed DCUT
 * words are destinations. Keep the compiler's bound tied to that index. */
#ifndef MFX_DCUT_MIRROR_H
#define MFX_DCUT_MIRROR_H
#define MFX_DCUT_MIRROR_BASE 0x800068e4ul
#define MFX_DCUT_FIRST_CELL (17 + 78)
#define MFX_DCUT_VOICE_WORDS 101
#define MFX_DCUT_VOICES 16
_Static_assert(MFX_DCUT_MIRROR_BASE + 2ul * MFX_DCUT_FIRST_CELL >= 0x80005e60ul + 2748ul,
               "DCUT mirror cells must lie past the outgoing DSP frame");
#endif

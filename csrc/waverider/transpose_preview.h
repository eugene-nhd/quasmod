/* BUG-09: stock MainScreenView's live semitone preview, also used by the
 * sample-page reader in smp_page.c. These are byte offsets, not neighbouring
 * longword fields: +536 value, +545 active for TRK previews; the existing
 * FUNC preview uses +540/+544. Accessors are replaceable only for
 * the native regression; firmware reads the stock object without writing it. */
#ifndef WR_TRANSPOSE_PREVIEW_H
#define WR_TRANSPOSE_PREVIEW_H
#ifndef TP_WORD
#define TP_WORD(a) (*(const volatile unsigned int *)(a))
#endif
#ifndef TP_BYTE
#define TP_BYTE(a) (*(const volatile unsigned char *)(a))
#endif

static inline int tp_pending(unsigned int screen, unsigned int context, int *value)
{
    unsigned int main = TP_WORD(0x44647980u);
    if (!screen || main < 0x40000000u || main > 0x48000000u - 552u || (main & 3u)
        || TP_WORD(main) != 0x401E02E0u || TP_WORD(main + 44u) != screen
        || (context && TP_WORD(main + 152u) != context))
        return 0;
    if (TP_BYTE(main + 545u)) {
        *value = (int)TP_WORD(main + 536u);
        return 1;
    }
    /* Preserve the pre-existing FUNC transpose preview on pages that use it. */
    if (TP_BYTE(main + 544u)) {
        *value = (int)TP_WORD(main + 540u);
        return 1;
    }
    return 0;
}

static inline unsigned int tp_signature(unsigned int screen)
{
    int value;
    return tp_pending(screen, 0, &value) ? ((unsigned int)value << 1) | 1u : 0u;
}
#endif

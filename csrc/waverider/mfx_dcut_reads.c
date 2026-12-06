/* DCUT keeps its original record 60 / sound slot 78. Its extended HP half
 * needs an unsigned read, while every other native signed parameter keeps
 * the stock interpretation. Test the actual sound's filter, not the page's
 * global descriptor: sequencer and held locks can belong to another track. */
typedef unsigned char u8;
typedef unsigned short u16;

#ifndef MFX_DCUT_KIT_PTR
#define MFX_DCUT_KIT_PTR (*(u8 *volatile *)0x800052A0u)
#endif

static int dcut_value(int value, unsigned int slot, const u8 *sound)
{
    /* 0xffff is the stock unassigned-lock sentinel, never a DCUT value. */
    if (slot == 78 && sound && sound[0xdf] == 14 && (u16)value != 0xffff)
        return (u16)value;
    return value;
}

int mfx_dcut_sound_value(const u8 *sound, unsigned int slot)
{
    int value = *(const signed short *)(sound + 20 + 2 * slot);
    return dcut_value(value, slot, sound);
}

int mfx_dcut_lock_value(int value, unsigned int slot, unsigned int track)
{
    if (slot != 78 || track >= 16 || value == -1)
        return value;
    const u8 *kit = MFX_DCUT_KIT_PTR;
    return dcut_value(value, slot, kit ? kit + 52 + 1163 * track : 0);
}

/* Pattern data operations cannot rely on the current kit or sound: the kit
 * may load later, and sound locks may select a different filter. The only
 * extended signed-negative words belong to an ordinary slot-78 lane. */
int mfx_dcut_hp_lock(const u8 *lane, unsigned int raw)
{
    return lane[0] == 78 && lane[1] < 16 && raw >= 0x8000 && raw <= 0xfe00;
}

#ifndef SMP_SLICE_SELECT_H
#define SMP_SLICE_SELECT_H

/* 0 and 1 select NOTE. Existing even detents select 1..63, and 127 selects 64. */
static inline int smp_slice_number(int raw)
{
    return raw >= 127 ? 64 : raw >> 1;
}

static inline int smp_slice_raw(int slice)
{
    return slice >= 64 ? 127 : slice * 2;
}

#endif

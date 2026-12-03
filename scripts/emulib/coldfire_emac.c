/* MCF547x Reference Manual rev. 5, §4.3.1, pp. 4-14/4-15.
 * Linux/x86-64 private interposition for the one pinned Unicorn helper.
 * The stock routine reads MACSR at CPUM68KState+0x138. run_emac_checked.sh
 * pins that exact ELF; all operands and remaining CPU/exception state
 * continue through Unicorn's original m68k instruction translator. */
typedef __INT64_TYPE__ i64;
typedef __UINT64_TYPE__ u64;
typedef __INT32_TYPE__ i32;
typedef __UINT32_TYPE__ u32;
u64 helper_macmulf_m68k(const void *env, u32 a, u32 b)
{
    const unsigned char *cpu = env;
    i64 product = (i64)(i32)a * (i64)(i32)b;
    i64 result = product >> 23;
    u32 remainder = (u64)product & 0x7fffff;
    if ((cpu[0x138] & 0x10) &&
        (remainder > 0x400000 || (remainder == 0x400000 && (result & 1)))) {
        ++result;
    }
    return (u64)result;
}

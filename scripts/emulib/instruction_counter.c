/* Signature of Unicorn's uc_cb_hookcode_t. Each observed guest instruction
 * increments the counter supplied for this particular hook registration. */
#include <stdint.h>

struct uc_struct;

void count_instruction(struct uc_struct *uc, uint64_t address, uint32_t size, void *data)
{
    (void)uc;
    (void)address;
    (void)size;
    ++*(uint64_t *)data;
}

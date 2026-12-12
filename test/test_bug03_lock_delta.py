"""Exercise the production SAMP held-encoder edit with independent mock stock locks.

The cross-core slides gate still exercises saved legacy SLD/SLEN records. New
trigs expose regular parameter locking and the two stock empty TRIG-page slots.
"""
import ctypes
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def edit(tmp_path_factory):
    source = (ROOT / "csrc/slides/slide.c").read_text()
    start = source.index("struct sample_edit {")
    end = source.index("/* Set only while", start)
    guest = source[start:end]
    folder = tmp_path_factory.mktemp("held-samp-lock")
    test = folder / "edit.c"
    test.write_text("""
#include <stdint.h>
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint8_t u8;
struct held { u8 *table; u32 track, first, len; };
static u8 held_object[728];
static u16 *slots;
static unsigned claimed;
static u8 test_kit[2500], *test_pattern;
#define D
#define HELD_OBJ held_object
#define SAMP_KIT ((u8 *)test_kit)
#define SOUND_TYPE 0xde
#define PATTERN test_pattern
#define SMP_SAMP_ID 256
#define BIT_TEST(selected, step) ((selected)[step])
#define SAMP_GRID_HOLD(obj, val) (claimed += (val))
#define SAMP_LOCK_GET(ctx, id, step) slots[step]
#define SAMP_LOCK_SET(ctx, id, val, step) (slots[step] = val)
#define SAMP_LOCK_CLEAR(ctx, id, step) (slots[step] = 0xffff)
static int active_lock_table(struct held *h) {
    h->table = (u8 *)slots;
    h->track = 1;
    h->len = 128;
    return slots != 0;
}
static int held(struct held *h) {
    if (!active_lock_table(h)) return 0;
    for (h->first = 0; h->first < h->len; ++h->first)
        if (held_object[600 + h->first]) return 1;
    return 0;
}
""" + guest + """
int run(u16 *values, const u8 *mask, int track, int base, int delta) {
    slots = values;
    for (int n = 0; n < 128; ++n) held_object[600 + n] = mask[n];
    claimed = 0;
    int first = smp_held_sample_step(track, base, delta, 0);
    unsigned expected = first >= 0 && delta != 0;
    return claimed == expected ? first : -2;
}
void finish(int cancel) { smp_held_sample_finish(cancel); }
int open_drawer(int delta) { return smp_held_sample_step(1, 3, delta, 1); }
void switch_pattern(void) { test_pattern = test_pattern ? 0 : (u8 *)slots; }
void change_machine(void) { test_kit[52 + 1163 + SOUND_TYPE] ^= 1; }
""")
    out = folder / "edit.so"
    subprocess.run(["cc", "-std=c11", "-fPIC", "-shared", "-Wall", "-Wextra", "-Werror",
                    str(test), "-o", str(out)], check=True)
    lib = ctypes.CDLL(str(out))
    fn = lib.run
    fn.argtypes = [ctypes.POINTER(ctypes.c_uint16), ctypes.POINTER(ctypes.c_uint8),
                   ctypes.c_int, ctypes.c_int, ctypes.c_int]
    fn.finish = lib.finish
    fn.open_drawer = lib.open_drawer
    fn.begin_file = lib.smp_held_file_begin
    fn.file_active = lib.smp_held_file_active
    fn.file_valid = lib.smp_held_file_valid
    fn.finish_file = lib.smp_held_file_finish
    fn.switch_pattern = lib.switch_pattern
    fn.change_machine = lib.change_machine
    return fn


@pytest.mark.parametrize("start,delta,want", [
    ((None, 90), 1, (4, 91)),
    ((126, 95), 7, (127, 102)),
    ((0, 2), -3, (0, 0)),
    ((3, 8), -1, (2, 7)),
    ((None, None), -127, (0, 0)),
])
def test_samp_turn_edits_each_held_step(edit, start, delta, want):
    slots = (ctypes.c_uint16 * 128)(*([65535] * 128))
    mask = (ctypes.c_uint8 * 128)()
    for step, initial in zip((0, 127), start):
        mask[step] = 1
        slots[step] = 65535 if initial is None else initial << 8
    assert edit(slots, mask, 1, 3, delta) == want[0]
    assert (slots[0], slots[127]) == tuple(val << 8 for val in want)
    assert all(word == 65535 for word in slots[1:127])


def test_every_bank_a_slot_on_every_step_and_cancel(edit):
    # OFF + A001..A127, a different selection per step. Restore includes
    # pre-existing fractional legacy words and unassigned steps.
    slots = (ctypes.c_uint16 * 128)()
    mask = (ctypes.c_uint8 * 128)()
    for delta in (-127, -4, -1, 1, 4, 127):
        edit.finish(0)
        for i in range(128):
            slots[i] = (i << 8) | 37
            mask[i] = 1
        before = tuple(slots)
        assert edit(slots, mask, 1, 0, delta) == max(0, delta)
        assert tuple(slots) == tuple(min(127, max(0, i + delta)) << 8 for i in range(128))
        edit.finish(1)
        assert tuple(slots) == before
    for i in range(128):
        edit.finish(0)
        for j in range(128):
            mask[j] = int(j == i)
            slots[j] = 65535
        assert edit(slots, mask, 1, i, 1) == min(127, i + 1)
        assert slots[i] == min(127, i + 1) << 8
        edit.finish(1)
        assert all(word == 65535 for word in slots)


def test_no_selection_read_only_and_other_tracks(edit):
    slots = (ctypes.c_uint16 * 128)(*([65535] * 128))
    mask = (ctypes.c_uint8 * 128)()
    assert edit(slots, mask, 1, 7, 1) == -1
    mask[3] = mask[126] = 1
    assert edit(slots, mask, 2, 7, 1) == -1
    assert edit(slots, mask, 1, 7, 0) == 7
    assert all(word == 65535 for word in slots)


@pytest.mark.parametrize("delta", [-7, 1, 15])
def test_held_entry_allocates_the_current_sample_and_preserves_existing_raw_locks(edit, delta):
    slots = (ctypes.c_uint16 * 128)(*([65535] * 128))
    slots[12] = 0x0955
    mask = (ctypes.c_uint8 * 128)()
    mask[4] = mask[12] = 1
    assert edit(slots, mask, 1, 3, 0) == 3
    assert edit.open_drawer(delta) == 3
    assert (slots[4], slots[12]) == (0x0300, 0x0955)
    assert edit(slots, mask, 1, 3, 1) == 4
    assert (slots[4], slots[12]) == (0x0400, 0x0a00)


@pytest.mark.parametrize("cancel", [False, True])
def test_finish_restores_only_drawer_edits_including_a_new_lock(edit, cancel):
    slots = (ctypes.c_uint16 * 128)(*([65535] * 128))
    mask = (ctypes.c_uint8 * 128)()
    slots[7] = 11 << 8
    slots[91] = 5 << 8
    edit.finish(0)
    mask[1] = mask[7] = 1
    assert edit(slots, mask, 1, 3, 1) == 4
    mask[1] = 0  # This step was released while the second remains held.
    assert edit(slots, mask, 1, 3, 2) == 14
    edit.finish(int(cancel))
    assert (slots[1], slots[7]) == ((65535, 11 << 8) if cancel else (4 << 8, 14 << 8))
    assert slots[91] == 5 << 8


def test_file_cancel_recovers_a_full_original_word_and_preserves_a_later_external_write(edit):
    slots = (ctypes.c_uint16 * 128)(*([65535] * 128))
    slots[3], slots[18] = 0x0217, 7 << 8
    mask = (ctypes.c_uint8 * 128)()
    mask[3] = mask[18] = 1
    edit.finish(0)
    assert edit(slots, mask, 1, 3, 1) == 3
    assert edit.begin_file(1)
    slots[18] = 12 << 8  # A different source changed the second step afterwards.
    edit.finish_file(0, 1)
    assert slots[3] == 0x0217 and slots[18] == 12 << 8


@pytest.mark.parametrize("action", ["assign", "cancel", "conflict", "switch", "pattern", "machine"])
def test_file_target_remembers_original_steps_after_release(edit, action):
    slots = (ctypes.c_uint16 * 128)(*([65535] * 128))
    mask = (ctypes.c_uint8 * 128)()
    slots[12], slots[37] = 0x0855, 0x0c00
    mask[6] = mask[12] = mask[37] = 1
    assert edit(slots, mask, 1, 3, 1) == 4
    mask[37] = 0
    assert edit(slots, mask, 1, 3, 0) == 4
    assert edit.begin_file(1) and edit.file_active()
    mask[6] = mask[12] = 0
    assert edit(slots, mask, 1, 3, 0) == -1 and edit.file_valid()
    if action == "conflict":
        slots[6] = 0x0a77
    if action == "switch":
        other = (ctypes.c_uint16 * 128)(*([0x5533] * 128))
        edit(other, mask, 1, 3, 0)
        assert not edit.file_valid()
    if action == "pattern":
        edit.switch_pattern()
        assert not edit.file_valid()
    if action == "machine":
        edit.change_machine()
        assert not edit.file_valid()
    assert bool(edit.finish_file(23, action == "cancel")) == (action == "assign")
    assert not edit.file_active()
    if action == "switch":
        assert set(other) == {0x5533}
    if action in ("switch", "pattern", "machine"):
        assert (slots[6], slots[12], slots[37]) == (0x0400, 0x0900, 0x0d00)
    elif action == "assign":
        assert (slots[6], slots[12], slots[37]) == (0x1700, 0x1700, 0x0d00)
    else:
        assert (slots[6], slots[12], slots[37]) == (0x0a77 if action == "conflict" else 0xffff, 0x0855, 0x0d00)
    assert all(word == 65535 for step,word in enumerate(slots) if step not in (6, 12, 37))

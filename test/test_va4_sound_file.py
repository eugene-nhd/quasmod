"""t46: a converted VA4 sound's hidden bytes land in the bottom byte of their own stored word. The stored struct is raw[5:]
(magic beefbace at raw[5]) with big-endian words from stored + 28 (stock 1.11's LOAD reads them so: out/va4/loadalign.py
in the emulator). Up to t45 they went one word early (004's ENVF > F2FRQ route was lost on the unit)."""
from dnfw.va import sound_file as SF
from dnfw.va4 import sound_file as S4

STORED_AT, VALUES = 5, 28


def word(raw, lock):
    at = STORED_AT + VALUES + 2 * lock
    return raw[at] << 8 | raw[at + 1]


def test_hidden_byte_is_its_own_words_bottom_byte():
    raw = bytearray(364)
    s1, s2 = 80, 77                                  # two slots whose locks are neighbours
    l1, l2 = SF.LOCK_OF_SLOT[s1], SF.LOCK_OF_SLOT[s2]
    S4._put(raw, s1, 8, 0x27)
    assert word(raw, l1) == 0x0827
    S4._put(raw, s2, 64, 0)
    assert word(raw, l2) == 0x4000 and word(raw, l1) == 0x0827


def test_magic_is_where_the_stored_struct_starts():
    assert STORED_AT + VALUES == 0x21

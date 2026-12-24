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


def test_layout_2_the_converter_writes_what_the_firmware_reads():
    """2026-12-24 (VA4's FX page stock's): the six that were in FX BR, SRR and OVER's words are in LFO3's low bytes, the
    marker under LFO3 MODE; the converter's table (a4.LAYOUT) is the firmware's (layout.EXTRAS), BR SRR OVER none of
    them; layout 1's hosts (OLD) are what t15 and before read"""
    from dnfw.va4 import a4 as A4
    from dnfw.va4 import layout as L
    want = {}
    for x in L.EXTRAS:
        if x.kind != "fork":
            want.setdefault(x.slot, [None, None])[x.half == "lo"] = x.name
    want.setdefault(L.MARK_SLOT, [None, None])[1] = "MARK"
    assert {s: tuple(v) for s, v in want.items()} == A4.LAYOUT
    assert not set(A4.LAYOUT) & set(L.OLD_BORROWED) and not set(L.BORROWED) & set(L.OLD_BORROWED)
    assert {s for s, _h in L.OLD.values()} == set(L.OLD_BORROWED) == set(L.OLD_RECORDS)
    assert L.OLD == {"VIB SPD": (95, "hi"), "ENV2 LEN": (95, "lo"), "VIB DEP": (96, "hi"),
                     "ENV2 DST B": (96, "lo"), "VIB FAD": (98, "hi"), "AMP SHP": (98, "lo")}   # layout 1, as saved
    # VIB DEP and AMP SHP (and the marker) where no VA4 page shows the word, so no p-lock holds them
    shown = {L.cell_of(c[1])[1] for p in L.PAGES for c in p[4] if c and not L.cell_of(c[1])[2]}
    assert {L.BY_NAME["VIB DEP"].slot, L.BY_NAME["AMP SHP"].slot, L.MARK_SLOT}.isdisjoint(shown)
    d = L.default_words()
    assert d[L.RECORD[L.MARK_SLOT]] & 0xFF == L.MARK and not {301, 302, 304} & set(d)


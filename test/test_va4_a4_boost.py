"""t48: the A4's F1 RESONANCE BOOST (byte 285) off plays the ladder's RES lower (027 FLORA's release whistle); on, as
before. A made-up 415-byte message (no pack sound in the repo)."""
from dnfw.va4 import a4 as A4


def msg(res: int, boost: int) -> bytes:
    raw = bytearray(b"\xf0\x00\x20\x3c\x06" + bytes(409) + b"\xf7")
    for a in range(10, 414):                          # every value 7-bit: no high bits set
        if (a - 10) % 8:
            raw[a] = 0
    def put(a, v):
        assert (a - 10) % 8 and v < 128
        raw[a] = v
    for a in (43, 45, 47, 49, 70, 72, 107, 125, 127, 129, 139, 141, 271, 93):   # the -64..63 knobs at 0
        put(a, 0x40)
    for a in (203, 244, 246, 248, 251):               # destinations: none
        put(a, A4.NONE)
    put(52, 1), put(54, 1)                            # both oscillators keytracked
    put(123, res)
    put(285, boost)
    return bytes(raw)


def test_boost_on_keeps_res():
    assert A4.va4_port(msg(99, 1))["panel"]["RES"] == 99


def test_boost_off_lowers_res_and_says_so():
    r = A4.va4_port(msg(99, 0))
    assert r["panel"]["RES"] == round(99 * A4.BOOST_OFF_RES)
    assert any("resonance boost off" in x for x in r["lost"])

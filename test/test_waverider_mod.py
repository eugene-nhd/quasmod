"""The Waverider mod: it applies to stock 1.11, refuses anything else, reproduces
the compose it was generated from, and its edits say what they say.

`scripts/gen_waverider_code.py` writes the SPEC from `dnfw.waverider.coldfire`
and refuses unless replaying it gives the compose output byte for byte; what is
asserted here is that the shipped JSON still does, and what the data means.
`scripts/emu_waverider_menu.py` is the behavioural evidence (MACHINE SEL, the
SYN page, the frame), `scripts/sharc_waverider_m5.py` the DSP's.
"""

import pathlib
import struct

import pytest

from dnfw.mods import ModError, check_compatible
from dnfw.mods import platform, waverider
from dnfw.waverider import coldfire as CF

ROOT = pathlib.Path(__file__).resolve().parent.parent
STOCK_111 = ROOT / "00_Resources/00_Firmware/Digitone_II_OS1.11_dist.zip"
BASE = waverider.BASE


@pytest.fixture(scope="module")
def dn2_111():
    if not STOCK_111.exists():
        pytest.skip("Digitone II 1.11 is not in 00_Resources")
    from dnfw.cli.files import read_image
    from dnfw.firmware.load import load
    return load(read_image(STOCK_111))


@pytest.fixture(scope="module")
def stock(dn2_111):
    return dn2_111.container.find(3).unpack()


@pytest.fixture(scope="module")
def applied(dn2_111):
    return waverider.apply(dn2_111)


def at(content: bytes, va: int, n: int) -> bytes:
    return bytes(content[va - BASE:va - BASE + n])


def long_at(content: bytes, va: int) -> int:
    return struct.unpack(">I", at(content, va, 4))[0]


def test_applies_to_both_sections(applied, dn2_111):
    assert set(applied.payloads) == {3, 7}
    # MAIN OS: the stock image, plus the platform area carrying the M7 pages chunk and,
    # since W5, the wave display's chunk, and from PING P2 to v0.44, PING's FLTR-list chunk
    main, chunks = platform.split(applied.payloads[3])
    assert len(main) == len(dn2_111.container.find(3).unpack())
    # pages, the page renderer (its own chunk since v0.13), machines (the wave display
    # chunk went with Waverider, v0.11; PING's with PING, v0.45); v0.20: and, when the owner's MD OS is
    # there, the Machinedrum's screen graphics (copied to RAM, never run: no init entry);
    # v0.26: and the tables the ColdFire sends the DSP at power-on (dnfw.mods.waverider._tables)
    from dnfw.md import rom as md_rom
    want = 5 if md_rom.available() else 3
    # v0.37: and the start-up animation: the stamp's code and its frames (ANIZ); v0.39: and
    # the mod's version label over its last frame (ANZL)
    # v0.632: and the Monomachine effects' FLTR-list chunk (dnfw.mfx.coldfire, PING's old place)
    # v0.634 (owner: "Remove the startup screen for now."): without the animation, no stamp, ANIZ or ANZL
    from dnfw.mods import waverider as W
    kinds = [kind for kind, _ in chunks]
    from dnfw import bootanim as BA
    anim = ([platform.area.CODE, b"ANIZ"] + ([b"ANZL"] if BA.LABEL else [])) if W.START_ANIMATION else []
    assert sorted(kinds) == sorted([platform.area.CODE] * (want + 1) + anim)
    assert len(applied.payloads[7]) > len(dn2_111.container.find(7).unpack())


def test_the_sample_link_hooks_call_into_the_renderer_chunk(applied, stock):
    # v0.14: the SysEx router jsr's into the C chunk, and replays exactly the stock lea it
    # displaced; v0.20: the frame builder is stock again (its words 2650.. are the DSP's
    # per-track routing: writing them made the stock voices buzz)
    main = applied.payloads[3]
    c = waverider.SPEC["c_chunk"]
    lo, hi = c["load"], c["load"] + len(bytes.fromhex(c["code"]))
    assert at(main, CF.LINK_FEED_SITE, 6) == at(stock, CF.LINK_FEED_SITE, 6) == CF.LINK_FEED_STOCK
    for site, stock_bytes, sym in ((CF.LINK_RX_SITE, CF.LINK_RX_STOCK, "smp_rx_hook"),):
        assert at(stock, site, 6) == stock_bytes
        assert at(main, site, 2) == bytes.fromhex("4eb9")
        target = long_at(main, site + 2)
        assert lo <= target < hi, hex(target)
        # the hook replays the displaced lea and returns
        code = _chunked(target, 64)
        assert stock_bytes in code and bytes.fromhex("4e75") in code[code.index(stock_bytes):]


def test_the_fast_link_hook_replays_the_isr_instructions(applied, stock):
    # v0.16: the SSI ISR's 8 bytes at TDM_SITE become jsr smp_tdm_hook ; nop, and the
    # hook ends with the two instructions it displaced, then rts
    main = applied.payloads[3]
    assert at(stock, CF.TDM_SITE, 8) == CF.TDM_STOCK
    assert at(main, CF.TDM_SITE, 2) == bytes.fromhex("4eb9")
    assert at(main, CF.TDM_SITE + 6, 2) == bytes.fromhex("4e71")
    code = _chunked(long_at(main, CF.TDM_SITE + 2), 64)
    assert CF.TDM_STOCK + bytes.fromhex("4e75") in code


def _chunked(va: int, n: int) -> bytes:
    """N bytes at VA from the RAM chunks the mod loads (the machines chunk holds the
    name table, the attribute rows and the list since RESONATOR)."""
    for name in ("machines_chunk", "chunk", "c_chunk"):              # (v0.45: ping_chunk gone)
        c = waverider.SPEC[name]
        code = bytes.fromhex(c["code"])
        if c["load"] <= va and va + n <= c["load"] + len(code):
            return code[va - c["load"]:va - c["load"] + n]
    raise AssertionError(f"{va:#x} is in no chunk")


def _clong(va: int) -> int:
    return struct.unpack(">I", _chunked(va, 4))[0]


def test_the_list_offers_our_machines_then_the_sample_machines_before_midi(applied):
    main = applied.payloads[3]
    begin = long_at(main, CF.LIST_BEGIN + 2)
    end = long_at(main, CF.LIST_END + 2)
    types = [_clong(a) for a in range(begin, end, 4)]
    # v0.15: the five sample machines in the Digitakt II's order (v0.13: ONESHOT, GRID)
    # v0.26: the Monomachine's machines after PERC (6, 7, then 14..)
    from dnfw.mnm import machines as MM
    # v0.19: SLICE before GRID (v0.44..v0.63: BOUNCE/FLEX, 17, after them when listed)
    # v0.640: the FX machine (21, silent, its own trigs and p-locks) after the Monomachine's; v0.645 (owner):
    # after Swarmer instead, a section of its own before Machinedrum's
    from dnfw.mfx.fxmachine import FX_TYPE
    from dnfw.va import machines as FM
    assert types == [0, 2, 1, 3, FX_TYPE, 5, *MM.TYPES, *([18] if FM.LISTED else []), 8, 9, 10, 11, 13, 12, 4]
    n = 4 * len(types)
    assert at(main, CF.LIST_ALLOC, 4) == bytes.fromhex("4878") + n.to_bytes(2, "big")   # v0.19: 14 longs
    assert at(main, CF.LIST_CAP, 4) == bytes.fromhex("41e8") + n.to_bytes(2, "big")


def test_rows_5_to_12_of_the_name_table(applied):
    main = applied.payloads[3]
    table = long_at(main, 0x400DC344)
    # v0.26: 6, 7 (and 14..) the Monomachine's machines (RESONATOR's and CZ's until v0.25)
    # v0.634: PERC is MACHINEDRUM (owner)
    assert CF.MACHINE_NAMES[5] == ("Machinedrum", "MD") and CF.MACHINE_NAMES[13] == ("Slice", "SLC")
    assert CF.MACHINE_NAMES[6] == ("SID 6581", "SID") and 7 not in CF.MACHINE_NAMES   # ep/va: only SID kept
    for row in CF.NEW_TYPES:
        # v0.635: FLEX's type 17 is no machine: its row is ONESHOT's, the same two strings
        lo, sh = (n.encode() + b"\0" for n in CF.MACHINE_NAMES[CF.ROW_OF[row]])
        long_ptr, short_ptr = _clong(table + 12 * row), _clong(table + 12 * row + 4)
        assert _chunked(long_ptr, len(lo)) == lo and _chunked(short_ptr, len(sh)) == sh
    assert _clong(table + 12 * 17) == _clong(table + 12 * 8) and _clong(table + 12 * 17 + 4) == _clong(table + 12 * 8 + 4)
    assert 17 not in CF.MACHINE_NAMES
    for bound in (0x400DC332, 0x400DC358, 0x400DC37E):
        assert at(main, bound, 2) == bytes([0x72, CF.TYPES_LAST])    # rows to TYPES_LAST (v0.19: 13)


def test_attribute_rows_5_to_12_are_wavetones(applied, stock):
    main = applied.payloads[3]
    rows = long_at(main, 0x400DC168)
    assert _chunked(rows, 20) == at(stock, CF.ATTR_STOCK_VA, 20)
    for row in CF.NEW_TYPES:
        assert _chunked(rows + 4 * row, 4) == at(stock, CF.ATTR_STOCK_VA + 4, 4)
    assert at(main, 0x400DC19C, 2) == bytes([0x74, CF.TYPES_LAST])   # v0.19: to 13 (v0.26: TYPES_LAST)


def test_the_stored_sound_load_keeps_types_5_to_12(applied):
    assert at(applied.payloads[3], CF.LOAD_BOUND, 2) == bytes([0x74, CF.TYPES_LAST + 2])   # v0.19: 13 SLICE kept


def test_the_group_function_gives_the_sample_machines_their_own_section(applied):
    # run the group function on every type: synths 1, MIDI 2, 5 to 7 3, the sample machines 8 to 12 4 (v0.13),
    # else 0; v0.645: 0x40059274 jumps to group_fn in the machines chunk, and FX (21) is a section of its own (5)
    main = applied.payloads[3]
    fn = waverider.SPEC["layout"]["group_fn"]
    assert at(main, CF.GROUP_FN, len(CF.GROUP_STOCK)) == (bytes.fromhex("4ef9") + struct.pack(">I", fn)
                                                          + bytes(len(CF.GROUP_STOCK) - 6))
    chunk = waverider.SPEC["machines_chunk"]
    code = bytes.fromhex(chunk["code"])[fn - chunk["load"]:]
    got = {t: _run_group(code, t) for t in (-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 13, 14, 16, 20, 21, 22, 100)}
    assert got == {-1: 0, 0: 1, 1: 1, 2: 1, 3: 1, 4: 2, 5: 3, 6: 3, 7: 3, 8: 4, 9: 4, 12: 4,
                   13: 4, 14: 4, 16: 3, 20: 3, 21: 5, 22: 3, 100: 3}   # v0.19: 13 SLICE; v0.26: 14.. ours (3); ep/stretch: 14 TSTRETCH (4)


def test_the_machine_list_puts_fx_between_swarmer_and_machinedrum():
    # v0.645 (owner: "Swarmer -> spacer -> FX -> spacer -> Machinedrum -> SID, then continue with the existing
    # order"): MACHINE SEL inserts its divider wherever the group changes, so FX's own group between Swarmer's (1)
    # and Machinedrum's (3) makes both spacers
    lst = CF.LIST_NEW
    i = lst.index(21)
    assert lst[i - 1] == 3 and lst[i + 1] == 5 and lst[i + 2] == 6
    assert lst[:4] == (0, 2, 1, 3) and lst[-1] == 4 and lst.count(21) == 1


def _run_group(code: bytes, t: int) -> int:
    """A reading of the group function's own bytes, instruction by instruction -- the
    handful of opcodes it is made of, and nothing else (anything else fails)."""
    d0, d1, pc = 0, 0, 0
    n = z = c = False
    while True:
        op = struct.unpack_from(">H", code, pc)[0]
        if op == 0x222F:                                  # move.l %sp@(d16),%d1
            d1 = t & 0xFFFFFFFF
            n, z = t < 0, t == 0
            pc += 4
        elif op & 0xFF00 == 0x7000:                       # moveq #k,%d0: N, Z set; C cleared
            d0 = op & 0xFF
            n, z, c = bool(d0 & 0x80), d0 == 0, False
            pc += 2
        elif op == 0x4A81:                                # tst.l %d1: N, Z set; C cleared
            n, z, c = bool(d1 & 0x80000000), d1 == 0, False
            pc += 2
        elif op & 0xF1FF == 0x5181:                       # subq.l #k,%d1
            k = (op >> 9) & 7 or 8
            c, d1 = d1 < k, (d1 - k) & 0xFFFFFFFF
            z = d1 == 0
            pc += 2
        elif op == 0x0C81:                                # cmpi.l #imm,%d1 (v0.645): N, Z, C as d1 - imm
            imm = struct.unpack_from(">I", code, pc + 2)[0]
            r = (d1 - imm) & 0xFFFFFFFF
            n, z, c = bool(r & 0x80000000), r == 0, d1 < imm
            pc += 6
        elif op == 0x4E75:                                # rts
            return d0 & 0xFF
        elif op >> 8 in (0x6D, 0x67, 0x65, 0x63):        # blt, beq, bcs, bls (.s)
            take = {0x6D: n, 0x67: z, 0x65: c, 0x63: c or z}[op >> 8]
            disp = (op & 0xFF) - 256 if op & 0x80 else op & 0xFF
            pc += 2 + (disp if take else 0)
        else:
            raise AssertionError(f"unexpected opcode {op:04x} at +{pc}")


def test_machine_sel_asks_for_the_real_type(applied, stock):
    # MACHINE SEL marks and places its cursor on 0x4003134e(model, track), which ends in
    # a tail jump to getMachineType(track). That jump must reach raw_track (the real type),
    # not the canonicalising getMachineType: otherwise YES on WAVERIDER marks WAVETONE.
    main = applied.payloads[3]
    raw = waverider.SPEC["layout"]["raw_track"]
    assert at(stock, CF.MODEL_TRACK_TYPE_JMP, 6) == bytes.fromhex("4ef94004b7f2")
    assert at(main, CF.MODEL_TRACK_TYPE_JMP, 6) == bytes.fromhex("4ef9") + struct.pack(">I", raw)
    for site in (0x4005A5C6, 0x4005A632, 0x4005A9C8, 0x4005B6C2):     # MACHINE SEL's callers
        assert at(main, site, 6) == bytes.fromhex("4eb94003134e")
    # ... and raw_track is still the stock getMachineType's body, reading sound+0xDE
    assert _chunked(raw, 4) == bytes.fromhex("2f0a246f")


def test_every_edit_replaces_stock_bytes(stock):
    for e in waverider.SPEC["edits"]:
        assert at(stock, e["va"], len(e["stock"]) // 2).hex() == e["stock"], e["what"]
    for g in waverider.SPEC["guards"]:
        assert at(stock, g["va"], len(g["bytes"]) // 2).hex() == g["bytes"], g["what"]


def test_nothing_is_written_outside_its_extents(applied, stock, dn2_111):
    main = applied.payloads[3]
    spans = [(e.start, e.end) for e in waverider.extents(dn2_111) if e.section == 3]
    for i in range(len(stock)):
        if stock[i] != main[i]:
            assert any(s <= i < t for s, t in spans), f"{BASE + i:#010x} is outside every extent"


def test_the_machines_chunk_fits_between_pings_and_the_runtime():
    c = waverider.SPEC["machines_chunk"]
    assert c["load"] == CF.MCHUNK and c["load"] + len(bytes.fromhex(c["code"])) <= CF.MCHUNK_END


def test_refuses_an_image_already_modified(dn2_111):
    main = bytearray(dn2_111.container.find(3).unpack())
    main[CF.LOAD_BOUND - BASE + 1] = 9
    with pytest.raises(ModError):
        waverider._main_os(bytes(main))


def test_extents_do_not_overlap_each_other(dn2_111):
    found = waverider.extents(dn2_111)
    for i, a in enumerate(found):
        for b in found[i + 1:]:
            assert not a.overlaps(b), (a, b)
    assert check_compatible([("waverider", found)]) == []


def test_the_json_reproduces_the_compose(stock):
    from dnfw.patch.assemble import assemble, available
    from dnfw.waverider import cpage
    if not (available() and cpage.available()):
        pytest.skip("no m68k assembler or GCC")
    built = CF.compose(stock, assemble, cpage.compile_page)
    content = bytearray(stock)
    for e in waverider.SPEC["edits"]:
        new = bytes.fromhex(e["new"])
        content[e["va"] - BASE:e["va"] - BASE + len(new)] = new
    assert bytes(content) == built["content"]


def _edit(va):
    return next(e for e in waverider.SPEC["edits"] if e["va"] == va)


def test_the_setter_hook_writes_where_stock_wrote():
    # v0.15: the parameter setter's write goes through smp_quant_hook, which must end in
    # stock's own store (move.w %d3,0x14(%a0,%d2.l*2): 31 83 2a 14) and return; a store
    # at a different displacement would write the wrong slot of every sound edited
    e = _edit(CF.QUANT_SITE)
    assert bytes.fromhex(e["stock"]) == CF.QUANT_STOCK
    new = bytes.fromhex(e["new"])
    assert new[:2] == bytes.fromhex("4eb9")
    code = _chunked(struct.unpack(">I", new[2:6])[0], 64)
    tail = code.index(bytes.fromhex("2040" "31832a14"))          # movea.l %d0,%a0 ; the store
    assert code[tail + 6:tail + 8] == bytes.fromhex("4e75")


def test_the_key_handler_slot_points_into_the_renderer_and_stock_is_kept():
    e = _edit(CF.KEY_SLOT)
    assert struct.unpack(">I", bytes.fromhex(e["stock"]))[0] == CF.KEY_STOCK
    target = struct.unpack(">I", bytes.fromhex(e["new"]))[0]
    code = _chunked(target, 256)
    assert struct.pack(">I", CF.KEY_STOCK) in code          # smp_key calls stock's handler


def test_the_recorder_screen_hooks_replace_exactly_the_stock_calls():
    # v0.22: the UI loop's queue receive and screen draw become jsr's into the renderer
    # chunk (which call stock's own: 0x40001928, 0x4011d32a); FUNC + VOICE's branch of the
    # key handler becomes jsr rec_combo + bra to the handler's common exit
    c = waverider.SPEC["c_chunk"]
    lo, hi = c["load"], c["load"] + len(bytes.fromhex(c["code"]))
    for site, stock_bytes, called in ((CF.UI_POP_SITE, CF.UI_POP_STOCK, 0x40001928),
                                      (CF.SCREEN_SITE, CF.SCREEN_STOCK, 0x4011D32A)):
        e = _edit(site)
        assert bytes.fromhex(e["stock"]) == stock_bytes
        new = bytes.fromhex(e["new"])
        assert new[:2] == bytes.fromhex("4eb9") and len(new) == 6
        target = struct.unpack(">I", new[2:])[0]
        assert lo <= target < hi
        assert struct.pack(">I", called) in _chunked(target, 128)
    e = _edit(CF.REC_COMBO_SITE)
    assert bytes.fromhex(e["stock"]) == CF.REC_COMBO_STOCK
    new = bytes.fromhex(e["new"])
    assert len(new) == len(CF.REC_COMBO_STOCK) and new[:2] == bytes.fromhex("4eb9") and new[6:8] == bytes.fromhex("6000")
    assert lo <= struct.unpack(">I", new[2:6])[0] < hi
    assert CF.REC_COMBO_SITE + 8 + struct.unpack(">h", new[8:10])[0] == CF.REC_COMBO_EXIT


def test_the_lfo_list_asks_wr_lfo_mask_which_asks_stock():
    e = _edit(CF.LFO_MASK_LEA + 2)
    assert struct.unpack(">I", bytes.fromhex(e["stock"]))[0] == CF.LFO_MASK_STOCK
    target = struct.unpack(">I", bytes.fromhex(e["new"]))[0]
    assert struct.pack(">I", CF.LFO_MASK_STOCK) in _chunked(target, 128)


def test_trk_clear_reads_the_real_machine():
    # v0.22: TRK + CLEAR's getMachineType call is one of the identity sites
    assert any(va == 0x40071EB6 for va, _op, _w in CF.IDENTITY_SITES)


def test_v023_keyboard_notes_ask_slc_keynotes_which_asks_stock():
    # the KeyboardView's call for a trig key's notes goes to slc_keynotes (slice.c), which
    # gives slice k's note on a SLICE track and otherwise calls stock's 0x40034460
    c = waverider.SPEC["c_chunk"]
    lo, hi = c["load"], c["load"] + len(bytes.fromhex(c["code"]))
    e = _edit(CF.KEYNOTES_SITE)
    assert bytes.fromhex(e["stock"]) == CF.KEYNOTES_STOCK
    new = bytes.fromhex(e["new"])
    assert new[:2] == bytes.fromhex("4eb9") and len(new) == 6
    target = struct.unpack(">I", new[2:])[0]
    assert lo <= target < hi
    assert struct.pack(">I", 0x40034460) in _chunked(target, 256)


def test_v039_the_startup_animation_chunk_is_his_frames():
    """dnfw.bootanim: the ANIZ chunk decodes (as the stamp walks it) to the animation's frames bit
    for bit, and it is small (the 2 MiB USB limit). v0.39..v0.633: s!Rwa²'s 38 frames (his own 44
    PBM frames, 37..43 one picture kept once), the table mapping the 175 intro frames onto them in
    order, the last held, at the owner's timing (160 ms, then 80 ms each). v0.635: the owner's
    Elektron logo, 60 frames at 30 fps, looping: intro frame f shows frame f mod 60, no label"""
    import json
    from dnfw import bootanim as A
    c = A.chunk()
    ims = A.images()
    assert A.decode(c) == ims
    t = A.table()
    assert len(t) == A.INTRO_FRAMES
    doc = json.loads(A.SOURCE.read_text())
    if A.ANIMATION == "elektron":
        assert len(ims) == 60 == doc["frames"] and doc["fps"] == 30 and doc["loop"] and A.looping()
        assert list(t) == [f % 60 for f in range(A.INTRO_FRAMES)] and not A.LABEL
        assert A.shown() == ims
        assert len(c) < 20000
        return
    assert len(ims) == 38
    assert A.DURATIONS_MS == (160,) + (80,) * 36 + (560,) and sum(A.DURATIONS_MS) == 3600
    assert list(t) == sorted(t) and set(t) == set(range(38)) and t[-1] == 37
    assert len(c) < 8192
    assert doc["by"] == "s!Rwa²" and doc["frames"] == 38


def test_v037_the_build_hooks_the_intro_once_with_the_stamp():
    """the waverider mod's MAIN OS: the intro routine's first 8 bytes jump to the boot-screen
    stamp; the stamp's CODE chunk and the ANIZ chunk are in the platform area"""
    import struct
    from dnfw.mods import bootscreen as B, waverider as W
    if not W.START_ANIMATION:       # v0.634: left out (owner); the build carries no intro hook
        assert not hasattr(W, "_boot") and not [e for e in W.extents() if "intro hook" in e.what]
        return                       # (not a skip: the gate counts skips)
    from dnfw import bootanim as A
    spec, aniz = W._boot()
    assert spec is B.LEDS_SPEC and aniz.startswith(struct.pack(">I", len(A.images())))
    # v0.635: the stamp with the [TRIG] keys' lights; the boot-screen mod's own is the same but for them
    assert "leds" in spec and "leds" not in B.SPEC and spec["load"] == B.SPEC["load"]
    assert spec["aniz_chunk"] == "ANIZ"
    ext = [e for e in W.extents() if "intro hook" in e.what]
    assert len(ext) == 1 and ext[0].length == 8


def test_v039_the_mod_version_comes_from_VERSION_and_fails_when_bad(tmp_path, monkeypatch):
    """dnfw.modversion: VERSION (one line, DIGITS.DIGITS) read at compose time; a missing or
    malformed file stops the build; the C renderer gets it as MOD_VERSION"""
    import pytest
    from dnfw import modversion as M
    v = M.mod_version()
    assert v == (M.FILE.read_text().strip()) and M.c_define() == f'#define MOD_VERSION "{v}"\n'
    f = tmp_path / "VERSION"
    f.write_text("0.648-t12\n")
    monkeypatch.setattr(M, "FILE", f)
    assert M.mod_version() == "0.648-t12"
    from dnfw import bootanim
    assert bootanim.label_pixels() == bootanim.label_pixels("MOD 0.648-T12")
    for bad in ("", "v0.39", "0.39 beta", "0.39\n\n", "1", "0.648-t", "0.648-t1-t2"):
        f.write_text(bad)
        with pytest.raises(M.VersionError):
            M.mod_version()
    monkeypatch.setattr(M, "FILE", tmp_path / "missing")
    with pytest.raises(M.VersionError):
        M.mod_version()


def test_v039_the_version_label_is_ours_over_his_last_frame_only():
    """dnfw.bootanim: the label (MOD x.y, the 3 x 5 font) bottom right with a 1-pixel margin,
    clear of his last frame's drawing; ANZL holds only its pixels; what the panel shows is his
    frames, the last with the label ORed over it, and ANIZ (his frames) is unchanged by it"""
    import struct
    from dnfw import bootanim as A
    if not A.LABEL:                  # v0.635: the Elektron logo carries no label (not a skip: the gate counts skips)
        assert A.shown() == A.images()
        return
    lab = A.label_pixels()
    assert A.label_text().startswith("MOD ")
    assert max(x for x, _ in lab) == 126 and max(y for _, y in lab) == 62
    lit = A.frames_pixels()[-1]
    assert not [(x, y) for x, y in lit if x >= min(x for x, _ in lab) - 1 and y >= min(y for _, y in lab) - 1]
    shown, ims = A.shown(), A.images()
    assert shown[:-1] == ims[:-1] and shown[-1] != ims[-1]
    diff = sum(bin(a ^ b).count("1") for a, b in zip(shown[-1], ims[-1]))
    assert diff == len(lab)
    assert A.decode(A.chunk()) == ims
    n = struct.unpack_from(">I", A.label_chunk())[0]
    assert 0 < n <= 256 and len(A.label_chunk()) == 4 + 8 * n


def test_v0632_pings_old_sites_carry_the_effects_and_nothing_else(applied, dn2_111):
    # v0.45 (owner, 2026-11-08) removed PING and left its ColdFire sites stock. v0.632 (owner,
    # 2026-11-19: the Monomachine effects in the FLTR slot) edits the same sites again, from
    # dnfw.mfx.coldfire (its own tests: test_mfx_coldfire.py): every edit on them is that module's,
    # each with its stock bytes, and stock's own six-entry list is left as it is (the FLTR list
    # reads a copy in the effects' chunk)
    from dnfw.mfx import coldfire as MC
    sites = (0x4004DB0C, 0x4004DB2C, 0x4004DB32, 0x4004DB36,      # the FLTR list
             0x400DC3A4, 0x400DC3B6, 0x400DC3CA, 0x400DC3DE,      # the name accessors
             0x400DD2BC,                                          # the LOAD bound
             0x400DC096, 0x400C24B0, 0x4006ECA0)                  # slot_to_id, descriptor, curve
    main, _ = platform.split(applied.payloads[3])
    stock = dn2_111.container.find(3).unpack()
    on = [e for e in waverider.SPEC["edits"]
          if any(e["va"] <= va < e["va"] + len(e["new"]) // 2 for va in sites)]
    assert sorted(e["va"] for e in on) == sorted(sites)
    for e in on:
        assert at(stock, e["va"], len(e["stock"]) // 2) == bytes.fromhex(e["stock"]), hex(e["va"])
        assert at(main, e["va"], len(e["new"]) // 2) == bytes.fromhex(e["new"]), hex(e["va"])
    assert MC.LOAD <= long_at(main, 0x4004DB2E) < MC.END and MC.LOAD <= long_at(main, 0x4004DB38) < MC.END
    assert at(main, 0x401DDD40, 24) == struct.pack(">6I", 0, 1, 4, 3, 5, 2)   # stock's six filters
    assert "ping_chunk" not in waverider.SPEC and not any(k.startswith("ping_") for k in waverider.SPEC["layout"])


def test_v0635_the_lights_stamp_is_the_generators_and_the_boot_screen_mods_is_unchanged():
    """v0.635: the waverider mod's boot stamp (bootscreen_leds_code.json) is
    scripts/gen_bootscreen_code.py's generate(leds=True), byte for byte; the boot-screen mod's
    (bootscreen_code.json, and the site's copy) its generate(), without the lights. The two differ
    only by the lights' call at aniz_drawn and their code after it (the decoder's state, zst, after
    them): the same load address, stamp entry, aniz_show and aniz_drawn; the lights' constants
    stock's (docs/leds.md)"""
    import importlib.util
    import json
    import pathlib
    from dnfw.mods import bootscreen as B
    root = pathlib.Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("gen_bootscreen_code", root / "scripts/gen_bootscreen_code.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    assert gen.generate() == B.SPEC
    assert gen.generate(leds=True) == B.LEDS_SPEC
    site = (root / "site/js/mods/bootscreen-code.js").read_text()
    assert json.loads(site[site.index("{"):site.rindex("}") + 1]) == B.SPEC
    L = B.LEDS_SPEC["leds"]
    assert (L["driver"], L["palette_set"], L["first_id"], L["white0"]) == (0x40132148, 0x4013201C, 26, 98)
    assert L["whites"] == [2, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 63]
    for k in ("load", "stamp", "aniz_show", "aniz_drawn", "intro_va", "source_data_ptr"):
        assert B.LEDS_SPEC[k] == B.SPEC[k], k
    a, b = bytes.fromhex(B.SPEC["code"]), bytes.fromhex(B.LEDS_SPEC["code"])
    grew = B.LEDS_SPEC["zst"] - B.SPEC["zst"]
    # v0.636 (every key's light pulses with the logo, at the trigs' mean level): 268 bytes, the
    # lights' loop over the other keys' ids; the gate's aniz step checks every frame on the panel
    assert 0 < grew < 384 and len(b) - len(a) == grew

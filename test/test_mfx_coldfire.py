"""The Monomachine effects' ColdFire half, as recorded in waverider_code.json (dnfw.mfx.coldfire,
dnfw.mfx.pages): the FLTR list keeps stock's six filters as they are and gains the effects after
them, with their names; LOAD keeps them; everywhere else they read as Multi-Mode."""

import json
import pathlib
import struct

from dnfw.mfx import coldfire as C
from dnfw.mfx import pages as PG
from dnfw.mfx import program as X
from dnfw.waverider import pages as WP

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())
LAY = SPEC["layout"]
CHUNK = SPEC["mfx_chunk"]
CODE = bytes.fromhex(CHUNK["code"])
STOCK = ROOT.parent / "sec111/section_3_MAIN_OS.bin"


def _at(va: int, n: int) -> bytes:
    off = va - CHUNK["load"]
    assert 0 <= off and off + n <= len(CODE)
    return CODE[off:off + n]


def _edit(va: int) -> dict:
    hits = [e for e in SPEC["edits"] if e["va"] == va]
    assert len(hits) == 1, f"{va:#x}: {len(hits)} edits"
    return hits[0]


def _cstr(va: int) -> str:
    off = va - CHUNK["load"]
    return CODE[off:CODE.index(b"\0", off)].decode()


def test_the_effects_are_five_types_after_stocks_six():
    assert C.NEW_FILTERS == (6, 7, 8, 9, 10, 11, 12, 13, 14, 15) == tuple(range(X.FIRST, X.LAST + 1))   # v0.637: + MNM FILT, MNM DLY; v0.638: MNM F+D; 0.648-t16: DYNAMIX
    assert C.LIST_NEW[:6] == C.LIST_STOCK == (0, 1, 4, 3, 5, 2)      # nothing of stock's moved or removed
    # v0.645 (owner: a spacer between Equalizer and Chorus; MnM Filter and MnM Delay no longer offered, MnM Flt+Dly
    # is both): the divider row, then the effects but those two, which stay types (loaded, played, named)
    assert C.LIST_NEW[6] == C.SPACER == -1
    # 0.648-t18 (owner, 2026-12-11, option 2: MnM Delay back in the FX list, with EQF, EQG and SRR): MNM DLY offered
    # again, in its type's place
    assert C.LIST_NEW[7:] == C.LISTED == (6, 7, 8, 9, 10, 12, 14, 15)            # 0.648-t16: MnM Dynamix last
    assert X.MFILT not in C.LIST_NEW and X.MDLY in C.LIST_NEW and X.MCHN not in C.LIST_NEW and X.MCHN2 in C.LIST_NEW
    assert X.DYNAMIX == 15 and X.DYNAMIX in C.LIST_NEW


def test_chunk_place():
    assert CHUNK["load"] == C.LOAD == LAY["mfx_slot"]
    assert C.LOAD + len(CODE) <= C.END
    pages = SPEC["chunk"]                                # the pages' chunk ends before this one begins,
    assert pages["load"] + len(bytes.fromhex(pages["code"])) <= C.LOAD
    assert C.END <= SPEC["machines_chunk"]["load"]       # and the machines' begins after it
    assert LAY["mfx_code_end"] <= LAY["mfx_list"] < LAY["mfx_names"] < LAY["mfx_end"]


def test_the_list():
    n = len(C.LIST_NEW)
    got = struct.unpack(f">{n}i", _at(LAY["mfx_list"], 4 * n))
    assert got == (0, 1, 4, 3, 5, 2, -1, 6, 7, 8, 9, 10, 12, 14, 15)  # v0.645: the spacer; no MNM FILT; 0.648-t16: DYNAMIX; 0.648-t18: MNM DLY
    assert LAY["mfx_list_end"] == LAY["mfx_list"] + 4 * n
    assert _edit(C.LIST_ALLOC)["new"] == "4878" + f"{4 * n:04x}" and _edit(C.LIST_ALLOC)["stock"] == "48780018"
    assert _edit(C.LIST_CAP)["new"] == "41e8" + f"{4 * n:04x}" and _edit(C.LIST_CAP)["stock"] == "41e80018"
    assert _edit(C.LIST_BEGIN)["new"] == "4879" + f"{LAY['mfx_list']:08x}"
    assert _edit(C.LIST_END)["new"] == "4879" + f"{LAY['mfx_list_end']:08x}"


def test_the_names():
    want = {6: ("MnM Chorus", "CHOR"), 7: ("MnM Flanger", "FLNG"), 8: ("MnM Phaser", "PHAS"),        # v0.645: MnM
            9: ("MnM Ring Mod", "RING"), 10: ("MnM Reverb", "REVB"), 11: ("MnM Filter", "MFLT"),
            12: ("MnM Delay", "MDLY"), 13: ("MnM Flt+Dly v1", "MF+D"), 14: ("MnM Flt+Dly", "MF+D"),
            15: ("MnM Dynamix", "DYNX")}                                                          # 0.648-t16
    for t, names in want.items():
        lo, sh, third = struct.unpack(">III", _at(LAY["mfx_names"] + 12 * t, 12))
        assert (_cstr(lo), _cstr(sh), third) == (*names, 0)
    if STOCK.exists():                                   # rows 0..5 are stock's own, copied
        d = STOCK.read_bytes()
        at = C.NAMES_STOCK_VA - C.BASE
        assert _at(LAY["mfx_names"], 72) == d[at:at + 72]
    for bound, base, _op, col in C.NAME_SITES:
        assert _edit(bound)["stock"] == "7205" and _edit(bound)["new"] == "720f"
        assert _edit(base + 2)["new"] == f"{LAY['mfx_names'] + col:08x}"


def test_load_keeps_them_and_the_hooks():
    e = _edit(C.LOAD_BOUND)
    assert (e["stock"], e["new"]) == ("143c0007", "143c0011")          # 0.648-t16: -1..15: type + 1 < 17
    assert _edit(C.SLOT_SITE)["new"] == "4ef9" + f"{LAY['mfx_slot']:08x}"
    assert _edit(C.SLOT_SITE)["stock"] == C.SLOT_STOCK.hex()
    assert _edit(C.OVER_SITE)["new"] == "4eb9" + f"{LAY['mfx_over']:08x}"
    assert _edit(C.OVER_SITE)["stock"] == C.OVER_STOCK.hex()
    assert _edit(C.GRAPH_SITE)["new"] == "4ef9" + f"{LAY['mfx_graph']:08x}" + "4e71"
    assert _edit(C.GRAPH_SITE)["stock"] == C.GRAPH_STOCK.hex()


def test_guards_recorded():
    have = {(g["va"], g["bytes"]) for g in SPEC["guards"]}
    for va, want, _ in C.GUARDS:
        assert (va, want) in have


def test_every_effect_names_every_cell_it_uses_and_nothing_else_renames_them():
    assert sorted(PG.SETS) == list(C.NEW_FILTERS)
    for t, names in PG.SETS.items():
        assert set(names) <= set(PG.ids()), X.NAMES[t]
        for rid, (long_, short) in names.items():
            assert 1 <= len(short) <= 5 and len(long_) <= 15, (t, rid)
        if t == X.MCHN2:
            assert names[PG.RSET][1] == "DRES" and names[PG.BWRT][1] == "DCUT"
            assert {i: n for i, n in names.items() if i not in (PG.RSET, PG.BWRT)} == {
                i: n for i, n in PG.SETS[X.MCHN].items() if i not in (PG.RSET, PG.BWRT)}
            continue
        if t == X.DYNAMIX:
            # 0.648-t16: the Monomachine's DYNAMIX page in its order (dnfw.mfx2.dynamix P0..P7); page 2 all unused
            shown = [names[r][1] for r in (PG.ATK, PG.DEC, PG.SUS, PG.REL, PG.FREQ, PG.RESO, PG.TYPE, PG.DEPTH)]
            assert tuple(shown) == ("ATK", "REL", "THRS", "MIX", "RAT", "GAIN", "RMS", "INP"), shown
            assert all(names[r][1] == "-" for r in (PG.EDEL, PG.KEYT, PG.BWRT, PG.RSET, PG.BASE_ID, PG.WDTH_ID))
            continue
        if t in (X.MFILT, X.MDLY, X.MCHN):
            # v0.637: the Monomachine's FILTER and DELAY pages, as the MnM names them; the rest hidden;
            # v0.638: MNM F+D, FILT's page, then its delay's DTIM DFB PING on page 2
            want = {X.MFILT: ("BASE", "WDTH", "HPQ", "LPQ", "ATK", "DEC", "BOFS", "WOFS"),
                    X.MDLY: ("DTIM", "DSND", "DFB", "DBAS", "DWID", "EQF", "EQG", "INP",   # v0.644: INP on H
                             "SRR"),                         # 0.648-t18: EQF on F, EQG on G, SRR on page 2's A
                    X.MCHN: ("BASE", "WDTH", "HPQ", "LPQ", "ATK", "DEC", "BOFS", "WOFS", "DTIM", "DFB", "PING",
                             "INP", "DSND")}[t]                      # v0.645: page 2's E and F, INP and DSND
            shown = [names[r][1] for r in PG.PAGE_IDS if r in names and names[r][1] != "-"] \
                if hasattr(PG, "PAGE_IDS") else [s for _, s in names.values() if s != "-"]
            assert tuple(shown) == want, (t, shown)
            continue
        assert names[PG.REL][1] == "MIX" and names[PG.RSET][1] == "TRIG"
        # v0.637: no effect shows TYPE (the owner); E..G are the Monomachine's FB WID LP (HP LP on
        # REVERB); RING MOD (v0.632's, not ported) keeps stock's FREQ RESO for its wet filter
        assert names[PG.TYPE][1] in ("-", "LP")
        if t == X.RINGMOD:
            assert not {PG.FREQ, PG.RESO} & set(names)
        else:
            assert {PG.FREQ, PG.RESO} <= set(names)
    # our machines' names (wr_names) are on other records: the two never fight over a pointer
    ours = set(WP.LABELS) if hasattr(WP, "LABELS") else set()
    header = WP.c_header()
    import re
    m = re.search(r"wr_named_ids\[WR_NAMED\] = \{([^}]*)\}", header)
    assert m, "wr_named_ids not found in the pages' header"
    named = {int(x) for x in m.group(1).split(",")}
    assert not named & set(PG.ids()), named & set(PG.ids())
    assert ours is not None


def test_renamed_records_are_filter_records():
    # Multi-Mode's (page 5) or the filter envelope's (page 13), never a machine's
    if not STOCK.exists():
        return
    d = STOCK.read_bytes()
    for rid in PG.ids():
        page = struct.unpack(">i", d[0x401F7F94 - 0x40000400 + 60 * rid:][:4])[0]
        assert page in (5, 13), (rid, page)

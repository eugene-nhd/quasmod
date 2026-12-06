"""Captured global fixtures reject zero, stale, partial and tampered evidence."""
import importlib.util
from pathlib import Path
import struct

import pytest

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("fx_frame", root / "scripts/emu_t8_fx_frame.py")
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)


def example():
    frame = bytearray(F.FRAME_BYTES)
    for n, offset in enumerate(F.OFFSETS):
        struct.pack_into(">H", frame, offset, (n+1)*256)
    main = bytes(range(256)) * ((F.COPY_END-F.MAIN_BASE)//256+1)
    report = F.capture_report(bytes(frame), bytes(frame), main, main,
                              stock_sha256="1"*64, snapshot_sha256="2"*64,
                              blocks=12, faults=[], halt=None)
    return frame, main, report


def test_valid_fixture_binds_all_globals_and_inputs():
    frame, main, report = example()
    assert F.validate_report(report, main_sha256=F.sha(main), stock_sha256="1"*64,
                             snapshot_sha256="2"*64) == frame
    assert len(report["globals"]) == 48


@pytest.mark.parametrize("change", [
    lambda r: r.update(ok=False),
    lambda r: r.update(blocks=11),
    lambda r: r.update(faults=["unexpected CPU fault"]),
    lambda r: r.update(halt="ISR stopped"),
    lambda r: r.update(frame_sha256="0"*64),
    lambda r: r["globals"].pop(),
    lambda r: r["globals"].__setitem__(1, r["globals"][0]),
    lambda r: r["globals"][0].__setitem__(1, 65536),
    lambda r: r["first_globals"][0].__setitem__(1, 1),
    lambda r: r["checks"].pop("native_copy_unchanged"),
    lambda r: r["native_copy"].update(main_sha256="0"*64),
])
def test_incomplete_or_tampered_reports_are_rejected(change):
    _, _, report = example()
    change(report)
    with pytest.raises(ValueError):
        F.validate_report(report)


@pytest.mark.parametrize("field", ["main_sha256", "stock_sha256", "snapshot_sha256"])
def test_wrong_input_identity_is_rejected(field):
    _, _, report = example()
    with pytest.raises(ValueError, match="mismatched"):
        F.validate_report(report, **{field: "f"*64})


def test_zero_unstable_and_modified_native_copy_cannot_pass():
    frame, main, _ = example()
    altered = bytearray(main)
    altered[F.COPY_START-F.MAIN_BASE] ^= 1
    for first, last, candidate in ((bytes(F.FRAME_BYTES), bytes(F.FRAME_BYTES), main),
                                  (bytes(frame), bytes(F.FRAME_BYTES), main),
                                  (bytes(frame), bytes(frame), bytes(altered))):
        report = F.capture_report(first, last, candidate, main, stock_sha256="1"*64,
                                  snapshot_sha256="2"*64, blocks=12, faults=[], halt=None)
        assert report["ok"] is False
        with pytest.raises(ValueError):
            F.validate_report(report)


def test_config_flags_alone_do_not_make_a_valid_fx_frame():
    _, main, _ = example()
    frame = bytearray(F.FRAME_BYTES)
    for offset in (2644, 2646, 0xa7a):
        struct.pack_into(">H", frame, offset, 1)
    report = F.capture_report(bytes(frame), bytes(frame), main, main,
                              stock_sha256="1"*64, snapshot_sha256="2"*64,
                              blocks=12, faults=[], halt=None)
    assert report["ok"] is False
    # Even spoofing the summary cannot bypass the independent value check.
    report["ok"] = True
    report["checks"]["globals_nonzero"] = True
    with pytest.raises(ValueError, match="zero FX parameter"):
        F.validate_report(report)

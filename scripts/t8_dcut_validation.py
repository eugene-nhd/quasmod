"""Fail closed on the native DCUT extension reports consumed by ship_gate."""

def validate_native_reports(report, *, stock_main_sha256):
    mod = report.get("modulation", {})
    required = {"ok": True, "cases": 18243, "stock_register_parity": 15203,
                "legacy_lp_cases": 1376, "high_half_cases": 1216, "faults": 0}
    if any(mod.get(key) != value for key, value in required.items()) or mod.get("ok") is not True:
        raise ValueError("incomplete compiled DCUT modulation/parity matrix")
    locks = report.get("lock_eligibility", {})
    expected_locks = {"ok": True, "cases": 9600, "stock_register_parity": 9360,
                      "high_half_cases": 240, "recount_cases": 8, "copy_loop_cases": 30, "faults": 0}
    if locks.get("ok") is not True or any(locks.get(k) != v for k, v in expected_locks.items()):
        raise ValueError("incomplete native lock eligibility/copy matrix")
    smooth = report.get("smoothing", {})
    if (smooth.get("ok") is not True or smooth.get("native_entry") != 0x400db12a
            or smooth.get("arithmetic_mode") != "ColdFire MACSR=0x20"
            or smooth.get("stock_main_sha256") != stock_main_sha256
            or smooth.get("random_full_state_cases") != 1024 or smooth.get("stock_scope_cases") != 6
            or smooth.get("dcut_other_cells_stock_exact") is not True):
        raise ValueError("incomplete or mismatched native smoother matrix")
    sequence = [0x7f00, 0x8000, 0xc800, 0x1800, 0xfe00, 0]
    expected = {"crossings": sequence + list(reversed(sequence)),
                "old_lp": [0, 0x1800, 0x4000, 0x7f00, 0x4000, 0x1800, 0]}
    trajectories = smooth.get("trajectories", {})
    if set(trajectories) != set(expected):
        raise ValueError("missing smoother trajectory")
    for name, targets in expected.items():
        rows = trajectories[name]
        if not isinstance(rows, list) or [row.get("target") for row in rows] != targets:
            raise ValueError("wrong smoother target sequence")
        for row in rows:
            steps = row.get("steps", [])
            if (not isinstance(steps, list) or len(steps) != 32
                    or any(not isinstance(step, list) or len(step) != 2
                           or type(step[0]) is not int or not 0 <= step[0] <= 65535
                           or type(step[1]) is not int or not 0 <= step[1] <= 0xffffffff
                           for step in steps)):
                raise ValueError("missing complete smoother output/state trajectory")
    return True


def validate_recordings(recordings, *, main_sha256):
    """Require actual LP and HP panel recordings to apply on playback."""
    if set(recordings) != {"LP", "HP"}:
        raise ValueError("missing low/high live-record control")
    for name, report in recordings.items():
        if (report.get("passed") is not True or report.get("range") != name
                or report.get("main_sha256") != main_sha256
                or report.get("faults") != [] or report.get("halt") is not None):
            raise ValueError("failed or mismatched native live-record evidence")
        recorded, outbound = report.get("recorded", {}), report.get("outbound", {})
        if set(recorded) != {"0", "1"} or set(outbound) != set(recorded):
            raise ValueError("missing recorded/replayed steps")
        if len(set(recorded.values())) != 2:
            raise ValueError("recorded targets did not change")
        low, high = (0, 0x7f00) if name == "LP" else (0x8000, 0xfe00)
        counts = report.get("step_lock_counts", [])
        if len(counts) != 128 or any(type(counts[i]) is not int or counts[i] < 1 for i in (0, 1)):
            raise ValueError("recorded lock eligibility missing")
        for step, raw in recorded.items():
            if type(raw) is not int or not low <= raw <= high or outbound[step].get("target") != raw:
                raise ValueError("wrong recorded/replayed target")
            if not any(row.get("step") == int(step) and [78, raw] in row.get("entries", [])
                       for row in report.get("native_apply", [])):
                raise ValueError("recorded target never reached native lock applier")
        oracle = report.get("frame_oracle", {})
        rows = oracle.get("rows", [])
        if (oracle.get("ok") is not True or oracle.get("faults") != {}
                or type(oracle.get("frames")) is not int or oracle["frames"] < 64
                or len(rows) != oracle["frames"]
                or any(not isinstance(r, list) or len(r) != 3 or
                       any(type(v) is not int for v in r) or
                       not 0 <= r[0] <= 0xfe00 or not 0 <= r[1] <= 65535 or
                       not 0 <= r[2] <= 0xffffffff for r in rows)
                or not set(recorded.values()) <= {r[0] for r in rows}):
            raise ValueError("missing actual smoother/wire playback oracle")
        context = report.get("automatic_voice_context", [])
        if not context or any(row.get("machine") != 21 or row.get("filter") != 14
                              or type(row.get("sound")) is not int or row["sound"] <= 0
                              or type(row.get("voice")) is not int or not 0 <= row["voice"] < 16
                              for row in context):
            raise ValueError("missing untriggered routed FX sound context")
    return True

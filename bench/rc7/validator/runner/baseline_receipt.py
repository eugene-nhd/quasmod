"""Check the complete RC7 ship_gate receipt for the hash-pinned candidate."""
import hashlib


# Derived from ship_gate.EMU's 64 display names, the six executed ranges in this
# candidate's section 3 and the eleven remaining receipt entries (including
# the joint SHARC result). Per-part SHARC receipts are checked independently.
RC7_GATE_NAMES_SHA256 = "8537027a2514ed6c0f53d8981964ecb849933e187b7d6a7ec2eda5fdc609497d"
TABLES = "ColdFire: chunk 0x47000000"
TABLES_RESULT = "n/a: the DSP's tables, sent at power-on by the sample link (data, never called)"


def verify(receipt: dict) -> None:
    gates = receipt.get("gates") if isinstance(receipt, dict) else None
    if not isinstance(gates, dict) or not all(isinstance(key, str) for key in gates):
        raise ValueError("Missing or invalid full-gate receipt entries")
    names_digest = hashlib.sha256("\n".join(sorted(gates)).encode("utf-8")).hexdigest()
    if len(gates) != 81 or names_digest != RC7_GATE_NAMES_SHA256:
        raise ValueError(f"Full-gate receipt names differ from the 81 required for RC7 (received {len(gates)})")
    if gates[TABLES] != TABLES_RESULT:
        raise ValueError(f"Invalid full-gate result for {TABLES}")
    for name, status in gates.items():
        if name == TABLES:
            continue
        if not isinstance(status, str) or not status.startswith("PASS: ") or not status[6:].strip():
            raise ValueError(f"Missing full-gate pass for {name}")

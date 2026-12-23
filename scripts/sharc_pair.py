"""sharc_pair.py: pairs a compute with the memory access next to it in generated SHARC+ assembly (ep/stretch,
TSTRETCH's hand-written parts: kf_run.s, kf_grow_hi.s, tk_fast.s). One instruction does both (Types 3a / 4a:
a compute and DM(Ia,Mb) or DM(k,Ia), k -32..31), so the pair costs one cycle, not two.

Only where the merged instruction does exactly what the two did one after the other. The SHARC reads every operand
of a parallel instruction before writing any result, so:
- compute then load: merged unless both write the same register;
- load then compute: merged unless the compute reads or writes the loaded register;
- compute then store: merged unless the compute writes the stored register (the store would take the old value);
- store then compute: always.
Never across a label, a conditional or branch, or the two delay slots after a delayed (DB) branch, and never a
compute that is not a single plain one (immediate loads and shifts, ureg moves, conditions are not computes here).

    pair(lines) -> (lines, merged)"""
import re

REG = re.compile(r"\b[RF](\d{1,2})\b")
LOAD_IM = re.compile(r"^([RF]\d{1,2}) ?= ?DM \((I[0-7]),(M[0-7])\)$")
LOAD_K = re.compile(r"^([RF]\d{1,2}) ?= ?DM \((-?(?:0x)?[0-9A-Fa-f]+),(I[0-7])\)$")
STORE_IM = re.compile(r"^DM \((I[0-7]),(M[0-7])\) ?= ?([RF]\d{1,2})$")
STORE_K = re.compile(r"^DM \((-?(?:0x)?[0-9A-Fa-f]+),(I[0-7])\) ?= ?([RF]\d{1,2})$")
COMPUTE = re.compile(r"^([RF]\d{1,2}) = (.+)$")
COMP = re.compile(r"^COMPU? \(([RF]\d{1,2}),([RF]\d{1,2})\)$")
OPS = ("+", "-", "*", "PASS", "ABS", "FLOAT", "FIX", "MAX", "MIN", "AND", "OR", "XOR", "NOT", "LSHIFT", "ASHIFT")


def _num(r: str) -> int:
    return int(r[1:])


def _mem(s: str):
    """(kind, register, ok) for a plain DM load or store, else None"""
    for rx, kind, ri in ((LOAD_IM, "load", 1), (STORE_IM, "store", 3)):
        m = rx.match(s)
        if m:
            return kind, _num(m.group(ri))
    for rx, kind, ri, ki in ((LOAD_K, "load", 1, 2), (STORE_K, "store", 3, 1)):
        m = rx.match(s)
        if m:
            k = int(m.group(ki), 0)
            if -32 <= k <= 31:
                return kind, _num(m.group(ri))
    return None


def _compute(s: str):
    """(writes, reads) of a single plain compute, else None"""
    m = COMP.match(s)
    if m:
        return set(), {_num(m.group(1)), _num(m.group(2))}
    m = COMPUTE.match(s)
    if not m:
        return None
    rhs = m.group(2)
    if "DM" in rhs or "PM" in rhs or re.search(r"\bI\d|\bM\d|\bL\d|\bB\d", rhs):
        return None
    if re.search(r"BY -?(0x)?\d", rhs):                 # an immediate shift: Type 6, not a compute field
        return None
    if not any(op in rhs for op in OPS):              # an immediate load ("R0 = 0x3") or a move
        return None
    if re.fullmatch(r"-?(0x)?[0-9A-Fa-f]+", rhs.strip()):
        return None
    return {_num(m.group(1))}, {int(r) for r in REG.findall(rhs)}


def _can(a: str, b: str) -> str | None:
    """the merged text of A then B, or None"""
    ca, cb = _compute(a), _compute(b)
    ma, mb = _mem(a), _mem(b)
    if ca and mb:
        (w, _r), (kind, reg) = ca, mb
        if kind == "load" and reg in w:
            return None
        if kind == "store" and reg in w:
            return None
        return f"{a}, {b}"
    if ma and cb:
        (kind, reg), (w, r) = ma, cb
        if kind == "load" and (reg in r or reg in w):
            return None
        return f"{b}, {a}"
    return None


def pair(lines: list[str]) -> tuple[list[str], int]:
    out, i, n, slots = [], 0, 0, 0
    while i < len(lines):
        ln = lines[i]
        body = ln.strip()
        is_insn = ln.startswith("    ") and body.endswith(";") and not body.startswith("//")
        if is_insn and "(DB)" in body:
            out.append(ln)
            slots = 2
            i += 1
            continue
        if is_insn and slots:
            slots -= 1
            out.append(ln)
            i += 1
            continue
        if is_insn and i + 1 < len(lines):
            nxt = lines[i + 1]
            nb = nxt.strip()
            if nxt.startswith("    ") and nb.endswith(";") and "(DB)" not in nb and not nb.startswith("//"):
                a, b = body[:-1].strip(), nb[:-1].strip()
                if not a.startswith("IF") and not b.startswith("IF"):
                    m = _can(a, b)
                    if m:
                        out.append(f"    {m};")
                        n += 1
                        i += 2
                        continue
        out.append(ln)
        i += 1
    return out, n

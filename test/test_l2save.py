"""L2 (drive lane): the save over the second link agrees with itself across the two chips."""
import re
from pathlib import Path

from dnfw.sampler import l1probe as L
from dnfw.sampler import machines as SM
from dnfw.waverider import dsp

ROOT = Path(__file__).resolve().parent.parent
C = (ROOT / "csrc/sampler/l2save.c").read_text()


def define(name):
    return int(re.search(rf"#define {name} +(0x[0-9A-Fa-f]+|\d+)u", C)[1], 0)


def test_the_coldfire_and_the_sound_chip_agree():
    assert define("PEEK_ARM") == L.PEEKS[1] == L.WORDS["ERROR"] and L.WORDS["HANDLE"] == L.PEEKS[1] + 4
    assert define("CMD_L1") == L.CMD_L1 == SM.CMD_L1 and SM.CMD_VERIFY == 7
    assert define("OP_ARM") == L.ARM
    assert (define("ANSWER"), define("REQ_SAVE")) == (L.ANSWER, L.REQ_SAVE) and L.ANSWER // 2 == L.FRAMES_MAX
    link = (ROOT / "csrc/sampler/link.c").read_text()
    assert define("WINMAX") == int(re.search(r"#define CHUNK (0x[0-9a-f]+)u", link)[1], 16) // 4
    assert define("WINMAX") * 4 % L.ANSWER == 0                    # a window is whole pieces


def test_l2s_ram_is_its_own():
    """the task's RAM and the DMA buffers (mirror + 0x480000 .. + 0x4A0000) are named by no other file"""
    ours = range(0x480000, 0x4A0000)
    for f in sorted((ROOT / "csrc").rglob("*.c")):
        if f.name == "l2save.c":
            continue
        for m in re.finditer(r"SMP_MIRROR \+ (0x[0-9A-Fa-f]+)u?", f.read_text()):
            assert int(m[1], 16) not in ours, f"{f.name} uses mirror + {m[1]}"
    offs = [int(m, 16) for m in re.findall(r"SMP_MIRROR \+ (?:UNCACHED \+ )?(0x[0-9A-Fa-f]+)u", C)]
    assert offs and all(o in ours for o in offs)
    assert define("UNCACHED") == 0x08000000 and SM.MIRROR + SM.MIRROR_BYTES <= 0x48000000


def test_the_command_number_is_its_own():
    numbers = [v for k, v in vars(SM).items() if k.startswith("CMD_") and isinstance(v, int) and k not in
               ("CMD_OFFSET", "CMD_WORDS")]
    assert numbers.count(SM.CMD_L1) == 1


def test_memory():
    assert (L.CODE_LOAD, L.SPAN) == (dsp.L1_L2_LOAD, dsp.L1_L2_SPAN)
    assert dsp.LP0_L2_LOAD + dsp.LP0_L2_SPAN <= L.CODE_LOAD and L.CODE_LOAD + L.SPAN <= 0x200EA000
    assert max(L.WORDS.values()) + 9 * 4 <= L.CODE_LOAD + L.SPAN
    # each buffer holds an answer and its sum: the send buffer's sum after its 2 KB, the receive buffer the 1,026
    # filler frames that come in while an answer goes out
    assert (L.ANSWER, L.ANSWER_IN, L.SUM_AT) == (4 * L.MAXWORDS, 4 * L.MAXWORDS + 4, L.TXBUF + 4 * L.MAXWORDS)
    assert 0x200FB280 <= L.TXBUF and L.RXBUF >= L.TXBUF + L.ANSWER_IN and L.DTX >= L.RXBUF + L.ANSWER_IN
    assert L.DRX >= L.DTX + 0x38 and L.BLOCK >= L.DRX + 0x38 and L.BLOCK + 0x10 <= 0x200FE000


def test_the_page_reads_the_counts():
    import json
    import shutil
    import subprocess

    import pytest
    if not shutil.which("node"):
        pytest.skip("no node")
    html = (ROOT / "tools/web/l2save.html").read_text()
    core = re.search(r'<script id="core">(.*?)</script>', html, re.S)[1]
    be = lambda *w: [b for v in w for b in v.to_bytes(4, "big")]  # noqa: E731
    times = (96_000, 57_600, 1_286_400, 38_400, 499_200, 60, 90, 1100, 120, 300)
    cases = [be(1, 1, 60, 0, 0, 0, 1920, 2_000_000, 1200, 1, *times), be(1, 0xFFFFFFFF, 0, 3, 3, 6, 0, 0, 0, 0, *[0] * 10),
             [0, 1]]
    js = core + f"console.log(JSON.stringify({json.dumps(cases)}.map(L2.report)));"
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60, check=True).stdout.splitlines()
    got = json.loads(out[0])
    assert "pieces of 64 KB over the second link: 60" in got[0] and "1.88 MB/s" in got[0] and "the slowest 1.20 ms" in got[0]
    assert "each 2 KB piece's sum checked" in got[0] and "requests answered: 1920" in got[0]
    assert "given up until power-off" in got[1] and "a 2 KB piece's sum was wrong" in got[1] and "wrong sums: 3" in got[1]
    assert ("request out 0.050 ms (0.06), sound chip's turn 0.030 ms (0.09), answer in 0.670 ms (1.10), "
            "noticed 0.020 ms (0.12), copy and sum 0.260 ms (0.30)") in got[0] and "time a piece" not in got[1]
    assert "short answer" in got[2]

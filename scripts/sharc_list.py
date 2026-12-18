"""Text listing of a stretch of a SHARC section-7 image (selmap), with sw addresses.
    python scripts/sharc_list.py SECTION7.bin START END   (sw, hex)"""
import sys, subprocess
sys.path.insert(0, "/work/kittito/stereo/src"); sys.path.insert(0, "/work/kittito/stereo/scripts")
from dnfw.image import bootstream
import sharc_decode as sd
img, s, e = sys.argv[1], int(sys.argv[2], 16), int(sys.argv[3], 16)
data = open(img, "rb").read()
la, le = sd.exec_to_load(s), sd.exec_to_load(e)
code = bootstream.read_span(data, la, le - la)
from sharc_disasm import disassemble
out = subprocess.run(["/work/tools/sel/selmap"], input=code, capture_output=True).stdout.decode()
text = {}
for line in out.splitlines():
    p = line.split("\t", 2)
    if len(p) == 3:
        text[int(p[0])] = p[2]
for ins in disassemble(code):          # instruction boundaries (VISA: 16/32/48-bit)
    if ins.kind == "unknown":
        print(f"{s + ins.offset // 2:#08x}  ??? (walk lost)"); break
    print(f"{s + ins.offset // 2:#08x}  {text.get(ins.offset, '?')}")

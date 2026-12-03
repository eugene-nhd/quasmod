"""Exercise new-library and negative-control guest instructions against NXP Rev. 5."""
from fractions import Fraction
from pathlib import Path
import json,os,random,sys
from unicorn import Uc,UC_ARCH_M68K,UC_MODE_BIG_ENDIAN
from unicorn import m68k_const as K
body=bytes.fromhex('a903a102a2000800a180') # move d3,macsr; move d2,acc0; mac.l d0,d1,acc0; move acc0,d0
rng=random.Random(5475)
rows=[]
pairs=[(0x40000000,0x40000000),(0xc0000000,0x40000000),(0xc0000000,0xc0000000),(0x80000000,0x80000000),(0,0x80000000),(1,0x40000000),(3,0x40000000),(0xfffffff9,0x40000000)]
for coef in (0x7c290000,0x03d70000):
    for val in (0x037f0000,0x03800000,0x047f0000):pairs.append((coef,val))
pairs += [(rng.randrange(2**32),rng.randrange(2**32)) for _ in range(64)]
def signed(n):return n-(1<<32) if n&(1<<31) else n
for mode in (0x20,0x30):
    m=Uc(UC_ARCH_M68K,UC_MODE_BIG_ENDIAN)
    m.ctl_set_cpu_model(K.UC_CPU_M68K_CFV4E)
    m.mem_map(0x1000,0x1000);m.mem_write(0x1000,body)
    for a,b in pairs:
        for i,n in enumerate((a,b,0,mode)):m.reg_write(K.UC_M68K_REG_D0+i,n)
        m.emu_start(0x1000,0x1000+len(body),count=10)
        got=m.reg_read(K.UC_M68K_REG_D0)&0xffffffff
        product=Fraction(signed(a)*signed(b),2**23)
        keep=round(product) if mode&0x10 else int(product//1)
        result=round(Fraction(keep,256)) if mode&0x10 else keep//256
        rows.append(dict(a=a,b=b,mode=mode,expected=result&0xffffffff,actual=got))
failed=[r for r in rows if r['actual']!=r['expected']]
print(json.dumps(dict(reference='NXP MCF547x reference manual Rev. 5 section 4.3.1, 4-14/4-15',program=body.hex(),count=len(rows),fail_count=len(failed),first=rows[:5],first_failure=failed[:1]),indent=2))
if '--negative' in sys.argv:
    sys.exit(0 if len(failed) == 152 else 1)
sys.exit(0 if not failed else 1)

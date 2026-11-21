import sys, os, subprocess, numpy as np
sys.path.insert(0,'/home/claude/work/mnmre/model'); import harness
import chorus_ref
p=[64,64,64,127,0,0,127,64]; blocks=300
x=np.zeros((blocks*16,2))
dump=",".join(f"x:{hex(a)},y:{hex(a)}" for a in (0x20,0x21,0x50))+",y:0x50a,x:0x50a,y:0x50b,x:0x50b"
os.environ['MNM_DUMP']=dump
inp=x.reshape(blocks,32)
P=[0]*24
lines=[f"case c 15 {blocks}", "ev 0 1 %d "%((60<<11)//12)+" ".join(map(str,p+P))]
for b in range(blocks): lines.append(f"in {b} "+" ".join("000000" for _ in range(32)))
lines.append("end")
env=dict(os.environ, MNM_RENDER_ONLY="1", MNM_FXIN="1")
r=subprocess.run([harness.H, f"{harness.W}/mnm-a.rec", f"{harness.W}/mnm-ext.rec", f"{harness.W}/digibank.bin"],input="\n".join(lines)+"\n",capture_output=True,text=True,env=env)
d=[ln for ln in r.stderr.splitlines() if ln.startswith('x:')]
def val(ln,key):
    for t in ln.split():
        if t.startswith(key+'='): return int(t.split('=')[1],16)
emu=[ (harness.s24(val(l,'x:0x20')) + val(l,'y:0x20')/2**24) for l in d]
# model taps
C=chorus_ref.Chorus(); mt=[]
orig=C.block
import types
for b in range(blocks):
    # replicate tap computation by instrumenting: rerun the block and capture taps via a hook
    pass
print(emu[:5], emu[100:105], emu[-5:])
for b in range(blocks):
    C.block(x[b*16:b*16+16], p); mt.append(C.taps[0,0])
mt=np.array(mt); emu=np.array(emu)
for b in (0,1,2,3,10,50,100,200,299): print(b, emu[b], mt[b], emu[b]-mt[b])

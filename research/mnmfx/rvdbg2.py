import sys, os, subprocess, numpy as np
sys.path.insert(0,'/home/claude/work/mnmre/model'); import harness, cmp_fx, reverb_ref
p=[0,0,0,127,0,127,0,64]; blocks=400
x=cmp_fx.sig(blocks)
lines=[f"case c 13 {blocks}", "ev 0 1 %d "%((60<<11)//12)+" ".join(map(str,p+[0]*24))]
inp=x.reshape(blocks,32)
for b in range(blocks): lines.append(f"in {b} "+" ".join(f"{harness.to24(v):06x}" for v in inp[b]))
lines.append("end")
env=dict(os.environ, MNM_RENDER_ONLY="1", MNM_FXIN="1", MNM_DUMP="y:0x546,y:0x547,y:0x548,y:0x549,y:0x54d,"+",".join(f"y:{hex(i)}" for i in range(16)))
r=subprocess.run([harness.H, f"{harness.W}/mnm-a.rec", f"{harness.W}/mnm-ext.rec", f"{harness.W}/digibank.bin"],input="\n".join(lines)+"\n",capture_output=True,text=True,env=env)
d=[ln for ln in r.stderr.splitlines() if ln.startswith('y:')]
R=reverb_ref.Reverb()
for b in range(blocks):
    R.block(x[b*16:b*16+16],p)
    if b==38:
        print('emu y', d[b].split()[5:21])
        print('model env path: y not stored')
    m=f"y:0x546={R.env&0xffffff:06x} y:0x547={R.peak&0xffffff:06x} y:0x548={R.cnt&0xffffff:06x} y:0x549={R.gain&0xffffff:06x} y:0x54d={R.gate_t:06x}"
    if ' '.join(d[b].split()[:5])!=m.strip():
        print(b,'emu  ',d[b]); print(b,'model',m); break

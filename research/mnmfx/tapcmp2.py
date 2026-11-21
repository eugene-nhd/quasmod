import sys, os, subprocess, numpy as np
sys.path.insert(0,'/home/claude/work/mnmre/model'); import harness
import flanger_ref
p=[64,64,64,127,64,0,0,64]; blocks=200
dump="x:0x20,y:0x20,x:0x30,y:0x30,x:0x539,x:0x53a"
lines=[f"case c 19 {blocks}", "ev 0 1 %d "%((60<<11)//12)+" ".join(map(str,p+[0]*24))]
for b in range(blocks): lines.append(f"in {b} "+" ".join("000000" for _ in range(32)))
lines.append("end")
env=dict(os.environ, MNM_RENDER_ONLY="1", MNM_FXIN="1", MNM_DUMP=dump)
r=subprocess.run([harness.H, f"{harness.W}/mnm-a.rec", f"{harness.W}/mnm-ext.rec", f"{harness.W}/digibank.bin"],input="\n".join(lines)+"\n",capture_output=True,text=True,env=env)
d=[ln for ln in r.stderr.splitlines() if ln.startswith('x:')]
def val(ln,key):
    for t in ln.split():
        if t.startswith(key+'='): return int(t.split('=')[1],16)
C=flanger_ref.Flanger()
# instrument: capture taps
orig=C.block
for b in range(blocks):
    C.block(np.zeros((16,2)), p)
    if b in (0,1,2,5,20,60,150,199):
        e_int=harness.s24(val(d[b],'x:0x20')); e_fr=val(d[b],'y:0x20')
        print(b, 'emu', e_int, hex(e_fr), 'model', C.taps[0][0]>>24, hex((C.taps[0][0]&0xffffff)>>1), 'lfo c,s', hex(val(d[b],'x:0x539')), hex(val(d[b],'x:0x53a')), '| model c,s', hex(C.c & 0xffffff), hex(C.s & 0xffffff))
C=flanger_ref.Flanger()
for b in range(blocks):
    pc,ps=C.c,C.s
    C.block(np.zeros((16,2)), p)
    ec=val(d[b],'x:0x539'); es=val(d[b],'x:0x53a')
    if ec!=(C.c&0xffffff) or es!=(C.s&0xffffff):
        print('first diff block',b,'prev',hex(pc&0xffffff),hex(ps&0xffffff),'emu',hex(ec),hex(es),'model',hex(C.c&0xffffff),hex(C.s&0xffffff)); break

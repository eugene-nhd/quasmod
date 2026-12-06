"""Process-local corrections for the pinned T8 stock SHARC fixture.

No firmware bytes or dependency files are changed. Bare MODIFY uses byte
units (ADI SHARC+ PRM rev1.5, 6-10,14-48,14-50). Each native site is pinned
by its exact opcode; explicit NW/SW and circular addressing are excluded.
"""
from __future__ import annotations
import sys
import sharc_waverider_m5 as R
fx,m2=R.fx,R.m2
RAW_OPCODES = {
0x1c90a2:0x43f003f,0x1c63a7:0x43f61001cc0,0x1c63dc:0x43f61082cc2,
0x1c1b63:0x43ea23f,0x1c1b71:0x43e923f,0x1c1b74:0x43e9a130d1f,0x1c1b78:0x43e8a130b0f,
0xb849fe:0x43e230811c1,0xb84a16:0x43e24130201,0xb83f47:0x43ee3000000,
0xb83402:0x43f65081101,0xb83416:0x43f653f,0xb83434:0x43f65081110,0xb83449:0x43f65000000,
0xb80cc5:0x43f1f000000,0xb80cd4:0x43ee7000000,0xb8529c:0x43e99000000,0xb852b4:0x43ee1000000,
0xb85332:0x43e543f,0xb85339:0x43e103f,0xb849e7:0x43f2002a840,0xb83f1e:0x43f203f,
0xb82af0:0x43f70000000,0xb83241:0x43e742882f0,0x1c8ca6:0x43e603f,0x1c8cb8:0x43e901703f3,
0x1c8dc5:0x43f583f,0xb83cf9:0x43f20000000,0xb83c9c:0x43f613f,0xb83ca2:0x43f613f,
0xb83ca8:0x43f613f,0xb83cae:0x43f613f,
}
CLEAR_PCS = tuple(range(0x1c1f4e,0x1c1f78,2))+tuple(range(0x1c1f78,0x1c1f99,3))
CLEAR_BEGIN,CLEAR_END=0x258f68,0x259f68

def raw_modify_post(fixups, runner, instruction):
    """Return the missing byte-address post-step, or None for excluded forms."""
    t,f=instruction.type_name,instruction.fields
    if t not in ('7a','7b') or not getattr(runner.state,'assume_nw32',False):return None
    if fx.F(f,'cond')!=31 or (t=='7a' and (fx.F(f,'w') or fx.F(f,'l'))):return None
    bank=8 if fx.F(f,'g') else 0
    ss=fx.F(f,'is[2:2]')*4+fx.F(f,'is[1:0]')
    src,dst,md=ss+bank,(ss^fx.F(f,'idis'))+bank,fx.F(f,'m')+bank
    values=[runner.state.uregs.get(k) for k in (16+src,32+md,48+src)]
    if not all(isinstance(v,fx.Const) for v in values):return None
    base,delta,length=[v.value for v in values]
    if length!=0:return None
    entry_pc=runner.state.pc_sw
    want,scaled=(base+delta)&0xffffffff,(base+4*delta)&0xffffffff
    def post(r):
        actual=r.state.uregs.get(16+dst)
        if isinstance(actual,fx.Const) and actual.value==scaled and actual.value!=want:
            r.state.uregs[16+dst]=fx.Const(want)
            if hasattr(fixups,'note'):fixups.note('T8 bare MODIFY byte units',entry_pc)
            return True
        return False
    return post

# Native SIMD byte gate propagation; ADI PRM rev1.5 printed7-5 states
# PEy's implicit byte address is PEx's explicit address +1 byte.
GATE_OPCODES={0x1c9abd:0x413e96b00000,0x1c9ac3:0x48be96b00000,
              0x1c9ac6:0x487e96b00000,0x1c9ac9:0x417e01300000,
              0x1c9acc:0x60be81300000,0x1c9acf:0x50fe96b00000}
GATE_ARRAYS=(0x254b94,0x254ba4,0x254bb4,0x254bd4,0x254be4)

def gate_byte_post(runner,instruction):
    pc=runner.state.pc_sw
    if pc not in GATE_OPCODES:return None
    if instruction.raw!=GATE_OPCODES[pc]:raise ValueError('native SIMD byte opcode changed')
    if not fx.simd(runner.state):return None
    f=instruction.fields;F=fx.F
    if not(instruction.type_name in ('3d','4d') and F(f,'cond')==31 and F(f,'g')==0
           and (F(f,'l'),F(f,'x'),F(f,'w'))==(0,0,0) and f.get('ex',0)==0):
        raise ValueError('native SIMD byte transfer form changed')
    idx=F(f,'i');iv=runner.state.uregs.get(16+idx);length=runner.state.uregs.get(48+idx)
    if not(isinstance(iv,fx.Const) and isinstance(length,fx.Const) and length.value==0):return None
    code=F(f,'ureg') if instruction.type_name=='3d' else F(f,'dreg')
    if instruction.type_name=='3d':
        modifier=runner.state.uregs.get(32+F(f,'m'))
        if not isinstance(modifier,fx.Const):return None
        offset=modifier.value
    else:
        offset=(F(f,'data[5:5]')<<5)|F(f,'data[4:0]');offset=offset-64 if offset&32 else offset
    address=(iv.value+(0 if F(f,'u') else offset))&0xffffffff
    if not any(base<=address<base+16 and (address-base)%2==0 for base in GATE_ARRAYS):
        raise ValueError('native SIMD byte gate address changed')
    store=F(f,'d')
    if store:
        value=runner.state.uregs.get(80+code if code<16 else code)
        if not isinstance(value,fx.Const):return None
        if code!=2 and not(code==45 and value.value==0):return None
    elif code!=2:raise ValueError('native SIMD byte gate destination changed')
    def post(r):
        if store:fx._dm_write(r.state,address+1,1,value)
        else:
            loaded=fx._dm_read(r.state,address+1,1)
            if not isinstance(loaded,fx.Const):raise ValueError('native SIMD byte input is unknown')
            r.state.uregs[80+code]=loaded
    return post

def extend_fixture(BaseFixture):
    class NativeFixture(BaseFixture):
        native_modify_fixture=True
        def __enter__(self):
            super().__enter__()
            self.raw_previous=fx.Fixups.raw_modify
            def raw(obj,r,ins):
                previous=self.raw_previous(obj,r,ins);pc=r.state.pc_sw
                if pc not in RAW_OPCODES:return previous
                if ins.raw!=RAW_OPCODES[pc]:raise ValueError('native MODIFY opcode changed at %#x'%pc)
                post=raw_modify_post(obj,r,ins)
                if post is None:return previous
                def after(rr):
                    if previous:previous(rr)
                    applied=post(rr)
                    self.counts['raw_visits_'+hex(pc)]+=1
                    if applied:self.counts['raw_corrections_'+hex(pc)]+=1
                return after
            fx.Fixups.raw_modify=raw
            self.clear_original=fx._dm_write;self.clear_modules=[];self.companion=False;self.clear_meta={};self.clear_current=None
            self.pre_previous=fx.Fixups.pre
            def pre(obj,r,ins):
                v=r.state.uregs.get(44)
                self.clear_current=(r.state.pc_sw,fx.simd(r.state),isinstance(v,fx.Const) and v.value==0)
                self.clear_state=r.state
                previous=self.pre_previous(obj,r,ins)
                byte_post=gate_byte_post(r,ins)
                if byte_post is None:return previous
                pc=r.state.pc_sw
                def after(rr):
                    byte_post(rr);self.counts['gate_byte_'+hex(pc)]+=1
                if previous is None:return after
                if callable(previous):return lambda rr:(previous(rr),after(rr))
                kind,fn=previous
                return kind,lambda rr:(fn(rr),after(rr))
            fx.Fixups.pre=pre
            def write(st,address,width,value):
                av=address.value if hasattr(address,'value') else address;pc=st.pc_sw
                # G1 temporarily runs each PE in SISD. Remember the actual
                # instruction-entry mode instead of its internal projection.
                if self.companion or pc not in CLEAR_PCS or self.clear_current!=(pc,True,True) or st is not self.clear_state:
                    return self.clear_original(st,address,width,value)
                if pc not in self.clear_meta:
                    ins=fx.st.decode_at(st.concrete,None,pc);f=ins.fields
                    if not(ins.type_name in ('3a','3b','15a','15b') and fx.F(f,'d')==1 and fx.F(f,'ureg')==44 and not f.get('l',0) and (ins.type_name!='3b' or (fx.F(f,'w')==1 and fx.F(f,'x')==1))):
                        raise ValueError('native shared-UREG clear form changed at %#x'%pc)
                    self.clear_meta[pc]=(ins.raw,ins.type_name)
                if not(width==4 and hasattr(value,'value') and value.value==0 and isinstance(av,int) and CLEAR_BEGIN<=av<CLEAR_END and (av-CLEAR_BEGIN)%8==0):
                    raise ValueError('native clear address/value changed at %#x'%pc)
                result=self.clear_original(st,address,width,value)
                self.companion=True
                try:
                    # G1 executed Y into a discarded private overlay already.
                    # Merge its effect without counting that transfer twice.
                    if self.clear_meta[pc][1] in ('3a','15b'):
                        self.clear_original(st,av+4,width,value)
                    else:fx._dm_write(st,av+4,width,value)
                finally:self.companion=False
                self.counts['shared_ureg_clear_'+hex(pc)]+=1
                return result
            for mod in list(sys.modules.values()):
                if getattr(mod,'_dm_write',None) is self.clear_original:self.clear_modules.append(mod);mod._dm_write=write
            return self
        def __exit__(self,*a):
            for mod in self.clear_modules:mod._dm_write=self.clear_original
            fx.Fixups.pre=self.pre_previous
            fx.Fixups.raw_modify=self.raw_previous
            return super().__exit__(*a)
    return NativeFixture

INPUT_POINTERS=tuple(0x268538+128*k for k in range(10))

def validate_input_pointers(pointers):
    if tuple(pointers)!=INPUT_POINTERS:
        raise ValueError('native hardware input pointer publication is invalid')
    return INPUT_POINTERS

class NativeInputs:
    """Supply the native caller's ten DMA inputs and restore its stack per block.

    The converter/publication proof separately executes the real stock caller.
    Unconnected hardware supplies zero samples anew every period; native global
    processing still executes, with all actual global parameters preserved.
    """
    def __init__(self):
        self.runs=[]
    def label(self,config,role):
        self.config,self.role=config,role
    def __enter__(self):
        self.old_init,self.old_unpack=R.init_on,R.m4.unpack_call
        def init(*args,**kwargs):
            r=self.old_init(*args,**kwargs)
            value=r.state.uregs.get(23)
            if not isinstance(value,fx.Const) or not value.value:
                raise ValueError('native initial caller stack is not concrete')
            image=args[2] if len(args)>2 else kwargs['image']
            self.current={'config':self.config,'role':self.role,'section7_sha256':image.sha,'i7':value.value,'blocks':0,
                          'input_pointer_checks':0,'input_words_refreshed':0,'fixed_stack':True}
            self.runs.append(self.current)
            return r
        def unpack(state,frame,i7=None):
            stack=self.current['i7']
            if i7 not in (None,stack):raise ValueError('caller changed the fixed native stack')
            r=self.old_unpack(state,frame,i7=stack)
            values=[m2.word(r.state,0x268a40+4*k) for k in range(10)]
            pointers=validate_input_pointers(values)
            for k,pointer in enumerate(pointers):
                m2.poke(r.state,R.m4.UNPACK_LOCAL+4*k,pointer)
                for j in range(32):m2.poke(r.state,pointer+4*j,0)
            if r.state.uregs.get(22)!=fx.Const(stack) or r.state.uregs.get(23)!=fx.Const(stack-16):
                raise ValueError('native unpack caller stack differs from the initial stack')
            self.current['blocks']+=1;self.current['input_pointer_checks']+=1
            self.current['input_words_refreshed']+=320
            return r
        R.init_on,R.m4.unpack_call=init,unpack
        return self
    def __exit__(self,*args):
        R.init_on,R.m4.unpack_call=self.old_init,self.old_unpack
    def report(self):
        return {'input_pointers':list(INPUT_POINTERS),'words_per_block':320,
                'stream':'disconnected zero hardware input','runs':self.runs}

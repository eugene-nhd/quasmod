/* Differential regression for the ColdFire's slice analysis, hosted on the gate CPU. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "slice_scan.h"

struct results {
    signed char lo[8192], hi[8192], pl[126], ph[126], stereo[4][8192], contour[4][96];
    unsigned char peaks[1024];
    unsigned env[16384], count, sum, used;
    int peak;
};
static struct results ref, got;
static unsigned char pcm[1920001*4];
/* Exhaust the DSP's valid positions for many sample lengths in bounded
 * batches. The driver verifier computes an independent 64-bit reference. */
void positions(unsigned *out, unsigned *lengths, unsigned rows) {
    for (unsigned r=0;r<rows;r++)
        for (unsigned i=0;i<65536;i++)
            *out++ = slc_voice_frame(lengths[r], (int)i);
}
unsigned reference(const unsigned *out, const unsigned *lengths, unsigned rows) {
    unsigned bad=0;
    for (unsigned r=0;r<rows;r++) {
        unsigned n=lengths[r];
        for (unsigned i=0;i<65536;i++) {
            unsigned want=((uint64_t)n*i+32767)/65534;
            if(want>=n)want=n-1;
            if(i==65535)want=~0u;
            bad += *out++ != want;
        }
    }
    return bad;
}
static void reset(struct results *r) {
    memset(r,0,sizeof *r);
    memset(r->lo,127,8192);
    memset(r->hi,-128,8192);
    memset(r->pl,127,126);
    memset(r->ph,-128,126);
    for (unsigned k=0;k<4;k++) memset(r->stereo[k],k%2 ? -128:127,8192);
}
static void add(signed char *lo,signed char *hi,unsigned k,int v) {
    int q = slc_pcm_signed(v);
    if (q<lo[k]) lo[k]=q;
    if (q>hi[k]) hi[k]=q;
}
static void scalar(unsigned n,unsigned fb,unsigned hop) {
    for(unsigned i=0;i<n;i++){
        const unsigned char *p=pcm+i*fb;
        int l=(short)(p[0]+256*p[1]), m=l, a=abs(l);
        unsigned s=(uint64_t)i*96/n, j=(uint64_t)i*8192/n, pix=((uint64_t)(i+1)*126-1)/n;
        unsigned col=(i>>6)*1024/((n>>6)+1);
        add(ref.contour[0],ref.contour[1],s,l);
        if(fb==4){
            int r=(short)(p[2]+256*p[3]);
            add(ref.contour[2],ref.contour[3],s,r);
            add(ref.stereo[0],ref.stereo[1],j,l);
            add(ref.stereo[2],ref.stereo[3],j,r);
            m=(l+r)>>1;
            if(abs(r)>a)a=abs(r);
        }
        add(ref.lo,ref.hi,j,m);
        add(ref.pl,ref.ph,pix,m);
        int pk=a==32768?255:a>>7;
        if(pk>ref.peaks[col])ref.peaks[col]=pk;
        if((a>>8)>ref.peak)ref.peak=a>>8;
        ref.sum+=(unsigned)(a>>6)*(a>>6);
        if(++ref.count==hop){
            if(ref.used<16384)ref.env[ref.used++]=ref.sum/hop;
            ref.count=ref.sum=0;
        }
    }
}
static void check(unsigned n,unsigned fb,unsigned chunk) {
    reset(&ref);reset(&got);
    unsigned hop=n/16384+1;
    if(hop<64)hop=64;
    struct slc_peak_cursor f,p,s;
    slc_peak_cursor_reset(&f,n);
    slc_pixel_cursor_reset(&p,n);
    slc_peak_cursor_width(&s,n,96);
    clock_t a=clock();
    scalar(n,fb,hop);
    clock_t b=clock();
    for(unsigned i=0;i<n;i+=chunk) {
        unsigned end=i+chunk>n?n:i+chunk;
        scan_pcm_chunk(pcm+i*fb,i,end,fb,n,&f,&p,&s,got.lo,got.hi,got.pl,got.ph,
             got.stereo,got.contour,got.peaks,&got.peak,got.env,16384,hop,&got.count,&got.sum,&got.used);
    }
    clock_t c=clock();
    if(memcmp(&ref,&got,sizeof ref)) {
        for(size_t k=0;k<sizeof ref;k++)if(((unsigned char*)&ref)[k]!=((unsigned char*)&got)[k]){
            fprintf(stderr,"Mismatch at byte %zu, frames %u, bpf %u, chunk %u\n",k,n,fb,chunk);
            abort();
        }
    }
    if(n==1920000) printf("40s %uch independent scalar %.2f ms, grouped %.2f ms (host only)\n",
                        fb/2,1000.*(b-a)/CLOCKS_PER_SEC,1000.*(c-b)/CLOCKS_PER_SEC);
}
int main(void) {
    unsigned seed=56432;
    for(size_t i=0;i<sizeof pcm;i++) { seed=1664525u*seed+1013904223u;pcm[i]=seed>>24; }
    pcm[0]=0;pcm[1]=128;pcm[2]=255;pcm[3]=127;
    const unsigned sizes[]={1,2,3,7,63,64,65,95,96,97,125,126,127,255,511,512,513,8191,8192,8193,
        10007,16383,16384,16385,65535,65536,65537,239999,240001,480000,480001,1048581,1920000,1920001};
    for(unsigned fb=2;fb<=4;fb+=2) for(unsigned j=0;j<sizeof sizes/sizeof *sizes;j++) {
        unsigned n=sizes[j];
        check(n,fb,j%2?251:16384/fb);
        if(n<200000)check(n,fb,17);
    }
    for(unsigned i=0;i<sizeof pcm;i+=4) {
        pcm[i]=0;pcm[i+1]=128;pcm[i+2]=255;pcm[i+3]=127;
    }
    check(1920001,4,16383);
    const unsigned lengths[]={1,2,126,65533,65534,65535,131068,1920000,67108864,134217728};
    for(unsigned j=0;j<sizeof lengths/sizeof *lengths;j++){
        unsigned n=lengths[j];assert(slc_voice_frame(n,-1)==~0u && slc_voice_frame(n,65535)==~0u);
        for(unsigned pos=0;pos<=65534;pos++){
            unsigned want=((uint64_t)n*pos+32767)/65534;
            assert(slc_voice_frame(n,pos)==(want>=n?n-1:want));
        }
    }
    assert(slc_voice_frame(0,0)==~0u);
    puts("PASS grouped scan, pixels, channels, RMS, and 655350 position conversions");
}

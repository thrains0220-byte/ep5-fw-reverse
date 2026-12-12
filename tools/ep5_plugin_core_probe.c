/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "emu.h"
#define CORE 0x20000000u
#define CORE_BYTES 0x10000u
#define STACK 0x10000000u
#define LUTFILE 0x21000000u
#define MONOFILE 0x21010000u
#define TABLE 0x23000000u
#define FRAME 0x24000000u
#define CONFIG 0x2f000000u
#define RESULT 0x2f000100u
static uint8_t core[CORE_BYTES],stack[65536],lut_file[65536],mono_file[65536];
static uint8_t arenas[0x20000],table[0x35000],frame[32],config[24],result[64];
static uint32_t arena_base;
static unsigned stopped,code_bytes,lut_bytes,mono_bytes,table_bytes;
static unsigned starts,stops;
uint64_t emu_ns;
void soc_tick(uint64_t elapsed){emu_ns+=elapsed;}
uint64_t soc_next_event(void){return emu_ns+1;}
static int within(uint32_t a,uint32_t n,uint32_t b,uint32_t z)
{return a>=b&&(uint64_t)a+n<=(uint64_t)b+z;}
uint8_t *mem_host(uint32_t a,uint32_t n)
{
    if(within(a,n,CORE,CORE_BYTES))return core+a-CORE;
    if(within(a,n,STACK,sizeof stack))return stack+a-STACK;
    if(within(a,n,LUTFILE,lut_bytes))return lut_file+a-LUTFILE;
    if(within(a,n,MONOFILE,mono_bytes))return mono_file+a-MONOFILE;
    if(within(a,n,arena_base,sizeof arenas))return arenas+a-arena_base;
    if(within(a,n,TABLE,table_bytes))return table+a-TABLE;
    if(within(a,n,FRAME,sizeof frame))return frame+a-FRAME;
    if(within(a,n,CONFIG,sizeof config))return config+a-CONFIG;
    if(within(a,n,RESULT,sizeof result))return result+a-RESULT;
    return NULL;
}
uint32_t mem_rd(uint32_t a,int n)
{uint8_t *p=mem_host(a,n);if(!p)emu_abort(PC,"unmapped read %08x",a);uint32_t v=0;for(int i=0;i<n;++i)v|=(uint32_t)p[i]<<(8*i);return v;}
void mem_wr(uint32_t a,uint32_t v,int n)
{
    if(!within(a,n,STACK,sizeof stack)&&!within(a,n,arena_base,sizeof arenas)&&
       !within(a,n,FRAME,sizeof frame)&&!within(a,n,RESULT,sizeof result))emu_abort(PC,"unqualified write %08x",a);
    uint8_t *p=mem_host(a,n);if(!p)emu_abort(PC,"unmapped write %08x",a);
    for(int i=0;i<n;++i)p[i]=(uint8_t)(v>>(8*i));
}
void mem_misaligned(uint32_t a,int n,int w){emu_abort(PC,"misaligned %08x %d %d",a,n,w);}
static uint32_t little(const uint8_t *p)
{return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;}
int hle_is_hook(uint32_t a)
{return a==0x2000fff0u||(lut_bytes>=64&&(a==arena_base+little(lut_file+32)||a==arena_base+little(lut_file+36)))||
    (mono_bytes>=64&&(a==arena_base+0x10000+little(mono_file+32)||a==arena_base+0x10000+little(mono_file+36)));}
int hle_check(cpu_t *cpu)
{
    uint32_t pc=cpu->regs[REG_PC];
    if(pc==0x2000fff0u){stopped=emu_stop=1;return 1;}
    if(pc==arena_base+little(lut_file+32)||pc==arena_base+0x10000+little(mono_file+32))++starts;
    if(pc==arena_base+little(lut_file+36)||pc==arena_base+0x10000+little(mono_file+36))++stops;
    return 0; /* observe, then execute actual plugin instructions */
}
static unsigned read_file(const char *name,uint8_t *out,size_t capacity)
{FILE *f=fopen(name,"rb");if(!f)exit(2);size_t n=fread(out,1,capacity,f);if(fgetc(f)!=EOF||ferror(f)){fclose(f);exit(2);}fclose(f);return n;}
static void put(uint8_t *out,uint32_t value){for(unsigned i=0;i<4;++i)out[i]=value>>(8*i);}
int main(int argc,char **argv)
{
    if(argc!=9)return 2;
    code_bytes=read_file(argv[1],core,sizeof core);lut_bytes=read_file(argv[2],lut_file,sizeof lut_file);
    mono_bytes=read_file(argv[3],mono_file,sizeof mono_file);table_bytes=read_file(argv[4],table,sizeof table);
    if(read_file(argv[5],frame,sizeof frame)!=sizeof frame||!code_bytes||!lut_bytes||!mono_bytes)return 2;
    arena_base=strtoul(argv[6],NULL,0);uint32_t scenario=strtoul(argv[7],NULL,0);
    if(arena_base!=0x22000000u&&arena_base!=0x22400000u)return 2;
    memset(arenas,0xa5,sizeof arenas);
    put(config,lut_bytes);put(config+4,mono_bytes);put(config+8,arena_base);put(config+12,scenario);
    put(config+16,table_bytes/2u);
    cpus[0].running=1;cpus[0].irq_level=7;cpus[0].regs[REG_PC]=CORE;cpus[0].regs[REG_SP]=STACK+0xff00;
    cpu_run(30000000,0);
    if(!stopped){fprintf(stderr,"no completion pc=%08x\n",cpus[0].regs[REG_PC]);return 1;}
    FILE *f=fopen(argv[8],"wb");if(!f||fwrite(frame,1,sizeof frame,f)!=sizeof frame||fclose(f))return 2;
    printf("{\"result\":%u,\"token\":%u,\"next_token\":%u,\"remaining_effects\":%u,"
           "\"claims\":%u,\"submits\":%u,\"discards\":%u,\"busy_stop\":%u,\"photo_result\":%d,"
           "\"modified\":%u,\"rejected_unchanged\":%u,\"drain_guard\":%u,\"reentrant_ready\":%u,"
           "\"submit_stop_busy\":%u,\"begin_guard\":%u,\"end_guard\":%u,"
           "\"plugin_starts\":%u,\"plugin_stops\":%u,\"instructions\":%llu}\n",
           mem_rd(RESULT,4),mem_rd(RESULT+4,4),mem_rd(RESULT+8,4),mem_rd(RESULT+12,4),
           mem_rd(RESULT+16,4),mem_rd(RESULT+20,4),mem_rd(RESULT+24,4),mem_rd(RESULT+28,4),
           (int32_t)mem_rd(RESULT+32,4),mem_rd(RESULT+36,4),mem_rd(RESULT+40,4),mem_rd(RESULT+44,4),
           mem_rd(RESULT+48,4),mem_rd(RESULT+52,4),mem_rd(RESULT+56,4),mem_rd(RESULT+60,4),
           starts,stops,(unsigned long long)cpus[0].icount);
    return mem_rd(RESULT,4)?1:0;
}

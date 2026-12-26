/* SPDX-License-Identifier: GPL-3.0-or-later
 * Execute production Stage1/CORE/plugins at their linked addresses. File
 * storage, ISP, scheduler and codec are explicit models. Original public
 * file wrappers, cache/IRQ routines and REC continuations run on the CPU.
 */
#include "emu.h"
#include "../firmware/film.h"
#define BASE 0x7e101020u
#define FACTOR 0x60523a04u
#define IMAGE_BYTES 15728576u
#define STACK 0x60000000u
#define CONTEXT (STACK+0xe000u+60u) /* REC parent SP+16, ART callee SP+60 */
#define CONTEXT_RAM 0x11000000u
#define SETTINGS (CONTEXT_RAM+0x100u)
#define FRAME 0x12000000u
#define FRAME_BYTES (4608u*3456u*2u)
#define ASSET 0x15000000u
/* W20 sync: the 12-27 CORE asks the platform for its 4096 B boot staging
 * buffer through the same allocator as the plugin asset. Model the two
 * allocations in distinct, non-overlapping regions. */
#define SCRATCH 0x15800000u
#define SCRATCH_BYTES 4096u
#define PACKET 0x605f4510u
#define RECORD 0x605f57ecu
#define STOP 0x6000fff0u
#define NATIVE_SP (STACK+0xe000u)
#define HANDLE 0x16000000u
static uint8_t *image,*pixels,stack[65536],context[0x5000],native[0x3000],asset[220000];
static uint8_t scratch_ram[SCRATCH_BYTES];
static uint8_t mmio[0x1000],cache0[2048],cache1[2048];
/* Stock power-on factor global (0x60523a04): the production boot probe reads it. */
static uint8_t factor_word[8];
/* W19: the language-bank selector/table window (0x602b7730/0x602be06c) and the
 * stock ART record table (0x7edf7908) are mapped zero-filled. That is the
 * "resource loader has not run" state, so the Stage1 bank repoint declines
 * without touching anything; a filled bank needs the camera. Synthetic emulator
 * mappings, not camera RAM proposals. */
static uint8_t stock_bank[0x8000], art_rows[0x1000];
static uint8_t file_curmsg[4];
static uint8_t core_file[22000],lut_file[4096],mono_file[4096],lut_asset[220000],list_file[256];
static uint8_t pollret[8]={0xdf,0xe0,48},selectret[8]={0xdf,0,8},openret[8]={0xdf,0xf0,64};
static uint8_t readret[8]={0xdf,0xf0,20},closeret[8]={0xdf,0xb0,16},tellret[8]={0xdf,0x20,8};
static uint8_t seekret[8]={0xdf,0xe0,16},poolret[8]={0xdf,0xf0,32},freeret[8]={0xdf,0,4};
static uint8_t sendret[8]={0xdf,0xa0,20},routeret[8]={0xdf,0xc0,16},queueret[8]={0xdf,0xf0,32};
static uint8_t setupret[8]={0xdf,0xb0,16},codecret[8]={0xdf,0xf0,16},delayret[8]={0xdf,0,4};
static uint8_t logret[8]={0xdf,0,0},ringret[8]={0xdf,0x80,4};
static uint8_t rec_logret[8]={0xdf,0xa0,12};
static unsigned core_n,lut_n,mono_n,asset_n,list_n,live,position;
static unsigned opens,reads,closes,polls,syncs,dsyncs,allocs,asset_allocated,sends,receives,codecs,frees,yields;
static unsigned reached,pause_send,transport_error,malformed_reply,stale_reply;
static uint32_t wire,first_wire,previous_wire,stop_address=STOP;
static int scenario,debug_trace;
/* W12: the published camera-UI service state word block in the core (.bss). */
static uint32_t ui_addr,published_at_first_core_open,ui_core_open_seen;
static unsigned with_mono,codec_phase;
static uint8_t reference[16];
static const uint8_t colors[16]={76,84,76,255,29,255,29,107,149,43,149,21,255,128,0,128};
static uint64_t total_instructions;
uint64_t emu_ns;
void soc_tick(uint64_t elapsed){emu_ns+=elapsed;}
uint64_t soc_next_event(void){return emu_ns+1;}
static int within(uint32_t a,uint32_t n,uint32_t b,uint32_t size)
{return a>=b&&(uint64_t)a+n<=(uint64_t)b+size;}
uint8_t *mem_host(uint32_t a,uint32_t n)
{
    /* Hot data mappings do not overlap service stubs. Avoid scanning every
     * ROM boundary on every pixel load during a full native frame. */
    if(within(a,n,FRAME,FRAME_BYTES))return pixels+a-FRAME;
    if(within(a,n,ASSET,sizeof asset))return asset+a-ASSET;
    if(within(a,n,SCRATCH,sizeof scratch_ram))return scratch_ram+a-SCRATCH;
    if(within(a,n,STACK,sizeof stack))return stack+a-STACK;
    if(within(a,n,0x7e128010,0x7ff0))return image+a-BASE;
    if(within(a,n,0xbe128010,0x7ff0))return image+a-BASE-0x40000000u;
    static const struct {uint32_t a;uint8_t *p;unsigned n;} stubs[]={
        {0x7e295329,pollret,sizeof pollret},{0x7e2914f1,selectret,sizeof selectret},
        {0x7e2960db,openret,sizeof openret},{0x7e296da5,readret,sizeof readret},
        {0x7e29640e,closeret,sizeof closeret},{0x7e297053,tellret,sizeof tellret},
        {0x7e297076,seekret,sizeof seekret},{0x7e40a3fc,poolret,sizeof poolret},
        {0x7e3fca97,sendret,sizeof sendret},{0x7e132fde,routeret,sizeof routeret},
        {0x7e117c7c,queueret,sizeof queueret},{0x7e40be8c,setupret,sizeof setupret},
        {0x7e3f4884,codecret,sizeof codecret},{0x7e23e0b0,freeret,sizeof freeret},
        {0x7e3f7f93,delayret,sizeof delayret},{0x7e3fd94a,logret,sizeof logret},
        {0x7e3fd922,ringret,sizeof ringret},{0x7e3f0464,rec_logret,sizeof rec_logret}};
    for(unsigned i=0;i<sizeof stubs/sizeof *stubs;++i)
        if(within(a,n,stubs[i].a,stubs[i].n))return stubs[i].p+a-stubs[i].a;
    if(within(a,n,BASE,IMAGE_BYTES))return image+a-BASE;
    if(within(a,n,BASE+0x40000000u,IMAGE_BYTES))return image+a-BASE-0x40000000u;
    if(within(a,n,STACK,sizeof stack))return stack+a-STACK;
    if(within(a,n,CONTEXT_RAM,sizeof context))return context+a-CONTEXT_RAM;
    if(within(a,n,PACKET,sizeof native))return native+a-PACKET;
    if(within(a,n,0x6057a108,sizeof file_curmsg))return file_curmsg+a-0x6057a108;
    if(within(a,n,FRAME,FRAME_BYTES))return pixels+a-FRAME;
    if(within(a,n,ASSET,sizeof asset))return asset+a-ASSET;
    if(within(a,n,0x8000,sizeof mmio))return mmio+a-0x8000;
    if(within(a,n,0x602b7000u,sizeof stock_bank))return stock_bank+a-0x602b7000u;
    if(within(a,n,0x7edf7000u,sizeof art_rows))return art_rows+a-0x7edf7000u;
    if(within(a,n,FACTOR,sizeof factor_word))return factor_word+a-FACTOR;
    if(within(a,n,0x28a00000,sizeof cache0))return cache0+a-0x28a00000;
    if(within(a,n,0x28a80000,sizeof cache1))return cache1+a-0x28a80000;
    return 0;
}
uint32_t mem_rd(uint32_t a,int n)
{uint8_t *p=mem_host(a,n);if(!p)emu_abort(PC,"unmapped read %08x",a);uint32_t v=0;for(int i=0;i<n;++i)v|=(uint32_t)p[i]<<(i*8);return v;}
void mem_wr(uint32_t a,uint32_t v,int n)
{uint8_t *p=mem_host(a,n);if(!p)emu_abort(PC,"unmapped write %08x",a);for(int i=0;i<n;++i)p[i]=v>>(i*8);}
void mem_misaligned(uint32_t a,int n,int w){emu_abort(PC,"misaligned %08x %d %d",a,n,w);}
/* emu_abort longjmps into a running decoder. Host-side assertions also run
 * between CPU slices, so they must terminate directly instead. */
#define REQUIRE(c) do{if(!(c)){fprintf(stderr,"native integration assertion line %u pc=%08x\n",__LINE__,cpus[0].regs[REG_PC]);exit(1);}}while(0)
static unsigned load(const char *name,uint8_t *out,unsigned cap)
{FILE *f=fopen(name,"rb");if(!f)exit(2);unsigned n=fread(out,1,cap,f);if(fgetc(f)!=EOF||ferror(f))exit(2);fclose(f);return n;}
static int equals(uint32_t a,const char *s)
{while(*s)if(mem_rd(a++,1)!=(uint8_t)*s++)return 0;return !mem_rd(a,1);}
static const uint8_t *file_data(unsigned *length)
{
    switch(live){case 1:*length=core_n;return core_file;case 2:*length=list_n;return list_file;
        case 3:*length=lut_n;return lut_file;case 4:*length=mono_n;return mono_file;
        case 5:*length=asset_n;return lut_asset;default:emu_abort(PC,"invalid file handle");}
    return 0;
}
int hle_is_hook(uint32_t a)
{return (debug_trace&&within(a,1,0x7e12a78d,0x1c0))||a==stop_address||a==0x7e295329||a==0x7e2914f1||a==0x7e2960db||a==0x7e296da5||
    a==0x7e29640e||a==0x7e297053||a==0x7e297076||a==0x7e40a3fc||a==0x7e3fca97||
    a==0x7e132fde||a==0x7e117c7c||a==0x7e40be8c||a==0x7e3f4884||a==0x7e23e0b0||
    a==0x7e14b601||a==0x7e14b661||a==0x7e3f7f93;}
int hle_check(cpu_t *cpu)
{
    uint32_t *r=cpu->regs,pc=r[REG_PC],a=r[REG_A0],b=r[REG_A0+1];
    if(debug_trace)fprintf(stderr,"%08x d0=%08x d1=%08x a0=%08x a1=%08x sp=%08x mdr=%08x\n",pc,r[0],r[1],a,b,r[REG_SP],r[REG_MDR]);
    if(pc==stop_address){reached=emu_stop=1;return 1;}
    if(pc==0x7e295329){REQUIRE(b==1&&r[1]==16);++polls;r[0]=(uint32_t)-2;return 0;}
    if(pc==0x7e2914f1){r[0]=1;return 0;}
    if(pc==0x7e2960db) {
        /* W19: the boot-chain meter opens C:\EP5UI.STAT for write after the core
         * is up. This model card is read-only, so the open fails and the meter
         * takes its own fail-closed path (no write, nothing else changes). */
        if(equals(a,"C:\\EP5UI.STAT")){r[REG_A0]=0;return 0;}
        /* W20 sync: the 12-27 core advances the UI owner's background config
         * read on the file task at boot. This model card carries no UI.EP5, so
         * the read returns missing and the module keeps its defaults; it is not
         * a loader open and does not consume a file slot. */
        if(equals(a,"C:\\EP5LUT\\UI.EP5")){r[REG_A0]=0;return 0;}
        REQUIRE(!live&&equals(b,"rb"));++opens;
        /* W12: the core publishes the v2 service when it is entered, and the
         * first card operation it performs is the second open of the boot (the
         * first one is Stage1 loading CORE.BIN). From then on the service must
         * already be live, before any UI file work can happen. */
        if(opens==2&&!ui_core_open_seen++)published_at_first_core_open=ui_addr?mem_rd(ui_addr,4):0;
        if(opens>=2)REQUIRE(ui_addr&&mem_rd(ui_addr,4)==1);
        if(equals(a,"C:\\EP5MODS\\CORE.BIN"))live=scenario==1?0:1;
        else if(equals(a,"C:\\EP5MODS\\LIST.TXT"))live=2;
        else if(equals(a,"C:\\EP5MODS\\LUT.E5P"))live=3;
        else if(equals(a,"C:\\EP5MODS\\MONO.E5P"))live=4;
        else if(equals(a,"C:\\EP5MODS\\L0000001.LUT"))live=5;
        else emu_abort(pc,"unknown card path %08x",a);
        position=0;r[REG_A0]=live?HANDLE:0;return 0;
    }
    if(pc==0x7e296da5) {
        REQUIRE(b==HANDLE&&live&&r[0]==1&&r[1]<=4096);++reads;
        unsigned len;const uint8_t *data=file_data(&len);unsigned n=r[1];
        if(n>len-position)n=len-position;
        /* Split every read to exercise the production incremental loaders. */
        if(n>751)n=751;
        for(unsigned i=0;i<n;++i)mem_wr(a+i,data[position+i],1);
        position+=n;r[0]=n;return 0;
    }
    if(pc==0x7e29640e){REQUIRE(a==HANDLE&&live);live=0;++closes;r[0]=0;return 0;}
    if(pc==0x7e297053){REQUIRE(a==HANDLE&&live);r[0]=position;return 0;}
    if(pc==0x7e297076){
        unsigned length;file_data(&length);REQUIRE(a==HANDLE&&live&&r[0]==0&&(r[1]==1||r[1]==2));
        position=r[1]==1?length:0;r[0]=0;return 0;
    }
    if(pc==0x7e40a3fc){
        /* r[0] is the requested byte count, r[1] must be 0, a points at the
         * out pointer. The 4096 B boot staging allocation comes first and the
         * plugin asset allocation second; both must fit their own region. */
        REQUIRE(r[1]==0);
        uint32_t region;
        if(!allocs&&r[0]<=SCRATCH_BYTES)region=SCRATCH;
        else if(!asset_allocated&&r[0]<=sizeof asset){region=ASSET;asset_allocated=1;}
        else{REQUIRE(0);region=0;}
        ++allocs;mem_wr(a,region,4);r[0]=0;return 0;
    }
    if(pc==0x7e14b601){REQUIRE(r[0]==0);++syncs;return 0;}
    if(pc==0x7e14b661){++dsyncs;return 0;}
    if(pc==0x7e3fca97){
        REQUIRE(a==r[REG_SP]+24&&mem_rd(a,4)==0xb3&&mem_rd(a+8,4)==1&&mem_rd(a+12,4)==PACKET);
        wire=mem_rd(a+4,4);
        if(pause_send){++sends;reached=emu_stop=1;return 1;}
        r[0]=scenario==4?0x9a05:0;return 0;
    }
    if(pc==0x7e132fde){REQUIRE(r[0]==0xb3);r[0]=0;return 0;}
    if(pc==0x7e117c7c){
        REQUIRE(r[0]==0xb3&&r[1]==UINT32_MAX);++receives;
        if(scenario==6&&!transport_error++){r[0]=(uint32_t)-2;return 0;}
        if(!malformed_reply++) {for(unsigned i=0;i<16;++i)mem_wr(a+i,0x55,1);r[0]=16;return 0;}
        mem_wr(a,scenario==5?0x1234:0,4);
        mem_wr(a+4,(!stale_reply++&&previous_wire)?previous_wire:wire,4);mem_wr(a+8,PACKET,4);
        r[0]=12;return 0;
    }
    if(pc==0x7e3f7f93){REQUIRE(r[0]==0);++yields;r[0]=0;return 0;}
    if(pc==0x7e40be8c)return 0;
    if(pc==0x7e3f4884){
        REQUIRE(a==CONTEXT&&mem_rd(b,4)==FRAME);
        if(codec_phase) {
            REQUIRE(b==STACK+0xb004u&&mem_rd(b+36,2)==2);
            REQUIRE(mem_rd(b+4,4)==(4608u|(3456u<<16))&&mem_rd(b+8,4)==(4608u|(3456u<<16)));
        }
        const uint8_t *expected=codec_phase?reference:colors;
        for(unsigned i=0;i<FRAME_BYTES;i+=16)REQUIRE(!memcmp(pixels+i,expected,16));
        ++codecs;++codec_phase;r[0]=0x2345;return 0;
    }
    if(pc==0x7e23e0b0){REQUIRE(r[0]==FRAME);++frees;r[0]=0;return 0;}
    return 0;
}
static void reset(uint32_t entry)
{
    emu_stop=reached=0;memset(cpus,0,sizeof cpus);cpus[0].running=1;cpus[0].irq_level=7;
    for(unsigned i=0;i<8;++i)cpus[0].regs[i]=0xabc10000u+i;
    cpus[0].regs[REG_SP]=NATIVE_SP;cpus[0].regs[REG_PC]=entry;
    cpus[0].regs[REG_PSW]=0x700;
}
static void run(unsigned long long budget)
{uint64_t before=cpus[0].icount;cpu_run(budget,0);total_instructions+=cpus[0].icount-before;REQUIRE(reached);}
static void tick(void)
{
    stop_address=0x7e28dd36;reset(0x7e28dd37);
    cpus[0].regs[REG_A0]=STACK+0xd000;cpus[0].regs[REG_A0+2]=STACK+0xd000;
    run(10000000);REQUIRE(cpus[0].regs[REG_SP]==NATIVE_SP);
}
int main(int argc,char **argv)
{
    if(argc!=11&&argc!=12)return 2;
    if(atoi(argv[7])==8)REQUIRE(0); /* fail-closed host assertion regression */
    debug_trace=getenv("EP5_NATIVE_TRACE")!=0;
    image=malloc(IMAGE_BYTES);pixels=malloc(FRAME_BYTES);
    REQUIRE(image&&pixels&&load(argv[1],image,IMAGE_BYTES)==IMAGE_BYTES);
    core_n=load(argv[2],core_file,sizeof core_file);lut_n=load(argv[3],lut_file,sizeof lut_file);
    mono_n=load(argv[4],mono_file,sizeof mono_file);asset_n=load(argv[5],lut_asset,sizeof lut_asset);
    list_n=load(argv[6],list_file,sizeof list_file);scenario=atoi(argv[7]);
    for(unsigned i=0;i+8<=list_n;++i)if(!memcmp(list_file+i,"MONO.E5P",8))with_mono=1;
    uint32_t bootstrap=strtoul(argv[8],0,0),state=strtoul(argv[9],0,0),finish=strtoul(argv[10],0,0);
    ui_addr=argc>11?strtoul(argv[11],0,0):0;
    mmio[0x70]=3;
    /* The stock default power-on factor. Without it the production probe reports
     * an unproven entry and correctly holds STOCK, so nothing would load. */
    mem_wr(FACTOR,0x01000001u,4);
    for(unsigned i=0;i<(asset_n>30000?600u:200u);++i)tick();
    if(scenario==1||scenario==2) {
        REQUIRE(!mem_rd(bootstrap+24,4)); /* 24-byte MN103 platform, then ops */
        printf("{\"scenario\":%d,\"bootstrap_rejected\":true,\"opens\":%u,\"closes\":%u}\n",scenario,opens,closes);return 0;
    }
    /* W20 sync: one 4096 B boot staging allocation plus one plugin asset. */
    REQUIRE(!live&&syncs==2+with_mono&&opens==4+with_mono&&closes==opens&&allocs==2);
    /* W12: the core published the additive camera-UI service, the static module
     * at EP5_UI_BASE accepted the v2 env and registered its ops, and the mount
     * lease is non-zero. A module that answered EP5_CORE_UNSUPPORTED would leave
     * phase FAILED here. */
    REQUIRE(published_at_first_core_open==1);
    REQUIRE(mem_rd(ui_addr,4)==1&&mem_rd(ui_addr+4,4)==1);
    REQUIRE(mem_rd(ui_addr+8,4)&&mem_rd(ui_addr+12,4)==1);
    /* Runtime state starts with startup.core. A loaded registry has two effects. */
    REQUIRE(mem_rd(state+8*32,4)==1+with_mono); /* owner + seven 32-bit effect fields */
    mem_wr(CONTEXT+84,SETTINGS,4);
    for(unsigned shot=0;shot<(scenario==0?1u:2u);++shot) {
        transport_error=0;
        mem_wr(CONTEXT+90,0,2);
        memset(native,0,sizeof native);mem_wr(PACKET,0x00030001,4);mem_wr(PACKET+6,73,2);mem_wr(PACKET+96,1,1);
        stop_address=0x7e3ed83c;reset(0x7e3ed835);uint32_t sp=NATIVE_SP;
        mem_wr(sp+4,0xb3,4);mem_wr(sp+8,1,4);mem_wr(sp+12,1,4);mem_wr(sp+16,PACKET,4);
        mem_wr(sp+44,0x7e3f242f,4);mem_wr(sp+44+104,0x1001,2);mem_wr(sp+44+128,1,2);mem_wr(sp+44+166,0,2);
        mem_wr(sp+40,0xaaa00002,4);mem_wr(sp+36,CONTEXT,4);mem_wr(sp+32,0xaaa00007,4);
        cpus[0].regs[REG_A0]=sp+4;cpus[0].regs[REG_A0+2]=PACKET;cpus[0].regs[REG_A0+3]=CONTEXT;
        pause_send=1;stop_address=STOP;run(10000000);
        REQUIRE(wire&0x80000000u);REQUIRE(wire!=previous_wire&&mem_rd(PACKET+6,2)==0);
        if(!shot)first_wire=wire;
        cpu_t saved=cpus[0];
        if(scenario!=4) {
        /* ART is allowed to run before Send returns: actual Stage1 list veneer. */
        mem_wr(RECORD,0xb3,4);mem_wr(RECORD+4,wire,4);mem_wr(RECORD+8,PACKET,4);mem_wr(RECORD+52,0x7e40cbb1,4);
        stop_address=0x7e40b4e6;reset(0x7e40b4e1);cpus[0].regs[REG_SP]=STACK+0xc000;
        cpus[0].regs[REG_A0]=RECORD;run(10000000);
        REQUIRE(mem_rd(RECORD+60,4)==finish&&mem_rd(RECORD+56,1)==1);
        mem_wr(RECORD+12,0xffff,4);mem_wr(RECORD+16,0,4);mem_wr(RECORD+36,FRAME,4);mem_wr(PACKET+76,FRAME,4);
        stop_address=STOP;reset(finish);cpus[0].regs[REG_SP]=STACK+0xc000;
        cpus[0].regs[REG_A0]=RECORD;cpus[0].regs[REG_MDR]=STOP;
        run(1000000);REQUIRE(cpus[0].regs[0]==2);
        }
        cpus[0]=saved;pause_send=0;reached=emu_stop=0;stop_address=0x7e3ed83c;run(10000000);
        REQUIRE(cpus[0].regs[REG_SP]==sp&&cpus[0].regs[REG_MDR]==0x7e3ed83c);
        uint32_t expected_status=scenario==4?0x9a05:scenario==5?0x1234:scenario==6?0x9a06:0;
        if(scenario!=4) {
            mem_wr(0x605f455c,FRAME,4);mem_wr(0x605f4560,4608u|(3456u<<16),4);
            mem_wr(0x605f4564,4608u|(3456u<<16),4);mem_wr(0x605f4568,0,4);
            stop_address=expected_status?0x7e3f247b:0x7e3f2434;
            reset(0x7e3ed850);cpus[0].regs[REG_A0]=sp+20;cpus[0].regs[REG_A0+3]=CONTEXT;
        } else {
            reached=emu_stop=0;stop_address=0x7e3f247b;
        }
        /* Resume the actual ART epilogue and caller, carrying the observed
         * native status. Errors jump past MakeImage and execute release. */
        run(10000000);REQUIRE(cpus[0].regs[3]==expected_status);
        REQUIRE(cpus[0].regs[REG_SP]==sp+44&&mem_rd(CONTEXT+90,2)==expected_status);
        if(scenario==0) {
            memcpy(reference,colors,sizeof reference);codec_phase=0;
            struct ep5_image host_image={reference,sizeof reference,4,2,8};
            REQUIRE(ep5_film_apply(&host_image,(const uint16_t *)(lut_asset+24),(asset_n-24)/2,
                                  EP5_BT601_FULL_YUYV,256,0,0)==0);
            if(with_mono)for(unsigned i=1;i<16;i+=2)reference[i]=128;
            REQUIRE(memcmp(colors,reference,sizeof reference));
            for(unsigned i=0;i<FRAME_BYTES;i+=16)memcpy(pixels+i,colors,16);
            uint32_t rq=STACK+0xd000;
            mem_wr(rq,FRAME,4);mem_wr(rq+4,4u|(4u<<16),4);mem_wr(rq+8,4u|(4u<<16),4);
            stop_address=0x7e3ed8d6;reset(0x7e3ed8d1);cpus[0].regs[REG_A0]=CONTEXT;cpus[0].regs[REG_A0+1]=rq;
            run(10000000);REQUIRE(!memcmp(pixels,colors,16));
            /* The factory constructor chooses the ordinary intermediate-size
             * main JPEG branch for index8, not a thumbnail callback. */
            mem_wr(SETTINGS+17454,8,2);
            stop_address=0x7e3ed8d6;reset(0x7e3ed85c);cpus[0].regs[REG_SP]=STACK+0xb000;
            cpus[0].regs[REG_A0]=CONTEXT;
            run(20000000000ull);REQUIRE(codecs==shot*3+2);
            for(unsigned i=0;i<FRAME_BYTES;i+=16)REQUIRE(!memcmp(pixels+i,reference,16));
            reset(0x7e3ed85c);cpus[0].regs[REG_SP]=STACK+0xb000;cpus[0].regs[REG_A0]=CONTEXT;
            run(10000000);REQUIRE(codecs==shot*3+3);
            for(unsigned i=0;i<FRAME_BYTES;i+=16)REQUIRE(!memcmp(pixels+i,reference,16));
        }
        if(!expected_status){stop_address=0x7e3f247b;reset(0x7e3f2476);cpus[0].regs[REG_SP]=sp+44;
            cpus[0].regs[REG_A0]=CONTEXT;run(10000000);}
        REQUIRE(!mem_rd(0x605f455c,4));previous_wire=wire;
        malformed_reply=stale_reply=0;
    }
    /* Base-owned cache maintenance, W5: a processed frame must show at least the
     * claim fence+invalidate+fence and the submit clean+fence of the buffer guard. */
    if (scenario == 0 || scenario >= 3) REQUIRE(dsyncs >= 5);
    printf("{\"scenario\":%d,\"ui_published\":%u,\"ui_phase\":%u,\"ui_mount\":%u,\"ui_retries\":%u,\"ui_published_at_first_core_open\":%u,\"opens\":%u,\"reads\":%u,\"closes\":%u,\"polls\":%u,\"exec_sync_calls\":%u,\"data_sync_calls\":%u,\"sends\":%u,\"receives\":%u,\"codecs\":%u,\"frees\":%u,\"yields\":%u,\"first_wire\":%u,\"last_wire\":%u,\"instructions\":%llu,\"physical_camera_test\":false}\n",
        scenario,mem_rd(ui_addr,4),mem_rd(ui_addr+4,4),mem_rd(ui_addr+8,4),mem_rd(ui_addr+12,4),
        published_at_first_core_open,opens,reads,closes,polls,syncs,dsyncs,sends,receives,codecs,frees,
        yields,first_wire,previous_wire,(unsigned long long)total_instructions);
    return 0;
}

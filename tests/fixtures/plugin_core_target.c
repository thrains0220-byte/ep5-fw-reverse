/* SPDX-License-Identifier: GPL-3.0-or-later
 * The real core and loader call separately built plugin machine code. All
 * addresses here are emulator mappings, not proposed E-P5 RAM reservations. */
#include "../../firmware/core/photo_core.h"
#include "../../firmware/core/plugin_loader.h"
#include "../../firmware/core/module_manager.h"
#include "../../plugins/lut/lut_plugin.h"
#define FILE_LUT ((const uint8_t *)0x21000000u)
#define FILE_MONO ((const uint8_t *)0x21010000u)
#define PIXELS ((uint8_t *)0x24000000u)
#define TABLE ((const uint16_t *)0x23000000u)
#define CONFIG ((volatile const uint32_t *)0x2f000000u)
#define RESULT ((volatile uint32_t *)0x2f000100u)
extern void ep5_probe_done(void);
struct backend_context {
    struct ep5_photo_core *core;
    const struct ep5_frame_backend *backend;
    struct ep5_module *module;
    unsigned scenario;
};
static int claim(void *context,uint32_t token,struct ep5_image *image,unsigned *encoding)
{
    struct backend_context *c=context;
    ++RESULT[4];
    if(c->scenario==11)
        RESULT[12]=ep5_core_photo_ready(c->core,token,c->backend)==EP5_CORE_IGNORED;
    image->data=PIXELS;image->capacity=32;image->width=c->scenario==8?2:4;
    image->height=4;image->stride=8;
    *encoding=c->scenario==7?99:EP5_BT601_FULL_YUYV;
    return 1;
}
static int submit(void *context,uint32_t token,int modified)
{
    struct backend_context *c=context;(void)token;
    ++RESULT[5];RESULT[9]=modified;
    RESULT[13]=ep5_module_stop(c->module)==EP5_CORE_BUSY;
    return c->scenario==9?0:1;
}
static void discard(void *context,uint32_t token)
{(void)context;(void)token;++RESULT[6];}
static int fail_process(void *context,const struct ep5_photo_pass *pass)
{(void)context;pass->image.data[0]^=1;return EP5_CORE_FAILED;}
static int reenter_begin(void *context,uint32_t token)
{
    struct ep5_photo_core *core=context;
    RESULT[14]=(ep5_core_photo_terminated(core,token)==EP5_CORE_IGNORED &&
                ep5_core_photo_wait_failed(core,token)==EP5_CORE_IGNORED);
    return 1;
}
static int unchanged(void *context,const struct ep5_photo_pass *pass)
{(void)context;(void)pass;return EP5_CORE_OK;}
static void reenter_end(void *context,uint32_t token,int result)
{(void)result;RESULT[15]=ep5_core_photo_terminated(context,token)==EP5_CORE_IGNORED;}
static int synchronize(void *context,uint8_t *memory,size_t bytes,uint32_t base)
{(void)memory;(void)bytes;(void)base;return *(unsigned *)context!=14;}

#define REQUIRE(test) do {if(!(test)){RESULT[0]=__LINE__;goto done;}}while(0)
__attribute__((section(".text.probe")))
void ep5_probe(void)
{
    volatile const uint32_t *config=CONFIG;
    struct ep5_loaded_plugin lut={0x11223344,0x55667788,0x99aabbcc},mono;
    uint8_t *arena=(uint8_t *)(uintptr_t)config[2];
    unsigned scenario=config[3];
    int loaded=ep5_plugin_load(FILE_LUT,config[0],scenario==103?(uint8_t *)FILE_LUT:arena,
                               scenario==102?1:0x10000,scenario==101?0xfffffff0u:config[2],&lut);
    if(scenario>=100) {
        REQUIRE(loaded==EP5_CORE_INVALID);
        REQUIRE(lut.memory_bytes==0x11223344 && lut.start_offset==0x55667788 && lut.stop_offset==0x99aabbcc);
        for(unsigned i=0;i<0x10000;++i)REQUIRE(arena[i]==0xa5);
        RESULT[10]=1;
        goto done;
    }
    REQUIRE(loaded==EP5_CORE_OK);
    REQUIRE(ep5_plugin_load(FILE_MONO,config[1],arena+0x10000,0x10000,config[2]+0x10000,&mono)==EP5_CORE_OK);
    struct ep5_photo_core core;
    struct ep5_plugin_env env_extra,duplicate;
    struct ep5_module lut_module={0},mono_module={0};
    ep5_photo_core_init(&core);
    struct ep5_lut_plugin_config lut_config={sizeof lut_config,TABLE,config[4],scenario==12?0:256};
    if(scenario==15)lut_config.amount=257;
    struct {uint32_t bytes,amount;} mono_config={8,256};
    unsigned has_lut=scenario!=2,has_mono=scenario==2||scenario==3||scenario==4;
    if(scenario==14||scenario==15) {
        REQUIRE(ep5_module_start(&lut_module,&core,FILE_LUT,config[0],arena,0x10000,config[2],
                                 &lut_config,synchronize,&scenario)<0);
        REQUIRE(lut_module.state==EP5_MODULE_EMPTY && core.phase==EP5_PHOTO_IDLE && !core.count);
        for(unsigned i=0;i<EP5_PHOTO_MAX_EFFECTS;++i)REQUIRE(!core.owners[i]);
        for(unsigned i=0;i<lut.memory_bytes;++i)REQUIRE(!arena[i]);
        RESULT[10]=1;goto done;
    }
    if(scenario==4)REQUIRE(ep5_module_start(&mono_module,&core,FILE_MONO,config[1],arena+0x10000,
                       0x10000,config[2]+0x10000,&mono_config,synchronize,&scenario)==EP5_CORE_OK);
    if(has_lut)REQUIRE(ep5_module_start(&lut_module,&core,FILE_LUT,config[0],arena,
                       0x10000,config[2],&lut_config,synchronize,&scenario)==EP5_CORE_OK);
    if(has_mono&&scenario!=4)REQUIRE(ep5_module_start(&mono_module,&core,FILE_MONO,config[1],arena+0x10000,
                       0x10000,config[2]+0x10000,&mono_config,synchronize,&scenario)==EP5_CORE_OK);
    REQUIRE(ep5_core_plugin_env(&duplicate,&core,1)==EP5_CORE_INVALID);
    REQUIRE(ep5_module_start(has_lut?&lut_module:&mono_module,&core,FILE_LUT,config[0],arena,
                             0x10000,config[2],&lut_config,synchronize,&scenario)==EP5_CORE_BUSY);
    if(scenario==10||scenario==13) {
        REQUIRE(ep5_core_plugin_env(&env_extra,&core,3)==EP5_CORE_OK);
        struct ep5_photo_effect extra={sizeof extra,EP5_PHOTO_PACKED422,0,&core,
            scenario==13?reenter_begin:0,scenario==13?unchanged:fail_process,
            scenario==13?reenter_end:0};
        REQUIRE(env_extra.api->photo_register(&env_extra,&extra)==EP5_CORE_OK);
    }
    struct ep5_frame_backend backend;
    struct backend_context context={&core,&backend,has_lut?&lut_module:&mono_module,scenario};
    struct ep5_plugin_env stale_env=context.module->env;
    backend.context=&context;backend.claim=claim;backend.submit=submit;backend.discard=discard;
    uint32_t token=ep5_core_photo_begin(&core,4,4);RESULT[1]=token;
    if(scenario==12) { REQUIRE(!token&&core.phase==EP5_PHOTO_IDLE&&core.armed==0);goto unload; }
    REQUIRE(token);
    REQUIRE(ep5_module_stop(context.module)==EP5_CORE_BUSY);RESULT[7]=1;
    if(scenario==6) {
        REQUIRE(ep5_core_photo_wait_failed(&core,token)==EP5_CORE_OK);
        REQUIRE(!ep5_core_photo_begin(&core,4,4));
        REQUIRE(ep5_core_photo_ready(&core,token,&backend)==EP5_CORE_IGNORED);
        REQUIRE(ep5_module_stop(context.module)==EP5_CORE_BUSY);
        REQUIRE(ep5_core_photo_terminated(&core,token+1)==EP5_CORE_IGNORED);
        REQUIRE(ep5_core_photo_terminated(&core,token)==EP5_CORE_OK);RESULT[11]=1;
        goto unload;
    }
    uint8_t original[32];for(unsigned i=0;i<32;++i)original[i]=PIXELS[i];
    int result=ep5_core_photo_ready(&core,token,&backend);RESULT[8]=(uint32_t)result;
    REQUIRE(result==((scenario==8||scenario==9||scenario==10)?EP5_CORE_DISCARDED:
                    scenario==7?EP5_CORE_OK:EP5_CORE_STYLED));
    REQUIRE(ep5_core_photo_ready(&core,token,&backend)==EP5_CORE_IGNORED);
    if(scenario==5) {
        uint32_t second=ep5_core_photo_begin(&core,4,4);RESULT[2]=second;
        REQUIRE(second&&second!=token);
        for(unsigned i=0;i<32;++i)PIXELS[i]=original[i];
        REQUIRE(ep5_core_photo_ready(&core,token,&backend)==EP5_CORE_IGNORED);
        REQUIRE(ep5_core_photo_ready(&core,second,&backend)==EP5_CORE_STYLED);
    }
unload:
    if(scenario==10||scenario==13)REQUIRE(env_extra.api->photo_unregister(&env_extra)==EP5_CORE_OK);
    if(has_lut)REQUIRE(ep5_module_stop(&lut_module)==EP5_CORE_OK);
    if(has_mono)REQUIRE(ep5_module_stop(&mono_module)==EP5_CORE_OK);
    REQUIRE(!core.count&&core.phase==EP5_PHOTO_IDLE);
    REQUIRE(ep5_core_plugin_env(&duplicate,&core,1)==EP5_CORE_INVALID);
    struct ep5_photo_effect stale={sizeof stale,EP5_PHOTO_PACKED422,0,0,0,unchanged,0};
    REQUIRE(stale_env.api->photo_register(&stale_env,&stale)==EP5_CORE_INVALID);
    if(scenario==16) {
        REQUIRE(ep5_module_start(&lut_module,&core,FILE_LUT,config[0],arena,0x10000,config[2],
                                 &lut_config,synchronize,&scenario)==EP5_CORE_OK);
        REQUIRE(lut_module.env.owner!=stale_env.owner);
        REQUIRE(stale_env.api->photo_register(&stale_env,&stale)==EP5_CORE_INVALID);
        uint32_t second=ep5_core_photo_begin(&core,4,4);RESULT[2]=second;
        REQUIRE(second&&second!=token);
        for(unsigned i=0;i<32;++i)PIXELS[i]=original[i];
        REQUIRE(ep5_core_photo_ready(&core,token,&backend)==EP5_CORE_IGNORED);
        REQUIRE(ep5_core_photo_ready(&core,second,&backend)==EP5_CORE_STYLED);
        REQUIRE(ep5_module_stop(&lut_module)==EP5_CORE_OK);
        REQUIRE(!core.count&&core.phase==EP5_PHOTO_IDLE);
    }
    RESULT[3]=core.count;
done:
    ep5_probe_done();
}

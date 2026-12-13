/* Host file-service fixture. The registry and module manager are production
 * code. The loader stub accepts two test record types and binds them to
 * already-linked entry points. Real MN103 package validation runs separately. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "startup.h"

#define ASSET_MAX (24u + EP5_LUT33_VALUES*2u)
struct mock {
    struct ep5_startup startup;
    struct ep5_boot_policy policy;
    struct ep5_photo_core *visible;
    unsigned loads, starts, stops, opens, reads, closes, ops, publishes, withdrawals, releases;
    unsigned order[8], stop_order[8], binding[3], release_order[8], reserve_count;
    unsigned scratch_releases, arena_used;
    uint32_t visible_medium, card, pinned, open_medium, chunk;
    int no_list, close_error, load_error, sync_error, stop_error, can_retire, short_module, read_error;
    int bind_error, overlap_scratch, no_register, orphan_register;
    const char *manifest, *open_name;
    size_t pos, size, asset_size;
    const uint8_t *data;
    uint8_t card_asset[ASSET_MAX], card_cfg[EP5_CFG01_HEADER_BYTES+EP5_CFG01_FILM_PAYLOAD_BYTES];
    uint8_t cfg_asset[EP5_CFG01_HEADER_BYTES+EP5_CFG01_FILM_PAYLOAD_BYTES] __attribute__((aligned(8)));
    uint8_t cfg_scratch[64] __attribute__((aligned(8))), mod[3][68], scratch[80], arenas[3][1024];
    uint16_t assets[3][ASSET_MAX/2];
    struct {uint32_t bytes,id;} configs[3];
    uint32_t base[3], code_bytes[3];
};
static struct mock m;

static int effect(void *context, const struct ep5_photo_pass *pass)
{ (void)context; (void)pass; return EP5_CORE_OK; }

static int plugin_start(unsigned id, const struct ep5_plugin_env *env, const void *config)
{
    const struct ep5_photo_effect e={sizeof e,EP5_PHOTO_PACKED422,0,NULL,NULL,effect,NULL};
    const struct {uint32_t bytes,id;} *typed=config;
    assert(typed && typed->bytes==sizeof *typed && !m.visible);
    if (m.no_register) { m.order[m.starts++]=id; return EP5_CORE_OK; }
    if (m.orphan_register) {
        /* A registration owned by nobody in the manifest: the registry no longer
         * matches the live slots, like a half-finished rollback. */
        struct ep5_plugin_env fake=*env;
        fake.owner=env->owner+1000u;
        m.startup.core.owners[1]=fake.owner;
        assert(env->api->photo_register(&fake,&e)==EP5_CORE_OK);
        m.order[m.starts++]=id;
        return EP5_CORE_OK;
    }
    assert(env->api->photo_register(env,&e)==EP5_CORE_OK);
    m.order[m.starts++]=id;
    return EP5_CORE_OK;
}

static int plugin_stop(unsigned id, const struct ep5_plugin_env *env)
{
    assert(!m.visible);
    if (m.stop_error) { m.stop_error=0; return EP5_CORE_FAILED; }
    m.stop_order[m.stops++]=id;
    return env->api->photo_unregister(env);
}

/* Different aligned sections give each module a disjoint logical fetch alias. */
#define FIRST(which) __attribute__((noinline,aligned(2048),section(which)))
#define NEXT(which) __attribute__((noinline,section(which)))
static FIRST(".host_lut") int start_lut(const struct ep5_plugin_env *env,const void *cfg)
{ return plugin_start(0,env,cfg); }
static NEXT(".host_lut") int stop_lut(const struct ep5_plugin_env *env)
{ return plugin_stop(0,env); }
static FIRST(".host_mono") int start_mono(const struct ep5_plugin_env *env,const void *cfg)
{ return plugin_start(1,env,cfg); }
static NEXT(".host_mono") int stop_mono(const struct ep5_plugin_env *env)
{ return plugin_stop(1,env); }
static FIRST(".host_film") int start_film(const struct ep5_plugin_env *env,const void *cfg)
{ return plugin_start(2,env,cfg); }
static NEXT(".host_film") int stop_film(const struct ep5_plugin_env *env)
{ return plugin_stop(2,env); }

int ep5_plugin_load(const uint8_t *file, size_t size, uint8_t *arena, size_t capacity,
                    uint32_t base, struct ep5_loaded_plugin *out)
{
    ++m.loads;
    if (size!=68 || file[0]>2 || file[67]!=0xa5) return EP5_CORE_INVALID;
    unsigned i=file[0];
    if (m.load_error && i==1) return EP5_CORE_INVALID;
    assert(capacity==m.code_bytes[i] && base==m.base[i] && arena==m.arenas[i]);
    memset(arena,0x5a,capacity);
    out->start_offset=(uint32_t)(uintptr_t)(i==0?start_lut:i==1?start_mono:start_film)-base;
    out->stop_offset=(uint32_t)(uintptr_t)(i==0?stop_lut:i==1?stop_mono:stop_film)-base;
    out->memory_bytes=(uint32_t)capacity;
    return EP5_CORE_OK;
}

static int open_file(void *ctx,uint32_t medium,const char *name,void **fd)
{
    assert(ctx==&m && !m.open_name && medium==m.card);
    ++m.ops; ++m.opens;
    if (!strcmp(name,"LIST.TXT")) {
        if (m.no_list) return 0;
        m.data=(const uint8_t *)m.manifest; m.size=strlen(m.manifest);
    } else if (!strcmp(name,"COLOR.LUT")) { m.data=m.card_asset; m.size=m.asset_size; }
    else if (!strcmp(name,"FILM0001.CFG")) { m.data=m.card_cfg; m.size=sizeof m.card_cfg; }
    else if (!strcmp(name,"LUT.E5P") || !strcmp(name,"TEST.E5P")) {
        m.data=m.mod[0]; m.size=sizeof m.mod[0]-(size_t)m.short_module;
    }
    else if (!strcmp(name,"MONO.E5P")) { m.data=m.mod[1]; m.size=sizeof m.mod[1]; }
    else if (!strcmp(name,"FILM.E5P")) { m.data=m.mod[2]; m.size=sizeof m.mod[2]; }
    else return 0;
    m.pos=0; m.open_name=name; m.open_medium=medium; *fd=&m.pos;
    return 1;
}

static int32_t read_file(void *ctx,void *fd,uint8_t *out,uint32_t count)
{
    assert(ctx==&m && fd==&m.pos && m.open_name && m.open_medium==m.card);
    assert(count && count<=EP5_STARTUP_CHUNK);
    ++m.ops; ++m.reads;
    if (m.read_error && m.pos && !strcmp(m.open_name,"COLOR.LUT")) return -1;
    if (count>m.chunk) count=m.chunk;
    if (count>m.size-m.pos) count=(uint32_t)(m.size-m.pos);
    memcpy(out,m.data+m.pos,count); m.pos+=count;
    return (int32_t)count;
}

static int close_file(void *ctx,void *fd)
{
    assert(ctx==&m && fd==&m.pos && m.open_name);
    ++m.ops; ++m.closes;
    int failed=m.close_error && !strcmp(m.open_name,"LUT.E5P");
    m.open_name=NULL;
    return failed ? -1 : 0;
}

static int reserve(void *ctx,unsigned index,const struct ep5_startup_entry *entry,struct ep5_startup_space *out)
{
    assert(ctx==&m && index<3);
    ++m.ops; ++m.reserve_count;
    unsigned id=!strcmp(entry->module,"MONO.E5P")?1u:!strcmp(entry->module,"FILM.E5P")?2u:0u;
    uint32_t policy=entry->asset[0]?3072u:1024u;
    uint32_t used=(m.arena_used+31u)&~31u;
    if(used>4096u || policy>4096u-used)return 0;
    m.arena_used=used+policy;
    out->arena=m.arenas[id]; out->arena_bytes=m.code_bytes[id]; out->execution_base=m.base[id];
    out->scratch=0; out->scratch_bytes=0;
    if (!strcmp(entry->asset,"FILM0001.CFG")) {
        out->asset=m.cfg_asset; out->asset_bytes=sizeof m.cfg_asset;
    } else if (entry->asset[0]) { out->asset=(uint8_t *)m.assets[id]; out->asset_bytes=ASSET_MAX; }
    m.binding[index]=id;
    return 1;
}

static void release(void *ctx,unsigned index,const struct ep5_startup_space *space)
{
    assert(ctx==&m && index<3 && m.startup.slots[index].module.state==EP5_MODULE_EMPTY);
    assert(space->arena==m.arenas[m.binding[index]]);
    if(space->scratch) {
        if(space->scratch==m.cfg_scratch)++m.scratch_releases;
        else assert(m.overlap_scratch && space->scratch==space->arena);
    }
    m.arena_used-=m.startup.entries[index].asset[0]?3072u:1024u;
    ++m.ops; m.release_order[m.releases++]=index;
}

static int bind_config(void *ctx,unsigned i,const struct ep5_startup_entry *entry,
                       const struct ep5_startup_asset *asset,struct ep5_startup_space *space,
                       const void **config)
{
    assert(ctx==&m && i<3);
    ++m.ops;
    if(m.bind_error)return EP5_CORE_NO_MEMORY;
    m.configs[i].bytes=sizeof m.configs[i]; m.configs[i].id=m.binding[i];
    if(asset->kind==EP5_ASSET_LUT) {
        assert(asset->table==m.assets[m.binding[i]]+12 && asset->number==1);
        assert(asset->values*2u+24u==m.asset_size && asset->table[asset->values-1]==0);
    } else if(asset->kind==EP5_ASSET_CONFIG) {
        struct ep5_cfg01_header header; const uint8_t *payload=0;
        assert(ep5_cfg01_parse(asset->data,asset->bytes,&header,&payload)==EP5_CORE_OK);
        assert(header.scratch_bytes==sizeof m.cfg_scratch);
        space->scratch=m.overlap_scratch?space->arena:m.cfg_scratch;
        space->scratch_bytes=sizeof m.cfg_scratch;
        for(size_t j=0;j<sizeof m.cfg_scratch;++j)m.cfg_scratch[j]=0;
    } else assert(!asset->data);
    (void)entry;
    *config=&m.configs[i];
    return 1;
}

static int sync_exec(void *ctx,uint8_t *memory,size_t bytes,uint32_t base)
{
    assert(ctx==&m && (base==m.base[0] || base==m.base[1] || base==m.base[2]) && memory[bytes-1]==0x5a);
    ++m.ops;
    return !m.sync_error;
}

static void publish(void *ctx,struct ep5_photo_core *core,uint32_t epoch)
{
    assert(ctx==&m); ++m.ops;
    if (core) {
        assert(!m.visible && core==&m.startup.core && core->count==m.startup.count);
        assert(epoch==m.card); ++m.publishes;
    } else { assert(m.visible && !epoch); ++m.withdrawals; }
    m.visible=core; m.visible_medium=epoch;
}

static int quiescent(void *ctx,const struct ep5_photo_core *core)
{
    assert(ctx==&m && !m.visible && core==&m.startup.core);
    ++m.ops; return m.can_retire;
}

static void put32(uint8_t *p,uint32_t value)
{for(unsigned i=0;i<4;++i)p[i]=(uint8_t)(value>>(8*i));}

static void init(unsigned side)
{
    const struct ep5_startup_platform platform={&m,open_file,read_file,close_file,reserve,release,
                                                bind_config,sync_exec,publish,quiescent};
    memset(&m,0,sizeof m);
    m.manifest="LUT.E5P COLOR.LUT\r\n\nMONO.E5P"; m.chunk=331; m.card=1; m.can_retire=1;
    for (unsigned i=0;i<3;++i) {
        uintptr_t a=(uintptr_t)(i==0?start_lut:i==1?start_mono:start_film);
        uintptr_t b=(uintptr_t)(i==0?stop_lut:i==1?stop_mono:stop_film);
        m.base[i]=(uint32_t)((a<b?a:b)&~(uintptr_t)3);
        assert(a<=UINT32_MAX && b<=UINT32_MAX);
        m.code_bytes[i]=(uint32_t)((a>b?a:b)-m.base[i]+1u);
        assert(m.code_bytes[i]<=sizeof m.arenas[i]); m.mod[i][0]=(uint8_t)i; m.mod[i][67]=0xa5;
    }
    uint32_t bytes=side*side*side*6u,crc=side==17 ? 0x9e0d3ad1u : 0x498743ddu;
    memcpy(m.card_asset,"EP5LUT01",8); m.card_asset[8]=(uint8_t)side;
    m.card_asset[10]=1; m.card_asset[12]=1;
    for (unsigned j=0;j<4;++j) {
        m.card_asset[16+j]=(uint8_t)(bytes>>(8*j)); m.card_asset[20+j]=(uint8_t)(crc>>(8*j));
    }
    m.asset_size=bytes+24u;
    memcpy(m.card_cfg,"EP5CFG01",8);
    m.card_cfg[8]=1; m.card_cfg[9]=0; m.card_cfg[10]=1; m.card_cfg[11]=0;
    put32(m.card_cfg+12,EP5_CFG01_HEADER_BYTES);
    put32(m.card_cfg+16,EP5_CFG01_FILM_PAYLOAD_BYTES);
    put32(m.card_cfg+20,sizeof m.cfg_scratch);
    put32(m.card_cfg+24,0);
    uint8_t *payload=m.card_cfg+EP5_CFG01_HEADER_BYTES;
    put32(payload,256); payload[4]=25; payload[5]=payload[6]=payload[7]=payload[8]=0;
    put32(payload+12,0);
    put32(m.card_cfg+28,ep5_crc32(payload,EP5_CFG01_FILM_PAYLOAD_BYTES));
    put32(m.card_cfg+32,ep5_crc32(m.card_cfg,32));
    assert(ep5_startup_init(&m.startup,&platform,m.scratch,sizeof m.scratch)==EP5_CORE_OK);
    ep5_startup_media(&m.startup,m.card);
}

static void tick(void)
{
    unsigned previous=m.ops;
    ep5_startup_tick(&m.startup);
    assert(m.ops-previous<=1);
}

static void until(enum ep5_startup_phase phase)
{
    for (unsigned i=0;i<20000 && m.startup.phase!=phase;++i) tick();
    assert(m.startup.phase==phase);
}

static void media(uint32_t epoch)
{ m.card=epoch; ep5_startup_media(&m.startup,epoch); }

int main(int argc,char **argv)
{
    assert(argc==2);
    const char *test=argv[1]; init(!strcmp(test,"lut33")?33:17);
    if (!strcmp(test,"order") || !strcmp(test,"lut33")) {
        m.manifest="MONO.E5P\nLUT.E5P COLOR.LUT";
        until(EP5_BOOT_PUBLISH);
        assert(!m.visible && !m.publishes && m.starts==2 && m.order[0]==1 && m.order[1]==0);
        tick(); assert(m.visible_medium==1 && m.publishes==1 && m.opens==m.closes);
    } else if (!strcmp(test,"missing")) {
        m.no_list=1; until(EP5_BOOT_MISSING); assert(!m.starts && !m.visible && !m.closes);
        m.no_list=0; ep5_startup_retry(&m.startup); until(EP5_BOOT_ACTIVE);
    } else if (!strcmp(test,"short") || !strcmp(test,"bad_crc") || !strcmp(test,"close") ||
               !strcmp(test,"sync") || !strcmp(test,"bad_module") || !strcmp(test,"short_module") ||
               !strcmp(test,"read_error")) {
        if (!strcmp(test,"short")) --m.asset_size;
        if (!strcmp(test,"bad_crc")) m.card_asset[m.asset_size-1]=4;
        if (!strcmp(test,"close")) m.close_error=1;
        if (!strcmp(test,"sync")) m.sync_error=1;
        if (!strcmp(test,"bad_module")) m.mod[0][67]=0;
        if (!strcmp(test,"short_module")) m.short_module=1;
        if (!strcmp(test,"read_error")) m.read_error=1;
        until(EP5_BOOT_FAILED);
        assert(!m.visible && !m.publishes && !m.starts && !m.startup.reserved && m.opens==m.closes);
    } else if (!strcmp(test,"rollback")) {
        m.load_error=1; until(EP5_BOOT_FAILED);
        assert(m.starts==1 && m.stops==1 && !m.publishes && !m.startup.core.count &&
               m.releases==2 && m.release_order[0]==1 && m.release_order[1]==0);
        m.load_error=0; ep5_startup_retry(&m.startup); until(EP5_BOOT_ACTIVE);
        assert(m.publishes==1 && m.starts==3);
    } else if (!strcmp(test,"swap_busy")) {
        until(EP5_BOOT_ACTIVE); struct ep5_photo_core *old=m.visible;
        uint32_t token=ep5_core_photo_begin(old,2,1); assert(token);
        m.can_retire=0; m.stop_error=1; media(2); assert(!m.visible && m.withdrawals==1);
        for (unsigned i=0;i<3;++i) tick();
        assert(!m.stops && !m.releases);
        m.can_retire=1; tick(); assert(!m.stops && !m.releases && m.startup.drain);
        assert(ep5_core_photo_terminated(old,token)==EP5_CORE_OK);
        tick(); tick();
        assert(m.startup.retire_result==EP5_CORE_FAILED && !m.releases && m.publishes==1);
        until(EP5_BOOT_ACTIVE);
        assert(m.visible_medium==2 && m.stops==2 && m.stop_order[0]==1 && m.stop_order[1]==0 &&
               m.releases==2 && m.publishes==2 && !m.stop_error && m.starts==4);
    } else if (!strcmp(test,"mid_read")) {
        until(EP5_BOOT_READ_ASSET); tick(); assert(m.open_name && m.pos);
        media(0); until(EP5_BOOT_OFF);
        assert(!m.open_name && !m.publishes && !m.starts && m.opens==m.closes && m.releases==1);
    } else if (!strcmp(test,"film") || !strcmp(test,"mono_film")) {
        m.manifest=!strcmp(test,"film")?"FILM.E5P FILM0001.CFG":"MONO.E5P\nFILM.E5P FILM0001.CFG";
        until(EP5_BOOT_ACTIVE);
        assert(m.visible && m.publishes==1 && m.starts==(!strcmp(test,"film")?1u:2u));
        assert(m.startup.slots[m.startup.count-1].space.scratch==m.cfg_scratch);
        for(unsigned i=0;i<sizeof m.cfg_scratch;++i)assert(!m.cfg_scratch[i]);
    } else if (!strcmp(test,"lut_film")) {
        m.manifest="LUT.E5P COLOR.LUT\nFILM.E5P FILM0001.CFG";
        until(EP5_BOOT_FAILED);
        assert(m.startup.error==EP5_BOOT_SPACE && !m.publishes && m.starts==1 && m.stops==1);
        assert(m.releases==1 && !m.scratch_releases && !m.startup.reserved);
    } else if (!strcmp(test,"cfg_bad") || !strcmp(test,"cfg_version")) {
        m.manifest="FILM.E5P FILM0001.CFG";
        if(!strcmp(test,"cfg_bad"))m.card_cfg[0]='X';
        else m.card_cfg[8]=2;
        until(EP5_BOOT_FAILED);
        assert(m.startup.error==(!strcmp(test,"cfg_bad")?EP5_BOOT_ASSET:EP5_BOOT_UNSUPPORTED));
        assert(!m.publishes && !m.starts && m.releases==1 && !m.scratch_releases);
    } else if (!strcmp(test,"cfg_scratch")) {
        m.manifest="FILM.E5P FILM0001.CFG"; m.bind_error=1;
        until(EP5_BOOT_FAILED);
        assert(m.startup.error==EP5_BOOT_SPACE && !m.publishes && !m.starts);
        assert(m.releases==1 && !m.scratch_releases);
    } else if (!strcmp(test,"cfg_overlap")) {
        m.manifest="FILM.E5P FILM0001.CFG"; m.overlap_scratch=1;
        until(EP5_BOOT_FAILED);
        assert(m.startup.error==EP5_BOOT_SPACE && !m.publishes && !m.starts && m.releases==1);
    } else if (!strcmp(test,"film_stop")) {
        m.manifest="FILM.E5P FILM0001.CFG"; until(EP5_BOOT_ACTIVE);
        m.stop_error=1; media(2);
        for(unsigned i=0;i<2;++i)tick();
        assert(m.startup.retire_result==EP5_CORE_FAILED && !m.scratch_releases);
        until(EP5_BOOT_ACTIVE);
        assert(m.scratch_releases==1 && m.publishes==2);
    } else if (!strcmp(test,"health_empty") || !strcmp(test,"health_orphan")) {
        /* Post-load health check: a registry with no effect, or with an effect
         * owned by no live slot, is never published, so the stock path runs. */
        m.manifest="MONO.E5P";
        if(!strcmp(test,"health_empty"))m.no_register=1; else m.orphan_register=1;
        until(EP5_BOOT_FAILED);
        assert(m.startup.error==EP5_BOOT_UNHEALTHY);
        assert(!m.visible && !m.publishes && m.starts==1 && m.stops==1 && m.releases==1);
        assert(m.orphan_register ? m.startup.core.count==1 : m.startup.core.count==0);
    } else if (!strcmp(test,"one_shot_test") || !strcmp(test,"one_shot_bad")) {
        /* One-shot test payload: admitted once per mount epoch, then dropped so the
         * formal payload runs. A broken test payload therefore costs one attempt. */
        m.manifest="TEST.E5P\nMONO.E5P";
        assert(ep5_boot_policy_open(&m.policy,1,0)==1);
        ep5_startup_policy(&m.startup,&m.policy);
        if (!strcmp(test,"one_shot_test")) {
            until(EP5_BOOT_ACTIVE);
            assert(m.starts==2 && m.order[0]==0 && m.order[1]==1 && m.publishes==1);
            assert(m.policy.test_consumed==1);
            /* Re-read the same mount without a new epoch: the test row is gone. */
            media(0); until(EP5_BOOT_OFF);
            assert(m.stops==2 && m.releases==2 && !m.visible);
            media(1); until(EP5_BOOT_ACTIVE);
            assert(m.starts==3 && m.order[2]==1 && m.publishes==2);
        } else {
            m.mod[0][67]=0;
            until(EP5_BOOT_FAILED);
            assert(m.startup.error==EP5_BOOT_MODULE && !m.publishes && !m.starts);
            /* The loader owns the state machine; this instance stays armed and
             * records the consumed test payload. */
            assert(m.policy.test_consumed==1 && m.policy.state==EP5_UPDATE_CHECK);
            assert(m.policy.abnormal==0 && m.policy.reason==EP5_REASON_NONE);
            media(0); until(EP5_BOOT_OFF);
            media(1); until(EP5_BOOT_ACTIVE);
            assert(m.starts==1 && m.order[0]==1 && m.publishes==1);
        }
    } else if (!strcmp(test,"test_requires_policy")) {
        /* Without an attached policy no test payload row is admitted at all. */
        m.manifest="TEST.E5P";
        until(EP5_BOOT_MISSING);
        assert(!m.starts && !m.publishes && !m.opens==!m.opens);
    } else if (!strcmp(test,"manifest")) {
        const char *bad[]={"../LUT.E5P", "LUT.E5P\nLUT.E5P","LUT.E5P ../A.LUT","LUT.E5P A.LUT extra"};
        for (unsigned i=0;i<sizeof bad/sizeof bad[0];++i) {
            m.manifest=bad[i]; ep5_startup_retry(&m.startup); until(EP5_BOOT_FAILED);
            assert(m.startup.error==EP5_BOOT_MANIFEST && m.opens>0 && !m.reserve_count && !m.publishes);
        }
    } else return 2;
    puts(test); return 0;
}

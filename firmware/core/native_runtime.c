/* SPDX-License-Identifier: GPL-3.0-or-later
 * Profile-specific E-P5 1.8 integration. Only ordinary CPU0 REC_IMAGE ART,
 * pinhole I (I/II in the optional pair profile), full-size 4:3 stills.
 * Other paths, including pinhole III with its stock effect, pass through.
 * No file operations occur in the capture/JPEG callbacks. */
#include "native_api.h"
#include "startup.h"
#include "plugin_config.h"
#include "ep5_rec.h"
#include "boot_policy.h"
#include "photo_mode.h"
#include "dma_guard.h"
#include "camera_ui_service.h"
#include "../camera_ui.h"
#include "../../plugins/lut/lut_plugin.h"

/* One boot-lifetime module staging allocation, separate from the fixed
 * core slot and the plugin execution arena. No allocation during capture. */
#define EP5_CORE_STARTUP_SCRATCH 4096u
typedef char ep5_assert_chunk_covers_scratch[(EP5_STARTUP_CHUNK>=EP5_CORE_STARTUP_SCRATCH)?1:-1];

static const struct ep5_boot_api *boot;
static struct {
    struct ep5_startup startup;
    struct ep5_rec_bridge rec;
    struct ep5_photo_core *published,*reader;
#if EP5_PHOTO_PINHOLE_PAIR
    uint8_t pair_status;
    const uint16_t *warm; /* verified FILEFGND snapshot for consecutive shots */
#endif
    struct ep5_boot_policy policy;
    struct ep5_buf_guard guard;
    uint32_t medium,arena_used,retry,ui_busy;
    uintptr_t frame;
    uint32_t geometry;
    struct {void *handle;uint32_t size,position,medium;} file;
    struct {
        struct ep5_startup_space space;
        uint32_t previous,live;
        struct ep5_lut_plugin_config lut;
        struct {uint32_t bytes,amount;} simple;
        struct ep5_plugin_runtime_config film;
        uint8_t film_payload[EP5_CFG01_FILM_PAYLOAD_BYTES];
    } slots[EP5_STARTUP_LIMIT];
} state;

/* Base-owned cache maintenance. The frozen boot API exposes one stock refresh
 * sequence and no separate invalidate, so every request maps to it and the
 * ordering (fence, invalidate, fence / clean, fence) is what the model proves. */
static void cache_refresh(void *context,uintptr_t address,size_t bytes)
{(void)context;(void)address;(void)bytes;boot->data_sync();}
static void cache_barrier(void *context)
{(void)context;boot->data_sync();}
static const struct ep5_cache_ops cache_ops={cache_refresh,cache_refresh,cache_barrier};

static uint16_t half(const uint8_t *p){return (uint16_t)((unsigned)p[0]|(unsigned)p[1]<<8);}
static uint32_t word(const uint8_t *p)
{return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;}
static void put(uint8_t *p,uint32_t value)
{for(unsigned i=0;i<4;++i)p[i]=(uint8_t)(value>>(8*i));}
static int asset_is_config(const char *name)
{
    unsigned n=0;while(name[n])++n;
    return n>=4 && name[n-4]=='.' && name[n-3]=='C' && name[n-2]=='F' && name[n-1]=='G';
}
/* Includes every live plugin asset, both mapped arena views, and the
 * boot/module scratch regions. Reject wrapped ranges before cache operations. */
static int storage_conflicts(uintptr_t p,size_t bytes)
{
    if(!p || !bytes || bytes-1u>UINTPTR_MAX-p)return 1;
    if(ep5_region_overlap(p,bytes,(uintptr_t)&state,sizeof state) ||
       ep5_region_overlap(p,bytes,(uintptr_t)state.startup.scratch,state.startup.scratch_bytes))return 1;
    for(unsigned i=0;i<EP5_STARTUP_LIMIT;++i)if(state.slots[i].live) {
        const struct ep5_startup_space *space=&state.slots[i].space;
        if(ep5_region_overlap(p,bytes,(uintptr_t)space->arena,space->arena_bytes) ||
           ep5_region_overlap(p,bytes,space->execution_base,space->arena_bytes) ||
           ep5_region_overlap(p,bytes,(uintptr_t)space->asset,space->asset_bytes) ||
           ep5_region_overlap(p,bytes,(uintptr_t)space->scratch,space->scratch_bytes))return 1;
    }
    return 0;
}
static int cpu0(void){return *(volatile const uint32_t *)(uintptr_t)0x8050u==0;}
static void status_context(uint32_t status)
{
    uint8_t *p=(uint8_t *)state.rec.context;
    if(p){p[90]=(uint8_t)status;p[91]=(uint8_t)(status>>8);}
}
static int name_path(char out[40],const char *leaf)
{
    static const char root[]="C:\\EP5MODS\\";
    unsigned i=0,j=0;
    for(;root[i];++i)out[i]=root[i];
    for(;leaf[j]&&j<12;++j)out[i+j]=leaf[j];
    if(leaf[j])return 0;
    out[i+j]=0;return 1;
}
static int file_open(void *ctx,uint32_t medium,const char *name,void **out)
{
    (void)ctx;char path[40];
    if(!cpu0()||!out||state.file.handle||!medium||!name_path(path,name))return -1;
    void *file=boot->open(path,"rb");
    if(!file)return -1; /* NULL cannot prove absence: original errno is ambiguous. */
    int32_t size=-1;
    if(!boot->seek(file,0,1))size=boot->tell(file);
    if(size<0||boot->seek(file,0,2)) {(void)boot->close(file);return -1;}
    state.file.handle=file;state.file.size=(uint32_t)size;state.file.position=0;state.file.medium=medium;
    *out=&state.file;return 1;
}
static int32_t file_read(void *ctx,void *file,uint8_t *out,uint32_t maximum)
{
    (void)ctx;
    if(file!=&state.file||!state.file.handle||!out||!maximum||!cpu0())return -1;
    uint32_t remaining=state.file.size-state.file.position;
    if(!remaining) {
        /* Recheck the native file extent at EOF; a cursor equal to the
         * opening size by itself does not exclude appended bytes. */
        if(boot->tell(state.file.handle)!=(int32_t)state.file.size||
           boot->seek(state.file.handle,0,1)||
           boot->tell(state.file.handle)!=(int32_t)state.file.size)return -1;
        return 0;
    }
    if(maximum>remaining)maximum=remaining;
    int32_t n=boot->read(out,1,maximum,state.file.handle);
    if(n<=0||(uint32_t)n>maximum)return -1;
    state.file.position+=(uint32_t)n;return n;
}
static int file_close(void *ctx,void *file)
{
    (void)ctx;
    if(file!=&state.file||!state.file.handle)return -1;
    void *handle=state.file.handle;state.file.handle=0;
    return boot->close(handle);
}
static int reserve(void *ctx,unsigned slot,const struct ep5_startup_entry *entry,struct ep5_startup_space *out)
{
    (void)ctx;
    if(slot>=EP5_STARTUP_LIMIT||state.slots[slot].live)return 0;
    uint32_t capacity=entry->asset[0]?3072u:1024u;
    uint32_t used=(state.arena_used+31u)&~31u;
    if(used>EP5_ARENA_LIMIT-EP5_ARENA_BASE||capacity>EP5_ARENA_LIMIT-EP5_ARENA_BASE-used)return 0;
    void *asset=0;uint32_t asset_bytes=entry->asset[0]
        ?(asset_is_config(entry->asset)?EP5_CFG01_HEADER_BYTES+EP5_CFG01_FILM_PAYLOAD_BYTES
                                :24u+EP5_LUT33_VALUES*2u):0;
    if(asset_bytes&&(boot->allocate(asset_bytes,&asset)||!asset))return 0;
    if(asset && ((uintptr_t)asset & (asset_is_config(entry->asset)?3u:1u))) {
        boot->release(asset);return 0;
    }
    /* Retired cached plugin data must be written back before a new uncached
     * image replaces it. exec_sync alone is too late for dirty old lines. */
    boot->data_sync();
    out->arena=(uint8_t *)(uintptr_t)(EP5_ARENA_BASE+used+0x40000000u);
    out->execution_base=EP5_ARENA_BASE+used;out->arena_bytes=capacity;
    out->asset=asset;out->asset_bytes=asset_bytes;out->scratch=0;out->scratch_bytes=0;
    state.slots[slot].space=*out;state.slots[slot].previous=state.arena_used;
    state.slots[slot].live=1;state.arena_used=used+capacity;return 1;
}
static void release(void *ctx,unsigned slot,const struct ep5_startup_space *space)
{
    (void)ctx;(void)space;
    if(slot>=EP5_STARTUP_LIMIT||!state.slots[slot].live)return;
    boot->data_sync();
    if(state.slots[slot].space.scratch)boot->release(state.slots[slot].space.scratch);
    if(state.slots[slot].space.asset)boot->release(state.slots[slot].space.asset);
    state.slots[slot].film=(struct ep5_plugin_runtime_config){0};
    for(unsigned i=0;i<EP5_CFG01_FILM_PAYLOAD_BYTES;++i)state.slots[slot].film_payload[i]=0;
    state.arena_used=state.slots[slot].previous;state.slots[slot].live=0;
}
static int bind(void *ctx,unsigned slot,const struct ep5_startup_entry *entry,
                 const struct ep5_startup_asset *asset,struct ep5_startup_space *space,
                 const void **config)
{
    (void)ctx;(void)entry;
    if(slot>=EP5_STARTUP_LIMIT||!state.slots[slot].live||!space||!config)return 0;
    if(asset->kind==EP5_ASSET_LUT && asset->table) {
        state.slots[slot].lut=(struct ep5_lut_plugin_config){sizeof(struct ep5_lut_plugin_config),asset->table,asset->values,256};
        *config=&state.slots[slot].lut;
        return 1;
    }
    if(asset->kind==EP5_ASSET_CONFIG) {
        struct ep5_cfg01_header header;
        const uint8_t *payload=0;
        if(ep5_cfg01_parse(asset->data,asset->bytes,&header,&payload)!=EP5_CORE_OK)return 0;
        void *scratch=0;
        if(header.scratch_bytes) {
            if(boot->allocate(header.scratch_bytes,&scratch)||!scratch)return EP5_CORE_NO_MEMORY;
            if(((uintptr_t)scratch&7u) || storage_conflicts((uintptr_t)scratch,header.scratch_bytes)) {
                boot->release(scratch);return 0;
            }
            for(uint32_t i=0;i<header.scratch_bytes;++i)((uint8_t *)scratch)[i]=0;
        }
        space->scratch=scratch;space->scratch_bytes=header.scratch_bytes;
        /* reserve() only copied the pre-bind space. Keep the guard and
         * release registry in sync with the allocation made here. */
        state.slots[slot].space=*space;
        for(unsigned i=0;i<EP5_CFG01_FILM_PAYLOAD_BYTES;++i)state.slots[slot].film_payload[i]=payload[i];
        state.slots[slot].film.header.bytes=sizeof state.slots[slot].film;
        state.slots[slot].film.header.kind=EP5_CONFIG_KIND_FILM_FX;
        state.slots[slot].film.header.version=EP5_CFG01_VERSION;
        state.slots[slot].film.payload=state.slots[slot].film_payload;
        state.slots[slot].film.scratch=scratch;
        state.slots[slot].film.scratch_bytes=header.scratch_bytes;
        *config=&state.slots[slot].film;
        return 1;
    }
    if(!asset->data && !asset->bytes) {
        state.slots[slot].simple.bytes=sizeof state.slots[slot].simple;
        state.slots[slot].simple.amount=256;*config=&state.slots[slot].simple;
        return 1;
    }
    return 0;
}
static void publish(void *ctx,struct ep5_photo_core *core,uint32_t medium)
{
    (void)ctx;uint32_t psw=boot->lock();
    /* Never arm a frame before the menu has read its configuration. */
    if(core) core->bypass_mask=0xffu;
#if EP5_PHOTO_PINHOLE_PAIR
    state.warm=0;
    state.pair_status=0;
#endif
    state.published=core;state.medium=medium;boot->unlock(psw);
}
static int quiescent(void *ctx,const struct ep5_photo_core *core)
{
    (void)ctx;uint32_t psw=boot->lock();int free=state.reader!=core;boot->unlock(psw);return free;
}
static void leave_reader(void)
{
    uint32_t psw=boot->lock();
#if EP5_PHOTO_PINHOLE_PAIR
    if(state.reader)state.reader->lut_table17=state.warm;
#endif
    state.reader=0;
    boot->unlock(psw);
}

static void report_failure(void)
{
    ep5_boot_policy_fail(&state.policy,ep5_boot_reason_for((uint32_t)state.startup.error));
}
/* FILEFGND snapshots the completed UI step. Match by manifest
 * owner, never by effect registration order. Only resident, verified LUTs
 * participate. A reader freezes this decision through the terminal callback. */
#if EP5_PHOTO_PINHOLE_PAIR
/* U field 4 in EP5UI.STAT. Zero means no completed sync yet. */
enum { PAIR_CONFIG_PENDING=1, PAIR_CONFIG_MISSING, PAIR_CONFIG_INVALID,
       PAIR_OFF, PAIR_LOADING, PAIR_UNAVAILABLE, PAIR_READY };
#endif
static void sync_photo_menu(const struct ep5_ui_activation *a)
{
    struct ep5_photo_core *core=&state.startup.core;
    struct ep5_camera_ui *ui=a->ctx;
    struct ep5_camera_choice choice;
    uint8_t bypass=0xffu, lut=0;
    uint16_t amount=0;
    const uint16_t *table=0;
#if EP5_PHOTO_PINHOLE_PAIR
    unsigned status=ui && ui->cfg_state==EP5_UI_CFG_FAILED ?
        PAIR_CONFIG_INVALID : PAIR_CONFIG_PENDING;
#endif
    if(ui && a->ops && a->ops->effect_allowed && a->ops->capture &&
       a->mount && a->mount==ui->mount && ui->cfg_seq &&
       ui->cfg_state!=EP5_UI_CFG_LOADING && ui->cfg_state!=EP5_UI_CFG_FAILED) {
        int chosen=a->ops->capture(a->ctx,a->mount,&choice);
#if EP5_PHOTO_PINHOLE_PAIR
        /* One LUT module only. The startup asset is Silver and the normal
         * card preloader supplies Warm. Reject stale/custom pairings. */
        const struct ep5_startup_asset *seed=&state.startup.slots[0].asset;
        chosen=chosen && state.startup.count==1 && core->count==1 &&
            seed->kind==EP5_ASSET_LUT && seed->values==EP5_LUT_VALUES &&
            seed->number==2 && seed->crc==0x4073bcebu &&
            choice.bank==1 && choice.look.number==1 && choice.look.look_crc==0x3a82b352u &&
            choice.look.picture_mode==100 && choice.look.variant==1 && ui->cfg.lut_slot==1;
        if(ui->cfg_state==EP5_UI_CFG_IDLE) status=PAIR_CONFIG_MISSING;
        else if(ui->cfg.master_off || !(ui->cfg.plugin_mask&1u) || !ui->cfg.lut_amount_q8)
            status=PAIR_OFF;
        else if(!chosen) status=PAIR_CONFIG_INVALID;
        else status=ui->preload.status==EP5_LUT_JOB_BUSY ? PAIR_LOADING : PAIR_UNAVAILABLE;
        chosen=chosen && (status==PAIR_LOADING || status==PAIR_UNAVAILABLE);
#endif
        int enabled_lut=0,disabled_lut=0;
        if(chosen && choice.mount==a->mount && choice.bank && choice.bank<=EP5_LUT_BANK_COUNT &&
           choice.look.number && choice.look.number<=16 && choice.look.amount_q8<=256)
            amount=choice.look.amount_q8;
        for(unsigned i=0;i<state.startup.count;++i) {
            const struct ep5_startup_slot *slot=&state.startup.slots[i];
            const struct ep5_startup_asset *asset=&slot->asset;
            if(!a->ops->effect_allowed(a->ctx,i)) {
                if(asset->kind==EP5_ASSET_LUT)disabled_lut=1;
                continue;
            }
            if(asset->kind==EP5_ASSET_LUT)enabled_lut=1;
            for(unsigned k=0;k<core->count;++k) {
                if(core->slots[k].owner!=slot->module.env.owner)continue;
                if(asset->kind==EP5_ASSET_LUT) {
                    if(lut || !amount) continue;
                    int dynamic=core->slots[k].effect.flags&EP5_EFFECT_LUT_AMOUNT;
                    if(dynamic && ui->cache.active) {
                        const struct ep5_lut_job *j=&ui->preload;
                        if(j->status!=EP5_LUT_JOB_APPLY || ui->preload_bank!=choice.bank ||
                           j->picture_mode!=choice.look.picture_mode || j->variant!=choice.look.variant ||
                           j->result.number!=choice.look.number || j->result.look_crc!=choice.look.look_crc ||
                           j->result.values!=EP5_LUT_VALUES || j->result.table!=ui->cache.active)
                            continue;
                        table=j->result.table;
                    } else if(asset->number!=choice.look.number || asset->crc!=choice.look.look_crc ||
                              (amount!=256 && !dynamic)) continue;
                    lut=(uint8_t)(1u<<k);
                }
                bypass&=(uint8_t)~(1u<<k);
            }
        }
        /* A missing, pending or rejected selection must not arm a different
         * effect and thereby replace the stock ART request. Explicitly
         * disabling the LUT plugin still permits independent effects. */
        if((chosen || ui->cfg.lut_slot) && !lut && (enabled_lut || !disabled_lut))
            bypass=0xffu;
    }
    uint32_t psw=boot->lock();
    if(state.published==core && !state.reader && core->phase==EP5_PHOTO_IDLE &&
       state.medium==a->mount) {
        core->bypass_mask=bypass;
        core->lut_mask=lut;
        core->lut_amount_q8=amount;
        core->lut_table17=table;
#if EP5_PHOTO_PINHOLE_PAIR
        state.warm=table;
        state.pair_status=table && lut==1 ? PAIR_READY : status;
#else
        if(ui) ui->active_slot=table && lut && choice.bank==1 ? ui->cfg.lut_slot : 0;
#endif
    }
    boot->unlock(psw);
}

/* W12 Stage1 call point (ep5_native_ops.ui_tick). The service is published when
 * this core is entered, so it is live before the first card operation; the UI
 * starts only once the startup registry is active and no capture is in flight,
 * and every card access it needs happens here on the FILEFGND task. */
static uint32_t ui_tick(struct ep5_ui_activation *activation)
{
    if(!cpu0()||!ep5_boot_policy_addons(&state.policy))return 0;
    if(state.startup.phase!=EP5_BOOT_ACTIVE) {
        uint32_t published=ep5_ui_service_state.published?EP5_UI_STATUS_PUBLISHED:0;
        if(activation)activation->flags=published;
        return published;
    }
    uint32_t psw=boot->lock();
    if(state.reader || state.ui_busy) { boot->unlock(psw); return 0; }
    state.ui_busy=1;
    boot->unlock(psw);
    uint32_t flags=ep5_camera_ui_service_tick(&state.startup.core,state.medium,
                                              state.startup.count,activation);
    if(activation && activation->ops && activation->ctx && activation->mount==ep5_ui_service_state.mount) {
#if EP5_PHOTO_PINHOLE_PAIR
        /* Report the last completed publication, never an in-progress job. */
        activation->flags|=(uint32_t)state.pair_status<<8;
#endif
        struct ep5_camera_ui *ui=activation->ctx;
        /* A 17-grid startup file leaves room for two disjoint tables inside
         * the existing 33-grid allocation. Never overwrite the pinned asset. */
        for(unsigned i=0;!ui->cache.active && i<state.startup.count;++i) {
            struct ep5_startup_slot *slot=&state.startup.slots[i];
            if(slot->asset.kind!=EP5_ASSET_LUT || slot->asset.values!=EP5_LUT_VALUES ||
               slot->space.asset_bytes<24u+6u*EP5_LUT_VALUES) continue;
            ui->cache.active=(uint16_t *)(slot->space.asset+24)+EP5_LUT_VALUES;
            ui->cache.staging=ui->cache.active+EP5_LUT_VALUES;
            ui->cache.capacity_bytes=2u*EP5_LUT_VALUES;
        }
    } else if(activation) activation->ops=0;
    return flags;
}
static void file_tick(void)
{
    if(!cpu0())return;
    /* Stage1 calls file_tick immediately after the UI owner step. Publish
     * the result before releasing the file task lease to the frame producer. */
    if(state.ui_busy) {
        struct ep5_ui_activation a={0};
        a.mount=ep5_ui_service_state.mount;
        a.ops=ep5_camera_ui_service_ops();
        a.ctx=ep5_camera_ui_service_context();
        sync_photo_menu(&a);
        uint32_t psw=boot->lock();
        state.ui_busy=0;
        boot->unlock(psw);
    }
    /* A stock hold (bad card, open breaker) performs no file I/O at all and keeps
     * every hook on the original firmware path. Note that the entry/reset gate
     * above only acts once the platform calls ep5_core_boot_notice(); the shipped
     * image has no production caller yet (docs/EP5_BOOT_POLICY.md section 3). */
    if(!ep5_boot_policy_addons(&state.policy))return;
    if(state.startup.phase==EP5_BOOT_FAILED||state.startup.phase==EP5_BOOT_MISSING) {
        if(++state.retry==256) {
            state.retry=0;
            if(state.startup.phase==EP5_BOOT_FAILED) {
                report_failure();
                /* The breaker counts attempts, not ticks: after the limit the
                 * startup is never retried again in this boot session. */
                if(!ep5_boot_policy_rearm(&state.policy))return;
            }
            ep5_startup_retry(&state.startup);
        }
    }
    (void)ep5_startup_tick(&state.startup);
    /* A published, healthy registry clears the streak for this boot session. Stage1
     * owns the full boot state machine; the core records health and the streak. */
    if(state.startup.phase==EP5_BOOT_ACTIVE)ep5_boot_policy_healthy(&state.policy);
}

/* Last reversible point: ep5_rec_begin changes the borrowed request on
 * success, then before_send changes the factory packet. Do not attempt
 * to reconstruct either after the producer has taken ownership. */
static int reserve_photo(struct ep5_photo_core *core,uintptr_t context,uint8_t *request)
{
    if(state.guard.state!=EP5_BUF_FREE || !core->count || core->count>EP5_PHOTO_MAX_EFFECTS ||
       !(~core->bypass_mask & ((1u<<core->count)-1u)))return 0;
    if(core->lut_mask) {
        if(!core->lut_amount_q8 || core->lut_amount_q8>256 ||
           (core->lut_mask & (core->lut_mask-1u)) || (core->lut_mask & core->bypass_mask) ||
           core->lut_mask>=(1u<<core->count))return 0;
        if(core->lut_table17) {
            /* The only legal dynamic tables are the two complete 17-grid
             * buffers behind a live immutable seed. Never follow a stray pointer. */
            unsigned i;
            for(i=0;i<EP5_STARTUP_LIMIT;++i) {
                const struct ep5_startup_space *s=&state.slots[i].space;
                if(!state.slots[i].live || !s->asset || s->asset_bytes<24u+6u*EP5_LUT_VALUES ||
                   state.startup.slots[i].asset.kind!=EP5_ASSET_LUT ||
                   state.startup.slots[i].asset.values!=EP5_LUT_VALUES)continue;
                const uint16_t *first=(const uint16_t *)(s->asset+24)+EP5_LUT_VALUES;
                if(core->lut_table17==first || core->lut_table17==first+EP5_LUT_VALUES)break;
            }
            if(i==EP5_STARTUP_LIMIT)return 0;
        }
    }
    return ep5_rec_begin(&state.rec,core,context,request,16,4608,3456)==EP5_CORE_OK;
}

#if EP5_PHOTO_PINHOLE_PAIR
/* docs/T2_NATIVE_PATHS.md:9-10 and tests/test_native_film_route.py.
 * Same stock pinhole family only. Never infer a variant from a GUI row.
 * Called with the reader lease held. No I/O or lookup during exposure. */
static int reserve_pair(struct ep5_photo_core *core,uintptr_t context,uint8_t *request,
                        uint16_t mode,const uint8_t *settings)
{
    if(settings[17471]!=105 ||
       !((mode==73 && settings[18147]==1) || (mode==106 && settings[18147]==2)) ||
       core->lut_mask!=1 || !state.warm || core->lut_table17!=state.warm)
        return 0;
    /* Validate the resident cache and reserve the request first. A null
     * override selects the plugin's immutable seed until leave_reader(). */
    if(!reserve_photo(core,context,request))return 0;
    if(mode==106)core->lut_table17=0;
    return 1;
}
#endif

static void before_send(uint8_t *packet,const uint8_t *context,uint8_t request[16],const uint8_t *frame)
{
    if(!cpu0()||!packet||!context||!request||!frame||state.rec.phase!=EP5_REC_IDLE||
       (uintptr_t)packet!=EP5_REC_PACKET||(uintptr_t)request!=(uintptr_t)frame+4u||
       (uintptr_t)context!=(uintptr_t)frame+60u||
       word(frame+44)!=0x7e3f242fu||half(frame+44+104)!=0x1001u||
       half(frame+44+166)!=0||half(frame+44+128)!=1||
       half(packet)!=1||half(packet+2)!=3||half(packet+4)||
#if EP5_PHOTO_PINHOLE_PAIR
       (half(packet+6)!=73 && half(packet+6)!=106)||
#else
       ep5_photo_carrier_for(half(packet+6))!=EP5_CARRIER_ART_PINHOLE_I||
#endif
       word(packet+76)||packet[96]!=1||packet[157])return;
    const uint8_t *settings=(const uint8_t *)(uintptr_t)word(context+84);
    if(!settings||half(settings+17442))return;
    uint32_t psw=boot->lock();
    struct ep5_photo_core *core=state.published;
    if(core&&!state.reader&&!state.ui_busy)state.reader=core;else core=0;
    boot->unlock(psw);
    if(!core)return;
#if EP5_PHOTO_PINHOLE_PAIR
    if(!reserve_pair(core,(uintptr_t)context,request,half(packet+6),settings)) {
#else
    if(!reserve_photo(core,(uintptr_t)context,request)) {
#endif
        leave_reader();return;
    }
    packet[6]=packet[7]=0;
    for(unsigned i=80;i<=91;++i)packet[i]=0;
    state.frame=0;state.geometry=0;
    /* The factory ART controller on the same core borrows request; make the
     * updated packet and wire tag visible before its queue sees that pointer. */
    boot->data_sync();
}
static int32_t wait_reply(const uint8_t *context,uint8_t reply[12])
{
    if(state.rec.context!=(uintptr_t)context||state.rec.phase==EP5_REC_IDLE)return EP5_NATIVE_WAIT_PASSTHROUGH;
    if(ep5_rec_terminal(&state.rec,(uintptr_t)context))return (int32_t)state.rec.status;
    uint8_t raw[EP5_REC_REPLY_CAPACITY];
    for(;;) {
        int32_t count=boot->receive(raw);
        int result=ep5_rec_reply(&state.rec,(uintptr_t)context,raw,count);
        if(result==EP5_CORE_OK||result==EP5_CORE_FAILED) {
            if(reply)for(unsigned i=0;i<12;++i)reply[i]=raw[i];
            if(result==EP5_CORE_OK) {
                state.frame=*(volatile const uint32_t *)(uintptr_t)0x605f455cu;
                state.geometry=*(volatile const uint32_t *)(uintptr_t)0x605f4560u;
                if(!state.frame||state.geometry!=(4608u|(3456u<<16))) {
                    ep5_core_photo_terminated(state.rec.core,state.rec.token);
                    state.rec.phase=EP5_REC_FAILED;state.rec.status=EP5_REC_IO_ERROR;
                }
            }
            if(state.rec.status)status_context(state.rec.status);
            return (int32_t)state.rec.status;
        }
        /* This is the original REC_IMAGE owner's ordinary still interval;
         * 3D/ISEQ call sites are excluded before any packet is changed. Keep
         * the original request's stack frame until this producer terminates.
         * A transport error never grants permission to free that stack/frame. */
        if(count<0)(void)boot->yield();
    }
}
static uint32_t sent(uint32_t status)
{
    if(state.rec.phase!=EP5_REC_RESERVED)return status;
    int result=ep5_rec_sent(&state.rec,status);
    if(result==EP5_CORE_BUSY)return (uint32_t)wait_reply((const uint8_t *)state.rec.context,0);
    if(result==EP5_CORE_FAILED)status_context(status);
    return status;
}

struct frame_view {const uint8_t *request;uint32_t modified;};
static int claim(void *ctx,uint32_t token,struct ep5_image *image,unsigned *encoding)
{
    struct frame_view *view=ctx;const uint8_t *request=view->request;
    if(token!=state.rec.token||word(request)!=state.frame)return 0;
    /* FREE -> DMA_WRITE -> READY -> CPU_READ. The producer already completed, so
     * the base fences and invalidates before any pixel is read; the state machine
     * refuses the claim when a cache line, the capacity or a scratch region is
     * unsafe. A refused claim never reaches a plugin or an encoder, and it ends
     * that shot with EP5_REC_IO_ERROR (0x9a06): it does not silently fall back to
     * a stock submission (firmware/core/ep5_rec.c). */
    /* Refuse an overlap before DMA_WRITE. Calling cpu_done directly after
     * dma_done would leave a rejected frame in READY, not FREE. */
    const size_t capacity=(size_t)4608u*3456u*2u;
    if(state.guard.state!=EP5_BUF_FREE || storage_conflicts(state.frame,capacity) ||
       !ep5_buf_dma_begin(&state.guard,&cache_ops,0,state.frame,capacity,9216u,
                          4608u,3456u,EP5_CACHE_LINE_DEFAULT))return 0;
    if(!ep5_buf_dma_done(&state.guard)||!ep5_buf_cpu_begin(&state.guard))return 0;
    image->data=(uint8_t *)state.frame;image->width=4608;image->height=3456;image->stride=9216;
    image->capacity=(size_t)4608*3456*2;*encoding=EP5_BT601_FULL_YUYV;
    return 1;
}
static int submit(void *ctx,uint32_t token,int modified)
{
    (void)token;
    /* CPU_READ -> FREE cleans first (when the CPU wrote) and then fences, so the
     * encoder never sees a dirty line. */
    if(!ep5_buf_cpu_done(&state.guard,modified))return 0;
    ((struct frame_view *)ctx)->modified=(uint32_t)modified;return 1;
}
static void discard(void *ctx,uint32_t token)
{
    (void)ctx;(void)token;
    /* The CPU may have written: clean before dropping ownership, then leave the
     * original REC release to free the YC allocation. */
    if(state.guard.state==EP5_BUF_CPU_READ)(void)ep5_buf_cpu_done(&state.guard,1);
}
static uint32_t before_jpeg(const uint8_t *request,const uint8_t *context)
{
    if(!cpu0()||!request||state.rec.context!=(uintptr_t)context||word(request)!=state.frame)return 0;
    if(state.rec.phase==EP5_REC_FAILED)return state.rec.status;
    if(state.rec.phase!=EP5_REC_READY)return 0;
    /* Thumbnail and alternate-aspect requests cannot steal the main frame. */
    if(word(request+4)!=state.geometry||word(request+8)!=state.geometry)return 0;
    struct frame_view view={request,0};
    const struct ep5_frame_backend backend={&view,claim,submit,discard};
    int result=ep5_rec_render(&state.rec,(uintptr_t)context,&backend);
    if(result==EP5_CORE_OK||result==EP5_CORE_STYLED)return 0;
    status_context(EP5_REC_IO_ERROR);return EP5_REC_IO_ERROR;
}
static uint32_t before_release(void)
{
    if(state.rec.phase==EP5_REC_IDLE)return 0;
    return ep5_rec_terminal(&state.rec,state.rec.context)?0:EP5_REC_IO_ERROR;
}
static void released(void)
{
    if(state.rec.phase!=EP5_REC_IDLE && ep5_rec_release(&state.rec,state.rec.context)==EP5_CORE_OK) {
        state.frame=0;state.geometry=0;leave_reader();
    }
}
static void list(uint8_t *body)
{
    uintptr_t a=(uintptr_t)body;
    /* The waiting ART task may consume the borrowed request before the send
     * routine returns to REC. Registration must accept that legal ordering. */
    if((state.rec.phase!=EP5_REC_RESERVED&&state.rec.phase!=EP5_REC_WAITING)||
       a<0x605f57ecu||a>0x605f57ecu+7u*84u||
       (a-0x605f57ecu)%84u||word(body)!=EP5_REC_QUEUE||word(body+4)!=state.rec.wire_tag||
       word(body+8)!=EP5_REC_PACKET||word(body+52)!=0x7e40cbb1u||
       word(body+60)||word(body+68)||word(body+76))return;
    put(body+60,(uint32_t)(uintptr_t)boot->neutral_finish);body[56]=1;
}
static uint32_t caller_status(uint8_t *context,uint32_t status)
{
    (void)status;
    if(state.rec.context==(uintptr_t)context&&state.rec.phase==EP5_REC_FAILED) {
        status_context(state.rec.status);return state.rec.status;
    }
    return 0;
}
static const struct ep5_native_ops ops={sizeof ops,EP5_BOOT_ABI,file_tick,before_send,sent,wait_reply,
    before_jpeg,before_release,released,list,caller_status,ui_tick};

__attribute__((section(".text.entry")))
const struct ep5_native_ops *ep5_core_start(const struct ep5_boot_api *api)
{
    if(!api||api->bytes!=sizeof *api||api->abi!=EP5_BOOT_ABI||api->profile!=EP5_PROFILE_E108_18||
       !api->open||!api->read||!api->write||!api->close||!api->seek||!api->tell||!api->allocate||!api->release||
       !api->lock||!api->unlock||!api->exec_sync||!api->data_sync||!api->receive||!api->yield||!api->neutral_finish||!cpu0())return 0;
    boot=api;
    /* W12: publish the additive camera-UI service before anything else can use
     * the core. A malformed object (wrong v1 bytes/abi, missing capability or a
     * missing service entry) makes the core refuse to start, so a broken build
     * can never silently drop back to the v1-only surface. */
    if(!ep5_camera_ui_service_publish(api,EP5_UI_CTX,
        (ep5_ui_entry_fn)(uintptr_t)EP5_UI_BASE))return 0;
    const struct ep5_startup_platform p={0,file_open,file_read,file_close,reserve,release,bind,
                                        api->exec_sync,publish,quiescent};
    void *scratch=0;
    if(api->allocate(EP5_CORE_STARTUP_SCRATCH,&scratch)||!scratch)return 0;
    if(ep5_startup_init(&state.startup,&p,scratch,EP5_CORE_STARTUP_SCRATCH)) {
        api->release(scratch);return 0;
    }
    ep5_startup_policy(&state.startup,&state.policy);
    /* The core-level instance enforces the load/health/streak rules and the
     * one-shot test payload; Stage1 already enforced the update-entry and
     * watchdog holds before it loaded this core. */
    if(!ep5_boot_policy_open(&state.policy,1,0)){api->release(scratch);return 0;}
    ep5_startup_media(&state.startup,1);
    return &ops;
}

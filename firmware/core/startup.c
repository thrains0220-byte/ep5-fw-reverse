/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "startup.h"

static int overlap(const void *left, size_t n, const void *right, size_t m)
{
    uintptr_t a=(uintptr_t)left, b=(uintptr_t)right;
    if (!n || !m) return 0;
    if (n-1 > UINTPTR_MAX-a || m-1 > UINTPTR_MAX-b) return 1;
    return a <= b+(m-1) && b <= a+(n-1);
}

static int name(const uint8_t *s, size_t n, const char *ext, char out[13])
{
    if (n < 5 || n > 12 || s[n-4] != '.') return 0;
    for (size_t i=0; i<n-4; ++i)
        if (!((s[i]>='A' && s[i]<='Z') || (s[i]>='0' && s[i]<='9') ||
              s[i]=='_' || s[i]=='-')) return 0;
    for (unsigned i=0; i<3; ++i) if (s[n-3+i] != (uint8_t)ext[i]) return 0;
    for (size_t i=0; i<n; ++i) out[i]=(char)s[i];
    out[n]=0;
    return 1;
}

static int same_name(const char *a, const char *b)
{
    while (*a && *a == *b) { ++a; ++b; }
    return *a == *b;
}

static int parse(struct ep5_startup *s)
{
    size_t pos=0;
    s->count=0;
    while (pos<s->used) {
        size_t begin=pos;
        while (pos<s->used && s->list[pos]!='\n') ++pos;
        size_t end=pos;
        if (pos<s->used) {
            ++pos;
            if (end>begin && s->list[end-1]=='\r') --end;
        }
        if (begin==end) continue;
        if (s->count==EP5_STARTUP_LIMIT) return 0;
        struct ep5_startup_entry *entry=&s->entries[s->count];
        size_t split=begin;
        while (split<end && s->list[split]!=' ' && s->list[split]!='\t') ++split;
        if (!name(s->list+begin,split-begin,"E5P",entry->module)) return 0;
        for (unsigned i=0; i<s->count; ++i)
            if (same_name(entry->module,s->entries[i].module)) return 0;
        entry->asset[0]=0;
        if (split<end) {
            while (split<end && (s->list[split]==' ' || s->list[split]=='\t')) ++split;
            if (!name(s->list+split,end-split,"LUT",entry->asset) &&
                !name(s->list+split,end-split,"CFG",entry->asset)) return 0;
        }
        /* One-shot test payload. The row is still parsed with the frozen
         * grammar; the policy decides whether it participates. Once consumed
         * for this mount, the row is dropped so the next attempt loads the
         * formal payload, or nothing at all (stock) when no row remains. */
        if (same_name(entry->module,EP5_BOOT_TEST_MODULE) &&
            !ep5_boot_policy_test_once(s->policy)) continue;
        ++s->count;
    }
    return 1;
}

static int valid_asset(struct ep5_startup *s, struct ep5_startup_slot *slot)
{
    static const uint8_t lut_magic[]="EP5LUT01";
    static const uint8_t cfg_magic[]="EP5CFG01";
    const uint8_t *p=slot->space.asset;
    if (!p || s->used<8) return EP5_CORE_INVALID;
    int is_lut=1, is_cfg=1;
    for (unsigned i=0;i<8u;++i) {
        if (p[i]!=lut_magic[i]) is_lut=0;
        if (p[i]!=cfg_magic[i]) is_cfg=0;
    }
    if (is_lut) {
        if (s->used<24 || ((uintptr_t)p&1u)) return EP5_CORE_INVALID;
        uint32_t values=p[8]==17 ? EP5_LUT_VALUES : p[8]==33 ? EP5_LUT33_VALUES : 0;
        uint32_t number=ep5_le32(p+12);
        if (!values || p[9] || p[10]!=1 || p[11] || !number || number>16 ||
            s->used!=24u+values*2u || ep5_le32(p+16)!=values*2u ||
            ep5_le32(p+20)!=~s->crc) return EP5_CORE_INVALID;
        slot->asset.data=p; slot->asset.bytes=s->used;
        slot->asset.kind=EP5_ASSET_LUT; slot->asset.crc=~s->crc;
        slot->asset.table=(const uint16_t *)(p+24);
        slot->asset.values=values; slot->asset.number=number;
        return EP5_CORE_OK;
    }
    if (is_cfg) {
        struct ep5_cfg01_header header;
        const uint8_t *payload=0;
        int result=ep5_cfg01_parse(p,s->used,&header,&payload);
        if (result!=EP5_CORE_OK) return result;
        (void)payload;
        slot->asset.data=p; slot->asset.bytes=s->used;
        slot->asset.kind=EP5_ASSET_CONFIG; slot->asset.crc=header.payload_crc32;
        slot->asset.table=0; slot->asset.values=0; slot->asset.number=0;
        return EP5_CORE_OK;
    }
    return EP5_CORE_INVALID;
}

/* Acquired regions remain private even before module_start. The same
 * writable and executable alias is normal for a region; other slots' code,
 * data and asset storage must remain independent, also during rollback. */
static int intersects_slot(const void *p, size_t n, const struct ep5_startup_space *space)
{
    return overlap(p,n,space->arena,space->arena_bytes) ||
           overlap(p,n,(const void *)(uintptr_t)space->execution_base,space->arena_bytes) ||
           overlap(p,n,space->asset,space->asset_bytes) ||
           overlap(p,n,space->scratch,space->scratch_bytes);
}

static int config_asset(const char *name)
{
    size_t n=0;
    while (name[n]) ++n;
    return n>=4 && name[n-4]=='.' && name[n-3]=='C' &&
           name[n-2]=='F' && name[n-1]=='G';
}

static int valid_space(const struct ep5_startup *s, unsigned index)
{
    const struct ep5_startup_space *slot=&s->slots[index].space;
    const void *exec=(const void *)(uintptr_t)slot->execution_base;
    if (!slot->arena || !slot->arena_bytes || !slot->execution_base || (slot->execution_base&3u) ||
        slot->arena_bytes-1u>UINT32_MAX-slot->execution_base ||
        (!slot->asset && slot->asset_bytes) || (!slot->scratch && slot->scratch_bytes) ||
        (slot->scratch && ((uintptr_t)slot->scratch&7u)) ||
        (s->entries[index].asset[0] &&
         (!slot->asset || slot->asset_bytes<(config_asset(s->entries[index].asset)?36u:24u) ||
          ((uintptr_t)slot->asset & (config_asset(s->entries[index].asset)?3u:1u)))) ||
        overlap(slot->arena,slot->arena_bytes,slot->asset,slot->asset_bytes) ||
        overlap(slot->arena,slot->arena_bytes,slot->scratch,slot->scratch_bytes) ||
        overlap(exec,slot->arena_bytes,slot->asset,slot->asset_bytes) ||
        overlap(exec,slot->arena_bytes,slot->scratch,slot->scratch_bytes) ||
        overlap(slot->asset,slot->asset_bytes,slot->scratch,slot->scratch_bytes) ||
        intersects_slot(s,sizeof *s,slot) || intersects_slot(s->scratch,s->scratch_bytes,slot)) return 0;
    for (unsigned i=0; i<index; ++i) {
        const struct ep5_startup_space *other=&s->slots[i].space;
        if (intersects_slot(slot->arena,slot->arena_bytes,other) ||
            intersects_slot(exec,slot->arena_bytes,other) ||
            intersects_slot(slot->asset,slot->asset_bytes,other) ||
            intersects_slot(slot->scratch,slot->scratch_bytes,other)) return 0;
    }
    return 1;
}

static int valid_config(const struct ep5_startup *s, unsigned index)
{
    const struct ep5_startup_slot *slot=&s->slots[index];
    size_t bytes=0;
    if (!ep5_config_bytes(slot->config,&bytes)) return 0;
    if (overlap(slot->config,bytes,s,sizeof *s) ||
        overlap(slot->config,bytes,&s->platform,sizeof s->platform) ||
        overlap(slot->config,bytes,s->scratch,s->scratch_bytes)) return 0;
    for (unsigned i=0;i<=index;++i)
        if (intersects_slot(slot->config,bytes,&s->slots[i].space)) return 0;
    return 1;
}

/* Post-load health check. The registry is only published when every reserved
 * slot is an active module with a non-zero owner, its own arena and an aligned
 * execution base, and every registered effect belongs to one of those slots.
 * Slot-to-slot owner uniqueness is NOT checked here (the manager issues a fresh
 * owner per start); this only rejects half-loaded or cross-linked registries
 * before any pixel exists. */
static int healthy(const struct ep5_startup *s)
{
    if (!s->count || s->reserved != s->count || !s->core.count) return 0;
    for (unsigned i=0; i<s->reserved; ++i) {
        const struct ep5_startup_slot *slot=&s->slots[i];
        if (slot->module.state!=EP5_MODULE_ACTIVE || !slot->module.env.owner ||
            slot->module.memory!=slot->space.arena ||
            slot->module.load_info.memory_bytes>slot->space.arena_bytes ||
            (slot->space.execution_base&3u)) return 0;
    }
    /* Every registered effect must belong to a live slot: a partial or
     * cross-linked registry is not published. */
    for (uint32_t k=0; k<s->core.count; ++k) {
        uint32_t owned=0;
        for (unsigned i=0; i<s->reserved; ++i)
            if (s->slots[i].module.env.owner==s->core.slots[k].owner) { owned=1; break; }
        if (!owned) return 0;
    }
    return 1;
}

int ep5_startup_init(struct ep5_startup *s, const struct ep5_startup_platform *p,
                     uint8_t *scratch, size_t bytes)
{
    if (!s || !p || !scratch || bytes<EP5_PLUGIN_HEADER_BYTES || !p->open || !p->read || !p->close ||
        !p->reserve || !p->release || !p->bind || !p->exec_sync || !p->publish || !p->quiescent ||
        overlap(s,sizeof *s,scratch,bytes) || overlap(s,sizeof *s,p,sizeof *p) ||
        overlap(p,sizeof *p,scratch,bytes)) return EP5_CORE_INVALID;
    /* Avoid a large automatic zero-initialized aggregate on the file task stack. */
    uint8_t *memory=(uint8_t *)s;
    for (size_t i=0; i<sizeof *s; ++i) memory[i]=0;
    s->platform=*p; s->scratch=scratch; s->scratch_bytes=bytes;
    return EP5_CORE_OK;
}

void ep5_startup_policy(struct ep5_startup *s, struct ep5_boot_policy *policy)
{
    if (s) s->policy=policy;
}

static void start_epoch(struct ep5_startup *s)
{
    s->working_medium=s->desired_medium;
    s->count=0; s->used=0; s->retire_result=EP5_CORE_OK;
    s->phase=s->working_medium ? EP5_BOOT_OPEN_LIST : EP5_BOOT_OFF;
}

void ep5_startup_media(struct ep5_startup *s, uint32_t medium)
{
    if (!s || s->desired_medium==medium) return;
    s->desired_medium=medium; s->error=EP5_BOOT_NO_ERROR;
    if (s->phase==EP5_BOOT_ACTIVE) {
        s->drain=1;
        s->platform.publish(s->platform.ctx,NULL,0);
    }
    if (s->file || s->reserved || s->drain) s->phase=EP5_BOOT_RETIRE;
    else start_epoch(s);
}

void ep5_startup_retry(struct ep5_startup *s)
{
    if (s && (s->phase==EP5_BOOT_FAILED || s->phase==EP5_BOOT_MISSING)) {
        s->error=EP5_BOOT_NO_ERROR; start_epoch(s);
    }
}

static void fail(struct ep5_startup *s, enum ep5_startup_error error)
{
    s->error=error; s->phase=EP5_BOOT_RETIRE;
}

static void retire(struct ep5_startup *s)
{
    const struct ep5_startup_platform *p=&s->platform;
    if (s->file) {
        int result=p->close(p->ctx,s->file);
        s->file=NULL;
        if (result && s->working_medium==s->desired_medium && !s->error) s->error=EP5_BOOT_IO;
        return;
    }
    if (s->drain) {
        if (p->quiescent(p->ctx,&s->core)==1 && s->core.phase==EP5_PHOTO_IDLE) {
            s->drain=0; s->retire_result=EP5_CORE_OK;
        } else s->retire_result=EP5_CORE_BUSY;
        return;
    }
    if (s->reserved) {
        unsigned i=s->reserved-1u;
        struct ep5_startup_slot *slot=&s->slots[i];
        if (slot->module.state!=EP5_MODULE_EMPTY) {
            s->retire_result=ep5_module_stop(&slot->module);
            return;
        }
        p->release(p->ctx,i,&slot->space);
        *slot=(struct ep5_startup_slot){0}; --s->reserved;
        return;
    }
    if (s->error) s->phase=EP5_BOOT_FAILED;
    else start_epoch(s);
}

static void open_file(struct ep5_startup *s, const char *filename)
{
    void *handle=NULL;
    int result=s->platform.open(s->platform.ctx,s->working_medium,filename,&handle);
    if (result==0 && s->phase==EP5_BOOT_OPEN_LIST) { s->phase=EP5_BOOT_MISSING; return; }
    if (result!=1 || !handle) { fail(s,EP5_BOOT_IO); return; }
    s->file=handle; s->used=0; s->crc=0xffffffffu;
    if (s->phase==EP5_BOOT_OPEN_LIST) s->phase=EP5_BOOT_READ_LIST;
    else if (s->phase==EP5_BOOT_OPEN_ASSET) s->phase=EP5_BOOT_READ_ASSET;
    else s->phase=EP5_BOOT_READ_MODULE;
}

static void read_file(struct ep5_startup *s, uint8_t *buffer, size_t capacity,
                      enum ep5_startup_phase closed)
{
    uint8_t overflow;
    size_t room=capacity-s->used;
    uint32_t count=room>EP5_STARTUP_CHUNK ? EP5_STARTUP_CHUNK : (uint32_t)room;
    int32_t n=s->platform.read(s->platform.ctx,s->file,room ? buffer+s->used : &overflow,room ? count : 1u);
    if (!n) { s->phase=closed; return; }
    if (n<0 || !room || (uint32_t)n>count) { fail(s,EP5_BOOT_IO); return; }
    size_t next=s->used+(size_t)n;
    if (s->phase==EP5_BOOT_READ_ASSET && next>24) {
        size_t begin=s->used>24 ? s->used : 24;
        s->crc=ep5_crc32_update(s->crc,buffer+begin,next-begin);
    }
    s->used=next;
}

static int close_file(struct ep5_startup *s)
{
    int result=s->platform.close(s->platform.ctx,s->file);
    s->file=NULL;
    if (result) { fail(s,EP5_BOOT_IO); return 0; }
    return 1;
}

enum ep5_startup_phase ep5_startup_tick(struct ep5_startup *s)
{
    if (!s) return EP5_BOOT_FAILED;
    const struct ep5_startup_platform *p=&s->platform;
    unsigned index=s->reserved ? s->reserved-1u : 0;
    struct ep5_startup_slot *slot=&s->slots[index];
    const struct ep5_startup_entry *entry=&s->entries[index];
    switch (s->phase) {
    case EP5_BOOT_OPEN_LIST: open_file(s,"LIST.TXT"); break;
    case EP5_BOOT_READ_LIST: read_file(s,s->list,sizeof s->list,EP5_BOOT_CLOSE_LIST); break;
    case EP5_BOOT_CLOSE_LIST: if (close_file(s)) s->phase=EP5_BOOT_PARSE; break;
    case EP5_BOOT_PARSE:
        if (!parse(s)) fail(s,EP5_BOOT_MANIFEST);
        else s->phase=s->count ? EP5_BOOT_RESERVE : EP5_BOOT_MISSING;
        break;
    case EP5_BOOT_RESERVE:
        index=s->reserved;
        if (p->reserve(p->ctx,index,&s->entries[index],&s->slots[index].space)!=1)
            fail(s,EP5_BOOT_SPACE);
        else {
            ++s->reserved;
            if (!valid_space(s,index)) fail(s,EP5_BOOT_SPACE);
            else s->phase=s->entries[index].asset[0] ? EP5_BOOT_OPEN_ASSET : EP5_BOOT_OPEN_MODULE;
        }
        break;
    case EP5_BOOT_OPEN_ASSET: open_file(s,entry->asset); break;
    case EP5_BOOT_READ_ASSET: read_file(s,slot->space.asset,slot->space.asset_bytes,EP5_BOOT_CLOSE_ASSET); break;
    case EP5_BOOT_CLOSE_ASSET:
        if (close_file(s)) {
            int result=valid_asset(s,slot);
            if (result==EP5_CORE_OK) s->phase=EP5_BOOT_OPEN_MODULE;
            else if (result==EP5_CORE_UNSUPPORTED) fail(s,EP5_BOOT_UNSUPPORTED);
            else fail(s,EP5_BOOT_ASSET);
        }
        break;
    case EP5_BOOT_OPEN_MODULE: open_file(s,entry->module); break;
    case EP5_BOOT_READ_MODULE: read_file(s,s->scratch,s->scratch_bytes,EP5_BOOT_CLOSE_MODULE); break;
    case EP5_BOOT_CLOSE_MODULE: if (close_file(s)) s->phase=EP5_BOOT_BIND; break;
    case EP5_BOOT_BIND: {
        int result=p->bind(p->ctx,index,entry,&slot->asset,&slot->space,&slot->config);
        if (result!=1) fail(s,result==EP5_CORE_NO_MEMORY?EP5_BOOT_SPACE:EP5_BOOT_CONFIG);
        else if (!valid_space(s,index)) fail(s,EP5_BOOT_SPACE);
        else if (!valid_config(s,index)) fail(s,EP5_BOOT_CONFIG);
        else s->phase=EP5_BOOT_START;
        break;
    }
    case EP5_BOOT_START:
        if (ep5_module_start(&slot->module,&s->core,s->scratch,s->used,slot->space.arena,
                            slot->space.arena_bytes,slot->space.execution_base,slot->config,
                            p->exec_sync,p->ctx)!=EP5_CORE_OK) fail(s,EP5_BOOT_MODULE);
        else s->phase=s->count==s->reserved ? EP5_BOOT_HEALTH : EP5_BOOT_RESERVE;
        break;
    case EP5_BOOT_HEALTH:
        if (!healthy(s)) fail(s,EP5_BOOT_UNHEALTHY);
        else s->phase=EP5_BOOT_PUBLISH;
        break;
    case EP5_BOOT_PUBLISH:
        s->phase=EP5_BOOT_ACTIVE; p->publish(p->ctx,&s->core,s->working_medium); break;
    case EP5_BOOT_RETIRE: retire(s); break;
    default: break;
    }
    return s->phase;
}

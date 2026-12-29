/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "bootstrap.h"
static uint32_t word(const uint8_t *p)
{return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;}
static uint32_t update(uint32_t c,const uint8_t *p,uint32_t n)
{for(uint32_t i=0;i<n;++i){c^=p[i];for(unsigned j=0;j<8;++j)c=(c>>1)^((0u-(c&1u))&0xedb88320u);}return c;}
static void fail(struct ep5_bootstrap *s)
{s->ops=0;s->phase=s->file?EP5_CORE_BAD_CLOSE:EP5_CORE_BAD;}
static int header(struct ep5_bootstrap *s)
{
    /* The 64-byte header is validated in the destination buffer before the
     * body overwrites it; no separate 64-byte BSS copy is needed. */
    const uint8_t *p=(const uint8_t *)s->platform.destination;
    if(word(p)!=EP5_CORE_IMAGE_MAGIC||word(p+4)!=64||word(p+8)!=EP5_BOOT_ABI||
       word(p+12)!=EP5_PROFILE_E108_18||word(p+16)!=s->platform.execution_base||
       ~update(0xffffffffu,p,60)!=word(p+60))return 0;
    for(unsigned i=36;i<60;i+=4)if(word(p+i))return 0;
    s->initialized=word(p+20);s->memory=word(p+24);s->entry=word(p+28);s->expected_crc=word(p+32);
    return s->initialized && s->memory>=s->initialized && s->memory<=s->platform.capacity &&
        s->entry<s->initialized && s->initialized<=UINT32_MAX-64u &&
        s->file_bytes==64u+s->initialized && s->memory-1u<=UINT32_MAX-s->platform.execution_base;
}
static int code(const struct ep5_bootstrap *s,uintptr_t address,size_t bytes)
{
    uint32_t base=s->platform.execution_base;
    return address>=base && bytes<=s->initialized && address-base<=s->initialized-bytes;
}
static int valid_ops(const struct ep5_bootstrap *s,const struct ep5_native_ops *ops)
{
    if(!ops||(uintptr_t)ops%__alignof__(struct ep5_native_ops)||
       !code(s,(uintptr_t)ops,sizeof *ops)||ops->bytes!=sizeof *ops||ops->abi!=EP5_BOOT_ABI)return 0;
    return code(s,(uintptr_t)ops->file_tick,1)&&code(s,(uintptr_t)ops->before_send,1)&&
        code(s,(uintptr_t)ops->sent,1)&&code(s,(uintptr_t)ops->wait,1)&&
        code(s,(uintptr_t)ops->before_jpeg,1)&&code(s,(uintptr_t)ops->before_release,1)&&
        code(s,(uintptr_t)ops->released,1)&&code(s,(uintptr_t)ops->list,1)&&
        code(s,(uintptr_t)ops->caller_status,1)&&code(s,(uintptr_t)ops->ui_tick,1);
}
int ep5_bootstrap_init(struct ep5_bootstrap *s,const struct ep5_bootstrap_platform *p)
{
    if(!s||!p||!p->api||p->api->bytes!=sizeof *p->api||p->api->abi!=EP5_BOOT_ABI||
       p->api->profile!=EP5_PROFILE_E108_18||!p->api->open||!p->api->read||!p->api->write||
       !p->api->close||!p->api->seek||!p->api->tell||!p->api->exec_sync||!p->enter||!p->destination||
       !p->capacity||p->execution_base!=EP5_RUNTIME_BASE||p->capacity>EP5_RUNTIME_LIMIT-EP5_RUNTIME_BASE)
        return -1;
    *s=(struct ep5_bootstrap){0};s->platform=*p;s->phase=EP5_CORE_OPEN;return 0;
}
int ep5_bootstrap_retry(struct ep5_bootstrap *s)
{
    if(!s||s->ops||s->file||s->phase!=EP5_CORE_BAD)return -1;
    /* A rejected entry might have acquired resources; only pre-entry failures
     * are retryable within this boot session. */
    if(s->used==UINT32_MAX)return -1;
    s->phase=EP5_CORE_OPEN;s->used=s->initialized=s->memory=0;return 0;
}
enum ep5_boot_phase ep5_bootstrap_tick(struct ep5_bootstrap *s)
{
    if(!s)return EP5_CORE_BAD;
    const struct ep5_boot_api *api=s->platform.api;
    int32_t value;
    switch(s->phase) {
    case EP5_CORE_OPEN:
        s->file=api->open("C:\\EP5MODS\\CORE.BIN","rb");
        if(!s->file)fail(s);else s->phase=EP5_CORE_SEEK_END;break;
    case EP5_CORE_SEEK_END:
        if(api->seek(s->file,0,1))fail(s);else s->phase=EP5_CORE_SIZE;break;
    case EP5_CORE_SIZE:
        value=api->tell(s->file);
        if(value<64 || (uint32_t)value>64u+s->platform.capacity)fail(s);
        else{s->file_bytes=(uint32_t)value;s->phase=EP5_CORE_REWIND;}break;
    case EP5_CORE_REWIND:
        if(api->seek(s->file,0,2))fail(s);else{s->used=0;s->phase=EP5_CORE_HEADER;}break;
    case EP5_CORE_HEADER:
        value=api->read(s->platform.destination+s->used,1,64u-s->used,s->file);
        if(value<=0||(uint32_t)value>64u-s->used)fail(s);
        else if((s->used+=(uint32_t)value)==64) {
            if(!header(s))fail(s);else{s->used=0;s->crc=0xffffffffu;s->phase=EP5_CORE_BODY;}
        }break;
    case EP5_CORE_BODY: {
        uint32_t n=s->initialized-s->used;if(n>4096)n=4096;
        value=api->read(s->platform.destination+s->used,1,n,s->file);
        if(value<=0||(uint32_t)value>n)fail(s);
        else{s->crc=update(s->crc,s->platform.destination+s->used,(uint32_t)value);
            s->used+=(uint32_t)value;if(s->used==s->initialized)s->phase=EP5_CORE_POSITION;}
        break;
    }
    case EP5_CORE_POSITION:
        value=api->tell(s->file);
        if(value<0||(uint32_t)value!=s->file_bytes||~s->crc!=s->expected_crc)fail(s);
        else s->phase=EP5_CORE_CLOSE;
        break;
    case EP5_CORE_CLOSE:
        value=api->close(s->file);s->file=0;
        if(value)fail(s);else{s->used=s->initialized;s->phase=EP5_CORE_ZERO;}break;
    case EP5_CORE_ZERO: {
        uint32_t n=s->memory-s->used;if(n>4096)n=4096;
        for(uint32_t i=0;i<n;++i)s->platform.destination[s->used+i]=0;
        s->used+=n;if(s->used==s->memory)s->phase=EP5_CORE_SYNC;break;
    }
    case EP5_CORE_SYNC:
        if(api->exec_sync(0,s->platform.destination,s->memory,s->platform.execution_base)!=1)fail(s);
        else s->phase=EP5_CORE_START;
        break;
    case EP5_CORE_START: {
        const struct ep5_native_ops *ops=s->platform.enter(s->platform.context,
            s->platform.execution_base+s->entry,api);
        if(!valid_ops(s,ops)){s->used=UINT32_MAX;fail(s);}
        else{s->ops=ops;s->phase=EP5_CORE_RUNNING;}break;
    }
    case EP5_CORE_BAD_CLOSE:
        (void)api->close(s->file);s->file=0;s->phase=EP5_CORE_BAD;break;
    default:break;
    }
    return (enum ep5_boot_phase)s->phase;
}

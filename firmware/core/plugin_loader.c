/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "plugin_loader.h"
static uint32_t word(const uint8_t *p)
{ return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24; }
static uint32_t crc(const uint8_t *p,size_t n)
{
    uint32_t c=0xffffffffu;
    for(size_t i=0;i<n;++i) {
        c^=p[i];
        for(unsigned j=0;j<8;++j) c=(c>>1)^((0u-(c&1u))&0xedb88320u);
    }
    return ~c;
}
static int overlap(uintptr_t a,size_t n,uintptr_t b,size_t m)
{
    if(!n||!m) return 0;
    if(n-1u>UINTPTR_MAX-a || m-1u>UINTPTR_MAX-b) return 1;
    return a<=b+m-1u && b<=a+n-1u;
}
int ep5_plugin_load(const uint8_t *file,size_t size,uint8_t *destination,size_t capacity,
                    uint32_t base,struct ep5_loaded_plugin *out)
{
    if(!file||!destination||!out||size<64||!base||(base&3u)||
       word(file)!=EP5_PLUGIN_MAGIC||word(file+4)!=64||word(file+8)!=EP5_CORE_ABI||
       word(file+12)!=EP5_PROFILE_E108_18||word(file+16)!=89||
       word(file+52)||word(file+56)||crc(file,60)!=word(file+60)) return EP5_CORE_INVALID;
    uint32_t initialized=word(file+20), bss=word(file+24), executable=word(file+28);
    uint32_t start=word(file+32),stop=word(file+36),count=word(file+40);
    if(!initialized||initialized>EP5_PLUGIN_MEMORY_MAX||bss>EP5_PLUGIN_MEMORY_MAX-initialized||
       initialized+bss>capacity||!executable||executable>initialized||
       start>=executable||stop>=executable||count>initialized/4u||
       count>(SIZE_MAX-64u-initialized)/4u||size!=64u+initialized+(size_t)count*4u||
       initialized+bss-1u>UINT32_MAX-base||
       overlap((uintptr_t)file,size,(uintptr_t)destination,initialized+bss)||
       overlap((uintptr_t)out,sizeof *out,(uintptr_t)destination,initialized+bss)||
       overlap((uintptr_t)out,sizeof *out,(uintptr_t)file,size)) return EP5_CORE_INVALID;
    const uint8_t *payload=file+64,*relocs=payload+initialized;
    if(crc(payload,initialized)!=word(file+44)||crc(relocs,(size_t)count*4u)!=word(file+48))
        return EP5_CORE_INVALID;
    uint32_t previous=0;
    for(uint32_t i=0;i<count;++i) {
        uint32_t offset=word(relocs+4u*i);
        if(initialized<4u||offset>initialized-4u||(i&&offset<previous+4u)||
           word(payload+offset)>=initialized+bss) return EP5_CORE_INVALID;
        previous=offset;
    }
    for(uint32_t i=0;i<initialized;++i) destination[i]=payload[i];
    for(uint32_t i=initialized;i<initialized+bss;++i) destination[i]=0;
    for(uint32_t i=0;i<count;++i) {
        uint32_t offset=word(relocs+4u*i),value=word(destination+offset)+base;
        for(unsigned j=0;j<4;++j) destination[offset+j]=(uint8_t)(value>>(8*j));
    }
    out->memory_bytes=initialized+bss; out->start_offset=start; out->stop_offset=stop;
    return EP5_CORE_OK;
}

/* SPDX-License-Identifier: GPL-3.0-or-later
 * Freestanding compiler runtime, linked privately into each module. */
#include <stddef.h>
#include <stdint.h>
void *memcpy(void *destination,const void *source,size_t size)
{ uint8_t *d=destination;const uint8_t *s=source;for(size_t i=0;i<size;++i)d[i]=s[i];return destination; }
void *memset(void *destination,int value,size_t size)
{ uint8_t *d=destination;for(size_t i=0;i<size;++i)d[i]=(uint8_t)value;return destination; }
void *memmove(void *destination,const void *source,size_t size)
{
    uint8_t *d=destination;const uint8_t *s=source;
    if((uintptr_t)d<(uintptr_t)s)for(size_t i=0;i<size;++i)d[i]=s[i];
    else for(size_t i=size;i;--i)d[i-1]=s[i-1];
    return destination;
}

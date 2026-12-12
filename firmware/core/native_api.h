/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_NATIVE_CORE_API_H
#define EP5_NATIVE_CORE_API_H
#include "plugin_api.h"
#define EP5_BOOT_ABI 1u
#define EP5_STAGE1_BASE 0x7e128010u
#define EP5_RUNTIME_BASE 0x7e12a000u
#define EP5_RUNTIME_LIMIT 0x7e12f000u
#define EP5_ARENA_BASE 0x7e12f000u
#define EP5_ARENA_LIMIT 0x7e130000u
#define EP5_CORE_IMAGE_MAGIC 0x31433545u /* E5C1 */
#define EP5_NATIVE_WAIT_PASSTHROUGH ((int32_t)0x80000000u)
/* These are E-P5 profile candidates from the original code-copy request.
 * Builders check exact stock bytes; the physical residency/cache contract
 * must still be validated on the camera before deployment is approved. */
struct ep5_boot_api {
    uint32_t bytes,abi,profile;
    void *(*open)(const char *path,const char *mode);
    int32_t (*read)(void *dst,uint32_t size,uint32_t count,void *file);
    int32_t (*close)(void *file);
    int32_t (*tell)(void *file);
    int32_t (*seek)(void *file,int32_t offset,uint32_t origin);
    int (*allocate)(uint32_t bytes,void **out);
    void (*release)(void *pointer);
    uint32_t (*lock)(void);
    void (*unlock)(uint32_t old_psw);
    int (*exec_sync)(void *,uint8_t *,size_t,uint32_t);
    void (*data_sync)(void);
    int32_t (*receive)(uint8_t buffer[16]);
    int32_t (*yield)(void); /* original REC_IMAGE delay(0), one scheduling tick */
    void (*neutral_finish)(void); /* native ART callback ABI, address only */
};
struct ep5_native_ops {
    uint32_t bytes,abi;
    void (*file_tick)(void);
    void (*before_send)(uint8_t *packet,const uint8_t *context,uint8_t request[16],const uint8_t *art_frame);
    uint32_t (*sent)(uint32_t status);
    int32_t (*wait)(const uint8_t *context,uint8_t reply[12]);
    uint32_t (*before_jpeg)(const uint8_t *request,const uint8_t *context);
    uint32_t (*before_release)(void);
    void (*released)(void);
    void (*list)(uint8_t *record_body);
    uint32_t (*caller_status)(uint8_t *context,uint32_t status);
};
typedef const struct ep5_native_ops *(*ep5_core_start_fn)(const struct ep5_boot_api *);
#endif

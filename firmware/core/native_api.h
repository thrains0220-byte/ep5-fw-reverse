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
/* W11 additive placement contract: the W9 camera-UI module is written into the
 * delivered MAIN overlay at a fixed base, exactly like Stage1 above it. The
 * window is the W10 safe region (model-verified): the erased hole inside the
 * stock boot-copy block, 0x7e120077-0x7e128000, ending on the 16-byte all-zero
 * island at 0x7e128000. `EP5_ARENA_*` and the ABI v1 layout are unchanged: the
 * UI never occupies the 4 KiB plugin arena and needs no loader.
 *
 * The image carries only initialized bytes; the trailing BSS stays erased in
 * the image (the stock boot copy writes 0xFF there) and is cleared once by
 * `ep5_ui_static_clear()` before any other UI code runs. */
#define EP5_UI_BASE 0x7e120080u
#define EP5_UI_LIMIT 0x7e128000u
#define EP5_UI_BYTES (EP5_UI_LIMIT-EP5_UI_BASE) /* 32,640 B */
#define EP5_CORE_IMAGE_MAGIC 0x31433545u /* E5C1 */
typedef char ep5_ui_assert_region_bytes[(EP5_UI_BYTES==32640u)?1:-1];
typedef char ep5_ui_assert_region_alignment[((EP5_UI_BASE&31u)==0u)?1:-1];
typedef char ep5_ui_assert_region_below_stage1[(EP5_UI_LIMIT<=EP5_STAGE1_BASE)?1:-1];
typedef char ep5_ui_assert_region_inside_copy[(0x7e110000u<=EP5_UI_BASE)?1:-1];
typedef char ep5_ui_assert_arena_bytes[((EP5_ARENA_LIMIT-EP5_ARENA_BASE)==4096u)?1:-1];
typedef char ep5_ui_assert_core_slot_bytes[((EP5_RUNTIME_LIMIT-EP5_RUNTIME_BASE)==20480u)?1:-1];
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

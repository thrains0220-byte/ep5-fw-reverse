/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_PLUGIN_API_H
#define EP5_PLUGIN_API_H
#include <stdint.h>
#include <stddef.h>
#include "../film.h"

#define EP5_CORE_ABI 1u
#define EP5_PROFILE_E108_18 0x45108180u
#define EP5_CORE_PHOTO 1u
#define EP5_CAP_CONFIG_CFG01 (1u << 1)
#define EP5_CAP_PLATFORM_SCRATCH (1u << 2)
#define EP5_CAP_TOKEN_SEED (1u << 3)
#define EP5_CAP_FRAME_CONTRACT_V1 (1u << 4)
#define EP5_PHOTO_MAX_EFFECTS 8u
#define EP5_PHOTO_PACKED422 1u
#define EP5_EFFECT_READ_ONLY 1u
/* Both parties must opt in before passing a LUT-specific extension. */
#define EP5_CAP_LUT_AMOUNT (1u << 6)
#define EP5_EFFECT_LUT_AMOUNT (1u << 2)

enum ep5_core_result {
    EP5_CORE_OK=0, EP5_CORE_STYLED=1, EP5_CORE_IGNORED=2,
    EP5_CORE_INVALID=-1, EP5_CORE_BUSY=-2, EP5_CORE_FAILED=-3,
    EP5_CORE_DISCARDED=-4, EP5_CORE_UNSUPPORTED=-5, EP5_CORE_NO_MEMORY=-6,
    EP5_CORE_CANCELLED=-7
};

/* ABI pointers are native MN103 32-bit pointers in camera modules. A plugin
 * sees a claimed frame, never a firmware task, JPEG descriptor or ROM address.
 * Configuration and assets must stay pinned from begin through end. */
struct ep5_photo_pass {
    uint32_t bytes, token;
    struct ep5_image image;
    uint32_t encoding;
};
struct ep5_lut_pass {
    struct ep5_photo_pass base;
    uint32_t amount_q8;
    const uint16_t *table17; /* optional validated table, pinned until end */
};
struct ep5_photo_effect {
    uint32_t bytes, formats, flags;
    void *context;
    int (*begin)(void *, uint32_t token); /* 1=armed, 0=bypass, negative=abort */
    int (*process)(void *, const struct ep5_photo_pass *); /* 0=unchanged, 1=modified */
    void (*end)(void *, uint32_t token, int result);
};
struct ep5_plugin_env;
struct ep5_core_api {
    uint32_t bytes, abi, profile, capabilities;
    int (*photo_register)(const struct ep5_plugin_env *, const struct ep5_photo_effect *);
    int (*photo_unregister)(const struct ep5_plugin_env *);
};
struct ep5_plugin_env {
    uint32_t bytes, owner;
    const struct ep5_core_api *api;
    void *core;
};
typedef int (*ep5_plugin_start_fn)(const struct ep5_plugin_env *, const void *config);
typedef int (*ep5_plugin_stop_fn)(const struct ep5_plugin_env *);

/* Portable layout guards. Target pointer width is checked by the MN103 ABI
 * fixture and by the target compiler guard below. */
typedef char ep5_abi_assert_pass_token[(offsetof(struct ep5_photo_pass,token)==4u)?1:-1];
typedef char ep5_abi_assert_pass_image[(offsetof(struct ep5_photo_pass,image)==8u)?1:-1];
typedef char ep5_abi_assert_effect_formats[(offsetof(struct ep5_photo_effect,formats)==4u)?1:-1];
typedef char ep5_abi_assert_effect_flags[(offsetof(struct ep5_photo_effect,flags)==8u)?1:-1];
typedef char ep5_abi_assert_api_capabilities[(offsetof(struct ep5_core_api,capabilities)==12u)?1:-1];
typedef char ep5_abi_assert_env_owner[(offsetof(struct ep5_plugin_env,owner)==4u)?1:-1];
typedef char ep5_abi_assert_result_discarded[(EP5_CORE_DISCARDED==-4)?1:-1];
typedef char ep5_abi_assert_result_unsupported[(EP5_CORE_UNSUPPORTED==-5)?1:-1];
typedef char ep5_abi_assert_result_no_memory[(EP5_CORE_NO_MEMORY==-6)?1:-1];
typedef char ep5_abi_assert_result_cancelled[(EP5_CORE_CANCELLED==-7)?1:-1];

#if (defined(__MN10300__) || defined(__mn10300__)) && UINTPTR_MAX != UINT32_MAX
#error "EP5 plugin ABI requires 32-bit pointers"
#endif
#endif

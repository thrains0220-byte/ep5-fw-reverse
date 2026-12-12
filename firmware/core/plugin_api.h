/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_PLUGIN_API_H
#define EP5_PLUGIN_API_H
#include <stdint.h>
#include "../film.h"

#define EP5_CORE_ABI 1u
#define EP5_PROFILE_E108_18 0x45108180u
#define EP5_CORE_PHOTO 1u
#define EP5_PHOTO_MAX_EFFECTS 8u
#define EP5_PHOTO_PACKED422 1u
#define EP5_EFFECT_READ_ONLY 1u

enum ep5_core_result {
    EP5_CORE_OK=0, EP5_CORE_STYLED=1, EP5_CORE_IGNORED=2,
    EP5_CORE_INVALID=-1, EP5_CORE_BUSY=-2, EP5_CORE_FAILED=-3,
    EP5_CORE_DISCARDED=-4
};

/* ABI pointers are native MN103 32-bit pointers in camera modules. A plugin
 * sees a claimed frame, never a firmware task, JPEG descriptor or ROM address.
 * Configuration and assets must stay pinned from begin through end. */
struct ep5_photo_pass {
    uint32_t bytes, token;
    struct ep5_image image;
    uint32_t encoding;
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
#endif

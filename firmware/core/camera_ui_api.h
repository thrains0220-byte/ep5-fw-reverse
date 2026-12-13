/* SPDX-License-Identifier: GPL-3.0-or-later
 * Additive camera-UI service ABI (v2).
 *
 * W7 delivers a Luminol-style in-camera UI as a *service contract* plus a
 * host-verified vertical slice. It does not change the v1 plugin ABI layout:
 * `struct ep5_core_api` keeps its exact bytes, `EP5_CORE_ABI` stays 1, and a
 * v1 plugin still validates `env->api->abi == EP5_CORE_ABI` and ignores the
 * new capability bit. A v2-aware consumer opts in through
 * `EP5_CAP_CAMERA_UI_V2` and reads the extension that follows the v1 header.
 *
 * The production core (CORE.BIN) has only ~72 B of headroom below the
 * 20,480 B profile slot and no proven key/render hook, so it does not publish
 * this service yet. Publishing it is W8 work (see docs/EP5_UI_ARCHITECTURE_V1.md).
 * The layout guards below make the additive promise compile-time enforced on
 * both the 32-bit MN103 target and the 64-bit host.
 */
#ifndef EP5_CAMERA_UI_API_H
#define EP5_CAMERA_UI_API_H
#include "plugin_api.h"

/* New service id. v1 only ever published EP5_CORE_PHOTO (1). */
#define EP5_CORE_CAMERA_UI 2u
/* New capability bit; v1 uses bits 1..4 and masks only the bits it needs. */
#define EP5_CAP_CAMERA_UI_V2 (1u << 5)
/* Service contract version carried by ep5_camera_ui_ops.abi. */
#define EP5_UI_ABI 2u

struct ep5_camera_ui_ops; /* defined by the service implementation (camera_ui.h) */
struct ep5_plugin_env;

/* v1 header first, unchanged; extension appended. A v2 core passes a pointer
 * to `v1` as env->api, so a v1 plugin sees the identical object it always did.
 * A v2 consumer that observes EP5_CAP_CAMERA_UI_V2 may recover the extension
 * by casting the api pointer to this type (v1 is at offset 0). */
struct ep5_core_api_v2 {
    struct ep5_core_api v1;
    uint32_t v2_bytes; /* sizeof(struct ep5_core_api_v2) */
    /* Register the camera-UI service (service id EP5_CORE_CAMERA_UI). The
     * module owns *ops for its lifetime; the core only borrows the pointer. */
    int (*camera_ui_register)(const struct ep5_plugin_env *, const struct ep5_camera_ui_ops *);
    int (*camera_ui_unregister)(const struct ep5_plugin_env *);
    /* Query a published service by id; NULL when absent. */
    const struct ep5_camera_ui_ops *(*service_query)(const struct ep5_plugin_env *, uint32_t service);
};

/* Additive-layout guards: the v1 object is embedded at offset 0 and the
 * extension begins exactly where v1 ends, on any pointer width. */
typedef char ep5_ui_assert_v1_first[(offsetof(struct ep5_core_api_v2, v1) == 0u) ? 1 : -1];
typedef char ep5_ui_assert_v1_span[
    (offsetof(struct ep5_core_api_v2, v2_bytes) == sizeof(struct ep5_core_api)) ? 1 : -1];
typedef char ep5_ui_assert_abi_v1_unchanged[(EP5_CORE_ABI == 1u) ? 1 : -1];
typedef char ep5_ui_assert_photo_id_unchanged[(EP5_CORE_PHOTO == 1u) ? 1 : -1];
typedef char ep5_ui_assert_new_service_id[(EP5_CORE_CAMERA_UI == 2u) ? 1 : -1];
typedef char ep5_ui_assert_cap_distinct[((EP5_CAP_CAMERA_UI_V2 &
    (EP5_CORE_PHOTO | EP5_CAP_CONFIG_CFG01 | EP5_CAP_PLATFORM_SCRATCH |
     EP5_CAP_TOKEN_SEED | EP5_CAP_FRAME_CONTRACT_V1)) == 0u) ? 1 : -1];

#endif
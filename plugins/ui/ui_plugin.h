/* SPDX-License-Identifier: GPL-3.0-or-later
 * W9: configuration block for the camera-UI E5P1 module.
 *
 * The owner (native runtime / host harness) supplies the card IO contract and
 * the optional atomic config store before start. No field is a ROM address;
 * every callback is a native 32-bit MN103 pointer on target and a host pointer
 * in the model. `store` may be NULL: the service then keeps config in RAM and
 * reports EP5_UI_CFG_IDLE instead of claiming persistence. */
#ifndef EP5_UI_PLUGIN_H
#define EP5_UI_PLUGIN_H
#include "../../firmware/core/plugin_api.h"
#include "../../firmware/camera_ui.h"

#define EP5_UI_PLUGIN_CONFIG_BYTES 24u

struct ep5_ui_plugin_config {
    uint32_t bytes;                    /* sizeof(struct ep5_ui_plugin_config) */
    const struct ep5_look_io *io;      /* INDEX.EP5 / look-table card reads */
    uint32_t mount;                    /* opaque mount lease, never zero */
    uint32_t plugin_count;             /* effect slots shown on PLUGINS page */
    const struct ep5_camera_ui_store *store; /* NULL = RAM-only config */
    uint32_t reserved;                 /* must be zero */
};

/* Layout guard: the 24-byte wire size holds on the 32-bit MN103 target; on a
 * 64-bit host the pointer fields widen, so only the stable prefix is pinned. */
typedef char ep5_ui_plugin_config_prefix_guard[
    offsetof(struct ep5_ui_plugin_config, bytes) == 0u ? 1 : -1];
#if UINTPTR_MAX == 0xffffffffu
typedef char ep5_ui_plugin_config_layout_guard[
    sizeof(struct ep5_ui_plugin_config) == EP5_UI_PLUGIN_CONFIG_BYTES ? 1 : -1];
#endif

#endif
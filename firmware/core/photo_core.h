/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_PHOTO_CORE_H
#define EP5_PHOTO_CORE_H
#include "plugin_api.h"
#include "camera_ui_api.h"

enum ep5_photo_phase { EP5_PHOTO_IDLE, EP5_PHOTO_WAITING, EP5_PHOTO_PROCESSING,
                       EP5_PHOTO_DRAINING, EP5_PHOTO_BEGINNING, EP5_PHOTO_FINISHING };
struct ep5_photo_slot { uint32_t owner; struct ep5_photo_effect effect; };
struct ep5_photo_core {
    struct ep5_photo_slot slots[EP5_PHOTO_MAX_EFFECTS];
    uint32_t count, generation, token, width, height, armed, phase;
    uint32_t issued_owner, owners[EP5_PHOTO_MAX_EFFECTS];
    /* W20: product LUT slot 1..3 selected from the current ART entry/mode
     * before capture begin; 0 keeps the legacy default.  Appended after the
     * existing fields so every v1-facing layout and probe offset is unchanged. */
    uint32_t art_lut_slot;
};
struct ep5_frame_backend {
    void *context;
    /* 1 grants exclusive CPU access after producer completion; all other
     * values leave ownership with the original producer/encoder path. */
    int (*claim)(void *, uint32_t, struct ep5_image *, unsigned *encoding);
    /* 1 finishes cache visibility and transfers to encoder. Every other
     * return means nothing submitted and ownership is still held here. */
    int (*submit)(void *, uint32_t, int modified);
    void (*discard)(void *, uint32_t);
};
/* W12: the published object is the additive v2 extension. `EP5_CORE_API_V1`
 * names its v1 header at offset 0, so every `env->api` identity check and every
 * v1 layout assertion keeps the exact meaning it had before activation. */
extern const struct ep5_core_api_v2 ep5_core_api_v2;
#define EP5_CORE_API_V1 (&ep5_core_api_v2.v1)
int ep5_core_env_valid(const struct ep5_plugin_env *);
int ep5_core_env_revoke(struct ep5_plugin_env *);
/* One serialized capture-task owner; no implicit lock or ISR safety. Initialize
 * once, only with the native producer/queues drained and all modules stopped.
 * owner IDs must monotonically increase for this core session; never reuse. */
void ep5_photo_core_init(struct ep5_photo_core *);
int ep5_image_contract_valid(const struct ep5_image *);
int ep5_photo_frame_valid(const struct ep5_image *, unsigned encoding,
                          uint32_t width, uint32_t height);
int ep5_core_plugin_env(struct ep5_plugin_env *, struct ep5_photo_core *, uint32_t owner);
uint32_t ep5_core_photo_begin(struct ep5_photo_core *, uint32_t width, uint32_t height);
int ep5_core_photo_ready(struct ep5_photo_core *, uint32_t token, const struct ep5_frame_backend *);
/* A receive error alone is not producer termination. Keep the registry pinned. */
int ep5_core_photo_wait_failed(struct ep5_photo_core *, uint32_t token);
/* Only call after a matching terminal notification or proven unsent request. */
int ep5_core_photo_terminated(struct ep5_photo_core *, uint32_t token);
#endif

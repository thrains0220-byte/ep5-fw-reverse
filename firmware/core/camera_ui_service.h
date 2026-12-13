/* SPDX-License-Identifier: GPL-3.0-or-later
 * W12 camera-UI activation inside the profile core (firmware/core/camera_ui_service.c).
 *
 * W11 placed the module statically at EP5_UI_BASE and W9 proved it in the model,
 * but CORE.BIN still published ABI v1 only, so `ep5_plugin_start` answered
 * EP5_CORE_UNSUPPORTED and nothing ever called the static entry. This service is
 * the missing owner:
 *
 *   1. it publishes the additive v2 object (`ep5_core_api_v2`, v1 layout and
 *      bytes untouched) with EP5_CAP_CAMERA_UI_V2 and service_query;
 *   2. on Stage1's idle call point it issues the module an env from the photo
 *      core, a mount lease (the published medium) and the card-backed config
 *      store, then calls the static entry at EP5_UI_BASE;
 *   3. it drives the module's own file work (`step`) from the file task only, so
 *      a key/draw callback never performs file I/O or blocks on FILEFGND;
 *   4. it fails closed: a rejected start is unregistered, the env revoked and the
 *      boot latched stock - the capture path never notices.
 *
 * Evidence level: model-verified. No camera ran.
 */
#ifndef EP5_CORE_CAMERA_UI_SERVICE_H
#define EP5_CORE_CAMERA_UI_SERVICE_H
#include "native_api.h"
#include "camera_ui_api.h"

struct ep5_photo_core;
struct ep5_camera_ui_ops;

enum ep5_ui_service_phase {
    EP5_UI_SERVICE_IDLE = 0, EP5_UI_SERVICE_RUNNING = 1, EP5_UI_SERVICE_FAILED = 2
};

/* The word order is fixed: the MN103 integration probe reads `published` at +0
 * through a plain word load, so every field must stay 4 bytes wide. */
struct ep5_ui_service_state {
    uint32_t published;  /* +0  the v2 object is the environment api */
    uint32_t phase;      /* +4  enum ep5_ui_service_phase */
    uint32_t mount;      /* +8  mount lease handed to the module, 0 = none */
    uint32_t retries;    /* +12 activation attempts in this boot */
};
extern struct ep5_ui_service_state ep5_ui_service_state;

typedef int (*ep5_ui_entry_fn)(const struct ep5_plugin_env *, const void *);

/* Once, from ep5_core_start(): validate the additive object against the frozen
 * v1 layout and latch the platform, the module context and its static entry.
 * Returns 1 when the v2 service is published; 0 makes the core refuse to start. */
int ep5_camera_ui_service_publish(const struct ep5_boot_api *boot, void *context,
                                  ep5_ui_entry_fn entry);

/* Stage1's call point body: start the module once the startup registry is
 * active, then hand the owner the vtable only while no capture is in flight.
 * The card I/O, the config store and the key/render surface are Stage1's
 * (firmware/core/ui_owner.c), so this core keeps its 20,480 B slot. */
uint32_t ep5_camera_ui_service_tick(struct ep5_photo_core *core, uint32_t mount,
                                    unsigned plugins, struct ep5_ui_activation *activation);

/* The published vtable and the module service context, for diagnostics. */
const struct ep5_camera_ui_ops *ep5_camera_ui_service_ops(void);
void *ep5_camera_ui_service_context(void);

/* ABI v2 extension entry points (referenced by the `ep5_core_api_v2` object). */
int ep5_core_camera_ui_register(const struct ep5_plugin_env *,
                                const struct ep5_camera_ui_ops *);
int ep5_core_camera_ui_unregister(const struct ep5_plugin_env *);
const struct ep5_camera_ui_ops *ep5_core_camera_ui_query(const struct ep5_plugin_env *,
                                                         uint32_t service);
#endif

/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_MODULE_MANAGER_H
#define EP5_MODULE_MANAGER_H

#include "photo_core.h"
#include "plugin_loader.h"

enum ep5_module_state {
    EP5_MODULE_EMPTY, EP5_MODULE_STARTING, EP5_MODULE_ACTIVE,
    EP5_MODULE_STOPPING, EP5_MODULE_CLEANUP
};

struct ep5_module {
    struct ep5_plugin_env env;
    struct ep5_loaded_plugin load_info;
    uint8_t *memory;
    uint32_t base;
    enum ep5_module_state state;
};

/* Return exactly 1 after this complete relocated image is visible for native
 * instruction fetch and data access at execution_base. The platform owns
 * executable residency, alias consistency and cache maintenance. */
typedef int (*ep5_module_exec_sync)(void *context, uint8_t *memory,
                                     size_t bytes, uint32_t execution_base);

/* Zero-initialize module once. The caller serializes module management and
 * capture on one owner. Callbacks must not start captures or nested management
 * operations. Supply the target ABI and trusted native code. The entire arena
 * is exclusively owned, including any executable alias, until state is EMPTY.
 * Keep the arena, core and module record at stable addresses. Configuration
 * and any referenced assets (of caller-known sizes) must be disjoint from the
 * arena and module record and remain valid as required by the plugin.
 *
 * A failing start must release its external resources and outstanding work.
 * The manager can roll back only its own registry. On errors consult state:
 * CLEANUP retains the image for ep5_module_stop to retire safely. */
int ep5_module_start(struct ep5_module *module, struct ep5_photo_core *core,
                     const uint8_t *file, size_t size, uint8_t *arena, size_t capacity,
                     uint32_t execution_base, const void *config,
                     ep5_module_exec_sync exec_sync, void *sync_context);

/* A failed plugin stop leaves the plugin resident and must be retryable.
 * A successful plugin stop must relinquish all plugin work and registrations.
 * If it leaves registrations, the first stop reports failure; retry cleanup
 * after the core is idle. The manager clears only the loaded bytes, and only
 * after every callback and owner registration is gone. */
int ep5_module_stop(struct ep5_module *module);

#endif

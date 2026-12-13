/* SPDX-License-Identifier: GPL-3.0-or-later
 * W12 camera-UI service in the profile core.
 *
 * CORE.BIN publishes the additive ABI v2 camera-UI service, issues the module
 * its env and calls the static entry at EP5_UI_BASE. Nothing here changes the
 * v1 layout: `ep5_core_api_v2` keeps `struct ep5_core_api` as its first bytes and
 * `EP5_CORE_ABI` stays 1, so a v1 plugin (LUT/MONO/FILM) validates exactly what
 * it validated before and ignores the new capability bit.
 *
 * The card I/O, the config store and the key/render hook surface are Stage1's
 * (firmware/core/ui_owner.c): they belong next to the file task and the stock
 * patch sites, and they keep this core inside its 20,480 B slot. The core owns
 * only the contract, the env and the two decisions that need core state - is
 * the startup registry active, and is a capture in flight.
 *
 * Evidence level: model-verified. `installable`, `camera_ready` and
 * `physical_camera_test` stay false; no camera ran, no card was written.
 */
#include "camera_ui_service.h"
#include "photo_core.h"
#include "../../plugins/ui/ui_plugin.h"

#define UI_START_ATTEMPTS 1u

static struct {
    const struct ep5_camera_ui_ops *ops;
    ep5_ui_entry_fn entry;
    struct ep5_plugin_env env;
    void *context;
} ui;

struct ep5_ui_service_state ep5_ui_service_state;

static uint32_t ui_flags(void)
{
    uint32_t flags = ep5_ui_service_state.published ? EP5_UI_STATUS_PUBLISHED : 0u;
    if (ep5_ui_service_state.phase == EP5_UI_SERVICE_RUNNING) flags |= EP5_UI_STATUS_RUNNING;
    if (ep5_ui_service_state.phase == EP5_UI_SERVICE_FAILED) flags |= EP5_UI_STATUS_FAILED;
    return flags;
}

const struct ep5_camera_ui_ops *ep5_camera_ui_service_ops(void) { return ui.ops; }
void *ep5_camera_ui_service_context(void) { return ui.context; }

int ep5_camera_ui_service_publish(const struct ep5_boot_api *boot, void *context,
                                  ep5_ui_entry_fn entry)
{
    const struct ep5_core_api_v2 *api = &ep5_core_api_v2;
    /* ep5_core_start already proved the boot platform; this only asks whether
     * the additive object is still the promise W7/W9 wrote it to be. */
    if (!boot || !context || !entry) return 0;
    /* Validate the additive promise against the frozen v1 header instead of
     * trusting the object shape: a build that moved the v1 prefix, raised the
     * ABI, dropped the capability bit or lost a service entry refuses to start. */
    if (api->v2_bytes != sizeof *api || api->v1.bytes != sizeof(struct ep5_core_api) ||
        api->v1.abi != EP5_CORE_ABI ||
        !(api->v1.capabilities & EP5_CAP_CAMERA_UI_V2) ||
        !api->camera_ui_register || !api->camera_ui_unregister || !api->service_query)
        return 0;
    ui.entry = entry;
    ui.context = context;
    ep5_ui_service_state.published = 1;
    ep5_ui_service_state.phase = EP5_UI_SERVICE_IDLE;
    return 1;
}

/* One activation attempt per boot. A rejection is terminal for this boot, so a
 * broken, absent or incompatible UI can never delay or disturb the stock path. */
static int ui_start(struct ep5_photo_core *core, struct ep5_ui_activation *activation)
{
    if (ep5_ui_service_state.retries >= UI_START_ATTEMPTS) return 0;
    ++ep5_ui_service_state.retries;
    if (ep5_core_plugin_env(&ui.env, core, core->issued_owner + 1u) != EP5_CORE_OK) {
        ep5_ui_service_state.phase = EP5_UI_SERVICE_FAILED;
        return 0;
    }
    struct ep5_ui_plugin_config config;
    config.bytes = sizeof config;
    config.io = activation->io;
    config.mount = activation->mount;
    config.plugin_count = activation->plugins;
    config.store = activation->store;
    config.reserved = 0;
    if (ui.entry(&ui.env, &config) != EP5_CORE_OK)
        ui.ops = 0;
    else
        ui.ops = ep5_core_camera_ui_query(&ui.env, EP5_CORE_CAMERA_UI);
    if (!ui.ops) {
        /* Fail closed: no half-registered service, no live env, stock keeps the
         * camera. The owner id stays burned, so nothing can reuse it. */
        (void)ep5_core_camera_ui_unregister(&ui.env);
        (void)ep5_core_env_revoke(&ui.env);
        ep5_ui_service_state.phase = EP5_UI_SERVICE_FAILED;
        return 0;
    }
    ep5_ui_service_state.mount = activation->mount;
    ep5_ui_service_state.phase = EP5_UI_SERVICE_RUNNING;
    return 1;
}

uint32_t ep5_camera_ui_service_tick(struct ep5_photo_core *core, uint32_t mount,
                                    unsigned plugins, struct ep5_ui_activation *activation)
{
    if (!ep5_ui_service_state.published || !core || !activation) return 0;
    activation->mount = mount;
    activation->plugins = plugins;
    activation->ops = 0;
    activation->ctx = 0;
    activation->flags = ui_flags();
    /* A capture, its drain or a terminal callback keeps the module untouched,
     * and only an idle core hands the owner a vtable: the owner drives step and
     * draw with it, and neither may run while the photo path owns the frame. */
    if (!mount || core->phase != EP5_PHOTO_IDLE) return activation->flags;
    if (!ui.ops && !ui_start(core, activation)) return activation->flags;
    activation->ops = ui.ops;
    activation->ctx = ui.context;
    activation->flags = ui_flags();
    return activation->flags;
}

int ep5_core_camera_ui_register(const struct ep5_plugin_env *env,
                                const struct ep5_camera_ui_ops *ops)
{
    if (!ep5_core_env_valid(env) || !ops || ops->bytes != sizeof *ops ||
        ops->abi != EP5_UI_ABI || ops->service != EP5_CORE_CAMERA_UI ||
        !ops->open || !ops->close || !ops->foreground || !ops->key ||
        !ops->step || !ops->draw) return EP5_CORE_INVALID;
    /* Only the env this core issued may publish the service. */
    if (!ui.env.owner || env->owner != ui.env.owner) return EP5_CORE_INVALID;
    if (ui.ops) return EP5_CORE_BUSY;
    ui.ops = ops;
    return EP5_CORE_OK;
}

int ep5_core_camera_ui_unregister(const struct ep5_plugin_env *env)
{
    if (!ui.ops || !env || !ui.env.owner || env->owner != ui.env.owner ||
        !ep5_core_env_valid(env)) return EP5_CORE_INVALID;
    ui.ops = 0;
    return EP5_CORE_OK;
}

const struct ep5_camera_ui_ops *ep5_core_camera_ui_query(const struct ep5_plugin_env *env,
                                                         uint32_t service)
{
    if (service != EP5_CORE_CAMERA_UI) return 0;
    /* A v1-only reader cannot reach the extension: it never sees the capability
     * and, even by guessing the id, gets NULL because its api is not ours. */
    if (!env || env->api != EP5_CORE_API_V1) return 0;
    return ui.ops;
}

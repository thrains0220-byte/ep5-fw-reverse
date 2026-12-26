/* SPDX-License-Identifier: GPL-3.0-or-later
 * W9: camera-UI E5P1 module entry.
 *
 * Additive by construction: the module publishes the camera-UI service only
 * through the ABI v2 extension (EP5_CAP_CAMERA_UI_V2). A production core that
 * still advertises only ABI v1 rejects start with EP5_CORE_UNSUPPORTED and the
 * stock menu keeps running; nothing here is linked into CORE.BIN.
 *
 * The UI state lives in module BSS inside the loader-assigned arena, so the
 * owner must keep the arena resident from start until stop returns OK. */
#include "ui_plugin.h"
#include "../../firmware/core/camera_ui_api.h"
#include "../../firmware/camera_ui_art.h"

static struct {
    struct ep5_camera_ui ui;
    struct ep5_plugin_env env;
    uint32_t mount;
    uint32_t registered;
} state;

static void clear(void)
{
    uint8_t *p = (uint8_t *)&state;
    for (size_t i = 0; i < sizeof state; ++i) p[i] = 0;
}

int ep5_plugin_start(const struct ep5_plugin_env *env, const void *configuration)
{
    const struct ep5_ui_plugin_config *config = configuration;
    if (!env || env->bytes != sizeof *env || !env->api ||
        env->api->bytes != sizeof *env->api || env->api->abi != EP5_CORE_ABI ||
        env->api->profile != EP5_PROFILE_E108_18 ||
        !env->api->photo_register || !env->api->photo_unregister ||
        !config || config->bytes != sizeof *config || config->reserved ||
        !config->io || !config->io->open || !config->io->read || !config->io->close ||
        !config->mount || state.registered)
        return EP5_CORE_INVALID;
    /* v1 layout stays authoritative; the extension is discovered by capability
     * bit and validated through its own size word, exactly like the W7 host
     * fixture. A core without the service is unsupported, never an error. */
    if (!(env->api->capabilities & EP5_CAP_CAMERA_UI_V2))
        return EP5_CORE_UNSUPPORTED;
    const struct ep5_core_api_v2 *api = (const struct ep5_core_api_v2 *)env->api;
    if (api->v2_bytes != sizeof *api || !api->camera_ui_register ||
        !api->camera_ui_unregister || !api->service_query)
        return EP5_CORE_UNSUPPORTED;
    if (!ep5_camera_ui_init(&state.ui, config->io, config->mount,
                            config->plugin_count))
        return EP5_CORE_INVALID;
    if (config->store && !ep5_camera_ui_attach_store(&state.ui, config->store)) {
        clear();
        return EP5_CORE_INVALID;
    }
    state.env = *env;
    state.mount = config->mount;
    int result = api->camera_ui_register(env, ep5_camera_ui_ops());
    if (result == EP5_CORE_OK) {
        state.registered = 1;
#if EP5_CAMERA_UI_ART_ENABLE
        /* W19: after the service is up, publish our own five-row page to slot 58
         * once so a later entry into the stock ART list already reads it.
         * Off by default (W20 sync): the 12-27 main path owns the menu. */
        (void)ep5_camera_ui_boot(&state.ui);
#endif
    }
    else
        clear();
    return result;
}

#ifdef EP5_UI_HOST_SMOKE
/* Host smoke harness only (tests/test_ui_plugin.c). Never defined for the
 * E5P1 target build, so the package exports start/stop and nothing else. */
struct ep5_camera_ui *ep5_ui_smoke_state(void) { return &state.ui; }
#endif

int ep5_plugin_stop(const struct ep5_plugin_env *env)
{
    if (!env || env->bytes != sizeof *env || !state.registered ||
        env->owner != state.env.owner || env->core != state.env.core ||
        env->api != state.env.api)
        return EP5_CORE_INVALID;
    /* The owner closes the menu and drains the config worker first; a pending
     * file job or an open page means the module is still in use. */
    if (state.ui.open || state.ui.cfg_inflight || state.ui.lut.pending ||
        state.ui.lut.wheel_inflight || state.ui.preload.file ||
        state.ui.preload.status==EP5_LUT_JOB_BUSY)
        return EP5_CORE_BUSY;
    const struct ep5_core_api_v2 *api = (const struct ep5_core_api_v2 *)env->api;
    int result = api->camera_ui_unregister(env);
    if (result == EP5_CORE_OK) {
        state.registered = 0;
        clear();
    }
    return result;
}
/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "module_manager.h"

static int intersects(uintptr_t a, size_t n, uintptr_t b, size_t m)
{
    if (!n || !m) return 0;
    if (n - 1u > UINTPTR_MAX - a || m - 1u > UINTPTR_MAX - b) return 1;
    return a <= b + (m - 1u) && b <= a + (n - 1u);
}

static int reserved_span(uintptr_t start, size_t bytes, const struct ep5_module *module,
                         const struct ep5_photo_core *core, const uint8_t *file,
                         size_t size, const void *config)
{
    return intersects(start, bytes, (uintptr_t)module, sizeof *module) ||
           intersects(start, bytes, (uintptr_t)core, sizeof *core) ||
           intersects(start, bytes, (uintptr_t)file, size) ||
           (config && intersects(start, bytes, (uintptr_t)config, 1));
}

static int owner_referenced(const struct ep5_module *module)
{
    const struct ep5_photo_core *core = module->env.core;
    uint32_t owner = module->env.owner;
    for (unsigned i = 0; i < EP5_PHOTO_MAX_EFFECTS; ++i) {
        if (core->owners[i] == owner || (i < core->count && core->slots[i].owner == owner))
            return 1;
    }
    return 0;
}

static void clear_module(struct ep5_module *module)
{
    for (uint32_t i = 0; i < module->load_info.memory_bytes; ++i)
        module->memory[i] = 0;
    *module = (struct ep5_module){0};
}

static int cleanup(struct ep5_module *module)
{
    struct ep5_photo_core *core = module->env.core;
    module->state = EP5_MODULE_CLEANUP;
    if (core->phase != EP5_PHOTO_IDLE) return EP5_CORE_BUSY;
    if (owner_referenced(module)) {
        int result = EP5_CORE_API_V1->photo_unregister(&module->env);
        if (result != EP5_CORE_OK) return result;
        if (owner_referenced(module)) return EP5_CORE_FAILED;
    }
    clear_module(module);
    return EP5_CORE_OK;
}

int ep5_module_start(struct ep5_module *module, struct ep5_photo_core *core,
                     const uint8_t *file, size_t size, uint8_t *arena, size_t capacity,
                     uint32_t execution_base, const void *config,
                     ep5_module_exec_sync exec_sync, void *sync_context)
{
    if (!module || !core || !file || !size || !arena || !capacity || !exec_sync ||
        !execution_base || capacity - 1u > UINT32_MAX - execution_base ||
        intersects((uintptr_t)module, sizeof *module, (uintptr_t)core, sizeof *core) ||
        intersects((uintptr_t)module, sizeof *module, (uintptr_t)file, size) ||
        intersects((uintptr_t)core, sizeof *core, (uintptr_t)file, size) ||
        (config && intersects((uintptr_t)module, sizeof *module, (uintptr_t)config, 1)) ||
        reserved_span((uintptr_t)arena, capacity, module, core, file, size, config) ||
        reserved_span(execution_base, capacity, module, core, file, size, config))
        return EP5_CORE_INVALID;
    if (module->state != EP5_MODULE_EMPTY || core->phase != EP5_PHOTO_IDLE) return EP5_CORE_BUSY;
    if (core->issued_owner == UINT32_MAX) return EP5_CORE_INVALID;

    struct ep5_loaded_plugin image;
    int result = ep5_plugin_load(file, size, arena, capacity, execution_base, &image);
    if (result != EP5_CORE_OK) return result;
    module->load_info = image;
    module->base = execution_base;
    module->memory = arena;
    module->state = EP5_MODULE_STARTING;
    result = ep5_core_plugin_env(&module->env, core, core->issued_owner + 1u);
    if (result != EP5_CORE_OK) {
        clear_module(module);
        return result;
    }
    if (exec_sync(sync_context, arena, image.memory_bytes, execution_base) != 1)
        result = EP5_CORE_FAILED;
    else if (core->phase != EP5_PHOTO_IDLE)
        result = EP5_CORE_BUSY;
    else {
        ep5_plugin_start_fn start = (ep5_plugin_start_fn)(uintptr_t)(execution_base + image.start_offset);
        result = start(&module->env, config);
        if (result == EP5_CORE_OK) {
            module->state = EP5_MODULE_ACTIVE;
            return EP5_CORE_OK;
        }
    }
    int retired = cleanup(module);
    if (retired != EP5_CORE_OK) return retired;
    return result < 0 ? result : EP5_CORE_FAILED;
}

int ep5_module_stop(struct ep5_module *module)
{
    if (!module || module->state == EP5_MODULE_EMPTY) return EP5_CORE_INVALID;
    if (module->state == EP5_MODULE_CLEANUP) return cleanup(module);
    if (module->state != EP5_MODULE_ACTIVE) return EP5_CORE_BUSY;
    struct ep5_photo_core *core = module->env.core;
    if (core->phase != EP5_PHOTO_IDLE) return EP5_CORE_BUSY;
    module->state = EP5_MODULE_STOPPING;
    ep5_plugin_stop_fn stop = (ep5_plugin_stop_fn)(uintptr_t)(module->base + module->load_info.stop_offset);
    int result = stop(&module->env);
    if (result != EP5_CORE_OK) {
        module->state = EP5_MODULE_ACTIVE;
        return result < 0 ? result : EP5_CORE_FAILED;
    }
    module->state = EP5_MODULE_CLEANUP;
    if (core->phase != EP5_PHOTO_IDLE) return EP5_CORE_BUSY;
    if (owner_referenced(module)) return EP5_CORE_FAILED;
    clear_module(module);
    return EP5_CORE_OK;
}

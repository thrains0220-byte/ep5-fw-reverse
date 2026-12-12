/* SPDX-License-Identifier: GPL-3.0-or-later
 * MN103 fixture: load the real grain-only E5P1 through the frozen loader and
 * module manager in exactly 3 KiB, then stop and reload it.
 */
#include "../../firmware/core/photo_core.h"
#include "../../firmware/core/plugin_loader.h"
#include "../../firmware/core/module_manager.h"
#include "../../firmware/core/plugin_config.h"

#define PLUGIN_FILE ((const uint8_t *)0x21000000u)
#define PAYLOAD ((const uint8_t *)0x21010000u)
#define FRAME ((uint8_t *)0x24000000u)
#define CONFIG ((volatile const uint32_t *)0x2f000000u)
#define RESULT ((volatile uint32_t *)0x2f000100u)
extern void ep5_probe_done(void);

struct backend_context {
    struct ep5_module *module;
    unsigned scenario;
};

static int claim_frame(void *context, uint32_t token, struct ep5_image *image,
                       unsigned *encoding)
{
    (void)context;
    (void)token;
    ++RESULT[4];
    image->data = FRAME;
    image->capacity = 32;
    image->width = 4;
    image->height = 4;
    image->stride = 8;
    *encoding = EP5_BT601_FULL_YUYV;
    return 1;
}

static int submit_frame(void *context, uint32_t token, int modified)
{
    struct backend_context *c = context;
    (void)token;
    ++RESULT[5];
    RESULT[13] = modified;
    RESULT[7] = ep5_module_stop(c->module) == EP5_CORE_BUSY;
    return 1;
}

static void discard_frame(void *context, uint32_t token)
{
    (void)context;
    (void)token;
    ++RESULT[6];
}

static int synchronize(void *context, uint8_t *memory, size_t bytes, uint32_t base)
{
    (void)context;
    (void)memory;
    (void)bytes;
    (void)base;
    return 1;
}

#define REQUIRE(test) do { if (!(test)) { RESULT[0] = __LINE__; goto done; } } while (0)

__attribute__((section(".text.probe")))
void ep5_probe(void)
{
    const struct ep5_plugin_runtime_config *config =
        (const struct ep5_plugin_runtime_config *)CONFIG;
    unsigned scenario = CONFIG[8];
    size_t plugin_bytes = CONFIG[9];
    uint32_t arena_base = CONFIG[10];
    uint8_t *arena = (uint8_t *)(uintptr_t)arena_base;
    struct ep5_photo_core core;
    struct ep5_module module = {0};
    struct ep5_plugin_env stale_env;
    struct ep5_frame_backend backend;
    struct backend_context context;
    uint32_t first, second;

    ep5_photo_core_init(&core);
    RESULT[8] = (uint32_t)ep5_module_start(&module, &core, PLUGIN_FILE, plugin_bytes,
                                           arena, 3072, arena_base, config,
                                           synchronize, &scenario);
    if (scenario == 1) {
        REQUIRE(RESULT[8] == (uint32_t)EP5_CORE_UNSUPPORTED);
        REQUIRE(module.state == EP5_MODULE_EMPTY && core.count == 0);
        REQUIRE(core.phase == EP5_PHOTO_IDLE);
        goto done;
    }
    REQUIRE(RESULT[8] == 0);
    REQUIRE(module.state == EP5_MODULE_ACTIVE && core.count == 1);

    first = ep5_core_photo_begin(&core, 4, 4);
    RESULT[1] = first;
    if (scenario == 2) {
        REQUIRE(first == 0);
        REQUIRE(core.phase == EP5_PHOTO_IDLE && core.armed == 0);
        REQUIRE(ep5_module_stop(&module) == EP5_CORE_OK);
        REQUIRE(core.count == 0);
        goto done;
    }
    REQUIRE(first != 0);
    REQUIRE(ep5_module_stop(&module) == EP5_CORE_BUSY);
    context.module = &module;
    context.scenario = scenario;
    backend.context = &context;
    backend.claim = claim_frame;
    backend.submit = submit_frame;
    backend.discard = discard_frame;
    RESULT[9] = (uint32_t)ep5_core_photo_ready(&core, first, &backend);
    REQUIRE(RESULT[9] == EP5_CORE_STYLED);
    REQUIRE(RESULT[4] == 1 && RESULT[5] == 1 && RESULT[6] == 0 && RESULT[7] == 1);

    stale_env = module.env;
    REQUIRE(ep5_module_stop(&module) == EP5_CORE_OK);
    REQUIRE(core.count == 0 && module.state == EP5_MODULE_EMPTY);

    RESULT[10] = (uint32_t)ep5_module_start(&module, &core, PLUGIN_FILE, plugin_bytes,
                                            arena, 3072, arena_base, config,
                                            synchronize, &scenario);
    REQUIRE(RESULT[10] == 0);
    RESULT[12] = module.env.owner != stale_env.owner;
    REQUIRE(RESULT[12]);
    second = ep5_core_photo_begin(&core, 4, 4);
    RESULT[2] = second;
    REQUIRE(second && second != first);
    RESULT[11] = (uint32_t)ep5_core_photo_ready(&core, second, &backend);
    REQUIRE(RESULT[11] == EP5_CORE_STYLED);
    REQUIRE(RESULT[4] == 2 && RESULT[5] == 2 && RESULT[6] == 0);
    RESULT[14] = RESULT[13];
    REQUIRE(ep5_module_stop(&module) == EP5_CORE_OK);
    REQUIRE(core.count == 0 && core.phase == EP5_PHOTO_IDLE);
    RESULT[3] = core.count;

done:
    ep5_probe_done();
}

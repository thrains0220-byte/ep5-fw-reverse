/* Host-only lifecycle fixture. The loader stub below reports the offsets of
 * two functions already linked into this test. The separate writable arena
 * models residency. This does not load a package or establish executable
 * mappings; those operations are covered by the MN103 integration tests. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "module_manager.h"

enum scenario { NORMAL, START_FAILS, STOP_FAILS, STOP_LEAKS };

struct fixture {
    struct ep5_photo_core core;
    struct ep5_module module;
    uint8_t file[64], arena[8192];
    enum scenario scenario;
    int sync_result;
    uint32_t base, bytes;
    unsigned loads, syncs, starts, stops;
};

static struct fixture *fixture;

static int unchanged(void *context, const struct ep5_photo_pass *pass)
{
    (void)context;
    (void)pass;
    return EP5_CORE_OK;
}

static int register_effect(const struct ep5_plugin_env *env)
{
    const struct ep5_photo_effect effect = {
        sizeof effect, EP5_PHOTO_PACKED422, 0, NULL, NULL, unchanged, NULL
    };
    return env->api->photo_register(env, &effect);
}

static int linked_start(const struct ep5_plugin_env *env, const void *config)
{
    assert(config == &fixture->scenario);
    ++fixture->starts;
    assert(register_effect(env) == EP5_CORE_OK);
    if (fixture->scenario == START_FAILS) {
        assert(register_effect(env) == EP5_CORE_OK);
        return EP5_CORE_FAILED;
    }
    return EP5_CORE_OK;
}

static int linked_stop(const struct ep5_plugin_env *env)
{
    ++fixture->stops;
    if (fixture->scenario == STOP_FAILS) return EP5_CORE_FAILED;
    if (fixture->scenario == STOP_LEAKS) return EP5_CORE_OK;
    return env->api->photo_unregister(env);
}

int ep5_plugin_load(const uint8_t *file, size_t size, uint8_t *memory, size_t capacity,
                    uint32_t base, struct ep5_loaded_plugin *out)
{
    assert(file == fixture->file && size == sizeof fixture->file);
    assert(memory == fixture->arena && capacity >= fixture->bytes && base == fixture->base);
    ++fixture->loads;
    memset(memory, 0x5a, fixture->bytes);
    out->start_offset = (uint32_t)((uintptr_t)linked_start - base);
    out->stop_offset = (uint32_t)((uintptr_t)linked_stop - base);
    out->memory_bytes = fixture->bytes;
    return EP5_CORE_OK;
}

static int sync_outcome(void *context, uint8_t *memory, size_t bytes, uint32_t base)
{
    assert(context == fixture && memory == fixture->arena && bytes == fixture->bytes);
    assert(base == fixture->base && memory[0] == 0x5a && memory[bytes-1] == 0x5a);
    ++fixture->syncs;
    return fixture->sync_result;
}

static int start_with(uint8_t *memory, size_t capacity, const void *config)
{
    return ep5_module_start(&fixture->module, &fixture->core, fixture->file, sizeof fixture->file,
                            memory, capacity, fixture->base, config, sync_outcome, fixture);
}

static int start(void)
{
    return start_with(fixture->arena, sizeof fixture->arena, &fixture->scenario);
}

static void check_arena(uint8_t expected)
{
    for (unsigned i = 0; i < fixture->bytes; ++i) assert(fixture->arena[i] == expected);
    for (size_t i = fixture->bytes; i < sizeof fixture->arena; ++i) assert(fixture->arena[i] == 0xa5);
}

static unsigned owners(void)
{
    unsigned n = 0;
    for (unsigned i = 0; i < EP5_PHOTO_MAX_EFFECTS; ++i) n += fixture->core.owners[i] != 0;
    return n;
}

static void sync_failure(void)
{
    fixture->sync_result = 0;
    assert(start() == EP5_CORE_FAILED);
    assert(fixture->loads == 1 && fixture->syncs == 1 && fixture->starts == 0 && fixture->stops == 0);
    assert(fixture->module.state == EP5_MODULE_EMPTY && fixture->core.count == 0 && owners() == 0);
    check_arena(0);
}

static void partial_start(void)
{
    struct ep5_plugin_env other;
    assert(ep5_core_plugin_env(&other, &fixture->core, 8) == EP5_CORE_OK);
    assert(register_effect(&other) == EP5_CORE_OK);
    fixture->scenario = START_FAILS;
    assert(start() == EP5_CORE_FAILED && fixture->starts == 1 && fixture->stops == 0);
    assert(fixture->module.state == EP5_MODULE_EMPTY && fixture->core.count == 1 && owners() == 1);
    assert(fixture->core.slots[0].owner == other.owner);
    check_arena(0);
    uint32_t retired_owner = fixture->core.issued_owner;
    fixture->scenario = NORMAL;
    assert(start() == EP5_CORE_OK && fixture->module.env.owner > retired_owner);
    assert(ep5_module_stop(&fixture->module) == EP5_CORE_OK);
    assert(other.api->photo_unregister(&other) == EP5_CORE_OK && owners() == 0);
}

static void stop_failure(void)
{
    assert(start() == EP5_CORE_OK);
    fixture->scenario = STOP_FAILS;
    assert(ep5_module_stop(&fixture->module) == EP5_CORE_FAILED && fixture->stops == 1);
    assert(fixture->module.state == EP5_MODULE_ACTIVE && fixture->core.count == 1 && owners() == 1);
    check_arena(0x5a);
    fixture->scenario = NORMAL;
    assert(ep5_module_stop(&fixture->module) == EP5_CORE_OK && fixture->stops == 2);
    assert(fixture->module.state == EP5_MODULE_EMPTY && !fixture->core.count && !owners());
    check_arena(0);
}

static void stop_with_callbacks(void)
{
    assert(start() == EP5_CORE_OK);
    fixture->scenario = STOP_LEAKS;
    assert(ep5_module_stop(&fixture->module) == EP5_CORE_FAILED && fixture->stops == 1);
    assert(fixture->module.state == EP5_MODULE_CLEANUP && fixture->core.count == 1 && owners() == 1);
    check_arena(0x5a);
    assert(ep5_module_stop(&fixture->module) == EP5_CORE_OK && fixture->stops == 1);
    assert(fixture->module.state == EP5_MODULE_EMPTY && !fixture->core.count && !owners());
    check_arena(0);
}

static void busy_capture(void)
{
    assert(start() == EP5_CORE_OK);
    uint32_t token = ep5_core_photo_begin(&fixture->core, 2, 1);
    assert(token && ep5_module_stop(&fixture->module) == EP5_CORE_BUSY && fixture->stops == 0);
    assert(ep5_core_photo_wait_failed(&fixture->core, token) == EP5_CORE_OK);
    assert(ep5_module_stop(&fixture->module) == EP5_CORE_BUSY && fixture->stops == 0);
    check_arena(0x5a);
    assert(ep5_core_photo_terminated(&fixture->core, token) == EP5_CORE_OK);
    assert(ep5_module_stop(&fixture->module) == EP5_CORE_OK && fixture->stops == 1);
    check_arena(0);
}

static void exhausted_owner(void)
{
    fixture->core.issued_owner = UINT32_MAX - 1u;
    assert(start() == EP5_CORE_OK && fixture->module.env.owner == UINT32_MAX);
    assert(ep5_module_stop(&fixture->module) == EP5_CORE_OK);
    assert(start() == EP5_CORE_INVALID && fixture->core.issued_owner == UINT32_MAX);
    assert(fixture->loads == 1 && fixture->syncs == 1 && fixture->starts == 1);
    assert(fixture->module.state == EP5_MODULE_EMPTY && !owners());
}

static void overlapping_arena(void)
{
    assert(start_with((uint8_t *)&fixture->core, sizeof fixture->core, NULL) == EP5_CORE_INVALID);
    assert(start_with(fixture->arena, sizeof fixture->arena, fixture->arena + 5) == EP5_CORE_INVALID);
    assert(start_with((uint8_t *)&fixture->module, sizeof fixture->module, NULL) == EP5_CORE_INVALID);
    assert(start_with(fixture->file + 2, sizeof fixture->file - 2, NULL) == EP5_CORE_INVALID);
    assert(fixture->module.state == EP5_MODULE_EMPTY && !fixture->loads && !fixture->syncs);
    assert(!fixture->starts && !fixture->stops && !owners());
    check_arena(0xa5);
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    struct fixture f = {0};
    fixture = &f;
    ep5_photo_core_init(&f.core);
    memset(f.arena, 0xa5, sizeof f.arena);
    uintptr_t a = (uintptr_t)linked_start, b = (uintptr_t)linked_stop;
    uintptr_t low = (a < b ? a : b) & ~(uintptr_t)3u;
    uintptr_t high = a > b ? a : b;
    assert(low && high <= UINT32_MAX && high - low + 1u < sizeof f.arena);
    f.base = (uint32_t)low;
    f.bytes = (uint32_t)(high - low + 1u);
    f.sync_result = 1;
    const struct { const char *name; void (*test)(void); } cases[] = {
        {"sync_failure", sync_failure}, {"partial_start", partial_start},
        {"stop_failure", stop_failure}, {"stop_with_callbacks", stop_with_callbacks},
        {"busy_capture", busy_capture}, {"exhausted_owner", exhausted_owner},
        {"overlapping_arena", overlapping_arena}
    };
    for (size_t i = 0; i < sizeof cases / sizeof cases[0]; ++i) {
        if (strcmp(argv[1], cases[i].name) == 0) {
            cases[i].test();
            puts(cases[i].name);
            return 0;
        }
    }
    return 2;
}

/* SPDX-License-Identifier: GPL-3.0-or-later
 * State-machine fault fixture. All input is inert host data. "enter" only
 * records a call and returns a test pointer. No contents are ever executed.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "bootstrap.h"

enum { HEADER = 64, BODY = 5001, MEMORY = 14000, SLICE = 4096 };
static const char *fault;
static unsigned operations, opens, closes, syncs, enters, reads, zero_ticks;
static unsigned position, available;
static int live;
static uint8_t stream[HEADER + BODY], destination[MEMORY + 1];
static struct ep5_bootstrap state;
static const struct ep5_native_ops *answer;
static int token;

static void check(int ok, int line)
{
    if (!ok) {
        fprintf(stderr, "%s line %d phase %u pos %u opens %u closes %u syncs %u enters %u\n",
                fault, line, state.phase, position, opens, closes, syncs, enters);
        exit(1);
    }
}
#define CHECK(expr) check(!!(expr), __LINE__)
static int is(const char *s) { return strcmp(s, fault) == 0; }
static void handle(void *h) { CHECK(live && h == &token); ++operations; }

static void *open_file(const char *path, const char *mode)
{
    CHECK(!live && state.phase == EP5_CORE_OPEN);
    CHECK(strcmp(path, "C:\\EP5MODS\\CORE.BIN") == 0 && strcmp(mode, "rb") == 0);
    ++operations;
    ++opens;
    if (is("open")) return NULL;
    live = 1;
    position = 0;
    return &token;
}

static int32_t seek_file(void *h, int32_t offset, uint32_t origin)
{
    handle(h);
    CHECK(offset == 0);
    if (state.phase == EP5_CORE_SEEK_END) {
        CHECK(origin == 1);
        position = sizeof stream;
        return is("seek_end") ? -1 : 0;
    }
    CHECK(state.phase == EP5_CORE_REWIND && origin == 2);
    position = 0;
    return is("rewind") ? -1 : 0;
}

static int32_t tell_file(void *h)
{
    handle(h);
    if (state.phase == EP5_CORE_SIZE) {
        if (is("size_error")) return -1;
        if (is("small")) return HEADER - 1;
        if (is("large")) return HEADER + MEMORY + 1;
        if (is("extra_byte")) return (int32_t)sizeof stream + 1;
    } else {
        CHECK(state.phase == EP5_CORE_POSITION);
        if (is("tell_error")) return -1;
        if (is("position")) return (int32_t)position - 1;
    }
    return (int32_t)position;
}

static int32_t read_file(void *out, uint32_t unit, uint32_t n, void *h)
{
    handle(h);
    ++reads;
    CHECK(unit == 1 && n && n <= SLICE && position <= available);
    if (state.phase == EP5_CORE_HEADER) {
        CHECK(n == HEADER - position);
        if (is("header_error")) return -1;
        if (is("header_overread")) return (int32_t)n + 1;
        if (n > 17) n = 17;
    } else {
        CHECK(state.phase == EP5_CORE_BODY && position >= HEADER);
        if (is("body_error")) return -1;
        if (is("body_overread")) return (int32_t)n + 1;
        if (n > 1009) n = 1009;
    }
    if (n > available - position) n = available - position;
    memcpy(out, stream + position, n);
    position += n;
    return (int32_t)n;
}

static int32_t close_file(void *h)
{
    handle(h);
    ++closes;
    live = 0;
    return is("close") || is("cleanup_close") ? -1 : 0;
}

static int sync_memory(void *unused, uint8_t *data, size_t n, uint32_t base)
{
    (void)unused;
    CHECK(state.phase == EP5_CORE_SYNC && !live && closes && destination == data);
    CHECK(n == (is("no_bss") ? BODY : MEMORY) &&
          base == EP5_RUNTIME_BASE && destination[MEMORY] == 0xa5);
    CHECK(memcmp(data, stream + HEADER, BODY) == 0);
    for (size_t i = BODY; i < n; ++i) CHECK(data[i] == 0);
    ++operations;
    ++syncs;
    if (is("sync_zero")) return 0;
    if (is("sync_negative")) return -1;
    return 1;
}

static int32_t write_file(const void *source, uint32_t size, uint32_t count, void *file)
{
    CHECK(!source || size == 1);
    CHECK(!file);
    return (int32_t)(size * count);
}

static const struct ep5_boot_api api = {
    .bytes = sizeof api, .abi = EP5_BOOT_ABI, .profile = EP5_PROFILE_E108_18,
    .open = open_file, .read = read_file, .write = write_file, .close = close_file,
    .tell = tell_file, .seek = seek_file, .exec_sync = sync_memory
};

static const struct ep5_native_ops *observe_entry(void *context, uint32_t address,
                                                   const struct ep5_boot_api *input)
{
    CHECK(context == &token && input == &api && !live && state.ops == NULL);
    CHECK(state.phase == EP5_CORE_START && address == state.platform.execution_base + state.entry);
    ++operations;
    ++enters;
    return answer;
}

static void setup(void)
{
    struct ep5_bootstrap_platform p = {
        .api = &api, .destination = destination, .capacity = MEMORY,
        .execution_base = EP5_RUNTIME_BASE, .context = &token, .enter = observe_entry
    };
    CHECK(ep5_bootstrap_init(&state, &p) == 0);
    memset(destination, 0xa5, sizeof destination);
}

static void tick(void)
{
    unsigned phase = state.phase, old_used = state.used, before = operations;
    CHECK(ep5_bootstrap_tick(&state) == state.phase && operations - before <= 1);
    if (phase == EP5_CORE_ZERO) {
        ++zero_ticks;
        CHECK(state.used >= old_used && state.used - old_used <= SLICE);
        CHECK(old_used < state.memory || state.phase == EP5_CORE_SYNC);
        CHECK(opens > 1 || state.used == MEMORY || destination[state.used] == 0xa5);
    }
    CHECK(destination[MEMORY] == 0xa5);
    CHECK(state.phase == EP5_CORE_RUNNING || state.ops == NULL);
}

static void finish(void)
{
    unsigned steps = 0;
    while (state.phase != EP5_CORE_BAD && state.phase != EP5_CORE_RUNNING) {
        CHECK(++steps <= 100);
        CHECK(ep5_bootstrap_retry(&state) != 0);
        tick();
    }
    unsigned before = operations;
    tick();
    CHECK(operations == before && !live && !state.file);
}

/* Isolate the entry-result validator in an ordinary, aligned host data
 * object. Its members contain address tokens and are never called. */
static union {
    struct ep5_native_ops ops;
    uint8_t bytes[512];
} model;

static void entry_case(void)
{
    size_t size = sizeof model.ops;
    uintptr_t base = (uintptr_t)&model, inside = base + sizeof model - 1;
    CHECK(base <= UINT32_MAX && size + 1 < sizeof model);
    state.phase = EP5_CORE_START;
    state.platform.execution_base = (uint32_t)base;
    state.initialized = sizeof model;
    state.entry = 0;
    model.ops.bytes = (uint32_t)size;
    model.ops.abi = EP5_BOOT_ABI;
    unsigned bad_index = 99, index = 0;
    if (strncmp(fault,"callback_",9) == 0) bad_index = (unsigned)strtoul(fault + 9, NULL, 10);
#define TOKEN(member) do { \
    uintptr_t value = index++ == bad_index ? inside + 1 : inside; \
    CHECK(sizeof model.ops.member == sizeof value); \
    memcpy(&model.ops.member, &value, sizeof value); \
} while (0)
    TOKEN(file_tick); TOKEN(before_send); TOKEN(sent); TOKEN(wait); TOKEN(before_jpeg);
    TOKEN(before_release); TOKEN(released); TOKEN(list); TOKEN(caller_status); TOKEN(ui_tick);
#undef TOKEN
    answer = &model.ops;
    if (is("ops_null")) answer = NULL;
    if (is("ops_below")) answer = (const void *)(base - 1);
    if (is("ops_partial")) answer = (const void *)(base + sizeof model - size + 1);
    if (is("ops_unaligned")) answer = (const void *)(base + 1);
    if (is("ops_abi")) ++model.ops.abi;
    if (is("ops_bytes")) --model.ops.bytes;
    if (is("callback_null")) model.ops.file_tick = NULL;
    finish();
    CHECK(enters == 1 && ep5_bootstrap_retry(&state) != 0);
    if (is("ops_valid")) CHECK(state.phase == EP5_CORE_RUNNING && state.ops == &model.ops);
    else CHECK(state.phase == EP5_CORE_BAD && state.ops == NULL);
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    fault = argv[1];
    setup();
    if (strncmp(fault,"ops_",4) == 0 || strncmp(fault,"callback_",9) == 0) {
        entry_case();
    } else {
        CHECK(fread(stream, 1, HEADER, stdin) == HEADER);
        for (unsigned i = 0; i < BODY; ++i) stream[HEADER+i] = (uint8_t)(3u*i+7u);
        available = sizeof stream;
        if (is("short_header")) available = 63;
        if (is("short_body") || is("cleanup_close")) --available;
        if (is("corrupt_body") || is("retry_recovery")) stream[sizeof stream-1] ^= 1;
        finish();
        CHECK(state.phase == EP5_CORE_BAD && opens == 1 && closes == (unsigned)!is("open"));
        if (is("through_entry") || is("no_bss")) {
            CHECK(enters == 1 && syncs == 1 && zero_ticks == (is("no_bss") ? 1u : 3u) && reads > 4);
            CHECK(ep5_bootstrap_retry(&state) != 0);
        } else if (is("retry_recovery")) {
            CHECK(enters == 0 && syncs == 0 && ep5_bootstrap_retry(&state) == 0 && !state.ops);
            stream[sizeof stream-1] ^= 1;
            finish();
            CHECK(opens == 2 && closes == 2 && enters == 1 && syncs == 1 && !state.ops);
            CHECK(ep5_bootstrap_retry(&state) != 0);
        } else {
            CHECK(enters == 0 && syncs == (unsigned)(is("sync_zero") || is("sync_negative")));
            CHECK(ep5_bootstrap_retry(&state) == 0 && state.phase == EP5_CORE_OPEN && !state.ops);
            /* Retry the same failure, including any prior partial copy. */
            finish();
            CHECK(enters == 0 && opens == 2 && !state.ops);
        }
    }
    puts(fault);
    return 0;
}

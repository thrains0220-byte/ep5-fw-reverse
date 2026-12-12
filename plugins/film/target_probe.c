/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host-side MN103 emulator mapping for plugins/film/target_fixture.c. All
 * addresses are synthetic emulator mappings, not camera RAM proposals.
 */
#include "emu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CORE 0x20000000u
#define CORE_BYTES 0x10000u
#define STACK 0x10000000u
#define PLUGIN_FILE 0x21000000u
#define PAYLOAD 0x21010000u
#define FRAME 0x24000000u
#define CONFIG 0x2f000000u
#define RESULT 0x2f000100u

static uint8_t core[CORE_BYTES], stack[65536], plugin_file[4096], payload[64];
static uint8_t arena[3072], frame[32], config[128], result[64];
static unsigned code_bytes, plugin_bytes, arena_base, starts, stops, stopped;
uint64_t emu_ns;
void soc_tick(uint64_t elapsed) { emu_ns += elapsed; }
uint64_t soc_next_event(void) { return emu_ns + 1; }

static int within(uint32_t a, uint32_t n, uint32_t b, uint32_t z)
{
    return a >= b && (uint64_t)a + n <= (uint64_t)b + z;
}

uint8_t *mem_host(uint32_t a, uint32_t n)
{
    if (within(a, n, CORE, CORE_BYTES)) return core + a - CORE;
    if (within(a, n, STACK, sizeof stack)) return stack + a - STACK;
    if (within(a, n, PLUGIN_FILE, plugin_bytes)) return plugin_file + a - PLUGIN_FILE;
    if (within(a, n, PAYLOAD, sizeof payload)) return payload + a - PAYLOAD;
    if (within(a, n, arena_base, sizeof arena)) return arena + a - arena_base;
    if (within(a, n, FRAME, sizeof frame)) return frame + a - FRAME;
    if (within(a, n, CONFIG, sizeof config)) return config + a - CONFIG;
    if (within(a, n, RESULT, sizeof result)) return result + a - RESULT;
    return NULL;
}

uint32_t mem_rd(uint32_t a, int n)
{
    uint8_t *p = mem_host(a, n);
    uint32_t v = 0;
    if (!p) emu_abort(PC, "unmapped read %08x", a);
    for (int i = 0; i < n; ++i) v |= (uint32_t)p[i] << (8 * i);
    return v;
}

void mem_wr(uint32_t a, uint32_t v, int n)
{
    uint8_t *p;
    if (!within(a, n, STACK, sizeof stack) && !within(a, n, arena_base, sizeof arena) &&
        !within(a, n, FRAME, sizeof frame) && !within(a, n, RESULT, sizeof result))
        emu_abort(PC, "unqualified write %08x", a);
    p = mem_host(a, n);
    if (!p) emu_abort(PC, "unmapped write %08x", a);
    for (int i = 0; i < n; ++i) p[i] = (uint8_t)(v >> (8 * i));
}

void mem_misaligned(uint32_t a, int n, int w)
{
    emu_abort(PC, "misaligned %08x %d %d", a, n, w);
}

static uint32_t little(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static uint32_t start_address(void)
{
    return plugin_bytes >= 64 ? arena_base + little(plugin_file + 32) : 0;
}

static uint32_t stop_address(void)
{
    return plugin_bytes >= 64 ? arena_base + little(plugin_file + 36) : 0;
}

int hle_is_hook(uint32_t a)
{
    return a == 0x2000fff0u || a == start_address() || a == stop_address();
}

int hle_check(cpu_t *cpu)
{
    uint32_t pc = cpu->regs[REG_PC];
    if (pc == 0x2000fff0u) { stopped = emu_stop = 1; return 1; }
    if (pc == start_address()) ++starts;
    if (pc == stop_address()) ++stops;
    return 0;
}

static unsigned read_file(const char *name, uint8_t *out, size_t capacity)
{
    FILE *f = fopen(name, "rb");
    size_t n;
    if (!f) exit(2);
    n = fread(out, 1, capacity, f);
    if (fgetc(f) != EOF || ferror(f)) { fclose(f); exit(2); }
    fclose(f);
    return n;
}

static void put(uint8_t *out, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i) out[i] = (uint8_t)(value >> (8 * i));
}

int main(int argc, char **argv)
{
    unsigned scenario;
    if (argc != 6) return 2;
    code_bytes = read_file(argv[1], core, sizeof core);
    plugin_bytes = read_file(argv[2], plugin_file, sizeof plugin_file);
    if (!code_bytes || plugin_bytes < 64 || plugin_bytes > 3072) return 2;
    scenario = (unsigned)strtoul(argv[3], NULL, 0);
    arena_base = (uint32_t)strtoul(argv[4], NULL, 0);
    if (scenario > 2 || (arena_base != 0x22000000u && arena_base != 0x22400000u)) return 2;

    memset(arena, 0xa5, sizeof arena);
    memset(payload, 0, sizeof payload);
    put(payload, scenario == 2 ? 0u : 256u);
    payload[4] = 100;
    if (scenario == 1) payload[5] = 1;
    for (unsigned i = 0; i < sizeof frame; ++i)
        frame[i] = (uint8_t)(76u + (i * 37u) % 128u);

    /* 32-bit ep5_plugin_runtime_config: header, payload, scratch, size. */
    put(config + 0, 24);
    put(config + 4, 1);
    put(config + 8, 1);
    put(config + 12, PAYLOAD);
    put(config + 16, 0);
    put(config + 20, 0);
    put(config + 32, scenario);
    put(config + 36, plugin_bytes);
    put(config + 40, arena_base);

    cpus[0].running = 1;
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_PC] = CORE;
    cpus[0].regs[REG_SP] = STACK + 0xff00;
    cpu_run(30000000, 0);
    if (!stopped) {
        fprintf(stderr, "no completion pc=%08x\n", cpus[0].regs[REG_PC]);
        return 1;
    }
    FILE *f = fopen(argv[5], "wb");
    if (!f || fwrite(frame, 1, sizeof frame, f) != sizeof frame || fclose(f)) return 2;
    printf("{\"result\":%u,\"token\":%u,\"next_token\":%u,\"remaining_effects\":%u,"
           "\"claims\":%u,\"submits\":%u,\"discards\":%u,\"busy_stop\":%u,"
           "\"start_result\":%d,\"photo_result\":%d,\"reload_start_result\":%d,"
           "\"reload_photo_result\":%d,\"owner_changed\":%u,\"modified\":%u,"
           "\"reload_modified\":%u,\"plugin_starts\":%u,\"plugin_stops\":%u,"
           "\"instructions\":%llu}\n",
           mem_rd(RESULT, 4), mem_rd(RESULT + 4, 4), mem_rd(RESULT + 8, 4),
           mem_rd(RESULT + 12, 4), mem_rd(RESULT + 16, 4), mem_rd(RESULT + 20, 4),
           mem_rd(RESULT + 24, 4), mem_rd(RESULT + 28, 4),
           (int32_t)mem_rd(RESULT + 32, 4), (int32_t)mem_rd(RESULT + 36, 4),
           (int32_t)mem_rd(RESULT + 40, 4), (int32_t)mem_rd(RESULT + 44, 4),
           mem_rd(RESULT + 48, 4), mem_rd(RESULT + 52, 4), mem_rd(RESULT + 56, 4),
           starts, stops, (unsigned long long)cpus[0].icount);
    return mem_rd(RESULT, 4) ? 1 : 0;
}

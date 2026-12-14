/* SPDX-License-Identifier: GPL-3.0-or-later
 * W9 MN103 UI-module smoke harness. Loads the fixture core, the independently
 * built camera-UI E5P1 package and a model SD card blob into the pinned MN103
 * CPU, runs the owner flow, and reports the result words plus a stack
 * high-water estimate (0xa5 pattern scan of the emulator stack). Synthetic
 * mappings only; never proposed executable camera RAM. */
#include "emu.h"
#define CORE 0x20000000u
#define CORE_BYTES 0x10000u
#define STACK 0x10000000u
#define STACK_BYTES 0x10000u
#define UIFILE 0x21000000u
#define CARD 0x23000000u
#define CARD_BYTES 0x80000u
#define CONFIG 0x2f000000u
#define RESULT 0x2f000100u
#define SCRATCH 0x2f000200u
/* W18: the ART bridge reads the language-bank selector and table before it
 * touches slot 58, so the model maps that stock RAM window zero-filled. A zero
 * table is exactly the "resource loader has not run" state the bridge must
 * decline, which is what this harness now measures. */
#define STOCK_GLOBALS 0x602b7000u
#define STOCK_GLOBALS_BYTES 0x8000u
static uint8_t core[CORE_BYTES], stack[STACK_BYTES], ui_file[0x10000];
static uint8_t card[CARD_BYTES], arenas[0x40000], stock_globals[STOCK_GLOBALS_BYTES];
static uint8_t config[64], result[128], scratch[64];
static uint32_t arena_base;
static unsigned stopped, code_bytes, ui_bytes, card_bytes;
static unsigned starts, stops;
uint64_t emu_ns;
void soc_tick(uint64_t elapsed) { emu_ns += elapsed; }
uint64_t soc_next_event(void) { return emu_ns + 1; }
static int within(uint32_t a, uint32_t n, uint32_t b, uint32_t z)
{ return a >= b && (uint64_t)a + n <= (uint64_t)b + z; }
uint8_t *mem_host(uint32_t a, uint32_t n)
{
    if (within(a, n, CORE, CORE_BYTES)) return core + a - CORE;
    if (within(a, n, STACK, STACK_BYTES)) return stack + a - STACK;
    if (within(a, n, UIFILE, ui_bytes)) return ui_file + a - UIFILE;
    if (within(a, n, CARD, card_bytes)) return card + a - CARD;
    if (within(a, n, arena_base, sizeof arenas)) return arenas + a - arena_base;
    if (within(a, n, CONFIG, sizeof config)) return config + a - CONFIG;
    if (within(a, n, RESULT, sizeof result)) return result + a - RESULT;
    if (within(a, n, SCRATCH, sizeof scratch)) return scratch + a - SCRATCH;
    if (within(a, n, STOCK_GLOBALS, STOCK_GLOBALS_BYTES))
        return stock_globals + a - STOCK_GLOBALS;
    return NULL;
}
uint32_t mem_rd(uint32_t a, int n)
{ uint8_t *p = mem_host(a, n); if (!p) emu_abort(PC, "unmapped read %08x", a);
  uint32_t v = 0; for (int i = 0; i < n; ++i) v |= (uint32_t)p[i] << (8 * i); return v; }
void mem_wr(uint32_t a, uint32_t v, int n)
{
    if (!within(a, n, CORE, CORE_BYTES) && !within(a, n, STACK, STACK_BYTES) &&
        !within(a, n, arena_base, sizeof arenas) && !within(a, n, CARD, card_bytes) &&
        !within(a, n, RESULT, sizeof result) && !within(a, n, SCRATCH, sizeof scratch))
        emu_abort(PC, "unqualified write %08x", a);
    uint8_t *p = mem_host(a, n); if (!p) emu_abort(PC, "unmapped write %08x", a);
    for (int i = 0; i < n; ++i) p[i] = (uint8_t)(v >> (8 * i));
}
void mem_misaligned(uint32_t a, int n, int w) { emu_abort(PC, "misaligned %08x %d %d", a, n, w); }
static uint32_t little(const uint8_t *p)
{ return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
int hle_is_hook(uint32_t a)
{ return a == 0x2000fff0u ||
    (ui_bytes >= 64 && (a == arena_base + little(ui_file + 32) || a == arena_base + little(ui_file + 36))); }
int hle_check(cpu_t *cpu)
{
    uint32_t pc = cpu->regs[REG_PC];
    if (pc == 0x2000fff0u) { stopped = emu_stop = 1; return 1; }
    if (pc == arena_base + little(ui_file + 32)) ++starts;
    if (pc == arena_base + little(ui_file + 36)) ++stops;
    return 0; /* observe, then execute the actual module instructions */
}
static unsigned read_file(const char *name, uint8_t *out, size_t capacity)
{ FILE *f = fopen(name, "rb"); if (!f) exit(2);
  size_t n = fread(out, 1, capacity, f);
  if (fgetc(f) != EOF || ferror(f)) { fclose(f); exit(2); } fclose(f); return n; }
static void put(uint8_t *out, uint32_t value) { for (unsigned i = 0; i < 4; ++i) out[i] = value >> (8 * i); }
int main(int argc, char **argv)
{
    if (argc != 13) return 2;
    code_bytes = read_file(argv[1], core, sizeof core);
    ui_bytes = read_file(argv[2], ui_file, sizeof ui_file);
    card_bytes = read_file(argv[3], card, sizeof card);
    if (!code_bytes || !ui_bytes || !card_bytes) return 2;
    arena_base = strtoul(argv[4], NULL, 0);
    uint32_t scenario = strtoul(argv[5], NULL, 0);
    uint32_t state_off = strtoul(argv[6], NULL, 0);
    uint32_t gui_bind = strtoul(argv[7], NULL, 0);
    uint32_t gui_object = strtoul(argv[8], NULL, 0);
    uint32_t mount = strtoul(argv[9], NULL, 0);
    uint32_t plugin_count = strtoul(argv[10], NULL, 0);
    uint32_t flags = strtoul(argv[11], NULL, 0);
    if (arena_base != 0x22000000u && arena_base != 0x22400000u) return 2;
    memset(arenas, 0xa5, sizeof arenas);
    memset(stack, 0xa5, sizeof stack);
    put(config, ui_bytes); put(config + 4, arena_base); put(config + 8, scenario);
    put(config + 12, state_off); put(config + 16, card_bytes); put(config + 20, mount);
    put(config + 24, plugin_count); put(config + 28, flags);
    put(config + 32, gui_bind); put(config + 36, gui_object);
    cpus[0].running = 1; cpus[0].irq_level = 7;
    cpus[0].regs[REG_PC] = CORE; cpus[0].regs[REG_SP] = STACK + 0xff00;
    cpu_run(60000000, 0);
    if (!stopped) { fprintf(stderr, "no completion pc=%08x\n", cpus[0].regs[REG_PC]); return 1; }
    /* Stack high-water: lowest touched byte below the initial SP. */
    unsigned first = STACK_BYTES;
    for (unsigned i = 0; i < 0xff00; ++i) if (stack[i] != 0xa5) { first = i; break; }
    unsigned high_water = first <= 0xff00 ? 0xff00 - first : 0;
    FILE *f = fopen(argv[12], "wb");
    if (!f || fwrite(card, 1, card_bytes, f) != card_bytes || fclose(f)) return 2;
    printf("{\"result\":%u,\"phase\":%u,\"lut_number\":%u,\"lut_crc\":%u,\"film_percent\":%u,"
           "\"plugin_gate_bits\":%u,\"persist_magic\":%u,\"reload_film\":%u,\"reload_lut\":%u,"
           "\"gui_ok\":%u,\"opened\":%u,\"closed\":%u,\"store_loads\":%u,\"store_replaces\":%u,"
           "\"reload_cfg_state\":%u,\"plugin_starts\":%u,\"plugin_stops\":%u,"
           "\"stack_high_water_bytes\":%u,\"instructions\":%llu}\n",
           mem_rd(RESULT, 4), mem_rd(RESULT + 4, 4), mem_rd(RESULT + 8, 4), mem_rd(RESULT + 12, 4),
           mem_rd(RESULT + 16, 4), mem_rd(RESULT + 20, 4), mem_rd(RESULT + 24, 4), mem_rd(RESULT + 28, 4),
           mem_rd(RESULT + 32, 4), mem_rd(RESULT + 36, 4), mem_rd(RESULT + 40, 4), mem_rd(RESULT + 44, 4),
           mem_rd(RESULT + 48, 4), mem_rd(RESULT + 52, 4), mem_rd(RESULT + 56, 4),
           starts, stops, high_water, (unsigned long long)cpus[0].icount);
    return mem_rd(RESULT, 4) ? 1 : 0;
}
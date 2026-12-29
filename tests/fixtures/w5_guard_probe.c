/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host-side MN103 emulator mapping for tests/fixtures/w5_guard_target.c. All
 * addresses are synthetic emulator mappings, not camera RAM proposals.
 */
#include "emu.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CORE 0x20000000u
#define CORE_BYTES 0x10000u
#define STACK 0x10000000u
#define LOW 0x00000000u
#define LOW_BYTES 0x10000u
#define CONTROL 0x2f000000u
#define CONTROL_BYTES 0x400u
/* The stock power-on factor global sits at 0x60523a04 in the pinned MAIN image.
 * The fixture maps only that word, so the production probe can read it; it is a
 * synthetic emulator mapping, not a camera RAM proposal. */
#define FACTOR 0x60523a00u
#define FACTOR_BYTES 0x10u
/* W19: the language-bank selector/table window and the stock ART record table
 * live outside the fixture's code image. Both are mapped zero-filled, exactly
 * the "resource loader has not run" state, so the bank repoint declines without
 * writing anything (a filled bank needs the camera). Synthetic emulator
 * mappings, not camera RAM proposals. */
#define STOCK 0x602b7000u
#define STOCK_BYTES 0x8000u
#define ROWS 0x7edf7000u
#define ROWS_BYTES 0x1000u
/* Ticket 07b: the Stage1 status meter reads the CORE-owned QLUT hook block
 * (magic/status/generation) when it emits the Q line. Map that fixed window as
 * neutral erased bytes in this Stage1-only fixture. */
#define COREHOOK 0x7e12a000u
#define COREHOOK_BYTES 0x40u

static uint8_t core[CORE_BYTES], stack[65536], low[LOW_BYTES], control[CONTROL_BYTES];
static uint8_t factor[FACTOR_BYTES], stock[STOCK_BYTES], rows[ROWS_BYTES];
static uint8_t corehook[COREHOOK_BYTES];
static unsigned code_bytes, stopped;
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
    if (within(a, n, LOW, LOW_BYTES)) return low + a - LOW;
    if (within(a, n, FACTOR, FACTOR_BYTES)) return factor + a - FACTOR;
    if (within(a, n, STOCK, STOCK_BYTES)) return stock + a - STOCK;
    if (within(a, n, ROWS, ROWS_BYTES)) return rows + a - ROWS;
    if (within(a, n, COREHOOK, COREHOOK_BYTES)) return corehook + a - COREHOOK;
    if (within(a, n, CONTROL, sizeof control)) return control + a - CONTROL;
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
    /* The fixture's own .bss lives inside CORE: target code writes it normally. */
    if (!within(a, n, CORE, CORE_BYTES) && !within(a, n, STACK, sizeof stack) &&
        !within(a, n, LOW, LOW_BYTES) && !within(a, n, FACTOR, FACTOR_BYTES) &&
        !within(a, n, STOCK, STOCK_BYTES) && !within(a, n, ROWS, ROWS_BYTES) &&
        !within(a, n, COREHOOK, COREHOOK_BYTES) &&
        !within(a, n, CONTROL, sizeof control))
        emu_abort(PC, "unqualified write %08x", a);
    p = mem_host(a, n);
    if (!p) emu_abort(PC, "unmapped write %08x", a);
    for (int i = 0; i < n; ++i) p[i] = (uint8_t)(v >> (8 * i));
}

void mem_misaligned(uint32_t a, int n, int w)
{
    emu_abort(PC, "misaligned %08x %d %d", a, n, w);
}

int hle_is_hook(uint32_t a) { return a == 0x2000fff0u; }

int hle_check(cpu_t *cpu)
{
    if (cpu->regs[REG_PC] == 0x2000fff0u) {
        stopped = emu_stop = 1;
        return 1;
    }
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

int main(int argc, char **argv)
{
    unsigned scenario;
    if (argc != 3) return 2;
    code_bytes = read_file(argv[1], core, sizeof core);
    scenario = (unsigned)strtoul(argv[2], NULL, 0);
    if (!code_bytes || scenario > 17) return 2;
    memset(low, 0, sizeof low);
    memset(control, 0, sizeof control);
    memset(corehook, 0xff, sizeof corehook);
    control[0] = (uint8_t)scenario;

    cpus[0].running = 1;
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_PC] = CORE;
    cpus[0].regs[REG_SP] = STACK + 0xff00;
    cpu_run(60000000, 0);
    if (!stopped) {
        fprintf(stderr, "no completion pc=%08x\n", cpus[0].regs[REG_PC]);
        return 1;
    }
    printf("{\"scenario\":%u,\"words\":[", scenario);
    for (unsigned i = 0; i < 32; ++i)
        printf("%s%u", i ? "," : "", mem_rd(CONTROL + 0x100u + 4u * i, 4));
    printf("],\"order\":\"");
    for (unsigned i = 0; i < mem_rd(CONTROL + 0x100u + 4u * 20u, 4) && i < 8; ++i)
        printf("%c", (char)mem_rd(CONTROL + 0x100u + 4u * (21u + i), 4));
    printf("\",\"instructions\":%llu}\n", (unsigned long long)cpus[0].icount);
    return 0;
}

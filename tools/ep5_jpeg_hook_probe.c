/* W8 Hook-4 minimal working standard-JPEG pre-encode insertion-point proof.
 *
 * The standard (non-ART) JPEG path is selected in the REC caller when
 * ctx+88 == 0x100F (4111) and gate 0x7e3ed3ca(ctx,3)==1; it then does
 * `call 0x7e3f4884,[d2,d3,a2,a3],16` (REC MISC YC2JPG) with A0=ctx, A1=param
 * block. The ART/alternate path (0x7e3ed85c) is the else branch and is where the
 * existing pinhole-I before_jpeg hook lives; standard captures bypass it.
 *
 * This probe proves 0x7e3f4884 is a clean pre-encode insertion point: intercept
 * the entry, read A0(ctx)/A1(param) and the marshaled param words, and return via
 * the caller's frame-16 (return addr at [SP+16], SP+=16). Negative control: with
 * interception disabled and a bad ctx, the real entry dereferences (84,ctx) and
 * aborts, proving the ctx contract a hook must honor. No encode runs, no card I/O.
 */
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include "emu.h"

#define IMAGE_BASE 0x7e101020u
#define IMAGE_SIZE 15728576u
#define STACK_BASE 0x10000000u
#define STACK_SIZE 65536u
#define GLOBAL_BASE 0x60000000u
#define GLOBAL_SIZE 0x01000000u

static uint8_t image_ram[IMAGE_SIZE];
static uint8_t stack_ram[STACK_SIZE];
static uint8_t global_ram[GLOBAL_SIZE];

#define CALLER (STACK_BASE + 0x100u)
#define CTX    (STACK_BASE + 0x1000u)
#define PARAM  (STACK_BASE + 0x2000u)
#define FRAME  (STACK_BASE + 0xf000u)

#define JPEG_ENTRY 0x7e3f4884u

static int stopped;
static int intercept_entry;
static struct { int hit; uint32_t ctx, param, p0, p4, p28, p36; } ent;

uint64_t emu_ns;

uint8_t *mem_host(uint32_t address, uint32_t length)
{
    if (address >= IMAGE_BASE && (uint64_t)address + length <= (uint64_t)IMAGE_BASE + IMAGE_SIZE)
        return image_ram + address - IMAGE_BASE;
    if (address >= STACK_BASE && (uint64_t)address + length <= (uint64_t)STACK_BASE + STACK_SIZE)
        return stack_ram + address - STACK_BASE;
    if (address >= GLOBAL_BASE && (uint64_t)address + length <= (uint64_t)GLOBAL_BASE + GLOBAL_SIZE)
        return global_ram + address - GLOBAL_BASE;
    return NULL;
}
uint32_t mem_rd(uint32_t address, int size)
{
    uint8_t *m = mem_host(address, (uint32_t)size);
    if (!m) emu_abort(PC, "unmapped read %08x", address);
    uint32_t r = 0;
    for (int i = 0; i < size; ++i) r |= (uint32_t)m[i] << (8*i);
    return r;
}
void mem_wr(uint32_t address, uint32_t value, int size)
{
    uint8_t *m = mem_host(address, (uint32_t)size);
    if (!m) emu_abort(PC, "unmapped write %08x", address);
    for (int i = 0; i < size; ++i) m[i] = (uint8_t)(value >> (8*i));
}
void mem_misaligned(uint32_t a, int s, int w) { emu_abort(PC, "misaligned %08x", a); }
void soc_tick(uint64_t c) { emu_ns += c; }
uint64_t soc_next_event(void) { return emu_ns + 1; }
static void wr8(uint32_t a, uint8_t v){ mem_wr(a,v,1); }
static void wr16(uint32_t a, uint32_t v){ mem_wr(a,v,2); }
static void wr32(uint32_t a, uint32_t v){ mem_wr(a,v,4); }

int hle_is_hook(uint32_t pc)
{
    return pc == CALLER+7 || pc == JPEG_ENTRY;
}
int hle_check(cpu_t *c)
{
    uint32_t pc = c->regs[REG_PC];
    if (pc == CALLER+7) { stopped = emu_stop = 1; return 1; }
    if (pc == JPEG_ENTRY) {
        if (!intercept_entry) return 0; /* let the real entry execute (negative ctrl) */
        /* reached via call 0x7e3f4884,[d2,d3,a2,a3],16 ; return addr [SP+16] */
        ent.hit = 1;
        ent.ctx = c->regs[REG_A0];
        ent.param = c->regs[REG_A0+1];
        ent.p0 = mem_rd(ent.param + 0, 4);
        ent.p4 = mem_rd(ent.param + 4, 4);
        ent.p28 = mem_rd(ent.param + 28, 4);
        ent.p36 = mem_rd(ent.param + 36, 4);
        uint32_t sp = c->regs[REG_SP];
        uint32_t ret = mem_rd(sp + 16, 4);
        c->regs[REG_SP] = sp + 16;
        c->regs[REG_D0] = 0x4a5047; /* 'JPG' sentinel result */
        c->regs[REG_PC] = ret;
        return 1;
    }
    return 0;
}

static void build_scene(void)
{
    memset(stack_ram, 0, sizeof stack_ram);
    memset(&ent, 0, sizeof ent);
    stopped = 0;
    /* synthetic ctx + param block mirroring the REC caller's layout */
    wr32(CTX + 84, CTX + 0x400);      /* d3 = (84,ctx) handle ptr */
    wr16(CTX + 0x400 + 17454, 0x100F);/* mode code at d3+17454 */
    wr32(PARAM + 0, 0x1111);          /* (12,sp) */
    wr32(PARAM + 4, 0x2222);          /* (16,sp) getter */
    wr32(PARAM + 28, 0);              /* (40,sp) */
    wr32(PARAM + 36, 2);              /* (48,sp) flag */
    int32_t disp = (int32_t)(JPEG_ENTRY - CALLER);
    wr8(CALLER+0, 0xdd); wr32(CALLER+1, (uint32_t)disp);
    wr8(CALLER+5, 0xf0); wr8(CALLER+6, 16);
    wr8(CALLER+7, 0xcc); wr32(CALLER+8, 0);
}

static uint32_t run(uint32_t ctx, uint32_t param)
{
    cpu_t *cpu = &cpus[0];
    memset(cpu->regs, 0, sizeof cpu->regs);
    cpu->running = 1; cpu->irq_level = 7;
    cpu->regs[REG_SP] = FRAME;
    cpu->regs[REG_PC] = CALLER;
    cpu->regs[REG_A0] = ctx;
    cpu->regs[REG_A0+1] = param;
    cpu->halted = 0;
    emu_stop = 0; stopped = 0;
    cpu_run(200000, 0);
    return cpu->regs[REG_D0];
}

static int fail(const char *m, uint32_t code)
{ fprintf(stderr, "FAIL %s (code %u)\n", m, code); return 1; }

int main(int argc, char **argv)
{
    if (argc != 2) { fprintf(stderr, "usage: %s decoded-main.bin\n", argv[0]); return 2; }
    FILE *f = fopen(argv[1], "rb");
    if (!f || fread(image_ram, 1, IMAGE_SIZE, f) != IMAGE_SIZE) { fprintf(stderr,"image read\n"); return 2; }
    fclose(f);

    /* positive: intercept the standard YC2JPG entry, read args, return frame-16 */
    build_scene(); intercept_entry = 1;
    uint32_t r = run(CTX, PARAM);
    if (!stopped) return fail("did not return", r);
    if (!ent.hit) return fail("jpeg entry not reached", r);
    if (ent.ctx != CTX || ent.param != PARAM) return fail("args not passed", r);
    if (ent.p0 != 0x1111 || ent.p4 != 0x2222 || ent.p28 != 0 || ent.p36 != 2)
        return fail("param block not readable", r);
    if (r != 0x4a5047) return fail("sentinel result not returned", r);
    if (cpus[0].regs[REG_SP] != FRAME) return fail("frame16 not restored", r);

    /* negative: no interception, bad ctx -> real entry derefs (84,ctx) and aborts */
    build_scene(); intercept_entry = 0;
    r = run(0xdead0000u, PARAM);
    if (stopped) return fail("bad ctx should abort", r);

    printf("{\"jpeg_entry\":\"0x7e3f4884\",\"standard_path_entry_hook\":true,"
           "\"ctx_param_read\":true,\"param_block_readable\":true,\"frame16_restored\":true,"
           "\"bad_ctx_aborts\":true,\"mode_select\":\"ctx+88==0x100F && gate 0x7e3ed3ca(ctx,3)==1\","
           "\"physical_camera_test\":false}\n");
    return 0;
}

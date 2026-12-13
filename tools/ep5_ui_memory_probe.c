/* SPDX-License-Identifier: GPL-3.0-or-later
 * Bounded MN103 model evidence for the W10 UI placement candidate.
 *
 * Part 1 executes only the original reset-prefix instructions that construct
 * the stock flash->RAM code-copy request, and proves the prefix writes nothing
 * into the candidate window.
 * Part 2 runs a tiny synthetic load/store sequence at every 4 KiB page edge of
 * the candidate through both the cached alias and the uncached alias, proving
 * the window is ordinary read/write RAM at those addresses in the model.
 *
 * No camera, ISP, DMA engine or stock task is run; no physical device is
 * touched. The model image bytes are the exact E-P5 1.8 MAIN decode.
 */
#include "emu.h"

#define BASE 0x7e101020u
#define IMAGE_BYTES 15728576u
#define STACK 0x10000000u
#define STACK_BYTES 0x10000u
#define BOOT_GLOBAL 0x605112d0u
#define BOOT_GLOBAL_BYTES 12u
#define CANDIDATE_LO 0x7e120080u
#define CANDIDATE_HI 0x7e128000u
#define PAGE 0x1000u
#define UNCACHED_OFFSET 0x40000000u
#define CALLER (STACK + 0x100u)
#define BOOT_STOP 0x7e1011d7u
#define CANARY_STOP (CALLER + 8u)

static uint8_t *image, stack_ram[STACK_BYTES], boot_globals[BOOT_GLOBAL_BYTES];
static unsigned candidate_writes_boot, candidate_writes_canary;
static unsigned candidate_writes_expected;
static int boot_phase;
uint64_t emu_ns;
void soc_tick(uint64_t elapsed) { emu_ns += elapsed; }
uint64_t soc_next_event(void) { return emu_ns + 1; }

static int within(uint32_t address, uint32_t length, uint32_t base, uint32_t size)
{
    return address >= base && (uint64_t)address + length <= (uint64_t)base + size;
}

static uint32_t cached(uint32_t address)
{
    return address >= UNCACHED_OFFSET + BASE ? address - UNCACHED_OFFSET : address;
}

static int candidate(uint32_t address, uint32_t length)
{
    return within(address, length, CANDIDATE_LO, CANDIDATE_HI - CANDIDATE_LO) ||
           within(address, length, CANDIDATE_LO + UNCACHED_OFFSET,
                  CANDIDATE_HI - CANDIDATE_LO);
}

uint8_t *mem_host(uint32_t address, uint32_t length)
{
    if (within(address, length, BASE, IMAGE_BYTES))
        return image + address - BASE;
    if (within(address, length, STACK, STACK_BYTES))
        return stack_ram + address - STACK;
    if (within(address, length, BOOT_GLOBAL, BOOT_GLOBAL_BYTES))
        return boot_globals + address - BOOT_GLOBAL;
    /* The stock copy destination is uncached; the CPU executes through the
     * cached alias. Map both views onto the same model bytes. */
    if (candidate(address, length))
        return image + (cached(address) - BASE);
    return NULL;
}

uint32_t mem_rd(uint32_t address, int size)
{
    uint8_t *p = mem_host(address, (uint32_t)size);
    if (!p) emu_abort(PC, "unmapped read %08x", address);
    uint32_t value = 0;
    for (int i = 0; i < size; ++i)
        value |= (uint32_t)p[i] << (8 * i);
    return value;
}

void mem_wr(uint32_t address, uint32_t value, int size)
{
    if (candidate(address, (uint32_t)size)) {
        if (boot_phase) ++candidate_writes_boot;
        else ++candidate_writes_canary;
    } else if (!within(address, (uint32_t)size, STACK, STACK_BYTES) &&
               !within(address, (uint32_t)size, BOOT_GLOBAL, BOOT_GLOBAL_BYTES)) {
        emu_abort(PC, "write outside bounded model %08x", address);
    }
    uint8_t *p = mem_host(address, (uint32_t)size);
    if (!p) emu_abort(PC, "unmapped write %08x", address);
    for (int i = 0; i < (int)size; ++i)
        p[i] = (uint8_t)(value >> (8 * i));
}

void mem_misaligned(uint32_t address, int size, int write_access)
{
    emu_abort(PC, "misaligned %08x %d %d", address, size, write_access);
}

int hle_is_hook(uint32_t address)
{
    return address == BOOT_STOP || address == CANARY_STOP;
}

int hle_check(cpu_t *cpu)
{
    if (cpu->regs[REG_PC] == BOOT_STOP || cpu->regs[REG_PC] == CANARY_STOP) {
        emu_stop = 1;
        return 1;
    }
    return 0;
}

static void trace_to(uint32_t pc, uint32_t stop)
{
    emu_stop = 0;
    cpus[0].running = 1;
    cpus[0].regs[REG_PC] = pc;
    cpu_run(100000, 0);
    if (cpus[0].regs[REG_PC] != stop) {
        fprintf(stderr, "from %08x stopped at %08x, expected %08x\n",
                pc, cpus[0].regs[REG_PC], stop);
        exit(1);
    }
}

/* mov 0x11223344,d0; mov d0,(a0); mov (a0),d1; retf [],0 */
static const uint8_t canary_code[] = {
    0xfc, 0xcc, 0x44, 0x33, 0x22, 0x11, 0x60, 0x74, 0xde, 0x00, 0x00
};

static void canary(uint32_t address, uint32_t alias)
{
    memcpy(stack_ram + CALLER - STACK, canary_code, sizeof canary_code);
    fprintf(stderr, "canary enter %08x alias %08x\n", address, alias);
    memset(cpus, 0, sizeof cpus);
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_SP] = STACK + 0xe000;
    cpus[0].regs[REG_A0] = address;
    trace_to(CALLER, CANARY_STOP);
    if (cpus[0].regs[REG_D0 + 1] != 0x11223344u || mem_rd(alias, 4) != 0x11223344u) {
        fprintf(stderr, "canary address=%08x alias=%08x d1=%08x memory=%08x\n",
                address, alias, cpus[0].regs[REG_D0 + 1], mem_rd(alias, 4));
        exit(1);
    }
    ++candidate_writes_expected;
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    FILE *f = fopen(argv[1], "rb");
    if (!f) return 2;
    image = malloc(IMAGE_BYTES);
    if (!image || fread(image, 1, IMAGE_BYTES, f) != IMAGE_BYTES || fgetc(f) != EOF)
        return 2;
    fclose(f);

    /* The pinned decode maps the copied flash block onto its CPU address, so
     * these bytes are both the copy source and the post-copy RAM content. */
    for (uint32_t i = CANDIDATE_LO; i < CANDIDATE_HI; ++i) {
        if (image[i - BASE] != 0xff) {
            fprintf(stderr, "candidate byte %08x is not erased in the pinned image\n", i);
            return 1;
        }
    }

    memset(cpus, 0, sizeof cpus);
    memset(stack_ram, 0, sizeof stack_ram);
    memset(boot_globals, 0, sizeof boot_globals);
    boot_phase = 1;
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_SP] = STACK + 0xe000;
    trace_to(0x7e101198, BOOT_STOP);
    uint32_t source = cpus[0].regs[REG_A0];
    uint32_t destination = cpus[0].regs[REG_A0 + 1];
    uint32_t bytes = cpus[0].regs[REG_D0 + 1];
    fprintf(stderr, "boot source=%08x dest=%08x bytes=%x candidate_writes=%u\n",
            source, destination, bytes, candidate_writes_boot);
    if (source != 0x402cf000u || destination != 0xbe110000u || bytes != 0xb1800u ||
        !within(CANDIDATE_LO, CANDIDATE_HI - CANDIDATE_LO, destination - UNCACHED_OFFSET, bytes) ||
        candidate_writes_boot != 0)
        return 1;

    fprintf(stderr, "boot accepted\n");
    boot_phase = 0;
    /* Every 4 KiB page edge of the window, cached and uncached. */
    for (uint32_t page = CANDIDATE_LO; page < CANDIDATE_HI; page += PAGE) {
        uint32_t end = (page + PAGE > CANDIDATE_HI ? CANDIDATE_HI : page + PAGE) - 4;
        canary(page, page + UNCACHED_OFFSET);
        if (end != page) canary(end, end + UNCACHED_OFFSET);
    }
    if (candidate_writes_canary != candidate_writes_expected) {
        fprintf(stderr, "canary writes=%u expected=%u\n",
                candidate_writes_canary, candidate_writes_expected);
        return 1;
    }

    printf("{\"source\":%u,\"destination\":%u,\"bytes\":%u,"
           "\"candidate_base\":%u,\"candidate_limit\":%u,"
           "\"candidate_bytes\":%u,\"candidate_writes_during_boot_prefix\":%u,"
           "\"cached_uncached_canaries\":%u,\"page_bytes\":%u,"
           "\"flash_source_erased\":true,\"physical_camera_test\":false}\n",
           source, destination, bytes, CANDIDATE_LO, CANDIDATE_HI,
           CANDIDATE_HI - CANDIDATE_LO, candidate_writes_boot,
           candidate_writes_expected, PAGE);
    return 0;
}

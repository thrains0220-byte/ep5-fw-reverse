/* SPDX-License-Identifier: GPL-3.0-or-later
 * Run original E-P5 photo parameter, ART metadata and matrix instructions.
 * The fixture provides ordinary input records and observes the packed output.
 */
#define main image_probe_cli
#define mem_rd image_mem_rd
#define mem_wr image_mem_wr
#define hle_check image_hle_check
#define hle_is_hook image_hle_is_hook
#include "../tools/ep5_image_probe.c"
#undef hle_is_hook
#undef hle_check
#undef mem_rd
#undef mem_wr
#undef main

#define CAPTURE (STACK + 0x400u)
#define WORK (STACK + 0x6000u)
#define JOB (STACK + 0x6800u)
#define PACKED (STACK + 0x7000u)
#define AUX (STACK + 0x7400u)
#define MATRIX 0x7e230447u
#define CMIO_INIT 0x7e220ae9u
#define ART_METADATA 0x7e3ecd83u
#define AFTER_SETTINGS 0x7e3f58f0u
#define AFTER_METADATA 0x7e3ed07eu
#define SELECT_ART 0x7e3f5892u
#define STORE_ART 0x7e3f5899u
#define COMPOSE 0x7e2305a8u
#define PACK 0x7e2305b4u

static const int16_t bases[][9] = {
    {128, 0, 0, 0, 128, 0, 0, 0, 128},
    {147, -13, -6, -9, 142, -5, -7, -15, 150}
};
static unsigned saw_selector, saw_store, stored_mode, selected, saw_pack;
static int16_t before_pack[9];

/* Native REC tracing consults a verbosity word and appends to a 100-word ring. */
static uint32_t log_index, log_ring[100];
uint32_t mem_rd(uint32_t address, int size)
{
    if (size == 4 && address == 0x605f4fd4u) return 0;
    if (size == 4 && address == 0x602ae4acu) return log_index;
    return image_mem_rd(address, size);
}

void mem_wr(uint32_t address, uint32_t value, int size)
{
    if (address == 0x602ae4acu && size == 4) log_index = value;
    else if (size == 4 && within(address, 4, 0x605f4ffcu, sizeof log_ring))
        log_ring[(address - 0x605f4ffcu)/4] = value;
    else image_mem_wr(address, value, size);
}

int hle_is_hook(uint32_t pc)
{
    return pc == SELECT_ART || pc == STORE_ART || pc == COMPOSE || pc == PACK ||
           pc == AFTER_SETTINGS || pc == AFTER_METADATA || image_hle_is_hook(pc);
}

int hle_check(cpu_t *cpu)
{
    switch (cpu->regs[REG_PC]) {
    case SELECT_ART: ++saw_selector; break;
    case STORE_ART:
        if (cpu->regs[REG_A0 + 2] != WORK + 87)
            emu_abort(STORE_ART, "unexpected mode destination");
        ++saw_store;
        stored_mode = cpu->regs[REG_D0] & 255;
        break;
    case COMPOSE: selected = cpu->regs[REG_A0 + 1]; break;
    case PACK:
        ++saw_pack;
        for (int i = 0; i < 9; ++i)
            before_pack[i] = (int16_t)mem_rd(cpu->regs[REG_A0 + 1] + 2*i, 2);
        break;
    }
    return image_hle_check(cpu);
}

static void begin_call(uint32_t target, uint8_t frame, uint32_t stop)
{
    memset(cpus, 0, sizeof cpus);
    reached_stop = primary_boundary = emu_stop = 0;
    primary_probe = 1;
    primary_stop = stop;
    mem_wr(CALLER, 0xdd, 1);
    mem_wr(CALLER + 1, target - CALLER, 4);
    mem_wr(CALLER + 5, 0xf0, 1);
    mem_wr(CALLER + 6, frame, 1);
    mem_wr(CALLER + 7, 0xcb, 1);
    cpus[0].running = 1;
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_PC] = CALLER;
    cpus[0].regs[REG_SP] = STACK + 0xf000;
}

static void set_base(uint32_t dest, unsigned b)
{
    for (unsigned i = 0; i < 9; ++i)
        mem_wr(dest + 2*i, (uint16_t)bases[b][i], 2);
}

static int emit_matrix(void)
{
    mem_wr(JOB + 96, WORK, 4);
    memset(stack_ram + (PACKED - STACK - 4), 0xa5, 28);
    selected = saw_pack = 0;
    begin_call(MATRIX, 96, CALLER + 7);
    cpus[0].regs[REG_A0] = JOB;
    cpus[0].regs[REG_A0 + 1] = PACKED;
    cpu_run(20000, 0);
    if (primary_boundary != CALLER + 7 || cpus[0].regs[REG_D0] != 1 ||
        saw_pack != 1 || mem_rd(PACKED + 18, 2) != 0 ||
        mem_rd(PACKED - 4, 4) != 0xa5a5a5a5u ||
        mem_rd(PACKED + 20, 4) != 0xa5a5a5a5u)
        return 0;
    printf(" %u", selected);
    for (unsigned i = 0; i < 9; ++i) printf(" %d", before_pack[i]);
    for (unsigned i = 0; i < 9; ++i) printf(" %d", (int16_t)mem_rd(PACKED + 2*i, 2));
    putchar('\n');
    return 1;
}

static int capture(unsigned setting, unsigned variant)
{
    memset(stack_ram, 0, sizeof stack_ram);
    mem_wr(CAPTURE + 17471, setting, 1);
    mem_wr(CAPTURE + 18147, variant, 1);
    mem_wr(CAPTURE + 17448, 3, 2);  /* ordinary exposure fallback */
    set_base(CAPTURE + 17316, 0);
    saw_selector = saw_store = 0;
    begin_call(SETTINGS, 36, AFTER_SETTINGS);
    cpus[0].regs[REG_A0] = WORK;
    cpus[0].regs[REG_A0 + 1] = CAPTURE;
    cpus[0].regs[REG_D0 + 1] = AUX;
    cpu_run(20000, 0);
    unsigned mode = mem_rd(WORK + 87, 1);
    if (primary_boundary != AFTER_SETTINGS ||
        (saw_selector != saw_store) || (saw_store && stored_mode != mode) ||
        memcmp(stack_ram + (WORK + 24 - STACK), stack_ram + (CAPTURE + 17316 - STACK), 18))
        return 0;
    /* The metadata writer uses the same capture record, independently of
     * the image-parameter constructor. Observe its complete four-word array. */
    begin_call(ART_METADATA, 28, AFTER_METADATA);
    cpus[0].regs[REG_A0] = CAPTURE;
    cpu_run(20000, 0);
    if (primary_boundary != AFTER_METADATA) return 0;
    printf("capture %u %u %u %u %u", setting, variant, mode,
           mem_rd(WORK + 91, 1), saw_store);
    for (unsigned i = 0; i < 4; ++i) printf(" %u", mem_rd(CAPTURE + 3722 + 2*i, 2));
    return emit_matrix();
}

static int cmio_copy(void)
{
    /* The same ROM slot has another direct reader. This complete leaf
     * function initializes seven 18-byte entries and a trailing short. */
    memset(stack_ram, 0, sizeof stack_ram);
    memset(stack_ram + (WORK - STACK - 4), 0xa5, 136);
    begin_call(CMIO_INIT, 8, CALLER + 7);
    mem_wr(CALLER + 5, 0xa0, 1); /* [d2,a2] */
    cpus[0].regs[REG_A0] = WORK;
    cpu_run(20000, 0);
    if (primary_boundary != CALLER + 7 || mem_rd(WORK + 126, 2) ||
        mem_rd(WORK - 4, 4) != 0xa5a5a5a5u || mem_rd(WORK + 128, 4) != 0xa5a5a5a5u ||
        memcmp(stack_ram + (WORK - STACK), image + (0x7e456e80u - BASE), 126))
        return 0;
    printf("cmio");
    for (unsigned i = 0; i < 64; ++i) printf(" %d", (int16_t)mem_rd(WORK + 2*i, 2));
    putchar('\n');
    return 1;
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    FILE *source = fopen(argv[1], "rb");
    image = malloc(IMAGE_BYTES);
    if (!source || !image || fread(image, 1, IMAGE_BYTES, source) != IMAGE_BYTES ||
        fgetc(source) != EOF) return 2;
    fclose(source);
    art_mode = ART_FULL; /* inherited logger stub; all color routines are native */
    if (!cmio_copy()) {
        fprintf(stderr, "CMIO table initialization failed\n");
        return 1;
    }
    for (unsigned base = 0; base < 2; ++base) {
        for (unsigned guard = 0; guard < 3; ++guard) {
            unsigned flags = guard ? 1u << (15 + guard) : 0;
            for (unsigned mode = 0; mode < 256; ++mode) {
                memset(stack_ram, 0, sizeof stack_ram);
                set_base(WORK + 24, base);
                mem_wr(WORK + 87, mode, 1);
                mem_wr(WORK + 20, flags, 4);
                printf("work %u %u %u", base, flags, mode);
                if (!emit_matrix()) {
                    fprintf(stderr, "matrix failed at base=%u flags=%u mode=%u\n", base, flags, mode);
                    return 1;
                }
            }
        }
    }
    for (unsigned setting = 100; setting <= 120; ++setting) {
        for (unsigned variant = 1; variant <= 3; ++variant) {
            if (!capture(setting, variant)) {
                fprintf(stderr, "capture failed at setting=%u variant=%u pc=%08x\n",
                        setting, variant, cpus[0].regs[REG_PC]);
                return 1;
            }
        }
    }
    return 0;
}

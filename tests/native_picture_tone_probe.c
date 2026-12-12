/* SPDX-License-Identifier: GPL-3.0-or-later
 * Run the stock E-P5 image-parameter builder through its 256-entry tone copy.
 * Reuse the existing ROM reader, synthetic RAM, CPU and stop callbacks.
 */
#define main image_probe_cli
#include "../tools/ep5_image_probe.c"
#undef main

#define TONE_BUILDER 0x7e2341c7u
#define AFTER_TONE_COPY 0x7e23431bu
#define TONE_CONTEXT (STACK + 0x3000u)
#define TONE_SETTINGS (STACK + 0x3800u)
#define TONE_OUTPUT (STACK + 0x4800u)
#define TONE_TABLE (STACK + 0x5000u)
#define TONE_BYTES 512u

static int read_curve(unsigned color, int contrast, unsigned expose, unsigned *offset)
{
    memset(stack_ram, 0, sizeof stack_ram);
    memset(cpus, 0, sizeof cpus);
    primary_boundary = emu_stop = 0;
    primary_probe = 1;
    primary_stop = AFTER_TONE_COPY;
    /* CALL with the same frame and register mask as the native callers. */
    mem_wr(CALLER, 0xdd, 1);
    mem_wr(CALLER + 1, TONE_BUILDER - CALLER, 4);
    mem_wr(CALLER + 5, 0xf0, 1);
    mem_wr(CALLER + 6, 172, 1);
    mem_wr(CALLER + 7, 0xcb, 1);
    mem_wr(TONE_CONTEXT + 96, TONE_SETTINGS, 4);
    mem_wr(TONE_SETTINGS + 0x5b, color, 1);    /* ucColor */
    mem_wr(TONE_SETTINGS + 0x55, contrast, 1); /* chContrast */
    mem_wr(TONE_SETTINGS + 0x57, expose, 1);   /* ucExpose */
    mem_wr(TONE_OUTPUT + 4, TONE_TABLE, 4);
    uint8_t *dest = stack_ram + (TONE_TABLE - STACK);
    memset(dest - 4, 0xa5, TONE_BYTES + 8);

    cpus[0].running = 1;
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_PC] = CALLER;
    cpus[0].regs[REG_SP] = STACK + 0xf000;
    cpus[0].regs[REG_A0] = TONE_CONTEXT;
    cpus[0].regs[REG_A0 + 1] = TONE_OUTPUT;
    cpu_run(25000, 0);
    uint32_t selected = cpus[0].regs[REG_A0 + 3];
    if (primary_boundary != AFTER_TONE_COPY ||
        !within(selected, TONE_BYTES, BASE, IMAGE_BYTES))
        return 0;
    *offset = selected - BASE;
    return memcmp(dest, image + *offset, TONE_BYTES) == 0 &&
           mem_rd(TONE_TABLE - 4, 4) == 0xa5a5a5a5u &&
           mem_rd(TONE_TABLE + TONE_BYTES, 4) == 0xa5a5a5a5u;
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    FILE *source = fopen(argv[1], "rb");
    image = malloc(IMAGE_BYTES);
    if (!source || !image || fread(image, 1, IMAGE_BYTES, source) != IMAGE_BYTES ||
        fgetc(source) != EOF) return 2;
    fclose(source);
    for (unsigned color = 1; color <= 5; ++color) {
        for (int contrast = -2; contrast <= 2; ++contrast) {
            for (unsigned expose = 0; expose < 256; ++expose) {
                unsigned offset;
                if (!read_curve(color, contrast, expose, &offset)) {
                    fprintf(stderr, "Tone copy failed at color=%u contrast=%d expose=%u\n",
                            color, contrast, expose);
                    return 1;
                }
                printf("%u %d %u %x\n", color, contrast, expose, offset);
            }
        }
    }
    return 0;
}

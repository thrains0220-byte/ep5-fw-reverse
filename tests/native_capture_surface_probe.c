/* SPDX-License-Identifier: GPL-3.0-or-later
 * Offline execution of the E-P5 thumbnail border writer and JPEG job selector.
 */
#define main image_probe_cli
#define mem_wr common_mem_wr
#define mem_rd common_mem_rd
#include "../tools/ep5_image_probe.c"
#undef mem_rd
#undef mem_wr
#undef main

#define THUMB 0xbcf78600u
#define WIDTH 160
#define HEIGHT 120
#define SHOT (STACK + 0x3000u)
#define CONTROLS (STACK + 0x4000u)
static unsigned char pixels[WIDTH * HEIGHT * 2];
static unsigned writes;
#define IP_STATE 0x6053441cu
#define SIM_STATE (STACK + 0x2000u)
#define DATA_RAM 0x602a9b40u
#define DATA_ROM 0x7e58f000u
#define DATA_BYTES 0x1c3e4u
#define BOOT_GLOBAL 0x605112d0u
static unsigned char initialized_data[DATA_BYTES], boot_globals[12];
static unsigned data_ready, data_reads;

static unsigned char *extra_memory(uint32_t address, int size)
{
    if (within(address, size, BOOT_GLOBAL, sizeof boot_globals))
        return boot_globals + address - BOOT_GLOBAL;
    if (data_ready && within(address, size, DATA_RAM, DATA_BYTES))
        return initialized_data + address - DATA_RAM;
    return NULL;
}

uint32_t mem_rd(uint32_t address, int size)
{
    unsigned char *extra = extra_memory(address, size);
    if (extra) {
        uint32_t result = 0;
        if (within(address, size, DATA_RAM, DATA_BYTES)) ++data_reads;
        for (int i=0; i<size; ++i) result |= (uint32_t)extra[i] << (8*i);
        return result;
    }
    if (within(address, size, IP_STATE, 8760))
        return common_mem_rd(SIM_STATE + address - IP_STATE, size);
    return common_mem_rd(address, size);
}

static void trace_to(uint32_t pc, uint32_t end)
{
    primary_stop = end;
    primary_boundary = emu_stop = 0;
    cpus[0].running = 1;
    cpus[0].regs[REG_PC] = pc;
    cpu_run(200000, 0);
    if (primary_boundary != end) {
        fprintf(stderr, "from %08x stopped at %08x, expected %08x\n",
                pc, cpus[0].regs[REG_PC], end);
        exit(1);
    }
}

void mem_wr(uint32_t address, uint32_t value, int size)
{
    unsigned char *extra = extra_memory(address, size);
    if (extra) {
        for (int i=0; i<size; ++i) extra[i] = value >> (8*i);
    } else if (within(address, size, THUMB, sizeof pixels)) {
        if (size != 4 || ((address - THUMB) & 3) || value != 0x80008000u)
            emu_abort(PC, "unexpected thumbnail store");
        for (int i = 0; i < size; ++i)
            pixels[address - THUMB + i] = value >> (8*i);
        ++writes;
    } else if (within(address, size, IP_STATE, 8760)) {
        common_mem_wr(SIM_STATE + address - IP_STATE, value, size);
    } else common_mem_wr(address, value, size);
}

static int boot_data(void)
{
    memset(cpus, 0, sizeof cpus);
    memset(stack_ram, 0, sizeof stack_ram);
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_SP] = STACK+0xe000;
    trace_to(0x7e101198, 0x7e1011d7);
    if (cpus[0].regs[REG_A0] != 0x402cf000u ||
        cpus[0].regs[REG_A0+1] != 0xbe110000u || cpus[0].regs[REG_D0+1] != 0xb1800u)
        return 0;
    /* First DMA (code copy) is a successful boundary model. The following
     * original instructions derive the independent initialized-data request. */
    trace_to(0x7e1011dc, 0x7e1011fc);
    uint32_t source = cpus[0].regs[REG_A0], dest = cpus[0].regs[REG_A0+1];
    uint32_t bytes = cpus[0].regs[REG_D0+1];
    uint32_t rom = BASE + source - 0x402c0020u;
    if (source != 0x4074e000u || dest != DATA_RAM+0x40000000u ||
        bytes != DATA_BYTES || rom != DATA_ROM || !within(rom, bytes, BASE, IMAGE_BYTES)) return 0;
    memcpy(initialized_data, image+rom-BASE, bytes);
    data_ready = 1;
    printf("bootdata %u %u %u %u\n", source, dest, bytes, rom);
    return 1;
}

static int probe_thumbnail(unsigned aspect)
{
    memset(pixels, 0x5a, sizeof pixels);
    memset(stack_ram, 0, sizeof stack_ram);
    memset(cpus, 0, sizeof cpus);
    writes = 0;
    uint32_t sp = STACK + 0xe000;
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_SP] = sp;
    mem_wr(SHOT + 84, CONTROLS, 4);
    mem_wr(SHOT + 146, aspect, 2);
    cpus[0].regs[REG_A0 + 2] = SHOT;
    /* Start before the original parent chooses the two thumbnail buffers.
     * The preceding resize is modeled as successful (returns zero). */
    trace_to(0x7e3f9dc8, 0x7e3f9dde);
    if (cpus[0].regs[REG_D0 + 3] != THUMB) return 0;
    cpus[0].regs[REG_D0] = 0;
    trace_to(0x7e3f9de3, 0x7e3f9df6);
    if (cpus[0].regs[REG_D0 + 1] != THUMB) return 0;
    trace_to(0x7e3f9df6, 0x7e3fa04f);
    sp = cpus[0].regs[REG_SP];
    unsigned top = mem_rd(sp + 50, 2), bottom = mem_rd(sp + 52, 2);
    unsigned left = mem_rd(sp + 54, 2), right = mem_rd(sp + 56, 2);
    if (top + bottom > HEIGHT || left + right > WIDTH ||
        mem_rd(sp + 64, 4) != THUMB || mem_rd(sp + 170, 2) != WIDTH ||
        mem_rd(sp + 174, 2) != HEIGHT) return 0;
    for (unsigned y = 0; y < HEIGHT; ++y) {
        for (unsigned x = 0; x < WIDTH; ++x) {
            int border = y < top || y >= HEIGHT-bottom || x < left || x >= WIDTH-right;
            const unsigned char *pair = pixels + (y * WIDTH + x)*2;
            if (pair[0] != (border ? 0 : 0x5a) || pair[1] != (border ? 128 : 0x5a))
                return 0;
        }
    }
    trace_to(0x7e3fa16b, 0x7e3fa171);
    unsigned thumb_job = mem_rd(sp + 64 + 194, 1);
    trace_to(0x7e3f4ab0, 0x7e3f4ab6);
    unsigned full_job = mem_rd(sp + 68 + 194, 1);
    if (thumb_job != 19 || full_job != thumb_job) return 0;
    /* Follow both original dispatch tables with the descriptor just produced.
     * The selected downstream setup routines are outside the executed span. */
    cpus[0].regs[REG_A0 + 3] = sp + 68;
    trace_to(0x7e2344df, 0x7e2344ec);
    if (cpus[0].regs[REG_A0 + 2] != 0x7e2384b8u) return 0;
    cpus[0].regs[REG_A0 + 1] = sp + 68;
    trace_to(0x7e2246cf, 0x7e2246dc);
    if (cpus[0].regs[REG_A0 + 2] != 0x7e22569fu) return 0;
    printf("thumbnail %u %u %u %u %u %u %u %u\n", aspect, top, bottom, left, right, writes,
           thumb_job, full_job);
    return 1;
}

/* The two routines exchange configuration via the same register image.
 * Execute the original job-19 preset and the input stride builder with it. */
static int input_stride(unsigned width)
{
    const uint32_t state = STACK + 0x2000, job = STACK + 0x5900;
    const uint32_t params = STACK + 0x6500;
    const uint32_t opcodes = STACK + 0x6700, sp = STACK + 0xe000;
    memset(cpus, 0, sizeof cpus);
    memset(stack_ram, 0, sizeof stack_ram);
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_SP] = sp;
    mem_wr(job + 194, 19, 1);
    mem_wr(job + 106, width, 2);
    mem_wr(CALLER, 0xdd, 1);
    mem_wr(CALLER + 1, 0x7e234495u - CALLER, 4);
    mem_wr(CALLER + 5, 0xf0, 1);
    mem_wr(CALLER + 6, 44, 1);
    mem_wr(CALLER + 7, 0xcb, 1);
    cpus[0].regs[REG_A0] = state;
    cpus[0].regs[REG_A0 + 1] = job;
    cpus[0].regs[REG_D0] = opcodes;
    trace_to(CALLER, CALLER + 7);
    if (mem_rd(state + 3040 + 100, 4) != 4 ||
        mem_rd(state + 3040 + 104, 4) != 1) return 0;
    cpus[0].regs[REG_A0] = state;
    cpus[0].regs[REG_A0 + 1] = params;
    cpus[0].regs[REG_D0] = job;
    cpus[0].regs[REG_SP] = sp;
    trace_to(0x7e20c31a, 0x7e20c590);
    unsigned denominator = mem_rd(params + 74, 1), blocks = mem_rd(params + 75, 1);
    unsigned stride = mem_rd(state + 3040 + 84, 4);
    printf("stride %u %u %u %u\n", width, denominator, blocks, stride);
    return denominator == 32 && blocks == 1 && stride == (width / 32) * 64;
}

/* Retain the complete modeled register image and adjacent setup records.
 * All paths start with zeroed scratch/driver state. Run the complete input
 * builder through its last instruction before return. No ISP pixels execute. */
#define INPUT_PARAMS (STACK + 0x6500u)
#define OPCODES (STACK + 0x6700u)
#define DRIVER_BYTES 8760u
#define JOB_PREFIX 196u

static void print_snapshot(const char *route, const char *part, uint32_t address, unsigned size)
{
    printf("snapshot %s %s ", route, part);
    for (unsigned i = 0; i < size; ++i) printf("%02x", (unsigned)mem_rd(address + i, 1));
    putchar('\n');
}

static void apply_input_preset(uint32_t job, const char *route)
{
    uint32_t sp = STACK + 0xe000;
    print_snapshot(route, "descriptor_prefix", job, JOB_PREFIX);
    cpus[0].regs[REG_SP] = sp;
    mem_wr(CALLER, 0xdd, 1); mem_wr(CALLER+1, 0x7e234495u-CALLER, 4);
    mem_wr(CALLER+5, 0xf0, 1); mem_wr(CALLER+6, 44, 1);
    cpus[0].regs[REG_A0] = IP_STATE;
    cpus[0].regs[REG_A0+1] = job;
    cpus[0].regs[REG_D0] = OPCODES;
    trace_to(CALLER, CALLER+7);
    cpus[0].regs[REG_SP] = sp;
    cpus[0].regs[REG_A0] = IP_STATE;
    cpus[0].regs[REG_A0+1] = INPUT_PARAMS;
    cpus[0].regs[REG_D0] = job;
    trace_to(0x7e20c31a, 0x7e20c7f2);
    print_snapshot(route, "driver", IP_STATE, DRIVER_BYTES);
    print_snapshot(route, "input_params", INPUT_PARAMS, OPCODES - INPUT_PARAMS);
    print_snapshot(route, "preset_opcodes", OPCODES, 60);
}

static int full_surface(void)
{
    memset(cpus, 0, sizeof cpus);
    memset(stack_ram, 0, sizeof stack_ram);
    memset(context, 0, sizeof context);
    uint32_t settings = CONTEXT + 0x100;
    for (unsigned i = 0; i < 4; ++i) context[84 + i] = settings >> (8*i);
    context[146] = 1;
    mem_wr(CODEC_REQUEST, SOURCE_ADDRESS, 4);
    mem_wr(CODEC_REQUEST + 4, 4608 | (3456u << 16), 4);
    mem_wr(CODEC_REQUEST + 8, 4608 | (3456u << 16), 4);
    mem_wr(CODEC_REQUEST + 28, 0x20000000, 4);
    jpeg_mode = JPEG_SUCCESS;  /* tell inherited helper to return the descriptor */
    primary_probe = 0;
    if (!print_codec_layout()) return 0;
    uint32_t job = cpus[0].regs[REG_A0];
    jpeg_mode = JPEG_NONE;
    primary_probe = 1;
    layout_end = 0;
    if (mem_rd(job, 4) != SOURCE_ADDRESS || mem_rd(job + 194, 1) != 19 ||
        mem_rd(job + 106, 2) != 4608 || mem_rd(job + 110, 2) != 3456)
        return 0;
    /* Preserve the genuine descriptor while running the original preset with
     * the initialized table bytes copied from the official image. */
    printf("full %u %u %u %u\n", mem_rd(job, 4), mem_rd(job + 194, 1),
           mem_rd(job + 106, 2), mem_rd(job + 110, 2));
    apply_input_preset(job, "still");
    unsigned format = mem_rd(IP_STATE+3040+100,4), stride = mem_rd(IP_STATE+3040+84,4);
    printf("fullpreset %u %u %u\n", format,stride,data_reads);
    if (format != 4 || stride != 9216 || !data_reads) return 0;
    return 1;
}

static int movie_surfaces(void)
{
    const uint32_t input = STACK+0x8000, surface = STACK+0x9000, sp = STACK+0xc600;
    const uint8_t rgb[][3] = {{255,0,0}, {0,0,255}, {0,255,0}, {0,0,0}, {255,255,255}};
    uint8_t first_job[JOB_PREFIX];
    for (unsigned c = 0; c < sizeof rgb/sizeof rgb[0]; ++c) {
        memset(cpus, 0, sizeof cpus);
        memset(stack_ram, 0, sizeof stack_ram);
        memset(stack_ram + (surface - STACK) - 4, 0xa5, 4104);
        cpus[0].irq_level = 7;
        cpus[0].regs[REG_SP] = sp;
        cpus[0].regs[REG_A0] = input;
        for (unsigned i = 0; i < 3; ++i) mem_wr(input+16+i, rgb[c][i], 1);
        /* Stock allocation returns a fixture surface; skip its debug logger.
         * Colour arithmetic, every fill store and descriptor writes execute. */
        trace_to(0x7e3baa9e, 0x7e3bab0d);
        cpus[0].regs[REG_A0] = surface;
        trace_to(0x7e3bab14, 0x7e3bab21);
        trace_to(0x7e3bab28, 0x7e3babbb);
        uint32_t job = cpus[0].regs[REG_A0], word = mem_rd(surface, 4);
        if (job != sp+12 || mem_rd(job, 4) != surface || mem_rd(job+194, 1) != 21 ||
            mem_rd(surface-4, 4) != 0xa5a5a5a5u || mem_rd(surface+4096, 4) != 0xa5a5a5a5u)
            return 0;
        for (unsigned offset = 0; offset < 4096; offset += 4)
            if (mem_rd(surface+offset, 4) != word) return 0;
        const uint8_t *prefix = stack_ram + (job - STACK);
        if (c == 0) memcpy(first_job, prefix, sizeof first_job);
        else if (memcmp(first_job, prefix, sizeof first_job) != 0) return 0;
        printf("movcolor %u %u %u %u\n", rgb[c][0], rgb[c][1], rgb[c][2], word);
        if (c == 0) apply_input_preset(job, "movie");
    }
    return 1;
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    image = malloc(IMAGE_BYTES);
    FILE *fp = fopen(argv[1], "rb");
    if (!image || !fp || fread(image, 1, IMAGE_BYTES, fp) != IMAGE_BYTES || fgetc(fp) != EOF)
        return 2;
    fclose(fp);
    art_mode = ART_FULL;
    primary_probe = 1;
    if (!boot_data()) return 1;
    for (unsigned aspect = 2; aspect <= 5; ++aspect) {
        if (!probe_thumbnail(aspect)) {
            fprintf(stderr, "thumbnail mismatch, aspect %u, pc %08x\n", aspect, cpus[0].regs[REG_PC]);
            return 1;
        }
    }
    const unsigned widths[] = {160, 640, 2304, 4608};
    for (unsigned i = 0; i < sizeof widths / sizeof widths[0]; ++i)
        if (!input_stride(widths[i])) return 1;
    if (!full_surface() || !movie_surfaces()) return 1;
    return 0;
}

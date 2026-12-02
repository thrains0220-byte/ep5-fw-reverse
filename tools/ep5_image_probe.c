/* SPDX-License-Identifier: GPL-3.0-or-later
 * Offline probes for the stock E-P5 descriptor reader and JPEG requests. */
#include "emu.h"

#define BASE 0x7e101020u
#define IMAGE_BYTES 15728576u
#define STACK 0x10000000u
#define DESC 0x11000000u
#define CALLER (STACK + 0x100u)
#define LOG_HEAD 0x7e40eab4u
#define LOG_VALUE 0x7e40ead0u
#define LOG_REC 0x7e3f0464u
#define CODEC 0x7e3f4884u
#define CONTEXT 0x11000000u
#define ART_GLOBAL 0x605f455cu
#define SETTINGS 0x7e3f55c4u
#define PARAMETER 0x7e141667u
#define CODEC_DRIVER 0x7e208630u
#define LAYOUT_DIRECT_END 0x7e3f49a7u
#define LAYOUT_INTERMEDIATE 0x7e3f48d4u
#define CODEC_CALLER (STACK + 0x200u)
#define CODEC_REQUEST (STACK + 0x400u)
#define CODEC_SP (STACK + 0xd000u)
#define SOURCE_ADDRESS 0x12000000u
#define JPEG_EVENT_ID 0x7e11f7b4u
#define JPEG_LOCK 0x7e239f37u
#define JPEG_UNLOCK 0x7e239f60u
#define JPEG_SETUP 0x7e211186u
#define JPEG_START 0x7e2111eeu
#define JPEG_WAIT 0x7e22270fu
#define JPEG_CLEANUP 0x7e21128bu
#define JPEG_LOG_ERROR 0x7e211055u
#define JPEG_ABORT 0x7e211a00u

static uint8_t *image, stack_ram[65536], descriptor[32];
static uint8_t context[0x4600], art_globals[16];
static uint8_t log_return[8] = {0xdf, 0x20, 16};
static uint8_t rec_return[8] = {0xdf, 0xa0, 12};
static uint8_t codec_return[8] = {0xdf, 0xf0, 16};
static uint8_t settings_return[8] = {0xdf, 0xf0, 36};
static uint8_t parameter_return[8] = {0xdf, 0xc0, 12};
static unsigned entries, headers;
static unsigned codec_calls, request_words[10], geometry[4];
static uint32_t layout_end, layout_stack;
enum art_case { DESCRIPTOR_ONLY, ART_FULL, ART_SMALL, ART_CROP, ART_FULL_INTERMEDIATE };
static enum art_case art_mode;
static int inspect_codec;
static int reached_stop;
static int primary_probe;
static uint32_t primary_boundary, primary_stop, primary_alternative;
enum jpeg_case { JPEG_NONE, JPEG_SUCCESS, JPEG_STATUS_ERROR, JPEG_WAIT_ERROR, JPEG_SETUP_ERROR };
static enum jpeg_case jpeg_mode;
static unsigned jpeg_starts, jpeg_waits, jpeg_cleanups, jpeg_aborts;
static unsigned jpeg_locks, jpeg_unlocks;
static uint32_t jpeg_descriptor;
static const struct {
    uint32_t pc;
    uint8_t ret[8];
} jpeg_services[] = {
    {JPEG_SETUP, {0xdf, 0x70, 32}},
    {JPEG_START, {0xdf, 0xf0, 24}},
    {JPEG_WAIT, {0xdf, 0xc0, 16}},
    {JPEG_CLEANUP, {0xdf, 0xf0, 32}},
    {JPEG_LOG_ERROR, {0xdf, 0x80, 20}},
    {JPEG_ABORT, {0xdf, 0x20, 8}},
    {JPEG_LOCK, {0xdf, 0x80, 8}},
    {JPEG_UNLOCK, {0xdf, 0x00, 0}},
};
static uint8_t zero_word[4], event_id[2] = {0x53, 0};
uint64_t emu_ns;

static int within(uint32_t address, uint32_t length, uint32_t base, uint32_t size)
{
    return address >= base && (uint64_t)address + length <= (uint64_t)base + size;
}

uint8_t *mem_host(uint32_t address, uint32_t length)
{
    if (jpeg_mode) {
        if (within(address, length, 0x8050, sizeof zero_word))
            return zero_word + (address - 0x8050);
        if (within(address, length, JPEG_EVENT_ID, sizeof event_id))
            return event_id + (address - JPEG_EVENT_ID);
        for (unsigned i = 0; i < sizeof jpeg_services / sizeof *jpeg_services; ++i)
            if (within(address, length, jpeg_services[i].pc, sizeof jpeg_services[i].ret))
                return (uint8_t *)jpeg_services[i].ret + (address - jpeg_services[i].pc);
    }
    if (within(address, length, LOG_HEAD, 8)) return log_return + (address - LOG_HEAD);
    if (within(address, length, LOG_VALUE, 8)) return log_return + (address - LOG_VALUE);
    if (art_mode && within(address, length, LOG_REC, 8)) return rec_return + (address - LOG_REC);
    if (art_mode && !inspect_codec && within(address, length, CODEC, 8))
        return codec_return + (address - CODEC);
    if (inspect_codec && within(address, length, SETTINGS, 8))
        return settings_return + (address - SETTINGS);
    if (inspect_codec && within(address, length, PARAMETER, 8))
        return parameter_return + (address - PARAMETER);
    if (within(address, length, BASE, IMAGE_BYTES)) return image + (address - BASE);
    if (within(address, length, STACK, sizeof stack_ram)) return stack_ram + (address - STACK);
    if (art_mode && within(address, length, CONTEXT, sizeof context)) return context + (address - CONTEXT);
    if (art_mode && within(address, length, ART_GLOBAL, sizeof art_globals)) return art_globals + (address - ART_GLOBAL);
    if (!art_mode && within(address, length, DESC, sizeof descriptor)) return descriptor + (address - DESC);
    return NULL;
}

uint32_t mem_rd(uint32_t address, int size)
{
    uint8_t *p = mem_host(address, (uint32_t)size);
    if (!p) emu_abort(PC, "unmapped read %08x", address);
    uint32_t v = 0;
    for (int i = 0; i < size; ++i) v |= (uint32_t)p[i] << (i * 8);
    return v;
}

void mem_wr(uint32_t address, uint32_t value, int size)
{
    if (inspect_codec && size == 2 && (address == CONTEXT + 132 || address == CONTEXT + 134)) {
        context[address - CONTEXT] = (uint8_t)value;
        context[address - CONTEXT + 1] = (uint8_t)(value >> 8);
        return;
    }
    if (!within(address, (uint32_t)size, STACK, sizeof stack_ram))
        emu_abort(PC, "write outside stack %08x", address);
    for (int i = 0; i < size; ++i) stack_ram[address - STACK + i] = (uint8_t)(value >> (8 * i));
}

void mem_misaligned(uint32_t address, int size, int write_access)
{
    emu_abort(PC, "misaligned access %08x size %d write %d", address, size, write_access);
}

int hle_is_hook(uint32_t address)
{
    if (primary_probe && (address == primary_stop || (primary_alternative && address == primary_alternative)))
        return 1;
    if (jpeg_mode)
        for (unsigned i = 0; i < sizeof jpeg_services / sizeof *jpeg_services; ++i)
            if (address == jpeg_services[i].pc) return 1;
    return address == CALLER + 7 || (layout_end && address == layout_end) ||
           (inspect_codec && (address == LAYOUT_DIRECT_END || address == PARAMETER)) ||
           address == LOG_HEAD || address == LOG_VALUE ||
           (art_mode && address == LOG_REC) || (art_mode && !inspect_codec && address == CODEC);
}

int hle_check(cpu_t *cpu)
{
    uint32_t pc = cpu->regs[REG_PC];
    if (primary_probe && (pc == primary_stop || (primary_alternative && pc == primary_alternative))) {
        primary_boundary = pc;
        emu_stop = 1;
        return 1;
    }
    if (pc == CALLER + 7 || (layout_end && pc == layout_end)) {
        reached_stop = emu_stop = 1;
        return 1;
    }
    if (inspect_codec && pc == LAYOUT_DIRECT_END)
        layout_stack = cpu->regs[REG_SP];
    if (jpeg_mode && pc == JPEG_SETUP) {
        if (cpu->regs[REG_A0] != jpeg_descriptor || mem_rd(jpeg_descriptor, 4) != SOURCE_ADDRESS ||
            mem_rd(jpeg_descriptor + 144, 2) != 4608 || mem_rd(jpeg_descriptor + 146, 2) != 3456)
            emu_abort(pc, "unexpected JPEG setup descriptor");
        mem_wr(jpeg_descriptor + 104, 0, 2);
        cpu->regs[REG_D0] = jpeg_mode == JPEG_SETUP_ERROR ? 0x9a07u : 0;
    }
    if (jpeg_mode && pc == JPEG_START) {
        if (cpu->regs[REG_A0] != jpeg_descriptor || mem_rd(jpeg_descriptor + 104, 2) != 0)
            emu_abort(pc, "unexpected JPEG start descriptor");
        ++jpeg_starts;
    }
    if (jpeg_mode && pc == JPEG_WAIT) {
        const uint32_t sp = cpu->regs[REG_SP] + 16;
        if (cpu->regs[REG_D0] != 0x53 || cpu->regs[REG_D0 + 1] != 15 ||
            cpu->regs[REG_A0 + 1] != 1 || cpu->regs[REG_A0] != sp + 20 ||
            mem_rd(sp + 4, 4) != 1000 || mem_rd(sp + 8, 4) != jpeg_descriptor + 194 ||
            jpeg_waits)
            emu_abort(pc, "unexpected JPEG wait contract");
        ++jpeg_waits;
        if (jpeg_mode == JPEG_WAIT_ERROR) {
            cpu->regs[REG_D0] = (uint32_t)-2;
        } else {
            mem_wr(sp + 20, 2, 4);
            mem_wr(jpeg_descriptor + 104, jpeg_mode == JPEG_STATUS_ERROR ? 0x1234 : 0, 2);
            cpu->regs[REG_D0] = 0;
        }
    }
    if (jpeg_mode && (pc == JPEG_ABORT || pc == JPEG_CLEANUP)) {
        if (cpu->regs[REG_A0] != jpeg_descriptor)
            emu_abort(pc, "unexpected JPEG cleanup descriptor");
        if (pc == JPEG_ABORT) ++jpeg_aborts;
        else ++jpeg_cleanups;
    }
    if (jpeg_mode && (pc == JPEG_LOCK || pc == JPEG_UNLOCK)) {
        if (cpu->regs[REG_D0] != 2)
            emu_abort(pc, "unexpected JPEG lock ID");
        if (pc == JPEG_LOCK) {
            if (cpu->regs[REG_D0 + 1] != 1 || jpeg_locks != jpeg_unlocks)
                emu_abort(pc, "unexpected JPEG lock order");
            ++jpeg_locks;
            cpu->regs[REG_D0] = 0;
        } else {
            if (jpeg_locks != jpeg_unlocks + 1)
                emu_abort(pc, "unexpected JPEG unlock order");
            ++jpeg_unlocks;
        }
    }
    if (inspect_codec && pc == PARAMETER) {
        switch (cpu->regs[REG_D0]) {
        case 53140: cpu->regs[REG_D0] = 4000000; break;
        case 53154: cpu->regs[REG_D0] = 0; break;
        default: emu_abort(pc, "unexpected JPEG parameter");
        }
    }
    if (art_mode && !inspect_codec && pc == CODEC) {
        if (cpu->regs[REG_A0] != CONTEXT) emu_abort(pc, "unexpected codec context");
        uint32_t p = cpu->regs[REG_A0 + 1];
        if (!within(p, 40, STACK, sizeof stack_ram)) emu_abort(pc, "invalid codec request");
        memcpy(stack_ram + (CODEC_REQUEST - STACK), stack_ram + (p - STACK), 40);
        for (unsigned i = 0; i < 10; ++i) request_words[i] = mem_rd(p + 4 * i, 4);
        for (unsigned i = 0; i < 4; ++i) geometry[i] = mem_rd(p + 4 + 2 * i, 2);
        ++codec_calls;
        cpu->regs[REG_D0] = 0x1234;
    }
    if (pc == LOG_HEAD) ++headers;
    if (pc == LOG_VALUE) {
        uint32_t p = cpu->regs[REG_A0];
        char label[48];
        unsigned i;
        for (i = 0; i < sizeof label - 1; ++i) {
            unsigned c = mem_rd(p + i, 1);
            if (!c) break;
            if (c < 32 || c > 126 || c == '"' || c == '\\') emu_abort(pc, "invalid label");
            label[i] = (char)c;
        }
        label[i] = 0;
        printf("%s{\"label\":\"%s\",\"value\":%u}", entries ? "," : "", label, cpu->regs[REG_D0]);
        ++entries;
    }
    return 0;
}

void soc_tick(uint64_t cycles) { emu_ns += cycles; }
uint64_t soc_next_event(void) { return emu_ns + 1; }

static int print_codec_layout(void)
{
    layout_end = art_mode == ART_SMALL || art_mode == ART_FULL_INTERMEDIATE
               ? LAYOUT_INTERMEDIATE : CODEC_DRIVER;
    inspect_codec = 1;
    uint8_t *call = stack_ram + (CODEC_CALLER - STACK);
    uint32_t displacement = CODEC - CODEC_CALLER;
    call[0] = 0xdd;
    for (unsigned i = 0; i < 4; ++i) call[1 + i] = (uint8_t)(displacement >> (8 * i));
    call[5] = 0xf0;
    call[6] = 16;
    reached_stop = emu_stop = 0;
    cpus[0].regs[REG_PC] = CODEC_CALLER;
    cpus[0].regs[REG_SP] = CODEC_SP;
    cpus[0].regs[REG_A0] = CONTEXT;
    cpus[0].regs[REG_A0 + 1] = CODEC_REQUEST;
    cpus[0].running = 1;
    cpu_run(2000, 0);
    if (!reached_stop) return 0;
    if (layout_end == LAYOUT_INTERMEDIATE) {
        printf(",\"codec_layout\":{\"route\":\"intermediate_geometry\"}");
    } else {
        const uint32_t descriptor = cpus[0].regs[REG_A0];
        if (!layout_stack || descriptor != layout_stack + 68) return 0;
        if (jpeg_mode) return 1; /* Continue with this exact descriptor. */
        const unsigned offsets[] = {106, 108, 110, 112, 116, 118, 120, 122};
        printf(",\"codec_layout\":{\"route\":\"direct_geometry\",\"source\":%u,\"geometry_u16\":[",
               mem_rd(descriptor, 4));
        for (unsigned index = 0; index < sizeof offsets / sizeof offsets[0]; ++index)
            printf("%s%u", index ? "," : "", mem_rd(descriptor + offsets[index], 2));
        printf("],\"driver_entry\":\"0x%08x\",\"output_geometry_u16\":[%u,%u]}",
               CODEC_DRIVER, mem_rd(descriptor + 144, 2), mem_rd(descriptor + 146, 2));
    }
    return 1;
}

static int probe_jpeg_completion(void)
{
    if (!print_codec_layout()) return 0;
    jpeg_descriptor = cpus[0].regs[REG_A0];
    /* Re-enter the driver with the original descriptor and arguments on a
     * fresh stack. No CPU ISP/JPEG output is available in this model. */
    const uint32_t sp = STACK + 0xa000;
    uint8_t *call = stack_ram + (CALLER - STACK);
    const uint32_t displacement = CODEC_DRIVER - CALLER;
    call[0] = 0xdd;
    for (unsigned i = 0; i < 4; ++i) call[1 + i] = (uint8_t)(displacement >> (8 * i));
    call[5] = 0xf0;
    call[6] = 48;
    layout_end = 0;
    reached_stop = emu_stop = 0;
    cpus[0].regs[REG_PC] = CALLER;
    cpus[0].regs[REG_SP] = sp;
    cpus[0].running = 1;
    cpus[0].irq_level = 7;
    mem_wr(jpeg_descriptor + 104, 0xa5a5, 2);
    cpu_run(2000, 0);
    if (!reached_stop || cpus[0].regs[REG_SP] != sp) return 0;
    printf("{\"status\":%u,\"starts\":%u,\"waits\":%u,\"aborts\":%u,\"cleanups\":%u,"
           "\"locks\":%u,\"unlocks\":%u}\n", cpus[0].regs[REG_D0],
           jpeg_starts, jpeg_waits, jpeg_aborts, jpeg_cleanups, jpeg_locks, jpeg_unlocks);
    return 1;
}

/* Start inside the stock primary-JPEG function. Only the private test stack
 * and ROM are mapped. The runs end before allocation, ISP work or JPEG I/O. */
static uint32_t primary_segment(uint32_t pc, uint32_t end, uint32_t alternative)
{
    primary_stop = end;
    primary_alternative = alternative;
    primary_boundary = 0;
    emu_stop = 0;
    cpus[0].running = 1;
    cpus[0].regs[REG_PC] = pc;
    cpu_run(2000, 0);
    if (!primary_boundary) exit(1);
    return primary_boundary;
}

static int probe_primary_jpeg(void)
{
    const uint32_t sp = CODEC_SP, request = sp + 44, settings = sp + 240;
    const uint32_t shot = STACK + 0x1000, controls = STACK + 0x3000;
    const uint32_t input = 0x12000000u;
    const struct { unsigned mode, flags, level, geometry; } cases[] = {
        {0, 0, 2304, 0}, {0, 0, 2305, 0}, {0, 0, 2305, 1},
        {74, 0, 2305, 0}, {0, 64, 2305, 0}, {96, 0, 1537, 0}, {96, 0, 1536, 0}
    };
    primary_probe = 1;
    cpus[0].irq_level = 7;
    puts("[");
    for (unsigned i = 0; i < sizeof cases / sizeof cases[0]; ++i) {
        const uint32_t intermediate = 0x15000000u + (i << 16);
        memset(cpus[0].regs, 0, sizeof cpus[0].regs);
        memset(stack_ram, 0, sizeof stack_ram);
        cpus[0].regs[REG_SP] = sp;
        cpus[0].regs[REG_A0 + 3] = shot;
        cpus[0].regs[REG_D0 + 3] = 0;
        mem_wr(shot + 84, controls, 4);
        mem_wr(shot + 112, 1, 2);
        mem_wr(shot + 146, 1, 2);
        mem_wr(sp + 16, controls, 4);
        mem_wr(sp + 12, shot + 90, 4);
        mem_wr(sp + 28, shot + 112, 4);
        mem_wr(sp + 40, controls + 17471, 4);
        mem_wr(sp + 20, request, 4);
        mem_wr(request + 96, settings, 4);
        mem_wr(settings + 87, cases[i].mode, 1);
        mem_wr(settings + 107, cases[i].flags, 1);
        mem_wr(settings + 70, cases[i].level, 2);
        mem_wr(sp + 32, cases[i].geometry, 4);
        /* Earlier in this same call, the common descriptor builder reads the
         * capture geometry table. Run its prologue and geometry stores on a
         * separate stack frame; peripheral settings calls are outside scope. */
        mem_wr(controls + 17516, cases[i].geometry, 2);
        cpus[0].regs[REG_SP] = sp - 512;
        cpus[0].regs[REG_A0] = shot;
        cpus[0].regs[REG_A0 + 1] = request;
        cpus[0].regs[REG_D0] = 0;
        primary_segment(0x7e3f2ce7, 0x7e3f2d22, 0);
        primary_segment(0x7e3f2daa, 0x7e3f2de1, 0);
        cpus[0].regs[REG_D0 + 3] = shot + 146;
        uint32_t builder_path = primary_segment(0x7e3f2ea6, 0x7e3f2f66, 0x7e3f2eb6);
        if (builder_path == 0x7e3f2f66)
            primary_segment(builder_path, 0x7e3f2fa2, 0);
        cpus[0].regs[REG_SP] = sp;
        cpus[0].regs[REG_A0 + 3] = shot;
        cpus[0].regs[REG_D0 + 3] = 0;
        uint32_t path = primary_segment(0x7e3f310e, 0x7e3f311f, 0x7e3f3452);
        if (cpus[0].regs[REG_SP] != sp ||
            ((path == 0x7e3f3452) != (builder_path == 0x7e3f2f66))) return 1;
        unsigned bytes = 0, convert_out = 0, encode_in = 0, width = 0, height = 0;
        unsigned release_after_failure = 0, release_after_submission = 0;
        if (path == 0x7e3f311f) {
            /* Skip the lock. Use stock ROM geometry lookups and arithmetic. */
            uint32_t pool = primary_segment(0x7e3f3125, 0x7e3f3156, 0x7e3f3186);
            if (pool != (cases[i].geometry ? 0x7e3f3156u : 0x7e3f3186u)) return 1;
            bytes = cpus[0].regs[REG_D0];
        }
        inspect_codec = 1; /* Answer the codec configuration query from the fixture. */
        if (bytes) {
            /* Model the allocator return and the resolved sensor-input token.
             * Run the original conversion descriptor stores to the call edge. */
            mem_wr(sp + 8, intermediate, 4);
            cpus[0].regs[REG_D0] = input;
            primary_segment(0x7e3f31a9, 0x7e3f31b1, 0);
            if (cpus[0].regs[REG_A0] != request || mem_rd(request, 4) != input) return 1;
            convert_out = mem_rd(request + 16, 4);
            /* Exercise both stock returns with the same allocated address.
             * On error, stop at the release call before its allocator runs. */
            cpus[0].regs[REG_D0] = 0x1234;
            primary_segment(0x7e3f31b6, 0x7e23e0b0, CODEC_DRIVER);
            release_after_failure = cpus[0].regs[REG_D0];
            if (primary_boundary == CODEC_DRIVER || release_after_failure != intermediate ||
                mem_rd(shot + 90, 2) != 0x1234) return 1;
            /* Re-enter the return site as a separate successful experiment. */
            cpus[0].regs[REG_SP] = sp;
            cpus[0].regs[REG_D0] = 0;
            primary_segment(0x7e3f31b6, 0x7e3f31c5, 0);
            primary_segment(0x7e3f31c5, 0x7e3f3414, 0);
            /* Skip the logging call; run stock JPEG submission to driver entry. */
            primary_segment(0x7e3f3419, CODEC_DRIVER, 0);
            uint32_t submitted = cpus[0].regs[REG_A0];
            if (submitted != request) return 1;
            encode_in = mem_rd(submitted, 4);
            if (convert_out != intermediate || encode_in != intermediate) return 1;
            /* Model a successful JPEG return and skip its diagnostic logger. */
            cpus[0].regs[REG_SP] = sp;
            cpus[0].regs[REG_D0] = 0;
            primary_segment(0x7e3f3423, 0x7e3f342d, 0);
            primary_segment(0x7e3f3432, 0x7e23e0b0, 0);
            release_after_submission = cpus[0].regs[REG_D0];
            if (release_after_submission != intermediate || mem_rd(shot + 90, 2)) return 1;
        } else if (path == 0x7e3f3452) {
            /* Supply the resolved input token, then follow the direct submission. */
            cpus[0].regs[REG_D0] = input;
            primary_segment(0x7e3f346f, 0x7e3f356f, 0);
            /* Skip the stock synchronization service and diagnostic logger. */
            primary_segment(0x7e3f357f, CODEC_DRIVER, 0);
            if (cpus[0].regs[REG_A0] != request) return 1;
            encode_in = mem_rd(request, 4);
            if (encode_in != input) return 1;
        }
        if (encode_in) {
            width = mem_rd(request + 144, 2);
            height = mem_rd(request + 146, 2);
        }
        printf("%s{\"ucExpose\":%u,\"ucType\":%u,\"shSv\":%u,"
               "\"geometry_row\":%u,\"intermediate_branch\":%s,\"requested_bytes\":%u,"
               "\"conversion_output\":%u,\"driver_source\":%u,\"output_geometry\":[%u,%u],"
               "\"driver_input_geometry\":[%u,%u,%u],"
               "\"release_after_conversion_error\":%u,\"release_after_jpeg_return\":%u}",
               i ? ",\n" : "", cases[i].mode, cases[i].flags, cases[i].level,
               cases[i].geometry, path == 0x7e3f311f ? "true" : "false", bytes, convert_out, encode_in, width, height,
               mem_rd(request + 106, 2), mem_rd(request + 108, 2), mem_rd(request + 110, 2),
               release_after_failure, release_after_submission);
    }
    puts("]");
    return 0;
}

/* The stock RAW-edit caller of rec_misc_stl2yc has two distinct handles.
 * Resolve them to synthetic tokens, then run its request-building code. */
static int probe_still_conversion(void)
{
    const uint32_t shot = STACK + 0x1000, controls = STACK + 0x3000;
    const uint32_t destination = 0x14000000u;
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_SP] = CODEC_SP;
    cpus[0].regs[REG_A0 + 2] = shot;
    cpus[0].regs[REG_A0 + 3] = shot + 84;
    mem_wr(shot + 84, controls, 4);
    mem_wr(shot + 108, 7, 2);
    cpus[0].regs[REG_D0] = SOURCE_ADDRESS;
    primary_segment(0x7e3f281b, 0x7e3f2820, 0);
    if (cpus[0].regs[REG_D0] != 7) return 1;
    cpus[0].regs[REG_D0] = destination;
    primary_segment(0x7e3f2827, 0x7e3f5fa1, 0);
    /* Skip the logger and the settings population services. */
    primary_segment(0x7e3f5fa6, 0x7e3f5fd0, 0);
    primary_segment(0x7e3f604b, 0x7e3f60aa, 0);
    primary_segment(0x7e3f60db, 0x7e3f6105, 0);
    uint32_t sp = cpus[0].regs[REG_SP], request = mem_rd(sp + 48, 4);
    if (request != sp + 56) return 1;
    printf("{\"source\":%u,\"destination\":%u,\"input_geometry\":[%u,%u,%u],"
           "\"output_geometry\":[%u,%u]}\n", mem_rd(request, 4), mem_rd(request + 16, 4),
           mem_rd(request + 106, 2), mem_rd(request + 108, 2), mem_rd(request + 110, 2),
           mem_rd(request + 144, 2), mem_rd(request + 146, 2));
    return 0;
}

int main(int argc, char **argv)
{
    int still_conversion = 0;
    if (argc != 2 && argc != 3) return 2;
    if (argc == 3) {
        if (!strcmp(argv[2], "art-full")) art_mode = ART_FULL;
        else if (!strcmp(argv[2], "art-small")) art_mode = ART_SMALL;
        else if (!strcmp(argv[2], "art-crop")) art_mode = ART_CROP;
        else if (!strcmp(argv[2], "art-full-intermediate")) art_mode = ART_FULL_INTERMEDIATE;
        else if (!strcmp(argv[2], "jpeg-success")) jpeg_mode = JPEG_SUCCESS;
        else if (!strcmp(argv[2], "jpeg-status-error")) jpeg_mode = JPEG_STATUS_ERROR;
        else if (!strcmp(argv[2], "jpeg-wait-error")) jpeg_mode = JPEG_WAIT_ERROR;
        else if (!strcmp(argv[2], "jpeg-setup-error")) jpeg_mode = JPEG_SETUP_ERROR;
        else if (!strcmp(argv[2], "primary-jpeg")) primary_probe = 1;
        else if (!strcmp(argv[2], "still-conversion")) primary_probe = still_conversion = 1;
        else return 2;
    }
    if (jpeg_mode) art_mode = ART_FULL;
    FILE *f = fopen(argv[1], "rb");
    image = malloc(IMAGE_BYTES);
    if (!f || !image || fread(image, 1, IMAGE_BYTES, f) != IMAGE_BYTES || fgetc(f) != EOF) return 2;
    fclose(f);
    if (primary_probe) {
        int result = still_conversion ? probe_still_conversion() : probe_primary_jpeg();
        free(image);
        return result;
    }
    const uint32_t words[] = {0x12345678, 0x87654321};
    for (unsigned i = 0; i < 8; ++i) descriptor[i] = (uint8_t)(words[i / 4] >> (8 * (i % 4)));
    for (unsigned i = 0; i < 10; ++i) {
        descriptor[8 + 2 * i] = (uint8_t)(0x310 + i);
        descriptor[9 + 2 * i] = 3;
    }
    for (unsigned i = 0; i < 4; ++i) descriptor[28 + i] = (uint8_t)(0xabcdef01u >> (8 * i));
    unsigned picture_mode = art_mode == ART_SMALL || art_mode == ART_FULL_INTERMEDIATE;
    if (art_mode) {
        uint32_t b0 = CONTEXT + 0x100;
        for (unsigned i = 0; i < 4; ++i) {
            context[84 + i] = (uint8_t)(b0 >> (8 * i));
            art_globals[i] = (uint8_t)(SOURCE_ADDRESS >> (8 * i));
        }
        context[146] = art_mode == ART_CROP ? 2 : 1;
        context[0x100 + 17454] = (uint8_t)picture_mode;
        const uint16_t width = art_mode == ART_SMALL ? 640 : 4608;
        const uint16_t height = art_mode == ART_SMALL ? 480 : 3456;
        const uint16_t dimensions[] = {width, height, width, art_mode == ART_CROP ? 3072 : height,
                                       0, art_mode == ART_CROP ? 192 : 0};
        for (unsigned i = 0; i < 6; ++i) {
            art_globals[4 + 2 * i] = (uint8_t)dimensions[i];
            art_globals[5 + 2 * i] = (uint8_t)(dimensions[i] >> 8);
        }
    }
    uint8_t *call = stack_ram + 0x100;
    uint32_t displacement = (art_mode ? 0x7e3ed85cu : 0x7e40fba4u) - CALLER;
    call[0] = 0xdd;
    for (unsigned i = 0; i < 4; ++i) call[1 + i] = (uint8_t)(displacement >> (8 * i));
    call[5] = art_mode ? 0xb0 : 0x20; call[6] = art_mode ? 56 : 8; call[7] = 0xcb;
    cpus[0].running = 1;
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_PC] = CALLER;
    cpus[0].regs[REG_SP] = STACK + 0xf000;
    cpus[0].regs[REG_A0] = art_mode ? CONTEXT : DESC;
    const unsigned saved[] = {2, 3, REG_A0 + 2, REG_A0 + 3};
    for (unsigned i = 0; i < 4; ++i) cpus[0].regs[saved[i]] = 0xcafe1000u + i;
    if (!art_mode) printf("{\"fields\":[");
    cpu_run(4000, 0);
    int preserved = cpus[0].regs[REG_SP] == STACK + 0xf000;
    for (unsigned i = 0; i < 4; ++i) preserved &= cpus[0].regs[saved[i]] == 0xcafe1000u + i;
    if (art_mode) {
        if (!reached_stop || !preserved || codec_calls != 1) return 1;
        if (jpeg_mode) {
            const int success = probe_jpeg_completion();
            free(image);
            return success ? 0 : 1;
        }
        printf("{\"buffer_address\":%u,\"geometry_u16\":[%u,%u,%u,%u],\"request_words\":[",
               request_words[0], geometry[0], geometry[1], geometry[2], geometry[3]);
        for (unsigned i = 0; i < 10; ++i) printf("%s%u", i ? "," : "", request_words[i]);
        printf("],\"codec_calls\":%u,\"picture_mode\":%u,\"native_result\":%u",
               codec_calls, picture_mode, cpus[0].regs[REG_D0]);
        if (!print_codec_layout()) return 1;
    } else printf("]");
    printf(",\"instructions\":%llu,\"registers_and_stack_preserved\":%s}\n",
           (unsigned long long)cpus[0].icount, preserved ? "true" : "false");
    free(image);
    return reached_stop && preserved && (art_mode ? codec_calls == 1 : headers == 1 && entries == 13) ? 0 : 1;
}

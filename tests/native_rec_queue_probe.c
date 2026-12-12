/* SPDX-License-Identifier: GPL-3.0-or-later
 * Evidence-only runner for the stock CPU0 boot message-buffer configuration.
 * The host allocator supplies addresses. No device, kernel modification or IO.
 */
#define main image_probe_cli
#define mem_rd common_mem_rd
#define mem_wr common_mem_wr
#include "../tools/ep5_image_probe.c"
#undef mem_wr
#undef mem_rd
#undef main

#define FIRST_CONTROL 0xa0880000u
static uint8_t controls[0x30000], kernel_pointer[4], core_number[4];
static uint32_t b3_ring_address;
static uint8_t b3_ring[20];

static uint8_t *state(uint32_t a, int n)
{
    if (within(a, n, FIRST_CONTROL, sizeof controls)) return controls + (a - FIRST_CONTROL);
    if (b3_ring_address && within(a, n, b3_ring_address, sizeof b3_ring))
        return b3_ring + (a - b3_ring_address);
    if (within(a, n, 0x8ff00004, 4)) return kernel_pointer + (a - 0x8ff00004);
    if (within(a, n, 0x8050, 4)) return core_number + (a - 0x8050);
    return NULL;
}

uint32_t mem_rd(uint32_t a, int n)
{
    uint8_t *p = state(a, n);
    if (!p) return common_mem_rd(a, n);
    uint32_t value = 0;
    for (int i = 0; i < n; ++i) value |= (uint32_t)p[i] << (8*i);
    return value;
}

void mem_wr(uint32_t a, uint32_t value, int n)
{
    uint8_t *p = state(a, n);
    if (!p) { common_mem_wr(a, value, n); return; }
    for (int i = 0; i < n; ++i) p[i] = (uint8_t)(value >> (8*i));
}

static uint32_t run(uint32_t start, uint32_t stop, uint32_t other)
{
    primary_stop = stop;
    primary_alternative = other;
    primary_boundary = 0;
    emu_stop = 0;
    cpus[0].regs[REG_PC] = start;
    cpus[0].running = 1;
    cpu_run(500000, 0);
    if (primary_boundary != stop && (!other || primary_boundary != other))
        emu_abort(PC, "unexpected stop while initializing stock message buffers");
    return primary_boundary;
}

static int load_rom(const char *path)
{
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    image = malloc(IMAGE_BYTES);
    int ok = image && fread(image, 1, IMAGE_BYTES, f) == IMAGE_BYTES && fgetc(f) == EOF;
    fclose(f);
    return ok;
}

static int initialize_message_buffers(int print_report)
{
    primary_probe = 1;
    cpus[0].regs[REG_SP] = STACK + 0xc000;
    cpus[0].irq_level = 7;
    run(0x7e112d82, 0x7e112d96, 0);
    if (mem_rd(0x8ff00004, 4) != 0x7e11fb48) return 3;
    run(0x7e1133ec, 0x7e113406, 0);
    uint32_t row = cpus[0].regs[REG_A0+2];
    const uint32_t objects = cpus[0].regs[REG_D0+2];
    if (row != 0x7e11b6ec || objects != 0x7e11d8c0) return 4;
    uint32_t next_local_address = 0x61000000;
    uint32_t initialized = 0, dynamic = 0, b3_size_at_allocator = 0;
    while (mem_rd(row, 2)) {
        uint32_t id = mem_rd(row, 2), control = mem_rd(objects + 4*((id&0xfff)-1), 4);
        uint32_t stop = run(0x7e113406, 0x7e110da7, 0x7e113441);
        if (stop == 0x7e110da7) {
            uint32_t size = cpus[0].regs[REG_D0];
            if (size != mem_rd(row+12, 4) || mem_rd(row+16, 4)) return 5;
            if (id == 0xb3) {
                b3_size_at_allocator = size;
                b3_ring_address = next_local_address;
            }
            cpus[0].regs[REG_A0] = next_local_address;
            next_local_address += (size+3)&~3u;
            ++dynamic;
            run(0x7e110dac, 0x7e113441, 0);
        }
        if (mem_rd(control, 2) != id || mem_rd(control+24, 4) != mem_rd(row+8, 4) ||
            mem_rd(control+28, 4) != mem_rd(row+12, 4) ||
            mem_rd(control+48, 4) != mem_rd(row+12, 4) || mem_rd(control+52, 4) ||
            mem_rd(control+36, 4) != mem_rd(control+40, 4) ||
            mem_rd(control+36, 4) + mem_rd(control+28, 4) != mem_rd(control+44, 4))
            return 6;
        ++initialized;
        run(0x7e113441, 0x7e113406, 0);
        row = cpus[0].regs[REG_A0+2];
        if (initialized > 240) return 7;
    }
    run(0x7e113406, 0x7e113445, 0);
    const uint32_t control = mem_rd(objects + 4*(0xb3-1), 4);
    if (control != 0xa089184c || b3_size_at_allocator != 20 ||
        mem_rd(control+24, 4) != 16 || mem_rd(control+28, 4) != 20) return 8;
    if (print_report) printf("{\"initialized_rows\":%u,\"modeled_allocations\":%u,\"configuration_end\":%u,"
           "\"b3_control\":%u,\"b3_maximum_message_bytes\":%u,\"b3_ring_bytes\":%u,"
           "\"b3_allocator_request_bytes\":%u,\"b3_initial_free_bytes\":%u,"
           "\"b3_initial_item_count\":%u}\n", initialized,dynamic,row,control,
           mem_rd(control+24,4),mem_rd(control+28,4),b3_size_at_allocator,
           mem_rd(control+48,4),mem_rd(control+52,4));
    return 0;
}

#ifndef EP5_REC_IO_TEST
int main(int argc, char **argv)
{
    if (argc != 2 || !load_rom(argv[1])) return 2;
    int status = initialize_message_buffers(1);
    free(image);
    return status;
}
#endif

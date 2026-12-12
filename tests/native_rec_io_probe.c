/* SPDX-License-Identifier: GPL-3.0-or-later
 * Run the separately linked REC I/O veneer and stock CPU0 message-buffer
 * send/receive on a single, natively initialized REC_ART_POST queue.
 */
#define EP5_REC_IO_TEST
#include "native_rec_queue_probe.c"

#define KERNEL 0x7e11fb48u
#define B3_CONTROL 0xa089184cu
#define BRIDGE (STACK + 0x1000u)
#define SEND_CALLER (STACK + 0x200u)
#define RECV_CALLER (STACK + 0x300u)
#define CALL_SP (STACK + 0xc000u)
#define SOURCE (STACK + 0x2000u)
#define DEST (STACK + 0x3000u)

static uint32_t ready_head(void) { return mem_rd(KERNEL + 64, 4) + 11*8; }

static uint32_t configure_rec_task(void)
{
    uint32_t task = mem_rd(0x7e11cb40u + 4*(0x37-1), 4);
    uint32_t ready = ready_head();
    mem_wr(mem_rd(KERNEL + 96, 4), task, 4);
    mem_wr(mem_rd(KERNEL + 68, 4), ready, 4);
    mem_wr(task, ready, 4); mem_wr(task + 4, ready, 4);
    mem_wr(task + 8, 11, 2); mem_wr(task + 12, 2, 2); mem_wr(task + 16, 0x37, 2);
    mem_wr(ready, task, 4); mem_wr(ready + 4, task, 4);
    return task;
}

static void caller(uint32_t address, uint32_t entry, unsigned mask, unsigned frame)
{
    /* Original MN10300 CALL rel32 register mask, frame size; return to +7. */
    mem_wr(address, 0xdd, 1);
    uint32_t displacement = entry - address;
    for (unsigned i = 0; i < 4; ++i) mem_wr(address+1+i, displacement >> (i*8), 1);
    mem_wr(address+5, mask, 1); mem_wr(address+6, frame, 1);
}

static int send(unsigned size)
{
    cpus[0].regs[REG_SP] = CALL_SP;
    cpus[0].regs[REG_D0] = 0xb3;
    cpus[0].regs[REG_D0+1] = size;
    cpus[0].regs[REG_A0] = SOURCE;
    run(SEND_CALLER, 0x7e11453a, 0);
    /* Model the global cross-core lock entry/exit only. The stock kernel
     * executes capacity checks, size prefix, ring copies and accounting. */
    run(0x7e11453f, 0x7e1145f4, 0);
    run(0x7e1145f9, SEND_CALLER + 7, 0);
    if (cpus[0].regs[REG_SP] != CALL_SP) emu_abort(PC, "send stack mismatch");
    return (int32_t)cpus[0].regs[REG_D0];
}

static int receive(unsigned expected)
{
    const unsigned registers[] = {REG_D0+2, REG_D0+3, REG_A0+2, REG_A0+3};
    for (unsigned i = 0; i < 4; ++i) cpus[0].regs[registers[i]] = 0x24688000u + i;
    memset(stack_ram + (DEST - STACK - 4), 0xa5, 24);
    memset(stack_ram + (CALL_SP - STACK + 4), 0xc3, 16);
    memset(stack_ram + (CALL_SP - STACK - 2048), 0xd7, 16);
    cpus[0].regs[REG_SP] = CALL_SP;
    cpus[0].regs[REG_D0] = DEST;
    uint32_t path = run(RECV_CALLER, 0x7e117c7c, 0x7e13307e);
    if (path != 0x7e117c7c || cpus[0].regs[REG_A0] != DEST ||
        cpus[0].regs[REG_D0] != 0xb3 || cpus[0].regs[REG_D0+1] != UINT32_MAX)
        emu_abort(PC, "incorrect original queue route or receive arguments");
    run(0x7e117c7c, 0x7e117cfd, 0);
    run(0x7e117d02, 0x7e117e07, 0);
    run(0x7e117e0c, RECV_CALLER + 7, 0);
    if (cpus[0].regs[REG_D0] != expected || cpus[0].regs[REG_SP] != CALL_SP) return 0;
    for (unsigned i = 0; i < 4; ++i)
        if (cpus[0].regs[registers[i]] != 0x24688000u+i) return 0;
    for (unsigned i = 0; i < 16; ++i)
        if (mem_rd(CALL_SP+4+i, 1) != 0xc3 || mem_rd(CALL_SP-2048+i, 1) != 0xd7) return 0;
    for (int i = -4; i < 20; ++i) {
        uint32_t value = i >= 0 && (unsigned)i < expected ? mem_rd(SOURCE+i, 1) : 0xa5;
        if (mem_rd(DEST+i, 1) != value) return 0;
    }
    return 1;
}

static int check_io(unsigned size)
{
    uint32_t start = mem_rd(B3_CONTROL + 36, 4) - b3_ring_address;
    for (unsigned i = 0; i < size; ++i) mem_wr(SOURCE+i, 0x30+i+size, 1);
    uint8_t snapshot[sizeof b3_ring];
    memcpy(snapshot, b3_ring, sizeof snapshot);
    int status = send(size);
    if (size > sizeof b3_ring - 4) {
        if (status != -17 || memcmp(snapshot, b3_ring, sizeof snapshot) ||
            mem_rd(B3_CONTROL+36, 4) != b3_ring_address + start ||
            mem_rd(B3_CONTROL+48, 4) != 20 || mem_rd(B3_CONTROL+52, 4)) return 0;
        printf("{\"kind\":\"rejected_send\",\"bytes\":%u,\"send_status\":%d}\n", size, status);
        return 1;
    }
    if (status || mem_rd(B3_CONTROL+48, 4) != 16-size || mem_rd(B3_CONTROL+52, 4) != 1) return 0;
    for (unsigned i = 0; i < 4; ++i)
        if (b3_ring[(start+i)%20] != (uint8_t)(size >> (i*8))) return 0;
    for (unsigned i = 0; i < size; ++i)
        if (b3_ring[(start+4+i)%20] != mem_rd(SOURCE+i, 1)) return 0;
    if (!receive(size)) return 0;
    uint32_t end = (start+4+size)%20;
    if (mem_rd(B3_CONTROL+36, 4) != b3_ring_address+end ||
        mem_rd(B3_CONTROL+40, 4) != b3_ring_address+end ||
        mem_rd(B3_CONTROL+48, 4) != 20 || mem_rd(B3_CONTROL+52, 4)) return 0;
    printf("{\"kind\":\"receive\",\"bytes\":%u,\"return_count\":%u,"
           "\"ring_start\":%u,\"ring_end\":%u,\"callee_saved\":true,"
           "\"stack_restored\":true,\"sentinels_intact\":true}\n",
           size, cpus[0].regs[REG_D0], start, end);
    return 1;
}

static int check_delay(unsigned argument)
{
    memset(controls, 0, sizeof controls);
    memset(cpus, 0, sizeof cpus);
    cpus[0].regs[REG_SP] = CALL_SP;
    cpus[0].irq_level = 7;
    uint32_t task = configure_rec_task(), ready = ready_head(), wait = mem_rd(KERNEL+72, 4);
    mem_wr(wait, wait, 4); mem_wr(wait+4, wait, 4);
    cpus[0].regs[REG_D0] = argument;
    run(argument ? 0x7e3f226b : 0x7e3f226a, 0x7e1116b7, 0);
    run(0x7e1116bc, 0x7e114860, 0);
    if (mem_rd(task+36, 4) != argument+1 || mem_rd(task+12, 2) != 4 ||
        mem_rd(task+14, 2) != 2 || mem_rd(ready, 4) != ready ||
        mem_rd(wait, 4) != task+28 || mem_rd(wait+4, 4) != task+28) return 0;
    cpu_t suspended = cpus[0];
    for (unsigned ticks = 1; ticks <= argument+1; ++ticks) {
        memset(cpus, 0, sizeof cpus);
        cpus[0].regs[REG_SP] = STACK + 0x9000;
        cpus[0].irq_level = 7;
        /* The fixture supplies the tick. The original code walks and
         * updates both the timeout queue and the ready queue. */
        run(0x7e1176a6, 0x7e117818, 0);
        if (mem_rd(task+36, 4) != argument+1-ticks) return 0;
        if (ticks <= argument && (mem_rd(task+12, 2) != 4 || mem_rd(ready, 4) != ready)) return 0;
    }
    if (mem_rd(task+12, 2) != 2 || mem_rd(ready, 4) != task ||
        mem_rd(wait, 4) != wait || mem_rd(task+64, 4) != (uint32_t)-50) return 0;
    cpus[0] = suspended; /* Scheduler resumes the native call frame. */
    run(0x7e114865, 0x7e111706, 0);
    run(0x7e11170b, 0x7e3f2270, 0);
    if (cpus[0].regs[REG_D0] || cpus[0].regs[REG_SP] != CALL_SP) return 0;
    printf("{\"kind\":\"delay\",\"argument\":%u,\"wait_reason\":2,"
           "\"ticks_before_ready\":%u,\"return_status\":0}\n", argument, argument+1);
    return 1;
}

int main(int argc, char **argv)
{
    if (argc != 3 || !load_rom(argv[1]) || initialize_message_buffers(0)) return 2;
    FILE *bridge = fopen(argv[2], "rb");
    if (!bridge) return 2;
    size_t length = fread(stack_ram + (BRIDGE - STACK), 1, 512, bridge);
    int valid = length && length < 512 && !ferror(bridge);
    fclose(bridge);
    if (!valid) return 2;
    caller(SEND_CALLER, 0x7e1144aa, 0xf0, 32);
    caller(RECV_CALLER, BRIDGE, 0, 0);
    configure_rec_task();
    /* The last native 16-byte receive starts at 19: even its four-byte
     * prefix wraps. Earlier cases also split the payload across the end. */
    const unsigned sizes[] = {12, 16, 11, 12, 16, 12, 12, 16, 17};
    for (unsigned i=0; i<sizeof sizes/sizeof *sizes; ++i)
        if (!check_io(sizes[i])) emu_abort(PC, "receive contract failed for %u bytes", sizes[i]);
    const unsigned delays[] = {0, 1, 3};
    for (unsigned i=0; i<sizeof delays/sizeof *delays; ++i)
        if (!check_delay(delays[i])) emu_abort(PC, "delay contract failed for %u", delays[i]);
    free(image);
    return 0;
}

/* W8 Hook-3 minimal working SD-write hook proof on the pinned E-P5 MN103 model.
 *
 * Executes the real stock write veneer 0x7e29159b (message 0x10003) with a
 * synthetic buffer/file handle. The backend selector 0x7e2914f1 is intercepted
 * to force the message path (return 0); the RTOS message backend 0x7e13452b is
 * intercepted to record the marshaled write request and publish a result. This
 * proves the write veneer reads its 4 args, builds the stack param block, and
 * posts message 0x10003 on the FILEFGND channel with buf/size/count/file, then
 * returns the backend result via ret [d2,d3,a2,a3],40.
 *
 * Control: forcing the selector to return 1 reaches the direct backend
 * 0x7e296798 instead (branch selection proven both ways).
 *
 * No card I/O, no camera, no firmware execution on hardware. The message path
 * is synchronous in stock (post + wait), so it must NOT run in key/draw callbacks.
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
#define BUF    (STACK_BASE + 0x1000u)
#define FRAME  (STACK_BASE + 0xf000u)

#define WRITE_VENEER 0x7e29159bu
#define SELECTOR     0x7e2914f1u
#define MSG_BACKEND  0x7e13452bu
#define DIRECT_WRITE 0x7e296798u
#define CHANNEL_GLOB 0x7e11f938u

static int stopped;
static int sel_ret;          /* value the backend selector returns */
static struct { int hit; uint32_t msg, channel, param, buf, size, count, file; } msg;
static struct { int hit; uint32_t buf, size, count, file; } direct;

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
static void wr32(uint32_t a, uint32_t v){ mem_wr(a,v,4); }

/* undo a direct `call target,[regs],imm8`: return addr at [SP+imm8], SP+=imm8 */
static void return_call(cpu_t *c, uint32_t imm8, uint32_t retval)
{
    uint32_t sp = c->regs[REG_SP];
    uint32_t ret = mem_rd(sp + imm8, 4);
    c->regs[REG_SP] = sp + imm8;
    c->regs[REG_D0] = retval;
    c->regs[REG_PC] = ret;
}

int hle_is_hook(uint32_t pc)
{
    return pc == CALLER+7 || pc == SELECTOR || pc == MSG_BACKEND || pc == DIRECT_WRITE;
}
int hle_check(cpu_t *c)
{
    uint32_t pc = c->regs[REG_PC];
    if (pc == CALLER+7) { stopped = emu_stop = 1; return 1; }
    if (pc == SELECTOR) {
        /* call 0x7e2914f1,[],8 : force message(0) or direct(1) path */
        return_call(c, 8, (uint32_t)sel_ret);
        return 1;
    }
    if (pc == MSG_BACKEND) {
        /* call 0x7e13452b,[d2,d3],12 : A0=param block(sp+4), D1=msg, D0=channel */
        msg.hit = 1;
        msg.msg = c->regs[REG_D0+1];
        msg.channel = c->regs[REG_D0] & 0xffffu;
        msg.param = c->regs[REG_A0];
        msg.buf   = mem_rd(msg.param + 4, 4);
        msg.size  = mem_rd(msg.param + 8, 4);
        msg.count = mem_rd(msg.param + 12, 4);
        msg.file  = mem_rd(msg.param + 16, 4);
        mem_wr(msg.param + 0, msg.size * msg.count, 4); /* publish bytes-written */
        return_call(c, 12, 0);
        return 1;
    }
    if (pc == DIRECT_WRITE) {
        /* call 0x7e296798,[d2,d3,a2,a3],20 : A0=buf,D0=size,D1=count,A1=file */
        direct.hit = 1;
        direct.buf = c->regs[REG_A0];
        direct.size = c->regs[REG_D0];
        direct.count = c->regs[REG_D0+1];
        direct.file = c->regs[REG_A0+1];
        return_call(c, 20, 0x5a5a);
        return 1;
    }
    return 0;
}

static void build_scene(void)
{
    memset(stack_ram, 0, sizeof stack_ram);
    memset(&msg, 0, sizeof msg);
    memset(&direct, 0, sizeof direct);
    stopped = 0;
    wr32(CHANNEL_GLOB, 0x0022);            /* FILEFGND channel handle */
    /* synthetic payload + file handle */
    for (int i = 0; i < 64; i++) wr8(BUF + i, (uint8_t)(0xa0 + i));
    /* caller: call write_veneer,[d2,d3,a2,a3],40 ; idle */
    int32_t disp = (int32_t)(WRITE_VENEER - CALLER);
    wr8(CALLER+0, 0xdd);
    wr32(CALLER+1, (uint32_t)disp);
    wr8(CALLER+5, 0xf0); wr8(CALLER+6, 40);
    wr8(CALLER+7, 0xcc); wr32(CALLER+8, 0);
}

static uint32_t run(uint32_t buf, uint32_t size, uint32_t count, uint32_t file)
{
    cpu_t *cpu = &cpus[0];
    memset(cpu->regs, 0, sizeof cpu->regs);
    cpu->running = 1;
    cpu->irq_level = 7;
    cpu->regs[REG_SP] = FRAME;
    cpu->regs[REG_PC] = CALLER;
    cpu->regs[REG_A0] = buf;
    cpu->regs[REG_D0] = size;
    cpu->regs[REG_D0+1] = count;
    cpu->regs[REG_A0+1] = file;
    cpu->halted = 0;
    emu_stop = 0; stopped = 0;
    cpu_run(200000, 0);
    stopped = emu_stop;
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

    /* positive: message path (selector returns 0) */
    build_scene(); sel_ret = 0;
    uint32_t r = run(BUF, 64, 1, 0x12345678);
    if (!stopped) return fail("did not return", r);
    if (!msg.hit) return fail("message backend not reached", r);
    if (msg.msg != 0x10003) return fail("wrong message number", msg.msg);
    if (msg.channel != 0x22) return fail("wrong channel", msg.channel);
    if (msg.buf != BUF || msg.size != 64 || msg.count != 1 || msg.file != 0x12345678)
        return fail("param block not marshaled", r);
    if (r != 64) return fail("result not returned", r);
    if (cpus[0].regs[REG_SP] != FRAME) return fail("stack not restored", r);

    /* control: direct path (selector returns 1) reaches direct backend */
    build_scene(); sel_ret = 1;
    r = run(BUF, 64, 1, 0x12345678);
    if (!stopped) return fail("direct did not return", r);
    if (!direct.hit || msg.hit) return fail("direct branch not selected", r);
    if (direct.buf != BUF || direct.size != 64 || direct.count != 1 || direct.file != 0x12345678)
        return fail("direct args wrong", r);
    if (r != 0x5a5a) return fail("direct result not returned", r);

    printf("{\"write_veneer\":\"0x7e29159b\",\"message_path\":true,\"msg_0x10003\":true,"
           "\"channel_0x22\":true,\"param_marshaled\":true,\"result_returned\":true,"
           "\"frame40_restored\":true,\"direct_branch_control\":true,"
           "\"physical_camera_test\":false}\n");
    return 0;
}

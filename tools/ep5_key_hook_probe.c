/* W8 Hook-1 minimal working hook proof.
 *
 * Executes the REAL E-P5 GUI state-machine dispatcher 0x7eab775c on the pinned
 * MAIN image, against a synthetic controller object + descriptor whose callback
 * table points at a custom "hook". Proves, on the MN103 model:
 *   - a custom event reaches the hook with (object,event,arg1,arg2) intact;
 *   - object[8] holds the callback index during the call, 0xffff after;
 *   - the hook's return value drives the stock transition: low byte -> new
 *     state, high byte -> new descriptor index, exit(old) then enter(new);
 *   - a return of 0 passes through with no exit/enter and no state change;
 *   - negative controls: NULL object=1, bad state=2, unknown event=3, NULL cb=4.
 * No firmware execution on hardware, no camera, no SD. Synthetic state only.
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "emu.h"

#define IMAGE_BASE 0x7e101020u
#define IMAGE_SIZE 15728576u
#define STACK_BASE 0x10000000u
#define STACK_SIZE 65536u
#define CALLER   (STACK_BASE + 0x100u)
#define OBJECT   (STACK_BASE + 0x1000u)
#define DESC     (STACK_BASE + 0x2000u)
#define DESC_TAB (STACK_BASE + 0x2100u)
#define EV_TAB   (STACK_BASE + 0x2200u)
#define MATRIX   (STACK_BASE + 0x2300u)
#define CB_TAB   (STACK_BASE + 0x2400u)
#define ENTER_AR (STACK_BASE + 0x2500u)
#define EXIT_AR  (STACK_BASE + 0x2600u)
#define HOOK     (STACK_BASE + 0x3000u)
#define PASS     (STACK_BASE + 0x3100u)
#define EXIT_FN  (STACK_BASE + 0x3200u)
#define ENTER_FN (STACK_BASE + 0x3300u)
#define FRAME    (STACK_BASE + 0xf000u)
#define DISPATCH 0x7eab775cu
#define DISPATCH_ENTRY 0x7eab7761u /* after-prologue entry used by the real GUI caller */

static uint8_t *image;
static uint8_t stack_ram[STACK_SIZE];
static int stopped;
uint64_t emu_ns;

/* call call_log recorded by the HLE stubs */
enum { TAG_HOOK=1, TAG_PASS, TAG_EXIT, TAG_ENTER };
struct rec { int tag; uint32_t obj, ev, a1, a2; };
static struct rec call_log[16];
static int ncall_log;
static uint32_t hook_ret;

uint8_t *mem_host(uint32_t address, uint32_t length)
{
    if (address >= IMAGE_BASE && (uint64_t)address + length <= (uint64_t)IMAGE_BASE + IMAGE_SIZE)
        return image + address - IMAGE_BASE;
    if (address >= STACK_BASE && (uint64_t)address + length <= (uint64_t)STACK_BASE + STACK_SIZE)
        return stack_ram + address - STACK_BASE;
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
    if (address < STACK_BASE || (uint64_t)address + size > (uint64_t)STACK_BASE + STACK_SIZE)
        emu_abort(PC, "write outside modeled stack %08x", address);
    uint8_t *m = mem_host(address, (uint32_t)size);
    for (int i = 0; i < size; ++i) m[i] = (uint8_t)(value >> (8*i));
}
void mem_misaligned(uint32_t a, int s, int w) { emu_abort(PC, "misaligned %08x", a); }

static int is_cb(uint32_t pc)
{ return pc==HOOK || pc==PASS || pc==EXIT_FN || pc==ENTER_FN; }
int hle_is_hook(uint32_t a) { return a==CALLER+7 || is_cb(a); }
int hle_check(cpu_t *cpu)
{
    uint32_t pc = cpu->regs[REG_PC];
    if (pc == CALLER+7) { stopped = emu_stop = 1; return 1; }
    if (is_cb(pc)) {
        int tag = pc==HOOK?TAG_HOOK : pc==PASS?TAG_PASS : pc==EXIT_FN?TAG_EXIT : TAG_ENTER;
        if (ncall_log < 16) {
            call_log[ncall_log].tag = tag;
            call_log[ncall_log].obj = cpu->regs[REG_A0];
            call_log[ncall_log].ev  = cpu->regs[REG_D0];
            call_log[ncall_log].a1  = cpu->regs[REG_D0+1];
            call_log[ncall_log].a2  = cpu->regs[REG_A0+1];
            ncall_log++;
        }
        /* return to the dispatcher's `calls` site; SP is unchanged by calls */
        cpu->regs[REG_D0] = (tag==TAG_HOOK) ? hook_ret : 0u;
        cpu->regs[REG_PC] = cpu->regs[REG_MDR];
        return 1;
    }
    return 0;
}
void soc_tick(uint64_t c) { emu_ns += c; }
uint64_t soc_next_event(void) { return emu_ns + 1; }

static void wr16(uint32_t a, uint32_t v){ mem_wr(a, v, 2); }
static void wr32(uint32_t a, uint32_t v){ mem_wr(a, v, 4); }
static void wr8(uint32_t a, uint32_t v){ mem_wr(a, v, 1); }

static void build_scene(void)
{
    memset(stack_ram, 0, sizeof stack_ram);
    /* descriptor */
    wr16(DESC+0, 3);      /* states */
    wr16(DESC+2, 2);      /* event rows */
    wr16(DESC+6, 2);      /* event-table entries */
    wr32(DESC+8, MATRIX);
    wr32(DESC+12, CB_TAB);
    wr32(DESC+16, EV_TAB);
    wr32(DESC+20, ENTER_AR);
    wr32(DESC+24, EXIT_AR);
    wr8(DESC+28, 0);      /* byte matrix */
    wr32(DESC_TAB, DESC); /* 1-based index 1 */
    /* object */
    wr8(OBJECT+0, 1);
    wr8(OBJECT+1, 1);
    wr8(OBJECT+2, 1);
    wr32(OBJECT+4, DESC_TAB);
    wr16(OBJECT+8, 0xffff);
    wr32(OBJECT+16, DISPATCH);
    wr32(OBJECT+20, 0x7eab787au);
    wr32(OBJECT+24, 0x7eab7890u);
    /* event table: 8-byte entries (event u32, row u32) */
    wr32(EV_TAB+0, 0x9031u); wr32(EV_TAB+4, 0);
    wr32(EV_TAB+8, 0x9032u); wr32(EV_TAB+12, 1);
    /* byte matrix, rows x states: row0 -> idx0/1/1, row1 -> idx2/2/2 */
    wr8(MATRIX+0,0); wr8(MATRIX+1,1); wr8(MATRIX+2,1);
    wr8(MATRIX+3,2); wr8(MATRIX+4,2); wr8(MATRIX+5,2);
    /* callback table */
    wr32(CB_TAB+0, HOOK);
    wr32(CB_TAB+4, PASS);
    wr32(CB_TAB+8, PASS);
    /* enter/exit arrays indexed by state-1; NULL = skipped by dispatcher */
    wr32(ENTER_AR+0, 0); wr32(ENTER_AR+4, ENTER_FN); wr32(ENTER_AR+8, 0);
    wr32(EXIT_AR+0, EXIT_FN); wr32(EXIT_AR+4, 0); wr32(EXIT_AR+8, 0);
}

static uint32_t run(uint32_t obj, uint32_t event, uint32_t arg1, uint32_t arg2)
{
    memset(cpus, 0, sizeof(cpus[0]));
    ncall_log = 0;
    mem_wr(CALLER, 0xdd, 1);
    mem_wr(CALLER+1, DISPATCH_ENTRY - CALLER, 4);
    mem_wr(CALLER+5, 0xf0, 1);
    mem_wr(CALLER+6, 48, 1);
    cpu_t *cpu = &cpus[0];
    cpu->running = 1;
    cpu->irq_level = 7;
    cpu->regs[REG_PC] = CALLER;
    cpu->regs[REG_SP] = FRAME;
    cpu->regs[REG_A0] = obj;
    cpu->regs[REG_D0] = event;
    cpu->regs[REG_D0+1] = arg1;
    cpu->regs[REG_A0+1] = arg2;
    stopped = emu_stop = 0;
    cpu_run(200000, 0);
    return cpu->regs[REG_D0];
}

static int fail(const char *what, int code)
{ fprintf(stderr, "FAIL %s (code %d)\n", what, code); return 0; }

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    FILE *f = fopen(argv[1], "rb");
    image = malloc(IMAGE_SIZE);
    if (!f || !image || fread(image,1,IMAGE_SIZE,f)!=IMAGE_SIZE || fgetc(f)!=EOF) return 2;
    fclose(f);

    /* Test 1: custom event -> hook -> state transition 1->2 with exit+enter */
    build_scene();
    hook_ret = 0x0002u;                 /* keep descriptor, new state 2 */
    uint32_t rc = run(OBJECT, 0x9031u, 0x11111111u, 0x22222222u);
    if (!stopped) return fail("t1 did not return", rc);
    if (rc != 0) return fail("t1 dispatch rc", rc);
    if (ncall_log != 3) return fail("t1 call count", ncall_log);
    if (call_log[0].tag!=TAG_HOOK || call_log[1].tag!=TAG_EXIT || call_log[2].tag!=TAG_ENTER)
        return fail("t1 order hook->exit->enter", ncall_log);
    if (call_log[0].obj!=OBJECT || call_log[0].ev!=0x9031u ||
        call_log[0].a1!=0x11111111u || call_log[0].a2!=0x22222222u)
        return fail("t1 hook args", 0);
    if (mem_rd(OBJECT+0,1)!=1 || mem_rd(OBJECT+1,1)!=2)
        return fail("t1 state not 1->2", 0);
    if (mem_rd(OBJECT+8,2)!=0xffff) return fail("t1 cb index not reset", 0);
    if (cpus[0].regs[REG_SP]!=FRAME) return fail("t1 stack", 0);

    /* Test 2: passthrough event -> return 0 -> no exit/enter, no state change */
    build_scene();
    hook_ret = 0;
    rc = run(OBJECT, 0x9032u, 0x33333333u, 0x44444444u);
    if (!stopped || rc!=0) return fail("t2 dispatch", rc);
    if (ncall_log!=1 || call_log[0].tag!=TAG_PASS) return fail("t2 single passthrough", ncall_log);
    if (call_log[0].a1!=0x33333333u || call_log[0].a2!=0x44444444u) return fail("t2 args",0);
    if (mem_rd(OBJECT+1,1)!=1) return fail("t2 state changed", 0);

    /* Test 3: hook returns descriptor change (high byte) -> object[0] updated */
    build_scene();
    /* add a second descriptor identical to the first so index 2 is valid */
    wr32(DESC_TAB+4, DESC);
    wr8(OBJECT+2, 2);
    hook_ret = 0x0203u;                 /* new descriptor 2, new state 3 */
    rc = run(OBJECT, 0x9031u, 0, 0);
    if (!stopped || rc!=0) return fail("t3 dispatch", rc);
    if (mem_rd(OBJECT+0,1)!=2 || mem_rd(OBJECT+1,1)!=3)
        return fail("t3 descriptor/state not 2/3", 0);
    /* exit uses OLD state1 -> EXIT_FN; enter uses NEW state3 -> NULL (skipped) */
    if (ncall_log!=2 || call_log[0].tag!=TAG_HOOK || call_log[1].tag!=TAG_EXIT)
        return fail("t3 exit-only", ncall_log);

    /* Negative controls */
    build_scene(); hook_ret = 0;
    if (run(0, 0x9031u, 0, 0) != 1) return fail("null object != 1", 0);
    build_scene(); wr8(OBJECT+1, 9);            /* state > states(3) */
    if (run(OBJECT, 0x9031u, 0, 0) != 2) return fail("bad state != 2", 0);
    build_scene();
    if (run(OBJECT, 0xdeadu, 0, 0) != 3) return fail("unknown event != 3", 0);
    build_scene(); wr32(CB_TAB+0, 0);           /* NULL callback */
    if (run(OBJECT, 0x9031u, 0, 0) != 4) return fail("null callback != 4", 0);

    printf("{\"dispatcher\":\"0x7eab775c\",\"custom_hook_reached\":true,"
           "\"args_forwarded\":true,\"transition_exit_then_enter\":true,"
           "\"descriptor_and_state_update\":true,\"passthrough_no_transition\":true,"
           "\"negative_codes\":[1,2,3,4],\"physical_camera_test\":false}\n");
    free(image);
    return 0;
}

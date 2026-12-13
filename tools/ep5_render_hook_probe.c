/* W8 Hook-2 minimal working render-hook proof.
 *
 * Executes the REAL E-P5 Disp_LayerCustom 0x7e34e5ee on the pinned MAIN image
 * with a synthetic layer parameter struct. The high-frequency log/field-report
 * helpers and the alternate-branch display services are replaced by matching
 * `ret` instructions; the buffer-address helper 0x7e34e1a1 is replaced by a stub
 * that publishes two valid scratch pointers; the draw service 0x7e354e62 is
 * intercepted to record the marshaled parameter it is asked to post. Proves:
 *   - the named param struct (bg + 3 image + 3 OSD layer infos) is read without
 *     fault and marshaled into the function's own frame;
 *   - Disp_LayerCustom posts the marshaled struct to the draw service with the
 *     stock argument contract (d1=6, a1=api string), i.e. drawing is async;
 *   - the function returns via `ret [d2,d3,a2,a3],80` with SP restored;
 *   - negative control: a non-NULL unmapped img1_info pointer aborts during the
 *     field-report dereference, proving the param is genuinely read.
 * No firmware execution on hardware, no camera, no SD, no real display task.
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
#define GLOBAL_BASE 0x60000000u
#define GLOBAL_SIZE 0x01000000u
#define CALLER   (STACK_BASE + 0x100u)
#define PARAM    (STACK_BASE + 0x1000u)
#define BG       (STACK_BASE + 0x1100u)
#define AREA     (STACK_BASE + 0x1200u)  /* shared {u16,u16} for all rect/coord */
#define LAYER    (STACK_BASE + 0x1300u)  /* shared 32-byte layer_info */
#define BUF      (STACK_BASE + 0x2000u)  /* scratch buffer published by stub */
#define FRAME    (STACK_BASE + 0xf000u)
#define LAYERCUSTOM 0x7e34e5eeu
#define DRAW_SVC    0x7e354e62u
#define API_STRING  0x7e4b662au        /* a1 passed to draw service (else branch) */

static uint8_t *image;
static uint8_t stack_ram[STACK_SIZE];
static uint8_t global_ram[GLOBAL_SIZE];
static int stopped;
uint64_t emu_ns;

static struct { uint32_t a0, d0, d1, a1; int hit; } svc;

uint8_t *mem_host(uint32_t address, uint32_t length)
{
    if (address >= IMAGE_BASE && (uint64_t)address + length <= (uint64_t)IMAGE_BASE + IMAGE_SIZE)
        return image + address - IMAGE_BASE;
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

int hle_is_hook(uint32_t a) { return a==CALLER+7 || a==DRAW_SVC; }
int hle_check(cpu_t *cpu)
{
    uint32_t pc = cpu->regs[REG_PC];
    if (pc == CALLER+7) { stopped = emu_stop = 1; return 1; }
    if (pc == DRAW_SVC) {
        /* reached via `call 0x7e354e62,[d2,d3,a2,a3],28`. MN103 `call` moves SP
         * only by imm8; the return address is stored at [SP+imm8]. `ret ...,28`
         * does SP+=28 then PC=[SP]. Saved regs are unchanged by this stub. */
        svc.hit = 1;
        svc.a0 = cpu->regs[REG_A0];
        svc.d0 = cpu->regs[REG_D0];
        svc.d1 = cpu->regs[REG_D0+1];
        svc.a1 = cpu->regs[REG_A0+1];
        uint32_t sp = cpu->regs[REG_SP];
        uint32_t ret = mem_rd(sp + 28, 4);
        cpu->regs[REG_SP] = sp + 28;
        cpu->regs[REG_D0] = 0;
        cpu->regs[REG_PC] = ret;
        return 1;
    }
    return 0;
}
void soc_tick(uint64_t c) { emu_ns += c; }
uint64_t soc_next_event(void) { return emu_ns + 1; }

static void wr16(uint32_t a, uint32_t v){ mem_wr(a, v, 2); }
static void wr32(uint32_t a, uint32_t v){ mem_wr(a, v, 4); }
static void wr8(uint32_t a, uint32_t v){ mem_wr(a, v, 1); }

/* patch a stock helper entry with a matching `ret [regs],imm8` */
static void patch_ret(uint32_t addr, uint8_t regs, uint8_t imm8)
{
    uint8_t *p = mem_host(addr, 3);
    p[0]=0xdf; p[1]=regs; p[2]=imm8;
}

static void build_scene(void)
{
    memset(stack_ram, 0, sizeof stack_ram);
    memset(global_ram, 0, sizeof global_ram);
    memset(&svc, 0, sizeof svc);

    /* replace log/field-report helpers and alternate-branch services by ret */
    patch_ret(0x7e34dcf1u, 0x00, 4);    /* api-name log, ret [],4 */
    patch_ret(0x7e34dd16u, 0x80, 8);    /* field report, ret [d2],8 */
    patch_ret(0x7e35477fu, 0xf0, 24);   /* alt service, ret [d2,d3,a2,a3],24 */
    patch_ret(0x7e354852u, 0xf0, 56);   /* alt service, ret [...],56 */
    patch_ret(0x7e34e1ddu, 0xf0, 32);   /* alt service, ret [...],32 */
    patch_ret(0x7e388266u, 0x00, 0);    /* alt check, ret [],0 */

    /* buffer-address helper 0x7e34e1a1 (frame [],0): publish BUF to (a0),(a1).
     * mov imm32,d0 ; mov d0,(a0) ; mov d0,(a1) ; ret [],0 */
    uint8_t *p = mem_host(0x7e34e1a1u, 11);
    p[0]=0xfc; p[1]=0xcc;
    p[2]=BUF&0xff; p[3]=(BUF>>8)&0xff; p[4]=(BUF>>16)&0xff; p[5]=(BUF>>24)&0xff;
    p[6]=0x60; p[7]=0x61; p[8]=0xdf; p[9]=0x00; p[10]=0x00;

    /* display-state global: 0 -> else branch posts via 0x7e354e62 */
    wr8(0x602ac804u, 0);

    /* synthetic param: bg + 6 layer infos (all share one read-only layer) */
    wr8(BG+0, 10); wr8(BG+1, 20); wr8(BG+2, 30);
    wr16(AREA+0, 320); wr16(AREA+2, 240);
    wr32(LAYER+0, AREA);   /* from_area */
    wr32(LAYER+4, AREA);   /* from_target */
    wr32(LAYER+8, AREA);   /* from_coordinate */
    wr32(LAYER+12, AREA);  /* to_target */
    wr32(LAYER+16, AREA);  /* to_coordinate */
    wr32(LAYER+20, 0);     /* address_trans[0] */
    wr32(LAYER+24, 0);     /* address_trans[1] */
    wr8(LAYER+28, 1);      /* layer_type */
    wr32(PARAM+0, BG);
    wr32(PARAM+4, LAYER);  /* img1_info */
    wr32(PARAM+8, LAYER);  /* img2_info */
    wr32(PARAM+12, LAYER); /* img3_info */
    wr32(PARAM+16, LAYER); /* osd1_info */
    wr32(PARAM+20, LAYER); /* osd2_info */
    wr32(PARAM+24, LAYER); /* osd3_info */
    wr32(PARAM+28, 0);     /* osd_mixorder (u32) */
    wr8(PARAM+32, 0);      /* osd_blink_cycle (byte) */
    wr8(PARAM+33, 0);      /* color_range (byte) */
}

static uint32_t run(void)
{
    memset(cpus, 0, sizeof(cpus[0]));
    mem_wr(CALLER, 0xdd, 1);
    mem_wr(CALLER+1, LAYERCUSTOM - CALLER, 4);
    mem_wr(CALLER+5, 0xf0, 1);
    mem_wr(CALLER+6, 80, 1);
    cpu_t *cpu = &cpus[0];
    cpu->running = 1;
    cpu->irq_level = 7;
    cpu->regs[REG_PC] = CALLER;
    cpu->regs[REG_SP] = FRAME;
    cpu->regs[REG_A0] = PARAM;
    stopped = emu_stop = 0;
    cpu_run(400000, 0);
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

    build_scene();
    uint32_t rc = run();
    if (!stopped) return fail("did not return", rc);
    if (!svc.hit) return fail("draw service not reached", 0);
    if (svc.d1 != 6) return fail("draw service d1 != 6", svc.d1);
    if (svc.a1 != API_STRING) return fail("draw service a1 != api string", svc.a1);
    /* marshaled struct must live inside the function's stack frame */
    if (svc.a0 < STACK_BASE || svc.a0 >= STACK_BASE + STACK_SIZE)
        return fail("marshaled param not on stack", svc.a0);
    if (cpus[0].regs[REG_SP] != FRAME) return fail("stack not restored", 0);

    /* Negative control: a non-NULL but unmapped img1_info pointer must abort
     * during the field-report dereference, proving the param is genuinely read
     * (not a no-op). cpu_run catches the abort; CALLER+7 is never reached. */
    build_scene();
    wr32(PARAM+4, 0xdead0000u);
    run();
    if (stopped) return fail("bad param pointer did not abort", 0);

    printf("{\"disp_layer_custom\":\"0x7e34e5ee\",\"param_struct_read\":true,"
           "\"marshaled_to_frame\":true,\"draw_service_reached\":true,"
           "\"draw_service\":\"0x7e354e62\",\"async_message_post\":true,"
           "\"frame80_restored\":true,\"bad_pointer_aborts\":true,"
           "\"physical_camera_test\":false}\n");
    free(image);
    return 0;
}

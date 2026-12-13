/* W13 key/render binding probe on the pinned E-P5 MN103 model.
 *
 * Runs the REAL delivered overlay - the patched MAIN image that already carries
 * the camera-UI module, the W12 activation and the W13 cave veneers - and the
 * W13 target fixture (tests/fixtures/ui_bind_target.c, built by the pinned
 * mn10300-elf toolchain). Three phases:
 *
 *   A. the owner decision functions on the target ABI (arm through the real
 *      ep5_ui_owner_tick, closed/foreground/capture/draw-failure cases);
 *   B. the real GUI message-loop dispatch site 0x7eab7b4f: an event the UI does
 *      not recognise must reach the stock dispatcher 0x7eab7761 with object,
 *      event and both parameters unchanged; an event the UI owns must not;
 *   C. the real Disp_LayerCustom body entered through the W13 render veneer:
 *      a foreground page is drawn into the fixture surface, a background /
 *      captured / surface-less / refused draw is not, and in every case the
 *      stock body still posts its own layered update (fallback = stock picture).
 *
 * Synthetic mappings and a synthetic camera-UI service only: no camera, no card,
 * no real display task. physical_camera_test stays false. */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "emu.h"

#define IMAGE_BASE 0x7e101020u
#define IMAGE_SIZE 15728576u
#define STACK_BASE 0x10000000u
#define STACK_SIZE 0x10000u
#define GLOBAL_BASE 0x60000000u
#define GLOBAL_SIZE 0x01000000u
#define FIX_BASE 0x28000000u
#define FIX_SIZE 0x10000u
#define CONFIG 0x2f000000u
#define RESULT 0x2f000100u
#define SENTINEL_PROBE 0x2800fff0u
#define SENTINEL_STATE 0x2800fff4u

#define CALLER (STACK_BASE + 0x100u)
#define FRAME (STACK_BASE + 0x6000u)
#define FIX_STACK (STACK_BASE + 0xf000u)
#define BG (STACK_BASE + 0x2000u)
#define AREA (STACK_BASE + 0x2100u)
#define LAYER (STACK_BASE + 0x2200u)
#define PARAM (STACK_BASE + 0x2300u)
#define BUF (STACK_BASE + 0x2400u)
#define P2 (STACK_BASE + 0x2500u)

#define KEY_SITE 0x7eab7b4fu
#define KEY_STOP 0x7eab7b66u
#define OBJECT_PTR 0x602bedd0u
#define DISP_STATE 0x602ac804u
#define LAYERCUSTOM 0x7e34e5eeu
#define DRAW_SVC 0x7e354e62u
#define API_STRING 0x7e4b662au

#define OBJECT (GLOBAL_BASE + 0x00800000u)
#define DESC (GLOBAL_BASE + 0x00800100u)
#define DESC_TAB (GLOBAL_BASE + 0x00800200u)
#define EV_TAB (GLOBAL_BASE + 0x00800300u)
#define MATRIX (GLOBAL_BASE + 0x00800400u)
#define CB_TAB (GLOBAL_BASE + 0x00800500u)
#define FAKE_CB (GLOBAL_BASE + 0x00803000u)

static uint8_t *image;
static uint8_t stack_ram[STACK_SIZE];
static uint8_t *global_ram;
static uint8_t fixture_ram[FIX_SIZE];
static uint8_t config_ram[0x400];
static uint8_t result_ram[0x400];
static int stopped;
uint64_t emu_ns;

/* fixture state published through CONFIG[6..10] */
static uint32_t fg_addr, fills_addr, texts_addr, draw_addr, capture_addr;

struct rec { uint32_t obj, ev, p1, p2; };
static struct rec stock_cb;
static int stock_cb_hit, svc_hit;
static uint32_t svc_a0, svc_d1, svc_a1;

uint8_t *mem_host(uint32_t address, uint32_t length)
{
    if (address >= IMAGE_BASE && (uint64_t)address + length <= (uint64_t)IMAGE_BASE + IMAGE_SIZE)
        return image + address - IMAGE_BASE;
    /* The E-P5 map aliases the same flash/RAM at +0x40000000 (the cached view
     * the linker uses for Stage1 .data/.bss), exactly as the W12 integration
     * probe does. */
    if (address >= IMAGE_BASE + 0x40000000u &&
        (uint64_t)address + length <= (uint64_t)IMAGE_BASE + 0x40000000u + IMAGE_SIZE)
        return image + address - IMAGE_BASE - 0x40000000u;
    if (address >= STACK_BASE && (uint64_t)address + length <= (uint64_t)STACK_BASE + STACK_SIZE)
        return stack_ram + address - STACK_BASE;
    if (address >= GLOBAL_BASE && (uint64_t)address + length <= (uint64_t)GLOBAL_BASE + GLOBAL_SIZE)
        return global_ram + address - GLOBAL_BASE;
    if (address >= FIX_BASE && (uint64_t)address + length <= (uint64_t)FIX_BASE + FIX_SIZE)
        return fixture_ram + address - FIX_BASE;
    if (address >= CONFIG && (uint64_t)address + length <= (uint64_t)CONFIG + sizeof config_ram)
        return config_ram + address - CONFIG;
    if (address >= RESULT && (uint64_t)address + length <= (uint64_t)RESULT + sizeof result_ram)
        return result_ram + address - RESULT;
    return NULL;
}
uint32_t mem_rd(uint32_t address, int size)
{
    uint8_t *m = mem_host(address, (uint32_t)size);
    if (!m) emu_abort(PC, "unmapped read %08x", address);
    uint32_t value = 0;
    for (int i = 0; i < size; ++i) value |= (uint32_t)m[i] << (8 * i);
    return value;
}
void mem_wr(uint32_t address, uint32_t value, int size)
{
    uint8_t *m = mem_host(address, (uint32_t)size);
    if (!m) emu_abort(PC, "unmapped write %08x", address);
    for (int i = 0; i < size; ++i) m[i] = (uint8_t)(value >> (8 * i));
}
void mem_misaligned(uint32_t a, int s, int w) { emu_abort(PC, "misaligned %08x %d %d", a, s, w); }

int hle_is_hook(uint32_t pc)
{
    return pc == SENTINEL_PROBE || pc == SENTINEL_STATE || pc == KEY_STOP ||
           pc == FAKE_CB || pc == DRAW_SVC || pc == CALLER + 7;
}
int hle_check(cpu_t *cpu)
{
    uint32_t pc = cpu->regs[REG_PC];
    if (pc == SENTINEL_PROBE || pc == SENTINEL_STATE || pc == KEY_STOP || pc == CALLER + 7) {
        stopped = emu_stop = 1;
        return 1;
    }
    if (pc == FAKE_CB) {
        /* the stock dispatcher's `calls (a2)`: the return address is in MDR */
        stock_cb_hit = 1;
        stock_cb.obj = cpu->regs[REG_A0];
        stock_cb.ev = cpu->regs[REG_D0];
        stock_cb.p1 = cpu->regs[REG_D0 + 1];
        stock_cb.p2 = cpu->regs[REG_A0 + 1];
        cpu->regs[REG_D0] = 0; /* passthrough callback: no state change */
        cpu->regs[REG_PC] = cpu->regs[REG_MDR];
        return 1;
    }
    if (pc == DRAW_SVC) {
        /* entered with `call 0x7e354e62,[d2,d3,a2,a3],28` */
        svc_hit = 1;
        svc_a0 = cpu->regs[REG_A0];
        svc_d1 = cpu->regs[REG_D0 + 1];
        svc_a1 = cpu->regs[REG_A0 + 1];
        uint32_t sp = cpu->regs[REG_SP];
        uint32_t ret = mem_rd(sp + 28, 4);
        cpu->regs[REG_SP] = sp + 28;
        cpu->regs[REG_D0] = 0;
        cpu->regs[REG_PC] = ret;
        return 1;
    }
    return 0;
}
void soc_tick(uint64_t elapsed) { emu_ns += elapsed; }
uint64_t soc_next_event(void) { return emu_ns + 1; }

static void wr8(uint32_t a, uint32_t v) { mem_wr(a, v, 1); }
static void wr16(uint32_t a, uint32_t v) { mem_wr(a, v, 2); }
static void wr32(uint32_t a, uint32_t v) { mem_wr(a, v, 4); }

static int failures;
static int check(int condition, const char *what)
{
    if (!condition) { fprintf(stderr, "FAIL %s\n", what); ++failures; }
    return condition;
}

static void reset_cpu(uint32_t pc, uint32_t sp)
{
    memset(cpus, 0, sizeof(cpus[0]));
    cpus[0].running = 1;
    cpus[0].irq_level = 7;
    cpus[0].regs[REG_PC] = pc;
    cpus[0].regs[REG_SP] = sp;
    stopped = emu_stop = 0;
}

/* ---- phase A: the fixture drives the owner decisions ---- */
static int run_fixture(uint32_t entry, uint32_t mode)
{
    reset_cpu(entry, FIX_STACK);
    cpus[0].regs[REG_D0] = mode; /* first argument of the MN103 C ABI */
    cpu_run(2000000, 0);
    return stopped;
}

/* ---- phase B: the real GUI dispatch site ---- */
static void build_stock_scene(void)
{
    wr8(DESC + 0, 1);        /* states */
    wr16(DESC + 2, 8);       /* rows */
    wr16(DESC + 6, 5);       /* event-table entries */
    wr32(DESC + 8, MATRIX);
    wr32(DESC + 12, CB_TAB);
    wr32(DESC + 16, EV_TAB);
    wr32(DESC + 20, 0);
    wr32(DESC + 24, 0);
    wr8(DESC + 28, 0);
    wr32(DESC_TAB, DESC);
    wr8(OBJECT + 0, 1);
    wr8(OBJECT + 1, 1);
    wr8(OBJECT + 2, 1);
    wr32(OBJECT + 4, DESC_TAB);
    wr16(OBJECT + 8, 0xffff);
    wr32(OBJECT + 16, 0x7eab775cu);
    wr32(OBJECT + 20, 0x7eab787au);
    wr32(OBJECT + 24, 0x7eab7890u);
    wr32(CB_TAB, FAKE_CB);
    for (unsigned i = 0; i < 8; ++i) wr8(MATRIX + i, 0);
    static const uint32_t events[5] = {0x9123u, 0x9004u, 0x900cu, 0x9006u, 0x9014u};
    for (unsigned i = 0; i < 5; ++i) {
        wr32(EV_TAB + 8 * i, events[i]);
        wr32(EV_TAB + 8 * i + 4, i);
    }
    wr32(OBJECT_PTR, OBJECT);
}

/* 1 = the stock dispatcher ran the callback, 0 = the UI consumed the event,
 * -1 = execution did not reach the documented continuation. */
static int run_key(uint32_t event, uint32_t p1, uint32_t p2)
{
    memset(&stock_cb, 0, sizeof stock_cb);
    stock_cb_hit = 0;
    for (unsigned i = 0; i < 0x200; ++i) wr8(FRAME + i, 0);
    wr32(FRAME + 396, event);
    wr32(FRAME + 408, p2);
    wr32(FRAME + 412, p1);
    wr32(OBJECT_PTR, OBJECT);
    reset_cpu(KEY_SITE, FRAME);
    cpu_run(400000, 0);
    if (!stopped || cpus[0].regs[REG_PC] != KEY_STOP) return -1;
    return stock_cb_hit;
}

/* ---- phase C: the real Disp_LayerCustom body through the render veneer ---- */
static void patch_ret(uint32_t address, uint8_t regs, uint8_t imm8)
{
    uint8_t *p = mem_host(address, 3);
    p[0] = 0xdf; p[1] = regs; p[2] = imm8;
}

static void build_render_scene(void)
{
    patch_ret(0x7e34dcf1u, 0x00, 4);
    patch_ret(0x7e34dd16u, 0x80, 8);
    patch_ret(0x7e35477fu, 0xf0, 24);
    patch_ret(0x7e354852u, 0xf0, 56);
    patch_ret(0x7e34e1ddu, 0xf0, 32);
    patch_ret(0x7e388266u, 0x00, 0);
    uint8_t *p = mem_host(0x7e34e1a1u, 11);
    p[0] = 0xfc; p[1] = 0xcc;
    p[2] = BUF & 0xff; p[3] = (BUF >> 8) & 0xff;
    p[4] = (BUF >> 16) & 0xff; p[5] = (BUF >> 24) & 0xff;
    p[6] = 0x60; p[7] = 0x61; p[8] = 0xdf; p[9] = 0x00; p[10] = 0x00;
    wr8(DISP_STATE, 0);

    wr8(BG + 0, 10); wr8(BG + 1, 20); wr8(BG + 2, 30);
    wr16(AREA + 0, 320); wr16(AREA + 2, 240);
    wr32(LAYER + 0, AREA);
    wr32(LAYER + 4, AREA);
    wr32(LAYER + 8, AREA);
    wr32(LAYER + 12, AREA);
    wr32(LAYER + 16, AREA);
    wr32(LAYER + 20, 0);
    wr32(LAYER + 24, 0);
    wr8(LAYER + 28, 1);
    wr32(PARAM + 0, BG);
    for (unsigned i = 1; i <= 6; ++i) wr32(PARAM + 4 * i, LAYER);
    wr32(PARAM + 28, 0);
    wr8(PARAM + 32, 0);
    wr8(PARAM + 33, 0);
}

/* 1 = the stock body ran and posted its own update (fallback is intact). */
static int run_render(void)
{
    svc_hit = 0;
    build_render_scene();
    /* the stock caller shape: call 0x7e34e5ee,[d2,d3,a2,a3],80 */
    wr8(CALLER, 0xdd);
    wr32(CALLER + 1, LAYERCUSTOM - CALLER);
    wr8(CALLER + 5, 0xf0);
    wr8(CALLER + 6, 80);
    reset_cpu(CALLER, FRAME);
    cpus[0].regs[REG_A0] = PARAM;
    cpu_run(400000, 0);
    if (!stopped || cpus[0].regs[REG_PC] != CALLER + 7) return 0;
    if (cpus[0].regs[REG_SP] != FRAME) return 0;
    return svc_hit;
}

int main(int argc, char **argv)
{
    if (argc != 11) {
        fprintf(stderr, "usage: %s <overlay> <fixture.bin> <probe-entry> <state-entry> "
                        "<tick> <surface> <key> <render> <armed> <queued>\n", argv[0]);
        return 2;
    }
    FILE *f = fopen(argv[1], "rb");
    image = malloc(IMAGE_SIZE);
    global_ram = calloc(1, GLOBAL_SIZE);
    if (!f || !image || !global_ram || fread(image, 1, IMAGE_SIZE, f) != IMAGE_SIZE ||
        fgetc(f) != EOF) return 2;
    fclose(f);
    f = fopen(argv[2], "rb");
    size_t fixture_bytes = f ? fread(fixture_ram, 1, sizeof fixture_ram, f) : 0;
    if (!f || !fixture_bytes || fgetc(f) != EOF) return 2;
    fclose(f);
    uint32_t probe_entry = (uint32_t)strtoul(argv[3], NULL, 0);
    uint32_t state_entry = (uint32_t)strtoul(argv[4], NULL, 0);
    wr32(CONFIG, (uint32_t)strtoul(argv[5], NULL, 0));
    wr32(CONFIG + 4, (uint32_t)strtoul(argv[6], NULL, 0));
    wr32(CONFIG + 8, (uint32_t)strtoul(argv[7], NULL, 0));
    wr32(CONFIG + 12, (uint32_t)strtoul(argv[8], NULL, 0));
    wr32(CONFIG + 16, (uint32_t)strtoul(argv[9], NULL, 0));
    wr32(CONFIG + 20, (uint32_t)strtoul(argv[10], NULL, 0));

    /* ---- phase A: the decision functions on the target ABI ---- */
    if (!check(run_fixture(probe_entry, 0), "phase A did not stop at its sentinel"))
        return 1;
    fg_addr = mem_rd(CONFIG + 24, 4);
    fills_addr = mem_rd(CONFIG + 28, 4);
    texts_addr = mem_rd(CONFIG + 32, 4);
    draw_addr = mem_rd(CONFIG + 36, 4);
    capture_addr = mem_rd(CONFIG + 40, 4);
    check(mem_rd(RESULT + 0, 4) == 1, "the fixture completed");
    check(mem_rd(RESULT + 4, 4) == 1, "an idle tick arms the hook");
    check(mem_rd(RESULT + 8, 4) == 0, "an unknown event stays stock while closed");
    check(mem_rd(RESULT + 12, 4) == 0, "closed navigation stays stock");
    check(mem_rd(RESULT + 16, 4) == 1, "OK is the UI's while closed");
    check(mem_rd(RESULT + 20, 4) == 1, "OK was queued, not applied inline");
    check(mem_rd(RESULT + 24, 4) == 0, "background: the display site draws nothing");
    check(mem_rd(RESULT + 80, 4) == 0, "the file tick drained the queue");
    check(mem_rd(RESULT + 28, 4) == 1, "foreground: the display site draws the page");
    check(mem_rd(RESULT + 32, 4) > 0 && mem_rd(RESULT + 36, 4) > 0,
          "the module wrote into the borrowed surface");
    check(mem_rd(RESULT + 40, 4) == 0, "a capture disarms the hook");
    check(mem_rd(RESULT + 44, 4) == 0, "navigation during a capture stays stock");
    check(mem_rd(RESULT + 48, 4) == 0, "nothing draws during a capture");
    check(mem_rd(RESULT + 52, 4) == 0, "a capture drops the stale queue");
    check(mem_rd(RESULT + 56, 4) == 1, "keys are the UI's again after an idle tick");
    check(mem_rd(RESULT + 60, 4) == 1, "the re-armed display site draws");
    check(mem_rd(RESULT + 64, 4) == 0, "a refused draw reports stock");
    check(mem_rd(RESULT + 68, 4) == 0 && mem_rd(RESULT + 72, 4) == 0,
          "a refused draw writes nothing");
    check(mem_rd(RESULT + 76, 4) == 1, "BACK is the UI's while open");

    /* ---- phase B: the real GUI dispatch site ---- */
    build_stock_scene();
    check(run_fixture(state_entry, 0), "closed state did not stop");
    int key_returns[6];
    uint32_t armed_ptr = mem_rd(CONFIG + 44, 4), queued_ptr = mem_rd(CONFIG + 48, 4);
    uint32_t state_armed = armed_ptr >= FIX_BASE && armed_ptr < FIX_BASE + FIX_SIZE ? mem_rd(armed_ptr, 4) : 0xffffffffu;
    uint32_t state_queued = queued_ptr >= FIX_BASE && queued_ptr < FIX_BASE + FIX_SIZE ? mem_rd(queued_ptr, 4) : 0xffffffffu;
    int r = run_key(0x9123u, 0x11111111u, P2);
    key_returns[0] = r;
    check(r == 1, "an event the UI does not know reaches stock");
    check(stock_cb.obj == OBJECT && stock_cb.ev == 0x9123u &&
          stock_cb.p1 == 0x11111111u && stock_cb.p2 == P2,
          "the stock dispatcher saw object/event/param1/param2 unchanged");
    check(mem_rd(OBJECT + 1, 1) == 1 && mem_rd(OBJECT + 8, 2) == 0xffff,
          "the stock controller state and callback slot are unchanged");
    key_returns[1] = run_key(0x9004u, 0x22222222u, P2);
    check(key_returns[1] == 1, "closed UP reaches stock");
    key_returns[2] = run_key(0x900cu, 0x33333333u, P2);
    check(key_returns[2] == 0, "closed OK is consumed by the UI");
    check(run_fixture(state_entry, 1), "open state did not stop");
    key_returns[3] = run_key(0x9006u, 0x44444444u, P2);
    check(key_returns[3] == 0, "open DOWN is consumed by the UI");
    key_returns[4] = run_key(0x9014u, 0x55555555u, P2);
    check(key_returns[4] == 0, "open BACK is consumed by the UI");
    check(run_fixture(state_entry, 2), "capture state did not stop");
    key_returns[5] = run_key(0x9004u, 0x66666666u, P2);
    check(key_returns[5] == 1, "UP during a capture reaches stock");

    /* ---- phase C: the render veneer in front of the real draw body ---- */
    check(run_fixture(state_entry, 1), "foreground state did not stop");
    uint32_t fills = mem_rd(fills_addr, 4), texts = mem_rd(texts_addr, 4);
    check(run_render() == 1, "foreground: the stock body still posts its update");
    check(svc_hit && svc_d1 == 6 && svc_a1 == API_STRING,
          "the draw service was reached with the stock contract");
    check(svc_a0 >= STACK_BASE && svc_a0 < STACK_BASE + STACK_SIZE,
          "the marshaled layer struct lives in the display frame");
    check(mem_rd(fills_addr, 4) > fills && mem_rd(texts_addr, 4) > texts,
          "the foreground page was drawn into the surface");
    check(cpus[0].regs[REG_SP] == FRAME, "the frame-80 return restored SP");

    check(run_fixture(state_entry, 0), "background state did not stop");
    fills = mem_rd(fills_addr, 4); texts = mem_rd(texts_addr, 4);
    check(run_render() == 1, "background: the stock update still happens");
    check(mem_rd(fills_addr, 4) == fills && mem_rd(texts_addr, 4) == texts,
          "background: the surface is untouched");

    check(run_fixture(state_entry, 2), "capture state did not stop");
    fills = mem_rd(fills_addr, 4); texts = mem_rd(texts_addr, 4);
    check(run_render() == 1, "capture: the stock update still happens");
    check(mem_rd(fills_addr, 4) == fills && mem_rd(texts_addr, 4) == texts,
          "capture: the surface is untouched");

    check(run_fixture(state_entry, 3), "draw-failure state did not stop");
    fills = mem_rd(fills_addr, 4); texts = mem_rd(texts_addr, 4);
    check(run_render() == 1, "a refused draw still lets stock draw");
    check(mem_rd(fills_addr, 4) == fills && mem_rd(texts_addr, 4) == texts,
          "a refused draw writes nothing");

    check(run_fixture(state_entry, 4), "surface-less state did not stop");
    fills = mem_rd(fills_addr, 4); texts = mem_rd(texts_addr, 4);
    check(run_render() == 1, "without a surface stock still draws");
    check(mem_rd(fills_addr, 4) == fills && mem_rd(texts_addr, 4) == texts,
          "without a surface nothing is drawn");

    unsigned owned=0, passed=0;
    for (unsigned i = 0; i < 6; ++i) {
        if (key_returns[i] == 1) ++passed;
        else if (key_returns[i] == 0) ++owned;
    }
    if (failures) {
        fprintf(stderr, "owner words:");
        for (unsigned i = 0; i < 21; ++i) fprintf(stderr, " %u", mem_rd(RESULT + 4 * i, 4));
        fprintf(stderr, "\nstate armed/queued: %u %u", state_armed, state_queued);
        fprintf(stderr, "\nkey returns:");
        for (unsigned i = 0; i < 6; ++i) fprintf(stderr, " %d", key_returns[i]);
        fprintf(stderr, "\n");
        return 1;
    }
    printf("{\"key_site\":\"0x7eab7b61\",\"key_stock_dispatch\":\"0x7eab7761\","
           "\"key_continuation\":\"0x7eab7b66\",\"render_site\":\"0x7e34e5ee\","
           "\"render_body\":\"0x7e34e5f8\",\"draw_service\":\"0x7e354e62\","
           "\"owned_keys_skipped_stock\":%u,\"stock_keys_passed\":%u,"
           "\"capture_rejects\":1,\"draw_refusals_fall_back\":2,"
           "\"foreground_pages_drawn\":1,\"background_draws\":0,"
           "\"frame80_restored\":true,\"physical_camera_test\":false}\n",
           owned, passed);
    return 0;
}

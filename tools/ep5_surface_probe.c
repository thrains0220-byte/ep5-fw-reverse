/* W15 route-B surface probe: does the real Disp_LayerCustom ever dereference a
 * caller-supplied layer buffer?
 *
 * The W8 hook-2 probe entered the same function once, with a stubbed
 * buffer-address helper, and asserted only that the draw request reached the
 * service. This probe answers a narrower, falsifiable question the W15 route-B
 * decision depends on:
 *
 *   If a caller puts a pixel buffer address into `layer_info.address_trans[0]`,
 *   does any executed stock instruction read from that buffer?
 *
 * Scene: real E-P5 Disp_LayerCustom 0x7e34e5ee entered through the stock caller
 * contract `call 0x7e34e5ee,[d2,d3,a2,a3],80`, with the REAL buffer-address
 * helper 0x7e34e1a1 (it publishes the two rotating scratch blocks), and with a
 * caller-shaped param: one img layer, from_area/from_target/to_target rects,
 * to_coordinate, address_trans[0] = CANARY, address_trans[1] = 0, layer_type = 0,
 * osd_mixorder = 0xffffffff, osd_blink_cycle = 255, color_range = 255.
 *
 * Two runs, one per stock branch of the display-state global 0x602ac804:
 *   state 0 -> the function posts the marshaled param to 0x7e354e62 (trace ring);
 *   state 1 -> it reserves a 48-byte op-ring slot (0x7e35477f), copies the layer
 *              rect pairs (0x7e34e1dd) and posts op 35 (0x7e354852).
 * The display services themselves are replaced by matching `ret` stubs so the
 * model never claims to execute the task that consumes them; the log helpers
 * are stubbed for the same reason the W8 probe stubs them (they only print).
 *
 * Measurements: every read inside CANARY..CANARY+16 (count, address, PC), the
 * exact out-of-frame write set, SP and callee-saved restoration, and the
 * arguments of the posts. No camera, no firmware, no SD.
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
#define AREA     (STACK_BASE + 0x1200u)
#define LAYER    (STACK_BASE + 0x1300u)
#define CANARY   (STACK_BASE + 0x2000u)
#define REQUEST  (STACK_BASE + 0x3000u)
#define FRAME    (STACK_BASE + 0xf000u)

#define LAYERCUSTOM 0x7e34e5eeu
#define SCRATCH_HELPER 0x7e34e1a1u
#define TRACE_SVC   0x7e354e62u
#define OP_RESERVE  0x7e35477fu
#define RECT_COPY   0x7e34e1ddu
#define OP_POST     0x7e354852u
#define STATE_CHECK 0x7e388266u
#define API_LOG     0x7e34dcf1u
#define FIELD_LOG   0x7e34dd16u
#define API_STRING  0x7e4b662au
#define STATE_GLOBAL 0x602ac804u
#define SCRATCH_INDEX 0x602ac82cu
#define SCRATCH_40  0x605d727cu
#define SCRATCH_316 0x605d6d8cu

static uint8_t *image;
static uint8_t stack_ram[STACK_SIZE];
static uint8_t global_ram[GLOBAL_SIZE];
static int stopped, invalid_write, monitoring;
static unsigned canary_reads, write_count, out_of_frame_writes;
static uint32_t canary_read_pc[8], canary_read_at[8], write_log[16], write_log_count;
static struct { uint32_t a0, d0, d1, a1; int hit; } trace_post, op_post;

uint64_t emu_ns;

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
    if (monitoring && address + (uint32_t)size > CANARY && address < CANARY + 16u) {
        if (canary_reads < 8) {
            canary_read_pc[canary_reads] = PC;
            canary_read_at[canary_reads] = address;
        }
        ++canary_reads;
    }
    uint32_t r = 0;
    for (int i = 0; i < size; ++i) r |= (uint32_t)m[i] << (8*i);
    return r;
}
static int in_frame(uint32_t a, uint32_t n)
{
    return a >= FRAME - 4096u && (uint64_t)a + n <= (uint64_t)FRAME + 4096u;
}
void mem_wr(uint32_t address, uint32_t value, int size)
{
    uint8_t *m = mem_host(address, (uint32_t)size);
    if (!m) emu_abort(PC, "unmapped write %08x", address);
    if (monitoring) {
        /* The published scratch blocks are a 4-deep ring; the index global is
         * bumped after publication, so the legal target is the whole ring. */
        if (!in_frame(address, (uint32_t)size) &&
            !(address == SCRATCH_INDEX && size == 4) &&
            !(address >= SCRATCH_40 && address + (uint32_t)size <= SCRATCH_40 + 4u * 40u) &&
            !(address >= SCRATCH_316 && address + (uint32_t)size <= SCRATCH_316 + 4u * 316u)) {
            if (write_log_count < 16) write_log[write_log_count++] = address;
            ++out_of_frame_writes;
            invalid_write = 1;
            emu_abort(PC, "unexpected write %08x/%d", address, size);
        }
        ++write_count;
    }
    for (int i = 0; i < size; ++i) m[i] = (uint8_t)(value >> (8*i));
}
void mem_misaligned(uint32_t a, int s, int w) { emu_abort(PC, "misaligned %08x", a); }

int hle_is_hook(uint32_t a)
{
    return a == CALLER + 7 || a == TRACE_SVC || a == OP_RESERVE || a == OP_POST ||
           a == STATE_CHECK;
}
int hle_check(cpu_t *cpu)
{
    uint32_t pc = cpu->regs[REG_PC], sp = cpu->regs[REG_SP];
    if (pc == CALLER + 7) { stopped = emu_stop = 1; return 1; }
    /* `call ...,imm8` moves SP by imm8 and keeps the return address at [SP+imm8];
     * `ret ...,imm8` does SP+=imm8 then PC=[SP] (W8 hook-2 ISA note). */
    if (pc == TRACE_SVC) {
        trace_post.hit = 1;
        trace_post.a0 = cpu->regs[REG_A0];
        trace_post.d0 = cpu->regs[REG_D0];
        trace_post.d1 = cpu->regs[REG_D0 + 1];
        trace_post.a1 = cpu->regs[REG_A0 + 1];
        uint32_t ret = mem_rd(sp + 28, 4);
        cpu->regs[REG_SP] = sp + 28;
        cpu->regs[REG_D0] = 0;
        cpu->regs[REG_PC] = ret;
        return 1;
    }
    if (pc == OP_POST) {
        op_post.hit = 1;
        op_post.a0 = cpu->regs[REG_A0];
        op_post.d0 = cpu->regs[REG_D0];
        op_post.d1 = cpu->regs[REG_D0 + 1];
        op_post.a1 = cpu->regs[REG_A0 + 1];
        uint32_t ret = mem_rd(sp + 56, 4);
        cpu->regs[REG_SP] = sp + 56;
        cpu->regs[REG_D0] = 0;
        cpu->regs[REG_PC] = ret;
        return 1;
    }
    if (pc == OP_RESERVE) {
        /* Stand-in for the op-ring reservation: hand back one request pointer so
         * the following real rect copy 0x7e34e1dd has a well-formed structure. */
        cpu->regs[REG_D0] = REQUEST;
        mem_wr(cpu->regs[REG_A0], REQUEST, 4);
        uint32_t ret = mem_rd(sp + 24, 4);
        cpu->regs[REG_SP] = sp + 24;
        cpu->regs[REG_PC] = ret;
        return 1;
    }
    if (pc == STATE_CHECK) {
        cpu->regs[REG_D0] = 0; /* take the op-ring reservation branch */
        return 0;
    }
    return 0;
}
void soc_tick(uint64_t c) { emu_ns += c; }
uint64_t soc_next_event(void) { return emu_ns + 1; }

static void wr8(uint32_t a, uint32_t v) { mem_wr(a, v, 1); }
static void wr16(uint32_t a, uint32_t v) { mem_wr(a, v, 2); }
static void wr32(uint32_t a, uint32_t v) { mem_wr(a, v, 4); }

static void patch_ret(uint32_t addr, uint8_t regs, uint8_t imm8)
{
    uint8_t *p = mem_host(addr, 3);
    p[0] = 0xdf; p[1] = regs; p[2] = imm8;
}

static void build_scene(uint32_t state, uint32_t address_trans)
{
    memset(stack_ram, 0, sizeof stack_ram);
    memset(global_ram, 0, sizeof global_ram);
    memset(&trace_post, 0, sizeof trace_post);
    memset(&op_post, 0, sizeof op_post);
    canary_reads = write_count = out_of_frame_writes = write_log_count = 0;
    invalid_write = 0;

    /* Log helpers only print; the display services are the task we do not run. */
    patch_ret(API_LOG, 0x00, 4);      /* ret [],4 */
    patch_ret(FIELD_LOG, 0x80, 8);    /* ret [d2],8 */
    patch_ret(TRACE_SVC, 0x00, 28);   /* intercepted, kept for clarity */
    patch_ret(OP_POST, 0x00, 56);
    patch_ret(STATE_CHECK, 0x00, 0);  /* d0=0 -> reservation branch */
    patch_ret(OP_RESERVE, 0x00, 24);

    wr8(STATE_GLOBAL, state);
    wr32(SCRATCH_INDEX, 0);

    /* Canary pixel buffer: 16 bytes we would be writing the menu into. */
    for (unsigned i = 0; i < 16; i += 4) wr32(CANARY + i, 0xefbeaddeu);

    /* The op reservation returns a request object pointer; the real rect copy
     * dereferences  request->[0]  as a rect. Keep it well formed. */
    wr32(REQUEST, AREA + 0x40u);

    /* geometry: a 320x240 source/target rect, the shape the stock callers get
     * from their GUI object vtable (0x7e366eeb fills from_area from a rect). */
    wr16(AREA + 0x40u, 320); wr16(AREA + 0x42u, 240);
    wr16(AREA + 0x00u, 320); wr16(AREA + 0x02u, 240);
    wr16(AREA + 0x10u, 0); wr16(AREA + 0x12u, 0);

    wr8(BG + 0, 10); wr8(BG + 1, 20); wr8(BG + 2, 30);
    wr32(LAYER + 0, AREA + 0x00u);   /* from_area     */
    wr32(LAYER + 4, AREA + 0x00u);   /* from_target   */
    wr32(LAYER + 8, AREA + 0x10u);   /* from_coordinate */
    wr32(LAYER + 12, AREA + 0x00u);  /* to_target     */
    wr32(LAYER + 16, AREA + 0x10u);  /* to_coordinate */
    wr32(LAYER + 20, address_trans); /* address_trans[0] = the buffer under test */
    wr32(LAYER + 24, 0);             /* address_trans[1] */
    wr8(LAYER + 28, 0);              /* layer_type */

    wr32(PARAM + 0, BG);
    wr32(PARAM + 4, LAYER);          /* img1_info */
    wr32(PARAM + 8, 0);              /* img2_info */
    wr32(PARAM + 12, 0);
    wr32(PARAM + 16, 0);             /* osd1..3   */
    wr32(PARAM + 20, 0);
    wr32(PARAM + 24, 0);
    wr32(PARAM + 28, 0xffffffffu);   /* osd_mixorder, the stock callers' value */
    wr8(PARAM + 32, 255);            /* osd_blink_cycle */
    wr8(PARAM + 33, 255);            /* color_range     */
}

static int run(uint32_t state, uint32_t address_trans)
{
    build_scene(state, address_trans);
    memset(cpus, 0, sizeof cpus[0]);
    mem_wr(CALLER, 0xdd, 1);
    mem_wr(CALLER + 1, LAYERCUSTOM - CALLER, 4);
    mem_wr(CALLER + 5, 0xf0, 1);   /* [d2,d3,a2,a3] */
    mem_wr(CALLER + 6, 80, 1);     /* frame 80      */
    cpu_t *cpu = &cpus[0];
    cpu->running = 1;
    cpu->irq_level = 7;
    cpu->regs[REG_PC] = CALLER;
    cpu->regs[REG_SP] = FRAME;
    cpu->regs[REG_A0] = PARAM;
    cpu->regs[REG_D0 + 2] = 0x12345678;
    cpu->regs[REG_D0 + 3] = 0x87654321;
    cpu->regs[REG_A0 + 2] = 0x13572468;
    cpu->regs[REG_A0 + 3] = 0x24681357;
    stopped = emu_stop = 0;
    monitoring = 1;
    cpu_run(400000, 0);
    monitoring = 0;
    return stopped && !invalid_write && cpu->regs[REG_SP] == FRAME &&
           cpu->regs[REG_D0 + 2] == 0x12345678 && cpu->regs[REG_D0 + 3] == 0x87654321 &&
           cpu->regs[REG_A0 + 2] == 0x13572468 && cpu->regs[REG_A0 + 3] == 0x24681357;
}

static void print_words(const uint32_t *words, unsigned count)
{
    printf("[");
    for (unsigned i = 0; i < count; i++)
        printf("%s\"%08x\"", i ? "," : "", words[i]);
    printf("]");
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    FILE *f = fopen(argv[1], "rb");
    image = malloc(IMAGE_SIZE);
    if (!f || !image || fread(image, 1, IMAGE_SIZE, f) != IMAGE_SIZE || fgetc(f) != EOF) return 2;
    fclose(f);

    int state0_ok = run(0, CANARY);
    uint32_t state0_index = mem_rd(SCRATCH_INDEX, 4);
    unsigned state0_canary = canary_reads;
    uint32_t state0_owrites = out_of_frame_writes;
    unsigned state0_writes = write_count;
    uint32_t state0_trace[4] = {trace_post.hit, trace_post.d0, trace_post.d1, trace_post.a1};
    uint32_t state0_a0 = trace_post.a0;
    uint32_t state0_block[10];
    for (unsigned i = 0; i < 10; i++) state0_block[i] = mem_rd(SCRATCH_40 + i * 4, 4);
    uint32_t state0_leaf0 = mem_rd(SCRATCH_316, 4);

    int state1_ok = run(1, CANARY);
    uint32_t state1_index = mem_rd(SCRATCH_INDEX, 4);
    unsigned state1_canary = canary_reads;
    uint32_t state1_owrites = out_of_frame_writes;
    unsigned state1_writes = write_count;
    uint32_t state1_op[4] = {op_post.hit, op_post.d0, op_post.d1, op_post.a0};
    uint32_t state1_block[10];
    for (unsigned i = 0; i < 10; i++) state1_block[i] = mem_rd(SCRATCH_40 + i * 4, 4);
    uint32_t state1_leaf0 = mem_rd(SCRATCH_316, 4);
    uint32_t state1_rect[5];
    for (unsigned i = 0; i < 5; i++) state1_rect[i] = mem_rd(SCRATCH_316 + i * 4, 4);
    uint32_t state1_layer_ptr = mem_rd(SCRATCH_40 + 4, 4);
    uint32_t state1_layer_copy[8];
    for (unsigned i = 0; i < 8; i++) state1_layer_copy[i] = mem_rd(state1_layer_ptr + i * 4, 4);
    uint32_t state1_payload0 = op_post.hit ? mem_rd(op_post.a0 + 4, 4) : 0;
    uint32_t state1_payload1 = op_post.hit ? mem_rd(op_post.a0 + 8, 4) : 0;
    uint32_t state1_payload2 = op_post.hit ? mem_rd(op_post.a0 + 12, 4) : 0;

    /* negative control: an unmapped layer pointer must abort, proving the param
     * is genuinely dereferenced rather than skipped. */
    int aborted = 0;
    {
        build_scene(0, CANARY);
        memset(cpus, 0, sizeof cpus[0]);
        mem_wr(CALLER, 0xdd, 1);
        mem_wr(CALLER + 1, LAYERCUSTOM - CALLER, 4);
        mem_wr(CALLER + 5, 0xf0, 1);
        mem_wr(CALLER + 6, 80, 1);
        cpus[0].running = 1; cpus[0].irq_level = 7;
        cpus[0].regs[REG_PC] = CALLER; cpus[0].regs[REG_SP] = FRAME;
        cpus[0].regs[REG_A0] = PARAM;
        wr32(PARAM + 4, 0xdead0000u);
        stopped = emu_stop = 0; monitoring = 1;
        cpu_run(400000, 0);
        monitoring = 0;
        aborted = !stopped;
    }

    int ok = state0_ok && state1_ok && state0_owrites == 0 && state1_owrites == 0 &&
             state0_trace[0] && state0_trace[2] == 6 && state0_trace[3] == API_STRING &&
             state1_op[0] && state1_op[1] == 35 && state1_op[2] == 16 &&
             state1_payload1 == 6 && state0_index == 1 && state1_index == 1 &&
             state1_payload2 == SCRATCH_40 && aborted;
    if (!ok) {
        fprintf(stderr, "state0 ok=%d trace=%08x/%u/%u/%08x idx=%u canary=%u ow=%u "
                        "state1 ok=%d op=%08x/%u/%u/%08x p=%08x/%08x/%08x idx=%u canary=%u ow=%u aborted=%d\n",
                state0_ok, state0_trace[0], state0_trace[1], state0_trace[2],
                state0_trace[3], state0_index, state0_canary, state0_owrites,
                state1_ok, state1_op[0], state1_op[1], state1_op[2], state1_op[3],
                state1_payload0, state1_payload1, state1_payload2, state1_index,
                state1_canary, state1_owrites, aborted);
        return 1;
    }
    printf("{\"disp_layer_custom\":\"0x%08x\",\"frame\":80,", LAYERCUSTOM);
    printf("\"address_trans_under_test\":\"0x%08x\",", CANARY);
    printf("\"state0\":{\"trace_post\":%s,\"trace_code\":%u,\"trace_d1\":%u,"
           "\"trace_api_string\":\"0x%08x\",\"marshaled_global\":\"0x%08x\","
           "\"scratch_index_after\":%u,\"writes_total\":%u,"
           "\"out_of_frame_writes\":%u,\"canary_reads\":%u},",
           state0_trace[0] ? "true" : "false", state0_trace[1], state0_trace[2],
           state0_trace[3], state0_a0, state0_index, state0_writes,
           state0_owrites, state0_canary);
    printf("\"state1\":{\"op_post\":%s,\"op_code\":%u,\"op_arg\":%u,"
           "\"op_payload\":\"0x%08x\",\"payload_slot_ptr\":\"0x%08x\","
           "\"payload_kind\":%u,\"payload_marshaled\":\"0x%08x\","
           "\"writes_total\":%u,\"out_of_frame_writes\":%u,\"canary_reads\":%u},",
           state1_op[0] ? "true" : "false", state1_op[1], state1_op[2], state1_op[3],
           state1_payload0, state1_payload1, state1_payload2,
           state1_writes, state1_owrites, state1_canary);
    printf("\"marshaled_block_40_state0\":");
    print_words(state0_block, 10);
    printf(",\"marshaled_block_40_state1\":");
    print_words(state1_block, 10);
    printf(",\"scratch_block_316_first_word_state0\":\"0x%08x\"", state0_leaf0);
    printf(",\"scratch_block_316_first_word_state1\":\"0x%08x\"", state1_leaf0);
    printf(",\"state1_layer_copy\":");
    print_words(state1_layer_copy, 8);
    printf(",\"state1_layer_copy_holds_address_trans\":%s",
           state1_layer_copy[5] == CANARY ? "true" : "false");
    printf(",\"state1_rect_storage_316\":");
    print_words(state1_rect, 5);
    printf(",\"helper_0x7e34e1a1_real\":true,\"log_helpers_stubbed\":true,"
           "\"display_services_stubbed\":[\"0x7e354e62\",\"0x7e35477f\",\"0x7e354852\"],"
           "\"bad_layer_pointer_aborts\":%s,"
           "\"writes_outside_frame_and_scratch_blocks\":%u,"
           "\"pixel_path_in_executed_code\":%s,\"physical_camera_test\":false}\n",
           aborted ? "true" : "false", state0_owrites + state1_owrites,
           (state0_canary || state1_canary) ? "true" : "false");
    free(image);
    return 0;
}

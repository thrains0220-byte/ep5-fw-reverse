/* SPDX-License-Identifier: GPL-3.0-or-later
 * Execute the linked production list veneer and terminal in the original ART
 * worker. Inherit the explicit allocator/queue/ISP-result models, not a second
 * terminal-insertion model.
 */
#define main contract_cli
#define mem_host contract_mem_host
#define mem_rd contract_mem_rd
#define mem_wr contract_mem_wr
#define hle_is_hook contract_hle_is_hook
#define hle_check contract_hle_check
#include "../tools/ep5_contract_probe.c"
#undef main
#undef mem_host
#undef mem_rd
#undef mem_wr
#undef hle_is_hook
#undef hle_check

#define CAVE 0x7e128010u
#define LIST_HOOK 0x7e40b4e1u
static uint8_t payload[0x7ff0];
static unsigned payload_bytes, control_offset, look_offset, terminal_offset;
static unsigned terminal_calls;

static uint8_t *module_pointer(uint32_t address, uint32_t bytes)
{
    if (within(address, bytes, CAVE, payload_bytes)) return payload + address - CAVE;
    if (within(address, bytes, CAVE + 0x40000000u, payload_bytes))
        return payload + address - (CAVE + 0x40000000u);
    return NULL;
}

uint8_t *mem_host(uint32_t address, uint32_t bytes)
{
    uint8_t *p = module_pointer(address, bytes);
    return p ? p : contract_mem_host(address, bytes);
}

uint32_t mem_rd(uint32_t address, int bytes)
{
    uint8_t *p = module_pointer(address, bytes);
    if (!p) return contract_mem_rd(address, bytes);
    uint32_t value = 0;
    for (int i = 0; i < bytes; ++i) value |= (uint32_t)p[i] << (8 * i);
    return value;
}

void mem_wr(uint32_t address, uint32_t value, int bytes)
{
    uint8_t *p = module_pointer(address, bytes);
    if (!p) { contract_mem_wr(address, value, bytes); return; }
    if (!within(address, bytes, CAVE + 0x40000000u + look_offset - 8u, 24))
        emu_abort(PC, "write outside linked module state");
    for (int i = 0; i < bytes; ++i) p[i] = (uint8_t)(value >> (8 * i));
}

int hle_is_hook(uint32_t address)
{
    return address == CAVE + terminal_offset || contract_hle_is_hook(address);
}

int hle_check(cpu_t *cpu)
{
    if (cpu->regs[REG_PC] == CAVE + terminal_offset) {
        if (cpu->regs[REG_A0] != art_work_record + 4)
            emu_abort(PC, "wrong linked terminal argument");
        ++terminal_calls;
        if (swap_terminal_buffer && mem_rd(art_work_record+16, 4) == 0xffffu)
            put(art_work_record+40, 0x12001000u, 4);
    }
    return contract_hle_check(cpu);
}

static int module_word(unsigned offset, uint32_t value)
{
    if (offset > payload_bytes - 4) return 0;
    for (unsigned i = 0; i < 4; ++i) payload[offset+i] = (uint8_t)(value >> (8*i));
    return 1;
}

static int create_list(int pinhole, int attached)
{
    art_work_record = TASK + 4 + mem_rd(TASK + 1, 1) * ART_RECORD_BYTES;
    put(PACKET, 1, 2); put(PACKET + 2, 3, 2);
    put(PACKET + 6, pinhole ? 73 : 0, 2); put(PACKET + 96, 1, 1);
    prepare_art_call(0x7e40b368, 0xf0, 36, MESSAGE, PACKET, TASK, STACK + 0xf000);
    const unsigned saved[] = {2, 3, REG_A0 + 2, REG_A0 + 3};
    for (unsigned i = 0; i < 4; ++i) cpus[0].regs[saved[i]] = 0xca5e1000u + i;
    cpu_run(20000, 0);
    for (unsigned i = 0; i < 4; ++i)
        if (cpus[0].regs[saved[i]] != 0xca5e1000u+i) return 0;
    int valid = stopped && cpus[0].regs[REG_SP] == STACK + 0xf000 && cpus[0].regs[REG_D0] == 0 &&
        mem_rd(art_work_record, 4) == 0x7e40a20bu &&
        mem_rd(art_work_record + 56, 4) == ART_NEUTRAL_EFFECT &&
        mem_rd(art_work_record + 64, 4) == (attached ? CAVE + terminal_offset :
                                          pinhole ? ART_PINHOLE_EFFECT : 0);
    if (!valid) fprintf(stderr, "list record=%08x init=%08x raw=%08x finish=%08x flags=%08x mode=%u\n",
        art_work_record,mem_rd(art_work_record,4),mem_rd(art_work_record+56,4),
        mem_rd(art_work_record+64,4),mem_rd(art_work_record+16,4),mem_rd(CAVE+control_offset+4,4));
    return valid;
}

static int terminal_status(uint32_t expected)
{
    /* The callback's calls/retf ABI uses MDR for the return PC. */
    stopped = emu_stop = 0;
    cpus[0].running = 1;
    cpus[0].regs[REG_PC] = CAVE + terminal_offset;
    cpus[0].regs[REG_MDR] = CALLER + 7;
    cpus[0].regs[REG_SP] = STACK + 0xf000;
    cpus[0].regs[REG_A0] = art_work_record + 4;
    cpu_run(1000, 0);
    return stopped && cpus[0].regs[REG_D0] == expected &&
        cpus[0].regs[REG_SP] == STACK + 0xf000;
}

static int execute_shot(uint32_t token, uint32_t isp_status, int empty)
{
#define SHOT_FAIL() do { fprintf(stderr, "shot %08x failed at line %d pc=%08x status=%08x replies=%u\n", \
    token, __LINE__, cpus[0].regs[REG_PC], cpus[0].regs[REG_D0], art_reply_calls); return 0; } while (0)
    cpu_t suspended;
    capture.last = (token & 0x7fffffffu) - 1;
    /* rec_begin starts at the send tail after the stock caller's geometry
     * reset. Recreate that preceding state when the packet address is reused. */
    for (unsigned i = 80; i <= 90; ++i) put(PACKET+i, 0, 1);
    if (!ep5_capture_begin(&capture, NULL, 4608, 3456, NULL, NULL) ||
        !rec_begin(token, &suspended) || !create_list(0, 1)) SHOT_FAIL();
    /* Original initializer executes; device submission/pixels are out of scope.
     * The inherited result fixture supplies the stage-six ISP completion. */
    if (!run_art_call(0x7e40a20b, 0, 0, art_work_record+4, 0, 0) ||
        cpus[0].regs[REG_D0]) SHOT_FAIL();
    put(art_work_record, 0, 4);
    if (!terminal_status(1)) SHOT_FAIL();
    if (empty) put(PACKET+76, 0, 4);
    if (!ingest_isp(0, isp_status, 0) || !dispatch_art()) SHOT_FAIL();
    uint32_t expected = isp_status ? isp_status : empty || swap_terminal_buffer ? 0x9a06u : 0;
    if (art_reply_status != expected || art_reply_queue != ART_REPLY_QUEUE ||
        art_reply_token != token || art_reply_packet != PACKET ||
        mem_rd(art_work_record+12, 4) || !rec_resume(&suspended, art_reply_words) ||
        mem_rd(rec_reply, 2) != expected) SHOT_FAIL();
    unsigned replies = art_reply_calls;
    if (!dispatch_art() || art_reply_calls != replies) SHOT_FAIL();
    if (!expected && (!request_jpeg() || jpeg_buffer != mem_rd(PACKET+76, 4) ||
        jpeg_geometry[0] != 4608 || jpeg_geometry[1] != 3456)) SHOT_FAIL();
    if (!empty && !release_shot()) SHOT_FAIL();
    if (complete_shot(rec_reply) != (expected ? EP5_CAPTURE_ART_FAILED : EP5_CAPTURE_BYPASS)) SHOT_FAIL();
    return 1;
#undef SHOT_FAIL
}

int main(int argc, char **argv)
{
    if (argc != 8) return 2;
    control_offset = strtoul(argv[4], NULL, 0);
    look_offset = strtoul(argv[5], NULL, 0);
    unsigned entry_offset = strtoul(argv[6], NULL, 0);
    terminal_offset = strtoul(argv[7], NULL, 0);
    FILE *f = fopen(argv[1], "rb"); image = malloc(IMAGE_BYTES);
    if (!f || !image || fread(image, 1, IMAGE_BYTES, f) != IMAGE_BYTES || fgetc(f) != EOF) return 2;
    fclose(f); f = fopen(argv[2], "rb");
    if (!f) return 2;
    payload_bytes = fread(payload, 1, sizeof payload, f);
    if (!payload_bytes || fgetc(f) != EOF) return 2;
    fclose(f);
    const uint8_t original[] = {0xcd,0xab,0x09,0xb0,0x10};
    if (memcmp(image+LIST_HOOK-BASE, original, sizeof original)) return 2;
    image[LIST_HOOK-BASE] = 0xdc;
    uint32_t displacement = CAVE+entry_offset-LIST_HOOK;
    for (unsigned i = 0; i < 4; ++i) image[LIST_HOOK-BASE+1+i] = displacement >> (8*i);
    if (!module_word(control_offset+4, 3) || !module_word(look_offset, 0x10008000) ||
        !module_word(look_offset+8, 256)) return 2;
    mode = ART_REPLY_MODE;
    const char *name = argv[3];
    unsigned shots = 0;
    if (!strcmp(name,"disabled") || !strcmp(name,"pinhole") || !strcmp(name,"no-table") ||
        !strcmp(name,"zero-amount")) {
        if (!strcmp(name,"disabled")) module_word(control_offset+4, 0);
        if (!strcmp(name,"no-table")) module_word(look_offset, 0);
        if (!strcmp(name,"zero-amount")) module_word(look_offset+8, 0);
        put(MESSAGE, ART_REPLY_QUEUE, 4); put(MESSAGE+4, 1, 4); put(MESSAGE+12, PACKET, 4);
        if (!create_list(!strcmp(name,"pinhole"), 0)) return 1;
    } else {
        const uint32_t status = !strcmp(name,"failed") ? 0x9a08u : 0;
        int empty = !strcmp(name,"empty");
        swap_terminal_buffer = !strcmp(name,"mismatch");
        shots = !strcmp(name,"reuse") ? 2 : 1;
        for (unsigned i=0; i<shots; ++i)
            if (!execute_shot(0xa1abc735u+i, status, empty)) return 1;
    }
    printf("{\"name\":\"%s\",\"shots\":%u,\"terminal_calls\":%u,\"replies\":%u,"
           "\"reply_status\":%u,\"codec_calls\":%u,\"releases\":%u,\"allocations\":%u,"
           "\"manual_terminal_insertions\":0,\"list_registers_preserved\":true}\n",
           name,shots,terminal_calls,art_reply_calls,art_reply_status,codec_calls,release_calls,allocation_calls);
    free(image); return 0;
}

/* SPDX-License-Identifier: GPL-3.0-or-later
 * MN103 fixture: the real Stage1 loader gate, the real boot policy and the real
 * frame buffer guard, executed as target machine code. Every input is a synthetic
 * scenario number; no camera observation and no physical I/O is involved.
 */
#include "../../firmware/core/stage1.h"
#include "../../firmware/core/boot_policy.h"
#include "../../firmware/core/boot_status.h"
#include "../../firmware/core/dma_guard.h"
#include "../../firmware/core/native_api.h"

#define SCENARIO ((volatile const uint32_t *)0x2f000000u)
#define RESULT ((volatile uint32_t *)0x2f000100u)
#define GUARD_DATA ((uintptr_t)0x24000000u)
#define GUARD_BYTES 1536u /* 16 rows of 96 B: 64 B of pixels plus padding */
#define GUARD_STRIDE 96u
#define GUARD_WIDTH 32u
#define GUARD_HEIGHT 16u

extern void ep5_probe_done(void);
extern void ep5_core_file_tick(void);
/* Declared where the veneers are wired; repeated here for the fixture only. */
extern uint32_t ep5_core_before_jpeg(const uint8_t *request, const uint8_t *context);
extern int32_t ep5_core_wait(const uint8_t *context, uint8_t *reply);

/* Platform stubs for the Stage1 loader. A NULL open is a card without CORE.BIN. */
static uint32_t opens, reads, closes, seeks, syncs;
/* W19: the boot-chain meter opens C:\EP5UI.STAT after the loader has stopped.
 * That is a meter open, not a loader open, so the scenario counts keep proving
 * the loader's own open attempts. */
static int meter_path(const char *path)
{
    static const char name[] = "C:\\EP5UI.STAT";
    if (!path) return 0;
    for (unsigned i = 0; name[i]; ++i)
        if (path[i] != name[i]) return 0;
    return 1;
}
void *ep5_file_open(const char *path, const char *mode)
{
    (void)mode;
    if (meter_path(path)) return 0;
    ++opens;
    return 0;
}
int32_t ep5_file_read(void *destination, uint32_t size, uint32_t count, void *file)
{
    (void)destination;
    (void)size;
    (void)count;
    (void)file;
    ++reads;
    return -1;
}
int32_t ep5_file_write(const void *source, uint32_t size, uint32_t count, void *file)
{
    (void)source;
    (void)size;
    (void)count;
    (void)file;
    return -1;
}
int32_t ep5_file_close(void *file) { (void)file; ++closes; return 0; }
int32_t ep5_file_tell(void *file) { (void)file; return -1; }
int32_t ep5_file_seek(void *file, int32_t offset, uint32_t origin)
{
    (void)file;
    (void)offset;
    (void)origin;
    ++seeks;
    return -1;
}
int ep5_pool_alloc(uint32_t bytes, void **out) { (void)bytes; (void)out; return -1; }
void ep5_pool_free(void *pointer) { (void)pointer; }
uint32_t ep5_irq_lock(void) { return 0; }
void ep5_irq_unlock(uint32_t previous) { (void)previous; }
void ep5_instruction_sync(void) {}
void ep5_data_sync(void) { ++syncs; }
void ep5_art_neutral_finish(void) {}
int32_t ep5_rec_receive(uint8_t buffer[16]) { (void)buffer; return 0; }
int32_t ep5_rec_yield(void) { return 0; }

/* Cache maintenance is base-only; the fixture records the order it is asked for. */
static char order[8];
static uint32_t marks;
static void guard_barrier(void *context) { (void)context; order[marks++] = 'b'; }
static void guard_invalidate(void *context, uintptr_t address, size_t bytes)
{
    (void)context;
    (void)address;
    (void)bytes;
    order[marks++] = 'i';
}
static void guard_clean(void *context, uintptr_t address, size_t bytes)
{
    (void)context;
    (void)address;
    (void)bytes;
    order[marks++] = 'c';
}
static const struct ep5_cache_ops guard_ops = {guard_invalidate, guard_clean, guard_barrier};
static struct ep5_buf_guard guard;

static void record_policy(void)
{
    RESULT[1] = ep5_core_boot_record.state;
    RESULT[2] = ep5_core_boot_record.reason;
    RESULT[3] = ep5_core_boot_record.entry;
    RESULT[4] = ep5_core_boot_record.reset;
    RESULT[5] = ep5_core_boot_record.abnormal;
    RESULT[6] = ep5_core_boot_record.addons;
    RESULT[7] = ep5_core_boot_record.steps;
}

static void record_order(void)
{
    RESULT[20] = marks;
    for (unsigned i = 0; i < marks && i < 8; ++i) RESULT[21 + i] = (uint32_t)(uint8_t)order[i];
}

__attribute__((section(".text.probe")))
void ep5_probe(void)
{
    uint32_t scenario = *SCENARIO;
    RESULT[0] = scenario;
    if (scenario < 4) {
        /* Official update entries and unproven resets: the loader must never touch
         * the card and every hook must keep the original firmware path. */
        uint32_t entry = scenario == 0 ? EP5_ENTRY_SD_UPDATE
                       : scenario == 1 ? EP5_ENTRY_USB_UPDATE : EP5_ENTRY_NORMAL;
        uint32_t reset = scenario == 2 ? EP5_RESET_WATCHDOG : EP5_RESET_UNKNOWN;
        ep5_core_boot_notice(entry, reset, 0);
        for (unsigned i = 0; i < 300; ++i) ep5_core_file_tick();
        RESULT[8] = opens;
        RESULT[9] = ep5_core_before_jpeg(0, 0);
        RESULT[10] = ep5_core_wait(0, 0) == EP5_NATIVE_WAIT_PASSTHROUGH;
        record_policy();
    } else if (scenario == 4) {
        /* Cold boot without CORE.BIN: attempts are counted, the breaker opens at
         * the limit and the loader then holds stock without further file I/O. */
        ep5_core_boot_notice(EP5_ENTRY_NORMAL, EP5_RESET_COLD, 3);
        for (unsigned i = 0; i < 3u * 256u + 600u; ++i) ep5_core_file_tick();
        RESULT[8] = opens;
        record_policy();
    } else if (scenario == 5) {
        /* No notice at all: the legacy loader behaviour is unchanged and visible. */
        for (unsigned i = 0; i < 10; ++i) ep5_core_file_tick();
        RESULT[8] = opens;
        record_policy();
    } else if (scenario == 6) {
        /* Illegal transitions and unaligned access fail before any pixel write. */
        RESULT[8] = (uint32_t)ep5_buf_dma_begin(&guard, &guard_ops, 0, GUARD_DATA, GUARD_BYTES,
                                               GUARD_STRIDE, GUARD_WIDTH, GUARD_HEIGHT, 32u);
        RESULT[9] = (uint32_t)ep5_buf_cpu_begin(&guard);
        RESULT[10] = (uint32_t)ep5_buf_cpu_range(&guard, GUARD_DATA, 16u);
        RESULT[11] = (uint32_t)ep5_buf_dma_done(&guard);
        RESULT[12] = (uint32_t)ep5_buf_cpu_begin(&guard);
        RESULT[13] = (uint32_t)ep5_buf_cpu_range(&guard, GUARD_DATA + 1u, 8u);
        RESULT[14] = (uint32_t)ep5_buf_cpu_range(&guard, GUARD_DATA, 32u);
        RESULT[15] = (uint32_t)ep5_buf_cpu_range(&guard, GUARD_DATA + 64u, 4u);
        RESULT[18] = (uint32_t)ep5_buf_cpu_range(&guard, GUARD_DATA + GUARD_STRIDE, 64u);
        RESULT[16] = (uint32_t)ep5_buf_cpu_done(&guard, 1);
        RESULT[17] = (uint32_t)ep5_buf_cpu_done(&guard, 1);
        record_order();
    } else if (scenario == 7) {
        /* Partial cache-line geometry, capacity and stride errors, overlap. */
        RESULT[8] = (uint32_t)ep5_buf_dma_begin(&guard, &guard_ops, 0, GUARD_DATA + 2u, GUARD_BYTES,
                                               GUARD_STRIDE, GUARD_WIDTH, GUARD_HEIGHT, 32u);
        RESULT[9] = (uint32_t)ep5_buf_dma_begin(&guard, &guard_ops, 0, GUARD_DATA, GUARD_BYTES,
                                               GUARD_STRIDE + 8u, GUARD_WIDTH, GUARD_HEIGHT, 32u);
        RESULT[10] = (uint32_t)ep5_buf_dma_begin(&guard, &guard_ops, 0, GUARD_DATA,
                                                GUARD_BYTES + 8u, GUARD_STRIDE, GUARD_WIDTH,
                                                GUARD_HEIGHT, 32u);
        RESULT[11] = (uint32_t)ep5_buf_dma_begin(&guard, &guard_ops, 0, GUARD_DATA,
                                                GUARD_STRIDE, GUARD_STRIDE, GUARD_WIDTH,
                                                GUARD_HEIGHT, 32u);
        RESULT[12] = (uint32_t)ep5_buf_dma_begin(&guard, &guard_ops, 0, GUARD_DATA,
                                                GUARD_STRIDE, GUARD_STRIDE + 8u, GUARD_WIDTH + 1u,
                                                GUARD_HEIGHT, 32u);
        RESULT[13] = (uint32_t)ep5_buf_dma_begin(&guard, &guard_ops, 0, GUARD_DATA, GUARD_BYTES,
                                                GUARD_STRIDE, GUARD_WIDTH, GUARD_HEIGHT, 32u);
        RESULT[14] = (uint32_t)ep5_buf_overlaps(&guard, GUARD_DATA + 64u, 64u);
        RESULT[15] = (uint32_t)ep5_buf_overlaps(&guard, GUARD_DATA + GUARD_BYTES, 32u);
        record_order();
    } else if (scenario >= 8) {
        /* Production path: nothing supplies the entry or the reset cause. The
         * fixture only presets the two stock words and then calls the shipped
         * probe, so the argument mapping is the shipped one. */
        static const uint32_t factors[10] = {EP5_STOCK_POWERON_FACTOR_NORMAL,
            0x01000002u, 0x00001506u, EP5_STOCK_POWERON_FACTOR_NORMAL,
            EP5_STOCK_POWERON_FACTOR_NORMAL, EP5_STOCK_POWERON_FACTOR_NORMAL,
            EP5_STOCK_POWERON_FACTOR_NORMAL, EP5_STOCK_POWERON_FACTOR_NORMAL,
            EP5_STOCK_POWERON_FACTOR_NORMAL, EP5_STOCK_POWERON_FACTOR_NORMAL};
        static const uint16_t words[10] = {0u, 0u, 0u,
            EP5_STOCK_RESET_STATUS_WATCHDOG, EP5_STOCK_RESET_STATUS_NMI,
            EP5_STOCK_RESET_STATUS_FATAL, 0x8000u, 0u, 0u, 0u};
        unsigned slot = scenario - 8;
        *(volatile uint16_t *)(uintptr_t)EP5_STOCK_RESET_STATUS_ADDRESS = words[slot];
        *(volatile uint32_t *)(uintptr_t)EP5_STOCK_POWERON_FACTOR_ADDRESS = factors[slot];
        ep5_core_boot_probe();
        if (scenario == 15) {
            /* A power source published only after the first notice still holds. */
            *(volatile uint32_t *)(uintptr_t)EP5_STOCK_POWERON_FACTOR_ADDRESS = 0x01000002u;
        }
        if (scenario >= 16) {
            /* Negative control for the only-tighten contract: after an armed cold
             * notice, a later abnormal reset cause must add a hold and must never
             * be relaxed back to a cold start. */
            uint32_t later = scenario == 16 ? EP5_RESET_WATCHDOG : EP5_RESET_UNKNOWN;
            RESULT[13] = (uint32_t)ep5_boot_policy_recheck(&ep5_core_boot_record,
                                                           EP5_ENTRY_NORMAL, later);
            RESULT[14] = ep5_core_boot_record.reset;
            RESULT[15] = ep5_core_boot_record.reason;
        }
        for (unsigned i = 0; i < (scenario == 8 ? 10u : 300u); ++i) ep5_core_file_tick();
        RESULT[8] = opens;
        RESULT[11] = ep5_boot_status_factor();
        RESULT[12] = ep5_boot_status_word();
        record_policy();
    }
    ep5_probe_done();
}

/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_CORE_BOOT_STATUS_H
#define EP5_CORE_BOOT_STATUS_H
#include <stdint.h>
#include "boot_policy.h"

/* Two facts about this boot, read from the exact stock E-P5 1.8 image instead of
 * being supplied by the caller. Both addresses are instructions/data of the
 * pinned MAIN image (SHA-256 dfe255e4...), not guesses from another model:
 *
 *  - the power-on factor global, written by the stock boot path at 0x7e1cf0e2
 *    (default 0x01000001) and then replaced by table[source] from the 10-entry
 *    table at 0x7e4233d0 when the hardware input is below 10;
 *  - the 16-bit boot status word at 0x8900, which the stock boot-status reporter
 *    at 0x7e152784 prints as [SYS WANA] warnings. Its only three instruction-boundary
 *    reads are in that reporter and no store to it appears in the boot/service code
 *    below 0x7e300000, so a recorded bit can only come from the SoC.
 *
 * Both reads are model-verified only: the camera-side ordering (is the factor
 * published before the first FILEFGND tick?) and the hardware meaning/clearing
 * of the status word are not proven. See docs/EP5_BOOT_POLICY.md section 3. */
#define EP5_STOCK_POWERON_FACTOR_ADDRESS 0x60523a04u
/* The value the stock boot path stores unconditionally before it consults the
 * power-source table, so "no special power source was selected". */
#define EP5_STOCK_POWERON_FACTOR_NORMAL 0x01000001u
#define EP5_STOCK_RESET_STATUS_ADDRESS 0x8900u
/* btst 1/2/4 of the status word, each with its stock warning string. */
#define EP5_STOCK_RESET_STATUS_NMI 0x0002u    /* [SYS WANA]EXT_NMI_INT! */
#define EP5_STOCK_RESET_STATUS_WATCHDOG 0x0004u /* [SYS WANA]WATCHDOG_TIMEROVER */
#define EP5_STOCK_RESET_STATUS_FATAL 0x0010u  /* [SYS WANA]FATAL_SYSTEM_ERROR */

/* Injectable readers, so the same mapping code runs on the host and on MN103.
 * NULL restores the direct stock-address reads. */
struct ep5_boot_status_reads {
    uint32_t (*word32)(uintptr_t address);
    uint32_t (*word16)(uintptr_t address);
};
void ep5_boot_status_source(const struct ep5_boot_status_reads *reads);
/* Raw observations, for structured diagnostics and for the reports. */
uint32_t ep5_boot_status_factor(void);
uint32_t ep5_boot_status_word(void);
/* enum ep5_boot_entry. Only the stock default factor is a proven normal entry;
 * every other value the stock table can produce is reported as EP5_ENTRY_UNPROVEN
 * and therefore holds STOCK. */
uint32_t ep5_boot_status_entry(void);
/* enum ep5_boot_reset. A watchdog bit is a watchdog reset, any other recorded
 * abnormality is an unknown reset, and an all-clear word is a cold start. */
uint32_t ep5_boot_status_reset(void);

#endif

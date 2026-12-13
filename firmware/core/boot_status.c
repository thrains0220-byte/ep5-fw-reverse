/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "boot_status.h"

static uint32_t stock_word32(uintptr_t address)
{
    return *(volatile const uint32_t *)address;
}

static uint32_t stock_word16(uintptr_t address)
{
    return *(volatile const uint16_t *)address;
}

static const struct ep5_boot_status_reads stock_reads = {stock_word32, stock_word16};
static const struct ep5_boot_status_reads *reads = &stock_reads;

void ep5_boot_status_source(const struct ep5_boot_status_reads *table)
{
    reads = (table && table->word32 && table->word16) ? table : &stock_reads;
}

uint32_t ep5_boot_status_factor(void)
{
    return reads->word32(EP5_STOCK_POWERON_FACTOR_ADDRESS);
}

uint32_t ep5_boot_status_word(void)
{
    return reads->word16(EP5_STOCK_RESET_STATUS_ADDRESS) & 0xffffu;
}

uint32_t ep5_boot_status_entry(void)
{
    /* Anything but the stock's own default factor may mean another power source
     * (the stock table can yield 0x0c, 0x100, 0x400, 0x121c, 0x1506, 0x01000002
     * and 0x01000003). Naming one of those "normal" would be a guess, so they are
     * reported as unproven and hold STOCK. */
    return ep5_boot_status_factor() == EP5_STOCK_POWERON_FACTOR_NORMAL ? EP5_ENTRY_NORMAL
                                                                       : EP5_ENTRY_UNPROVEN;
}

uint32_t ep5_boot_status_reset(void)
{
    uint32_t word = ep5_boot_status_word();
    /* The stock reporter has one string per bit and the boot/service code below
     * 0x7e300000 never stores to 0x8900, so any recorded bit describes an abnormal
     * reset instead of a value this firmware chose. A watchdog is named as such;
     * every other bit (and every bit this file does not name) is an unknown reset,
     * which holds STOCK as well. */
    if (word & EP5_STOCK_RESET_STATUS_WATCHDOG) return EP5_RESET_WATCHDOG;
    if (word & (EP5_STOCK_RESET_STATUS_NMI | EP5_STOCK_RESET_STATUS_FATAL)) return EP5_RESET_UNKNOWN;
    if (word) return EP5_RESET_UNKNOWN;
    return EP5_RESET_COLD;
}

/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host cases for the production boot-status mapping and the late-evidence
 * recheck. The two stock addresses are replaced by injected readers, so this is
 * a mapping test, not a camera reading.
 */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "boot_policy.h"
#include "boot_status.h"

static uint32_t factor_word, reset_word;

static uint32_t read32(uintptr_t address)
{
    assert(address == EP5_STOCK_POWERON_FACTOR_ADDRESS);
    return factor_word;
}

static uint32_t read16(uintptr_t address)
{
    assert(address == EP5_STOCK_RESET_STATUS_ADDRESS);
    return reset_word;
}

static const struct ep5_boot_status_reads reads = {read32, read16};

int main(int argc, char **argv)
{
    static const uint32_t unproven[] = {
        0x01000002u, 0x01000003u, 0x0000000cu, 0x00000100u, 0x00000400u,
        0x0000121cu, 0x00001506u, 0x00000000u, 0xffffffffu};
    static const uint32_t abnormal[] = {0x0002u, 0x0010u, 0x0008u, 0x8000u, 0x0012u};
    struct ep5_boot_policy policy;
    const char *test;
    assert(argc == 2);
    test = argv[1];
    ep5_boot_status_source(&reads);

    if (!strcmp(test, "entry")) {
        factor_word = EP5_STOCK_POWERON_FACTOR_NORMAL;
        assert(ep5_boot_status_entry() == EP5_ENTRY_NORMAL);
        for (unsigned i = 0; i < sizeof unproven / sizeof *unproven; ++i) {
            factor_word = unproven[i];
            assert(ep5_boot_status_entry() == EP5_ENTRY_UNPROVEN);
        }
        /* The raw getters report what was read, not an interpretation. */
        factor_word = 0x00001506u;
        assert(ep5_boot_status_factor() == 0x00001506u);
    } else if (!strcmp(test, "reset")) {
        reset_word = 0;
        assert(ep5_boot_status_reset() == EP5_RESET_COLD);
        reset_word = EP5_STOCK_RESET_STATUS_WATCHDOG;
        assert(ep5_boot_status_reset() == EP5_RESET_WATCHDOG);
        /* A watchdog bit outranks the other abnormal bits. */
        reset_word = EP5_STOCK_RESET_STATUS_WATCHDOG | EP5_STOCK_RESET_STATUS_NMI;
        assert(ep5_boot_status_reset() == EP5_RESET_WATCHDOG);
        for (unsigned i = 0; i < sizeof abnormal / sizeof *abnormal; ++i) {
            reset_word = abnormal[i];
            assert(ep5_boot_status_reset() == EP5_RESET_UNKNOWN);
        }
        reset_word = 0x1234u;
        assert(ep5_boot_status_word() == 0x1234u);
    } else if (!strcmp(test, "unproven_holds")) {
        assert(!ep5_boot_policy_begin(&policy, EP5_ENTRY_UNPROVEN, EP5_RESET_COLD, 0));
        assert(policy.state == EP5_STOCK && policy.addons == 0);
        assert(policy.reason == EP5_REASON_ENTRY_UNPROVEN);
        assert(!ep5_boot_policy_rearm(&policy));
        assert(policy.reason == EP5_REASON_ENTRY_UNPROVEN);
    } else if (!strcmp(test, "late_entry")) {
        /* Armed on a normal entry, then the stock path publishes another source. */
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 0) == 1);
        assert(ep5_boot_policy_recheck(&policy, EP5_ENTRY_UNPROVEN, EP5_RESET_COLD) == 0);
        assert(policy.state == EP5_STOCK && policy.addons == 0);
        assert(policy.entry == EP5_ENTRY_UNPROVEN && policy.reason == EP5_REASON_ENTRY_UNPROVEN);
        assert(policy.abnormal == 0 && policy.limit == EP5_BOOT_ABORT_LIMIT_DEFAULT);
    } else if (!strcmp(test, "recheck_keeps")) {
        /* A record that already holds STOCK keeps its first reason and streak. */
        assert(!ep5_boot_policy_begin(&policy, EP5_ENTRY_SD_UPDATE, EP5_RESET_COLD, 0));
        assert(!ep5_boot_policy_recheck(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD));
        assert(policy.reason == EP5_REASON_UPDATE_ENTRY && policy.entry == EP5_ENTRY_SD_UPDATE);
        assert(!ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_WATCHDOG, 0));
        assert(!ep5_boot_policy_recheck(&policy, EP5_ENTRY_NORMAL, EP5_RESET_WATCHDOG));
        assert(policy.reason == EP5_REASON_WATCHDOG_HOLD && policy.reset == EP5_RESET_WATCHDOG);
        assert(policy.abnormal == 0);
    } else if (!strcmp(test, "recheck_reset_holds")) {
        /* A later reset cause can only add a hold, never replace one with COLD. */
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 0) == 1);
        assert(ep5_boot_policy_recheck(&policy, EP5_ENTRY_NORMAL, EP5_RESET_WATCHDOG) == 0);
        assert(policy.state == EP5_STOCK && policy.addons == 0);
        assert(policy.reset == EP5_RESET_WATCHDOG && policy.reason == EP5_REASON_WATCHDOG_HOLD);
        assert(policy.entry == EP5_ENTRY_NORMAL && policy.abnormal == 0);
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 0) == 1);
        assert(ep5_boot_policy_recheck(&policy, EP5_ENTRY_NORMAL, EP5_RESET_UNKNOWN) == 0);
        assert(policy.reset == EP5_RESET_UNKNOWN && policy.reason == EP5_REASON_RESET_UNKNOWN);
        assert(!ep5_boot_policy_addons(&policy));
        /* A caller that still reports COLD does not restart the boot. */
        assert(ep5_boot_policy_recheck(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD) == 0);
        assert(policy.reset == EP5_RESET_UNKNOWN && policy.reason == EP5_REASON_RESET_UNKNOWN);
    } else if (!strcmp(test, "recheck_never_relaxes")) {
        /* An armed record that somehow carries an abnormal cause stays held even
         * if a later recheck reports COLD: never relax, always keep STOCK. */
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 0) == 1);
        policy.reset = EP5_RESET_WATCHDOG;
        assert(ep5_boot_policy_recheck(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD) == 0);
        assert(policy.state == EP5_STOCK && policy.addons == 0);
        assert(policy.reset == EP5_RESET_WATCHDOG && policy.reason == EP5_REASON_WATCHDOG_HOLD);
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 0) == 1);
        policy.reset = EP5_RESET_UNKNOWN;
        assert(ep5_boot_policy_recheck(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD) == 0);
        assert(policy.reason == EP5_REASON_RESET_UNKNOWN && !policy.addons);
    } else if (!strcmp(test, "recheck_passes")) {
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 0) == 1);
        assert(ep5_boot_policy_recheck(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD) == 1);
        assert(policy.addons == 1 && policy.state == EP5_UPDATE_CHECK);
        assert(policy.reason == EP5_REASON_NONE);
    } else {
        fprintf(stderr, "unknown case %s\n", test);
        return 2;
    }
    return 0;
}

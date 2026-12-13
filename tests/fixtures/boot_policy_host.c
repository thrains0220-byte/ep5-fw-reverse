/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host state-machine cases for the real boot policy. Every payload here is a
 * synthetic entry/reset input, not a camera observation.
 */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "boot_policy.h"
#include "startup.h" /* enum ep5_startup_error: the reason mapping is indexed by it */

static struct ep5_boot_policy policy;

static void to_run(uint32_t limit)
{
    assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, limit) == 1);
    assert(ep5_boot_policy_step(&policy, EP5_VALIDATE) == 1);
    assert(ep5_boot_policy_step(&policy, EP5_LOAD_ADDON) == 1);
    assert(ep5_boot_policy_step(&policy, EP5_HEALTH_CHECK) == 1);
    assert(ep5_boot_policy_step(&policy, EP5_RUN) == 1);
    assert(policy.state == EP5_RUN && policy.addons);
}

int main(int argc, char **argv)
{
    const char *test;
    assert(argc == 2);
    test = argv[1];

    if (!strcmp(test, "cold_run")) {
        to_run(0);
        assert(policy.limit == EP5_BOOT_ABORT_LIMIT_DEFAULT);
        assert(policy.abnormal == 0 && policy.reason == EP5_REASON_NONE && policy.steps == 5);
        assert(!ep5_boot_policy_step(&policy, EP5_RUN));
        assert(policy.state == EP5_STOCK && policy.reason == EP5_REASON_ILLEGAL_STEP);
    } else if (!strcmp(test, "illegal_skip")) {
        /* Skipping VALIDATE must never reach RUN. */
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 3) == 1);
        assert(!ep5_boot_policy_step(&policy, EP5_LOAD_ADDON));
        assert(policy.state == EP5_STOCK && policy.reason == EP5_REASON_ILLEGAL_STEP);
        assert(!policy.addons && policy.abnormal == 1);
        assert(!ep5_boot_policy_step(&policy, EP5_RUN));
        assert(policy.state == EP5_STOCK);
    } else if (!strcmp(test, "no_backwards")) {
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 3) == 1);
        assert(ep5_boot_policy_step(&policy, EP5_VALIDATE) == 1);
        assert(!ep5_boot_policy_step(&policy, EP5_UPDATE_CHECK));
        assert(policy.state == EP5_STOCK && policy.reason == EP5_REASON_ILLEGAL_STEP);
        assert(!ep5_boot_policy_step(&policy, EP5_HEALTH_CHECK));
    } else if (!strcmp(test, "sd_update") || !strcmp(test, "usb_update")) {
        uint32_t entry = !strcmp(test, "sd_update") ? EP5_ENTRY_SD_UPDATE : EP5_ENTRY_USB_UPDATE;
        assert(ep5_boot_policy_begin(&policy, entry, EP5_RESET_COLD, 3) == 0);
        assert(policy.state == EP5_STOCK && policy.reason == EP5_REASON_UPDATE_ENTRY);
        assert(!policy.addons && !ep5_boot_policy_addons(&policy));
        assert(!ep5_boot_policy_step(&policy, EP5_VALIDATE));
        /* The update entry can never be re-armed for add-ons in this boot. */
        assert(!ep5_boot_policy_rearm(&policy));
        assert(policy.state == EP5_STOCK && policy.reason == EP5_REASON_UPDATE_ENTRY);
        assert(!ep5_boot_policy_test_once(&policy));
    } else if (!strcmp(test, "watchdog")) {
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_WATCHDOG, 3) == 0);
        assert(policy.state == EP5_STOCK && policy.reason == EP5_REASON_WATCHDOG_HOLD);
        assert(!policy.addons && !ep5_boot_policy_rearm(&policy));
        assert(policy.reason == EP5_REASON_WATCHDOG_HOLD && policy.state == EP5_STOCK);
    } else if (!strcmp(test, "unknown_reset")) {
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_UNKNOWN, 3) == 0);
        assert(policy.state == EP5_STOCK && policy.reason == EP5_REASON_RESET_UNKNOWN);
        assert(!ep5_boot_policy_rearm(&policy));
    } else if (!strcmp(test, "abort_limit")) {
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 3) == 1);
        for (unsigned attempt = 1; attempt <= 3; ++attempt) {
            ep5_boot_policy_fail(&policy, EP5_REASON_CORE);
            assert(policy.state == EP5_STOCK && policy.reason == EP5_REASON_CORE);
            assert(!policy.addons && policy.abnormal == attempt);
            if (attempt < 3) {
                assert(ep5_boot_policy_rearm(&policy) == 1);
                assert(policy.state == EP5_UPDATE_CHECK && policy.addons);
                /* The streak survives a re-arm; the test payload does not. */
                assert(policy.abnormal == attempt && !policy.test_consumed);
            }
        }
        assert(!ep5_boot_policy_rearm(&policy));
        assert(policy.reason == EP5_REASON_ABORT_LIMIT && policy.state == EP5_STOCK);
        assert(!policy.addons && policy.abnormal == 3);
        /* Breaker open for the rest of the session, even after a cold re-run. */
        assert(!ep5_boot_policy_rearm(&policy));
        assert(policy.reason == EP5_REASON_ABORT_LIMIT);
    } else if (!strcmp(test, "healthy_resets")) {
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 2) == 1);
        ep5_boot_policy_fail(&policy, EP5_REASON_ASSET);
        assert(policy.abnormal == 1 && ep5_boot_policy_rearm(&policy) == 1);
        ep5_boot_policy_fail(&policy, EP5_REASON_ASSET);
        assert(!ep5_boot_policy_rearm(&policy));
        assert(policy.reason == EP5_REASON_ABORT_LIMIT);
        /* A fresh boot that completes RUN clears the streak deterministically. */
        to_run(2);
        assert(policy.abnormal == 0 && policy.state == EP5_RUN);
        ep5_boot_policy_fail(&policy, EP5_REASON_MODULE);
        assert(policy.abnormal == 1 && ep5_boot_policy_rearm(&policy) == 1);
    } else if (!strcmp(test, "test_once")) {
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 3) == 1);
        assert(ep5_boot_policy_test_once(&policy) == 0);
        ep5_boot_policy_media(&policy, 1);
        assert(ep5_boot_policy_test_once(&policy) == 1);
        assert(ep5_boot_policy_test_once(&policy) == 0);
        /* Failure plus a successful re-arm must not re-run the test payload. */
        ep5_boot_policy_fail(&policy, EP5_REASON_MODULE);
        assert(ep5_boot_policy_rearm(&policy) == 1);
        assert(ep5_boot_policy_test_once(&policy) == 0);
        /* The same mount epoch does not re-arm it either. */
        ep5_boot_policy_media(&policy, 1);
        assert(ep5_boot_policy_test_once(&policy) == 0);
        /* A new mount is a new operator decision. */
        ep5_boot_policy_media(&policy, 2);
        assert(ep5_boot_policy_test_once(&policy) == 1);
        assert(policy.test_consumed == 1 && policy.epoch == 2);
        ep5_boot_policy_media(&policy, 0);
        assert(policy.epoch == 2);
    } else if (!strcmp(test, "failure_reason_map")) {
        /* Every startup failure keeps its own reason; a card read/close/tell
         * error must not look like a bad core image. */
        assert(ep5_boot_reason_for(EP5_BOOT_NO_ERROR) == EP5_REASON_NONE);
        assert(ep5_boot_reason_for(EP5_BOOT_MANIFEST) == EP5_REASON_MANIFEST);
        assert(ep5_boot_reason_for(EP5_BOOT_IO) == EP5_REASON_IO);
        assert(ep5_boot_reason_for(EP5_BOOT_ASSET) == EP5_REASON_ASSET);
        assert(ep5_boot_reason_for(EP5_BOOT_SPACE) == EP5_REASON_SPACE);
        assert(ep5_boot_reason_for(EP5_BOOT_CONFIG) == EP5_REASON_CONFIG);
        assert(ep5_boot_reason_for(EP5_BOOT_MODULE) == EP5_REASON_MODULE);
        assert(ep5_boot_reason_for(EP5_BOOT_UNSUPPORTED) == EP5_REASON_UNSUPPORTED);
        assert(ep5_boot_reason_for(EP5_BOOT_UNHEALTHY) == EP5_REASON_HEALTH);
        assert(EP5_REASON_IO != EP5_REASON_CORE && EP5_REASON_IO != EP5_REASON_NONE);
        /* Out-of-range codes fall back to the generic core reason. */
        assert(ep5_boot_reason_for(EP5_BOOT_UNHEALTHY + 1u) == EP5_REASON_CORE);
        assert(ep5_boot_reason_for(0xffffffffu) == EP5_REASON_CORE);
        /* The reason survives in the record exactly as reported. */
        assert(ep5_boot_policy_begin(&policy, EP5_ENTRY_NORMAL, EP5_RESET_COLD, 3) == 1);
        ep5_boot_policy_fail(&policy, ep5_boot_reason_for(EP5_BOOT_IO));
        assert(policy.state == EP5_STOCK && policy.reason == EP5_REASON_IO);
        assert(policy.abnormal == 1 && !policy.addons);
    } else if (!strcmp(test, "test_module_name")) {
        assert(!strcmp(EP5_BOOT_TEST_MODULE, "TEST.E5P"));
        /* The frozen 8.3 startup grammar accepts the one-shot module name. */
        assert(strlen(EP5_BOOT_TEST_MODULE) == 8 && strlen(EP5_BOOT_TEST_MODULE) >= 5 &&
               strlen(EP5_BOOT_TEST_MODULE) <= 12);
        assert(EP5_BOOT_TEST_MODULE[4] == '.');
    } else return 2;

    puts(test);
    return 0;
}

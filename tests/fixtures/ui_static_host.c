/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host cases for the W11 static UI entry (firmware/core/ui_static.c).
 *
 * The target entry uses two absolute linker-script symbols and the real
 * `ep5_plugin_start`. Off target this fixture supplies an equivalent 4,080-byte
 * BSS span and a recording stand-in for the module entry, so the two things the
 * stub owns - clear the module BSS once per boot, then hand off unchanged - can
 * be observed directly. No camera, no module and no ISP path is executed.
 */
#include <stdio.h>
#include <string.h>

#include "ui_static.h"

/* EP5_UI_HOST_TEST wires these two names to the host span in ui_static.c. */
uint8_t ep5_ui_host_bss[EP5_UI_HOST_BSS_BYTES];

static int start_calls, stop_calls;
static int bss_at_start_all_zero, guard_at_start;
static int start_result = EP5_CORE_UNSUPPORTED;

int ep5_plugin_start(const struct ep5_plugin_env *env, const void *configuration)
{
    const uint8_t *p = ep5_ui_host_bss;
    size_t i;
    (void)env;
    (void)configuration;
    ++start_calls;
    bss_at_start_all_zero = 1;
    for (i = 0; i < sizeof ep5_ui_host_bss; ++i)
        if (p[i]) bss_at_start_all_zero = 0;
    guard_at_start = (int)ep5_ui_boot_guard;
    return start_result;
}

int ep5_plugin_stop(const struct ep5_plugin_env *env)
{
    (void)env;
    ++stop_calls;
    return EP5_CORE_OK;
}

static void fresh_boot(void)
{
    /* A new boot: the stock boot copy reloads the erased image tail and the
     * zero-initialized .data guard. */
    memset(ep5_ui_host_bss, 0xFF, sizeof ep5_ui_host_bss);
    ep5_ui_boot_guard = 0;
    start_calls = stop_calls = 0;
    bss_at_start_all_zero = -1;
    guard_at_start = -1;
    start_result = EP5_CORE_UNSUPPORTED;
}

static int check(int condition, const char *message)
{
    if (!condition) {
        fprintf(stderr, "FAIL %s\n", message);
        return 1;
    }
    return 0;
}

int main(int argc, char **argv)
{
    const char *test;
    size_t i;
    int failures = 0;

    if (argc != 2) {
        fprintf(stderr, "usage: %s <case>\n", argv[0]);
        return 2;
    }
    test = argv[1];
    fresh_boot();

    failures += check(ep5_ui_boot_guard == 0, "the guard starts at 0 in the image");
    failures += check(ep5_ui_static_bss_bytes() == EP5_UI_HOST_BSS_BYTES,
                      "the stub reports the full 4,080-byte BSS span");

    if (!strcmp(test, "clear_zeroes_the_whole_bss")) {
        ep5_ui_static_clear();
        for (i = 0; i < sizeof ep5_ui_host_bss; ++i)
            failures += check(ep5_ui_host_bss[i] == 0, "every BSS byte is cleared");
        failures += check(ep5_ui_boot_guard == EP5_UI_CLEARED_GUARD, "the guard latches");
        failures += check(start_calls == 0, "the clear alone never starts the module");
    } else if (!strcmp(test, "clear_is_idempotent_inside_one_boot")) {
        ep5_ui_static_clear();
        /* Live service state: a second clear must not wipe it. */
        memset(ep5_ui_host_bss, 0x5A, sizeof ep5_ui_host_bss);
        ep5_ui_static_clear();
        for (i = 0; i < sizeof ep5_ui_host_bss; ++i)
            failures += check(ep5_ui_host_bss[i] == 0x5A, "a repeated clear is a no-op");
        failures += check(ep5_ui_boot_guard == EP5_UI_CLEARED_GUARD, "the guard stays latched");
    } else if (!strcmp(test, "entry_clears_before_the_module_starts")) {
        int result = ep5_ui_static_entry(NULL, NULL);
        failures += check(start_calls == 1, "the entry calls the module start once");
        failures += check(bss_at_start_all_zero == 1, "the module start sees a cleared BSS");
        failures += check(guard_at_start == (int)EP5_UI_CLEARED_GUARD,
                          "the module start sees the latched guard");
        failures += check(result == EP5_CORE_UNSUPPORTED,
                          "a v1-only core stays unsupported, never an error");
    } else if (!strcmp(test, "guard_reloads_on_the_next_boot")) {
        ep5_ui_static_entry(NULL, NULL);
        /* Next boot: image tail erased again, guard back to 0. */
        memset(ep5_ui_host_bss, 0xFF, sizeof ep5_ui_host_bss);
        ep5_ui_boot_guard = 0;
        start_calls = 0;
        bss_at_start_all_zero = -1;
        ep5_ui_static_entry(NULL, NULL);
        failures += check(bss_at_start_all_zero == 1, "the next boot clears BSS again");
        failures += check(start_calls == 1, "the next boot starts the module once");
    } else if (!strcmp(test, "stop_stays_a_thin_forward")) {
        failures += check(ep5_ui_static_stop(NULL) == EP5_CORE_OK, "the stop forwards its result");
        failures += check(stop_calls == 1, "the stop is forwarded exactly once");
        failures += check(start_calls == 0, "a stop alone never starts the module");
    } else {
        fprintf(stderr, "unknown case %s\n", test);
        return 2;
    }
    if (failures) return 1;
    printf("%s\n", test);
    return 0;
}

/* SPDX-License-Identifier: GPL-3.0-or-later
 * W11: static entry for the W9 camera-UI module in the delivered MAIN overlay.
 *
 * The UI is normally an independent E5P1 package whose loader clears BSS,
 * applies 139 relocations and hands the module an arena address. Placed
 * statically at `EP5_UI_BASE` (the W10 safe region) it has no loader, so this
 * stub owns exactly the two things the loader used to do:
 *
 *   1. clear the module BSS once per boot - the delivered image leaves that
 *      tail erased (0xFF, what the stock boot copy writes there);
 *   2. hand caller-supplied env/configuration to `ep5_plugin_start`.
 *
 * Everything else is unchanged: the same objects, the same service, the same
 * `EP5_CAP_CAMERA_UI_V2` capability gate. A core that still advertises only ABI
 * v1 makes `ep5_plugin_start` return `EP5_CORE_UNSUPPORTED` and the stock menu
 * keeps running.
 *
 * The guard word lives in `.data`, not `.bss`: the stock boot copy reloads it
 * from the image on every boot, so the clear runs once per boot and a repeated
 * call inside one boot is a no-op instead of wiping live service state.
 *
 * No camera was executed to produce this file; the entry contract is proven by
 * the host fixture (tests/fixtures/ui_static_host.c, EP5_UI_HOST_TEST) and the
 * build assertions in tools/build_ui_static.py. */
#include "ui_static.h"
#include "native_api.h"
#include "../../plugins/ui/ui_plugin.h"

#ifdef EP5_UI_HOST_TEST
/* Host fixture: the linker-script symbols below only exist on the target, so
 * the fixture owns an equivalent 4,080-byte BSS span with the same semantics. */
#define __ep5_ui_bss_start ep5_ui_host_bss
#define __ep5_ui_memory_end (ep5_ui_host_bss+EP5_UI_HOST_BSS_BYTES)
#else
/* Defined by tools/build_ui_static.py's linker script as absolute addresses. */
extern uint8_t __ep5_ui_bss_start[], __ep5_ui_memory_end[];
#endif
extern int ep5_plugin_start(const struct ep5_plugin_env *, const void *);
extern int ep5_plugin_stop(const struct ep5_plugin_env *);

/* 0 in the delivered image; EP5_UI_CLEARED_GUARD after the one BSS clear. */
__attribute__((section(".ui_boot_guard"),used))
volatile uint32_t ep5_ui_boot_guard;

uint32_t ep5_ui_static_bss_bytes(void)
{
    return (uint32_t)((uintptr_t)__ep5_ui_memory_end-(uintptr_t)__ep5_ui_bss_start);
}

/* Idempotent inside one boot: the guard is reloaded by the stock boot copy. */
void ep5_ui_static_clear(void)
{
    if(ep5_ui_boot_guard==EP5_UI_CLEARED_GUARD)return;
    for(uint8_t *p=__ep5_ui_bss_start;p<__ep5_ui_memory_end;++p)*p=0;
    ep5_ui_boot_guard=EP5_UI_CLEARED_GUARD;
}

/* Static replacement for the E5P1 entry: clear, then the unchanged start. */
int ep5_ui_static_start(const struct ep5_plugin_env *env,const void *configuration)
{
    ep5_ui_static_clear();
    return ep5_plugin_start(env,configuration);
}

int ep5_ui_static_stop(const struct ep5_plugin_env *env)
{
    return ep5_plugin_stop(env);
}

/* Fixed entry: the linker script keeps `.text.entry` first, so this trampoline
 * sits exactly at EP5_UI_BASE and a caller never needs a relocation or a symbol
 * lookup to reach the module. */
__attribute__((section(".text.entry"),used))
int ep5_ui_static_entry(const struct ep5_plugin_env *env,const void *configuration)
{
    return ep5_ui_static_start(env,configuration);
}

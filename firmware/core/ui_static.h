/* SPDX-License-Identifier: GPL-3.0-or-later
 * W11 static UI entry surface (firmware/core/ui_static.c).
 *
 * The camera-UI module ships statically in the delivered MAIN overlay at
 * `EP5_UI_BASE`, so nothing clears its BSS and nothing relocates it. This header
 * declares the two entry points that replace the E5P1 loader and the guard word
 * that makes the clear once-per-boot. */
#ifndef EP5_CORE_UI_STATIC_H
#define EP5_CORE_UI_STATIC_H
#include "native_api.h"

/* Latched into `.data` after the one BSS clear of a boot ('SUI1'). */
#define EP5_UI_CLEARED_GUARD 0x31554953u

#ifdef EP5_UI_HOST_TEST
/* Host fixture (tests/fixtures/ui_static_host.c): same span, provided by the
 * fixture because the linker-script symbols only exist on the target. */
#define EP5_UI_HOST_BSS_BYTES 4080u
extern uint8_t ep5_ui_host_bss[EP5_UI_HOST_BSS_BYTES];
#endif

/* 0 in the delivered image; EP5_UI_CLEARED_GUARD after the one BSS clear. */
extern volatile uint32_t ep5_ui_boot_guard;

/* BSS span of the static module, 4,080 B on the target build. */
uint32_t ep5_ui_static_bss_bytes(void);
/* Zero the module BSS once per boot; a second call in one boot is a no-op. */
void ep5_ui_static_clear(void);
/* Clear, then the unchanged E5P1 module entry. */
int ep5_ui_static_start(const struct ep5_plugin_env *env, const void *configuration);
int ep5_ui_static_stop(const struct ep5_plugin_env *env);
/* Fixed address (= EP5_UI_BASE) so no caller needs a symbol lookup. */
int ep5_ui_static_entry(const struct ep5_plugin_env *env, const void *configuration);

#endif

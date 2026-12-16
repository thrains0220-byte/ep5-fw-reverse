/* SPDX-License-Identifier: GPL-3.0-or-later
 * W19 boot-chain meter, Stage1 / FILEFGND task only. See ui_stat.h.
 */
#include "ui_stat.h"
#include "ui_art_bank.h"
#include "native_api.h"

extern const struct ep5_boot_api ep5_boot_platform;

static const char stat_path[] = EP5_UI_STAT_PATH;
static const char stat_wb[] = "wb";

static char lines[EP5_UI_STAT_LINES][EP5_UI_STAT_LINE];
static uint8_t len[EP5_UI_STAT_LINES];
static uint8_t have, seq, ticks;
static uint32_t core_phase = 0xffu, ui_flags, ui_mount, ui_plugins;
static uint8_t ui_line, ui_dirty, bank_state;

static unsigned put_char(char *o, unsigned at, char c)
{
    if (at + 1u < EP5_UI_STAT_LINE) o[at++] = c;
    return at;
}
static unsigned put_hex(char *o, unsigned at, uint32_t v, unsigned digits)
{
    static const char h[] = "0123456789abcdef";
    for (unsigned i = 0; i < digits; ++i)
        at = put_char(o, at, h[(v >> ((digits - 1u - i) * 4u)) & 0xfu]);
    return at;
}
/* "<seq> <code> <f0> <f1> ..." ; every field is a 4-digit hex word except a
 * small value, which is printed in 2 digits. */
static void emit(unsigned slot, char code, const uint32_t *f, unsigned n)
{
    unsigned at = put_hex(lines[slot], 0, ++seq, 2);
    at = put_char(lines[slot], at, ' ');
    at = put_char(lines[slot], at, code);
    for (unsigned i = 0; i < n; ++i) {
        at = put_char(lines[slot], at, ' ');
        at = put_hex(lines[slot], at, f[i] & 0xffffu, 4u);
    }
    len[slot] = (uint8_t)put_char(lines[slot], at, '\n');
    have = (uint8_t)(have | (1u << slot));
}

void ep5_ui_stat_tick(const struct ep5_bootstrap *boot_ptr, uint32_t probed)
{
    struct ep5_art_bank_note note;
    uint32_t f[6];
    uint32_t phase = boot_ptr ? boot_ptr->phase : 0xffu;
    int ready = phase == EP5_CORE_RUNNING || phase == EP5_CORE_BAD ||
                phase == EP5_CORE_BAD_CLOSE;
    int dirty = 0;

    if (!probed) return;
    if (phase != core_phase) {
        core_phase = phase;
        f[0] = phase;
        f[1] = boot_ptr ? boot_ptr->file_bytes : 0u;
        f[2] = (boot_ptr && boot_ptr->crc == boot_ptr->expected_crc &&
                phase != EP5_CORE_BAD) ? 1u : 0u;
        f[3] = boot_ptr ? boot_ptr->entry : 0u;
        f[4] = boot_ptr ? boot_ptr->initialized : 0u;
        f[5] = boot_ptr ? boot_ptr->memory : 0u;
        emit(0, 'C', f, 6);
        dirty = 1;
    }
    if (ui_dirty) {
        f[0] = ui_flags; f[1] = ui_mount; f[2] = ui_plugins; f[3] = ticks;
        emit(1, 'U', f, 4);
        ui_dirty = 0;
        dirty = 1;
    }
    ep5_art_bank_note(&note);
    if (note.flags) {
        uint8_t state = (uint8_t)((note.flags << 4) | (note.used & 0x0fu));
        if (state != bank_state) {
            bank_state = state;
            f[0] = note.bank <= 7u ? note.bank : 0xffffu;
            f[1] = (note.flags & 1u) ? 1u : 0u;
            f[2] = note.used;
            f[3] = (note.flags & 2u) ? 1u : 0u;
            f[4] = (note.flags & 4u) ? 1u : 0u;
            emit(2, 'K', f, 5);
            dirty = 1;
        }
    }
    if (!ready || !dirty) return;
    {
        void *file = ep5_boot_platform.open(stat_path, stat_wb);
        if (!file) return;
        for (unsigned i = 0; i < EP5_UI_STAT_LINES; ++i) {
            uint8_t sent = 0;
            if (!(have & (1u << i))) continue;
            while (sent < len[i]) {
                int32_t w = ep5_boot_platform.write(lines[i] + sent, 1, len[i] - sent, file);
                if (w <= 0) break;
                sent = (uint8_t)(sent + w);
            }
        }
        (void)ep5_boot_platform.close(file);
    }
}

void ep5_ui_stat_activation(unsigned flags, unsigned mount, unsigned plugins)
{
    if (ui_line && flags == ui_flags && mount == ui_mount && plugins == ui_plugins)
        return;
    ui_flags = flags;
    ui_mount = mount;
    ui_plugins = plugins;
    ui_line = 1;
    ui_dirty = 1;
}

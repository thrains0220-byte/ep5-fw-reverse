/* SPDX-License-Identifier: GPL-3.0-or-later
 * W19 boot-chain meter, Stage1 / FILEFGND task only. See ui_stat.h.
 * Ticket 07b replaces the retired K line with the CORE QLUT Q line. Compact
 * field storage replaces the old 144-byte text cache (no `_lines` array) so
 * Stage1 BSS has room for the thin QLUT consumer veneers.
 */
#include "ui_stat.h"
#include "native_api.h"
#include "qlut_loader.h"

extern const struct ep5_boot_api ep5_boot_platform;

static const char stat_path[] = EP5_UI_STAT_PATH;
static const char stat_wb[] = "wb";
static const char stat_codes[EP5_UI_STAT_LINES] = {'C', 'U', 'Q'};
static const uint8_t stat_counts[EP5_UI_STAT_LINES] = {6, 4, 6};
static uint16_t fields[EP5_UI_STAT_LINES][6];
static uint8_t line_seq[EP5_UI_STAT_LINES];
static uint8_t have, seq;
static uint32_t core_phase = 0xffu, q_generation = 0xffffffffu;
static uint32_t ui_flags, ui_mount, ui_plugins;
static uint8_t ui_line, ui_dirty;

static unsigned put_hex(char *o, unsigned at, uint32_t v, unsigned digits)
{
    static const char h[] = "0123456789abcdef";
    for (unsigned i = 0; i < digits; ++i)
        o[at++] = h[(v >> ((digits - 1u - i) * 4u)) & 0xfu];
    return at;
}

static void store_line(unsigned slot, const uint16_t *f)
{
    for (unsigned i = 0; i < stat_counts[slot]; ++i) fields[slot][i] = f[i];
    line_seq[slot] = ++seq;
    have |= (uint8_t)(1u << slot);
}

static __attribute__((noinline)) unsigned format_line(char *o, unsigned slot)
{
    unsigned at = put_hex(o, 0, line_seq[slot], 2);
    o[at++] = ' ';
    o[at++] = stat_codes[slot];
    for (unsigned i = 0; i < stat_counts[slot]; ++i) {
        o[at++] = ' ';
        at = put_hex(o, at, fields[slot][i], 4);
    }
    o[at++] = '\n';
    return at;
}

void ep5_ui_stat_tick(const struct ep5_bootstrap *boot_ptr, uint32_t probed)
{
    uint16_t f[6];
    uint32_t phase = boot_ptr ? boot_ptr->phase : 0xffu;
    int ready = phase == EP5_CORE_RUNNING || phase == EP5_CORE_BAD ||
                phase == EP5_CORE_BAD_CLOSE;
    int dirty = 0;

    if (!probed) return;
    if (phase != core_phase) {
        core_phase = phase;
        f[0] = (uint16_t)phase;
        f[1] = (uint16_t)(boot_ptr ? boot_ptr->file_bytes : 0u);
        f[2] = (uint16_t)((phase == EP5_CORE_RUNNING && ~boot_ptr->crc == boot_ptr->expected_crc) ? 1u : 0u);
        f[3] = (uint16_t)(boot_ptr ? boot_ptr->entry : 0u);
        f[4] = (uint16_t)(boot_ptr ? boot_ptr->initialized : 0u);
        f[5] = (uint16_t)(boot_ptr ? boot_ptr->memory : 0u);
        store_line(0, f);
        dirty = 1;
    }
    if (ui_dirty) {
        f[0] = (uint16_t)ui_flags;
        f[1] = (uint16_t)ui_mount;
        f[2] = (uint16_t)ui_plugins;
        f[3] = (uint16_t)(ui_flags >> 8);
        store_line(1, f);
        ui_dirty = 0;
        dirty = 1;
    }
    {
        uint32_t generation = *(volatile const uint32_t *)(uintptr_t)EP5_QLUT_BLOCK_GENERATION;
        if (generation != q_generation || !(have & 4u)) {
            uint32_t sequence = *(volatile const uint32_t *)(uintptr_t)EP5_QLUT_BLOCK_SEQUENCE;
            uint32_t active = *(volatile const uint32_t *)(uintptr_t)EP5_QLUT_BLOCK_ACTIVE;
            q_generation = generation;
            f[0] = (uint16_t)*(volatile const uint32_t *)(uintptr_t)EP5_QLUT_BLOCK_STATUS;
            f[1] = (uint16_t)*(volatile const uint32_t *)(uintptr_t)EP5_QLUT_BLOCK_CHOICE;
            f[2] = (uint16_t)(active ? 1u : 0u);
            f[3] = (uint16_t)*(volatile const uint32_t *)(uintptr_t)EP5_QLUT_BLOCK_SLOT;
            f[4] = (uint16_t)(sequence >> 16);
            f[5] = (uint16_t)sequence;
            store_line(2, f);
            dirty = 1;
        }
    }
    if (!ready || !dirty) return;
    {
        char line[EP5_UI_STAT_LINE];
        void *file = ep5_boot_platform.open(stat_path, stat_wb);
        if (!file) return;
        for (unsigned i = 0; i < EP5_UI_STAT_LINES; ++i) {
            uint8_t sent = 0;
            if (!(have & (1u << i))) continue;
            unsigned len = format_line(line, i);
            while (sent < len) {
                int32_t w = ep5_boot_platform.write(line + sent, 1, len - sent, file);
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

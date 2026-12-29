/* SPDX-License-Identifier: GPL-3.0-or-later
 * Ticket 06: independent EP5 style-page drawing blob in the UI safe-region tail.
 * Linked at EP5_SETUP_DRAW_ADDR (0x7e127e74), 396 B window; draws a compact
 * placeholder style list + current service state on the borrowed surface.
 * No file I/O, no allocation, no poking at stock screen state. */
#include "core/setup_state.h"
#include "lut_wheel_draw.h"

static void setup_copy(uint16_t *out, const char *src)
{
    unsigned i = 0;
    for (; i < 11u && src[i]; ++i) out[i] = (uint8_t)src[i];
    out[i] = 0;
}

__attribute__((section(".text.ep5_setup_draw")))
int ep5_setup_draw(const struct ep5_wheel_surface *surface)
{
    volatile struct ep5_setup_state *st = EP5_SETUP_STATE;
    static const char styles[4][6] = {"Stock", "Warm", "Mono", "Off"};
    static const char states[4][6] = {"Stock", "LUT", "Film", "Off"};
    if (!st->open || !surface || !surface->fill || !surface->text) return 0;
    uint16_t line[12];
    surface->fill(surface->ctx, 0, 0, surface->columns, surface->rows, 0x101418u);
    setup_copy(line, "EP5");
    surface->text(surface->ctx, 1, 0, line, 0xffffffu);
    for (unsigned i = 0; i < 4u; ++i) {
        unsigned y = 2u + i;
        int focus = st->cursor == i;
        if (focus) surface->fill(surface->ctx, 0, y, surface->columns, 1, 0x28506au);
        setup_copy(line, styles[i]);
        surface->text(surface->ctx, 1, y, line,
                      focus ? 0xffffffu : (st->choice == i ? 0x78e08fu : 0xd8dee6u));
    }
    setup_copy(line, states[st->state & 3u]);
    surface->text(surface->ctx, 1, 8, line, 0x9fb3c8u);
    return 1;
}

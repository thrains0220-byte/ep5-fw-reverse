/* Ticket 06 shared fixed-address Setup page state (UI safe-region tail cave).
 * The stock boot copy writes these image bytes into RAM; the image holds 0 so
 * Stage1 and the fixed-address draw blob share it without linker symbols. */
#ifndef EP5_CORE_SETUP_STATE_H
#define EP5_CORE_SETUP_STATE_H
#include <stdint.h>

#define EP5_SETUP_ITEM_ID 0x0fa1u
/* Stage1 callback/visibility targets:
 *   _ep5_setup_enter   (f12 record callback, Stage1 symbol)
 *   _ep5_setup_visible (visibility slot0 wrapper, Stage1 symbol) */
#define EP5_SETUP_STATE_ADDR 0x7e127e6cu
#define EP5_SETUP_DRAW_ADDR 0x7e127e74u
#define EP5_SETUP_DRAW_LIMIT 0x7e128000u
#define EP5_NATIVE_SETUP_VISIBLE_ADDR 0x7e66e7f4u
#define EP5_SETUP_DRAW_FIT_BYTES (EP5_SETUP_DRAW_LIMIT - EP5_SETUP_DRAW_ADDR)

struct ep5_setup_state {
    uint8_t open;    /* 1 while the independent EP5 style page owns the keys */
    uint8_t cursor;  /* 0..3 placeholder style focus */
    uint8_t choice;  /* 0..3 last selected placeholder */
    uint8_t state;   /* 0 stock, 1 LUT, 2 Film, 3 Off (from the UI service) */
};
#ifdef EP5_UI_HOST_TEST
extern struct ep5_setup_state ep5_setup_host_state;
#define EP5_SETUP_STATE (&ep5_setup_host_state)
#else
#define EP5_SETUP_STATE ((volatile struct ep5_setup_state *)(uintptr_t)EP5_SETUP_STATE_ADDR)
#endif
typedef char ep5_setup_state_fits_cave[(EP5_SETUP_STATE_ADDR + 4u <= EP5_SETUP_DRAW_ADDR) ? 1 : -1];
typedef char ep5_setup_code_fits_region[(EP5_SETUP_DRAW_LIMIT == 0x7e128000u) ? 1 : -1];
#endif

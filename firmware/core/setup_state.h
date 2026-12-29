/* Ticket 06 shared fixed-address Setup page state and native stock subpage
 * bindings. The stock boot copy writes these image bytes into RAM; the image
 * holds 0 so Stage1 and the fixed-address cave share them without linker
 * symbols. The page object is a real stock 0x7ed9b000 page object created by
 * stock factory 0x7eabe21a; no self-drawn surface page exists. */
#ifndef EP5_CORE_SETUP_STATE_H
#define EP5_CORE_SETUP_STATE_H
#include <stdint.h>

#define EP5_SETUP_ITEM_ID 0x0fa1u
#define EP5_SETUP_OPTION_IDS ((const uint16_t[]){0x0fa2u, 0x0fa3u, 0x0fa4u, 0x0fa5u})
#define EP5_SETUP_OPTION_COUNT 4u
#define EP5_SETUP_PAGE_ID 0x36u
#define EP5_SETUP_PAGE_VARIANT 0u

/* Cave fixed-address data (see tools/setup_menu_hook.py). */
#define EP5_SETUP_STATE_ADDR 0x7e127e6cu
#define EP5_SETUP_VTABLE_ADDR 0x7e127dacu
#define EP5_SETUP_MENU_OBJECT_ADDR 0x7e127df4u
/* Stock 0x7ed9b000 page object layout. */
#define EP5_SETUP_OBJ_VTABLE 0x00u
#define EP5_SETUP_OBJ_PAGE 0x34u
#define EP5_SETUP_OBJ_COUNT 0x3cu
#define EP5_SETUP_OBJ_CURSOR 0x3eu
#define EP5_SETUP_OBJ_FLAGS 0x40u
#define EP5_SETUP_OBJ_ITEMS 0x44u
#define EP5_SETUP_OBJ_FIRST 0x48u
#define EP5_SETUP_OBJ_LAST 0x4au
#define EP5_SETUP_MENU_DEPTH 0x4cu
#define EP5_SETUP_MENU_SUBPAGE 0x58u
#define EP5_NATIVE_SETUP_VISIBLE_ADDR 0x7e66e7f4u

struct ep5_setup_state {
    uint8_t open;    /* 1 while the stock Setup subpage owns the key chain */
    uint8_t cursor;  /* 0..3 stock page cursor, synced on commit */
    uint8_t choice;  /* 0..3 last committed option (0..3) */
    uint8_t state;   /* 0 stock, 1 LUT, 2 Film, 3 Off */
};
#ifdef EP5_UI_HOST_TEST
extern struct ep5_setup_state ep5_setup_host_state;
#define EP5_SETUP_STATE (&ep5_setup_host_state)
#else
#define EP5_SETUP_STATE ((volatile struct ep5_setup_state *)(uintptr_t)EP5_SETUP_STATE_ADDR)
#endif
typedef char ep5_setup_state_fits_cave[(EP5_SETUP_STATE_ADDR + 4u == 0x7e127e70u) ? 1 : -1];
#endif

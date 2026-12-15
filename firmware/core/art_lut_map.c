/* SPDX-License-Identifier: GPL-3.0-or-later
 * W20 ART-entry -> LUT slot table.  The routes are compile-time constants so a
 * capture callback never reads the card or searches a language table.
 */
#include "art_lut_map.h"

static const struct ep5_art_lut_route routes[EP5_ART_LUT_SLOTS] = {
    /* 1: Pin Hole (settings 105 variants 1..3; packet modes 73/106/108) */
    {"LUT1", 69u, 602u, 73u, 106u, 105u, 1u, 1u, 6u, 0u},
    /* 2: Soft Focus (settings 101/113; packet mode 69) */
    {"LUT2", 68u, 598u, 69u, 0u, 101u, 1u, 2u, 2u, 0u},
    /* 3: Dramatic Tone (settings 109; packet modes 96/165) */
    {"LUT3", 62u, 583u, 96u, 165u, 109u, 1u, 3u, 12u, 0u},
};

const struct ep5_art_lut_route *ep5_art_lut_route(uint8_t slot)
{
    if (slot < 1u || slot > EP5_ART_LUT_SLOTS)
        return 0;
    return &routes[slot - 1u];
}

uint8_t ep5_art_lut_slot_for_entry(uint16_t entry_id)
{
    for (unsigned i = 0; i < EP5_ART_LUT_SLOTS; ++i)
        if (entry_id == routes[i].plain_id || entry_id == routes[i].icon_id)
            return routes[i].slot;
    return EP5_ART_LUT_NONE;
}

uint8_t ep5_art_lut_slot_for_mode(uint16_t art_filter)
{
    /* Keep this tiny enough for the 20,480 B CORE slot: the three first-party
     * carriers are constants, so no table load is needed on the capture path. */
    if (art_filter == 73u || art_filter == 106u || art_filter == 108u)
        return 1u;
    if (art_filter == 69u)
        return 2u;
    if (art_filter == 96u || art_filter == 165u)
        return 3u;
    return EP5_ART_LUT_NONE;
}

uint8_t ep5_art_lut_slot_for_picture(uint16_t picture_mode, uint8_t variant)
{
    if (picture_mode == 101u || picture_mode == 113u)
        return variant == 1u ? 2u : EP5_ART_LUT_NONE;
    if (picture_mode == 105u)
        return (variant >= 1u && variant <= 3u) ? 1u : EP5_ART_LUT_NONE;
    if (picture_mode == 109u)
        return variant == 1u ? 3u : EP5_ART_LUT_NONE;
    return EP5_ART_LUT_NONE;
}

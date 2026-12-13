/* SPDX-License-Identifier: GPL-3.0-or-later
 * Named stock-carrier policy for the photo path.
 *
 * Before W7 the capture gate compared `packet+6` against a bare 73, which made
 * "pinhole I" look like the product definition instead of one proven carrier.
 * The value is the same; what changes is that the accepted set, the reason and
 * the *unsupported* general path are now named here and pinned by tests.
 *
 * Proven today (offline REC/JPEG model, not camera): ordinary CPU0 REC_IMAGE,
 * ART carrier = pinhole I, full-size 4:3, JPEG type 1, processing stage 0.
 * Everything else must stay on the stock path. `EP5_PHOTO_GENERIC_JPEG` is a
 * status flag, not a promise: it stays 0 until the standard JPEG pre-encode
 * hook is proven. Do not flip it to make a menu look more capable.
 */
#ifndef EP5_PHOTO_MODE_H
#define EP5_PHOTO_MODE_H
#include <stdint.h>

/* ART packet `+6` selects the stock effect list. 73 is pinhole I, the carrier
 * whose neutral list (0x7e40cbb1 + 0x7e40115c) and 4608x3456 geometry are the
 * two facts the offline integration model actually executed. */
#define EP5_CARRIER_ART_FILTER 73u

enum ep5_photo_carrier {
    EP5_CARRIER_NONE = 0,          /* stock path, no plugin processing */
    EP5_CARRIER_ART_PINHOLE_I = 1  /* proven full-size 4:3 JPEG carrier */
};

/* Photo-mode support matrix, one row per mode the UI may display. */
#define EP5_PHOTO_MODE_ART_PINHOLE_I 1u
#define EP5_PHOTO_MODE_STANDARD_JPEG 2u /* REC without ART / neutral packet */
#define EP5_PHOTO_MODE_OTHER_ART 3u
#define EP5_PHOTO_MODE_RAW_ONLY 4u

/* 0 means: no proven pre-encode hook for a non-ART standard JPEG yet. The UI
 * shows the supported carrier and lists this as W8-blocked; it never claims
 * general support. Flip only with new disassembly + model evidence. */
#define EP5_PHOTO_GENERIC_JPEG 0u

static inline enum ep5_photo_carrier ep5_photo_carrier_for(uint16_t art_filter)
{
    return art_filter == EP5_CARRIER_ART_FILTER ? EP5_CARRIER_ART_PINHOLE_I
                                                : EP5_CARRIER_NONE;
}

static inline uint16_t ep5_photo_mode_of(uint16_t art_filter)
{
    /* No ART packet is a different path we have not hooked; any other ART
     * filter is an unproven carrier. */
    if (art_filter == 0u) return EP5_PHOTO_MODE_STANDARD_JPEG;
    return ep5_photo_carrier_for(art_filter) == EP5_CARRIER_ART_PINHOLE_I
               ? EP5_PHOTO_MODE_ART_PINHOLE_I
               : EP5_PHOTO_MODE_OTHER_ART;
}

static inline uint16_t ep5_photo_mode_supported(uint16_t mode)
{
    return mode == EP5_PHOTO_MODE_ART_PINHOLE_I;
}

#endif

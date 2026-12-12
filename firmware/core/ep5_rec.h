/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_CORE_NATIVE_REC_H
#define EP5_CORE_NATIVE_REC_H
#include "photo_core.h"

#define EP5_REC_PACKET 0x605f4510u
#define EP5_REC_QUEUE 0xb3u
#define EP5_REC_REPLY_CAPACITY 16u /* original B3 max message, not its normal 12B reply */
#define EP5_REC_IO_ERROR 0x9a06u
#define EP5_REC_SEND_ERROR 0x9a05u
enum ep5_rec_phase {
    EP5_REC_IDLE, EP5_REC_RESERVED, EP5_REC_WAITING, EP5_REC_READY,
    EP5_REC_ENCODING, EP5_REC_FAILED, EP5_REC_DRAINING
};
struct ep5_rec_bridge {
    /* Initialize once after the native channel is drained. Preserve this
     * counter across SD/card/core changes, even when a new core starts at 1. */
    uint32_t generation, wire_tag, token, status, phase;
    uintptr_t context;
    struct ep5_photo_core *core;
};

/* All calls are serialized by the native REC owner. The platform pins core
 * residency before begin until release. request must be the original 16B
 * stack request: ART's data queue borrows its pointer until the reply. */
int ep5_rec_begin(struct ep5_rec_bridge *, struct ep5_photo_core *, uintptr_t context,
                   uint8_t *request, size_t bytes, uint32_t width, uint32_t height);
/* Only native wrapper 0x7e3fca97's 0x9a05 proves no request was published.
 * Other errors retain the request, core, frame and native stack for draining. */
int ep5_rec_sent(struct ep5_rec_bridge *, uint32_t native_status);
/* received is the raw kernel byte count, before 0x7e131208 discards it.
 * Stale/short/overlong messages are consumed without completing this shot. */
int ep5_rec_reply(struct ep5_rec_bridge *, uintptr_t context, const uint8_t *, int32_t received);
/* READY means matched successful native completion, not CPU/cache ownership.
 * The backend must independently establish that ownership before processing. */
int ep5_rec_render(struct ep5_rec_bridge *, uintptr_t context, const struct ep5_frame_backend *);
/* Call only from the confirmed native image release/unsent/error cleanup.
 * Does not free native pixels; the original routine remains their owner. */
int ep5_rec_release(struct ep5_rec_bridge *, uintptr_t context);
int ep5_rec_terminal(const struct ep5_rec_bridge *, uintptr_t context);
#endif

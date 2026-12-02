/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Exercise the capture task in the existing MN103 CPU model. All addresses
 * below belong to lut_mn103_probe's synthetic memories. */
#include "film_shot.h"
#include "object_bytes.h"

enum scenario { CHANGE_CARD, CANCEL_SHUTTER, DENY_CLAIM, FAIL_SUBMIT, ART_REPLIES, ART_FAILURE, ART_DRAIN };
struct frame_owner {
    uint32_t token, scenario;
    unsigned claims, submits, discards;
};
extern void ep5_probe_done(void);

static void noop(void *ctx) { (void)ctx; }

static int claim(void *ctx, uint32_t token, struct ep5_image *out, unsigned *encoding)
{
    struct frame_owner *owner = ctx;
    ++owner->claims;
    if (token != owner->token || owner->scenario == DENY_CLAIM) return 0;
    *out = (struct ep5_image){(uint8_t *)0x12000010u, 12, 2, 2, 8};
    *encoding = *(volatile const uint32_t *)0x11000004u;
    return 1;
}

static int submit(void *ctx, uint32_t token, int result)
{
    struct frame_owner *owner = ctx;
    ++owner->submits;
    return token == owner->token && result == EP5_PHOTO_STYLED && owner->scenario != FAIL_SUBMIT;
}

static void discard(void *ctx, uint32_t token)
{
    struct frame_owner *owner = ctx;
    if (token == owner->token) ++owner->discards;
}

static int receive_art(struct ep5_capture_sequence *sequence, const struct ep5_capture_backend *backend,
                       const struct frame_owner *owner, const struct ep5_lut_preload *cache,
                       unsigned *ok)
{
    /* Little-endian native reply ABI from the REC/ART contract probe.
     * The stale tag has the same low 16 bits as this shot. */
    union { uint32_t words[4]; uint8_t bytes[16]; } request = {.words = {0xb3u, 1, 2, 0x605f4510u}};
    *ok &= !ep5_capture_art_tag_request(sequence, request.bytes, sizeof request.bytes);
    *ok &= request.words[1] == 1 && request.words[2] == 2;
    request.words[2] = 1;
    *ok &= ep5_capture_art_tag_request(sequence, request.bytes, sizeof request.bytes);
    *ok &= request.words[0] == 0xb3u && request.words[2] == 1 && request.words[3] == 0x605f4510u;
    *ok &= request.words[1] == (owner->token | 0x80000000u);
    union { uint32_t words[3]; uint8_t bytes[12]; } reply = {.words = {0, 1, 0x605f4510u}};
    *ok &= ep5_capture_art_reply(sequence, reply.bytes, sizeof reply.bytes, backend, 0, 0, 0)
        == EP5_CAPTURE_IGNORED;
    reply.words[1] = request.words[1] ^ 0x10000u;
    *ok &= ep5_capture_art_reply(sequence, reply.bytes, sizeof reply.bytes, backend, 0, 0, 0)
        == EP5_CAPTURE_IGNORED;
    reply.words[1] = request.words[1];
    *ok &= ep5_capture_art_reply(sequence, reply.bytes, 11, backend, 0, 0, 0)
        == EP5_CAPTURE_IGNORED;
    reply.words[2] += 4;
    *ok &= ep5_capture_art_reply(sequence, reply.bytes, sizeof reply.bytes, backend, 0, 0, 0)
        == EP5_CAPTURE_IGNORED;
    *ok &= owner->claims == 0 && cache->pinned && cache->shot == owner->token;
    reply.words[0] = owner->scenario == ART_FAILURE ? 0x9a08u : 0;
    reply.words[2] = 0x605f4510u;
    const int result = ep5_capture_art_reply(sequence, reply.bytes, sizeof reply.bytes, backend, 0, 0, 0);
    *ok &= ep5_capture_art_reply(sequence, reply.bytes, sizeof reply.bytes, backend, 0, 0, 0)
        == EP5_CAPTURE_IGNORED;
    return result;
}

struct queued_reply {
    uint32_t words[3];
    unsigned reads;
};

static int receive_truncated(void *ctx, uint8_t *out, uint32_t timeout)
{
    struct queued_reply *queue = ctx;
    ++queue->reads;
    if (timeout != 1000) return -1;
    ep5_copy_bytes(out, queue->words, 11);
    return 11;
}

static int drain_art(struct ep5_capture_sequence *sequence, const struct ep5_capture_backend *backend,
                     const struct frame_owner *owner, const struct ep5_lut_preload *cache, unsigned *ok)
{
    struct queued_reply queue = {{0, owner->token | 0x80000000u, 0x605f4510u}, 0};
    uint8_t reply[12] = {0};
    const int result = ep5_capture_art_wait(sequence, reply, receive_truncated, &queue, 1000, 2);
    *ok &= result == EP5_ART_WAIT_UNCONFIRMED && queue.reads == 2;
    *ok &= !cache->pinned && !cache->shot;
    *ok &= !ep5_capture_begin(sequence, 0, 2, 2, 0, 0);
    *ok &= !ep5_capture_art_drain(sequence, reply, 11);
    ep5_copy_bytes(reply, queue.words, sizeof reply);
    *ok &= ep5_capture_art_reply(sequence, reply, sizeof reply, backend, 0, 0, 0) == EP5_CAPTURE_IGNORED;
    *ok &= ep5_capture_art_drain(sequence, reply, sizeof reply) == 1;
    *ok &= !ep5_capture_art_drain(sequence, reply, sizeof reply);
    const uint32_t next = ep5_capture_begin(sequence, 0, 2, 2, 0, 0);
    *ok &= next == owner->token + 1 && ep5_capture_cancel_pending(sequence, next);
    return result;
}

__attribute__((section(".text.probe")))
void ep5_probe(void)
{
    const uint16_t *black = (const uint16_t *)0x13000000u;
    struct frame_owner owner = {.scenario = *(volatile const uint32_t *)0x11000000u};
    struct ep5_camera_choice choice;
    ep5_zero_bytes(&choice, sizeof choice);
    choice.mount = 5;
    choice.bank = 2;
    choice.revision = 21;
    choice.look = (struct ep5_lut_menu_capture){
        .picture_mode = 101, .variant = 1, .amount_q8 = 256, .number = 1, .look_crc = 3};
    struct ep5_shot_recipe recipe;
    ep5_zero_bytes(&recipe, sizeof recipe);
    recipe.mount = choice.mount;
    recipe.bank = choice.bank;
    recipe.revision = choice.revision;
    recipe.medium = 6;
    recipe.look = choice.look;
    struct ep5_lut_preload cache;
    ep5_zero_bytes(&cache, sizeof cache);
    cache.sync = (struct ep5_lut_preload_sync){0, noop, noop};
    cache.medium = recipe.medium;
    cache.published = (struct ep5_look_selection){black, 256, 1, 3, EP5_LUT_VALUES};
    cache.desired = choice.look;
    struct ep5_capture_sequence sequence;
    ep5_zero_bytes(&sequence, sizeof sequence);
    struct ep5_capture_backend backend = {&owner, claim, submit, discard};
    owner.token = ep5_capture_begin(&sequence, &cache, 2, 2, &recipe, &choice);
    unsigned ok = owner.token && cache.pinned == black;
    ep5_lut_preload_media(&cache, 7);
    if (owner.scenario == CANCEL_SHUTTER)
        ok &= ep5_capture_cancel_pending(&sequence, owner.token) == 1;
    int result;
    if (owner.scenario == ART_DRAIN)
        result = drain_art(&sequence, &backend, &owner, &cache, &ok);
    else if (owner.scenario >= ART_REPLIES)
        result = receive_art(&sequence, &backend, &owner, &cache, &ok);
    else
        result = ep5_capture_ready(&sequence, owner.token, &backend, 0, 0, 0);
    ok &= ep5_capture_ready(&sequence, owner.token, &backend, 0, 0, 0) == EP5_CAPTURE_IGNORED;
    ok &= !cache.pinned && !cache.shot;
    /* Return the actual outcomes to the host's independent oracle. */
    *(volatile uint32_t *)0x1100001cu = (ok << 24) | (owner.claims << 20) |
        (owner.submits << 16) | (owner.discards << 12) | ((uint32_t)result & 0xffu);
    ep5_probe_done();
}

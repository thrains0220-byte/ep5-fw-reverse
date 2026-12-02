/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "film_shot.h"
#include "film_fx_preset.h"
#include "object_bytes.h"

int ep5_shot_prepare(struct ep5_shot_recipe *recipe, const struct ep5_camera_choice *choice,
                     const struct ep5_look_io *io, uint32_t medium, uint32_t grain_seed)
{
    if (!recipe) return -1;
    recipe->medium = 0;
    if (!choice || !choice->mount || !choice->revision || !medium ||
        !choice->bank || choice->bank > EP5_LUT_BANK_COUNT) return -1;
    recipe->look = choice->look;
    recipe->mount = choice->mount;
    recipe->bank = choice->bank;
    recipe->revision = choice->revision;
    recipe->medium = medium;
    if (!io) return ep5_film_fx_preset(NULL, 0, &choice->look, grain_seed, &recipe->fx);
    return ep5_film_fx_preset_load(io, &choice->look, grain_seed, &recipe->fx);
}

static int recipe_matches(const struct ep5_shot_recipe *recipe, const struct ep5_camera_choice *current)
{
    if (!recipe || !current || !recipe->medium) return 0;
    const struct ep5_lut_menu_capture *a = &recipe->look, *b = &current->look;
    return current->mount == recipe->mount && current->bank == recipe->bank && current->revision == recipe->revision &&
        a->picture_mode == b->picture_mode && a->variant == b->variant && a->number == b->number &&
        a->look_crc == b->look_crc && a->amount_q8 == b->amount_q8;
}

static void make_style(struct ep5_photo_style *style, struct ep5_wheel_edit *wheel,
                       const struct ep5_shot_recipe *recipe, const struct ep5_camera_choice *current)
{
    const struct ep5_lut_menu_capture *b = &current->look;
    style->medium = recipe->medium;
    style->choice = *b;
    ep5_copy_bytes(&style->fx, &recipe->fx, sizeof style->fx);
    style->wheel = NULL;
    style->wheel_medium = recipe->medium;
    if (current->has_wheel) {
        wheel->picture_mode = b->picture_mode;
        wheel->variant = b->variant;
        wheel->number = b->number;
        wheel->look_crc = b->look_crc;
        ep5_copy_bytes(&wheel->values, &current->wheel, sizeof wheel->values);
        style->wheel = wheel;
    }
}

int ep5_shot_develop(struct ep5_lut_preload *loader, uint32_t shot,
                     const struct ep5_shot_recipe *recipe, const struct ep5_camera_choice *current,
                     const struct ep5_image *image, unsigned encoding,
                     const struct ep5_photo_workspace *work,
                     int (*progress)(void *, uint32_t, uint32_t), void *context)
{
    struct ep5_photo_style style;
    struct ep5_wheel_edit wheel;
    if (!loader || !shot || !ep5_image_valid(image) || !ep5_film_layout(encoding))
        return EP5_PHOTO_INVALID;
    if (!recipe_matches(recipe, current)) return EP5_PHOTO_STOCK;
    make_style(&style, &wheel, recipe, current);
    return ep5_photo_render(loader, shot, &style, image, encoding, work, progress, context);
}

enum capture_phase { CAPTURE_IDLE, CAPTURE_WAITING, CAPTURE_PROCESSING, CAPTURE_DRAINING };

uint32_t ep5_capture_begin(struct ep5_capture_sequence *sequence, struct ep5_lut_preload *loader,
                           uint32_t width, uint32_t height,
                           const struct ep5_shot_recipe *recipe, const struct ep5_camera_choice *choice)
{
    if (!sequence || sequence->phase != CAPTURE_IDLE || sequence->last == UINT32_MAX ||
        !width || (width & 1u) || !height) return 0;
    sequence->width = width;
    sequence->height = height;
    ++sequence->last;
    if (loader && recipe_matches(recipe, choice) && choice->look.amount_q8 &&
        ep5_lut_preload_acquire(loader, recipe->medium, sequence->last, &choice->look, &sequence->look)) {
        sequence->owner = loader;
        make_style(&sequence->style, &sequence->wheel, recipe, choice);
    }
    sequence->phase = CAPTURE_WAITING;
    return sequence->last;
}

static int awaiting(const struct ep5_capture_sequence *sequence, uint32_t token)
{
    return sequence && token && sequence->phase == CAPTURE_WAITING && sequence->last == token;
}

static void release_table(struct ep5_capture_sequence *sequence)
{
    if (sequence->owner) {
        /* This sequence owns the sole pin until its matching completion or cancellation. */
        ep5_lut_preload_release(sequence->owner, sequence->last);
        sequence->owner = NULL;
    }
}

int ep5_capture_cancel_pending(struct ep5_capture_sequence *sequence, uint32_t token)
{
    if (!awaiting(sequence, token)) return 0;
    release_table(sequence);
    sequence->phase = CAPTURE_IDLE;
    return 1;
}

int ep5_capture_ready(struct ep5_capture_sequence *sequence, uint32_t token,
                      const struct ep5_capture_backend *backend,
                      const struct ep5_photo_workspace *work,
                      int (*progress)(void *, uint32_t, uint32_t), void *context)
{
    if (!awaiting(sequence, token)) return EP5_CAPTURE_IGNORED;
    /* Consume the notification before calling any platform function. */
    sequence->phase = CAPTURE_PROCESSING;
    int result = EP5_CAPTURE_BYPASS;
    struct ep5_image frame = {0};
    unsigned encoding = 0;
    if (backend && backend->claim && backend->submit && backend->discard &&
        backend->claim(backend->context, token, &frame, &encoding) == 1) {
        result = EP5_PHOTO_INVALID;
        if (frame.width == sequence->width && frame.height == sequence->height && ep5_image_valid(&frame)) {
            result = EP5_PHOTO_STOCK;
            if (sequence->owner && ep5_film_layout(encoding))
                result = ep5_photo_render_pinned(&sequence->look, &sequence->style, &frame, encoding,
                                                 work, progress, context);
        }
        if (result == EP5_PHOTO_STYLED || result == EP5_PHOTO_STOCK) {
            if (backend->submit(backend->context, token, result) != 1) result = EP5_PHOTO_DISCARD;
        }
        if (result < 0) backend->discard(backend->context, token);
    }
    release_table(sequence);
    sequence->phase = CAPTURE_IDLE;
    return result;
}

static uint32_t art_word(const uint8_t *bytes)
{
    return (uint32_t)bytes[0] | (uint32_t)bytes[1] << 8 |
           (uint32_t)bytes[2] << 16 | (uint32_t)bytes[3] << 24;
}

#define ART_CAPTURE_TAG_BIT 0x80000000u
#define ART_STILL_PACKET 0x605f4510u

static int art_reply_matches(const struct ep5_capture_sequence *sequence, const uint8_t *reply,
                             size_t bytes)
{
    return sequence && sequence->last && sequence->last < ART_CAPTURE_TAG_BIT && reply &&
           bytes == 12 && art_word(reply + 4) == (sequence->last | ART_CAPTURE_TAG_BIT) &&
           art_word(reply + 8) == ART_STILL_PACKET;
}

int ep5_capture_art_tag_request(const struct ep5_capture_sequence *sequence, uint8_t *request,
                                size_t bytes)
{
    if (!sequence || !awaiting(sequence, sequence->last) || sequence->last >= ART_CAPTURE_TAG_BIT ||
        !request || bytes != 16 || art_word(request) != 0xb3u ||
        art_word(request + 4) != 1 || art_word(request + 8) != 1 ||
        art_word(request + 12) != ART_STILL_PACKET)
        return 0;
    const uint32_t tag = sequence->last | ART_CAPTURE_TAG_BIT;
    for (unsigned i = 0; i < 4; ++i)
        request[4 + i] = (uint8_t)(tag >> (8 * i));
    return 1;
}

int ep5_capture_art_wait(struct ep5_capture_sequence *sequence, uint8_t reply[12],
                         int (*receive)(void *, uint8_t *, uint32_t), void *context,
                         uint32_t timeout, unsigned max_reads)
{
    if (!sequence || !awaiting(sequence, sequence->last) || sequence->last >= ART_CAPTURE_TAG_BIT ||
        !reply || !receive || !timeout || timeout == UINT32_MAX || !max_reads)
        return EP5_ART_WAIT_INVALID;
    for (unsigned attempt = 0; attempt < max_reads; ++attempt) {
        const int received = receive(context, reply, timeout);
        if (received < 0) break;
        if (art_reply_matches(sequence, reply, (size_t)received)) return EP5_ART_WAIT_MATCHED;
    }
    sequence->phase = CAPTURE_DRAINING;
    release_table(sequence);
    return EP5_ART_WAIT_UNCONFIRMED;
}

int ep5_capture_art_drain(struct ep5_capture_sequence *sequence, const uint8_t *reply, size_t bytes)
{
    if (!sequence || sequence->phase != CAPTURE_DRAINING || !art_reply_matches(sequence, reply, bytes))
        return 0;
    sequence->phase = CAPTURE_IDLE;
    return 1;
}

int ep5_capture_art_reply(struct ep5_capture_sequence *sequence, const uint8_t *reply, size_t bytes,
                          const struct ep5_capture_backend *backend,
                          const struct ep5_photo_workspace *work,
                          int (*progress)(void *, uint32_t, uint32_t), void *context)
{
    if (!art_reply_matches(sequence, reply, bytes) || !awaiting(sequence, sequence->last))
        return EP5_CAPTURE_IGNORED;
    const uint32_t token = sequence->last;
    if (reply[0] || reply[1]) {
        ep5_capture_cancel_pending(sequence, token);
        return EP5_CAPTURE_ART_FAILED;
    }
    return ep5_capture_ready(sequence, token, backend, work, progress, context);
}

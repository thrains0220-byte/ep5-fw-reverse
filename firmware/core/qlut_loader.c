/* SPDX-License-Identifier: GPL-3.0-or-later
 * Fixed 576-byte EP5QLUT1 parser, CRC32 and Q8/Q7 helpers. The target CORE
 * hot-swap controller follows the host-test guard below.
 */
#include "qlut_loader.h"

static uint16_t u16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | (uint16_t)((uint16_t)p[1] << 8));
}

static uint32_t u32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 |
           (uint32_t)p[3] << 24;
}

static int16_t i16(const uint8_t *p)
{
    return (int16_t)u16(p);
}

uint32_t ep5_qlut_crc32(const uint8_t *data, uint32_t bytes)
{
    uint32_t c = 0xffffffffu;
    for (uint32_t i = 0; i < bytes; ++i) {
        c ^= data[i];
        for (unsigned j = 0; j < 8u; ++j)
            c = (c >> 1) ^ ((0u - (c & 1u)) & 0xedb88320u);
    }
    return ~c;
}

static int utf8_continuation(uint8_t b)
{
    return (b & 0xc0u) == 0x80u;
}

/* Strict UTF-8 over the body before the first NUL; every byte after the first
 * NUL must be 0 and the body must be 1..14 bytes. */
static int valid_name(const uint8_t raw[EP5_QLUT_NAME_BYTES])
{
    unsigned end = 0;
    while (end < EP5_QLUT_NAME_BYTES && raw[end]) ++end;
    if (!end) return 0;
    for (unsigned i = end; i < EP5_QLUT_NAME_BYTES; ++i)
        if (raw[i]) return 0;
    unsigned i = 0;
    while (i < end) {
        uint8_t b0 = raw[i];
        unsigned need;
        if (b0 < 0x80u) {
            if (!b0) return 0;
            ++i;
            continue;
        } else if (b0 >= 0xc2u && b0 <= 0xdfu) need = 1;
        else if (b0 >= 0xe0u && b0 <= 0xefu) need = 2;
        else if (b0 >= 0xf0u && b0 <= 0xf4u) need = 3;
        else return 0;
        if (i + need >= end) return 0;
        uint8_t b1 = raw[i + 1];
        if (b0 == 0xe0u) { if (b1 < 0xa0u || b1 > 0xbfu) return 0; }
        else if (b0 == 0xedu) { if (b1 < 0x80u || b1 > 0x9fu) return 0; }
        else if (b0 == 0xf0u) { if (b1 < 0x90u || b1 > 0xbfu) return 0; }
        else if (b0 == 0xf4u) { if (b1 < 0x80u || b1 > 0x8fu) return 0; }
        else if (!utf8_continuation(b1)) return 0;
        for (unsigned k = 2; k <= need; ++k)
            if (!utf8_continuation(raw[i + k])) return 0;
        i += need + 1u;
    }
    return 1;
}

int ep5_qlut_validate(const uint8_t *raw, uint32_t bytes)
{
    static const uint8_t magic[8] = {'E','P','5','Q','L','U','T','1'};
    if (!raw || bytes != EP5_QLUT_BYTES) return EP5_QLUT_ERR_LENGTH;
    for (unsigned i = 0; i < 8u; ++i)
        if (raw[i] != magic[i]) return EP5_QLUT_ERR_MAGIC;
    if (u16(raw + 0x08) != 1u) return EP5_QLUT_ERR_VERSION;
    if (u16(raw + 0x0a) != EP5_QLUT_HEADER_BYTES ||
        u32(raw + 0x0c) != EP5_QLUT_BYTES) return EP5_QLUT_ERR_HEADER;
    if (u32(raw + EP5_QLUT_HEADER_CRC_OFFSET) !=
        ep5_qlut_crc32(raw, EP5_QLUT_HEADER_CRC_OFFSET)) return EP5_QLUT_ERR_HEADER_CRC;
    if (raw[0x11] != 0u || raw[0x12] != 1u || raw[0x13] != 0u ||
        raw[0x10] > EP5_QLUT_MAX_SLOT) return EP5_QLUT_ERR_FIELDS;
    if (!u32(raw + 0x14)) return EP5_QLUT_ERR_SEQUENCE;
    if (u32(raw + 0x18) !=
        ep5_qlut_crc32(raw + EP5_QLUT_PAYLOAD_OFFSET, EP5_QLUT_PAYLOAD_BYTES))
        return EP5_QLUT_ERR_PAYLOAD_CRC;
    for (unsigned r = 0; r < 3u; ++r) {
        int32_t sum = 0;
        for (unsigned c = 0; c < 3u; ++c)
            sum += i16(raw + EP5_QLUT_MATRIX_OFFSET + 2u * (3u * r + c));
        if (sum != 256) return EP5_QLUT_ERR_MATRIX;
    }
    if (!valid_name(raw + EP5_QLUT_NAME_OFFSET)) return EP5_QLUT_ERR_NAME;
    uint16_t previous = 0;
    for (unsigned i = 0; i < 256u; ++i) {
        uint16_t value = u16(raw + EP5_QLUT_TONE_OFFSET + 2u * i);
        if (value > 1023u || (i && value < previous)) return EP5_QLUT_ERR_TONE;
        previous = value;
    }
    if (previous != 1023u || u16(raw + EP5_QLUT_TONE_OFFSET) != 0u)
        return EP5_QLUT_ERR_TONE;
    return EP5_QLUT_OK;
}

int ep5_qlut_parse(const uint8_t *raw, uint32_t bytes, struct ep5_qlut_table *out)
{
    int result = ep5_qlut_validate(raw, bytes);
    if (result != EP5_QLUT_OK || !out) return result;
    for (unsigned i = 0; i < 256u; ++i)
        out->tone[i] = u16(raw + EP5_QLUT_TONE_OFFSET + 2u * i);
    for (unsigned i = 0; i < 9u; ++i)
        out->matrix[i] = i16(raw + EP5_QLUT_MATRIX_OFFSET + 2u * i);
    for (unsigned i = 0; i < EP5_QLUT_NAME_BYTES; ++i)
        out->name[i] = raw[EP5_QLUT_NAME_OFFSET + i];
    out->sequence = u32(raw + 0x14);
    out->slot = raw[0x10];
    return EP5_QLUT_OK;
}

void ep5_qlut_normalize_q7(const int32_t composed[9], int32_t packed[9])
{
    int32_t a[9];
    for (unsigned i = 0; i < 9u; ++i) a[i] = composed[i];
    a[1] &= ~1;
    a[0] = 128 - a[1] - a[2];
    if ((a[3] + a[5]) & 1) {
        a[3] &= ~1;
        a[5] &= ~1;
    }
    a[4] = 128 - a[3] - a[5];
    a[7] &= ~1;
    a[8] = 128 - a[6] - a[7];
    for (unsigned i = 0; i < 9u; ++i) packed[i] = a[i];
}

static int64_t floor_div256(int64_t value)
{
    return value >= 0 ? (value >> 8) : -(((-value) + 255) >> 8);
}

int ep5_qlut_compose_q8_q7(const int16_t base_q7[9], const int16_t table_q8[9],
                           int16_t composed[9], int16_t packed[9])
{
    if (!base_q7 || !table_q8 || !composed || !packed) return EP5_QLUT_ERR_BASE;
    for (unsigned r = 0; r < 3u; ++r) {
        int32_t base_sum = 0, table_sum = 0;
        for (unsigned c = 0; c < 3u; ++c) {
            base_sum += base_q7[3u * r + c];
            table_sum += table_q8[3u * r + c];
        }
        if (base_sum != 128) return EP5_QLUT_ERR_BASE;
        if (table_sum != 256) return EP5_QLUT_ERR_MATRIX;
    }
    int32_t middle[9];
    for (unsigned r = 0; r < 3u; ++r) {
        for (unsigned c = 0; c < 3u; ++c) {
            int64_t sum = 0;
            for (unsigned k = 0; k < 3u; ++k)
                sum += (int64_t)table_q8[3u * r + k] * (int64_t)base_q7[3u * k + c];
            int64_t value = floor_div256(sum);
            if (value < -32768 || value > 32767) return EP5_QLUT_ERR_MATRIX;
            composed[3u * r + c] = (int16_t)value;
            middle[3u * r + c] = (int32_t)value;
        }
    }
    int32_t normalized[9];
    ep5_qlut_normalize_q7(middle, normalized);
    for (unsigned i = 0; i < 9u; ++i) {
        if (normalized[i] < -32768 || normalized[i] > 32767) return EP5_QLUT_ERR_MATRIX;
        packed[i] = (int16_t)normalized[i];
    }
    return EP5_QLUT_OK;
}

#ifndef EP5_QLUT_HOST_TEST
#include "native_api.h"
#include "setup_state.h"

struct ep5_qlut_hook_block {
    uint32_t magic;
    uint32_t tone_hook;
    uint32_t matrix_hook;
    uint32_t tone_pointer;
    int16_t matrix_cache[9];
    uint16_t pad;
    uint32_t status;
    uint32_t choice;
    uint32_t slot;
    uint32_t sequence;
    uint32_t active;
    uint32_t generation;
    uint32_t reserved;
};

#define QLUT_HOOKS ((volatile struct ep5_qlut_hook_block *)(uintptr_t)EP5_QLUT_HOOK_BASE)
#define QLUT_MATRIX_CACHE ((volatile int16_t *)(uintptr_t)EP5_QLUT_MATRIX_CACHE)

__attribute__((section(".core_hooks"),used))
static struct ep5_qlut_hook_block qlut_hook_block = {
    EP5_QLUT_HOOK_MAGIC,
    (uint32_t)(uintptr_t)&ep5_qlut_tone_hook,
    (uint32_t)(uintptr_t)&ep5_qlut_matrix_hook,
    0,
    {273, -14, -3, -7, 266, -3, -7, -14, 277},
    0,
    EP5_QLUT_STATUS_STOCK, 0, 0xffffffffu, 0, 0, 0, 0
};

static const struct ep5_boot_api *qlut_boot;
static uint8_t qlut_raw[EP5_QLUT_BYTES] __attribute__((aligned(4)));
static uint32_t qlut_slot_sequence[EP5_QLUT_MAX_SLOT + 1u];
static uint8_t qlut_selected = 0xffu;
static uint8_t qlut_busy;
static uint8_t qlut_has_active;

static __attribute__((noinline)) void status_put(uint32_t status, uint32_t choice,
                       uint32_t slot, uint32_t sequence, uint32_t active)
{
    volatile struct ep5_qlut_hook_block *h = QLUT_HOOKS;
    h->tone_pointer = active ?
        (uint32_t)(uintptr_t)(qlut_raw + EP5_QLUT_TONE_OFFSET) : 0u;
    h->status = status;
    h->choice = choice;
    h->slot = slot;
    h->sequence = sequence;
    h->active = active;
    h->generation = h->generation + 1u;
}

static void matrix_cache_rom(void)
{
    volatile const int16_t *source = (volatile const int16_t *)(uintptr_t)0x7e456eecu;
    volatile int16_t *target = QLUT_MATRIX_CACHE;
    for (unsigned i = 0; i < 9u; ++i) target[i] = source[i];
}

static void matrix_cache_active(void)
{
    volatile int16_t *target = QLUT_MATRIX_CACHE;
    volatile const int16_t *source =
        (volatile const int16_t *)(qlut_raw + EP5_QLUT_MATRIX_OFFSET);
    for (unsigned i = 0; i < 9u; ++i) target[i] = source[i];
}

static void qlut_fail(uint32_t status, uint8_t choice)
{
    qlut_has_active = 0;
    matrix_cache_rom();
    status_put(status, choice, 0xffffffffu, 0, 0);
}

void ep5_qlut_init(const struct ep5_boot_api *boot)
{
    qlut_boot = boot;
}

void ep5_qlut_capture(int busy)
{
    qlut_busy = busy ? 1u : 0u;
}

uint32_t ep5_qlut_tone_hook(void)
{
    return QLUT_HOOKS->tone_pointer;
}

void ep5_qlut_matrix_hook(void)
{
    /* The CORE state machine refreshes the fixed matrix cache on every active
     * switch/fail; the entry hook is the thin published ABI seam only. */
}

void ep5_qlut_status_read(uint32_t out[EP5_QLUT_STATUS_FIELDS])
{
    volatile struct ep5_qlut_hook_block *h = QLUT_HOOKS;
    out[0] = h->status;
    out[1] = h->choice;
    out[2] = h->slot;
    out[3] = h->sequence;
    out[4] = h->active;
    out[5] = h->generation;
}

static void qlut_load_choice(uint8_t choice)
{
    const char *path = choice == 1u ? "C:\\EP5LUT\\Q0000001.QLT" :
                       "C:\\EP5LUT\\Q0000002.QLT";
    void *file = qlut_boot->open(path, "rb");
    if (!file) {
        qlut_fail(EP5_QLUT_STATUS_OPEN, choice);
        return;
    }
    uint32_t got = 0;
    int status = EP5_QLUT_OK;
    while (got < EP5_QLUT_BYTES) {
        int32_t n = qlut_boot->read(qlut_raw + got, 1, EP5_QLUT_BYTES - got, file);
        if (n < 0) { status = EP5_QLUT_STATUS_IO; break; }
        if (n == 0) { status = EP5_QLUT_ERR_LENGTH; break; }
        got += (uint32_t)n;
    }
    if (status == EP5_QLUT_OK) {
        uint8_t extra = 0;
        int32_t n = qlut_boot->read(&extra, 1, 1, file);
        if (n < 0) status = EP5_QLUT_STATUS_IO;
        else if (n > 0) status = EP5_QLUT_ERR_LENGTH;
    }
    if (qlut_boot->close(file) && status == EP5_QLUT_OK) status = EP5_QLUT_STATUS_IO;
    if (status != EP5_QLUT_OK) {
        qlut_fail((uint32_t)status, choice);
        return;
    }
    int parsed = ep5_qlut_validate(qlut_raw, EP5_QLUT_BYTES);
    if (parsed != EP5_QLUT_OK) {
        qlut_fail((uint32_t)parsed, choice);
        return;
    }
    uint8_t slot = qlut_raw[0x10];
    uint32_t sequence = u32(qlut_raw + 0x14);
    uint32_t last = qlut_slot_sequence[slot];
    if (last) {
        int32_t difference = (int32_t)(sequence - last);
        if (difference < 0) {
            qlut_fail(EP5_QLUT_ERR_SEQUENCE, choice);
            return;
        }
    }
    qlut_slot_sequence[slot] = sequence;
    qlut_has_active = 1;
    matrix_cache_active();
    status_put(EP5_QLUT_STATUS_ACTIVE, choice, slot, sequence, 1);
}

void ep5_qlut_file_tick(int busy)
{
    if (busy || qlut_busy) return;
    uint8_t choice = *((volatile const uint8_t *)(uintptr_t)EP5_SETUP_STATE_ADDR + 2u);
    if (choice > 3u) choice = 0u;
    if (choice == qlut_selected) return;
    qlut_selected = choice;
    if (choice == 0u) {
        qlut_fail(EP5_QLUT_STATUS_STOCK, choice);
        return;
    }
    if (choice == 3u) {
        qlut_fail(EP5_QLUT_STATUS_OFF, choice);
        return;
    }
    qlut_load_choice(choice);
}
#endif

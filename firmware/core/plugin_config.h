/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_PLUGIN_CONFIG_H
#define EP5_PLUGIN_CONFIG_H

#include <stddef.h>
#include <stdint.h>
#include "plugin_api.h"

#define EP5_ASSET_LUT 1u
#define EP5_ASSET_CONFIG 2u

#define EP5_CFG01_VERSION 1u
#define EP5_CFG01_KIND_FILM_FX 1u
#define EP5_CFG01_HEADER_BYTES 36u
#define EP5_CFG01_FILM_PAYLOAD_BYTES 32u
#define EP5_CFG01_MAX_BYTES 256u
#define EP5_CFG01_MAX_WIDTH 4608u
#define EP5_CFG01_LIGHT_SCRATCH_BYTES (9u * EP5_CFG01_MAX_WIDTH)
#define EP5_CFG01_CLARITY_SCRATCH_BYTES 1056u
#define EP5_CFG01_MAX_SCRATCH_BYTES \
    (EP5_CFG01_LIGHT_SCRATCH_BYTES + EP5_CFG01_CLARITY_SCRATCH_BYTES)

#define EP5_CONFIG_KIND_FILM_FX 1u

struct ep5_cfg01_header {
    uint8_t magic[8];
    uint16_t version;
    uint16_t kind;
    uint32_t header_bytes;
    uint32_t payload_bytes;
    uint32_t scratch_bytes;
    uint32_t reserved;
    uint32_t payload_crc32;
    uint32_t header_crc32;
};

struct ep5_plugin_config_header {
    uint32_t bytes;
    uint32_t kind;
    uint32_t version;
};

struct ep5_plugin_runtime_config {
    struct ep5_plugin_config_header header;
    const uint8_t *payload;
    void *scratch;
    size_t scratch_bytes;
};

static inline uint16_t ep5_le16(const uint8_t *p)
{
    return (uint16_t)((unsigned)p[0] | (unsigned)p[1] << 8);
}

static inline uint32_t ep5_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static inline uint32_t ep5_crc32_update(uint32_t crc, const uint8_t *p, size_t length)
{
    for (size_t i = 0; i < length; ++i) {
        crc ^= p[i];
        for (unsigned j = 0; j < 8u; ++j)
            crc = (crc >> 1) ^ ((0u - (crc & 1u)) & 0xedb88320u);
    }
    return crc;
}

static inline uint32_t ep5_crc32(const uint8_t *p, size_t length)
{
    return ~ep5_crc32_update(0xffffffffu, p, length);
}

static inline int ep5_region_overlap(uintptr_t a, size_t n, uintptr_t b, size_t m)
{
    if (!n || !m) return 0;
    if (n - 1u > UINTPTR_MAX - a || m - 1u > UINTPTR_MAX - b) return 1;
    return a <= b + (m - 1u) && b <= a + (n - 1u);
}

static inline int ep5_config_bytes(const void *config, size_t *bytes)
{
    if (!config || !bytes) return 0;
    uint32_t value = ep5_le32((const uint8_t *)config);
    if (value < 4u) return 0;
    *bytes = value;
    return 1;
}

static inline uint32_t ep5_cfg01_required_scratch(uint8_t grain, uint8_t halation,
                                                   uint8_t bloom, uint8_t clarity)
{
    (void)grain;
    uint32_t bytes = 0;
    if (halation || bloom) bytes += EP5_CFG01_LIGHT_SCRATCH_BYTES;
    if (clarity) bytes += EP5_CFG01_CLARITY_SCRATCH_BYTES;
    return bytes;
}

/* Validate the complete fixed v1 Film FX configuration. The returned payload
 * points into the immutable asset; no pointer is stored in the file. */
static inline int ep5_cfg01_parse(const uint8_t *data, size_t bytes,
                                  struct ep5_cfg01_header *out,
                                  const uint8_t **payload)
{
    static const uint8_t magic[8] = {'E','P','5','C','F','G','0','1'};
    if (!data || !out || !payload || bytes < EP5_CFG01_HEADER_BYTES)
        return EP5_CORE_INVALID;
    for (unsigned i = 0; i < 8u; ++i)
        if (data[i] != magic[i]) return EP5_CORE_INVALID;
    uint16_t version = ep5_le16(data + 8);
    uint16_t kind = ep5_le16(data + 10);
    if (version != EP5_CFG01_VERSION || kind != EP5_CFG01_KIND_FILM_FX)
        return EP5_CORE_UNSUPPORTED;
    uint32_t header_bytes = ep5_le32(data + 12);
    uint32_t payload_bytes = ep5_le32(data + 16);
    uint32_t scratch_bytes = ep5_le32(data + 20);
    uint32_t reserved = ep5_le32(data + 24);
    uint32_t payload_crc = ep5_le32(data + 28);
    uint32_t header_crc = ep5_le32(data + 32);
    if (header_bytes != EP5_CFG01_HEADER_BYTES ||
        payload_bytes != EP5_CFG01_FILM_PAYLOAD_BYTES || reserved ||
        bytes != header_bytes + payload_bytes ||
        scratch_bytes > EP5_CFG01_MAX_SCRATCH_BYTES ||
        header_crc != ep5_crc32(data, 32u))
        return EP5_CORE_INVALID;
    const uint8_t *body = data + EP5_CFG01_HEADER_BYTES;
    if (payload_crc != ep5_crc32(body, payload_bytes)) return EP5_CORE_INVALID;
    uint32_t amount = ep5_le32(body);
    uint8_t grain = body[4], halation = body[5], bloom = body[6];
    uint8_t tint = body[7], clarity = body[8];
    if (amount > 256u || grain > 100u || halation > 100u || bloom > 100u ||
        tint > 2u || clarity > 100u || ep5_le32(body + 12) != 0u)
        return EP5_CORE_INVALID;
    for (unsigned i = 9; i < 12u; ++i)
        if (body[i]) return EP5_CORE_INVALID;
    for (unsigned i = 16; i < EP5_CFG01_FILM_PAYLOAD_BYTES; ++i)
        if (body[i]) return EP5_CORE_INVALID;
    if (scratch_bytes < ep5_cfg01_required_scratch(grain, halation, bloom, clarity))
        return EP5_CORE_INVALID;
    out->version = version;
    out->kind = kind;
    out->header_bytes = header_bytes;
    out->payload_bytes = payload_bytes;
    out->scratch_bytes = scratch_bytes;
    out->reserved = reserved;
    out->payload_crc32 = payload_crc;
    out->header_crc32 = header_crc;
    for (unsigned i = 0; i < 8u; ++i) out->magic[i] = magic[i];
    *payload = body;
    return EP5_CORE_OK;
}

#endif

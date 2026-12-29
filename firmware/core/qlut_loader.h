/* SPDX-License-Identifier: GPL-3.0-or-later
 * Fixed 576-byte E-P5 EP5QLUT1 parser, CRC32, Q8/Q7 fixed-point helpers and
 * CORE-owned SD idle hot-swap controller. See docs/EP5_QLUT_FORMAT.md.
 */
#ifndef EP5_CORE_QLUT_LOADER_H
#define EP5_CORE_QLUT_LOADER_H
#include <stdint.h>

#define EP5_QLUT_BYTES 576u
#define EP5_QLUT_HEADER_BYTES 32u
#define EP5_QLUT_MATRIX_OFFSET 0x20u
#define EP5_QLUT_MATRIX_BYTES 18u
#define EP5_QLUT_NAME_OFFSET 0x32u
#define EP5_QLUT_NAME_BYTES 14u
#define EP5_QLUT_TONE_OFFSET 0x40u
#define EP5_QLUT_TONE_BYTES 512u
#define EP5_QLUT_PAYLOAD_OFFSET 0x20u
#define EP5_QLUT_PAYLOAD_BYTES 544u
#define EP5_QLUT_HEADER_CRC_OFFSET 0x1Cu
#define EP5_QLUT_MAX_SLOT 13u

/* Stable status/result codes, also reported in the EP5UI.STAT Q line. */
enum ep5_qlut_status {
    EP5_QLUT_OK = 0,
    EP5_QLUT_STATUS_STOCK = 0x0000,
    EP5_QLUT_STATUS_ACTIVE = 0x0002,
    EP5_QLUT_STATUS_OFF = 0x0003,
    EP5_QLUT_STATUS_OPEN = 0x0010,
    EP5_QLUT_STATUS_IO = 0x0011,
    EP5_QLUT_ERR_LENGTH = 0x0012,
    EP5_QLUT_ERR_MAGIC = 0x0013,
    EP5_QLUT_ERR_VERSION = 0x0014,
    EP5_QLUT_ERR_HEADER = 0x0015,
    EP5_QLUT_ERR_HEADER_CRC = 0x0016,
    EP5_QLUT_ERR_FIELDS = 0x0017,
    EP5_QLUT_ERR_PAYLOAD_CRC = 0x0018,
    EP5_QLUT_ERR_MATRIX = 0x0019,
    EP5_QLUT_ERR_NAME = 0x001A,
    EP5_QLUT_ERR_TONE = 0x001B,
    EP5_QLUT_ERR_SEQUENCE = 0x001C,
    EP5_QLUT_ERR_BASE = 0x001D
};

struct ep5_qlut_table {
    uint16_t tone[256];
    int16_t matrix[9];
    uint8_t name[14];
    uint32_t sequence;
    uint8_t slot;
} __attribute__((aligned(4)));

uint32_t ep5_qlut_crc32(const uint8_t *data, uint32_t bytes);
int ep5_qlut_validate(const uint8_t *raw, uint32_t bytes);
int ep5_qlut_parse(const uint8_t *raw, uint32_t bytes, struct ep5_qlut_table *out);
void ep5_qlut_normalize_q7(const int32_t composed[9], int32_t packed[9]);
int ep5_qlut_compose_q8_q7(const int16_t base_q7[9], const int16_t table_q8[9],
                           int16_t composed[9], int16_t packed[9]);

#ifndef EP5_QLUT_HOST_TEST
/* CORE hook block fixed at 0x7e12a000 (see native_runtime.ld):
 *   +0x00 magic, +0x04 tone hook, +0x08 matrix hook, +0x0c reserved,
 *   +0x10 18-byte active stock/Q8 matrix cache, +0x24.. status fields. */
#define EP5_QLUT_HOOK_BASE 0x7e12a000u
#define EP5_QLUT_HOOK_MAGIC 0x31485145u
#define EP5_QLUT_HOOK_TONE 0x7e12a004u
#define EP5_QLUT_HOOK_MATRIX 0x7e12a008u
#define EP5_QLUT_TONE_POINTER 0x7e12a00cu
#define EP5_QLUT_MATRIX_CACHE 0x7e12a010u
#define EP5_QLUT_BLOCK_STATUS 0x7e12a024u
#define EP5_QLUT_BLOCK_CHOICE 0x7e12a028u
#define EP5_QLUT_BLOCK_SLOT 0x7e12a02cu
#define EP5_QLUT_BLOCK_SEQUENCE 0x7e12a030u
#define EP5_QLUT_BLOCK_ACTIVE 0x7e12a034u
#define EP5_QLUT_BLOCK_GENERATION 0x7e12a038u
#define EP5_QLUT_BLOCK_RESERVED 0x7e12a03cu
#define EP5_QLUT_STATUS_FIELDS 6u
#define EP5_QLUT_STATUS_ABSENT 0x00ffu
struct ep5_boot_api;
void ep5_qlut_init(const struct ep5_boot_api *boot);
void ep5_qlut_file_tick(int busy);
void ep5_qlut_capture(int busy);
uint32_t ep5_qlut_tone_hook(void);
void ep5_qlut_matrix_hook(void);
void ep5_qlut_status_read(uint32_t out[EP5_QLUT_STATUS_FIELDS]);
#endif
#endif

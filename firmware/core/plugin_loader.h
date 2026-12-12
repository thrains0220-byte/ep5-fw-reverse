/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_PLUGIN_LOADER_H
#define EP5_PLUGIN_LOADER_H
#include "plugin_api.h"
#define EP5_PLUGIN_MAGIC 0x31503545u /* E5P1 */
#define EP5_PLUGIN_HEADER_BYTES 64u
#define EP5_PLUGIN_MEMORY_MAX 0x40000u
struct ep5_loaded_plugin { uint32_t memory_bytes, start_offset, stop_offset; };
/* Staging and destination must be disjoint. All checks precede any write.
 * This validates format/integrity, not authenticity or plugin trust. The
 * platform must establish executable residency and cache synchronization
 * before calling an entry; unload requires a successful plugin stop. */
int ep5_plugin_load(const uint8_t *file, size_t file_bytes, uint8_t *destination,
                    size_t capacity, uint32_t execution_base, struct ep5_loaded_plugin *out);
#endif

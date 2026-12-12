/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_LUT_PLUGIN_H
#define EP5_LUT_PLUGIN_H
#include "../../firmware/core/plugin_api.h"
/* v1 assets are immutable and owned by the platform for the entire registered
 * module lifetime. To replace/unmount: drain, stop successfully, then release
 * the table. A future file-service API can add reference-counted asset handles. */
struct ep5_lut_plugin_config { uint32_t bytes; const uint16_t *table; uint32_t values,amount; };
#endif

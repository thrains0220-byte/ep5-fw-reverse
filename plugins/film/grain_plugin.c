/* SPDX-License-Identifier: GPL-3.0-or-later
 * Default deployable Film variant. Both adaptation and numerical kernel are
 * compiled grain-only so spatial code cannot enter the frozen 3 KiB arena.
 */
#define EP5_FILM_PLUGIN_GRAIN_ONLY 1
#define EP5_FILM_FX_GRAIN_ONLY 1
#include "plugin.c"
#include "../../firmware/film_fx.c"

/* SPDX-License-Identifier: GPL-3.0-or-later */
#include <stdint.h>
#include "../../firmware/core/plugin_api.h"

#if UINTPTR_MAX != UINT32_MAX
#error "EP5 plugin ABI fixture requires a 32-bit target"
#endif

typedef char ep5_target_assert_pointer4[(sizeof(void *) == 4u) ? 1 : -1];
typedef char ep5_target_assert_pass_token[(offsetof(struct ep5_photo_pass, token) == 4u) ? 1 : -1];
typedef char ep5_target_assert_pass_image[(offsetof(struct ep5_photo_pass, image) == 8u) ? 1 : -1];
typedef char ep5_target_assert_effect_context[(offsetof(struct ep5_photo_effect, context) == 12u) ? 1 : -1];
typedef char ep5_target_assert_effect_begin[(offsetof(struct ep5_photo_effect, begin) == 16u) ? 1 : -1];
typedef char ep5_target_assert_effect_process[(offsetof(struct ep5_photo_effect, process) == 20u) ? 1 : -1];
typedef char ep5_target_assert_effect_end[(offsetof(struct ep5_photo_effect, end) == 24u) ? 1 : -1];
typedef char ep5_target_assert_api_register[(offsetof(struct ep5_core_api, photo_register) == 16u) ? 1 : -1];
typedef char ep5_target_assert_api_unregister[(offsetof(struct ep5_core_api, photo_unregister) == 20u) ? 1 : -1];
typedef char ep5_target_assert_env_api[(offsetof(struct ep5_plugin_env, api) == 8u) ? 1 : -1];
typedef char ep5_target_assert_env_core[(offsetof(struct ep5_plugin_env, core) == 12u) ? 1 : -1];

int ep5_plugin_abi_target(void)
{
    return EP5_CORE_ABI == 1u && EP5_CORE_DISCARDED == -4 &&
           EP5_CORE_UNSUPPORTED == -5 && EP5_CORE_NO_MEMORY == -6 &&
           EP5_CORE_CANCELLED == -7;
}

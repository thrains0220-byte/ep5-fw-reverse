/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "lut_plugin.h"
static struct {
    struct ep5_lut_plugin_config config;
    struct ep5_plugin_env env;
    uint32_t token,registered;
} state;

static int begin(void *context,uint32_t token)
{
    (void)context;
    if(state.token) return EP5_CORE_BUSY;
    if(!state.config.amount) return 0;
    state.token=token;
    return 1;
}
static int process(void *context,const struct ep5_photo_pass *pass)
{
    (void)context;
    if(!pass||pass->bytes!=sizeof *pass||pass->token!=state.token) return EP5_CORE_INVALID;
    int result=ep5_film_apply(&pass->image,state.config.table,state.config.values,
                             pass->encoding,state.config.amount,0,0);
    return result==0 ? EP5_CORE_STYLED : EP5_CORE_FAILED;
}
static void end(void *context,uint32_t token,int result)
{ (void)context; (void)result; if(token==state.token) state.token=0; }

int ep5_plugin_start(const struct ep5_plugin_env *env,const void *configuration)
{
    const struct ep5_lut_plugin_config *config=configuration;
    if(!env||env->bytes!=sizeof *env||!env->api||env->api->bytes<sizeof *env->api||
       env->api->abi!=EP5_CORE_ABI||env->api->profile!=EP5_PROFILE_E108_18||
       !(env->api->capabilities&EP5_CORE_PHOTO)||!env->api->photo_register||
       !env->api->photo_unregister||!config||config->bytes!=sizeof *config||
       !config->table||((uintptr_t)config->table&1u)||config->amount>256||
       (config->values!=EP5_LUT_VALUES&&config->values!=EP5_LUT33_VALUES)||state.registered)
        return EP5_CORE_INVALID;
    state.config=*config; state.env=*env;
    const struct ep5_photo_effect effect={sizeof effect,EP5_PHOTO_PACKED422,0,0,begin,process,end};
    int result=env->api->photo_register(env,&effect);
    if(result==EP5_CORE_OK) state.registered=1;
    return result;
}
int ep5_plugin_stop(const struct ep5_plugin_env *env)
{
    if(!env||!state.registered||env->owner!=state.env.owner||env->core!=state.env.core||
       env->api!=state.env.api) return EP5_CORE_INVALID;
    if(state.token) return EP5_CORE_BUSY;
    int result=env->api->photo_unregister(env);
    if(result==EP5_CORE_OK) state.registered=0;
    return result;
}

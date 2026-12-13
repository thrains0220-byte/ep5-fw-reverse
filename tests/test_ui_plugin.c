/* SPDX-License-Identifier: GPL-3.0-or-later
 * W9 host integration smoke: drive the camera-UI service exclusively through
 * the E5P1 module entry (plugins/ui/plugin.c) and the published ABI v2 ops
 * vtable. Covers start/stop lifecycle, v1-core rejection, menu navigation,
 * real LUT enumeration, Film/plugin gating, config persistence across a
 * module reload, and the host-model dispatcher exit->enter contract.
 * Run with cwd = a card directory holding EP5LUT/{,B02/,B03/}INDEX.EP5. */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "camera_ui.h"
#include "camera_ui_gui.h"
#include "core/camera_ui_api.h"
#include "../plugins/ui/ui_plugin.h"

#define MOUNT 17u

/* Test-only accessor into module-private state (EP5_UI_HOST_SMOKE build). */
struct ep5_camera_ui *ep5_ui_smoke_state(void);
/* E5P1 entry points exported by plugins/ui/plugin.c. */
int ep5_plugin_start(const struct ep5_plugin_env *env, const void *configuration);
int ep5_plugin_stop(const struct ep5_plugin_env *env);

/* ---- card IO (host files stand in for the SD contract) ---- */
static unsigned opened, closed;
static void *open_file(void *ctx, const char *path)
{ (void)ctx; FILE *fp=fopen(path,"rb"); opened+=fp!=NULL; return fp; }
static int32_t read_file(void *ctx, void *fp, uint8_t *out, uint32_t size)
{ (void)ctx; size_t n=fread(out,1,size,fp); return ferror(fp)?-1:(int32_t)n; }
static int close_file(void *ctx, void *fp)
{ (void)ctx; ++closed; return fclose(fp); }
static int load_cfg(void *ctx, uint32_t mount, const char *path, uint8_t rec[EP5_UI_CONFIG_BYTES])
{
    (void)ctx;
    if (mount!=MOUNT) return -1;
    FILE *fp=fopen(path,"rb");
    if (!fp) return errno==ENOENT?0:-1;
    int valid=fread(rec,1,EP5_UI_CONFIG_BYTES,fp)==EP5_UI_CONFIG_BYTES && fgetc(fp)==EOF && !ferror(fp);
    return fclose(fp)==0 && valid ? 1 : -1;
}
static int replace_cfg(void *ctx, uint32_t mount, const char *path, const uint8_t rec[EP5_UI_CONFIG_BYTES])
{
    (void)ctx;
    if (mount!=MOUNT) return 0;
    char staged[40];
    int n=snprintf(staged,sizeof staged,"%s.tmp",path);
    assert(n>0 && (size_t)n<sizeof staged);
    FILE *fp=fopen(staged,"wb");
    if (!fp) return 0;
    int written=fwrite(rec,1,EP5_UI_CONFIG_BYTES,fp)==EP5_UI_CONFIG_BYTES;
    if (fclose(fp)==0 && written && rename(staged,path)==0) return 1;
    assert(remove(staged)==0);
    return 0;
}

/* ---- model cores: additive v2 and stock v1 ---- */
static const struct ep5_camera_ui_ops *registered;
static int v1_reg(const struct ep5_plugin_env *e, const struct ep5_photo_effect *f)
{ (void)e; (void)f; return EP5_CORE_OK; }
static int v1_unreg(const struct ep5_plugin_env *e) { (void)e; return EP5_CORE_OK; }
static int v2_reg(const struct ep5_plugin_env *e, const struct ep5_camera_ui_ops *o)
{
    (void)e;
    if (!o || o->bytes!=sizeof *o || o->abi!=EP5_UI_ABI || o->service!=EP5_CORE_CAMERA_UI)
        return EP5_CORE_INVALID;
    if (registered) return EP5_CORE_BUSY;
    registered=o;
    return EP5_CORE_OK;
}
static int v2_unreg(const struct ep5_plugin_env *e)
{ (void)e; if (!registered) return EP5_CORE_INVALID; registered=NULL; return EP5_CORE_OK; }
static const struct ep5_camera_ui_ops *v2_query(const struct ep5_plugin_env *e, uint32_t service)
{ (void)e; return service==EP5_CORE_CAMERA_UI?registered:NULL; }
static struct ep5_core_api_v2 core2={
    {sizeof(struct ep5_core_api), EP5_CORE_ABI, EP5_PROFILE_E108_18,
     EP5_CAP_CONFIG_CFG01|EP5_CAP_FRAME_CONTRACT_V1|EP5_CAP_CAMERA_UI_V2, v1_reg, v1_unreg},
    sizeof(struct ep5_core_api_v2), v2_reg, v2_unreg, v2_query
};
static struct ep5_core_api core1={
    sizeof(struct ep5_core_api), EP5_CORE_ABI, EP5_PROFILE_E108_18,
    EP5_CAP_CONFIG_CFG01|EP5_CAP_FRAME_CONTRACT_V1, v1_reg, v1_unreg
};

/* ---- service drive helpers (ops vtable only) ---- */
static const struct ep5_camera_ui_ops *ops;
static struct ep5_camera_ui *ui; /* service state is module-private; observe via ops */
static uint32_t fg(void) { return ops->foreground(ui,MOUNT); }
static int press(uint16_t key) { return ops->key(ui,MOUNT,fg(),key); }
static int finish(void)
{
    for (unsigned i=0;i<400;++i) {
        int s=ops->step(ui,MOUNT);
        if (s!=EP5_LUT_JOB_BUSY) return s;
    }
    return -99;
}

int main(void)
{
    struct ep5_look_io card={NULL,open_file,read_file,close_file};
    struct ep5_camera_ui_store store={NULL,load_cfg,replace_cfg};
    struct ep5_ui_plugin_config cfg={sizeof cfg,&card,MOUNT,3,&store,0};
    struct ep5_plugin_env env={sizeof env,1,&core2.v1,NULL};
    struct ep5_plugin_env env1={sizeof env,1,&core1,NULL};

    /* The host harness drives the service through the vtable; the state
     * pointer comes from the test-only accessor, never from the package. */
    ui=ep5_ui_smoke_state();

    assert(ep5_plugin_start(&env,&cfg)==EP5_CORE_OK);
    puts("START_OK");
    ops=core2.service_query(&env,EP5_CORE_CAMERA_UI);
    assert(ops && ops==ep5_camera_ui_ops() && ops->service==EP5_CORE_CAMERA_UI);
    assert(ep5_plugin_start(&env,&cfg)==EP5_CORE_INVALID); /* double start */
    puts("SERVICE_OK");

    assert(ops->open(ui,MOUNT)==EP5_UI_ROOT);
    assert(finish()!=EP5_LUT_JOB_BUSY);
    /* menu navigation + real LUT enumeration, bank 1 slot 1 */
    assert(press(0x900c)==EP5_CAMERA_SHOW_GROUPS);
    assert(press(0x900c)==EP5_CAMERA_LOAD_GROUP);
    assert(finish()==EP5_LUT_JOB_INDEX_READY);
    assert(press(0x900c)==2);
    struct ep5_camera_choice c;
    assert(ops->capture(ui,MOUNT,&c) && c.bank==1 && c.look.number==1);
    printf("LUT_OK %u %08x\n",c.look.number,(unsigned)c.look.look_crc);
    assert(press(0x9014)==EP5_CAMERA_SHOW_GROUPS);
    assert(press(0x9014)==3);
    /* Film toggle + strength */
    assert(press(0x9006)==EP5_CAMERA_KEY_CONSUMED); /* row FILM */
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED);
    struct ep5_camera_ui_page p;
    assert(ops->page(ui,MOUNT,&p) && p.page==EP5_UI_FILM && !p.film_on);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED);
    assert(ep5_camera_ui_film_active(ui)==1);
    assert(press(0x9008)==EP5_CAMERA_KEY_CONSUMED); /* 256 -> 240 */
    assert(ops->page(ui,MOUNT,&p) && p.rows[1].percent==94);
    assert(press(0x9014)==EP5_CAMERA_KEY_CONSUMED);
    puts("FILM_OK");
    /* Plugins toggle. W7 semantics (firmware/camera_ui.c, EP5_UI_FILM BACK
     * handler): returning to root restores the cursor to the row we left
     * (EP5_UI_ROW_FILM), it does not reset to row 0 — the same contract the
     * W7 slice driver relies on with its relative goto_row navigation
     * (tests/test_camera_ui.c). So one DOWN from FILM reaches PLUGINS. */
    assert(press(0x9006)==EP5_CAMERA_KEY_CONSUMED); /* row PLUGINS */
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED);
    assert(ops->effect_allowed(ui,0)==1);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED); /* disable plugin 0 */
    assert(ops->effect_allowed(ui,0)==0 && ops->effect_allowed(ui,1)==1);
    assert(press(0x9014)==EP5_CAMERA_KEY_CONSUMED);
    puts("PLUGINS_OK");
    /* master Off gates everything, then re-enable */
    assert(press(0x9006)==EP5_CAMERA_KEY_CONSUMED); /* row OFF */
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED);
    assert(ops->effect_allowed(ui,0)==0 && ops->effect_allowed(ui,2)==0);
    assert(ep5_camera_ui_film_active(ui)==0);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED);
    assert(finish()!=EP5_LUT_JOB_BUSY);
    puts("OFF_OK");
    /* config committed through the store */
    FILE *fp=fopen("EP5LUT/UI.EP5","rb");
    assert(fp);
    uint8_t rec[EP5_UI_CONFIG_BYTES];
    assert(fread(rec,1,sizeof rec,fp)==sizeof rec && fgetc(fp)==EOF);
    fclose(fp);
    assert(!memcmp(rec,"EP5UI01",7));
    puts("PERSIST_OK");
    /* stop refuses while the menu is open */
    assert(ep5_plugin_stop(&env)==EP5_CORE_BUSY);
    puts("BUSY_OK");
    ops->close(ui,MOUNT);
    assert(ep5_plugin_stop(&env)==EP5_CORE_OK);
    assert(core2.service_query(&env,EP5_CORE_CAMERA_UI)==NULL);
    puts("STOP_OK");
    /* reload: fresh module state, card bytes restore the committed config */
    assert(ep5_plugin_start(&env,&cfg)==EP5_CORE_OK);
    ops=core2.service_query(&env,EP5_CORE_CAMERA_UI);
    assert(ops->open(ui,MOUNT)==EP5_UI_ROOT);
    assert(finish()!=EP5_LUT_JOB_BUSY);
    assert(ops->capture(ui,MOUNT,&c) && c.look.number==1 && c.bank==1);
    assert(ops->page(ui,MOUNT,&p) && p.page==EP5_UI_ROOT);
    assert(ep5_camera_ui_film_active(ui)==1); /* film on, master off cleared */
    puts("RELOAD_OK");
    /* host-model dispatcher: exit->enter, passthrough, negative codes */
    assert(ep5_ui_gui_bind(ui,MOUNT));
    struct ep5_ui_gui_object *o=ep5_ui_gui_object();
    assert(o->state==EP5_UI_ST_ROOT_LUT && o->dispatch==ep5_ui_gui_dispatch);
    assert(ep5_ui_gui_dispatch(0,0x9006,0,0)==EP5_UI_GUI_NULL_OBJECT);
    assert(ep5_ui_gui_dispatch(o,0x9999,0,0)==EP5_UI_GUI_UNKNOWN_EVENT);
    uint8_t saved=o->state; o->state=EP5_UI_GUI_STATES+1;
    assert(ep5_ui_gui_dispatch(o,0x9006,0,0)==EP5_UI_GUI_STATE_RANGE);
    o->state=saved;
    assert(ep5_ui_gui_dispatch(o,0x9006,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_FILM);
    assert(ep5_ui_gui_dispatch(o,0x900c,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_FILM_TOGGLE);
    assert(ep5_ui_gui_dispatch(o,0x9014,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_FILM);
    puts("GUI_OK");
    /* W7 camera_ui.c queue_save: the FILM-page BACK and the toggle queue a
     * config job; stop is BUSY until the owner drains it (same contract as
     * the W7 persist "worker"/"write" flows). */
    assert(finish()!=EP5_LUT_JOB_BUSY); /* drain the config job the toggle queued */
    ops->close(ui,MOUNT);
    assert(ep5_plugin_stop(&env)==EP5_CORE_OK);
    /* a stock v1 core never grows the UI: start is unsupported, not an error */
    assert(ep5_plugin_start(&env1,&cfg)==EP5_CORE_UNSUPPORTED);
    puts("V1_OK");
    /* malformed configuration is rejected before any registration */
    struct ep5_ui_plugin_config bad=cfg;
    bad.bytes=sizeof bad+1;
    assert(ep5_plugin_start(&env,&bad)==EP5_CORE_INVALID);
    bad=cfg; bad.io=NULL;
    assert(ep5_plugin_start(&env,&bad)==EP5_CORE_INVALID);
    bad=cfg; bad.mount=0;
    assert(ep5_plugin_start(&env,&bad)==EP5_CORE_INVALID);
    assert(ep5_plugin_start(&env,NULL)==EP5_CORE_INVALID);
    assert(core2.service_query(&env,EP5_CORE_CAMERA_UI)==NULL);
    puts("NEG_OK");
    assert(opened==closed);
    puts("SMOKE_OK");
    return 0;
}
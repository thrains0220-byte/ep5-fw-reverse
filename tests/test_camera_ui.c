/* Host vertical-slice driver for the Luminol-style camera UI service.
 * Every --persist invocation is a fresh process: only card bytes survive. */
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#endif
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "camera_ui.h"
#include "camera_ui_gui.h"
#include "core/photo_mode.h"

#define MOUNT 17u
static struct ep5_camera_ui ui;
static unsigned opened, closed;
static void *open_file(void *ctx, const char *path)
{ (void)ctx; FILE *fp=fopen(path,"rb"); opened+=fp!=NULL; return fp; }
static int32_t read_file(void *ctx, void *fp, uint8_t *out, uint32_t size)
{ (void)ctx; size_t n=fread(out,1,size,fp); return ferror(fp)?-1:(int32_t)n; }
static int close_file(void *ctx, void *fp)
{ (void)ctx; ++closed; return fclose(fp); }

static unsigned load_calls, replace_calls, fail_commit, revoke_at_commit;
static uint32_t fixture_mount=MOUNT;
static int load_cfg(void *ctx, uint32_t mount, const char *path, uint8_t rec[EP5_UI_CONFIG_BYTES])
{
    (void)ctx; ++load_calls;
    if (mount!=fixture_mount) return -1;
    FILE *fp=fopen(path,"rb");
    if (!fp) return errno==ENOENT?0:-1;
    int valid=fread(rec,1,EP5_UI_CONFIG_BYTES,fp)==EP5_UI_CONFIG_BYTES && fgetc(fp)==EOF && !ferror(fp);
    return fclose(fp)==0 && valid ? 1 : -1;
}
/* Windows CRT rename cannot replace a committed fixture file. Keep the
 * old file in place until a single same-directory replacement succeeds. */
static int commit_cfg(const char *staged, const char *path)
{
#ifdef _WIN32
    return MoveFileExA(staged, path, MOVEFILE_REPLACE_EXISTING) != 0;
#else
    return rename(staged, path) == 0;
#endif
}
static int replace_cfg(void *ctx, uint32_t mount, const char *path, const uint8_t rec[EP5_UI_CONFIG_BYTES])
{
    (void)ctx; ++replace_calls;
    if (mount!=fixture_mount) return 0;
    char staged[40];
    int n=snprintf(staged,sizeof staged,"%s.tmp",path);
    assert(n>0 && (size_t)n<sizeof staged);
    FILE *fp=fopen(staged,"wb");
    if (!fp) return 0;
    int written=fwrite(rec,1,EP5_UI_CONFIG_BYTES,fp)==EP5_UI_CONFIG_BYTES;
    if (revoke_at_commit) ++fixture_mount;
    if (fclose(fp)==0 && written && !fail_commit && mount==fixture_mount && commit_cfg(staged,path))
        return 1;
    assert(remove(staged)==0);
    return 0;
}

static uint32_t fg(void) { return ep5_camera_ui_foreground(&ui,MOUNT); }
static int press(uint16_t key) { return ep5_camera_ui_key(&ui,MOUNT,fg(),key); }
static int finish(uint32_t mount)
{
    for (unsigned i=0;i<400;++i) {
        int s=ep5_camera_ui_step(&ui,mount);
        if (s!=EP5_LUT_JOB_BUSY) return s;
    }
    return -99;
}
static void open_root(void)
{
    assert(ep5_camera_ui_open(&ui,MOUNT)==EP5_UI_ROOT);
    finish(MOUNT);
}
static void goto_row(unsigned row)
{
    unsigned n=(row+EP5_UI_ROOT_ROWS-ui.cursor)%EP5_UI_ROOT_ROWS;
    for (unsigned i=0;i<n;++i) assert(press(0x9006)==EP5_CAMERA_KEY_CONSUMED);
    assert(ui.cursor==row);
}
static void back_root(void) { assert(press(0x9014)==EP5_CAMERA_KEY_CONSUMED); }
static void enter_film(void)
{
    goto_row(EP5_UI_ROW_FILM);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.page==EP5_UI_FILM);
}
static void toggle_film(void)
{
    uint8_t before=ui.cfg.film_on;
    enter_film();
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.cfg.film_on==(uint8_t)!before);
    back_root();
}
static struct ep5_camera_ui_page snap(void)
{
    struct ep5_camera_ui_page p;
    assert(ep5_camera_ui_page(&ui,MOUNT,&p));
    return p;
}
static void select_first_look(void)
{
    goto_row(EP5_UI_ROW_LUT);
    assert(press(0x900c)==EP5_CAMERA_SHOW_GROUPS || ui.page==EP5_UI_LUT);
    assert(press(0x900c)==EP5_CAMERA_LOAD_GROUP);
    assert(finish(MOUNT)==EP5_LUT_JOB_INDEX_READY);
    assert(press(0x900c)==2); /* confirm slot 1 */
    assert(press(0x9014)==EP5_CAMERA_SHOW_GROUPS);
    assert(press(0x9014)==3); /* LUT engine closes -> root */
    assert(ui.page==EP5_UI_ROOT);
}

static void browse(void)
{
    open_root();
    struct ep5_camera_ui_page p=snap();
    assert(p.page==EP5_UI_ROOT && p.count==EP5_UI_ROOT_ROWS && p.cursor==0);
    /* LUT enumeration through the service, bank 1 */
    goto_row(EP5_UI_ROW_LUT);
    assert(press(0x900c)==EP5_CAMERA_SHOW_GROUPS && ui.page==EP5_UI_LUT);
    assert(press(0x900c)==EP5_CAMERA_LOAD_GROUP);
    assert(finish(MOUNT)==EP5_LUT_JOB_INDEX_READY);
    for (unsigned i=0;i<14;++i) {
        assert(press(0x900c)==2);
        struct ep5_camera_choice c;
        assert(ep5_camera_ui_capture(&ui,MOUNT,&c) && c.bank==1);
        printf("LOOK %u %u %u %u %08x\n",c.bank,c.look.number,c.look.picture_mode,
               c.look.variant,(unsigned)c.look.look_crc);
        assert(press(0x9006)==1);
    }
    assert(press(0x9014)==EP5_CAMERA_SHOW_GROUPS);
    assert(press(0x9014)==3 && ui.page==EP5_UI_ROOT);
    /* Film toggle + strength */
    goto_row(EP5_UI_ROW_FILM);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.page==EP5_UI_FILM);
    assert(!ui.cfg.film_on);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.cfg.film_on);
    assert(ep5_camera_ui_film_active(&ui));
    assert(press(0x9008)==EP5_CAMERA_KEY_CONSUMED); /* left: 256 -> 240 */
    assert(ui.cfg.film_amount_q8==240);
    p=snap(); assert(p.page==EP5_UI_FILM && p.film_on && p.rows[1].percent==94);
    back_root();
    /* Plugins toggle */
    goto_row(EP5_UI_ROW_PLUGINS);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.page==EP5_UI_PLUGINS);
    p=snap(); assert(p.count==3 && p.plugin_mask==0xff);
    assert(ep5_camera_ui_effect_allowed(&ui,0));
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED); /* disable plugin 0 */
    assert(!ep5_camera_ui_effect_allowed(&ui,0) && ep5_camera_ui_effect_allowed(&ui,1));
    assert(press(0x9006)==EP5_CAMERA_KEY_CONSUMED && press(0x900c)==EP5_CAMERA_KEY_CONSUMED);
    assert(!ep5_camera_ui_effect_allowed(&ui,1));
    back_root();
    /* Off gates everything */
    goto_row(EP5_UI_ROW_OFF);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.cfg.master_off);
    assert(!ep5_camera_ui_effect_allowed(&ui,0) && !ep5_camera_ui_effect_allowed(&ui,2));
    assert(!ep5_camera_ui_film_active(&ui));
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && !ui.cfg.master_off);
    /* Status matrix */
    goto_row(EP5_UI_ROW_STATUS);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.page==EP5_UI_STATUS);
    p=snap(); assert(p.count==5);
    back_root();
    assert(press(0x9014)==3 && ui.page==EP5_UI_CLOSED); /* BACK at root closes */
    printf("BROWSE_OK\n");
}

static void photo_matrix(void)
{
    open_root();
    select_first_look();
    struct ep5_camera_choice c;
    assert(ep5_camera_ui_capture(&ui,MOUNT,&c));
    /* carrier + support matrix from photo_mode.h */
    assert(ep5_photo_carrier_for(EP5_CARRIER_ART_FILTER)==EP5_CARRIER_ART_PINHOLE_I);
    assert(ep5_photo_carrier_for(0)==EP5_CARRIER_NONE);
    assert(ep5_photo_mode_of(0)==EP5_PHOTO_MODE_STANDARD_JPEG);
    assert(ep5_photo_mode_of(EP5_CARRIER_ART_FILTER)==EP5_PHOTO_MODE_ART_PINHOLE_I);
    assert(ep5_photo_mode_of(99)==EP5_PHOTO_MODE_OTHER_ART);
    assert(ep5_photo_mode_supported(EP5_PHOTO_MODE_ART_PINHOLE_I));
    assert(!ep5_photo_mode_supported(EP5_PHOTO_MODE_STANDARD_JPEG));
    assert(EP5_PHOTO_GENERIC_JPEG==0u); /* standard-JPEG pre-encode hook unproven */
    printf("MATRIX art_i=%u generic_jpeg=%u mode_art=%u mode_jpeg=%u supported_jpeg=%u\n",
           (unsigned)ep5_photo_carrier_for(EP5_CARRIER_ART_FILTER),
           (unsigned)EP5_PHOTO_GENERIC_JPEG,
           (unsigned)EP5_PHOTO_MODE_ART_PINHOLE_I,(unsigned)EP5_PHOTO_MODE_STANDARD_JPEG,
           (unsigned)ep5_photo_mode_supported(EP5_PHOTO_MODE_STANDARD_JPEG));
    /* gating: film off by default, enable then master-Off overrides */
    assert(!ep5_camera_ui_film_active(&ui));
    goto_row(EP5_UI_ROW_FILM);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.page==EP5_UI_FILM);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ep5_camera_ui_film_active(&ui));
    back_root();
    goto_row(EP5_UI_ROW_OFF);
    assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED);
    assert(!ep5_camera_ui_film_active(&ui) && !ep5_camera_ui_effect_allowed(&ui,0));
    assert(ep5_camera_ui_capture(&ui,MOUNT,&c)); /* selection retained, just gated */
    printf("PHOTO_OK\n");
}

static void persist(const char *op, int arg)
{
    struct ep5_camera_ui_store store={NULL,load_cfg,replace_cfg};
    assert(ep5_camera_ui_attach_store(&ui,&store));
    open_root(); /* loads config */
    if (!strcmp(op,"write")) {
        select_first_look();
        enter_film();
        assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.cfg.film_on);
        for (int i=0;i<arg;++i) assert(press(0x9008)==EP5_CAMERA_KEY_CONSUMED);
        back_root();
        goto_row(EP5_UI_ROW_PLUGINS);
        assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.page==EP5_UI_PLUGINS);
        assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED); /* disable plugin 0 */
        back_root();
        goto_row(EP5_UI_ROW_OFF);
        assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED && ui.cfg.master_off);
        assert(finish(MOUNT)!=EP5_LUT_JOB_BUSY && ui.cfg_state==EP5_UI_CFG_SAVED);
        struct ep5_camera_choice c;
        assert(ep5_camera_ui_capture(&ui,MOUNT,&c));
        printf("W film=%u amount=%u mask=%02x off=%u lut=%u/%08x\n",
               ui.cfg.film_on,ui.cfg.film_amount_q8,ui.cfg.plugin_mask,ui.cfg.master_off,
               c.look.number,(unsigned)c.look.look_crc);
    } else if (!strcmp(op,"read")) {
        struct ep5_camera_choice c;
        int has=ep5_camera_ui_capture(&ui,MOUNT,&c);
        printf("R film=%u amount=%u mask=%02x off=%u has=%u lut=%u/%08x amount=%u\n",
               ui.cfg.film_on,ui.cfg.film_amount_q8,ui.cfg.plugin_mask,ui.cfg.master_off,
               has,has?c.look.number:0u,has?(unsigned)c.look.look_crc:0u,has?c.look.amount_q8:0u);
        assert(ui.cfg_state==EP5_UI_CFG_SAVED || ui.cfg_state==EP5_UI_CFG_IDLE);
    } else if (!strcmp(op,"damaged")) {
        assert(ui.cfg.film_on==0 && ui.cfg.plugin_mask==0xff && ui.cfg.master_off==0);
        struct ep5_camera_choice c;
        assert(!ep5_camera_ui_capture(&ui,MOUNT,&c));
        printf("D defaults\n");
    } else if (!strcmp(op,"fail") || !strcmp(op,"retry")) {
        fail_commit=!strcmp(op,"fail");
        toggle_film();
        int s=finish(MOUNT);
        (void)s;
        printf("%s state=%u replaces=%u\n", fail_commit?"F":"T", ui.cfg_state, replace_calls);
        assert(fail_commit ? ui.cfg_state==EP5_UI_CFG_FAILED : ui.cfg_state==EP5_UI_CFG_SAVED);
    } else if (!strcmp(op,"eject")) {
        toggle_film();
        unsigned before=replace_calls;
        assert(ep5_camera_ui_step(&ui,0)==EP5_LUT_JOB_CANCELLED);
        assert(replace_calls==before && ui.page==EP5_UI_CLOSED);
        printf("E nowrite\n");
    } else if (!strcmp(op,"worker")) {
        toggle_film();
        struct ep5_camera_ui_job job, dup;
        assert(ep5_camera_ui_config_take(&ui,MOUNT,&job) && job.write);
        assert(!ep5_camera_ui_config_take(&ui,MOUNT,&dup));
        int result=ep5_camera_ui_config_execute(&job);
        assert(result==1);
        assert(ep5_camera_ui_config_finish(&ui,MOUNT,&job,result)==EP5_CAMERA_SAVE_COMPLETE);
        assert(ui.cfg_state==EP5_UI_CFG_SAVED);
        printf("K worker\n");
    } else if (!strcmp(op,"restore")) {
        /* open the matching bank and confirm the committed look is re-marked */
        goto_row(EP5_UI_ROW_LUT);
        assert(press(0x900c)==EP5_CAMERA_SHOW_GROUPS);
        assert(press(0x900c)==EP5_CAMERA_LOAD_GROUP);
        assert(finish(MOUNT)==EP5_LUT_JOB_INDEX_READY);
        assert(ui.lut.looks.applied==ui.cfg.lut_slot);
        struct ep5_camera_choice c;
        assert(ep5_camera_ui_capture(&ui,MOUNT,&c) && c.look.number==ui.cfg.lut_number);
        printf("S restored slot=%u amount=%u\n",ui.lut.looks.applied,c.look.amount_q8);
    } else {
        assert(!"unknown op");
    }
    (void)arg;
}

/* ---- additive ABI v2 fixture ---- */
static const struct ep5_camera_ui_ops *registered;
static int v1_reg(const struct ep5_plugin_env *e, const struct ep5_photo_effect *f)
{ (void)e; (void)f; return EP5_CORE_OK; }
static int v1_unreg(const struct ep5_plugin_env *e) { (void)e; return EP5_CORE_OK; }
static int v2_reg(const struct ep5_plugin_env *e, const struct ep5_camera_ui_ops *o)
{
    (void)e;
    if (!o || o->bytes!=sizeof *o || o->abi!=EP5_UI_ABI || o->service!=EP5_CORE_CAMERA_UI)
        return EP5_CORE_INVALID;
    registered=o;
    return EP5_CORE_OK;
}
static int v2_unreg(const struct ep5_plugin_env *e) { (void)e; registered=NULL; return EP5_CORE_OK; }
static const struct ep5_camera_ui_ops *v2_query(const struct ep5_plugin_env *e, uint32_t service)
{ (void)e; return service==EP5_CORE_CAMERA_UI?registered:NULL; }
static struct ep5_core_api_v2 core2={
    {sizeof(struct ep5_core_api), EP5_CORE_ABI, EP5_PROFILE_E108_18,
     EP5_CAP_CONFIG_CFG01|EP5_CAP_FRAME_CONTRACT_V1|EP5_CAP_CAMERA_UI_V2, v1_reg, v1_unreg},
    sizeof(struct ep5_core_api_v2), v2_reg, v2_unreg, v2_query
};
static void abi(void)
{
    struct ep5_plugin_env env={sizeof env, 1, &core2.v1, NULL};
    /* A v1 plugin sees the unchanged header and ignores the new cap bit. */
    assert(env.api->abi==EP5_CORE_ABI && env.api->bytes==sizeof(struct ep5_core_api));
    assert(env.api->capabilities & EP5_CAP_FRAME_CONTRACT_V1);
    assert(env.api->photo_register(&env,NULL)==EP5_CORE_OK);
    /* A v2 consumer recovers the additive extension at offset 0. */
    assert(env.api->capabilities & EP5_CAP_CAMERA_UI_V2);
    const struct ep5_core_api_v2 *c=(const struct ep5_core_api_v2 *)env.api;
    assert(&c->v1==env.api && c->v2_bytes==sizeof *c);
    assert(c->service_query(&env,EP5_CORE_CAMERA_UI)==NULL);
    const struct ep5_camera_ui_ops *ops=ep5_camera_ui_ops();
    assert(ops->bytes==sizeof *ops && ops->abi==EP5_UI_ABI && ops->service==EP5_CORE_CAMERA_UI);
    assert(c->camera_ui_register(&env,ops)==EP5_CORE_OK);
    assert(c->service_query(&env,EP5_CORE_CAMERA_UI)==ops);
    assert(c->service_query(&env,EP5_CORE_PHOTO)==NULL);
    /* Drive the published service through the vtable only. */
    assert(ops->open(&ui,MOUNT)==EP5_UI_ROOT);
    finish(MOUNT);
    uint32_t f=ops->foreground(&ui,MOUNT);
    assert(f && ops->key(&ui,MOUNT,f,0x900c)==EP5_CAMERA_SHOW_GROUPS); /* row0 = LUT */
    assert(ops->key(&ui,MOUNT,f,0x900c)==EP5_CAMERA_LOAD_GROUP);
    assert(ops->step(&ui,MOUNT)==EP5_LUT_JOB_INDEX_READY || finish(MOUNT)==EP5_LUT_JOB_INDEX_READY);
    struct ep5_camera_ui_page p;
    assert(ops->page(&ui,MOUNT,&p) && p.page==EP5_UI_LUT);
    assert(ops->effect_allowed(&ui,0)==1);
    ops->close(&ui,MOUNT);
    assert(c->camera_ui_unregister(&env)==EP5_CORE_OK);
    assert(c->service_query(&env,EP5_CORE_CAMERA_UI)==NULL);
    printf("ABI_OK\n");
}

/* ---- draw trace ---- */
static void trace_fill(void *ctx,unsigned x,unsigned y,unsigned w,unsigned h,uint32_t color)
{ (void)ctx; assert(w&&h&&x+w<=42&&y+h<=13); printf("F %u %u %u %u %06x\n",x,y,w,h,(unsigned)color); }
static void trace_text(void *ctx,unsigned x,unsigned y,const uint16_t *s,uint32_t color)
{
    (void)ctx; unsigned width=0;
    printf("T %u %u %06x",x,y,(unsigned)color);
    while (*s) { width+=*s<128?1u:2u; printf(" %04x",(unsigned)*s++); }
    assert(width&&x+width<=42&&y<13);
    putchar('\n');
}
static void trace(const char *page)
{
    open_root();
    if (!strcmp(page,"film")) { goto_row(EP5_UI_ROW_FILM); assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED); }
    else if (!strcmp(page,"status")) { goto_row(EP5_UI_ROW_STATUS); assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED); }
    else if (!strcmp(page,"plugins")) { goto_row(EP5_UI_ROW_PLUGINS); assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED); }
    struct ep5_wheel_surface surface={NULL,42,13,trace_fill,trace_text};
    assert(ep5_camera_ui_draw(&ui,MOUNT,&surface,NULL));
}

/* Host-only replay. Each invocation gets a new UI and only shares the card. */
static int replay(const char *action, const char *keys)
{
    struct ep5_camera_ui_store store={NULL,load_cfg,replace_cfg};
    struct ep5_wheel_surface surface={NULL,42,13,trace_fill,trace_text};
    struct ep5_camera_choice choice;
    assert(ep5_camera_ui_attach_store(&ui,&store));
    open_root();
    if (!strcmp(action,"off")) {
        goto_row(EP5_UI_ROW_OFF);
        if (!ui.cfg.master_off) assert(press(0x900c)==EP5_CAMERA_KEY_CONSUMED);
        finish(MOUNT);
        assert(ui.cfg.master_off && ui.cfg_state==EP5_UI_CFG_SAVED);
    } else {
        goto_row(EP5_UI_ROW_LUT);
        assert(press(0x900c)==EP5_CAMERA_SHOW_GROUPS);
        assert(press(0x900c)==EP5_CAMERA_LOAD_GROUP);
        if (finish(MOUNT)!=EP5_LUT_JOB_INDEX_READY) return 3;
        if (!strcmp(action,"pick")) {
            for (;*keys;++keys) {
                if (*keys!='D' && *keys!='L') return 2;
                if (press(*keys=='D'?0x9006:0x9008)!=1) return 3;
            }
            if (press(0x900c)!=2) return 3;
            finish(MOUNT);
            if (ui.cfg_state!=EP5_UI_CFG_SAVED) return 3;
        } else if (strcmp(action,"reload")) return 2;
        if (!ui.lut.looks.applied) return 3;
        if (!strcmp(action,"reload") && ui.lut.looks.applied!=ui.cfg.lut_slot) return 3;
    }
    if (!ep5_camera_ui_capture(&ui,MOUNT,&choice)) return 3;
    assert(ep5_camera_ui_draw(&ui,MOUNT,&surface,NULL));
    printf("CHOICE %u %u %u %u %u %u %u %u\n",choice.bank,ui.page==EP5_UI_LUT ? ui.lut.looks.applied : ui.cfg.lut_slot,
           choice.look.number,(unsigned)choice.look.look_crc,choice.look.amount_q8,
           choice.look.picture_mode,choice.look.variant,ui.cfg.master_off);
    return 0;
}

static void gui_slice(void)
{
    struct ep5_camera_ui_ops const *ops=ep5_camera_ui_ops();
    open_root();
    assert(ep5_ui_gui_bind(&ui,MOUNT));
    struct ep5_ui_gui_object *o=ep5_ui_gui_object();
    assert(o->descriptor==1 && o->state==EP5_UI_ST_ROOT_LUT && o->count==1);
    assert(o->callback==EP5_UI_GUI_IDLE_CALLBACK);
    assert(ep5_ui_gui_read_state(o)==0x0101u);
    assert(o->dispatch==ep5_ui_gui_dispatch);
    assert(ep5_ui_gui_dispatch(0,0x9006,0,0)==EP5_UI_GUI_NULL_OBJECT);
    assert(ep5_ui_gui_dispatch(o,0x9999,0,0)==EP5_UI_GUI_UNKNOWN_EVENT);
    uint8_t saved=o->state; o->state=EP5_UI_GUI_STATES+1;
    assert(ep5_ui_gui_dispatch(o,0x9006,0,0)==EP5_UI_GUI_STATE_RANGE);
    o->state=saved;
    assert(ep5_ui_gui_dispatch(o,0x9006,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_FILM);
    assert(o->callback==EP5_UI_GUI_IDLE_CALLBACK);
    assert(ep5_ui_gui_dispatch(o,0x9004,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_LUT);
    assert(ep5_ui_gui_dispatch(o,0x9006,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_FILM);
    assert(ep5_ui_gui_dispatch(o,0x900c,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_FILM_TOGGLE);
    assert(ep5_ui_gui_dispatch(o,0x900c,0,0)==EP5_UI_GUI_OK && ui.cfg.film_on);
    assert(ep5_ui_gui_dispatch(o,0x9014,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_FILM);
    assert(ep5_ui_gui_dispatch(o,0x9006,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_PLUGINS);
    assert(ep5_ui_gui_dispatch(o,0x900c,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_PLUGINS);
    assert(ep5_ui_gui_dispatch(o,0x900c,0,0)==EP5_UI_GUI_OK && !(ui.cfg.plugin_mask&1u));
    assert(ep5_ui_gui_dispatch(o,0x9014,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_PLUGINS);
    assert(ep5_ui_gui_dispatch(o,0x9006,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_OFF);
    assert(ep5_ui_gui_dispatch(o,0x9006,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_STATUS);
    assert(ep5_ui_gui_dispatch(o,0x900c,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_STATUS);
    assert(ep5_ui_gui_dispatch(o,0x9014,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_STATUS);
    while (o->state!=EP5_UI_ST_ROOT_LUT)
        assert(ep5_ui_gui_dispatch(o,0x9004,0,0)==EP5_UI_GUI_OK);
    assert(ep5_ui_gui_dispatch(o,0x900c,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_LUT);
    assert(ep5_ui_gui_dispatch(o,0x900c,0,0)==EP5_UI_GUI_OK);
    assert(finish(MOUNT)==EP5_LUT_JOB_INDEX_READY || ui.lut.looks.state==EP5_LUT_MENU_READY);
    assert(ep5_ui_gui_dispatch(o,0x9014,0,0)==EP5_UI_GUI_OK);
    assert(ep5_ui_gui_dispatch(o,0x9014,0,0)==EP5_UI_GUI_OK && o->state==EP5_UI_ST_ROOT_LUT);
    const struct ep5_ui_descriptor *d=ep5_ui_gui_descriptor();
    assert(d->states==EP5_UI_GUI_STATES && d->events==8 && d->rows==8 && d->wide==0);
    assert(ops->service==EP5_CORE_CAMERA_UI);
    ep5_camera_ui_close(&ui,MOUNT);
    assert(opened==closed);
    puts("GUI_OK");
}

/* Migration contract mirroring W8 hook1 dynamic proof B: exit[old state-1] ->
 * descriptor/state update -> enter[new state-1]; 0 return is passthrough. */
static char mig_log[64]; static unsigned mig_n; static uint32_t mig_ret;
static void mig_tag(const char *t)
{
    while (*t && mig_n<sizeof mig_log-1u) mig_log[mig_n++]=*t++;
    if (mig_n<sizeof mig_log-1u) mig_log[mig_n++]=';';
    mig_log[mig_n]=0;
}
static void mig_reset(void){ mig_n=0; mig_log[0]=0; }
static uint32_t mig_hook(void *o,uint32_t e,uint32_t p1,const void *p2)
{ (void)o;(void)e;(void)p1;(void)p2; return mig_ret; }
#define MIG_SPY(name,tag) static uint32_t name(void *o,uint32_t e,uint32_t p1,const void *p2) \
    { (void)o;(void)e;(void)p1;(void)p2; mig_tag(tag); return 0; }
MIG_SPY(exA1,"exA1") MIG_SPY(exA2,"exA2") MIG_SPY(entA1,"entA1") MIG_SPY(entA2,"entA2")
MIG_SPY(exB1,"exB1") MIG_SPY(exB2,"exB2") MIG_SPY(exB3,"exB3")
MIG_SPY(entB1,"entB1") MIG_SPY(entB2,"entB2") MIG_SPY(entB3,"entB3")
static const struct ep5_ui_event mig_events[1]={{0x900cu,0}};
static const uint8_t mig_matrixA[2]={0,0};
static const uint8_t mig_matrixB[3]={0,0,0};
static const ep5_ui_callback mig_cbs[1]={mig_hook};
static const ep5_ui_callback mig_null_cbs[1]={0};
static const ep5_ui_callback mig_enterA[2]={entA1,entA2};
static const ep5_ui_callback mig_exitA[2]={exA1,exA2};
static const ep5_ui_callback mig_enterB[3]={entB1,entB2,entB3};
static const ep5_ui_callback mig_exitB[3]={exB1,exB2,exB3};
static struct ep5_ui_descriptor mig_descA={2,0,1,0,1,mig_matrixA,mig_cbs,mig_events,mig_enterA,mig_exitA,0,{0}};
static struct ep5_ui_descriptor mig_descB={3,0,1,0,1,mig_matrixB,mig_cbs,mig_events,mig_enterB,mig_exitB,0,{0}};
static const struct ep5_ui_descriptor *mig_table[2]={&mig_descA,&mig_descB};
static void gui_migrate(void)
{
    struct ep5_ui_gui_object o={0};
    o.descriptor=1; o.state=1; o.count=2; o.table=mig_table;
    o.dispatch=ep5_ui_gui_dispatch; o.read_state=ep5_ui_gui_read_state;
    o.read_callback=ep5_ui_gui_read_callback;
    mig_ret=0x0002u; mig_reset();
    assert(ep5_ui_gui_dispatch(&o,0x900cu,0,0)==EP5_UI_GUI_OK);
    assert(!strcmp(mig_log,"exA1;entA2;")); assert(o.state==2 && o.descriptor==1);
    assert(o.callback==EP5_UI_GUI_IDLE_CALLBACK);
    mig_ret=0; mig_reset(); /* passthrough: no exit/enter, state unchanged */
    assert(ep5_ui_gui_dispatch(&o,0x900cu,0,0)==EP5_UI_GUI_OK);
    assert(mig_log[0]==0 && o.state==2 && o.descriptor==1);
    mig_ret=0x0203u; mig_reset(); /* descriptor switch + state */
    assert(ep5_ui_gui_dispatch(&o,0x900cu,0,0)==EP5_UI_GUI_OK);
    assert(!strcmp(mig_log,"exA2;entB3;")); assert(o.descriptor==2 && o.state==3);
    assert(ep5_ui_gui_dispatch(0,0x900cu,0,0)==EP5_UI_GUI_NULL_OBJECT);
    o.state=99; assert(ep5_ui_gui_dispatch(&o,0x900cu,0,0)==EP5_UI_GUI_STATE_RANGE); o.state=3;
    assert(ep5_ui_gui_dispatch(&o,0x1234u,0,0)==EP5_UI_GUI_UNKNOWN_EVENT);
    mig_descB.callbacks=mig_null_cbs;
    assert(ep5_ui_gui_dispatch(&o,0x900cu,0,0)==EP5_UI_GUI_NULL_CALLBACK);
    mig_descB.callbacks=mig_cbs;
    puts("MIGRATE_OK");
}

int main(int argc, char **argv)
{
    struct ep5_look_io card={NULL,open_file,read_file,close_file};
    assert(ep5_camera_ui_init(&ui,&card,MOUNT,3));
    if (argc==4 && !strcmp(argv[1],"--replay")) {
        int rc=replay(argv[2],argv[3]);
        assert(opened==closed);
        return rc;
    }
    if (argc==2 && !strcmp(argv[1],"--browse")) browse();
    else if (argc==2 && !strcmp(argv[1],"--photo")) photo_matrix();
    else if (argc==2 && !strcmp(argv[1],"--abi")) abi();
    else if (argc==2 && !strcmp(argv[1],"--gui")) gui_slice();
    else if (argc==2 && !strcmp(argv[1],"--gui-migrate")) gui_migrate();
    else if (argc==3 && !strcmp(argv[1],"--persist")) persist(argv[2],0);
    else if (argc==4 && !strcmp(argv[1],"--persist")) persist(argv[2],atoi(argv[3]));
    else if (argc==3 && !strcmp(argv[1],"--trace")) trace(argv[2]);
    else { fprintf(stderr,"usage: --browse|--photo|--abi|--persist OP [N]|--trace PAGE\n"); return 2; }
    assert(opened==closed);
    return 0;
}
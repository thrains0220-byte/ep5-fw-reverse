/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "camera_ui.h"
#include "camera_ui_art.h"
#include "lut_menu_adapter.h"
#include "object_bytes.h"

/* W18: the ART-row bridge owns the stock slot-58 page and the RAM bank entries,
 * both of which are camera globals, so exactly one instance can exist. W20 sync:
 * compiled only when EP5_CAMERA_UI_ART_ENABLE is 1 (default 0), so the default
 * image carries neither the bridge state nor its slot-58/bank writes. */
#if EP5_CAMERA_UI_ART_ENABLE
static struct ep5_art_bridge art_bridge;

static void art_sync(struct ep5_camera_ui *ui)
{
    struct ep5_camera_ui_page page;
    if (ui && ui->open && (!ep5_camera_ui_page(ui, ui->mount, &page) ||
        !ep5_art_bridge_show(&art_bridge, &page)))
        ep5_camera_ui_close(ui, ui->mount);
}

static void art_off(void)
{
    ep5_art_bridge_hide(&art_bridge);
}
#endif

static void put16(uint8_t *p, uint16_t v) { p[0]=(uint8_t)v; p[1]=(uint8_t)(v>>8); }
static void put32(uint8_t *p, uint32_t v)
{ p[0]=(uint8_t)v; p[1]=(uint8_t)(v>>8); p[2]=(uint8_t)(v>>16); p[3]=(uint8_t)(v>>24); }

/* Stock key map, identical to lut_menu_adapter's mapping. */
static int key_event(uint16_t key)
{
    switch (key) {
    case 0x9004: return EP5_LUT_MENU_UP;
    case 0x9006: return EP5_LUT_MENU_DOWN;
    case 0x9008: return EP5_LUT_MENU_LEFT;
    case 0x900a: return EP5_LUT_MENU_RIGHT;
    case 0x900c: case 0x900e: case 0x9012: return EP5_LUT_MENU_OK;
    case 0x9014: case 0x9016: return EP5_LUT_MENU_BACK;
    default: return -1;
    }
}

static void default_cfg(struct ep5_ui_config *cfg)
{
    ep5_zero_bytes(cfg, sizeof *cfg);
    cfg->film_amount_q8 = 256;
    cfg->plugin_mask = 0xffu;
}

int ep5_ui_config_encode(const struct ep5_ui_config *cfg, uint8_t out[EP5_UI_CONFIG_BYTES])
{
    if (!cfg || !out || cfg->film_amount_q8 > 256 || cfg->lut_amount_q8 > 256 ||
        cfg->lut_slot > EP5_LUT_MENU_SLOTS || cfg->lut_bank > EP5_LUT_BANK_COUNT)
        return 0;
    ep5_zero_bytes(out, EP5_UI_CONFIG_BYTES);
    out[0]='E'; out[1]='P'; out[2]='5'; out[3]='U'; out[4]='I'; out[5]='0'; out[6]='1'; out[7]=0;
    put16(out+8, EP5_UI_CONFIG_VERSION);
    put16(out+10, EP5_UI_CONFIG_KIND);
    put32(out+12, ep5_crc32(out, 12));
    uint8_t *p = out + EP5_UI_CONFIG_HEADER_BYTES;
    p[0]=cfg->master_off; p[1]=cfg->film_on;
    put16(p+2, cfg->film_amount_q8);
    p[4]=cfg->plugin_mask; p[5]=cfg->lut_bank;
    put16(p+6, cfg->lut_slot); put16(p+8, cfg->lut_number);
    put32(p+10, cfg->lut_crc);
    put16(p+14, cfg->lut_amount_q8); put16(p+16, cfg->lut_picture_mode);
    p[18]=cfg->lut_variant; p[19]=0;
    /* p[20..31] stay zero (reserved). */
    put32(out+16, ep5_crc32(p, EP5_UI_CONFIG_PAYLOAD_BYTES));
    return 1;
}

int ep5_ui_config_decode(const uint8_t in[EP5_UI_CONFIG_BYTES], struct ep5_ui_config *cfg)
{
    static const uint8_t magic[8]={'E','P','5','U','I','0','1',0};
    if (!in || !cfg)
        return 0;
    for (unsigned i=0;i<8;++i)
        if (in[i]!=magic[i]) return 0;
    if (ep5_le16(in+8)!=EP5_UI_CONFIG_VERSION || ep5_le16(in+10)!=EP5_UI_CONFIG_KIND ||
        ep5_le32(in+12)!=ep5_crc32(in,12))
        return 0;
    const uint8_t *p=in+EP5_UI_CONFIG_HEADER_BYTES;
    if (ep5_le32(in+16)!=ep5_crc32(p,EP5_UI_CONFIG_PAYLOAD_BYTES))
        return 0;
    for (unsigned i=20;i<EP5_UI_CONFIG_PAYLOAD_BYTES;++i)
        if (p[i]) return 0; /* reserved bytes must be zero */
    struct ep5_ui_config out;
    ep5_zero_bytes(&out, sizeof out);
    out.master_off=p[0]; out.film_on=p[1];
    out.film_amount_q8=ep5_le16(p+2);
    out.plugin_mask=p[4]; out.lut_bank=p[5];
    out.lut_slot=ep5_le16(p+6); out.lut_number=ep5_le16(p+8);
    out.lut_crc=ep5_le32(p+10);
    out.lut_amount_q8=ep5_le16(p+14); out.lut_picture_mode=ep5_le16(p+16);
    out.lut_variant=p[18];
    if ((out.master_off|out.film_on)&0xfeu || out.film_amount_q8>256 ||
        out.lut_amount_q8>256 || out.lut_slot>EP5_LUT_MENU_SLOTS ||
        out.lut_bank>EP5_LUT_BANK_COUNT || (out.lut_slot && !out.lut_number))
        return 0;
    *cfg=out;
    return 1;
}

static void build_cfg(const struct ep5_camera_ui *ui, struct ep5_ui_config *out)
{
    *out=ui->cfg;
    struct ep5_camera_choice choice;
    if (ep5_camera_ui_capture(ui, ui->mount, &choice) &&
        ep5_camera_menu_choice_current(&ui->lut, ui->mount, &choice)) {
        out->lut_bank=choice.bank;
        out->lut_slot=ui->lut.looks.applied;
        out->lut_number=choice.look.number;
        out->lut_crc=choice.look.look_crc;
        out->lut_amount_q8=choice.look.amount_q8;
        out->lut_picture_mode=choice.look.picture_mode;
        out->lut_variant=choice.look.variant;
    }
}

static void restored_from_cfg(struct ep5_camera_ui *ui)
{
    ep5_zero_bytes(&ui->restored, sizeof ui->restored);
    ui->restored_valid=0;
    if (!ui->cfg.lut_slot || !ui->cfg.lut_bank)
        return;
    ui->restored.mount=ui->mount;
    ui->restored.bank=ui->cfg.lut_bank;
    ui->restored.look.picture_mode=ui->cfg.lut_picture_mode;
    ui->restored.look.variant=ui->cfg.lut_variant;
    ui->restored.look.amount_q8=ui->cfg.lut_amount_q8;
    ui->restored.look.number=ui->cfg.lut_number;
    ui->restored.look.look_crc=ui->cfg.lut_crc;
    ui->restored_valid=1;
    ui->restore_pending=1;
}

static int store_ready(const struct ep5_camera_ui *ui)
{
    return ui->store.load && ui->store.replace;
}

static void queue_save(struct ep5_camera_ui *ui)
{
    if (!store_ready(ui) || !ui->mount) {
        ui->dirty=1; /* persist once a store/mount is available */
        return;
    }
    struct ep5_ui_config snapshot;
    build_cfg(ui, &snapshot);
    uint8_t record[EP5_UI_CONFIG_BYTES];
    if (!ep5_ui_config_encode(&snapshot, record))
        return;
    /* Later Off/mask saves may happen after leaving the LUT browser. */
    ui->cfg=snapshot;
    if (ui->cfg_inflight && ui->cfg_dispatched) {
        ui->dirty=1; /* already handed to a worker: re-queue after it finishes */
        return;
    }
    if (!ui->cfg_inflight) {
        ui->cfg_job.store=ui->store;
        ui->cfg_job.mount=ui->mount;
        ui->cfg_job.write=1;
        ui->cfg_job.ticket=++ui->cfg_seq;
        ep5_zero_bytes(ui->cfg_job.path, sizeof ui->cfg_job.path);
        for (unsigned i=0;i<sizeof EP5_UI_CONFIG_PATH;++i)
            ui->cfg_job.path[i]=EP5_UI_CONFIG_PATH[i];
        ui->cfg_inflight=1;
        ui->cfg_dispatched=0;
        ui->cfg_state=EP5_UI_CFG_QUEUED;
    }
    /* Coalesce: an undispatched pending write always carries the latest state. */
    for (unsigned i=0;i<EP5_UI_CONFIG_BYTES;++i)
        ui->cfg_job.record[i]=record[i];
    ui->dirty=0;
}

static void start_load(struct ep5_camera_ui *ui)
{
    if (!store_ready(ui) || !ui->mount) {
        ui->cfg_state=EP5_UI_CFG_IDLE;
        return;
    }
    ui->cfg_job.store=ui->store;
    ui->cfg_job.mount=ui->mount;
    ui->cfg_job.write=0;
    ui->cfg_job.ticket=++ui->cfg_seq;
    ep5_zero_bytes(ui->cfg_job.path, sizeof ui->cfg_job.path);
    for (unsigned i=0;i<sizeof EP5_UI_CONFIG_PATH;++i)
        ui->cfg_job.path[i]=EP5_UI_CONFIG_PATH[i];
    ui->cfg_inflight=1;
    ui->cfg_dispatched=0;
    ui->cfg_state=EP5_UI_CFG_LOADING;
}

int ep5_camera_ui_config_execute(struct ep5_camera_ui_job *job)
{
    if (!job || !job->store.load || !job->store.replace)
        return -1;
    return job->write ?
        job->store.replace(job->store.ctx, job->mount, job->path, job->record) :
        job->store.load(job->store.ctx, job->mount, job->path, job->record);
}

int ep5_camera_ui_config_take(struct ep5_camera_ui *ui, uint32_t mount, struct ep5_camera_ui_job *job)
{
    if (!ui || !job || !mount || mount!=ui->mount || !ui->cfg_inflight || ui->cfg_dispatched)
        return 0;
    *job=ui->cfg_job;
    ui->cfg_dispatched=1;
    return 1;
}

int ep5_camera_ui_config_finish(struct ep5_camera_ui *ui, uint32_t mount,
                                const struct ep5_camera_ui_job *job, int result)
{
    if (!ui || !job || !mount || mount!=ui->mount || !ui->cfg_inflight ||
        job->ticket!=ui->cfg_job.ticket || job->mount!=mount || job->write!=ui->cfg_job.write)
        return EP5_LUT_JOB_CANCELLED;
    uint8_t write=ui->cfg_job.write;
    ui->cfg_inflight=0;
    ui->cfg_dispatched=0;
    if (write) {
        if (result==1) {
            ui->cfg_state=EP5_UI_CFG_SAVED;
            if (ui->dirty)
                queue_save(ui); /* newer edits arrived after dispatch */
            return EP5_CAMERA_SAVE_COMPLETE;
        }
        ui->cfg_state=EP5_UI_CFG_FAILED;
        return EP5_LUT_JOB_ERROR;
    }
    if (result==1 && ep5_ui_config_decode(ui->cfg_job.record, &ui->cfg)) {
        restored_from_cfg(ui);
        ui->cfg_state=EP5_UI_CFG_SAVED;
    } else if (result==0) {
        default_cfg(&ui->cfg);
        ui->restored_valid=0;
        ui->restore_pending=0;
        ui->cfg_state=EP5_UI_CFG_IDLE;
    } else {
        ui->cfg_state=EP5_UI_CFG_FAILED;
    }
    return EP5_LUT_JOB_INDEX_READY;
}

int ep5_camera_ui_init(struct ep5_camera_ui *ui, const struct ep5_look_io *io,
                       uint32_t mount, unsigned plugin_count)
{
    if (!ui || !ep5_camera_menu_init(&ui->lut, io, mount))
        return 0;
    ep5_zero_bytes(&ui->store, sizeof ui->store);
    ep5_zero_bytes(&ui->cfg_job, sizeof ui->cfg_job);
    default_cfg(&ui->cfg);
    ep5_zero_bytes(&ui->restored, sizeof ui->restored);
    ep5_zero_bytes(&ui->cache,sizeof ui->cache);
    ep5_lut_job_init(&ui->preload);
    ui->preload_bank=0;
    ui->active_slot=ui->shown_slot=0;
    ui->mount=mount;
    ui->foreground=0;
    ui->cfg_seq=0;
    ui->open=0;
    ui->page=EP5_UI_CLOSED;
    ui->cursor=0;
    ui->plugin_count=(uint8_t)(plugin_count>EP5_PHOTO_MAX_EFFECTS?EP5_PHOTO_MAX_EFFECTS:plugin_count);
    ui->cfg_state=EP5_UI_CFG_IDLE;
    ui->cfg_inflight=0;
    ui->cfg_dispatched=0;
    ui->dirty=0;
    ui->restore_pending=0;
    ui->restored_valid=0;
    return 1;
}

int ep5_camera_ui_attach_store(struct ep5_camera_ui *ui, const struct ep5_camera_ui_store *store)
{
    if (!ui || !store || !store->load || !store->replace || ui->lut.pending || ui->lut.wheel_inflight ||
        ui->cfg_inflight)
        return 0;
    ui->store=*store;
    return 1;
}

int ep5_camera_ui_open(struct ep5_camera_ui *ui, uint32_t mount)
{
    if (!ui || !mount || mount!=ui->mount)
        return EP5_UI_CLOSED;
    if (ui->open)
        return ui->page;
    ui->open=1;
    ui->page=EP5_UI_ROOT;
    ui->cursor=0;
    ++ui->foreground;
    if (!ui->foreground)
        ++ui->foreground;
    if (!ui->cfg_inflight) start_load(ui);
#if EP5_CAMERA_UI_ART_ENABLE
    art_sync(ui);
#endif
    return ui->page;
}

void ep5_camera_ui_close(struct ep5_camera_ui *ui, uint32_t mount)
{
    if (!ui || mount!=ui->mount)
        return;
    ep5_camera_menu_release(&ui->lut, mount, ui->lut.foreground, EP5_CAMERA_FOCUS_LOST);
    ui->open=0;
    ui->page=EP5_UI_CLOSED;
#if EP5_CAMERA_UI_ART_ENABLE
    art_off();
#endif
}

uint32_t ep5_camera_ui_foreground(const struct ep5_camera_ui *ui, uint32_t mount)
{
    return ui && mount && mount==ui->mount && ui->open ? ui->foreground : 0;
}

/* Re-mark the committed look once the matching bank index is ready, using only
 * public menu events so the confirmed selection and capture stay coherent. */
static void try_restore(struct ep5_camera_ui *ui)
{
    if (!ui->restore_pending || !ui->restored_valid || (ui->page!=EP5_UI_LUT && ui->page!=EP5_UI_FILM))
        return;
    struct ep5_camera_menu *m=&ui->lut;
    if (m->page!=EP5_CAMERA_LOOKS || m->pending ||
        m->looks.state!=EP5_LUT_MENU_READY || m->browser.selected!=ui->restored.bank)
        return;
    unsigned index=ui->cfg.lut_slot-1u;
    if (index>=EP5_LUT_MENU_SLOTS) { ui->restore_pending=0; return; }
    const struct ep5_lut_menu_slot *slot=&m->looks.slots[index];
    if (!slot->configured || slot->number!=ui->restored.look.number ||
        slot->look_crc!=ui->restored.look.look_crc ||
        slot->picture_mode!=ui->restored.look.picture_mode ||
        slot->variant!=ui->restored.look.variant) {
        ui->restore_pending=0; /* card changed under us */
        return;
    }
    for (unsigned i=0;i<EP5_LUT_MENU_SLOTS && m->looks.cursor!=index;++i)
        ep5_lut_menu_event(&m->looks, EP5_LUT_MENU_DOWN);
    if (m->looks.cursor!=index) { ui->restore_pending=0; return; }
    ep5_lut_menu_event(&m->looks, EP5_LUT_MENU_OK);
    unsigned def=m->looks.amount_q8;
    int target=ui->restored.look.amount_q8;
    while (m->looks.amount_q8<target) ep5_lut_menu_event(&m->looks, EP5_LUT_MENU_RIGHT);
    while (m->looks.amount_q8>target) ep5_lut_menu_event(&m->looks, EP5_LUT_MENU_LEFT);
    if (m->looks.amount_q8!=def)
        ep5_lut_menu_event(&m->looks, EP5_LUT_MENU_OK);
    ep5_camera_menu_capture(m, ui->mount, &m->confirmed);
    ui->restore_pending=0;
}

int ep5_camera_ui_step(struct ep5_camera_ui *ui, uint32_t mount)
{
    if (!ui)
        return EP5_LUT_JOB_ERROR;
    int ls=ep5_camera_menu_step(&ui->lut, mount);
    if (!mount || mount!=ui->mount) {
#if EP5_CAMERA_UI_ART_ENABLE
        art_off();
#endif
        ui->open=0;
        ui->page=EP5_UI_CLOSED;
        ui->cfg_inflight=0;
        ui->cfg_dispatched=0;
        ui->cfg_state=EP5_UI_CFG_IDLE;
        ui->restored_valid=0;
        ui->restore_pending=0;
        return EP5_LUT_JOB_CANCELLED;
    }
    if (ui->cfg_inflight && !ui->cfg_dispatched) {
        int result=ep5_camera_ui_config_execute(&ui->cfg_job);
        ep5_camera_ui_config_finish(ui, mount, &ui->cfg_job, result);
    }
    if (ui->dirty && !ui->cfg_inflight && ui->cfg_state!=EP5_UI_CFG_FAILED)
        queue_save(ui);
    try_restore(ui);
    if (ui->cfg_inflight || ls==EP5_LUT_JOB_BUSY)
        return EP5_LUT_JOB_BUSY;
    return ls;
}

static int enter_lut(struct ep5_camera_ui *ui)
{
    /* The LUT engine initializes to GROUPS; menu_open only re-opens it after a
     * release closed it. Adopt its foreground token while the LUT page owns
     * input so delegated keys/dials pass the engine's owns_input check. */
    if (ui->lut.page==EP5_CAMERA_CLOSED)
        ep5_camera_menu_open(&ui->lut, ui->mount);
    if (ui->lut.page==EP5_CAMERA_CLOSED)
        return 0;
    ui->page=EP5_UI_LUT;
    ui->foreground=ui->lut.foreground;
    return EP5_CAMERA_SHOW_GROUPS;
}

/* The two shortcuts are bank 1 index rows, not ART packet numbers.
 * Labels and table identities come from the same validated card index. */
static int film_ready(const struct ep5_camera_ui *ui)
{
    return !ui->lut.pending && !ui->lut.restore_next && ui->lut.browser.selected==1 &&
           ui->lut.looks.state==EP5_LUT_MENU_READY;
}

static int film_key(struct ep5_camera_ui *ui, enum ep5_lut_menu_event event)
{
    struct ep5_camera_menu *m=&ui->lut;
    unsigned i=ui->cursor;
    if (event==EP5_LUT_MENU_BACK) {
        ep5_camera_menu_release(m,ui->mount,m->foreground,EP5_CAMERA_FOCUS_LOST);
        ui->page=EP5_UI_ROOT;
        ui->cursor=EP5_UI_ROW_FILM;
    } else if (event==EP5_LUT_MENU_UP || event==EP5_LUT_MENU_DOWN) {
        ui->cursor=(uint8_t)((i+(event==EP5_LUT_MENU_UP?2:1))%3);
    } else if (i==2) {
        if (event==EP5_LUT_MENU_OK) { ui->cfg.master_off=1; queue_save(ui); }
    } else if (film_ready(ui) && m->looks.slots[i].configured &&
               (event==EP5_LUT_MENU_OK || event==EP5_LUT_MENU_LEFT || event==EP5_LUT_MENU_RIGHT)) {
        /* Strength keys edit the highlighted preset. Only OK selects it. */
        if (m->looks.cursor!=i) {
            m->looks.cursor=(uint8_t)i;
            m->looks.amount_q8=m->looks.slots[i].amount_q8;
        }
        if (event!=EP5_LUT_MENU_OK) {
            ep5_lut_menu_event(&m->looks,event);
            if (m->looks.applied!=i+1 || ui->cfg.master_off) return EP5_CAMERA_KEY_CONSUMED;
        }
        if (ep5_lut_menu_event(&m->looks,EP5_LUT_MENU_OK)==2 &&
            ep5_camera_menu_capture(m,ui->mount,&m->confirmed)) {
            ui->restored=m->confirmed;
            ui->restored_valid=1;
            ui->restore_pending=0;
            ui->cfg.master_off=0;
            queue_save(ui);
        }
    }
    return EP5_CAMERA_KEY_CONSUMED;
}

#if EP5_CAMERA_UI_ART_ENABLE
static int key_apply(struct ep5_camera_ui *ui, uint32_t mount, uint32_t foreground, uint16_t key)
#else
int ep5_camera_ui_key(struct ep5_camera_ui *ui, uint32_t mount, uint32_t foreground, uint16_t key)
#endif
{
    if (!ui || !ui->open || !mount || mount!=ui->mount || foreground!=ui->foreground)
        return 0;
    if (ui->page==EP5_UI_LUT) {
        int r=ep5_camera_menu_key(&ui->lut, mount, foreground, key);
        if (r==2) { /* a look was confirmed */
            ep5_camera_menu_capture(&ui->lut, mount, &ui->restored);
            ui->restored_valid=1;
            ui->restore_pending=0;
            queue_save(ui);
        } else if (r==3) { /* LUT engine closed -> back to root */
            ui->page=EP5_UI_ROOT;
            ui->cursor=EP5_UI_ROW_LUT;
            ++ui->foreground; /* new root token; stale LUT events rejected */
            if (!ui->foreground) ++ui->foreground;
        }
        return r;
    }
    enum ep5_lut_menu_event event=(enum ep5_lut_menu_event)key_event(key);
    if ((int)event<0)
        return 0;
    if (ui->page==EP5_UI_ROOT) {
        if (event==EP5_LUT_MENU_UP) { ui->cursor=(uint8_t)((ui->cursor+EP5_UI_ROOT_ROWS-1)%EP5_UI_ROOT_ROWS); return EP5_CAMERA_KEY_CONSUMED; }
        if (event==EP5_LUT_MENU_DOWN) { ui->cursor=(uint8_t)((ui->cursor+1)%EP5_UI_ROOT_ROWS); return EP5_CAMERA_KEY_CONSUMED; }
        if (event==EP5_LUT_MENU_BACK) { ep5_camera_ui_close(ui, mount); return 3; }
        if (event==EP5_LUT_MENU_OK) {
            switch (ui->cursor) {
            case EP5_UI_ROW_LUT: return enter_lut(ui);
            case EP5_UI_ROW_FILM:
                ui->cursor=0;
                if (ui->cache.active) {
                    if (!enter_lut(ui)) return 0;
                    ui->lut.group_focus=1;
                    ep5_camera_menu_event(&ui->lut,mount,0x900c);
                    if (ui->cfg.master_off) ui->cursor=2;
                    else if (ui->cfg.lut_bank==1 && ui->cfg.lut_slot==2) ui->cursor=1;
                    ui->restore_pending=ui->restored_valid;
                }
                ui->page=EP5_UI_FILM;
                return EP5_CAMERA_KEY_CONSUMED;
            case EP5_UI_ROW_PLUGINS: ui->page=EP5_UI_PLUGINS; ui->cursor=0; return EP5_CAMERA_KEY_CONSUMED;
            case EP5_UI_ROW_STATUS: ui->page=EP5_UI_STATUS; ui->cursor=0; return EP5_CAMERA_KEY_CONSUMED;
            case EP5_UI_ROW_OFF:
                ui->cfg.master_off^=1;
                queue_save(ui);
                return EP5_CAMERA_KEY_CONSUMED;
            default: return 0;
            }
        }
        return 0;
    }
    if (ui->page==EP5_UI_FILM) {
        if (ui->cache.active) return film_key(ui,event);
        if (event==EP5_LUT_MENU_BACK) { ui->page=EP5_UI_ROOT; ui->cursor=EP5_UI_ROW_FILM; queue_save(ui); return EP5_CAMERA_KEY_CONSUMED; }
        if (event==EP5_LUT_MENU_OK) { ui->cfg.film_on^=1; queue_save(ui); return EP5_CAMERA_KEY_CONSUMED; }
        if (event==EP5_LUT_MENU_LEFT || event==EP5_LUT_MENU_RIGHT) {
            int a=(int)ui->cfg.film_amount_q8+(event==EP5_LUT_MENU_RIGHT?16:-16);
            if (a<0) a=0;
            if (a>256) a=256;
            ui->cfg.film_amount_q8=(uint16_t)a;
            queue_save(ui);
            return EP5_CAMERA_KEY_CONSUMED;
        }
        return 0;
    }
    if (ui->page==EP5_UI_PLUGINS) {
        if (event==EP5_LUT_MENU_BACK) { ui->page=EP5_UI_ROOT; ui->cursor=EP5_UI_ROW_PLUGINS; queue_save(ui); return EP5_CAMERA_KEY_CONSUMED; }
        if (!ui->plugin_count) return 0;
        if (event==EP5_LUT_MENU_UP) { ui->cursor=(uint8_t)((ui->cursor+ui->plugin_count-1)%ui->plugin_count); return EP5_CAMERA_KEY_CONSUMED; }
        if (event==EP5_LUT_MENU_DOWN) { ui->cursor=(uint8_t)((ui->cursor+1)%ui->plugin_count); return EP5_CAMERA_KEY_CONSUMED; }
        if (event==EP5_LUT_MENU_OK) { ui->cfg.plugin_mask^=(uint8_t)(1u<<ui->cursor); queue_save(ui); return EP5_CAMERA_KEY_CONSUMED; }
        return 0;
    }
    if (ui->page==EP5_UI_STATUS) {
        if (event==EP5_LUT_MENU_BACK) { ui->page=EP5_UI_ROOT; ui->cursor=EP5_UI_ROW_STATUS; return EP5_CAMERA_KEY_CONSUMED; }
        return 0;
    }
    return 0;
}

#if EP5_CAMERA_UI_ART_ENABLE
int ep5_camera_ui_key(struct ep5_camera_ui *ui, uint32_t mount, uint32_t foreground, uint16_t key)
{
    int result = key_apply(ui, mount, foreground, key);
    /* Every accepted key re-publishes the page, so the stock ART list follows
     * the cursor and the page switch. A rejected key changes nothing. */
    if (result > 0)
        art_sync(ui);
    return result;
}
#endif

int ep5_camera_ui_dial(struct ep5_camera_ui *ui, uint32_t mount, uint32_t foreground,
                       enum ep5_camera_dial dial, int16_t detents)
{
    if (!ui || !ui->open || !mount || mount!=ui->mount || foreground!=ui->foreground || !detents)
        return 0;
    if (ui->page==EP5_UI_LUT)
        return ep5_camera_menu_dial(&ui->lut, mount, foreground, dial, detents);
    if (dial==EP5_CAMERA_MAIN_DIAL && ui->page==EP5_UI_ROOT) {
        int c=(int)ui->cursor+detents;
        c%=EP5_UI_ROOT_ROWS; if (c<0) c+=EP5_UI_ROOT_ROWS;
        ui->cursor=(uint8_t)c;
        return 1;
    }
    if (dial==EP5_CAMERA_MAIN_DIAL && ui->page==EP5_UI_PLUGINS && ui->plugin_count) {
        int c=(int)ui->cursor+detents;
        c%=ui->plugin_count; if (c<0) c+=ui->plugin_count;
        ui->cursor=(uint8_t)c;
        return 1;
    }
    if (ui->page==EP5_UI_FILM && ui->cache.active)
        return film_key(ui,dial==EP5_CAMERA_MAIN_DIAL ?
            (detents>0?EP5_LUT_MENU_DOWN:EP5_LUT_MENU_UP) :
            (detents>0?EP5_LUT_MENU_RIGHT:EP5_LUT_MENU_LEFT));
    if (dial==EP5_CAMERA_SUB_DIAL && ui->page==EP5_UI_FILM) {
        int a=(int)ui->cfg.film_amount_q8+(int)detents*16;
        if (a<0) a=0;
        if (a>256) a=256;
        if ((uint16_t)a==ui->cfg.film_amount_q8) return 0;
        ui->cfg.film_amount_q8=(uint16_t)a;
        queue_save(ui);
        return 1;
    }
    return 0;
}

void ep5_camera_ui_release(struct ep5_camera_ui *ui, uint32_t mount, uint32_t foreground,
                           enum ep5_camera_release reason)
{
    if (!ui || mount!=ui->mount || foreground!=ui->foreground)
        return;
    ep5_camera_menu_release(&ui->lut, mount, ui->lut.foreground, reason);
    ui->open=0;
    ui->page=EP5_UI_CLOSED;
#if EP5_CAMERA_UI_ART_ENABLE
    art_off();
#endif
    if (ui->dirty)
        queue_save(ui); /* completes on the file owner's step, never here */
}

int ep5_camera_ui_capture(const struct ep5_camera_ui *ui, uint32_t mount, struct ep5_camera_choice *out)
{
    if (!out)
        return 0;
    ep5_zero_bytes(out, sizeof *out);
    if (!ui || !mount || mount!=ui->mount)
        return 0;
    struct ep5_camera_choice live;
    if (ep5_camera_menu_capture(&ui->lut, mount, &live) &&
        ep5_camera_menu_choice_current(&ui->lut, mount, &live)) {
        *out=live;
        return 1;
    }
    if (ui->restored_valid && ui->restored.mount==mount) {
        *out=ui->restored;
        return 1;
    }
    return 0;
}

int ep5_camera_ui_effect_allowed(const struct ep5_camera_ui *ui, unsigned slot)
{
    if (!ui || slot>=EP5_PHOTO_MAX_EFFECTS || ui->cfg.master_off)
        return 0;
    return (ui->cfg.plugin_mask>>slot)&1u;
}

int ep5_camera_ui_film_active(const struct ep5_camera_ui *ui)
{
    return ui && ui->cfg.film_on && !ui->cfg.master_off;
}

/* ---- pointer-free page snapshot ---- */
static void set_label(uint16_t *dst, const uint16_t *src)
{
    unsigned i=0;
    for (;i<EP5_UI_LABEL_UNITS-1 && src[i];++i) dst[i]=src[i];
    dst[i]=0;
}
static void ascii(uint16_t *dst, const char *src)
{
    unsigned i=0;
    for (;i<EP5_UI_LABEL_UNITS-1 && src[i];++i) dst[i]=(uint16_t)(unsigned char)src[i];
    dst[i]=0;
}
static unsigned pct(uint16_t q8) { return ((uint32_t)q8*100u+128u)/256u; }

static void film_page(const struct ep5_camera_ui *ui, struct ep5_camera_ui_page *out)
{
    out->count=3;
    for (unsigned i=0;i<3;++i) {
        struct ep5_ui_row *r=&out->rows[i];
        r->focused=ui->cursor==i;
        if (i==2) {
            ascii(r->label,ui->cfg.master_off?"*Off (stock)":"Off (stock)");
            r->confirmed=ui->cfg.master_off;
            continue;
        }
        const struct ep5_lut_menu_slot *slot=&ui->lut.looks.slots[i];
        if (!film_ready(ui) || !slot->configured) {
            ascii(r->label,ui->lut.looks.state==EP5_LUT_MENU_LOADING?"Loading":"--");
            continue;
        }
        unsigned selected=!ui->cfg.master_off && ui->cfg.lut_bank==1 && ui->cfg.lut_slot==i+1 &&
            slot->number==ui->cfg.lut_number && slot->look_crc==ui->cfg.lut_crc &&
            slot->picture_mode==ui->cfg.lut_picture_mode && slot->variant==ui->cfg.lut_variant;
        if (selected) {
            const struct ep5_lut_job *j=&ui->preload;
            r->confirmed=ui->active_slot==i+1 && j->status==EP5_LUT_JOB_APPLY &&
                j->result.table==ui->cache.active && j->result.number==slot->number &&
                j->result.look_crc==slot->look_crc && ui->cfg_state!=EP5_UI_CFG_FAILED;
            r->label[0]=r->confirmed?'*':j->status==EP5_LUT_JOB_BUSY?'.':'!';
        }
        for (unsigned k=0;k<EP5_UI_LABEL_UNITS-2 && slot->label[k];++k)
            r->label[k+selected]=slot->label[k];
        r->kind=EP5_UI_ROW_VALUE;
        r->percent=(uint8_t)pct(ui->lut.looks.cursor==i ? ui->lut.looks.amount_q8 : slot->amount_q8);
    }
}

int ep5_camera_ui_page(const struct ep5_camera_ui *ui, uint32_t mount, struct ep5_camera_ui_page *out)
{
    if (!ui || !out || !mount || mount!=ui->mount || !ui->open)
        return 0;
    ep5_zero_bytes(out, sizeof *out);
    out->page=ui->page;
    out->cursor=ui->cursor;
    out->cfg_state=ui->cfg_state;
    out->master_off=ui->cfg.master_off;
    out->film_on=ui->cfg.film_on;
    out->plugin_mask=ui->cfg.plugin_mask;
    out->plugin_count=ui->plugin_count;
    out->film_amount_q8=ui->cfg.film_amount_q8;
    if (ui->page==EP5_UI_ROOT) {
        static const uint16_t labels[EP5_UI_ROOT_ROWS][8]={
            {'L','U','T',0x98ce,0x683c,0}, {'F','i','l','m',0x80f6,0x7247,0},
            {0x63d2,0x4ef6,0}, {'O','f','f',0}, {0x72b6,0x6001,0}};
        out->count=EP5_UI_ROOT_ROWS;
        for (unsigned i=0;i<EP5_UI_ROOT_ROWS;++i) {
            struct ep5_ui_row *r=&out->rows[i];
            set_label(r->label, labels[i]);
            r->focused=ui->cursor==i;
            r->kind=EP5_UI_ROW_NAV;
            if (i==EP5_UI_ROW_OFF) { r->kind=EP5_UI_ROW_TOGGLE; r->confirmed=ui->cfg.master_off; }
            if (i==EP5_UI_ROW_FILM) { r->confirmed=ui->cfg.film_on; r->percent=(uint8_t)pct(ui->cfg.film_amount_q8); }
        }
    } else if (ui->page==EP5_UI_FILM) {
        if (ui->cache.active) { film_page(ui,out); return 1; }
        out->count=2;
        ascii(out->rows[0].label, "Film");
        out->rows[0].label[4]=0x5f00; out->rows[0].label[5]=0x5173; out->rows[0].label[6]=0;
        out->rows[0].kind=EP5_UI_ROW_TOGGLE; out->rows[0].confirmed=ui->cfg.film_on; out->rows[0].focused=1;
        out->rows[1].label[0]=0x5f3a; out->rows[1].label[1]=0x5ea6; out->rows[1].label[2]=0;
        out->rows[1].kind=EP5_UI_ROW_VALUE; out->rows[1].percent=(uint8_t)pct(ui->cfg.film_amount_q8);
    } else if (ui->page==EP5_UI_PLUGINS) {
        out->count=ui->plugin_count;
        for (unsigned i=0;i<ui->plugin_count && i<EP5_UI_PAGE_ROWS;++i) {
            struct ep5_ui_row *r=&out->rows[i];
            r->label[0]='P'; r->label[1]=(uint16_t)('1'+i); r->label[2]=0;
            r->kind=EP5_UI_ROW_TOGGLE;
            r->confirmed=(ui->cfg.plugin_mask>>i)&1u;
            r->focused=ui->cursor==i;
        }
    } else if (ui->page==EP5_UI_STATUS) {
        out->count=5;
        ascii(out->rows[0].label, "ART I: OK");
        ascii(out->rows[1].label, "JPEG: W8");
        ascii(out->rows[2].label, ui->cfg.film_on?"Film: ON":"Film: OFF");
        out->rows[3].label[0]='P'; out->rows[3].label[1]='L'; out->rows[3].label[2]=':';
        out->rows[3].label[3]=(uint16_t)('0'+ui->plugin_count); out->rows[3].label[4]=0;
        ascii(out->rows[4].label, ui->cfg_state==EP5_UI_CFG_SAVED?"CFG: saved":
              ui->cfg_state==EP5_UI_CFG_FAILED?"CFG: fail":"CFG: ...");
        for (unsigned i=0;i<out->count;++i) out->rows[i].kind=EP5_UI_ROW_INFO;
    } else if (ui->page==EP5_UI_LUT) {
        struct ep5_look_page page;
        ep5_lut_menu_page(&ui->lut.looks, &page);
        out->count=page.count;
        out->cursor=ui->lut.looks.cursor;
        for (unsigned i=0;i<page.count && i<EP5_UI_PAGE_ROWS;++i) {
            struct ep5_ui_row *r=&out->rows[i];
            for (unsigned k=0;k<EP5_UI_LABEL_UNITS;++k) r->label[k]=page.rows[i].name[k];
            r->focused=page.rows[i].focused;
            r->confirmed=page.rows[i].confirmed;
            r->percent=page.rows[i].percent;
            r->kind=EP5_UI_ROW_NAV;
        }
    }
    return 1;
}

/* ---- rendering ---- */
static void draw_label(const struct ep5_wheel_surface *s, unsigned x, unsigned y,
                       const uint16_t *text, unsigned limit, uint32_t color)
{
    uint16_t buf[EP5_UI_LABEL_UNITS+1];
    unsigned i=0, width=0;
    for (;i<EP5_UI_LABEL_UNITS && text[i];++i) {
        unsigned w=text[i]<128?1u:2u;
        if (width+w>limit) break;
        buf[i]=text[i]; width+=w;
    }
    buf[i]=0;
    if (width) s->text(s->ctx,x,y,buf,color);
}
static void draw_num(const struct ep5_wheel_surface *s, unsigned x, unsigned y, unsigned v, uint32_t color)
{
    uint16_t buf[6]; unsigned n=0;
    if (v>100) v=100;
    if (v>=100) buf[n++]='1';
    if (v>=10) buf[n++]=(uint16_t)('0'+(v/10)%10);
    buf[n++]=(uint16_t)('0'+v%10); buf[n++]='%'; buf[n]=0;
    s->text(s->ctx,x,y,buf,color);
}
static int surface_ok(const struct ep5_wheel_surface *s)
{
    return s && s->fill && s->text && s->columns>=24 && s->rows>=9;
}

int ep5_camera_ui_draw(const struct ep5_camera_ui *ui, uint32_t mount,
                       const struct ep5_wheel_surface *surface,
                       const struct ep5_camera_look_status *status)
{
    if (!ui || !ui->open || mount!=ui->mount || !surface_ok(surface))
        return 0;
    if (ui->page==EP5_UI_LUT)
        return ep5_camera_menu_draw(&ui->lut, mount, surface, status);
    struct ep5_camera_ui_page page;
    if (!ep5_camera_ui_page(ui, mount, &page))
        return 0;
    surface->fill(surface->ctx,0,0,surface->columns,surface->rows,0x101418u);
    static const uint16_t titles[][8]={{'E','P','5',0},{'F','i','l','m',0},{0x63d2,0x4ef6,0},{0x72b6,0x6001,0}};
    unsigned t=ui->page==EP5_UI_ROOT?0:ui->page==EP5_UI_FILM?1:ui->page==EP5_UI_PLUGINS?2:3;
    surface->fill(surface->ctx,0,0,surface->columns,2,0x1c2b36u);
    draw_label(surface,1,0,titles[t],surface->columns-2,0xffffffu);
    unsigned row=2;
    for (unsigned i=0;i<page.count && row+1<surface->rows-1;++i,++row) {
        const struct ep5_ui_row *r=&page.rows[i];
        uint32_t fg=r->confirmed?0x78e08fu:0xd8dee6u;
        if (r->focused) {
            surface->fill(surface->ctx,0,row,surface->columns,1,0x28506au);
            fg=0xffffffu;
        }
        draw_label(surface,1,row,r->label,surface->columns-8,fg);
        if (r->kind==EP5_UI_ROW_VALUE || (r->kind==EP5_UI_ROW_TOGGLE && r->percent))
            draw_num(surface,surface->columns-5,row,r->percent,fg);
        else if (r->kind==EP5_UI_ROW_TOGGLE) {
            static const uint16_t on[3]={'O','N',0}, off[4]={'O','F','F',0};
            draw_label(surface,surface->columns-4,row,r->confirmed?on:off,3,fg);
        }
    }
    static const uint16_t hint[]={0x4e0a,0x4e0b,0x9009,0x62e9,' ',' ','O','K',0x786e,0x8ba4,0};
    static const uint16_t film_hint[]={'O','K',0x786e,0x8ba4,' ',0x5de6,0x53f3,0x5f3a,0x5ea6,' ',0x8fd4,0x56de,0};
    draw_label(surface,1,surface->rows-1,ui->page==EP5_UI_FILM && ui->cache.active ?
               film_hint:hint,surface->columns-2,0x9fb3c8u);
    return 1;
}

/* ---- service vtable (ctx is the owning ep5_camera_ui) ---- */
static int op_open(void *ctx, uint32_t mount) { return ep5_camera_ui_open(ctx, mount); }
static void op_close(void *ctx, uint32_t mount) { ep5_camera_ui_close(ctx, mount); }
static uint32_t op_foreground(void *ctx, uint32_t mount) { return ep5_camera_ui_foreground(ctx, mount); }
static int op_key(void *ctx, uint32_t mount, uint32_t fg, uint16_t key) { return ep5_camera_ui_key(ctx, mount, fg, key); }
static int op_dial(void *ctx, uint32_t mount, uint32_t fg, enum ep5_camera_dial d, int16_t n) {
    int result=ep5_camera_ui_dial(ctx, mount, fg, d, n);
#if EP5_CAMERA_UI_ART_ENABLE
    if (result>0) art_sync(ctx);
#endif
    return result;
}
static void op_release(void *ctx, uint32_t mount, uint32_t fg, enum ep5_camera_release r) { ep5_camera_ui_release(ctx, mount, fg, r); }
/* FILEFGND only. The generation is local to this one serialized job. Drain
 * cancellation (including close) before allowing reuse of its staging area. */
#if EP5_CAMERA_UI_ART_ENABLE
static int preload_step(void *ctx, uint32_t mount)
#else
static int op_step(void *ctx, uint32_t mount)
#endif
{
    struct ep5_camera_ui *ui=ctx;
    if (!ui || !mount || mount!=ui->mount) return EP5_LUT_JOB_CANCELLED;
    if (!ui->cfg_seq && store_ready(ui)) start_load(ui);
    int status=ep5_camera_ui_step(ui,mount);
    if (!ui->cache.active) return status;
    struct ep5_lut_job *j=&ui->preload;
    struct ep5_camera_choice c;
    int want=!ui->cfg.master_off && ui->cfg_state!=EP5_UI_CFG_FAILED &&
        ep5_camera_ui_capture(ui,mount,&c) && c.bank && c.bank<=EP5_LUT_BANK_COUNT &&
        c.look.amount_q8 && c.look.number && c.look.number<=16;
    int same=want && ui->preload_bank==c.bank && j->picture_mode==c.look.picture_mode &&
        j->variant==c.look.variant && j->bound_number==c.look.number &&
        j->bound_crc==c.look.look_crc;
    if (j->file || j->status==EP5_LUT_JOB_BUSY)
        return ep5_lut_job_step(j,same?1:0);
    if (!want) { ui->preload_bank=0; return status; }
    if (same && j->status!=EP5_LUT_JOB_CANCELLED) return j->status;
    ui->preload_bank=c.bank;
    if (!ep5_lut_job_request(j,&ui->lut.browser.views[c.bank-1],&ui->cache,
                             c.look.picture_mode,c.look.variant,1) ||
        !ep5_lut_job_bind(j,c.look.number,c.look.look_crc,c.look.amount_q8)) {
        ep5_lut_job_init(j);
        return EP5_LUT_JOB_ERROR;
    }
    return EP5_LUT_JOB_BUSY;
}
#if EP5_CAMERA_UI_ART_ENABLE
static int op_step(void *ctx, uint32_t mount)
{
    struct ep5_camera_ui *ui=ctx;
    if (!ui) return EP5_LUT_JOB_CANCELLED;
    unsigned list=ui->lut.looks.state, job=ui->preload.status, cfg=ui->cfg_state;
    int result=preload_step(ctx,mount);
    if (list!=ui->lut.looks.state || job!=ui->preload.status || cfg!=ui->cfg_state ||
        (ui->page==EP5_UI_FILM && ui->shown_slot!=ui->active_slot)) {
        ui->shown_slot=ui->active_slot;
        art_sync(ui);
    }
    return result;
}
#endif
static int op_page(void *ctx, uint32_t mount, struct ep5_camera_ui_page *out) { return ep5_camera_ui_page(ctx, mount, out); }
static int op_draw(void *ctx, uint32_t mount, const struct ep5_wheel_surface *s, const struct ep5_camera_look_status *st) { return ep5_camera_ui_draw(ctx, mount, s, st); }
static int op_capture(void *ctx, uint32_t mount, struct ep5_camera_choice *out) { return ep5_camera_ui_capture(ctx, mount, out); }
static int op_allowed(void *ctx, unsigned slot) { return ep5_camera_ui_effect_allowed(ctx, slot); }

const struct ep5_camera_ui_ops *ep5_camera_ui_ops(void)
{
    static const struct ep5_camera_ui_ops ops={
        sizeof ops, EP5_UI_ABI, EP5_CORE_CAMERA_UI,
        op_open, op_close, op_foreground, op_key, op_dial, op_release,
        op_step, op_page, op_draw, op_capture, op_allowed
    };
    return &ops;
}
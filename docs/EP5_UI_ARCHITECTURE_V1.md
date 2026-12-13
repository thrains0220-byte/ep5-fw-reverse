# EP5 In-Camera UI Architecture V1 (W7 vertical slice)

Status: **host-verified vertical slice**. The menu state machine, LUT enumeration/
selection, Film on/off + strength, per-plugin enable/disable, master Off, Status,
and a CRC-protected SD configuration are implemented and tested off-camera. The
production key/render/JPEG hooks and the boot-API SD write path are **W8 evidence
scope and remain unproven**; nothing here claims on-camera verification.

- Branch: `thrains0220-byte/ep5-w7-ui`, baseline `50515e1`.
- Owned files: `firmware/camera_ui.c/.h`, `firmware/camera_ui_gui.c/.h`,
  `firmware/core/camera_ui_api.h`, `firmware/core/photo_mode.h`,
  `tests/test_camera_ui.c/.py`, `tools/run_plugin_tests.py` (tier wiring).
- Sole integration file: `firmware/core/native_runtime.c` (two additive edits,
  listed in the report). W8 hook-evidence files and production wiring untouched.

## 1. Service contract — additive ABI v2

`firmware/core/camera_ui_api.h` adds a service without changing the v1 layout:

- `struct ep5_core_api_v2 { struct ep5_core_api v1; uint32_t v2_bytes;
  camera_ui_register; camera_ui_unregister; service_query; }`. `v1` is embedded at
  offset 0; the extension begins exactly where v1 ends. Compile-time typedef-array
  guards enforce this on both the 32-bit MN103 target and the 64-bit host.
- `EP5_CORE_ABI` stays **1**; `EP5_CORE_PHOTO` stays **1**. A v1 plugin still
  validates `env->api->abi == EP5_CORE_ABI` and ignores the new bit.
- New service id `EP5_CORE_CAMERA_UI = 2`, new capability `EP5_CAP_CAMERA_UI_V2 =
  (1u<<5)` (distinct from v1 bits 1..4), service contract version `EP5_UI_ABI = 2`.
- A v2-aware consumer opts in via the capability bit and recovers the extension by
  casting the api pointer (v1 at offset 0). The module owns `*ops` for its life;
  the core only borrows the pointer.

The service vtable `struct ep5_camera_ui_ops` (camera_ui.h) exposes
`open/close/foreground/key/dial/release/step/page/draw/capture/effect_allowed`.

**W12 publishes this service from CORE.BIN** (`firmware/core/camera_ui_service.c`
together with the `ep5_core_api_v2` object in `photo_core.c`): the runtime
advertises `EP5_CAP_CAMERA_UI_V2`, answers `service_query(EP5_CORE_CAMERA_UI)` with
the module's ops and keeps `EP5_CORE_ABI` at 1 with the v1 header at offset 0. The
896 B it needed came from the W10 split plan (`state.scratch` 4,096 -> 3,200 B),
so the core sits at 20,368 B of its 20,480 B slot with the 4 KiB arena untouched.
The UI itself is still **not linked into CORE.BIN**: it stays the static image in
the W10 safe region and Stage1 starts it on the file task
(`docs/EP5_UI_ACTIVATION.md`).

## 2. Menu state machine and keys

Pages (`enum ep5_ui_page`): `CLOSED, ROOT, LUT, FILM, PLUGINS, STATUS`.
Root rows (`enum ep5_ui_root_row`): `LUT, FILM, PLUGINS, OFF, STATUS`.

Key map (host convention, shared with `lut_camera_menu`):
`0x9004 UP, 0x9006 DOWN, 0x9008 LEFT, 0x900a RIGHT, 0x900c/0x900e/0x9012 OK,
0x9014/0x9016 BACK`. Dials: `EP5_CAMERA_MAIN_DIAL=1`, `EP5_CAMERA_SUB_DIAL=2`.

- ROOT: UP/DOWN move the cursor; OK on LUT/FILM/PLUGINS/STATUS enters the page;
  OK on OFF toggles `master_off`; BACK closes.
- FILM: OK toggles `film_on`; LEFT/RIGHT (or SUB dial detents) adjust
  `film_amount_q8` by ±16, clamped 0..256 (percent = `(q8*100+128)/256`); BACK
  returns to ROOT.
- PLUGINS: OK toggles the focused plugin bit in `plugin_mask`; BACK returns.
- LUT: delegates to the reused `lut_camera_menu` engine (groups → load → wheel).
  Entering LUT only opens the camera menu when its page is CLOSED, adopts its
  foreground, and bumps `ui->foreground` on return-to-root so stale LUT events are
  rejected.
- STATUS: read-only summary; BACK returns.

Gating: `effect_allowed(slot) = !master_off && ((plugin_mask>>slot)&1)`;
`film_active = film_on && !master_off`. Plugin slot indices follow startup
(LIST.TXT) order; the concrete binding is W8 wiring.

## 3. GUI input contract — aligned to the proven W8 dispatcher

`firmware/camera_ui_gui.c/.h` present the UI as a GUI **state-machine object +
descriptor** matching the dispatcher proven by W8
(`docs/EP5_UI_HOOKS_V1.md`, `0x7eab775c`, real GUI entry `0x7eab7761`; static proof
`31381d1`, dynamic hook proof `2c2f0d6`). There is **no independent key path**:
keys flow through the event table + state×event matrix into the existing engine.

Layout (32-bit MN103 target; guards enforce these offsets on-target):

- Controller object (32 B): `+0 descriptor`, `+1 state`, `+2 count`, `+4 table`
  (descriptor-pointer array), `+8 callback` (`0xffff` idle), `+16 dispatch`,
  `+20 read_state`, `+24 read_callback`.
- Descriptor (32 B): `+0 states`, `+2 rows`, `+6 events`, `+8 matrix`,
  `+12 callbacks`, `+16 event_table` (8 B/entry: event u32 + row u32), `+20 enter`,
  `+24 exit`, `+28 width` (0 = byte matrix).
- Flat states `EP5_UI_ST_ROOT_LUT=1 … ROOT_STATUS=5, FILM_TOGGLE=6, FILM_AMOUNT=7,
  PLUGINS=8, STATUS=9, LUT=10` (`EP5_UI_GUI_STATES=10`).
- Event rows 0..7: `0x9004 UP, 0x9006 DOWN, 0x9008 LEFT, 0x900a RIGHT, 0x900c OK,
  0x9014 BACK, 0x9031 jog, 0x9032 ring`.

Host model `ep5_ui_gui_dispatch` reproduces the proven return codes
`0 ok / 1 null object / 2 state range / 3 unknown event / 4 null callback`, the
`object[8]` set-then-reset (`0xffff`) handshake, and the **migration contract**
(W8 dynamic proof B): a non-zero transition word runs the **old** descriptor
`exit[old state-1]`, updates `object[0]` from the high byte and `object[1]` from the
low byte (0 = keep), then runs the **new** descriptor `enter[new state-1]`; a 0
return is passthrough (no exit/enter, no state change). Custom UI pages are
descriptor states; a hook callback returns a migration value to enter/exit a page,
and unrecognized stock events pass through.

The production address `0x7eab775c` is **not** redefined here; this is a host model
of its contract. Binding the UI object into the live GUI controller table
(`0x602bedd0`) and executing real callbacks is W8 work. The dial `param1` = signed
detents encoding is an explicit host convention, flagged W8-unproven.

## 4. Configuration record and persistence

Fixed `EP5UI01` record, **52 B** (20 header + 32 payload), path `EP5LUT/UI.EP5`:
header CRC32 at +12 over the first 12 bytes; payload CRC32 at +16 over the 32
payload bytes. `ep5_ui_config_decode` rejects bad magic/version/CRC and trailing
reserved bytes. A corrupt record falls back to defaults and is **never rewritten
on read**.

Payload (`struct ep5_ui_config`): `master_off, film_on, film_amount_q8,
plugin_mask, lut_bank, lut_slot, lut_number, lut_crc, lut_amount_q8,
lut_picture_mode, lut_variant`.

Save coalescing (single owner): one in-flight job. An undispatched pending job's
record is refreshed with the newest snapshot; edits after dispatch set `dirty` and
re-queue on completion; write-complete re-queues when dirty. `EP5_UI_CFG_FAILED`
is not auto-retried by `step` (explicit retry path). The detached config worker
mirrors the wheel job take/execute/finish split; finish validates ticket/mount/
write and cancels on mismatch (`EP5_LUT_JOB_CANCELLED`). No event or draw callback
performs file IO.

**Production SD persistence is blocked at the ABI level**: the frozen
`ep5_boot_api` has no write/rename/delete. The host store backend
(`ep5_camera_ui_store.load/replace`, atomic publication) is the only proven write
path; the on-camera write hook is W8.

## 5. Photo-mode matrix and capture authority

`firmware/core/photo_mode.h` names the carrier policy: `EP5_CARRIER_ART_FILTER=73`,
carriers `NONE/ART_PINHOLE_I`, modes `ART_PINHOLE_I=1, STANDARD_JPEG=2, OTHER_ART=3,
RAW_ONLY=4`. **`EP5_PHOTO_GENERIC_JPEG` stays `0u`** — no general-JPEG claim. The
standard-JPEG pre-encode hook is unproven (W8).

`ep5_camera_ui_capture` returns the live confirmed LUT choice when current,
otherwise the selection `restored` from the card config. `try_restore` re-marks the
committed slot through public menu events once the bank index is READY, and drops
the restore on number/CRC/mode/variant change.

## 6. Draw

`ep5_camera_ui_draw` builds a pointer-free `ep5_camera_ui_page` snapshot
(`EP5_UI_PAGE_ROWS=6`, `EP5_UI_LABEL_UNITS=16`, UTF-16 labels) consumed on the
serialized UI task; needs columns ≥ 24, rows ≥ 9. Colors: bg `0x101418`, title
`0x1c2b36`, focus `0x28506a`, confirmed `0x78e08f`, normal `0xd8dee6`, hint
`0x9fb3c8`. Labels include `LUT风格 / Film胶片 / 插件 / 状态`, `ART I: OK`,
`JPEG: W8`. The production draw/OSD surface is W8.

## 7. Host driver and verification

`tests/test_camera_ui.c` modes: `--browse` (14 real bank-1 looks vs CATALOG.JSON
CRCs), `--photo` (matrix `art_i=1 generic_jpeg=0 mode_art=1 mode_jpeg=2
supported_jpeg=0`), `--abi` (v2 additive layout), `--gui` (dispatcher-shaped input),
`--gui-migrate` (exit→enter / passthrough / descriptor switch / negative codes),
`--persist OP [N]` (restart persistence, card isolation, restore re-mark, corrupt
fallback, atomic fail/retry, eject-no-write, detached worker), `--trace PAGE`.

Regression (this worktree, final HEAD `4dabb3c`):

- tier0 (python): 62 tests OK; gui tier: 5 OK.
- tier1 `c-host-contract`: **91 tests, 0 skip, OK** (includes 23 camera UI/menu).
- tier2: plugin-core 89, film-grain-target 6, film-plugin-host 4, w5-boot-guard 18.
- tier3: native-core-integration 6, native-card-model 9. tier2/3 run twice.
- film `verify_target.py`: 6 cases, grain 1836 B.
- CORE.BIN size gate: 13,536 initialized / 20,408 memory ≤ 20,480 (UI not linked).

## 8. Divergences and unproven parts (W8)

- Production key/render/JPEG hooks unproven: dispatcher shape proven statically and
  the hook mechanism proven on the MN103 model, but ART dial callback execution,
  draw/OSD surface, SD write, and standard-JPEG pre-encode remain unproven. Binding
  the UI object into the live GUI controller table is W8.
- Production SD persistence blocked at ABI level (no boot-API write/rename/delete).
- CORE.BIN ~72 B headroom → UI stays on the SD-loaded arena path, not in CORE.BIN.
- `EP5_PHOTO_GENERIC_JPEG` stays `0u`; no generality or on-camera claim.
- Dial `param1` detent encoding and plugin-slot↔LIST.TXT binding are host
  conventions pending W8 proof. No guessed production addresses.
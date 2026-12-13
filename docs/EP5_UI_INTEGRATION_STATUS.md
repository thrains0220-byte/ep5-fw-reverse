# EP5 W9 UI Integration Status

Branch `thrains0220-byte/ep5-w9-ui-integration`, base `50515e18d0b5a37ef64dcce74f52e410b8f792f3`.
This document is the W9 integration owner's record of what is integrated, what is
model-verified, what is blocked, and the arena decision the user still owes.

**Evidence level throughout: model-verified only.** `physical_camera_test`,
`installable` and `camera_ready` are all `false` and stay `false`. No firmware was
executed on a camera, no card was written to hardware, no gate was relaxed to make
the UI look deployable.

## 1. Status at a glance

| Area | State |
| --- | --- |
| W7 camera-UI service + GUI adapter | **integrated** (merge `9850076`, W7 tip `79fe910`) |
| W8 hook1 key dispatcher + hook2 render | **integrated** (merge `3f25fb6`) |
| W8 hook3 SD-write + hook4 JPEG entry | **integrated** (merge `53fde4e`, W8 tip `ceb478f`) |
| UI module entry + host smoke | **integrated + model-verified** (`50c6d9a`) |
| UI independent E5P1 build entry | **integrated + model-verified** (`c342fb4`) |
| MN103 UI-module load smoke | **model-verified** (`61864b6`, 5 cases) |
| Tier wiring (UI into tier 1 + tier 2) | **integrated** (`4ab989d`) |
| Production in-camera UI placement | **placed** (W11 static image at `0x7e120080`) |
| Camera-UI service publication | **published** (W12: `EP5_CAP_CAMERA_UI_V2`, ABI v1 unchanged) |
| Stage1 activation call point | **wired** (W12: `ep5_ui_owner_tick`, model-verified RUNNING) |
| Stock key/render hook binding | **blocked** (entries exist in `.ui_hooks`; the W8 producer patch is not applied) |
| W8 hook3 rename/delete/mkdir veneers | **blocked** (not implemented; `0x7e1c8dac` family) |
| W8 hook4 §4.4 full mode matrix / YC layout | **partial / blocked**; `EP5_PHOTO_GENERIC_JPEG` stays `0` |
| Physical stack / camera evidence | **blocked** (model stack high-water measured instead) |

The UI module is **built, placed and activated** (W11 placement, W12 activation).
It is **not** linked into CORE.BIN: it stays a static image in the W10 safe region
that CORE.BIN publishes a service for and Stage1 starts from the file task. The
remaining blocker is the stock key/render binding, not memory.

## 2. Merge relationship

```
50515e1 (base)
 └─ 9850076  merge W7 camera UI service + GUI adapter      (W7 tip 79fe910)
     └─ 3f25fb6  merge W8 hook1 key + hook2 render
         └─ 50c6d9a  feat(ui): UI module entry + host smoke
             └─ c342fb4  build(ui): independent E5P1 build entry
                 └─ 53fde4e  merge W8 final hook evidence  (W8 tip ceb478f)
                     └─ 61864b6  test(ui): MN103 UI-module load smoke
                         └─ 4ab989d  test(ui): wire UI smokes into parity tiers  (HEAD)
```

W7 (`79fe910`) and W8 (`ceb478f`) are both ancestors of HEAD. The W8 final tip
`ceb478f` brings hook3 (SD-write proof, `e873584`) and hook4 (standard-JPEG entry
contract, `ceb478f`). Ownership/history is kept clear: W7 and W8 land as named
merge commits; W9 work is additive on top. `firmware/core/native_runtime.c`
changes were preserved additively — no W7/W8 content was overwritten.

## 3. UI module: build, size, placement

The UI ships as an **independent MN103 E5P1 module** (`UI.ep5p`), never inside
CORE.BIN. It is discovered through the additive ABI v2 capability
(`EP5_CAP_CAMERA_UI_V2`, service `EP5_CORE_CAMERA_UI`); a stock v1-only core
returns `EP5_CORE_UNSUPPORTED` and never grows the UI.

Build entry: `tools/build_camera_ui.py` → `plugins/ui/plugin.c` plus the W7 closure
(`camera_ui`, `camera_ui_gui`, `lut_camera_menu`, `lut_bank`, `lut_job`, `lut_menu`,
`lut_menu_index`, `look_store`, `lut_menu_adapter`, `lut_wheel`, `lut_wheel_view`,
`lut_wheel_draw`). Shared packager `tools/build_plugin.py` gained only additive
`extra_cflags` and `R_MN10300_ALIGN` (rtype 34) handling; the UI build passes
`-fno-jump-tables -Wl,--strip-debug`.

| Quantity | Value |
| --- | --- |
| Package file `UI.ep5p` | **26,584 B** |
| Initialized bytes | 25,964 B |
| BSS bytes | 4,080 B |
| **Total module memory need** | **30,044 B** (25,964 + 4,080) |
| Executable (text) bytes | 23,088 B |
| Relocation count | 139 |
| Package SHA-256 | `6b37abbd4b0d091ceb0d4f1b494625c13b8ab50839a9a8b6903becced2b35c17` |
| `core_bin_affected` | **false** |
| Loader cap `EP5_PLUGIN_MEMORY_MAX` | `0x40000` (262,144 B), unchanged |
| Model headroom vs cap | 262,144 − 30,044 = **232,100 B** |

**Placement conflict (the open decision).** The frozen production arena is
`0x7e12f000–0x7e130000` = **4,096 B**, with per-module memory caps of **1,024 B**
(no asset) / **3,072 B** (asset slot) at `firmware/core/native_runtime.c:124`. The
UI needs 30,044 B, which exceeds both the whole arena and the largest per-module
cap. The module therefore loads and runs only in the **model** (where the loader
cap is `0x40000`); it cannot be placed in the frozen production arena as-is. This
is the same fail-closed pattern as `FILM_FULL_FUTURE`. **No arena, ABI, capacity
constant or hardware-candidate region was changed.** W10 is solving the 30 KB
placement/split/slim in parallel; production placement awaits its conclusion.

## 4. Arena / contract evidence and stack high-water

- Frozen arena: `0x7e12f000–0x7e130000` (4,096 B); caps 1,024 / 3,072 B
  (`native_runtime.c:124`, `capacity = entry->asset[0] ? 3072 : 1024`). The cap
  applies to module **memory** use, not file bytes (so LUT.E5P's 3,076 B *file* is
  fine; its memory use is 2,940 + 40 = 2,980 B ≤ 3,072).
- ABI v1 layout unchanged; ABI v2 is a strict additive extension
  (`offsetof(ep5_core_api_v2, v1) == 0`). Startup scratch (4,096 B) is separate.
- Loader cap `0x40000` unchanged; no hardware-candidate region widened.
- **Model stack high-water: 896 B** (full UI flow, pattern scan of the 64 KB model
  stack filled with `0xa5`, first non-`0xa5` byte). Per-case: full 896 B,
  bad-package 484 B, v1-unsupported 520 B, RAM-only 688 B. This is a **model**
  estimate; **physical stack evidence remains blocked** (no camera execution).

## 5. Packager regression (guard item b)

Rebuilt `lut-17`, `lut-33`, `lut-mono-33`, `film-grain` with the modified shared
`tools/build_plugin.py` and compared SHA-256 against
`reports/ep5-w6-camera-test.zip` (zip SHA-256
`05ed45f507767472413093446bb1dd70dabe3427a3157adf150bd88046d0ba6a`).
**17/17 files byte-identical, zero mismatches** (`build/w6-regression/regression.json`,
`ok: true`, `mismatches: []`). CORE.BIN is used as the W6 card input
(scope `input-copy`), isolating packager/card-writer changes.

| File | Bytes | SHA-256 |
| --- | --- | --- |
| CORE.BIN | 13,600 | `c98e37565bcce7ac619fc0bca04d74e1fad9e095ee48b6d3762822c94af95f4d` |
| LUT.E5P | 3,076 | `b5c652afd05fa8cf03a9412d4e425c3203fbc25dfefa566ce61292cc4b2180fa` |
| MONO.E5P | 768 | `12ce1aa27e7762e3aed06a6a78150cdd9b45bca7a35d46ad989059724feebf40` |
| GRAIN.E5P | 1,836 | `be9d7c48237d88438617c75157f44bb7bf1df5df03589719245153db4d04afb0` |
| FILM0001.CFG | 68 | `41ab5532a109c88aaa25eba8ae20f160a907185cc558def943c3e2a6ed192ebf` |
| L0000001.LUT (17³) | 29,502 | `9c8062fdb5c9d53a0b58e57f8ad0f2cff981909f0c13b4de68e5f6dc2714a511` |
| L0000001.LUT (33³) | 215,646 | `0d57b049403579642f12a3bede8855aa945d2bcb66ca85c2b731f97370968524` |
| LIST.TXT (17) | 22 | `4275cd59…911` |
| LIST.TXT (33) | 32 | `70cca210aecdba64b4755cccd2807e8d7572cae7901c9033d3715ca66787d408` |
| LIST.TXT (mono) | 24 | `2d712e60870c0adc6e49d9adeac566faf73d6f0511b71835bd2f9b758bb01ef5` |

The additive packager changes provably do not perturb the existing four cards.

## 6. Tier regression and W8 validators

All tiers green; tier 2 and tier 3 each run **twice** with identical case counts
and no unexplained skips. Evidence under `build/evidence/`.

| Tier | Step | Cases |
| --- | --- | --- |
| 0 | host-card-contract | 62 |
| gui | native-card-gui | 5 |
| 1 | c-host-contract (incl. `test_ui_plugin`, `test_camera_ui`) | 92 |
| 2 | plugin-core-64-25 | 89 (64 photo + 25 malformed) |
| 2 | film-grain-target-6 | 6 |
| 2 | film-plugin-host | 4 |
| 2 | w5-boot-guard-target-18 | 18 |
| 2 | **ui-module-load-smoke** | **5** |
| 3 | native-core-integration | 6 |
| 3 | native-card-model | 9 |

Tier 2 total 122, tier 3 total 15. Second pass (`tier23-run2.json`) identical.

**MN103 UI-module load smoke** (`tools/verify_ui_smoke.py`, 5 cases): real
`ep5_plugin_load` loads/relocates `UI.ep5p` at two arena bases (`0x22000000`,
`0x22400000`) with identical results (relocation proven); a fixture owner core
publishes ABI v2 and drives the published ops vtable through navigation, LUT
enumeration (bank 1 #1, CRC `c0f4f7c5`), Film toggle (strength 256→240, 94%),
plugin gating, master-Off, config persistence (`EP5UI01` at `EP5LUT/UI.EP5`,
restored across reload, cfg state SAVED), GUI dispatcher exit→enter, stop-BUSY
while open, and negatives: bad package → `EP5_CORE_INVALID` (arena untouched),
stock v1 core → `EP5_CORE_UNSUPPORTED` (no registration), RAM-only store → full
lifecycle with zero store calls. IO balanced (open/close 1/1), starts 8 / stops 3.

**Five W8 validators re-run on W9** (`build/evidence/validators/*.json`, all
`physical_camera_test: false`, CPU revision `6adb3bef3623…`):

| Validator | Key result |
| --- | --- |
| key | dispatcher `0x7eab775c`, custom hook reached, args forwarded, exit→enter, passthrough, negative codes [4] |
| render | `Disp_LayerCustom 0x7e34e5ee`, param marshaled, draw service `0x7e354e62`, async post, frame80 restored, bad-pointer aborts |
| sd_write | write veneer `0x7e29159b`, msg `0x10003`, channel `0x22`, frame40 restored, direct-branch control |
| jpeg | entry `0x7e3f4884`, mode select `ctx+88==0x100F && gate 0x7e3ed3ca(ctx,3)==1`, frame16 restored, bad-ctx aborts |
| ui_event | 64 events, unknown rejected, stack/registers preserved, 2 ART dial callbacks selected |

## 7. CORE.BIN size gate

Production runtime core (`build_native_core.py build_runtime`, includes
`native_runtime.c` with the W8 hooks):

| Quantity | Value |
| --- | --- |
| CORE.BIN file (`package_bytes`) | 13,600 B |
| Initialized bytes | 13,536 B |
| **Runtime memory footprint** | **20,408 B** |
| Reserved slot `0x7e12a000–0x7e12f000` | 20,480 B |
| **Headroom** | **72 B** |
| Gate | `native_runtime.ld` `ASSERT(_ep5_core_memory_end<=0x7e12f000)` — **passed** |
| CORE.BIN SHA-256 | `c98e37565bcce7ac619fc0bca04d74e1fad9e095ee48b6d3762822c94af95f4d` |

20,408 B ≤ 20,480 B. The UI module is **not** linked into this core
(`core_bin_affected: false`); it does not consume the 72 B headroom.

## 8. Arena decision brief (for the user)

The camera-UI module works in the MN103 model but needs **30,044 B** of RAM, while
the camera's frozen free arena is only **4,096 B** (and a single module is capped
at **3,072 B**). Something has to give. Three options, in plain language, with
what we can actually prove today:

### Option A — slim or split the UI to fit on-camera

**What it means.** Shrink the UI so a usable piece fits under the 3,072 B module
cap, or keep a tiny dispatcher in the arena and stream the rest (menus, draw data,
color-wheel resources) from the SD card on demand.

**The numbers (measured from `UI.elf`, total text 23,088 B):**

| Subsystem | Text bytes | Share |
| --- | --- | --- |
| Color wheel (`lut_wheel*`, bake/draw/encode/decode) | 5,392 | 23% |
| Camera-UI core state machine (step/key/open/page/dial) | 2,701 | 12% |
| LUT job engine | 2,187 | 9% |
| Camera menu logic | 2,119 | 9% |
| Drawing | 1,862 | 8% |
| LUT menu | 1,820 | 8% |
| Look load | 1,318 | 6% |
| Config encode/decode | 1,203 | 5% |
| GUI dispatcher + bind | 761 | 3% |
| LUT bank/path | 672 | 3% |
| Other (libgcc 64-bit divide, plugin entry, helpers) | 3,053 | 13% |

The single largest function is `ep5_wheel_bake` at **2,627 B** — almost the entire
3,072 B cap by itself. A *usable* menu (core state machine + menu + LUT menu +
config + LUT job + look load, dropping the wheel and all drawing) is still
**≈11,300 B**, roughly **3.7×** the cap. So **slimming alone cannot produce a
usable on-camera menu under 3,072 B**; the only thing that fits is a dispatcher
stub (~761 B), which is not a usable UI.

**The split variant** (small dispatcher resident, resources/code read from SD on
demand) is *conceptually* possible but **not proven**: it needs an overlay loader
that does not exist, and SD reads in the key/render callback context are
constrained (SD writes are only legal in the FILEFGND task; read latency, cache
sync and re-entrancy in the render path are unverified). **Remaining forensics
unproven:** safe SD-read timing inside the dispatcher, cache coherency for
swapped code, and a relocation/overlay mechanism.

- **Evidence level today:** model-verified module; slim/split feasibility is
  *analysis only*, no on-camera proof.
- **Brick/failure risk:** low for slimming (pure code change, fail-closed load);
  the split variant carries medium risk because unproven SD/cache timing in the
  render path could hang or corrupt a frame.
- **Effort:** slimming to a stub is small but yields no usable UI; a real split
  overlay loader is a large new work item (forensics + loader + tests).
- **Remaining blocked:** usable on-camera menu under 3,072 B is not achievable by
  slimming; split needs unproven forensics.

### Option B — enlarge or migrate the arena

**What it means.** Find a larger free RAM region in the stock firmware and move
the arena there, so the 30 KB UI fits without slimming.

**What must be proven first (stock-image forensics):** a candidate region must be
shown **free across the entire shoot / playback / firmware-update lifecycle**, not
just at boot. That means tracing every stock writer (ISP/DMA buffers, JPEG/ART
work areas, playback caches, update scratch) and proving none touches the
candidate region in any mode. **Proof-failure criteria:** any stock write into the
candidate region in any lifecycle phase, any DMA/cache aliasing, or any
update-path reuse invalidates the candidate. **Risk fails closed:** if the proof
is incomplete, the region is *not* used and the UI stays model-only — exactly the
current posture. No hardware-candidate region has been widened.

- **Evidence level today:** none for a larger region; the frozen 4,096 B arena is
  the only proven-free region. This option is *forensics-gated*.
- **Brick/failure risk:** **high** if done wrong — overlapping a live stock buffer
  can corrupt captures or brick an update. This is why it must fail closed.
- **Effort:** large (whole-lifecycle stock write tracing + validation), and it
  changes a frozen contract, which requires an explicit user decision.
- **Remaining blocked:** no proven larger free region; contract change not
  authorized.

### Option C — defer production, ship model + existing cards

**What it means.** Accept that the on-camera UI is not deployable yet. Ship the
four existing cards (lut-17, lut-33, lut-mono-33, film-grain) plus the model
evidence; keep the UI usable in the MN103 model (loader cap `0x40000`, 232,100 B
headroom) and defer the on-camera UI to a later decision.

- **Evidence level today:** **strongest** — the four cards are byte-identical to
  the proven W6 baseline (17/17), all tiers green, five validators green, UI
  model-verified. Everything shipped is already proven.
- **Brick/failure risk:** **lowest** — nothing new touches the camera; the frozen
  arena/ABI/caps are unchanged.
- **Effort:** minimal (this is the current state).
- **Remaining blocked:** on-camera UI only; deferred, not cancelled. W10 may later
  unlock A or B.

**Recommendation implied by the evidence:** C is the only option that is fully
proven and fail-closed today. A (slim) cannot yield a usable menu under the cap;
A (split) and B both need unproven forensics and, for B, a frozen-contract change.
The decision is the user's; W9 changes no frozen contract and keeps all three
flags `false` regardless.

## 9. Build and test commands

```bash
# UI module (independent E5P1, not CORE.BIN)
wsl --exec python3 tools/build_camera_ui.py --out build/ui-module

# Host UI module-boundary smoke
python -X utf8 -m unittest tests.test_ui_plugin -v

# MN103 UI-module load smoke (5 cases, model stack high-water)
wsl --exec python3 tools/verify_ui_smoke.py --out build/ui-smoke

# Parity tiers (tier 0/gui on Windows; 1-3 under WSL)
python -X utf8 tools/run_plugin_tests.py --tier 0   --out build/evidence/tier0.json --force
python -X utf8 tools/run_plugin_tests.py --tier gui --out build/evidence/gui.json --force --allow-blocked
wsl --exec python3 tools/run_plugin_tests.py --tier 1-3 --out build/evidence/tier123.json --force
wsl --exec python3 tools/run_plugin_tests.py --tier 2-3 --out build/evidence/tier23-run2.json --force  # second pass

# Five W8 validators on W9
wsl --exec python3 tools/validate_key_hook_probe.py
wsl --exec python3 tools/validate_render_hook_probe.py
wsl --exec python3 tools/validate_sd_write_hook_probe.py
wsl --exec python3 tools/validate_jpeg_hook_probe.py
wsl --exec python3 tools/validate_ui_event_probe.py

# Packager regression vs W6 baseline (dev helper, gitignored)
wsl --exec python3 build/w6_regression.py
```

## 10. Remaining blockers (honest list)

1. **Production in-camera UI placement** — 30,044 B > 4,096 B frozen arena /
   3,072 B cap. **Awaiting W10's placement/split/slim conclusion and the user's
   arena decision (A/B/C above).** Not final-blocked.
2. **W8 hook3 rename/delete/mkdir veneers** (`0x7e1c8dac` family) — blocked, not
   implemented.
3. **W8 hook4 §4.4** full mode matrix / YC layout / real REC-path dynamic execution
   — partial/blocked; `EP5_PHOTO_GENERIC_JPEG` stays `0`; no guessed constants.
4. **Physical stack / camera evidence** — blocked; model stack high-water 896 B is
   the available substitute.

`physical_camera_test: false`, `installable: false`, `camera_ready: false` —
unchanged, and no gate was relaxed.
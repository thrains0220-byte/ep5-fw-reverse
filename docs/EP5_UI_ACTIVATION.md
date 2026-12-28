# EP5 In-Camera UI 激活 V1（W12）

分支 `thrains0220-byte/ep5-w9-ui-integration`，W12 起点 `8705c76`。

状态图例：**proven-static** = 固定镜像/链接产物反汇编证明；**proven-model** =
固定镜像在 E-M10 MN103 CPU 模型（`6adb3bef`）或宿主模型上执行证明；**blocked** =
现有证据不足，fail-closed。

证据级别仍是 `model-verified`：`installable=false`、`camera_ready=false`、
`physical_camera_test=false`。不推送、不建 PR、不改远端、不执行固件、不连相机、
不写真实存储卡。

W11 把 30 KB 的相机 UI 模块静态放进了 `0x7e120080–0x7e128000`，但核心仍然只发布
ABI v1，`ep5_plugin_start` 返回 `EP5_CORE_UNSUPPORTED`，Stage1 也没有任何调用点——
UI 是**待机**的。W12 补的正是这条激活链。

## 1. 服务发布（proven-static + proven-model）

`firmware/core/photo_core.c` 现在定义 `const struct ep5_core_api_v2 ep5_core_api_v2`：

| 字段 | 值 | 说明 |
|---|---|---|
| `v1.bytes` / `v1.abi` | `24` / `1` | `struct ep5_core_api` 与 `EP5_CORE_ABI` 原样 |
| `v1.capabilities` | `0x3F` | 原 v1 五位不变，加 `EP5_CAP_CAMERA_UI_V2`（bit 5） |
| `v2_bytes` | `40` | `sizeof(struct ep5_core_api_v2)` |
| `camera_ui_register/unregister/service_query` | 非空 | 服务 id `2` |

`env->api` 仍然指向 `v1` 前缀（`EP5_CORE_API_V1`），所以 v1 插件的
`abi==1`、`bytes==sizeof`、`capabilities & required` 三项检查与 W11 完全一致；
`tests/test_ui_service.py::v1_plugin_compatibility` 和 W9 的 `ui-module-load-smoke`
都覆盖这一点。

`ep5_camera_ui_service_publish()` 在核心入口做**运行时自检**：v1 前缀大小/ABI、
v2 大小、capability 位、三个服务入口缺任何一个就让 `ep5_core_start` 返回 0——
坏构建不能悄悄退回 v1 表面。

`tools/build_native_core.py::build_runtime` 再从 **CORE.BIN 原始字节**里把
`_ep5_core_api_v2` 的 10 个字读回来（不是读源码），`tools/audit_ui_final.py`
对这份读数做门禁。

## 2. 内存（proven-static）

W10 的拆分方案：`state.scratch` 4,096 → **3,200 B**，释放 896 B，加上原有 72 B
headroom 共 968 B 预算给服务。

| 项 | W11 | W12 |
|---|---|---|
| `state.scratch` | 4,096 B | **3,200 B**（最大模块 LUT.E5P 3,076 B，余 124 B） |
| CORE 内存足迹 | 20,408 B | **20,404 B** |
| CORE 槽 `0x7e12a000–0x7e12f000` | 20,480 B | 20,480 B（余 **76 B**） |
| CORE.BIN 文件 | 13,600 B | **14,460 B** |
| 4 KiB arena `0x7e12f000–0x7e130000` | 未改 | 未改 |
| UI 区域 `0x7e120080–0x7e128000` | 30,160 B 静态 | 未改（同一 `ui-static.bin`） |

Stage1 侧：链接后 **initialized 5,832 B / memory 6,064 B**，`0x7e128010–0x7e12a000`
（8,176 B）窗口余 2,112 B；wave1 的 8 个补丁点与 W10 安全区未动。

真正的约束是"缓存/文件堆"那条：`state.scratch` 只暂存卡上模块文件，`read_file`
在容量处停止，超长模块加载失败而**不会**越界。校验放在
`native_runtime.c`（`ep5_assert_scratch_*` 编译期断言）和
`build_runtime`（读 `#define` 且要求恰为 3,200）两处。

## 3. 调用点（proven-static + proven-model）

`firmware/core/stage1.c::ep5_core_file_tick` 现在是：

```
advance(EP5_RUN)
ep5_ui_owner_tick(ops)     /* W12 调用点 */
ops->file_tick()           /* 原来的启动/文件任务 */
```

`build_stage1` 反汇编断言 `_ep5_ui_owner_tick` 在 `_ep5_bootstrap_tick` 之前、
且在该函数**第一个间接调用之前**出现——即"服务已发布并且 UI 已启动"发生在任何
卡操作之前。

一次 `ep5_ui_owner_tick()` 做的事：

1. 把 owner 自己的 `struct ep5_look_io` / `struct ep5_camera_ui_store` 交给核心；
2. 核心此时才决定是否启动：`core->phase == EP5_PHOTO_IDLE` 且启动表 `ACTIVE`，
   然后 `ep5_core_plugin_env()` 发 env（owner 单调递增）、`ep5_camera_ui_init()`
   的 mount 租约来自 `state.medium`、effect 数来自 `startup.core.count`，
   最后调用 `EP5_UI_BASE` 的静态入口；
3. 只有拿到注册后的 vtable 才回填 `activation.ops/ctx`，并且**只在没有拍摄在飞时**
   回填——拍摄/排空/终态回调期间 owner 拿不到 vtable；
4. owner 用这个 vtable 驱动 `step()`（模块自己的文件工作）和 `draw()`。

服务上下文固定为 `EP5_UI_BASE + EP5_UI_CTX_OFFSET`（= 26,080 = 静态镜像的
initialized 长度）：`plugins/ui/plugin.c` 的 `state` 是镜像 `.bss` 的第一个对象，
`build_ui_static.py` 断言 `_state == EP5_UI_BASE + initialized_bytes` 并把该值
与 `native_api.h` 的 `EP5_UI_CTX_OFFSET` 对齐，镜像一动构建就失败。

## 4. 文件与 SD 写纪律（proven-static + proven-model）

- 卡 I/O 在 `firmware/core/ui_owner.c`：模块给的是卡内相对名
  （`EP5LUT/INDEX.EP5`、`EP5LUT/L0000001.LUT`、`EP5LUT/B0n/Wss.EP5`），
  只有 `C:\EP5MODS\` 这一条根是镜像证明过的，因此统一加 `C:` 前缀并把 `/` 换成 `\`。
- 配置存储 `EP5LUT/UI.EP5`：写 → 关闭 → **读回比对** 才算成功。rename 仍未定位
  （W8 hook3 目录家族 blocked），所以发布是"读回校验"而非原子：断电写坏时记录
  自带的 header/payload CRC 会拒绝它，读绝不回写。
- SD 写只用 `boot->write`，实现是 W8 证明过的 write veneer `0x7e29159b`
  （FILEFGND msg `0x10003`、channel `0x22`、`ret […],40`）。它的消息路径**同步**
  阻塞到 FILEFGND 完成，因此只有 `ep5_ui_owner_tick()`（文件任务）能到达它；
  按键入口只入队、绘制只读 RAM。
- `EP5_PHOTO_GENERIC_JPEG` 仍为 `0`，标准 JPEG pre-encode 入口未接线。

## 5. 按键 / 绘制（契约接通，原厂绑定 blocked）

`firmware/core/ui_owner.c` 的 `.ui_hooks` 段（`stage1.ld` KEEP，不会被 GC 丢掉）
提供三个入口，形状就是 W8 证明过的契约：

| 入口 | W8 证据 | 行为 |
|---|---|---|
| `ep5_ui_owner_event(event,param)` | hook1 分发器 `0x7eab775c` 事件表 | `0x9004/06/08/0a/0c/0e/12/14/16` 入队为按键，`0x9031/0x9032` 为拨盘 detents；关闭时只有 OK（`0x900c`）打开菜单 |
| `ep5_ui_owner_release(reason)` | 半按/回放/关机/失焦 | 直接转发给 `ops->release`，调用方随后照原样转给原厂 |
| `ep5_ui_owner_surface(surface)` | hook2 `Disp_LayerCustom 0x7e34e5ee` | 借入 `fill/text` 表面，重绘发生在上面的文件任务里 |

未知事件不入队、`foreground` 每次都由模块自己给出（`ops->foreground`），所以换了
卡或页面回退后的陈旧事件自然被拒。

**仍未接线**：把这三个入口挂到真实分发器/绘制服务（GUI 对象表 `0x602bedd0` 等）
属于 W8 的 producer 步骤，`0x7e1c8dac` 目录家族（rename/delete/mkdir）也仍未定位。
因此随包固件是"开机后台激活 UI 服务"，真机按键还不会弹菜单；这一条写在报告
"剩余 blocked"里，没有放宽任何断言。

## 6. 失败回退（proven-model）

启动被拒（模块返回负值、`ep5_plugin_start` 返回 UNSUPPORTED、注册后查不到 ops、
env 发放失败）走同一条路：撤销注册 → `ep5_core_env_revoke()` 收回 owner →
`phase=FAILED` → **本启动只尝试一次，永不重试**。宿主用例
`failure_falls_back_to_stock` 检查：`phase=FAILED`、无 vtable、`retries` 停在 1、
owner 槽清空、后续 tick 不再尝试。拍摄链路完全没被触碰（模型里 7 个场景照旧全绿）。

## 7. 验证

| 项 | 结果 |
|---|---|
| tier 0 `host-card-contract` | 62 例 |
| tier gui `native-card-gui` | 5 例 |
| tier 1 `c-host-contract`（含 `test_ui_service` 11 例） | 110 例 |
| tier 2 | 122 例（第二遍一致） |
| tier 3 | 15 例（第二遍一致） |
| W8 五个 validator | key / render / sd_write / jpeg / ui_event 全通过 |
| W9 UI host smoke | `tests.test_ui_plugin` + `tests.test_camera_ui` 通过 |
| W9 UI MN103 smoke | 5 例通过 |
| W10 内存审计 | `aligned_word=0`、`imm32=0`、`encoding=3` |
| 四卡重建 | 17/17 与 W6 基线一致 |
| 原生模型 fast（scenario 1–6） | UI `published=1`、`phase=RUNNING`、`mount=1`、`retries=1`；拍摄场景指标不变 |
| 原生模型 full-frame（scenario 0） | 通过，`codecs`/`frees` 与 W11 一致 |
| `audit_ui_final.py` | 见 `build/w12/audit.json`（含 W12 activation 六项） |

## 8. 复现

```bash
# WSL（tier 2/3、native 构建、审计）
wsl --exec python3 tools/run_plugin_tests.py --tier 2-3 --out build/evidence/w12-tier23.json --force
wsl --exec python3 tools/verify_native_core.py --out build/w12/native
wsl --exec python3 tools/verify_native_core.py --out build/w12/native --full-frame --reuse-build
wsl --exec python3 tools/audit_ui_final.py --build build/w12/native --out build/w12/audit.json
# Windows（tier 0/1/gui）
python -X utf8 tools/run_plugin_tests.py --tier 0 --out build/evidence/w12-tier0.json --force
python -X utf8 tools/run_plugin_tests.py --tier 1 --out build/evidence/w12-tier1.json --force
python -X utf8 -m unittest tests.test_ui_service -v
```

## 9. W13：原厂按键/绘制绑定（追加）

W12 的激活链没有改动；W13 曾把 `ep5_ui_owner_key` 与
`ep5_ui_owner_render` 接到 W8 已证的两个原厂 site。**Ticket 04 Prefactoring 已移出废弃自绘覆盖层的 `Disp_LayerCustom` 渲染 hook（下文为 W13 历史记录）**，仅保留按键 hook 与核心服务契约：

| site | stock 形态 | W13 |
|---|---|---|
| `0x7eab7b61` | `call 0x7eab7761,[d2,d3,a2,a3],48` | 5 字节跳转到 `_ep5_key_entry`；未接管的事件原样重放该 call |
| `0x7e34e5ee` | `mov a0,(32,sp)` + `mov 1,d0` + `mov 0x7e4b6984,a0` | 5 字节跳转到 `_ep5_render_entry`；veneer 先问 owner，再重放三条前缀回 `0x7e34e5f8` |

`ep5_ui_owner_tick` 新增 `armed`：只有拿到 RUNNING vtable 的 idle tick 才 arm；
拍摄/排空/失败的 tick 会 disarm 并清空按键队列。两个决策函数都返回 0（交还原厂）
除非 owner 已 arm、菜单在前台并且绑定了可绘制 surface；按键路径不做文件 I/O。

CORE.BIN、ABI v1、UI 安全区与 4 KiB arena 均未改动（CORE 仍 20,404/20,480 B）。
契约、证据分级、测试与仍未绑定项见 `docs/EP5_UI_HOOK_BINDING.md`。真机仍看不到
菜单：交付镜像没有原厂 OSD surface 提供者（字体/缓冲/像素格式未证明），按键按
设计保持原厂语义。

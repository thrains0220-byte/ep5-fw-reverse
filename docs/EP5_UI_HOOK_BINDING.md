# EP5 机内 UI 按键/绘制绑定 V1（W13）

> **Ticket 04 Prefactoring 备注：** 废弃自绘覆盖层的 `Disp_LayerCustom` 渲染 hook（`_ep5_render_entry` / `ep5_ui_owner_render`）已从主线移除，`0x7e34e5ee` 保持原厂字节；按键 hook（`0x7eab7b61`）与本文其余 W13 历史记录保留。

分支 `thrains0220-byte/ep5-w13-ui-hooks`，基线 `bcbe5cc`（W12 激活门禁），
合入 W12 最终 tip `f87d54d` 后交付。状态图例：**proven-static** = 固定镜像
反汇编/链接产物证明；**proven-model** = 固定 MAIN 叠加镜像在 E-M10 MN103 CPU
模型（`6adb3bef`）上执行证明；**blocked** = 证据不足，fail-closed。

证据级别仍是 `model-verified`：`installable=false`、`camera_ready=false`、
`physical_camera_test=false`。不推送、不建 PR、不改远端、不执行固件、不连接相机。

W12 让 CORE.BIN 发布 `EP5_CORE_CAMERA_UI`、Stage1 在文件任务里启动模块，但
`ep5_ui_owner_event/render` 没有任何调用点——真实按键进不了 owner 队列，真实绘制
也到不了模块。W13 补的是这两个**原厂 site 的绑定**，用补丁点而不是重构。

## 1. 按键绑定 `0x7eab7b61`（proven-static + proven-model）

W8 hook1 记录的 GUI 消息循环分发点：

```
7eab7b4f  mov (396,sp),d0        ; 事件（消息[0]）
7eab7b53  mov (408,sp),a1        ; 参数2 = &消息[12]
7eab7b57  mov (412,sp),d1        ; 参数1 = 消息[16]
7eab7b5b  mov (0x602bedd0),a0    ; GUI 控制器对象
7eab7b61  cd 00 fc f0 30         ; call 0x7eab7761,[d2,d3,a2,a3],48
7eab7b66  ...                    ; 读新状态 + 刷新
```

`0x7eab7b61` 的 5 个字节正好是 profile 的 `dc <disp32>` 跳转宽度，构建把这条
**call** 本身改成到 `_ep5_key_entry` 的入口（`stock_identity.PATCH_SITES` 第 9 项）。

veneer（`firmware/core/native_veneers.S`）：

1. `save_all` 先把 `d0/d1/a0/a1/d2/d3/a2/a3/mdr` 存进自己的 64 字节帧；
   `save_all` 最后一拍把 `mdr` 写回 `d0`，所以下面必须从帧里**重新装回**
   `(24,sp)→d0`（事件）与 `(28,sp)→d1`（参数1）。这一步是 W13 实测发现的：
   不重装时 owner 永远看到事件 0，任何键都不会被 UI 接管。
2. `call _ep5_ui_owner_key,[],0`，返回 1 = UI 接管，0 = 交还原厂。
3. 0 → `restore_all` 后按原样重放
   `call 0x7eab7761,[d2,d3,a2,a3],48`，再 `jmp 0x7eab7b66`；
   1 → `restore_all` 后直接 `jmp 0x7eab7b66`（跳过原厂状态机，但保留
   状态读取与刷新序列）。

`ep5_ui_owner_key`（Stage1 内）只读 owner 状态并写 2 项队列，**不做文件 I/O**：

| 条件 | 结果 |
|---|---|
| 未 arm（拍摄/排空/启动失败/无核心） | 0，原厂 |
| 未绑定可绘制 surface | 0，原厂（画不出来的页面不抢键，OK 也不会打开隐形菜单） |
| 非控制器事件（含 `0x9123` 之类未知码） | 0，原厂 |
| 菜单关闭，且不是 OK(`0x900c`) | 0，原厂 |
| 菜单关闭 + OK | 1，入队后由文件任务 `open()` |
| 菜单前台 + 上/下/左/右/OK/BACK/拨盘 | 1，入队 |
| 队列满（2）且前台 | 1，丢弃该次突发（不让原厂在自定义页上动作） |

队列只由 `ep5_ui_owner_tick()`（FILEFGND 文件任务）消费：打开/关闭、上下选择、
确认、返回、Film 开关、插件开关、LUT 枚举页都在那里落到模块 API 上；拍摄期间
`ep5_camera_ui_service_tick` 不再发 vtable，owner 在下一拍 **disarm 并清空队列**，
所以拍摄中所有键（含 OK）都保持原厂语义。

## 2. 绘制绑定 `0x7e34e5ee`（proven-static + proven-model）

`Disp_LayerCustom` 入口的三条指令被 5 字节跳转覆盖：

```
7e34e5ee  43 20              mov a0,(32,sp)      ; 命名参数指针
7e34e5f0  80 01              mov 1,d0
7e34e5f2  fc dc 84 69 4b 7e  mov 0x7e4b6984,a0   ; api 名字串
7e34e5f8  cd f9 f6 00 04      call 0x7e34dcf1...
```

veneer `_ep5_render_entry`：`save_all` → `call _ep5_ui_owner_render,[],0`
→ `restore_all` → 原样重放上面三条指令 → `jmp 0x7e34e5f8` 回到原厂函数体。
因此原厂函数体、它的 80 字节帧和 `ret [d2,d3,a2,a3],80` **完全没有被替换**。

`ep5_ui_owner_render` 的判定（全部不成立就返回 0，原厂画面原样）：

| 条件 | 结果 |
|---|---|
| 未 arm / 无 surface / 无 draw 入口 | 0 |
| 菜单在后台（`foreground==0`） | 0，原厂拥有屏幕 |
| 前台 + surface 合法 + `draw()` 返回 >0 | 1，页面画入借用的 surface |
| 前台但模块拒绝（页关闭、surface 小于 24×9 等） | 0，原厂 |

绘制发生在 `Disp_LayerCustom` 调用者的任务里，也就是原厂显示更新的合法调用
上下文；owner **不保存** surface 内部指针，只在这一次调用期间借用。任何情况下
原厂函数体都会继续执行并投递它自己的层更新（W8 hook2 的异步消息）：所以
“绘制失败回 stock”不是一条分支，而是**始终保留原厂画面**。重入由 `drawing`
标志挡住；这条路径同样没有文件 I/O 与阻塞调用。

## 3. 构建门禁（append-only）

- `tools/stock_identity.py`：`PATCH_SITES` 追加
  `(0x7EAB7B61,"cd00fcf030","_ep5_key_entry")`、
  `(0x7E34E5EE,"43208001fc","_ep5_render_entry")`；整镜像 SHA/region 校验不变。
- `tools/build_native_core.py`：新 site 用同一 5 字节跳转形态写入；
  `check_ui_hook_binding()` 从**链接后的反汇编**断言
  veneer 存在、stock 目标为 `0x7eab7761`/`0x7e34e5f8`、key veneer 的调用序列
  `owner_key → stock dispatch`、事件/参数在 `save_all` 之后被重新装回、
  render veneer 精确重放三条前缀并跳到 `0x7e34e5f8`、两个决策函数都不直接
  调用文件/延时入口。
- `tools/audit_ui_final.py`：追加 `ui_hook_key_binding`、`ui_hook_render_binding`、
  `ui_hook_sites_patched` 三项检查（W11/W12 的检查一条未改）。
- `tools/run_plugin_tests.py`：tier 3 追加 `ui-hook-binding` 步骤与
  W13 源码哈希；W12 的 tier 2 fixture/step 未改。

## 4. 测试（proven-model）

宿主（`tests/fixtures/ui_service_host.c`、`tests/test_ui_service.py`，8 个新用例，
链路是真实 core service + Stage1 owner + 真实模块）：

| 用例 | 证明 |
|---|---|
| `key_binding_consumes_and_passes_through` | 未知码/关闭非 OK 原样回 stock；OK 入队（不内联执行）；文件任务才应用；key 调用本身零卡 I/O |
| `key_binding_navigates_and_confirms` | 打开 ROOT → FILM 行 → 进入 → Film ON → 左键 94% → BACK；PLUGINS 页条目与开关 |
| `key_binding_opens_the_lut_enumeration` | ROOT 的 LUT 行进入枚举页，LUT 引擎 BACK 回 ROOT |
| `key_binding_closes_to_stock` | ROOT 上 BACK 关闭菜单；之后 UP/BACK 回 stock，OK 可再开 |
| `key_binding_requires_a_surface` | 无 surface 时 OK 不消费，菜单不会“隐形打开” |
| `key_binding_rejects_during_capture` | 拍摄 tick 后 disarm、清队列；按键/绘制全部回 stock；idle tick 重新 arm |
| `render_binding_draws_the_page` | 关闭不画；前台由显示 site 画；无需按键也能重绘当前页 |
| `render_binding_falls_back_to_stock` | 模块拒绝绘制时不写 surface、报告 stock |

MN103 模型（`tools/validate_ui_bind_probe.py` + `tests/fixtures/ui_bind_target.c`，
真实叠加镜像 + 真实 cave veneer + 真实 `Disp_LayerCustom`）：

- 阶段 A（目标 ABI 上的 owner 决策）：`armed`、未知码/关闭导航回 stock、OK
  入队、后台不画、前台画 1 次、拍摄 disarm 并清队列、idle 重新 arm、
  拒绝绘制报告 stock 且 surface 零写入、BACK 被接管；
- 阶段 B（真实分发 site）：合成的原厂控制器对象/描述符/回调表，
  `0x9123` 这类 UI 不认识的事件抵达 `0x7eab7761`，回调收到
  `(object,0x9123,param1,param2)` 与调用前**完全相同**；关闭 OK、前台 DOWN/BACK
  不进入原厂；拍摄中的 UP 回到原厂；`object[1]`/`object[8]` 保持；
- 阶段 C（真实 `Disp_LayerCustom`）：前台经 veneer 进入原厂函数体，
  surface fill/text 计数增长，`0x7e354e62` 仍收到 `d1=6`、`a1=0x7e4b662a`
  与栈内整理结构的投递，`ret` 后 SP 复原；后台/拍摄/无 surface/拒绝绘制四种
  情况均不画且原厂投递照旧。

复现：

```bash
wsl --exec python3 tools/validate_ui_bind_probe.py --out build/w13/bind
wsl --exec python3 -m unittest tests.test_ui_service -v
wsl --exec python3 tools/run_plugin_tests.py --tier 2-3 --out build/evidence/w13-tier23.json --force
```

## 5. 仍未绑定 / blocked（本版不放宽任何断言）

1. **原厂 OSD surface 提供者**：交付镜像只绑定“谁提供 surface 谁就能画”的入口
   （`ep5_ui_owner_surface`）。真实 fill/text 需要原厂字体、OSD 缓冲所有权、
   像素格式与 cache 同步，W8 §2.5 已列为未证明；W13 不猜地址，因此交付镜像里
   没有 surface，**真机当前仍然看不到菜单**，按键也按设计保持原厂语义。
2. **重绘触发**：原厂刷新 `0x7eb17f23(d0=事件, d1=旧状态, a0=新状态, frame 64)`
   只在状态变化时动作；被 UI 接管的按键不改变原厂状态，所以 W13 不伪造状态字
   （该函数内部未展开，猜状态会越界）。surface 落地后仍需一个已证的重绘触发点
   （例如按 W7 适配层把 UI 作为原厂控制器对象的一个描述符状态）。
3. **按键产生任务与参数语义**：`0x7eab7b4f` 之前的消息产生者、`参数1` 的编码
   （拨盘 detents 是否直接就是 D1）仍未证明；当前透传原值，不做解释。
4. **真实显示任务消费**：W8 已证 `Disp_LayerCustom` 只投递异步消息；显示任务
   如何消费、层缓冲生命周期与 cache 维护仍未执行验证。
5. **真机全链路**：按键 → 状态对象 → 绘制 → 屏幕像素、拍摄期间的真实时序
   （当前 disarm 发生在下一个文件 tick，最多一个 tick 窗口）都未上机。

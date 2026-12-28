# ADR-0002：借鉴固定菜单表改写，在 Setup 下挂载独立菜单页

- 状态：已接受（2026-12-29 `/grill-with-docs` 共识，Q2=A）
- 相关文档：`docs/EP5_ART_UI_DISCOVERY.md`、`docs/EP5_UI_ACTIVATION.md`、`docs/EP5_UI_HOOK_BINDING.md`、`docs/EP5_ART_ROW_TEXT_RUNTIME.md`、`docs/ART_SLOT_AUDIT.md`、`NOTICE.md`

## 背景

此前机内 UI 尝试过两条路线，均卡在机身事实缺口上：

1. **自绘覆盖层 / UI owner 接管按键绘制**：W13 已把原厂按键分发点 `0x7eab7b61` 和绘制点接到 owner（含 `save_all` 后重装 `d0/d1` 的修正），但交付镜像始终没有已证明的原厂 OSD 字体/缓冲 surface 提供者，生产代码里“画不出来的页面不抢键”，因此画不出也测不到（`docs/EP5_UI_HOOK_BINDING.md`、`docs/EP5_UI_ACTIVATION.md`）。同时静态 UI 内存占用达 30,044 B 以上，逼近 32,640 B 窗口上限，且不能放进 4 KiB arena（`docs/EP5_UI_INTEGRATION_STATUS.md`）。
2. **借用原厂 ART 页 / slot 58 / ART 行改名**：W18–W20 围绕 ART 行桥、slot 58 发布和语言 bank 改名推进，但存在发布后在屏 ART 视图是否重读未证、`ep5_ui_owner_art_enter` 无生产调用方、半按/回放/关机退出通知链未闭合等问题（`docs/EP5_ART_ROW_TEXT_RUNTIME.md`、`docs/EP5_FILM_ART_PAIR.md`）。而且 ART 改名只是替换既有条目文字，不能新增独立 selectable ID，也无法给针孔 I/II/III 分别命名（`docs/ART_SLOT_AUDIT.md`）。

上游参考已经给出被机身验证过的替代范式：`cmdada/em10-fw` 的 `notes/menu.md` 与 `plugins/loader/hbui.c` 展示了操作原厂固定计数菜单表、接原厂菜单控制器的做法；`LumiMod/Luminol` 提供了插件化菜单与运行时结构参考（`docs/EP5_ART_UI_DISCOVERY.md`、`docs/CORE_PLUGIN_ARCHITECTURE.md`）。

## 决定

1. 借鉴 `cmdada/em10-fw` 与 `LumiMod/Luminol` 的菜单集成思路，**改写/扩展原厂固定计数菜单表，在 Setup（设置）菜单下挂载独立页面**，作为产品主线唯一 UI 方向。
2. **复用原厂 UI 渲染与按键生命周期**：绘制交给原厂行渲染器/字体/页面绘制链，按键、返回、失焦、退出与状态恢复尽量沿原厂菜单状态机走，不再自绘像素级覆盖层。
3. 跨机型只借架构，不借地址：E-M10 的菜单项结构、固定计数、跳转与保存/恢复机制需要在 E-P5 1.8 固定 MAIN（SHA-256 `dfe255e4…`）上重新定位并用字节级断言固定。
4. 菜单项数量尽量在既有固定计数内扩展或替换明确的空闲/目标项；涉及新增菜单 ID、语言资源表或计数修改时，必须同步证明字符串表长度、变体边界和拍照/录像分派，不拿未命名内部设置号充当菜单槽。
5. 遵守许可边界（Q6=A 同源纪律）：`em10-fw` 为 GPL-3.0（`NOTICE.md`），只作架构参考或隔离在工具/仿真侧使用，不把 GPL-3.0 源码混入 `firmware/` 生产固件源码树。

## 被拒方案与原因

- **继续投入自绘覆盖层**：原厂 surface 提供者的字体/缓冲/像素格式与 cache 同步未证明（`docs/EP5_UI_HOOK_BINDING.md` 第 147 行起）；静态 UI 体积也触碰 32,640 B 窗口红线。剥离覆盖层同时服务于 ADR-0001 的容量回收目标。
- **继续借用 ART slot 58 / ART 行改名作为产品菜单**：在屏视图重读、前台生命周期与恢复通知未闭合；把风格选择绑在 ART 滤镜上还会叠加原厂 ART 效果或受针孔子变体限制（`docs/EP5_FILM_ART_PAIR.md`、`docs/LUT_RUNTIME_AUDIT.md`）。
- **靠修改字符串表给针孔 I/II/III 分别命名**：原厂结构上是单条目三变体，改名不产生新 selectable ID（`docs/ART_SLOT_AUDIT.md`）。

## 后果与风险

- 正面收益：复用原厂绘制与按键状态机后，不再依赖未证明的 OSD surface 分配，也能把自定义页面从 ART 拍摄模式解耦，适合承载 Setup 下的风格列表、强度与开关（配合 ADR-0003 热换）。
- 待证明清单（全部当前为开放风险，不可写成已实现）：
  - E-P5 Setup 菜单表的准确地址、条目计数、行结构、注册/析构和语言资源 bank 指针布局（E-P5 属旧 `Menu_Viewer` 框架，见 `docs/OM_EMU_EP5_PORT.md`）。
  - 菜单项的持久化保存/恢复语义：改表后断电重启、恢复出厂或切换拍摄模式是否覆盖 RAM 表。
  - 固定计数下替换哪一项对用户最无侵入；若改计数或插入新项，字符串池/指针表越界与两种中文语言组（简/繁各 2,317 项等规模约束，见 `docs/ART_SLOT_AUDIT.md`）的一致性风险。
- 验证顺序受 ADR-0004 约束：先在离线 MN103/OSD 仿真或菜单探针中看到 Setup 页面真实渲染和按键往返，再申请上机验证。

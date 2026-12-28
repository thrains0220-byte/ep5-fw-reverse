# Spec: ep5-setup-quasilut-v1

> E-P5 1.8 原生 Setup 独立菜单页 + SD 可热换 Quasi-LUT（V1）  
> 基线：`76689b1`（`work/ep5-film`，针孔双 LUT 冻结为一次性探针）  
> 状态：已对齐（2026-12-29 `/grill-with-docs` Q1–Q10 + `/spec-and-tickets` 确认）  
> 安全声明：`installable=false`、`camera_ready=false`、`physical_camera_test=false`

## Problem Statement

E-P5 1.8 虽已跑通模型层插件基座与针孔双 LUT 离线包（`76689b1`），但存在四个核心痛点：
1. 早期“针孔 I/II”绑定原厂针孔菜单，不符合独立可操作 UI 的产品目标，且无法扩展更多风格与名称；
2. 强行自绘覆盖层（`Disp_LayerCustom`）缺少真实绘制面提供方与完整的半按/失焦/回放/关机通知，无法安全上屏；
3. 现有容量已贴边（Stage1 余 299 B、静态 UI 余 636 B、CORE 余 1,748 B、LUT arena 余 44 B），同时维护三条互斥配置既臃肿又难排查；
4. 缺少能看见真实画面与启动时序的离线仿真器，每改一次 UI 或启动链路都只能盲猜或冒险刷机。

## Solution

1. 冻结 `76689b1` 针孔双 LUT 为一次性真机管道探针，主线剥离互斥分支轻装推进；
2. 借鉴 `cmdada/em10-fw`（固定计数菜单表重定位）与 `LumiMod/Luminol`（`Setup → Others → Luminol`），在原厂 **Setup 菜单**挂载独立入口页，复用原厂渲染与按键生命周期；
3. V1 优先落地 **SD 可热换 Quasi-LUT**（基于 E-P5 原厂 3×3 混色矩阵 + 256 点亮度曲线），桌面 `.cube` 编译为定长参数包放 SD 卡 `EP5LUT/`，机内选谁就把哪组表写入原厂 RAM 副本，不重刷固件即可换风格，并保零延迟与实时取景；
4. 引入 MIT 架构思路的独立离线仿真器 `tools/ep5-emu`（绝不混入 GPL-3.0 代码），在碰真机前先跑通冷启、Setup 菜单可见可交互与热换状态验证。

## User Stories

1. As a 摄影师/机主, I want 在相机原厂 **Setup 菜单**里看到并进入独立风格页, so that 我不用记住针孔 I/II 对应关系或忍受黑屏/隐形按键。
2. As a 摄影师/机主, I want 在桌面把 `.cube` 转成轻量风格包拷贝到 SD 卡 `EP5LUT/` 即可在机内切换, so that 换风格不用反复刷机，且能兼顾零延迟与实时取景。
3. As a 摄影师/机主, I want 缺卡、坏表、CRC 失败或异常重启时自动退回原厂效果且不破坏拍摄与 ORF, so that 我外出拍摄不会丢片或死机。
4. As a 摄影师/机主, I want 半按快门、进入回放或关机时原厂行为立即优先, so that 自定义菜单永远不会抢快门或卡死机身。
5. As a 开发者/负责人, I want 在离线仿真器里先看到 E-P5 1.8 启动与 Setup 菜单首帧并注入按键验交互, so that 风险问题在刷机前就被暴露和拦住。

## Implementation Decisions

- **架构分层**：保留三层职责边界（最小引导 `Stage1` / 卡上核心 `CORE.BIN` / 独立风格与配置资产），平台层独占原厂挂接与 RAM 写入，业务数据不含固件地址。
- **UI 挂载契约**：放弃自绘覆盖层，改为在原厂 Setup 固定计数菜单表追加入口并按需要重定位到已验证空洞（cave）；具体地址、结构体字段和语言表引用以 Ticket 02 逆向证据报告为准。
- **热换数据契约（`EP5QLUT`）**：定长二进制包，含 magic、版本号、风格短名、3×3 混色矩阵（定点）、亮度曲线与 CRC32，无动态分配；读取仅发生在空闲任务，拍摄期间冻结当前选择并禁止写入 RAM 表。
- **空间与主线清理**：以 `archive/pinhole-probe-76689b1` 冻结针孔探针，主线剥离互斥的针孔双片与自绘覆盖层代码。
- **仿真与许可边界**：`tools/ep5-emu` 独立于 `firmware/`，按 MIT `flatpanda/om-emu` 分层设计（`loader` / `memory_bus` / `cpu` / `trace` + OSD/VSC stub）；严禁复制 `em10-fw` 等 GPL-3.0 代码，严禁把原厂 ROM/固件二进制提交进仓库。
- **安全与证据分级**：严格区分 `model-verified`、`emu-verified`、`camera-verified`；在真机验收前保持 `installable=false`、`camera_ready=false`、`physical_camera_test=false`；所有打包交付的 `先读.txt` 关键措辞、`manifest.json` 三安全标志与镜像哈希必须由**打包脚本硬检查**自动核验，不一致直接构建失败。

## Testing Decisions

1. **主接缝（端到端离线仿真）**：`ep5-emu` 载入构建出的候选固件容器 + 虚拟 SD 卡（`EP5MODS/`、`EP5LUT/`）→ 冷启至 Setup 菜单 → 注入方向键/OK/返回/半按 → 断言：渲染帧含独立入口页、退出/半按立即让行、选风格后原厂 RAM 矩阵/曲线副本匹配预期且无未对齐 trap、坏卡/CRC 失败/缺文件自动回原厂。
2. **数据接缝（宿主确定性校验）**：`EP5QLUT` 编译与校验工具（`.cube` → `EP5QLUT` 二进制 → 往返解码、CRC32、矩阵/曲线拟合误差 Delta E 报告与非法输入拒收）。

## Out of Scope

- 不做完整 3D LUT（17³/33³）直出与空间颗粒/光晕（留待 V2 Ticket 10）；
- 不做自绘全屏取景 HUD 覆盖层；
- 不做视频模式定制与多机型适配；
- 不在未获授权、缺官方恢复包与救援渠道前执行任何真机刷写；
- 不推送远端、不提 PR、不修改 `main`；不复制 GPL-3.0 代码或商业胶卷素材。

# ADR-0004：仿真先行——先离线跑通冷启与 Setup 渲染再上真机

- 状态：已接受（2026-12-29 `/grill-with-docs` 共识，Q4=A、Q6=A、Q9=A）
- 相关文档：`docs/OM_EMU_EP5_PORT.md`、`docs/EP5_ART_UI_DISCOVERY.md`、`docs/FINDINGS.md`、`docs/FILE_SERVICE_MAP.md`、`NOTICE.md`

## 背景

E-P5 的真机试错成本很高：2026-11-13 的 FULL-7 中性化包在模型里只验证了任务列表构造，真机却出现 ART 取景全黑、快门和正常关机失效、只能拔电池（`docs/NEUTRALIZATION_FAILURE.md`）。模型与真机的行为差异也已被上游记录佐证：E-M10 项目报告过 GUI 回调读卡导致真机冻结而模拟器未重现（`docs/FILE_SERVICE_MAP.md`）。Q9=A 因此明确：**先离线全通，再碰真机**。

本仓库目前有两类离线执行资产，能力边界不同：
1. **指令级探针 `tools/native_probe.py`**：固定 `6adb3bef…` 的 `em10-fw` MN103 CPU 引擎（GPL-3.0，见 `NOTICE.md`）可直接执行 E-P5 1.8 MAIN 的真实机器码，已证明大量原厂入口与插件行为；但它只跑有界片段，代码映像只读、未知/非对齐访问即停，不模拟完整显示合成与 GUI 桌面生命周期（`docs/FINDINGS.md`）。
2. **`flatpanda/om-emu`（MIT 许可）评估**：固定提交 `4b24000b0a17fde4a810952c3de4fd1ec046a77d` 的移植记录见 `docs/OM_EMU_EP5_PORT.md` 和 `docs/EP5_ART_UI_DISCOVERY.md`。已完成官方 1.8 解包且 MAIN SHA-256 与仓库既有解码镜像完全一致，facts 规则读出 `imageBase=0x7e101020`、`guiTask` 等部分事实；但**尚未在模拟器中画出 E-P5 菜单**：
   - 上游 `models.mjs` 未内置 E108，`board.family: 'E118'` 只是未验证占位；E-P5 没有 `0x9c100000` OSD 引擎，显示合成路径与已移植机型不同，是最大硬件缺口。
   - E-P5 属旧菜单框架，`listMenu=false`、`menuMemory=undefined`、`resLoader`/`guiCanvas` 等规则未匹配，部分端口规则靠 `OM_EP5_TOLERANT=1` 容错返回空值（研究用，未验证）。
   - 本机测试 Node 为 v24.14.0（上游 README 要求 Node 26），且上游 Windows 路径推导需 `fileURLToPath` 修补（目前只改在本地克隆中）。

## 决定

1. 引入 MN103 / OSD 仿真思路，以 **MIT `flatpanda/om-emu` 的架构**为参考和移植基座，离线优先跑通 **E-P5 1.8 冷启动 → 到达菜单环境 → Setup 独立菜单页真实渲染与按键往返**；先看到真画面（渲染帧/截图与状态断言），再改固件代码或申请上机。
2. **仿真器独立置于工具目录**（工具/外部研究目录，与 `firmware/` 生产固件树严格分离），**不把 GPL-3.0 代码（如 `em10-fw` 的 CPU/gen/ISA 源码或衍生探针）混入 `firmware/`**（Q6=A）。若继续使用 `em10-fw` 指令引擎做有界探针，仅保留在既有本地工具侧并履行 `NOTICE.md` 记录的 GPL 义务；生产固件只写本项目自研代码并只借架构思路。
3. 按 E-P5 自身证据重建仿真模型，不拿容错空值冒充通过：
   - 用 E-P5 自己的 MMIO census（INTC/定时器/VSC/显示输出寄存器，注意其外设主块在 `0x9a…` 等地址，而非照搬 E118 布局）替换占位的 `board.family`。
   - 针对旧菜单框架和资源加载器编写专用 facts 规则或显式 override，逐项去掉未验证的 `OM_EP5_TOLERANT` 假通过。
   - 由于无 `0x9c100000` 独立 OSD 引擎，从固件反汇编与运行时写追踪确认 GUI 合成/输出缓冲路径后，再断言 Setup 页面像素。
4. 上真机门槛（Q9=A）：除单元/模型测试外，Setup 菜单的进入、上下选择、左右调整、确认、返回/半按退出以及异常回原厂路径必须先在离线仿真中跑通，并提前准备官方 1.8 独立恢复卡。

## 被拒方案与原因

- **直接边刷机边调菜单**：每次镜像试错都可能付出黑屏、拔电池或恢复刷机代价，且失败时难以区分是菜单表错误、显示缓冲错误还是 REC/ISP 链路错误。
- **把仿真器代码直接塞进 `firmware/` 或链接进固件**：混淆运行目标与主机工具边界，并引入 GPL-3.0 污染生产固件或许可证不兼容（上游 `om-c-firmware` 公开仓库甚至无许可证）的合规风险。
- **把现有 `native_probe.py` 指令级通过当作 GUI 仿真完成**：指令探针没有运行完整 GUI 显示合成与资源加载生命周期，无法证明 Setup 菜单“看得见、退得出”。
- **照搬 E143/E118 的菜单/OSD facts 或占位 board**：`docs/OM_EMU_EP5_PORT.md` 已实测证明这些规则在 E-P5 上大量落空，强用只会得到自洽但虚假的仿真画面。

## 后果与风险

- 正面收益：菜单渲染、字库资源、按键消息分发和固定计数菜单表改写可以在不碰相机的情况下反复回放、截图比对和做故障注入；MIT 许可的仿真侧代码也便于独立维护与分享工具链。
- 主要风险是**移植工作量与仿真保真度**：E-P5 显示合成路径未知、字体/字符串槽加载函数尚未完全解析（`0x7e34a528` 等类型分派待分析），可能需要持续数轮以上的逆向与适配投入；Windows/Node 版本差异与本地补丁（`win-paths.mjs`、容错分支）需要规范化脚本并在文档中固定，避免依赖某台机器上的 `build/research/` 脏克隆。
- **仿真通过 ≠ `camera-verified`**：上游经验表明读卡冻结、硬件中断时序、真实 ISP 与缓存一致性在仿真器里可能不复现。仿真全通只是允许进入受控真机验证的前置条件，届时仍保持 `installable=false`、`camera_ready=false`、`physical_camera_test=false`，直到逐项机身验收完成。

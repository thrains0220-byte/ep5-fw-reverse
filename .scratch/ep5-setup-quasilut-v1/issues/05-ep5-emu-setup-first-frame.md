# 05: ep5-emu 推进至 E-P5 1.8 Setup 菜单可交互首帧

**What to build:** 在 `tools/ep5-emu/` V0 基础上补齐 E-P5 1.8 冷启到 Setup 菜单所需的最小定时器、中断、OSD/VSC stub 与按键事件注入，使仿真器能导出原厂 Setup 菜单真实渲染帧（PNG/framebuffer dump）并响应方向键/OK/返回/半按。
**Blocked by:** 02 (E-P5 1.8 Setup 菜单表与 Quasi-LUT RAM 热换契约调研), 03 (搭建 MIT 架构 tools/ep5-emu V0 离线启动 POC)
**Status:** ready-after-deps

- [ ] 在离线仿真器中完成 E-P5 1.8 冷启至原厂 Setup 菜单界面，无未处理的致命 trap
- [ ] 可导出可肉眼核验的 Setup 菜单首帧渲染结果（`emu-verified`）
- [ ] 支持注入方向键、OK、返回、半按快门事件并记录 UI 状态转移与帧变化
- [ ] 支持挂载虚拟 SD 卡目录（`EP5MODS/`、`EP5LUT/`）供后续端到端验收复用
- [ ] 保持无 GPL-3.0 代码导入，且不提交任何原厂固件/ROM 二进制

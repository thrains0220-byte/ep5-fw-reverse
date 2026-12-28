# 03: 搭建 MIT 架构 tools/ep5-emu V0 离线启动 POC

**What to build:** 在独立目录 `tools/ep5-emu/` 下建立自包含、干净许可（无 GPL-3.0）的离线仿真器 V0 骨架，打通 `loader` → `memory_bus`（含 32 位未对齐 trap 检测）→ `cpu` → `trace`（未实现 MMIO 统计与 OSD/VSC stub），附离线合成回归自测与距离 Setup 菜单首帧的精确缺口清单。
**Blocked by:** None (can start immediately)
**Status:** in-progress (`dispatch:ctx_496f731f2995`)

- [ ] 架构分层清晰，显式隔离于 `firmware/`，README 声明无 GPL-3.0 代码导入
- [ ] `.gitignore` 保护确保任何解包 `.BIN`/trace dump 不会误提交
- [ ] 合成固件自测覆盖容器/段加载、32 位未对齐 trap、MMIO 记录与安全停机上限并实跑通过
- [ ] 若本机存在原厂 E-P5 1.8 镜像则记录冷启至首个阻塞 MMIO/中断/OSD 点的实测 trace
- [ ] 列出距离“渲染 Setup 菜单首帧”的下一步最小缺口清单

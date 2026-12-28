# 04: 主线剥离互斥针孔双片与自绘覆盖层（Prefactoring）

**What to build:** 基于 `76689b1` 冻结后的新主线分支，剥离互斥的针孔双片（`EP5_PHOTO_PINHOLE_PAIR`）与自绘覆盖层 UI 分支，收敛为单一 Setup + Quasi-LUT 构建配置，释放 Stage1、静态 UI 与 CORE/arena 空间并锁回归门禁。
**Blocked by:** 01 (冻结针孔探针基线与领域文档), 02 (E-P5 1.8 Setup 菜单表与 Quasi-LUT RAM 热换契约调研)
**Status:** ready-after-deps

- [ ] 确认 `archive/pinhole-probe-76689b1` 仍完整可重现探针构建
- [ ] 主线仅保留单一主线构建配置，移除互斥分支编译路径与废弃自绘覆盖层死代码
- [ ] 实测并记录剥离后的 Stage1 / CORE / 静态 UI / arena 字节余量（对比 `76689b1` 的 299 / 1,748 / 636 / 44 B）
- [ ] 现有适用宿主与 MN103 构建回归门禁全绿，文档同步无过期互斥配置描述

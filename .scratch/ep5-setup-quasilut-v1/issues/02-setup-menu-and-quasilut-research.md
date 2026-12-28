# 02: E-P5 1.8 Setup 菜单表与 Quasi-LUT RAM 热换契约调研

**What to build:** 产出只读逆向调研报告 `docs/EP5_SETUP_MENU_AND_QUASILUT_RESEARCH.md`，查清 E-P5 1.8 Setup 固定计数菜单表结构、可重定位空洞（cave）、Pop Art II 3×3 矩阵与 Portrait −1/+1 两张 256 点亮度 LUT 的 RAM 副本/选表指针，以及最小定长 `EP5QLUT` 二进制格式草案。
**Blocked by:** None (can start immediately)
**Status:** in-progress (`dispatch:ctx_d7c8fbbd0312`)

- [ ] 核实本地原厂 E-P5 1.8 镜像可用性（缺失则显式标 `blocked`，不臆测地址）
- [ ] 定位或列清 Setup 固定计数菜单表的结构字段、语言表引用、重定位 cave 与两种挂接方案字节开销
- [ ] 追踪 3×3 矩阵与两张 256 点亮度 LUT 的 RAM 副本、共享关系、定点格式、Live View/拍摄/RAW 编辑路径及并发风险
- [ ] 输出定长无动态分配的 `EP5QLUT` 二进制格式草案（含 magic、version、CRC32）
- [ ] 每条结论明确标注 `proven-static` / `proven-model` / `inferred` / `blocked`，无 GPL-3.0 代码复制

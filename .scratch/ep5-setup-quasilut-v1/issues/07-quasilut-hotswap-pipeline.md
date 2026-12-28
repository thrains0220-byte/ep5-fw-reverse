# 07: 桌面 .cube→EP5QLUT 编译链与 Setup 菜单热换 RAM 表（Tracer Bullet 2）

**What to build:** 贯通桌面 `.cube` → `EP5QLUT` 二进制编译器/校验器（含 Delta E 拟合误差报告与非法输入拒收）、SD 卡 `EP5LUT/` 空闲预载、以及 Setup 菜单选定后将风格参数热写入原厂 3×3 矩阵与亮度曲线 RAM 副本的完整闭环。
**Blocked by:** 02 (E-P5 1.8 Setup 菜单表与 Quasi-LUT RAM 热换契约调研), 04 (主线剥离互斥针孔双片与自绘覆盖层), 06 (原厂 Setup 固定计数菜单表挂载独立入口页)
**Status:** ready-after-deps

- [ ] 宿主确定性测试覆盖 `.cube` → `EP5QLUT` 往返解码、CRC32、Delta E 拟合报告与坏输入拒收
- [ ] 至少 2 组可区分风格（如暖负片 + 高反差黑白）可在 `ep5-emu` 挂载虚拟 SD 卡下通过 Setup 菜单切换，无需重刷固件
- [ ] 切换后核验原厂 RAM 矩阵/曲线副本精确匹配目标 `EP5QLUT` 内容，选 `Off (stock)` 还原原厂值
- [ ] 缺卡、坏表、CRC 错或长度不符时自动回原厂且不阻塞拍摄；模拟拍摄期间冻结选择并禁止写入 RAM 表
- [ ] 证据级别标 `emu-verified`

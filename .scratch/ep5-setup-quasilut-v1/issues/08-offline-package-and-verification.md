# 08: V1 离线全链路验收与可部署卡包封装

**What to build:** 封装完整的 V1 离线候选 SD 卡包（`DCOLYMP/` + `EP5MODS/` + `EP5LUT/` + 独立 `RECOVERY/` + `SHA256SUMS` + `先读.txt`），并把“核对 `先读.txt` / `manifest.json` / 镜像哈希”固化为**打包脚本硬检查**（不一致直接构建失败），跑通正/负向端到端回归并确认恢复包完全独立于改版载荷。
**Blocked by:** 05 (ep5-emu 推进至 E-P5 1.8 Setup 菜单可交互首帧), 06 (原厂 Setup 固定计数菜单表挂载独立入口页), 07 (桌面 .cube→EP5QLUT 编译链与 Setup 菜单热换 RAM 表)
**Status:** ready-after-deps

- [ ] 独立容器解析校验所有 OE 块签名/校验和，除声明补丁点与静态区外 MAIN 与原厂 1.8 逐字节一致
- [ ] `RECOVERY/` 仅含原厂 1.8 镜像与对应指纹，不含任何 `CORE.BIN`、`LIST.TXT`、`EP5LUT/` 或插件
- [ ] 负面用例全过：缺卡、坏 `EP5QLUT`、CRC 错误、异常重启熔断回 stock、恢复卡独立性
- [ ] **打包脚本硬检查（build-fail gate）**：自动校验 `manifest.json` 三个安全标志（`installable` / `camera_ready` / `physical_camera_test`）、实际产物 SHA-256 哈希与 `先读.txt` 关键措辞/状态声明完全一致，任一不匹配直接非零退出构建失败（含负向单测：篡改标志/哈希/措辞必须报错拦住）
- [ ] 未经真机验证前保持三项安全标志为 `false`

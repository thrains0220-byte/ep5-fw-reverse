# 08: V1 离线全链路验收与可部署卡包封装

**What to build:** 封装完整的 V1 离线候选 SD 卡包（`DCOLYMP/` + `EP5MODS/` + `EP5LUT/` + 独立 `RECOVERY/` + `SHA256SUMS` + 逐条核对的 `先读.txt`），跑通正/负向端到端回归并确认恢复包完全独立于改版载荷。
**Blocked by:** 05 (ep5-emu 推进至 E-P5 1.8 Setup 菜单可交互首帧), 06 (原厂 Setup 固定计数菜单表挂载独立入口页), 07 (桌面 .cube→EP5QLUT 编译链与 Setup 菜单热换 RAM 表)
**Status:** ready-after-deps

- [ ] 独立容器解析校验所有 OE 块签名/校验和，除声明补丁点与静态区外 MAIN 与原厂 1.8 逐字节一致
- [ ] `RECOVERY/` 仅含原厂 1.8 镜像与对应指纹，不含任何 `CORE.BIN`、`LIST.TXT`、`EP5LUT/` 或插件
- [ ] 负面用例全过：缺卡、坏 `EP5QLUT`、CRC 错误、异常重启熔断回 stock、恢复卡独立性
- [ ] 人工逐条核对 `先读.txt` / README 与实际镜像行为完全一致（无 W18 式过期假陈述）
- [ ] 未经真机验证前保持三项安全标志为 `false`

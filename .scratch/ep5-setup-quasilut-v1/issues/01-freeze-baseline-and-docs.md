# 01: 冻结针孔探针基线与领域文档

**What to build:** 以 `76689b1` 创建仅本地轻量 tag `archive/pinhole-probe-76689b1`，沉淀统一术语表 `GLOSSARY.md`、4 份架构决策记录（`docs/adr/0001..0004`）、排障索引 `docs/TROUBLESHOOTING.md` 与 `README.md` 顶部导航，确保所有文档与 Q1–Q10 共识一致。
**Blocked by:** None (can start immediately)
**Status:** done (`dispatch:ctx_de47932582e1`, commit `ec17d48` on `thrains0220-byte/ep5-docs-adr`, local tag `archive/pinhole-probe-76689b1` -> `76689b1`)

- [x] 本地 tag `archive/pinhole-probe-76689b1` 指向 `76689b1`（不推送远端）
- [x] `GLOSSARY.md` 覆盖 `Quasi-LUT`、`3D LUT`、`Setup 独立菜单页`、`Needle-Probe`、`Stage1`、`CORE.BIN`、`EP5MODS`、`EP5LUT`、`ART 槽`、`model-verified` / `camera-verified`
- [x] `docs/adr/0001..0004` 完整记录背景、决定、被拒方案与风险
- [x] `docs/TROUBLESHOOTING.md` 汇总仓库已实证高频坑并指向一手文档
- [x] `README.md` 导航无过期矛盾陈述，保留三项 `false` 安全声明

# EP5 W11 最终 UI 集成（静态放置 + 候选包）

**证据级别：`model-verified`。** `installable=false`、`camera_ready=false`、
`physical_camera_test=false`。没有执行固件、没有连相机、没有写卡；真机全生命周期
trace 未做。

W11 把 W10 的结论（安全区 `0x7e120080–0x7e128000`）落成构建与交付：W9 的相机 UI
模块以固定基址静态写入 MAIN 覆盖镜像，和 Stage1 同一机制，不走 SD 流式装载，不占用
4 KiB arena，不改 ABI v1。

## 1. 放置契约

| 项 | 值 |
|---|---|
| 区域 | `EP5_UI_BASE 0x7e120080` – `EP5_UI_LIMIT 0x7e128000` = **32,640 B** |
| 模块需求（W9 审计值） | **30,044 B** = 25,964 initialized + 4,080 BSS |
| 静态镜像 | **26,080 B** initialized（text 23,200 + rodata 2,872 + data 8）+ BSS 4,080 = **30,160 B** |
| 入口 | `ep5_ui_static_entry == 0x7e120080`（零重定位，`.text.entry` 强制置首） |
| BSS | 由 `ep5_ui_static_clear()` 每次启动清一次；守位字在 `.data`，随镜像每次开机重载 |
| 余量 | 32,640 − 30,160 = **2,480 B** |
| 4 KiB arena | `0x7e12f000–0x7e130000` 未改，`EP5_ARENA_*` 未改 |
| CORE.BIN | 13,600 B 文件 / 20,408 B 运行footprint / 20,480 B 槽，余 72 B；UI 未链入 |

入口尾部的 116 B 是静态入口桩（清零 + 转发 + 固定入口跳板）+ 4 B 守位字，所以静态镜像
比 E5P1 包的 25,964 B 多 116 B；两者都远小于 32,640 B。

## 2. 构建入口与断言

- `tools/build_ui_static.py`：同一依赖闭包 + `firmware/core/ui_static.c`，固定基址链接，
  输出 `ui-static.bin/.elf/.s/.json`。断言：入口在基址、footprint ≤ 区域、rodata/data/BSS
  与审计模块一致、无残留重定位、纯 MN103 指令集、没有任何绝对操作数指向
  Stage1/CORE/arena。
- `tools/build_native_core.py build_stage1`：把 UI 静态区写进 `MAIN.overlay.bin`，并断言
  区域在原厂镜像里全 FF、下边界仍是原厂 `ret`（`0x7e120074: df c0 0c`）、
  `0x7e128000–0x7e128010` 零岛保持、0 个对齐字指向该区、以及与 stock 的差异不超出
  8 个补丁点 + Stage1 + UI 两个区域。`build_runtime` 断言 CORE.BIN/内存 ≤ 20,480 B、
  arena 仍 4,096 B。
- `tools/build_native_core_trial.py`：`compose()` 用 stock + 8 补丁 + Stage1 + UI 重建
  overlay 并要求逐字节相等，容器因此不可能夹带未声明修改；`ui_region.active=false`
  并记录原因。
- `tools/audit_ui_final.py`：打包前置门（18 项，含 W10 引用审计：0 aligned word、
  0 imm32、3 处已裁决编码巧合、`EP5_PHOTO_GENERIC_JPEG=0`）。
- `tools/package_ui_candidate.py`：生成 `build/ui-final/` 与候选 ZIP，先检查审计通过、
  所有相机标志为 false 才继续。

## 3. 复现

```bash
wsl --exec python3 tools/build_ui_static.py --out build/ui-static
wsl --exec python3 -m unittest tests.test_ui_static -v          # 7 例
wsl --exec python3 tools/verify_native_core.py --out build/w11/native
wsl --exec python3 tools/verify_native_core.py --out build/w11/native --full-frame --reuse-build
wsl --exec python3 tools/audit_ui_final.py --build build/w11/native --out build/w11/audit.json
wsl --exec python3 tools/build_native_core_trial.py \
  --stock data/ep5-stock/OLY_E_108_1800_0000_0000.BIN --build build/w11/native --out build/w11/trial
python -X utf8 tools/package_ui_candidate.py --build build/w11/native --trial build/w11/trial \
  --card build/w11/native/card-lut --audit build/w11/audit.json \
  --out build/ui-final --zip <reports>/ep5-ui-candidate.zip
```

## 4. UI 仍未激活（本版最重要的未完成项）

随包核心 `CORE.BIN` 只发布 ABI v1（capabilities 无 `EP5_CAP_CAMERA_UI_V2`，
`camera_ui_register`/`service_query` 不存在），而 UI 的 `ep5_plugin_start` 在缺少该能力时
返回 `EP5_CORE_UNSUPPORTED`；Stage1 也拿不到 UI 需要的卡 IO/挂载租约/配置存储。
所以本版把 UI **静态放进镜像并证明它不会破坏任何已装配区**，但**不调用它**：原厂菜单
保持原样。要真正显示机内 UI，需要：

1. 一个会发布 `EP5_CORE_CAMERA_UI` 的 v2 核心（CORE 槽只剩 72 B；W10 建议把
   `state.scratch[4096]` 右调到 3,200 B 释放 896 B，合计 968 B 预算）；
2. Stage1 侧构造 env/config 的调用点（窗口余量 3,532 B）；
3. 真机对该区的写前/写后快照（拍摄/回放/更新三条路径）。

这三项都不是本版能靠静态放置绕过的，列在报告的 blocked 里。

## 5. 回归（W11 结果）

tier 0 62 / gui 5 / tier 1 99 / tier 2 122 / tier 3 15，tier 1-3 连跑两次一致；
五个 W8 validator 全绿；W9 UI 模块 MN103 smoke 5 例 + host smoke 全绿；W10 内存审计
5 项与 16 canary 模型探针通过；LUT/Film 四卡重建 17/17 与 W6 基线逐字节一致。
详见 `reports/ep5-w11-ui-final.md`。

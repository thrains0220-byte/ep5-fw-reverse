# EP5 LUT Studio v2 — 使用指南

## 启动

```bash
python tools/run_lut_studio_v2.py
```

或打包为 EXE（需 PyInstaller）：
```powershell
$card = (Resolve-Path -LiteralPath 'looks/EP5-Personal-32-FX2.zip').Path
build\lut-studio-packenv\Scripts\pyinstaller.exe --distpath build/lut-studio-dist-v2 --workpath build/lut-studio-pyinstaller-v2 --specpath build/lut-studio-spec-v2 --paths . --add-data "$card;looks" --name EP5LUTStudioV2 --windowed --noconfirm tools/run_lut_studio_v2.py
```

双击 `EP5LUTStudioV2.exe`。请保留同目录的 `_internal` 文件夹。

## 在现有卡包加入个人 LUT

点「编辑 SD 卡包…」，默认打开随附的 32 款风格。也可以通过「打开卡包…」选用另一份已导出的三组 ZIP。

选一个 `.cube` 文件并填写机内短名。LUT 须使用显示 sRGB 输入和输出。Log、HDR 或其他色域的 LUT 需要先转换。

选择组别后，可以加入本组首个空槽，也可从列表选择要替换的 ART 槽位。点「另存卡包…」保存新的 ZIP。新包会继续留在编辑窗口，方便接着加入下一款。卡包的机内运行待真机验收。

## 生成原生基座卡包（EP5MODS）

右侧槽位面板底部有两个入口：

- **💾 EP5MODS 卡包（LUT 直出）…**：选已构建的 `CORE.BIN`、`LUT.E5P`、可选 `MONO.E5P`，并选 17³ 或 33³ 格点。色表由当前选中风格的原始 `.cube` 现场重编译（库中保存的 17³ 表只在 17³ 时直接复用），写入 `EP5MODS/LIST.TXT`（CRLF）、`LUT.E5P`、`L0000001.LUT`、`CORE.BIN`。
- **💾 EP5MODS 卡包（grain Film）…**：选 `CORE.BIN` 与 `plugins/film/build_variant.py` 产出的 grain-only `FILM_GRAIN.ep5p`（可附 `FILM_GRAIN.json`），设定颗粒强度。写入 `GRAIN.E5P` + `FILM0001.CFG`（`EP5CFG01`），空间 FX 全关、`scratch_bytes=0`；full 空间 FX 包（4,148 B）会被拒绝。

两个入口都不在 GUI 里交叉编译：MN103 二进制要用文档里的 WSL 命令先生成。发布前会校验 E5P1/核心布局、arena（资产插件 3,072 B、无资产 1,024 B、总 4,096 B）、清单语法与 SHA-256 读回；失败不留下任何目录。卡包仍标 `installable=false`、`camera_ready=false`，部署与恢复见[部署文档](EP5_DEPLOYMENT.md)。

超过 17³ 的源表在预览里会按所选格点重采样，33³ 预览镜像 `firmware/lut.c` 的四面体采样（宿主 C golden 哈希已纳入测试）。

## 界面布局

- **左侧**：胶片库，按分类标签（彩色负片/反转片/黑白/电影/自定义）
- **中央**：原图/效果分屏预览，拖动分割线对比
- **右侧**：7 个机内 ART 槽位卡片 + 固件生成按钮

## 工作流程

### 1. 导入风格

- 点击"导入 .cube"或 Ctrl+O，选择任意 .cube 文件
- 内置 19 种胶片风格已自动载入（Portra/Gold/Velvia/Ektar/CineStill/森山等）
- 拖放 .cube 文件到窗口也可导入

### 2. 预览

- 在左侧选择一个风格，中央即时显示效果
- 拖动分割线对比原图/效果
- 强度滑块调节 0–100%
- 可加载自己的照片（JPEG/PNG，需 sRGB 标记）

### 3. 绑定到 ART 槽位

7 个槽位对应机内 ART 菜单：

| 槽位 | 机内菜单名 | 操作 |
|---|---|---|
| 人像柔暖 | 柔焦效果 | 直接选 |
| 胶片色彩 I | 针孔相机 I | 右键切 I |
| 胶片色彩 II | 针孔相机 II | 右键切 II |
| 胶片色彩 III | 针孔相机 III | 右键切 III |
| 风景鲜艳 | 立体效果 | 直接选 |
| 电影色调 | 浓郁色调效果 | 直接选 |
| 森山黑白 | 负片冲印效果 | 直接选 |

选择风格后点击槽位的"绑定当前风格"按钮。

### 4. 旧版固定七槽固件

这个入口针对固定 ART 色度曲线。自定义三维 LUT、32 款卡包、色轮及颗粒皆使用前面的「编辑 SD 卡包…」入口。通用 SD 固件仍待实机验收。

生成物：
- `firmware/DCOLYMP/E1089999.BIN` — 可刷固件
- `kit/E-P5-1.8-Film-CUSTOM-7.zip` — 含固件 + 说明
- `kit/E-P5-1.8-STOCK-RECOVERY.zip` — 官方恢复包

历史固定版本的实机现象以[更新灯态](UPDATE_LED.md)、[首台验证](rc2-first-trial.json)及对应版本的说明为准。E‑P5 上曾观察到完成后保持均匀闪烁。原厂恢复记录见[机内同源显影对照](rc2-recovery-verification.json)。

## 能力边界

色度曲线（9 节点非线性）能表达：
- 饱和度缩放（浓艳/低饱和/漂白）
- 微偏色（暖/冷）
- 完全去色黑白
- 按亮度区间分段控制（阴影去饱和/中间调增强/高光保护）

不能表达：
- 色相旋转（红→橙）
- 亮度 S 曲线（高反差）
- 颗粒、暗角

黑白风格为纯去色；高反差请用机身对比度设置补足。

## .cube 导入说明

任意 .cube 文件会被投影到 Cb/Cr 两轴 9 节点曲线。投影会丢失色相旋转和亮度曲线部分，
但保留饱和/偏色取向。导入时显示误差报告（mean RGB error）。

误差 < 5：优秀（几乎完整保留）
误差 5–10：良好（取向正确，细节有损）
误差 10–20：近似（方向对，损失明显）
误差 > 20：较差（建议用机身设置补足）

## 技术机制

- 纯数据补丁（ROM 色度表 + 菜单改名）
- **原厂效果指针必须保持非零**：早前把 13 个效果指针清零的候选在真机上造成 ART 预览黑屏、快门无反应、关机卡住，见[事故记录](NEUTRALIZATION_FAILURE.md)与[全幅七片说明](FULL_7_FILM.md)。RC2 与后续安全版都保留原厂针孔效果
- 无新增可执行代码；与已真机验证的 RC2 同一机制，但只有对应该版本的真机记录才能主张 `camera-verified`
- 录像/共享模式全部重路由到原厂恒等表（模式 72 锚点）
- RAW (ORF) 完全不受影响
- 全幅 4608×3456，一次 JPEG 压缩

## 校验

构建后自动通过：
- 写入器隔离探针（7 照片模式变化，7 共享模式回原厂，其余 240+ 不变）
- 完整拍摄路径探针（7槽×3录像状态=21组）
- 菜单标签验证

## 文件索引

- `ep5studio/app_v2.py` — UI 主程序（含 `EP5MODS` 卡包对话框）
- `ep5studio/native_card.py` — 卡包写入/校验（CRLF 清单、arena、`EP5LUT01`/`EP5CFG01`、原子发布）
- `ep5studio/preview.py` — 17³/33³ 预览（33³ 镜像固件四面体采样）
- `ep5studio/firmware.py` — 固件构建接口
- `tools/build_native_card.py` — 命令行卡包生成（LUT 17³/33³、grain-only Film）
- `tools/verify_native_card.py` — 卡包校验（`--card` 静态 / `--build` MN103 模型）
- `tools/build_custom_full.py` — 自定义 7 槽构建器
- `tools/build_full_film.py` — 默认 7 槽构建器
- `tools/cube_to_hq.py` — .cube → 9 节点曲线拟合
- `tools/film_pack/verify_full_custom.py` — 自定义固件校验
- `tools/run_lut_studio_v2.py` — 启动入口

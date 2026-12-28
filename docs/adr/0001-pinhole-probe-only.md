# ADR-0001：针孔双 LUT 仅作一次性管道探针并冻结基线

- 状态：已接受（2026-12-29 `/grill-with-docs` 共识，Q1=A、Q8=A）
- 冻结锚点：提交 `76689b1f0b220dcde70fac9beade8c5e0928f016`（短 SHA `76689b1`），本地轻量 tag `archive/pinhole-probe-76689b1`（仅本地保留，不推送）
- 相关文档：`docs/EP5_FILM_ART_PAIR.md`、`docs/ART_SLOT_AUDIT.md`、`docs/NATIVE_FILM_PACK.md`、`docs/EP5_UI_ACTIVATION.md`

## 背景

`76689b1` 交付了针孔双片（`EP5_PHOTO_PINHOLE_PAIR=1`）SD 卡包制作工具：针孔 I 挂 Warm、针孔 II 挂 Silver（不可变启动表，Warm 后台预载）、针孔 III 保留原厂针孔，复用原厂菜单文字和按键，不改名、不显示自定义菜单、不接管取景。它的模型证据覆盖了组件配合，但从未连接相机，卡上 `EP5UI.STAT` 冷启记录、REC 请求到全尺寸 JPEG 的链路在真机上全部未证。

与此同时，继续把针孔当产品载体存在结构性限制：
- 针孔原厂链路自带空间暗角（`0x7e40115c` 效果链），`Off` 只关闭附加效果而不还原无滤镜中性画面（`docs/EP5_FILM_ART_PAIR.md`）。
- I/II/III 是同一菜单项的子变体（模式 73/106/108），不能独立改名，且色度表/模式与录像或其他模式存在共享边界（`docs/ART_SLOT_AUDIT.md`）。
- 双片构建的容量余量已经极窄：Stage1 **299 B**、静态 UI **636 B**、CORE **1,748 B**、LUT arena **44 B**，且默认与 ART 配置的 UI 链接有 RWX 警告（`docs/EP5_FILM_ART_PAIR.md`）。
- 独立自绘覆盖层路线缺乏已证明的原厂 OSD surface 提供者（`docs/EP5_UI_ACTIVATION.md`）。

## 决定

1. 以 `76689b1` 为锚点**严格冻结针孔范围**，用本地轻量 tag `archive/pinhole-probe-76689b1` 固定存档，不推送远端、不篡改该提交的历史证据与文档。
2. 针孔双 LUT 卡包只承担**一次性真机管道探针**角色，验证四件事：冷启动、FILEFGND 空闲调度与 `EP5UI.STAT` 写入、REC 拍摄请求触发、实际成片（JPEG）链路。检查判据沿用 `docs/EP5_FILM_ART_PAIR.md` 的“双片启动记录”（注意 `U` 末字段 `0007` 只代表双表就绪，不代表 JPEG 成片成功）。
3. 产品主线立即切回独立 UI（见 ADR-0002），**不再往针孔上加功能**。
4. 后续主线开发逐步剥离互斥的针孔分支（`EP5_PHOTO_PINHOLE_PAIR` 专用逻辑）与自绘覆盖层 UI 代码，释放 Stage1、静态 UI 窗口与 arena 空间；剥离后的容量与行为需重新离线构建验证。

## 被拒方案与原因

- **继续把针孔 I/II/III 扩成多风格产品菜单**：无法独立命名子变体、暗角与共享模式副作用难隔离，且针孔颜色机制（两条一维 Cb/Cr 曲线或附加插件处理）不适合作为通用胶片色彩载体（`docs/ART_SLOT_AUDIT.md`）。
- **在针孔双片上继续叠加菜单/强度/取景功能**：余量仅数百字节，且自绘覆盖层没有已证实的 OSD surface 提供者；叠功能只会同时放大容量和真机调试风险。
- **主线与针孔双分支长期并存、随包携带互斥开关**：增加 Stage1/CORE/UI 配对与配置组合爆炸；针孔探针完成后应归档而非维护成第二产品线。
- **为冻结基线重写或清理历史证据文件**：破坏可溯源性；归档用 tag 和 ADR 表达，历史文件原样保留。

## 后果与风险

- 正面收益：针孔范围封死，探针若上机只需回答“管道通不通”，产品主线不再被针孔语义和容量包袱绑架；剥离分支后预期可缓解 Stage1（余 299 B）和静态 UI（余 636 B）瓶颈（具体回收字节数以重链接实测为准）。
- 真机探针本身仍有未知风险：FILEFGND 先探测启动来源、接收返回 `-2` 才走空闲 tick；旧 `EP5UI.STAT` 可能残留，缺文件也可能是写失败（`docs/EP5_FILM_ART_PAIR.md`）。探针上机必须严格走独立授权与恢复流程，不属于本 ADR 的离线文档工作。
- `installable=false`、`camera_ready=false`、`physical_camera_test=false` 的事实声明在探针卡包上继续成立；历史提交标题中的“installable”或文档中的“可制作可刷写测试卡包”仅指容器可封装，**不表示已通过安装验收**。

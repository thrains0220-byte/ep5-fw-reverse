# 06: 原厂 Setup 固定计数菜单表挂载独立入口页（Tracer Bullet 1）

**What to build:** 参考 `cmdada/em10-fw` 固定计数表重定位方法（clean-room），在 E-P5 1.8 原厂 Setup 菜单中挂入独立入口页，复用原厂 UI 渲染与按键生命周期；在 `ep5-emu` 端到端验证可见、可进、可退、半按让行与无异常复位。
**Blocked by:** 04 (主线剥离互斥针孔双片与自绘覆盖层), 05 (ep5-emu 推进至 E-P5 1.8 Setup 菜单可交互首帧)
**Status:** ready-after-deps

- [ ] 候选固件容器中的 Setup 固定计数菜单表与 cave 重定位通过字节级与校验和门禁
- [ ] `ep5-emu` 渲染帧中可见独立入口页，可通过方向键+OK 进入、返回键退出
- [ ] 进入子页时注入半按快门/关机/回放事件，原厂行为立即优先，不抢键不黑屏
- [ ] 菜单列表展示基础风格占位与当前状态，且不依赖针孔 I/II/III 槽位
- [ ] 证据级别标 `emu-verified`，保持 `installable=false`、`camera_ready=false`、`physical_camera_test=false`

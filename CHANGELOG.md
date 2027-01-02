# 变更记录（Changelog）

本文件记录 ShotSnap 各版本的变更。版本号采用语义化版本（`MAJOR.MINOR.PATCH`），
发布版本与 Git 标签一一对应（`vX.Y.Z`）。日期均为本地日期。

## [1.2.3] - 2027-01-02

按外部质量评估报告的优先级修复版（PATCH）。

### 修复

- **另存为覆盖确认**：`_save_as` 此前仅在「扩展名归一化且目标为已存在 `.png`」时确认覆盖，直接选择已存在的 `.png` 会静默覆盖（数据丢失，P1）。现在写盘前统一判断目标文件是否已存在并弹确认框，拒绝则不写盘。
- **多显示器枚举降级可见提示**：显示器枚举失败/降级且仅保存合成图时，状态栏黄字提示并弹出「多显示器信息不可用」说明，不再无感知地缺少单屏文件。
- **CLI 延迟参数校验**：`--delay` 增加 `0-30` 范围校验，越界或非数字直接报错退出（原为静默截断到 30）。
- **slurp 几何参数校验**：新增 `_validated_geometry`，对 `slurp` 输出的框选几何做格式与极值校验，非法值不再透传给 `grim -g`。
- **预期异常处理与可选持久化日志**：新增模块级 `_ErrorLog`（默认关闭、开启后追加写、写失败静默），`--log [PATH]` 开启；截图失败与后端初始化失败均落日志。

### 变更

- `dist/ShotSnap.exe` 增加 **Authenticode 自签代码签名**（SHA256 + RFC3161 时间戳，签名人 `CN=默蠡（moli757）`），并附公钥证书 `dist/moli757-code-signing.cer`；新增签名脚本 `tools/sign_windows.py`。自签证书不受受信 CA 背书，第三方电脑仍可能提示「未知发布者」，README 已如实说明。
- 新增 CI 门禁 `.github/workflows/ci.yml`：Linux/Windows 双平台、Python 3.10/3.13 测试矩阵，加静态检查（pyflakes）、发布清单校验与 gitleaks 密钥扫描。
- README 新增「安全与完整性校验」章节。

## [1.2.2] - 2027-01-02

作者署名更正版（PATCH）。

### 变更

- 作者署名统一更正为 **默蠡（moli757）**：功能说明弹窗与 `AUTHOR` 常量、`LICENSE` 版权行、README、正式交付文档、测试断言及 exe 版本资源 `LegalCopyright` 全部同步。
- 版本号升级至 `1.2.2`：重建 `dist/ShotSnap.exe`、`dist/ShotSnap-v1.2.2-source.zip`、`dist/BUILD_INFO.json` 与 `SHA256SUMS.txt`；35 项测试回归通过。
- 已发布的历史标签 `v1.2.1` 及其 Release 附件保持不可变（其中为旧署名拼写），其 Release 说明已添加更正提示并指向 `v1.2.2`；`master` 默认分支、`v1.2.2` 标签与 Release 为最新更正版本。

## [1.2.1] - 2027-01-02
（历史说明：v1.2.1 原始发布使用旧署名拼写，v1.2.2 起统一更正为“默蠡（moli757）”。）

文档与署名补丁版（PATCH）。

### 变更

- 点击标题旁版本号弹出的“功能说明”新增作者署名：**作者：默蠡（moli757）**；源码新增 `AUTHOR = "默蠡（moli757）"` 常量并在 `_show_about` 文本中使用。
- 版本号升级至 `1.2.1`：`VERSION`、`shotsnap.py`、exe 版本资源、`BUILD_INFO.json`、源码归档 `ShotSnap-v1.2.1-source.zip` 同步更新。
- 测试 `T18` 增加作者署名断言（测试总数仍为 35 项）；README、交付说明书、质量核查与评估报告同步更新；功能行为与 v1.2.0 一致。
- 新增 `LICENSE`（MIT License，版权署名“默蠡（moli757）”），README 增加许可证说明；源码归档包含 `LICENSE`（18 个文件）；关闭质量项 QA-20（许可证落地）。

## [1.2.0] - 2027-01-02

功能升级：全屏截图支持按显示器分别另存，标题栏增加可点击的版本号与功能说明。

### 新增

- **全屏截图按显示器拆分为多份文件**：合成图（全部显示器一张，保持原命名 `ShotSnap_YYYYMMDD_HHMMSS.png`）之外，为每个显示器分别保存 `ShotSnap_YYYYMMDD_HHMMSS_display1.png`、`_display2.png`…；主显示器为 `_display1`，其余按 y、x 排序。
  - Windows：`EnumDisplayMonitors` + `GetMonitorInfoW` 枚举物理像素矩形，单屏文件从同一次合成抓取中裁剪，保证内容同一时刻。
  - Linux X11：解析 `xrandr --listmonitors`（退回 `xrandr --query`）枚举显示器，同样从合成图裁剪；缺少 `xrandr` 时退化为整屏一份 `_display1.png`。
  - 单显示器环境按需求同样另存一份 `_display1.png`（内容与合成图一致）。
  - 单屏文件写入失败时保留已保存的合成图与已成功单屏文件，弹出“单屏截图保存失败”提示并在状态栏标明失败序号。
- **界面标题版本号**：主标题“ShotSnap 截图”后追加 `v1.2.0`（字体像素字号为标题的 0.5 倍），点击弹出简要功能说明（全屏/单屏拆分、当前窗口、区域框选、延迟、保存与隐私）。
- 新增自动化测试：X11 显示器解析（主屏优先、负坐标、回退、异常行）、全屏合成图+单屏文件尺寸/像素与单显示器场景、单屏部分失败兜底、版本号字号比例与点击弹窗、Windows 显示器枚举实时校验。

### 变更

- 全屏截图成功状态改为紧凑文案：`全屏已保存 · 宽×高 · 单屏 N 张`；全屏卡片副标题改为“合成图 + 每屏各一份”。
- 版本号升级至 `1.2.0`（`VERSION`、`shotsnap.py`、exe 版本资源、`BUILD_INFO.json`、源码归档 `ShotSnap-v1.2.0-source.zip` 同步更新）。

### 已知限制

- Wayland 工具后端的全屏截图仍只保存合成图（无法可靠获取显示器布局并拆分单屏），见质量报告 QA-22；X11 无 `xrandr` 时的退化行为见 QA-23。

## [1.1.0] - 2027-01-02

正式交付版：完成全面质量核查，补齐版本管理与交付文档。

### 新增

- 版本管理基线：`VERSION` 单一旦与 `shotsnap.py` 中 `VERSION` 常量一致性校验、`CHANGELOG.md`、`.gitignore`、`.gitattributes`、`requirements-build.txt`。
- Windows 构建脚本 `tools/build_windows.py`：写入 exe 文件版本资源（FileVersion / ProductVersion 等），生成 `dist/BUILD_INFO.json`（版本、构建环境、源码与产物 SHA256）。
- 发布清单工具 `tools/release_manifest.py` 与根目录 `SHA256SUMS.txt`，覆盖全部交付与工程文件。
- 正式交付文档：`docs/交付说明书.md`、`docs/质量核查与评估报告.md`。
- 运行参数 `--out` 的启动校验：目录不可写时立即弹出提示并自动切换到可用目录（`resolve_start_save_dir`）。
- 自动化测试补充：启动目录回退、另存为扩展名归一化与覆盖确认、XImage 行宽边界、版本/构建信息/校验清单一致性（`tests/test_release.py`）。

### 修复与改进

- 另存为：非 `.png` 扩展名（如 `photo.jpg`）归一化为 `photo.png`（原实现生成 `photo.jpg.png`）；覆盖已存在文件前请求确认；默认目录改为当前截图所在目录。
- 当前窗口（Windows）：隐藏主窗口后对前台窗口切换增加短暂重试，降低焦点切换延迟导致的错误回退概率。
- X11 图像转换：校验每行字节数是否足以容纳一行像素及支持的位深，异常 XImage 数据直接报错而非静默生成错位图像。
- 可写性检测同时捕获 `ValueError`（异常路径参数）。
- 源码与文本文件统一为 LF 行尾（`.gitattributes` 约束）。

### 验证

- 自动化测试、Windows 真实桌面双屏端到端验证、打包 exe 版本资源与便携性验证结果见 `docs/交付说明书.md` 第 5 章与 `docs/质量核查与评估报告.md`。

## [1.0.0] - 2027-01-02

首次交付的基线版本。

### 新增

- 单文件源码 `shotsnap.py`（Python 3.8+，仅标准库）：自带 PNG 编码器、Windows GDI 抓屏、Linux X11 (`libX11`) 抓屏、Wayland 系统截图工具适配。
- 功能：全屏（全部显示器虚拟桌面）、当前窗口、区域框选（跨屏、负坐标显示器）；自动保存 PNG、另存为、打开文件夹、更改保存目录；`F1/F2/F3` 快捷键、0/1/3/5 秒延迟；PerMonitorV2 DPI 感知与界面缩放限幅。
- Windows 单文件绿色版 `dist/ShotSnap.exe`（PyInstaller，无 Python 依赖）。
- Linux 启动脚本 `shotsnap.sh`、程序图标 `assets/icon.ico` / `icon.png`。
- 文档 `README.md` 与 21 项自动化测试 `tests/test_shotsnap.py`。

### 已知基线问题（已在 1.1.0 处理）

- 无 Git 仓库、无变更记录、exe 无版本资源与构建信息，交付追溯性不足。
- `--out` 不可写时只能等到首次截图保存失败才提示。
- 另存为扩展名处理与默认目录不够完善。
- 详见 `docs/质量核查与评估报告.md` 问题清单。

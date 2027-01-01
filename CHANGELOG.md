# 变更记录（Changelog）

本文件记录 ShotSnap 各版本的变更。版本号采用语义化版本（`MAJOR.MINOR.PATCH`），
发布版本与 Git 标签一一对应（`vX.Y.Z`）。日期均为本地日期。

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

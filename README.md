# ShotSnap 截图（v1.2.3）

绿色免安装的单文件截图工具：**全屏（合成图 + 各显示器单独一份）、当前窗口、区域框选**，自动保存为 PNG 到本地，不联网。
Windows 下只调用系统 GDI；Linux X11 下只调用系统自带的 libX11；运行时没有第三方依赖、不需要安装程序。

> GitHub 仓库：<https://github.com/moli757/ShotSnap> ｜ 正式交付文档：**[交付说明书](docs/交付说明书.md)** ｜ **[质量核查与评估报告](docs/质量核查与评估报告.md)** ｜ **[变更记录](CHANGELOG.md)**

## 交付物

| 文件 | 说明 |
| --- | --- |
| `dist/ShotSnap.exe` | Windows 绿色版 v1.2.3（64 位单文件，约 10 MB，无需安装 Python；面向 Windows 10/11、Windows Server 2016 及以上桌面体验版） |
| `shotsnap.py` | 完整源码（单文件，Python 3.8+，Windows / Linux 通用，仅标准库） |
| `shotsnap.sh` | Linux 启动脚本（`chmod +x shotsnap.sh` 后可直接运行） |
| `VERSION`、`CHANGELOG.md` | 单一版本源与变更记录 |
| `LICENSE` | MIT 许可证，版权署名“默蠡（moli757）” |
| `dist/BUILD_INFO.json`、`SHA256SUMS.txt` | 构建信息（版本、环境、源码/产物 SHA256）与全量文件校验清单 |
| `docs/交付说明书.md` | 成果说明、交付范围、使用说明、验证结果、版本管理、源码对应关系 |
| `docs/质量核查与评估报告.md` | 逐项核查、问题分级、影响范围、残余风险与改进建议 |
| `tools/build_windows.py`、`tools/release_manifest.py`、`tools/package_source.py`、`requirements-build.txt` | Windows 打包（含 exe 版本资源）、发布校验清单生成、源码归档工具 |
| `tests/test_shotsnap.py`、`tests/test_release.py` | 自动化测试（标准库 `unittest`，共 35 项） |
| `assets/icon.ico`、`assets/icon.png` | 程序图标 |

## 快速开始

### Windows / Windows Server

1. 把 `ShotSnap.exe` 放到任意有写入权限的目录（U 盘、桌面均可），双击运行。
2. 截图自动保存在 exe 同级的 `screenshots/` 文件夹；如果该位置不可写，会自动改用“图片\ShotSnap”或系统临时目录。
3. 也可以带参数启动：

```bat
ShotSnap.exe --out "D:\我的截图" --delay 3
```

- `--out DIR`：指定自动保存目录；若目录不可写或路径无效，启动时会弹窗说明并自动切换到可写目录。
- `--delay SEC`：默认延迟秒数（0–30，界面里仍可随时切换“立即 / 1 秒 / 3 秒 / 5 秒”）。

> exe 在 Windows 11（1920×1080 + 1440×900 双屏）上完成全流程实测并通过。Windows Server 需“桌面体验”图形界面；Server Core 无图形界面，无法运行窗口程序。

### Linux（带图形界面）

```bash
# Debian / Ubuntu 如未装 Tk：sudo apt install python3-tk
# Fedora：sudo dnf install python3-tkinter     Arch：sudo pacman -S tk
python3 shotsnap.py
# 或
chmod +x shotsnap.sh && ./shotsnap.sh --out ~/Pictures/ShotSnap
```

- **X11（Xorg）会话**：直接调用 `libX11.so.6` 抓屏，不需要 `scrot`、ImageMagick 等额外工具，也不要求开启窗口合成器。全屏截图时为每个显示器单独另存一份，需要 `xrandr`（`--listmonitors`，退回 `--query`）；缺少 `xrandr` 时退化为整屏一份 `_display1.png`。
- **Wayland 会话**：自动调用系统已有的截图工具，按以下顺序探测：
  - 全屏：`gnome-screenshot -f` → `spectacle -b -n -f -o` → `grim` → `scrot -o` → `import -window root`
  - 当前窗口：`gnome-screenshot -w -f` → `spectacle -b -n -a -o`
  - 区域：`gnome-screenshot -a -f` → `spectacle -b -n -r -o` → `grim` + `slurp` → `scrot -s -o` → `import`
  - 没有任何可用工具时，启动即弹出中文说明，提示安装工具或改用 Xorg 会话。
  - Wayland 下全屏目前只保存合成图，不自动拆分单屏文件（见已知限制）。
- 中文界面需要系统有中文字体（如 `fonts-noto-cjk`）。

## 使用说明

| 操作 | 快捷键 | 行为 |
| --- | --- | --- |
| 全屏截图 | `F1` | 抓取**所有显示器拼成的整个虚拟桌面**为一张合成图，并**为每个显示器分别另存一份单屏截图**（`_display1.png`、`_display2.png`…，主显示器为 `_display1`） |
| 当前窗口 | `F2` | 抓取切回本程序之前那个活动窗口（含标题栏，按实际可见范围裁切） |
| 区域截图 | `F3` | 主窗口隐藏后进入全屏框选：按住左键拖动，松开即截；`Esc` 或右键取消；只点一下不拖不会误截 |
| 版本号 `v1.2.3` | — | 位于标题“ShotSnap 截图”右侧，字号为标题的 0.5 倍；**点击弹出简要功能说明（含作者：默蠡（moli757））** |

- **全屏输出示例**（双显示器）：`ShotSnap_20270102_022442.png`（3360×1080 合成图）、`ShotSnap_20270102_022442_display1.png`（1920×1080 主屏）、`ShotSnap_20270102_022442_display2.png`（1440×900 副屏）。单显示器环境同样会另存一份 `_display1.png`。单屏文件从同一次合成抓取中裁剪，保证与合成图同一时刻、内容严格对应；某张单屏写入失败时保留已保存的合成图/单屏文件，并弹窗提示失败序号。
- **截图延迟**：“立即 / 1 秒 / 3 秒 / 5 秒”。选了延迟后主窗口立即隐藏，倒计时结束再截。
- **自动保存**：每次截图后写入保存目录，界面显示绿色状态（如 `全屏已保存 · 3360×1080 · 单屏 2 张` 或 `区域截图已保存 · 800 × 600`）和缩略预览。
- **另存为…**：只输出 PNG；扩展名不是 `.png` 时会自动归一化（如 `photo.jpg` → `photo.png`），覆盖已有文件前先确认；默认打开当前截图所在目录。
- **打开文件夹 / 更改…**：打开最近截图目录；更换自动保存目录前会先探测是否可写。
- 框选界面：其余区域变暗，选区用亮蓝边框 + 四角手柄标出，实时显示 `宽 × 高`；支持跨任意多块显示器、负坐标显示器（主屏左侧/上方）及不同 DPI 的混合缩放。

“当前窗口”的正确用法：先在目标窗口点一下让它成为活动窗口，再切回 ShotSnap 点“当前窗口 / F2”。主窗口隐藏后，目标窗口重新成为前台并被截取。

## 多显示器、分辨率与缩放

- **Windows**：进程设置为 `PerMonitorV2`（打包 exe 已实测确认），坐标全部使用物理像素；合成图用虚拟桌面边界一次抓取，单屏文件用 `EnumDisplayMonitors` + `GetMonitorInfoW` 枚举每台显示器的物理矩形后从合成图裁剪。主屏左侧/上方的负坐标显示器也能正确框选与拆分。
- **Linux X11**：合成图取根窗口；单屏矩形来自 `xrandr --listmonitors`（失败退回 `xrandr --query` 中已连接且有几何信息的输出）。没有 `xrandr` 时只能退化为整个根窗口一份。
- **界面缩放**：按系统 DPI 整体缩放字体、间距、标题版本号（版本号像素字号恒为标题的一半）、卡片和预览区，并按主屏工作区自动限幅（如 1366×768 开 150% 时自动收小）。Linux 按 Tk 的 Xft DPI 缩放。
- **分辨率变化**：每次截图重新读取桌面/根窗口尺寸和显示器列表，不缓存旧布局。
- 不同高度显示器拼接时，合成图中空白区域为黑色，是虚拟桌面的正常表现；单屏文件只包含各自显示器区域。截图默认不包含鼠标指针。

## 异常与权限处理

- **保存失败**（无权限、目录被删、目标是文件、磁盘满等）：中文错误框说明原因，截图保留在内存中，可立即点“另存为…”换位置。
- **单屏保存部分失败**：合成图与已成功单屏文件保留；弹窗“单屏截图保存失败”并提示第几张失败；状态行变红提示。
- **默认目录不可写**：依次尝试 `程序目录/screenshots` → `~/Pictures/ShotSnap` → 系统临时目录，选定前做真实写入探测。
- **抓屏失败**：`BitBlt` 失败带错误码提示（`CAPTUREBLT` 失败会自动重试一次）；全黑画面识别为锁屏/UAC/远程断开/Session 0 等异常并拒绝保存黑图；窗口被销毁、最小化、不可见、位于屏幕外都有对应提示；X11 `XGetImage` 失败或 `DISPLAY` 无法连接有明确文案；Wayland 缺工具时给出安装建议。
- **全局兜底**：所有截图入口外层 `try/except`，未预期异常显示错误框，不静默崩溃；写入采用临时文件 + `os.replace` 原子替换。

## 测试与构建

```bash
# 运行全部测试（Windows 需带 tkinter 的 Python，例如 python 3.13）
python -m unittest discover -s tests -v

# 重新打包 Windows 单文件 exe（写入版本资源与 dist/BUILD_INFO.json）
python -m pip install -r requirements-build.txt
python tools/build_windows.py

# 全部文件定稿后生成源码归档与 SHA256SUMS.txt
python tools/package_source.py
python tools/release_manifest.py
python tools/release_manifest.py --check
```

自动化测试当前结果、端到端验收记录与已知未实测项见交付说明书第 5 章。

## 安全与完整性校验

- `dist/ShotSnap.exe` 已做 **Windows Authenticode 自签代码签名**（SHA256 + RFC3161 时间戳），签名人：`CN=默蠡（moli757）`。可在文件属性 → “数字签名”查看。
  - **⚠ 注意**：自签证书不受受信 CA 背书（签名链终止于不受信任的根证书），**第三方电脑首次运行仍可能触发 SmartScreen 拦截**。请核对文件名（`ShotSnap.exe`）与官方来源（<https://github.com/moli757/ShotSnap>）后再选择“仍要运行”。
  - 签名使用的公钥证书随包附在 `dist/moli757-code-signing.cer`，可导入本机信任列表后完整核对发布者身份。重签流程见 `tools/sign_windows.py`（`python tools/sign_windows.py`，`--status` 查状态、`--make-cert` 仅续签证书）。
  - 若需彻底消除 SmartScreen 拦截，请改用受信任的 OV/EV 代码签名证书，或直接以源码 `shotsnap.py` 运行。
- 下载后核对哈希，防止文件被篡改：
  - Windows：`certutil -hashfile ShotSnap.exe SHA256`
  - Linux/macOS：`sha256sum ShotSnap.exe`
- 期望值见 `dist/BUILD_INFO.json` 的 `artifact.sha256`，或 `SHA256SUMS.txt` 中对应行；该清单覆盖全部交付与工程文件，由 `tools/release_manifest.py` 生成、`--check` 校验。

## 验证摘要（v1.2.3，Windows 11 双屏 3360×1080）

- v1.2.3 按外部质量评估报告优先级修复 5 项问题（另存为覆盖确认、多显示器枚举降级提示、CLI 延迟/slurp 几何校验、错误日志、CI 门禁），并对 exe 做 Authenticode 自签签名。
- 版本号交互：点击标题旁 `v1.2.3` 弹出“ShotSnap v1.2.3 · 功能说明”，正文含 `作者：默蠡（moli757）`；字体像素字号实测为标题的 0.5 倍。
- v1.2.2 全屏实测（同代码路径回归）：点击“全屏截图”生成 3 个文件——合成图 3360×1080、`_display1.png` 1920×1080、`_display2.png` 1440×900。
- v1.2.0/v1.2.1 完整端到端验收（同源代码路径，v1.2.3 回归通过）：当前窗口 502×332 四象限精确、跨屏区域 800×400 且无单屏文件、`Esc` 取消无文件、`--out` 不可写启动回退、中文带空格目录默认保存 3 个文件。
- 自动化测试（详见交付说明书第 5 章）：Linux 实时用例在 Windows 上按预期跳过，其余回归通过。

## 版本管理

- 单一版本源：`VERSION`（与 `shotsnap.py` 的 `VERSION`、exe 版本资源、`CHANGELOG.md`、`dist/BUILD_INFO.json` 一致）。
- Git 历史：`v1.0.0`（首次交付基线）→ `v1.1.0`（质量核查与正式交付）→ `v1.2.0`（全屏单屏拆分、标题版本号与功能说明）→ `v1.2.1`（功能说明加入作者署名与 MIT 许可证；署名拼写随后更正）→ `v1.2.2`（作者署名统一更正为 **默蠡（moli757）**，同步 exe、源码、文档与 GitHub 仓库）→ `v1.2.3`（按评估报告优先修复 + 自签代码签名 + CI 门禁）；流程见 [交付说明书第 6 章](docs/交付说明书.md) 与 [CHANGELOG.md](CHANGELOG.md)。

## 许可证

本项目采用 [MIT License](LICENSE) 开源，版权归 **默蠡（moli757）** 所有。

## 已知限制（摘要）

- 锁屏、UAC 安全桌面、已断开的远程桌面、Session 0 服务会话受系统限制无法截图；DRM 保护内容/独占全屏游戏可能为黑块。
- 当前窗口截取屏幕上实际可见的矩形区域，遮挡物会一并截入。
- Wayland 全屏只保存合成图，不拆分单屏文件；仅 `grim` 时无法截当前窗口；X11 缺少 `xrandr` 时单屏拆分退化为整屏一份。
- 仅输出 PNG，不支持 JPG、剪贴板复制、标注、长截图、系统托盘、全局热键（`F1/F2/F3` 仅在主窗口前台时生效）。
- Linux 未打包独立二进制，目标机器需 Python 3.8+ 与 Tk 8.6；真实 Linux 桌面与 Windows Server 未在本构建环境实测。

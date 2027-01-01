# ShotSnap 截图（v1.0.0）

绿色免安装的单文件截图工具：**全屏、当前窗口、区域框选**，自动保存为 PNG 到本地，不联网。
Windows 下只调用系统 GDI；Linux X11 下只调用系统自带的 libX11；没有第三方运行库、不需要安装程序。

## 交付物

| 文件 | 说明 |
| --- | --- |
| `dist/ShotSnap.exe` | Windows 绿色版（64 位单文件，约 10 MB，无需安装 Python；适用于 Windows 10/11、Windows Server 2016 及以上桌面体验版） |
| `shotsnap.py` | 完整源码（单文件，Python 3.8+，Windows / Linux 通用，仅标准库） |
| `shotsnap.sh` | Linux 启动脚本（`chmod +x shotsnap.sh` 后可直接运行） |
| `assets/icon.ico`、`assets/icon.png` | 程序图标（打包 exe 用） |
| `tests/test_shotsnap.py` | 自动化测试（标准库 `unittest`，21 项） |

## 快速开始

### Windows / Windows Server

1. 把 `ShotSnap.exe` 放到任意有写入权限的目录（U 盘、桌面均可），双击运行。
2. 截图自动保存在 exe 同级的 `screenshots/` 文件夹；如果该位置不可写，会自动改用“图片\ShotSnap”或系统临时目录。
3. 也可以带参数启动：

```bat
ShotSnap.exe --out "D:\我的截图" --delay 3
```

- `--out DIR`：指定自动保存目录。
- `--delay SEC`：默认延迟秒数（0–30，界面里仍可随时切换“立即 / 1 秒 / 3 秒 / 5 秒”）。

> exe 在 Windows 11（1920×1080 + 1440×900 双屏）上实测通过。Windows Server 需“桌面体验”图形界面；Server Core 无图形界面，无法运行任何 Tk 窗口程序。

### Linux（带图形界面）

```bash
# Debian / Ubuntu 如未装 Tk：sudo apt install python3-tk
# Fedora：sudo dnf install python3-tkinter     Arch：sudo pacman -S tk
python3 shotsnap.py
# 或
chmod +x shotsnap.sh && ./shotsnap.sh --out ~/Pictures/ShotSnap
```

- **X11（Xorg）会话**：直接调用 `libX11.so.6` 抓屏，不需要 `scrot`、ImageMagick 等任何额外工具，也不要求开启窗口合成器。
- **Wayland 会话**：由桌面环境的安全模型决定，程序会自动调用系统已有的截图工具，按以下顺序探测：
  - 全屏：`gnome-screenshot -f` → `spectacle -b -n -f -o` → `grim` → `scrot -o` → `import -window root`
  - 当前窗口：`gnome-screenshot -w -f` → `spectacle -b -n -a -o`
  - 区域：`gnome-screenshot -a -f` → `spectacle -b -n -r -o` → `grim` + `slurp` → `scrot -s -o` → `import`
  - 一个可用工具都没有时，会启动即弹出中文说明，提示安装哪个工具或改用 Xorg 会话。
- 中文界面需要系统有中文字体（如 `fonts-noto-cjk`）；否则界面文字可能显示为方框，但不影响截图保存。

## 使用说明

主界面只有三个大按钮，鼠标点击或按快捷键均可：

| 操作 | 快捷键 | 行为 |
| --- | --- | --- |
| 全屏截图 | `F1` | 抓取**所有显示器拼成的整个虚拟桌面**（不是只抓主屏） |
| 当前窗口 | `F2` | 抓取切回本程序之前那个活动窗口（含标题栏，按实际可见范围裁切） |
| 区域截图 | `F3` | 主窗口隐藏后进入全屏框选：按住左键拖动，松开即截；`Esc` 或右键取消；只点一下不拖不会误截 |

其他交互：

- **截图延迟**：点“立即 / 1 秒 / 3 秒 / 5 秒”。选了延迟后主窗口会立即隐藏，倒计时结束再截，方便先摆好要截的画面。
- **自动保存**：每次截图后直接写入保存目录，界面显示绿色状态（如 `区域截图已保存 · 800 × 600`）和缩略预览。
- **另存为…**：把当前这张图另存到任意位置（只输出 PNG；如果文件名没写扩展名会自动补 `.png`）。
- **打开文件夹**：打开最近一张截图所在目录。
- **更改…**：更换自动保存目录；会先探测目录是否真的可写。
- 区域框选界面：其余屏幕区域变暗，选区用亮蓝边框 + 四角手柄标出，并实时显示 `宽 × 高` 像素；支持跨任意多块显示器、负坐标显示器（主屏左侧/上方）以及主屏与副屏 DPI 不同的情况。

“当前窗口”的正确用法：先在目标窗口点一下让它成为活动窗口，再切回 ShotSnap 点“当前窗口 / F2”。主窗口隐藏后，目标窗口重新成为前台并被截取。若目标窗口已最小化或不存在，会给出明确提示而不是截错图。

## 多显示器、分辨率与缩放

- **Windows**：进程启动时设置为 `PerMonitorV2`（按显示器感知 DPI），坐标全部使用物理像素；虚拟桌面边界取 `SM_XVIRTUALSCREEN / SM_YVIRTUALSCREEN / SM_CXVIRTUALSCREEN / SM_CYVIRTUALSCREEN`，所以主屏左侧或上方的负坐标显示器也能正确框选。窗口边界优先用 DWM 扩展边框（去掉 Win10/11 的透明阴影边），失败时退回 `GetWindowRect`。
- **界面缩放**：按系统 DPI 计算整体缩放（字体、间距、卡片、预览区同步放大），并按主屏工作区自动限幅——例如 1366×768 开 150% 时界面会自动收一点，保证不超出屏幕。Linux 按 Tk 的 Xft DPI 缩放。
- **分辨率变化**：每次截图都重新读取桌面/根窗口尺寸，不缓存旧分辨率。
- **Linux X11**：根窗口覆盖所有 XRandR 显示器；当前窗口用 `_NET_ACTIVE_WINDOW` + `_NET_FRAME_EXTENTS` 取含边框的矩形，最小化/不可见窗口会被拒绝。
- 不同高度显示器拼接时，全屏截图中低于较矮显示器的空白区域是黑色，这是 Windows 虚拟桌面的正常表现。
- 截图默认**不包含鼠标指针**。

## 异常与权限处理

- **保存失败**（无写入权限、目录被删、目标是文件、磁盘满等）：弹出中文错误框，截图仍保留在内存和预览中，可立刻点“另存为…”换位置，不会白截。
- **默认目录不可写**：启动时依次尝试 `程序目录/screenshots` → `~/Pictures/ShotSnap` → 系统临时目录 `ShotSnap`，并在选定前做真实写入探测。
- **抓屏失败**：
  - Windows：`BitBlt` 失败会带错误码提示；如果先带 `CAPTUREBLT` 失败会自动去掉该标志重试一次；抓取结果全黑（锁屏、UAC 安全桌面、远程桌面已断开、Session 0 服务会话等）会明确告知原因，而不是保存一张黑图。
  - 当前窗口：窗口被销毁、已最小化、不可见、位于屏幕外、尺寸为 0 都有对应提示。
  - X11：`XGetImage` 失败、`DISPLAY` 无法连接、根窗口尺寸异常都有提示；安装了自定义 X 错误处理器，Xlib 报错不会让进程直接退出。
  - Wayland：未安装任何可选截图工具时会给出安装建议；工具超时（180 秒）、非零退出且带错误输出时会显示原因；用户取消按普通“已取消”处理。
- **全局兜底**：所有截图入口外层都有 `try/except`，未预期的异常会显示错误框并打印堆栈，不会静默崩溃。
- **原子写入**：先写同目录临时文件再 `os.replace`，写到一半失败不会留下损坏的 PNG。

## 已知限制

- 无法截取 Windows 安全桌面（锁屏、UAC 提权确认界面、Ctrl+Alt+Del 界面），这是系统隔离限制；受 DRM 保护的视频/受保护窗口可能出现黑块，是 GDI 截屏的固有限制。独占全屏游戏建议改用“无边框窗口”模式。
- 当前窗口截的是**屏幕上实际可见的窗口区域**；如果切回前台后它被置顶窗口遮挡，会连同遮挡物一起截入。
- Wayland 下的截图能力取决于桌面已安装的工具：GNOME/KDE 的区域截图由 `gnome-screenshot`/`spectacle` 自己的界面完成，`grim` 只有全屏和配合 `slurp` 的区域；仅装 `grim` 时无法截当前窗口。
- 仅输出 PNG（无损 24 位 RGB），不支持 JPG 或剪贴板复制、标注、滚动长截图。
- Linux 未打包独立二进制，需要目标机器有 Python 3.8+ 和 Tk 8.6（`python3-tk`）。
- 没有系统托盘或全局热键；`F1/F2/F3` 在 ShotSnap 窗口处于前台时生效。

## 验证情况

本机验证环境：Windows 11 专业版，双显示器 1920×1080（主）+ 1440×900（副），虚拟桌面 3360×1080，系统缩放 100%。

已实测通过：

- 全屏：输出 3360×1080，覆盖两块屏幕；主窗口完全隐藏。
- 当前窗口：对独立测试窗口（500×300 四色象限）截取得到 502×332，四象限颜色与位置完全一致；DWM 边框计算正确。
- 区域框选：跨两块屏幕拖拽 `(1500,300)→(2200,700)` 得到 700×400；`(1600,200)→(2400,800)` 得到 800×600；`(1000,300)→(2600,800)` 得到 1600×500，全部与选区吻合；`Esc` 取消不产生文件；缩放主窗口位置在连续截图后保持稳定。
- 快捷键 `F1`；延迟逻辑；`另存为…` 恢复、不可写目录拒绝、自动保存失败后内存保留（自动化测试覆盖）。
- 界面在模拟 150% / 200% 缩放下无文字截断或重叠；打包后的 `ShotSnap.exe` 实测窗口 DPI 上下文为 `PerMonitorV2`，并完成全屏 + 跨屏区域实测。

自动化测试（`python -m unittest discover -s tests -v`）：本机 21 项中 20 项通过、1 项 Linux 实时用例按预期跳过。覆盖 PNG 编解码/裁剪/缩放/变暗、原子写入与错误文案、XImage 32/24/16bpp 像素转换、Wayland 工具选择与命令调用、框选浮层坐标/取消/负坐标几何、工具后端 App 流程、自动保存失败恢复、目录切换等。

**未在真实 Linux 桌面上实测**：当前构建环境是 Windows。Linux X11 后端按 Xlib ABI 实现，像素转换和调度逻辑已有单测，并在 `tests/test_shotsnap.py` 内置了 `LinuxLiveTests`（在 X11 会话下运行测试会自动执行真实抓屏校验）；Wayland 工具命令已做 mock 单测。建议首次部署到目标 Linux 机器时运行一次 `python3 -m unittest discover -s tests -v` 确认。

## 从源码构建与测试

```bash
# 直接运行
python3 shotsnap.py

# 运行测试（Windows 建议用带 tkinter 的 python，例如 py -3.13）
python -m unittest discover -s tests -v

# 重新打包 Windows 单文件 exe（需 pip install pyinstaller）
python -m PyInstaller --noconfirm --clean --onefile --windowed --name ShotSnap ^
  --icon <绝对路径>\assets\icon.ico --distpath dist --workpath build\pyinstaller --specpath build shotsnap.py
```

Linux 上如需单文件可执行程序，可用相同命令去掉 `--icon` 生成 ELF（需在目标发行版上构建，以匹配 glibc）。

## 代码结构（`shotsnap.py`）

1. `Shot` / `encode_png`：BGRA 缓冲、精简 PNG 编码（zlib 压缩、支持变暗与最近邻缩放）。
2. 文件工具：原子写入、时间戳防重名、可写探测、错误文案。
3. `WindowsBackend`：DPI 感知、GDI `BitBlt` 抓屏、前台窗口跟踪、DWM 边框、窗口/桌面/失败判定。
4. `X11Backend`：`ctypes` 直调 `libX11`，`XGetImage`、活动窗口与边框属性、XImage 多像素格式转换。
5. `ToolBackend`：Wayland / 兜底的工具探测与调用。
6. `RegionOverlay` + `App`：tkinter 主界面、预抓取底图的框选浮层、保存/预览/错误处理。
7. `main`：DPI 初始化、后端选择、致命错误对话框与主循环。

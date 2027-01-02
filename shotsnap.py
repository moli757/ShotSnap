#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ShotSnap - 绿色免安装的跨平台截图工具（Windows / Windows Server / Linux 桌面）。

设计目标：
  * 单文件、仅依赖 Python 标准库（tkinter 负责界面，PNG 编码器自带）。
  * Windows 直接调用 GDI，不依赖 Pillow / pywin32 / .NET。
  * Linux X11 直接调用 libX11；Wayland 自动调用系统已有的截图工具。
  * 全屏（所有显示器合成画面）、当前窗口、区域框选，保存为 PNG。

用法：
  python shotsnap.py [--out DIR] [--delay SEC]
快捷键：F1 全屏，F2 当前窗口，F3 区域截图；框选时 Esc / 右键取消。
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import ctypes.util
import errno
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import zlib
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import filedialog, font as tkfont, messagebox
except Exception as _exc:  # pragma: no cover - 仅在缺少 tkinter 的机器上触发
    tk = None
    _TK_IMPORT_ERROR = _exc

APP_NAME = "ShotSnap"
AUTHOR = "默蠡（moli757）"
VERSION = "1.2.3"
IS_WIN = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")

# ---- 界面配色 -------------------------------------------------------------
C_BG = "#0e131a"
C_CARD = "#1b2431"
C_CARD_H = "#243043"
C_BORDER = "#2a3647"
C_TEXT = "#f1f5f9"
C_MUTED = "#8fa1b6"
C_ACCENT = "#38bdf8"
C_CHIP = "#1e2937"
C_OK = "#34d399"
C_WARN = "#f87171"
C_PREVIEW = "#0a0f16"


class CaptureError(Exception):
    """可直接展示给用户的截图错误。"""


class BackendUnavailable(CaptureError):
    """当前环境没有可用的截图后端。"""


# ===========================================================================
# 1. 图像与 PNG 编码（纯标准库，BGRA 自上而下）
# ===========================================================================
class Shot:
    """一块 BGRA 像素缓冲；只使用 B/G/R 三个通道，A 通道忽略。"""

    __slots__ = ("w", "h", "data")

    def __init__(self, w: int, h: int, data: bytes):
        if w <= 0 or h <= 0 or len(data) < w * h * 4:
            raise ValueError("无效的图像数据")
        self.w = w
        self.h = h
        self.data = data

    def crop(self, x: int, y: int, w: int, h: int) -> "Shot":
        x = max(0, min(self.w, int(x)))
        y = max(0, min(self.h, int(y)))
        w = min(int(w), self.w - x)
        h = min(int(h), self.h - y)
        if w <= 0 or h <= 0:
            raise CaptureError("框选区域为空或超出屏幕范围。")
        stride = self.w * 4
        rows = [self.data[(y + i) * stride + x * 4:(y + i) * stride + (x + w) * 4] for i in range(h)]
        return Shot(w, h, b"".join(rows))

    def to_png(self, dim: float = 1.0, max_size=None, compresslevel: int = 6) -> bytes:
        """编码为 24 位 RGB PNG；max_size=(w,h) 时用最近邻缩小。"""
        return encode_png(self, dim=dim, max_size=max_size, compresslevel=compresslevel)

    def save(self, path: str) -> None:
        save_bytes_atomic(path, self.to_png())


def _dim_table(dim: float) -> bytes:
    if dim >= 0.999:
        return b""
    return bytes(max(0, min(255, int(i * dim + 0.5))) for i in range(256))


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)


def encode_png(shot: Shot, dim: float = 1.0, max_size=None, compresslevel: int = 6) -> bytes:
    w, h, data = shot.w, shot.h, shot.data
    out_w, out_h = w, h
    if max_size:
        mw, mh = max(1, int(max_size[0])), max(1, int(max_size[1]))
        if w > mw or h > mh:
            k = min(mw / w, mh / h)
            out_w, out_h = max(1, int(round(w * k))), max(1, int(round(h * k)))
    table = _dim_table(dim)
    chunks = []
    if out_w == w and out_h == h:
        stride = w * 4
        for y in range(h):
            base = y * stride
            row = data[base:base + stride]
            rgb = bytearray(w * 3)
            rgb[0::3] = row[2::4]
            rgb[1::3] = row[1::4]
            rgb[2::3] = row[0::4]
            if table:
                rgb = rgb.translate(table)
            chunks.append(b"\x00")
            chunks.append(rgb)
    else:
        xs = [min(w - 1, int((ox + 0.5) * w / out_w)) for ox in range(out_w)]
        for oy in range(out_h):
            sy = min(h - 1, int((oy + 0.5) * h / out_h))
            base = sy * w * 4
            rgb = bytearray(out_w * 3)
            di = 0
            for sx in xs:
                si = base + sx * 4
                rgb[di] = data[si + 2]
                rgb[di + 1] = data[si + 1]
                rgb[di + 2] = data[si]
                di += 3
            if table:
                rgb = rgb.translate(table)
            chunks.append(b"\x00")
            chunks.append(rgb)
    ihdr = struct.pack(">IIBBBBB", out_w, out_h, 8, 2, 0, 0, 0)
    body = zlib.compress(b"".join(chunks), compresslevel)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", body) + _png_chunk(b"IEND", b"")


def png_dimensions_from_bytes(data: bytes):
    """从 PNG 数据头部解析宽高；格式不符时返回 None。"""
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return (w, h) if w > 0 and h > 0 else None


def png_dimensions(path: str):
    """读取 PNG 头部宽高，非 PNG 或损坏时返回 None。"""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    return png_dimensions_from_bytes(head)


# ===========================================================================
# 2. 文件保存与错误信息
# ===========================================================================
def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def friendly_os_error(exc: BaseException, path: str) -> str:
    if isinstance(exc, PermissionError) or getattr(exc, "errno", None) in (errno.EACCES, errno.EPERM):
        return f"没有写入权限：\n{path}\n\n请更换保存目录，或以有权限的账户运行。"
    if getattr(exc, "errno", None) == errno.ENOSPC:
        return f"磁盘空间不足，无法保存：\n{path}"
    if isinstance(exc, FileNotFoundError):
        return f"保存目录不存在或路径无效：\n{path}"
    return f"无法写入文件：\n{path}\n\n{exc}"


def save_bytes_atomic(path: str, payload: bytes) -> None:
    """先写临时文件再原子替换，避免磁盘满/中断留下半张图片。"""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, f".{os.path.basename(path)}.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(payload)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def copy_file_atomic(src: str, dst: str) -> None:
    with open(src, "rb") as f:
        save_bytes_atomic(dst, f.read())


def unique_png_path(directory: str, prefix: str = "ShotSnap") -> str:
    os.makedirs(directory, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    n = 1
    while True:
        name = f"{prefix}_{stamp}.png" if n == 1 else f"{prefix}_{stamp}_{n}.png"
        path = os.path.join(directory, name)
        if not os.path.exists(path):
            return path
        n += 1


def pick_save_dir(preferred=None) -> str:
    if preferred:
        return os.path.abspath(os.path.expanduser(preferred))
    candidates = [
        app_dir() / "screenshots",
        Path.home() / "Pictures" / "ShotSnap",
        Path(tempfile.gettempdir()) / "ShotSnap",
    ]
    for cand in candidates:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / f".shotsnap_write_{os.getpid()}"
            probe.write_bytes(b"")
            probe.unlink()
            return str(cand)
        except OSError:
            continue
    return str(candidates[0])


def test_directory_writable(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, f".shotsnap_write_{os.getpid()}")
        with open(probe, "wb") as f:
            f.write(b"")
        os.unlink(probe)
        return True
    except (OSError, ValueError):
        return False


def resolve_start_save_dir(preferred=None):
    """启动时决定保存目录：显式 --out 不可写则回退到自动目录并返回提示文案。"""
    if preferred:
        path = os.path.abspath(os.path.expanduser(str(preferred)))
        if test_directory_writable(path):
            return path, None
        fallback = pick_save_dir(None)
        notice = (f"指定的保存目录不可写或路径无效：\n{path}\n\n"
                  f"已自动改用：\n{fallback}\n\n可稍后在主界面点击“更改…”重新选择目录。")
        return fallback, notice
    return pick_save_dir(None), None


def shorten_path(path: str, limit: int = 54) -> str:
    if len(path) <= limit:
        return path
    keep = max(6, (limit - 1) // 2)
    return path[:keep] + "…" + path[-keep:]


def open_folder(folder: str) -> None:
    os.makedirs(folder, exist_ok=True)
    if IS_WIN:
        os.startfile(folder)  # type: ignore[attr-defined]
        return
    opener = shutil.which("xdg-open") or shutil.which("gio")
    if not opener:
        raise OSError("未找到 xdg-open")
    args = [opener, "open", folder] if os.path.basename(opener) == "gio" else [opener, folder]
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ===========================================================================
# 2.1 可选持久化错误日志
# ===========================================================================
def _default_log_path() -> str:
    """默认日志位置：Windows 用 %LOCALAPPDATA%\\ShotSnap，其余用 XDG 数据目录。"""
    if IS_WIN:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return str(Path(base) / "ShotSnap" / "shotsnap.log")
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return str(Path(xdg) / "shotsnap" / "shotsnap.log")


class _ErrorLog:
    """按需开启的追加式错误日志；写入失败时静默忽略，绝不影响主流程。"""

    def __init__(self):
        self.enabled = False
        self.path = None

    def configure(self, enabled: bool, path: str = None) -> None:
        self.enabled = bool(enabled)
        self.path = path or _default_log_path()

    def error(self, message: str, exc: BaseException = None) -> None:
        if not self.enabled:
            return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            detail = f"{type(exc).__name__}: {exc}" if exc is not None else ""
            lines = [f"[{stamp}] ERROR {message}"]
            if detail:
                lines.append(f"    {detail}")
            if exc is not None:
                lines.append(traceback.format_exc().rstrip())
            with open(self.path, "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            pass  # 日志本身失败不影响截图功能


log = _ErrorLog()


# ===========================================================================
# 3. Windows 后端：GDI 屏幕捕获（无需任何第三方库）
# ===========================================================================
if IS_WIN:
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
        ]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
        ]

    _MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.LPARAM)

    def _proto(dll, name, restype, argtypes):
        fn = getattr(dll, name)
        fn.restype = restype
        fn.argtypes = argtypes
        return fn

    _GetDC = _proto(_user32, "GetDC", ctypes.c_void_p, [ctypes.c_void_p])
    _ReleaseDC = _proto(_user32, "ReleaseDC", ctypes.c_int, [ctypes.c_void_p, ctypes.c_void_p])
    _GetSystemMetrics = _proto(_user32, "GetSystemMetrics", ctypes.c_int, [ctypes.c_int])
    _GetForegroundWindow = _proto(_user32, "GetForegroundWindow", ctypes.c_void_p, [])
    _GetWindowThreadProcessId = _proto(_user32, "GetWindowThreadProcessId", wintypes.DWORD,
                                       [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)])
    _IsWindow = _proto(_user32, "IsWindow", wintypes.BOOL, [ctypes.c_void_p])
    _IsWindowVisible = _proto(_user32, "IsWindowVisible", wintypes.BOOL, [ctypes.c_void_p])
    _IsIconic = _proto(_user32, "IsIconic", wintypes.BOOL, [ctypes.c_void_p])
    _GetWindowRect = _proto(_user32, "GetWindowRect", wintypes.BOOL, [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)])
    _GetClassNameW = _proto(_user32, "GetClassNameW", ctypes.c_int,
                            [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int])
    _SystemParametersInfoW = _proto(_user32, "SystemParametersInfoW", wintypes.BOOL,
                                    [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT])
    _CreateCompatibleDC = _proto(_gdi32, "CreateCompatibleDC", ctypes.c_void_p, [ctypes.c_void_p])
    _CreateDIBSection = _proto(_gdi32, "CreateDIBSection", ctypes.c_void_p,
                               [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                ctypes.c_void_p, wintypes.DWORD])
    _SelectObject = _proto(_gdi32, "SelectObject", ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p])
    _BitBlt = _proto(_gdi32, "BitBlt", wintypes.BOOL,
                     [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                      ctypes.c_void_p, ctypes.c_int, ctypes.c_int, wintypes.DWORD])
    _DeleteObject = _proto(_gdi32, "DeleteObject", wintypes.BOOL, [ctypes.c_void_p])
    _DeleteDC = _proto(_gdi32, "DeleteDC", wintypes.BOOL, [ctypes.c_void_p])
    _GetDeviceCaps = _proto(_gdi32, "GetDeviceCaps", ctypes.c_int, [ctypes.c_void_p, ctypes.c_int])
    _EnumDisplayMonitors = _proto(_user32, "EnumDisplayMonitors", wintypes.BOOL,
                                  [ctypes.c_void_p, ctypes.c_void_p, _MONITORENUMPROC, wintypes.LPARAM])
    _GetMonitorInfoW = _proto(_user32, "GetMonitorInfoW", wintypes.BOOL,
                              [ctypes.c_void_p, ctypes.c_void_p])
    _DwmGetWindowAttribute = _proto(_dwmapi, "DwmGetWindowAttribute", ctypes.c_long,
                                    [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD])
    _DwmSetWindowAttribute = _proto(_dwmapi, "DwmSetWindowAttribute", ctypes.c_long,
                                    [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD])
    _GetParent = _proto(_user32, "GetParent", ctypes.c_void_p, [ctypes.c_void_p])

    def enable_windows_dpi() -> None:
        """必须在创建任何 Tk 窗口之前调用；按显示器感知，保证物理像素坐标。"""
        try:
            fn = _user32.SetProcessDpiAwarenessContext
            fn.argtypes = [ctypes.c_void_p]
            fn.restype = wintypes.BOOL
            if fn(ctypes.c_void_p(-4)):  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
                return
        except Exception:
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
            return
        except Exception:
            pass
        try:
            _user32.SetProcessDPIAware()
        except Exception:
            pass

    def apply_dark_titlebar(root) -> None:
        """Windows 10 1809+ / Windows 11：让系统标题栏与应用深色界面一致（失败则忽略）。"""
        try:
            hwnd = _GetParent(root.winfo_id()) or root.winfo_id()
            value = wintypes.BOOL(1)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
                if _DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                    break
        except Exception:
            pass

    class WindowsBackend:
        name = "Windows GDI"
        native = True
        per_monitor = True

        _SHELL_CLASSES = {
            "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
            "Windows.UI.Core.CoreWindow", "MultitaskingViewFrame", "ForegroundStaging",
        }

        def __init__(self):
            self._last_hwnd = None
            self._monitors_degraded = False
            self.remember_foreground()  # 启动瞬间的前台窗口（例如资源管理器/终端）

        def close(self) -> None:
            pass

        # ---- 桌面几何 -----------------------------------------------------
        def virtual_rect(self):
            vx, vy = _GetSystemMetrics(76), _GetSystemMetrics(77)
            vw, vh = _GetSystemMetrics(78), _GetSystemMetrics(79)
            if vw <= 0 or vh <= 0:
                vw, vh = _GetSystemMetrics(0), _GetSystemMetrics(1)
                vx = vy = 0
            if vw <= 0 or vh <= 0:
                raise CaptureError("没有检测到可用的显示器。")
            if vw > 60000 or vh > 60000:
                raise CaptureError("检测到异常的屏幕尺寸，无法截图。")
            return (vx, vy, vw, vh)

        def primary_rect(self):
            w, h = _GetSystemMetrics(0), _GetSystemMetrics(1)
            return (0, 0, max(1, w), max(1, h))

        def monitors(self):
            """枚举活动显示器（物理像素矩形）；主显示器排第一，其余按 y、x 排序。"""
            found = []

            def _collect(hmon, _hdc, _lprc, _lparam):
                info = _MONITORINFO()
                info.cbSize = ctypes.sizeof(_MONITORINFO)
                if _GetMonitorInfoW(hmon, ctypes.byref(info)):
                    r = info.rcMonitor
                    w, h = r.right - r.left, r.bottom - r.top
                    if w > 0 and h > 0:
                        primary = 1 if (info.dwFlags & 1) else 0  # MONITORINFOF_PRIMARY
                        found.append((0 if primary else 1, r.top, r.left, len(found), r.left, r.top, w, h))
                return True

            try:
                _EnumDisplayMonitors(None, None, _MONITORENUMPROC(_collect), 0)
            except Exception:
                found = []
            if not found:
                self._monitors_degraded = True
                return [self.virtual_rect()]
            self._monitors_degraded = False
            found.sort(key=lambda m: (m[0], m[1], m[2], m[3]))
            return [(m[4], m[5], m[6], m[7]) for m in found]

        def work_area(self):
            rect = wintypes.RECT()
            if _SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
                w, h = rect.right - rect.left, rect.bottom - rect.top
                if w > 0 and h > 0:
                    return (rect.left, rect.top, w, h)
            p = self.primary_rect()
            return p

        # ---- 屏幕抓取 -----------------------------------------------------
        def grab(self, rect=None) -> Shot:
            vx, vy, vw, vh = self.virtual_rect()
            x, y, w, h = rect if rect is not None else (vx, vy, vw, vh)
            ix0, iy0 = max(x, vx), max(y, vy)
            ix1, iy1 = min(x + w, vx + vw), min(y + h, vy + vh)
            if ix1 <= ix0 or iy1 <= iy0:
                raise CaptureError("截图区域不在可见屏幕范围内（窗口可能位于已断开的显示器上）。")
            cw, ch = ix1 - ix0, iy1 - iy0

            bmi = _BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = cw
            bmi.bmiHeader.biHeight = -ch  # 负数 = 自上而下
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0  # BI_RGB

            screen = _GetDC(None)
            if not screen:
                raise CaptureError("无法获取屏幕设备上下文（当前会话可能没有交互式桌面）。")
            mem = bmp = old = None
            bits = ctypes.c_void_p()
            try:
                mem = _CreateCompatibleDC(screen)
                if not mem:
                    raise CaptureError("创建内存 DC 失败，系统图形资源不足。")
                bmp = _CreateDIBSection(mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
                if not bmp or not bits.value:
                    raise CaptureError("创建内存位图失败，系统图形资源不足。")
                old = _SelectObject(mem, bmp)
                ok = _BitBlt(mem, 0, 0, cw, ch, screen, ix0, iy0, 0x00CC0020 | 0x40000000)  # SRCCOPY | CAPTUREBLT
                if not ok:
                    ok = _BitBlt(mem, 0, 0, cw, ch, screen, ix0, iy0, 0x00CC0020)  # 某些远程会话不支持 CAPTUREBLT
                if not ok:
                    raise CaptureError(
                        f"屏幕捕获失败（BitBlt 错误码 {ctypes.get_last_error()}）。\n"
                        "当前会话可能没有可捕获的桌面（例如服务会话、锁屏或已断开的远程桌面）。")
                data = ctypes.string_at(bits, cw * ch * 4)
            finally:
                if old and mem:
                    _SelectObject(mem, old)
                if bmp:
                    _DeleteObject(bmp)
                if mem:
                    _DeleteDC(mem)
                _ReleaseDC(None, screen)

            if not data.strip(b"\x00"):
                raise CaptureError("捕获到全黑画面：可能处于锁屏、UAC 安全桌面或远程会话已断开。\n请在可见桌面下重试。")
            return Shot(cw, ch, data)

        # ---- 窗口识别 -----------------------------------------------------
        def _class_name(self, hwnd) -> str:
            buf = ctypes.create_unicode_buffer(256)
            n = _GetClassNameW(hwnd, buf, 256)
            return buf.value[:n] if n > 0 else ""

        def _is_own(self, hwnd) -> bool:
            pid = wintypes.DWORD(0)
            _GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return pid.value == os.getpid()

        def _is_candidate(self, hwnd) -> bool:
            if not hwnd or not _IsWindow(hwnd) or not _IsWindowVisible(hwnd) or _IsIconic(hwnd):
                return False
            if self._is_own(hwnd):
                return False
            if self._class_name(hwnd) in self._SHELL_CLASSES:
                return False
            cloaked = wintypes.DWORD(0)
            try:
                if _DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
                    return False
            except Exception:
                pass
            return True

        def remember_foreground(self) -> None:
            hwnd = _GetForegroundWindow()
            if self._is_candidate(hwnd):
                self._last_hwnd = hwnd

        def _window_rect(self, hwnd):
            rect = wintypes.RECT()
            hr = _DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect))  # EXTENDED_FRAME_BOUNDS
            if hr != 0 or rect.right <= rect.left or rect.bottom <= rect.top or rect.left <= -30000:
                if not _GetWindowRect(hwnd, ctypes.byref(rect)):
                    raise CaptureError("无法读取目标窗口的位置和大小。")
            w, h = rect.right - rect.left, rect.bottom - rect.top
            if w <= 0 or h <= 0:
                raise CaptureError("目标窗口尺寸为 0，无法截图。")
            return (rect.left, rect.top, w, h)

        def active_window(self, after_hide: bool = False):
            hwnd = None
            # 隐藏主窗口后，窗口管理器/系统可能需要几十毫秒才把前台切回目标窗口
            for attempt in range(5):
                fg = _GetForegroundWindow()
                if self._is_candidate(fg):
                    hwnd = fg
                    self._last_hwnd = fg
                    break
                if attempt < 4:
                    time.sleep(0.06)
            if not hwnd:
                hwnd = self._last_hwnd
            if not hwnd or not _IsWindow(hwnd):
                raise CaptureError("未找到可截图的当前窗口。\n请先点击目标窗口，再切回本程序点击“当前窗口”。")
            if _IsIconic(hwnd):
                raise CaptureError("目标窗口已最小化，请先还原窗口后再试。")
            if not _IsWindowVisible(hwnd):
                raise CaptureError("目标窗口当前不可见，无法截图。")
            return self._window_rect(hwnd)


# ===========================================================================
# 4. Linux X11 后端：ctypes 直调 libX11
# ===========================================================================
def ximage_to_shot(width, height, raw, bytes_per_line, bits_per_pixel, byte_order,
                   red_mask, green_mask, blue_mask) -> Shot:
    """把 XImage 数据转成 BGRA。byte_order: 0=LSBFirst, 1=MSBFirst。"""
    if width <= 0 or height <= 0 or not raw:
        raise CaptureError("X11 返回了空图像。")
    stride = int(bytes_per_line)
    if stride <= 0 or len(raw) < stride * height:
        raise CaptureError("X11 图像数据长度异常。")
    bpp = int(bits_per_pixel)
    if bpp < 8 or bpp > 64:
        raise CaptureError(f"不支持的 X11 像素格式（{bpp} bpp）。")
    if stride * 8 < width * bpp:
        raise CaptureError("X11 图像行宽不足，数据可能已损坏。")
    standard = (red_mask == 0xFF0000 and green_mask == 0xFF00 and blue_mask == 0xFF)

    if bpp == 32 and byte_order == 0 and standard:
        row_bytes = width * 4
        if stride == row_bytes:
            return Shot(width, height, raw[:row_bytes * height])
        data = b"".join(raw[y * stride:y * stride + row_bytes] for y in range(height))
        return Shot(width, height, data)

    if bpp == 24 and byte_order == 0 and standard:
        out = bytearray(width * height * 4)
        for y in range(height):
            row = raw[y * stride:y * stride + width * 3]
            o = y * width * 4
            out[o:o + width * 4:4] = row[0::3]
            out[o + 1:o + width * 4:4] = row[1::3]
            out[o + 2:o + width * 4:4] = row[2::3]
        return Shot(width, height, bytes(out))

    # 16bpp / 30bpp / 非标准掩码：按位域逐像素解析
    step = (bpp + 7) // 8
    if step <= 0 or step > 8:
        raise CaptureError(f"不支持的 X11 像素格式（{bpp} bpp）。")

    def scale_channel(value, mask):
        if not mask:
            return 0
        shift = (mask & -mask).bit_length() - 1
        top = mask >> shift
        return ((value & mask) >> shift) * 255 // top if top else 0

    out = bytearray(width * height * 4)
    endian = "little" if byte_order == 0 else "big"
    o = 0
    for y in range(height):
        row = raw[y * stride:y * stride + width * step]
        for x in range(width):
            off = x * step
            v = int.from_bytes(row[off:off + step], endian)
            out[o] = scale_channel(v, blue_mask)
            out[o + 1] = scale_channel(v, green_mask)
            out[o + 2] = scale_channel(v, red_mask)
            o += 4
    return Shot(width, height, bytes(out))


class _XImage(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
        ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
        ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int),
        ("bitmap_pad", ctypes.c_int), ("depth", ctypes.c_int),
        ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int),
        ("red_mask", ctypes.c_ulong), ("green_mask", ctypes.c_ulong), ("blue_mask", ctypes.c_ulong),
    ]


class _XWindowAttributes(ctypes.Structure):
    """Xlib XWindowAttributes 的完整布局，用于安全读取 map_state 等字段。"""

    _fields_ = [
        ("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
        ("border_width", ctypes.c_int), ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p), ("root", ctypes.c_ulong),
        ("c_class", ctypes.c_int), ("bit_gravity", ctypes.c_int), ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong), ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong), ("map_installed", ctypes.c_int),
        ("map_state", ctypes.c_int), ("all_event_masks", ctypes.c_long), ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long), ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


def parse_xrandr_monitors(text):
    """解析 `xrandr --listmonitors` 输出为 [(x, y, w, h)]；主显示器在前，其余按 y、x 排序。"""
    found = []
    for idx, line in enumerate((text or "").splitlines()):
        m = re.search(r"(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)", line)
        if not m:
            continue
        w, h, x, y = (int(v) for v in m.groups())
        if w <= 0 or h <= 0:
            continue
        primary = "*" in line[:m.start()]
        found.append((0 if primary else 1, y, x, idx, x, y, w, h))
    found.sort(key=lambda r: (r[0], r[1], r[2], r[3]))
    return [(r[4], r[5], r[6], r[7]) for r in found]


def parse_xrandr_query_screens(text):
    """兜底解析 `xrandr --query` 中已连接且有几何信息的输出为 [(x, y, w, h)]。"""
    found = []
    for idx, line in enumerate((text or "").splitlines()):
        parts = line.split()
        if not parts or "connected" not in parts:
            continue
        m = re.search(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", line)
        if not m:
            continue
        w, h, x, y = (int(v) for v in m.groups())
        if w <= 0 or h <= 0:
            continue
        primary = "primary" in parts
        found.append((0 if primary else 1, y, x, idx, x, y, w, h))
    found.sort(key=lambda r: (r[0], r[1], r[2], r[3]))
    return [(r[4], r[5], r[6], r[7]) for r in found]


if IS_LINUX:
    _XErrHandler = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    class X11Backend:
        name = "Linux X11"
        native = True
        per_monitor = True

        def __init__(self):
            libname = ctypes.util.find_library("X11") or "libX11.so.6"
            try:
                self.xlib = ctypes.CDLL(libname)
            except OSError as exc:
                raise BackendUnavailable(f"无法加载 X11 运行库（{libname}）：{exc}") from exc
            self.dpy = None
            self._monitors_degraded = False
            self._bind()
            self._last_xerror = 0
            self._err_cb = _XErrHandler(self._on_xerror)  # 保留引用，防止回调被回收
            self.xlib.XSetErrorHandler(self._err_cb)       # 避免 Xlib 默认错误处理直接退出进程
            self.dpy = self.xlib.XOpenDisplay(None)
            if not self.dpy:
                raise BackendUnavailable(
                    "无法连接 X 显示服务器。\n请确认在图形界面会话中运行，并检查 DISPLAY 环境变量与 X11 访问权限（例如 xhost）。")
            self.root = self.xlib.XDefaultRootWindow(self.dpy)
            self._atom_active = self.xlib.XInternAtom(self.dpy, b"_NET_ACTIVE_WINDOW", 1)
            self._atom_extents = self.xlib.XInternAtom(self.dpy, b"_NET_FRAME_EXTENTS", 1)
            attrs = self._attrs(self.root)
            if not attrs or attrs.width <= 1 or attrs.height <= 1:
                raise BackendUnavailable("X11 根窗口尺寸异常，无法截图。")
            self._rw, self._rh = attrs.width, attrs.height

        def _bind(self):
            x = self.xlib
            x.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x.XOpenDisplay.restype = ctypes.c_void_p
            x.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x.XDefaultRootWindow.restype = ctypes.c_ulong
            x.XSetErrorHandler.argtypes = [_XErrHandler]
            x.XSetErrorHandler.restype = ctypes.c_void_p
            x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            x.XInternAtom.restype = ctypes.c_ulong
            x.XGetWindowProperty.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int,
                ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p)]
            x.XGetWindowProperty.restype = ctypes.c_int
            x.XFree.argtypes = [ctypes.c_void_p]
            x.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
            x.XGetWindowAttributes.restype = ctypes.c_int
            x.XTranslateCoordinates.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong)]
            x.XTranslateCoordinates.restype = ctypes.c_int
            x.XGetImage.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int]
            x.XGetImage.restype = ctypes.c_void_p
            try:
                x.XDestroyImage.argtypes = [ctypes.c_void_p]
                x.XDestroyImage.restype = ctypes.c_int
            except AttributeError:
                pass
            x.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
            x.XGetInputFocus.restype = ctypes.c_int

        def _on_xerror(self, _display, _event):
            self._last_xerror += 1
            return 0

        def _attrs(self, win):
            if not win:
                return None
            buf = _XWindowAttributes()
            if not self.xlib.XGetWindowAttributes(self.dpy, win, ctypes.byref(buf)):
                return None
            return buf

        def _prop_longs(self, win, atom, length):
            if not atom or not win:
                return None
            actual_type = ctypes.c_ulong()
            actual_fmt = ctypes.c_int()
            nitems = ctypes.c_ulong()
            after = ctypes.c_ulong()
            data = ctypes.c_void_p()
            status = self.xlib.XGetWindowProperty(
                self.dpy, win, atom, 0, length, 0, 0, ctypes.byref(actual_type), ctypes.byref(actual_fmt),
                ctypes.byref(nitems), ctypes.byref(after), ctypes.byref(data))
            if status != 0 or not data.value or actual_fmt.value != 32:
                if data.value:
                    self.xlib.XFree(data)
                return None
            try:
                arr = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
                return [int(arr[i]) for i in range(min(nitems.value, length))]
            finally:
                self.xlib.XFree(data)

        def _xrandr_monitors(self):
            """用 xrandr 枚举当前启用的显示器；优先 --listmonitors，退回 --query。"""
            exe = shutil.which("xrandr")
            if not exe:
                return []
            try:
                res = subprocess.run([exe, "--listmonitors"], capture_output=True, text=True, timeout=3)
                mons = parse_xrandr_monitors(res.stdout)
                if mons:
                    return mons
            except Exception:
                pass
            try:
                res = subprocess.run([exe, "--query"], capture_output=True, text=True, timeout=3)
                return parse_xrandr_query_screens(res.stdout)
            except Exception:
                return []

        # ---- 几何 ---------------------------------------------------------
        def virtual_rect(self):
            # 每次重新查询根窗口尺寸，以适配运行期间的分辨率/显示器变化
            attrs = self._attrs(self.root)
            if attrs and attrs.width > 1 and attrs.height > 1:
                self._rw, self._rh = attrs.width, attrs.height
            return (0, 0, self._rw, self._rh)

        def monitors(self):
            self.virtual_rect()
            mons = self._xrandr_monitors()
            if mons:
                self._monitors_degraded = False
                return mons
            # 缺少 xrandr 或其输出无法解析时，只能把整个根窗口当作一个“显示器”
            self._monitors_degraded = True
            return [(0, 0, self._rw, self._rh)]

        def primary_rect(self):
            mons = self._xrandr_monitors()
            return mons[0] if mons else (0, 0, self._rw, self._rh)

        def work_area(self):
            return self.primary_rect()

        def remember_foreground(self):
            pass

        def close(self):
            if getattr(self, "dpy", None):
                try:
                    self.xlib.XCloseDisplay(self.dpy)
                except Exception:
                    pass
                self.dpy = None

        # ---- 抓取 ---------------------------------------------------------
        def grab(self, rect=None) -> Shot:
            x, y, w, h = rect if rect is not None else (0, 0, self._rw, self._rh)
            ix0, iy0 = max(0, int(x)), max(0, int(y))
            ix1, iy1 = min(self._rw, int(x + w)), min(self._rh, int(y + h))
            if ix1 <= ix0 or iy1 <= iy0:
                raise CaptureError("截图区域不在可见屏幕范围内。")
            self._last_xerror = 0
            ptr = self.xlib.XGetImage(self.dpy, self.root, ix0, iy0, ix1 - ix0, iy1 - iy0,
                                      ctypes.c_ulong(-1).value, 2)  # AllPlanes, ZPixmap
            if not ptr:
                raise CaptureError("X11 屏幕捕获失败：显示服务器拒绝了访问，可能权限不足、锁屏或显示服务异常。")
            try:
                img = ctypes.cast(ptr, ctypes.POINTER(_XImage)).contents
                raw = ctypes.string_at(img.data, img.bytes_per_line * img.height)
                return ximage_to_shot(img.width, img.height, raw, img.bytes_per_line, img.bits_per_pixel,
                                      img.byte_order, img.red_mask, img.green_mask, img.blue_mask)
            finally:
                try:
                    self.xlib.XDestroyImage(ptr)
                except Exception:
                    pass

        # ---- 活动窗口 -----------------------------------------------------
        def _active_window_id(self):
            win = None
            vals = self._prop_longs(self.root, getattr(self, "_atom_active", 0), 1)
            if vals:
                win = vals[0]
            if not win:
                focus = ctypes.c_ulong(0)
                revert = ctypes.c_int(0)
                self.xlib.XGetInputFocus(self.dpy, ctypes.byref(focus), ctypes.byref(revert))
                if focus.value not in (0, 1, 3):  # None / PointerRoot / RootWindow
                    win = focus.value
            return win

        def active_window(self, after_hide: bool = False):
            if not after_hide:
                return None
            win = self._active_window_id()
            attrs = self._attrs(win)
            # 刚隐藏窗口时窗口管理器可能尚未切走焦点：短暂重试
            for _ in range(4):
                if win and attrs and attrs.width > 1 and attrs.height > 1 and attrs.map_state == 2:  # IsViewable
                    break
                time.sleep(0.08)
                win = self._active_window_id()
                attrs = self._attrs(win)
            if not win or not attrs or attrs.width <= 1 or attrs.height <= 1 or attrs.map_state != 2:
                raise CaptureError("未找到可截图的当前窗口（目标可能已最小化或不可见）。\n请先点击目标窗口，再切回本程序点击“当前窗口”。")
            dx, dy, child = ctypes.c_int(0), ctypes.c_int(0), ctypes.c_ulong(0)
            if not self.xlib.XTranslateCoordinates(self.dpy, win, self.root, 0, 0,
                                                   ctypes.byref(dx), ctypes.byref(dy), ctypes.byref(child)):
                raise CaptureError("无法获取目标窗口在屏幕上的位置。")
            ext = (self._prop_longs(win, getattr(self, "_atom_extents", 0), 4) or []) + [0, 0, 0, 0]
            left, right, top, bottom = (max(0, int(v)) for v in ext[:4])
            x, y = dx.value - left, dy.value - top
            w, h = attrs.width + left + right, attrs.height + top + bottom
            return (x, y, w, h)


# ===========================================================================
# 5. Linux Wayland / 兜底后端：调用系统已有截图工具
# ===========================================================================
_GEOM_RE = re.compile(r"^(-?\d+)\s*,\s*(-?\d+)\s+(\d+)\s*x\s*(\d+)$")


def _validated_geometry(raw: str):
    """校验 slurp 输出的选择框几何信息，避免把异常值透传给 grim -g。

    接受形如 "10,20 300x200"（可为负坐标，分隔可含多余空白）；非法时返回 None。
    """
    m = _GEOM_RE.match((raw or "").strip())
    if not m:
        return None
    x, y, w, h = (int(g) for g in m.groups())
    if w <= 0 or h <= 0:
        return None
    # 防御极端值：屏幕几何不可能超过这一量级，超出视为异常
    if abs(x) > 100000 or abs(y) > 100000 or w > 100000 or h > 100000:
        return None
    return (x, y, w, h)


class ToolBackend:
    """Wayland 无法用 X11 接口时，交给桌面自带的命令行截图工具。"""

    name = "Linux 截图工具"
    native = False
    per_monitor = False

    def __init__(self):
        self.tools = {}
        for name in ("gnome-screenshot", "spectacle", "grim", "slurp", "scrot", "import"):
            p = shutil.which(name)
            if p:
                self.tools[name] = p

    def close(self) -> None:
        pass

    def _plan(self, mode: str):
        t = self.tools
        if mode == "full":
            if "gnome-screenshot" in t:
                return ("cmd", [t["gnome-screenshot"], "-f"])
            if "spectacle" in t:
                return ("cmd", [t["spectacle"], "-b", "-n", "-f", "-o"])
            if "grim" in t:
                return ("cmd", [t["grim"]])
            if "scrot" in t:
                return ("cmd", [t["scrot"], "-o"])
            if "import" in t:
                return ("cmd", [t["import"], "-window", "root"])
        elif mode == "window":
            if "gnome-screenshot" in t:
                return ("cmd", [t["gnome-screenshot"], "-w", "-f"])
            if "spectacle" in t:
                return ("cmd", [t["spectacle"], "-b", "-n", "-a", "-o"])
        elif mode == "region":
            if "gnome-screenshot" in t:
                return ("cmd", [t["gnome-screenshot"], "-a", "-f"])
            if "spectacle" in t:
                return ("cmd", [t["spectacle"], "-b", "-n", "-r", "-o"])
            if "grim" in t and "slurp" in t:
                return ("slurp_grim", None)
            if "scrot" in t:
                return ("cmd", [t["scrot"], "-s", "-o"])
            if "import" in t:
                return ("cmd", [t["import"]])
        return None

    def supports(self, mode: str) -> bool:
        return self._plan(mode) is not None

    def guidance(self, mode: str) -> str:
        label = {"full": "全屏", "window": "当前窗口", "region": "区域"}.get(mode, mode)
        if mode == "window":
            return ("当前 Wayland 会话没有可用的活动窗口截图工具。\n"
                    "请安装 gnome-screenshot 或 spectacle，或在 X11（Xorg）会话下使用。")
        return (f"当前 Wayland 会话没有可用于“{label}截图”的工具。\n"
                "请安装 gnome-screenshot、spectacle、grim（区域截图还需 slurp）或 scrot 后重试；\n"
                "也可以改用 X11（Xorg）会话，ShotSnap 原生支持 X11。")

    def _run(self, cmd, timeout=180):
        try:
            return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        except FileNotFoundError as exc:
            raise CaptureError(f"找不到截图工具：{cmd[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise CaptureError("截图工具长时间没有响应（已超时）。") from exc
        except OSError as exc:
            raise CaptureError(f"无法启动截图工具 {cmd[0]}：{exc}") from exc

    def capture_tool(self, mode: str, out_path: str) -> bool:
        """成功返回 True；用户取消返回 False；失败抛 CaptureError。"""
        plan = self._plan(mode)
        if plan is None:
            raise CaptureError(self.guidance(mode))
        kind, base = plan
        try:
            if os.path.exists(out_path):
                os.unlink(out_path)
        except OSError:
            pass

        if kind == "slurp_grim":
            sel = self._run([self.tools["slurp"]], timeout=180)
            geom_raw = (sel.stdout or b"").decode("utf-8", "replace").strip()
            if sel.returncode != 0 or not geom_raw:
                return False  # 用户按 Esc 取消
            geom = _validated_geometry(geom_raw)
            if geom is None:
                raise CaptureError(f"未识别出有效的框选区域（slurp 输出：{geom_raw!r}）。")
            x, y, w, h = geom
            res = self._run([self.tools["grim"], "-g", f"{x},{y} {w}x{h}", out_path])
        else:
            res = self._run(base + [out_path])

        if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
            return True
        try:
            if os.path.exists(out_path):
                os.unlink(out_path)
        except OSError:
            pass
        err = (res.stderr or b"").decode("utf-8", "replace").strip()
        if res.returncode != 0 and err:
            tail = err.splitlines()[-1][:240]
            raise CaptureError(f"截图工具执行失败（退出码 {res.returncode}）：\n{tail}")
        return False


def make_backend():
    if IS_WIN:
        return WindowsBackend()
    if IS_LINUX:
        session = os.environ.get("XDG_SESSION_TYPE", "").lower()
        wayland = session == "wayland" or (not session and bool(os.environ.get("WAYLAND_DISPLAY")))
        if not wayland:
            try:
                return X11Backend()
            except BackendUnavailable as exc:
                tools = ToolBackend()
                if any(tools.supports(m) for m in ("full", "window", "region")):
                    return tools
                raise exc
        tools = ToolBackend()
        if any(tools.supports(m) for m in ("full", "window", "region")):
            return tools
        raise BackendUnavailable(
            "当前是 Wayland 会话，但没有找到可用的截图工具。\n\n"
            "请安装 gnome-screenshot、spectacle、grim（区域截图还需 slurp）或 scrot 之一；\n"
            "或者注销后在登录界面选择 X11（Xorg）会话，ShotSnap 可直接原生截图。")
    raise BackendUnavailable("ShotSnap 目前仅支持 Windows 与带图形界面的 Linux。")


# ===========================================================================
# 6. 界面（tkinter）
# ===========================================================================
class Fonts:
    def __init__(self, root, scale: float):
        available = set(tkfont.families(root))
        if IS_WIN:
            prefs = ["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "SimSun"]
        else:
            prefs = ["Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Micro Hei",
                     "Microsoft YaHei", "Droid Sans Fallback", "DejaVu Sans"]
        self.family = next((f for f in prefs if f in available), "TkDefaultFont")
        self.scale = scale
        self._cache = {}

    def get(self, pt: float, bold: bool = False):
        key = (round(pt, 2), bool(bold))
        if key not in self._cache:
            px = max(8, int(round(pt * 96.0 / 72.0 * self.scale)))
            self._cache[key] = tkfont.Font(family=self.family, size=-px, weight="bold" if bold else "normal")
        return self._cache[key]

    def px(self, px: int, bold: bool = False):
        """按物理像素字号取字体（负数字号），用于需要精确比例的场景。"""
        px = max(8, int(px))
        key = ("px", px, bool(bold))
        if key not in self._cache:
            self._cache[key] = tkfont.Font(family=self.family, size=-px, weight="bold" if bold else "normal")
        return self._cache[key]


_TkBase = tk.Toplevel if tk is not None else object


class RegionOverlay(_TkBase):
    """覆盖整个虚拟桌面的框选浮层；背景是预先抓好的屏幕快照（不依赖合成器透明度）。"""

    def __init__(self, master, shot: Shot, rect, scale: float, fonts: Fonts, hint_center):
        super().__init__(master)
        self.result = None
        self.vx, self.vy, self.vw, self.vh = rect
        self.scale = scale
        self.fonts = fonts
        self._sx = self._sy = 0
        self._dragging = False
        vx, vy, vw, vh = self.vx, self.vy, self.vw, self.vh

        self.withdraw()
        self.overrideredirect(True)
        # 注意：Tk 的 "-x" 表示“距右边缘”，负的绝对坐标必须写成 "+-123" 才能落到主屏左侧/上方的显示器
        geo = f"{vw}x{vh}+{vx}+{vy}"
        self.geometry(geo)
        self.configure(bg="#000000")
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass

        cv = tk.Canvas(self, width=vw, height=vh, bg="#000000", highlightthickness=0, bd=0, cursor="crosshair")
        cv.pack(fill="both", expand=True)
        self.canvas = cv
        self._photo = None
        try:
            png = encode_png(shot, dim=0.45, compresslevel=3)
            photo = tk.PhotoImage(master=self, data=base64.b64encode(png).decode("ascii"))
            self._photo = photo
            cv.create_image(0, 0, image=photo, anchor="nw")
        except Exception:
            # 极大分辨率下预览图可能占用过多内存：退回半透明遮罩
            try:
                self.attributes("-alpha", 0.35)
            except tk.TclError:
                pass
            cv.configure(bg="#0b1220")

        s = scale
        hx, hy = hint_center
        hx = max(int(150 * s), min(vw - int(150 * s), int(hx)))
        hy = max(int(22 * s), min(vh - int(22 * s), int(hy)))
        pw, ph = int(292 * s), int(30 * s)
        cv.create_rectangle(hx - pw // 2, hy - ph // 2, hx + pw // 2, hy + ph // 2,
                            fill="#0b1523", outline=C_ACCENT, width=max(1, int(round(s))))
        cv.create_text(hx, hy, text="拖动鼠标框选区域  ·  Esc / 右键取消", fill="#f8fafc", font=fonts.get(9.5))

        self._rect = cv.create_rectangle(0, 0, 0, 0, outline=C_ACCENT, width=max(2, int(round(2 * s))), state="hidden")
        self._handles = [cv.create_rectangle(0, 0, 0, 0, fill="#f8fafc", outline=C_ACCENT,
                                             width=max(1, int(round(s))), state="hidden") for _ in range(4)]
        self._dim_bg = cv.create_rectangle(0, 0, 0, 0, fill="#0b1523", outline=C_ACCENT,
                                           width=max(1, int(round(s))), state="hidden")
        self._dim_tx = cv.create_text(0, 0, text="", fill="#f8fafc", font=fonts.get(9, True), state="hidden")

        cv.bind("<ButtonPress-1>", self._press)
        cv.bind("<B1-Motion>", self._motion)
        cv.bind("<ButtonRelease-1>", self._release)
        cv.bind("<Button-3>", lambda e: self._cancel())
        self.bind_all("<Escape>", self._on_esc)

        self.deiconify()
        self.geometry(geo)
        self.update_idletasks()
        self.lift()
        try:
            self.focus_force()
        except tk.TclError:
            pass
        self._after_id = self.after(40, self._raise_again)

    def _raise_again(self):
        try:
            if self.winfo_exists():
                self.lift()
                self.attributes("-topmost", True)
                self.focus_force()
        except tk.TclError:
            pass

    def _on_esc(self, _event=None):
        self._cancel()
        return "break"

    def _cancel(self):
        self.result = None
        self._close()

    def _close(self):
        try:
            if getattr(self, "_after_id", None):
                self.after_cancel(self._after_id)
        except tk.TclError:
            pass
        try:
            self.unbind_all("<Escape>")
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass

    def _clamp(self, value, lo, hi):
        return max(lo, min(hi, int(value)))

    def _press(self, event):
        self._sx = self._clamp(event.x, 0, self.vw - 1)
        self._sy = self._clamp(event.y, 0, self.vh - 1)
        self._dragging = True
        self._draw(self._sx, self._sy)

    def _motion(self, event):
        if self._dragging:
            self._draw(self._clamp(event.x, 0, self.vw), self._clamp(event.y, 0, self.vh))

    def _release(self, event):
        if not self._dragging:
            return
        self._dragging = False
        ex, ey = self._clamp(event.x, 0, self.vw), self._clamp(event.y, 0, self.vh)
        x1, x2 = sorted((self._sx, ex))
        y1, y2 = sorted((self._sy, ey))
        if x2 - x1 >= 3 and y2 - y1 >= 3:
            self.result = (self.vx + x1, self.vy + y1, x2 - x1, y2 - y1)
            self._close()
        else:
            self._draw(self._sx, self._sy)  # 只是点击：保持框选界面，重新拖拽即可

    def _draw(self, cx, cy):
        cv, s = self.canvas, self.scale
        x1, x2 = sorted((self._sx, cx))
        y1, y2 = sorted((self._sy, cy))
        w, h = x2 - x1, y2 - y1
        if w < 1 or h < 1:
            for item in [self._rect, self._dim_bg, self._dim_tx] + self._handles:
                cv.itemconfigure(item, state="hidden")
            return
        cv.coords(self._rect, x1, y1, x2, y2)
        cv.itemconfigure(self._rect, state="normal")
        hs = max(3, int(round(3.5 * s)))
        corners = [(x1, y1), (x2, y1), (x1, y2), (x2, y2)]
        for item, (px, py) in zip(self._handles, corners):
            cv.coords(item, px - hs, py - hs, px + hs, py + hs)
            cv.itemconfigure(item, state="normal")
        text = f"{w} × {h}"
        font = self.fonts.get(9, True)
        tw = font.measure(text) + int(16 * s)
        th = font.metrics("linespace") + int(8 * s)
        lx1 = x2 - tw
        ly1 = y2 + int(6 * s)
        if ly1 + th > self.vh:
            ly1 = y2 - th - int(6 * s)
        ly1 = max(0, min(self.vh - th, ly1))
        lx1 = max(0, min(self.vw - tw, lx1))
        cv.coords(self._dim_bg, lx1, ly1, lx1 + tw, ly1 + th)
        cv.coords(self._dim_tx, lx1 + tw // 2, ly1 + th // 2)
        cv.itemconfigure(self._dim_bg, state="normal")
        cv.itemconfigure(self._dim_tx, text=text, state="normal")
        cv.tag_raise(self._dim_bg)
        cv.tag_raise(self._dim_tx)
        cv.tag_raise(self._rect)


class App:
    def __init__(self, root, backend, save_dir: str, initial_delay: float = 0.0, notice: str = None):
        self.root = root
        self.backend = backend
        self.save_dir = save_dir
        self.delay = max(0.0, min(30.0, float(initial_delay or 0.0)))
        self._startup_notice = notice
        self.busy = False
        self.last_image = None  # Shot 或 None（工具后端直接产出文件）
        self.last_file = None
        self.last_path = None
        self.last_extra_paths = []  # 全屏截图时各单显示器的另存文件
        self._preview_photo = None
        self._closed = False

        root.title(f"{APP_NAME} 截图")
        root.configure(bg=C_BG)
        root.resizable(False, False)
        root.withdraw()
        self.scale = self._detect_scale()
        self.fonts = Fonts(root, self.scale)
        self._icon = self._make_icon()
        try:
            root.iconphoto(True, self._icon)
        except tk.TclError:
            pass
        self._build()
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.bind("<F1>", lambda e: self._trigger("full"))
        root.bind("<F2>", lambda e: self._trigger("window"))
        root.bind("<F3>", lambda e: self._trigger("region"))
        self._place_window()
        root.deiconify()
        if IS_WIN:
            apply_dark_titlebar(root)
        root.lift()
        try:
            root.focus_force()
        except tk.TclError:
            pass
        self._poll_job = root.after(250, self._poll_foreground)
        if notice:
            self._set_status("指定保存目录不可写，已自动切换", "warn")
            self.root.after(150, self._show_startup_notice)

    def _show_startup_notice(self):
        if self._closed or not self._startup_notice:
            return
        try:
            messagebox.showwarning("保存目录已调整", self._startup_notice, parent=self.root)
        except tk.TclError:
            pass

    def _show_about(self):
        """点击标题旁的版本号时弹出简要功能说明。"""
        text = (
            "ShotSnap 是一款绿色免安装的桌面截图工具，仅本地保存、不联网。\n"
            f"作者：{AUTHOR}\n\n"
            "• 全屏截图（F1）：把全部显示器截成一张合成图，并为每个显示器分别另存一份单屏截图（_display1、_display2…）。\n"
            "• 当前窗口（F2）：先激活目标窗口，再切回本程序点击“当前窗口”。\n"
            "• 区域截图（F3）：拖动鼠标框选，松开即截；Esc 或右键取消。\n"
            "• 支持 0/1/3/5 秒延迟、缩略预览、另存为和更换保存目录。\n"
            "• 截图自动保存为 PNG 到 screenshots 文件夹（不可写时自动回退）。"
        )
        try:
            messagebox.showinfo(f"ShotSnap v{VERSION} · 功能说明", text, parent=self.root)
        except tk.TclError:
            pass

    # ---- 基础设置 ---------------------------------------------------------
    def _detect_scale(self) -> float:
        dpi = 96.0
        if IS_WIN:
            try:
                dpi = float(_user32.GetDpiForSystem())
            except Exception:
                try:
                    dpi = float(_user32.GetDpiForWindow(self.root.winfo_id()))
                except Exception:
                    dpi = 96.0
                    try:  # Windows 8.1 / Server 2012 R2 等旧系统
                        hdc = _GetDC(None)
                        if hdc:
                            dpi = float(_GetDeviceCaps(hdc, 88) or 96)  # LOGPIXELSX
                            _ReleaseDC(None, hdc)
                    except Exception:
                        pass
        else:
            try:
                dpi = float(self.root.winfo_fpixels("1i"))
            except Exception:
                dpi = 96.0
        scale = max(1.0, min(2.5, dpi / 96.0))
        # 高缩放 + 小屏幕（如 1366x768 @150%）时按工作区把整体界面缩到刚好放得下
        try:
            _wx, _wy, aw, ah = self.backend.work_area()
            if aw > 200 and ah > 200:
                fit = min((aw - 16) / 580.0, (ah - 16) / 520.0)
                scale = min(scale, max(1.0, fit))
        except Exception:
            pass
        return scale

    def _make_icon(self):
        size = 48
        img = tk.PhotoImage(master=self.root, width=size, height=size)
        img.put(C_BG, to=(0, 0, size, size))
        c, t, arm = "#38bdf8", 4, 11
        # 四个取景角
        img.put(c, to=(5, 5, 5 + arm, 5 + t)); img.put(c, to=(5, 5, 5 + t, 5 + arm))
        img.put(c, to=(size - 5 - arm, 5, size - 5, 5 + t)); img.put(c, to=(size - 5 - t, 5, size - 5, 5 + arm))
        img.put(c, to=(5, size - 5 - t, 5 + arm, size - 5)); img.put(c, to=(5, size - 5 - arm, 5 + t, size - 5))
        img.put(c, to=(size - 5 - arm, size - 5 - t, size - 5, size - 5))
        img.put(c, to=(size - 5 - t, size - 5 - arm, size - 5, size - 5))
        img.put("#34d399", to=(17, 17, 31, 31))
        img.put(C_BG, to=(21, 21, 27, 27))
        return img

    def _flat_button(self, parent, text, command, small=False):
        s = self.scale
        btn = tk.Button(parent, text=text, command=command, font=self.fonts.get(8.5 if small else 9, True),
                        relief="flat", bd=0, highlightthickness=0, padx=int((8 if small else 12) * s),
                        pady=int((3 if small else 5) * s), cursor="hand2", bg=C_CHIP, fg=C_TEXT,
                        activebackground=C_CARD_H, activeforeground=C_TEXT, disabledforeground="#56657a",
                        takefocus=0)
        btn.bind("<Enter>", lambda e: btn.configure(bg=C_CARD_H) if str(btn["state"]) == "normal" else None)
        btn.bind("<Leave>", lambda e: btn.configure(bg=C_CHIP) if str(btn["state"]) == "normal" else None)
        return btn

    # ---- 界面搭建 ---------------------------------------------------------
    def _build(self):
        s = self.scale
        pad = int(20 * s)
        content_w = int(520 * s)

        body = tk.Frame(self.root, bg=C_BG)
        body.pack(fill="both", expand=True, padx=pad, pady=(int(15 * s), int(13 * s)))

        # 顶部标题
        head = tk.Frame(body, bg=C_BG)
        head.pack(fill="x")
        left = tk.Frame(head, bg=C_BG)
        left.pack(side="left", anchor="w")
        title_row = tk.Frame(left, bg=C_BG)
        title_row.pack(anchor="w")
        ver_px = max(10, int(round(13 * s)))
        title_px = ver_px * 2  # 版本号字号固定为标题的 0.5 倍（整数字号，保证任意缩放下比例精确）
        self.title_lbl = tk.Label(title_row, text="ShotSnap 截图", bg=C_BG, fg=C_TEXT,
                                  font=self.fonts.px(title_px, True))
        self.title_lbl.pack(side="left")
        self.version_lbl = tk.Label(title_row, text=f"v{VERSION}", bg=C_BG, fg=C_ACCENT,
                                    font=self.fonts.px(ver_px, True), cursor="hand2")
        self.version_lbl.pack(side="left", anchor="s", padx=(int(7 * s), 0), pady=(0, int(4 * s)))
        self.version_lbl.bind("<Button-1>", lambda e: self._show_about())
        self.version_lbl.bind("<Enter>", lambda e: self.version_lbl.configure(fg="#7dd3fc"))
        self.version_lbl.bind("<Leave>", lambda e: self.version_lbl.configure(fg=C_ACCENT))
        tk.Label(left, text="全屏 · 当前窗口 · 区域框选　|　本地保存 PNG，不联网", bg=C_BG, fg=C_MUTED,
                 font=self.fonts.get(9)).pack(anchor="w", pady=(int(3 * s), 0))
        badge = tk.Label(head, text="绿色免安装", bg="#102b3d", fg="#7dd3fc", font=self.fonts.get(8.5, True),
                         padx=int(9 * s), pady=int(4 * s))
        badge.pack(side="right", anchor="n", pady=(int(4 * s), 0))

        # 三个功能卡片
        cards = tk.Frame(body, bg=C_BG)
        cards.pack(fill="x", pady=(int(12 * s), 0))
        for i in range(3):
            cards.columnconfigure(i, weight=1, uniform="cards")
        specs = [
            ("全屏截图", "合成图 + 每屏各一份", "F1", "#38bdf8", lambda: self._trigger("full")),
            ("当前窗口", "切换前的活动窗口", "F2", "#a78bfa", lambda: self._trigger("window")),
            ("区域截图", "拖拽鼠标框选区域", "F3", "#34d399", lambda: self._trigger("region")),
        ]
        for i, (title, sub, key, accent, cmd) in enumerate(specs):
            card = self._make_card(cards, title, sub, key, accent, cmd)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else int(7 * s), 0 if i == 2 else int(7 * s)))

        # 延迟选项
        opt = tk.Frame(body, bg=C_BG)
        opt.pack(fill="x", pady=(int(11 * s), int(8 * s)))
        tk.Label(opt, text="截图延迟", bg=C_BG, fg=C_MUTED, font=self.fonts.get(9)).pack(side="left")
        self._delay_chips = {}
        for val, label in ((0.0, "立即"), (1.0, "1 秒"), (3.0, "3 秒"), (5.0, "5 秒")):
            chip = tk.Label(opt, text=label, font=self.fonts.get(8.5, True), padx=int(10 * s), pady=int(4 * s),
                            cursor="hand2", bg=C_CHIP, fg=C_MUTED)
            chip.pack(side="left", padx=(int(6 * s), 0))
            chip.bind("<Button-1>", lambda e, v=val: self._set_delay(v))
            self._delay_chips[val] = chip
        tk.Label(opt, text="快捷键  F1 / F2 / F3", bg=C_BG, fg="#5f738a", font=self.fonts.get(8.5)).pack(side="right")
        self._style_delay_chips()

        # 预览区
        self.preview_w, self.preview_h = content_w, int(158 * s)
        self.preview = tk.Canvas(body, width=self.preview_w, height=self.preview_h, bg=C_PREVIEW,
                                 highlightthickness=1, highlightbackground=C_BORDER, bd=0, takefocus=0)
        self.preview.pack()
        self.preview.create_text(self.preview_w // 2, self.preview_h // 2 - int(8 * s), text="截图预览",
                                 fill="#3f5269", font=self.fonts.get(11, True))
        self.preview.create_text(self.preview_w // 2, self.preview_h // 2 + int(13 * s),
                                 text="点击上方按钮或按 F1 / F2 / F3 开始", fill="#33455a", font=self.fonts.get(8.5))

        # 状态与操作
        res = tk.Frame(body, bg=C_BG)
        res.pack(fill="x", pady=(int(10 * s), 0))
        self.status_lbl = tk.Label(res, text="就绪 · 选择一种截图方式", bg=C_BG, fg=C_MUTED,
                                   font=self.fonts.get(9.5, True), anchor="w")
        self.status_lbl.pack(side="left", fill="x", expand=True)
        self.btn_open = self._flat_button(res, "打开文件夹", self._open_folder)
        self.btn_open.pack(side="right")
        self.btn_saveas = self._flat_button(res, "另存为…", self._save_as)
        self.btn_saveas.pack(side="right", padx=(0, int(7 * s)))
        self._set_result_buttons(False, True)

        # 保存目录
        drow = tk.Frame(body, bg=C_BG)
        drow.pack(fill="x", pady=(int(8 * s), 0))
        tk.Label(drow, text="保存到", bg=C_BG, fg="#5f738a", font=self.fonts.get(8.5)).pack(side="left")
        self.dir_lbl = tk.Label(drow, text=shorten_path(self.save_dir, 48), bg=C_BG, fg=C_MUTED,
                                font=self.fonts.get(8.5), cursor="hand2", anchor="w")
        self.dir_lbl.pack(side="left", padx=(int(7 * s), int(7 * s)))
        self.dir_lbl.bind("<Button-1>", lambda e: self._open_folder())
        btn_dir = self._flat_button(drow, "更改…", self._choose_dir, small=True)
        btn_dir.pack(side="right")

    def _make_card(self, parent, title, sub, key, accent, command):
        s = self.scale
        card = tk.Frame(parent, bg=C_CARD, highlightbackground=C_BORDER, highlightthickness=1, cursor="hand2")
        stripe = tk.Frame(card, bg=accent, width=max(3, int(round(4 * s))))
        stripe.pack(side="left", fill="y")
        body = tk.Frame(card, bg=C_CARD, height=int(86 * s))
        body.pack(side="left", fill="both", expand=True)
        body.pack_propagate(False)
        top = tk.Frame(body, bg=C_CARD)
        top.pack(fill="x", padx=(int(12 * s), int(9 * s)), pady=(int(11 * s), 0))
        t = tk.Label(top, text=title, bg=C_CARD, fg=C_TEXT, font=self.fonts.get(12.5, True), anchor="w")
        t.pack(side="left")
        k = tk.Label(top, text=key, bg="#101a28", fg=accent, font=self.fonts.get(8, True),
                     padx=int(5 * s), pady=int(2 * s))
        k.pack(side="right")
        sub_lbl = tk.Label(body, text=sub, bg=C_CARD, fg=C_MUTED, font=self.fonts.get(8.5),
                           justify="left", anchor="w", wraplength=int(128 * s))
        sub_lbl.pack(fill="x", padx=(int(12 * s), int(6 * s)), pady=(int(5 * s), 0))
        bg_widgets = [card, stripe, body, top, t, sub_lbl]

        def repaint(bg):
            for w in bg_widgets:
                w.configure(bg=bg)

        def on_click(_e=None):
            command()

        for w in bg_widgets + [k]:
            w.bind("<Button-1>", on_click)
        for w in bg_widgets:
            w.bind("<Enter>", lambda e: repaint(C_CARD_H))
            w.bind("<Leave>", lambda e: repaint(C_CARD))
        return card

    def _place_window(self):
        self.root.update_idletasks()
        w, h = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        try:
            wx, wy, ww, wh = self.backend.work_area()
        except Exception:
            wx, wy, ww, wh = 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x = wx + max(0, (ww - w) // 2)
        y = wy + max(0, (wh - h) // 2)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _style_delay_chips(self):
        for val, chip in self._delay_chips.items():
            selected = abs(val - self.delay) < 1e-6
            chip.configure(bg=C_ACCENT if selected else C_CHIP, fg="#06131f" if selected else C_MUTED)

    def _set_delay(self, value: float):
        self.delay = float(value)
        self._style_delay_chips()

    def _set_result_buttons(self, can_save: bool, can_open: bool):
        for btn, enabled in ((self.btn_saveas, can_save), (self.btn_open, can_open)):
            btn.configure(state="normal" if enabled else "disabled", cursor="hand2" if enabled else "arrow",
                          bg=C_CHIP if enabled else "#18212d")

    def _set_status(self, text: str, kind: str = "muted"):
        color = {"ok": C_OK, "warn": C_WARN, "text": C_TEXT}.get(kind, C_MUTED)
        self.status_lbl.configure(text=text, fg=color)

    # ---- 主流程 -----------------------------------------------------------
    def _poll_foreground(self):
        if self._closed:
            return
        try:
            self.backend.remember_foreground()
        except Exception:
            pass
        self._poll_job = self.root.after(250, self._poll_foreground)

    def _hide_for_capture(self, seconds: float):
        self.root.withdraw()
        try:
            self.root.update()
        except tk.TclError:
            pass
        time.sleep(max(0.0, seconds) + 0.14)

    def _show_main(self):
        if self._closed:
            return
        try:
            if self.root.state() == "withdrawn":
                self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass

    def _trigger(self, mode: str):
        if self.busy or self._closed:
            return
        self.busy = True
        try:
            self._set_status("准备截图…", "muted")
            if not self.backend.native:
                self._trigger_tool(mode)
                return
            if mode == "full":
                self._hide_for_capture(self.delay)
                rect = self.backend.virtual_rect()
                img = self.backend.grab(rect)
                monitors = []
                degraded = False
                if getattr(self.backend, "per_monitor", False):
                    try:
                        monitors = self.backend.monitors()
                    except Exception:  # 枚举显示器失败不应影响合成图保存
                        traceback.print_exc()
                        monitors = []
                        degraded = True
                    if getattr(self.backend, "_monitors_degraded", False):
                        degraded = True
                self._show_main()
                self._finish_image(img, "全屏", rect, monitors, monitors_degraded=degraded)
            elif mode == "window":
                self._hide_for_capture(max(self.delay, 0.28))
                rect = self.backend.active_window(after_hide=True)
                img = self.backend.grab(rect)
                self._show_main()
                self._finish_image(img, "当前窗口")
            elif mode == "region":
                self._capture_region()
            else:
                raise CaptureError(f"未知的截图类型：{mode}")
        except CaptureError as exc:
            log.error(f"截图失败：{exc}", exc)
            self._fail(str(exc))
        except Exception as exc:  # 兜底：任何异常都不应让程序崩溃
            traceback.print_exc()
            log.error(f"截图过程中发生未预期的错误：{exc}", exc)
            self._fail(f"截图过程中发生未预期的错误：\n{type(exc).__name__}: {exc}")
        finally:
            self.busy = False
            self._show_main()

    def _capture_region(self):
        self._hide_for_capture(self.delay)
        rect = self.backend.virtual_rect()
        full = self.backend.grab(rect)
        vx, vy, vw, vh = rect
        px, py, pw, ph = self.backend.primary_rect()
        hx = px + pw // 2 - vx
        hy = py + int(34 * self.scale) - vy
        overlay = RegionOverlay(self.root, full, rect, self.scale, self.fonts, (hx, hy))
        self.root.wait_window(overlay)
        self._show_main()
        sel = overlay.result
        if not sel:
            self._set_status("已取消区域截图", "muted")
            return
        sx, sy, sw, sh = sel
        img = full.crop(sx - vx, sy - vy, sw, sh)
        self._finish_image(img, "区域")

    def _trigger_tool(self, mode: str):
        if not self.backend.supports(mode):
            raise CaptureError(self.backend.guidance(mode))
        settle = 0.30 if mode == "window" else 0.0
        self._set_status("等待截图工具…", "muted")
        self._hide_for_capture(max(self.delay, settle))
        try:
            os.makedirs(self.save_dir, exist_ok=True)
            path = unique_png_path(self.save_dir)
        except OSError as exc:
            raise CaptureError(friendly_os_error(exc, self.save_dir)) from exc
        ok = self.backend.capture_tool(mode, path)
        self._show_main()
        if not ok:
            self._set_status("已取消截图（或未获得桌面截图权限）", "muted")
            return
        kind = {"full": "全屏", "window": "当前窗口", "region": "区域"}[mode]
        self._finish_file(path, kind)

    def _fail(self, message: str):
        self._show_main()
        self._set_status("截图失败", "warn")
        try:
            messagebox.showerror("ShotSnap 截图失败", message, parent=self.root)
        except tk.TclError:
            pass

    # ---- 保存与预览 -------------------------------------------------------
    def _update_dir_label(self):
        self.dir_lbl.configure(text=shorten_path(self.save_dir, 48))

    def _clear_preview(self):
        self.preview.delete("all")

    def _show_preview_shot(self, img: Shot):
        try:
            png = img.to_png(dim=0.97, max_size=(self.preview_w - 2, self.preview_h - 2), compresslevel=3)
            photo = tk.PhotoImage(master=self.root, data=base64.b64encode(png).decode("ascii"))
        except Exception:
            self._clear_preview()
            self.preview.create_text(self.preview_w // 2, self.preview_h // 2, text="预览不可用",
                                     fill=C_MUTED, font=self.fonts.get(9.5))
            return
        self._preview_photo = photo
        self._clear_preview()
        self.preview.create_image(self.preview_w // 2, self.preview_h // 2, image=photo, anchor="center")

    def _show_preview_file(self, path: str):
        try:
            raw = Path(path).read_bytes()
            photo = tk.PhotoImage(master=self.root, data=base64.b64encode(raw).decode("ascii"))
            factor = max(1, -(-photo.width() // max(1, self.preview_w - 2)),
                         -(-photo.height() // max(1, self.preview_h - 2)))
            if factor > 1:
                photo = photo.subsample(factor, factor)
        except Exception:
            self._clear_preview()
            self.preview.create_text(self.preview_w // 2, self.preview_h // 2, text="预览不可用",
                                     fill=C_MUTED, font=self.fonts.get(9.5))
            return
        self._preview_photo = photo
        self._clear_preview()
        self.preview.create_image(self.preview_w // 2, self.preview_h // 2, image=photo, anchor="center")

    def _finish_image(self, img: Shot, kind: str, virtual_rect=None, monitors=None, monitors_degraded=False):
        self.last_image = img
        self.last_file = None
        self.last_path = None
        self.last_extra_paths = []
        self._show_preview_shot(img)
        try:
            os.makedirs(self.save_dir, exist_ok=True)
            path = unique_png_path(self.save_dir)
            img.save(path)
        except OSError as exc:
            self._show_main()
            self._set_status("自动保存失败 · 可点击“另存为…”", "warn")
            self._set_result_buttons(True, os.path.isdir(self.save_dir))
            try:
                messagebox.showerror("自动保存失败", friendly_os_error(exc, self.save_dir) +
                                     "\n\n截图仍在内存中，可点击“另存为…”选择其他位置。", parent=self.root)
            except tk.TclError:
                pass
            return
        self.last_path = path

        # 全屏截图：在合成图之外，为每个显示器另存一份 _displayN.png
        saved_monitors = []
        failure = None
        if monitors:
            vx, vy = (virtual_rect[0], virtual_rect[1]) if virtual_rect else (0, 0)
            stem = os.path.splitext(path)[0]
            for idx, (mx, my, mw, mh) in enumerate(monitors, 1):
                mpath = f"{stem}_display{idx}.png"
                try:
                    img.crop(mx - vx, my - vy, mw, mh).save(mpath)
                    saved_monitors.append(mpath)
                except (OSError, CaptureError) as exc:
                    failure = (idx, mpath, exc)
                    break
        self.last_extra_paths = saved_monitors
        self._set_result_buttons(True, True)
        if failure:
            idx, mpath, exc = failure
            self._show_main()
            self._set_status(f"合成图已保存 · 第 {idx} 张单屏失败", "warn")
            detail = friendly_os_error(exc, mpath) if isinstance(exc, OSError) else str(exc)
            try:
                messagebox.showwarning(
                    "单屏截图保存失败",
                    f"全屏合成图已保存，但第 {idx} 张单屏截图保存失败：\n\n{detail}\n\n"
                    f"已成功保存的单屏截图：{len(saved_monitors)} 张。", parent=self.root)
            except tk.TclError:
                pass
            return
        if saved_monitors:
            self._set_status(f"全屏已保存 · {img.w}×{img.h} · 单屏 {len(saved_monitors)} 张", "ok")
        elif kind == "全屏" and (monitors_degraded or not monitors):
            self._set_status(f"全屏已保存 · {img.w} × {img.h}（未获取到分屏信息，仅保存合成图）", "warn")
            try:
                messagebox.showwarning(
                    "多显示器信息不可用",
                    "已保存全屏合成图，但未能正确枚举各显示器，因此未单独保存每块屏幕的截图。\n\n"
                    "如需逐屏保存，请检查显卡驱动或多显示器配置后重试。", parent=self.root)
            except tk.TclError:
                pass
        else:
            self._set_status(f"{kind}截图已保存 · {img.w} × {img.h}", "ok")

    def _finish_file(self, path: str, kind: str):
        self.last_image = None
        self.last_file = path
        self.last_path = path
        self.last_extra_paths = []
        self._show_preview_file(path)
        dims = png_dimensions(path)
        suffix = f" · {dims[0]} × {dims[1]}" if dims else ""
        self._set_status(f"{kind}截图已保存{suffix}", "ok")
        self._set_result_buttons(True, True)

    def _save_as(self):
        if self.busy or (self.last_image is None and not self.last_file):
            return
        initial = os.path.basename(self.last_path) if self.last_path else time.strftime("ShotSnap_%Y%m%d_%H%M%S.png")
        initialdir = self.save_dir
        if self.last_path:
            current_dir = os.path.dirname(os.path.abspath(self.last_path))
            if os.path.isdir(current_dir):
                initialdir = current_dir
        try:
            chosen = filedialog.asksaveasfilename(
                parent=self.root, title="另存为 PNG 图片", initialdir=initialdir, initialfile=initial,
                defaultextension=".png", filetypes=[("PNG 图片", "*.png")])
        except tk.TclError:
            return
        if not chosen:
            return
        base, ext = os.path.splitext(chosen)
        if ext.lower() != ".png":
            chosen = (base if ext else chosen) + ".png"
        # 无论扩展名是否发生归一化，写盘前都统一判断目标文件是否已存在，防止静默覆盖
        if os.path.isfile(chosen):
            try:
                if not messagebox.askyesno("确认覆盖", f"目标文件已存在：\n{chosen}\n\n是否覆盖？", parent=self.root):
                    return
            except tk.TclError:
                return
        try:
            if self.last_image is not None:
                self.last_image.save(chosen)
            elif self.last_file and os.path.exists(self.last_file):
                copy_file_atomic(self.last_file, chosen)
            else:
                raise CaptureError("没有可保存的截图。")
        except OSError as exc:
            messagebox.showerror("保存失败", friendly_os_error(exc, chosen), parent=self.root)
            return
        except CaptureError as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            return
        self.last_path = chosen
        self._set_result_buttons(True, True)
        self._set_status("已另存为 " + os.path.basename(chosen), "ok")

    def _choose_dir(self):
        if self.busy:
            return
        try:
            chosen = filedialog.askdirectory(parent=self.root, title="选择自动保存目录", initialdir=self.save_dir)
        except tk.TclError:
            return
        if not chosen:
            return
        chosen = os.path.abspath(chosen)
        if not test_directory_writable(chosen):
            messagebox.showerror("目录不可写", f"没有写入权限或路径无效：\n{chosen}\n\n请选择其他目录。", parent=self.root)
            return
        self.save_dir = chosen
        self._update_dir_label()
        self._set_status("保存目录已更新", "ok")

    def _open_folder(self):
        folder = self.save_dir
        if self.last_path:
            parent = os.path.dirname(os.path.abspath(self.last_path))
            if os.path.isdir(parent):
                folder = parent
        try:
            open_folder(folder)
        except Exception as exc:
            messagebox.showinfo("打开文件夹", f"无法自动打开文件夹（{exc}）。\n\n请手动访问：\n{folder}", parent=self.root)

    def _on_close(self):
        self._closed = True
        try:
            if self._poll_job:
                self.root.after_cancel(self._poll_job)
        except Exception:
            pass
        try:
            self.backend.close()
        except Exception:
            pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass


# ===========================================================================
# 7. 入口
# ===========================================================================
def _delay_type(value):
    """解析 --delay：必须为 0-30 秒内的数值，超出则明确拒绝而非静默截断。"""
    try:
        sec = float(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"延迟秒数必须是数字，收到：{value!r}")
    if not (0.0 <= sec <= 30.0):
        raise argparse.ArgumentTypeError(f"延迟秒数必须在 0-30 之间，收到：{sec}")
    return sec


def parse_args(argv=None):
    parser = argparse.ArgumentParser(prog="shotsnap", description="ShotSnap 绿色免安装跨平台截图工具")
    parser.add_argument("--out", "-o", metavar="DIR", help="默认保存目录（默认：程序同级的 screenshots 目录）")
    parser.add_argument("--delay", "-d", type=_delay_type, default=0.0, metavar="SEC", help="默认截图延迟秒数（0-30）")
    parser.add_argument("--log", nargs="?", const="", metavar="PATH", help="把运行错误写入日志文件（缺省路径时用系统数据目录）")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    return parser.parse_args(argv)


def _fatal_ui(root, title: str, message: str) -> None:
    try:
        root.title(APP_NAME)
        root.geometry("360x90+200+200")
        root.deiconify()
        try:
            root.attributes("-topmost", True)
        except tk.TclError:
            pass
        root.update()
        messagebox.showerror(title, message, parent=root)
    except Exception:
        pass
    try:
        root.destroy()
    except Exception:
        pass


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.log is not None:
        log.configure(True, args.log or None)
        log.error("启动：ShotSnap 进入运行态，错误日志已开启")  # 可写性自检（失败会静默忽略）
    if tk is None:
        sys.stderr.write(f"ShotSnap 需要 Python 的 tkinter 图形组件，但加载失败：{_TK_IMPORT_ERROR}\n"
                         "Linux 请安装 python3-tk（Debian/Ubuntu：sudo apt install python3-tk）。\n")
        return 2
    if IS_WIN:
        enable_windows_dpi()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        sys.stderr.write(f"ShotSnap：无法打开图形界面（{exc}）。请在带桌面的会话中运行。\n")
        return 2
    root.withdraw()
    try:
        backend = make_backend()
    except CaptureError as exc:
        log.error(f"后端初始化失败：{exc}", exc)
        _fatal_ui(root, "ShotSnap 无法启动", str(exc))
        sys.stderr.write(f"ShotSnap：{exc}\n")
        return 1
    save_dir, notice = resolve_start_save_dir(args.out)
    App(root, backend, save_dir, args.delay or 0.0, notice)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

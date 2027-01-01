#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ShotSnap 自动化测试（标准库 unittest）。

运行：python -m unittest discover -s tests -v
纯逻辑测试不需要真实桌面；带 LIVE 标记的用例仅在对应平台且有图形会话时运行。
"""

from __future__ import annotations

import io
import os
import struct
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import shotsnap as s


def make_shot(pixels, w, h):
    """pixels: [(r,g,b), ...] 行优先，转成 BGRA bytes。"""
    buf = bytearray()
    for r, g, b in pixels:
        buf += bytes((b, g, r, 0))
    return s.Shot(w, h, bytes(buf))


class PngTests(unittest.TestCase):
    def test_roundtrip_crop_dim_and_scale(self):
        pixels = [
            (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255),
            (0, 0, 0), (128, 64, 32), (10, 20, 30), (40, 50, 60),
        ]
        shot = make_shot(pixels, 4, 2)
        png = shot.to_png()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(s.png_dimensions_from_bytes(png), (4, 2))

        try:
            from PIL import Image as PILImage
        except Exception:
            self.skipTest("需要 Pillow 来解码 PNG 做像素级校验")
        im = PILImage.open(io.BytesIO(png)).convert("RGB")
        self.assertEqual(im.size, (4, 2))
        self.assertEqual(im.getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(im.getpixel((3, 0)), (255, 255, 255))
        self.assertEqual(im.getpixel((1, 1)), (128, 64, 32))

        crop = shot.crop(1, 0, 2, 2)
        self.assertEqual((crop.w, crop.h), (2, 2))
        cim = PILImage.open(io.BytesIO(crop.to_png())).convert("RGB")
        self.assertEqual(cim.getpixel((0, 0)), (0, 255, 0))
        self.assertEqual(cim.getpixel((1, 1)), (10, 20, 30))

        # 越界裁剪被限制在图像内
        clamped = shot.crop(3, 1, 10, 10)
        self.assertEqual((clamped.w, clamped.h), (1, 1))
        with self.assertRaises(s.CaptureError):
            shot.crop(99, 99, 10, 10)

        dim = PILImage.open(io.BytesIO(shot.to_png(dim=0.5))).convert("RGB")
        self.assertEqual(dim.getpixel((0, 0)), (128, 0, 0))
        self.assertEqual(dim.getpixel((3, 0)), (128, 128, 128))

        small = PILImage.open(io.BytesIO(shot.to_png(max_size=(2, 1)))).convert("RGB")
        self.assertEqual(small.size, (2, 1))
        # 最近邻取中心：2x1 输出对应原图 col 1/3 与 row 1
        self.assertEqual(small.getpixel((0, 0)), (128, 64, 32))
        self.assertEqual(small.getpixel((1, 0)), (40, 50, 60))

    def test_png_dimensions_file_and_bad_input(self):
        pixels = [(i, i, i) for i in range(6)]
        shot = make_shot(pixels, 3, 2)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.png")
            shot.save(path)
            self.assertEqual(s.png_dimensions(path), (3, 2))
            bad = os.path.join(td, "bad.png")
            Path(bad).write_bytes(b"not a png")
            self.assertIsNone(s.png_dimensions(bad))
            self.assertIsNone(s.png_dimensions(os.path.join(td, "missing.png")))

    def test_invalid_shot(self):
        with self.assertRaises(ValueError):
            s.Shot(0, 1, b"")
        with self.assertRaises(ValueError):
            s.Shot(2, 2, b"\x00" * 15)


class StorageTests(unittest.TestCase):
    def test_unique_paths_and_atomic_write(self):
        with tempfile.TemporaryDirectory() as td:
            p1 = s.unique_png_path(td, "Test")
            self.assertTrue(p1.endswith(".png"))
            Path(p1).write_bytes(b"a")
            p2 = s.unique_png_path(td, "Test")
            self.assertNotEqual(p1, p2)
            target = os.path.join(td, "sub", "dir", "ok.png")
            s.save_bytes_atomic(target, b"hello")
            self.assertEqual(Path(target).read_bytes(), b"hello")
            # 失败时不留下临时文件
            bad_target = os.path.join(td, "sub", "dir")  # 目标是目录
            with self.assertRaises(OSError):
                s.save_bytes_atomic(bad_target, b"x")
            leftovers = [p.name for p in Path(td, "sub", "dir").iterdir() if ".tmp" in p.name]
            self.assertEqual(leftovers, [])

    def test_friendly_errors(self):
        self.assertIn("没有写入权限", s.friendly_os_error(PermissionError(), r"C:\x"))
        self.assertIn("磁盘空间不足", s.friendly_os_error(OSError(28, "No space"), r"C:\x"))
        self.assertIn("目录不存在", s.friendly_os_error(FileNotFoundError(), r"C:\x"))
        self.assertIn("无法写入", s.friendly_os_error(OSError(5, "io"), r"C:\x"))

    def test_pick_save_dir_prefers_empty_temp(self):
        with tempfile.TemporaryDirectory() as td:
            preferred = os.path.join(td, "shots")
            self.assertEqual(s.pick_save_dir(preferred), os.path.abspath(preferred))
            self.assertTrue(s.test_directory_writable(preferred))
            blocker = os.path.join(preferred, "blocker")
            Path(blocker).write_text("x")
            self.assertFalse(s.test_directory_writable(os.path.join(blocker, "sub")))

    def test_resolve_start_save_dir(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(s, "app_dir", return_value=Path(td) / "app"):
                ok = os.path.join(td, "ok 目录")
                chosen, notice = s.resolve_start_save_dir(ok)
                self.assertEqual(chosen, os.path.abspath(ok))
                self.assertIsNone(notice)
                self.assertTrue(os.path.isdir(chosen))

                blocker = os.path.join(td, "blocker")
                Path(blocker).write_text("x", encoding="utf-8")
                chosen, notice = s.resolve_start_save_dir(blocker)
                self.assertNotEqual(chosen, os.path.abspath(blocker))
                self.assertTrue(s.test_directory_writable(chosen))
                self.assertIn("不可写", notice)
                self.assertIn(blocker, notice)
                self.assertIn(chosen, notice)

                chosen, notice = s.resolve_start_save_dir(None)
                self.assertIsNone(notice)
                self.assertTrue(s.test_directory_writable(chosen))

    def test_shorten_path(self):
        long = "C:/" + "a" * 80 + "/end"
        out = s.shorten_path(long, 30)
        self.assertLessEqual(len(out), 31)
        self.assertIn("…", out)
        self.assertEqual(s.shorten_path("short", 30), "short")


class XImageTests(unittest.TestCase):
    def test_32bpp_standard_with_stride(self):
        # 2x2，stride 12（每行有效 8 字节 + 4 字节填充）；内存顺序 B,G,R,X
        raw = bytes([1, 2, 3, 0, 4, 5, 6, 0, 99, 99, 99, 99,
                     7, 8, 9, 0, 10, 11, 12, 0, 88, 88, 88, 88])
        shot = s.ximage_to_shot(2, 2, raw, 12, 32, 0, 0xFF0000, 0xFF00, 0xFF)
        self.assertEqual((shot.w, shot.h), (2, 2))
        self.assertEqual([tuple(shot.data[i * 4:i * 4 + 3]) for i in range(4)],
                         [(1, 2, 3), (4, 5, 6), (7, 8, 9), (10, 11, 12)])

    def test_24bpp_standard(self):
        raw = bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 0, 0])  # 第一行 3 像素 + 3 字节填充
        shot = s.ximage_to_shot(3, 1, raw, 12, 24, 0, 0xFF0000, 0xFF00, 0xFF)
        self.assertEqual([tuple(shot.data[i * 4:i * 4 + 3]) for i in range(3)],
                         [(1, 2, 3), (4, 5, 6), (7, 8, 9)])

    def test_16bpp_rgb565(self):
        # RGB565: 0xF800 红, 0x07E0 绿, 0x001F 蓝, 0xFFFF 白
        raw = struct.pack("<4H", 0xF800, 0x07E0, 0x001F, 0xFFFF)
        shot = s.ximage_to_shot(4, 1, raw, 8, 16, 0, 0xF800, 0x07E0, 0x001F)
        got = [tuple(shot.data[i * 4:i * 4 + 3]) for i in range(4)]
        self.assertEqual(got, [(0, 0, 255), (0, 255, 0), (255, 0, 0), (255, 255, 255)])

    def test_ximage_invalid(self):
        with self.assertRaises(s.CaptureError):
            s.ximage_to_shot(0, 1, b"1234", 4, 32, 0, 0xFF0000, 0xFF00, 0xFF)
        with self.assertRaises(s.CaptureError):
            s.ximage_to_shot(2, 2, b"short", 8, 32, 0, 0xFF0000, 0xFF00, 0xFF)
        # 行宽不足以容纳一行像素：必须报错而不是静默产生错位图像
        with self.assertRaises(s.CaptureError) as ctx:
            s.ximage_to_shot(2, 1, b"\x00" * 16, 4, 32, 0, 0xFF0000, 0xFF00, 0xFF)
        self.assertIn("行宽不足", str(ctx.exception))
        # 不支持的极低 bpp
        with self.assertRaises(s.CaptureError):
            s.ximage_to_shot(2, 1, b"\x00" * 16, 4, 4, 0, 0, 0, 0)


class ToolBackendTests(unittest.TestCase):
    def _backend(self, tools):
        fake_which = lambda name: f"/usr/bin/{name}" if name in tools else None
        with mock.patch.object(s.shutil, "which", side_effect=fake_which):
            return s.ToolBackend()

    def test_plans_prefer_gnome_then_spectacle_then_grim(self):
        b = self._backend({"gnome-screenshot", "spectacle", "grim", "slurp"})
        for mode in ("full", "window", "region"):
            self.assertTrue(b._plan(mode)[1][0].endswith("gnome-screenshot"))
        b = self._backend({"spectacle", "grim"})
        self.assertTrue(b._plan("full")[1][0].endswith("spectacle"))
        self.assertEqual(b._plan("window")[1][1:4], ["-b", "-n", "-a"])
        self.assertEqual(b._plan("region")[1][1:4], ["-b", "-n", "-r"])
        b = self._backend({"grim"})
        self.assertEqual(b._plan("full"), ("cmd", ["/usr/bin/grim"]))
        self.assertIsNone(b._plan("window"))
        self.assertIsNone(b._plan("region"))
        b = self._backend({"grim", "slurp"})
        self.assertEqual(b._plan("region")[0], "slurp_grim")
        b = self._backend({"scrot", "import"})
        self.assertEqual(b._plan("region")[1][0], "/usr/bin/scrot")
        b = self._backend(set())
        self.assertFalse(any(b.supports(m) for m in ("full", "window", "region")))
        self.assertIn("gnome-screenshot", b.guidance("full"))

    def test_capture_tool_success_cancel_error_and_slurp(self):
        b = self._backend({"gnome-screenshot", "grim", "slurp"})
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "a.png")

            def fake_ok(cmd, **kw):
                if cmd[0].endswith("gnome-screenshot"):
                    Path(out).write_bytes(b"pngdata")
                return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

            with mock.patch.object(s.subprocess, "run", side_effect=fake_ok):
                self.assertTrue(b.capture_tool("full", out))
            self.assertEqual(Path(out).read_bytes(), b"pngdata")

            os.unlink(out)
            with mock.patch.object(s.subprocess, "run",
                                   return_value=types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")):
                self.assertFalse(b.capture_tool("region", out))  # 用户取消，无输出
            self.assertFalse(os.path.exists(out))

            with mock.patch.object(s.subprocess, "run",
                                   return_value=types.SimpleNamespace(returncode=1, stdout=b"", stderr=b"boom\n")):
                with self.assertRaises(s.CaptureError) as ctx:
                    b.capture_tool("full", out)
                self.assertIn("boom", str(ctx.exception))

            # slurp 给出几何信息后调用 grim（仅装 grim+slurp，避免优先命中 gnome-screenshot）
            b2 = self._backend({"grim", "slurp"})
            calls = []

            def fake_slurp(cmd, **kw):
                calls.append(cmd)
                if cmd[0].endswith("slurp"):
                    return types.SimpleNamespace(returncode=0, stdout=b"10,20 300x200\n", stderr=b"")
                Path(out).write_bytes(b"pngfromgrim")
                return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

            with mock.patch.object(s.subprocess, "run", side_effect=fake_slurp):
                self.assertTrue(b2.capture_tool("region", out))
            self.assertEqual(calls[1], ["/usr/bin/grim", "-g", "10,20 300x200", out])
            self.assertEqual(Path(out).read_bytes(), b"pngfromgrim")

            # 超时 → 友好错误
            with mock.patch.object(s.subprocess, "run", side_effect=s.subprocess.TimeoutExpired("x", 1)):
                with self.assertRaises(s.CaptureError) as ctx:
                    b.capture_tool("full", out)
                self.assertIn("没有响应", str(ctx.exception))


class FakeNativeBackend:
    native = True
    name = "fake"

    def __init__(self):
        self.closed = False

    def work_area(self):
        return (0, 0, 1280, 720)

    def remember_foreground(self):
        pass

    def close(self):
        self.closed = True


class FakeToolBackend:
    native = False
    name = "fake-tool"

    def __init__(self, mode="ok", png=b""):
        self.mode = mode
        self.png = png
        self.calls = []

    def remember_foreground(self):
        pass

    def supports(self, mode):
        return True

    def guidance(self, mode):
        return "no tool"

    def capture_tool(self, mode, out_path):
        self.calls.append((mode, out_path))
        if self.mode == "ok":
            Path(out_path).write_bytes(self.png)
            return True
        return False

    def close(self):
        pass


@unittest.skipIf(s.tk is None, "tkinter 不可用")
class GuiLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.probe = s.tk.Tk()
            cls.probe.withdraw()
            cls.probe.destroy()
        except Exception as exc:
            raise unittest.SkipTest(f"无图形显示环境：{exc}")

    def _new_app(self, backend=None, save_dir=None):
        root = s.tk.Tk()
        backend = backend or FakeNativeBackend()
        app = s.App(root, backend, save_dir, 0)
        root.update()
        return app, root, backend

    def test_startup_notice_status_and_dialog(self):
        with tempfile.TemporaryDirectory() as td:
            root = s.tk.Tk()
            seen = []
            with mock.patch.object(s.messagebox, "showwarning", side_effect=lambda *a, **k: seen.append(a)):
                app = s.App(root, FakeNativeBackend(), td, 0, "指定的保存目录不可写或路径无效")
                deadline = time.time() + 1.0
                while not seen and time.time() < deadline:
                    root.update()
                    time.sleep(0.02)
            try:
                self.assertTrue(seen, "启动提示对话框未触发")
                self.assertEqual(seen[0][0], "保存目录已调整")
                self.assertIn("已自动切换", app.status_lbl.cget("text"))
            finally:
                app._on_close()

    def test_region_overlay_selection_offset_and_cancel(self):
        root = s.tk.Tk()
        root.withdraw()
        fonts = s.Fonts(root, 1.0)
        shot = make_shot([(i % 256, 0, 0) for i in range(200 * 150)], 200, 150)
        rect = (100, 50, 200, 150)
        overlay = s.RegionOverlay(root, shot, rect, 1.0, fonts, (100, 30))
        overlay.update()
        # 只是点击（小于 3px）：不关闭、不产生结果
        overlay._press(types.SimpleNamespace(x=20, y=20))
        overlay._release(types.SimpleNamespace(x=21, y=21))
        self.assertIsNone(overlay.result)
        self.assertTrue(overlay.winfo_exists())
        # 正常拖拽（从左下往右上）
        overlay._press(types.SimpleNamespace(x=30, y=90))
        overlay._motion(types.SimpleNamespace(x=130, y=40))
        overlay._release(types.SimpleNamespace(x=130, y=40))
        self.assertEqual(overlay.result, (130, 90, 100, 50))

        overlay2 = s.RegionOverlay(root, shot, rect, 1.0, fonts, (100, 30))
        overlay2.update()
        overlay2._on_esc()
        self.assertIsNone(overlay2.result)

        # 主显示器左侧/上方存在负坐标显示器时，浮层必须落在真实的负坐标上
        overlay3 = s.RegionOverlay(root, shot, (-100, -50, 800, 600), 1.0, fonts, (100, 30))
        overlay3.update()
        self.assertEqual((overlay3.winfo_x(), overlay3.winfo_y()), (-100, -50))
        overlay3._on_esc()
        root.destroy()

    def test_app_tool_flow_success_and_cancel(self):
        png = make_shot([(10, 200, 30)] * 12, 4, 3).to_png()
        with tempfile.TemporaryDirectory() as td:
            backend = FakeToolBackend("ok", png)
            app, root, _ = self._new_app(backend, td)
            try:
                app._trigger("full")
                root.update()
                self.assertEqual(len(backend.calls), 1)
                path = app.last_path
                self.assertTrue(os.path.exists(path))
                self.assertEqual(s.png_dimensions(path), (4, 3))
                self.assertIn("已保存", app.status_lbl.cget("text"))
                self.assertEqual(app.status_lbl.cget("fg"), s.C_OK)
                # 工具取消
                backend.mode = "cancel"
                app._trigger("region")
                root.update()
                self.assertIn("已取消", app.status_lbl.cget("text"))
                self.assertIsNone(app.last_image)
            finally:
                app._on_close()

    def test_autosave_failure_then_save_as_recovers(self):
        shot = make_shot([(9, 8, 7)] * 12, 4, 3)
        with tempfile.TemporaryDirectory() as td:
            blocker = Path(td, "blocker")
            blocker.write_text("i am a file")  # 同名的“目录”其实是文件 → 自动保存必失败
            app, root, _ = self._new_app(FakeNativeBackend(), str(blocker))
            errors = []
            try:
                with mock.patch.object(s.messagebox, "showerror", side_effect=lambda *a, **k: errors.append(a)):
                    app._finish_image(shot, "区域")
                self.assertEqual(len(errors), 1)
                self.assertEqual(app.last_image, shot)
                self.assertIsNone(app.last_path)
                self.assertIn("自动保存失败", app.status_lbl.cget("text"))
                self.assertEqual(str(app.btn_saveas["state"]), "normal")

                target = os.path.join(td, "recovered")  # 用户补上扩展名后应自动加 .png
                with mock.patch.object(s.filedialog, "asksaveasfilename", return_value=target):
                    app._save_as()
                self.assertTrue(os.path.exists(target + ".png"))
                self.assertEqual(s.png_dimensions(target + ".png"), (4, 3))
                self.assertEqual(app.last_path, target + ".png")
                self.assertIn("已另存为", app.status_lbl.cget("text"))
            finally:
                app._on_close()

    def test_save_as_cancel_and_failure_messages(self):
        shot = make_shot([(1, 2, 3)] * 4, 2, 2)
        with tempfile.TemporaryDirectory() as td:
            app, root, _ = self._new_app(FakeNativeBackend(), td)
            try:
                app._finish_image(shot, "全屏")
                self.assertIsNotNone(app.last_path)
                saved_before = app.last_path
                self.assertIn("全屏截图已保存", app.status_lbl.cget("text"))
                # 用户取消另存为：不改变状态
                with mock.patch.object(s.filedialog, "asksaveasfilename", return_value=""):
                    app._save_as()
                self.assertEqual(app.last_path, saved_before)
                # 另存为到目录（追加 .png 后仍是已存在目录）→ 弹出错误且不崩溃
                errs = []
                os.mkdir(os.path.join(td, "bad.png"))
                with mock.patch.object(s.filedialog, "asksaveasfilename", return_value=os.path.join(td, "bad")), \
                        mock.patch.object(s.messagebox, "showerror", side_effect=lambda *a, **k: errs.append(a)):
                    app._save_as()
                self.assertTrue(errs)
            finally:
                app._on_close()

    def test_save_as_normalizes_extension_and_uses_current_dir(self):
        shot = make_shot([(3, 2, 1)] * 4, 2, 2)
        with tempfile.TemporaryDirectory() as td:
            app, root, _ = self._new_app(FakeNativeBackend(), td)
            try:
                app._finish_image(shot, "区域")
                other = os.path.join(td, "另一个目录")
                os.makedirs(other)
                app.save_dir = other  # 自动保存目录已改，但当前截图仍在 td
                captured = {}

                def fake_dialog(**kwargs):
                    captured.update(kwargs)
                    return os.path.join(td, "photo.jpg")

                with mock.patch.object(s.filedialog, "asksaveasfilename", side_effect=fake_dialog):
                    app._save_as()
                self.assertEqual(captured.get("initialdir"), td)
                self.assertTrue(os.path.isfile(os.path.join(td, "photo.png")))
                self.assertFalse(os.path.exists(os.path.join(td, "photo.jpg")))
                self.assertEqual(app.last_path, os.path.join(td, "photo.png"))

                # 非 png 扩展名归一化后若已存在同名 png，先请求确认；拒绝则不覆盖
                Path(os.path.join(td, "photo.png")).write_bytes(b"keep")
                with mock.patch.object(s.filedialog, "asksaveasfilename", side_effect=fake_dialog), \
                        mock.patch.object(s.messagebox, "askyesno", return_value=False) as ask:
                    app._save_as()
                self.assertTrue(ask.called)
                self.assertIn("确认覆盖", ask.call_args[0][0])
                self.assertEqual(Path(os.path.join(td, "photo.png")).read_bytes(), b"keep")
                # 同意后覆盖为合法 PNG
                with mock.patch.object(s.filedialog, "asksaveasfilename", side_effect=fake_dialog), \
                        mock.patch.object(s.messagebox, "askyesno", return_value=True):
                    app._save_as()
                self.assertEqual(s.png_dimensions(os.path.join(td, "photo.png")), (2, 2))
            finally:
                app._on_close()

    def test_delay_chip_and_dir_change(self):
        with tempfile.TemporaryDirectory() as td:
            app, root, _ = self._new_app(FakeNativeBackend(), td)
            try:
                app._set_delay(3.0)
                self.assertEqual(app.delay, 3.0)
                self.assertEqual(app._delay_chips[3.0].cget("bg"), s.C_ACCENT)
                self.assertEqual(app._delay_chips[0.0].cget("bg"), s.C_CHIP)
                newdir = os.path.join(td, "新目录 with space")
                with mock.patch.object(s.filedialog, "askdirectory", return_value=newdir):
                    app._choose_dir()
                self.assertEqual(app.save_dir, newdir)
                self.assertTrue(os.path.isdir(newdir))
                self.assertIn("已更新", app.status_lbl.cget("text"))
                # 选择不可写目录（用文件冒充目录）被拒绝
                bad = os.path.join(td, "file")
                Path(bad).write_text("x")
                errs = []
                with mock.patch.object(s.filedialog, "askdirectory", return_value=bad), \
                        mock.patch.object(s.messagebox, "showerror", side_effect=lambda *a, **k: errs.append(a)):
                    app._choose_dir()
                self.assertEqual(app.save_dir, newdir)
                self.assertTrue(errs)
            finally:
                app._on_close()


@unittest.skipUnless(s.IS_WIN, "仅 Windows")
class WindowsLiveTests(unittest.TestCase):
    def test_live_grab_virtual_screen(self):
        s.enable_windows_dpi()
        b = s.WindowsBackend()
        vx, vy, vw, vh = b.virtual_rect()
        self.assertGreater(vw, 0)
        self.assertGreater(vh, 0)
        shot = b.grab((vx, vy, vw, vh))
        self.assertEqual((shot.w, shot.h), (vw, vh))
        png = shot.to_png(max_size=(320, 200), compresslevel=1)
        self.assertTrue(png.startswith(b"\x89PNG"))
        with self.assertRaises(s.CaptureError):
            b.grab((vx - 5000, vy - 5000, 10, 10))

    def test_live_window_capture_internals(self):
        s.enable_windows_dpi()
        try:
            root = s.tk.Tk()
        except Exception as exc:
            self.skipTest(f"无桌面：{exc}")
        try:
            root.title("ShotSnapTestWindow")
            root.geometry("260x140+120+120")
            root.update()
            b = s.WindowsBackend()
            root.lift()
            root.focus_force()
            root.update()
            time.sleep(0.25)
            b.remember_foreground()
            self.assertTrue(b._last_hwnd)
            rect = b._window_rect(b._last_hwnd)
            self.assertGreater(rect[2], 80)
            self.assertGreater(rect[3], 60)
            crop = b.grab(rect)
            self.assertGreater(crop.w, 80)
        finally:
            root.destroy()


@unittest.skipUnless(s.IS_LINUX and os.environ.get("DISPLAY")
                     and os.environ.get("XDG_SESSION_TYPE", "").lower() != "wayland",
                     "需要 Linux X11 图形会话")
class LinuxLiveTests(unittest.TestCase):
    def test_x11_grab_virtual_screen(self):
        b = s.X11Backend()
        try:
            vx, vy, vw, vh = b.virtual_rect()
            self.assertGreater(vw, 0)
            self.assertGreater(vh, 0)
            shot = b.grab((vx, vy, vw, vh))
            self.assertEqual((shot.w, shot.h), (vw, vh))
            png = shot.to_png(max_size=(320, 200), compresslevel=1)
            self.assertTrue(png.startswith(b"\x89PNG"))
            with self.assertRaises(s.CaptureError):
                b.grab((-100, -100, 10, 10))
        finally:
            b.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)

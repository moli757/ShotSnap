#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ShotSnap Windows 单文件构建脚本（需在 Windows 上运行）。

用法：
    python -m pip install -r requirements-build.txt
    python tools/build_windows.py

流程：
    1. 校验 VERSION 文件与 shotsnap.py 中的 VERSION 常量一致；
    2. 生成 PyInstaller 版本资源（写入 exe 文件属性）；
    3. 调用 PyInstaller 生成 dist/ShotSnap.exe；
    4. 写入 dist/BUILD_INFO.json，记录构建环境、源码与产物 SHA256。

注意：PyInstaller 单文件包内嵌构建时间戳，不保证比特级可复现；
本脚本保证版本、源码和产物可追溯。完整发布流程见 docs/交付说明书.md。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / "build"
DIST_DIR = ROOT / "dist"
EXE_PATH = DIST_DIR / "ShotSnap.exe"
VERSION_FILE = ROOT / "VERSION"
SOURCE_FILE = ROOT / "shotsnap.py"
ICON_FILE = ROOT / "assets" / "icon.ico"
BUILD_INFO_PATH = DIST_DIR / "BUILD_INFO.json"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_version() -> str:
    if not VERSION_FILE.is_file():
        raise SystemExit("缺少 VERSION 文件，无法确定发布版本。")
    version = VERSION_FILE.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"VERSION 格式无效：{version!r}，应为 X.Y.Z。")
    match = re.search(r'^VERSION\s*=\s*"([^"]+)"', SOURCE_FILE.read_text(encoding="utf-8"), re.M)
    if not match or match.group(1) != version:
        found = match.group(1) if match else "未找到"
        raise SystemExit(f"版本不一致：VERSION={version}，shotsnap.py VERSION={found}。")
    return version


def write_version_info(path: Path, version: str) -> None:
    """生成 PyInstaller --version-file 使用的 Windows 版本资源。"""
    numbers = [int(x) for x in version.split(".")]
    numbers += [0] * (4 - len(numbers))
    v4 = tuple(numbers[:4])
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={v4},
    prodvers={v4},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'ShotSnap Project'),
        StringStruct('FileDescription', 'ShotSnap portable screenshot tool'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('InternalName', 'ShotSnap'),
        StringStruct('LegalCopyright', 'Copyright (c) 2027 默蠡（moli757）'),
        StringStruct('OriginalFilename', 'ShotSnap.exe'),
        StringStruct('ProductName', 'ShotSnap'),
        StringStruct('ProductVersion', '{version}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    path.write_bytes(content.encode("utf-8"))  # 固定 LF，避免跨平台行尾差异


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="构建 ShotSnap Windows 单文件绿色版")
    parser.add_argument("--skip-version-check", action="store_true", help="跳过版本一致性检查（仅调试用，不用于发布）")
    args = parser.parse_args(argv)

    if platform.system() != "Windows":
        print("此脚本用于在 Windows 上构建 ShotSnap.exe；Linux 请直接运行 shotsnap.py。", file=sys.stderr)
        return 2

    version = load_version()
    if args.skip_version_check:
        print("警告：已跳过版本一致性检查，此构建不可用于正式发布。", file=sys.stderr)
    try:
        import PyInstaller  # noqa: F401
        pyinstaller_version = PyInstaller.__version__
    except Exception as exc:
        print(f"未安装 PyInstaller：{exc}\n请先执行：python -m pip install -r requirements-build.txt", file=sys.stderr)
        return 2

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    version_info = BUILD_DIR / "version_info.txt"
    write_version_info(version_info, version)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "ShotSnap",
        "--icon", str(ICON_FILE),
        "--version-file", str(version_info),
        "--distpath", str(DIST_DIR),
        "--workpath", str(BUILD_DIR / "pyinstaller"),
        "--specpath", str(BUILD_DIR),
        str(SOURCE_FILE),
    ]
    print(f"[ShotSnap] 构建 v{version}（Python {platform.python_version()}，PyInstaller {pyinstaller_version}）")
    print("[ShotSnap] " + " ".join(cmd))
    result = subprocess.run(cmd, cwd=str(ROOT))
    if result.returncode != 0:
        print(f"[ShotSnap] PyInstaller 失败，退出码 {result.returncode}", file=sys.stderr)
        return result.returncode
    if not EXE_PATH.is_file():
        print("[ShotSnap] 构建命令成功但未找到 dist/ShotSnap.exe", file=sys.stderr)
        return 1

    info = {
        "name": "ShotSnap",
        "version": version,
        "tag": f"v{version}",
        "build_time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "build_platform": platform.platform(),
        "build_python": platform.python_version(),
        "pyinstaller": pyinstaller_version,
        "artifact": {
            "path": "dist/ShotSnap.exe",
            "size_bytes": EXE_PATH.stat().st_size,
            "sha256": sha256_file(EXE_PATH),
        },
        "source_sha256": {
            "shotsnap.py": sha256_file(SOURCE_FILE),
            "assets/icon.ico": sha256_file(ICON_FILE),
        },
        "options": ["--onefile", "--windowed", "--name ShotSnap", "--version-file build/version_info.txt"],
        "reproducibility_note": "版本、源码与产物哈希可追溯；PyInstaller 单文件包内嵌构建时间戳，不保证比特级可复现。",
    }
    BUILD_INFO_PATH.write_bytes((json.dumps(info, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"[ShotSnap] 构建完成：{EXE_PATH}（{info['artifact']['size_bytes']} 字节）")
    print(f"[ShotSnap] exe SHA256：{info['artifact']['sha256']}")
    print(f"[ShotSnap] 构建信息已写入：{BUILD_INFO_PATH}")
    print("[ShotSnap] 后续步骤：更新 SHA256SUMS.txt → 运行测试 → 提交并打标签。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

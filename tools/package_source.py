#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把源码、测试、工具与文档打包为 dist/ShotSnap-v<版本>-source.zip。

用法：
    python tools/package_source.py

不包含：.git、.workbuddy、build、dist、screenshots、缓存目录、临时文件（_ 开头）以及
SHA256SUMS.txt（清单在归档生成之后计算，避免自引用）。
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", ".workbuddy", "build", "dist", "screenshots", "__pycache__", ".pytest_cache"}
EXCLUDE_NAMES = {"SHA256SUMS.txt"}


def main() -> int:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / f"ShotSnap-v{version}-source.zip"
    files = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if rel.name in EXCLUDE_NAMES:
            continue
        if len(rel.parts) == 1 and rel.name.startswith("_"):
            continue
        files.append(rel)
    files.sort(key=lambda p: p.as_posix())
    prefix = f"ShotSnap-v{version}"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel in files:
            zf.write(ROOT / rel, f"{prefix}/{rel.as_posix()}")
    print(f"已生成 {out}（{len(files)} 个文件，{out.stat().st_size} 字节）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

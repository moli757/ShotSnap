#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成或校验发布文件 SHA256 清单 SHA256SUMS.txt。

用法：
    python tools/release_manifest.py          # 重新生成 SHA256SUMS.txt
    python tools/release_manifest.py --check  # 校验现有清单（不写入）

清单覆盖仓库内所有交付与工程文件（不含 .git / .workbuddy / build / screenshots /
缓存目录以及 SHA256SUMS.txt 自身）。发布前在最终构建和文档定稿之后执行。
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "SHA256SUMS.txt"
EXCLUDE_DIRS = {".git", ".workbuddy", "build", "screenshots", "__pycache__", ".pytest_cache", ".mypy_cache"}
EXCLUDE_FILES = {MANIFEST.name}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_files():
    files = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if rel.name in EXCLUDE_FILES:
            continue
        if len(rel.parts) == 1 and rel.name.startswith("_"):  # 根目录临时脚本/日志（如验收中间文件）
            continue
        files.append(rel)
    return sorted(files, key=lambda p: p.as_posix())


def build_lines():
    return [f"{sha256_file(ROOT / rel)}  {rel.as_posix()}" for rel in collect_files()]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成/校验 ShotSnap 发布 SHA256 清单")
    parser.add_argument("--check", action="store_true", help="只校验，不写入")
    args = parser.parse_args(argv)
    lines = build_lines()
    if args.check:
        if not MANIFEST.is_file():
            print("缺少 SHA256SUMS.txt", file=sys.stderr)
            return 1
        expected = MANIFEST.read_text(encoding="utf-8").splitlines()
        if lines != expected:
            print("SHA256SUMS.txt 与当前文件不一致，请重新运行 tools/release_manifest.py", file=sys.stderr)
            missing = sorted(set(expected) - set(lines))
            added = sorted(set(lines) - set(expected))
            for line in missing[:10]:
                print("  清单中已失效：" + line, file=sys.stderr)
            for line in added[:10]:
                print("  当前新增/变化：" + line, file=sys.stderr)
            return 1
        print(f"SHA256SUMS.txt 校验通过（{len(lines)} 个文件）。")
        return 0
    MANIFEST.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))  # 固定 LF，保证跨平台校验一致
    print(f"已写入 {MANIFEST}（{len(lines)} 个文件）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

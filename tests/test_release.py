#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布元数据、构建产物与校验清单的一致性测试。

未生成 dist/BUILD_INFO.json 或 SHA256SUMS.txt 时对应用例自动跳过；
正式发布前必须全部实际执行通过（不允许 skip）。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import shotsnap as s


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ReleaseMetadataTests(unittest.TestCase):
    def test_version_single_source(self):
        version_file = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertRegex(version_file, r"^\d+\.\d+\.\d+$")
        self.assertEqual(s.VERSION, version_file)
        build_mod = load_module("shotsnap_build_windows", "tools/build_windows.py")
        self.assertEqual(build_mod.load_version(), version_file)

    def test_version_resource_generation(self):
        build_mod = load_module("shotsnap_build_windows", "tools/build_windows.py")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "version_info.txt"
            build_mod.write_version_info(out, "2.3.4")
            text = out.read_text(encoding="utf-8")
            self.assertIn("filevers=(2, 3, 4, 0)", text)
            self.assertIn("prodvers=(2, 3, 4, 0)", text)
            self.assertIn("StringStruct('FileVersion', '2.3.4')", text)
            self.assertIn("StringStruct('ProductVersion', '2.3.4')", text)
            self.assertIn("StringStruct('LegalCopyright', 'Copyright (c) 2027 默蠡（moli757）')", text)

    def test_changelog_covers_version(self):
        version = s.VERSION
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(changelog, rf"(?m)^## \[{re.escape(version)}\]")
        self.assertIn("## [1.0.0]", changelog)
        latest = re.search(r"(?m)^## \[([^\]]+)\]", changelog).group(1)
        self.assertEqual(latest, version, "CHANGELOG 顶部条目必须是最新版本")

    def test_build_info_matches_artifact_and_source(self):
        info_path = ROOT / "dist" / "BUILD_INFO.json"
        if not info_path.is_file():
            self.skipTest("dist/BUILD_INFO.json 尚未生成")
        info = json.loads(info_path.read_text(encoding="utf-8"))
        self.assertEqual(info["version"], s.VERSION)
        self.assertEqual(info["tag"], f"v{s.VERSION}")
        self.assertEqual(info["source_sha256"]["shotsnap.py"], sha256_file(ROOT / "shotsnap.py"))
        self.assertEqual(info["source_sha256"]["assets/icon.ico"], sha256_file(ROOT / "assets" / "icon.ico"))
        exe = ROOT / info["artifact"]["path"]
        self.assertTrue(exe.is_file())
        self.assertEqual(info["artifact"]["size_bytes"], exe.stat().st_size)
        self.assertEqual(info["artifact"]["sha256"], sha256_file(exe))


class ReleaseManifestTests(unittest.TestCase):
    def test_sha256sums_complete_and_valid(self):
        manifest = ROOT / "SHA256SUMS.txt"
        if not manifest.is_file():
            self.skipTest("SHA256SUMS.txt 尚未生成")
        lines = manifest.read_text(encoding="utf-8").splitlines()
        self.assertGreater(len(lines), 10)
        seen = set()
        for line in lines:
            m = re.match(r"^([0-9a-f]{64})  (.+)$", line)
            self.assertIsNotNone(m, f"格式错误：{line!r}")
            digest, rel = m.groups()
            path = ROOT / rel
            self.assertTrue(path.is_file(), f"清单中的文件不存在：{rel}")
            self.assertEqual(sha256_file(path), digest, f"SHA256 不匹配：{rel}")
            seen.add(rel)
        for required in ("shotsnap.py", "dist/ShotSnap.exe", "tests/test_shotsnap.py", "README.md"):
            self.assertIn(required, seen)
        manifest_mod = load_module("shotsnap_release_manifest", "tools/release_manifest.py")
        expected = manifest_mod.build_lines()
        self.assertEqual(lines, expected, "SHA256SUMS.txt 不是最新，请运行 tools/release_manifest.py")
        self.assertNotIn("SHA256SUMS.txt", seen)


if __name__ == "__main__":
    unittest.main(verbosity=2)

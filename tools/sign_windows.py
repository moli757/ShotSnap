#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ShotSnap Windows exe 自签代码签名脚本（需在 Windows 上运行）。

背景：默认构建的 dist/ShotSnap.exe 未签名，会被 SmartScreen 拦截。
本脚本用 New-SelfSignedCertificate 生成一张自签代码签名证书，再用
Windows SDK 的 signtool 对 exe 做 SHA256 + RFC3161 时间戳签名。

注意：自签证书不受受信 CA 背书，签名状态在第三方电脑上仍显示为
「链终止于不受信任的根」，不会彻底消除 SmartScreen；但能证明发布者
身份并启用文件完整性校验。正式对外分发建议改用受信任的 OV/EV 证书。

用法：
    python tools/sign_windows.py                 # 生成证书（如缺）并签名
    python tools/sign_windows.py --status        # 仅查看当前签名状态
    python tools/sign_windows.py --make-cert     # 仅生成/续签证书，不签名
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "dist" / "ShotSnap.exe"
BUILD_INFO = ROOT / "dist" / "BUILD_INFO.json"
CERT_SUBJECT = "CN=默蠡（moli757）, O=ShotSnap Project, E=moli757@users.noreply.github.com"

_SIGNTOOL_CANDIDATES = [
    Path(r"C:\Program Files (x86)\Windows Kits\10\bin") ,
    Path(r"C:\Program Files\Windows Kits\10\bin"),
]


def ps(cmd: str):
    """运行一段 PowerShell，返回 (stdout, returncode)。"""
    res = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return res.stdout.strip(), res.returncode


def find_signtool() -> Path:
    for base in _SIGNTOOL_CANDIDATES:
        if not base.is_dir():
            continue
        hits = sorted(base.rglob("signtool.exe"))
        # 优先 x64 版本
        for prefer in ("x64", "x86"):
            for h in hits:
                if prefer in h.parts:
                    return h
        if hits:
            return hits[0]
    raise SystemExit("未找到 signtool.exe，请安装 Windows SDK（含签名工具）。")


def find_cert() -> str:
    """在本用户证书库中查找 ShotSnap 自签代码签名证书，返回指纹或空串。"""
    quoted = CERT_SUBJECT.replace("'", "''")
    out, rc = ps(
        f"$c = Get-ChildItem Cert:\\CurrentUser\\My | "
        f"Where-Object {{ $_.Subject -eq '{quoted}' -and $_.HasPrivateKey }} | "
        f"Sort-Object NotAfter -Descending | Select-Object -First 1; "
        f"if ($c) {{ $c.Thumbprint }}"
    )
    return out.strip() if rc == 0 else ""


def make_cert(thumbprint_only: bool = False) -> str:
    out, rc = ps(
        f"$c = New-SelfSignedCertificate -Type CodeSigningCert -Subject '{CERT_SUBJECT}' "
        f"-CertStoreLocation 'Cert:\\CurrentUser\\My' -KeyExportPolicy Exportable "
        f"-KeyAlgorithm RSA -KeyLength 3072 -HashAlgorithm SHA256 "
        f"-NotAfter (Get-Date).AddYears(5) -TextExtension @('2.5.29.19={{text}}false'); "
        f"$c.Thumbprint"
    )
    if rc != 0 or not out:
        raise SystemExit("自签证书生成失败：\n" + out)
    tp = out.strip()
    print(f"[sign] 已生成自签代码签名证书，指纹：{tp}")
    # 导出不含私钥的公钥证书供用户校验签名人
    cer = ROOT / "dist" / "moli757-code-signing.cer"
    _, rc2 = ps(f"Export-Certificate -Cert (Get-ChildItem Cert:\\CurrentUser\\My\\{tp}) -FilePath '{cer}'")
    if rc2 == 0:
        print(f"[sign] 公钥证书已导出：{cer}")
    return tp


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="ShotSnap exe 自签代码签名")
    parser.add_argument("--status", action="store_true", help="仅查看当前签名状态")
    parser.add_argument("--make-cert", action="store_true", help="仅生成/续签证书，不签名")
    args = parser.parse_args(argv)

    if not EXE.is_file():
        raise SystemExit(f"缺少 {EXE}，请先运行 tools/build_windows.py 构建。")

    if args.status:
        out, rc = ps(f"$s = Get-AuthenticodeSignature '{EXE}'; $s.Status; $s.StatusMessage")
        print(out)
        return rc

    if args.make_cert:
        make_cert()
        return 0

    tp = find_cert()
    if not tp:
        tp = make_cert()

    signtool = find_signtool()
    print(f"[sign] 使用 signtool：{signtool}")
    print(f"[sign] 证书指纹：{tp}")
    cmd = (
        f"& '{signtool}' sign /sha1 {tp} /fd SHA256 "
        f"/tr http://timestamp.digicert.com /td SHA256 '{EXE}'; $LASTEXITCODE"
    )
    out, rc = ps(cmd)
    print(out)
    if "Successfully signed" not in out and rc != 0:
        raise SystemExit(f"签名失败：\n{out}")

    # 回写 BUILD_INFO.json 的 artifact 哈希与大小，并记录签名信息
    info = json.loads(BUILD_INFO.read_text(encoding="utf-8"))
    info["artifact"]["size_bytes"] = EXE.stat().st_size
    info["artifact"]["sha256"] = _sha256(EXE)
    info["code_sign"] = {
        "method": "Authenticode (SHA256 + RFC3161 timestamp)",
        "certificate": "self-signed",
        "subject": CERT_SUBJECT,
        "thumbprint": tp,
        "certificate_file": "dist/moli757-code-signing.cer",
        "note": "自签证书不受受信 CA 背书，第三方电脑仍可能提示「未知发布者」；"
                "对外正式分发建议改用受信任的 OV/EV 证书。",
    }
    BUILD_INFO.write_bytes((json.dumps(info, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"[sign] 签名完成，已更新 {BUILD_INFO.name}（artifact.sha256/code_sign）")
    print("[sign] 后续：运行 tools/release_manifest.py 重新生成 SHA256SUMS.txt。")
    return 0


def _sha256(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
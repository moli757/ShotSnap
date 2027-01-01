#!/bin/sh
# ShotSnap Linux 启动脚本：直接运行同目录的 shotsnap.py
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if command -v python3 >/dev/null 2>&1; then
    exec python3 "$DIR/shotsnap.py" "$@"
fi
echo "ShotSnap 需要 python3 和 tkinter（例如 sudo apt install python3-tk）。" >&2
exit 1

#!/bin/bash
# 打一个能直接丢进 Magisk 的 zip
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
MOD="$HERE/module"
VER=$(grep '^version=' "$MOD/module.prop" | cut -d= -f2)
OUT="$HERE/dist/dsh-scan-$VER.zip"
mkdir -p "$HERE/dist"
rm -f "$OUT"
cd "$MOD"
zip -qr "$OUT" module.prop service.sh uninstall.sh common -x '*.DS_Store'
echo "$OUT"
unzip -l "$OUT" | tail -8

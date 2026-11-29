#!/system/bin/sh
# 卸载模块时把隔离过的全部改回去，别留下打不开的文件。
H=${DSH_SCAN_HOME:-/data/adb/dsh-scan}
TARGET=${DSH_SCAN_TARGET:-/sdcard/Download}
find "$TARGET" -maxdepth 3 -name '*.quarantine' 2>/dev/null | while read -r f; do
  mv -f "$f" "${f%.quarantine}" 2>/dev/null
  echo "restored ${f%.quarantine}"
done
exit 0

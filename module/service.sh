#!/system/bin/sh
# 开机后常驻：等 boot 完成，再盯下载目录。
MODDIR=${0%/*}
export DSH_SCAN_HOME=${DSH_SCAN_HOME:-/data/adb/dsh-scan}
mkdir -p "$DSH_SCAN_HOME/quarantine"
RULES="$MODDIR/common/rules.list"
. "$MODDIR/common/scan.sh"

i=0
while [ "$(getprop sys.boot_completed)" != "1" ]; do
  sleep 5
  i=$((i+1))
  [ $i -gt 120 ] && break
done
sleep 10
watch_dir "${DSH_SCAN_TARGET:-/sdcard/Download}" "${DSH_SCAN_INTERVAL:-20}"

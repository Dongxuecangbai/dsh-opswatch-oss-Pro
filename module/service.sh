#!/system/bin/sh
# 开机后常驻：等 boot 完成，再盯下载目录。
MODDIR=$(dirname "$0")
[ -z "$DSH_SCAN_HOME" ] && DSH_SCAN_HOME=/data/adb/dsh-scan
[ -z "$DSH_SCAN_DESTROY" ] && DSH_SCAN_DESTROY=1
export DSH_SCAN_HOME DSH_SCAN_DESTROY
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
DIR="$DSH_SCAN_TARGET"
[ -z "$DIR" ] && DIR=/sdcard/Download
IV="$DSH_SCAN_INTERVAL"
[ -z "$IV" ] && IV=20
watch_dir "$DIR" "$IV"

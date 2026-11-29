#!/system/bin/sh
# 开机后常驻：等 boot 完成，再盯下载目录。
MODDIR=$(dirname "$0")
[ -z "$DSH_SCAN_HOME" ] && DSH_SCAN_HOME=/data/adb/dsh-scan
[ -z "$DSH_SCAN_MODE" ] && DSH_SCAN_MODE=quarantine
export DSH_SCAN_HOME DSH_SCAN_MODE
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

# 第一次装上的说明：只有 root 才说
MARK="$DSH_SCAN_HOME/.notice"
if [ ! -f "$MARK" ]; then
  echo "notice shown $(date)" > "$MARK"
  if [ "$(id -u)" = "0" ]; then
    notify "默认只隔离，不动你文件。要彻底废掉危险脚本，自己开 DSH_SCAN_MODE=garble。开了还搞坏机器——恭喜获得一块几千块的砖头，拿去盖房子吧。"
    logline "NOTICE 首次启动说明已提示"
  fi
fi

DIR="$DSH_SCAN_TARGET"
[ -z "$DIR" ] && DIR=/sdcard/Download
IV="$DSH_SCAN_INTERVAL"
[ -z "$IV" ] && IV=20
watch_dir "$DIR" "$IV"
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

# 第一次装上的说明：只有 root 才说
MARK="$DSH_SCAN_HOME/.notice"
if [ ! -f "$MARK" ]; then
  echo "notice shown $(date)" > "$MARK"
  if [ "$(id -u)" = "0" ]; then
    notify "白名单没开：分区写脚本一律销毁。开了白名单还把机器搞坏——恭喜，你获得一块几千块的砖头，拿去盖房子吧。"
    logline "NOTICE 首次启动说明已提示"
  fi
fi

DIR="$DSH_SCAN_TARGET"
[ -z "$DIR" ] && DIR=/sdcard/Download
IV="$DSH_SCAN_INTERVAL"
[ -z "$IV" ] && IV=20
watch_dir "$DIR" "$IV"

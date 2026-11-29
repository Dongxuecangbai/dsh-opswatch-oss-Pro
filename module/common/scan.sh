#!/system/bin/sh
# dsh-scan 的检测与处置逻辑：纯 shell，不依赖 python。
# 被 service.sh source。

DSH_SCAN_HOME=${DSH_SCAN_HOME:-/data/adb/dsh-scan}
QDIR="$DSH_SCAN_HOME/quarantine"
LOG="$DSH_SCAN_HOME/scan.log"
RULES="${RULES:-$MODDIR/common/rules.list}"

notify() {
  # Android 11+ 有 cmd notification；没有就静静记日志
  if command -v cmd >/dev/null 2>&1; then
    cmd notification post -t "DSH 脚本体检" dshscan "$1" >/dev/null 2>&1
  fi
}

logline() {
  echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"
}

# 只看脚本：按后缀或 shebang
is_script() {
  case "$1" in
    *.sh|*.bash|*.zsh|*.command|*.bin) return 0 ;;
  esac
  head -c 2 "$1" 2>/dev/null | grep -q '#!' && return 0
  return 1
}

# 输出：级别|编号|说明（取命中的最高级）
judge() {
  _f="$1"; _top=0; _why=""; _id=""
  # 格式：级别|编号|说明|正则（正则放最后，里面的 | 才不会被 IFS 切碎）
  while IFS='|' read -r _sev _rid _desc _rx; do
    case "$_sev" in ''|'#'*) continue ;; esac
    [ -n "$_rx" ] || continue
    if grep -Eq -- "$_rx" "$_f" 2>/dev/null; then
      if [ "$_sev" -gt "$_top" ]; then _top="$_sev"; _why="$_desc"; _id="$_rid"; fi
    fi
  done < "$RULES"
  # 文件级判据：分开看都正常，凑一起就是藏壳
  if grep -Eq 'base64' "$_f" 2>/dev/null && grep -Eq 'eval' "$_f" 2>/dev/null; then
    _top=4; _id="b64-eval"; _why="base64 解出来给 eval 跑"
  fi
  echo "$_top|$_id|$_why"
}

# 隔离：改名 + 去执行权限 + 留副本；路径与恢复方式写日志
quarantine() {
  _f="$1"; _why="$2"
  _base=$(basename "$_f")
  _copy="$QDIR/$(date '+%Y%m%d-%H%M%S')-$_base"
  cp -f "$_f" "$_copy" 2>/dev/null
  if mv -f "$_f" "$_f.quarantine" 2>/dev/null; then
    chmod 000 "$_f.quarantine" 2>/dev/null
    logline "DANGER $_f | 已改名为 $(basename "$_f").quarantine，副本 $_copy，原因：$_why"
    notify "已隔离 $(basename "$_f")：改名为 $(basename "$_f").quarantine、去掉执行权限。原因：$_why。恢复：去掉 .quarantine 后缀即可"
    return 0
  fi
  logline "FAILED $_f | 改名失败，原因：$_why"
  notify "$(basename "$_f") 看着危险（$_why），但我没权限动它，你自己别点运行"
  return 1
}

# 扫一个文件；APPLY=1 时高危直接隔离
scan_file() {
  _f="$1"
  [ -f "$_f" ] || return 0
  is_script "$_f" || return 0
  _r=$(judge "$_f")
  _sev=${_r%%|*}; _rest=${_r#*|}; _id=${_rest%%|*}; _why=${_rest#*|}
  [ "$_sev" -ge 3 ] || return 0
  if [ "$_sev" -ge 4 ]; then
    [ "${APPLY:-0}" = "1" ] && quarantine "$_f" "$_why" || logline "DANGER $_f | 只记录未处理，原因：$_why"
  else
    logline "WARN $_f | 可疑：$_why"
    notify "$(basename "$_f") 可疑：$_why。我没动它"
  fi
}

watch_dir() {
  _dir="$1"; _iv="${2:-20}"
  logline "START 盯 $_dir，每 ${_iv}s 一次"
  while true; do
    find "$_dir" -maxdepth 2 -type f \( -name '*.sh' -o -name '*.bash' -o -name '*.command' -o -name '*.bin' \) 2>/dev/null | while read -r _f; do
      _k=$(stat -c '%Y-%s' "$_f" 2>/dev/null)
      _prev=$(grep -F "SEEN $_f " "$DSH_SCAN_HOME/seen" 2>/dev/null | tail -1 | awk '{print $3}')
      [ "$_k" = "$_prev" ] && continue
      echo "SEEN $_f $_k" >> "$DSH_SCAN_HOME/seen"
      APPLY=1 scan_file "$_f"
    done
    sleep "$_iv"
  done
}

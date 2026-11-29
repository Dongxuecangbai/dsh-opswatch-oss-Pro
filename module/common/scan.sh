#!/system/bin/sh
# dsh-scan 的检测与处置逻辑：纯 shell，不依赖 python。

[ -z "$DSH_SCAN_HOME" ] && DSH_SCAN_HOME=/data/adb/dsh-scan
QDIR="$DSH_SCAN_HOME/quarantine"
LOG="$DSH_SCAN_HOME/scan.log"
[ -z "$RULES" ] && RULES="$MODDIR/common/rules.list"
[ -z "$DSH_SCAN_MODE" ] && DSH_SCAN_MODE=quarantine
WL="$DSH_SCAN_HOME/whitelist.txt"

notify() {
  if command -v cmd >/dev/null 2>&1; then
    cmd notification post -t "DSH 脚本体检" dshscan "$1" >/dev/null 2>&1
  fi
}

logline() {
  echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"
}

is_script() {
  case "$1" in
    *.sh|*.bash|*.zsh|*.command|*.bin|*.lua|*.js) return 0 ;;
  esac
  head -c 2 "$1" 2>/dev/null | grep -q '#!' && return 0
  return 1
}

judge() {
  _f="$1"; _top=0; _why=""; _id=""
  while IFS='|' read -r _sev _rid _desc _rx; do
    case "$_sev" in ''|'#'*) continue ;; esac
    [ -n "$_rx" ] || continue
    if grep -Eq -- "$_rx" "$_f" 2>/dev/null; then
      if [ "$_sev" -gt "$_top" ]; then _top="$_sev"; _why="$_desc"; _id="$_rid"; fi
    fi
  done < "$RULES"
  if grep -Eq 'base64' "$_f" 2>/dev/null && grep -Eq 'eval' "$_f" 2>/dev/null; then
    _top=4; _id="b64-eval"; _why="base64 解出来给 eval 跑"
  fi
  _hex=$(head -c 4 "$_f" 2>/dev/null | od -An -tx1 2>/dev/null | tr -d ' 
')
  case "$_hex" in
    7f454c46|4d5a*|cffaedfe|cefaedfe|cafebabe)
      _top=4; _id="binary-script"; _why="这个 .sh 其实是编译好的程序" ;;
  esac
  case "$(basename "$_f")" in
    *张豪*|*全防*)
      _top=4; _id="brick-filename"; _why="文件名带格机圈的名字" ;;
  esac
  # 直接 open 分区写：不走 dd 也能整盘清零
  if grep -q '/dev/block/by-name/' "$_f" 2>/dev/null && grep -Eq 'O_WRONLY|O_RDWR' "$_f" 2>/dev/null; then
    _top=4; _id="partition-open-w"; _why="直接打开分区以写权限"
  fi
  # 指纹：见过的样本记进 common/hashes.txt，一行「sha256 名字」
  if [ -f "$MODDIR/common/hashes.txt" ] && command -v sha256sum >/dev/null 2>&1; then
    _h=$(sha256sum "$_f" 2>/dev/null | awk '{print $1}')
    if [ -n "$_h" ]; then
      _known=$(grep -i "^$_h" "$MODDIR/common/hashes.txt" 2>/dev/null | head -1 | cut -d' ' -f2-)
      if [ -n "$_known" ]; then _top=5; _id="sig-hash"; _why="命中已知样本：$_known"; fi
    fi
  fi
  echo "$_top|$_id|$_why"
}

is_family() {
  case "$1" in
    binary-script|brick-filename|b64-eval|sig-hash|partition-open-w|blk-tools|debugfs-w|mount-part|part-any-write|wipe-sysdir|dd-part|mkfs) return 0 ;;
  esac
  return 1
}

quarantine() {
  _f="$1"; _why="$2"
  _base=$(basename "$_f")
  _copy="$QDIR/$(date '+%Y%m%d-%H%M%S')-$_base"
  cp -f "$_f" "$_copy" 2>/dev/null
  if mv -f "$_f" "$_f.quarantine" 2>/dev/null; then
    chmod 000 "$_f.quarantine" 2>/dev/null
    logline "DANGER $_f | 已改名为 $_base.quarantine，副本 $_copy，原因：$_why"
    notify "已隔离 $_base：改名为 $_base.quarantine、去掉执行权限。原因：$_why。恢复：去掉 .quarantine 后缀即可"
    return 0
  fi
  logline "FAILED $_f | 改名失败，原因：$_why"
  notify "$_base 看着危险（$_why），但我动不了它，你自己别点"
  return 1
}


# 乱码模式：把内容换成问号/替换符，连 shell 都读不了
garble_file() {
  _f="$1"; _why="$2"
  _sz=$(stat -c '%s' "$_f" 2>/dev/null || echo 0)
  [ "$_sz" -gt 4194304 ] && _sz=4194304
  [ "$_sz" -lt 1 ] && _sz=1
  dd if=/dev/zero bs=1024 count=$(( (_sz + 1023) / 1024 )) 2>/dev/null | tr '\0' '\277' > "$_f.garble.tmp" 2>/dev/null
  if cat "$_f.garble.tmp" > "$_f" 2>/dev/null; then
    rm -f "$_f.garble.tmp"
    logline "GARBLED $_f | 内容已改成乱码，原因：$_why"
    notify "已废掉 $(basename "$_f")：内容改成乱码，看不回来也用不了。原因：$_why"
    return 0
  fi
  rm -f "$_f.garble.tmp"
  return 1
}

destroy_file() {
  _f="$1"; _why="$2"
  _base=$(basename "$_f")
  _sz=$(stat -c '%s' "$_f" 2>/dev/null || echo 0)
  [ "$_sz" -gt 4194304 ] && _sz=4194304
  _kb=$(( (_sz + 1023) / 1024 ))
  [ "$_kb" -lt 1 ] && _kb=1
  dd if=/dev/urandom of="$_f" bs=1024 count="$_kb" conv=notrunc 2>/dev/null
  _k="$(dirname "$_f")/请健康游戏_不要开挂_$(basename "$_f").$(od -An -N2 -tx1 /dev/urandom | tr -d ' 
')"
  if mv -f "$_f" "$_k" 2>/dev/null; then
    chmod 000 "$_k" 2>/dev/null
    logline "KILLED $_f | 内容覆盖成随机字节，改名 $(basename "$_k")，原因：$_why"
    notify "已销毁 $_base：内容覆盖成随机字节，不可恢复。原因：$_why"
    return 0
  fi
  logline "FAILED $_f | 销毁失败，原因：$_why"
  return 1
}


# 白名单：一行一个，sha256 或绝对路径
wl_hit() {
  [ -f "$WL" ] || return 1
  grep -qxF "$1" "$WL" 2>/dev/null && return 0
  _h=$(sha256sum "$1" 2>/dev/null | awk '{print $1}')
  [ -n "$_h" ] && grep -qxF "$_h" "$WL" 2>/dev/null && return 0
  return 1
}

scan_file() {
  _f="$1"
  [ -f "$_f" ] || return 0
  is_script "$_f" || return 0
  _r=$(judge "$_f")
  _sev=${_r%%|*}
  _rest=${_r#*|}
  _id=${_rest%%|*}
  _why=${_rest#*|}
  [ "$_sev" -ge 3 ] || return 0
  if [ "$APPLY" = "1" ] && wl_hit "$_f"; then
    logline "SKIP $_f | 在白名单里，没动它，搞坏了算用户的"
    return 0
  fi
    if [ "$_sev" -ge 4 ]; then
    if [ "$APPLY" != "1" ] || [ "$DSH_SCAN_MODE" = "observe" ]; then
      logline "DANGER $_f | 只记录未处理（模式 $DSH_SCAN_MODE），原因：$_why"
    elif is_family "$_id" && [ "$DSH_SCAN_MODE" = "garble" ]; then
      garble_file "$_f" "$_why"
    elif is_family "$_id" && [ "$DSH_SCAN_MODE" = "destroy" ]; then
      destroy_file "$_f" "$_why"
    else
      quarantine "$_f" "$_why"
    fi
  else
    logline "WARN $_f | 可疑：$_why"
    notify "$(basename "$_f") 可疑：$_why。我没动它"
  fi
}

watch_dir() {
  _dir="$1"; _iv="$2"
  [ -z "$_iv" ] && _iv=20
  logline "START 盯 $_dir，每 $_iv s 一次"
  while true; do
    find "$_dir" -maxdepth 2 -type f \( -name '*.sh' -o -name '*.bash' -o -name '*.command' -o -name '*.bin' -o -name '*.lua' -o -name '*.js' \) 2>/dev/null | while read -r _f; do
      _k=$(stat -c '%Y-%s' "$_f" 2>/dev/null)
      _prev=$(grep -F "SEEN $_f " "$DSH_SCAN_HOME/seen" 2>/dev/null | tail -1 | awk '{print $3}')
      [ "$_k" = "$_prev" ] && continue
      echo "SEEN $_f $_k" >> "$DSH_SCAN_HOME/seen"
      APPLY=1 DSH_SCAN_DESTROY="$DSH_SCAN_DESTROY" scan_file "$_f"
    done
    sleep "$_iv"
  done
}
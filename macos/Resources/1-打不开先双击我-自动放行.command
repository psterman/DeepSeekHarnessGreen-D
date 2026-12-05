#!/bin/bash
# ============================================================
# DSH 网页版 · 打不开先双击我（自动放行）
#
# 什么时候用我：
#   双击 DSH.app 时报「Apple 无法验证“DSH”…」，弹窗只有一个「完成」按钮；
#   或者右键 → 打开 之后，弹窗里依然没有「打开」按钮。
#   这两种情况都是 macOS 在拦没有 Apple 公证的软件，不是文件坏了。
#
# 我做什么：
#   只清除 DSH.app 自身的隔离属性（com.apple.quarantine），然后启动它。
#   不联网、不改系统设置、不动别的软件。清除后同一路径下再双击就正常了。
#
# 我怎么自己被拦了一次：
#   右键本文件 → 打开 → 弹窗里点「打开」。只需放行我这一次。
# ============================================================
set -u
cd "$(dirname "$0")" || exit 1

APP="$PWD/DSH.app"
if [ ! -d "$APP" ]; then
  if [ -d "/Applications/DSH.app" ]; then
    APP="/Applications/DSH.app"
  else
    echo "未找到 DSH.app。"
    echo "请把本助手和 DSH.app 放在同一个文件夹，或先把 DSH.app 拖进「应用程序」再运行我。"
    read -r -p "按回车键关闭…" _
    exit 1
  fi
fi

echo "=============================================="
echo " DSH 首次打开放行助手"
echo "=============================================="
echo "目标应用: $APP"
echo "版本: $(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist" 2>/dev/null || echo 未知)"
FILES=$(find "$APP" -type f 2>/dev/null | wc -l | tr -d ' ')
QN=$(xattr -lr "$APP" 2>/dev/null | grep -c "com.apple.quarantine" || true)
echo "文件数: $FILES    带隔离属性的条目: $QN"
echo

if [ "$QN" = "0" ]; then
  echo "隔离属性已经是干净的，说明之前放行过了。直接启动。"
else
  echo "正在清除隔离属性…"
  xattr -dr com.apple.quarantine "$APP" 2>/dev/null || true
  LEFT=$(xattr -lr "$APP" 2>/dev/null | grep -c "com.apple.quarantine" || true)
  echo "清除后剩余隔离条目: $LEFT"
  if [ "$LEFT" != "0" ]; then
    echo
    echo "仍有残留，通常是权限问题。请改用："
    echo "  右键 DSH.app → 打开 → 在弹窗里点「打开」"
    echo "  或打开「系统设置 › 隐私与安全性」，在「安全性」底部点「仍要打开」。"
    read -r -p "按回车键关闭…" _
    exit 1
  fi
fi

echo
echo "完成，正在启动 DSH…"
open "$APP"
sleep 2
echo
echo "提示："
echo "  · 若 DSH 窗口已出现，说明放行成功，以后双击就能直接打开。"
echo "  · 若仍弹「Apple 无法验证」，说明系统没有执行清除（脚本被拦时会发生）。"
echo "    请右键本文件 → 打开 → 点「打开」，再跑一次。"
echo "  · 放行记录跟着路径走。换了目录、重新挂载 DMG 都会再拦一次，"
echo "    建议把 DSH.app 拖进「应用程序」固定使用。"
read -r -p "按回车键关闭本窗口…" _

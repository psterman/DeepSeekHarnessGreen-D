#!/bin/bash
# ============================================================
# DSH 网页版 · 首次安装助手（0 号）
#
# 什么时候用我：
#   第一次装 DSH，不想折腾「拖进应用程序」和系统设置里那次「仍要打开」。
#   双击我，一次做完：装进「应用程序」→ 放行 → 打开。
#
# 我做什么（三步，没有别的动作）：
#   1. 把本映像里的 DSH.app 复制到 /Applications
#   2. 清除它的隔离属性（com.apple.quarantine）——这就是 Gatekeeper 放行
#   3. 从 /Applications 打开 DSH
#   不联网、不改系统设置、不碰别的软件。
#
# 如果我自己也被拦了一次：
#   右键本文件 → 打开 → 弹窗里点「打开」。只需放行我这一次。
# ============================================================
set -u
cd "$(dirname "$0")" || exit 1

TARGET="/Applications/DSH.app"
find_ver() { /usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$1/Contents/Info.plist" 2>/dev/null || echo "未知"; }

# 源：优先同目录（DMG 根目录），其次已在应用程序里的那份
if [ -d "$PWD/DSH.app" ]; then
  SRC="$PWD/DSH.app"
elif [ -d "/Volumes/DSH 网页版/DSH.app" ]; then
  SRC="/Volumes/DSH 网页版/DSH.app"
elif [ -d "$TARGET" ]; then
  SRC="$TARGET"
else
  echo "没找到 DSH.app。"
  echo "请把本文件放在和 DSH.app 同一个窗口里（也就是直接双击磁盘映像里的我）。"
  read -r -p "按回车键关闭…" _
  exit 1
fi

echo "=============================================="
echo " DSH 首次安装助手"
echo "=============================================="
echo "源应用: $SRC"
echo "版本:   $(find_ver "$SRC")"
echo "装到:   $TARGET"
echo

if [ "$SRC" = "$TARGET" ]; then
  echo "DSH.app 已经在「应用程序」里了，无需复制，直接放行并启动。"
else
  if [ -d "$TARGET" ]; then
    OLDVER=$(find_ver "$TARGET")
    echo "注意：「应用程序」里已经有一份 DSH.app（$OLDVER）。"
    echo "继续会把它移到废纸篓（可恢复），换成 $(find_ver "$SRC")。"
    read -r -p "输入 y 继续，其它键取消: " ok
    if [ "$ok" != "y" ] && [ "$ok" != "Y" ]; then
      echo "已取消，什么都没改。"
      read -r -p "按回车键关闭…" _
      exit 0
    fi
    # 先让运行中的实例退出，否则覆盖会失败
    osascript -e 'tell application "DSH" to quit' >/dev/null 2>&1 || true
    sleep 1
    TS=$(date +%Y%m%d-%H%M%S)
    if mv "$TARGET" "$HOME/.Trash/DSH-旧版-$OLDVER-$TS.app" 2>/dev/null; then
      echo "旧版本已移到废纸篓: DSH-旧版-$OLDVER-$TS.app"
    else
      echo "旧版本移动失败，可能正在运行。请手动退出 DSH 后重跑本助手。"
      read -r -p "按回车键关闭…" _
      exit 1
    fi
  fi

  echo "正在复制到「应用程序」…（约几十秒，请不要关窗口）"
  if ! /usr/bin/ditto "$SRC" "$TARGET"; then
    echo
    echo "复制失败。常见原因："
    echo "  · 磁盘映像没挂载好 —— 重新双击 DMG 再跑一次"
    echo "  · 权限问题 —— 打开「系统设置 › 隐私与安全性」，确认没有拦截本助手"
    read -r -p "按回车键关闭…" _
    exit 1
  fi
fi

chmod +x "$TARGET/Contents/MacOS/DSHInstaller" 2>/dev/null || true
echo "正在清除隔离属性（Gatekeeper 放行）…"
/usr/bin/xattr -dr com.apple.quarantine "$TARGET" 2>/dev/null || true
LEFT=$(/usr/bin/xattr -lr "$TARGET" 2>/dev/null | grep -c "com.apple.quarantine" || true)
echo "清除后剩余隔离条目: $LEFT"
if [ "$LEFT" != "0" ]; then
  echo
  echo "仍有残留，通常是权限问题。请改用："
  echo "  系统设置 › 隐私与安全性 › 安全性 → 点「仍要打开」"
  read -r -p "按回车键关闭…" _
  exit 1
fi

echo
echo "正在启动 DSH…"
open "$TARGET"
sleep 2
echo
echo "完成。以后直接从「启动台 / 应用程序」双击 DSH 就行，不用再开磁盘映像。"
echo
echo "提示："
echo "  · 若启动后仍显示「重新连接中」，双击窗口里的「4-还显示重新连接中-点这里.md」按步骤处理。"
echo "  · 若装过旧版 DSH Desktop，看「6-装了旧版怎么办-多版本不再打架.md」。"
read -r -p "按回车键关闭本窗口…" _

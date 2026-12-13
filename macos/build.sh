#!/bin/bash
# 构建 DSH macOS 安装包（universal DMG）
# 2.3.0 起同一个 App 内提供两种形态：App 内客户端窗口（WKWebView）+ 在外部浏览器打开网页版
# 依赖：macOS + Xcode Command Line Tools（swiftc / lipo / codesign / hdiutil）
# 用法：bash macos/build.sh
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
DOCDIR="$ROOT/docs"
DOC="$DOCDIR/3-装了什么-插件与技能清单.md"
GUIDE="$DOCDIR/2-被拦住怎么办-按弹窗对号入座.md"
RECONNECT="$DOCDIR/4-还显示重新连接中-点这里.md"
SELFHEAL="$DOCDIR/5-断线了-现在会自己恢复.md"
MULTI="$DOCDIR/6-装了旧版怎么办-多版本不再打架.md"
HELPER="$ROOT/Resources/1-打不开先双击我-自动放行.command"
# 0 号首次安装助手：一次做完「复制到 /Applications + 清隔离 + 启动」
HELPER0="$ROOT/Resources/0-首次安装-双击我-装到应用程序.command"
APP="$ROOT/dist/DSH.app"
STAGE="$ROOT/dist/stage"
ARCHDIR="$ROOT/dist/arch"
DMG="$ROOT/dist/DSH-macOS-2.3.0-universal.dmg"
MINMAC="11.0"
SRC=("$ROOT/Sources/Installer.swift" "$ROOT/Sources/AppDelegate.swift" "$ROOT/Sources/ClientWindow.swift" "$ROOT/Sources/main.swift")

echo "==> 编译 Swift 引导器（双架构 universal）"
mkdir -p "$ARCHDIR" "$APP/Contents/MacOS" "$APP/Contents/Resources"
for ARCH in arm64 x86_64; do
  echo "    - $ARCH"
  swiftc -swift-version 5 -O -framework AppKit -framework WebKit \
    -target "${ARCH}-apple-macosx${MINMAC}" \
    "${SRC[@]}" -o "$ARCHDIR/DSHInstaller-$ARCH"
done
lipo -create "$ARCHDIR/DSHInstaller-arm64" "$ARCHDIR/DSHInstaller-x86_64" \
  -output "$APP/Contents/MacOS/DSHInstaller"
lipo -info "$APP/Contents/MacOS/DSHInstaller"

cp "$ROOT/Resources/Info.plist" "$APP/Contents/Info.plist"
# 固定清理 staging 产物，避免复用 dist/DSH.app 时残留上一版内容
rm -f "$APP"/Contents/Resources/*.md "$APP"/Contents/Resources/*.command
cp "$ROOT/Resources/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
for f in "$DOC" "$GUIDE" "$RECONNECT" "$SELFHEAL" "$MULTI"; do
  if [ -f "$f" ]; then cp "$f" "$APP/Contents/Resources/$(basename "$f")"; else echo "!! 缺说明文档 $f"; exit 1; fi
done
# 打包离线插件与技能（13 插件 + 2 技能）
rm -rf "$APP/Contents/Resources/plugins" "$APP/Contents/Resources/skills"
cp -R "$ROOT/Resources/plugins" "$APP/Contents/Resources/plugins"
cp -R "$ROOT/Resources/skills" "$APP/Contents/Resources/skills"
chmod +x "$APP/Contents/MacOS/DSHInstaller"

echo "==> ad-hoc 签名（未公证，首次打开需放行）"
codesign --force --deep --sign - "$APP" 2>&1 | tail -2
codesign -dv "$APP" 2>&1 | grep -E "Identifier|Signature" || true

echo "==> 组装 DMG"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
for f in "$DOC" "$GUIDE" "$RECONNECT" "$SELFHEAL" "$MULTI"; do
  [ -f "$f" ] && cp "$f" "$STAGE/$(basename "$f")"
done
# 0 号：首次安装助手（装进 /Applications + 放行 + 启动），排在最靠上
H0="$(basename "$HELPER0")"
cp "$HELPER0" "$STAGE/$H0"; chmod +x "$STAGE/$H0"
bash -n "$STAGE/$H0" || { echo "!! 0 号脚本语法错误"; exit 1; }
# 1 号：清隔离属性助手
HB="$(basename "$HELPER")"
cp "$HELPER" "$STAGE/$HB"; chmod +x "$STAGE/$HB"
bash -n "$STAGE/$HB" || { echo "!! 助手脚本语法错误"; exit 1; }
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "DSH" -srcfolder "$STAGE" -ov -format UDZO -quiet "$DMG"
rm -rf "$STAGE"
du -sh "$APP" "$DMG"
echo "==> 完成：$DMG"

#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_PATH="$REPO_DIR/.venv/bin/zabit"
ICON_SRC="$REPO_DIR/assets/zabit-icon.svg"

ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"

if [[ ! -x "$BIN_PATH" ]]; then
  echo "Hata: $BIN_PATH bulunamadı. Önce .venv kurup 'pip install -e \".[cpu,tray,calendar]\"' çalıştır." >&2
  exit 1
fi

mkdir -p "$ICON_DIR" "$APP_DIR"
cp "$ICON_SRC" "$ICON_DIR/zabit.svg"

cat > "$APP_DIR/zabit.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Zabıt
Comment=Local-first AI meeting recorder, Whisper transcriber & Obsidian summarizer
Exec=$BIN_PATH ui
Icon=zabit
Terminal=false
Categories=AudioVideo;Office;Utility;
StartupNotify=true
EOF

update-desktop-database "$APP_DIR" 2>/dev/null || true

echo "Kuruldu:"
echo "  Simge    : $ICON_DIR/zabit.svg"
echo "  Başlatıcı: $APP_DIR/zabit.desktop"
echo ""
echo "İsteğe bağlı GNOME global kayıt kısayolu (Super+Alt+Z):"
echo "  Ayarlar -> Klavye -> Özel Kısayollar -> Komut: $BIN_PATH toggle"

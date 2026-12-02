#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_PATH="$REPO_DIR/.venv/bin/zabit"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_PATH="$UNIT_DIR/zabit.service"

if [[ ! -x "$BIN_PATH" ]]; then
  echo "Hata: $BIN_PATH bulunamadı. Önce .venv kurup 'pip install -e \".[cpu,tray,calendar]\"' çalıştır." >&2
  exit 1
fi

mkdir -p "$UNIT_DIR"

cat > "$UNIT_PATH" <<EOF
[Unit]
Description=zabit (Google Calendar + Whisper + Markdown Vault)
After=graphical-session.target pipewire.service
PartOf=graphical-session.target

[Service]
Type=simple
ExecStart=$BIN_PATH daemon
Restart=on-failure
RestartSec=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=graphical-session.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now zabit.service

echo "Kuruldu ve başlatıldı: $UNIT_PATH"
echo "Durum kontrolü: systemctl --user status zabit.service"
echo "Loglar        : journalctl --user -u zabit.service -f"

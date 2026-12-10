#!/bin/bash
# Installs or removes a macOS LaunchAgent to run Wien Job Hunter every morning.
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
PLIST_PATH="$HOME/Library/LaunchAgents/com.wienjobhunter.daily.plist"
PYTHON_BIN="$(command -v python3)"
HOUR="${1:-7}"
MINUTE="${2:-30}"

if [[ "${1:-}" == "--remove" ]]; then
  launchctl unload "$PLIST_PATH" 2>/dev/null || true
  rm -f "$PLIST_PATH"
  echo "Ежедневный автозапуск удалён."
  exit 0
fi

mkdir -p "$HOME/Library/LaunchAgents" "$APP_DIR/data"

cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.wienjobhunter.daily</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PYTHON_BIN}</string>
    <string>${APP_DIR}/daily_scan.py</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${APP_DIR}</string>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>${HOUR}</integer>
    <key>Minute</key>
    <integer>${MINUTE}</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>${APP_DIR}/data/daily_scan.log</string>
  <key>StandardErrorPath</key>
  <string>${APP_DIR}/data/daily_scan_err.log</string>
  <key>RunAtLoad</key>
  <false/>
</dict>
</plist>
EOF

launchctl unload "$PLIST_PATH" 2>/dev/null || true
launchctl load "$PLIST_PATH"
echo "Готово! Ежедневный сбор вакансий настроен на ${HOUR}:$(printf '%02d' "$MINUTE") каждое утро."
echo "Лог: ${APP_DIR}/data/daily_scan.log"

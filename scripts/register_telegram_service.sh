#!/usr/bin/env bash
# Linux counterpart of register_telegram_agent.sh: registers (or replaces) the
# systemd user service that keeps the Telegram curation bot
# (web/scripts/telegram-bot.ts) running. Register it from the main checkout,
# with JEJAK_DB, TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in web/.env.local.
#
# Telegram serves one poller per token: stop the bot on the old machine first.
#
#   bash scripts/register_telegram_service.sh            # register / restart
#   bash scripts/register_telegram_service.sh --remove   # stop and unregister
set -euo pipefail

NAME="jejak-telegram-bot"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
LOG="$REPO_ROOT/scripts/telegram_bot.log"

if [ "${1:-}" = "--remove" ]; then
    systemctl --user disable --now "$NAME.service" 2>/dev/null || true
    rm -f "$UNITS/$NAME.service"
    systemctl --user daemon-reload
    echo "Removed '$NAME.service'."
    exit 0
fi

NPM="$(command -v npm)" || { echo "npm not found on PATH" >&2; exit 1; }
for path in "$REPO_ROOT" "$NPM"; do
    case "$path" in
        *[[:space:]%\"\\]*) echo "Needs a path without spaces, %, quotes or backslashes: $path" >&2; exit 1 ;;
    esac
done
for key in JEJAK_DB TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID; do
    if ! grep -q "^$key=." "$REPO_ROOT/web/.env.local" 2>/dev/null; then
        echo "Set $key in $REPO_ROOT/web/.env.local first." >&2
        exit 1
    fi
done

mkdir -p "$UNITS"
cat > "$UNITS/$NAME.service" <<EOF
[Unit]
Description=Jejak Suara Telegram curation bot
RequiresMountsFor=$REPO_ROOT
StartLimitIntervalSec=0

[Service]
WorkingDirectory=$REPO_ROOT/web
Environment=PATH=$(dirname "$NPM"):$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$NPM run --silent telegram-bot
Restart=always
RestartSec=30
StandardOutput=append:$LOG
StandardError=append:$LOG

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable "$NAME.service"
systemctl --user restart "$NAME.service"

echo "Registered '$NAME.service' in $UNITS. Log: $LOG"
[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" = yes ] ||
    echo "It only runs while you are logged in. To change that: sudo loginctl enable-linger $USER"

#!/usr/bin/env bash
# Linux counterpart of register_publish_agent.sh: registers (or replaces) the
# systemd user timer that runs publish_local.sh daily at 05:00, 11:00 and
# 18:00 local time. A cycle missed while the machine was off or asleep runs
# once it is back (Persistent=). A trigger during a run is dropped.
#
#   bash scripts/register_publish_timer.sh            # register / replace
#   bash scripts/register_publish_timer.sh --remove   # stop and unregister
set -euo pipefail

NAME="jejak-publish"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

if [ "${1:-}" = "--remove" ]; then
    systemctl --user disable --now "$NAME.timer" 2>/dev/null || true
    rm -f "$UNITS/$NAME.timer" "$UNITS/$NAME.service"
    systemctl --user daemon-reload
    echo "Removed '$NAME.timer'. A run already in progress carries on."
    exit 0
fi

case "$REPO_ROOT" in
    *[[:space:]%\"\\]*) echo "Needs a path without spaces, %, quotes or backslashes: $REPO_ROOT" >&2; exit 1 ;;
esac

mkdir -p "$UNITS"
cat > "$UNITS/$NAME.service" <<EOF
[Unit]
Description=Jejak Suara pipeline run
# Wait for the disk the repo is on, and don't run without it.
RequiresMountsFor=$REPO_ROOT

[Service]
Type=oneshot
WorkingDirectory=$REPO_ROOT
ExecStart=/bin/bash $REPO_ROOT/scripts/publish_local.sh
# The script keeps its own log, scripts/publish_local.log.
StandardOutput=null
StandardError=journal
EOF

cat > "$UNITS/$NAME.timer" <<EOF
[Unit]
Description=Jejak Suara pipeline at 05:00, 11:00 and 18:00

[Timer]
OnCalendar=*-*-* 05,11,18:00:00
Persistent=true
AccuracySec=1min

[Install]
WantedBy=timers.target
EOF

systemctl --user daemon-reload
systemctl --user enable "$NAME.timer"
systemctl --user restart "$NAME.timer"

echo "Registered '$NAME.timer' in $UNITS. Runs daily at 05:00, 11:00 and 18:00."
[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" = yes ] ||
    echo "It only runs while you are logged in. To change that: sudo loginctl enable-linger $USER"
echo "Next run:         systemctl --user list-timers $NAME.timer"
echo "Run a cycle now:  systemctl --user start --no-block $NAME.service"

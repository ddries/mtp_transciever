#!/usr/bin/env bash
# Install / remove the box panel service (systemd user service, no sudo).
#   bash tools/install-panel.sh            install, enable at boot, start now
#   bash tools/install-panel.sh --remove   stop, disable, remove
# Status: systemctl --user status teamc-panel    Logs: tail -f ~/teamc-run.log
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
unit_dir="$HOME/.config/systemd/user"

if [[ "${1:-}" == "--remove" ]]; then
    systemctl --user disable --now teamc-panel.service 2>/dev/null || true
    rm -f "$unit_dir/teamc-panel.service"
    systemctl --user daemon-reload
    echo "teamc-panel removed"
    exit 0
fi

if [[ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" != "yes" ]]; then
    echo "Lingering is off for $USER: the service would only run while someone is logged in."
    echo "Turn it on once (asks for the password): sudo loginctl enable-linger $USER"
    exit 1
fi
/usr/bin/python3 -c "import gpiozero" || { echo "gpiozero missing: sudo apt install python3-gpiozero python3-lgpio"; exit 1; }

mkdir -p "$unit_dir"
cp "$here/teamc-panel.service" "$unit_dir/"
systemctl --user daemon-reload
systemctl --user enable --now teamc-panel.service
sleep 2
systemctl --user --no-pager status teamc-panel.service | head -n 5
tail -n 3 "$HOME/teamc-run.log" 2>/dev/null || true

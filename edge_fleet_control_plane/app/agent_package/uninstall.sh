#!/usr/bin/env bash
set -euo pipefail
sudo systemctl stop icicle-edge-agent || true
sudo systemctl disable icicle-edge-agent || true
sudo systemctl stop icicle-edge-show-ui.service || true
sudo systemctl disable --now icicle-edge-ui || true
sudo rm -f /etc/systemd/system/icicle-edge-ui.service /etc/systemd/system/icicle-edge-show-ui.service
sudo rm -f /etc/systemd/user/icicle-edge-browser.service
if [ -f /opt/icicle-edge/local_ui/desktop.py ]; then
  sudo /usr/bin/python3 -B /opt/icicle-edge/local_ui/desktop.py uninstalled
fi
sudo rm -f /etc/systemd/system/icicle-edge-agent.service
sudo systemctl daemon-reload
sudo rm -rf /opt/icicle-edge

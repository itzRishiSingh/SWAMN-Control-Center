#!/bin/bash
# =============================================================================
#  SWAMN Raspberry Pi — uninstall_autostart.sh
#  Stops, disables, and removes all SWAMN systemd services.
# =============================================================================
echo "Stopping all SWAMN systemd services..."
sudo systemctl stop 'swamn-*' 2>/dev/null || true

SERVICES=(phone motor net gps camera tile oled)
for SVC in "${SERVICES[@]}"; do
    sudo systemctl stop "swamn-${SVC}.service" 2>/dev/null || true
    sudo systemctl disable "swamn-${SVC}.service" 2>/dev/null || true
    sudo rm -f "/etc/systemd/system/swamn-${SVC}.service"
    echo "  ✓ swamn-${SVC}.service stopped, disabled & removed"
done

sudo systemctl daemon-reload
echo "Done. All SWAMN boot auto-start services removed."

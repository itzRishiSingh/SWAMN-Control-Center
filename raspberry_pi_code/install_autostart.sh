#!/bin/bash
# =============================================================================
#  SWAMN Raspberry Pi — install_autostart.sh
#  Installs, enables, and starts all 7 SWAMN background services via systemd:
#    - swamn-phone.service  (port 5000) -> Mobile Ground Station Controller
#    - swamn-motor.service  (port 5001) -> BTS7960 Motor Driver & RTH Watchdog
#    - swamn-net.service    (port 5002) -> Continuous Rotation Net Servos
#    - swamn-gps.service    (port 5003) -> u-blox M10 GPS & QMC5883L Compass Service
#    - swamn-camera.service (port 5004) -> Live Video MJPEG Streamer
#    - swamn-tile.service   (port 5005) -> Offline Map Tile Cache Server
#    - swamn-oled.service   (SPI0)      -> 0.96" 7-Pin SPI OLED Status Display
# =============================================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_USER="${SUDO_USER:-$(whoami)}"
LOG_DIR="$SCRIPT_DIR/logs"

mkdir -p "$LOG_DIR"
chown -R "$TARGET_USER:$TARGET_USER" "$LOG_DIR" 2>/dev/null || true

echo "============================================================"
echo "  SWAMN — Installing Boot Auto-Start Services (systemd)"
echo "  User:         $TARGET_USER"
echo "  Directory:    $SCRIPT_DIR"
echo "============================================================"

# Ensure user belongs to hardware access groups (serial UART, I2C, SPI, GPIO, Video)
for grp in dialout i2c spi gpio video; do
    sudo usermod -a -G "$grp" "$TARGET_USER" 2>/dev/null || true
done

# Stop any manually running python instances to avoid port conflicts
echo "[1/4] Clearing any manually running instances..."
pkill -f motor_server.py    2>/dev/null || true
pkill -f net_server.py      2>/dev/null || true
pkill -f gps_server.py      2>/dev/null || true
pkill -f camera_server.py   2>/dev/null || true
pkill -f tile_server.py     2>/dev/null || true
pkill -f phone_controller.py 2>/dev/null || true
pkill -f oled_display.py    2>/dev/null || true
sleep 0.5

SERVICES=(phone motor net gps camera tile oled)
PORTS=(5000 5001 5002 5003 5004 5005 0)

echo "[2/4] Generating systemd unit files..."
for i in "${!SERVICES[@]}"; do
    SVC="${SERVICES[$i]}"
    PORT="${PORTS[$i]}"
    UNIT_FILE="/etc/systemd/system/swamn-${SVC}.service"

    if [ "$SVC" == "phone" ]; then
        EXEC_CMD="/usr/bin/python3 ${SCRIPT_DIR}/phone_controller.py"
    elif [ "$SVC" == "oled" ]; then
        EXEC_CMD="/usr/bin/python3 ${SCRIPT_DIR}/oled_display.py"
    elif [ "$SVC" == "tile" ]; then
        EXEC_CMD="/usr/bin/python3 ${SCRIPT_DIR}/tile_server.py --port ${PORT}"
    else
        EXEC_CMD="/usr/bin/python3 ${SCRIPT_DIR}/${SVC}_server.py --port ${PORT}"
    fi

    sudo tee "$UNIT_FILE" > /dev/null <<EOF
[Unit]
Description=SWAMN ${SVC^} Service
After=network.target
Wants=network.target

[Service]
Type=simple
User=${TARGET_USER}
WorkingDirectory=${SCRIPT_DIR}
ExecStart=${EXEC_CMD}
Restart=always
RestartSec=3
StandardOutput=append:${SCRIPT_DIR}/logs/${SVC}.log
StandardError=append:${SCRIPT_DIR}/logs/${SVC}.log
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

    sudo chmod 644 "$UNIT_FILE"
    echo "  ✓ swamn-${SVC}.service configured"
done

echo "[3/4] Reloading systemd daemon..."
sudo systemctl daemon-reload

echo "[4/4] Enabling and starting all services on boot..."
for SVC in "${SERVICES[@]}"; do
    sudo systemctl enable "swamn-${SVC}.service"
    sudo systemctl restart "swamn-${SVC}.service"
    echo "  ✓ swamn-${SVC}.service -> ENABLED & ACTIVE"
done

echo ""
echo "============================================================"
echo "  ✓ All 7 SWAMN services will now start AUTOMATICALLY on boot!"
echo "============================================================"
echo "Endpoints:"
echo "  Phone UI:  http://$(hostname -I | awk '{print $1}'):5000"
echo "  Motor:     http://$(hostname -I | awk '{print $1}'):5001"
echo "  Net Winch: http://$(hostname -I | awk '{print $1}'):5002"
echo "  GPS/Comp:  http://$(hostname -I | awk '{print $1}'):5003"
echo "  Camera:    http://$(hostname -I | awk '{print $1}'):5004"
echo "  Tiles:     http://$(hostname -I | awk '{print $1}'):5005"
echo ""
echo "Status Commands:"
echo "  Check all:         sudo systemctl status 'swamn-*'"
echo "  View live logs:    journalctl -u swamn-phone -f"
echo "  Restart all:       sudo systemctl restart 'swamn-*'"
echo "  Stop all:          sudo systemctl stop 'swamn-*'"
echo "============================================================"

#!/bin/bash
# =============================================================================
#  SWAMN Raspberry Pi — setup.sh
#  Full one-shot installation script. Run once after flashing Raspberry Pi OS.
#  Compatible with Raspberry Pi OS Bookworm (64-bit), Pi 4 and Pi 5.
# =============================================================================
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "============================================"
echo "  SWAMN Raspberry Pi — Setup Script"
echo "============================================"

# ── 1. System update ─────────────────────────────────────────
echo "[1/6] Updating system packages..."
sudo apt-get update -q
sudo apt-get upgrade -y -q

# ── 2. System dependencies ────────────────────────────────────
echo "[2/6] Installing system dependencies..."
sudo apt-get install -y -q \
    python3-pip python3-venv python3-dev \
    python3-serial python3-smbus2 python3-lgpio liblgpio-dev \
    python3-flask python3-flask-cors python3-requests python3-pillow \
    python3-spidev \
    python3-opencv \
    i2c-tools libi2c-dev \
    libcamera-dev python3-libcamera \
    python3-picamera2 \
    git

# ── 3. Enable interfaces & grant hardware permissions ──────────────
echo "[3/6] Enabling I2C, SPI, UART, Camera interfaces..."
sudo raspi-config nonint do_i2c 0
sudo raspi-config nonint do_spi 0
sudo raspi-config nonint do_serial_hw 0   # enable UART hardware
sudo raspi-config nonint do_serial_cons 1 # disable serial console (free UART for GPS)
sudo raspi-config nonint do_camera 0      # enable camera
sudo usermod -a -G dialout,i2c,spi ${SUDO_USER:-$(whoami)}

# ── 4. Python packages ────────────────────────────────────────
echo "[4/6] Installing Python packages..."
pip3 install --break-system-packages --no-deps pynmea2

# ── 5. Create log directory ───────────────────────────────────
echo "[5/6] Creating log directory..."
mkdir -p "$SCRIPT_DIR/logs"

# ── 6. Install systemd services for auto-start ───────────────
echo "[6/6] Installing systemd services..."

SERVICES=(motor net gps camera phone oled)
PORTS=(5001 5002 5003 5004 5000 0)

for i in "${!SERVICES[@]}"; do
    SVC="${SERVICES[$i]}"
    PORT="${PORTS[$i]}"
    UNIT_FILE="/etc/systemd/system/swamn-${SVC}.service"

    if [ "$SVC" == "phone" ]; then
        EXEC_CMD="/usr/bin/python3 ${SCRIPT_DIR}/phone_controller.py"
    elif [ "$SVC" == "oled" ]; then
        EXEC_CMD="/usr/bin/python3 ${SCRIPT_DIR}/oled_display.py"
    else
        EXEC_CMD="/usr/bin/python3 ${SCRIPT_DIR}/${SVC}_server.py --port ${PORT}"
    fi

    sudo tee "$UNIT_FILE" > /dev/null <<EOF
[Unit]
Description=SWAMN ${SVC^} Server (port ${PORT})
After=network.target
Wants=network.target

[Service]
Type=simple
User=${SUDO_USER:-$(whoami)}
WorkingDirectory=${SCRIPT_DIR}
ExecStart=${EXEC_CMD}
Restart=always
RestartSec=5
StandardOutput=append:${SCRIPT_DIR}/logs/${SVC}.log
StandardError=append:${SCRIPT_DIR}/logs/${SVC}.log
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

    sudo systemctl daemon-reload
    sudo systemctl enable "swamn-${SVC}.service"
    echo "  ✓ swamn-${SVC}.service installed and enabled"
done

echo ""
echo "============================================"
echo "  Setup complete! Reboot to apply changes."
echo "============================================"
echo ""
echo "After reboot all servers will start automatically:"
echo "  Motor   → http://$(hostname -I | awk '{print $1}'):5001"
echo "  Net     → http://$(hostname -I | awk '{print $1}'):5002"
echo "  GPS     → http://$(hostname -I | awk '{print $1}'):5003"
echo "  Camera  → http://$(hostname -I | awk '{print $1}'):5004"
echo ""
echo "Check service status with:  sudo systemctl status swamn-motor"
echo "View logs with:             journalctl -u swamn-motor -f"
echo ""
read -p "Reboot now? [y/N] " yn
if [[ "$yn" =~ ^[Yy]$ ]]; then sudo reboot; fi

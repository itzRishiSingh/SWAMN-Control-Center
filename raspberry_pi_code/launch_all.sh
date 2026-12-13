#!/bin/bash
# =============================================================================
#  SWAMN Raspberry Pi — launch_all.sh
#  Starts all SWAMN HTTP servers, tile cache, and OLED display.
#  Run this after boot, or use the systemd services for auto-start.
# =============================================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="$SCRIPT_DIR/logs"
mkdir -p "$LOG_DIR"

echo "============================================"
echo "  SWAMN Raspberry Pi — Starting All Servers"
echo "============================================"

# Kill any previously running instances
pkill -f motor_server.py    2>/dev/null || true
pkill -f net_server.py      2>/dev/null || true
pkill -f gps_server.py      2>/dev/null || true
pkill -f camera_server.py   2>/dev/null || true
pkill -f tile_server.py     2>/dev/null || true
pkill -f phone_controller.py 2>/dev/null || true
pkill -f oled_display.py    2>/dev/null || true
sleep 0.5

# Start all servers in background
echo "[1/7] Starting Motor Server (port 5001)..."
python3 "$SCRIPT_DIR/motor_server.py"  --port 5001 \
    >> "$LOG_DIR/motor.log"  2>&1 &
MOTOR_PID=$!

echo "[2/7] Starting Net Winch Server (port 5002)..."
python3 "$SCRIPT_DIR/net_server.py"    --port 5002 \
    >> "$LOG_DIR/net.log"    2>&1 &
NET_PID=$!

echo "[3/7] Starting GPS + Compass Server (port 5003)..."
python3 "$SCRIPT_DIR/gps_server.py"   --port 5003 \
    >> "$LOG_DIR/gps.log"    2>&1 &
GPS_PID=$!

echo "[4/7] Starting Camera Server (port 5004)..."
python3 "$SCRIPT_DIR/camera_server.py" --port 5004 \
    >> "$LOG_DIR/camera.log" 2>&1 &
CAM_PID=$!

echo "[5/7] Starting Tile Cache Server (port 5005)..."
python3 "$SCRIPT_DIR/tile_server.py"   --port 5005 \
    >> "$LOG_DIR/tile.log"   2>&1 &
TILE_PID=$!

echo "[6/7] Starting Phone Web Controller (port 5000)..."
python3 "$SCRIPT_DIR/phone_controller.py" \
    >> "$LOG_DIR/phone.log" 2>&1 &
PHONE_PID=$!

echo "[7/7] Starting OLED Display Service..."
python3 "$SCRIPT_DIR/oled_display.py" \
    >> "$LOG_DIR/oled.log" 2>&1 &
OLED_PID=$!

echo ""
echo "All services started:"
echo "  PHONE UI → http://$(hostname -I | awk '{print $1}'):5000"
echo "  Motor    → http://$(hostname -I | awk '{print $1}'):5001"
echo "  Net      → http://$(hostname -I | awk '{print $1}'):5002"
echo "  GPS      → http://$(hostname -I | awk '{print $1}'):5003"
echo "  Camera   → http://$(hostname -I | awk '{print $1}'):5004"
echo "  Tiles    → http://$(hostname -I | awk '{print $1}'):5005"
echo "  OLED     → Active on SPI0 (CE0)"
echo ""
echo "Logs in: $LOG_DIR"
echo ""
echo "PIDs: phone=$PHONE_PID  motor=$MOTOR_PID  net=$NET_PID  gps=$GPS_PID  camera=$CAM_PID  tile=$TILE_PID  oled=$OLED_PID"
echo "To stop all: ./stop_all.sh  or  pkill -f '(_server|phone_controller|oled_display)\.py'"

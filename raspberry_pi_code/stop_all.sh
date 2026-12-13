#!/bin/bash
# =============================================================================
#  SWAMN Raspberry Pi — stop_all.sh
# =============================================================================
echo "Stopping all SWAMN servers..."
pkill -f motor_server.py  2>/dev/null && echo "  Motor stopped"   || echo "  Motor not running"
pkill -f net_server.py    2>/dev/null && echo "  Net stopped"     || echo "  Net not running"
pkill -f gps_server.py    2>/dev/null && echo "  GPS stopped"     || echo "  GPS not running"
pkill -f camera_server.py   2>/dev/null && echo "  Camera stopped"   || echo "  Camera not running"
pkill -f tile_server.py     2>/dev/null && echo "  Tile server stopped" || echo "  Tile server not running"
pkill -f phone_controller.py 2>/dev/null && echo "  Phone UI stopped" || echo "  Phone UI not running"
pkill -f oled_display.py    2>/dev/null && echo "  OLED stopped"     || echo "  OLED not running"
echo "Done."

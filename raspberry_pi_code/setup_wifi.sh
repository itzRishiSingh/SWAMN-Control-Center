#!/usr/bin/env bash
# =============================================================================
# setup_wifi.sh — SWAMN Smart Wi-Fi Configuration
# =============================================================================
#
# Configures the Raspberry Pi 5 (Bookworm) for two-profile Wi-Fi via
# NetworkManager:
#
#   1. HOME profile  — Airtel_Sweet_Home  (priority 100, client mode)
#   2. SWAMN_NET AP  — SWAMN_NET          (priority -100, hotspot / AP mode)
#
# When the home network is in range the Pi connects to it normally.
# When the home network is NOT in range, NetworkManager falls back to
# broadcasting SWAMN_NET so laptops/phones can connect directly.
#
# Usage:
#   chmod +x setup_wifi.sh
#   sudo ./setup_wifi.sh
#
# Idempotent: running the script multiple times is safe; existing connections
# are detected and skipped.
#
# Requirements: Raspberry Pi OS Bookworm (NetworkManager default), wlan0
# =============================================================================

set -euo pipefail

# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------
RED='\033[0;31m'
GRN='\033[0;32m'
YLW='\033[1;33m'
BLU='\033[0;34m'
NC='\033[0m'   # no colour

info()    { echo -e "${BLU}[INFO]${NC}  $*"; }
success() { echo -e "${GRN}[OK]${NC}    $*"; }
warn()    { echo -e "${YLW}[WARN]${NC}  $*"; }
error()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
HOME_CONN_NAME="home-wifi"
HOME_SSID="Airtel_Sweet_Home"
HOME_PRIORITY=100

AP_CONN_NAME="SWAMN_NET"
AP_SSID="SWAMN_NET"
AP_PASSWORD="swamn1234"
AP_PRIORITY=-100
AP_INTERFACE="wlan0"
AP_IP="10.42.0.1/24"

# ---------------------------------------------------------------------------
# 1. Preflight checks
# ---------------------------------------------------------------------------

info "=== SWAMN Wi-Fi Setup ==="
echo ""

# Must run as root
if [[ "$EUID" -ne 0 ]]; then
    error "This script must be run as root. Try: sudo $0"
    exit 1
fi

# NetworkManager must be present and running
if ! command -v nmcli &>/dev/null; then
    error "nmcli not found. This script requires NetworkManager."
    error "Install with: sudo apt install network-manager"
    error "If using wpa_supplicant, migrate to NetworkManager first."
    exit 1
fi

if ! systemctl is-active --quiet NetworkManager; then
    error "NetworkManager is not running."
    error "Enable with: sudo systemctl enable --now NetworkManager"
    exit 1
fi

# Warn if wpa_supplicant is also managing wlan0 (likely to conflict)
if systemctl is-active --quiet wpa_supplicant 2>/dev/null; then
    warn "wpa_supplicant appears to be running alongside NetworkManager."
    warn "This may cause conflicts. Consider disabling it:"
    warn "  sudo systemctl disable --now wpa_supplicant"
fi

info "NetworkManager is active. Proceeding..."
echo ""

# ---------------------------------------------------------------------------
# 2. Home network connection
# ---------------------------------------------------------------------------

if nmcli connection show "$HOME_CONN_NAME" &>/dev/null; then
    warn "Connection '${HOME_CONN_NAME}' already exists — skipping creation."
    warn "To reconfigure, delete it first: sudo nmcli connection delete '${HOME_CONN_NAME}'"
else
    info "Adding home Wi-Fi connection: SSID='${HOME_SSID}' priority=${HOME_PRIORITY}"

    nmcli connection add \
        type            wifi \
        ifname          "${AP_INTERFACE}" \
        con-name        "${HOME_CONN_NAME}" \
        ssid            "${HOME_SSID}" \
        -- \
        wifi-sec.key-mgmt            wpa-psk \
        connection.autoconnect       yes \
        connection.autoconnect-priority "${HOME_PRIORITY}"

    # NOTE: Home network password is intentionally NOT embedded in this script.
    # Set it interactively after running:
    #   sudo nmcli connection modify 'home-wifi' wifi-sec.psk 'YourPassword'

    success "Home Wi-Fi connection '${HOME_CONN_NAME}' added."
    warn "  Password not set. Run: sudo nmcli connection modify '${HOME_CONN_NAME}' wifi-sec.psk 'YourHomePassword'"
fi

echo ""

# ---------------------------------------------------------------------------
# 3. SWAMN_NET Access Point (fallback hotspot)
# ---------------------------------------------------------------------------

if nmcli connection show "$AP_CONN_NAME" &>/dev/null; then
    warn "Connection '${AP_CONN_NAME}' already exists — skipping creation."
    warn "To reconfigure, delete it first: sudo nmcli connection delete '${AP_CONN_NAME}'"
else
    info "Adding AP fallback connection: SSID='${AP_SSID}' interface=${AP_INTERFACE} ip=${AP_IP}"

    nmcli connection add \
        type            wifi \
        ifname          "${AP_INTERFACE}" \
        con-name        "${AP_CONN_NAME}" \
        ssid            "${AP_SSID}" \
        -- \
        wifi.mode                    ap \
        wifi-sec.key-mgmt            wpa-psk \
        wifi-sec.psk                 "${AP_PASSWORD}" \
        ipv4.method                  shared \
        ipv4.addresses               "${AP_IP}" \
        ipv6.method                  disabled \
        connection.autoconnect       yes \
        connection.autoconnect-priority "${AP_PRIORITY}"

    success "AP connection '${AP_CONN_NAME}' added (ip=${AP_IP}, shared/DHCP enabled)."
fi

echo ""

# ---------------------------------------------------------------------------
# 4. Ensure ipv4.method=shared on the AP profile (idempotent fixup)
#    Covers the case where the profile existed before this script ran
#    but was missing the shared setting.
# ---------------------------------------------------------------------------

AP_METHOD=$(nmcli -g ipv4.method connection show "$AP_CONN_NAME" 2>/dev/null || true)
if [[ "$AP_METHOD" != "shared" ]]; then
    info "Fixing ipv4.method on '${AP_CONN_NAME}' to 'shared' for built-in DHCP..."
    nmcli connection modify "$AP_CONN_NAME" ipv4.method shared
    success "ipv4.method set to 'shared' on '${AP_CONN_NAME}'."
fi

# ---------------------------------------------------------------------------
# 5. Reload connections so NetworkManager picks up any changes
# ---------------------------------------------------------------------------

info "Reloading NetworkManager connections..."
nmcli connection reload
success "Connections reloaded."

echo ""

# ---------------------------------------------------------------------------
# 6. Summary and usage instructions
# ---------------------------------------------------------------------------

echo -e "${GRN}============================================================${NC}"
echo -e "${GRN} SWAMN Wi-Fi Setup Complete${NC}"
echo -e "${GRN}============================================================${NC}"
echo ""
echo "  Profiles configured:"
echo "    [1] '${HOME_CONN_NAME}'  — ${HOME_SSID}  (priority ${HOME_PRIORITY}, client mode)"
echo "    [2] '${AP_CONN_NAME}'    — ${AP_SSID}     (priority ${AP_PRIORITY}, AP/hotspot)"
echo ""
echo "  Behaviour:"
echo "    * When '${HOME_SSID}' is in range -> Pi connects as a normal client."
echo "    * When '${HOME_SSID}' is NOT in range -> Pi broadcasts '${AP_SSID}'."
echo "      Devices can connect to '${AP_SSID}' (password: ${AP_PASSWORD})"
echo "      and reach the Pi at 10.42.0.1."
echo ""
echo "  Next steps:"
echo "    1. Set the home network password (if not already done):"
echo "       sudo nmcli connection modify '${HOME_CONN_NAME}' wifi-sec.psk 'YourPassword'"
echo ""
echo "    2. Activate the home profile now (optional):"
echo "       sudo nmcli connection up '${HOME_CONN_NAME}'"
echo ""
echo "    3. Check connection status:"
echo "       nmcli device status"
echo "       nmcli connection show --active"
echo ""
echo "    4. SWAMN services reachable on LAN at:"
echo "       http://10.42.0.1:5000  (main controller)"
echo "       http://10.42.0.1:5005  (tile server)"
echo ""
echo -e "${GRN}============================================================${NC}"

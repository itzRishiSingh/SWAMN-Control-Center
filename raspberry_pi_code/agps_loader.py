#!/usr/bin/env python3
"""
SWAMN AGPS Loader -- Assisted GPS for u-blox M10 / NEO-M8 / NEO-6M via UBX
==========================================================================
Drastically reduces GPS Time To First Fix (TTFF) by injecting:
  1. Current UTC time  (biggest win -- saves ~30s of almanac search)
  2. Last-known position from saved cache  (saves ~60s of sky scan)
  3. Optional AssistNow Online data from u-blox servers (saves another ~60s)

Typical TTFF:
  Cold start (no AGPS):   60-300 seconds
  With time + position:    5-20 seconds
  With full AssistNow:     2-8  seconds

Usage (standalone):
    python3 agps_loader.py [--port /dev/ttyAMA0] [--baud 115200]
                           [--cache /home/swamnctrl/agps_cache.json]
                           [--token YOUR_UBLOX_TOKEN]

Usage (imported by gps_server.py):
    from agps_loader import inject_agps, save_cache
    inject_agps(serial_port='/dev/ttyAMA0', baud=115200)
    save_cache(cache_path, lat, lon)   # call this after every good fix
"""

import struct
import time
import datetime
import json
import os
import socket
import argparse
import logging

log = logging.getLogger('agps_loader')
logging.basicConfig(level=logging.INFO, format='[%(asctime)s] %(levelname)s - %(message)s')

# Default cache path (shared with gps_server.py)
DEFAULT_CACHE = os.path.join(os.path.expanduser('~'), 'agps_cache.json')

# AssistNow Online endpoint
ASSISTNOW_URL = 'https://online-live1.services.u-blox.com/GetOnlineData.ashx'


# ---------------------------------------------------------------------------
# UBX Packet Builder
# ---------------------------------------------------------------------------

def _ubx_checksum(payload_with_class_id):
    ck_a = ck_b = 0
    for b in payload_with_class_id:
        ck_a = (ck_a + b) & 0xFF
        ck_b = (ck_b + ck_a) & 0xFF
    return bytes([ck_a, ck_b])


def build_ubx(cls, msg_id, payload):
    header  = bytes([0xB5, 0x62, cls, msg_id])
    length  = struct.pack('<H', len(payload))
    ck_data = bytes([cls, msg_id]) + length + payload
    ck      = _ubx_checksum(ck_data)
    return header + length + payload + ck


# ---------------------------------------------------------------------------
# UBX-MGA-INI (Class 0x13, ID 0x40) — Modern u-blox M10 Assistance
# ---------------------------------------------------------------------------

def build_mga_time():
    """Build UBX-MGA-INI-TIME_UTC packet (24B) with current UTC time for u-blox M10."""
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    # Payload format: type=0x10 (UTC time), version=0, ref=0, year(H), month(B), day(B), hour(B), min(B), sec(B), res=0, ns(I), tAccS(I), tAccNs(I)
    payload = struct.pack('<BBHHBBBBBBIII',
        0x10, 0x00, 0x0000,
        now.year, now.month, now.day, now.hour, now.minute, now.second, 0x00,
        now.microsecond * 1000,
        1,  # 1-second accuracy estimate from NTP clock
        0
    )
    return build_ubx(0x13, 0x40, payload)


def build_mga_pos(lat_deg=0.0, lon_deg=0.0, alt_m=0.0, pos_acc_m=20000.0):
    """Build UBX-MGA-INI-POS_LLH packet (20B) with position estimate for u-blox M10."""
    lat_scaled = int(lat_deg * 1e7)
    lon_scaled = int(lon_deg * 1e7)
    alt_cm     = int(alt_m * 100)
    acc_cm     = int(pos_acc_m * 100)
    # Payload format: type=0x01 (POS_LLH), version=0, res=0, lat(i), lon(i), alt(i), posAcc(I)
    payload = struct.pack('<BBHiiiI',
        0x01, 0x00, 0x0000,
        lat_scaled, lon_scaled, alt_cm, acc_cm
    )
    return build_ubx(0x13, 0x40, payload)


# ---------------------------------------------------------------------------
# UBX-AID-INI  (Class 0x0B, ID 0x01) — Legacy NEO-6M / M8 Assistance
# ---------------------------------------------------------------------------

def build_aid_ini(lat_deg=0.0, lon_deg=0.0, alt_m=0.0, pos_valid=False):
    """Build UBX-AID-INI packet (48B payload) with current UTC time + optional position."""
    now       = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    gps_epoch = datetime.datetime(1980, 1, 6, 0, 0, 0)
    delta     = now - gps_epoch
    gps_week  = delta.days // 7
    day_of_wk = delta.days % 7
    tow_ms    = (day_of_wk * 86400
                 + now.hour * 3600
                 + now.minute * 60
                 + now.second) * 1000 + now.microsecond // 1000

    # flags: bit1=utcTime valid, bit5=posValid
    flags  = 0x0002
    if pos_valid:
        flags |= 0x0020

    lat_scaled = int(lat_deg * 1e7) if pos_valid else 0
    lon_scaled = int(lon_deg * 1e7) if pos_valid else 0
    alt_cm     = int(alt_m * 100)   if pos_valid else 0
    pos_acc_cm = 100_000            if pos_valid else 0
    tm_cfg     = 0x0001             if pos_valid else 0x0000

    payload = struct.pack('<iiiIHHIiIIiII',
        lat_scaled, lon_scaled, alt_cm, pos_acc_cm,
        tm_cfg, gps_week, tow_ms,
        0,    # towNs
        2,    # tAccMs (2ms -- NTP-synced Pi clock)
        0,    # tAccNs
        0,    # clkD
        0,    # clkDAcc
        flags,
    )
    return build_ubx(0x0B, 0x01, payload)


def fetch_ip_geolocation():
    """Attempt coarse IP geolocation if no cached position exists."""
    try:
        import urllib.request, json
        req = urllib.request.Request('http://ip-api.com/json/', headers={'User-Agent': 'SWAMN-AGPS'})
        with urllib.request.urlopen(req, timeout=2.5) as r:
            data = json.loads(r.read().decode())
            if data.get('status') == 'success':
                lat, lon = float(data['lat']), float(data['lon'])
                log.info(f"AGPS: seeded approximate location from IP ({data.get('city', 'Unknown')}): {lat:.4f}, {lon:.4f}")
                return lat, lon
    except Exception as e:
        log.debug(f"IP geolocation failed (non-fatal): {e}")
    return None, None


# ---------------------------------------------------------------------------
# Cache helpers  (called by gps_server.py after every valid fix)
# ---------------------------------------------------------------------------

def load_cache(cache_path=DEFAULT_CACHE):
    try:
        with open(cache_path) as f:
            data = json.load(f)
        age_days = (time.time() - data.get('saved_at', 0)) / 86400
        if age_days > 30:
            log.info(f"AGPS cache is {age_days:.0f} days old -- ignoring position.")
            data.pop('lat', None); data.pop('lon', None)
        return data
    except Exception:
        return {}


def save_cache(lat, lon, alt=0.0, cache_path=DEFAULT_CACHE):
    """Call this after every good GPS fix so the next boot is fast."""
    try:
        with open(cache_path, 'w') as f:
            json.dump({'lat': lat, 'lon': lon, 'alt': alt,
                       'saved_at': time.time()}, f)
    except Exception as e:
        log.warning(f"Could not save AGPS cache: {e}")


# ---------------------------------------------------------------------------
# AssistNow Online (optional free u-blox token)
# ---------------------------------------------------------------------------

def has_internet(host='8.8.8.8', port=53, timeout=2.0):
    try:
        socket.setdefaulttimeout(timeout)
        socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect((host, port))
        return True
    except Exception:
        return False


def download_assistnow(token, lat=0, lon=0, alt=0):
    try:
        import urllib.request, urllib.parse
        params = {'token': token, 'gnss': 'gps,glo',
                  'datatype': 'eph,alm,aux', 'format': 'ubx'}
        if lat and lon:
            params.update({'lat': f'{lat:.2f}', 'lon': f'{lon:.2f}',
                           'alt': f'{alt:.0f}', 'pacc': '10000'})
        url = ASSISTNOW_URL + '?' + urllib.parse.urlencode(params)
        log.info("Downloading AssistNow data from u-blox...")
        with urllib.request.urlopen(url, timeout=8) as r:
            data = r.read()
        log.info(f"Downloaded {len(data)} bytes of AssistNow data.")
        return data
    except Exception as e:
        log.warning(f"AssistNow download failed (non-fatal): {e}")
        return None


# ---------------------------------------------------------------------------
# Main injection function
# ---------------------------------------------------------------------------

def inject_agps(serial_port='/dev/ttyAMA0', baud=115200,
                cache_path=DEFAULT_CACHE, assistnow_token='',
                manual_lat=None, manual_lon=None):
    """
    Inject time + position into GPS via UBX. Call BEFORE opening the
    serial port in the GPS read thread.

    Returns True on success, False on failure (GPS still works, just slower).
    """
    try:
        import serial as _serial
    except ImportError:
        log.warning("pyserial not installed -- AGPS skipped.")
        return False

    cache      = load_cache(cache_path)
    cached_lat = manual_lat if manual_lat is not None else cache.get('lat')
    cached_lon = manual_lon if manual_lon is not None else cache.get('lon')
    cached_alt = cache.get('alt', 0.0)

    # If no cached position, try coarse IP geolocation when online
    if cached_lat is None or cached_lon is None:
        ip_lat, ip_lon = fetch_ip_geolocation()
        if ip_lat is not None and ip_lon is not None:
            cached_lat = ip_lat
            cached_lon = ip_lon
            save_cache(cached_lat, cached_lon, 0.0, cache_path)

    pos_valid  = (cached_lat is not None and cached_lon is not None
                  and abs(cached_lat) > 0.001 and abs(cached_lon) > 0.001)

    if pos_valid:
        log.info(f"AGPS: position estimate {cached_lat:.5f}, {cached_lon:.5f}")
    else:
        log.info("AGPS: no position estimate -- injecting UTC time only.")

    # 1. Modern u-blox M10 Packets (UBX-MGA)
    mga_time = build_mga_time()
    mga_pos  = build_mga_pos(cached_lat or 0.0, cached_lon or 0.0, cached_alt or 0.0) if pos_valid else None

    # 2. Legacy u-blox Packets (UBX-AID)
    aid_ini = build_aid_ini(lat_deg=cached_lat or 0.0,
                            lon_deg=cached_lon or 0.0,
                            alt_m=cached_alt or 0.0,
                            pos_valid=pos_valid)

    assistnow_data = None
    if assistnow_token and has_internet():
        assistnow_data = download_assistnow(assistnow_token,
                                            lat=cached_lat or 0,
                                            lon=cached_lon or 0,
                                            alt=cached_alt or 0)

    try:
        ser = _serial.Serial(serial_port, baud, timeout=2)
        time.sleep(0.3)

        log.info(f"AGPS: injecting UTC time + position into u-blox M10 on {serial_port}...")
        # Inject M10 modern MGA assistance
        ser.write(mga_time)
        time.sleep(0.05)
        if mga_pos:
            ser.write(mga_pos)
            time.sleep(0.05)

        # Inject legacy AID packet for backward compatibility
        ser.write(aid_ini)
        ser.flush()
        time.sleep(0.1)

        if assistnow_data:
            log.info(f"AGPS: writing {len(assistnow_data)} AssistNow bytes...")
            for i in range(0, len(assistnow_data), 512):
                ser.write(assistnow_data[i:i + 512])
                ser.flush()
                time.sleep(0.05)

        ser.close()
        log.info("AGPS: injection complete -- GPS will acquire fix much faster!")
        return True

    except Exception as e:
        log.warning(f"AGPS serial injection failed: {e}")
        return False


# ---------------------------------------------------------------------------
# Standalone CLI
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='SWAMN AGPS Loader for u-blox M10')
    parser.add_argument('--port',  default='/dev/ttyAMA0')
    parser.add_argument('--baud',  type=int, default=115200)
    parser.add_argument('--cache', default=DEFAULT_CACHE)
    parser.add_argument('--lat',   type=float, default=None, help='Approximate latitude (e.g. 13.0)')
    parser.add_argument('--lon',   type=float, default=None, help='Approximate longitude (e.g. 77.5)')
    parser.add_argument('--token', default='', help='u-blox AssistNow token (optional)')
    args = parser.parse_args()

    ok = inject_agps(serial_port=args.port, baud=args.baud,
                     cache_path=args.cache, assistnow_token=args.token,
                     manual_lat=args.lat, manual_lon=args.lon)
    print("AGPS injection", "succeeded!" if ok else "failed/skipped.")

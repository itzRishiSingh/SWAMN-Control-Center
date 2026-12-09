#pragma once

// PlatformIO boards — keep in sync with arduino_sketches/SWAMN_WiFi_Config.h
#ifndef SWAMN_USE_FIELD_NETWORK
#define SWAMN_USE_FIELD_NETWORK 1
#endif

#if SWAMN_USE_FIELD_NETWORK
#define SWAMN_WIFI_SSID "SWAMN_NET"
#define SWAMN_WIFI_PASSWORD "swamn1234"
#else
#define SWAMN_WIFI_SSID "YOUR_HOME_SSID"
#define SWAMN_WIFI_PASSWORD "YOUR_HOME_PASSWORD"
#endif

#define SWAMN_MOTOR_HOSTNAME "swamn-motor"
#define SWAMN_NET_HOSTNAME "swamn-net"
#define SWAMN_GPS_HOSTNAME "swamn-gps"
#define SWAMN_CAMERA_HOSTNAME "swamn-camera"

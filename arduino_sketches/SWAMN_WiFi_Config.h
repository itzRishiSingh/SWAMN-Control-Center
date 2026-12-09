#pragma once

// SWAMN network profile — change ONE line before uploading all boards.
//   1 = FIELD: connect to mast-mounted SWAMN_AP_ESP32 (SSID SWAMN_NET, 192.168.4.x)
//   0 = HOME:  connect to your indoor Wi-Fi router for bench testing
#ifndef SWAMN_USE_FIELD_NETWORK
#define SWAMN_USE_FIELD_NETWORK 1
#endif

#if SWAMN_USE_FIELD_NETWORK
#define SWAMN_WIFI_SSID     "SWAMN_NET"
#define SWAMN_WIFI_PASSWORD "swamn1234"
#else
#define SWAMN_WIFI_SSID     "YOUR_HOME_SSID"
#define SWAMN_WIFI_PASSWORD "YOUR_HOME_PASSWORD"
#endif

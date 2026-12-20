// Copy these settings locally. Do not commit real credentials.
#pragma once
#define WIFI_SSID      "your-ssid"
#define WIFI_PASS      "your-password"
#define HOSTNAME       "loopctl"
#define WIFI_TX_POWER  WIFI_POWER_8_5dBm  // DevKitC-32UE external antenna; increase only as required
#define WIFI_SLEEP     false
#define SCAN_ON_BOOT   0
#define WIFI_FORCE_RECONNECT_MS 60000UL  // forced reconnect only after 60 s continuously offline

// Fail closed: an empty token permits status reads but never mode writes.
// Set a unique random token of at least 24 characters; use X-Token header.
#ifndef API_TOKEN
#define API_TOKEN      ""
#endif
#define ENABLE_OTA     0
#define OTA_PASSWORD   "" // If enabling OTA, set a distinct strong password.

// ESP32-DevKitC-32UE only; GPIO mappings correspond to PCB v3.1.
#define PIN_AB         19
#define PIN_B          18
#define PIN_A          17
#define PIN_VERT       16
#define PIN_REMOTE     23   // J6: LOW only when physical selector is REMOTE
#define PIN_STATUS     21   // J7: panel LED through external 1k series resistor
#define DEFAULT_MODE   "A"
#define COOLDOWN_MS    2000UL
#define BREAK_MS       30UL
#define REMOTE_DEBOUNCE_MS 50UL

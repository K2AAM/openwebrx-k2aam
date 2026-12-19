// loopctl configuration - edit this file, then upload loopctl.ino.

#pragma once

// ---- Wi-Fi ----------------------------------------------------------------
// Must be a 2.4 GHz network (every ESP32 is 2.4 GHz only). WPA2 is safest.
#define WIFI_SSID      "your-ssid"
#define WIFI_PASS      "your-password"
#define HOSTNAME       "loopctl"        // reachable as http://loopctl.local

// Transmit power. 19.5 dBm (full) suits the ESP32-DevKitC-32UE on the v2/v3
// PCBs with an external antenna. On the old ESP32-C3 SuperMini, whose ceramic
// antenna is badly matched on many batches, full power gets it dropped by the
// AP (reason 34 / 204): use WIFI_POWER_8_5dBm there and raise it a step at a time.
// Options: WIFI_POWER_2dBm, WIFI_POWER_5dBm, WIFI_POWER_8_5dBm, WIFI_POWER_11dBm,
//          WIFI_POWER_13dBm, WIFI_POWER_15dBm, WIFI_POWER_17dBm, WIFI_POWER_19_5dBm
#define WIFI_TX_POWER  WIFI_POWER_19_5dBm

// Print a scan of visible networks at boot (handy while setting up; adds ~2 s).
#define SCAN_ON_BOOT   1

// ---- API token -------------------------------------------------------------
// Leave empty ("") to accept any caller on the LAN. If set, every POST must
// carry it as  X-Token: <token>  header or  ?token=<token>  query parameter.
// GET /mode is always open (it only reports state).
#define API_TOKEN      ""

// ---- Optional over-the-air updates (ArduinoOTA) --------------------------
#define ENABLE_OTA     1
#define OTA_PASSWORD   "loopctl"

// ---- GPIO map: matches the loopctl v2 and v3 PCBs (ESP32-DevKitC socket).
// Consecutive pins on the DevKitC's J3 row: IO19, IO18, (IO5 skipped: a
// strapping pin), IO17, IO16. If you hand-wire another ESP32 board, use any
// free output pins and change the numbers here. Avoid the strapping pins
// (0, 2, 5, 12, 15), the flash pins (6-11) and the input-only pins (34-39).
#define PIN_AB         19   // -> J102 pin 1  crossed-parallel A+B
#define PIN_B          18   // -> J102 pin 2  loop B
#define PIN_A          17   // -> J102 pin 3  loop A
#define PIN_VERT       16   // -> J102 pin 4  vert (dipole)

// Arduino IDE / arduino-cli: board "ESP32 Dev Module" (esp32:esp32:esp32).

// Outputs are active-HIGH (GPIO sources current into the opto LED).
// Set to 0 if you wire the optos to be sunk instead.
#define OUT_ACTIVE_HIGH 1

// Mode restored at power-up if nothing is stored yet.
#define DEFAULT_MODE   "A"

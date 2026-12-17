// loopctl configuration - edit this file, then upload loopctl.ino.

#pragma once

// ---- Wi-Fi ----------------------------------------------------------------
// Must be a 2.4 GHz network (every ESP32 is 2.4 GHz only). WPA2 is safest.
#define WIFI_SSID      "your-ssid"
#define WIFI_PASS      "your-password"
#define HOSTNAME       "loopctl"        // reachable as http://loopctl.local

// Radio settings for the ESP32-C3 SuperMini. Its ceramic antenna is badly
// matched on many batches: at full power the AP drops it (reason 34 / 204).
// 8.5 dBm is the setting that stays connected on most boards; 11 and 13 may
// work on yours - raise it one step at a time and watch the serial monitor.
// Options: WIFI_POWER_2dBm, WIFI_POWER_5dBm, WIFI_POWER_8_5dBm, WIFI_POWER_11dBm,
//          WIFI_POWER_13dBm, WIFI_POWER_15dBm, WIFI_POWER_17dBm, WIFI_POWER_19_5dBm
#define WIFI_TX_POWER  WIFI_POWER_8_5dBm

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

// ---- GPIO map: matches the loopctl PCB (ESP32-C3 SuperMini socket).
// Edge row of the SuperMini, USB end first: 5V GND 3V3 IO4 IO3 IO2 IO1 IO0.
// If your module's pinout differs, change the numbers here - the board's
// silkscreen tells you which physical pin feeds which channel.
// (On a C3 avoid 2, 8, 9: strapping pins.)
#define PIN_AB         4    // -> J102 pin 1  crossed-parallel A+B
#define PIN_B          3    // -> J102 pin 2  loop B
#define PIN_A          1    // -> J102 pin 3  loop A
#define PIN_VERT       0    // -> J102 pin 4  vert (dipole)

// Arduino IDE: board "ESP32C3 Dev Module", USB CDC On Boot = Enabled
// (so Serial prints over the USB-C port), Flash Mode = DIO if uploads fail.

// Outputs are active-HIGH (GPIO sources current into the opto LED).
// Set to 0 if you wire the optos to be sunk instead.
#define OUT_ACTIVE_HIGH 1

// Mode restored at power-up if nothing is stored yet.
#define DEFAULT_MODE   "A"

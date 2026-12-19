/*
 * loopctl - Wi-Fi mode controller for the LZ1AQ AAA-1C control board.
 *
 * Replaces the three toggle switches on J102 with four opto-isolated
 * open-collector outputs driven by an ESP32, and exposes a tiny HTTP API
 * that the OpenWebRX+ k2aam_loop plugin (or anything else) can call.
 *
 *   GET  /mode                 -> {"mode":"A","modes":["vert","A","B","AB"],...}
 *   POST /mode?set=A           -> same, after switching   (token if configured)
 *   POST /mode  {"mode":"AB"}  -> JSON body form of the same
 *   GET  /                     -> minimal HTML page with four buttons
 *   GET  /health               -> {"ok":true,...}
 *
 * Exactly one J102 line is ever pulled low; switching passes through "all
 * off" for a few ms so two relays on the amplifier never see both commands.
 * The last mode is stored in NVS and restored after a power cycle.
 *
 * Board: ESP32 Dev Module (Arduino core 2.x or 3.x). Libraries used are all
 * part of the core: WiFi, WebServer, ESPmDNS, Preferences, ArduinoOTA.
 */

#include "config.h"
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#if ENABLE_OTA
#include <ArduinoOTA.h>
#endif

static const char* FW_VERSION = "1.1";

struct Mode { const char* name; int pin; const char* label; };
static const Mode MODES[] = {
  { "vert", PIN_VERT, "Vert" },
  { "A",    PIN_A,    "Loop A" },
  { "B",    PIN_B,    "Loop B" },
  { "AB",   PIN_AB,   "A+B" },
};
static const int N_MODES = sizeof(MODES) / sizeof(MODES[0]);

WebServer server(80);
Preferences prefs;
String currentMode = "off";
unsigned long lastChangeMs = 0;
unsigned long changeCount = 0;

// ---------------------------------------------------------------------------
// Output control
// ---------------------------------------------------------------------------
static void writeOut(int pin, bool on) {
  digitalWrite(pin, (on ^ !OUT_ACTIVE_HIGH) ? HIGH : LOW);
}

static int modeIndex(const String& name) {
  for (int i = 0; i < N_MODES; i++) if (name.equalsIgnoreCase(MODES[i].name)) return i;
  return -1;
}

static void allOff() {
  for (int i = 0; i < N_MODES; i++) writeOut(MODES[i].pin, false);
}

// Returns false if the name is unknown. "off" releases every line
// (the control board then sits in whatever its no-input default is).
static bool applyMode(const String& name, bool persist) {
  int idx = modeIndex(name);
  if (idx < 0 && !name.equalsIgnoreCase("off")) return false;
  allOff();
  delay(15);                       // break-before-make for the amp relays
  if (idx >= 0) writeOut(MODES[idx].pin, true);
  currentMode = idx >= 0 ? MODES[idx].name : "off";
  lastChangeMs = millis();
  changeCount++;
  if (persist) { prefs.putString("mode", currentMode); }
  Serial.printf("[loopctl] mode -> %s\n", currentMode.c_str());
  return true;
}

// ---------------------------------------------------------------------------
// HTTP helpers
// ---------------------------------------------------------------------------
static void cors() {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  server.sendHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
  server.sendHeader("Access-Control-Allow-Headers", "Content-Type, X-Token");
  server.sendHeader("Cache-Control", "no-store");
}

static String stateJson(const char* error = nullptr) {
  String s = "{\"mode\":\"" + currentMode + "\",\"modes\":[";
  for (int i = 0; i < N_MODES; i++) {
    if (i) s += ",";
    s += "{\"value\":\""; s += MODES[i].name; s += "\",\"label\":\""; s += MODES[i].label; s += "\"}";
  }
  s += "],\"last_change_s\":" + String((millis() - lastChangeMs) / 1000UL);
  s += ",\"changes\":" + String(changeCount);
  s += ",\"uptime_s\":" + String(millis() / 1000UL);
  s += ",\"rssi\":" + String(WiFi.RSSI());
  s += ",\"ip\":\"" + WiFi.localIP().toString() + "\"";
  s += ",\"fw\":\"" + String(FW_VERSION) + "\"";
  s += ",\"token_required\":" + String(strlen(API_TOKEN) ? "true" : "false");
  if (error) { s += ",\"error\":\""; s += error; s += "\""; }
  s += "}";
  return s;
}

static bool tokenOk() {
  if (!strlen(API_TOKEN)) return true;
  if (server.hasHeader("X-Token") && server.header("X-Token") == API_TOKEN) return true;
  if (server.hasArg("token") && server.arg("token") == API_TOKEN) return true;
  return false;
}

// Pull "mode" out of ?set=, ?mode=, or a JSON body {"mode":"..."} without a JSON library.
static String requestedMode() {
  if (server.hasArg("set"))  return server.arg("set");
  if (server.hasArg("mode")) return server.arg("mode");
  if (server.hasArg("plain")) {
    String body = server.arg("plain");
    int k = body.indexOf("\"mode\"");
    if (k >= 0) {
      int q1 = body.indexOf('"', body.indexOf(':', k) + 1);
      int q2 = body.indexOf('"', q1 + 1);
      if (q1 > 0 && q2 > q1) return body.substring(q1 + 1, q2);
    }
  }
  return "";
}

static void handleGetMode() { cors(); server.send(200, "application/json", stateJson()); }

static void handleSetMode() {
  cors();
  if (!tokenOk()) { server.send(401, "application/json", stateJson("token required")); return; }
  String want = requestedMode();
  if (!want.length()) { server.send(400, "application/json", stateJson("missing mode")); return; }
  if (!applyMode(want, true)) { server.send(400, "application/json", stateJson("unknown mode")); return; }
  server.send(200, "application/json", stateJson());
}

static void handleOptions() { cors(); server.send(204); }

static void handleHealth() {
  cors();
  server.send(200, "application/json",
    "{\"ok\":true,\"fw\":\"" + String(FW_VERSION) + "\",\"uptime_s\":" + String(millis() / 1000UL) + "}");
}

static void handleRoot() {
  cors();
  String h = F("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"
    "<title>loopctl</title><style>body{font:16px system-ui;background:#1d2227;color:#eee;margin:2em}"
    "button{font:inherit;padding:14px 18px;margin:4px;border-radius:6px;border:1px solid #777;"
    "background:#363d45;color:#fff;min-width:110px}button.on{background:#246747;border-color:#76dba7}"
    "#s{opacity:.8;font-size:13px;margin-top:1em}</style><h2>LZ1AQ loop mode</h2><div id=b></div><div id=s></div>"
    "<script>const T=new URLSearchParams(location.search).get('token')||'';"
    "async function r(){const j=await(await fetch('/mode')).json();"
    "b.innerHTML=j.modes.map(m=>`<button class='${m.value==j.mode?'on':''}' onclick=\"s('${m.value}')\">${m.label}</button>`).join('');"
    "s.textContent=`mode ${j.mode} · rssi ${j.rssi} dBm · up ${j.uptime_s}s · fw ${j.fw}`}"
    "async function s(m){await fetch('/mode?set='+m+(T?'&token='+T:''),{method:'POST'});r()}"
    "r();setInterval(r,3000)</script>");
  server.send(200, "text/html", h);
}

// ---------------------------------------------------------------------------
// Wi-Fi
// ---------------------------------------------------------------------------
static void onWifiEvent(WiFiEvent_t event, WiFiEventInfo_t info) {
  if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED)
    Serial.printf("[loopctl] disconnected, reason %d\n", info.wifi_sta_disconnected.reason);
  else if (event == ARDUINO_EVENT_WIFI_STA_GOT_IP)
    Serial.printf("[loopctl] connected: %s  rssi %d dBm  http://%s.local/\n",
                  WiFi.localIP().toString().c_str(), WiFi.RSSI(), HOSTNAME);
}

static void startMdns() {
  MDNS.end();
  if (MDNS.begin(HOSTNAME)) MDNS.addService("http", "tcp", 80);
}

static void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(HOSTNAME);
  WiFi.setAutoReconnect(true);
  WiFi.setSleep(false);              // no modem power-save: some APs drop dozing clients (reason 34)
  WiFi.setTxPower(WIFI_TX_POWER);    // see config.h (full power on a DevKitC)
  WiFi.onEvent(onWifiEvent);
#if SCAN_ON_BOOT
  Serial.println("[loopctl] scanning...");
  int n = WiFi.scanNetworks();
  for (int i = 0; i < n; i++)
    Serial.printf("  %-24s ch%2d  %4d dBm  enc %d\n", WiFi.SSID(i).c_str(), WiFi.channel(i), WiFi.RSSI(i), (int)WiFi.encryptionType(i));
  WiFi.scanDelete();
#endif
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.printf("[loopctl] connecting to %s", WIFI_SSID);
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 20000) { delay(250); Serial.print('.'); }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) startMdns();
  else Serial.printf("[loopctl] not connected yet (status %d); will keep trying\n", (int)WiFi.status());
}

void setup() {
  Serial.begin(115200);
  delay(100);
  for (int i = 0; i < N_MODES; i++) { pinMode(MODES[i].pin, OUTPUT); writeOut(MODES[i].pin, false); }

  prefs.begin("loopctl", false);
  String saved = prefs.getString("mode", DEFAULT_MODE);
  applyMode(saved, false);          // restore last mode before the network is up

  connectWifi();

  const char* hdrs[] = { "X-Token" };
  server.collectHeaders(hdrs, 1);
  server.on("/",       HTTP_GET,     handleRoot);
  server.on("/mode",   HTTP_GET,     handleGetMode);
  server.on("/mode",   HTTP_POST,    handleSetMode);
  server.on("/mode",   HTTP_OPTIONS, handleOptions);
  server.on("/health", HTTP_GET,     handleHealth);
  server.onNotFound([]() { cors(); server.send(404, "application/json", "{\"error\":\"not found\"}"); });
  server.begin();

#if ENABLE_OTA
  ArduinoOTA.setHostname(HOSTNAME);
  ArduinoOTA.setPassword(OTA_PASSWORD);
  ArduinoOTA.begin();
#endif
}

void loop() {
  server.handleClient();
#if ENABLE_OTA
  ArduinoOTA.handle();
#endif
  static bool wasUp = false;
  static unsigned long downSince = 0;
  bool up = WiFi.status() == WL_CONNECTED;
  if (up) {
    if (!wasUp) startMdns();         // back online: re-register loopctl.local
    downSince = 0;
  } else {
    if (!downSince) downSince = millis();
    else if (millis() - downSince > 20000) {   // auto-reconnect is stuck: start over
      Serial.println("[loopctl] forcing reconnect");
      WiFi.disconnect(true);
      delay(200);
      WiFi.begin(WIFI_SSID, WIFI_PASS);
      downSince = millis();
    }
  }
  wasUp = up;
  delay(2);
}

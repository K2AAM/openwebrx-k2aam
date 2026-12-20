/* LoopCTL v3.1 — LZ1AQ AAA-1C.
 * Remote PhotoMOS output common is gated by the independent physical
 * selector pole; GPIO23 senses REMOTE on its other, isolated pole.
 * No RF or control-line feedback is claimed: selected mode is commanded.
 * Board: ESP32 Dev Module (original ESP32, DevKitC-32UE).
 */
#include "config.h"
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <esp_system.h>
#if ENABLE_OTA
#include <ArduinoOTA.h>
#endif
static const char* FW_VERSION = "1.2.1";
struct Mode { const char* name; uint8_t pin; const char* label; };
static const Mode MODES[] = {
  {"vert", PIN_VERT, "Vert"}, {"A", PIN_A, "Loop A"},
  {"B", PIN_B, "Loop B"}, {"AB", PIN_AB, "A+B"}
};
static const int N_MODES = sizeof(MODES)/sizeof(MODES[0]);
WebServer server(80);
Preferences prefs;
String currentMode = DEFAULT_MODE;
bool remoteEnabled = false, senseTiming = false, prefsReady = false, nvsOK = false;
bool otaStarted = false;
unsigned long sinceLow = 0, lastChangeMs = 0, changeCount = 0, reconnectCount = 0;
bool hasChanged = false;

static int modeIndex(const String& name) {
  for (int i=0;i<N_MODES;i++) if (name.equalsIgnoreCase(MODES[i].name)) return i;
  return -1;
}
static void allOff() {
  for (int i=0;i<N_MODES;i++) digitalWrite(MODES[i].pin, LOW);
}
// Raw high always disables immediately. Enable only after a stable low.
static void serviceSelector() {
  if (digitalRead(PIN_REMOTE) != LOW) {
    allOff(); remoteEnabled = false; senseTiming = false; return;
  }
  if (remoteEnabled) return;
  if (!senseTiming) { sinceLow = millis(); senseTiming = true; return; }
  if (millis()-sinceLow < REMOTE_DEBOUNCE_MS) return;
  allOff();
  int idx = modeIndex(currentMode);
  if (idx >= 0 && digitalRead(PIN_REMOTE) == LOW) {
    digitalWrite(MODES[idx].pin, HIGH);
    remoteEnabled = true;
  }
}
static bool changeTo(int idx) {
  serviceSelector();
  if (!remoteEnabled || digitalRead(PIN_REMOTE) != LOW) return false;
  if (currentMode == MODES[idx].name) return true;  // no break or NVS write
  allOff();
  unsigned long t = millis();
  while (millis()-t < BREAK_MS) {
    if (digitalRead(PIN_REMOTE) != LOW) {
      serviceSelector(); return false;
    }
    delay(1);
  }
  if (digitalRead(PIN_REMOTE) != LOW) { serviceSelector(); return false; }
  digitalWrite(MODES[idx].pin, HIGH);
  currentMode = MODES[idx].name;
  lastChangeMs = millis(); changeCount++; hasChanged = true;
  nvsOK = prefsReady && prefs.putString("mode", currentMode) > 0;
  Serial.printf("[loopctl] commanded mode -> %s; saved=%d\n", currentMode.c_str(), nvsOK);
  return true;
}
static void noStore() { server.sendHeader("Cache-Control", "no-store"); }
static String stateJson(const char* error=nullptr) {
  serviceSelector();
  String s = "{\"mode\":\"" + currentMode + "\",\"remote\":" + String(remoteEnabled ? "true":"false");
  s += ",\"mode_verified\":false,\"modes\":[";
  for (int i=0;i<N_MODES;i++) {
    if (i) s += ",";
    s += "{\"value\":\""; s += MODES[i].name; s += "\",\"label\":\""; s += MODES[i].label; s += "\"}";
  }
  s += "],\"changes\":" + String(changeCount);
  s += ",\"last_change_s\":" + (hasChanged ? String((millis()-lastChangeMs)/1000UL):String("null"));
  s += ",\"uptime_s\":" + String(millis()/1000UL);
  s += ",\"rssi\":" + String(WiFi.RSSI());
  s += ",\"free_heap\":" + String(ESP.getFreeHeap());
  s += ",\"reset_reason\":" + String((int)esp_reset_reason());
  s += ",\"reconnects\":" + String(reconnectCount);
  s += ",\"nvs_ok\":" + String(nvsOK ? "true":"false");
  s += ",\"fw\":\"" + String(FW_VERSION) + "\"";
  s += ",\"write_configured\":" + String(strlen(API_TOKEN)>=24 ? "true":"false");
  if (error) { s += ",\"error\":\""; s += error; s += "\""; }
  s += "}";
  return s;
}
static bool tokenOk() {
  if (strlen(API_TOKEN)<24 || !server.hasHeader("X-Token")) return false;
  String t=server.header("X-Token");
  if (t.length()!=strlen(API_TOKEN)) return false;
  unsigned char diff=0;
  for (size_t i=0;i<t.length();i++) diff |= (unsigned char)(t[i]^API_TOKEN[i]);
  return diff==0;
}
static void reply(int code, const char* error=nullptr) {
  noStore(); server.send(code,"application/json",stateJson(error));
}
static void handleSet() {
  serviceSelector();
  if (!tokenOk()) { reply(401,"valid X-Token required"); return; }
  if (!remoteEnabled) { reply(409,"physical LOCAL override"); return; }
  // Form/query set only, never accept tokens in URL. Server uses set=.
  int idx = modeIndex(server.arg("set"));
  if (idx<0) { reply(400,"unknown or missing mode"); return; }
  if (currentMode == MODES[idx].name) { reply(200); return; }
  if (hasChanged && millis()-lastChangeMs<COOLDOWN_MS) {
    reply(429,"controller cooldown active"); return;
  }
  if (!changeTo(idx)) { reply(409,"physical LOCAL override"); return; }
  reply(200);
}
static void handleRoot() {
  noStore();
  server.send(200,"text/html",R"HTML(<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">
<title>LoopCTL</title><style>body{font:16px system-ui;max-width:36em;margin:2em;color:#eee;background:#20252a}button,input{font:inherit;padding:.7em;margin:.25em}pre{white-space:pre-wrap}</style>
<h2>LoopCTL v3.1</h2><label>API token <input id="token" type="password" autocomplete="off"></label>
<div id="buttons"></div><p id="msg" role="status"></p><pre id="status"></pre>
<script>
const b=document.getElementById('buttons'), m=document.getElementById('msg'), st=document.getElementById('status'), tok=document.getElementById('token');
async function refresh(){try{const r=await fetch('/mode',{cache:'no-store'}), j=await r.json();
 st.textContent=JSON.stringify(j,null,2); b.replaceChildren(); j.modes.forEach(x=>{const el=document.createElement('button');el.textContent=x.label;el.disabled=!j.remote||!j.write_configured;
 el.setAttribute('aria-pressed',String(j.remote&&j.mode===x.value));el.onclick=async()=>{try{const r=await fetch('/mode?set='+encodeURIComponent(x.value),{method:'POST',headers:{'X-Token':tok.value}});const j=await r.json();m.textContent=r.ok?'Command accepted':j.error||'Failed';await refresh()}catch(e){m.textContent='Controller unavailable'}};b.append(el)});}
 catch(e){b.replaceChildren();st.textContent='Controller unavailable'}}refresh();setInterval(refresh,3000);
</script>)HTML");
}
static void startServices() {
  MDNS.end(); if (MDNS.begin(HOSTNAME)) MDNS.addService("http","tcp",80);
#if ENABLE_OTA
  if (!otaStarted && strlen(OTA_PASSWORD)>=16 && strcmp(OTA_PASSWORD,API_TOKEN)!=0 && strlen(API_TOKEN)>=24) {
    ArduinoOTA.setHostname(HOSTNAME); ArduinoOTA.setPassword(OTA_PASSWORD); ArduinoOTA.begin(); otaStarted=true;
  }
#endif
}
void setup() {
  for (int i=0;i<N_MODES;i++) { digitalWrite(MODES[i].pin,LOW); pinMode(MODES[i].pin,OUTPUT); }
  pinMode(PIN_REMOTE,INPUT_PULLUP); pinMode(PIN_STATUS,OUTPUT); allOff();
  Serial.begin(115200);
  prefsReady=prefs.begin("loopctl",false); nvsOK=prefsReady;
  String saved=prefsReady ? prefs.getString("mode",DEFAULT_MODE):String(DEFAULT_MODE);
  int idx=modeIndex(saved);
  if (idx<0) { idx=modeIndex(DEFAULT_MODE); nvsOK=false; }
  if (idx<0) idx=1;
  currentMode=MODES[idx].name;
  serviceSelector();
  WiFi.mode(WIFI_STA); WiFi.setHostname(HOSTNAME); WiFi.setAutoReconnect(true);
  WiFi.setSleep(WIFI_SLEEP); WiFi.setTxPower(WIFI_TX_POWER);
#if SCAN_ON_BOOT
  WiFi.scanNetworks(true);  // optional async scan
#endif
  WiFi.begin(WIFI_SSID,WIFI_PASS);
  const char* hdrs[]={"X-Token"}; server.collectHeaders(hdrs,1);
  server.on("/",HTTP_GET,handleRoot);
  server.on("/mode",HTTP_GET,[](){reply(200);});
  server.on("/health",HTTP_GET,[](){reply(200);});
  server.on("/mode",HTTP_POST,handleSet);
  server.onNotFound([](){noStore();server.send(404,"application/json","{\"error\":\"not found\"}");});
  server.begin();
}
void loop() {
  serviceSelector();
  static bool wasUp=false, everUp=false;
  static unsigned long lastAttempt=0;
  bool up=WiFi.status()==WL_CONNECTED;
  if (up && !wasUp) {
    if (everUp) reconnectCount++;
    everUp=true;
    WiFi.setTxPower(WIFI_TX_POWER);  // re-apply after association; some cores reset it in begin()
    startServices();
    lastAttempt=millis();
  }
  // Let the core's auto-reconnect work; force a reconnect only after a long outage.
  if (up) lastAttempt=millis();
  else if (millis()-lastAttempt>=WIFI_FORCE_RECONNECT_MS) { lastAttempt=millis(); WiFi.reconnect(); }
  wasUp=up;
  // Double short pulse in LOCAL/center-off (powered but not remote),
  // steady in REMOTE+connected, slow blink in REMOTE+offline; off when unpowered.
  unsigned long phase=millis()%2000UL;
  bool statusOn=remoteEnabled ? (up || (millis()/500UL)%2) : (phase<100UL || (phase>=220UL && phase<320UL));
  digitalWrite(PIN_STATUS,statusOn ? HIGH : LOW);
  server.handleClient();
#if ENABLE_OTA
  if (otaStarted && up) ArduinoOTA.handle();
#endif
  serviceSelector(); delay(2);
}

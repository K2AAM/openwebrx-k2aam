// Minimal host-only stubs. Not an ESP32 core or electrical simulation.
#pragma once
#include <string>
#include <map>
#include <array>
#include <functional>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <cctype>
#include <stdexcept>
using std::size_t;
class String : public std::string {
public:
 using std::string::string;
 String()=default;
 String(const std::string& s):std::string(s){}
 String(int v):std::string(std::to_string(v)){}
 String(unsigned long v):std::string(std::to_string(v)){}
 String(unsigned int v):std::string(std::to_string(v)){}
 bool equalsIgnoreCase(const char* s)const{std::string a=*this,b=s;auto lower=[](unsigned char c){return std::tolower(c);};std::transform(a.begin(),a.end(),a.begin(),lower);std::transform(b.begin(),b.end(),b.begin(),lower);return a==b;}
};
constexpr int LOW=0,HIGH=1,OUTPUT=1,INPUT_PULLUP=2,WIFI_STA=1,WIFI_POWER_8_5dBm=8,WL_CONNECTED=3;
inline std::array<int,40> gpio{}; inline unsigned long clock_ms=0; inline std::map<int,int> highWrites;
inline std::function<void()> delayHook;
inline unsigned long millis(){return clock_ms;}
inline void delay(unsigned long ms){clock_ms+=ms;if(delayHook)delayHook();}
inline void pinMode(int pin,int mode){if(mode==INPUT_PULLUP)gpio[pin]=HIGH;}
inline void digitalWrite(int pin,int val){gpio[pin]=val;if(val==HIGH)highWrites[pin]++;}
inline int digitalRead(int pin){return gpio[pin];}
struct SerialMock{void begin(int){}template<typename...T>void printf(const char*,T...){}};
inline SerialMock Serial;
struct ESPMock{unsigned int getFreeHeap(){return 65535;}};inline ESPMock ESP;
inline int esp_reset_reason(){return 1;}
struct WiFiMock{void mode(int){}void setHostname(const char*){}void setAutoReconnect(bool){}void setSleep(bool){}void setTxPower(int){}void begin(const char*,const char*){}void reconnect(){}int status(){return WL_CONNECTED;}int RSSI(){return -55;}void scanNetworks(bool){}};
inline WiFiMock WiFi;
struct MDNSMock{void end(){}bool begin(const char*){return true;}void addService(const char*,const char*,int){}};
inline MDNSMock MDNS;
class Preferences{public: int writes=0; String stored="A";bool fail=false;bool begin(const char*,bool){return !fail;}String getString(const char*,const char* d){return stored.empty()?String(d):stored;}size_t putString(const char*,const String& s){if(fail)return 0;stored=s;writes++;return s.length();}};
enum HTTPMethod{HTTP_GET,HTTP_POST,HTTP_OPTIONS};
class WebServer{public:std::map<std::string,String> args,headers;int statusCode=0;String body;
 explicit WebServer(int){}void sendHeader(const char*,const char*){}void send(int status,const char*,const String& content){statusCode=status;body=content;}
 bool hasHeader(const char* h){return headers.count(h)>0;}String header(const char* h){return headers[h];}String arg(const char* a){return args[a];}
 void collectHeaders(const char**,int){}template<class F>void on(const char*,HTTPMethod,F){}template<class F>void onNotFound(F){}void begin(){}void handleClient(){}
};

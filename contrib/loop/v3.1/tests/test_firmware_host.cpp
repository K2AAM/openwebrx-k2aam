// Host smoke test for the actual sketch using deliberately limited fake Arduino I/O.
// Not a build against Espressif or a substitute for hardware/Arduino-core testing.
#define API_TOKEN "a-test-token-at-least-24-chars"
#include "../firmware/loopctl/loopctl.ino"
#include <cassert>
#include <iostream>
static int asserted(){int n=0;for(const auto &m:MODES)n+=digitalRead(m.pin)==HIGH;return n;}
void post(const char* mode,const char* token=API_TOKEN){server.args["set"]=mode;server.headers["X-Token"]=token;handleSet();}
int main(){
 setup();
 assert(!remoteEnabled && asserted()==0);
 gpio[PIN_REMOTE]=LOW;serviceSelector();delay(REMOTE_DEBOUNCE_MS-1);serviceSelector();
 assert(!remoteEnabled && asserted()==0);delay(1);serviceSelector();
 assert(remoteEnabled && asserted()==1 && digitalRead(PIN_A)==HIGH);
 auto writes=prefs.writes;auto count=changeCount;auto hw=highWrites[PIN_A];
 post("A");assert(server.statusCode==200 && prefs.writes==writes && changeCount==count && highWrites[PIN_A]==hw);
 post("B","bad");assert(server.statusCode==401 && currentMode=="A" && asserted()==1);
 post("B");assert(server.statusCode==200 && currentMode=="B" && prefs.writes==writes+1 && asserted()==1);
 post("AB");assert(server.statusCode==429 && currentMode=="B" && asserted()==1);
 gpio[PIN_REMOTE]=HIGH;serviceSelector();assert(!remoteEnabled && asserted()==0);
 post("vert");assert(server.statusCode==409 && asserted()==0);
 gpio[PIN_REMOTE]=LOW;serviceSelector();delay(REMOTE_DEBOUNCE_MS);serviceSelector();
 assert(remoteEnabled && digitalRead(PIN_B)==HIGH && asserted()==1);
 delay(COOLDOWN_MS);
 // Change the physical selector during the actual break delay.
 delayHook=[](){gpio[PIN_REMOTE]=HIGH;};
 post("AB");delayHook=nullptr;
 assert(server.statusCode==409 && asserted()==0 && currentMode=="B");
 gpio[PIN_REMOTE]=LOW;serviceSelector();delay(REMOTE_DEBOUNCE_MS);serviceSelector();
 assert(asserted()==1 && digitalRead(PIN_B)==HIGH);
 prefs.fail=true;delay(COOLDOWN_MS);post("vert");
 assert(server.statusCode==200 && currentMode=="vert" && !nvsOK && asserted()==1);
 assert(stateJson().find("\"nvs_ok\":false")!=std::string::npos);
 std::cout<<"PASS: boot local, remote debounce/restore, no-op, auth, valid change, cooldown, local rejection, physical interruption during break, NVS failure reporting\n";
}

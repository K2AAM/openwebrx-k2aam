# K2AAM LoopCTL v3.1.3 — prototype review release

A Wi-Fi controlled, galvanically isolated mode interface for the LZ1AQ AAA-1C receiving loop. Preserve all three original mode switches, and select physical LOCAL or remote control from OpenWebRX+. This revision is separate from v3.0; do not mix v3.0 wiring, BOM, firmware or enclosure with this PCB.

**Status: design checks passed; not yet built, RF-tested, or fabrication-approved.** All hardware fits require verification. No display is fitted or provisioned; front-panel status LED and web diagnostics provide feedback without adding another potential noise source.

## v3.1.3 changes
Merges the two v3.1.2 branches into one release:
- From the v3.1.2 published to GitHub: firmware 1.2.1 (Wi-Fi TX power re-applied after each association; forced `WiFi.reconnect()` only after 60 s continuously offline, `WIFI_FORCE_RECONNECT_MS`) and bring-up step 1.5, the floating-common check.
- From the v3.1.2 lid-label package: new lid lettering and the consolidated, audited BOM workbook (below).
- PCB, schematic and electrical design remain v3.1.1.

## Lid engraving and consolidated BOM (from the v3.1.2 lid-label package)
- Main lid marking changed to two centered engraved lines: "LZ1AQ Loop Controller" above "K2AAM". All mounting geometry, openings, switch/indicator labels and 0.6 mm engraving depth are unchanged.
- Main lid STL and editable enclosure source changed; consolidated and audited the purchase BOM. Use the v3.1.2 lid in this package with the existing base, service cover and coupon. The PCB and electronics remain v3.1.1 (firmware is 1.2.1, see above); original fit-check and electrical reports remain applicable. Use the new consolidated BOM.
- Physical printing, fit and finish are still pending. No manufacture authorization.

## v3.1.1 mechanical corrections
- J5 moved two 2.54 mm pitches left (5.08 mm); J5-2/J4-7 pin centers are now 7.62 mm apart.
- TP3 moved to x12, y6 mm, outside the installed DevKitC outline. J7 moved down 9 mm to y34.5, clear of the nominal board and reserved USB service-cable corridor.
- Mating housing and USB planning envelopes are on the non-fabrication User.Drawings layer and in the 1:1 fit-check PDF. Actual dry fit is still required.
- Added three MTA-02 mating housings and six additional matching crimp terminals to the DigiKey accessories list.
- PCB outline, all pin numbers/nets, firmware, schematic circuit and enclosure geometry are unchanged from v3.1. Reuse the supplied compatible base, cover, and coupon STLs; the v3.1.2 main lid is the lettering-only update.

## What's new (v3.1 baseline)
- TMR 3-1211, 5V 600mA converter, vendor-specified TMR3 input filter (18uH/2.2uF) + output LC/bulk decoupling.
- Four AQY212EH PhotoMOS relays instead of PC817, 47k GPIO pulldowns, independent switched contact return.
- Isolated ground pours on both PCB layers; 2mm nominal zone separation/clear strip and no zone under converter body.
- JP1 RUN/USB service jumper; extra 220uF on converter side; supply test pads; GPIO23 physical selector sense and GPIO21 status LED.
- 84 x 74mm 2-layer board, same mounting footprint and pin mapping except added connectors and service jumper.
- Native KiCad schematic, local schematic and footprint libraries, filled PCB, PDF schematic, Gerber/drill review exports.
- Enlarged 44mm-high enclosure, original three switches plus center-off LOCAL/REMOTE selector, Adafruit 4056 USB-C panel opening, service access hatch, separate status LED, heat-set insert pilot holes, light-pipe openings, cable-tie retention points and fit coupon.
- Firmware v1.2 (now 1.2.1), idempotent commands, hardware break-before-make, physical override sensing, validated restart mode, device-level 2s minimum cooldown, NVS status, uptime/heap/reset/reconnect diagnostics, write API fail-closed until a token is configured, optional password-protected OTA off by default.
- Server proxy and plugin: administrator lock, local/remote status, stale-state handling, per-controller cache identity, per-SDR visibility, request acknowledgements, key-protected default access. 19 tests use a fake controller.

## Files
- `pcb/loopctl.kicad_pro`: open with KiCad 10; `loopctl.kicad_pcb` and `loopctl.kicad_sch` are matched. Both symbol and footprint library tables use project-relative paths.
- `pcb/loopctl_schematic.pdf` and `pcb/loopctl_pcb_preview.png`: inspection drawings. PCB preview is a trace/pad visualization generated before zone fill; orange dashed outlines are mechanical planning envelopes; use KiCad to inspect the final filled board.
- `pcb/LoopCTL_v3.1.1_1to1_Fit_Check.pdf`: actual-size US Letter component placement and harness dry-fit template (print 100%, measure 50 mm bar).
- `docs/MECHANICAL_REVIEW.md`: dimensions, assumptions and fit procedure.
- `pcb/fabrication_review_only/`: copper, soldermask, silk, board outline and PTH/NPTH drill exports. Do not send for fabrication until footprint/body/orientation and harness review is complete. Native files were saved by KiCad 10; older KiCad versions may not read them.
- `enclosure/loopctl_v31.scad`: editable OpenSCAD source; base/lid/cover/coupon STL files.
- `bom/`: One consolidated workbook for a complete unit, with a DigiKey import worksheet and local/reuse/printing checklist, plus ordering notes.
- `docs/WIRING_AND_OVERRIDE.md`: exact wiring and override return topology.
- `docs/BRINGUP_AND_RF_TEST.md`: staged hardware and software checklist.
- `validation/`: real DRC/ERC reports, simulation/test outputs.
- `firmware/loopctl/`, `server/`, `tests/`: software source and test suite.

## Setup
1. Follow the wiring and staged bring-up first. Keep the LZ1AQ and ESP grounds isolated.
2. Set Wi-Fi credentials in firmware config.h and generate a unique random API_TOKEN (24+ chars). OTA off by default. If enabling OTA, configure a different strong password of at least 16 chars; deploy on trusted management LAN only. Do not publish secrets.
3. Select ESP32 Dev Module (esp32:esp32:esp32) in Arduino IDE. Disconnect station 13.8V, remove JP1, flash using Micro-USB directly or via panel adapter and a working USB-A-to-C data cable. Disconnect USB before fitting JP1 and restoring 13.8V. Controller runs stand-alone; no Wi-Fi needed for stored-mode restoration.
4. Copy `loop-controller.example.json` to `/etc/openwebrx/loop-controller.json`, matching URL and token. Set owner/permissions so OpenWebRX service can read it, but visitors cannot. Prefer an IP reservation if mDNS is unavailable; firewall direct device access to the server/management LAN, no WAN exposure.
5. Copy server/owrx/loop_control.py into your OpenWebRX+ fork's owrx/ directory. The kit does not include the upstream fork's connection.py; extend the existing WebSocket dispatch branch to recognize getloopmode, setloopmode, **and setlooplock** and call handle_loop_message(client, message). Keep the existing client object (with .send(), .sdr and .stack); integrate at the same layer as the existing v3 handler. Exact surrounding dispatch depends on your checked-out fork.
6. Copy server/htdocs/plugins/receiver/k2aam_loop to the matching plugins directory; retain Plugins.load('k2aam_loop') in the receiver plugin init. Reload browser after restart.
7. Default server access is "key" (existing receiver Magic Key). Set "public" only if intentionally allowing listeners to switch the shared antenna. Runtime administrator lock requires Magic Key; it lasts until server restart or controller identity change; "locked": true in config permanently enforces lock. Set appropriate sdr_ids; empty means all devices. Legacy firmware without override telemetry is read-only by default; "allow_legacy":true explicitly bypasses this guard for older standalone installations (not recommended for v3.1).

Controller endpoints: GET /mode and /health, GET / direct service page, POST /mode?set=A|B|AB|vert with X-Token HTTP header. No tokens in URLs or wildcard CORS. HTTP is not encryption — keep trusted LAN only. Selector status is not actual RF relay readback; in LOCAL selected mode is unknown to the firmware. The status LED double-pulses in LOCAL/center-OFF (power indication), steady REMOTE+Wi-Fi connected, flashing REMOTE+Wi-Fi disconnected.

## Rebuild software
```sh
PYTHONPATH=server python3 -m unittest discover -s tests -v
node --check server/htdocs/plugins/receiver/k2aam_loop/k2aam_loop.js
# On a machine with Arduino CLI and installed Espressif Arduino board core:
arduino-cli compile --fqbn esp32:esp32:esp32 firmware/loopctl
```

The actual ESP32 platform/compiler toolchain was unavailable in this workspace; source has not been flashed or compiled against the real Arduino ESP32 core. Test against your installed core before uploading.

## Rebuild PCB and 3D models
Run from pcb/; use regular Python 3 (matplotlib for preview) and KiCad's Python runtime (pcbnew). These scripts are for regenerating design, not for overwriting changes in the KiCad GUI without backing up.
```sh
python3 gen_pcb.py .
python3 mechanical_plot.py
/usr/bin/python3 finalize_pcb.py
python3 gen_schematic.py
kicad-cli sch export netlist -o loopctl.net loopctl.kicad_sch
/usr/bin/python3 link_schematic.py
kicad-cli sch erc --exit-code-violations loopctl.kicad_sch
kicad-cli pcb drc --schematic-parity --exit-code-violations loopctl.kicad_pcb
kicad-cli sch export pdf -o loopctl_schematic.pdf loopctl.kicad_sch
```
Run from enclosure/:
```sh
for p in base lid cover coupon; do
  openscad -o "loopctl_v31_${p}.stl" -D "part=\"${p}\"" loopctl_v31.scad
done
```
Use the regenerated source files consistently. Do not use old v3 STLs.

## Remaining decisions/limitations
- Physically verify the exact DevKitC headers, switch housings, connectors and land patterns at 1:1. DRC/ERC/parity check electrical connectivity and geometry, not physical assembly (courtyards are not fully defined). 
- The vendor reference inductors take priority over an unverified shielded replacement. RF noise and supply startup (including converter/filter ringing/thermal margin) require bench testing. No claim of EN55032 compliance or actual RF noise performance.
- Enclosure STL manifold checks passed; assembled clearance, fit of switch terminal bodies and screw inserts, printed light-pipe brightness and physical jumper/BOOT/EN access remain unverified.
- No actual antenna state feedback beyond commanded output and SW4 position; local mode unknown. No supply-voltage ADC or display added.
- The project is low-voltage receiving-antenna equipment. Functional isolation is for noise/ground-loop control, not safety insulation for mains. Never connect the PCB to mains or a transmitter RF output.

Host firmware behavioral smoke test (fake Arduino GPIO/timing/HTTP, not actual ESP32 build):

`g++ -std=c++17 -I tests/firmware_stubs tests/test_firmware_host.cpp -o /tmp/loopctl_firmware_host && /tmp/loopctl_firmware_host`

## STL mesh validation
Run `python tests/check_stl_meshes.py` (OpenSCAD ASCII STL format). This checks edges and connected shells, not real-world fit.

# LoopCTL v3.1.3 prototype bring-up

**Design review only. No hardware validation has occurred.** Use a current-limited regulated bench supply first. Do not connect an SDR or antenna until the control outputs and power supply pass.

## Before fabrication / purchase
- Recheck exact SSR suffix, TMR pinout, L1/L2 land patterns, 1206 R/C pad spacing, header heights and capacitors against drawings and a 1:1 PCB plot. Courtyards are incomplete; DRC is not a physical fit test.
- Print `pcb/LoopCTL_v3.1.1_1to1_Fit_Check.pdf` at 100% and measure the 50 mm bar. Fit J4 and J5 with actual crimp housings and wires. Orient the bulky face of J4 inward to avoid the right case wall, confirm actual clearance, and verify J6 wall clearance too. Install the real DevKitC and USB plug; verify J7 and dress wires away from USB and C4. Check TP3/TP4 probe access after disconnecting USB. Label harness pin 1; J4 pin 1 carries 13.8V. See mechanical review.
- Print the connector coupon. Fit actual LZ1AQ switches, SW4, USB4056, brass insert, and light pipe. Base 120x128mm wall body (129x137 including bosses), 44mm tall; lid 3mm plus locating lip/hatch bosses. Verify stack, keystone patch, USB cable bend, switch body/terminal clearance and hatch access.
- Examine PCB copper pours in KiCad: GND and CB0V remain isolated; don't fill across the gap. Protected 13.8V supply branch should have fused wiring appropriate to load (e.g. 1A external branch fuse); F1 protects only controller. 9–18V at converter input, intended 13.8V station service; not vehicle load-dump rated.

## 1 — Unpowered checks (Fluke 117 / HP 34401A)
1. Assemble low-profile SMD parts first; inspect solder and pads. Confirm D5 band toward P_D, electrolytic polarity and U5 pin numbering.
2. Leave module and JP1 disconnected. Verify no shorts 13.8V->CB0V, VOUT_F->GND, 5V->GND, GND->CB0V, REMOTE_COM->CB0V. Capacitors initially charge; measure settled resistance. Do not use high-voltage insulation testers on electronics.
3. Verify J4 pin2 and pin7 common. J5-1 and J5-2 open without SW4. Verify all SSR contacts open unpowered.
4. Check SW4 independently with meter. LOCAL grounds only original switch returns; REMOTE grounds only J5-1; center OFF both open. Both original ground wires have no other ground connection. J6 sense closed only REMOTE. No continuity between poles or ground domains.
5. Floating-common check: with the Y-harness connected to the original switches and SW4 in REMOTE (local return open), step S1/S2/S3 through every position and measure between each pair of J102 pins 1–4 (six pairs). There must be no continuity between any two mode lines in any position. If any pair connects through the original switch network, a remote command would also assert that line; fix the switch wiring before connecting J102.

## 2 — Supply checks (BK 1652, HP 34401A, Tek 2465A)
- No USB, JP1 removed, ESP32 not fitted. Set 13.8V with conservative initial limit (~0.1A no module). Verify isolated VOUT_F (JP1 pin 2 to TP4/GND) near 5V, TP2/5V after JP1 unpowered. Investigate unexpected heating/current/fuse trip before increasing limit.
- Use a suitable wattage resistive or electronic dummy load, stepping toward 600mA; check regulation, startup and temperature. At 13.8V estimated full-load input current 3W/0.81/13.8V ≈0.27A plus losses. Check actual station voltage margins.
- Measure startup and Wi-Fi TX load transients on 5V and 3V3 rails with short ground spring and appropriate bandwidth/coupling. **Never connect earth-referenced scope grounds to both isolated domains simultaneously.** Measure one domain at a time or use a suitable differential measurement. Check brownout/reset count, converter and DevKit regulator temperature.
- Disconnect power before fitting JP1/module. Never connect USB with JP1 installed. Flash by USB only with station 13.8V disconnected, then remove USB before isolated run. Cycle power at least 20 times and verify NVS restoration.

## 3 — Switching checks
- Before actual LZ1AQ connection, use 13.8V through a resistor (e.g. 1.2k, verify wattage/current) on each control output referenced to CB0V. REMOTE: verify four modes, only selected line low; all others open/high. Assess crossed A+B at worst-case measured actual J102 sinking load; verify asserted voltage is sufficiently low for real amplifier.
- LOCAL: original three switches work with ESP32 removed; center OFF releases controls (not antenna power OFF).
- Check break-before-make timing and absence of overlapping outputs on mode changes, boot, override transfer and power interruptions. Validate 30ms firmware interval against physical relay behavior; adjust if necessary.
- Toggle SW4 during repeated remote commands. Confirm LOCAL cuts off remote, LED/status report local, and REMOTE restores last valid command after debounce.
- Test same-mode command, cooldown, invalid token, lock, NVS failure handling, Wi-Fi outage/reconnect, multiple users and per-SDR filtering.

## 4 — RF interference checks (RSPdx/RX-888/TinySA Ultra)
Use identical SDR, gain, sample rate, attenuation, filters, noise reduction OFF, waterfall averaging/scale and same antenna mode. Save plots.
1. With 50-ohm SDR termination compare controller OFF, USB-only (ground loops avoided), isolated DC powered Wi-Fi idle, sustained Wi-Fi traffic, then actual switching. 
2. Repeat on actual LZ1AQ antenna in stable band conditions from 10kHz to 50MHz. Compare persistent spurs, broadband floor and transients. Try Wi-Fi TX power and router distance changes.
3. Pass both 13.8V conductors through Mix31 ferrite together; twist power pair. Keep shielded antenna FTP cable away from converter; copper tape on divider tied to CB0V only, insulated from PCB and ESP SMA shield. No display fitted.
4. If noise or ringing remains, compare vendor filter circuit, qualify a shielded inductor alternative (land pattern, impedance curve, DCR, saturation), adjust layout/shielding and/or Wi-Fi settings. DRC is not an RF noise or compliance test.
5. Suggested acceptance: no repeatable controller-correlated spurs beyond the receiver's measurement repeatability; agree a floor-change limit, e.g. 1dB under controlled conditions. Record actual measurements before approving.

## 5 — 24-hour reliability / release
Exercise controlled mode changes for at least 24h. Observe voltage, temperature, reboot reason, uptime, RSSI, reconnects, NVS status. Verify mode holds through network outage, simultaneous users, lock, SDR filtering, and manual override. Approve station installation only after tests and physical review pass. 

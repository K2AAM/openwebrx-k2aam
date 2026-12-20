# Manual override — preserve the original LZ1AQ switches

**Do not connect the original switches directly to J102 in parallel with the ESP32.** Instead, preserve their mode wiring and switch their *common ground return* separately from the PhotoMOS contacts.

Reference: LZ1AQ AAA-1B mounting instructions, section 2.5, Figure 2.4; the AAA-1C addendum preserves old control-board compatibility. The manufacturer refers to the mode connector as J2 in older documentation; this project's newer board uses J102. Verify the PCB silk and actual harness against the manual, not connector orientation by guess.

## Connectors

| Connector | Pad(s) | Function |
|---|---|---|
| J4 | 1 | Station 13.8V fused positive |
| J4 | 2 | CB0V, station return |
| J4 | 3 | J102 pin 1 crossed A+B |
| J4 | 4 | J102 pin 2 loop B |
| J4 | 5 | J102 pin 3 loop A |
| J4 | 6 | J102 pin 4 vertical/dipole |
| J4 | 7 | J102 pin 6 CB0V (pin 5 is also CB0V on older boards; leave it empty at J102) |
| J5 | 1 | REMOTE_COM, separate shared floating PhotoMOS contact return |
| J5 | 2 | CB0V |
| J6 | 1 | GPIO23 REMOTE_SENSE, internal pullup |
| J6 | 2 | ESP GND |
| J7 | 1 | GPIO21 STATUS_GPIO, **requires external series R13 1k to D7 anode** |
| J7 | 2 | ESP GND (D7 cathode return) |
| JP1 | 1 | DevKitC 5V header rail |
| JP1 | 2 | filtered isolated 5V, C3/C4/C5 |
| TP1/TP2/TP3 | — | 13.8V station / ESP 5V / ESP 3V3 |
| TP4/TP5 | — | ESP GND / CB0V: **isolated, never short** |

**J1** = two 19-pin 2.54mm socket headers separated by 25.4mm. u.FL connector towards PCB right; USB toward left. Original ESP32 DevKitC-32UE only; no WROVER/C3 clones.

## Harness connection

SW4 = center-off DPDT ON-OFF-ON, with two electrically independent poles. Determine terminal commons and throw mapping with a continuity meter; panel lever direction can be opposite terminal direction.

- Pole A common -> J5 pin 2 (CB0V).
- Pole A LOCAL throw -> **both original switch harness ground returns (original pins 5 AND 6), joined on the switch side, not attached directly to J102**.
- Pole A REMOTE throw -> J5 pin 1 (REMOTE_COM).
- Pole B common -> J6 pin 1 (GPIO23).
- Pole B REMOTE throw -> J6 pin 2 (ESP GND).
- Pole B LOCAL throw -> leave open and insulate.
- Original switch harness four mode leads (pins 1–4) connect to corresponding J102 signal lines via a Y/branch harness also connected to J4 pins 3–6. Do not modify the topology of the original S1/S2/S3 switch circuit. SW4 selects the only active return path.
- No conductive mounting hardware or foil may bridge the two poles/ground domains. Check with meter unpowered and disconnected from USB and the station. SW4 center-OFF is not antenna power OFF; AAA-1C defaults to dipole when no loop inputs asserted.

```
LZ1AQ J102 MODE SIGNALS                   LoopCTL PCB
     1 AB ───────┬──────────────────── J4-3 ─── U4 contact ┐
     2 B  ───────┼─┬────────────────── J4-4 ─── U3 contact ┤
     3 A  ───────┼─┼─┬──────────────── J4-5 ─── U2 contact ┤
     4 V  ───────┼─┼─┼─┬────────────── J4-6 ─── U1 contact ┤
                 │ │ │ │                                    │
             original S1 / S2 / S3                      J5-1 REMOTE_COM
                  │                                         │
 original common (both 5+6 switch returns)                 REMOTE
                  │                                         │
                 LOCAL ─────── SW4 pole A ─────────────────┘
                                common
                                  │
                                J5-2 CB0V ── J4-7 ── J102-6

  SW4 pole B, independent: J6-1 GPIO23 → common; REMOTE → J6-2 ESP GND.
  LOCAL and center OFF: sense open (GPIO input pulled HIGH).
```

With SW4 LOCAL, the original switches work even if the ESP32 is absent or unpowered (controller PCB and Y-harness must remain connected). Indicator LEDs show the commanded **remote** mode only, not physical antenna relay feedback. In LOCAL, firmware deasserts the four outputs; status LED double-pulses; receiver displays local override or offline rather than making an unsupported claim about the selected local mode.

## Original switch operation

Use the original S1 DPDT (VERT/LOOP), S2 SPST (B/A) and S3 SPST (A+B/B) wiring in Figure 2.4. Confirm each mode pulls only the corresponding J102 input low. S1 VERT dominates. In LOOP, S2/S3 choose A, B or A+B as the manufacturer intended. If alternate switch bodies are installed, verify lever positions with continuity before placing panel labels. On the AAA-1C, both RF-loop inputs inactive results in dipole mode; retain dedicated VERT command for older boards.

| SW4 | Local return | PhotoMOS return | Sense |
|---|---|---|---|
| LOCAL | CB0V | open | high |
| Center OFF | open | open | high |
| REMOTE | open | CB0V | low |

References:
- https://active-antenna.eu/tech-docs/2_ActiveAA_Mount_21.pdf (pages 4, 6, 13)
- https://active-antenna.eu/tech-docs/aaa-1c-addendum.pdf (pages 3–4)


**PCB v3.1.1:** J5 moves left 5.08 mm, J7 down 9 mm, TP3 to (12, 6) mm. No net, pin number, harness termination, firmware or enclosure changes. See 1:1 fit-check PDF and mechanical review before ordering.

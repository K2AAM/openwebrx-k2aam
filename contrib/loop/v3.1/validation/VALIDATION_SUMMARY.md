# Validation summary — v3.1.1 mechanical correction

| Check | Result |
|---|---|
| KiCad 10.0.8 schematic ERC | 0 errors, 0 warnings |
| KiCad 10.0.8 PCB design-rule check | 0 violations, 0 unconnected pads |
| KiCad schematic/PCB parity | 0 issues |
| Gerber and separate Excellon PTH/NPTH exports | Generated |
| OpenWebRX server fake-controller tests | 19/19 pass |
| Receiver-plugin JavaScript syntax | Pass |
| Host C++ test of actual ESP32 sketch with mock Arduino IO | Pass (9 listed behaviors; not Espressif core compilation or electrical validation) |
| Four STL ASCII meshes | Each one connected shell and zero non-manifold/boundary edges |
| Actual Espressif Arduino-core build/flash | Not performed; core/toolchain absent |
| Mechanical fit and package-body clearance | Nominal geometry checked; 1:1 PDF generated; physical test pending |
| Hardware continuity/voltage/current/temperature | Pending |
| Real LZ1AQ mode switching/physical override | Pending |
| Actual RF noise performance | Pending |
| Deployment into live OpenWebRX+ fork | Not performed; package doesn't include its real dispatcher/config |
| Manufacturing release | Not authorized; prototype design review only |

KiCad default rules are used, including the library/parity checks shown in the reports. Some checks are disabled by default (notably missing courtyards, track endpoint centering, symbol footprint filters); the land patterns must be checked against physical part drawings. The generated schematic uses explicit global net labels; parity verified that the named connections agree with PCB. No external lab measurements or physical hardware were available. ERC, DRC, parity and fabrication preview exports regenerated for v3.1.1. Firmware/server/enclosure unchanged; software host tests and STL checks rerun and passed. Pad identities, nets, drills and sizes compared against v3.1; only J5/J7/TP3 pad positions changed.

The legacy TCK-044 input inductor was changed to TCK-046 and C1 changed to 2.2uF to match Traco's suggested 12V input model filter; vendor inductors retained instead of an unqualified shielded replacement. The 220uF extra bulk capacitance resides before JP1 so it is not connected directly to USB when JP1 is removed. The added SW4 center-OFF is intentionally not antenna power OFF on AAA-1C. Physical display intentionally omitted.


**v3.1.3:** firmware 1.2.1 restored (Wi-Fi TX power re-applied on connect; forced reconnect after 60 s offline) on top of the v3.1.2 lid lettering and consolidated BOM. Server tests and host firmware smoke test re-run. Still not compiled against the real Espressif core.

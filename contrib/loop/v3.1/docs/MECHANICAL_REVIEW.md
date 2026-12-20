# LoopCTL v3.1.1 — mechanical correction

Coordinates in mm from carrier top-left, y increasing downward; board 84 x 74. No schematic connectivity or enclosure geometry changes.

| Item | v3.1 | v3.1.1 |
|---|---|---|
| J5 pin 1 REMOTE_COM | (76.42, 70.74) | (71.34, 70.74) |
| J5 pin 2 CB0V | (78.96, 70.74) | (73.88, 70.74) |
| J4 pin 7 CB0V | (81.50, 70.74) | unchanged |
| J5-2 to J4-7 center separation | 2.54 | 7.62 |
| TP3 3V3 | (80, 12) | (12, 6) |
| J7 pin 1 STATUS_GPIO | (31, 25.5) | (31, 34.5) |
| J7 pin 2 ESP GND | (28.46, 25.5) | (28.46, 34.5) |

### Housing clearance
Adam Tech MTA-XX vendor drawing specifies 2.54 mm contact pitch, longitudinal length A = 2.54*N + 0.54 mm (5.62 mm for two positions, 18.32 for seven), and side profile width 6.40 mm. The diagram uses a conservative asymmetric 6.6 mm crosswise envelope (5.0 mm bulky side + 1.6 mm narrow side); that is an engineering allowance, not a guaranteed tolerance bound or exact mechanical CAD. For J4, bulky face inward gives approximately 1.08 mm nominal conservative horizontal separation from J5. With centered nominal 6.4 mm width the calculated gap is 2.88 mm. Verify the actual housing face and tolerance, crimp/wire dress, ease of unplugging, and clearance to case inner right wall (x85 relative to carrier). J4 and J6 have limited wall clearance; orient narrow sides toward the wall where practicable. J7 is drawn bulky face away from the module (toward increasing y) and should be tested with C4 and wires installed. J5/J6/J7 optional harness housings now listed in DigiKey accessories; use 13 loose terminals if all four housings crimped locally.

### DevKitC and cable
Espressif V4 drawing gives 48.26 x 27.94 mm base PCB, 2.54 pitch and row spacing 25.40 mm. Using pin coordinates the base PCB outline is x35.49–83.75, y1.71–29.65 (nominal orientation; differences of hundredths may arise from rounding). Generic WROOM-32 module assembly has an approximately 6 mm antenna-side overhang, not the same as the specified 32UE external antenna variant. Do not substitute another variant without checking the enclosure. The actual Micro-B connector shell/plug projection and cable bend are not established by the bare PCB dimensions. We reserve a 32 x 14 mm USB plug/cable planning region from the USB-facing edge x35.49 toward x3.49 centered between rows y15.7. The J7 conservative housing bounds x26.92–32.54, y32.9–39.5, outside that region and the nominal board; nearest vertical gap to the board is 3.25 mm. Verify physical plug, wire bend, socket stack height and body interference with actual parts. TP3 at x12,y6 is outside nominal PCB and USB allowance; TP2/TP4 may be obstructed during USB service, so remove the cable for RUN checks.

### Actual fit
Print the provided US Letter vector PDF at 100%/Actual Size; confirm the 50 mm bar and 84 x 74 mm carrier outline. Place the actual DevKitC, sockets, both J4/J5 housings, J6/J7 housings and wired USB adapter on the plot. Check orientation, cable and side-wall clearances, enclosure and lid clearance, plus actual probe access, before ordering boards or printing a full enclosure. The PDF is not a drill template. User.Drawings planning rectangles are not fabrication copper or silkscreen. Hardware fit and RF/electrical validation remain pending.

Sources:
- Espressif V4 user guide: https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html
- Espressif V4 dimensions: https://dl.espressif.com/dl/schematics/esp32_devkitc_v4_dimensions.pdf
- Adam Tech MTA-XX dimensional drawing: https://app.adam-tech.com/products/download/data_sheet/241244/mta-xx-data-sheet.pdf
- DigiKey MTA-02: https://www.digikey.com/en/products/detail/adam-tech/MTA-02/9830263

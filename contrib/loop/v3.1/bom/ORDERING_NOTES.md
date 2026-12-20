# LoopCTL v3.1.1 ordering notes

Prototype quantities are for one unit (not including spares). Use the PCB and accessories CSVs separately in DigiKey myLists/BOM Manager. The optional replacement switch CSV is only if you cannot reuse the three original LZ1AQ switches. No orders have been placed. Listing IDs below were checked against indexed manufacturer/catalog information. Confirm price, current stock, MOQ, dimensions and import mapping before buying.

## Revised parts
- U1–U4: Panasonic AQY212EH, 255-2963-ND, DIP-4 SPST-NO PhotoMOS; 60V, 550mA nominal, 2.5 ohm max on-resistance; LED pins 1/2, floating contact pins 3/4. Long lead times may apply. Candidate alternative **Aratas (formerly Omron) G3VM-61AY1, Z12327-ND** (60V, 500mA, 2 ohm maximum, DIP-4), check exact pinout and operating LED current in manufacturer datasheet and test before substituting. Do not buy gull-wing variants.
- U5: TMR 3-1211, 1951-2597-ND, 5V/600mA, 9–18V input, SIP-8, functional galvanic isolation. Do not populate old TMR 1211 unless explicitly reverting power budget.
- L1: TCK-046, 1951-1056-ND (18uH, 1.23A); C1: CL31B225KAHNNNE, 1276-1072-1-ND (2.2uF/25V X7R 1206) per Traco 3-series 12V Class B suggested filter. L2: TCK-044, 1951-1055-ND, 3.3uH/2A. These are the vendor-reference filter inductors, not assumed shielded. Alternative shielded inductors require matched pad geometry, current and saturation ratings, DCR, impedance-vs-frequency and RF requalification.
- C5: Panasonic EEU-FR1A221, P14375-ND, 220uF/10V, 6.3mm diameter, 2.5mm pitch; it is **before** the USB disconnect jumper to avoid adding bulk USB inrush.
- R9–R12: 47k 1206; installed on motherboard below socketed module, before installing headers/module. R1–R4 remain 220 ohm and R5–R8 remain 1k.
- D5 remains reverse-polarity protection; D6 eliminated and replaced by JP1 2-pin header with removable shunt. J5/J6/J7 are separate 2-pin headers. TP1–TP5 are plated test pads; use short wire loops if desired.
- SW4: C&K 7203SYZQE, CKN1036-ND, DPDT ON-OFF-ON, panel cutout 6.35mm; center OFF provides definite break in the control return. Use insulated solder sleeves and independent poles. Optional S1 C&K 7201SYZQE DPDT ON-ON; optional S2/S3 C&K 7101SYZQE SPDT ON-ON, leave an unused throw insulated to implement original SPST behavior. Reuse original switches if feasible.
- D7 panel status LED and R13 (1k) are wired to J7, not new board components. Fit R13 in series and insulate the splice.

## Local sourcing / mechanical items not included in CSV
- J5/J6/J7 mating housings are now in the accessories CSV: 3 x Adam Tech MTA-02 (2057-MTA-02-ND); J4 uses MTA-07. 13 loose MTA-C-R terminals total are included for all four housings; if buying premade pigtails, reduce loose contacts accordingly. Housings on bare headers are not necessarily polarized. Mark pin 1, use different colors for distinct domains and add strain relief. Confirm crimp fit and housing orientation before buying.
- 4 mm red/black binding posts fitting a 6.5mm hole (19.05mm center spacing); use existing posts or check datasheet before purchasing.
- 6 M3 brass heat-set inserts approximately 4.5–4.6mm outer diameter, 5–5.7mm long; coupon 4.05mm pilot bore. Test the exact insert with your plastic. Six M3 x 8mm machine screws for the lid; board standoffs use M3 x 6mm plastic thread-forming screws. Two M2.5 x 5mm self-tapping screws for the service cover (test pilot).
- Four 3mm clear acrylic light-pipe rods, cut to actual assembled gap; use nonconductive retention sleeves / black heat-shrink; no unsupported 25mm LED leads. Status LED can be a wired panel LED. Optional 3D printed clear rods should be tested for brightness.
- Shielded Cat6 short internal patch, 22–24AWG hookup wire, heat-shrink, small cable ties, in-line 1A fuse appropriate for wiring/supply, if the station supply branch is not already individually fused.
- Print the provided fit coupon, then verify actual switch bushings, USB4056, keystone, binding posts, and screws before full print. C&K switches are candidates, not physically test-fitted.

## Important
- The panel Adafruit 4056 USB-C female to Micro-B male is mechanically revised for 20mm mounting pitch. It does not implement USB-C CC/PD negotiation. Use a known-working USB-A to USB-C data cable; alternatively plug Micro-B directly into DevKitC via the service hatch. Remove JP1 and disconnect 13.8V before programming.
- The supplied schematic/PCB are editable KiCad 10 files. The Gerbers/drills are review exports, not authorization to order.
- Original part identities retained from v3 are listed in the CSV. Vendor reference pages: https://www.tracopower.com/int/model/tmr-3-1211 ; https://www.tracopower.com/sites/default/files/products/application_notes/tmr3_tmr3hi_emc_consideration.pdf ; https://industry.panasonic.com/ap/en/products/control/relay/photomos/number/aqy212eh ; https://www.adafruit.com/product/4056.

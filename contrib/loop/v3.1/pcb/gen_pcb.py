"""loopctl PCB generator: writes a KiCad 8 .kicad_pcb, runs a clearance check, renders a preview.

v3: 84 x 74 mm, 2 layers, for the combined housing next to the LZ1AQ control board.
Powered from the control board's 13.8 V through an isolated Traco TMR 3-1211
(9-18 V in, 5 V 600 mA out), so the ESP32 side still shares no ground with the
control board: the optos and the converter are the only links across.

Layout (y grows downward, y=0 is the edge toward the box's back wall):
  top band     ESP32-DevKitC-32UE, rows horizontal, u.FL end toward the right edge
  middle band  four channel columns: 220R + 1k + LED + AQY212EH
  y = 50       isolation line; the TMR 3 straddles it (inputs below, outputs above)
  bottom band  control-board side: opto outputs, input filter, 7-pin harness header

Manhattan routing: horizontal segments on B.Cu, vertical on F.Cu, vias at bends,
except routes marked F (forced F.Cu) that reach the two SMD parts.
Footprint pads are given as absolute board coordinates.

DevKitC geometry (Espressif esp32_devkitc_v4_dimensions.dxf): two 1x19 rows,
2.54 mm pitch, rows 25.40 mm apart, board 48.26 x 27.94 mm, end pins 1.29 mm
from the board ends. TMR 3 pinout and filter: Traco TMR 3 datasheet and its
EMC application note (class B, 12 V models: C1 2.2 uF/25 V 1206, L1 18 uH TCK-046).
"""
import uuid as _uuid

W, H = 84.0, 74.0
TRACE = 0.3
PWR = 0.6                      # width for 13.8 V / 5 V / ground power paths
VIA_SIZE, VIA_DRILL = 0.8, 0.4
PAD, DRILL = 1.7, 1.0          # generic THT pad
CLEAR = 0.2                    # our own DRC clearance (OSH Park min is 0.152)
Y_ISO = 50.0

def U(): return str(_uuid.uuid4())

NETS = ['', 'GND', 'CB0V', 'IO_AB', 'IO_B', 'IO_A', 'IO_V',
        'ANODE_AB', 'ANODE_B', 'ANODE_A', 'ANODE_V', 'LEDA_AB', 'LEDA_B', 'LEDA_A', 'LEDA_V',
        'J102_1', 'J102_2', 'J102_3', 'J102_4',
        '5V', 'VOUT', 'VOUT_F', 'P13V8', 'P_F', 'P_D', 'VIN_F', 'REMOTE_COM', 'REMOTE_SENSE', 'STATUS_GPIO', '3V3']
NET = {n: i for i, n in enumerate(NETS)}
POWER_NETS = {'GND', 'CB0V', '5V', 'VOUT', 'VOUT_F', 'P13V8', 'P_F', 'P_D', 'VIN_F'}

# ---------------------------------------------------------------------------
# DevKitC: antenna/u.FL end (pin 1) at the right edge, USB end pointing into the board.
# Rotated so J2 is the top row and J3 (with IO16-19) the lower row.
# ---------------------------------------------------------------------------
Y_J2, Y_J3 = 3.0, 28.4
def kx(k): return W - 1.5 - 2.54 * (k - 1)     # DevKitC end 0.21 mm inside the edge
J2_NAMES = ['3V3', 'EN', 'VP', 'VN', 'IO34', 'IO35', 'IO32', 'IO33', 'IO25', 'IO26',
            'IO27', 'IO14', 'IO12', 'GND', 'IO13', 'D2', 'D3', 'CMD', '5V']
J3_NAMES = ['GND', 'IO23', 'IO22', 'TX', 'RX', 'IO21', 'GND', 'IO19', 'IO18', 'IO5',
            'IO17', 'IO16', 'IO4', 'IO0', 'IO2', 'IO15', 'D1', 'D0', 'CLK']

# channel columns, left to right; hdr = pin on the 7-pin harness header J4
CH = [
    dict(n='V',  io='IO_V',  gpio=16, j3=12, x0=40.0, yr=30.2, hdr=6, j102=4, label='VERT'),
    dict(n='A',  io='IO_A',  gpio=17, j3=11, x0=50.5, yr=31.2, hdr=5, j102=3, label='A'),
    dict(n='B',  io='IO_B',  gpio=18, j3=9,  x0=61.0, yr=32.2, hdr=4, j102=2, label='B'),
    dict(n='AB', io='IO_AB', gpio=19, j3=8,  x0=71.5, yr=33.2, hdr=3, j102=1, label='A+B'),
]
Y_R1, Y_R2 = 35.0, 42.62       # 220R / 1k pads
Y_LED = 45.8
Y_OPTO_IN, Y_OPTO_OUT = 46.0, 53.62
Y_GND_BUS = 48.6               # ESP ground bus
X_J4 = 81.5
def hy(p): return 55.5 + 2.54 * (p - 1)
J4_NETS = {1: 'P13V8', 2: 'CB0V', 3: 'J102_1', 4: 'J102_2', 5: 'J102_3', 6: 'J102_4', 7: 'CB0V'}
J4_LABELS = {1: '+13V8', 2: '0V', 3: 'J102-1 A+B', 4: 'J102-2 B', 5: 'J102-3 A', 6: 'J102-4 VERT', 7: 'J102-6 0V'}
Y_EMIT_BUS = hy(7)
X_J5_1, X_J5_2 = 71.34, 73.88  # exactly two 2.54 mm pitches left
X_LINK = 78.96                  # ties J4 pins 2 and 7 (both control-board 0 V)

# TMR 3 (SIP-8, pin 4 absent): pin line vertical at X_TMR, pin 1 nearest the bottom edge
X_TMR = 8.0
TMR_Y = {1: 57.6, 2: 55.06, 3: 52.52, 5: 47.44, 6: 44.90, 7: 42.36, 8: 39.82}
TMR_NETS = {1: 'CB0V', 2: 'VIN_F', 3: '', 5: '', 6: 'VOUT', 7: 'GND', 8: ''}
TMR_BODY = (X_TMR - 5.6, TMR_Y[8] - 2.02, 9.1, 21.8)   # x, y, w, h

HOLES = [(3.5, 3.5), (3.5, H - 3.5), (30.0, H - 3.5)]
# *Nominal reference* DevKitC PCB outline (Espressif V4 dimension drawing).
# The 6.04 mm antenna tab in the generic WROOM-32 drawing is not the
# 32UE external-antenna module; confirm the purchased variant physically.
DEVKIT_BODY = (kx(19)-1.29,Y_J2-1.29,48.26,27.94)
# Conservative planning allowance, not a measurement of the selected cable:
USB_ALLOWANCE = (DEVKIT_BODY[0]-32, (Y_J2+Y_J3)/2-7,32,14)
# MTA-XX 2.54 pitch; A=2.54*N+0.54. Use a conservative asymmetric envelope
# with 5 mm on the bulky side, 1.6 mm on the narrow side (6.6 mm total).
# Orient J4/J6 narrow face toward carrier right edge and J7 toward the module.
MATING_ENVELOPES = {
    'J4': (X_J4-5,hy(1)-1.54,6.6,17.78+.54),
    'J5': (X_J5_1-1.54,Y_EMIT_BUS-5,5.62,6.6),
    'J6': (79.96-5,32-1.54,6.6,5.62),
    'J7': (28.46-1.54,34.5-1.6,5.62,6.6),
}
SUPPORT = (80.5, 38.5)         # copper-free-ish spot for an enclosure support post (no hole)

# ---------------------------------------------------------------------------
# Footprints: pads are (name, x, y, size, drill, net, shape) in board coordinates;
# drill 0 means SMD on F.Cu only and size is (w, h).
# ---------------------------------------------------------------------------
footprints = []
def fp(ref, value, lib, pads, silk=(), ref_at=None):
    x0 = sum(p[1] for p in pads) / len(pads); y0 = sum(p[2] for p in pads) / len(pads)
    footprints.append(dict(ref=ref, value=value, lib=lib, at=(round(x0, 3), round(y0, 3)), pads=pads,
                           silk=list(silk), ref_at=ref_at or (x0, y0 - 2.4)))
def tht(name, x, y, net, sq=False): return (name, x, y, PAD, DRILL, net, 'rect' if sq else 'circle')
def smd(name, x, y, w, h, net): return (name, x, y, (w, h), 0, net, 'rect')

fp('J1', 'ESP32-DevKitC-32UE', 'loopctl:DevKitC_2x19_W25.4',
   [tht(str(k), kx(k), Y_J2, {1: '3V3', 14: 'GND', 19: '5V'}.get(k, ''), k == 1) for k in range(1, 20)]
   + [tht(str(19 + k), kx(k), Y_J3, {1: 'GND', 2: 'REMOTE_SENSE', 6: 'STATUS_GPIO', 7: 'GND', 8: 'IO_AB', 9: 'IO_B', 11: 'IO_A', 12: 'IO_V'}.get(k, ''), k == 1)
      for k in range(1, 20)],
   silk=[('rect', kx(19) - 1.29, Y_J2 - 1.29, 48.26, 27.94)], ref_at=(60.0, 16.0))

for i, c in enumerate(CH):
    x0 = c['x0']
    fp('R%d' % (1 + i), '220', 'loopctl:R_axial_7.62_vertical',
       [tht('1', x0, Y_R1, c['io']), tht('2', x0, Y_R2, 'ANODE_' + c['n'])],
       silk=[('rect', x0 - 0.9, Y_R1 + 1.6, 1.8, 4.4)], ref_at=(x0 - 1.9, 38.8))
    fp('R%d' % (5 + i), '1k', 'loopctl:R_axial_7.62_vertical',
       [tht('1', x0 + 5.08, Y_R1, c['io']), tht('2', x0 + 5.08, Y_R2, 'LEDA_' + c['n'])],
       silk=[('rect', x0 + 4.18, Y_R1 + 1.6, 1.8, 4.4)], ref_at=(x0 + 3.2, 38.8))
    fp('D%d' % (1 + i), 'LED 3mm', 'loopctl:LED_3mm',
       [tht('1', x0 + 5.08, Y_LED, 'LEDA_' + c['n'], True), tht('2', x0 + 7.62, Y_LED, 'GND')],
       silk=[('circle', x0 + 6.35, Y_LED, 1.9)], ref_at=(x0 + 6.35, 48.0))
    fp('U%d' % (1 + i), 'AQY212EH', 'loopctl:DIP-4_W7.62_rot',
       [tht('1', x0, Y_OPTO_IN, 'ANODE_' + c['n'], True), tht('2', x0 + 2.54, Y_OPTO_IN, 'GND'),
        tht('3', x0 + 2.54, Y_OPTO_OUT, 'REMOTE_COM'), tht('4', x0, Y_OPTO_OUT, 'J102_%d' % c['j102'])],
       silk=[('rect', x0 - 1.6, Y_OPTO_IN + 1.3, 5.74, 5.0)], ref_at=(x0 + 1.27, 49.8))

fp('J4', 'harness', 'loopctl:PinHeader_1x7',
   [tht(str(p), X_J4, hy(p), J4_NETS[p], p == 1) for p in range(1, 8)],
   silk=[('rect', X_J4 - 1.27, hy(1) - 1.27, 2.54, 17.78)], ref_at=(X_J4, hy(1) - 2.4))

fp('U5', 'TMR 3-1211', 'loopctl:SIP-8_TMR3',
   [tht(str(p), X_TMR, y, TMR_NETS[p], p == 1) for p, y in TMR_Y.items()],
   silk=[('rect',) + TMR_BODY], ref_at=(X_TMR - 1.0, TMR_Y[8] - 3.2))
fp('L1', '18uH TCK-046', 'loopctl:TCK-046',
   [smd('1', 14.0, 54.3, 2.15, 5.5, 'VIN_F'), smd('2', 17.85, 54.3, 2.15, 5.5, 'P_D')],
   silk=[('rect', 13.3, 51.4, 5.2, 5.8)], ref_at=(15.9, 50.6))
fp('C1', '2.2uF 25V X7R 1206', 'loopctl:C_1206',
   [smd('1', 21.0, 54.03, 1.75, 1.4, 'P_D'), smd('2', 21.0, 56.57, 1.75, 1.4, 'CB0V')],
   silk=[('rect', 20.2, 53.7, 1.6, 3.2)], ref_at=(23.6, 55.3))
fp('C2', '100uF 25V', 'loopctl:CP_radial_D6.3_P2.5',
   [tht('1', 26.0, 53.2, 'P_D', True), tht('2', 28.5, 53.2, 'CB0V')],
   silk=[('circle', 27.25, 53.2, 3.15)], ref_at=(27.25, 57.2))
fp('F1', 'PTC 0.5A', 'loopctl:PTC_radial_P5.08',
   [tht('1', 38.0, 55.5, 'P13V8'), tht('2', 38.0, 60.58, 'P_F')],
   silk=[('rect', 36.6, 54.6, 2.8, 6.9)], ref_at=(35.6, 58.0))
fp('D5', '1N5819', 'loopctl:D_DO-41_P10.16',
   [tht('1', 27.84, 64.0, 'P_D', True), tht('2', 38.0, 64.0, 'P_F')],
   silk=[('rect', 30.3, 62.6, 5.2, 2.8)], ref_at=(32.9, 66.4))
fp('L2', '3.3uH TCK-044', 'loopctl:TCK-044',
   [smd('1', 14.0, 44.9, 2.15, 5.5, 'VOUT'), smd('2', 17.85, 44.9, 2.15, 5.5, 'VOUT_F')],
   silk=[('rect', 13.3, 42.0, 5.2, 5.8)], ref_at=(15.9, 41.0))
fp('C3', '100uF 10V', 'loopctl:CP_radial_D6.3_P2.5',
   [tht('1', 21.5, 44.9, 'VOUT_F', True), tht('2', 24.0, 44.9, 'GND')],
   silk=[('circle', 22.75, 44.9, 3.15)], ref_at=(22.75, 49.2))
fp('C4', '100nF', 'loopctl:C_disc_P5.08',
   [tht('1', 27.0, 41.0, 'VOUT_F'), tht('2', 27.0, 46.08, 'GND')],
   silk=[('rect', 26.2, 42.3, 1.6, 2.5)], ref_at=(28.8, 43.5))
fp('JP1', 'RUN / USB', 'loopctl:PinHeader_1x2', 
   [tht('1', 21.5, 30.84, '5V', True), tht('2', 21.5, 33.38, 'VOUT_F')],
   silk=[], ref_at=(18.5, 32.1))
fp('C5', '220uF 10V', 'loopctl:CP_radial_D6.3_P2.5', 
   [tht('1', 12, 29, 'VOUT_F', True), tht('2', 14.5, 29, 'GND')],
   silk=[('circle',13.25,29,3.15)], ref_at=(13.25,32.8))
fp('J5', 'REMOTE RETURN', 'loopctl:PinHeader_1x2',
   [tht('1',X_J5_1,Y_EMIT_BUS,'REMOTE_COM',True),tht('2',X_J5_2,Y_EMIT_BUS,'CB0V')],
   silk=[], ref_at=(72.61,69.0))
fp('J6', 'REMOTE SENSE', 'loopctl:PinHeader_1x2',
   [tht('1',79.96,32,'REMOTE_SENSE',True),tht('2',79.96,34.54,'GND')],
   silk=[], ref_at=(78.5,36.5))
fp('J7', 'STATUS LED', 'loopctl:PinHeader_1x2',
   [tht('1',31,34.5,'STATUS_GPIO',True),tht('2',28.46,34.5,'GND')],
   silk=[],ref_at=(29.73,37))
for i,c in enumerate(CH):
    x = kx(c['j3'])
    fp('R%d'%(9+i), '47k', 'loopctl:R_1206_vertical',
       [smd('1',x,25,1.75,1.40,c['io']),smd('2',x,22,1.75,1.40,'GND')],
       silk=[], ref_at=(x,20))
for ref,x,y,net in [('TP1',34,55.5,'P13V8'),('TP2',12,12,'5V'),('TP3',12,6,'3V3'),('TP4',12,18,'GND'),('TP5',16,65,'CB0V')]:
    fp(ref,net,'loopctl:TestPoint', [tht('1',x,y,net,True)], silk=[], ref_at=(x,y-2))


for i, (x, y) in enumerate(HOLES):
    fp('H%d' % (i + 1), 'M3', 'loopctl:MountingHole_3.2', [('', x, y, 5.6, 3.2, '', 'circle')], ref_at=(x, y - 3.6))

# ---------------------------------------------------------------------------
# Routes: (net, [(x, y), ...], forced_layer or None)
# ---------------------------------------------------------------------------
routes = []
def route(net, pts, layer=None): routes.append((net, pts, layer))

# ESP side power: TMR out -> L2 -> C3/C4 -> D6 -> DevKitC 5V (J2 pin 19)
route('VOUT', [(X_TMR, TMR_Y[6]), (14.0, TMR_Y[6])], 'F.Cu')
route('VOUT_F', [(17.85, 44.9), (21.5, 44.9)], 'F.Cu')
route('VOUT_F', [(21.5, 44.9), (21.5, 41.0)])
route('VOUT_F', [(21.5, 41.0), (27.0, 41.0)])
route('5V', [(21.5, 30.84), (21.5, 8), (21.5, Y_J2), (kx(19), Y_J2)])
route('VOUT_F',[(21.5,41),(21.5,33.38)])
route('5V',[(21.5,8),(12,8),(12,12)])
route('VOUT_F',[(21.5,33.38),(12,33.38),(12,29)])
route('GND',[(14.5,29),(14.5,24),(24,24)])

route('GND',[(12,18),(24,18)])
route('GND',[(24,18),(24,24),(24,Y_GND_BUS)])
route('REMOTE_SENSE',[(kx(2),Y_J3),(79.96,32)])
route('GND',[(79.96,34.54),(kx(1),34.54),(kx(1),Y_J3)])
route('STATUS_GPIO',[(kx(6),Y_J3),(kx(6),25.5),(31,25.5),(31,34.5)])
route('GND',[(28.46,34.5),(24,34.5)])
route('GND',[(24,18),(kx(7),18),(kx(7),20)])
route('GND',[(kx(7),Y_J3),(kx(7),20)] + [(kx(c['j3']),20) for c in reversed(CH)] + [(kx(14),20),(kx(14),Y_J2)])
route('GND',[(kx(7),18),(kx(1),18),(kx(1),Y_J3)])
route('3V3',[(kx(1),Y_J2),(kx(1),6),(12,6)])
route('P13V8',[(38,55.5),(34,55.5)])
route('CB0V',[(16,65),(16,60.5),(21,60.5)])
route('CB0V',[(X_J5_2,Y_EMIT_BUS),(X_LINK,Y_EMIT_BUS),(X_J4,Y_EMIT_BUS)])
for c in CH:
    x=kx(c['j3'])
    route(c['io'],[(x,Y_J3),(x,25)],'F.Cu')
    route('GND',[(x,22),(x,20)],'F.Cu')

# ESP ground: TMR -Vout, C3, C4, opto cathodes, LED cathodes, DevKitC GND (J3 pin 1)
route('GND', [(X_TMR, TMR_Y[7]), (24.0, TMR_Y[7]), (24.0, Y_GND_BUS)])
route('GND', [(24.0, Y_GND_BUS), (kx(1), Y_GND_BUS), (kx(1), Y_J3)])
route('GND', [(27.0, 46.08), (27.0, Y_GND_BUS)])
# control-board side power: J4 -> F1 -> D5 -> C2/C1 -> L1 -> TMR +Vin
route('P13V8', [(X_J4, hy(1)), (38.0, hy(1))])
route('P_F', [(38.0, 60.58), (38.0, 64.0)])
route('P_D', [(27.84, 64.0), (26.0, 64.0), (26.0, 53.2)])
route('P_D', [(26.0, 53.2), (21.0, 54.03), (17.85, 54.3)], 'F.Cu')
route('VIN_F', [(X_TMR, TMR_Y[2]), (14.0, TMR_Y[2])], 'F.Cu')
route('CB0V', [(X_TMR, TMR_Y[1]), (21.0, TMR_Y[1])], 'F.Cu')
route('CB0V', [(21.0, 56.57), (21.0, 60.5)], 'F.Cu')
route('CB0V', [(21.0, 60.5), (28.5, 60.5), (28.5, 53.2)])
route('CB0V', [(28.5, hy(2)), (X_J4, hy(2))])
route('CB0V', [(X_LINK, hy(2)), (X_LINK, Y_EMIT_BUS)])
route('REMOTE_COM', [(CH[0]['x0'] + 2.54, Y_EMIT_BUS), (X_J5_1,Y_EMIT_BUS)])

for c in CH:
    x0, yr, xp = c['x0'], c['yr'], kx(c['j3'])
    route(c['io'], [(xp, Y_J3), (xp, yr)])
    route(c['io'], [(min(xp, x0), yr), (max(xp, x0 + 5.08), yr)])
    route(c['io'], [(x0, yr), (x0, Y_R1)])
    route(c['io'], [(x0 + 5.08, yr), (x0 + 5.08, Y_R1)])
    route('ANODE_' + c['n'], [(x0, Y_R2), (x0, Y_OPTO_IN)])
    route('LEDA_' + c['n'], [(x0 + 5.08, Y_R2), (x0 + 5.08, Y_LED)])
    route('GND', [(x0 + 2.54, Y_OPTO_IN), (x0 + 2.54, Y_GND_BUS)])
    route('GND', [(x0 + 7.62, Y_LED), (x0 + 7.62, Y_GND_BUS)])
    route('J102_%d' % c['j102'], [(x0, Y_OPTO_OUT), (x0, hy(c['hdr'])), (X_J4, hy(c['hdr']))])
    if c is CH[-1]:
        route('REMOTE_COM', [(x0 + 2.54,Y_OPTO_OUT),(75.5,72.55)], 'F.Cu')
        route('REMOTE_COM', [(75.5,72.55),(X_J5_1,72.55),(X_J5_1,Y_EMIT_BUS)])
    else:
        route('REMOTE_COM', [(x0 + 2.54, Y_OPTO_OUT), (x0 + 2.54, Y_EMIT_BUS)])

# ---------------------------------------------------------------------------
# Expand routes into segments + vias
# ---------------------------------------------------------------------------
segments, vias = [], []
tht_xy, smd_rects = set(), []
for f in footprints:
    for name, x, y, size, drill, net, shape in f['pads']:
        if drill:
            tht_xy.add((round(x, 3), round(y, 3)))
        else:
            smd_rects.append((x - size[0] / 2, y - size[1] / 2, x + size[0] / 2, y + size[1] / 2))
def on_tht(p): return (round(p[0], 3), round(p[1], 3)) in tht_xy
def on_smd(p): return any(x0 - 1e-6 <= p[0] <= x1 + 1e-6 and y0 - 1e-6 <= p[1] <= y1 + 1e-6 for x0, y0, x1, y1 in smd_rects)

for net, pts, forced in routes:
    for a, b in zip(pts, pts[1:]):
        if forced:
            L = forced
        elif abs(a[1] - b[1]) < 1e-6:
            L = 'B.Cu'
        elif abs(a[0] - b[0]) < 1e-6:
            L = 'F.Cu'
        else:
            raise ValueError('non-Manhattan segment %s %s' % (a, b))
        segments.append((net, a, b, L))
touch = {}
for net, a, b, L in segments:
    for p in (a, b):
        touch.setdefault((net, round(p[0], 3), round(p[1], 3)), set()).add(L)
for (net, x, y), layers in touch.items():
    if on_tht((x, y)):
        continue
    if on_smd((x, y)):
        if layers != {'F.Cu'}:
            raise ValueError('B.Cu reaches SMD pad at %s' % ((x, y),))
        continue
    vias.append((net, (x, y)))
vias = sorted(set(vias))

def width(net): return PWR if net in POWER_NETS else TRACE

# ---------------------------------------------------------------------------
# Clearance check (shapely)
# ---------------------------------------------------------------------------
def pad_geom(x, y, size, drill):
    from shapely.geometry import Point, box
    if drill:
        return Point(x, y).buffer(size / 2)
    return box(x - size[0] / 2, y - size[1] / 2, x + size[0] / 2, y + size[1] / 2)

def drc():
    from shapely.geometry import Point, LineString
    items = {'F.Cu': [], 'B.Cu': []}
    for f in footprints:
        for name, x, y, size, drill, net, shape in f['pads']:
            g = pad_geom(x, y, size, drill)
            for L in (items if drill else ['F.Cu']):
                items[L].append((net, g, '%s.%s' % (f['ref'], name)))
    for net, pt in vias:
        g = Point(pt).buffer(VIA_SIZE / 2)
        for L in items: items[L].append((net, g, 'via@%s' % (pt,)))
    for net, a, b, L in segments:
        items[L].append((net, LineString([a, b]).buffer(width(net) / 2), 'seg %s %s-%s' % (net, a, b)))
    problems = []
    for L, lst in items.items():
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                n1, g1, d1 = lst[i]; n2, g2, d2 = lst[j]
                if (n1 == n2 and n1 != '') or (n1 == '' and n2 == ''):
                    continue
                dist = g1.distance(g2)
                if dist < CLEAR - 1e-6:
                    problems.append((L, round(dist, 3), d1, d2))
        for n, g, d in lst:
            minx, miny, maxx, maxy = g.bounds
            if minx < 0.5 or miny < 0.5 or maxx > W - 0.5 or maxy > H - 0.5:
                problems.append((L, 'edge', d, ''))
    # nothing of ours under the TMR body except its own pin escapes
    from shapely.geometry import box
    body = box(TMR_BODY[0], TMR_BODY[1], TMR_BODY[0] + TMR_BODY[2], TMR_BODY[1] + TMR_BODY[3])
    for net, a, b, L in segments:
        if net not in TMR_NETS.values() and LineString([a, b]).intersects(body):
            problems.append((L, 'under TMR', net, (a, b)))
    return problems

# ---------------------------------------------------------------------------
# KiCad writer
# ---------------------------------------------------------------------------
def kicad():
    o = []
    o.append('(kicad_pcb (version 20240108) (generator "loopctl_gen") (generator_version "8.0")')
    o.append('  (general (thickness 1.6) (legacy_teardrops no))')
    o.append('  (paper "A4")')
    o.append('  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (32 "B.Adhes" user "B.Adhesive") (33 "F.Adhes" user "F.Adhesive")'
             ' (34 "B.Paste" user) (35 "F.Paste" user) (36 "B.SilkS" user "B.Silkscreen") (37 "F.SilkS" user "F.Silkscreen")'
             ' (38 "B.Mask" user) (39 "F.Mask" user) (40 "Dwgs.User" user "User.Drawings") (41 "Cmts.User" user "User.Comments")'
             ' (44 "Edge.Cuts" user) (45 "Margin" user) (46 "B.CrtYd" user "B.Courtyard") (47 "F.CrtYd" user "F.Courtyard")'
             ' (48 "B.Fab" user) (49 "F.Fab" user))')
    o.append('  (setup (pad_to_mask_clearance 0.05) (allow_soldermask_bridges_in_footprints no)'
             ' (pcbplotparams (layerselection 0x00010fc_ffffffff) (plot_on_all_layers_selection 0x0000000_00000000)))')
    for i, n in enumerate(NETS):
        o.append('  (net %d "%s")' % (i, n))
    for f in footprints:
        ax, ay = f['at']
        o.append('  (footprint "%s" (layer "F.Cu") (uuid "%s") (at %.3f %.3f)' % (f['lib'], U(), ax, ay))
        o.append('    (property "Reference" "%s" (at %.3f %.3f 0) (layer "F.SilkS") (uuid "%s") (effects (font (size 0.9 0.9) (thickness 0.15))))'
                 % (f['ref'], f['ref_at'][0] - ax, f['ref_at'][1] - ay, U()))
        o.append('    (property "Value" "%s" (at 0 2.5 0) (layer "F.Fab") (hide yes) (uuid "%s") (effects (font (size 0.8 0.8) (thickness 0.12))))'
                 % (f['value'], U()))
        o.append('    (attr %s)' % ('through_hole' if any(p[4] for p in f['pads']) else 'smd'))
        for s in f['silk']:
            if s[0] == 'rect':
                _, x, y, w, h = s
                o.append('    (fp_rect (start %.3f %.3f) (end %.3f %.3f) (stroke (width 0.12) (type default)) (fill none) (layer "F.SilkS") (uuid "%s"))'
                         % (x - ax, y - ay, x + w - ax, y + h - ay, U()))
            else:
                _, x, y, r = s
                o.append('    (fp_circle (center %.3f %.3f) (end %.3f %.3f) (stroke (width 0.12) (type default)) (fill none) (layer "F.SilkS") (uuid "%s"))'
                         % (x - ax, y - ay, x + r - ax, y - ay, U()))
        for name, x, y, size, drill, net, shape in f['pads']:
            if name == '':
                o.append('    (pad "" np_thru_hole circle (at %.3f %.3f) (size %.2f %.2f) (drill %.2f) (layers "*.Cu" "*.Mask") (uuid "%s"))'
                         % (x - ax, y - ay, size, size, drill, U()))
            elif drill:
                o.append('    (pad "%s" thru_hole %s (at %.3f %.3f) (size %.2f %.2f) (drill %.2f) (layers "*.Cu" "*.Mask") (remove_unused_layers no) (net %d "%s") (uuid "%s"))'
                         % (name, shape, x - ax, y - ay, size, size, drill, NET[net], net, U()))
            else:
                o.append('    (pad "%s" smd rect (at %.3f %.3f) (size %.2f %.2f) (layers "F.Cu" "F.Paste" "F.Mask") (net %d "%s") (uuid "%s"))'
                         % (name, x - ax, y - ay, size[0], size[1], NET[net], net, U()))
        o.append('  )')
    for (x1, y1, x2, y2) in [(0, 0, W, 0), (W, 0, W, H), (W, H, 0, H), (0, H, 0, 0)]:
        o.append('  (gr_line (start %.2f %.2f) (end %.2f %.2f) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "%s"))' % (x1, y1, x2, y2, U()))
    for key, (x,y,w,h) in [('USB plug + cable allowance',USB_ALLOWANCE), *MATING_ENVELOPES.items()]:
        o.append('  (gr_rect (start %.3f %.3f) (end %.3f %.3f) (stroke (width 0.15) (type dash)) (fill none) (layer "Dwgs.User") (uuid "%s"))' % (x,y,x+w,y+h,U()))
    texts = [
        ('loopctl  K2AAM  v3.1.1', 56, 72.6, 0.9, 'F.SilkS'),
        ('ESP32-DevKitC-32UE   u.FL end ->', 60, 22.0, 0.9, 'F.SilkS'),
        ('<- USB', 39.0, 16.0, 0.8, 'F.SilkS'),
        ('ESP side', 33.0, 49.3, 0.7, 'F.SilkS'), ('control-board side', 33.0, 50.9, 0.7, 'F.SilkS'),
        ('TMR 3-1211', X_TMR - 1.0, 49.0, 0.7, 'F.SilkS'),
        ('K2AAM loopctl v3.1.1 - LZ1AQ AAA-1C mode control', W / 2, 37, 1.1, 'B.SilkS'),
    ]
    texts += [(c['label'], c['x0'] + 8.6, 43.7, 0.6, 'F.SilkS') for c in CH]
    for t, x, y, sz, L in texts:
        o.append('  (gr_text "%s" (at %.2f %.2f 0) (layer "%s") (uuid "%s") (effects (font (size %.2f %.2f) (thickness 0.12))%s))'
                 % (t, x, y, L, U(), sz, sz, ' (justify mirror)' if L == 'B.SilkS' else ''))
    for p, t in J4_LABELS.items():
        o.append('  (gr_text "%s" (at %.2f %.2f 0) (layer "F.SilkS") (uuid "%s") (effects (font (size 0.80 0.80) (thickness 0.1)) (justify right)))'
                 % (t, X_J4 - 3.4, hy(p), U()))
    for k in range(1, 20):
        o.append('  (gr_text "%s" (at %.2f %.2f 90) (layer "F.SilkS") (uuid "%s") (effects (font (size 0.5 0.5) (thickness 0.1)) (justify left)))' % (J2_NAMES[k - 1], kx(k), Y_J2 + 1.4, U()))
        o.append('  (gr_text "%s" (at %.2f %.2f 90) (layer "F.SilkS") (uuid "%s") (effects (font (size 0.5 0.5) (thickness 0.1)) (justify right)))' % (J3_NAMES[k - 1], kx(k), Y_J3 - 1.4, U()))
    o.append('  (gr_line (start 0.5 %.2f) (end %.2f %.2f) (stroke (width 0.2) (type dash)) (layer "F.SilkS") (uuid "%s"))' % (Y_ISO, W - 0.5, Y_ISO, U()))
    for net, a, b, L in segments:
        o.append('  (segment (start %.3f %.3f) (end %.3f %.3f) (width %.2f) (layer "%s") (net %d) (uuid "%s"))'
                 % (a[0], a[1], b[0], b[1], width(net), L, NET[net], U()))
    for net, (x, y) in vias:
        o.append('  (via (at %.3f %.3f) (size %.2f) (drill %.2f) (layers "F.Cu" "B.Cu") (net %d) (uuid "%s"))'
                 % (x, y, VIA_SIZE, VIA_DRILL, NET[net], U()))
    o.append(')')
    return '\n'.join(o)

# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------
def preview(path):
    import matplotlib; matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle, Circle
    fig, ax = plt.subplots(figsize=(11, 10))
    ax.add_patch(Rectangle((0, 0), W, H, fill=True, color='#2d5a27', zorder=0))
    for net, a, b, L in segments:
        ax.plot([a[0], b[0]], [a[1], b[1]], color='#d33' if L == 'F.Cu' else '#39f', lw=1.8 if width(net) == TRACE else 3.2,
                solid_capstyle='round', zorder=2 if L == 'F.Cu' else 1, alpha=.9)
    for net, (x, y) in vias:
        ax.add_patch(Circle((x, y), VIA_SIZE / 2, color='#ccc', zorder=3)); ax.add_patch(Circle((x, y), VIA_DRILL / 2, color='#222', zorder=4))
    for f in footprints:
        for s in f['silk']:
            if s[0] == 'rect': ax.add_patch(Rectangle((s[1], s[2]), s[3], s[4], fill=False, ec='white', lw=0.8, zorder=5))
            else: ax.add_patch(Circle((s[1], s[2]), s[3], fill=False, ec='white', lw=0.8, zorder=5))
        for name, x, y, size, drill, net, shape in f['pads']:
            if drill:
                ax.add_patch(Circle((x, y), size / 2, color='#e8c25a' if name else '#999', zorder=6))
                ax.add_patch(Circle((x, y), drill / 2, color='#111', zorder=7))
            else:
                ax.add_patch(Rectangle((x - size[0] / 2, y - size[1] / 2), size[0], size[1], color='#e8c25a', zorder=6))
        ax.text(f['ref_at'][0], f['ref_at'][1], f['ref'], color='white', fontsize=6, ha='center', va='center', zorder=8)
    for key, (x,y,w,h) in [('USB',USB_ALLOWANCE), *MATING_ENVELOPES.items()]:
        ax.add_patch(Rectangle((x,y),w,h,fill=False,ec='#f6aa49',ls='--',lw=1.2,zorder=9))
    ax.text(19.5,15.7,'USB plug + cable\nplanning allowance',color='#f6aa49',fontsize=6,ha='center',zorder=10)
    ax.plot([0.5, W - 0.5], [Y_ISO, Y_ISO], 'w--', lw=0.8, zorder=5)
    ax.add_patch(Circle(SUPPORT, 2.5, fill=False, ec='orange', ls=':', lw=1, zorder=5))
    ax.text(SUPPORT[0], SUPPORT[1] + 3.6, 'support post', color='orange', fontsize=5, ha='center', zorder=8)
    for c in CH:
        ax.text(c['x0'] + 8.6, 43.7, c['label'], color='#9fd', fontsize=5, ha='center', zorder=8)
    ax.set_xlim(-2, W + 2); ax.set_ylim(H + 2, -2); ax.set_aspect('equal')
    ax.set_title('loopctl v3.1.1 PCB preview: red F.Cu, blue B.Cu (thick = power), top view; orange = mechanical allowances')
    ax.set_facecolor('#dcdcdc')
    plt.tight_layout(); plt.savefig(path, dpi=120)

if __name__ == '__main__':
    import sys, os
    out = sys.argv[1] if len(sys.argv) > 1 else '.'
    print('segments', len(segments), 'vias', len(vias)); print('Run finalize_pcb.py and KiCad DRC after generation.')
    open(os.path.join(out, 'loopctl.kicad_pcb'), 'w').write(kicad())
    preview(os.path.join(out, 'loopctl_pcb_preview.png'))

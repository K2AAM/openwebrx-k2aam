"""loopctl PCB generator: writes a KiCad 8 .kicad_pcb, runs a clearance check, renders a preview.

Board: 80 x 50 mm, 2 layers, all through-hole. Manhattan routing: horizontal
segments on B.Cu, vertical segments on F.Cu, vias at every bend. Origin is the
board's top-left corner; y grows downward (KiCad convention).
"""
import uuid as _uuid
import math

W, H = 80.0, 50.0
TRACE = 0.3
VIA_SIZE, VIA_DRILL = 0.8, 0.4
PAD, DRILL = 1.7, 1.0          # generic THT pad
CLEAR = 0.2                    # our own DRC clearance (OSH Park min is 0.152)

def U(): return str(_uuid.uuid4())

# ----------------------------------------------------------------------------
# Nets
# ----------------------------------------------------------------------------
NETS = ['', 'GND', 'OUT0V', 'IO_AB', 'IO_B', 'IO_A', 'IO_V',
        'ANODE_AB', 'ANODE_B', 'ANODE_A', 'ANODE_V',
        'LEDA_AB', 'LEDA_B', 'LEDA_A', 'LEDA_V',
        'J102_1', 'J102_2', 'J102_3', 'J102_4', '5V', '3V3']
NET = {n: i for i, n in enumerate(NETS)}

# channel table: name, module pin (x), LED slot index, opto row, J2 pin, GPIO number
#   module top row pins at x = 4.0 + 2.54*i : 5V GND 3V3 IO4 IO3 IO2 IO1 IO0
CH = [
    dict(n='AB', io='IO_AB', gpio=4, px=4.0 + 2.54 * 3, slot=0, row=0, j2=1, label='A+B'),
    dict(n='B',  io='IO_B',  gpio=3, px=4.0 + 2.54 * 4, slot=1, row=1, j2=2, label='Loop B'),
    dict(n='A',  io='IO_A',  gpio=1, px=4.0 + 2.54 * 6, slot=2, row=2, j2=3, label='Loop A'),
    dict(n='V',  io='IO_V',  gpio=0, px=4.0 + 2.54 * 7, slot=3, row=3, j2=4, label='Vert'),
]
Y_RUN = [9.9, 10.7, 11.5, 12.3]
X_BUS = [27.0, 28.5, 30.0, 31.5]
X_V = [62.0, 64.0, 66.0, 68.0]
ROW_Y = [20.0 + 7.62 * r for r in range(4)]
SLOT_X = [8.0 + 15.24 * s for s in range(4)]
STRIP_Y = 6.0
J2_X, J2_Y0 = 72.0, 18.0
GND_Y = 9.0
RAIL_Y = 3.2
X_OPTO_GND = 49.91
X_EMIT = 56.5
X_J2_0V = 70.0
Y_0V = 47.0

# ----------------------------------------------------------------------------
# Footprints (as pad lists) and placement
# ----------------------------------------------------------------------------
footprints = []   # dict(ref, value, at, pads=[(name, x, y, size, drill, net, shape)], silk=[...], lib)

def fp(ref, value, lib, at, pads, silk=(), ref_at=(0, -2.2), rot=0):
    footprints.append(dict(ref=ref, value=value, lib=lib, at=at, rot=rot, pads=pads, silk=list(silk), ref_at=ref_at))

# Module socket: two 1x8 female headers
top_names = ['5V', 'GND', '3V3', 'IO4', 'IO3', 'IO2', 'IO1', 'IO0']
bot_names = ['IO5', 'IO6', 'IO7', 'IO8', 'IO9', 'IO10', 'IO20', 'IO21']
top_nets = {'GND': 'GND', 'IO4': 'IO_AB', 'IO3': 'IO_B', 'IO1': 'IO_A', 'IO0': 'IO_V', '5V': '5V', '3V3': '3V3'}
fp('J1', 'ESP32-C3 SuperMini', 'loopctl:SuperMini_2x8', (4.0, 14.0),
   [(str(i + 1), 2.54 * i, 0, PAD, DRILL, top_nets.get(top_names[i], ''), 'rect' if i == 0 else 'circle') for i in range(8)]
   + [(str(i + 9), 2.54 * i, 15.24, PAD, DRILL, '', 'circle') for i in range(8)],
   silk=[('rect', -2.5, -2.5, 20.3, 17.8)], ref_at=(9.0, 7.6))

# Top strip: R(1k) + LED per slot
for c in CH:
    x0 = SLOT_X[c['slot']]
    fp('R%d' % (5 + c['slot']), '1k', 'loopctl:R_axial_7.62', (x0, STRIP_Y),
       [('1', 0, 0, PAD, DRILL, c['io'], 'circle'), ('2', 7.62, 0, PAD, DRILL, 'LEDA_' + c['n'], 'circle')],
       silk=[('rect', 1.6, -0.9, 4.4, 1.8)], ref_at=(3.8, -1.9))
    fp('D%d' % (1 + c['slot']), 'LED 3mm', 'loopctl:LED_3mm', (x0 + 10.16, STRIP_Y),
       [('1', 0, 0, PAD, DRILL, 'LEDA_' + c['n'], 'rect'), ('2', 2.54, 0, PAD, DRILL, 'GND', 'circle')],
       silk=[('circle', 1.27, 0, 1.6)], ref_at=(1.27, -2.3))

# Opto rows: R220 + PC817
for c in CH:
    y = ROW_Y[c['row']]
    fp('R%d' % (1 + c['row']), '220', 'loopctl:R_axial_7.62', (35.5, y),
       [('1', 0, 0, PAD, DRILL, c['io'], 'circle'), ('2', 7.62, 0, PAD, DRILL, 'ANODE_' + c['n'], 'circle')],
       silk=[('rect', 1.6, -0.9, 4.4, 1.8)], ref_at=(3.8, -1.9))
    fp('U%d' % (1 + c['row']), 'PC817', 'loopctl:DIP-4_W7.62', (46.0, y),
       [('1', 0, 0, PAD, DRILL, 'ANODE_' + c['n'], 'rect'), ('2', 0, 2.54, PAD, DRILL, 'GND', 'circle'),
        ('3', 7.62, 2.54, PAD, DRILL, 'OUT0V', 'circle'), ('4', 7.62, 0, PAD, DRILL, 'J102_%d' % c['j2'], 'circle')],
       silk=[('rect', 1.3, -1.6, 5.0, 5.7)], ref_at=(3.81, -2.6))

# J2 pigtail header 1x6
j2_nets = ['J102_1', 'J102_2', 'J102_3', 'J102_4', '', 'OUT0V']
fp('J2', 'to J102', 'loopctl:PinHeader_1x6', (J2_X, J2_Y0),
   [(str(i + 1), 0, 2.54 * i, PAD, DRILL, j2_nets[i], 'rect' if i == 0 else 'circle') for i in range(6)],
   silk=[('rect', -1.27, -1.27, 2.54, 15.24)], ref_at=(0, -2.6))

# Mounting holes
for i, (x, y) in enumerate([(3.5, 3.5), (76.5, 3.5), (3.5, 46.5), (76.5, 46.5)]):
    fp('H%d' % (i + 1), 'M3', 'loopctl:MountingHole_3.2', (x, y), [('', 0, 0, 5.6, 3.2, '', 'circle')], ref_at=(0, -3.6))

# ----------------------------------------------------------------------------
# Routes: list of (net, [(x,y), ...]) polylines; alternating H (B.Cu) / V (F.Cu)
# ----------------------------------------------------------------------------
routes = []
def route(net, pts): routes.append((net, pts))

# GND: LED cathode rail at top, down to the GND pin; opto cathodes via x=49.9
gnd_pin = (4.0 + 2.54, 14.0)
route('GND', [(gnd_pin[0], GND_Y), gnd_pin])                            # vertical x=6.54 from y=9 run to pin
route('GND', [(SLOT_X[0] + 12.7, RAIL_Y), (SLOT_X[3] + 12.7, RAIL_Y)])    # rail
for s in range(4):
    cx = SLOT_X[s] + 12.7
    route('GND', [(cx, STRIP_Y), (cx, RAIL_Y)])                          # cathode up to rail
route('GND', [(gnd_pin[0], GND_Y), (X_OPTO_GND, GND_Y)])                 # y=9 run to opto side
route('GND', [(X_OPTO_GND, RAIL_Y), (X_OPTO_GND, ROW_Y[3] + 2.54)])      # vertical: rail -> y=9 run -> under DIP bodies
for r in range(4):
    route('GND', [(46.0, ROW_Y[r] + 2.54), (X_OPTO_GND, ROW_Y[r] + 2.54)])

# per channel GPIO distribution
for c in CH:
    yr = Y_RUN[c['slot']]; xb = X_BUS[c['slot']]; lx = SLOT_X[c['slot']]; y = ROW_Y[c['row']]
    route(c['io'], [(c['px'], 14.0), (c['px'], yr)])                     # pin up to run
    route(c['io'], [(min(lx, c['px']), yr), (max(lx, xb), yr)])          # the run (B.Cu)
    route(c['io'], [(lx, yr), (lx, STRIP_Y)])                            # up to 1k pad1
    route(c['io'], [(xb, yr), (xb, y), (35.5, y)])                       # down and over to R220 pad1
    route('LEDA_' + c['n'], [(lx + 7.62, STRIP_Y), (lx + 10.16, STRIP_Y)])
    route('ANODE_' + c['n'], [(43.12, y), (46.0, y)])
    # outputs
    xv = X_V[c['row']]; jy = J2_Y0 + 2.54 * (c['j2'] - 1)
    route('J102_%d' % c['j2'], [(53.62, y), (xv, y), (xv, jy), (J2_X, jy)])
    route('OUT0V', [(53.62, y + 2.54), (X_EMIT, y + 2.54)])
route('OUT0V', [(X_EMIT, ROW_Y[0] + 2.54), (X_EMIT, Y_0V), (X_J2_0V, Y_0V), (X_J2_0V, J2_Y0 + 2.54 * 5), (J2_X, J2_Y0 + 2.54 * 5)])

# ----------------------------------------------------------------------------
# Expand routes into segments + vias
# ----------------------------------------------------------------------------
segments, vias = [], []
pad_xy = set()
for f in footprints:
    for p in f['pads']:
        pad_xy.add((round(f['at'][0] + p[1], 3), round(f['at'][1] + p[2], 3)))

def is_pad(pt): return (round(pt[0], 3), round(pt[1], 3)) in pad_xy

for net, pts in routes:
    for a, b in zip(pts, pts[1:]):
        if abs(a[1] - b[1]) < 1e-6:
            segments.append((net, a, b, 'B.Cu'))
        elif abs(a[0] - b[0]) < 1e-6:
            segments.append((net, a, b, 'F.Cu'))
        else:
            raise ValueError('non-Manhattan segment %s %s' % (a, b))
# a via at every route endpoint/bend that is not a pad and touches both layers
touch = {}
for net, a, b, layer in segments:
    for p in (a, b):
        k = (net, round(p[0], 3), round(p[1], 3))
        touch.setdefault(k, set()).add(layer)
for (net, x, y), layers in touch.items():
    if is_pad((x, y)):
        continue
    # junction points shared by H and V runs of the same net, or a dangling V/H end: give it a via
    vias.append((net, (x, y)))
# merge duplicate vias
vias = sorted(set(vias))

# ----------------------------------------------------------------------------
# Clearance check (shapely)
# ----------------------------------------------------------------------------
def drc():
    from shapely.geometry import Point, LineString
    items = {'F.Cu': [], 'B.Cu': []}
    for f in footprints:
        for name, x, y, size, drill, net, shape in f['pads']:
            geom = Point(f['at'][0] + x, f['at'][1] + y).buffer(size / 2)
            for L in items: items[L].append((net, geom, '%s.%s' % (f['ref'], name)))
    for net, pt in vias:
        geom = Point(pt).buffer(VIA_SIZE / 2)
        for L in items: items[L].append((net, geom, 'via@%s' % (pt,)))
    for net, a, b, L in segments:
        items[L].append((net, LineString([a, b]).buffer(TRACE / 2), 'seg %s-%s' % (a, b)))
    problems = []
    for L, lst in items.items():
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                n1, g1, d1 = lst[i]; n2, g2, d2 = lst[j]
                if n1 == n2 and n1 != '':
                    continue
                if n1 == '' and n2 == '' :
                    continue
                dist = g1.distance(g2)
                if dist < CLEAR:
                    problems.append((L, round(dist, 3), n1, d1, n2, d2))
    # board edge
    for L, lst in items.items():
        for n, g, d in lst:
            minx, miny, maxx, maxy = g.bounds
            if minx < 0.5 or miny < 0.5 or maxx > W - 0.5 or maxy > H - 0.5:
                problems.append((L, 'edge', n, d, '', ''))
    return problems

# ----------------------------------------------------------------------------
# KiCad writer
# ----------------------------------------------------------------------------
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
    # footprints
    for f in footprints:
        ax, ay = f['at']
        o.append('  (footprint "%s" (layer "F.Cu") (uuid "%s") (at %.3f %.3f)' % (f['lib'], U(), ax, ay))
        o.append('    (property "Reference" "%s" (at %.3f %.3f 0) (layer "F.SilkS") (uuid "%s") (effects (font (size 0.9 0.9) (thickness 0.15))))'
                 % (f['ref'], f['ref_at'][0], f['ref_at'][1], U()))
        o.append('    (property "Value" "%s" (at 0 2.5 0) (layer "F.Fab") (hide yes) (uuid "%s") (effects (font (size 0.8 0.8) (thickness 0.12))))'
                 % (f['value'], U()))
        o.append('    (attr through_hole)')
        for s in f['silk']:
            if s[0] == 'rect':
                _, x, y, w, h = s
                o.append('    (fp_rect (start %.3f %.3f) (end %.3f %.3f) (stroke (width 0.12) (type default)) (fill none) (layer "F.SilkS") (uuid "%s"))'
                         % (x, y, x + w, y + h, U()))
            elif s[0] == 'circle':
                _, x, y, r = s
                o.append('    (fp_circle (center %.3f %.3f) (end %.3f %.3f) (stroke (width 0.12) (type default)) (fill none) (layer "F.SilkS") (uuid "%s"))'
                         % (x, y, x + r, y, U()))
        for name, x, y, size, drill, net, shape in f['pads']:
            if name == '':
                o.append('    (pad "" np_thru_hole circle (at %.3f %.3f) (size %.2f %.2f) (drill %.2f) (layers "*.Cu" "*.Mask") (uuid "%s"))'
                         % (x, y, size, size, drill, U()))
            else:
                o.append('    (pad "%s" thru_hole %s (at %.3f %.3f) (size %.2f %.2f) (drill %.2f) (layers "*.Cu" "*.Mask") (remove_unused_layers no) (net %d "%s") (uuid "%s"))'
                         % (name, shape, x, y, size, size, drill, NET[net], net, U()))
        o.append('  )')
    # board outline
    for (x1, y1, x2, y2) in [(0, 0, W, 0), (W, 0, W, H), (W, H, 0, H), (0, H, 0, 0)]:
        o.append('  (gr_line (start %.2f %.2f) (end %.2f %.2f) (stroke (width 0.1) (type default)) (layer "Edge.Cuts") (uuid "%s"))' % (x1, y1, x2, y2, U()))
    # silkscreen text
    texts = [
        ('loopctl  K2AAM  v1.0', 40, 48.6, 1.0, 'F.SilkS'),
        ('USB-C', 1.5, 9.4, 0.7, 'F.SilkS'),
        ('ESP32-C3 SuperMini  USB this end, label up', 14, 32.9, 0.7, 'F.SilkS'),
        ('A+B', SLOT_X[0] + 11.27, 2.0, 0.7, 'F.SilkS'), ('B', SLOT_X[1] + 11.27, 2.0, 0.7, 'F.SilkS'),
        ('A', SLOT_X[2] + 11.27, 2.0, 0.7, 'F.SilkS'), ('VERT', SLOT_X[3] + 11.27, 2.0, 0.7, 'F.SilkS'),
        ('ESP side', 40, 16.5, 0.7, 'F.SilkS'), ('J102 side', 60, 16.5, 0.7, 'F.SilkS'),
        ('1 A+B', 76.2, 18.0, 0.6, 'F.SilkS'), ('2 B', 76.2, 20.54, 0.6, 'F.SilkS'), ('3 A', 76.2, 23.08, 0.6, 'F.SilkS'),
        ('4 VERT', 76.2, 25.62, 0.6, 'F.SilkS'), ('5 n/c', 76.2, 28.16, 0.6, 'F.SilkS'), ('6 0V', 76.2, 30.7, 0.6, 'F.SilkS'),
        ('to J102', 72.0, 35.0, 0.7, 'F.SilkS'),
        ('K2AAM loopctl - LZ1AQ AAA-1C mode control', 40, 25, 1.2, 'B.SilkS'),
    ]
    for t, x, y, sz, L in texts:
        o.append('  (gr_text "%s" (at %.2f %.2f 0) (layer "%s") (uuid "%s") (effects (font (size %.2f %.2f) (thickness 0.12))%s))'
                 % (t, x, y, L, U(), sz, sz, ' (justify mirror)' if L == 'B.SilkS' else ''))
    # pin name labels for the module rows
    for i, n in enumerate(top_names):
        o.append('  (gr_text "%s" (at %.2f %.2f 90) (layer "F.SilkS") (uuid "%s") (effects (font (size 0.55 0.55) (thickness 0.1))))' % (n, 4.0 + 2.54 * i, 17.6, U()))
    for i, n in enumerate(bot_names):
        o.append('  (gr_text "%s" (at %.2f %.2f 90) (layer "F.SilkS") (uuid "%s") (effects (font (size 0.55 0.55) (thickness 0.1))))' % (n, 4.0 + 2.54 * i, 25.6, U()))
    # isolation slot marker (silk line) between ESP side and J102 side under the optos
    o.append('  (gr_line (start 51.8 17.5) (end 51.8 47.5) (stroke (width 0.2) (type dash)) (layer "F.SilkS") (uuid "%s"))' % U())
    for net, a, b, L in segments:
        o.append('  (segment (start %.3f %.3f) (end %.3f %.3f) (width %.2f) (layer "%s") (net %d) (uuid "%s"))'
                 % (a[0], a[1], b[0], b[1], TRACE, L, NET[net], U()))
    for net, (x, y) in vias:
        o.append('  (via (at %.3f %.3f) (size %.2f) (drill %.2f) (layers "F.Cu" "B.Cu") (net %d) (uuid "%s"))'
                 % (x, y, VIA_SIZE, VIA_DRILL, NET[net], U()))
    o.append(')')
    return '\n'.join(o)

# ----------------------------------------------------------------------------
# Preview
# ----------------------------------------------------------------------------
def preview(path):
    import matplotlib; matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle, Circle
    fig, ax = plt.subplots(figsize=(12, 7.5))
    ax.add_patch(Rectangle((0, 0), W, H, fill=True, color='#2d5a27', zorder=0))
    for net, a, b, L in segments:
        ax.plot([a[0], b[0]], [a[1], b[1]], color='#d33' if L == 'F.Cu' else '#39f', lw=2.2, solid_capstyle='round', zorder=2 if L == 'F.Cu' else 1, alpha=.9)
    for net, (x, y) in vias:
        ax.add_patch(Circle((x, y), VIA_SIZE / 2, color='#ccc', zorder=3)); ax.add_patch(Circle((x, y), VIA_DRILL / 2, color='#222', zorder=4))
    for f in footprints:
        ax0, ay0 = f['at']
        for s in f['silk']:
            if s[0] == 'rect': ax.add_patch(Rectangle((ax0 + s[1], ay0 + s[2]), s[3], s[4], fill=False, ec='white', lw=0.8, zorder=5))
            else: ax.add_patch(Circle((ax0 + s[1], ay0 + s[2]), s[3], fill=False, ec='white', lw=0.8, zorder=5))
        for name, x, y, size, drill, net, shape in f['pads']:
            ax.add_patch(Circle((ax0 + x, ay0 + y), size / 2, color='#e8c25a' if name else '#999', zorder=6))
            ax.add_patch(Circle((ax0 + x, ay0 + y), drill / 2, color='#111', zorder=7))
        ax.text(ax0 + f['ref_at'][0], ay0 + f['ref_at'][1], f['ref'], color='white', fontsize=6, ha='center', va='center', zorder=8)
    ax.plot([51.8, 51.8], [17.5, 47.5], 'w--', lw=0.8, zorder=5)
    ax.set_xlim(-2, W + 2); ax.set_ylim(H + 2, -2); ax.set_aspect('equal'); ax.set_title('loopctl PCB preview — red: F.Cu (vertical), blue: B.Cu (horizontal), top view')
    ax.set_facecolor('#dcdcdc')
    plt.tight_layout(); plt.savefig(path, dpi=130)

if __name__ == '__main__':
    import sys, os
    out = sys.argv[1] if len(sys.argv) > 1 else '.'
    probs = drc()
    print('segments', len(segments), 'vias', len(vias), 'DRC problems', len(probs))
    for p in probs[:40]: print('  ', p)
    open(os.path.join(out, 'loopctl.kicad_pcb'), 'w').write(kicad())
    preview(os.path.join(out, 'loopctl_pcb_preview.png'))
    # connectivity: every net's items must form one connected component
    from shapely.geometry import Point, LineString
    from shapely.ops import unary_union
    for net in NETS[1:]:
        geoms = []
        for f in footprints:
            for name, x, y, size, drill, n, shape in f['pads']:
                if n == net: geoms.append(Point(f['at'][0] + x, f['at'][1] + y).buffer(size / 2))
        for n, (x, y) in vias:
            if n == net: geoms.append(Point(x, y).buffer(VIA_SIZE / 2))
        for n, a, b, L in segments:
            if n == net: geoms.append(LineString([a, b]).buffer(TRACE / 2))
        u = unary_union(geoms)
        parts = len(u.geoms) if hasattr(u, 'geoms') else 1
        if parts != 1 and net not in ('5V', '3V3'): print('NET %s is split into %d islands' % (net, parts))

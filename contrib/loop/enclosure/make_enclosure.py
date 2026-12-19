"""Combined housing: LZ1AQ AAA-1C control board + loopctl v3 board, side by side.

Writes loopctl_combined_base / loopctl_combined_lid (.stl and .3mf) next to this script.
Needs trimesh and manifold3d (pip install trimesh manifold3d).

Coordinates: outer box corner at origin, x along the length, y from the front wall
to the back wall, z up. Two compartments, same inside length (116 mm). The left
30 mm of both is a connector bay, so every cable plugs in from outside and the lid
never has to come off:

  left end wall      shielded keystone (Cat6 from the loop) in the front bay,
                     panel-mount USB-C (reflash the DevKitC) in the back bay
  front wall, bay    two binding posts for 13.8 V from the station supply

  front (y 2..48)    control board. Reproduces the LZ1AQ bottom shell v1.0 from
                     measurements: 9 mm standoffs on a 69.7 x 25.7 mm pattern and the
                     12.5 mm BNC hole in the right wall at the same height.
  divider (y 48..50) line it with copper tape tied to the control board's 0 V; a notch
                     at its right end passes the internal harness (J102 lines, 13.8 V).
  back (y 50..126)   loopctl v3 board (84 x 74 mm) on 9 mm standoffs, SMA bulkhead for
                     the DevKitC-32UE's antenna in the right wall.

The flat lid has screw ears at six bosses, a locating lip per compartment, light holes
over the four LEDs and recessed labels (VERT, A, B, A+B) beside them.
"""
import os
import numpy as np, trimesh
from trimesh.creation import box, cylinder, extrude_polygon
from shapely.geometry import Polygon
from shapely import affinity

OUT = os.path.dirname(os.path.abspath(__file__)) + '/'
WALL, FLOOR, LID = 2.0, 2.0, 2.0
BASE_H = 30.0                                  # same as the LZ1AQ shell, so the BNC height matches
BAY = 30.0                                     # connector bay at the left end of both compartments
IN_X = 86.0 + BAY
A_Y0, A_Y1 = WALL, WALL + 46.0                 # control board compartment
D_Y0, D_Y1 = A_Y1, A_Y1 + 2.0                  # divider
B_Y0, B_Y1 = D_Y1, D_Y1 + 76.0                 # loopctl compartment
OW, OH = IN_X + 2 * WALL, B_Y1 + WALL          # 120 x 128
STANDOFF_TOP = FLOOR + 9.0                     # both boards sit 9 mm above the floor
BOSS_D, BOSS_HOLE = 8.0, 2.6
BOSSES = [(0, 0), (OW, 0), (0, (D_Y0 + D_Y1) / 2), (OW, (D_Y0 + D_Y1) / 2), (0, OH), (OW, OH)]
SEC = 64

# front compartment: LZ1AQ shell features (their inner corner (10, 6) maps to ours (2 + BAY, 2))
def lz(x, y): return (x - 8.0 + BAY, y - 4.0)
A_STANDOFFS = [lz(21.9, 16.34), lz(91.6, 16.34), lz(21.9, 42.04), lz(91.6, 42.04)]
BNC = (lz(0, 29.6)[1], 19.6, 12.5)             # (y, z, diameter) in the right wall

# back compartment: loopctl v3 board, its (bx, by) -> box (3 + BAY + bx, B_Y1 - 1 - by)
PCB_W, PCB_H = 84.0, 74.0
def pcb(bx, by): return (WALL + 1.0 + BAY + bx, B_Y1 - 1.0 - by)
B_STANDOFFS = [pcb(3.5, 3.5), pcb(3.5, 70.5), pcb(30.0, 70.5)]
B_SUPPORT = pcb(80.5, 38.5)                    # post without a screw, under the board's right side
LEDS = [(pcb(x0 + 6.35, 45.8), lab) for x0, lab in ((40.0, 'VERT'), (50.5, 'A'), (61.0, 'B'), (71.5, 'A+B'))]
SMA = (pcb(0, 40.0)[1], 20.0, 6.5)             # (y, z, diameter) in the right wall
NOTCH = (OW - WALL - 14.0, OW - WALL, 20.0)    # divider pass-through: x0, x1, bottom z

# connector panel. Keystone cutout per Metz Connect / CommScope: 14.9 x 19.4 mm in a 1.5 mm panel.
KEYSTONE = dict(y=(A_Y0 + A_Y1) / 2, z=16.0, w=14.9, h=19.4, panel=1.5, pocket=(24.0, 26.0))
# USB-C panel jack: sized for SparkFun CAB-15455 (M3 holes 18 mm apart). Change for another part.
USBC = dict(y=pcb(0, 16.0)[1], z=18.0, w=11.0, h=5.2, hole=3.2, pitch=18.0)
# binding posts for the supply, through the front wall of the bay; 19.05 mm = dual banana spacing
POSTS = dict(x=(12.0, 12.0 + 19.05), z=16.0, d=6.5, labels=('+', '−'))

def cyl(d, z0, z1, x, y):
    c = cylinder(radius=d / 2, height=z1 - z0, sections=SEC); c.apply_translation([x, y, (z0 + z1) / 2]); return c
def xcyl(d, x0, x1, y, z):
    c = cylinder(radius=d / 2, height=x1 - x0, sections=SEC)
    c.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0])); c.apply_translation([(x0 + x1) / 2, y, z]); return c
def ycyl(d, y0, y1, x, z):
    c = cylinder(radius=d / 2, height=y1 - y0, sections=SEC)
    c.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0])); c.apply_translation([x, (y0 + y1) / 2, z]); return c
def bx(x0, y0, z0, x1, y1, z1):
    b = box(extents=[x1 - x0, y1 - y0, z1 - z0]); b.apply_translation([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2]); return b
def union(parts): return trimesh.boolean.union(parts, engine='manifold')
def diff(a, parts): return trimesh.boolean.difference([a] + parts, engine='manifold')

def text_solid(s, size, cx, cy, depth):
    from matplotlib.textpath import TextPath
    from matplotlib.font_manager import FontProperties
    tp = TextPath((0, 0), s, size=size, prop=FontProperties(family='DejaVu Sans', weight='bold'))
    shape = None
    for ring in tp.to_polygons():
        if len(ring) < 3: continue
        p = Polygon(ring).buffer(0)
        shape = p if shape is None else shape.symmetric_difference(p)   # even-odd: holes in A, B
    minx, miny, maxx, maxy = shape.bounds
    shape = affinity.translate(shape, cx - (minx + maxx) / 2, cy - (miny + maxy) / 2)
    geoms = getattr(shape, 'geoms', [shape])
    return [extrude_polygon(g, depth) for g in geoms]

def wall_text(s, size, u, v, depth, face):
    """Text recessed into an outside wall, readable from outside.
    face 'front': wall y=0, u along +x. face 'left': wall x=0, u along y (text reads toward -y)."""
    out = []
    for t in text_solid(s, size, 0, 0, depth + 0.1):
        t.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))    # up -> +z, depth -> -y
        t.apply_translation([0, depth, 0])                                                 # now spans y -0.1..depth
        if face == 'left':
            t.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [0, 0, 1]))  # +x -> -y, +y -> +x
            t.apply_translation([0, u, v])
        else:
            t.apply_translation([u, 0, v])
        out.append(t)
    return out

# ---------------- base ----------------
base = bx(0, 0, 0, OW, OH, BASE_H)
base = diff(base, [bx(WALL, A_Y0, FLOOR, OW - WALL, A_Y1, BASE_H + 1), bx(WALL, B_Y0, FLOOR, OW - WALL, B_Y1, BASE_H + 1)])
parts = [base]
parts += [cyl(BOSS_D, 0, BASE_H, x, y) for x, y in BOSSES]
parts += [cyl(6.0, FLOOR - 0.1, STANDOFF_TOP, x, y) for x, y in A_STANDOFFS + B_STANDOFFS]
parts.append(cyl(5.0, FLOOR - 0.1, STANDOFF_TOP, *B_SUPPORT))
base = union(parts)
cuts = [cyl(BOSS_HOLE, BASE_H - 10, BASE_H + 1, x, y) for x, y in BOSSES]
cuts += [cyl(2.6, FLOOR + 1.0, STANDOFF_TOP + 1, x, y) for x, y in A_STANDOFFS + B_STANDOFFS]
K = KEYSTONE
cuts.append(bx(-1, K['y'] - K['w'] / 2, K['z'] - K['h'] / 2, WALL + 1, K['y'] + K['w'] / 2, K['z'] + K['h'] / 2))
cuts.append(bx(K['panel'], K['y'] - K['pocket'][0] / 2, K['z'] - K['pocket'][1] / 2, WALL + 1,
               K['y'] + K['pocket'][0] / 2, K['z'] + K['pocket'][1] / 2))     # thin the wall to 1.5 mm for the latch
u = USBC
r = u['h'] / 2
cuts += [xcyl(u['h'], -1, WALL + 1, u['y'] + dy, u['z']) for dy in (-(u['w'] / 2 - r), u['w'] / 2 - r)]
cuts.append(bx(-1, u['y'] - u['w'] / 2 + r, u['z'] - r, WALL + 1, u['y'] + u['w'] / 2 - r, u['z'] + r))
cuts += [xcyl(u['hole'], -1, WALL + 1, u['y'] + dy, u['z']) for dy in (-u['pitch'] / 2, u['pitch'] / 2)]
cuts += [ycyl(POSTS['d'], -1, WALL + 1, x, POSTS['z']) for x in POSTS['x']]
cuts.append(xcyl(BNC[2], OW - WALL - 0.5, OW + 1, BNC[0], BNC[1]))
cuts.append(xcyl(SMA[2], OW - WALL - 0.5, OW + 1, SMA[0], SMA[1]))
cuts.append(bx(NOTCH[0], D_Y0 - 0.5, NOTCH[2], NOTCH[1], D_Y1 + 0.5, BASE_H + 1))
TD = 0.6                                       # depth of wall labels
for x, lab in zip(POSTS['x'], POSTS['labels']):
    cuts += wall_text(lab, 6.0, x, POSTS['z'] + 8.5, TD, 'front')
cuts += wall_text('13.8 V', 3.5, (POSTS['x'][0] + POSTS['x'][1]) / 2, POSTS['z'] - 8.0, TD, 'front')
cuts += wall_text('LOOP Cat6', 2.5, K['y'], K['z'] + K['h'] / 2 + 2.0, TD, 'left')
cuts += wall_text('USB', 3.5, u['y'], u['z'] + 6.0, TD, 'left')
base = diff(base, cuts)
print('base watertight', base.is_watertight, 'extents', np.round(base.extents, 1))
base.export(OUT + 'loopctl_combined_base.stl'); base.export(OUT + 'loopctl_combined_base.3mf')

# ---------------- lid ----------------
lid = union([bx(0, 0, 0, OW, OH, LID)] + [cyl(BOSS_D, 0, LID, x, y) for x, y in BOSSES])
lips = []
for y0, y1 in ((A_Y0, A_Y1), (B_Y0, B_Y1)):    # locating lip just inside each compartment
    lips.append(diff(bx(WALL + 0.2, y0 + 0.2, -2.0, OW - WALL - 0.2, y1 - 0.2, 0.1),
                     [bx(WALL + 1.8, y0 + 1.8, -3, OW - WALL - 1.8, y1 - 1.8, 1)]))
lid = union([lid] + lips)
cuts = [cyl(3.4, -3, LID + 1, x, y) for x, y in BOSSES]
cuts += [cyl(6.5, LID - 1.0, LID + 1, x, y) for x, y in BOSSES]          # shallow counterbore for the heads
cuts += [cyl(3.4, -3, LID + 1, x, y) for (x, y), _ in LEDS]              # LED light holes
cuts.append(bx(NOTCH[0], D_Y0 - 0.2, -3, NOTCH[1], D_Y1 + 0.2, 0.05))    # lip clear of the harness
DEPTH = 0.6
for (x, y), lab in LEDS:                                                  # labels toward the front, under each hole
    for t in text_solid(lab, 3.0, x, y - 4.6, DEPTH + 0.1):
        t.apply_translation([0, 0, LID - DEPTH]); cuts.append(t)
for t in text_solid('LOOP MODE', 3.0, (LEDS[0][0][0] + LEDS[-1][0][0]) / 2, LEDS[0][0][1] + 5.0, DEPTH + 0.1):
    t.apply_translation([0, 0, LID - DEPTH]); cuts.append(t)
lid = diff(lid, cuts)
print('lid watertight', lid.is_watertight, 'extents', np.round(lid.extents, 1))
lid.export(OUT + 'loopctl_combined_lid.stl'); lid.export(OUT + 'loopctl_combined_lid.3mf')

if __name__ == '__main__':
    print('outer %.0f x %.0f x %.0f mm (+%.0f lid); BNC y=%.1f z=%.1f; SMA y=%.1f z=%.1f'
          % (OW, OH, BASE_H, LID, BNC[0], BNC[1], SMA[0], SMA[1]))

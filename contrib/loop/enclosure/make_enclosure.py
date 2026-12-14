"""loopctl enclosure: base + lid STLs for the 80 x 50 mm PCB with an ESP32-C3 SuperMini.

Coordinates: outer box corner at origin, z up. Board sits at cavity offset
(OFF, OFF) so board (0,0) is at outer (OFF, OFF).
"""
import numpy as np, trimesh
from trimesh.creation import box, cylinder

OUT = '/home/claude/work/loopctl/enclosure/'
WALL, FLOOR, LID = 2.0, 2.0, 2.0
BOARD_W, BOARD_H, BOARD_T = 80.0, 50.0, 1.6
GAP = 1.0                      # board to cavity wall
POST_D = 6.0                   # lid screw posts in the cavity corners
OFF = WALL + POST_D + GAP      # board origin inside the outer box (9 mm)
CAV_W = BOARD_W + 2 * GAP + 2 * POST_D
CAV_H = BOARD_H + 2 * GAP + 2 * POST_D
OW, OH = CAV_W + 2 * WALL, CAV_H + 2 * WALL        # 98 x 68
STANDOFF = 5.0                                     # under the board
BOARD_TOP = FLOOR + STANDOFF + BOARD_T             # 8.6
INNER_H = 16.0                                     # above board top
LID_Z = BOARD_TOP + INNER_H                        # lid underside, 24.6
BASE_H = LID_Z                                     # base outer height (lid sits on top)
SEC = 64

def cyl(d, z0, z1, x, y):
    c = cylinder(radius=d / 2, height=z1 - z0, sections=SEC); c.apply_translation([x, y, (z0 + z1) / 2]); return c
def bx(x0, y0, z0, x1, y1, z1):
    b = box(extents=[x1 - x0, y1 - y0, z1 - z0]); b.apply_translation([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2]); return b
def union(parts): return trimesh.boolean.union(parts, engine='manifold')
def diff(a, parts): return trimesh.boolean.difference([a] + parts, engine='manifold')

board_holes = [(3.5, 3.5), (76.5, 3.5), (3.5, 46.5), (76.5, 46.5)]
PIN = 0.6  # posts sink into the walls so the union has no tangent edges
post_xy = [(WALL + POST_D / 2 - PIN, WALL + POST_D / 2 - PIN), (OW - WALL - POST_D / 2 + PIN, WALL + POST_D / 2 - PIN),
           (WALL + POST_D / 2 - PIN, OH - WALL - POST_D / 2 + PIN), (OW - WALL - POST_D / 2 + PIN, OH - WALL - POST_D / 2 + PIN)]
led_xy = [(OFF + 8.0 + 15.24 * s + 11.27, OFF + 6.0) for s in range(4)]
usb_y = OFF + 14.0 + 7.62                      # between the two module rows
usb_z = BOARD_TOP + 8.5 + 1.6 + 1.6             # header + module pcb + half connector
j2_y = OFF + 18.0 + 2.54 * 2.5                  # centre of the 1x6 header

# ---------------- base ----------------
base = bx(0, 0, 0, OW, OH, BASE_H)
base = diff(base, [bx(WALL, WALL, FLOOR, OW - WALL, OH - WALL, BASE_H + 1)])
parts = [base]
for (x, y) in post_xy:                                   # lid posts, floor to lid
    parts.append(cyl(POST_D, FLOOR - 0.1, LID_Z, x, y))
for (x, y) in board_holes:                               # board standoffs
    parts.append(cyl(6.0, FLOOR - 0.1, FLOOR + STANDOFF, OFF + x, OFF + y))
base = union(parts)
cuts = []
for (x, y) in post_xy:
    cuts.append(cyl(2.5, LID_Z - 8, LID_Z + 1, x, y))     # M3 self-tap, 8 mm deep
for (x, y) in board_holes:
    cuts.append(cyl(2.5, FLOOR + 1.0, FLOOR + STANDOFF + 1, OFF + x, OFF + y))
# USB-C cutout, left wall: 14 wide (y) x 8 tall (z)
cuts.append(bx(-1, usb_y - 7, usb_z - 4, WALL + 1, usb_y + 7, usb_z + 4))
# pigtail notch, right wall, open to the top: 10 wide, from above the board down
cuts.append(bx(OW - WALL - 1, j2_y - 5, BOARD_TOP + 4, OW + 1, j2_y + 5, BASE_H + 1))
# two small vent slots in the floor under the module (optional, harmless)
for dy in (-6, 6):
    cuts.append(bx(OFF + 8, usb_y + dy - 1, -1, OFF + 22, usb_y + dy + 1, FLOOR + 1))
base = diff(base, cuts)
print('base watertight', base.is_watertight, 'extents', np.round(base.extents, 1))
base.export(OUT + 'loopctl_box_base.stl')

# ---------------- lid ----------------
lid = bx(0, 0, 0, OW, OH, LID)
lip = diff(bx(WALL + 0.2, WALL + 0.2, -2.0, OW - WALL - 0.2, OH - WALL - 0.2, 0.1),
           [bx(WALL + 2.2, WALL + 2.2, -3, OW - WALL - 2.2, OH - WALL - 2.2, 1)])
lip = diff(lip, [cyl(POST_D + 1.0, -3, 1, x, y) for (x, y) in post_xy])   # clear the posts
lid = union([lid, lip])
cuts = [cyl(3.4, -3, LID + 1, x, y) for (x, y) in post_xy]                 # screw clearance
cuts += [cyl(6.5, LID - 1.0, LID + 1, x, y) for (x, y) in post_xy]         # shallow counterbore for the head
cuts += [cyl(3.4, -3, LID + 1, x, y) for (x, y) in led_xy]                 # LED light holes
# pigtail notch continues into the lid edge so the cable isn't pinched
cuts.append(bx(OW - WALL - 2.4, j2_y - 5, -3, OW + 1, j2_y + 5, -0.05))
lid = diff(lid, cuts)
print('lid watertight', lid.is_watertight, 'extents', np.round(lid.extents, 1))
lid.export(OUT + 'loopctl_box_lid.stl')

# a quick render for the chat
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
fig, axs = plt.subplots(1, 2, figsize=(14, 5))
for ax, (m, title, zc) in zip(axs, [(base, 'base, section at z=12 (looking down)', 12.0), (lid, 'lid, section at z=1 (looking down)', 1.0)]):
    s = m.section(plane_origin=[0, 0, zc], plane_normal=[0, 0, 1])
    for e in s.discrete: ax.plot(e[:, 0], e[:, 1], 'k-', lw=0.8)
    if 'base' in title:
        ax.add_patch(plt.Rectangle((OFF, OFF), BOARD_W, BOARD_H, fill=False, ec='tab:blue', ls='--'))
        for (x, y) in led_xy: ax.plot(x, y, 'ro', ms=4)
    ax.set_aspect('equal'); ax.set_title(title); ax.grid(alpha=.3)
plt.tight_layout(); plt.savefig(OUT + 'enclosure_sections.png', dpi=80)
print('USB cutout centre z=%.1f y=%.1f; lid underside z=%.1f; outer %.0f x %.0f x %.1f (+%.0f lid)' % (usb_z, usb_y, LID_Z, OW, OH, BASE_H, LID))

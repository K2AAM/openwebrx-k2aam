#!/usr/bin/env python3
"""Run with KiCad's Python (e.g. /usr/bin/python3 under Debian).
Fill separate ground domains and create the board's local footprint library.
Run after gen_pcb.py. Re-running on an already finalized board is harmless.
"""
import pcbnew as p
from pathlib import Path
import sys
root = Path(__file__).resolve().parent
file = root/'loopctl.kicad_pcb'
b = p.LoadBoard(str(file))
mm=p.FromMM
def xy(x,y): return p.VECTOR2I(mm(x),mm(y))
# Do not rely on copper beneath DC/DC isolation barrier. 2mm blank transverse strip.
for z in list(b.Zones()): b.Remove(z)
for net,points in (
    ('GND',[(.5,.5),(83.5,.5),(83.5,49),(13,49),(13,37),(.5,37)]),
    ('CB0V',[(13,51),(83.5,51),(83.5,73.5),(.5,73.5),(.5,62),(13,62)])):
    for layer in (p.F_Cu,p.B_Cu):
        z=p.ZONE(b); z.SetLayer(layer); z.SetNetCode(b.FindNet(net).GetNetCode())
        z.SetLocalClearance(mm(.35)); z.SetMinThickness(mm(.22))
        z.SetPadConnection(p.ZONE_CONNECTION_THERMAL)
        z.SetThermalReliefGap(mm(.35)); z.SetThermalReliefSpokeWidth(mm(.35))
        z.SetIslandRemovalMode(p.ISLAND_REMOVAL_MODE_ALWAYS)
        chain=p.SHAPE_LINE_CHAIN()
        for q in points: chain.Append(xy(*q))
        chain.SetClosed(True); z.AddPolygon(chain); b.Add(z)
# Remove crowded inherited silkscreen from fabrication layers; retain on Fab and assembly PDF.
for d in list(b.GetDrawings()):
    if d.GetLayer() in (p.F_SilkS,p.B_SilkS): d.SetLayer(p.F_Fab if d.GetLayer()==p.F_SilkS else p.B_Fab)
for f in b.GetFootprints():
    f.Reference().SetLayer(p.F_Fab)
    for d in f.GraphicalItems():
        if d.GetLayer()==p.F_SilkS: d.SetLayer(p.F_Fab)
    if f.GetReference() in ('U1','U2','U3','U4'):
        f.Reference().SetLayer(p.F_SilkS)
        f.Reference().SetTextSize(xy(.9,.9))
    if f.GetReference()=='U5':
        f.Reference().SetLayer(p.F_SilkS)
# Clear, sparse markings in open board spaces. Pin 1 pads are square.
def legend(t,x,y,size=1.,layer=p.F_SilkS):
    d=p.PCB_TEXT(b); d.SetText(t); d.SetPosition(xy(x,y)); d.SetTextSize(xy(size,size)); d.SetTextThickness(mm(.15));d.SetLayer(layer)
    if layer == p.B_SilkS: d.SetMirrored(True)
    b.Add(d)
legend('K2AAM LOOPCTL v3.1.1',19,22.0,.9)
legend('RUN / USB',17,36.5,.85)
legend('5V',12,14.3,.85)
legend('GND',12,20.3,.85)
legend('3V3',12,3.7,.85)
legend('13V8',34,58,.85)
legend('CB0V',16,67.5,.85)
legend('J7 STATUS',29.7,37.0,.85)
legend('J6 SENSE',78.9,37,.85)
legend('J5 RETURN',71.9,68.9,.85)
legend('J4',80.7,53.4,.85)
legend('VERT',46.5,39.9,.85)
legend('A',57,39.9,.85)
legend('B',67.5,39.9,.85)
legend('A+B',78,39.9,.85)
legend('K2AAM  |  LOOPCTL v3.1.1',40,15,1.25,p.B_SilkS)
legend('ESP GND / CB0V: DO NOT BOND',40,38.2,1.,p.B_SilkS)
# Per-footprint library names allow the exact as-built land patterns to be recovered
# without replacing footprints with a similar, but incorrectly rotated, standard part.
lib=root/'loopctl.pretty'; lib.mkdir(exist_ok=True)
for f in b.GetFootprints():
    if f.GetReference().startswith('H'): f.SetAttributes(p.FP_THROUGH_HOLE | p.FP_BOARD_ONLY | p.FP_EXCLUDE_FROM_BOM | p.FP_EXCLUDE_FROM_POS_FILES)
    old=f.GetFPID().GetLibItemName()
    name=f.GetReference()+'_'+str(old).split('_',1)[-1] if str(old).startswith(f.GetReference()+'_') else f.GetReference()+'_'+str(old)
    f.SetFPIDAsString('loopctl:'+name)
    # library saved copy, no changes to board instance
    p.PCB_IO_KICAD_SEXPR().FootprintSave(str(lib), f)
(root/'fp-lib-table').write_text('(fp_lib_table\n  (version 7)\n  (lib (name "loopctl")(type "KiCad")(uri "${KIPRJMOD}/loopctl.pretty")(options "")(descr "LoopCTL v3.1.1 exact footprints"))\n)\n')
b.BuildConnectivity()
p.ZONE_FILLER(b).Fill(b.Zones())
p.SaveBoard(str(file),b)
print('Filled',len(b.Zones()),'zones and saved',len(list(b.GetFootprints())),'footprints.')

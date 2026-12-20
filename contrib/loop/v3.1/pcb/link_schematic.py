"""Synchronize generated KiCad netlist's intentional NC nets and schematic UUIDs."""
import json,pcbnew as p,re
from pathlib import Path
root=Path(__file__).resolve().parent
b=p.LoadBoard(str(root/'loopctl.kicad_pcb'))
v=json.loads((root/'schematic_ids.json').read_text())
n=(root/'loopctl.net').read_text()
nc={}
for name,ref,pin in re.findall(r'\(name "(unconnected-[^"]+)"\)\s*\(class "[^"]+"\)\s*\(node\s*\(ref "([^"]+)"\)\s*\(pin "([^"]+)"\)',n):
    nc[(ref,pin)]=name
for f in b.GetFootprints():
    ref=f.GetReference()
    if ref not in v['components']:continue
    path=p.KIID_PATH();path.push_back(p.KIID(v['root']));path.push_back(p.KIID(v['components'][ref]));f.SetPath(path)
    for pad in f.Pads():
        name=nc.get((ref,pad.GetNumber()))
        if name:
            net=b.FindNet(name)
            if not net:
                net=p.NETINFO_ITEM(b,name); b.Add(net)
            pad.SetNet(net)
b.BuildConnectivity();p.ZONE_FILLER(b).Fill(b.Zones())
p.SaveBoard(str(root/'loopctl.kicad_pcb'),b)

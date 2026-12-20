"""Generate a native labeled KiCad schematic and local symbol library.
Use regular Python for the source, then link PCB instances using KiCad Python.
The schematics are deliberately net-labeled; this also permits automated parity checking.
"""
from pathlib import Path
import json,uuid
import gen_pcb as g
root=Path(__file__).resolve().parent
def U(): return str(uuid.uuid4())
def q(s): return json.dumps(str(s),ensure_ascii=False)
def F(x): return f'{x:.4f}'.rstrip('0').rstrip('.') or '0'
def pt(x,y): return f'{F(x)} {F(y)}'
def snap(n): return round(n/1.27)*1.27
def eff(size=1.27,hide=False,justify=''):return f'(effects (font (size {size} {size}))'+(' (hide yes)' if hide else '')+(' (justify '+justify+')' if justify else '')+')'
def prop(name,val,x=0,y=0,hide=False,size=1.27):return f'(property {q(name)} {q(val)} (at {pt(x,y)} 0) {eff(size,hide)})'
def line(x1,y1,x2,y2):return f'(polyline (pts (xy {pt(x1,y1)}) (xy {pt(x2,y2)})) (stroke (width 0.254) (type default)) (fill (type none)))'
def rect(x1,y1,x2,y2):return f'(rectangle (start {pt(x1,y1)}) (end {pt(x2,y2)}) (stroke (width 0.254) (type default)) (fill (type background)))'
def pin(num,name,x,y,angle,kind='passive',length=2.54):return f'(pin {kind} line (at {pt(x,y)} {angle}) (length {length}) (name {q(name)} {eff(1.0)}) (number {q(num)} {eff(1.0)}))'
def wire(x,y,x2,y2):return f'(wire (pts (xy {pt(x,y)}) (xy {pt(x2,y2)})) (stroke (width 0) (type default)) (uuid "{U()}"))'
def global_label(net,x,y,angle):
    return f'(global_label {q(net)} (shape passive) (at {pt(x,y)} {angle}) {eff(1.1,False,"left" if angle==0 else "right")} (uuid "{U()}") (property "Intersheetrefs" "${{INTERSHEET_REFS}}" (at {pt(x,y)} 0) {eff(1,True)}))'
def txt(s,x,y,size=2):return f'(text {q(s)} (at {pt(x,y)} 0) {eff(size,False,"left")} (uuid "{U()}"))'
byref={f['ref']:f for f in g.footprints if not f['ref'].startswith('H')}
# Positions on A2, all are snapped to the schematic's 50 mil grid.
pos={'F1':(50,38),'D5':(125,38),'C1':(205,38),'C2':(280,38),'L1':(355,38),
     'U5':(440,42),'L2':(535,38),'C3':(125,76),'C4':(205,76),'C5':(280,76),'JP1':(355,76),
     'TP1':(50,113),'TP2':(125,113),'TP3':(205,113),'TP4':(280,113),'TP5':(355,113),
     'J1':(73,196),'J4':(73,266),'J5':(73,315),'J6':(73,339),'J7':(73,363)}
for i in range(4):
    col=i%2; row=i//2; x=210+200*col; y=166+100*row
    pos['R'+str(i+1)]=(x,y); pos['R'+str(i+5)]=(x,y+28)
    pos['R'+str(i+9)]=(x,y+56); pos['D'+str(i+1)]=(x+86,y+28)
    pos['U'+str(i+1)]=(x+86,y)
lib=[]; libstand=[]; body=[]; root_id=U(); ids={}
def sym_for(f):
    ref=f['ref']; pads=f['pads']; val=f['value']; name=ref+'_Circuit'; fp='loopctl:'+ref+'_'+f['lib'].split(':')[1]
    pinlist=[]
    names={}
    if ref=='J1':
        names={str(i+1):n for i,n in enumerate(g.J2_NAMES+g.J3_NAMES)}
        # J2 pads 1..19, J3 pads 20..38. Mark GPIO and supplies appropriately.
        types={'1':'power_out','19':'power_in','20':'power_in','14':'power_in','26':'power_in',
               '21':'input','25':'output','27':'output','28':'output','30':'output','31':'output'}
        sides=[pads[:19],pads[19:]]; w=15.24
    elif ref=='J4':
        names={str(k):v for k,v in g.J4_LABELS.items()};types={};sides=[pads,[]];w=15.24
    elif ref=='U5':
        names={'1':'-VIN','2':'+VIN','3':'REMOTE','5':'NC','6':'+VOUT','7':'-VOUT','8':'NC'}
        types={'1':'power_in','2':'power_in','6':'power_out','7':'power_out'}
        sides=[pads[:3],pads[3:]];w=12.7
    elif ref.startswith('U'):
        names={'1':'LED A','2':'LED K','3':'CONTACT','4':'CONTACT'};types={};sides=[pads[:2],list(reversed(pads[2:]))];w=10.16
    elif ref in ('J5','J6','J7'):
        names={'1':pads[0][5],'2':pads[1][5]};types={};sides=[pads,[]];w=12.7
    else:
        types={};sides=[pads[:1],pads[1:]];w=5.08
        names={str(p[0]):'~' for p in pads}
        if ref.startswith('D'): names={'1':'K' if ref=='D5' else 'A','2':'A' if ref=='D5' else 'K'}
        if ref in ('C2','C3','C5'):names={'1':'+','2':'-'}
    h=max(2.54,(max(len(a) for a in sides)-1)*1.27+1.27)
    if ref=='J1': h=25.4
    # use standard visual symbols for common 2-pin passive parts
    if ref.startswith('R'): drawing=rect(-w,1.27,w,-1.27)
    elif ref.startswith('C'):
        drawing=line(-w,0,-1.27,0)+line(1.27,0,w,0)+line(-1.27,-3,-1.27,3)+line(1.27,-3,1.27,3)
        if ref in ('C2','C3','C5'): drawing+=line(-4,3,-2,3)+line(-3,2,-3,4)
    elif ref.startswith('D'):
        # D5 cathode pin 1 (left); LED cathode pin 2 (right)
        ks=-1.27 if ref=='D5' else 1.27; an=-ks
        drawing=line(-w,0,min(ks,an),0)+line(max(ks,an),0,w,0)+line(ks,-2.54,ks,2.54)
        drawing+=line(an,-2.54,an,2.54)+line(an,-2.54,ks,0)+line(an,2.54,ks,0)
        if ref!='D5': drawing+=line(0,3.2,2,5.2)+line(-2,3.2,0,5.2)
    elif ref.startswith('L'): drawing=rect(-w,1.27,w,-1.27)
    else: drawing=rect(-w,h,w,-h)
    for side,ps in enumerate(sides):
        for j,p in enumerate(ps):
            num=p[0]; py=(len(ps)-1)*1.27-j*2.54
            px=(-1 if side==0 else 1)*(w+2.54)
            a=0 if side==0 else 180
            pinlist.append((num,p[5],px,py,a,pin(num,names.get(num,'~'),px,py,a,types.get(num,'passive'))))
    props=prop('Reference',ref.rstrip('0123456789'),0,h+2.54)+prop('Value',val,0,-h-2.54)+prop('Footprint',fp,hide=True)+prop('Datasheet','~',hide=True)+prop('Description','',hide=True)
    inner=f'(pin_names (offset 1.016)'+(' (hide yes)' if ref.startswith(('R','L','C','D','F','TP','JP')) else '')+') (exclude_from_sim no) (in_bom yes) (on_board yes) '+props
    inner+=f'(symbol {q(name+"_0_1")} {drawing}) (symbol {q(name+"_1_1")} '+''.join(p[-1] for p in pinlist)+')'
    lib.append(f'(symbol {q("LoopCTL:"+name)} {inner})');libstand.append(f'(symbol {q(name)} {inner})')
    x,y=map(snap,pos[ref]); sid=ids[ref]=U()
    b=f'(symbol (lib_id {q("LoopCTL:"+name)}) (at {pt(x,y)} 0) (unit 1) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no) (uuid "{sid}")'
    b+=prop('Reference',ref,x,y-h-3.81)+prop('Value',val,x,y+h+3.81)+prop('Footprint',fp,x,y,True)+prop('Datasheet','~',x,y,True)+prop('Description','',x,y,True)
    for num,net,px,py,ang,_ in pinlist:
        b+=f'(pin {q(num)} (uuid "{U()}"))'
    b+=f'(instances (project "loopctl" (path "/{root_id}" (reference {q(ref)}) (unit 1)))) )'
    body.append(b)
    for num,net,px,py,ang,_ in pinlist:
        ax=x+px; ay=y-py
        if not net:
            body.append(f'(no_connect (at {pt(ax,ay)}) (uuid "{U()}"))');continue
        bx=ax-5.08 if ang==0 else ax+5.08
        body.append(wire(ax,ay,bx,ay));body.append(global_label(net,bx,ay,180-ang))
for f in byref.values():sym_for(f)
# Virtual supply flags document external input and post-passive-filter 5V feed.
for i,net in enumerate(('VIN_F','CB0V','5V')):
    name='PWR_FLAG'; x=snap(420+i*43);y=snap(116)
    if i==0:
        inner='(power) (pin_numbers (hide yes)) (pin_names (hide yes)) (exclude_from_sim no) (in_bom no) (on_board no) '+prop('Reference','#FLG',0,3.81,True)+prop('Value','PWR_FLAG',0,3.81)+prop('Footprint','',hide=True)+f'(symbol "PWR_FLAG_0_1" {line(0,0,0,3.81)} {line(0,3.81,2,2.54)} {line(2,2.54,0,1.27)} {line(0,1.27,-2,2.54)} {line(-2,2.54,0,3.81)}) (symbol "PWR_FLAG_1_1" {pin("1","pwr",0,0,90,"power_out",0)})'
        lib.append(f'(symbol "LoopCTL:PWR_FLAG" {inner})');libstand.append(f'(symbol "PWR_FLAG" {inner})')
    sid=U();ref=f'#FLG0{i+1}'
    body.append(f'(symbol (lib_id "LoopCTL:PWR_FLAG") (at {pt(x,y)} 0) (unit 1) (exclude_from_sim no) (in_bom no) (on_board no) (dnp no) (uuid "{sid}")'+prop('Reference',ref,x,y-4,True)+prop('Value','PWR_FLAG',x,y-5)+prop('Footprint','',x,y,True)+f'(pin "1" (uuid "{U()}")) (instances (project "loopctl" (path "/{root_id}" (reference "{ref}") (unit 1)))))')
    body.append(wire(x,y,x,y+3.81));body.append(global_label(net,x,y+3.81,0))
body += [txt('ISOLATED 13.8 V -> 5 V POWER',18,19,3.4),txt('RUN: fit JP1. USB SERVICE: remove JP1, then attach USB. C5 stays on isolated converter side.',18,93,2),
         txt('DEVKITC / HARNESS CONNECTORS',18,150,3)]
for i,name in enumerate(['VERTICAL / GPIO16','LOOP A / GPIO17','LOOP B / GPIO18','CROSSED A+B / GPIO19']):
    body.append(txt(name,170+200*(i%2),143+100*(i//2),3))
body += [txt('REMOTE_COM: isolated PhotoMOS contact return, connected to CB0V only in REMOTE by SW4 pole A.',170,362,2),
         txt('SW4 pole B: J6 pins 1 and 2 closed in REMOTE only. Never join ESP GND to CB0V. See wiring document.',170,369,2),
         txt('J7 pin 1 -> series 1k -> panel LED anode; cathode -> J7 pin 2. Control LEDs show commanded modes only.',170,376,2)]
(root/'loopctl.kicad_sch').write_text(f'(kicad_sch (version 20250114) (generator "loopctl_gen") (uuid "{root_id}") (paper "A2") (title_block (title "LoopCTL v3.1.1 — isolated LZ1AQ controller") (rev "3.1.1") (company "K2AAM") (comment 1 "Prototype - see wiring and validation notes")) (lib_symbols '+''.join(lib)+')\n'+'\n'.join(body)+f'\n(sheet_instances (path "/" (page "1")))\n)')
(root/'loopctl.kicad_sym').write_text('(kicad_symbol_lib (version 20231120) (generator "loopctl_gen")\n'+'\n'.join(libstand)+'\n)')
(root/'sym-lib-table').write_text('(sym_lib_table (version 7) (lib (name "LoopCTL")(type "KiCad")(uri "${KIPRJMOD}/loopctl.kicad_sym")(options "")(descr "LoopCTL native symbols")))\n')
(root/'schematic_ids.json').write_text(json.dumps({'root':root_id,'components':ids},indent=2))
print('Generated schematic with',len(ids),'physical components')

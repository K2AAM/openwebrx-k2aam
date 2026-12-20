"""Vector US-letter 1:1 physical dry-fit sheet. Dimensions are mm, top view."""
import csv
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, black, white
from gen_pcb import W,H,footprints,DEVKIT_BODY,USB_ALLOWANCE,MATING_ENVELOPES,X_J5_1,X_J5_2,X_J4,Y_EMIT_BUS
root=Path(__file__).resolve().parent
with (root/'assembly_pin_map.csv').open('w',newline='') as f:
    w=csv.writer(f); w.writerow(['Reference','Value','Pad','X mm','Y mm','Net','Pad size mm','Drill mm','Shape'])
    for fp in footprints:
        for n,x,y,size,drill,net,shape in fp['pads']:
            w.writerow([fp['ref'],fp['value'],n,round(x,3),round(y,3),net,size,drill,shape])
c=canvas.Canvas(str(root/'LoopCTL_v3.1.1_1to1_Fit_Check.pdf'),pagesize=letter)
c.setTitle('LoopCTL v3.1.1 | 1:1 dry-fit check')
ink=HexColor('#172e3d'); teal=HexColor('#006f70'); amber=HexColor('#a45c00'); grey=HexColor('#667784')
def txt(x,y,t,size=10,color=ink,font='Helvetica'):
    c.setFillColor(color); c.setFont(font,size); c.drawString(x*mm,y*mm,t)
def line(x1,y1,x2,y2,col=ink,pt=.65,dash=None):
    c.setStrokeColor(col); c.setLineWidth(pt); c.setDash(dash or []); c.line(x1*mm,y1*mm,x2*mm,y2*mm); c.setDash([])
txt(17,261,'K2AAM  /  LOOPCTL v3.1.1',11,teal,'Helvetica-Bold')
txt(17,250,'1:1 mechanical dry-fit check',22,ink,'Helvetica-Bold')
txt(17,240,'US Letter  |  Print at Actual Size / 100% (not Fit or Shrink).',11)
txt(17,234,'Measure the 50 mm scale bar before placing the actual module and harnesses.',10)
# Map board coordinates to page positions in real mm; y on board grows downward.
ox,oy=66,222
def rect(x,y,w,h,color,pt=.75,dash=None,fill=None):
    c.setStrokeColor(color); c.setLineWidth(pt); c.setDash(dash or [])
    if fill: c.setFillColor(fill)
    c.rect((ox+x)*mm,(oy-y-h)*mm,w*mm,h*mm,stroke=1,fill=int(fill is not None)); c.setDash([])
def cir(x,y,r,color,pt=.5,fill=None):
    c.setStrokeColor(color); c.setLineWidth(pt)
    if fill:c.setFillColor(fill)
    c.circle((ox+x)*mm,(oy-y)*mm,r*mm,stroke=1,fill=int(fill is not None))
rect(0,0,W,H,ink,1,fill=HexColor('#f8faf9'))
# Show planned swept areas before pads for overlay.
rect(*USB_ALLOWANCE,amber,.8,[2,2],HexColor('#fff6e4'))
rect(*DEVKIT_BODY,teal,.9,None,HexColor('#e5f5f1'))
for key,env in MATING_ENVELOPES.items(): rect(*env,amber,.75,[2,2],HexColor('#fff6e4'))
# Actual copper pad centers, not a mask or drilling template.
for fp in footprints:
    if fp['ref']!='J1':
        for sh in fp['silk']:
            if sh[0]=='rect': rect(*sh[1:],grey,.4)
            else: cir(*sh[1:],grey,.4)
    for n,x,y,sz,drill,net,shape in fp['pads']:
        if drill:
            if shape=='rect': rect(x-sz/2,y-sz/2,sz,sz,grey,.35,fill=white)
            else: cir(x,y,sz/2,grey,.35,white)
            cir(x,y,drill/2,ink,.3)
        else: rect(x-sz[0]/2,y-sz[1]/2,*sz,grey,.4,fill=white)
    if fp['ref'] not in ('J1','J4','J5','J7','TP3','H1','H2','H3'):
        x,y=fp['ref_at']; txt(ox+x-1.5,oy-y-.6,fp['ref'],5.1,grey)
# Enclosure inner right wall relative to PCB coordinates.
line(ox+85,oy,ox+85,oy-H,grey,.6,[2,2])
txt(ox+85.8,oy-45,'case inner wall',6.8,grey)
txt(ox+48,oy-11,'DevKitC PCB',7,teal,'Helvetica-Bold')
txt(ox+48,oy-15,'48.26 x 27.94 mm',6.4,teal)
txt(ox+17,oy-14,'Micro-B plug',6.3,amber,'Helvetica-Bold')
txt(ox+17,oy-18,'32 x 14 (est.)',5.8,amber)
# Labeled, external leaders to revision targets.
txt(17,oy-4,'TP3 / 3V3',9,teal,'Helvetica-Bold')
txt(17,oy-9,'x12, y6; outside module',7.7)
line(50,oy-6,ox+12-1.5,oy-6,teal,.7)
txt(17,oy-30,'J7 / status LED',9,teal,'Helvetica-Bold')
txt(17,oy-35,'9 mm down; pinout unchanged',7.5)
line(54,oy-34.5,ox+28.46-1.7,oy-34.5,teal,.7)
# Board center-to-center dimension from J5 pin 2 to J4 pin 7 below board.
dim_y=oy-H-5
for x in (X_J5_2,X_J4): line(ox+x,oy-Y_EMIT_BUS-1.4,ox+x,dim_y-1,ink,.45)
line(ox+X_J5_2,dim_y,ox+X_J4,dim_y,teal,.8)
txt(ox+X_J5_2-3.4,dim_y-4,'7.62 mm',7,teal,'Helvetica-Bold')
txt(ox+47,oy-H-5,'J5',8,ink,'Helvetica-Bold')
line(ox+54,oy-H-3.8,ox+71.34,oy-Y_EMIT_BUS-1.1,ink,.5)
txt(ox+88,oy-H+3,'J4',8,ink,'Helvetica-Bold')
line(ox+87,oy-H+4.5,ox+X_J4+2,oy-Y_EMIT_BUS,ink,.5)
# Key and verification checklist; no geometry is resized.
line(17,134,199,134,grey,.5)
txt(17,128,'TEAL: vendor PCB outline',8.5,teal,'Helvetica-Bold')
txt(101,128,'ORANGE DASH: conservative mating/USB allowances',8.5,amber,'Helvetica-Bold')
txt(17,120,'Dry-fit checklist (unpowered)',13,ink,'Helvetica-Bold')
for y,t,u in [
    (112,'1. Fit J4 and J5 with real wired housings.', 'Pin 2 to pin 7: 7.62 mm center spacing. Orient the bulky J4 face inward.'),
    (99,'2. Install DevKitC in both female sockets; insert Micro-B plug.', 'Check J7 with wires dressed away from USB and C4; also fit the J6 connector.'),
    (86,'3. Touch a probe to TP3 and TP4 without removing DevKitC.', 'Disconnect the USB cable first; verify access with lid open and module fitted.'),
    (73,'4. Check the enclosure in three dimensions.', 'J4/J6 wide bodies, wall, USB bend, u.FL lead, JP1, switch terminals and lid.'),
]:
    c.setStrokeColor(teal);c.setLineWidth(.6);c.rect(17*mm,(y-1)*mm,3*mm,3*mm)
    txt(22,y,t,10,ink,'Helvetica-Bold');txt(22,y-4.2,u,8.7)
txt(17,60,'Housing model: MTA-XX length = 2.54*N + 0.54 mm; conservative 5 + 1.6 mm width projection.',8.2)
txt(17,55,'Estimated J4/J5 horizontal gap: 1.08 mm in the illustrated conservative inward-bulk orientation.',8.2)
txt(17,50,'USB plug/bend allowance is not a vendor measurement; verify actual cable. No physical fit performed.',8.2)
txt(17,45,'Sources: Espressif esp32_devkitc_v4_dimensions.pdf; Adam Tech MTA-XX data sheet (see docs).',8)
line(17,33,67,33,ink,1.1)
for x in (17,67):line(x,30.5,x,35.5,ink,1.1)
txt(17,26,'50 mm calibration bar',9,ink,'Helvetica-Bold')
txt(17,15,'Prototype mechanical review only - not a fabrication authorization or drill template.',8,grey)
c.showPage();c.save()

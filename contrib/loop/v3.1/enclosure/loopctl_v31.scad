// LoopCTL v3.1.2 prototype enclosure (label-only revision). mm; OpenSCAD 2021+.
// openscad -o base.stl -D 'part="base"' loopctl_v31.scad (repeat lid, cover, coupon)
// Printed bodies are untested with physical parts. Coupon first.
part = "base";
$fn=64;
W=120; D=128; H=44; wall=2; floor=2; lid_h=3;
insert_bore=4.05; insert_depth=5.8; toggle_d=6.6;
bosses=[[0,0],[120,0],[0,49],[120,49],[0,128],[120,128]];
lz_stands=[[43.9,12.34],[113.6,12.34],[43.9,38.04],[113.6,38.04]];
function pcb(x,y)=[33+x,125-y];
loop_stands=[pcb(3.5,3.5),pcb(3.5,70.5),pcb(30,70.5)];
support=pcb(80.5,38.5);
leds=[for (x=[40,50.5,61,71.5])pcb(x+6.35,45.8)];
// Switches mount in lid rather than crowding the RF or power connectors.
sw_x=[18,45,72,99]; sw_y=25;
module cpos(p,z,h,d){translate([p[0],p[1],z])cylinder(d=d,h=h);}
module xhole(y,z,d,x0=-1,h=4){translate([x0,y,z])rotate([0,90,0])cylinder(d=d,h=h);}
module yhole(x,z,d){translate([x,-1,z])rotate([-90,0,0])cylinder(d=d,h=4);}
module label(s,x,y,z,size=3){translate([x,y,z])linear_extrude(.65)text(s,size=size,halign="center",valign="center",font="Liberation Sans:style=Bold");}
module tab(x,y){translate([x,y,1.8])cube([11,5,3],center=false);}
module zip_slots(x,y){for(dx=[2,8])translate([x+dx,y+2.5,1.7])cylinder(d=2.4,h=3.4);}
module base(){
  difference(){
    union(){
      difference(){
        cube([W,D,H]);
        translate([wall,2,floor])cube([W-4,46,H]);
        translate([wall,50,floor])cube([W-4,76,H]);
      }
      for(p=bosses)cpos(p,0,H,9);
      for(p=concat(lz_stands,loop_stands))cpos(p,floor-.05,9.05,6);
      cpos(support,floor-.05,9.05,5);
      for(p=[[8,55],[8,88],[38,55],[10,8]])tab(p[0],p[1]);
    }
    for(p=bosses)cpos(p,H-insert_depth,H+1-(H-insert_depth),insert_bore);
    for(p=concat(lz_stands,loop_stands))cpos(p,3,9,2.6);
    // shielded keystone 14.9 x 19.4, thinned wall pocket
    translate([-1,25-14.9/2,16-19.4/2])cube([4,14.9,19.4]);
    translate([1.5,25-12,3])cube([2,24,26]);
    // Adafruit 4056 panel USB-C to Micro-B, 20mm pitch, 12 x 6.5 capsule
    hull(){for(dy=[-2.75,2.75])xhole(109+dy,18,6.5);}
    for(dy=[-10,10])xhole(109+dy,18,3.4);
    for(x=[12,31.05])yhole(x,16,6.5);
    xhole(25.6,19.6,12.5,W-3,4);
    xhole(85,20,6.5,W-3,4);
    translate([104,47.5,20])cube([14,3,H]);
    for(p=[[8,55],[8,88],[38,55],[10,8]])zip_slots(p[0],p[1]);
  }
}
module lip(y0,y1){
  difference(){
    translate([2.2,y0+.2,-2])cube([115.6,y1-y0-.4,2.2]);
    translate([3.8,y0+1.8,-3])cube([112.4,y1-y0-3.6,4]);
  }
}
module lid(){
  difference(){
    union(){
      cube([W,D,lid_h]);for(p=bosses)cpos(p,0,lid_h,9);
      lip(2,48);lip(50,126);
      // hatch screw bosses are under the lid, clear of board; self-tap M2.5
      for(p=[[44.8,106.5],[93.2,106.5]])cpos(p,-3,3.1,6.2);
    }
    for(p=bosses)cpos(p,-3,7,3.4);
    // Four toggles; reuse original three if their bushings match this coupon.
    for(x=sw_x)cpos([x,sw_y],-3,7,toggle_d);
    // status LED is wired through a 1k resistor; mode LEDs use 3mm light pipes.
    for(p=leds)cpos(p,-3,7,3.3);
    cpos([32,79.2],-3,7,3.4);
    translate([47,91,-4])cube([44,31,8]);  // service access to JP1 and DevKit buttons
    for(p=[[44.8,106.5],[93.2,106.5]])cpos(p,-2.8,7,2.25);
    translate([104,47.5,-4])cube([14,3,4.1]);
    label("LOCAL / REMOTE",18,13,2.4,2.4);
    label("VERT / LOOP",45,13,2.4,2.5);
    label("B / A",72,13,2.4,2.7);
    label("A+B / B",99,13,2.4,2.7);
    label("SW4",18,35,2.4,2.2);label("S1",45,35,2.4,2.2);
    label("S2",72,35,2.4,2.2);label("S3",99,35,2.4,2.2);
    label("LZ1AQ Loop Controller",60,63,2.4,4.3);
    label("K2AAM",60,54.5,2.4,3.5);
    label("STATUS",32,72.8,2.4,2.5);
    for(i=[0:3])label(["VERT","A","B","A+B"][i],leds[i][0],72.8,2.4,2.4);
    label("LOOP MODE (REMOTE)",93,85.5,2.4,2.3);
  }
}
module cover(){
  difference(){
    translate([41,89,0])cube([56,35,2.4]);
    for(p=[[44.8,106.5],[93.2,106.5]])cpos(p,-1,5,2.8);
    label("USB / SERVICE",69,106.5,1.8,3);
  }
}
module coupon(){
  difference(){
    cube([82,28,3]);
    cpos([8,14],-1,5,6.4);cpos([20,14],-1,5,6.6);
    hull(){for(dx=[-2.75,2.75])cpos([46+dx,14],-1,5,6.5);}
    for(dx=[-10,10])cpos([46+dx,14],-1,5,3.4);
    cpos([71,14],-1,5,3.3);
    label("6.4",8,5,2.4,2);label("6.6",20,5,2.4,2);label("USB4056",46,5,2.4,2);label("LED",71,5,2.4,2);
  }
  difference(){cpos([76,24],3,6,9);cpos([76,24],3.2,7,insert_bore);}
}
if(part=="base")base();
else if(part=="lid")rotate([180,0,0])translate([0,-D,-lid_h])lid(); // top face down
else if(part=="cover")translate([-41,-89,0])cover();
else if(part=="coupon")coupon();

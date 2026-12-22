// NR pop-up, S-meter, averaging, peak hold and pointer readout. See sim.cjs for how to run.
const {start}=require('./sim.cjs');let ok=0,bad=0;const T=(n,c,d='')=>{c?ok++:bad++;console.log((c?'ok    ':'FAIL  ')+n+(d!==''?'  ('+(typeof d==='string'?d:JSON.stringify(d))+')':''));};
(async()=>{const s=await start(),{page,sim}=s;const w=ms=>page.waitForTimeout(ms);
const menu=()=>page.locator('.k2aam-nr-menu').innerText();
// --- NR menu
T('strip shows only Zero, NB and the menu',(await page.locator('#k2aam-dock .rd-nr .rd-button:visible').allInnerTexts()).join('|').startsWith('Zero|NB|NR options'),await page.locator('#k2aam-dock .rd-nr .rd-button:visible').allInnerTexts());
await page.click('.k2aam-nr-menu');T('pop-up opens with five options',(await page.locator('.k2aam-nr-options .k2aam-nr-btn:visible').allInnerTexts()).join('|')==='Voice|Beacon|Notch|Peak|A/B');

await page.click('.k2aam-nr-notch');await w(700);T('Notch on: button says so',/^NR: Notch ▴/.test(await menu()),await menu());
await page.click('.k2aam-nr-voice');await w(1500);T('Voice and Notch',/^NR: Voice \+1 ▴/.test(await menu()),await menu());
T('pop-up stays open while choosing',await page.isVisible('#rd-popover-noise'));
await page.click('.k2aam-nr-beacon');await w(700);T('Beacon replaces Voice, notch steps aside',/^NR: Beacon ▴/.test(await menu()),await menu());
const box=await page.locator('.k2aam-nr-ab').boundingBox();await page.mouse.move(box.x+9,box.y+9);await page.mouse.down();await w(100);const ab=await page.evaluate(()=>Plugins.k2aam_nr.getState().ab);await page.mouse.up();await w(100);
T('A/B works while held only',ab===true&&!(await page.evaluate(()=>Plugins.k2aam_nr.getState().ab)));
await page.click('.k2aam-nr-beacon');await page.click('.k2aam-nr-notch');await w(700);T('all off: NR options',/^NR options/.test(await menu()),await menu());
await page.keyboard.press('Escape');
await page.click('.k2aam-nr-nb');await w(300);T('NB level slider beside NB on a wide screen',await page.isVisible('.rd-nr .k2aam-nr-nbthr'));
await page.click('.k2aam-nr-menu');T('...and in the pop-up',await page.isVisible('.k2aam-nr-options .k2aam-nr-nbthr'));
await page.locator('.k2aam-nr-options .k2aam-nr-nbthr').fill('8');await w(300);T('both sliders agree, server told',await page.evaluate(()=>[...document.querySelectorAll('.k2aam-nr-nbthr')].every(n=>n.value==='8'))&&s.sent.some(m=>/k2aam_nb/.test(m)&&/"threshold":8/.test(m)));
await page.keyboard.press('Escape');await page.click('.k2aam-nr-nb');await page.click('.k2aam-nr-nb');
// --- S meter
T('uncalibrated: no S-units shown',!(await page.isVisible('.ksc-units')));
await page.click('.rd-meter');T('clicking the meter opens calibration',await page.isVisible('#rd-popover-meter'));
sim.smeter=-55;await w(2600);
await page.click('#rd-popover-meter .rd-primary');await w(400);
T('-73 dBm calibrates to S9',await page.locator('.ksc-units').innerText()==='S9',await page.locator('.ksc-result').innerText());
await page.keyboard.press('Escape');
const u=async l=>{sim.smeter=l;await w(400);return page.locator('.ksc-units').innerText();};
T('12 dB down is S7',await u(-67)==='S7');T('20 dB up is S9+20',await u(-35)==='S9+20');T('floor is S0',await u(-130)==='S0');
const mark=()=>page.evaluate(()=>parseFloat(document.querySelector('.ksc-peak').style.left));
sim.smeter=-90;await w(9000);sim.smeter=-40;await w(500);const m0=await mark();sim.smeter=-90;await w(500);const m1=await mark();await w(2500);const m2=await mark();await w(5000);const m3=await mark();const bar=(-90+130)/120*100;
T('peak marker holds, falls slowly, meets the bar',Math.abs(m1-m0)<0.2&&m2<m1-8&&m2>bar+5&&Math.abs(m3-bar)<1,{m0,m1,m2,m3,bar});
sim.smeter=-55;await w(500);
sim.config({sdr_id:'dx',profile_id:'p40'});await w(1200);T('another profile of the radio keeps it',await page.locator('.ksc-units').innerText()==='S9');
sim.config({sdr_id:'b',profile_id:'x'});await w(1200);T('another radio does not',!(await page.isVisible('.ksc-units')));
sim.config({sdr_id:'c',profile_id:'x',smeter_offset:-30});await w(1200);T('station-wide calibration from the server is used',await page.locator('.ksc-units').innerText()==='S7',await page.locator('.ksc-units').innerText());
sim.config({sdr_id:'b',profile_id:'x'});await w(1200);T('...and is not inherited by the next radio',!(await page.isVisible('.ksc-units')));
sim.config();await w(1500);
T('VHF uses -93 dBm for S9',await page.evaluate(()=>[Plugins.k2aam_scope.sUnits(-93,145e6),Plugins.k2aam_scope.sUnits(-93,14e6),Plugins.k2aam_scope.sUnits(-73,14e6)].join())==='S9,S6,S9');
// --- averaging: contrast of the weak carrier in the drawn pixels
const contrast=()=>page.evaluate(()=>{const c=canvases[canvases.length-1],x=c.getContext('2d'),y=canvas_actual_line,n=fft_size;const top=Math.max(0,y),rows=Math.min(20,c.height-top),d=x.getImageData(0,top,n,rows).data;const lum=(i,r)=>{const k=(r*n+i)*4;return d[k]+d[k+1]+d[k+2];};const at=Math.round((14180000-center_freq)/(bandwidth/n)+n/2);let sig=0,all=[];for(let r=0;r<rows;r++){sig+=Math.max(lum(at,r),lum(at-1,r),lum(at+1,r));for(let i=at-300;i<at-20;i++)all.push(lum(i,r));}sig/=rows;const m=all.reduce((a,b)=>a+b)/all.length,sd=Math.sqrt(all.reduce((a,b)=>a+(b-m)**2,0)/all.length);return +((sig-m)/sd).toFixed(1);});
await w(3000);const c0=await contrast();
await page.click('[aria-controls="rd-popover-waterfall"]');
await page.locator('.ksc-panel select').first().selectOption('2');await w(9000);const c1=await contrast();
T('averaging makes a weak carrier stand out',c1>c0*2.5,'visibility '+c0+' sigma before, '+c1+' after');
await page.keyboard.press('Escape');
T('NR/Zero still get the raw line',await page.evaluate(async()=>{const a=Plugins.k2aam_nr.spectrum;return !!a&&a.db.length===fft_size&&a.lines>5;}));
// --- peak hold
await page.click('[aria-controls="rd-popover-waterfall"]');await page.locator('.ksc-panel select').nth(1).selectOption('hold');await w(600);
T('peak hold opens the spectrum',await page.evaluate(()=>UI.spectrum===true));
await page.keyboard.press('Escape');sim.burst=1;await w(5000);
const peakAt=hz=>page.evaluate(hz=>{const c=document.getElementById('openwebrx-spectrum-canvas'),x=c.getContext('2d'),r=get_visible_freq_range(),px=Math.round((hz-r.start)/(r.end-r.start)*c.width),d=x.getImageData(px-3,0,7,c.height).data;let top=c.height;for(let y=0;y<c.height;y++)for(let i=0;i<7;i++){const k=(y*7+i)*4;if(d[k+3]>120&&d[k]>200&&d[k+1]>150&&d[k+2]<190){top=Math.min(top,y);}}return +(1-top/c.height).toFixed(2);},hz);
const pk=await peakAt(14250000),nk=await peakAt(14260000);T('a single-line burst stays on the spectrum after 5 s',pk>nk+0.3,{burst:pk,noise:nk});

await page.click('[aria-controls="rd-popover-waterfall"]');await page.click('.ksc-panel .rd-button:visible');await w(500);const pc=await peakAt(14250000);T('Clear peaks removes it',pc<pk-0.25,pc);
await page.locator('.ksc-panel select').nth(1).selectOption('off');await page.locator('.ksc-panel select').first().selectOption('0');await page.keyboard.press('Escape');
// --- hover
await page.evaluate(()=>bookmarks.replace_bookmarks([{name:'W1AW <b>x</b>',frequency:14220000,modulation:'usb'}],'local',true));
await page.evaluate(()=>bookmarks.replace_bookmarks([{name:'K1ABC/P',frequency:14150000,modulation:'cw',description:'POTA &middot; US-1234'.replace('&middot;','·')}],'potaspots',false));
const at=async hz=>{const p=await page.evaluate(hz=>{const r=canvas_container.getBoundingClientRect();return {x:r.left+canvas_container.clientWidth*(0.5+(hz-center_freq)/bandwidth),y:r.top+250};},hz);await page.mouse.move(p.x-60,p.y);await page.mouse.move(p.x,p.y);await w(500);return await page.isVisible('.ksc-card')?(await page.locator('.ksc-card').innerText()).replace(/\n/g,' / '):null;};
let h=await at(14150000);T('carrier: strength, narrow, and its spot',/4\d dB over noise · narrow/.test(h||'')&&/K1ABC\/P 14150\.0 CW/.test(h)&&/US-1234/.test(h),h);
h=await at(14221000);const wide=parseFloat((/([\d.]+) kHz wide/.exec(h||'')||[])[1]);T('voice: width and the bookmark on its dial frequency',wide>1.8&&wide<3.2&&/W1AW <b>x<\/b> 14220\.0 USB/.test(h),h);
h=await at(14270000);T('empty noise: no card',h===null,h);
await at(14150000);await page.mouse.down();await w(300);const during=await page.isVisible('.ksc-card');await page.mouse.up();T('hidden while dragging',!during);
await page.evaluate(()=>Plugins.k2aam_scope.setHover(false));h=await at(14150000);T('can be turned off',h===null);
await page.evaluate(()=>Plugins.k2aam_dock.destroy(true));await w(1500);
T('back to stock controls: noise buttons return, no leftovers',await page.isVisible('.k2aam-nr-line .k2aam-nr-notch')&&!(await page.$('.ksc-panel'))&&!(await page.$('.k2aam-nr-options')));
await page.click('#k2aam-dock-return');await w(2500);T('and the Console comes back complete',await page.isVisible('.k2aam-nr-menu')&&!!(await page.$('#rd-popover-waterfall .ksc-panel'))&&(await page.locator('.k2aam-nr-notch').count())===1&&(await page.locator('.k2aam-nr-menu').count())===1);
T('no page errors',!s.errors.length,s.errors);if(bad)process.exitCode=1;console.log(ok+' passed, '+bad+' failed');await s.stop();})().catch(e=>{console.log(e);process.exit(1)});

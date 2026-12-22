// Favorites, per-band memory, swipe tuning, lock and night mode. See sim.cjs for how to run.
const {start}=require('./sim.cjs');let ok=0,bad=0;const T=(n,c,d='')=>{c?ok++:bad++;console.log((c?'ok    ':'FAIL  ')+n+(d!==''?'  ('+(typeof d==='string'?d:JSON.stringify(d))+')':''));};
const shot=process.env.SHOTS?(p,n)=>p.screenshot({path:process.env.SHOTS+'/'+n+'.png'}):async()=>{};
(async()=>{for(const phone of [false,true]){const t=phone?'phone: ':'desktop: ';
const s=await start(Object.assign({profiles:{p20:14200000,p40:7150000},config:{tuning_step:1}},phone?{context:{viewport:{width:390,height:664},isMobile:true,hasTouch:true,deviceScaleFactor:2}}:{}));const {page}=s,w=ms=>page.waitForTimeout(ms);
const hit=async sel=>phone?page.locator(sel).first().tap():page.locator(sel).first().click();
const st=()=>page.evaluate(()=>{const d=UI.getDemodulator();return {f:UI.getFrequency(),m:UI.getModulation(),lo:d.low_cut,hi:d.high_cut,step:tuning_step,p:currentprofile.profile_id};});
const more=async()=>{if(phone&&!(await page.isVisible('[aria-controls="rd-popover-bookmarks"]')))await hit('.rd-expand');};
const plan=()=>page.evaluate(()=>bandplan.update([{name:'40m',low_bound:7000000,high_bound:7300000,tags:['hamradio']},{name:'20m',low_bound:14000000,high_bound:14350000,tags:['hamradio']}]));
await plan();
// --- favorites
T(t+'no favorites: nothing shown',!(await page.isVisible('.rd-favorites')));
await page.evaluate(()=>{bookmarks.replace_bookmarks([{name:'Net <img src=x onerror=window.xss=1>',frequency:14250000,modulation:'usb'},{name:'CW spot',frequency:14150000,modulation:'cw'}],'server',false);});
await more();await hit('[aria-controls="rd-popover-bookmarks"]');await w(400);
await page.locator('.rd-star').nth(0).click();await page.locator('.rd-star').nth(1).click();await w(200);
T(t+'the bookmarks menu has room',await page.evaluate(()=>{const r=document.getElementById('rd-popover-bookmarks').getBoundingClientRect();return r.height>200&&r.top>=0&&r.bottom<=innerHeight;}));T(t+'stars add buttons',await page.locator('.rd-favorite').count()===2&&await page.locator('.rd-star[aria-pressed=true]').count()===2);
await page.evaluate(()=>{UI.setModulation('usb');UI.setFrequency(14221000,false);});await page.locator('button:has-text("Favorite this frequency")').click();await w(200);
T(t+'current frequency can be a favorite, named by it',(await page.locator('.rd-favorite').allInnerTexts())[2]==='14.221 MHz',await page.locator('.rd-favorite').allInnerTexts());
const name=page.locator('.rd-pin input').nth(2);await name.fill('Old timers');await name.dispatchEvent('change');await w(200);
T(t+'and renamed',(await page.locator('.rd-favorite').allInnerTexts())[2]==='Old timers');await shot(page,(phone?'p':'d')+'_favmenu');
await page.keyboard.press('Escape');if(phone)await hit('.rd-expand');await w(300);
T(t+'names are text, not HTML',!(await page.evaluate(()=>document.querySelector('.rd-favorites img,.rd-pins img,.rd-bookmark-list img')))&&/<img/.test(await page.locator('.rd-favorite').nth(1).innerText()));
await page.locator('.rd-favorite').nth(0).click();await w(700);let a=await st();T(t+'one press tunes frequency and mode',a.f===14150000&&a.m==='cw',a);T(t+'and it is marked',await page.locator('.rd-favorite').nth(0).getAttribute('aria-pressed')==='true');
await shot(page,(phone?'p':'d')+'_fav');
T(t+'favorites stay on the screen',await page.evaluate(()=>{const r=document.querySelector('.rd-favorites').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth+0.5;}));
// --- memory
await page.evaluate(()=>{UI.setModulation('lsb');UI.setFrequency(14230000,false);UI.getDemodulator().setBandpass({low_cut:-2100,high_cut:-200});const b=$('#openwebrx-tuning-step-listbox');b.val('500').trigger('change');b[0].dispatchEvent(new Event('change',{bubbles:true}));});await w(3300);
await more();await page.evaluate(()=>{const b=document.getElementById('openwebrx-sdr-profiles-listbox');b.value='dx|p40';b.dispatchEvent(new Event('change',{bubbles:true}));sdr_profile_changed&&0;});await w(2500);await plan();
let b=await st();T(t+'new band: its own start, with the step last used in that mode only',b.p==='p40'&&b.f===7150000&&b.m==='usb',b);
await page.evaluate(()=>{UI.setModulation('lsb');UI.setFrequency(7171000,false);const x=$('#openwebrx-tuning-step-listbox');x.val('100');x[0].dispatchEvent(new Event('change',{bubbles:true}));});await w(3300);
const prof=v=>page.evaluate(v=>{const b=document.getElementById('openwebrx-sdr-profiles-listbox');b.value=v;b.dispatchEvent(new Event('change',{bubbles:true}));},v);
await prof('dx|p20');await w(2500);await plan();let c=await st();T(t+'back on 20 m: frequency, mode, filter and step return',c.p==='p20'&&c.f===14230000&&c.m==='lsb'&&c.lo===-2100&&c.hi===-200&&c.step===500,c);
await hit('[aria-controls="rd-popover-bands"]');await w(300);await page.locator('.rd-band:text-is("40m")').click();await w(2600);await plan();let d=await st();T(t+'the 40m button returns to where I was',d.p==='p40'&&d.f===7171000&&d.m==='lsb'&&d.step===100,d);
await hit('[aria-controls="rd-popover-bands"]');await w(300);await page.locator('.rd-band:text-is("40m")').click();await w(700);d=await st();T(t+'pressed again: the usual 40 m spot',d.f===7150000,d);
await page.locator('.rd-favorite').nth(2).click();await w(2600);await plan();d=await st();T(t+'a favorite on another profile switches to it',d.p==='p20'&&d.f===14221000&&d.m==='usb',d);
// someone else changes the profile
await page.evaluate(()=>0);s.sim.center=7150000;s.sim.config({profile_id:'p40'});await w(2500);await plan();d=await st();T(t+'profile changed by someone else: my last place there',d.p==='p40'&&d.f===7171000,d);
if(phone&&await page.evaluate(()=>document.getElementById('k2aam-dock').classList.contains('rd-expanded')))await hit('.rd-expand');
// --- swipe
await page.evaluate(()=>{UI.setModulation('lsb');UI.setFrequency(7160000,false);tuning_step=1;});
const swipe=async(px,ms)=>{const box=await page.evaluate(()=>{const r=document.querySelector('.webrx-actual-freq').getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};});
 await page.evaluate(async({x,y,px,ms,touch})=>{const n=document.querySelector('.webrx-actual-freq'),f=(t,cx)=>n.dispatchEvent(new PointerEvent(t,{pointerId:5,pointerType:touch?'touch':'mouse',button:t==='pointermove'?-1:0,clientX:cx,clientY:y,bubbles:true,cancelable:true}));f('pointerdown',x);const k=Math.round(ms/16);for(let i=1;i<=k;i++){await new Promise(r=>setTimeout(r,16));f('pointermove',x+px*i/k);}f('pointerup',x+px);n.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));},{...box,px,ms,touch:phone});await w(500);return (await st()).f;};
let f=await swipe(70,900);T(t+'slow swipe right: about ten 100 Hz steps up',f>=7160800&&f<=7161200,f);let g=await swipe(-70,900);T(t+'and back down',Math.abs(g-7160000)<=300,g);let h=await swipe(140,90);T(t+'a quick flick goes much further',h-g>5000,h-g);
T(t+'a swipe does not open the frequency form',!(await page.isVisible('#rd-popover-tune')));
await hit('.webrx-actual-freq');await w(300);T(t+'a plain tap still does',await page.isVisible('#rd-popover-tune'));await page.keyboard.press('Escape');
// --- lock
await page.evaluate(()=>UI.setFrequency(7160000,false));await hit('.rd-lock');await w(200);T(t+'lock is on',await page.locator('.rd-lock').getAttribute('aria-pressed')==='true');
const wf=await page.evaluate(()=>{const r=document.getElementById('webrx-canvas-container').getBoundingClientRect();return {x:innerWidth*0.7,y:r.top+20};}),still=async n=>{const q=await st();T(t+'locked: '+n,q.f===7160000,q.f);};
if(phone)await page.touchscreen.tap(wf.x*0.9,wf.y*0.9);else await page.mouse.click(wf.x,wf.y);await w(200);await still('waterfall tap does nothing');
await page.locator('.rd-nudge').nth(1).click();await still('+ does nothing');T(t+'and says why',/locked/i.test(await page.locator('.rd-message').innerText()));
await swipe(80,300);await still('swipe does nothing');
await page.evaluate(()=>{const c=document.getElementById('openwebrx-scale-canvas'),r=c.getBoundingClientRect(),v=get_visible_freq_range(),x=r.left+(UI.getFrequency()-1200-v.start)/v.bw*r.width;const e=(t,cx)=>c.dispatchEvent(new MouseEvent(t,{clientX:cx,clientY:r.top+5,bubbles:true,cancelable:true}));e('mousedown',x);e('mousemove',x+40);e('mousemove',x+80);e('mouseup',x+80);});await w(200);await still('dragging the passband does nothing');
await page.evaluate(()=>{const d=document.querySelector('.webrx-actual-freq .digit');d.dispatchEvent(new WheelEvent('wheel',{deltaY:-100,bubbles:true,cancelable:true}));document.querySelector('.bookmark')?.click();});await w(200);await still('wheel over a digit and a label do nothing');
await page.evaluate(()=>Plugins.k2aam_nr.zeroBeat());await still('Zero does nothing');await page.locator('.rd-favorite').nth(0).click();await w(300);await still('a favorite does nothing');
await shot(page,(phone?'p':'d')+'_lock');await hit('.rd-lock');await w(200);await page.locator('.rd-nudge').nth(1).click();await w(200);T(t+'unlocked: tuning works again',(await st()).f===7160100,(await st()).f);
// --- night
const before=await page.evaluate(()=>UI.wfTheme);await hit('.rd-night');await w(1500);T(t+'night: sheet and palette on, clicks pass through',await page.evaluate(()=>!!document.getElementById('k2aam-night')&&Waterfall.colors[255][0]>200&&Waterfall.colors[255][2]<170&&getComputedStyle(document.getElementById('k2aam-night')).pointerEvents==='none'));await w(2500);await shot(page,(phone?'p':'d')+'_night');
await hit('.rd-night');await w(300);T(t+'day: everything back',await page.evaluate(b=>!document.getElementById('k2aam-night')&&UI.wfTheme===b,before));
// reload keeps favorites
T(t+'saved for next time',await page.evaluate(()=>JSON.parse(localStorage.k2aam_dock_favorites).length===3&&Object.keys(JSON.parse(localStorage.k2aam_dock_memory).profiles).length>=2));
if(!phone){for(const width of [1440,1280]){await page.setViewportSize({width,height:900});await w(600);T(t+width+' wide: dock height',width!==1440||await page.evaluate(()=>document.getElementById('openwebrx-panel-receiver').getBoundingClientRect().height)<210,await page.evaluate(()=>Math.round(document.getElementById('openwebrx-panel-receiver').getBoundingClientRect().height)));await shot(page,'f_'+width);}}
else T(t+'panel height',true,await page.evaluate(()=>Math.round(document.getElementById('openwebrx-panel-receiver').getBoundingClientRect().height)));
await page.evaluate(()=>Plugins.k2aam_dock.destroy(true));await w(500);T(t+'stock controls: nothing of ours left',await page.evaluate(()=>!document.querySelector('.rd-favorites,.rd-lock,#k2aam-night')&&!Object.prototype.hasOwnProperty.call(Plugins.k2aam_dock,'x')));
await page.evaluate(()=>UI.setFrequency(7165000,false));T(t+'and they tune',(await st()).f===7165000);
T(t+'no page errors',!s.errors.length,s.errors);await s.stop();}
if(bad)process.exitCode=1;console.log(ok+' passed, '+bad+' failed');})().catch(e=>{console.log(String(e.stack||e).slice(0,1500));process.exit(1)});

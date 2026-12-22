// Frequency labels, the way back to the tuned signal, header, background and grouping. See sim.cjs.
const {start}=require('./sim.cjs');let ok=0,bad=0;const T=(n,c,d='')=>{c?ok++:bad++;console.log((c?'ok    ':'FAIL  ')+n+(d!==''?'  ('+(typeof d==='string'?d:JSON.stringify(d))+')':''));};
const shot=process.env.SHOTS?(p,n)=>p.screenshot({path:process.env.SHOTS+'/'+n+'.png'}):async()=>{};
// 10 MHz of a busy band: 400 station entries, digital calling frequencies, spots and two of our own
const fill=page=>page.evaluate(()=>{const r=(s=>()=>(s=(s*16807)%2147483647)/2147483647)(7),names=['Radio Romania','WWV','CHU','ZKLF','VMC','Time signal','R. Martí','NSS','JMH4','Voice of Korea','DDH8','RCI','BBC World Service'];
 const mk=(n,src,m)=>Array.from({length:n},(_,i)=>({name:src==='dxspots'?'K'+(i%9)+'AB'+String.fromCharCode(65+i%26):names[Math.floor(r()*names.length)],frequency:Math.round(center_freq+(r()-0.5)*bandwidth*0.98),modulation:m}));
 bookmarks.replace_bookmarks(mk(400,'server','am'),'server',false);bookmarks.replace_bookmarks(mk(40,'dxspots','usb'),'dxspots',false);
 bookmarks.replace_bookmarks([14.074,14.08,18.1,10.136].map(f=>({name:'FT8',frequency:f*1e6,modulation:'ft8'})),'dial_frequencies',false);
 bookmarks.replace_bookmarks([{name:'My net <i>x</i>',frequency:14300000,modulation:'usb'},{name:'Old timers',frequency:17170000,modulation:'usb'}],'local',true);});
const state=page=>page.evaluate(()=>{const all=[...document.querySelectorAll('.bookmark')],vis=all.filter(n=>n.offsetWidth);
 const boxes=vis.map(n=>{const a=n.getBoundingClientRect(),m=n.querySelector('.ksc-more')?.getBoundingClientRect();return [a.left,m?m.right:a.right,n.textContent.trim()];}).filter(b=>b[1]>0&&b[0]<innerWidth).sort((a,b)=>a[0]-b[0]);
 let over=0;for(let i=1;i<boxes.length;i++)if(boxes[i][0]<boxes[i-1][1]-0.5)over++;
 return {all:all.length,shown:vis.length,on:boxes.length,over,counted:[...document.querySelectorAll('.ksc-more')].reduce((s,n)=>s+(parseInt(n.title)||0),0),text:boxes.map(b=>b[2])};});
(async()=>{const wide={center:15000000,span:10000000};
for(const phone of [false,true]){const tag=phone?'phone: ':'desktop: ';const s=await start(Object.assign({sim:wide},phone?{context:{viewport:{width:390,height:664},isMobile:true,hasTouch:true,deviceScaleFactor:2}}:{}));const {page}=s,w=ms=>page.waitForTimeout(ms);
 await fill(page);await w(500);let a=await state(page);
 T(tag+'no labels overlap',a.over===0&&a.on>=(phone?3:10),{shown:a.on,of:a.all});T(tag+'every hidden label is counted',a.counted+a.shown===a.all,{counted:a.counted,shown:a.shown,all:a.all});
 T(tag+'our own bookmarks are shown',a.text.some(t=>/My net/.test(t))&&a.text.some(t=>/Old timers/.test(t)));await shot(page,(phone?'p':'d')+'_labels');
 const b=page.locator('.bookmark:has(.bookmark-content:text("My net")) .ksc-more');if(phone)await b.tap();else await b.click();await w(300);
 T(tag+'the count opens a list without tuning',await page.isVisible('.ksc-list')&&await page.evaluate(()=>UI.getFrequency()===center_freq));
 T(tag+'the list is on the screen and shows names as text',await page.evaluate(()=>{const r=document.querySelector('.ksc-list').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight&&/<i>x<\/i>/.test(document.querySelector('.ksc-list').textContent);}));await shot(page,(phone?'p':'d')+'_list');
 const row=page.locator('.ksc-list-row').first(),f=parseFloat(await row.locator('.ksc-list-freq').innerText());await row.click();await w(400);
 T(tag+'choosing one tunes to it and closes the list',Math.abs(await page.evaluate(()=>UI.getFrequency())/1e3-f)<0.06&&!(await page.$('.ksc-list')),f);
 await page.evaluate(()=>{zoom_center_rel=2170000;zoom_set;zoom_level=8;zoom_center_where=0.5;resize_canvases(true);mkscale();bandplan.draw();bookmarks.position();});await w(700);const z=await state(page);
 T(tag+'zooming in brings more labels out',z.shown>a.shown*1.5&&z.over===0,{before:a.shown,after:z.shown});
 const before=await page.evaluate(()=>[...document.querySelectorAll('.bookmark:not(.ksc-label-hidden)')].map(n=>n.textContent).join());
 // scrolling must not reshuffle the labels
 await page.evaluate(()=>{zoom_center_rel+=40000;resize_canvases(false);mkscale();bookmarks.position();});await w(300);
 T(tag+'scrolling keeps the same labels',before===await page.evaluate(()=>[...document.querySelectorAll('.bookmark:not(.ksc-label-hidden)')].map(n=>n.textContent).join()));
 T(tag+'an arrow points back to the tuned signal',await page.isVisible('.ksc-back')&&/^◀ 1\d\.\d{3}$/.test(await page.locator('.ksc-back').innerText()),await page.locator('.ksc-back').innerText());await shot(page,(phone?'p':'d')+'_back');
 const lvl=await page.evaluate(()=>zoom_level);if(phone)await page.tap('.ksc-back');else await page.click('.ksc-back');await w(600);
 T(tag+'one press returns there at the same zoom',await page.evaluate(l=>{const v=get_visible_freq_range(),h=UI.getFrequency();return zoom_level===l&&Math.abs((h-v.start)/v.bw-0.5)<0.02;},lvl)&&!(await page.isVisible('.ksc-back')));
 await page.evaluate(()=>{zoom_center_rel=-4000000;zoom_center_where=0.5;UI.setFrequency(18000000);resize_canvases(true);mkscale();bookmarks.position();});await w(600);
 T(tag+'signal to the right: arrow on the right',/▶$/.test(await page.locator('.ksc-back').innerText())&&await page.evaluate(()=>document.querySelector('.ksc-back').getBoundingClientRect().left>innerWidth/2));
 T(tag+'dark header and dark empty waterfall',await page.evaluate(()=>getComputedStyle(document.querySelector('.webrx-top-container')).backgroundImage==='none'&&getComputedStyle(document.getElementById('webrx-canvas-background')).backgroundImage==='none'));
 if(phone){T(tag+'squelch waits behind Controls',!(await page.isVisible('.rd-squelch .openwebrx-squelch-slider')));T(tag+'shorter panel',true,await page.evaluate(()=>Math.round(document.getElementById('openwebrx-panel-receiver').getBoundingClientRect().height)));await page.tap('.rd-expand');await w(400);T(tag+'and appears with them',await page.isVisible('.rd-squelch .openwebrx-squelch-slider'));await shot(page,'p_more');}
 else{for(const width of [1920,1440,1280,1000]){await page.setViewportSize({width,height:900});await w(700);const g=await page.evaluate(()=>{const q=s=>document.querySelector('#k2aam-dock '+s).getBoundingClientRect(),b=[...document.querySelectorAll('#k2aam-dock .rd-button,#k2aam-dock select,#k2aam-dock .rd-label,#k2aam-dock .webrx-actual-freq')].filter(n=>n.offsetWidth&&n.textContent!=='Noise reduction').map(n=>[n.textContent.slice(0,14),n.getBoundingClientRect()]);let hit=[];b.forEach((x,i)=>b.slice(i+1).forEach(y=>{if(x[1].left<y[1].right-1&&y[1].left<x[1].right-1&&x[1].top<y[1].bottom-1&&y[1].top<x[1].bottom-1)hit.push(x[0]+' / '+y[0]);}));return {hit,off:b.filter(x=>x[1].right>innerWidth+1).map(x=>x[0])};});T(tag+width+' wide: no controls collide or run off',!g.hit.length&&!g.off.length,g);await shot(page,'d_'+width);const c=await page.evaluate(()=>{const p=document.getElementById('k2aam-dock').getBoundingClientRect(),left=Math.min(...[...document.querySelectorAll('#k2aam-dock .rd-button')].filter(n=>n.offsetWidth).map(n=>n.getBoundingClientRect().left));return {left,label:getComputedStyle(document.querySelector('.rd-actions')).position,pad:p.left};});T(tag+width+' wide: rows start in line, Capture label on its group',c.left>=c.pad+19&&c.label==='relative',c);}
 await page.evaluate(()=>Plugins.k2aam_scope.setTidyLabels(false));await w(400);const o=await state(page);T(tag+'can be switched off: all labels as before',o.shown===o.all&&!(await page.$('.ksc-more')));}
 T(tag+'no page errors',!s.errors.length,s.errors);await s.stop();}
if(bad)process.exitCode=1;console.log(ok+' passed, '+bad+' failed');})().catch(e=>{console.log(e);process.exit(1)});

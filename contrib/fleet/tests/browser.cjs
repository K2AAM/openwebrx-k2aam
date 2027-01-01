/* Exercise the real RadioOps UI against a local, read-only synthetic fixture. */
const assert = require('node:assert/strict');
const http = require('node:http');
const path = require('node:path');
const fs = require('node:fs');
const {chromium} = require('playwright');
const web = path.resolve(__dirname,'../web');
const now = Date.now()/1000, stamp = new Date(now*1000).toISOString().replace('Z','+00:00');
const names = ['websdrv2','optiplexsdr'];
const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRdcAAAAASUVORK5CYII=','base64');
const charts = names.map((site,i) => ({
    id: String(i+1).padStart(32,'0'), site, remote_id: String(i+5).padStart(32,'0'),
    station_hint: i ? 'DWD' : 'NMF', frequency_hz: i ? 7878100 : 6338600, received_at: stamp, source: 'scheduled',
    receiver:'K2AAM',sdr:'RSPdx-R2',profile:'HF',antenna:'C',completion:'end_marker',width:1812,height:900,ioc:576,lpm:120,depth:8,format:'png',bytes:image.length,
    diagnostics:{scan_seconds:329.5,elapsed:337,also_stopped:[4344100],short:true},
    image_path:'/api/faxes/image/'+String(i+1).padStart(32,'0')
}));
const data = {listeners:2,load:21,temp:45,memory:38,disk:22,uptime:7200,version:'1.2.135',commit:'test',
    radios:1,service:'active',web:true,sdrplay:'active',broken:[],failed:[],package_check:{state:'different',changed:['faxschedule.py','service/__init__.py','source/resampler.py'],missing:[],count:3},
    sdrs:[{name:'RSPdx-R2',running:true,active_profile:'HF',active_profile_id:'hf10',scheduled_profile_id:'hf0',scheduled_profile:'HF 3.5-9 MHz',listeners:2}],
    update:{state:'done',notes:[]},linux:0,reboot:false};
const state={now,receivers:[{name:names[0],here:true,checked:true,data,behind:true,changes:['Test update'],url:'https://example.invalid'},
    {name:names[1],checked:true,data:null,error:'Receiver offline',since:now-120,behind:false,changes:[]}],
    job:null,latest:{at:now,commit:'new',error:''},terminal:false,terminals:[],trouble:[{name:names[1],text:'Receiver offline',since:now-120,fixing:false}],build:'test',paused:false};
const ops={events:[{t:now,name:names[0],text:'Receiver online',level:'good'}],faxes:{count:2,bytes:2*image.length,today:2,latest:now,enabled:true,max_count:3000,max_age_days:90,max_bytes:1073741824,receivers:names.map((name,i)=>({name,state:i?'offline':'ready',checked:now,last_success:now,local:{count:1,today:1,latest:now},remote:{active_decoders:[{frequency_hz:6338600}],windows:[],archive_enabled:true}}))}};
const mime={'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png','.webmanifest':'application/manifest+json'};
let posts=0;
const server=http.createServer((req,res)=>{
    const url=new URL(req.url,'http://127.0.0.1');
    function json(value){res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(value));}
    if(req.method==='POST') {posts++;return json({ok:true});}
    if(url.pathname==='/api/state') return json(state);
    if(url.pathname==='/api/operations') return json(ops);
    if(url.pathname==='/api/faxes') {
        const rows=charts.filter(c=>(!url.searchParams.get('receiver')||c.site===url.searchParams.get('receiver')) &&
            (!url.searchParams.get('station')||c.station_hint===url.searchParams.get('station')));
        return json({total:rows.length,captures:rows,limit:24,offset:0});
    }
    if(url.pathname.startsWith('/api/faxes/image/')){
        res.writeHead(200,{'Content-Type':'image/png','X-Content-Type-Options':'nosniff'});return res.end(image);
    }
    const file=path.resolve(web,url.pathname==='/'?'index.html':'.'+url.pathname);
    if(!file.startsWith(web+path.sep)||!fs.existsSync(file)||!fs.statSync(file).isFile()){res.writeHead(404);return res.end();}
    res.writeHead(200,{'Content-Type':mime[path.extname(file)]||'application/octet-stream'});
    fs.createReadStream(file).pipe(res);
});

(async()=>{
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    const browser=await chromium.launch({headless:true, executablePath:process.env.CHROMIUM_PATH});
    try {
        for(const width of [1280,390]){
            const page=await browser.newPage({viewport:{width,height:900}});
            const errors=[];page.on('pageerror',e=>errors.push(e.message));
            await page.goto('http://127.0.0.1:'+server.address().port);
            await page.getByRole('heading',{name:'Operations',exact:true}).waitFor();
            await page.waitForFunction(()=>document.querySelector('#ops-fax')?.textContent.includes('2 saved charts'));
            assert.equal(await page.locator('.receiver-card').count(),2);
            assert.ok(await page.locator('#ops-alerts').innerText().then(s=>s.includes('Receiver offline')));
            assert.ok(await page.locator('#ops-events').innerText().then(s=>s.includes('Receiver online')));
            assert.ok(await page.locator('.receiver-radio').innerText().then(s=>s.includes('HF')));
            assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
            assert.match(await page.locator('#ops-alerts').innerText(),/Local changes · Off schedule/);
            assert.match(await page.locator('#list').innerText(),/source\/resampler.py/);
            assert.match(await page.locator('#list').innerText(),/HF 3.5-9 MHz \[hf0\]/);
            assert.deepEqual(await page.evaluate(()=>{
                const s={running:true,active_profile_id:'hf10',active_profile:'HF',listeners:1};
                return [{scheduled_profile_id:'hf10',scheduled_profile:'renamed'},
                    {scheduled_profile_id:'hf0',listeners:0},{scheduled_profile_id:'hf0',running:false},
                    {},{scheduled_profile_id:'hf0',scheduled_profile:'HF'}].map(x=>receiverWarnings({sdrs:[{...s,...x}]}).length);
            }),[0,0,0,0,1]);
            const before=posts;
            await page.locator('#all').click();
            assert.match(await page.locator('#all').innerText(),/Overwrite local changes on websdrv2/);
            assert.equal(posts,before);
            await page.locator('#list').getByRole('button',{name:'Update',exact:true}).click();
            assert.equal(posts,before,'first click only asks for confirmation');
            await page.locator('#list').getByRole('button',{name:'Overwrite local changes?',exact:true}).waitFor();
            await page.locator('#nav').getByRole('link',{name:'Weather fax',exact:true}).click();
            await page.waitForFunction(()=>document.querySelectorAll('.fax-card').length===2);
            assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
            assert.match(await page.locator('.fax-meta').first().innerText(),/5m 30s scanned/);
            assert.match(await page.locator('.fax-meta').first().innerText(),/4344.1 kHz USB/);
            const scan=await page.evaluate(()=>{
                const w=1000,h=1000,pixels=new Uint8ClampedArray(4*w*h).fill(255);
                const flat=faxScan(pixels,w,h).drift;
                for(let y=0;y<h;y++) {
                    const x=990-Math.floor(y/20);
                    pixels.fill(0,4*(y*w+x),4*(y*w+x+4));
                }
                return [flat,faxScan(pixels,w,h).drift];
            });
            assert.deepEqual(scan,[null,-50]);
            await page.locator('.fax-preview img').first().evaluate(im=>im.decode());
            await page.getByText('Inspect',{exact:true}).first().click();
            await page.getByText('Reduce speckle').click();
            await page.getByText('Original',{exact:true}).click();
            const saved=page.waitForEvent('download');
            await page.getByText('Save preview').click();
            assert.match((await saved).suggestedFilename(),/-preview.png$/);
            await page.locator('.fax-inspect').getByText('Close').click();
            await page.locator('.fax-select input').nth(0).check();
            await page.locator('.fax-select input').nth(1).check();
            await page.getByRole('button',{name:'Compare selected (2)',exact:true}).click();
            assert.equal(await page.locator('dialog[open] .fax-card').count(),2);
            await page.locator('dialog[open]').getByRole('button',{name:'Close',exact:true}).click();
            await page.locator('.fax-filters select').first().selectOption(names[0]);
            await page.getByRole('button',{name:'Filter',exact:true}).click();
            await page.waitForFunction(()=>document.querySelectorAll('.fax-grid:not(.fax-compare) .fax-card').length===1);
            assert.ok(await page.locator('.fax-grid:not(.fax-compare)').innerText().then(s=>s.includes(names[0])));
            await page.locator('.fax-filters select').first().selectOption('');
            await page.locator('.fax-filters select').nth(1).selectOption('DWD');
            await page.getByRole('button',{name:'Filter',exact:true}).click();
            await page.waitForFunction(()=>document.querySelector('.fax-grid:not(.fax-compare)')?.textContent.includes('Pinneberg'));
            assert.equal(await page.locator('.fax-grid:not(.fax-compare) .fax-card').count(),1);
            assert.ok(await page.locator('.fax-grid:not(.fax-compare)').innerText().then(s=>s.includes('7878.1 kHz')));
            state.terminal=true;
            let history=[];
            await page.route('**/api/lab', route=>{
                const {action,at,quiet,reference,names,trial}=route.request().postDataJSON();
                assert.equal(names.length,1);
                const row={at,quiet,reference,key:'sdrplay|hf10',center:15000000,rate:6000000,profile:'HF',t:now,signal:-54,noise:-90,delta:36,ifgr:40,rfgr:3,port:'C',correction:reference?-19:null};
                if(action==='sample') history=[row,{...row,t:now-3600,noise:-95,delta:41}];
                if(action==='trial') history.unshift({...row,trial:trial.base,total:trial.total,rfgr:trial.rf,ifgr:trial.ig,delta:trial.ig===45?40:36});
                return route.fulfill({json:{plan:null,rows:names[0]==='websdrv2'?history:[]}});
            });
            await page.goto('http://127.0.0.1:'+server.address().port+'/?lab#radio/lab');
            await page.getByText('Automatic logging off').waitFor();
            await page.getByText('Measure pair').click();
            await page.getByText('Gain comparison').waitFor();
            assert.equal(await page.locator('.lab-hours button:enabled').count(),2);
            await page.locator('.lab-hours button:enabled').first().click();
            assert.ok((await page.locator('.lab-axis + p').innerText()).includes('dB'));
            await page.locator('.lab-tabs').getByText('Gain sweep').click();
            await page.getByLabel('RF steps').fill('3');
            page.once('dialog',d=>d.accept());
            await page.getByText('Start sweep').click();
            await page.getByText(/Try RF 3/).waitFor();
            assert.equal(history.filter(r=>r.trial).length,9);
            await page.locator('.lab-tabs').getByText('Gain Advisor').click();
            await page.getByText(/Collect three matching/).waitFor();
            const sweeps = [0,1,2].map(i=>history.slice(0,10).map(r=>({...r,
                t:r.t-i*600,trial:r.trial?r.trial-i*600:null,at:r.at+i*50000,quiet:r.quiet+i*50000})));
            const advice = groups=>page.evaluate(rs=>labAdvice(rs).message,groups.flat());
            assert.match(await advice(sweeps), /Test RF 3 .* IF 45/);
            for(const mismatch of [{port:'A'},{key:'sdrplay|hf0'},{rate:2000000},{center:14900000},
                {reference:-73},{held:true},{ifgr:50},{t:now-18000}]) {
                const groups=structuredClone(sweeps);
                Object.assign(groups[2].at(-1),mismatch);
                assert.doesNotMatch(await advice(groups), /Test RF/);
            }
            const partial=structuredClone(sweeps);
            partial[1].shift();
            assert.doesNotMatch(await advice(partial), /Test RF/);
            const conflicting=structuredClone(sweeps);
            conflicting[1].filter(r=>r.ifgr===45).forEach(r=>r.delta=30);
            assert.match(await advice(conflicting), /Keep station gain/);
            history=sweeps.flat();
            await page.locator('.lab-strip button').click();
            await page.getByText(/Test RF 3 .* IF 45/).waitFor();
            assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
            await page.locator('.lab-tabs').getByText('History').click();
            const csv=page.waitForEvent('download');
            await page.getByText('Export CSV').click();
            assert.match(fs.readFileSync(await (await csv).path(),'utf8'),/14200000,14210000|-54|-95/);
            assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
            await page.locator('.lab-tabs').getByText('SMG calibration').click();
            await page.getByText('Measure offset').click();
            await page.getByText(/Suggested absolute offset −19.0/).waitFor();
            await page.getByLabel('Receiver',{exact:true}).selectOption(names[1]);
            await page.getByText(/No samples yet/).waitFor();
            state.terminal=false;
            assert.deepEqual(errors,[]);
            console.log('RadioOps browser smoke passed at '+width+' px');
            await page.close();
        }
    } finally {await browser.close();server.close();}
})().catch(error=>{console.error(error);server.close();process.exitCode=1;});

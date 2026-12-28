/* Exercise the real RadioOps UI against a local, read-only synthetic fixture. */
const assert = require('node:assert/strict');
const http = require('node:http');
const path = require('node:path');
const fs = require('node:fs');
const {chromium} = require('playwright');
const web = path.resolve(__dirname,'../web');
const now = Date.now()/1000, stamp = new Date(now*1000).toISOString().replace('Z','+00:00');
const names = ['websdrv2','optiplexsdr'];
// Synthetic map-like grid with a large blank right half and a phasing bar.
const image = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAUAAAADACAAAAABQPOUaAAABt0lEQVR4nO3ZIQ7AIBQFQXTvf1wEqaptsgJIZhyuWfFE/3hIxu4PuJ2AkYDRG3B+jnrNGwgYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRid/Et/d5tfBIwEjGxgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRg5CYSCRgJGNnASMBIwEjASMBIwEjASMBIwEjASMBIwEjASMBIwEjASMBIwEjAyE0kEjASMLKBkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkZtIJGAkYGQDIwEjASMBIwEjASMBIwEjASMBIwEjASMBIwEjASMBIwEjASMBIzeRSMBIwMgGRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRm4ikYCRgJENjASMBIwEjASMBIwEjASMBIwEjASMBIwEjASMBIwEjASMBIwEjNxEIgEjASMbGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGAkYCRgJGLmJRAJGAkY2MBIwEjASMBIwEjASMBIwEjASMBIwEjASMFpvPD3s02DrnAAAAABJRU5ErkJggg==','base64');
const charts = [names[0],names[1],names[1]].map((site,i) => ({
    id: String(i+1).padStart(32,'0'), site, remote_id: String(i+5).padStart(32,'0'),
    station_hint: i===2 ? 'DWD' : 'NMF', frequency_hz: [6338600,9108100,7878100][i], received_at: stamp, source: 'scheduled',
    receiver:'K2AAM',sdr:'RSPdx-R2',profile:'HF',antenna:'C',completion:'end_marker',width:320,height:192,ioc:576,lpm:120,depth:8,format:'png',bytes:image.length,
    quality:{model:1,state:'scored',score:i?72:91,metrics:{contrast:90},flags:[],matchable:true},
    image_path:'/api/faxes/image/'+String(i+1).padStart(32,'0')
}));
const data = {listeners:2,load:21,temp:45,memory:38,disk:22,uptime:7200,version:'1.2.135',commit:'test',
    radios:1,service:'active',web:true,sdrplay:'active',broken:[],failed:[],sdrs:[{name:'RSPdx-R2',active_profile:'HF',listeners:2}],
    update:{state:'done',notes:[]},linux:0,reboot:false};
const state={now,receivers:[{name:names[0],here:true,checked:true,data,behind:true,changes:['Test update'],url:'https://example.invalid'},
    {name:names[1],checked:true,data:null,error:'Receiver offline',since:now-120,behind:false,changes:[]}],
    job:null,latest:{at:now,commit:'new',error:''},terminal:false,terminals:[],trouble:[{name:names[1],text:'Receiver offline',since:now-120,fixing:false}],build:'test',paused:false};
const ops={events:[{t:now,name:names[0],text:'Receiver online',level:'good'}],faxes:{count:3,bytes:3*image.length,today:3,latest:now,enabled:true,max_count:3000,max_age_days:90,max_bytes:1073741824,quality:{model:1,scored:3,pending:0,failed:0,enabled:true,available:true},receivers:names.map((name,i)=>({name,state:i?'offline':'ready',checked:now,last_success:now,local:{count:charts.filter(c=>c.site===name).length,today:charts.filter(c=>c.site===name).length,latest:now},remote:{active_decoders:[{frequency_hz:6338600}],windows:[],archive_enabled:true}}))}};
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
    if(url.pathname==='/api/faxes/heatmap') {
        const group={station:'NMF',frequency_hz:6338600,count:6,scored:5,median:82,good:3,fair:1,poor:1,pending:1,unavailable:0,best_hour:6,best_hour_scored:5};
        return json({days:7,min_scores:5,channels:[group],receiver_paths:[{...group,receiver:names[0],sdr:'RSPdx-R2',profile:'HF',antenna:'C'}],hours:Array.from({length:12},(_,i)=>i*2),rows:[{frequency_hz:6338600,cells:Array.from({length:12},(_,i)=>({count:i===3?2:0,scored:i===3?2:0,median:i===3?82:null}))}]});
    }
    if(url.pathname.startsWith('/api/faxes/matches/')) return json({reason:'Highest estimated image quality among likely matches.',recommended_id:charts[0].id,candidates:charts.slice(0,2)});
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
    const browser=await chromium.launch({headless:true,executablePath:process.env.RADIOOPS_CHROMIUM_PATH || undefined});
    try {
        for(const width of [1280,390]){
            const page=await browser.newPage({viewport:{width,height:900}});
            const errors=[];page.on('pageerror',e=>errors.push(e.message));
            await page.goto('http://127.0.0.1:'+server.address().port);
            await page.getByRole('heading',{name:'Operations',exact:true}).waitFor();
            await page.waitForFunction(n=>document.querySelector('#ops-fax')?.textContent.includes(n+' saved charts'),charts.length);
            assert.equal(await page.locator('.receiver-card').count(),2);
            assert.ok(await page.locator('#ops-alerts').innerText().then(s=>s.includes('Receiver offline')));
            assert.ok(await page.locator('#ops-events').innerText().then(s=>s.includes('Receiver online')));
            assert.ok(await page.locator('.receiver-radio').innerText().then(s=>s.includes('HF')));
            assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
            const before=posts;
            await page.locator('#list').getByRole('button',{name:'Update',exact:true}).click();
            assert.equal(posts,before,'first click only asks for confirmation');
            await page.locator('#list').getByRole('button',{name:'Update now?',exact:true}).waitFor();
            await page.locator('#nav').getByRole('link',{name:'Weather fax',exact:true}).click();
            await page.waitForFunction(()=>document.querySelectorAll('.fax-card').length===3);
            assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
            await page.locator('.fax-heat').waitFor();
            await page.locator('.fax-history').getByText('82/100',{exact:true}).waitFor();
            await page.getByLabel('Reception breakdown').selectOption('receiver_paths');
            await page.locator('.fax-history').getByText('RSPdx-R2 · HF · Antenna C',{exact:true}).waitFor();
            assert.ok(await page.locator('.fax-heat').innerText().then(s=>s.includes('82')));
            assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
            await page.getByText('Image quality 91/100',{exact:true}).waitFor();
            await page.getByRole('button',{name:'Find likely matches',exact:true}).first().click();
            await page.getByText('Recommended candidate',{exact:true}).waitFor();
            assert.equal(await page.locator('dialog[open] .fax-card').count(),2);
            await page.locator('dialog[open]').getByRole('button',{name:'Close',exact:true}).click();
            await page.getByRole('button',{name:'Enhance preview',exact:true}).first().click();
            const editor=page.locator('dialog.fax-enhance[open]');
            await editor.getByText('Enhanced preview · 320 × 192 px',{exact:true}).waitFor();
            await editor.getByRole('button',{name:'Auto crop right margin'}).click();
            await editor.getByText(/Suggested crop of/).waitFor();
            await page.waitForFunction(()=>document.querySelector('dialog.fax-enhance canvas').width<220);
            const cw=await editor.locator('canvas').evaluate(n=>n.width);
            assert.ok(cw>155 && cw<220);
            await editor.getByRole('button',{name:'Rotate right 90°'}).click();
            await page.waitForFunction(()=>document.querySelector('dialog.fax-enhance canvas').width===192);
            assert.equal(await editor.locator('canvas').evaluate(n=>n.height),cw);
            await editor.getByRole('button',{name:'Original',exact:true}).click();
            await editor.getByText('Original preview · 320 × 192 px',{exact:true}).waitFor();
            assert.equal(await editor.getByRole('button',{name:'Download enhanced PNG'}).isDisabled(),true);
            await editor.getByRole('button',{name:'Enhanced',exact:true}).click();
            await page.waitForFunction(n=>document.querySelector('dialog.fax-enhance canvas').width===192 && document.querySelector('dialog.fax-enhance canvas').height===n,cw);
            await editor.getByLabel('Horizontal wrap',{exact:true}).press('Home');
            await editor.getByText(/Horizontal crop reset/).waitFor();
            await editor.getByRole('button',{name:'Reset adjustments'}).click();
            await editor.getByText('Enhanced preview · 320 × 192 px',{exact:true}).waitFor();
            await editor.getByText('Mild speckle cleanup',{exact:true}).click();
            const download=page.waitForEvent('download');
            await editor.getByRole('button',{name:'Download enhanced PNG'}).click();
            assert.ok((await download).suggestedFilename().endsWith('-enhanced.png'));
            assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
            await editor.getByRole('button',{name:'Close',exact:true}).click();
            await page.locator('dialog.fax-enhance').waitFor({state:'detached'});
            assert.equal(posts,before,'enhancements must never write to the server');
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
            assert.deepEqual(errors,[]);
            console.log('RadioOps browser smoke passed at '+width+' px');
            await page.close();
        }
    } finally {await browser.close();server.close();}
})().catch(error=>{console.error(error);server.close();process.exitCode=1;});

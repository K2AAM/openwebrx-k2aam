'use strict';

const faxFreq = n => (n / 1000).toLocaleString('en-US', {maximumFractionDigits: 3, useGrouping: false}) + ' kHz USB';
const faxUtc = s => s ? s.replace('T', ' ').replace('+00:00', ' UTC') : '—';
const faxMiB = n => (n / 1048576).toFixed(1) + ' MiB';
const faxStations = {NMF: 'Boston', NMG: 'New Orleans', NMC: 'Point Reyes', NOJ: 'Kodiak',
    KVM70: 'Honolulu', DWD: 'Pinneberg', GYA: 'Northwood'};
const faxStation = s => (Object.hasOwn(faxStations, s) ? s + ' · ' + faxStations[s] : (s || 'Unknown station'));
const faxWhy = s => ({end_marker: 'End marker', length_limit: 'Length limit', retuned: 'Retuned', interrupted: 'Interrupted', new_header: 'New page'}[s] || s || 'Unknown');

const faxGrade = score => score >= 80 ? 'good' : score >= 55 ? 'fair' : 'poor';
function faxCard(item, choose, selected, compare=false, onMatch=null, recommended=false) {
    const node = el('article', 'fax-card'), head = el('div', 'fax-card-head'), title = el('div');
    title.append(el('strong', '', faxStation(item.station_hint)), el('span', 'small', faxFreq(item.frequency_hz)));
    const check = el('input'); check.type = 'checkbox'; check.checked = selected;
    const label = el('label', 'fax-select'); label.append(check, el('span', '', 'Compare'));
    check.onchange = () => { if (!choose(item, check.checked)) check.checked = false; };
    head.append(title);
    if (!compare) head.append(label);
    const preview = link('', item.image_path, 'fax-preview'); preview.target = '_blank'; preview.rel = 'noopener';
    const img = el('img'); img.src = item.image_path; img.alt = 'Weather fax from ' + item.site; img.loading = 'lazy';
    img.onerror = () => { preview.replaceChildren(el('span', 'small', 'Chart unavailable or expired')); };
    preview.append(img);
    const body = el('div', 'fax-meta');
    body.append(el('strong', '', item.site), el('span', '', faxUtc(item.received_at)),
        el('span', 'small', [item.sdr, item.profile, item.antenna && 'Antenna ' + item.antenna].filter(Boolean).join(' · ')),
        el('span', 'small', [item.source, faxWhy(item.completion), 'IOC ' + item.ioc, item.lpm + ' LPM', item.width + ' × ' + item.height].filter(Boolean).join(' · ')));
    const download = link('Download', item.image_path, 'button'); download.download = 'FAX-' + item.id + '.' + item.format;
    const q = item.quality || {};
    const quality = el('div', 'fax-quality');
    if (q.state === 'scored') {
        quality.append(el('strong', 'fax-score '+faxGrade(q.score), 'Image quality '+q.score+'/100'));
        if (recommended) quality.append(el('strong','ok','Recommended candidate'));
        const details = el('details'); details.append(el('summary','small','Why this score?'));
        const metrics = Object.entries(q.metrics || {}).map(([k,v])=>k.replaceAll('_',' ')+': '+v+'/100').join(' · ');
        details.append(el('p','small',metrics), el('p','small',(q.flags || []).join(' · ') || 'No major artifacts flagged'));
        quality.append(details);
        if (onMatch && q.matchable) {
            const button=el('button','','Find likely matches'); button.onclick=()=>onMatch(item); quality.append(button);
        }
    } else quality.append(el('span','small',q.state === 'error' ? 'Image analysis unavailable' : 'Quality analysis pending'));
    const enhance=el('button','','Enhance preview');enhance.onclick=()=>FaxPreview.open(item);
    node.append(head, preview, body, quality, enhance, download);
    return node;
}

window.addEventListener('DOMContentLoaded', () => {
    views.faxes = {
        build(box) {
            this.box = box; this.selected = new Map(); this.offset = 0; this.serial = (this.serial || 0) + 1; this.total = 0; this.applied = {}; this.heatSerial = (this.heatSerial||0)+1; this.matchSerial = (this.matchSerial||0)+1;
            const header = el('header', 'ops-header'), heading = el('div');
            heading.append(el('h1', '', 'Weather fax'), el('p', 'small', 'A single archive of completed charts across your receivers. All times UTC.'));
            const refresh = el('button', '', 'Refresh'); refresh.onclick = () => this.load();
            header.append(heading, refresh);
            this.metrics = el('section', 'ops-metrics');
            this.status = el('section', 'panel fax-status');
            const statusHead = el('div', 'ops-section-head'); statusHead.append(el('h2', '', 'Live capture status'));
            this.status.append(statusHead, this.captureStatus = el('div'));
            const filters = el('form', 'fax-filters'), mk = (label, options) => {
                const l = el('label'); l.append(el('span', 'small', label)); const s = el('select');
                options.forEach(([val, name]) => { const option = el('option', '', name); option.value = val; s.append(option); });
                l.append(s); filters.append(l); return s;
            };
            this.site = mk('Receiver', [['', 'All receivers']]);
            this.station = mk('Station hint', [['', 'All stations'], ...Object.entries(faxStations).map(([code, name]) => [code, code + ' ' + name]), ['unknown', 'Unknown']]);
            this.source = mk('Source', [['', 'All sources'], ['scheduled', 'Scheduled'], ['continuous', 'Continuous'], ['interactive', 'Interactive']]);
            const freq = el('label'); freq.append(el('span', 'small', 'Dial frequency (kHz)'));
            this.frequency = el('input'); this.frequency.type = 'text'; this.frequency.inputMode = 'decimal'; this.frequency.placeholder = '6338.6';
            freq.append(this.frequency); filters.append(freq, el('button', 'main', 'Filter'));
            filters.onsubmit = e => {
                e.preventDefault();
                const input = this.frequency.value.trim(), val = Number(input), hz = Math.round(val*1000);
                if (input && (!/^\d+(\.\d{1,3})?$/.test(input) || !Number.isSafeInteger(hz) || hz < 1 || hz > 100000000000)) {
                    this.message.textContent = 'Enter an exact dial frequency in kHz (up to 3 decimal places).'; return;
                }
                this.applied = {receiver:this.site.value,station:this.station.value,source:this.source.value,frequency_hz:input ? hz : null};
                this.offset = 0; this.load();
            };
            const analysis = el('section','panel fax-analysis'), analysisHead = el('div','ops-section-head');
            this.days=el('select'); this.days.setAttribute('aria-label','Reception history period');
            [7,30,90].forEach(n=>{const opt=el('option','','Last '+n+' days');opt.value=n;this.days.append(opt);});
            this.days.onchange=()=>this.loadHeatmap();
            analysisHead.append(el('h2','','Reception history · UTC'),this.days);
            this.analysisStatus=el('p','small'); this.heatmap=el('div','fax-heat-scroll');
            const historyHead=el('div','ops-section-head');
            this.historyMode=el('select');this.historyMode.setAttribute('aria-label','Reception breakdown');
            for(const [v,t] of [['channels','By station and frequency'],['receiver_paths','By receiver and antenna']]) {
                const opt=el('option','',t);opt.value=v;this.historyMode.append(opt);
            }
            this.historyMode.onchange=()=>this.drawHistory(this.historyData);
            this.history=el('div','fax-heat-scroll');this.historyData=null;
            historyHead.append(el('h3','','Reception breakdown'),this.historyMode);
            analysis.append(analysisHead,el('p','small','Median estimated image quality by dial frequency and two-hour UTC block. Counts are saved charts, not reception success rates or RF SNR.'),this.analysisStatus,this.heatmap,historyHead,
                el('p','small','Compare saved-chart quality and counts. Receiver paths include profile and antenna; reception conditions may differ. Rankings are observational, not a prediction.'),this.history);
            const tools = el('div', 'ops-section-head fax-tools'); this.count = el('h2', '', 'Captured charts');
            this.compare = el('button', '', 'Compare selected (0)'); this.compare.disabled = true; this.compare.onclick = () => this.showCompare();
            tools.append(this.count, this.compare);
            this.message = el('p', 'small'); this.message.setAttribute('role', 'status');
            this.grid = el('div', 'fax-grid');
            const pages = el('div', 'fax-pages'); this.prev = el('button', '', 'Newer'); this.next = el('button', '', 'Older');
            this.prev.onclick = () => { this.offset = Math.max(0, this.offset - 24); this.load(); };
            this.next.onclick = () => { this.offset += 24; this.load(); };
            this.prev.disabled = this.next.disabled = true; pages.append(this.prev, this.next);
            this.dialog = el('dialog', 'fax-dialog'); const bar = el('div', 'fax-dialog-bar'); bar.append(this.compareTitle=el('h2', '', 'Compare received charts'));
            const close = el('button', '', 'Close'); close.onclick = () => this.dialog.close(); bar.append(close);
            this.compareGrid = el('div', 'fax-grid fax-compare'); this.dialog.append(bar, this.compareNote=el('p', 'small'), this.compareGrid);
            box.append(header, this.metrics, this.status, filters, analysis, tools, this.message, this.grid, pages, this.dialog);
            this.load();
        },
        update() {},
        tick() { this.load(true); },
        leave() { ++this.serial; ++this.heatSerial; ++this.matchSerial; },
        choose(item, checked) {
            if (checked && this.selected.size >= 4) { this.message.textContent = 'Choose up to four charts to compare.'; return false; }
            if (checked) this.selected.set(item.id, item); else this.selected.delete(item.id);
            this.compare.textContent = 'Compare selected (' + this.selected.size + ')';
            this.compare.disabled = this.selected.size < 2; return true;
        },
        showCompare() {
            ++this.matchSerial;
            this.compareTitle.textContent='Compare received charts';
            this.compareNote.textContent='Compare by station, frequency and time. Matching reception is not automatically verified.';
            this.compareGrid.replaceChildren(...[...this.selected.values()].map(item => faxCard(item, () => true, true, true)));
            this.dialog.showModal();
        },
        async showMatches(item) {
            const seq=++this.matchSerial, box=this.box;
            this.compareTitle.textContent='Likely matching charts';
            this.compareNote.textContent='Searching the archive…';
            this.compareGrid.replaceChildren(); this.dialog.showModal();
            try {
                const result=await call('/api/faxes/matches/'+item.id);
                if(seq!==this.matchSerial || box!==this.box || !box.isConnected || !this.dialog.open) return;
                this.compareNote.textContent=result.reason+' Image similarity is not proof of chart identity; originals are retained.';
                this.compareGrid.replaceChildren(...result.candidates.map(c=>faxCard(c,()=>true,false,true,null,c.id===result.recommended_id)));
            } catch(e) {
                if(seq===this.matchSerial && this.dialog.open) this.compareNote.textContent=e.message;
            }
        },
        async loadHeatmap() {
            const seq=++this.heatSerial, box=this.box;
            const params=new URLSearchParams({days:this.days.value});
            for(const [key,val] of Object.entries(this.applied)) if(val) params.set(key,val);
            try {
                const data=await call('/api/faxes/heatmap?'+params);
                if(seq!==this.heatSerial || box!==this.box || !box.isConnected || view!==this) return;
                this.historyData=data;this.drawHistory(data);
                if(!data.rows.length) {this.heatmap.replaceChildren(el('p','small','No stored reception data for these filters.'));return;}
                const t=el('table','fax-heat'), thead=el('thead'), tr=el('tr'), tb=el('tbody');
                tr.append(el('th','','Dial kHz'));
                data.hours.forEach(h=>tr.append(el('th','',String(h).padStart(2,'0')+' UTC')));
                thead.append(tr);
                for(const r of data.rows) {
                    const rr=el('tr'), label=el('th','',faxFreq(r.frequency_hz).replace(' kHz USB',''));label.scope='row';rr.append(label);
                    r.cells.forEach((c,i)=>{
                        const cell=el('td',c.median==null?'fax-heat-none':'fax-heat-cell '+faxGrade(c.median));
                        cell.append(el('strong','',c.median==null?'—':String(c.median)),el('span','',c.count?c.count+' chart'+(c.count===1?'':'s'):''));
                        cell.title=String(data.hours[i]).padStart(2,'0')+':00–'+String(data.hours[i]+2).padStart(2,'0')+':00 UTC · '+c.scored+' scored / '+c.count+' saved';
                        rr.append(cell);
                    });tb.append(rr);
                }
                t.append(thead,tb);
                this.heatmap.replaceChildren(t,el('p','small','— = no score (no chart or pending analysis). '+(data.truncated?'Showing the 64 most active frequencies.':'')));
            } catch(e) {if(seq===this.heatSerial && box.isConnected) {
                this.heatmap.replaceChildren(el('p','warn','Reception history unavailable: '+e.message));
                this.historyData=null;this.history.replaceChildren();
            }}
        },
        drawHistory(data) {
            const mode=this.historyMode.value;
            if(!data || !data[mode]?.length) {
                this.history.replaceChildren(el('p','small','No saved charts for this breakdown.'));return;
            }
            const table=el('table','fax-history'), head=el('thead'), tr=el('tr'), body=el('tbody');
            const byPath=mode==='receiver_paths';
            for(const name of ['Station / dial frequency',...(byPath?['Receiver path']:[]),'Median quality','Good / fair / poor','Scored / saved','Best 2h UTC'])
                tr.append(el('th','',name));
            head.append(tr);
            for(const r of data[mode]) {
                const row=el('tr'), title=el('th','');title.scope='row';
                title.append(el('strong','',faxStation(r.station)),el('span','small',faxFreq(r.frequency_hz)));
                row.append(title);
                if(byPath) {
                    const path=el('td','');path.append(el('strong','',r.receiver),el('span','small',[r.sdr,r.profile,r.antenna?'Antenna '+r.antenna:'Antenna unknown'].filter(Boolean).join(' · ')));row.append(path);
                }
                const quality=el('td','');quality.append(el('strong',r.median==null?'':'fax-score '+faxGrade(r.median),r.median==null?'—':r.median+'/100'));
                if(r.scored<data.min_scores)quality.append(el('span','small','Limited sample'));
                const counts=el('td','',r.good+' / '+r.fair+' / '+r.poor);
                const saved=el('td','');saved.append(el('strong','',r.scored+' / '+r.count));
                if(r.pending||r.unavailable)saved.append(el('span','small',r.pending+' pending · '+r.unavailable+' unavailable'));
                const time=el('td','',r.best_hour==null?'—':String(r.best_hour).padStart(2,'0')+':00 ('+r.best_hour_scored+' scored)');
                row.append(quality,counts,saved,time);body.append(row);
            }
            table.append(head,body);
            this.history.replaceChildren(table,el('p','small','At least '+data.min_scores+' scored charts per group or time block for ranking. Good ≥80, fair 55–79, poor <55. Best UTC block is the highest unique observed median. '+(data[mode+'_truncated']?'Showing up to 64 groups.':'')));
        },
        async load(background=false) {
            const serial = ++this.serial, box = this.box;
            this.loadHeatmap();
            const params = new URLSearchParams({limit: 24, offset: this.offset});
            for (const [key,val] of Object.entries(this.applied)) if (val) params.set(key,val);
            if (!background) this.message.textContent = 'Loading charts…';
            try {
                const [result, ops] = await Promise.all([call('/api/faxes?' + params), call('/api/operations')]);
                if (serial !== this.serial || box !== this.box || !box.isConnected || view !== this) return;
                this.drawStatus(ops.faxes);
                this.total = result.total;
                if (this.offset && !result.captures.length && result.total) { this.offset = Math.floor((result.total - 1)/24)*24; return this.load(); }
                this.count.textContent = result.total + ' captured chart' + (result.total === 1 ? '' : 's');
                for(const c of result.captures) if(this.selected.has(c.id)) this.selected.set(c.id,c);
                const key = JSON.stringify(result.captures.map(c => [c.id,c.quality]));
                if (key !== this.grid.dataset.key) {
                    this.grid.dataset.key = key;
                    this.grid.replaceChildren(...(result.captures.length ? result.captures.map(item => faxCard(item, (i,on) => this.choose(i,on), this.selected.has(item.id), false, i=>this.showMatches(i))) :
                        [el('p', 'fax-empty', 'No matching charts in the central archive yet.')]));
                }
                this.message.textContent = result.total ? (this.offset + 1) + '–' + Math.min(this.offset + 24,result.total) + ' of ' + result.total : '';
                this.prev.disabled = this.offset === 0; this.next.disabled = this.offset + 24 >= result.total;
            } catch(e) { if (serial === this.serial && box.isConnected) this.message.textContent = e.message; }
        },
        drawStatus(f) {
            if (!f || f.error) { this.captureStatus.replaceChildren(el('p', 'warn', f && f.error || 'Archive unavailable')); return; }
            const prior = this.site.value;
            const names = [...new Set([...f.receivers.map(r => r.name), ...(state ? state.receivers.map(r => r.name) : [])])].sort();
            if (prior && !names.includes(prior)) names.push(prior);
            this.site.replaceChildren(...[['','All receivers'],...names.map(n => [n,n])].map(([v,t]) => {const o=el('option','',t);o.value=v;return o;})); this.site.value = prior;
            this.metrics.replaceChildren(opsMetric('Stored charts', String(f.count), 'Up to ' + f.max_count.toLocaleString()),
                opsMetric('Received today', String(f.today), 'UTC'), opsMetric('Image storage', faxMiB(f.bytes), 'of ' + faxMiB(f.max_bytes)),
                opsMetric('Collection', f.enabled ? 'Enabled' : 'Paused', f.max_age_days + ' days retention', f.enabled ? 'ok' : 'warn'));
            const q=f.quality;
            this.analysisStatus.textContent=q ? q.scored+' analyzed · '+q.pending+' pending · '+q.failed+' unavailable. '+(!q.available?'ImageMagick needed.':!q.enabled?'Analysis paused.':'Experimental scoring model '+q.model+'.') : 'Image analysis unavailable.';
            const rows = [];
            for (const r of f.receivers) {
                const line = el('div','fax-status-row'), left = el('div'), right = el('div');
                const fresh = f.enabled && r.state === 'ready' && Date.now()/1000 - (r.checked || 0) < 360;
                left.append(el('strong','',r.name),el('span','small',r.local.today + ' today · ' + r.local.count + ' saved centrally'));
                const remote = r.remote || {}, active = Array.isArray(remote.active_decoders) ? remote.active_decoders : [];
                const windows = Array.isArray(remote.windows) ? remote.windows : [];
                const upcoming = windows.find(w => !w.active);
                right.append(el('span',fresh ? 'ok' : 'warn',fresh ? 'Synced · ' + opsWhen(r.checked) : r.state === 'archived' ? 'Archived receiver' : !f.enabled ? 'Collection paused' : r.state === 'ready' ? 'Status stale' : r.state),
                    el('span','small', fresh ? active.length ? active.map(d => faxFreq(d.frequency_hz)).join(' · ') : 'No active fax decoder' : r.error || 'Waiting for next poll'));
                if (fresh && upcoming) right.append(el('span','small','Next: ' + (upcoming.station || 'Custom') + ' · ' + faxUtc(upcoming.broadcast_at)));
                if (fresh && remote.archive_enabled === false) right.append(el('span','warn','Receiver persistent archive disabled'));
                if (fresh && r.skipped) right.append(el('span','small',r.skipped + ' skipped / unavailable this poll'));
                line.append(left,right); rows.push(line);
            }
            this.captureStatus.replaceChildren(...(rows.length ? rows : [el('p','small','Waiting for receivers to be checked.')]));
        }
    };
});

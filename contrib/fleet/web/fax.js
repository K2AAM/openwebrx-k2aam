'use strict';

const faxFreq = n => (n / 1000).toLocaleString('en-US', {maximumFractionDigits: 3, useGrouping: false}) + ' kHz USB';
const faxUtc = s => s ? s.replace('T', ' ').replace('+00:00', ' UTC') : '—';
const faxMiB = n => (n / 1048576).toFixed(1) + ' MiB';
const faxStations = {NMF: 'Boston', NMG: 'New Orleans', NMC: 'Point Reyes', NOJ: 'Kodiak',
    KVM70: 'Honolulu', DWD: 'Pinneberg', GYA: 'Northwood'};
const faxStation = s => (Object.hasOwn(faxStations, s) ? s + ' · ' + faxStations[s] : (s || 'Unknown station'));
const faxWhy = s => ({end_marker: 'End marker', length_limit: 'Length limit', retuned: 'Retuned', interrupted: 'Interrupted', new_header: 'New page'}[s] || s || 'Unknown');

function faxDuration(seconds) {
    const n=Math.round(seconds);
    return Math.floor(n/60)+'m '+String(n%60).padStart(2,'0')+'s';
}

function faxCard(item, choose, selected, compare=false) {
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
    const d=item.diagnostics || {}, timings=[];
    if (d.scan_seconds!=null) timings.push(faxDuration(d.scan_seconds)+' scanned');
    if (d.elapsed!=null) timings.push(faxDuration(d.elapsed)+' elapsed');
    if (d.typical_seconds) timings.push(faxDuration(d.typical_seconds)+' typical ('+d.baseline_count+' prior pages)');
    if (timings.length) body.append(el('span','small',timings.join(' · ')));
    if (item.finished_at) body.append(el('span','small','Saved '+faxUtc(item.finished_at)));
    if (d.short) body.append(el('span','warn','Shorter than usual for this channel'));
    if (d.also_stopped?.length) body.append(el('span','warn','Also interrupted within 5 s · '+d.also_stopped.map(faxFreq).join(', ')));
    const actions=el('div','filters'), inspect=el('button','','Inspect');
    inspect.onclick=()=>faxInspect(item,img);
    actions.append(inspect,download);
    node.append(head, preview, body, actions);
    return node;
}

window.addEventListener('DOMContentLoaded', () => {
    views.faxes = {
        build(box) {
            this.box = box; this.selected = new Map(); this.offset = 0; this.serial = (this.serial || 0) + 1; this.total = 0; this.applied = {};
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
            const tools = el('div', 'ops-section-head fax-tools'); this.count = el('h2', '', 'Captured charts');
            this.compare = el('button', '', 'Compare selected (0)'); this.compare.disabled = true; this.compare.onclick = () => this.showCompare();
            tools.append(this.count, this.compare);
            this.message = el('p', 'small'); this.message.setAttribute('role', 'status');
            this.grid = el('div', 'fax-grid');
            const pages = el('div', 'fax-pages'); this.prev = el('button', '', 'Newer'); this.next = el('button', '', 'Older');
            this.prev.onclick = () => { this.offset = Math.max(0, this.offset - 24); this.load(); };
            this.next.onclick = () => { this.offset += 24; this.load(); };
            this.prev.disabled = this.next.disabled = true; pages.append(this.prev, this.next);
            this.dialog = el('dialog', 'fax-dialog'); const bar = el('div', 'fax-dialog-bar'); bar.append(el('h2', '', 'Compare received charts'));
            const close = el('button', '', 'Close'); close.onclick = () => this.dialog.close(); bar.append(close);
            this.compareGrid = el('div', 'fax-grid fax-compare'); this.dialog.append(bar, el('p', 'small', 'Compare by station, frequency and time. Matching reception is not automatically verified.'), this.compareGrid);
            box.append(header, this.metrics, this.status, filters, tools, this.message, this.grid, pages, this.dialog);
            this.load();
        },
        update() {},
        tick() { this.load(true); },
        leave() { ++this.serial; },
        choose(item, checked) {
            if (checked && this.selected.size >= 4) { this.message.textContent = 'Choose up to four charts to compare.'; return false; }
            if (checked) this.selected.set(item.id, item); else this.selected.delete(item.id);
            this.compare.textContent = 'Compare selected (' + this.selected.size + ')';
            this.compare.disabled = this.selected.size < 2; return true;
        },
        showCompare() {
            this.compareGrid.replaceChildren(...[...this.selected.values()].map(item => faxCard(item, () => true, true, true)));
            this.dialog.showModal();
        },
        async load(background=false) {
            const serial = ++this.serial, box = this.box;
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
                const key = JSON.stringify(result.captures.map(c => [c.id,c.diagnostics]));
                if (key !== this.grid.dataset.key) {
                    this.grid.dataset.key = key;
                    this.grid.replaceChildren(...(result.captures.length ? result.captures.map(item => faxCard(item, (i,on) => this.choose(i,on), this.selected.has(item.id))) :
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

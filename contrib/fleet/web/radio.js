'use strict';
const colorOf = name => SERIES[Math.max(0, state.receivers.findIndex(r => r.name === name)) % SERIES.length];
const signed = (n, digits) => (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toFixed(digits === undefined ? 1 : digits);

function named(name) { const s = el('span', 'who'), i = el('i'); i.style.background = colorOf(name); s.append(i, name); return s; }
function tableOf(heads, rows) {
    const table = el('table'), first = el('tr');
    heads.forEach(h => { const th = el('th'); th.append(h); first.append(th); }); table.append(first);
    rows.forEach(cells => { const tr = el('tr'); cells.forEach((c, i) => { const td = el('td', i ? 'n' : ''); td.append(c === null || c === undefined ? '–' : c); tr.append(td); }); table.append(tr); });
    const wrap = el('div', 'wide'); wrap.append(table); return wrap;
}
function ranges(place, options, now, pick) {
    const list = options.map(([hours, text]) => {
        const b = el('button', '', text); b.onclick = () => { list.forEach(x => x.setAttribute('aria-pressed', x === b)); pick(hours); };
        b.setAttribute('aria-pressed', hours === now); return b;
    });
    place.append(...list);
}

const pages = {};
window.addEventListener('DOMContentLoaded', () => { views.radio = {
    build(box, tab) {
        this.tab = pages[tab] ? tab : 'compare';
        const head = el('header', 'server'), tabs = el('nav', 'tabs');
        head.append(el('h1', '', 'Radio'), tabs); box.append(head);
        for (const [id, text] of [['compare', 'Compare'], ['lab', 'Receiver Lab'], ['decodes', 'Decodes'], ['beacons', 'Beacons'], ['noise', 'Noise floor'], ['listening', 'Listeners']]) {
            const a = link(text, '#radio/' + id); if (id === this.tab) a.setAttribute('aria-current', 'page'); tabs.append(a);
        }
        this.body = el('div'); box.append(this.body); this.ready = false;
        this.page = pages[this.tab];
        const on = tabs.querySelector('[aria-current]'); tabs.scrollLeft = on.offsetLeft - tabs.clientWidth / 2;
    },
    update() { if (!this.ready) { this.ready = true; this.page.build(this.body); } },
    tick() { if (this.page.tick) this.page.tick(); },
    leave() { if (this.page.leave) this.page.leave(); }
}; });

// ---- the same frequency on every receiver
pages.compare = {
    build(box) {
        const form = el('form', 'filters'), input = el('input'), go = el('button', 'main', 'Measure');
        input.type = 'text'; input.inputMode = 'decimal'; input.placeholder = 'kHz'; input.setAttribute('aria-label', 'Frequency in kHz'); input.className = 'freq';
        input.value = this.value || '10000'; form.append(input, go);
        const quick = el('div', 'legend');
        [['WWV 2.5', 2500], ['WWV 5', 5000], ['WWV 10', 10000], ['WWV 15', 15000], ['WWV 20', 20000], ['40 m FT8', 7075], ['20 m FT8', 14075]].forEach(([text, khz]) => {
            const b = el('button', '', text); b.type = 'button'; b.onclick = () => { input.value = khz; run(); }; quick.append(b);
        });
        const about = el('p', 'small gap', 'WWV is best for this, because it is steady and always on. Pick the one that is strongest at this time of day. If a receiver has to change its profile for it, that takes half a minute, and it only does so when nobody is listening.');
        const out = el('div', 'charts two'); box.append(form, quick, about, out);
        const run = async () => {
            const khz = parseFloat(input.value.replace(',', '.'));
            if (!(khz > 0)) return problem('Give a frequency in kHz, for example 10000.');
            this.value = input.value; problem(''); go.disabled = true; go.textContent = 'Measuring'; quick.querySelectorAll('button').forEach(b => { b.disabled = true; });
            try { this.show(out, await call('/api/measure', {names: state.receivers.filter(r => r.data).map(r => r.name), at: Math.round(khz * 1000)})); }
            catch (e) { problem(e.message); }
            go.disabled = false; go.textContent = 'Measure'; quick.querySelectorAll('button').forEach(b => { b.disabled = false; });
        };
        form.onsubmit = event => { event.preventDefault(); run(); };
        if (this.last) this.show(out, this.last);
    },
    show(out, reply) {
        this.last = reply;
        const good = Object.entries(reply.names).filter(([, a]) => !a.error && !a.busy), best = Math.max(...good.map(([, a]) => a.snr));
        out.replaceChildren(...Object.entries(reply.names).map(([name, a]) => {
            const box = el('div', 'chart'), top = el('div', 'charthead'), title = el('h3'); title.append(named(name)); top.append(title); box.append(top);
            if (a.busy) { box.append(el('p', 'small', 'Somebody is listening on ' + a.on + ', which does not cover this frequency. Try again later.')); return box; }
            if (a.error) { box.append(el('p', 'small', /unknown request/.test(a.error) ? 'Update this receiver once to measure with it.' : a.error)); return box; }
            const known = typeof a.offset === 'number', add = known ? a.offset : 0, unit = known ? ' dBm' : ' dBFS';
            const list = el('dl', 'facts');
            for (const [k, v, on] of [['Above noise', a.snr.toFixed(0) + ' dB', good.length > 1 && a.snr === best && good.some(([, o]) => best - o.snr >= 2)], ['Signal', (a.signal + add).toFixed(0) + unit], ['Noise, 2.5 kHz', (a.floor + 34 + add).toFixed(0) + unit]]) {
                const cell = el('div'); cell.append(el('dt', '', k), el('dd', on ? 'ok' : '', v)); list.append(cell);
            }
            box.append(list, this.plot(a, colorOf(name), reply.at), el('p', 'small', 'With ' + a.profile + (a.switched ? ', switched for this and back' : '') + (known ? '' : '. Not calibrated, so only “above noise” compares between receivers')));
            return box;
        }));
        if (good.length > 1) {
            const [first, second] = good.slice().sort((x, y) => y[1].snr - x[1].snr), more = first[1].snr - second[1].snr;
            out.prepend(el('p', 'verdict', more < 2 ? (good.length > 2 ? 'The best two hear' : 'Both hear') + ' it about equally well.' : first[0] + ' hears it best, ' + more.toFixed(0) + ' dB better above its noise than ' + second[0] + '.'));
        }
    },
    plot(a, color, at) {
        const W = 380, H = 150, left = 8, base = a.floor, x = f => left + (f - at + 10000) / 20000 * (W - 2 * left);
        const top = Math.max(base + 30, ...a.db) + 3, y = v => 6 + (1 - (Math.max(base - 6, v) - base + 6) / (top - base + 6)) * (H - 30);
        const art = svg('svg', {viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': 'Spectrum 10 kHz to each side'});
        art.append(svg('line', {x1: left, x2: W - left, y1: y(base), y2: y(base), class: 'grid'}));
        art.append(svg('path', {d: a.f.map((f, i) => (i ? 'L' : 'M') + x(f).toFixed(1) + ' ' + y(a.db[i]).toFixed(1)).join(''), stroke: color, class: 'line thin'}));
        for (const [f, anchor] of [[-10000, 'start'], [0, 'middle'], [10000, 'end']]) {
            const t = svg('text', {x: x(at + f), y: H - 6, 'text-anchor': anchor}); t.textContent = ((at + f) / 1000).toFixed(0) + (f ? '' : ' kHz'); art.append(t);
        }
        return art;
    }
};

// ---- decodes from MQTT
pages.decodes = {
    build(box) {
        this.hours = this.hours || 24; this.after = 0; this.text = '';
        const bar = el('div', 'filters'); ranges(bar, [[1, 'Last hour'], [24, 'Last day'], [168, 'Last week']], this.hours, h => { this.hours = h; this.table(); });
        this.state = el('p', 'small gap'); this.sums = el('div'); this.live = el('div', 'spots');
        const search = el('input'); search.type = 'search'; search.placeholder = 'Callsign, mode, band, country'; search.setAttribute('aria-label', 'Search decodes');
        search.oninput = () => { clearTimeout(this.typing); this.typing = setTimeout(() => { this.text = search.value.trim(); this.after = 0; this.more(true); }, 400); };
        const find = el('div', 'filters'); find.append(search);
        box.append(bar, this.state, this.sums, el('h2', 'gap', 'Coming in now'), find, this.live);
        this.table(); this.more(true);
        this.timer = setInterval(() => { if (!document.hidden) this.more(); }, 5000);
    },
    leave() { clearInterval(this.timer); clearTimeout(this.typing); },
    tick() { this.table(); },
    async table() {
        const hours = this.hours;
        let t; try { t = await call('/api/spottable?hours=' + hours); } catch (e) { return problem(e.message); }
        if (hours !== this.hours) return;
        const names = state.receivers.map(r => r.name).filter(n => t.bands.some(b => b.names[n]));
        if (!names.length) { this.sums.replaceChildren(el('p', 'panel', 'No decodes in this time.')); return; }
        const count = n => n.toLocaleString(), out = [];
        out.push(el('h2', 'gap', 'Stations heard'), tableOf(['Band', ...names.map(named)], t.bands.map(b => [b.band, ...names.map(n => b.names[n] ? count(b.names[n].calls || b.names[n].count) : null)])));
        if (t.pairs.length) {
            out.push(el('h2', 'gap', 'Who hears better'), el('p', 'small gap', 'Only transmissions that both receivers decoded at the same moment, so it compares antennas and locations, not luck.'),
                tableOf(['Band', 'Stronger at', 'By', 'Compared'], t.pairs.map(p => [p.band, Math.abs(p.db) < 1 ? 'about equal' : named(p.db > 0 ? p.a : p.b), Math.abs(p.db).toFixed(1) + ' dB', count(p.n)])));
        }
        this.sums.replaceChildren(...out);
    },
    async more(first) {
        const text = this.text;
        let r; try { r = await call('/api/spots?after=' + this.after + '&text=' + encodeURIComponent(text)); } catch (e) { return; }
        if (text !== this.text) return;
        const said = state.receivers.map(one => { const m = r.mqtt[one.name]; return one.name + ': ' + (!m ? 'MQTT is off, or not backed up yet' : m.state === 'connected' ? count(m) : m.broker + ', ' + m.state); });
        function count(m) { return m.count.toLocaleString() + ' decodes since RadioOps started'; }
        this.state.textContent = said.join('. ');
        if (r.spots.length) this.after = r.spots[0].id;
        if (first) this.live.replaceChildren();
        this.live.prepend(...r.spots.map(s => {
            const row = el('div', 'spot'); row.append(el('time', '', new Date(s.t * 1000).toLocaleTimeString([], {hour12: false})), named(s.name), el('span', 'dim', s.mode),
                el('b', '', s.call || '–'), el('span', 'dim', [s.grid, s.country].filter(Boolean).join(', ')), el('span', 'n', s.freq ? (s.freq / 1000).toFixed(1) + ' kHz' : ''), el('span', 'n', s.db === null ? '' : signed(s.db, 0) + ' dB'));
            row.title = s.text; return row;
        }));
        while (this.live.children.length > 300) this.live.lastChild.remove();
        if (first && !r.spots.length) this.live.append(el('p', 'small', text ? 'Nothing matches.' : 'Nothing yet.'));
    }
};

// ---- noise floor
pages.noise = {
    build(box) {
        this.hours = this.hours || 168;
        const bar = el('div', 'filters'); ranges(bar, [[24, 'Last day'], [168, 'Last week'], [720, 'Last month']], this.hours, h => { this.hours = h; this.load(); });
        this.top = el('div'); this.legend = el('div', 'legend'); this.grid = el('div', 'charts');
        box.append(bar, this.top, this.legend, el('p', 'small gap', 'Each line is the change from that receiver’s own usual level, so receivers with different gains compare. Zero is usual; a line that steps up is new noise. Keep the gain fixed, or the graph follows the gain.'), this.grid);
        this.load();
    },
    tick() { this.load(); },
    async load() {
        const hours = this.hours; let r;
        try { r = await call('/api/noise?hours=' + hours); } catch (e) { return problem(e.message); }
        if (hours !== this.hours || !this.grid.isConnected) return;
        const names = Object.keys(r.names).filter(n => !r.names[n].error), bands = [], found = [], median = v => v.slice().sort((a, b) => a - b)[v.length >> 1];
        names.forEach(n => Object.keys(r.names[n].bands).forEach(b => { if (!bands.includes(b)) bands.push(b); }));
        bands.sort((a, b) => parseInt(b) - parseInt(a));
        this.top.replaceChildren(...Object.entries(r.names).map(([name, a]) => {
            const row = el('article', 'service'), what = el('div', 'what'), actions = el('div', 'actions');
            const h = el('h3'); h.append(named(name)); what.append(h, el('p', 'small', a.error ? (/unknown request/.test(a.error) ? 'Update this receiver once to measure its noise.' : a.error)
                : a.on ? 'Measured while nobody listens' + (a.last ? ', last ' + ago(r.now - a.last) : ', the first time within the hour') : 'Not measured. When on, it steps through the ham bands every hour for two minutes, only when nobody is listening. Background decoding pauses for that long.'));
            if (!a.error) { const b = el('button', '', a.on ? 'Stop measuring' : 'Start measuring'); b.onclick = async () => { b.disabled = true; b.textContent = a.on ? 'Stopping' : 'Starting'; try { await call('/api/measuring', {names: [name], on: !a.on}); problem(''); } catch (e) { problem(e.message); } this.load(); }; actions.append(b); }
            row.append(what, actions); return row;
        }));
        this.legend.replaceChildren(...(bands.length ? names.map(named) : []));
        this.grid.replaceChildren(...bands.map(band => {
            const box = el('div', 'chart');
            const series = names.filter(n => (r.names[n].bands[band] || []).length).map(n => {
                const rows = r.names[n].bands[band], usual = median(rows.map(x => x[1])), recent = rows.filter(x => x[0] > r.now - 6 * 3600).map(x => x[1]);
                if (rows.length >= 24 && recent.length >= 3 && median(recent) - usual >= 6) found.push(n + ' has been ' + (median(recent) - usual).toFixed(0) + ' dB noisier than usual on ' + band + ' in the last 6 hours');
                return {name: n, color: colorOf(n), t: rows.map(x => x[0]), values: rows.map(x => +(x[1] - usual).toFixed(1))};
            });
            setTimeout(() => { const all = series.flatMap(s => s.values), high = Math.max(10, Math.ceil(Math.max(...all) / 10) * 10); chart(box, band, 'dB', 1, series, {from: r.now - hours * 3600, to: r.now, step: Math.max(3700, hours * 15)}, hours, [-high, high]); }, 0);
            return box;
        }));
        if (found.length) { const list = el('ul', 'notes panel'); found.forEach(t => list.append(el('li', 'warn', t))); this.top.append(list); }
    }
};

// ---- who listens to what
pages.listening = {
    build(box) {
        this.hours = this.hours || 168;
        const bar = el('div', 'filters'); ranges(bar, [[24, 'Last day'], [168, 'Last week'], [720, 'Last month']], this.hours, h => { this.hours = h; this.load(); });
        this.out = el('div'); box.append(bar, this.out); this.load();
    },
    tick() { this.load(); },
    bars(rows) {
        const most = Math.max(...rows.map(r => r[1])), list = el('div', 'bars');
        rows.forEach(([label, value, color]) => { const track = el('div', 'bar'), fill = el('i'); fill.style.width = Math.max(1, value / most * 100) + '%'; fill.style.background = color || SERIES[0]; track.append(fill); const name = el('div', 'label'); name.append(label); list.append(name, track, el('div', 'n', value.toFixed(1) + ' h')); });
        return list;
    },
    async load() {
        const hours = this.hours; let r;
        try { r = await call('/api/listening?hours=' + hours); } catch (e) { return problem(e.message); }
        if (hours !== this.hours) return;
        if (!r.profiles.length) return this.out.replaceChildren(el('p', 'panel', 'Nobody has listened in this time, or the receivers need one update before they can tell. RadioOps counts profiles and modes only, never who it was.'));
        const top = Math.max(0.5, ...r.hourly), clock = el('div', 'clock');
        r.hourly.forEach((v, h) => { const c = el('div'), i = el('i'); i.style.height = v / top * 100 + '%'; c.title = h + ':00, ' + v + ' listeners on average'; c.append(i); if (h % 6 === 0) c.append(el('span', '', (h % 12 || 12) + (h < 12 ? ' AM' : ' PM'))); clock.append(c); });
        this.out.replaceChildren(el('h2', 'gap', 'Favorite profiles, in hours listened'), this.bars(r.profiles.map(p => { const l = el('span'); l.append(named(p.name), ' ' + p.profile); return [l, p.hours, colorOf(p.name)]; })),
            el('h2', 'gap', 'Modes'), this.bars(r.modes.map(m => [m.mode.toUpperCase(), m.hours])), el('h2', 'gap', 'Time of day, listeners on average'), clock);
    }
};

// ---- radio beacons at night
const far_ = km => /^en-(US|GB)/.test(navigator.language) ? Math.round(km / 1.609).toLocaleString() + ' mi' : km.toLocaleString() + ' km';
pages.beacons = {
    build(box) {
        this.when = this.when || 'night'; this.text = '';
        const bar = el('div', 'filters'); ranges(bar, [['night', 'This night'], ['week', 'Last week'], ['all', 'Ever']], this.when, w => { this.when = w; this.load(); });
        const search = el('input'); search.type = 'search'; search.placeholder = 'Ident, place, kHz'; search.setAttribute('aria-label', 'Search beacons'); search.oninput = () => { this.text = search.value.trim().toLowerCase(); this.draw(); };
        bar.append(search); this.top = el('div'); this.out = el('div'); box.append(this.top, bar, this.out); this.load();
        this.timer = setInterval(() => { if (this.data && this.data.running) this.load(); }, 5000);
    },
    leave() { clearInterval(this.timer); },
    tick() { this.load(); },
    async load() { const when = this.when; try { const d = await call('/api/beacons?when=' + when); if (when === this.when) { this.data = d; this.draw(); } } catch (e) { problem(e.message); } },
    draw() {
        const d = this.data; if (!d || !this.out.isConnected) return;
        const names = state.receivers.map(r => r.name), panel = el('section', 'panel'), act = el('div', 'actions wide');
        panel.append(el('p', '', d.running ? 'Listening now. This takes about five minutes.' : 'Listens to 190–535 kHz for 75 seconds every two hours from 8 PM to 6 AM, when nobody else is listening. Background decoding pauses for about two minutes.'));
        if (!d.allowed) panel.append(el('p', 'warn', 'Switched off under Settings, or RadioOps is paused.'));
        names.forEach(n => {
            const run = d.runs[n], l = el('label', 'check'), t = el('input'); t.type = 'checkbox'; t.checked = !!d.on[n];
            t.onchange = () => call('/api/manage/beacons', {name: n, on: t.checked}).then(() => { problem(''); this.load(); }).catch(e => { problem(e.message); this.load(); });
            const words = el('span'); words.append(named(n), el('span', 'small dim', run ? ' ' + (run.note === 'busy' ? 'somebody was listening' : run.note) + ', ' + ago(d.now - run.last) : ' every night')); l.append(t, words); panel.append(l);
        });
        const go = el('button', 'main', d.running ? 'Listening' : 'Listen now'); go.disabled = d.running;
        go.onclick = async () => { go.disabled = true; try { await call('/api/beacons/now', {names: state.receivers.filter(r => r.data).map(r => r.name)}); problem(''); } catch (e) { problem(e.message); } this.load(); };
        act.append(go); panel.append(act); this.top.replaceChildren(panel);
        const all = d.heard.filter(b => !this.text || [b.ident, b.place, b.country, b.khz].join(' ').toLowerCase().includes(this.text)), sure = all.filter(b => b.certain), maybe = all.filter(b => !b.certain);
        if (!all.length) return this.out.replaceChildren(el('p', 'panel', this.text ? 'Nothing matches.' : 'No beacons yet. Switch it on for tonight, or listen now. Beacons carry far only after dark.'));
        const heard = names.filter(n => all.some(b => b.names[n])), cell = (b, n) => {
            const h = b.names[n]; if (!h) return null;
            const s = el('span', heard.some(o => o !== n && b.names[o]) && heard.every(o => o === n || !b.names[o] || b.names[o].db <= h.db - 2) ? 'ok' : ''); s.append(h.db.toFixed(0) + ' dB'); s.title = h.times + (h.times === 1 ? ' time' : ' times') + ', last ' + day(h.last); return s;
        };
        const table = list => tableOf(['kHz', 'Ident', 'Where', 'Distance', ...heard.map(named)], list.map(b => {
            const id = el('span'); id.append(el('b', '', b.ident)); if (this.when !== 'all' && b.first >= d.since && d.since) id.append(el('span', 'new', 'new'));
            return [String(b.khz), id, b.place ? b.place + ', ' + b.country : '–', b.km === undefined ? null : far_(b.km) + ' ' + b.way, ...heard.map(n => cell(b, n))];
        }));
        const far = sure.filter(b => b.km).sort((a, b) => b.km - a.km)[0];
        this.out.replaceChildren(el('p', 'verdict', sure.length + (sure.length === 1 ? ' beacon' : ' beacons') + (far ? '. Farthest: ' + far.ident + ', ' + far.place + ', ' + far_(far.km) : '')),
            ...(sure.length ? [table(sure)] : []), ...(maybe.length ? [el('h2', 'gap', 'Perhaps'), el('p', 'small gap', 'Heard once and weakly, so it may be chance.'), table(maybe)] : []));
    }
};

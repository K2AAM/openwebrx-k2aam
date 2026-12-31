'use strict';
const $ = id => document.getElementById(id);
let state = null, sure = null, sureTimer = 0, logFor = null, sending = false;

function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
}
function ago(seconds) {
    if (seconds < 90) return 'just now';
    if (seconds < 5400) return Math.round(seconds / 60) + ' min ago';
    if (seconds < 129600) return Math.round(seconds / 3600) + ' h ago';
    return Math.round(seconds / 86400) + ' days ago';
}
function span(seconds) {
    if (seconds < 5400) return Math.round(seconds / 60) + ' min';
    if (seconds < 172800) return Math.round(seconds / 3600) + ' h';
    return Math.round(seconds / 86400) + ' days';
}
function problem(text) { $('problem').hidden = !text; $('problem').textContent = text || ''; }

async function call(path, body) {
    const options = body ? {method: 'POST', headers: {'X-K2AAM-Fleet': '1', 'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {};
    let reply;
    try { reply = await fetch(path, options); }
    catch (e) { throw new Error('Cannot reach the RadioOps page. Is Tailscale on, and is the control machine running?'); }
    const data = await reply.json().catch(() => ({}));
    if (!reply.ok) throw new Error(data.error || 'The RadioOps page answered ' + reply.status);
    return data;
}

// Anything that interrupts listeners takes two presses.
function confirmButton(key, label, question, cls, action) {
    const asking = sure === key;
    const button = el('button', asking ? 'sure' : cls, asking ? question : label);
    button.onclick = async () => {
        clearTimeout(sureTimer);
        if (sure !== key) {
            sure = key;
            sureTimer = setTimeout(() => { sure = null; draw(); }, 5000);
            return draw();
        }
        sure = null; sending = true; draw();
        try { problem(''); await action(); } catch (e) { problem(e.message); }
        sending = false;
        load();
    };
    button.disabled = sending || !!(state.job && state.job.running);
    return button;
}
const STEPS = {'Getting the K2AAM fork': 'Getting the update', 'Fork source': 'Getting the update', 'Build tools': 'Checking the system',
    'Fork package': 'Building, this is the slow part', 'Installing the fork': 'Installing', 'OpenWebRX+ service': 'Restarting the receiver', 'Done': 'Finishing',
    'Looking for the previous version': 'Going back', 'Putting the previous version back': 'Going back to the version before'};
const plain = step => STEPS[step] || step;
const post = (action, names) => () => call('/api/' + action, {names});

// Advisory only. Never feed these into automatic service recovery.
function receiverWarnings(data) {
    const warnings = [], check = data?.package_check;
    if (check?.state === 'different') {
        const files = [...check.changed, ...check.missing.map(p => p+' (missing)')];
        const extra = check.count > files.length ? ' and '+(check.count-files.length)+' more' : '';
        warnings.push(['Local changes', 'Package differences · '+files.join(', ')+extra+
            '. An update may overwrite local changes.']);
    }
    for (const s of data?.sdrs || []) {
        if (!s.running || !(s.listeners > 0) || !s.active_profile_id || !s.scheduled_profile_id ||
                s.active_profile_id === s.scheduled_profile_id) continue;
        const active = (s.active_profile || 'Active')+' ['+s.active_profile_id+']';
        const target = (s.scheduled_profile || 'Unknown profile')+' ['+s.scheduled_profile_id+']';
        warnings.push(['Off schedule', s.name+' · '+active+' is active. Scheduled for '+target+
            '. Profile switching waits for '+s.listeners+' listener'+(s.listeners===1?'':'s')+' to disconnect.']);
    }
    return warnings;
}

function condition(r) {
    const item = state.job && state.job.items.find(i => i.name === r.name);
    if (item && state.job.running && item.state === 'updating') return ['busy', 'Updating'];
    if (item && state.job.running && item.state === 'waiting') return ['busy', 'Next in line'];
    if (!r.checked) return ['busy', 'Checking'];
    if (!r.data) return r.rebooted && state.now - r.rebooted < 300 ? ['busy', 'Rebooting'] : ['bad', 'Offline'];
    if (r.data.update.state === 'running') return ['busy', 'Updating'];
    if (r.data.service !== 'active') return ['bad', 'Stopped'];
    if (!r.data.web) return ['bad', 'Not answering'];
    if (r.data.sdrplay !== 'active') return ['warn', 'Radio driver off'];
    if ((r.data.broken || []).length) return ['warn', 'Radio unavailable'];
    if ((r.data.failed || []).length) return ['warn', 'Service failed'];
    const first = receiverWarnings(r.data)[0];
    return first ? ['warn', first[0]] : ['ok', 'Running'];
}

function jobItem(r) {      // how the last round went; old news after an hour
    const job = state.job;
    return job && (job.running || state.now - job.at < 3600) ? job.items.find(i => i.name === r.name) : null;
}

function facts(d) {
    const list = el('dl', 'facts');
    const fact = (name, value, bad) => {
        const box = el('div'); box.append(el('dt', '', name), el('dd', bad ? 'warn' : '', value)); list.append(box);
    };
    fact('Listeners', d.listeners === null ? '–' : d.listeners);
    fact('CPU', d.load + '%', d.load > 90);
    fact('Temp', d.temp === null ? '–' : d.temp + ' °C', d.temp > 85);
    fact('Memory', d.memory + '%', d.memory > 90);
    fact('Disk', d.disk + '%', d.disk > 90);
    fact('Up', span(d.uptime));
    return list;
}

function notes(r) {
    const d = r.data, item = jobItem(r), out = [], list = el('ul', 'notes'), note = (kind, text) => list.append(el('li', kind, text));
    if (!d && r.checked) {
        note('small', 'Since ' + new Date(r.since * 1000).toLocaleString([], {weekday: 'short', hour: 'numeric', minute: '2-digit'}) + '. ' + (r.error || ''));
    }
    state.trouble.filter(t => t.name === r.name && (d || t.fixing)).forEach(t => note(t.fixing ? 'busy' : 'bad', t.fixing ? 'It ' + t.text + '. RadioOps is restarting it' : t.text[0].toUpperCase() + t.text.slice(1)));
    for (const [,text] of receiverWarnings(d)) note('warn',text);
    if (d?.package_check?.state === 'unknown') note('small','Package comparison unavailable.');
    const live = item && state.job.running && item.state === 'updating';
    if (live || d && d.update.state === 'running') {
        out.push(el('div', 'track'));
        note('busy', plain(live ? item.text : d.update.step) || 'Starting');
    } else {
        if (item && item.state === 'failed') note('bad', (state.job.kind === 'linux' ? 'Linux update failed: ' : state.job.kind === 'rollback' ? 'Going back failed: ' : 'Update failed: ') + item.text);
        else if (d && (d.update.state === 'failed' || d.update.state === 'interrupted')) {
            note('bad', (d.update.kind === 'rollback' ? 'Going back failed: ' : d.update.kind === 'linux' ? 'Last Linux update failed: ' : 'Last update failed: ') + (d.update.error || d.update.state));
        }
        if (item && item.state === 'skipped') note('warn', 'Not updated: ' + item.text);
        if (d && d.commit) note(r.behind ? 'warn' : 'small', (r.behind ? 'Update available' : d.package_check?.state === 'different' ? 'Package revision current' : 'Up to date')
            + (d.update.finished && (d.update.kind || 'receiver') === 'receiver' ? ', updated ' + ago(state.now - d.update.finished) : ''));
        if (d && d.linux) note('small', d.linux + (d.linux === 1 ? ' Linux update' : ' Linux updates') + ' waiting');
        if (d && d.reboot) note('warn', 'Needs a reboot to finish Linux updates');
        if (d) (d.update.notes || []).forEach(text => note('small', text));
    }
    if (list.children.length) out.push(list);
    return out;
}

function link(text, href, cls) { const a = el('a', cls || '', text); a.href = href; return a; }
function listen(r) { const a = link('Listen', r.url, 'button'); a.target = '_blank'; a.rel = 'noopener'; return a; }
const page = (r, tab) => '#s/' + encodeURIComponent(r.name) + (tab ? '/' + tab : '');
const idle = r => r.data && r.data.update.state !== 'running';

function card(r) {
    const node = el('article', 'receiver-card'), [cls, word] = condition(r), top = el('div', 'top'), title = el('h2');
    title.append(link(r.name, page(r)));
    top.append(title, el('span', 'state ' + cls, word));
    node.append(top);
    if (r.data) {
        const radio = el('div', 'receiver-radio');
        const profiles = (r.data.sdrs || []).filter(s => s.active_profile);
        radio.append(el('strong', '', profiles.length ? profiles.map(s => s.active_profile).join(' · ') : 'No active profile'),
            el('span', 'small', [r.data.radios === undefined ? '' : r.data.radios + ' SDRplay radio' + (r.data.radios === 1 ? '' : 's'),
                r.data.version ? 'OWRX ' + r.data.version : ''].filter(Boolean).join(' · ')));
        node.append(radio, facts(r.data));
    }
    node.append(...notes(r));
    const actions = el('div', 'actions');
    if (r.url) actions.append(listen(r));
    if (idle(r)) actions.append(confirmButton('u:' + r.name, 'Update', r.data.package_check?.state === 'different' ? 'Overwrite local changes?' : 'Update now?', '', post('update', [r.name])));
    actions.append(link('Open', page(r), 'button'));
    node.append(actions);
    return node;
}

// ---- views. Each has build(box, ...) once and update() with every new state.
const views = {};
let view = null, route = '';

views.home = {
    build(box) {
        this.box = box; this.ops = null; this.opsError = ''; this.loading = false;
        box.innerHTML = '<header class="ops-header"><div><h1>Operations</h1><p id="headline" class="ops-headline"></p><p id="sub"></p></div>'
            + '<div class="ops-clock"><span class="small">UTC</span><strong id="ops-time">—</strong><span id="ops-fresh" class="small"></span></div></header>'
            + '<p id="paused" class="warn"><a href="#settings">RadioOps is paused. Resume automation in Settings.</a></p>'
            + '<section id="ops-metrics" class="ops-metrics" aria-label="Network summary"></section>'
            + '<section id="news"><button id="all"></button><button id="linux"></button><details><summary>What\'s new</summary><ul id="changes"></ul></details></section>'
            + '<div class="ops-section-head"><h2>Receivers</h2><button id="check" class="link">Check now</button></div><div id="list"></div>'
            + '<div class="ops-columns"><section class="panel ops-feed"><div class="ops-section-head"><h2>Attention needed</h2><a href="#alerts">All alerts</a></div><div id="ops-alerts"></div></section>'
            + '<section class="panel ops-feed"><div class="ops-section-head"><h2>Weather fax</h2><a href="#faxes">Open archive</a></div><div id="ops-fax"></div></section></div>'
            + '<section class="panel ops-feed"><div class="ops-section-head"><h2>Recent activity</h2><a href="#alerts">Full history</a></div><div id="ops-events"></div></section>'
            + '<footer><span id="github"></span></footer>';
        $('check').onclick = async () => { try { await call('/api/check', {names: []}); } catch (e) { problem(e.message); } setTimeout(load, 3000); this.tick(); };
        this.tick();
    },
    async tick() {
        if (this.loading) return;
        const box = this.box; this.loading = true;
        try {
            const ops = await call('/api/operations');
            if (this.box === box && view === this) { this.ops = ops; this.opsError = ''; }
        } catch (e) { if (this.box === box && view === this) this.opsError = e.message; }
        finally { if (this.box === box) { this.loading = false; if (view === this && state) drawHome(); } }
    },
    update: drawHome
};

function opsMetric(label, value, description, kind) {
    const node = el('div', 'ops-metric');
    node.append(el('span', 'small', label), el('strong', kind || '', value), el('span', 'small', description));
    return node;
}

function opsWhen(epoch) {
    return epoch ? new Date(epoch * 1000).toISOString().slice(0, 16).replace('T', ' ') + ' UTC' : '—';
}

function drawOps(list, listeners) {
    const metrics = $('ops-metrics'), ops = views.home.ops, has = list.filter(r => r.checked);
    const healthy = list.filter(r => condition(r)[0] === 'ok').length;
    const advisoryCount = list.reduce((n,r)=>n+receiverWarnings(r.data).length,0);
    const needs = list.filter(r => ['warn', 'bad'].includes(condition(r)[0])).length;
    const updates = list.filter(r => r.behind || r.data && r.data.linux).length;
    const f = ops && ops.faxes;
    metrics.replaceChildren(opsMetric('Receivers healthy', healthy + ' / ' + list.length, has.length + ' checked', healthy === list.length && list.length ? 'ok' : ''),
        opsMetric('Listeners', String(list.some(r => r.data && r.data.listeners !== null && r.data.listeners !== undefined) ? listeners : '—'), 'Connected now'),
        opsMetric('Needs attention', String(needs), state.trouble.length + ' service alerts · ' + advisoryCount + ' advisories', needs ? 'warn' : 'ok'),
        opsMetric('Pending updates', String(updates), 'Receiver or Linux', updates ? 'warn' : ''),
        opsMetric('Faxes today', f && !f.error ? String(f.today) : '—', 'UTC · Central archive'));
    $('ops-time').textContent = new Date(state.now * 1000).toISOString().slice(11, 19);
    $('ops-fresh').textContent = 'Last status received';
    const alertList = $('ops-alerts'), issues = [];
    const names = new Set();
    for (const t of state.trouble) {
        names.add(t.name);
        const row = el('div', 'ops-line'); row.append(el('span', t.fixing ? 'busy' : 'warn', t.name), el('span', '', t.text + (t.fixing ? ' · Repairing' : '')));
        issues.push(row);
    }
    for (const r of list) {
        const [kind, reason] = condition(r);
        const advisory = receiverWarnings(r.data);
        if (advisory.length) {
            const row = el('div', 'ops-line');
            row.append(link(r.name, page(r)), el('span', 'warn', advisory.map(a=>a[0]).join(' · ')));
            issues.push(row);
        }
        if (['warn', 'bad'].includes(kind) && !names.has(r.name) && !advisory.some(a=>a[0]===reason)) {
            const row = el('div', 'ops-line'); row.append(link(r.name, page(r)), el('span', kind, reason)); issues.push(row);
        }
    }
    alertList.replaceChildren(...(issues.length ? issues : [el('p', 'small', has.length < list.length ? 'Waiting for receiver status.' : 'No current receiver alerts.')]));
    const fax = $('ops-fax');
    if (!f || f.error) fax.replaceChildren(el('p', 'small', views.home.opsError || (f && f.error) || 'Checking the central archive…'));
    else {
        const active = f.receivers.filter(r => r.state === 'ready' && Date.now()/1000 - (r.checked || 0) < 360 && f.enabled)
            .reduce((n, r) => n + ((r.remote && r.remote.active_decoders) || []).length, 0);
        fax.replaceChildren(el('div', 'ops-fax-top', f.count + ' saved charts'), el('p', 'small', f.enabled ? active + ' active fax decoders (last poll)' : 'Collection paused'),
            el('p', 'small', 'Latest capture: ' + opsWhen(f.latest)));
        for (const r of f.receivers) {
            const row = el('div', 'ops-line');
            row.append(el('span', '', r.name), el('span', r.state === 'ready' ? 'ok' : 'small', r.local.today + ' today · ' + r.state));
            fax.append(row);
        }
    }
    const events = $('ops-events');
    events.replaceChildren(...(ops && ops.events.length ? ops.events.map(e => {
        const row = el('div', 'ops-event');
        row.append(el('time', 'small', opsWhen(e.t)), el('strong', '', e.name), el('span', e.level === 'bad' ? 'bad' : e.level === 'good' ? 'ok' : '', e.text));
        return row;
    }) : [el('p', 'small', views.home.opsError || (ops ? 'No recent recorded activity.' : 'Loading activity…'))]));
}

function drawHome() {
    const list = state.receivers, job = state.job && state.job.running ? state.job : null;
    const bad = list.filter(r => condition(r)[0] === 'bad'), wait = list.some(r => !r.checked), behind = list.filter(r => r.behind);
    const listeners = list.reduce((n, r) => n + (r.data && r.data.listeners || 0), 0);
    drawOps(list, listeners);
    $('headline').textContent = !list.length ? 'No receivers yet' : wait ? 'Checking the receivers'
        : job ? 'Updating ' + (job.items.filter(i => i.state !== 'waiting').length || 1) + ' of ' + job.items.length
        : bad.length === 1 ? bad[0].name + ' needs a look' : bad.length ? bad.length + ' receivers need a look'
        : list.length === 1 ? 'The receiver is running' : list.length === 2 ? 'Both receivers are running' : 'All ' + list.length + ' receivers are running';
    $('sub').textContent = !list.length ? 'On the control machine: contrib/fleet/fleet.sh add NAME USER@HOST'
        : listeners + (listeners === 1 ? ' person' : ' people') + ' listening right now';

    const linux = list.filter(r => r.data && r.data.linux);
    $('paused').hidden = !state.paused;
    $('news').hidden = !behind.length && !linux.length || !!job;
    if (!$('news').hidden) {
        const count = some => some.length === list.length && some.length > 1 ? 'all ' + some.length + ' receivers' : some.length === 1 ? some[0].name : some.length + ' receivers';
        const place = (id, some, label, question, cls, action) => {
            const button = confirmButton(id, label, question, cls, post(action, some.map(r => r.name)));
            button.id = id; button.classList.add(cls); button.hidden = !some.length;
            $(id).replaceWith(button);
        };
        const modified = behind.filter(r => r.data?.package_check?.state === 'different');
        const question = modified.length ? 'Overwrite local changes on ' + count(modified) + '? Listeners drop briefly'
            : 'Update ' + count(behind) + ' now? Listeners drop briefly';
        place('all', behind, 'Update ' + count(behind), question, 'main', 'update');
        place('linux', linux, 'Update Linux on ' + count(linux), 'Update Linux on ' + count(linux) + ' now?', 'second', 'linux');
        const changes = behind.map(r => r.changes).sort((a, b) => b.length - a.length)[0] || [];
        $('changes').replaceChildren(...changes.map(text => el('li', '', text)));
        $('news').querySelector('details').hidden = !changes.length;
    }
    $('list').replaceChildren(...list.map(card));
    $('github').textContent = state.latest.error || (state.latest.at ? 'GitHub checked ' + ago(state.now - state.latest.at) : '');
}

views.server = {
    build(box, name, tab) {
        this.name = name; this.tab = tab || 'overview'; this.parts = {};
        const head = el('header', 'server'), top = el('div', 'top');
        top.append(el('h1', '', name), this.parts.state = el('span', 'state'));
        const tabs = el('nav', 'tabs');
        for (const [id, text] of [['overview', 'Overview'], ['logs', 'Logs'], ['services', 'Services'], ['backups', 'Backups']]) {
            const a = link(text, page({name}, id === 'overview' ? '' : id));
            if (id === this.tab) a.setAttribute('aria-current', 'page');
            tabs.append(a);
        }
        head.append(top, tabs); box.append(head);
        this.body = el('div'); box.append(this.body);
        if (this.tab === 'logs') { views.logs.build(this.body, [name]); return; }
        if (this.tab === 'backups') { this.body.append(this.parts.backups = el('div')); this.care(); return; }
        if (this.tab === 'services') { this.body.append(this.parts.services = el('div', 'services')); this.details(); return; }
        this.body.append(this.parts.now = el('section', 'panel'), this.parts.radio = el('section', 'panel'),
            this.parts.graphs = el('section'), this.parts.machine = el('section', 'panel'));
        this.parts.radio.hidden = this.parts.machine.hidden = true;
        this.graphs = graphPanel(this.parts.graphs, () => [this.name]);
        this.details();
    },
    async details() {
        const name = this.name, body = this.body;
        try { this.info = await call('/api/details/' + encodeURIComponent(name)); } catch (e) { this.info = {error: e.message}; }
        if (this.body === body && this.name === name) this.drawDetails();
    },
    async care() {
        const name = this.name, body = this.body;
        try { this.saved = (await call('/api/care')); } catch (e) { problem(e.message); return; }
        if (this.body === body && this.name === name) drawBackups(this.parts.backups, name, this.saved, () => this.care());
    },
    tick() { if (this.tab === 'backups') return; if (this.tab === 'logs') views.logs.tick(); else { this.details(); if (this.graphs && this.tab === 'overview') this.graphs.load(); } },
    leave() { this.saved = null; if (this.tab === 'logs') views.logs.leave(); this.info = null; },
    update() {
        const r = state.receivers.find(one => one.name === this.name);
        if (!r) { this.body.replaceChildren(el('p', '', 'There is no receiver called ' + this.name + '.')); return; }
        const [cls, word] = condition(r);
        this.parts.state.className = 'state ' + cls; this.parts.state.textContent = word;
        if (this.tab === 'backups') { if (this.saved && this.saved.backups[this.name]) drawBackups(this.parts.backups, this.name, this.saved, () => this.care()); return; }
        if (this.info && this.info.error && r.data) this.details();      // it was just updated, or came back
        else if (this.tab === 'services' && this.info) this.drawDetails();
        if (this.tab !== 'overview') return;
        if (!this.graphs.loaded) this.graphs.load();
        const actions = el('div', 'actions wide');
        if (r.url) actions.append(listen(r));
        if (idle(r)) {
            actions.append(confirmButton('u:' + r.name, 'Update', r.data.package_check?.state === 'different' ? 'Overwrite local changes?' : 'Update now?', '', post('update', [r.name])),
                confirmButton('l:' + r.name, 'Update Linux', 'Update Linux now?', '', post('linux', [r.name])),
                confirmButton('r:' + r.name, 'Restart receiver', 'Restart now?', '', post('restart', [r.name])),
                ...(r.data.previous ? [confirmButton('p:' + r.name, 'Previous version', 'Go back a version?', '', post('rollback', [r.name]))] : []),
                confirmButton('b:' + r.name, 'Reboot machine', 'Reboot now?', '', post('reboot', [r.name])));
        }
        if (state.terminal) { const t = el('button', '', 'Terminal'); t.onclick = () => openTerminal(r.name); actions.append(t); }
        const log = el('button', '', 'Update log'); log.onclick = () => openLog(r.name); actions.append(log);
        this.parts.now.replaceChildren(...(r.data ? [facts(r.data)] : []), ...notes(r), actions);
    },
    drawDetails() {
        const i = this.info, r = state && state.receivers.find(one => one.name === this.name), old = i.error && /unknown request|status, log/.test(i.error);
        if (this.tab === 'services') {
            const box = this.parts.services;
            if (i.error) return box.replaceChildren(el('p', 'panel', old ? 'Update this receiver once to see its services.' : i.error));
            const order = s => s.state === 'failed' ? 0 : s.restart ? 1 : 2;
            box.replaceChildren(...i.services.slice().sort((a, b) => order(a) - order(b)).map(s => {
                const row = el('article', 'service'), text = el('div', 'what'), kind = s.state === 'active' ? 'ok' : s.state === 'failed' ? 'bad' : s.state === 'activating' ? 'busy' : 'warn';
                const words = {active: 'Running', failed: 'Failed', inactive: 'Stopped', activating: 'Starting'};
                text.append(el('h3', '', s.name), el('p', 'small', [s.about, s.since !== null && 'for ' + span(s.since),
                    s.memory && Math.round(s.memory / 1048576) + ' MB', s.restarts && 'restarted by itself ' + s.restarts + (s.restarts === 1 ? ' time' : ' times')].filter(Boolean).join(', ')));
                const right = el('div', 'actions');
                const logs = el('button', '', 'Logs'); logs.onclick = () => { views.logs.unit = s.unit; location.hash = page({name: this.name}, 'logs'); };
                right.append(logs);
                if (s.restart) right.append(confirmButton('s:' + this.name + s.name, 'Restart', s.name === 'sdrplay' ? 'Restart it and the receiver?' : 'Restart now?', '',
                    async () => { await call('/api/service', {names: [this.name], unit: s.name}); await this.details(); }));
                row.append(text, el('span', 'state ' + kind, words[s.state] || s.state), right);
                return row;
            }));
            return;
        }
        if (this.tab !== 'overview') return;
        const radio = this.parts.radio, machine = this.parts.machine;
        radio.hidden = false; machine.hidden = !!i.error;
        if (i.error) return radio.replaceChildren(el('h2', '', 'Radio'), el('p', 'small', old ? 'Update this receiver once to see its radio.' : i.error));
        const lines = el('ul', 'notes'), say = (kind, text) => lines.append(el('li', kind, text));
        const play = i.usb.filter(u => u.sdrplay);
        play.forEach(u => say('ok', u.name + ' is on USB' + (u.speed ? ' at ' + u.speed + ' Mbit/s' : '')));
        if (!play.length) say('bad', 'No SDRplay radio on USB. Check its cable and power');
        i.usb.filter(u => !u.sdrplay).forEach(u => say('small', u.name + ' is on USB'));
        i.sdrs.forEach(s => say('', s.name + ': ' + (s.active_profile ? s.active_profile + (s.running ? ', running' : ', idle') + ', '
            + s.listeners + (s.listeners === 1 ? ' listener' : ' listeners') : s.profiles + ' profiles')));
        radio.replaceChildren(el('h2', '', 'Radio'), lines);
        const m = i.machine, size = n => n > 9e11 ? (n / 1e12).toFixed(1) + ' TB' : Math.round(n / 1e9) + ' GB', list = el('dl', 'plain');
        for (const [k, v] of [['System', m.system], ['Kernel', m.kernel], ['Processor', m.cpu && m.cpu + ', ' + m.cores + ' threads'],
            ['Memory', m.memory && size(m.memory)], ['Disk', size(m.free) + ' free of ' + size(m.disk)]]) if (v) list.append(el('dt', '', k), el('dd', '', v));
        machine.replaceChildren(el('h2', '', 'Machine'), list);
    }
};

views.graphs = {
    build(box) {
        const head = el('header'); head.append(el('h1', '', 'Graphs')); box.append(head);
        const place = el('section'); box.append(place);
        this.panel = graphPanel(place, () => state ? state.receivers.map(r => r.name) : []);
    },
    tick() { this.panel.load(); },
    update() { if (!this.panel.loaded) this.panel.load(); }
};

function drawNav() {
    const nav = $('nav'), here = route.split('/'), items = [['', 'Operations', !here[0]], ['faxes', 'Weather fax', here[0] === 'faxes']];
    state.receivers.forEach(r => items.push(['s/' + encodeURIComponent(r.name), r.name, here[0] === 's' && decodeURIComponent(here[1]) === r.name, condition(r)]));
    const alarms = state.trouble.length;
    items.push(['radio', 'Radio', here[0] === 'radio'], ['graphs', 'Graphs', here[0] === 'graphs'], ['logs', 'Logs', here[0] === 'logs']);
    if (state.terminal) items.push(['terminal', 'Terminal', here[0] === 'terminal']);
    items.push(['alerts', 'Alerts' + (alarms ? ' (' + alarms + ')' : ''), here[0] === 'alerts'], ['settings', 'Settings', here[0] === 'settings']);
    const key = JSON.stringify(items);
    if (nav.dataset.key === key) return;
    nav.dataset.key = key;
    const brand = link('RadioOps', '#', 'ops-brand');
    brand.append(el('span', '', 'K2AAM'));
    nav.replaceChildren(brand, ...items.map(([href, text, on, cond]) => {
        const a = link(text, '#' + href, cond ? 'one ' + cond[0] : '');
        if (cond) a.title = cond[1];
        if (on) a.setAttribute('aria-current', 'page');
        return a;
    }));
    const on = nav.querySelector('[aria-current]');
    if (on) nav.scrollLeft = on.offsetLeft - nav.clientWidth / 2 + on.clientWidth / 2;
}

function go() {
    const next = location.hash.slice(1);
    if (view && next === route) return;
    if (view && view.leave) view.leave();
    route = next; sure = null;
    const [kind, name, tab] = route.split('/');
    view = kind === 's' ? views.server : views[kind] || views.home;
    const box = $('view'); box.replaceChildren(); box.className = kind || 'home';
    window.scrollTo(0, 0);
    if (kind === 's') view.build(box, decodeURIComponent(name || ''), tab); else view.build(box, name);
    draw();
}
function draw() { if (state) { drawNav(); if (view && view.update) view.update(); } }
window.addEventListener('hashchange', go);

async function load() {
    try {
        const next = await call('/api/state');
        if (load.build !== undefined && next.build !== load.build && !(view === views.terminal && terminals.size)) { location.reload(); return; }
        if (load.build === undefined) load.build = next.build;
        state = {trouble: [], ...next}; if (load.broken) problem(''); load.broken = false; draw(); }
    catch (e) { load.broken = true; problem(e.message); }
    if (logFor && $('log').open) showLog();
}
async function showLog() {
    const pre = $('lines'), atEnd = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 40;
    try {
        const reply = await call('/api/log/' + encodeURIComponent(logFor));
        pre.textContent = reply.error || reply.lines.join('\n').trim() || 'No update has been run from here yet.';
    } catch (e) { pre.textContent = e.message; }
    if (atEnd) pre.scrollTop = pre.scrollHeight;
}
function openLog(name) { logFor = name; $('logname').textContent = name; $('lines').textContent = 'Loading'; $('log').showModal(); showLog(); }
$('close').onclick = () => $('log').close();
$('log').onclose = () => { logFor = null; };
let ticks = 0;
async function loop() {
    if (!document.hidden) { await load(); if (view.tick && state && ++ticks % 5 === 0) view.tick(); }
    setTimeout(loop, state && state.job && state.job.running ? 3000 : 6000);
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
window.addEventListener('DOMContentLoaded', () => { go(); loop(); });     // when the other files have added their pages

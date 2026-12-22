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

async function call(path, names) {
    const options = names ? {method: 'POST', headers: {'X-K2AAM-Fleet': '1', 'Content-Type': 'application/json'}, body: JSON.stringify({names})} : {};
    let reply;
    try { reply = await fetch(path, options); }
    catch (e) { throw new Error('Cannot reach the Fleet page. Is Tailscale on, and is the control machine running?'); }
    const data = await reply.json().catch(() => ({}));
    if (!reply.ok) throw new Error(data.error || 'The Fleet page answered ' + reply.status);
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
    'Fork package': 'Building, this is the slow part', 'Installing the fork': 'Installing', 'OpenWebRX+ service': 'Restarting the receiver', 'Done': 'Finishing'};
const plain = step => STEPS[step] || step;
const update = names => () => call('/api/update', names);

function condition(r) {
    const item = state.job && state.job.items.find(i => i.name === r.name);
    if (item && state.job.running && item.state === 'updating') return ['busy', 'Updating'];
    if (item && state.job.running && item.state === 'waiting') return ['busy', 'Next in line'];
    if (!r.checked) return ['busy', 'Checking'];
    if (!r.data) return ['bad', 'Offline'];
    if (r.data.update.state === 'running') return ['busy', 'Updating'];
    if (r.data.service !== 'active') return ['bad', 'Stopped'];
    if (!r.data.web) return ['bad', 'Not answering'];
    if (r.data.sdrplay !== 'active') return ['warn', 'Radio driver off'];
    return ['ok', 'Running'];
}

function card(r) {
    const node = el('article'), d = r.data, [cls, word] = condition(r);
    const top = el('div', 'top');
    top.append(el('h2', '', r.name), el('span', 'state ' + cls, word));
    node.append(top);

    const item = state.job && state.job.items.find(i => i.name === r.name);
    const notes = el('ul', 'notes'), note = (kind, text) => notes.append(el('li', kind, text));
    if (d) {
        const facts = el('dl', 'facts');
        const fact = (name, value, bad) => {
            const box = el('div'); box.append(el('dt', '', name), el('dd', bad ? 'warn' : '', value)); facts.append(box);
        };
        fact('Listeners', d.listeners === null ? '–' : d.listeners);
        fact('CPU', d.load + '%', d.load > 90);
        fact('Temp', d.temp === null ? '–' : d.temp + ' °C', d.temp > 85);
        fact('Memory', d.memory + '%', d.memory > 90);
        fact('Disk', d.disk + '%', d.disk > 90);
        fact('Up', span(d.uptime));
        node.append(facts);
    } else if (r.checked) {
        note('small', 'Since ' + new Date(r.since * 1000).toLocaleString([], {weekday: 'short', hour: 'numeric', minute: '2-digit'}) + '. ' + (r.error || ''));
    }
    const live = item && state.job.running && item.state === 'updating';
    if (live || d && d.update.state === 'running') {
        note('busy', plain(live ? item.text : d.update.step) || 'Starting');
        const track = el('div', 'track'); node.append(track);
    } else {
        if (item && item.state === 'failed') note('bad', 'Update failed: ' + item.text);
        else if (d && (d.update.state === 'failed' || d.update.state === 'interrupted')) note('bad', 'Last update failed: ' + (d.update.error || d.update.state));
        if (item && item.state === 'skipped') note('warn', 'Not updated: ' + item.text);
        if (d && d.commit) note(r.behind ? 'warn' : 'small', (r.behind ? 'Update available' : 'Up to date')
            + (d.update.finished ? ', updated ' + ago(state.now - d.update.finished) : ''));
        if (d && d.reboot) note('warn', 'Wants a reboot for system updates');
        if (d) d.update.notes.forEach(text => note('small', text));
    }
    if (notes.children.length) node.append(notes);

    const actions = el('div', 'actions');
    if (r.url) { const open = el('a', '', 'Listen'); open.href = r.url; open.target = '_blank'; open.rel = 'noopener'; actions.append(open); }
    if (d) {
        if (d.update.state !== 'running') {
            actions.append(confirmButton('u:' + r.name, 'Update', 'Update now?', '', update([r.name])));
            actions.append(confirmButton('r:' + r.name, 'Restart', 'Restart now?', '', () => call('/api/restart', [r.name])));
        }
        const log = el('button', '', 'Log'); log.onclick = () => openLog(r.name); actions.append(log);
    }
    if (actions.children.length) node.append(actions);
    return node;
}

function draw() {
    if (!state) return;
    const list = state.receivers, job = state.job && state.job.running ? state.job : null;
    const bad = list.filter(r => condition(r)[0] === 'bad'), wait = list.some(r => !r.checked), behind = list.filter(r => r.behind);
    const listeners = list.reduce((n, r) => n + (r.data && r.data.listeners || 0), 0);
    $('headline').textContent = !list.length ? 'No receivers yet' : wait ? 'Checking the receivers'
        : job ? 'Updating ' + (job.items.filter(i => i.state !== 'waiting').length || 1) + ' of ' + job.items.length
        : bad.length === 1 ? bad[0].name + ' needs a look' : bad.length ? bad.length + ' receivers need a look'
        : list.length === 1 ? 'The receiver is running' : 'All ' + list.length + ' receivers are running';
    $('sub').textContent = !list.length ? 'On the control machine: contrib/fleet/fleet.sh add NAME USER@HOST'
        : listeners + (listeners === 1 ? ' person' : ' people') + ' listening right now';

    $('news').hidden = !behind.length || !!job;
    if (!$('news').hidden) {
        const names = behind.map(r => r.name), n = names.length;
        const what = n === list.length && n > 1 ? 'all ' + n + ' receivers' : n === 1 ? names[0] : n + ' receivers';
        const button = confirmButton('all', 'Update ' + what, 'Update ' + what + ' now? Listeners drop briefly', 'main', update(names));
        button.id = 'all'; if (sure === 'all') button.classList.add('main', 'sure');
        $('all').replaceWith(button);
        const changes = behind.map(r => r.changes).sort((a, b) => b.length - a.length)[0];
        $('changes').replaceChildren(...changes.map(text => el('li', '', text)));
        $('news').querySelector('details').hidden = !changes.length;
    }
    $('list').replaceChildren(...list.map(card));
    $('github').textContent = state.latest.error || (state.latest.at ? 'GitHub checked ' + ago(state.now - state.latest.at) : '');
}

async function load() {
    try { state = await call('/api/state'); if (load.broken) problem(''); load.broken = false; draw(); }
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
$('check').onclick = async () => { try { await call('/api/check', []); } catch (e) { problem(e.message); } setTimeout(load, 3000); };

(async function loop() {
    if (!document.hidden) await load();
    setTimeout(loop, state && state.job && state.job.running ? 3000 : 6000);
})();
document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });

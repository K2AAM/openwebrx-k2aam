'use strict';
const $ = id => document.getElementById(id);
let state = null, sure = null, sureTimer = 0, logFor = null, sending = false;
const opened = new Set();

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
const post = (action, names) => () => call('/api/' + action, names);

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
        else if (d && (d.update.state === 'failed' || d.update.state === 'interrupted')) note('bad', (d.update.kind === 'linux' ? 'Last Linux update failed: ' : 'Last update failed: ') + (d.update.error || d.update.state));
        if (item && item.state === 'skipped') note('warn', 'Not updated: ' + item.text);
        if (d && d.commit) note(r.behind ? 'warn' : 'small', (r.behind ? 'Update available' : 'Up to date')
            + (d.update.finished && d.update.kind !== 'linux' ? ', updated ' + ago(state.now - d.update.finished) : ''));
        if (d && d.linux) note('small', d.linux + (d.linux === 1 ? ' Linux update' : ' Linux updates') + ' waiting');
        if (d && d.reboot) note('warn', 'Needs a reboot to finish Linux updates');
        if (d) (d.update.notes || []).forEach(text => note('small', text));
    }
    if (notes.children.length) node.append(notes);

    const actions = el('div', 'actions');
    const link = (text, href) => { const a = el('a', '', text); a.href = href; return a; };
    if (r.url) { const open = link('Listen', r.url); open.target = '_blank'; open.rel = 'noopener'; actions.append(open); }
    const idle = d && d.update.state !== 'running';
    if (idle) actions.append(confirmButton('u:' + r.name, 'Update', 'Update now?', '', post('update', [r.name])));
    if (d || r.ssh) {
        const more = el('button', '', opened.has(r.name) ? 'Less' : 'More');
        more.setAttribute('aria-expanded', opened.has(r.name));
        more.onclick = () => { opened.has(r.name) ? opened.delete(r.name) : opened.add(r.name); draw(); };
        actions.append(more);
    }
    node.append(actions);
    if (opened.has(r.name)) {
        const more = el('div', 'more');
        if (d) { const log = el('button', '', 'Log'); log.onclick = () => openLog(r.name); more.append(log); }
        if (r.ssh) more.append(link('Terminal', 'ssh://' + r.ssh));
        if (idle) {
            more.append(confirmButton('l:' + r.name, 'Update Linux', 'Update Linux now?', '', post('linux', [r.name])),
                confirmButton('r:' + r.name, 'Restart receiver', 'Restart now?', '', post('restart', [r.name])),
                confirmButton('b:' + r.name, 'Reboot machine', 'Reboot now?', '', post('reboot', [r.name])));
        }
        node.append(more);
    }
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

    const linux = list.filter(r => r.data && r.data.linux);
    $('news').hidden = !behind.length && !linux.length || !!job;
    if (!$('news').hidden) {
        const count = some => some.length === list.length && some.length > 1 ? 'all ' + some.length + ' receivers' : some.length === 1 ? some[0].name : some.length + ' receivers';
        const place = (id, some, label, question, cls, action) => {
            const button = confirmButton(id, label, question, cls, post(action, some.map(r => r.name)));
            button.id = id; button.classList.add(cls); button.hidden = !some.length;
            $(id).replaceWith(button);
        };
        place('all', behind, 'Update ' + count(behind), 'Update ' + count(behind) + ' now? Listeners drop briefly', 'main', 'update');
        place('linux', linux, 'Update Linux on ' + count(linux), 'Update Linux on ' + count(linux) + ' now?', 'second', 'linux');
        const changes = behind.map(r => r.changes).sort((a, b) => b.length - a.length)[0] || [];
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

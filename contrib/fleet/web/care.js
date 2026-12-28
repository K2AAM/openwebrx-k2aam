'use strict';
const day = t => new Date(t * 1000).toLocaleString([], {weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'});
const size = n => n > 1e6 ? (n / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1e3)) + ' kB';

function drawBackups(box, name, care, again) {
    const b = care.backups[name];
    if (!b) return;
    const now = el('section', 'panel'), make = el('button', '', 'Back up now');
    make.onclick = async () => { make.disabled = true; make.textContent = 'Backing up'; try { await call('/api/backup', {names: [name]}); problem(''); } catch (e) { problem(e.message); } again(); };
    now.append(el('p', '', b.ok ? 'Last checked ' + ago(Date.now() / 1000 - b.ok) + '. A new copy is kept only when something changed.' : 'Not backed up yet.'));
    if (b.error) now.append(el('p', 'bad', 'The last try did not work: ' + b.error));
    now.append(el('p', 'small', 'Every night at 3: settings, profiles, bookmarks, users and the plugin list. The last 14 copies stay, and one a month for half a year. They are on the control machine and hold password hashes, so keep downloads private.'));
    const second = Object.entries(care.helpers || {}).filter(([, h]) => h.at), other = Object.entries(care.helpers || {}).find(([, h]) => h.error);
    now.append(el('p', second.length ? 'small' : 'small warn', second.length ? 'Second copies are on ' + second.map(([n, h]) => n + ' (' + ago(Date.now() / 1000 - h.at) + ')').join(' and ') + '.'
        : other ? 'No second copies yet. ' + other[0] + ': ' + (/unknown request/.test(other[1].error) ? 'update it once' : other[1].error) : 'No second copies yet. They go to the other receivers within the hour.'));
    const act = el('div', 'actions wide'); act.append(make); now.append(act);
    box.replaceChildren(now, ...b.files.map(f => {
        const row = el('article', 'service'), what = el('div', 'what'), right = el('div', 'actions');
        what.append(el('h3', '', day(f.at)), el('p', 'small', size(f.size)));
        if (care.admin) {
            const get = link('Download', '/api/backup/' + encodeURIComponent(name) + '/' + f.file, 'button'); get.setAttribute('download', name + '-' + f.file); right.append(get);
            right.append(confirmButton('restore' + f.file, 'Restore', 'Replace the settings now?', '', async () => { problem('Restoring ' + name + '. This takes up to a few minutes.'); await call('/api/restore', {names: [name], file: f.file}); problem(''); again(); }));
        }
        row.append(what, right); return row;
    }));
}

const device = {
    can: () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window,
    async now() { if (!this.can()) return null; const r = await navigator.serviceWorker.getRegistration('/'); return r ? r.pushManager.getSubscription() : null; },
    async id(sub) { const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(sub.endpoint)); return [...new Uint8Array(hash)].slice(0, 8).map(b => b.toString(16).padStart(2, '0')).join(''); },
    name() { const a = navigator.userAgent; return /iPhone/.test(a) ? 'iPhone' : /iPad/.test(a) ? 'iPad' : /Android/.test(a) ? 'Android' : /Mac/.test(a) ? 'Mac' : /Windows/.test(a) ? 'Windows' : 'Linux'; },
    async on(key) {
        if (await Notification.requestPermission() !== 'granted') throw new Error('Notifications are blocked for this page. Allow them in the settings of your phone or browser.');
        await navigator.serviceWorker.register('/sw.js'); const r = await navigator.serviceWorker.ready;
        const old = await r.pushManager.getSubscription(); if (old) await old.unsubscribe();
        const raw = Uint8Array.from(atob(key.replace(/-/g, '+').replace(/_/g, '/') + '=='.slice(0, (4 - key.length % 4) % 4)), c => c.charCodeAt(0));
        const sub = await r.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: raw});
        return (await call('/api/push/on', {subscription: sub.toJSON(), device: this.name()})).id;
    },
    async off(id) { const sub = await this.now(); if (sub) await sub.unsubscribe(); await call('/api/push/off', {id}); }
};

window.addEventListener('DOMContentLoaded', () => {
    views.alerts = {
        build(box) {
            const head = el('header'); head.append(el('h1', '', 'Alerts')); box.append(head);
            this.now = el('div'); this.device = el('section', 'panel'); this.past = el('div'); box.append(this.now, this.device, el('h2', 'gap', 'What happened'), this.past); this.load();
        },
        tick() { this.load(); },
        async load() { let care; try { care = await call('/api/care'); } catch (e) { return problem(e.message); } this.care = care; this.drawDevice(); this.drawPast(); },
        async drawDevice() {
            const sub = await device.now().catch(() => null), id = sub ? await device.id(sub) : null, on = id && this.care.devices.some(d => d.id === id);
            const act = el('div', 'actions wide'), say = [], run = (b, words, work) => { b.onclick = async () => { b.disabled = true; b.textContent = words; try { await work(); problem(''); } catch (e) { problem(e.message); } this.load(); }; };
            if (!this.care.key) say.push('The control machine needs one package for this: sudo apt install python3-cryptography, then restart k2aam-fleet.');
            else if (!device.can()) say.push(/iPhone|iPad/.test(navigator.userAgent) ? 'On an iPhone, alerts work from the Home Screen: tap Share, Add to Home Screen, and open RadioOps from there.' : 'This browser cannot show alerts.');
            else {
                say.push(on ? 'This device gets an alert when something goes wrong, even when RadioOps is closed.' : 'Get an alert on this device when something goes wrong, even when RadioOps is closed.');
                const b = el('button', on ? '' : 'main', on ? 'Turn off here' : 'Turn on for this device'); run(b, on ? 'Turning off' : 'Turning on', () => on ? device.off(id) : device.on(this.care.key)); act.append(b);
                if (on) { const t = el('button', '', 'Send a test'); run(t, 'Sending', () => call('/api/push/test', {id})); act.append(t); }
            }
            const guards = Object.keys(this.care.helpers || {}).filter(n => !this.care.helpers[n].error);
            if (this.care.devices.length) say.push(guards.length ? 'If the control machine itself goes quiet, ' + guards.join(' and ') + ' will tell you after ten minutes.' : 'Nothing watches the control machine itself yet. Update another receiver once, and it will.');
            const others = this.care.devices.filter(d => d.id !== id);
            if (others.length) say.push('Also on: ' + others.map(d => d.name + ' since ' + new Date(d.at * 1000).toLocaleDateString()).join(', ') + '.');
            this.device.replaceChildren(...say.map((t, i) => el('p', i ? 'small' : '', t)), act);
        },
        drawPast() {
            this.past.replaceChildren(...(this.care.events.length ? this.care.events.map(e => { const row = el('div', 'event'); row.append(el('time', '', day(e.t)), el('b', '', e.name), el('span', e.level === 'bad' ? 'bad' : e.level === 'good' ? 'ok' : '', e.text)); return row; }) : [el('p', 'small', 'Nothing yet.')]));
        },
        update() {
            const list = state.trouble, odd = state.receivers.filter(r => condition(r)[0] === 'bad').map(r => r.name);
            this.now.replaceChildren(list.length ? (() => { const box = el('ul', 'notes panel'); list.forEach(t => box.append(el('li', t.fixing ? 'busy' : 'bad', t.name + (t.text.startsWith('is') || t.text.startsWith('d') || t.text.startsWith('h') || t.text.startsWith('l') || t.text.startsWith('r') ? ' ' : ': ') + t.text + (t.fixing ? '. RadioOps is restarting it' : ', since ' + day(t.since))))); return box; })() : odd.length ? el('p', 'panel warn', odd.join(' and ') + (odd.length > 1 ? ' have' : ' has') + ' a problem right now. If it lasts a few minutes, you get an alert.') : el('p', 'panel ok', 'Everything is fine right now.'));
        }
    };

    views.settings = {
        build(box) {
            const head = el('header'); head.append(el('h1', '', 'Settings')); box.append(head);
            this.box = el('div'); box.append(this.box); this.load();
        },
        async load() { try { this.care = await call('/api/care'); } catch (e) { return problem(e.message); } this.draw(); },
        async change(what, body) { await call('/api/manage/' + what, body); problem(''); await this.load(); await load(); },
        save(button, words, what, body) { button.disabled = true; button.textContent = words; this.change(what, body()).catch(e => { problem(e.message); this.load(); }); },
        update() { if (this.lists) this.lists(); },
        field(label, value, placeholder, width) { const l = el('label', width || ''), i = el('input'); i.type = 'text'; i.value = value || ''; i.placeholder = placeholder || ''; i.autocapitalize = 'off'; i.autocomplete = 'off'; i.spellcheck = false; l.append(el('span', '', label), i); return [l, i]; },
        draw() {
            const c = this.care;
            if (!c.admin) { this.lists = null; this.box.replaceChildren(el('p', 'panel', 'Only people with terminals can change settings. You are signed in as ' + c.me + '.')); return; }
            // receivers
            const receivers = el('div'), people = el('div');
            this.lists = () => {
                if (receivers.contains(document.activeElement) && document.activeElement.tagName === 'INPUT') return;
                receivers.replaceChildren(...c.receivers.map((r, n) => {
                    const row = el('article', 'service'), what = el('div', 'what'), act = el('div', 'actions'), m = c.mqtt[r.name];
                    what.append(el('h3', '', r.name), el('p', 'small', (r.host === 'local' ? 'Control machine' : r.ssh || r.host) + (m ? '. MQTT ' + m.broker + ', ' + m.topic + (m.state === 'connected' ? '' : ': ' + m.state) : '')));
                    const [url, input] = this.field('Address for Listen', r.url, 'https://'); const save = el('button', '', 'Save'); save.hidden = true; input.oninput = () => { save.hidden = false; };
                    save.onclick = () => this.save(save, 'Saving', 'receiver', () => ({name: r.name, url: input.value}));
                    const heal = el('label', 'check'), tick = el('input'); tick.type = 'checkbox'; tick.checked = c.settings.heal[r.name] !== false; heal.append(tick, 'Restart it when it hangs'); tick.onchange = () => this.change('heal', {name: r.name, on: tick.checked}).catch(e => problem(e.message));
                    if (n) { const up = el('button', '', 'Move up'); up.onclick = () => this.save(up, 'Moving', 'move', () => ({name: r.name})); act.append(up); }
                    if (r.host !== 'local') act.append(confirmButton('remove' + r.name, 'Remove', 'Remove from RadioOps?', '', () => this.change('remove', {name: r.name})));
                    const line = el('div', 'fields'); line.append(url, save, heal); row.append(what, act, line); return row;
                }));
                people.replaceChildren(...c.allow.map(p => {
                    const row = el('article', 'service'), what = el('div', 'what'), act = el('div', 'actions');
                    what.append(el('h3', '', p.login), el('p', 'small', p.user === '*' ? 'Owner, with terminals' : p.user ? 'Terminals as ' + p.user + ', may change settings' : 'May look, update and restart. No terminals'));
                    if (p.user !== '*' && p.login !== c.me) act.append(confirmButton('deny' + p.login, 'Remove', 'Remove this person?', '', () => this.change('deny', {login: p.login})));
                    row.append(what, act); return row;
                }));
            };
            const adding = el('form', 'panel'), [f1, name] = this.field('Name', '', 'keenesdr'), [f2, target] = this.field('Login', '', 'user@100.x.y.z'), [f3, url] = this.field('Address for Listen (optional)', '', 'https://'), add = el('button', 'main', 'Add receiver');
            const line1 = el('div', 'fields'); line1.append(f1, f2, f3, add);
            adding.append(el('p', 'small', 'The new receiver needs the setup script run on it first. A terminal opens and asks for your passwords: the control machine, twice, then the new receiver, twice.'), line1);
            adding.onsubmit = async event => { event.preventDefault(); add.disabled = true; try { const info = await call('/api/add', {name: name.value, target: target.value, url: url.value, cols: 80, rows: 24}); problem(''); attach(info); shown = info.id; location.hash = 'terminal'; } catch (e) { problem(e.message); } add.disabled = false; };
            const inviting = el('form', 'panel'), [p1, login] = this.field('Tailscale login', '', 'name@example.com'), [p2, user] = this.field('Linux user, for terminals and settings (optional)', '', 'n2yqt'), let_ = el('button', 'main', 'Allow');
            const line2 = el('div', 'fields'); line2.append(p1, p2, let_); inviting.append(line2); inviting.onsubmit = event => { event.preventDefault(); this.save(let_, 'Saving', 'allow', () => ({login: login.value, user: user.value})); };
            const auto = el('section', 'panel'), change = (key, on) => this.change('auto', {key, on}).catch(e => { problem(e.message); this.load(); });
            const pause = el('button', c.settings.paused ? 'main' : '', c.settings.paused ? 'Resume RadioOps' : 'Pause all of it'); pause.onclick = () => { pause.disabled = true; change('paused', !c.settings.paused); };
            [['alerts', 'Send alerts', 'To the devices that turned them on. What happened is always listed under Alerts.'], ['guard', 'Watch the control machine', 'Two other receivers tell you when it goes quiet.'], ['repairs', 'Restart what hangs', 'For the receivers ticked above.'],
                ['watching', 'Watch updates', 'And bring the version before back when one goes bad.'], ['backups', 'Back up every night', 'Back up now still works when this is off.'], ['copies', 'Keep second copies', 'Of the backups, on other receivers.'],
                ['beaconing', 'Listen for beacons at night', 'On the receivers chosen under Radio, Beacons.'], ['summary', 'Send the beacon summary', 'At 8 in the morning.'], ['faxsync', 'Collect weather faxes', 'Copies completed charts over the restricted receiver connection.'], ['faxanalysis', 'Analyze weather fax images', 'Experimental background scoring and reception history on this control host.']].forEach(([key, title, more]) => {
                const l = el('label', 'check'), t = el('input'), words = el('span'); t.type = 'checkbox'; t.checked = c.settings[key]; t.disabled = c.settings.paused; t.onchange = () => change(key, t.checked);
                words.append(title, el('span', 'small dim', ' ' + more)); l.append(t, words); auto.append(l);
            });
            const line0 = el('div', 'actions wide'); line0.append(pause); auto.append(el('p', 'small', 'Hourly noise measuring runs on the receivers themselves. Stop it under Radio, Noise floor.'), line0);
            const hot = el('form', 'panel'), [h1, degrees] = this.field('Alert above, °C', c.settings.hot, '90', 'short'), set = el('button', '', 'Save'), line3 = el('div', 'fields'); degrees.inputMode = 'numeric'; line3.append(h1, set); hot.append(line3); hot.onsubmit = event => { event.preventDefault(); this.save(set, 'Saving', 'hot', () => ({hot: degrees.value})); };
            this.box.replaceChildren(el('h2', 'gap', 'Receivers'), receivers, adding, el('h2', 'gap', 'People'), people, inviting, el('h2', 'gap', 'What RadioOps does by itself'), auto, el('h2', 'gap', 'Temperature'), hot);
            this.lists();
        }
    };
});

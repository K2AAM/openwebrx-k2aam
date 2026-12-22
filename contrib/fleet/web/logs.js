'use strict';
const UNITS = [['openwebrx.service', 'OpenWebRX+'], ['sdrplay.service', 'SDRplay driver'], ['cloudflared.service', 'Cloudflare tunnel'],
    ['k2aam-noise-logger.service', 'Noise logger'], ['', 'Everything']];

// On its own page it shows all receivers together; inside a receiver's page only that one.
window.addEventListener('DOMContentLoaded', () => { views.logs = {
    unit: 'openwebrx.service', problems: false, text: '',
    build(box, only) {
        this.only = only || null; this.after = {}; this.lines = []; this.paused = false; this.asked = 0; this.off = this.off || new Set();
        if (!only) { const head = el('header'); head.append(el('h1', '', 'Logs')); box.append(head); }
        const bar = el('div', 'filters'), unit = el('select'), search = el('input'), bad = el('button', '', 'Problems only');
        unit.setAttribute('aria-label', 'Which log');
        if (!UNITS.some(u => u[0] === this.unit)) unit.append(new Option(this.unit.replace(/\.service$/, ''), this.unit));
        UNITS.forEach(([value, text]) => unit.append(new Option(text, value)));
        unit.value = this.unit; unit.onchange = () => { this.unit = unit.value; this.fresh(); };
        search.type = 'search'; search.placeholder = 'Search'; search.setAttribute('aria-label', 'Search the logs'); search.value = this.text;
        search.oninput = () => { clearTimeout(this.typing); this.typing = setTimeout(() => { this.text = search.value.trim(); this.fresh(); }, 500); };
        bad.setAttribute('aria-pressed', this.problems);
        bad.onclick = () => { this.problems = !this.problems; bad.setAttribute('aria-pressed', this.problems); this.fresh(); };
        bar.append(unit, search, bad);
        this.who = el('div', 'legend'); this.note = el('p', 'small'); this.out = el('div', 'log'); this.out.tabIndex = 0;
        this.jump = el('button', 'jump', 'Newest'); this.jump.hidden = true; this.jump.onclick = () => { this.out.scrollTop = this.out.scrollHeight; };
        this.out.onscroll = () => { this.jump.hidden = this.end(); };
        const wrap = el('div', 'logwrap'); wrap.append(this.out, this.jump);
        box.append(bar, this.who, this.note, wrap);
        this.fresh();
        this.timer = setInterval(() => { if (!document.hidden) this.more(); }, 3000);
    },
    leave() { clearInterval(this.timer); clearTimeout(this.typing); this.asked++; },
    tick() {},
    end() { return this.out.scrollHeight - this.out.scrollTop - this.out.clientHeight < 60; },
    names() { return this.only || (state ? state.receivers.map(r => r.name).filter(n => !this.off.has(n)) : []); },
    update() {
        if (this.only) return;
        if (!this.started) { this.started = true; this.fresh(); }
        const key = state.receivers.map(r => r.name + this.off.has(r.name)).join();
        if (this.who.dataset.key === key && this.who.children.length) return;
        this.who.dataset.key = key;
        this.who.replaceChildren(...state.receivers.map((r, i) => {
            const b = el('button'), dot = el('i'); dot.style.background = SERIES[i % SERIES.length]; b.append(dot, r.name);
            b.setAttribute('aria-pressed', !this.off.has(r.name));
            b.onclick = () => { this.off.has(r.name) ? this.off.delete(r.name) : this.off.add(r.name); this.update(); this.fresh(); };
            return b;
        }));
    },
    fresh() { this.after = {}; this.busy = false; this.asked++; this.note.textContent = 'Loading'; this.more(true); },
    async more(first) {
        if (this.busy || !this.names().length) return;
        this.busy = true;
        const asked = this.asked;
        let reply;
        try {
            reply = await call('/api/journal', {names: this.names(), unit: this.unit, text: this.text, problems: this.problems, after: this.after});
        } catch (e) { if (asked === this.asked) { this.busy = false; this.note.textContent = e.message; } return; }
        if (asked !== this.asked) return;
        this.busy = false; Object.assign(this.after, reply.after);
        const stick = first || this.end();
        if (first) this.out.replaceChildren();
        this.out.append(...reply.lines.map(line => this.line(line)));
        while (this.out.children.length > 3000) this.out.firstChild.remove();
        if (stick) this.out.scrollTop = this.out.scrollHeight;
        const errors = Object.entries(reply.errors).map(([name, why]) => name + ': ' + (/unknown request|status, log/.test(why) ? 'update it once to see its logs' : why));
        this.note.textContent = errors.join('. ') || (this.out.children.length ? '' : this.text || this.problems ? 'Nothing matches.' : 'This log is empty.');
    },
    line(line) {
        const row = el('div', line.level <= 3 ? 'l bad' : line.level === 4 ? 'l warn' : 'l'), when = new Date(line.t * 1000);
        const today = when.toDateString() === new Date().toDateString();
        const time = el('time', '', (today ? '' : when.toLocaleDateString([], {month: 'short', day: 'numeric'}) + ' ') + when.toLocaleTimeString([], {hour12: false}));
        row.append(time);
        if (!this.only) {
            const name = el('span', 'name', line.name), dot = el('i');
            dot.style.background = SERIES[Math.max(0, state.receivers.findIndex(r => r.name === line.name)) % SERIES.length];
            name.prepend(dot); row.append(name);
        }
        if (!this.unit) row.append(el('span', 'from', line.from));
        const text = el('span', 'text', (line.level <= 3 ? 'Error: ' : line.level === 4 ? 'Warning: ' : '') + line.text);
        row.append(text);
        return row;
    }
}; });

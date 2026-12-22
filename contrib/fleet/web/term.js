'use strict';
const terminals = new Map();    // id -> {id, name, user, node, term, fit, at, over}
let shown = null, wanted = null;

function later(one, what, more) {   // what is typed must arrive in order
    one.line = (one.line || Promise.resolve()).then(() => call('/api/term/' + what, {id: one.id, ...more})).catch(e => { if (!one.over) one.term.write('\r\n\x1b[31m' + e.message + '\x1b[0m\r\n'); });
}

function attach(info) {
    const one = {...info, at: 0, over: false, node: el('div', 'screen')};
    one.term = new Terminal({fontSize: innerWidth < 760 ? 12 : 14, fontFamily: 'ui-monospace, Menlo, Consolas, monospace', cursorBlink: true, scrollback: 5000,
        theme: {background: '#0a0e11', foreground: '#e6edf0', cursor: '#58c4dc', selectionBackground: '#2b4a58'}});
    one.fit = new FitAddon.FitAddon(); one.term.loadAddon(one.fit);
    let waiting = '';
    one.type = text => {
        if (one.over) return;
        if (!waiting) setTimeout(() => { const all = waiting; waiting = ''; later(one, 'type', {text: all}); }, 8);
        waiting += text;
    };
    one.term.onData(text => {
        if (one.ctrl && text.length === 1) { text = String.fromCharCode(text.toUpperCase().charCodeAt(0) & 31); one.ctrl = false; keys(); }
        one.type(text);
    });
    one.term.onResize(size => { if (!one.over) later(one, 'resize', size); });
    terminals.set(info.id, one);
    listenTo(one);
    return one;
}

async function listenTo(one) {
    let misses = 0;
    while (!one.over) {
        try {
            const reply = await fetch('/api/term/' + one.id + '?from=' + one.at);
            if (reply.status === 404) { finish(one); return; }
            if (!reply.ok) throw new Error();
            const reader = reply.body.getReader(), decoder = new TextDecoder();
            let rest = '';
            for (;;) {
                const {done, value} = await reader.read();
                if (done) break;
                misses = 0;
                const lines = (rest + decoder.decode(value, {stream: true})).split('\n'); rest = lines.pop();
                for (const line of lines) {
                    if (!line) continue;
                    const piece = JSON.parse(line);
                    if (piece.end) { finish(one); return; }
                    one.at = piece.at;
                    one.term.write(Uint8Array.from(atob(piece.data), c => c.charCodeAt(0)));
                }
            }
        } catch (e) { misses++; }
        await new Promise(next => setTimeout(next, Math.min(8000, 300 * 2 ** misses)));
    }
}
function finish(one) { one.over = true; one.term.write('\r\n\x1b[90mClosed.\x1b[0m\r\n'); if (view === views.terminal) views.terminal.tabs(); }

async function openTerminal(name) {
    if (view === views.terminal) return views.terminal.open(name);
    wanted = name; location.hash = 'terminal';
}
function keys() { const b = document.querySelector('.keys .ctrl'); if (b) b.setAttribute('aria-pressed', !!(terminals.get(shown) || {}).ctrl); }

window.addEventListener('DOMContentLoaded', () => { views.terminal = {
    build(box) {
        this.box = box; this.bar = el('div', 'termtabs'); this.place = el('div', 'termplace'); this.keyrow = el('div', 'keys');
        const list = [['Esc', '\x1b'], ['Tab', '\t'], ['Ctrl', null], ['^C', '\x03'], ['↑', '\x1b[A'], ['↓', '\x1b[B'], ['←', '\x1b[D'], ['→', '\x1b[C'], ['|', '|'], ['/', '/'], ['-', '-'], ['~', '~']];
        for (const [label, code] of list) {
            const b = el('button', label === 'Ctrl' ? 'ctrl' : '', label);
            b.onpointerdown = event => event.preventDefault();      // keeps the phone's keyboard open
            b.onclick = () => {
                const one = terminals.get(shown);
                if (!one) return;
                if (code === null) { one.ctrl = !one.ctrl; keys(); }
                else one.type(code.startsWith('\x1b[') && one.term.modes.applicationCursorKeysMode ? code.replace('[', 'O') : code);
                one.term.focus();
            };
            this.keyrow.append(b);
        }
        box.append(this.bar, this.place, this.keyrow);
        this.watch = new ResizeObserver(() => this.fit()); this.watch.observe(this.place);
        this.size = () => { box.style.height = ''; const v = window.visualViewport; if (v) document.documentElement.style.setProperty('--seen', v.height + 'px'); };
        if (window.visualViewport) window.visualViewport.addEventListener('resize', this.size);
        this.size(); this.ready = false;
    },
    leave() { this.watch.disconnect(); if (window.visualViewport) window.visualViewport.removeEventListener('resize', this.size); },
    fit() { const one = terminals.get(shown); if (one && one.node.isConnected && one.node.clientWidth > 50) one.fit.fit(); },
    update() {
        if (this.ready) return;
        this.ready = true;
        state.terminals.forEach(info => { if (!terminals.has(info.id)) attach(info); });     // still open from before
        const name = wanted; wanted = null;
        if (name) this.open(name); else this.show(terminals.has(shown) ? shown : [...terminals.keys()][0]);
    },
    async open(name) {
        try { const info = await call('/api/term/open', {name, cols: 80, rows: 24}); attach(info); this.show(info.id); problem(''); }
        catch (e) { problem(e.message); this.tabs(); }
    },
    show(id) {
        shown = id || null; this.tabs();
        const one = terminals.get(shown);
        this.keyrow.hidden = !one;
        if (!one) { this.place.replaceChildren(el('p', 'empty', 'Pick a receiver to log in to. It asks for your own password there.')); return; }
        this.place.replaceChildren(one.node);
        if (!one.opened) { one.opened = true; one.term.open(one.node); }
        this.fit(); one.term.focus(); keys();
    },
    shut(id) {
        const one = terminals.get(id);
        if (!one.over) { one.over = true; call('/api/term/close', {id}).catch(() => {}); }
        one.term.dispose(); terminals.delete(id);
        this.show(shown === id ? [...terminals.keys()].pop() : shown);
    },
    tabs() {
        this.bar.replaceChildren(...[...terminals.values()].map(one => {
            const tab = el('span', 'termtab'), pick = el('button', '', one.name), shut = el('button', 'x', '×');
            pick.title = one.user + ' on ' + one.name;
            if (one.id === shown) tab.setAttribute('aria-current', 'true');
            if (one.over) tab.classList.add('over');
            pick.onclick = () => this.show(one.id); shut.onclick = () => this.shut(one.id); shut.setAttribute('aria-label', 'Close ' + one.name);
            tab.append(pick, shut); return tab;
        }), ...state.receivers.map(r => { const b = el('button', 'new', '+ ' + r.name); b.onclick = () => this.open(r.name); return b; }));
    }
}; });

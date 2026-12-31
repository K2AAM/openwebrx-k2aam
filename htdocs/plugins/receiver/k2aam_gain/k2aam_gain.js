/* K2AAM Gain: AGC on/off, AGC target, IF and RF gain of an SDRplay, from the receiver page.
 * MIT License.
 *
 * The K2AAM Dock / Console loads this by itself and shows it as "Gain". The server side is
 * owrx/gain_control.py; it decides who may change anything. On other servers and other
 * radios the button stays hidden.
 */
(function () {
    'use strict';
    const plugin = Plugins.k2aam_gain;
    plugin._version = '0.1';

    const el = (tag, className, text) => {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    };
    const minus = n => (n > 0 ? '−' : '') + n;

    let socket = null, state = null, allowed = false, error = '', asked = 0, heard = 0;
    let queued = null, sent = null, sentAt = 0;     // changes not sent yet, and the one in flight
    let panels = [];
    const changed = () => panels.forEach(fn => { try { fn(); } catch (e) { console.error(e); } });

    function send(type, params) {
        if (!socket || socket.readyState !== 1) return false;
        const demod = typeof UI !== 'undefined' && UI.getDemodulatorPanel && UI.getDemodulatorPanel();
        const key = demod && demod.getMagicKey ? demod.getMagicKey() : '';
        try { socket.send(JSON.stringify({ type: type, params: Object.assign({ key: key }, params) })); return true; } catch (e) { return false; }
    }
    function flush() {
        if (sent || !queued || !state) return;
        sent = queued; queued = null; sentAt = performance.now();
        if (!send('k2aam_setgain', Object.assign({ sdr_id: state.sdr_id }, sent))) { sent = null; error = 'Not connected.'; }
    }
    let timer = null;
    function change(params) {
        if (!state || !allowed) return;
        error = '';
        queued = params.station ? params : Object.assign({}, queued && !queued.station ? queued : {}, params);
        window.clearTimeout(timer); timer = window.setTimeout(flush, 130);      // a dragged slider sends its latest value
        changed();
    }
    // What the server said, with the changes on their way already in place, so nothing jumps back.
    function view() {
        const v = Object.assign({}, state);
        [sent, queued].forEach(p => {
            if (!p) return;
            if (p.station) { Object.assign(v, state.station, { held: false }); return; }
            Object.assign(v, p, { held: true });
            if (!v.agc && !Number.isFinite(v.if_reduction)) v.if_reduction = 40;
        });
        return v;
    }

    function receive(event) {
        if (typeof event.data !== 'string') return;
        let data; try { data = JSON.parse(event.data); } catch (e) { return; }
        if (data.type === 'config' && data.value && ('profile_id' in data.value || 'sdr_id' in data.value)) {
            queued = sent = null; asked = 0;        // another profile: a change meant for the last one is dropped
            window.setTimeout(tick, 100); return;
        }
        if (data.type !== 'k2aam_gain_state') return;
        event.stopImmediatePropagation();           // ours; keeps the core's unknown-type logger quiet
        const value = data.value;
        if (!value || typeof value.supported !== 'boolean') return;
        state = value; heard = performance.now();
        if (typeof value.allowed === 'boolean') {   // an answer to us, not news about someone else's change
            allowed = value.allowed;
            if (value.error) { error = value.error; queued = null; }
            sent = null; flush();
        }
        changed();
    }
    function tick() {
        const next = typeof ws !== 'undefined' ? ws : null, now = performance.now();
        if (next !== socket) {
            if (socket) socket.removeEventListener('message', receive, true);
            socket = next; state = null; allowed = false; queued = sent = null; error = ''; asked = 0;
            if (socket) socket.addEventListener('message', receive, true);
            changed();
        }
        if (sent && now - sentAt > 5000) { sent = queued = null; error = 'No answer from the receiver. Try again.'; asked = 0; changed(); }
        // changes are announced by the server, so this is only a slow check
        if (!asked || now - asked > (state && !state.supported ? 60000 : 10000)) { if (send('k2aam_getgain')) asked = now; }
    }

    // How many dB less gain there is now than with the station's own setting: 0 when nothing was
    // changed here, null when AGC makes it unknowable. The S-meter calibration uses it.
    plugin.shift = function () {
        if (!state || !state.supported || !state.held) return 0;
        const s = state.station;
        if (state.agc || s.agc) return null;
        if (state.rf_step === s.rf_step) return state.if_reduction - s.if_reduction;
        if (!state.rf_db || !(state.rf_step in state.rf_db) || !(s.rf_step in state.rf_db)) return null;
        return state.if_reduction - s.if_reduction + state.rf_db[state.rf_step] - state.rf_db[s.rf_step];
    };
    plugin.supported = () => !!(state && state.supported);
    plugin.summary = function () {
        if (!plugin.supported()) return 'Gain';
        const v = view();
        return 'Gain ' + (v.agc ? 'AGC' : minus(v.if_reduction)) + (v.held ? ' •' : '');
    };
    plugin.getState = () => state && JSON.parse(JSON.stringify(state));

    function slider(parent, title, name) {
        const box = el('div', 'kg-slider'), head = el('div', 'kg-head'), row = el('div', 'kg-row');
        const label = el('span', '', title), value = el('span', 'kg-value'), input = el('input');
        input.type = 'range'; input.step = '1'; input.setAttribute('aria-label', title);
        const less = el('button', 'rd-button', '−'), more = el('button', 'rd-button', '+');
        less.type = more.type = 'button';
        less.setAttribute('aria-label', title + ': less'); more.setAttribute('aria-label', title + ': more');
        head.append(label, value); row.append(less, input, more); box.append(head, row); parent.append(box);
        const set = n => change({ [name]: Math.abs(Math.min(Number(input.max), Math.max(Number(input.min), n))) * (name === 'setpoint' ? -1 : 1) || 0 });
        input.addEventListener('input', () => set(Number(input.value)));
        less.addEventListener('click', () => set(Number(input.value) - 1));
        more.addEventListener('click', () => set(Number(input.value) + 1));
        // All three run upwards to the right, towards more gain, so a reduction is shown negative.
        return (n, min, max, text, off) => {
            input.min = min; input.max = max; input.value = n;
            value.textContent = text; input.setAttribute('aria-valuetext', text);
            input.disabled = off; less.disabled = off || n <= min; more.disabled = off || n >= max;
        };
    }
    plugin.createPanel = function () {
        const node = el('div', 'kg-panel');
        const mode = el('div', 'kg-mode'), auto = el('button', 'rd-button', 'AGC (auto)'), manual = el('button', 'rd-button', 'Manual');
        auto.type = manual.type = 'button'; mode.setAttribute('role', 'group'); mode.setAttribute('aria-label', 'Gain mode');
        auto.addEventListener('click', () => change({ agc: true }));
        manual.addEventListener('click', () => change({ agc: false }));
        mode.append(auto, manual); node.append(mode);
        const ifBox = el('div'), targetBox = el('div'); node.append(ifBox, targetBox);
        const ifGain = slider(ifBox, 'IF gain', 'if_reduction'), target = slider(targetBox, 'AGC target', 'setpoint');
        const rfGain = slider(node, 'RF gain', 'rf_step');
        const back = el('button', 'rd-button rd-primary kg-back', 'Back to the station’s setting'); back.type = 'button';
        back.addEventListener('click', () => change({ station: true })); node.append(back);
        const problem = el('p', 'rd-note kg-error'), info = el('p', 'rd-note kg-info');
        problem.setAttribute('role', 'status'); node.append(problem, info);

        const render = () => {
            if (!plugin.supported()) return;
            const v = view(), off = !allowed || !v.ready;
            [[auto, v.agc], [manual, !v.agc]].forEach(([b, on]) => { b.setAttribute('aria-pressed', String(!!on)); b.disabled = off; });
            ifBox.hidden = v.agc; targetBox.hidden = !v.agc;
            if (!v.agc) ifGain(-v.if_reduction, -59, -20, minus(v.if_reduction) + ' dB', off);
            else target(v.setpoint, -60, 0, String(v.setpoint).replace('-', '−') + ' dBFS', off);
            const dB = v.rf_db && v.rf_db[v.rf_step];
            rfGain(-v.rf_step, -v.rf_max, 0, (Number.isFinite(dB) ? minus(dB) + ' dB · ' : '') + 'step ' + v.rf_step + ' of ' + v.rf_max, off);
            back.hidden = !v.held || !allowed;
            problem.textContent = error || (v.ready ? '' : 'The radio is not running.'); problem.hidden = !problem.textContent;
            info.textContent = !allowed
                ? 'Set by the station. To change it, sign in under Settings in this browser, then reload this page.'
                : v.held ? 'Changed for everyone listening. Goes back when the profile changes, or a minute after the last listener leaves.'
                : 'This is the station’s own setting. The radio is shared: a change is for everyone listening.';
        };
        panels.push(render); render();
        return { node: node, destroy: () => { panels = panels.filter(fn => fn !== render); node.remove(); } };
    };
    plugin.onChange = function (fn) { panels.push(fn); fn(); return () => { panels = panels.filter(f => f !== fn); }; };

    plugin.init = function () {
        if (plugin._started) return true;
        plugin._started = true;
        tick(); window.setInterval(tick, 1000);
        return true;
    };
}());

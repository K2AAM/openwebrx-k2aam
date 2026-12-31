/* K2AAM Gain: AGC and RF gain the way a receiver has them.
 * MIT License.
 *
 * AGC Off / Slow / Med / Fast is each listener's own (owrx/dsp.py). With AGC off there is a
 * gain slider, also only for this listener. RF gain is Auto or a knob; it moves the radio, so
 * everyone hears it, and it goes back by itself after 30 minutes (owrx/gain_control.py).
 *
 * The K2AAM Dock / Console loads this by itself and shows it as "Gain". On servers without the
 * other half the button stays hidden; without an SDRplay there is only the AGC.
 */
(function () {
    'use strict';
    const plugin = Plugins.k2aam_gain;
    plugin._version = '0.2';

    const el = (tag, className, text) => {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    };
    const minus = n => (n > 0 ? '−' : '') + n;

    let socket = null, state = null, allowed = false, error = '', asked = 0, heard = 0;
    let queued = null, sent = null, sentAt = 0;     // changes not sent yet, and the one in flight
    let panels = [], shown = null;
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
            v.held = true; v.agc = p.auto === true;
            v.reduction = v.agc ? null : Number.isFinite(p.reduction) ? p.reduction : v.reduction ?? state.station.reduction;
        });
        return v;
    }

    // ---- AGC, this listener's own. The choice is kept for SSB, CW and AM separately, as good receivers do.
    const SPEEDS = [['off', 'Off'], ['slow', 'Slow'], ['med', 'Med'], ['fast', 'Fast']];
    let agc = {}, off = false, offGain = 40, told = '', level = null;
    try { agc = JSON.parse(localStorage.getItem('k2aam_agc')) || {}; } catch (e) { agc = {}; }
    function mode() {
        let mod = '';
        try { mod = UI.getDemodulator().get_modulation(); } catch (e) { /* not started yet */ }
        return { usb: 'ssb', lsb: 'ssb', cw: 'cw', am: 'am', sam: 'am' }[mod] || null;
    }
    const known = value => SPEEDS.some(s => s[0] === value && value !== 'off') ? value : null;
    function speed() {
        const m = mode(), station = state && state.agc_profiles;
        if (!m || !station) return null;
        return off ? 'off' : known(agc[m]) || station[m === 'am' ? 'am' : 'ssb'];
    }
    function tellAgc() {
        const m = mode();
        if (!m || !state || !state.agc_profiles || !socket || socket.readyState !== 1) return;
        const params = off ? { agc_gain: offGain, agc_speed: 'off' } : { agc_speed: known(agc[m]) || 'station' };
        const text = JSON.stringify(params);
        if (text === told || (told === '' && params.agc_speed === 'station')) return;
        try { socket.send(JSON.stringify({ type: 'dspcontrol', params: params })); told = text; } catch (e) { /* next tick */ }
    }
    function chooseAgc(value) {
        const m = mode(); if (!m) return;
        if (value === 'off') {
            // start about as loud as the AGC was: its target less the signal, with room for peaks
            if (!off && level !== null) offGain = Math.round(Math.min(96, Math.max(0, -level - 10)));
            off = true;             // not kept: the next visit must not start silent, or far too loud
        } else {
            off = false; agc[m] = value;
            try { localStorage.setItem('k2aam_agc', JSON.stringify(agc)); } catch (e) { /* private window */ }
        }
        tellAgc(); changed();
    }

    function receive(event) {
        if (typeof event.data !== 'string') return;
        let data; try { data = JSON.parse(event.data); } catch (e) { return; }
        if (data.type === 'smeter' && data.value > 0) { level = 10 * Math.log10(data.value); return; }
        if (data.type === 'config' && data.value && ('profile_id' in data.value || 'sdr_id' in data.value)) {
            told = told && 'again';                 // it may be a new receiver chain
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
            socket = next; state = null; allowed = false; queued = sent = null; error = ''; asked = 0; told = '';
            if (socket) socket.addEventListener('message', receive, true);
            changed();
        }
        if (sent && now - sentAt > 5000) { sent = queued = null; error = 'No answer from the receiver. Try again.'; asked = 0; changed(); }
        // changes are announced by the server, so this is only a slow check
        if (!asked || now - asked > (state && !state.supported ? 60000 : 10000)) { if (send('k2aam_getgain')) asked = now; }
        const before = told + shown;
        tellAgc(); shown = mode();
        if (told + shown !== before || (state && state.held)) changed();     // another mode, or minutes to count down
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
    plugin.available = () => !!(state && state.agc_profiles);
    plugin.summary = function () {
        const now = speed();
        return (now ? 'AGC ' + SPEEDS.find(s => s[0] === now)[1] : 'Gain') + (plugin.supported() && view().held ? ' •' : '');
    };
    plugin.getState = () => state && JSON.parse(JSON.stringify(state));

    function slider(parent, title, move) {
        const row = el('div', 'kg-row'), input = el('input');
        input.type = 'range'; input.step = '1'; input.setAttribute('aria-label', title);
        const less = el('button', 'rd-button', '−'), more = el('button', 'rd-button', '+');
        less.type = more.type = 'button';
        less.setAttribute('aria-label', title + ': less'); more.setAttribute('aria-label', title + ': more');
        row.append(less, input, more); parent.append(row);
        const set = n => move(Math.min(Number(input.max), Math.max(Number(input.min), n)));
        const now = el('span', 'kg-now'); now.setAttribute('aria-hidden', 'true'); row.append(now);     // in the strip, beside the slider
        input.addEventListener('input', () => set(Number(input.value)));
        less.addEventListener('click', () => set(Number(input.value) - 1));
        more.addEventListener('click', () => set(Number(input.value) + 1));
        return (n, min, max, text, disabled, short) => {
            input.min = min; input.max = max; input.value = n; input.setAttribute('aria-valuetext', text); now.textContent = short;
            input.disabled = disabled; less.disabled = disabled || n <= min; more.disabled = disabled || n >= max;
        };
    }
    function heading(parent, title, who) {
        const head = el('div', 'kg-head'), name = el('span', '', title), value = el('span', 'kg-value');
        name.append(el('span', 'kg-who', who)); head.append(name, value); parent.append(head);
        return value;
    }
    plugin.createPanel = function () {
        const node = el('div', 'kg-panel');

        const mine = el('section', 'kg-part'), mineValue = heading(mine, 'AGC', 'only you');
        const speeds = el('div', 'kg-speeds'); speeds.setAttribute('role', 'group'); speeds.setAttribute('aria-label', 'AGC');
        const buttons = SPEEDS.map(([value, label]) => {
            const b = el('button', 'rd-button', label); b.type = 'button';
            b.addEventListener('click', () => chooseAgc(value)); speeds.append(b); return [value, b];
        });
        mine.append(speeds);
        const hand = el('div'); mine.append(hand);
        const handGain = slider(hand, 'Gain', n => { offGain = n; tellAgc(); changed(); });
        const noAgc = el('p', 'rd-note', 'SSB, CW and AM have AGC. This mode does not need it.'); mine.append(noAgc);

        const radio = el('section', 'kg-part'), radioValue = heading(radio, 'RF gain', 'everyone listening');
        const line = el('div', 'kg-radio'), auto = el('button', 'rd-button', 'Auto'); auto.type = 'button';
        auto.addEventListener('click', () => change({ auto: !view().agc })); line.append(auto); radio.append(line);
        const rfGain = slider(line, 'RF gain', n => change({ reduction: -n }));
        const foot = el('div', 'kg-foot'), info = el('span', ''), back = el('button', 'rd-button', 'Reset'); back.type = 'button'; back.title = 'Back to the station’s own setting now';
        info.setAttribute('role', 'status'); back.addEventListener('click', () => change({ station: true }));
        foot.append(info, back); radio.append(foot);
        node.append(mine, radio);

        const render = () => {
            if (!plugin.available()) return;
            const now = speed();
            speeds.hidden = !now; noAgc.hidden = !!now; hand.hidden = now !== 'off';
            buttons.forEach(([value, b]) => b.setAttribute('aria-pressed', String(value === now)));
            mineValue.textContent = now === 'off' ? offGain + ' dB' : '';
            handGain(offGain, 0, 96, offGain + ' dB', false, offGain + ' dB');

            radio.hidden = !plugin.supported(); if (radio.hidden) return;
            const v = view(), disabled = !allowed || !v.ready, min = v.reduction_min, max = v.reduction_max;
            const total = v.reduction ?? v.station.reduction ?? 40 + min - 20;
            const below = total - min;
            auto.setAttribute('aria-pressed', String(!!v.agc)); auto.disabled = disabled;
            radioValue.textContent = v.agc ? '' : below ? minus(below) + ' dB' : 'Full';
            rfGain(-total, -max, -min, v.agc ? 'automatic' : below + ' dB below full gain', disabled, v.agc ? 'Auto' : radioValue.textContent);
            line.classList.toggle('kg-auto', !!v.agc);
            const left = Math.max(1, Math.ceil(((v.seconds_left ?? 1800) - (performance.now() - heard) / 1000) / 60));
            info.textContent = error || (!v.ready ? 'The radio is not running.' : v.held ? 'Goes back in ' + left + ' min'
                : !allowed ? 'Set by the station.' : '');
            info.classList.toggle('kg-error', !!error);
            back.hidden = !v.held || !allowed; foot.hidden = !info.textContent && back.hidden;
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

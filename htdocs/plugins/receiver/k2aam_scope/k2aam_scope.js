/* K2AAM Scope: S-units and a peak marker on the signal meter, waterfall averaging, peak hold on
 * the spectrum, and a readout of the signal under the pointer. MIT License.
 *
 * The K2AAM Dock / Console loads this by itself and shows its controls in the Waterfall and S-meter
 * pop-ups. With other interfaces: Plugins.load('k2aam_scope') and drive it from the console:
 *     Plugins.k2aam_scope.setAveraging(0|0.5|2|6)          seconds
 *     Plugins.k2aam_scope.setPeakHold('off'|'fall'|'hold')
 *     Plugins.k2aam_scope.calibrate(-73)                   the tuned signal is -73 dBm
 */
(function () {
    'use strict';
    const plugin = Plugins.k2aam_scope;
    plugin._version = '0.1';

    const PEAK_FALL = 2;            // spectrum peak hold in "falls slowly": dB per second
    const HOVER_FALL = 6;           // the hover picture forgets this fast, so a voice survives a pause
    const METER_HOLD = 1000;        // S-meter peak marker: wait this long (ms), then fall
    const METER_FALL = 12;          // ... this fast, dB per second
    const HOVER_MIN_DB = 6;         // a signal must stand this far above the noise to be described
    const AVERAGING = [0, 0.5, 2, 6];

    const load = (key, fallback) => {
        try { const v = localStorage.getItem('k2aam_scope_' + key); return v === null ? fallback : JSON.parse(v); } catch (e) { return fallback; }
    };
    const save = (key, value) => { try { localStorage.setItem('k2aam_scope_' + key, JSON.stringify(value)); } catch (e) { /* storage blocked */ } };
    const el = (tag, className, text) => {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    };

    let averaging = AVERAGING.includes(load('averaging', 0)) ? load('averaging', 0) : 0;
    let peakHold = ['off', 'fall', 'hold'].includes(load('peak', 'off')) ? load('peak', 'off') : 'off';
    let hover = load('hover', true) !== false;
    let calibration = load('calibration', {});
    if (!calibration || typeof calibration !== 'object') calibration = {};
    let panels = [];
    const changed = () => panels.forEach(fn => { try { fn(); } catch (e) { console.error(e); } });

    // ---- the waterfall line, shared by averaging, peak hold and hover -------------------------
    // Works on what the page draws. The raw line still goes to everything else (scanner, NR).
    const picture = { center: 0, span: 0, n: 0, at: 0, period: 0.1, mean: null, peak: null, quick: null, held: null };
    let rawLine = null, meanLine = null;

    function takeLine(data) {
        rawLine = meanLine = null;
        if (!data || !data.length) return;
        const p = picture, now = performance.now(), n = data.length;
        if (p.n !== n || p.center !== center_freq || p.span !== bandwidth) {
            // another profile or FFT size: nothing old may leak into it
            Object.assign(p, { n: n, center: center_freq, span: bandwidth, at: now,
                mean: Float32Array.from(data), peak: Float32Array.from(data), quick: Float32Array.from(data), held: Float32Array.from(data) });
        }
        const dt = Math.min(2, Math.max(0, (now - p.at) / 1000)); p.at = now;
        p.period += 0.1 * (dt - p.period);      // lines can arrive in bunches; use their average spacing
        const step = Math.max(0.005, p.period);
        const mix = averaging ? 1 - Math.exp(-step / averaging) : 1, quickMix = 1 - Math.exp(-step / 0.3);
        const peakDrop = peakHold === 'fall' ? PEAK_FALL * step : 0, heldDrop = HOVER_FALL * step;
        const mean = p.mean, peak = p.peak, quick = p.quick, held = p.held;
        for (let i = 0; i < n; i++) {
            const v = data[i];
            if (v !== v) continue;
            mean[i] += mix * (v - mean[i]);
            quick[i] += quickMix * (v - quick[i]);
            // peak hold follows single lines, so a short burst is caught
            peak[i] = Math.max(v, peak[i] - peakDrop);
            held[i] = Math.max(quick[i], held[i] - heldDrop);
        }
        rawLine = data;
        meanLine = averaging ? mean : null;
    }
    const drawn = data => (meanLine && data === rawLine ? meanLine : data);

    function wrap(object, name, make) {
        const original = object && object[name];
        if (typeof original !== 'function') return false;
        object[name] = make(original);
        return true;
    }

    function hookWaterfall() {
        if (typeof waterfall_add !== 'function') return;
        const original = waterfall_add;
        waterfall_add = function (data) {
            try { takeLine(data); } catch (e) { rawLine = meanLine = null; }
            return original.apply(this, arguments);
        };
        wrap(Waterfall, 'drawLine', orig => function (out, data, ...rest) { return orig.call(this, out, drawn(data), ...rest); });
        // auto levels should fit what is shown, which has a narrower range when averaged
        wrap(Waterfall, 'measureRange', orig => function (data) { return orig.call(this, drawn(data)); });
    }
    function hookSpectrum() {
        wrap(spectrum, 'update', orig => function (data) { return orig.call(this, drawn(data)); });
        wrap(spectrum, 'draw', orig => function () {
            const result = orig.apply(this, arguments);
            try { drawPeaks(this); } catch (e) { /* never break the stock spectrum */ }
            return result;
        });
    }

    function drawPeaks(s) {
        const p = picture;
        if (peakHold === 'off' || !s.timer || !s.ctx || !p.peak || !s.el.clientHeight || p.center !== center_freq || p.span !== bandwidth) return;
        const vis = get_visible_freq_range(), n = p.n, w = s.el.width, h = s.el.height;
        const first = (0.5 - (center_freq - vis.start) / bandwidth) * n, last = (0.5 - (center_freq - vis.end) / bandwidth) * n;
        const scale = h / Math.max(1, Math.abs(s.max - s.min)), ctx = s.ctx;
        ctx.save();
        ctx.strokeStyle = '#FFD479'; ctx.lineWidth = 1; ctx.beginPath();
        let pen = false;
        for (let x = 0; x < w; x++) {
            // many bins to a pixel: show the highest, or a narrow peak would come and go with zoom
            const a = Math.floor(first + (last - first) * x / w), b = Math.max(a, Math.ceil(first + (last - first) * (x + 1) / w) - 1);
            let top = -Infinity;
            for (let i = Math.max(0, a); i <= Math.min(n - 1, b); i++) if (p.peak[i] > top) top = p.peak[i];
            if (top === -Infinity) { pen = false; continue; }
            const y = Math.min(h, Math.max(0.5, h - (top - s.min) * scale));
            if (pen) ctx.lineTo(x + 0.5, y); else { ctx.moveTo(x + 0.5, y); pen = true; }
        }
        ctx.stroke(); ctx.restore();
    }

    plugin.setAveraging = function (seconds) {
        if (!AVERAGING.includes(seconds)) throw new Error('Averaging is one of ' + AVERAGING.join(', ') + ' seconds.');
        averaging = seconds; save('averaging', seconds); changed();
    };
    plugin.clearPeaks = function () { if (picture.peak && picture.quick) picture.peak.set(picture.quick); };
    plugin.setPeakHold = function (mode) {
        if (!['off', 'fall', 'hold'].includes(mode)) throw new Error("Peak hold is 'off', 'fall' or 'hold'.");
        if (peakHold === 'off') plugin.clearPeaks();
        peakHold = mode; save('peak', mode);
        // it is drawn on the spectrum, so there has to be one
        if (mode !== 'off' && typeof UI !== 'undefined' && !UI.spectrum) UI.toggleSpectrum(true);
        changed();
    };
    plugin.setHover = function (on) { hover = !!on; save('hover', hover); if (!hover) hideCard(); changed(); };

    // ---- S-meter ------------------------------------------------------------------------------
    // offset = dBm at the antenna minus the meter's dB reading. It holds for one gain setting.
    const profileKey = () => typeof currentprofile !== 'undefined' && currentprofile ? currentprofile.sdr_id + '|' + currentprofile.profile_id : '';
    const deviceKey = () => typeof currentprofile !== 'undefined' && currentprofile ? currentprofile.sdr_id + '|*' : '';
    function offsetInfo() {
        for (const key of [profileKey(), deviceKey()]) if (Number.isFinite(calibration[key])) return { value: calibration[key], from: 'browser', key: key };
        const station = typeof currentprofile !== 'undefined' && currentprofile ? currentprofile.smeter_offset : null;
        return typeof station === 'number' && Number.isFinite(station) ? { value: station, from: 'receiver' } : null;
    }
    // S9 is -73 dBm up to 30 MHz and -93 dBm above (IARU Region 1 R.1); an S-unit is 6 dB.
    function sUnits(dBm, hz) {
        const over = dBm - (hz > 30e6 ? -93 : -73);
        if (over >= 5) return 'S9+' + Math.round(over / 5) * 5;
        return 'S' + Math.min(9, Math.max(0, Math.round(9 + over / 6)));
    }
    plugin.sUnits = sUnits;

    const meter = { level: null, peak: -Infinity, at: 0, last: 0, recent: [] };
    function meterFraction(level) {     // the same scale as the stock bar
        const levels = Waterfall.getRange();
        return Math.min(1, Math.max(0, (level - (levels.min - 20)) / ((levels.max + 20) - (levels.min - 20))));
    }
    function showMeter(value) {
        const level = getLogSmeterValue(value), now = performance.now();
        if (!Number.isFinite(level)) return;
        meter.level = level;
        meter.recent.push({ at: now, power: Math.pow(10, level / 10) });
        while (meter.recent.length && now - meter.recent[0].at > 2000) meter.recent.shift();
        if (level >= meter.peak) { meter.peak = level; meter.at = now; }
        else if (now - meter.at > METER_HOLD) meter.peak = Math.max(level, meter.peak - METER_FALL * Math.min(1, (now - meter.last) / 1000));
        meter.last = now;
        const bar = document.getElementById('openwebrx-smeter'), text = document.getElementById('openwebrx-smeter-db');
        if (!bar || !text) return;
        let mark = bar.querySelector('.ks-peak');
        if (!mark) { mark = el('div', 'ks-peak'); mark.setAttribute('aria-hidden', 'true'); bar.append(mark); }
        mark.style.left = (meterFraction(meter.peak) * 100).toFixed(1) + '%';
        let units = document.querySelector('.ks-units');
        if (!units || units.nextElementSibling !== text) { if (units) units.remove(); units = el('span', 'ks-units'); text.before(units); }
        const info = offsetInfo();
        units.hidden = !info;
        if (info) units.textContent = sUnits(level + info.value, UI.getFrequency());
    }
    // Two seconds of meter readings, averaged as power.
    function steadyLevel() {
        if (meter.recent.length < 3 || performance.now() - meter.recent[meter.recent.length - 1].at > 2000) return null;
        return 10 * Math.log10(meter.recent.reduce((sum, r) => sum + r.power, 0) / meter.recent.length);
    }
    plugin.calibrate = function (dBm, everyProfile) {
        if (!Number.isFinite(dBm) || dBm < -140 || dBm > 20) throw new Error('Enter the generator level in dBm, between −140 and 20.');
        const level = steadyLevel();
        if (level === null) throw new Error('The signal meter is not running. Start the receiver audio and try again.');
        const offset = Math.round((dBm - level) * 10) / 10;
        delete calibration[profileKey()];
        calibration[everyProfile === false ? profileKey() : deviceKey()] = offset;
        save('calibration', calibration); changed();
        return offset;
    };
    plugin.clearCalibration = function () {
        delete calibration[profileKey()]; delete calibration[deviceKey()];
        save('calibration', calibration); changed();
    };

    // ---- the signal under the pointer -----------------------------------------------------------
    // Describes the signal nearest to `hz` within `reach`, or returns null when nothing stands out.
    plugin.describe = function (hz, reach) {
        const p = picture;
        if (!p.held || !p.span || p.center !== center_freq || p.span !== bandwidth) return null;
        const n = p.n, db = p.held, hzPerBin = p.span / n, at = (hz - p.center) / hzPerBin + n / 2;
        const r = Math.max(1, reach / hzPerBin), b0 = Math.max(1, Math.floor(at - r)), b1 = Math.min(n - 2, Math.ceil(at + r));
        if (b1 < b0) return null;
        let best = b0;
        for (let i = b0; i <= b1; i++) if (db[i] > db[best]) best = i;
        // walk uphill, so pointing at the side of a signal finds its top
        for (let k = 0; k < 6; k++) { if (db[best + 1] > db[best] && best < n - 2) best++; else if (db[best - 1] > db[best] && best > 1) best--; }
        const half = Math.max(60, Math.ceil(20000 / hzPerBin));
        const around = Array.from(db.subarray(Math.max(0, best - half), Math.min(n, best + half + 1))).sort((a, b) => a - b);
        const floor = around[Math.floor(around.length * 0.4)];
        const above = db[best] - floor;
        if (above < HOVER_MIN_DB) return null;
        // its sides: 12 dB down, or just clear of the noise when it is weaker than that
        const cut = Math.max(floor + 4, db[best] - 12), far = Math.ceil(100000 / hzPerBin);
        let l = best, h = best;
        // a voice has gaps between its tones: step over up to 150 Hz of them
        const gap = Math.max(1, Math.round(150 / hzPerBin));
        const extend = (from, dir) => {
            let edge = from;
            for (let i = from + dir; i > 0 && i < n - 1 && Math.abs(i - best) < far && Math.abs(i - edge) <= gap; i += dir) if (db[i] > cut) edge = i;
            return edge;
        };
        l = extend(best, -1); h = extend(best, 1);
        const beyond = (i, o) => { const d = db[i] - db[o]; return d > 0 ? Math.min(1, Math.max(0, (db[i] - cut) / d)) : 0.5; };
        const hzAt = bin => p.center + (bin - n / 2) * hzPerBin;
        const low = hzAt(l - beyond(l, l - 1)), high = hzAt(h + beyond(h, h + 1));
        return { hz: hzAt(best), above: above, width: high - low, low: low, high: high, narrow: h - l <= 3, resolution: hzPerBin };
    };

    const decode = text => String(text).replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#0?39;/g, "'").replace(/&amp;/g, '&');
    function labelsNear(low, high) {
        const store = typeof bookmarks !== 'undefined' && bookmarks && bookmarks.bookmarks, seen = new Set(), list = [];
        if (!store || typeof store !== 'object') return list;
        Object.keys(store).forEach(source => (Array.isArray(store[source]) ? store[source] : []).forEach(b => {
            if (!b || typeof b.name !== 'string' || !(b.frequency >= low && b.frequency <= high) || seen.has(b.name + b.frequency)) return;
            seen.add(b.name + b.frequency);
            list.push({ name: decode(b.name), detail: /spots$/.test(source) && b.description ? decode(b.description) : '', hz: b.frequency, mode: b.modulation || '' });
        }));
        const middle = (low + high) / 2;
        return list.sort((a, b) => Math.abs(a.hz - middle) - Math.abs(b.hz - middle));
    }

    const width = hz => hz >= 9950 ? Math.round(hz / 1000) + ' kHz' : hz >= 950 ? (hz / 1000).toFixed(1) + ' kHz' : Math.round(hz / 10) * 10 + ' Hz';
    let card = null, pointer = null;
    function hideCard() { pointer = null; if (card) card.hidden = true; }
    function drawCard() {
        if (!pointer || !hover) return;
        const box = canvas_container.clientWidth;
        if (!box) return;
        const hzPerPixel = bandwidth / box, hz = center_freq + bandwidth * (pointer.rel / box) - bandwidth / 2;
        const signal = plugin.describe(hz, 6 * hzPerPixel);
        // a bookmark sits on the dial frequency, just outside a sideband signal
        const reach = 8 * hzPerPixel, labels = labelsNear(Math.min(hz - reach, signal ? signal.low - 400 : hz), Math.max(hz + reach, signal ? signal.high + 400 : hz));
        if (!signal && !labels.length) { if (card) card.hidden = true; return; }
        if (!card) { card = el('div', 'ks-card'); document.body.append(card); }
        const rows = [];
        if (signal) {
            const strength = el('div', 'ks-card-main');
            strength.append(el('strong', '', Math.round(signal.above) + ' dB'), ' over noise · ' +
                (signal.narrow ? 'narrow, under ' + width(Math.max(signal.width, 2 * signal.resolution)) : width(signal.width) + ' wide'));
            rows.push(strength);
        }
        // names come from other people: text only
        labels.slice(0, 3).forEach(b => {
            const row = el('div', 'ks-card-label');
            row.append(el('strong', '', b.name), ' ' + (b.hz / 1e3).toFixed(1) + (b.mode ? ' ' + String(b.mode).toUpperCase() : ''));
            if (b.detail) row.append(el('div', 'ks-card-detail', b.detail));
            rows.push(row);
        });
        if (labels.length > 3) rows.push(el('div', 'ks-card-detail', '+' + (labels.length - 3) + ' more'));
        card.replaceChildren(...rows);
        card.hidden = false;
        // under the frequency label that follows the pointer, and always on the screen
        const size = card.getBoundingClientRect();
        const x = pointer.x + 6 + size.width > window.innerWidth - 8 ? pointer.x - size.width - 10 : pointer.x + 6;
        const y = pointer.y + 34 + size.height > window.innerHeight - 8 ? pointer.y - size.height - 12 : pointer.y + 34;
        card.style.left = Math.max(8, x) + 'px'; card.style.top = Math.max(8, y) + 'px';
    }
    function hookPointer() {
        const area = document.getElementById('webrx-canvas-container');
        if (!area) return;
        area.addEventListener('pointermove', event => {
            // a finger has no hover, and a held button is a drag
            if (event.pointerType === 'touch' || event.buttons || !hover) { hideCard(); return; }
            const fresh = !pointer;
            pointer = { x: event.clientX, y: event.clientY, rel: get_relative_x(event) };
            if (fresh) drawCard();
        });
        ['pointerdown', 'pointerleave', 'wheel'].forEach(type => area.addEventListener(type, hideCard, { passive: true }));
        window.setInterval(drawCard, 150);
    }

    // ---- controls for the dock --------------------------------------------------------------------
    function choice(parent, title, options, get, set) {
        const label = el('label', 'rd-field', title), select = el('select');
        options.forEach(([value, text]) => { const o = el('option', '', text); o.value = String(value); select.append(o); });
        select.addEventListener('change', () => set(select.value));
        label.append(select); parent.append(label);
        return () => { select.value = String(get()); };
    }
    function panel(node, render) {
        panels.push(render); render();
        return { node: node, destroy: () => { panels = panels.filter(fn => fn !== render); node.remove(); } };
    }
    plugin.createWaterfallPanel = function () {
        const node = el('div', 'ks-panel');
        const averagingChoice = choice(node, 'Averaging', [[0, 'Off'], [0.5, 'Light (½ s)'], [2, 'Medium (2 s)'], [6, 'Heavy (6 s)']],
            () => averaging, value => plugin.setAveraging(Number(value)));
        const peakChoice = choice(node, 'Peak hold (on the spectrum)', [['off', 'Off'], ['fall', 'Falls slowly'], ['hold', 'Holds until cleared']],
            () => peakHold, plugin.setPeakHold);
        const clear = el('button', 'rd-button', 'Clear peaks'); clear.type = 'button';
        clear.addEventListener('click', plugin.clearPeaks); node.append(clear);
        const check = el('label', 'rd-check ks-hover-check'), box = el('input'); box.type = 'checkbox';
        box.addEventListener('change', () => plugin.setHover(box.checked));
        check.append(box, document.createTextNode('Signal details under the pointer')); node.append(check);
        node.append(el('p', 'rd-note', 'Averaging steadies the noise so weak, steady carriers show. It smears Morse and voice.'));
        return panel(node, () => { averagingChoice(); peakChoice(); clear.hidden = peakHold === 'off'; box.checked = hover; });
    };
    plugin.createMeterPanel = function () {
        const node = el('div', 'ks-panel'), state = el('p', 'rd-note ks-state'), result = el('p', 'rd-note ks-result');
        node.append(state);
        const label = el('label', 'rd-field', 'Signal at the antenna input (dBm)'), input = el('input');
        input.type = 'number'; input.step = 'any'; input.value = '-73'; label.append(input); node.append(label);
        const check = el('label', 'rd-check'), every = el('input'); every.type = 'checkbox'; every.checked = true;
        check.append(every, document.createTextNode('Use for every profile of this radio')); node.append(check);
        const actions = el('div', 'ks-actions'), go = el('button', 'rd-button rd-primary', 'Calibrate'), clear = el('button', 'rd-button', 'Forget');
        go.type = clear.type = 'button'; actions.append(go, clear); node.append(actions, result);
        node.append(el('p', 'rd-note', 'Feed a steady carrier from a signal generator into the antenna input, tune it in, and wait two seconds. −73 dBm (50 µV) is S9 below 30 MHz.'));
        node.append(el('p', 'rd-note', 'A calibration holds for one gain setting. Turn AGC off for the radio, and calibrate profiles with a different gain separately.'));
        result.setAttribute('role', 'status');
        go.addEventListener('click', () => {
            try {
                const offset = plugin.calibrate(input.value === '' ? NaN : Number(input.value), every.checked);
                result.textContent = 'Saved in this browser. For all listeners, enter ' + offset + ' as "S-meter calibration" in the SDR device settings.';
            } catch (error) { result.textContent = error.message; }
        });
        clear.addEventListener('click', () => { plugin.clearCalibration(); result.textContent = ''; });
        return panel(node, () => {
            const info = offsetInfo();
            state.textContent = !info ? 'Not calibrated, so only dB is shown.'
                : info.from === 'receiver' ? 'Calibrated by the station (' + info.value + ' dB).' : 'Calibrated in this browser (' + info.value + ' dB).';
            clear.hidden = !info || info.from !== 'browser';
        });
    };

    function receive(event) {
        if (typeof event.data !== 'string' || event.data.indexOf('"config"') < 0) return;
        try {
            const data = JSON.parse(event.data);
            if (data.type !== 'config' || !data.value) return;
            // every change of radio or profile arrives here; the marker belongs to the old one
            if ('profile_id' in data.value || 'sdr_id' in data.value) { meter.peak = -Infinity; meter.recent = []; }
            window.setTimeout(changed, 0);
        } catch (e) { /* not for us */ }
    }
    let socket = null;
    function watchSocket() {
        const next = typeof ws !== 'undefined' ? ws : null;
        if (next === socket) return;
        if (socket) socket.removeEventListener('message', receive);
        socket = next;
        if (socket) socket.addEventListener('message', receive);
    }

    plugin.init = function () {
        if (plugin._started) return true;
        plugin._started = true;
        watchSocket(); window.setInterval(watchSocket, 1000);
        const original = window.setSmeterAbsoluteValue;
        if (typeof original === 'function') window.setSmeterAbsoluteValue = function (value) {
            const result = original.apply(this, arguments);
            try { showMeter(value); } catch (e) { /* the stock meter still works */ }
            return result;
        };
        hookWaterfall(); hookPointer();
        // the spectrum object is made when the page starts, which may be after this
        const wait = window.setInterval(() => {
            if (typeof spectrum === 'undefined' || !spectrum || typeof spectrum.update !== 'function') return;
            window.clearInterval(wait); hookSpectrum();
        }, 200);
        return true;
    };
}());

/* K2AAM Spots: live DX cluster spots for OpenWebRX+.
 *
 * Polls DX Summit and POTA (https, CORS-enabled) once a minute in the
 * listener's browser. Cluster spots that carry a SOTA summit reference are
 * tagged SOTA (the SOTA API itself is not used: its terms bar AI-written
 * clients without approval). Spots inside the current view are labelled above the waterfall
 * (as bookmarks; click to tune), and the K2AAM Dock / Console shows the full
 * list as "Spots" (click a row to tune, retuning the SDR if needed).
 *
 * Idea after the DX window of the RIG skin by SV1DOD / HB9ISH (MIT).
 * Load with Plugins.load('k2aam_spots'). */
(function () {
    'use strict';
    const plugin = Plugins.k2aam_spots;
    plugin._version = '0.2.0';

    const API = 'https://www.dxsummit.fi/api/v1/spots?limit=200';
    const POTA_API = 'https://api.pota.app/spot/activator';
    const SOURCES = { dx: 'DX', pota: 'POTA', sota: 'SOTA' };
    // a SOTA summit reference in a cluster comment, e.g. W2/GC-001, G/LD-003, VK3/VE-123
    const SUMMIT = /\b([A-Z0-9]{1,4}\/[A-Z0-9]{2}-\d{3})\b/;
    const POLL_MS = 60000;
    const NEAR_KM = 3000;

    const settings = load('k2aam_spots', {});
    let showOnWaterfall = settings.waterfall !== false;  // default on
    let nearOnly = settings.near === true;               // default off
    let maxAge = [15, 30, 60].includes(settings.age) ? settings.age : 30; // minutes
    const enabled = Object.assign({ dx: true, pota: true, sota: true }, settings.sources || {});

    let spots = [];             // newest first, de-duplicated by call + band
    let lastFetch = 0, fetching = false, lastError = '';
    let dxRows = [], potaRows = [];
    const listeners = [];

    function load(key, fallback) {
        try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); } catch (e) { return fallback; }
    }
    function save() {
        try { localStorage.setItem('k2aam_spots', JSON.stringify({ waterfall: showOnWaterfall, near: nearOnly, age: maxAge, sources: enabled })); }
        catch (e) { /* storage blocked */ }
    }
    // Spot text comes from the internet and the bookmark bar renders HTML.
    function escapeHtml(text) {
        return String(text).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
    }
    function cleanCall(call) { return String(call || '').toUpperCase().replace(/[^A-Z0-9/]/g, '').slice(0, 15); }

    // Mode from the comment, else from where in the band the spot is.
    const CW_SEGMENTS = [[1800, 1840], [3500, 3600], [7000, 7040], [10100, 10140], [14000, 14070],
        [18068, 18095], [21000, 21070], [24890, 24915], [28000, 28070], [50000, 50100]];
    function modeFor(khz, info) {
        if (/\b(FT8|FT4|JT65|JT9|PSK\d*|RTTY|WSPR|JS8|OLIVIA|SSTV|FST4)\b/i.test(info)) return 'usb';
        if (/\bCW\b/i.test(info)) return 'cw';
        if (/\bUSB\b/i.test(info)) return 'usb';
        if (/\bSSB\b/i.test(info)) return khz < 10000 ? 'lsb' : 'usb';
        if (/\bLSB\b/i.test(info)) return 'lsb';
        if (/\bAM\b/i.test(info)) return 'am';
        if (CW_SEGMENTS.some(([lo, hi]) => khz >= lo && khz < hi)) return 'cw';
        return khz < 10000 ? 'lsb' : 'usb';
    }
    function bandOf(khz) {
        const bands = [[1800, 2000, '160m'], [3500, 4000, '80m'], [5330, 5410, '60m'], [7000, 7300, '40m'],
            [10100, 10150, '30m'], [14000, 14350, '20m'], [18068, 18168, '17m'], [21000, 21450, '15m'],
            [24890, 24990, '12m'], [28000, 29700, '10m'], [50000, 54000, '6m']];
        const b = bands.find(([lo, hi]) => khz >= lo && khz < hi);
        return b ? b[2] : '';
    }
    function distanceKm(a, b) {
        const rad = Math.PI / 180;
        const dLat = (b.lat - a.lat) * rad, dLon = (b.lon - a.lon) * rad;
        const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
        return 12742 * Math.asin(Math.min(1, Math.sqrt(h)));
    }
    function station() {
        const pos = typeof Utils !== 'undefined' && Utils.getReceiverPos ? Utils.getReceiverPos() : null;
        return pos && isFinite(pos.lat) && isFinite(pos.lon) ? { lat: Number(pos.lat), lon: Number(pos.lon) } : null;
    }

    function parse(rows) {
        const now = Date.now(), seen = new Set(), out = [];
        (rows || []).forEach(r => {
            const khz = Number(r.frequency), call = cleanCall(r.dx_call);
            const time = Date.parse(r.time + 'Z');
            if (!call || !isFinite(khz) || khz <= 0 || !isFinite(time)) return;
            const band = bandOf(khz) || Math.round(khz) + '';
            const key = call + '/' + band;
            if (seen.has(key)) return;  // keep only the newest spot of a call per band
            seen.add(key);
            // DX Summit longitudes are west-positive
            const de = isFinite(r.de_latitude) && isFinite(r.de_longitude) ? { lat: r.de_latitude, lon: -r.de_longitude } : null;
            const info = String(r.info || '').slice(0, 80);
            const summit = SUMMIT.exec(info.toUpperCase());
            out.push({
                src: summit ? 'sota' : 'dx', ref: summit ? summit[1] : '',
                call, khz, hz: Math.round(khz * 1000), time, age: (now - time) / 60000, band,
                country: String(r.dx_country || '').slice(0, 40), spotter: cleanCall(r.de_call), info,
                de, mode: modeFor(khz, info)
            });
        });
        return out;
    }

    // POTA activator spots: park reference, name and location; QRT spots dropped.
    function potaMode(mode, khz, info) {
        const m = String(mode || '').toUpperCase();
        if (m === 'CW') return 'cw';
        if (m === 'SSB') return khz < 10000 ? 'lsb' : 'usb';
        if (m === 'AM') return 'am';
        if (m === 'FM') return 'nfm';
        if (/^(FT8|FT4|DATA|RTTY|PSK|JS8|OLIVIA)/.test(m)) return 'usb';
        return modeFor(khz, info);
    }
    function parsePota(rows) {
        const now = Date.now(), out = [];
        (Array.isArray(rows) ? rows : []).forEach(r => {
            const khz = Number(r.frequency), call = cleanCall(r.activator);
            const time = Date.parse(String(r.spotTime || '') + 'Z');
            const comments = String(r.comments || '').slice(0, 80);
            if (!call || !isFinite(khz) || khz <= 0 || !isFinite(time) || r.invalid || /\bQRT\b/i.test(comments)) return;
            const ref = String(r.reference || '').replace(/[^A-Za-z0-9-]/g, '').slice(0, 12);
            const park = String(r.name || r.parkName || '').slice(0, 60);
            const de = r.latitude != null && r.longitude != null && isFinite(r.latitude) && isFinite(r.longitude) ? { lat: Number(r.latitude), lon: Number(r.longitude) } : null;
            out.push({
                src: 'pota', ref, call, khz, hz: Math.round(khz * 1000), time, age: (now - time) / 60000,
                band: bandOf(khz) || Math.round(khz) + '',
                country: [ref, park].filter(Boolean).join(' '), spotter: cleanCall(r.spotter),
                info: [String(r.locationDesc || '').slice(0, 20), comments].filter(Boolean).join(' · '),
                de, mode: potaMode(r.mode, khz, comments)
            });
        });
        return out;
    }
    // One list, newest first; a station spotted by both POTA and the cluster on the same band appears once (POTA wins).
    function merge() {
        const pota = parsePota(potaRows);
        const have = new Set(pota.map(s => s.call + '/' + s.band));
        spots = pota.concat(parse(dxRows).filter(s => !have.has(s.call + '/' + s.band)))
            .sort((a, b) => b.time - a.time);
    }

    function visibleSpots() {
        const here = nearOnly ? station() : null;
        const now = Date.now();
        return spots.filter(s => enabled[s.src] && (now - s.time) / 60000 <= maxAge &&
            (!here || (s.de && distanceKm(here, s.de) <= NEAR_KM)));
    }

    function refresh(force) {
        if (fetching || (!force && Date.now() - lastFetch < POLL_MS - 1000)) return;
        if (typeof fetch !== 'function') return;
        fetching = true;
        const get = url => fetch(url, { cache: 'no-cache' }).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
        const errors = [];
        Promise.allSettled([
            enabled.dx || enabled.sota ? get(API).then(rows => { dxRows = rows; }) : Promise.resolve(),
            enabled.pota ? get(POTA_API).then(rows => { potaRows = rows; }) : Promise.resolve()
        ]).then(results => {
            if (results[0].status === 'rejected') errors.push('DX Summit unavailable (' + (results[0].reason.message || results[0].reason) + ')');
            if (results[1].status === 'rejected') errors.push('POTA unavailable (' + (results[1].reason.message || results[1].reason) + ')');
            lastError = errors.join(' · ');
            merge();
        }).finally(() => { fetching = false; lastFetch = Date.now(); render(); });
    }

    // Waterfall labels: spots inside the current view, as bookmarks.
    function renderWaterfall() {
        if (typeof bookmarks === 'undefined' || !bookmarks || typeof bookmarks.replace_bookmarks !== 'function') return;
        const lists = { dx: [], pota: [], sota: [] };
        if (showOnWaterfall && typeof center_freq !== 'undefined' && typeof bandwidth !== 'undefined') {
            visibleSpots().filter(s => Math.abs(s.hz - center_freq) < bandwidth / 2).forEach(s => lists[s.src].push({
                name: escapeHtml(s.call),
                frequency: s.hz,
                modulation: s.mode,
                description: escapeHtml([s.src !== 'dx' && SOURCES[s.src], s.country, Math.round((Date.now() - s.time) / 60000) + ' min ago', s.spotter && 'de ' + s.spotter, s.info].filter(Boolean).join(' · '))
            }));
        }
        const signature = JSON.stringify(Object.keys(lists).map(k => lists[k].map(b => b.name + b.frequency)));
        if (signature === plugin._wfSignature) return;
        plugin._wfSignature = signature;
        bookmarks.replace_bookmarks(lists.dx, 'dxspots', false);
        bookmarks.replace_bookmarks(lists.pota, 'potaspots', false);
        bookmarks.replace_bookmarks(lists.sota, 'sotaspots', false);
    }

    function render() {
        renderWaterfall();
        listeners.forEach(fn => { try { fn(); } catch (e) { console.error(e); } });
    }

    // ---- panel for the dock -------------------------------------------------

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }
    function checkbox(text, value, fn) {
        const label = el('label', 'rd-check'), input = el('input');
        input.type = 'checkbox'; input.checked = value;
        input.addEventListener('change', () => fn(input.checked));
        label.append(input, el('span', '', text));
        return { label, input };
    }

    /* options: { tune(hz, mode) } -> { node, show(), destroy() } */
    plugin.create = function (options) {
        options = options || {};
        const tune = options.tune || ((hz, mode) => { UI.setModulation(mode); UI.setFrequency(hz, false); });
        const node = el('div', 'ks-panel');
        const controls = el('div', 'ks-controls');
        const wf = checkbox('Label spots on the waterfall', showOnWaterfall, v => { showOnWaterfall = v; save(); plugin._wfSignature = null; render(); });
        const near = checkbox('Only spots heard within ' + NEAR_KM + ' km of this receiver', nearOnly, v => { nearOnly = v; save(); plugin._wfSignature = null; render(); });
        const inView = checkbox('Only the current view', false, () => draw());
        const age = el('select'); age.setAttribute('aria-label', 'Maximum spot age');
        [15, 30, 60].forEach(m => { const o = el('option', '', 'Last ' + m + ' min'); o.value = String(m); age.append(o); });
        age.value = String(maxAge);
        age.addEventListener('change', () => { maxAge = Number(age.value); save(); plugin._wfSignature = null; render(); });
        const srcBar = el('div', 'ks-sources');
        srcBar.append(el('span', 'ks-sources-label', 'Show'));
        Object.keys(SOURCES).forEach(k => {
            const b = el('button', 'rd-button ks-src ks-src-' + k, SOURCES[k]); b.type = 'button';
            b.setAttribute('aria-pressed', String(enabled[k]));
            b.title = { dx: 'DX cluster spots (DX Summit)', pota: 'Parks on the Air activators (pota.app)', sota: 'Cluster spots that carry a SOTA summit reference' }[k];
            b.addEventListener('click', () => {
                enabled[k] = !enabled[k]; b.setAttribute('aria-pressed', String(enabled[k]));
                save(); plugin._wfSignature = null;
                if (enabled[k]) refresh(true); else render();
            });
            srcBar.append(b);
        });
        controls.append(srcBar, wf.label, near.label, inView.label, age);
        const status = el('div', 'ks-status');
        const list = el('div', 'ks-list');
        node.append(controls, status, list,
            el('p', 'rd-note', 'DX from the DX Summit cluster, POTA from pota.app (activators who signed QRT are left out), SOTA from cluster spots that name a summit. Refreshed every minute. For POTA, \u201cwithin ' + NEAR_KM + ' km\u201d means the park. Clicking a spot outside the current view retunes the receiver for everyone listening.'));

        function draw() {
            let shown = visibleSpots();
            if (inView.input.checked && typeof center_freq !== 'undefined')
                shown = shown.filter(s => Math.abs(s.hz - center_freq) < bandwidth / 2);
            status.textContent = lastError || (lastFetch ? shown.length + ' spots' : 'Loading spots…');
            list.replaceChildren(...shown.slice(0, 120).map(s => {
                const row = el('button', 'ks-row ks-from-' + s.src); row.type = 'button';
                row.title = [SOURCES[s.src], s.country, s.spotter && 'spotted by ' + s.spotter, s.info].filter(Boolean).join(' · ');
                const where = el('span', 'ks-where');
                if (s.src !== 'dx') where.append(el('span', 'ks-badge ks-badge-' + s.src, SOURCES[s.src]));
                where.append(document.createTextNode(s.src === 'sota' ? s.ref + ' ' + (s.country || '') : (s.country || s.info)));
                row.append(el('span', 'ks-freq', s.khz.toFixed(1)), el('span', 'ks-call', s.call),
                    where, el('span', 'ks-mode', s.mode.toUpperCase()),
                    el('span', 'ks-age', Math.max(0, Math.round((Date.now() - s.time) / 60000)) + 'm'));
                row.addEventListener('click', () => tune(s.hz, s.mode));
                return row;
            }));
        }
        listeners.push(draw);
        draw();
        return {
            node,
            show() { refresh(false); draw(); },
            destroy() { const i = listeners.indexOf(draw); if (i >= 0) listeners.splice(i, 1); node.remove(); }
        };
    };

    // for tests
    plugin._parse = parse;
    plugin._parsePota = parsePota;

    plugin.init = function () {
        // Poll while the page is visible: the waterfall labels need fresh data
        // even when no panel is open. A hidden tab stops polling.
        refresh(true);
        setInterval(() => { if (!document.hidden) refresh(false); }, 5000);
        // the view moves when the SDR or profile changes; keep labels in step
        setInterval(() => { if (!document.hidden) renderWaterfall(); }, 2000);
        return true;
    };
}());

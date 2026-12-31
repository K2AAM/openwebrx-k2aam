/* K2AAM Dock: compact receiver dock and shared decoder tray for OpenWebRX+.
 * Optional plugin; load with Plugins.load('k2aam_dock') or through ui_select. MIT License. */
(function () {
    'use strict';
    const plugin = Plugins.k2aam_dock;
    plugin._version = '0.12.0';
    // "console" is a second arrangement of the same controls: one receiver
    // strip, with decoders in a side panel on wide screens. Chosen by ui_select.
    const layout = window.k2aam_dock_layout === 'console' ? 'console' : 'dock';
    plugin.layout = layout;
    plugin.no_css = true;
    const base = ((document.currentScript && document.currentScript.src) ||
        'static/plugins/receiver/k2aam_dock/k2aam_dock.js').replace(/[^/]*$/, '');
    let panel, dock, popup, opener, anchor, observer, socket, timer;
    let cpu = null, clients = null, moved = [], listeners = [];
    let modeSignature = '', mounted = false, chatWasVisible = false;
    let pendingTune = null, centerChangesAllowed = null, pendingBand = null;
    let decoderObserver, decoderFrame = null, decoderCanvasTimer = null;
    let decoderNodes = [], decoderSignature = '', decoderCollapsed = false, decoderPercent = 28;
    let decoderIFPreference = null, decoderFit = true, decoderSide = true, tabSignature = '';
    const lastFamilyMode = {}, familyExpanded = {};
    let startupNotice, startupHidden, startupVisibility;
    const refs = {};
    // Shared links look like #tune=14074000,mode=usb (see shareLink). Read the
    // hash now: OpenWebRX rewrites it as soon as the demodulator starts.
    const startLink = (function () {
        const params = {};
        (window.location.hash || '').replace(/^#/, '').split(',').forEach(part => {
            const i = part.indexOf('='); if (i > 0) params[part.slice(0, i)] = decodeURIComponent(part.slice(i + 1));
        });
        const value = Math.round(Number(params.tune));
        return Number.isSafeInteger(value) && value > 0 ? {value, mode: params.mode || '', underlying: params.under || ''} : null;
    }());
    // Recently tuned frequencies, newest first, for Back / Forward and the list.
    const HISTORY_MAX = 15;
    let history = [], historyPos = 0, historyCandidate = null, historyQuiet = 0;
    try { const saved = JSON.parse(localStorage.getItem('k2aam_dock_history') || '[]'); if (Array.isArray(saved)) history = saved.filter(h => h && Number.isSafeInteger(h.value)).slice(0, HISTORY_MAX); } catch (e) { history = []; }
    const readStore = (key, fallback) => { try { const v = JSON.parse(localStorage.getItem(key)); return v === null || v === undefined ? fallback : v; } catch (e) { return fallback; } };
    const writeStore = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* storage blocked */ } };
    // The address this page was opened with, before OpenWebRX rewrites it: a frequency in it wins.
    const openedWithFrequency = /[#,](freq|tune)=/.test(window.location.hash || '');
    const FAVORITES_MAX = 6;
    let favorites = readStore('k2aam_dock_favorites', []);
    favorites = (Array.isArray(favorites) ? favorites : []).filter(f => f && Number.isSafeInteger(f.frequency) && typeof f.name === 'string').slice(0, FAVORITES_MAX);
    let memory = null, memoryArrival = '', memorySeen = '', memoryQuiet = 0, restoring = null;
    let locked = false, lockBypass = 0, lockTimer = null, night = readStore('k2aam_dock_night', false) === true, nightColors = null;
    const $ = (selector, root) => (root || document).querySelector(selector);
    const all = (selector, root) => Array.from((root || document).querySelectorAll(selector));

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }
    function on(node, type, fn, options) {
        node.addEventListener(type, fn, options);
        listeners.push(() => node.removeEventListener(type, fn, options));
    }
    function showStartup() {
        // The main stylesheet may still be downloading on a cold connection.
        // Visibility keeps native panel measurements and initialization intact.
        // Inline styles are used because WebKit can defer applying a new
        // <style> rule while another stylesheet is still loading.
        startupHidden = $('#openwebrx-panels-container');
        if (startupHidden) {
            startupVisibility = [startupHidden.style.getPropertyValue('visibility'), startupHidden.style.getPropertyPriority('visibility')];
            startupHidden.style.setProperty('visibility', 'hidden', 'important');
        }
        startupNotice = el('div', '', 'Connecting to receiver…');
        startupNotice.id = 'k2aam-dock-startup'; startupNotice.setAttribute('role', 'status');
        startupNotice.style.cssText = 'position: fixed; left: 0; right: 0; bottom: 0; z-index: 1050;' +
            'box-sizing: border-box; padding: 12px 16px; padding-bottom: calc(12px + env(safe-area-inset-bottom, 0px));' +
            'background: #111c2c; color: #b8d5e8; border-top: 1px solid #4b6481;' +
            'font: 13px system-ui, -apple-system, sans-serif; pointer-events: none;';
        document.body.classList.add('k2aam-dock-loading');
        document.body.append(startupNotice);
    }
    function hideStartup() {
        document.body.classList.remove('k2aam-dock-loading');
        if (startupNotice) startupNotice.remove();
        if (startupHidden) {
            if (startupVisibility[0]) startupHidden.style.setProperty('visibility', startupVisibility[0], startupVisibility[1]);
            else startupHidden.style.removeProperty('visibility');
        }
        startupNotice = startupHidden = null;
    }
    function receiverReady() {
        const profiles = $('#openwebrx-sdr-profiles-listbox');
        const nativePanel = window.jQuery && window.jQuery('#openwebrx-panel-receiver').data('panel');
        return typeof waterfall_setup_done !== 'undefined' && waterfall_setup_done &&
            typeof scale_canvas !== 'undefined' && scale_canvas &&
            typeof scale_ctx !== 'undefined' && scale_ctx &&
            typeof Modes !== 'undefined' && Modes.initComplete() &&
            nativePanel && !nativePanel.centerFreqTimeout &&
            typeof center_freq !== 'undefined' && nativePanel.center_freq === center_freq &&
            nativePanel.getDemodulator() && typeof UI !== 'undefined' &&
            Number.isFinite(UI.getFrequency()) && UI.getFrequency() > 0 &&
            profiles && profiles.selectedIndex >= 0 && !!profiles.value;
    }
    function button(text, fn, className) {
        const node = el('button', 'rd-button ' + (className || ''), text);
        node.type = 'button';
        on(node, 'click', fn);
        return node;
    }
    function move(node, target) {
        if (!node) return null;
        const marker = document.createComment('k2aam-dock original position');
        node.before(marker);
        moved.push({node, marker});
        target.append(node);
        return node;
    }
    function native(selector, target, label) {
        const node = $(selector);
        if (!node) return null;
        const wrap = el('div', 'rd-native');
        if (label) {
            const caption = el('label', 'rd-label', label);
            if (node.id) caption.htmlFor = node.id;
            else {
                node.id = 'rd-native-' + moved.length;
                caption.htmlFor = node.id;
            }
            wrap.append(caption);
        }
        target.append(wrap);
        move(node, wrap);
        return node;
    }
    function message(text) {
        refs.message.textContent = text;
        refs.message.hidden = !text;
    }
    function safely(fn) {
        try {
            const result = fn();
            if (result && typeof result.then === 'function') result.then(() => message(''), error => message(error.message || String(error)));
            else message('');
        } catch (error) { message(error.message || String(error)); }
    }
    function manualControl(action) {
        const scan = window.owrxAleScanner;
        if (scan && (scan.blocksManual ? scan.blocksManual() : scan.isRunning())) return scan.takeControl().then(action);
        return action();
    }
    function positionPopup() {
        if (!popup || !opener) return;
        const height = panel.getBoundingClientRect().height;
        // Above the dock. With all of a phone's controls open there is no room there, so cover them.
        const room = window.innerHeight - height - 20, over = room < 280 && room < window.innerHeight - 20;
        popup.style.bottom = (over ? 8 : height + 8) + 'px';
        popup.style.maxHeight = (over ? Math.max(60, window.innerHeight - 20) : room) + 'px';
        const width = popup.getBoundingClientRect().width;
        const left = Math.min(shownOpener().getBoundingClientRect().left, window.innerWidth - width - 10);
        popup.style.left = Math.max(10, left) + 'px';
    }
    // A button inside Find or More goes away with its menu; what opened the menu stands in for it.
    function shownOpener() {
        const visible = node => node && node.getClientRects().length > 0;
        return [opener, anchor, $('.webrx-actual-freq', dock)].find(visible) || dock;
    }
    function closePopup(focus) {
        if (!popup) return;
        if (popup === refs.tunePopup) finishTune('');
        popup.hidden = true;
        opener.setAttribute('aria-expanded', 'false');
        if (focus) shownOpener().focus();
        popup = opener = anchor = null;
    }
    function openPopup(node, trigger) {
        if (popup === node) { closePopup(true); return; }
        const menu = popup && popup.contains(trigger) ? opener : null;
        closePopup(false);
        popup = node; opener = trigger; anchor = menu;
        popup.hidden = false;
        opener.setAttribute('aria-expanded', 'true');
        tick();
        positionPopup();
        const focus = $('input:not(:disabled), select:not(:disabled), button:not(:disabled)', popup);
        if (focus) focus.focus();
    }
    function popover(id, title, label) {
        const node = el('section', 'k2aam-dock-ui rd-popover');
        node.id = 'rd-popover-' + id;
        node.hidden = true;
        node.setAttribute('role', 'dialog');
        node.setAttribute('aria-label', title);
        const heading = el('div', 'rd-popover-heading');
        heading.append(el('strong', '', title), button('×', () => closePopup(true), 'rd-close'));
        $('button', heading).setAttribute('aria-label', 'Close ' + title);
        node.append(heading);
        panel.append(node);
        const trigger = button(label || title + ' ▴', () => openPopup(node, trigger));
        trigger.setAttribute('aria-haspopup', 'dialog');
        trigger.setAttribute('aria-controls', node.id);
        trigger.setAttribute('aria-expanded', 'false');
        return {node, trigger};
    }
    function group(parent, label) {
        const node = el('div', 'rd-group');
        if (label) node.append(el('span', 'rd-label', label));
        parent.append(node);
        return node;
    }
    function checkbox(parent, text, fn) {
        const label = el('label', 'rd-check');
        const input = el('input'); input.type = 'checkbox';
        label.append(input, document.createTextNode(text)); parent.append(label);
        on(input, 'change', () => safely(() => fn(input.checked)));
        return input;
    }
    function number(parent, title) {
        const label = el('label', 'rd-field', title);
        const input = el('input'); input.type = 'number'; input.step = '1';
        label.append(input); parent.append(label);
        return input;
    }
    function modes() {
        return typeof Modes !== 'undefined' && Modes.getModes ? Modes.getModes() : [];
    }
    function renderModes() {
        const available = modes();
        const term = refs.modeSearch.value.trim().toLowerCase();
        const signature = JSON.stringify([available.map(m => [m.modulation, m.name, m.type]), term]);
        if (signature === modeSignature) return;
        modeSignature = signature;
        refs.modeList.replaceChildren();
        let count = 0;
        [['analog', 'Primary modes'], ['digimode', 'Data decoders']].forEach(([type, title]) => {
            const items = available.filter(m => m.type === type &&
                (m.name + ' ' + m.modulation).toLowerCase().includes(term));
            if (!items.length) return;
            refs.modeList.append(el('div', 'rd-menu-label', title));
            const grid = el('div', 'rd-mode-grid');
            items.forEach(mode => {
                const item = el('button', 'rd-button rd-mode-item', mode.name);
                item.type = 'button'; item.dataset.mode = mode.modulation;
                // These short-lived list nodes do not need a global cleanup entry.
                item.addEventListener('click', () => safely(() => {
                    return manualControl(() => { UI.setModulation(mode.modulation); closePopup(true); tick(); });
                }));
                grid.append(item); count++;
            });
            refs.modeList.append(grid);
        });
        if (!count) refs.modeList.append(el('p', 'rd-note', available.length ?
            'No matching modes.' : 'Waiting for the receiver’s supported modes…'));
    }
    function buildMode(main) {
        const pop = popover('mode', 'Mode', 'Mode ▴');
        refs.modeTrigger = pop.trigger; main.append(pop.trigger);
        refs.modeSearch = el('input', 'rd-search');
        refs.modeSearch.type = 'search'; refs.modeSearch.placeholder = 'Find a mode…';
        refs.modeSearch.setAttribute('aria-label', 'Search modes');
        refs.modeList = el('div', 'rd-mode-list');
        pop.node.append(refs.modeSearch, refs.modeList);
        on(refs.modeSearch, 'input', renderModes);
        refs.underlyingRow = el('label', 'rd-field', 'Underlying mode');
        refs.underlying = el('select'); refs.underlyingRow.append(refs.underlying);
        pop.node.append(refs.underlyingRow);
        on(refs.underlying, 'change', () => safely(() => manualControl(() =>
            UI.setModulation(UI.getModulation(), refs.underlying.value))));
        refs.modePopup = pop.node;
    }
    function finishTune(error) {
        if (pendingTune) window.clearInterval(pendingTune.timer);
        pendingTune = null;
        if (refs.tuneSubmit) refs.tuneSubmit.disabled = false;
        if (refs.tuneCancel) refs.tuneCancel.hidden = true;
        if (refs.tuneFeedback) refs.tuneFeedback.textContent = error || '';
        if (refs.message) message(error || '');
    }
    function inCapture(value) {
        return typeof center_freq === 'number' && typeof bandwidth === 'number' &&
            bandwidth > 0 && Math.abs(value - center_freq) < bandwidth / 2;
    }
    function tuneFrequency(value) {
        checkLock();
        finishTune('');
        const activeSocket = typeof ws !== 'undefined' ? ws : null;
        if (!activeSocket || activeSocket.readyState !== 1)
            throw new Error('The receiver is disconnected. Reconnect and try again.');
        if (inCapture(value)) {
            UI.toggleScanner(false);
            if (UI.setFrequency(value, false) === false || Math.abs(UI.getFrequency() - value) > 1)
                throw new Error('The receiver could not tune there.');
            closePopup(true);
            return;
        }
        if (centerChangesAllowed === false)
            throw new Error('Enable Allow center frequency changes in the receiver settings to tune outside the current view.');
        const demodPanel = UI.getDemodulatorPanel();
        const request = {
            value, socket: activeSocket, acknowledged: false, deadline: Date.now() + 10000,
            profile: $('#openwebrx-sdr-profiles-listbox').value,
            mode: UI.getModulation(), underlying: UI.getUnderlying(), timer: null
        };
        UI.toggleScanner(false);
        pendingTune = request;
        refs.tuneSubmit.disabled = true;
        refs.tuneCancel.hidden = false;
        refs.tuneFeedback.textContent = 'Waiting for the receiver to tune…';
        request.timer = window.setInterval(() => {
            if (pendingTune !== request) return;
            try {
                if (!mounted) { finishTune(''); return; }
                if (typeof ws === 'undefined' || ws !== request.socket || request.socket.readyState !== 1)
                    throw new Error('The receiver disconnected before tuning completed.');
                if ($('#openwebrx-sdr-profiles-listbox').value !== request.profile) {
                    finishTune('Tuning stopped because the receiver or profile changed.'); return;
                }
                if (Date.now() > request.deadline)
                    throw new Error('The receiver did not retune. Check Allow center frequency changes, your magic key, and the SDR tuning range.');
                const currentPanel = UI.getDemodulatorPanel();
                // Native OWRX restarts the demodulator 50 ms after a center change.
                if (!request.acknowledged || !inCapture(value) || currentPanel.centerFreqTimeout ||
                    currentPanel.center_freq !== center_freq || !UI.getDemodulator()) return;
                UI.setModulation(request.mode, request.underlying);
                if (UI.setFrequency(value, false) === false || Math.abs(UI.getFrequency() - value) > 1)
                    throw new Error('The receiver moved, but could not set the listening frequency.');
                finishTune('');
                closePopup(true);
            } catch (error) { finishTune(error.message || String(error)); }
        }, 100);
        try {
            activeSocket.send(JSON.stringify({type: 'setfrequency', params: {
                frequency: value, key: demodPanel.getMagicKey()
            }}));
        } catch (error) { finishTune(error.message || String(error)); }
    }
    // The smallest change the frequency readout can show, in Hz.
    function shownStep() {
        const display = UI.getDemodulatorPanel().tuneableFrequencyDisplay;
        return display && Number.isInteger(display.precision) ? Math.pow(10, display.precision) : 1;
    }
    // One press of + or − beside the readout (or several steps, when swiping): the chosen step,
    // but never less than its last digit. A 1 Hz step moved the receiver without anything visible happening.
    function stepVisibly(steps) {
        checkLock();
        const shown = shownStep();
        if (tuning_step >= shown) return tuneBySteps(steps);
        const at = UI.getFrequency() / shown;
        UI.setFrequency((steps > 0 ? Math.floor(at) : Math.ceil(at)) * shown + steps * shown);
    }
    function nudge(direction) {
        // Large touch target beside the readout; hold to keep stepping.
        const node = el('button', 'rd-button rd-nudge', direction < 0 ? '−' : '+');
        node.type = 'button';
        node.setAttribute('aria-label', direction < 0 ? 'Tune down one step' : 'Tune up one step');
        let delay = null, repeat = null, held = false;
        const stop = () => { clearTimeout(delay); clearInterval(repeat); delay = repeat = null; };
        on(node, 'pointerdown', event => {
            if (event.button) return;
            stop(); held = false;
            delay = setTimeout(() => {
                held = true;
                const scan = window.owrxAleScanner;
                repeat = setInterval(() => {
                    if (scan && (scan.blocksManual ? scan.blocksManual() : scan.isRunning())) return stop();
                    try { stepVisibly(direction); } catch (error) { stop(); message(error.message || String(error)); }
                }, 110);
            }, 400);
        });
        ['pointerup', 'pointerleave', 'pointercancel', 'blur'].forEach(type => on(node, type, stop));
        listeners.push(stop);
        on(node, 'click', () => {
            if (held) { held = false; return; }
            safely(() => manualControl(() => stepVisibly(direction)));
        });
        on(node, 'pointerenter', () => {
            const hz = Math.max(tuning_step, shownStep());
            node.title = (direction < 0 ? 'Down ' : 'Up ') + (hz >= 1000 ? hz / 1000 + ' kHz' : hz + ' Hz') + '. Hold to keep going.';
        });
        on(node, 'contextmenu', event => event.preventDefault());
        return node;
    }
    function buildExpand(main) {
        // Phones start with frequency, mode and volume only; the rest is one tap away.
        let expanded = false;
        try { expanded = localStorage.getItem('k2aam_dock_expanded') === 'true'; } catch (error) { /* Optional preference. */ }
        const toggle = refs.expand = button('', () => {
            expanded = !expanded;
            try { localStorage.setItem('k2aam_dock_expanded', String(expanded)); } catch (error) { /* Optional preference. */ }
            apply(); closePopup(false); reserveSpace();
        }, 'rd-expand');
        function apply() {
            // the upright Console has room for everything that is not in Find or More
            dock.classList.toggle('rd-expanded', expanded || layout === 'console' && window.innerHeight > 500);
            toggle.textContent = expanded ? 'Less ▾' : 'Controls ▴';
            toggle.setAttribute('aria-expanded', String(expanded));
        }
        toggle.title = 'Show or hide the full set of receiver controls';
        apply(); main.append(toggle); on(window, 'resize', apply);
    }
    function buildHandle() {
        // Phones: a grab handle on top of the dock. Swipe it down (or tap it) to
        // leave only the frequency and meter, so the waterfall gets the screen.
        let minimized = false, startY = null, animation = null;
        try { minimized = localStorage.getItem('k2aam_dock_minimized') === 'true'; } catch (error) { /* Optional preference. */ }
        const handle = refs.handle = el('button', 'rd-handle');
        handle.type = 'button';
        const height = () => panel.getBoundingClientRect().height;
        function apply() {
            dock.classList.toggle('rd-min', minimized);
            handle.setAttribute('aria-expanded', String(!minimized));
            handle.setAttribute('aria-label', minimized ? 'Show receiver controls' : 'Hide receiver controls');
            handle.title = minimized ? 'Swipe up or tap to show the controls' : 'Swipe down or tap to hide the controls';
        }
        function set(next) {
            if (next === minimized) return;
            minimized = next;
            try { localStorage.setItem('k2aam_dock_minimized', String(minimized)); } catch (error) { /* Optional preference. */ }
            closePopup(false);
            if (animation) { animation.cancel(); animation = null; }
            const still = !panel.animate || (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
            const before = height();
            apply();
            const distance = Math.abs(height() - before);
            if (still || distance < 1) return reserveSpace();
            if (minimized) {
                // Slide the full dock down first, then drop the hidden rows.
                dock.classList.remove('rd-min');
                const slide = animation = panel.animate([{ transform: 'none' }, { transform: 'translateY(' + distance + 'px)' }], { duration: 180, easing: 'ease-in' });
                const done = () => { if (animation !== slide) return; animation = null; if (mounted) { apply(); reserveSpace(); } };
                slide.onfinish = done; slide.oncancel = done;
            } else {
                reserveSpace();
                const slide = animation = panel.animate([{ transform: 'translateY(' + distance + 'px)' }, { transform: 'none' }], { duration: 180, easing: 'ease-out' });
                slide.onfinish = slide.oncancel = () => { if (animation === slide) animation = null; };
            }
        }
        on(handle, 'pointerdown', event => { if (!event.button) { startY = event.clientY; try { handle.setPointerCapture(event.pointerId); } catch (error) { /* Not capturable. */ } } });
        on(handle, 'pointerup', event => {
            if (startY === null) return;
            const moved = event.clientY - startY; startY = null;
            if (Math.abs(moved) >= 16) { handle.dataset.swiped = '1'; set(moved > 0); }
        });
        on(handle, 'pointercancel', () => { startY = null; });
        on(handle, 'click', () => {
            // The click that ends a swipe has already been handled.
            if (handle.dataset.swiped) { delete handle.dataset.swiped; return; }
            set(!minimized);
        });
        listeners.push(() => { if (animation) animation.cancel(); });
        apply(); dock.prepend(handle);
    }
    // Tune to a frequency and mode, inside or outside the current view.
    function tuneTo(value, mode, underlying) {
        if (mode && mode !== UI.getModulation()) UI.setModulation(mode, underlying || undefined);
        return manualControl(() => tuneFrequency(value));
    }
    function shareLink() {
        const value = Math.round(UI.getFrequency());
        if (!value) throw new Error('Nothing is tuned yet.');
        const parts = ['tune=' + value, 'mode=' + encodeURIComponent(UI.getModulation())];
        if (UI.getUnderlying()) parts.push('under=' + encodeURIComponent(UI.getUnderlying()));
        // never include the magic key
        return window.location.origin + window.location.pathname + '#' + parts.join(',');
    }
    async function copyLink(trigger) {
        const link = shareLink();
        try { await navigator.clipboard.writeText(link); }
        catch (error) {
            // clipboard needs https or localhost; show the link to copy by hand
            window.prompt('Copy this link:', link); return;
        }
        const text = trigger.textContent; trigger.textContent = 'Link copied';
        window.setTimeout(() => { trigger.textContent = text; }, 1500);
    }
    function formatFrequency(value) {
        return value >= 1e6 ? (value / 1e6).toFixed(value % 1000 ? 4 : 3) + ' MHz' : (value / 1e3).toFixed(value % 1000 ? 2 : 0) + ' kHz';
    }
    function saveHistory() {
        try { localStorage.setItem('k2aam_dock_history', JSON.stringify(history)); } catch (e) { /* storage blocked */ }
    }
    // Called every tick: a frequency counts once it has stayed put for 2 s.
    function trackHistory() {
        if (pendingTune || typeof UI === 'undefined' || !UI.getDemodulator()) return;
        const value = Math.round(UI.getFrequency()), mode = UI.getModulation();
        if (!value) return;
        const key = value + '/' + mode;
        if (!historyCandidate || historyCandidate.key !== key) { historyCandidate = {key, value, mode, underlying: UI.getUnderlying()}; historyQuiet = 0; return; }
        if (++historyQuiet !== 4) return;
        const here = history[historyPos];
        if (here && Math.abs(here.value - value) < 500 && here.mode === mode) return;
        // a new frequency after going Back drops the entries ahead of it, like a browser
        history = history.slice(historyPos).filter(h => Math.abs(h.value - value) >= 500 || h.mode !== mode);
        history.unshift({value, mode, underlying: historyCandidate.underlying});
        history = history.slice(0, HISTORY_MAX); historyPos = 0;
        saveHistory(); renderHistory();
    }
    function goHistory(pos) {
        const entry = history[pos];
        if (!entry) return;
        historyPos = pos;
        historyCandidate = {key: entry.value + '/' + entry.mode, value: entry.value, mode: entry.mode, underlying: entry.underlying};
        historyQuiet = 5; // already in the list; don't add it again
        renderHistory();
        safely(() => tuneTo(entry.value, entry.mode, entry.underlying));
    }
    function renderHistory() {
        if (!refs.historyList) return;
        refs.historyBack.disabled = historyPos >= history.length - 1;
        refs.historyForward.disabled = historyPos <= 0;
        refs.historyList.replaceChildren(...history.map((h, i) => {
            const item = button(formatFrequency(h.value) + '  ' + (h.mode || '').toUpperCase(), () => goHistory(i), 'rd-history-item');
            if (i === historyPos) item.setAttribute('aria-current', 'true');
            return item;
        }));
        refs.historyEmpty.hidden = history.length > 0;
    }
    // Drag across the digits to tune, like turning a dial: slowly for single steps, faster for more.
    function swipeToTune(node) {
        const PIXELS = 7;
        let drag = null;
        on(node, 'pointerdown', event => { if (!event.button) { delete node.dataset.swiped; drag = {id: event.pointerId, from: event.clientX, x: event.clientX, at: event.timeStamp, sum: 0, moving: false, sent: 0}; } });
        on(node, 'pointermove', event => {
            if (!drag || event.pointerId !== drag.id) return;
            const dx = event.clientX - drag.x, dt = Math.max(1, event.timeStamp - drag.at);
            if (!drag.moving) {
                if (Math.abs(event.clientX - drag.from) < 8) return;
                drag.moving = true; try { node.setPointerCapture(drag.id); } catch (error) { /* Not capturable. */ }
            }
            const speed = Math.abs(dx) / dt;      // pixels per millisecond
            drag.sum += dx / PIXELS * (speed > 1.2 ? 10 : speed > .5 ? 3 : 1);
            drag.x = event.clientX; drag.at = event.timeStamp;
            const steps = Math.trunc(drag.sum);
            // the server hears of every change, so send at most some twenty a second
            if (!steps || event.timeStamp - drag.sent < 45) return;
            drag.sent = event.timeStamp; drag.sum -= steps;
            safely(() => manualControl(() => stepVisibly(steps)));
        });
        const end = event => {
            if (!drag || event.pointerId !== drag.id) return;
            const {moving, sum} = drag; drag = null;
            if (!moving) return;
            if (event.type === 'pointerup' && Math.trunc(sum)) safely(() => manualControl(() => stepVisibly(Math.trunc(sum))));
            // the click that ends a drag must not open the entry form
            node.dataset.swiped = '1'; setTimeout(() => { delete node.dataset.swiped; }, 350);
        };
        on(node, 'pointerup', end); on(node, 'pointercancel', end);
    }
    function buildTune(main) {
        const frequency = group(main);
        frequency.classList.add('rd-frequency');
        frequency.append(nudge(-1));
        move($('.frequencies-container', panel), frequency);
        refs.lock = button('', () => setLocked(!locked), 'rd-lock');
        refs.lock.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path class="rd-shackle" d="M7.5 11V7.5a4.5 4.5 0 0 1 9 0V11"/><rect x="5" y="11" width="14" height="10" rx="2"/></svg>';
        frequency.append(refs.lock, nudge(1));
        const pop = popover('tune', 'Tune frequency', 'Tune ▴');
        refs.tunePopup = pop.node;
        frequency.append(pop.trigger);
        const form = el('form', 'rd-tune-form');
        const input = el('input'); input.type = 'text'; input.inputMode = 'decimal';
        input.placeholder = '7.121 MHz'; input.setAttribute('aria-label', 'Frequency with units');
        const units = el('select'); units.setAttribute('aria-label', 'Frequency units');
        ['Hz','kHz','MHz'].forEach(unit => { const option = el('option', '', unit); option.value = unit; units.append(option); });
        units.value = 'MHz';
        const submit = el('button', 'rd-button rd-primary', 'Tune'); submit.type = 'submit';
        refs.tuneSubmit = submit;
        form.append(input, units, submit);
        pop.node.append(form, el('p', 'rd-note', 'Use Hz, kHz, or MHz. A value without units is MHz.'));
        pop.node.append(el('p', 'rd-note', 'Outside the current view, Tune moves the receiver for everyone using this SDR. Server tuning limits still apply.'));
        refs.tuneFeedback = el('p', 'rd-note'); refs.tuneFeedback.setAttribute('role', 'status');
        refs.tuneCancel = button('Stop waiting', () => finishTune('Stopped waiting for receiver tuning.'));
        refs.tuneCancel.hidden = true;
        pop.node.append(refs.tuneFeedback, refs.tuneCancel);
        const nav = group(pop.node); nav.classList.add('rd-history-nav');
        refs.historyBack = button('‹ Back', () => goHistory(historyPos + 1));
        refs.historyForward = button('Forward ›', () => goHistory(historyPos - 1));
        const share = button('Copy link', () => safely(() => copyLink(share)));
        share.title = 'Copy a link that opens this receiver on this frequency and mode';
        nav.append(refs.historyBack, refs.historyForward, share);
        pop.node.append(el('div', 'rd-menu-label', 'Recent'));
        refs.historyEmpty = el('p', 'rd-note', 'Frequencies you stay on for a couple of seconds show up here.');
        refs.historyList = el('div', 'rd-history');
        pop.node.append(refs.historyEmpty, refs.historyList);
        renderHistory();
        on(form, 'submit', async event => {
            event.preventDefault();
            if (pendingTune) return;
            try {
                const match = /^\s*(\d+(?:\.\d+)?)\s*(Hz|kHz|MHz)?\s*$/i.exec(input.value);
                if (!match) throw new Error('Enter a frequency such as 7.121 MHz.');
                const unit = (match[2] || units.value).toLowerCase();
                const value = Math.round(Number(match[1]) * {hz: 1, khz: 1e3, mhz: 1e6}[unit]);
                if (!Number.isSafeInteger(value) || value <= 0) throw new Error('Enter a positive frequency.');
                refs.tuneSubmit.disabled = true;
                await manualControl(() => tuneFrequency(value));
                if (!pendingTune) refs.tuneSubmit.disabled = false;
            } catch (error) { finishTune(error.message || String(error)); }
        });
        const readout = $('.webrx-actual-freq', frequency);
        const readoutAttributes = ['role','tabindex','title','aria-label'].map(name => [name,readout.getAttribute(name)]);
        listeners.push(() => readoutAttributes.forEach(([name,value]) => value === null ? readout.removeAttribute(name) : readout.setAttribute(name,value)));
        readout.setAttribute('role','button'); readout.tabIndex = 0;
        readout.title = 'Click to enter a frequency, or drag sideways to tune'; readout.setAttribute('aria-label','Enter frequency');
        swipeToTune(readout);
        const edit = () => { input.value = String(UI.getFrequency()/1e6); units.value = 'MHz'; openPopup(pop.node,pop.trigger); input.focus(); input.select(); };
        on(readout,'click',event => { event.preventDefault(); event.stopImmediatePropagation(); if (readout.dataset.swiped) { delete readout.dataset.swiped; return; } edit(); },true);
        on(readout,'keydown',event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); edit(); } });
        on($('#openwebrx-sdr-profiles-listbox'), 'change', () => {
            if (pendingTune) finishTune('Tuning stopped because the receiver or profile changed.');
        });
    }
    // Default band buttons. An operator can replace the list before loading the
    // plugin: window.k2aam_dock_config = { bands: [{label, frequency, mode, group}] }
    const defaultBands = [
        ['160m', 1900000, 'lsb', 'Amateur'], ['80m', 3750000, 'lsb', 'Amateur'], ['60m', 5358500, 'usb', 'Amateur'],
        ['40m', 7150000, 'lsb', 'Amateur'], ['30m', 10120000, 'cw', 'Amateur'], ['20m', 14200000, 'usb', 'Amateur'],
        ['17m', 18130000, 'usb', 'Amateur'], ['15m', 21300000, 'usb', 'Amateur'], ['12m', 24950000, 'usb', 'Amateur'],
        ['10m', 28400000, 'usb', 'Amateur'],
        ['MW', 1000000, 'am', 'Broadcast'], ['49m', 6100000, 'am', 'Broadcast'], ['41m', 7300000, 'am', 'Broadcast'],
        ['31m', 9700000, 'am', 'Broadcast'], ['25m', 11800000, 'am', 'Broadcast'], ['19m', 15400000, 'am', 'Broadcast'],
        ['16m', 17700000, 'am', 'Broadcast'],
        ['WWV 5', 5000000, 'am', 'Time'], ['WWV 10', 10000000, 'am', 'Time'], ['WWV 15', 15000000, 'am', 'Time']
    ].map(([label, frequency, mode, group]) => ({label, frequency, mode, group}));
    function bandList() {
        const configured = window.k2aam_dock_config && window.k2aam_dock_config.bands;
        if (!Array.isArray(configured)) return defaultBands;
        return configured.filter(band => band && typeof band.label === 'string' && band.label.length <= 16 &&
            Number.isSafeInteger(band.frequency) && band.frequency > 0).slice(0, 60)
            .map(band => ({label: band.label, frequency: band.frequency,
                mode: typeof band.mode === 'string' ? band.mode : '', group: typeof band.group === 'string' ? band.group : 'Bands'}));
    }
    function setMode(mode, underlying) {
        if (mode && (UI.getModulation() !== mode || underlying && UI.getUnderlying() !== underlying) && modes().some(item => item.modulation === mode))
            UI.setModulation(mode, underlying || undefined);
    }
    // Tune to {frequency, mode, underlying, low, high, step}; whatever is missing stays as it is.
    function applyPlace(place) {
        setMode(place.mode, place.underlying);
        if (UI.setFrequency(place.frequency, false) === false) throw new Error('The receiver could not tune there.');
        applyFilterAndStep(place);
    }
    function profileFor(band) {
        // A profile named for the band ("40m", "40 m SSB") is preferred over moving the SDR.
        const metres = /^(\d+)m$/i.exec(band.label);
        const pattern = metres ? new RegExp('(^|[^0-9.])' + metres[1] + '\\s*m(?![a-z0-9])', 'i') :
            new RegExp('(^|[^a-z0-9])' + band.label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(?![a-z0-9])', 'i');
        return all('option', $('#openwebrx-sdr-profiles-listbox')).find(option => pattern.test(option.textContent));
    }
    function finishBand(error) {
        pendingBand = null;
        if (error) message(error);
    }
    // Tune somewhere that may need another profile. `profile` is the listbox value to use then.
    function goPlace(place, label, profile) {
        checkLock();
        finishBand('');
        if (inCapture(place.frequency)) {
            UI.toggleScanner(false); applyPlace(place);
            closePopup(true); return;
        }
        const listbox = $('#openwebrx-sdr-profiles-listbox');
        if (profile && profile !== listbox.value && all('option', listbox).some(option => option.value === profile)) {
            UI.toggleScanner(false);
            pendingBand = {place, label, profile, deadline: Date.now() + 10000};
            listbox.value = profile;
            listbox.dispatchEvent(new Event('change', {bubbles: true}));
            closePopup(true); return;
        }
        // No profile for it: ask the server to move the SDR.
        setMode(place.mode, place.underlying);
        tuneFrequency(place.frequency);
    }
    function goBand(band) {
        const option = profileFor(band), usual = {frequency: band.frequency, mode: band.mode};
        const last = rememberedBand(band);
        const place = last || usual;
        // the last frequency there may lie outside the profile that holds the band's usual one
        if (last && !inCapture(last.frequency) && inCapture(band.frequency)) return goPlace(usual, band.label);
        goPlace(Object.assign({usual}, place), band.label, option && option.value);
    }
    function settleBand() {
        if (!pendingBand) return;
        const listbox = $('#openwebrx-sdr-profiles-listbox');
        if (listbox.value !== pendingBand.profile) return finishBand('');
        if (Date.now() > pendingBand.deadline) return finishBand('The ' + pendingBand.label + ' profile did not start. Check the receiver.');
        if (!receiverReady()) return;
        let place = pendingBand.place;
        if (!inCapture(place.frequency)) { place = place.usual; if (!place || !inCapture(place.frequency)) return; }
        pendingBand = null;
        safely(() => applyPlace(place));
    }

    // ---- remembering each band ------------------------------------------------------------------
    // Kept in this browser: the last frequency, mode, filter and step per profile and per band, and
    // the step last chosen for each mode, for profiles not visited before.
    const memoryStore = () => {
        const m = readStore('k2aam_dock_memory', {}), o = v => v && typeof v === 'object' ? v : {};
        return {on: m.on !== false, profiles: o(m.profiles), bands: o(m.bands), steps: o(m.steps)};
    };
    memory = memoryStore();
    const profileKey = () => typeof currentprofile !== 'undefined' && currentprofile && currentprofile.profile_id ? currentprofile.toString() : '';
    function bandRange(value) {
        const list = typeof bandplan !== 'undefined' && bandplan && Array.isArray(bandplan.bands) ? bandplan.bands : [];
        // the narrowest entry that holds it: some plans have wide regions around the bands
        const hit = list.filter(b => value >= b.low_bound && value <= b.high_bound).sort((a, b) => (a.high_bound - a.low_bound) - (b.high_bound - b.low_bound))[0];
        return hit ? {key: hit.low_bound + '-' + hit.high_bound, low: hit.low_bound, high: hit.high_bound} : null;
    }
    // Where the listener last was on a band. Pressing the button while already there gives the usual spot.
    function rememberedBand(band) {
        const range = memory.on && bandRange(band.frequency), now = UI.getFrequency();
        if (!range || now >= range.low && now <= range.high) return null;
        const place = memory.bands[range.key];
        return place && place.frequency >= range.low && place.frequency <= range.high ? place : null;
    }
    function setStep(step) {
        const box = $('#openwebrx-tuning-step-listbox');
        if (!box || !step || !all('option', box).some(option => Number(option.value) === step) || Number(box.value) === step) return;
        box.value = String(step); tuning_step_changed();
    }
    function applyFilterAndStep(place) {
        setStep(place.step);
        const d = UI.getDemodulator();
        // CW and decoders tie their filter to the tone or the signal
        if (d && Number.isFinite(place.low) && place.low < place.high && d.get_modulation() !== 'cw' && !d.get_secondary_demod() &&
            place.mode === UI.getModulation() && (d.low_cut !== place.low || d.high_cut !== place.high)) d.setBandpass({low_cut: place.low, high_cut: place.high});
    }
    function herePlace() {
        const d = UI.getDemodulator();
        return {frequency: Math.round(UI.getFrequency()), mode: UI.getModulation(), underlying: UI.getUnderlying() || undefined,
            low: d.low_cut, high: d.high_cut, step: tuning_step};
    }
    const scanning = () => { const ale = window.owrxAleScanner;
        return !!(ale && ale.isRunning() || typeof scanner !== 'undefined' && scanner && typeof scanner.isRunning === 'function' && scanner.isRunning()); };
    // Every tick: a place counts once it has stayed put for 2 s, and only if the listener chose it.
    function trackMemory() {
        if (!memory.on || restoring || pendingBand || pendingTune || !profileKey() || scanning() || !UI.getDemodulator()) { memorySeen = ''; return; }
        const place = herePlace(), sign = profileKey() + JSON.stringify(place);
        if (!memoryArrival) memoryArrival = sign;
        if (sign !== memorySeen) { memorySeen = sign; memoryQuiet = 0; return; }
        if (++memoryQuiet !== 4 || sign === memoryArrival || !place.frequency) return;
        place.at = Date.now();
        memory.profiles[profileKey()] = place;
        const range = bandRange(place.frequency); if (range) memory.bands[range.key] = place;
        const keys = Object.keys(memory.profiles);
        if (keys.length > 150) keys.sort((a, b) => memory.profiles[a].at - memory.profiles[b].at).slice(0, keys.length - 150).forEach(k => delete memory.profiles[k]);
        writeStore('k2aam_dock_memory', memory);
    }
    // A profile has just started. Its own start settings are in place once the demodulator is back.
    function startRestore(stepOnly) {
        if (restoring) clearInterval(restoring.timer);
        // decided now: a band button or favorite that caused this change may be done before we are
        const job = restoring = {deadline: Date.now() + 10000, stepOnly: stepOnly || !!pendingBand || !!pendingTune, timer: null};
        memoryArrival = memorySeen = '';
        job.timer = setInterval(() => {
            if (restoring !== job) return clearInterval(job.timer);
            if (mounted && Date.now() < job.deadline && !receiverReady()) return;
            clearInterval(job.timer); restoring = null;
            if (!mounted || !receiverReady() || !memory.on) return;
            const place = memory.profiles[profileKey()];
            const busy = job.stepOnly || pendingBand || pendingTune || scanning();
            lockBypass++;
            try {
                if (place && !busy && inCapture(place.frequency)) applyPlace(place);
                else setStep(place && place.step || memory.steps[UI.getModulation()]);
            } catch (error) { /* the profile's own start settings remain */ } finally { lockBypass--; }
        }, 100);
    }

    // ---- favorites --------------------------------------------------------------------------------
    const samePlace = (f, frequency, mode) => Math.abs(f.frequency - frequency) < 50 && f.mode === mode;
    function saveFavorites() { writeStore('k2aam_dock_favorites', favorites); renderFavorites(); renderPins(); if (refs.bookmarkList) { refs.bookmarkList.dataset.signature = ''; renderBookmarks(); } }
    function toggleFavorite(place) {
        const at = favorites.findIndex(f => samePlace(f, place.frequency, place.mode));
        if (at >= 0) favorites.splice(at, 1);
        else {
            if (favorites.length >= FAVORITES_MAX) throw new Error('There is room for ' + FAVORITES_MAX + ' favorites. Remove one first.');
            favorites.push(place);
        }
        saveFavorites();
    }
    function pinHere() {
        const here = herePlace(), near = bookmarkList().find(b => Math.abs(b.frequency - here.frequency) < 50 && !(/spots$/.test(b.source || '')));
        toggleFavorite({name: near ? near.name : formatFrequency(here.frequency), frequency: here.frequency, mode: here.mode, underlying: here.underlying, profile: profileKey()});
    }
    function goFavorite(f) { goPlace({frequency: f.frequency, mode: f.mode, underlying: f.underlying}, f.name, f.profile); }
    function renderFavorites() {
        if (!refs.favorites) return;
        refs.favorites.hidden = !favorites.length;
        refs.favorites.replaceChildren(...favorites.map(f => {
            // names can come from bookmarks other people made: text only
            const chip = el('button', 'rd-button rd-favorite', f.name); chip.type = 'button';
            chip.title = f.name + ' · ' + formatFrequency(f.frequency) + ' ' + String(f.mode || '').toUpperCase();
            chip.addEventListener('click', () => safely(() => manualControl(() => goFavorite(f))));
            return chip;
        }));
        markFavorite(); reserveSpace();
    }
    function markFavorite() {
        if (!refs.favorites || refs.favorites.hidden) return;
        const frequency = UI.getFrequency(), mode = UI.getModulation();
        Array.from(refs.favorites.children).forEach((chip, i) => chip.setAttribute('aria-pressed', String(!!favorites[i] && samePlace(favorites[i], frequency, mode))));
    }
    function renderPins() {
        if (!refs.pins) return;
        refs.pins.replaceChildren(...favorites.map((f, i) => {
            const row = el('div', 'rd-pin'), name = el('input'), remove = el('button', 'rd-button', '×');
            name.type = 'text'; name.maxLength = 24; name.value = f.name; name.setAttribute('aria-label', 'Name of favorite ' + (i + 1));
            name.addEventListener('change', () => { f.name = name.value.trim() || formatFrequency(f.frequency); writeStore('k2aam_dock_favorites', favorites); name.value = f.name; renderFavorites(); });
            remove.type = 'button'; remove.setAttribute('aria-label', 'Remove ' + f.name); remove.addEventListener('click', () => { favorites.splice(i, 1); saveFavorites(); });
            row.append(name, el('span', 'rd-bookmark-freq', (f.frequency / 1e3).toFixed(1)), remove); return row;
        }));
        refs.pinsLabel.hidden = !favorites.length;
    }
    // Desktop: in the status line, which has room. Phones: a row of their own that scrolls sideways.
    // Record is in the strip where there is a place for it, else in More.
    function placeRecord() {
        const small = window.matchMedia('(max-width: 620px), (max-height: 500px)').matches;
        if (small && refs.record.parentNode === refs.toolbar) refs.actions.prepend(refs.record);
        else if (!small && refs.record.parentNode !== refs.toolbar) refs.toolbar.append(refs.record);
    }
    // Phones have no room for the antenna buttons in the strip.
    function placeAntennas() {
        const small = window.matchMedia('(max-width: 620px), (max-height: 500px)').matches;
        if (small && refs.antennas.parentNode !== refs.more) refs.moreMenu.after(refs.antennas);
        else if (!small && refs.antennas.parentNode === refs.more) $('.rd-main', dock).append(refs.antennas);
    }
    function placeFavorites() {
        if (!refs.favorites) return;
        const phone = window.matchMedia('(max-width: 620px)').matches, home = phone ? $('.rd-main', dock) : $('.rd-footer', dock);
        if (refs.favorites.parentNode === home) return;
        if (phone) home.append(refs.favorites); else home.insertBefore(refs.favorites, refs.night);
    }

    // ---- lock ---------------------------------------------------------------------------------------
    const LOCKED = 'Tuning is locked. Press the lock beside the frequency to change it.';
    const isLocked = () => locked && !lockBypass;
    function showLocked() {
        if (!refs.lock) return;
        message(LOCKED);
        refs.lock.classList.remove('rd-lock-hit'); void refs.lock.offsetWidth; refs.lock.classList.add('rd-lock-hit');
        clearTimeout(lockTimer); lockTimer = setTimeout(() => { if (mounted && refs.message.textContent === LOCKED) message(''); }, 2500);
    }
    function checkLock() { if (isLocked()) { showLocked(); throw new Error(LOCKED); } }
    function setLocked(on) {
        locked = on;
        refs.lock.setAttribute('aria-pressed', String(on));
        refs.lock.title = on ? 'Tuning is locked. Press to unlock.' : 'Lock the frequency against stray taps';
        refs.lock.setAttribute('aria-label', on ? 'Unlock tuning' : 'Lock tuning');
        dock.classList.toggle('rd-locked', on);
        if (!on && refs.message.textContent === LOCKED) message('');
    }
    function guard(object, name, make) {
        const original = object && object[name];
        if (typeof original !== 'function') return;
        const own = Object.prototype.hasOwnProperty.call(object, name), wrapped = make(original);
        object[name] = wrapped;
        listeners.push(() => { if (object[name] === wrapped) { if (own) object[name] = original; else delete object[name]; } });
    }
    function installLock() {
        const refuse = result => original => function () { if (isLocked() && !scanning()) { showLocked(); return result; } return original.apply(this, arguments); };
        guard(UI, 'setFrequency', refuse(false)); guard(UI, 'tuneBookmark', refuse(false));
        // these put the same CW frequency back after a filter change
        ['saveBandpass', 'resetAllBandpasses'].forEach(name => guard(UI, name, original => function () { lockBypass++; try { return original.apply(this, arguments); } finally { lockBypass--; } }));
        const nr = Plugins.k2aam_nr;
        if (nr) guard(nr, 'zeroBeat', original => function () { if (isLocked()) { showLocked(); return Promise.resolve({ok: false, reason: 'tuning is locked'}); } return original.apply(this, arguments); });
        // dragging the passband on the scale and the wheel over the digits go straight to the demodulator
        ['mousedown', 'touchstart', 'touchmove', 'wheel'].forEach(type => on(document, type, event => {
            if (!isLocked() || !event.target.closest) return;
            if (!event.target.closest(type === 'wheel' ? '.webrx-actual-freq' : '#openwebrx-scale-canvas')) return;
            event.stopImmediatePropagation(); if (event.cancelable) event.preventDefault();
            if (type !== 'touchmove') showLocked();
        }, {capture: true, passive: false}));
    }

    // ---- night ----------------------------------------------------------------------------------------
    // A sheet over the page that lets through red and a little green, and a palette that survives it.
    function applyNight() {
        let sheet = $('#k2aam-night');
        if (night && !sheet) { sheet = el('div'); sheet.id = 'k2aam-night'; sheet.setAttribute('aria-hidden', 'true'); document.body.append(sheet); }
        if (!night && sheet) sheet.remove();
        if (refs.night) refs.night.setAttribute('aria-pressed', String(night));
        if (typeof Waterfall === 'undefined' || typeof Waterfall.setTheme !== 'function') return;
        if (night) {
            if (nightColors && Waterfall.colors === nightColors) return;
            Waterfall.setTheme([0x000000, 0x2a0a00, 0x7a2400, 0xe06a10, 0xffd890]); nightColors = Waterfall.colors;
        } else if (nightColors) {
            nightColors = null;
            if (UI.wfThemes && UI.wfThemes[UI.wfTheme]) Waterfall.setTheme(UI.wfThemes[UI.wfTheme]);
        }
    }
    function buildBands(toolbar) {
        const pop = layout === 'console' ? popover('bands', 'Find', 'Find ▴') : popover('bands', 'Bands', 'Bands ▴'); toolbar.append(pop.trigger);
        if (layout === 'console') { refs.findMenu = el('div', 'rd-menu'); pop.node.append(refs.findMenu); }
        const groups = new Map();
        bandList().forEach(band => { if (!groups.has(band.group)) groups.set(band.group, []); groups.get(band.group).push(band); });
        groups.forEach((items, title) => {
            pop.node.append(el('div', 'rd-menu-label', title));
            const grid = el('div', 'rd-mode-grid rd-band-grid');
            items.forEach(band => {
                const item = button(band.label, () => safely(() => manualControl(() => goBand(band))), 'rd-band');
                item.title = (band.frequency / 1e6).toFixed(3) + ' MHz' + (band.mode ? ' · ' + band.mode.toUpperCase() : '');
                item.dataset.frequency = String(band.frequency);
                grid.append(item);
            });
            pop.node.append(grid);
        });
        pop.node.append(el('p', 'rd-note', 'A band outside the current view switches to a profile named for it, or asks the receiver to retune. Either way it changes the SDR for everyone listening.'));
        refs.remember = checkbox(pop.node, 'Return to where I last was on each band', value => { memory.on = value; writeStore('k2aam_dock_memory', memory); });
        refs.remember.checked = memory.on;
        pop.node.append(el('p', 'rd-note', 'Frequency, mode, filter and step, in this browser. Press a band again for its usual frequency.'));
        refs.bandsPopup = pop.node;
        if (layout === 'console') {
            // the same buttons in the strip, where a large screen has room for them
            refs.stripBands = el('div', 'rd-strip-bands'); refs.stripBands.setAttribute('role', 'group'); refs.stripBands.setAttribute('aria-label', 'Bands');
            groups.forEach((items, title) => items.forEach(band => {
                const item = button(band.label, () => safely(() => manualControl(() => goBand(band))), 'rd-strip-band');
                item.title = title + ', ' + (band.frequency / 1e6).toFixed(3) + ' MHz'; item.dataset.group = title; item.dataset.frequency = String(band.frequency);
                refs.stripBands.append(item);
            }));
            const show = checkbox(pop.node, 'Band buttons in the strip on large screens', value => { writeStore('k2aam_dock_strip_bands', value); refs.stripBands.hidden = !value; fitStripBands(); });
            show.checked = readStore('k2aam_dock_strip_bands', true) !== false; refs.stripBands.hidden = !show.checked;
            toolbar.append(refs.stripBands);
        }
    }
    // One row for each group if they all fit, else in order over three rows, as many as fit.
    function fitStripBands() {
        const box = refs.stripBands;
        if (!box || box.hidden || getComputedStyle(box).display === 'none') return;
        const items = Array.from(box.children), names = Array.from(new Set(items.map(item => item.dataset.group)));
        const room = dock.getBoundingClientRect().right - 18 - box.getBoundingClientRect().left;
        const longest = Math.max(...names.map(name => items.filter(item => item.dataset.group === name).length));
        const most = Math.floor((room + 4) / 58), rows = names.length <= 3 && longest <= most;
        const columns = Math.max(1, rows ? longest : Math.min(most, Math.ceil(items.length / 3)));
        const width = Math.min(76, Math.floor((room + 4) / columns) - 4), seen = {};
        const signature = [columns, width, rows].join();
        if (box.dataset.fit === signature) return;
        box.dataset.fit = signature;
        box.style.gridTemplateColumns = 'repeat(' + columns + ', ' + width + 'px)';
        items.forEach((item, i) => {
            const at = seen[item.dataset.group] = (seen[item.dataset.group] || 0) + 1;
            item.hidden = room < 170 || !rows && i >= columns * 3;
            item.style.gridArea = rows ? (names.indexOf(item.dataset.group) + 1) + ' / ' + at : '';
        });
    }
    // The band the listener is on, for the buttons in the strip.
    function markStripBands() {
        const box = refs.stripBands;
        if (!box || box.hidden) return;
        const now = UI.getFrequency(), range = bandRange(now);
        Array.from(box.children).forEach(item => {
            const f = Number(item.dataset.frequency);
            const on = item.dataset.group === 'Time' ? Math.abs(now - f) < 1000 : !!range && f >= range.low && f <= range.high;
            item.setAttribute('aria-pressed', String(on));
        });
    }
    function bookmarkList() {
        const store = typeof bookmarks !== 'undefined' && bookmarks && bookmarks.bookmarks;
        if (!store || typeof store !== 'object') return [];
        const seen = new Set();
        return Object.values(store).reduce((list, items) => list.concat(Array.isArray(items) ? items : []), [])
            .filter(item => item && typeof item.name === 'string' && Number.isFinite(item.frequency) && item.frequency > 0)
            .filter(item => { const key = item.frequency + '|' + item.name; if (seen.has(key)) return false; seen.add(key); return true; })
            .sort((a, b) => a.frequency - b.frequency);
    }
    function renderBookmarks() {
        const term = refs.bookmarkSearch.value.trim().toLowerCase();
        const items = bookmarkList().filter(item => (item.name + ' ' + (item.frequency / 1e3).toFixed(1)).toLowerCase().includes(term));
        const signature = JSON.stringify([term, items.map(item => [item.name, item.frequency, item.modulation])]);
        const profile = profileKey();
        if (signature === refs.bookmarkList.dataset.signature) return;
        refs.bookmarkList.dataset.signature = signature;
        refs.bookmarkList.replaceChildren();
        items.slice(0, 200).forEach(item => {
            const row = el('button', 'rd-button rd-bookmark'); row.type = 'button';
            // Bookmark names can come from other users; text only.
            row.append(el('span', 'rd-bookmark-freq', (item.frequency / 1e3).toFixed(1)), el('span', 'rd-bookmark-name', item.name));
            if (item.modulation) row.append(el('span', 'rd-bookmark-mode', String(item.modulation).toUpperCase()));
            row.addEventListener('click', () => safely(() => manualControl(() => {
                checkLock();
                UI.toggleScanner(false);
                // Not UI.tuneBookmark: it renders the bookmark name as HTML.
                if (item.modulation) UI.setModulation(item.modulation, item.underlying);
                if (UI.setFrequency(item.frequency, false) === false) throw new Error('The receiver could not tune to that bookmark.');
                closePopup(true); tick();
            })));
            const line = el('div', 'rd-bookmark-line'), star = el('button', 'rd-button rd-star', '★'), pinned = favorites.some(f => samePlace(f, item.frequency, item.modulation));
            star.type = 'button'; star.setAttribute('aria-pressed', String(pinned)); star.setAttribute('aria-label', (pinned ? 'Remove from favorites: ' : 'Add to favorites: ') + item.name);
            star.title = pinned ? 'Remove from favorites' : 'Add to favorites';
            star.addEventListener('click', () => safely(() => toggleFavorite({name: item.name.slice(0, 24), frequency: Math.round(item.frequency), mode: item.modulation, underlying: item.underlying, profile})));
            line.append(row, star); refs.bookmarkList.append(line);
        });
        if (!items.length) refs.bookmarkList.append(el('p', 'rd-note', term ? 'No matching bookmarks.' : 'No bookmarks in this profile.'));
        else if (items.length > 200) refs.bookmarkList.append(el('p', 'rd-note', 'Showing the first 200. Search to narrow the list.'));
    }
    function buildBookmarks(toolbar) {
        const pop = popover('bookmarks', 'Bookmarks', 'Bookmarks ▴'); toolbar.append(pop.trigger);
        refs.bookmarkSearch = el('input', 'rd-search');
        refs.bookmarkSearch.type = 'search'; refs.bookmarkSearch.placeholder = 'Find a bookmark…';
        refs.bookmarkSearch.setAttribute('aria-label', 'Search bookmarks');
        refs.bookmarkList = el('div', 'rd-bookmark-list');
        // Opens OpenWebRX+'s own bookmark dialog, pre-filled with the current frequency and mode.
        refs.bookmarkAdd = button('Add bookmark here…', () => safely(() => {
            if (typeof bookmarks === 'undefined' || !bookmarks || typeof bookmarks.showEditDialog !== 'function')
                throw new Error('Bookmarks are not available on this receiver.');
            closePopup(false);
            bookmarks.showEditDialog();
        }), 'rd-primary rd-bookmark-add');
        refs.bookmarkAdd.title = 'Save the current frequency and mode as a bookmark in this browser';
        refs.pinHere = button('★ Favorite this frequency', () => safely(pinHere), 'rd-bookmark-add');
        refs.pinHere.title = 'Keep a button for it on the main screen. Up to ' + FAVORITES_MAX + '.';
        refs.pinsLabel = el('div', 'rd-menu-label', 'Favorites'); refs.pins = el('div', 'rd-pins');
        pop.node.append(refs.bookmarkAdd, refs.pinHere, refs.pinsLabel, refs.pins, refs.bookmarkSearch, refs.bookmarkList);
        renderPins();
        on(refs.bookmarkSearch, 'input', renderBookmarks);
        refs.bookmarksPopup = pop.node;
    }
    function buildWaterfall(toolbar) {
        const pop = popover('waterfall', 'Waterfall'); toolbar.append(pop.trigger);
        refs.waterfallPopup = pop.node;
        native('#openwebrx-wf-themes-listbox', pop.node, 'Palette');
        refs.wfMin = native('#openwebrx-waterfall-color-min', pop.node, 'Minimum level');
        refs.wfMax = native('#openwebrx-waterfall-color-max', pop.node, 'Maximum level');
        refs.wfReadout = el('div', 'rd-note'); pop.node.append(refs.wfReadout);
        const actions = group(pop.node);
        actions.append(button('Auto once', () => safely(() => Waterfall.setAutoRange())),
            button('Reset levels', () => safely(() => Waterfall.setDefaultRange())));
        refs.wfAuto = checkbox(pop.node, 'Continuous auto levels', value => Waterfall.toggleContinuousRange(value));
        refs.spectrum = checkbox(pop.node, 'Show spectrum', value => UI.toggleSpectrum(value));
        const zoom = refs.wfZoom = group(pop.node, 'Zoom');
        zoom.append(button('−', () => zoomOutOneStep()), button('+', () => zoomInOneStep()),
            button('Full band', () => zoomOutTotal()));
    }
    function buildBandpass(toolbar) {
        const pop = popover('bandpass', 'Receive bandpass', 'Bandpass ▴'); toolbar.append(pop.trigger); refs.bandpassTrigger = pop.trigger;
        refs.bpLow = number(pop.node, 'Low cut (Hz)');
        refs.bpHigh = number(pop.node, 'High cut (Hz)');
        on(pop.trigger, 'click', () => {
            const d = UI.getDemodulator();
            if (d) { refs.bpLow.value = d.low_cut; refs.bpHigh.value = d.high_cut; }
        });
        pop.node.append(button('Apply', () => safely(() => {
            const d = UI.getDemodulator(), low = Number(refs.bpLow.value), high = Number(refs.bpHigh.value);
            if (!d || !Number.isFinite(low) || !Number.isFinite(high) || low >= high)
                throw new Error('Low cut must be below high cut.');
            if (Math.abs(low) > 100000 || Math.abs(high) > 100000)
                throw new Error('Cutoff must be between −100000 and 100000 Hz.');
            d.setBandpass({low_cut: low, high_cut: high}); closePopup(true);
        }), 'rd-primary'));
    }
    // Propagation panel from the optional k2aam_prop plugin, which may finish
    // loading after the dock mounts; adoptPlugins() retries until it is there.
    // The Console keeps what is used now and then in two menus, Find and More.
    function toMenu(menu, trigger, name) {
        if (!menu) { refs.toolbar.append(trigger); return; }
        trigger.textContent = name; menu.append(trigger);
    }
    function buildProp() {
        const prop = Plugins.k2aam_prop;
        if (refs.prop || !refs.toolbar || !prop || !prop._script_loaded || typeof prop.create !== 'function') return;
        const pop = popover('prop', 'Propagation', 'Prop ▴');
        pop.node.classList.add('kp-popover');
        refs.prop = prop.create({
            tune: (f, mode) => Promise.resolve(manualControl(() => prop.tune(f, mode))),
            message: text => message(text),
            visible: () => popup === pop.node
        });
        pop.node.append(refs.prop.node);
        on(pop.trigger, 'click', () => { if (popup === pop.node) refs.prop.show(); });
        toMenu(refs.findMenu, pop.trigger, 'Propagation');
    }
    // DX spots list from the optional k2aam_spots plugin.
    function buildSpots() {
        const spots = Plugins.k2aam_spots;
        if (refs.spots || !refs.toolbar || !spots || !spots._script_loaded || typeof spots.create !== 'function') return;
        const pop = popover('spots', 'Spots: DX, POTA, SOTA', 'Spots ▴');
        pop.node.classList.add('ks-popover');
        refs.spots = spots.create({ tune: (hz, mode) => safely(() => tuneTo(hz, mode)) });
        pop.node.append(refs.spots.node);
        on(pop.trigger, 'click', () => { if (popup === pop.node) refs.spots.show(); });
        toMenu(refs.findMenu, pop.trigger, 'Spots');
    }
    // EQ panel from k2aam_nr, adopted the same way as the propagation panel.
    function buildAudio() {
        const nr = Plugins.k2aam_nr;
        if (refs.audio || !refs.toolbar || !nr || !nr._script_loaded || typeof nr.createAudioPanel !== 'function') return;
        const pop = popover('audio', 'Audio', 'Audio ▴');
        refs.audio = nr.createAudioPanel();
        pop.node.append(refs.audio.node);
        refs.toolbar.append(pop.trigger);
    }
    // Noise options from k2aam_nr. It fills the pop-up and labels the button
    // with what is on; without AudioWorklet it has no buttons and neither do we.
    function buildNoise() {
        const nr = Plugins.k2aam_nr, home = $('.rd-nr', dock);
        if (refs.noise || !home || !nr || typeof nr.summary !== 'function' || !$('.k2aam-nr-buttons', home)) return;
        const pop = popover('noise', 'Noise reduction', 'NR options ▴');
        refs.noise = el('div', 'k2aam-nr-options'); pop.node.append(refs.noise);
        pop.trigger.classList.add('k2aam-nr-menu'); home.append(pop.trigger);
        nr.apply();
    }
    // AGC and RF gain from k2aam_gain; hidden where the server has neither.
    function buildGain() {
        const gain = Plugins.k2aam_gain;
        if (refs.gain || !refs.toolbar || !gain || !gain._started) return;
        const pop = popover('gain', 'Gain', 'Gain ▴');
        refs.gain = gain.createPanel(); pop.node.append(refs.gain.node);
        refs.gainStop = gain.onChange(() => {
            pop.trigger.hidden = !gain.available();
            if (refs.gainInline) refs.gainInline.node.hidden = pop.trigger.hidden;
            pop.trigger.textContent = gain.summary() + ' ▴';
            if (popup !== pop.node) return;
            if (pop.trigger.hidden) closePopup(); else positionPopup();     // it can have grown
        });
        refs.toolbar.append(pop.trigger);
        if (layout === 'console') {
            // on wide screens the same controls sit in the strip; the button is for the rest
            refs.gainInline = gain.createPanel(); refs.gainInline.node.classList.add('kg-inline');
            refs.toolbar.append(refs.gainInline.node);
        }
    }
    // Averaging, peak hold and S-meter calibration from k2aam_scope.
    function buildScope() {
        const scope = Plugins.k2aam_scope;
        if (refs.scope || !refs.wfZoom || !scope || !scope._started) return;
        const waterfall = scope.createWaterfallPanel(), meter = scope.createMeterPanel();
        refs.scope = [waterfall, meter];
        refs.wfZoom.before(waterfall.node);
        const pop = popover('meter', 'S-meter'); pop.trigger.remove(); pop.node.append(meter.node);
        const open = () => openPopup(pop.node, refs.meter);
        refs.meter.title = 'Signal strength. Click to calibrate S-units.';
        refs.meter.classList.add('rd-meter-button');
        refs.meter.tabIndex = 0; refs.meter.setAttribute('role', 'button'); refs.meter.setAttribute('aria-label', 'S-meter calibration');
        refs.meter.setAttribute('aria-haspopup', 'dialog'); refs.meter.setAttribute('aria-controls', pop.node.id);
        on(refs.meter, 'click', open);
        on(refs.meter, 'keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open(); } });
    }
    function buildMore(toolbar) {
        const pop = popover('more', 'More controls'); toolbar.append(pop.trigger); refs.more = pop.node; refs.moreTrigger = pop.trigger;
        const actions = group(pop.node);
        actions.append(button('Zoom −', () => zoomOutOneStep()), button('Zoom +', () => zoomInOneStep()));
        native('#openwebrx-panel-plugins', pop.node, 'Plugins');
        const settings = $('#openwebrx-section-settings', panel);
        if (settings) {
            const content = move(settings.nextElementSibling, pop.node);
            content.classList.add('rd-settings-native');
        }
        // The header's page links (Map, Files, Help, Settings); on phones held sideways the header is hidden.
        const links = all('.webrx-top-container .openwebrx-main-buttons a.button[href]');
        if (links.length) {
            const row = group(pop.node, 'Pages'); row.classList.add('rd-header-links');
            links.forEach(a => {
                const link = el('a', 'rd-button', a.textContent.trim());
                link.href = a.href; link.target = a.target || '_blank'; link.rel = 'noopener';
                row.append(link);
            });
        }
        pop.node.append(button('Use stock controls', () => plugin.destroy(true)));
    }
    function decoderActive(node) {
        // Native visibility remains meaningful when the parent tray or its IF
        // view is collapsed. Layout visibility must not stop a decoder's data.
        return node.isConnected && node.style.display !== 'none' && !node.hidden && !node.classList.contains('disabled');
    }
    function settleDecoderPanels() {
        decoderNodes.forEach(node => {
            // Docked panels do not use the floating UI's 3-D animation. Finish
            // its state change explicitly: transitionend cannot run while the
            // tray is collapsed or an animation has been disabled by CSS.
            if (node.movement === 'collapse') node.style.display = 'none';
            if (node.movement === 'collapse' || node.movement === 'expand') delete node.movement;
        });
    }
    function adoptDecoders() {
        let changed = false;
        all('.openwebrx-panel.openwebrx-message-panel, .openwebrx-panel.openwebrx-meta-panel, #openwebrx-panel-digimodes').forEach(node => {
            if (decoderNodes.includes(node)) return;
            decoderNodes.push(node);
            node.classList.add('rd-decoder-native');
            move(node, refs.decoderBody);
            changed = true;
        });
        decoderNodes.forEach(node => all('.openwebrx-button, button', node).forEach(control => {
            if (control.textContent.trim() === 'Clear' && !control.classList.contains('rd-native-clear'))
                control.classList.add('rd-native-clear');
        }));
        return changed;
    }
    function saveDecoderSetting(key, value) {
        try { localStorage.setItem('k2aam_dock_decoder_' + key, String(value)); } catch (error) { /* Optional preference. */ }
    }
    function clearDecoders() {
        decoderNodes.filter(decoderActive).forEach(node => {
            const clear = $('.rd-native-clear', node);
            if (clear) clear.click();
            if (node.id === 'openwebrx-panel-digimodes') {
                const text = $('#openwebrx-digimode-content .nano-content', node);
                const cursor = $('#openwebrx-cursor-blink', node);
                if (text && cursor) { text.replaceChildren(cursor); }
            }
        });
    }
    function refreshDecoderCanvas() {
        clearTimeout(decoderCanvasTimer);
        decoderCanvasTimer = setTimeout(() => {
            if (!mounted || refs.decoderTray.hidden || refs.decoderBody.hidden) return;
            const host = $('#openwebrx-digimode-canvas-container');
            if (!host || host.getBoundingClientRect().width < 1 || host.getBoundingClientRect().height < 1) return;
            if (typeof secondary_demod_canvases_initialized !== 'undefined' && secondary_demod_canvases_initialized &&
                typeof secondary_demod_init_canvases === 'function') {
                secondary_demod_init_canvases();
                if (typeof secondary_demod_waterfall_set_zoom === 'function' &&
                    typeof secondary_demod_low_cut === 'number' && typeof secondary_demod_high_cut === 'number')
                    secondary_demod_waterfall_set_zoom(secondary_demod_low_cut, secondary_demod_high_cut);
            }
            if (window.jQuery && window.jQuery.fn.nanoScroller)
                window.jQuery('#openwebrx-digimode-content').nanoScroller();
        }, 80);
    }
    function layoutDecoders() {
        if (!refs.decoderTray) return 0;
        settleDecoderPanels();
        const active = decoderNodes.filter(decoderActive);
        refs.decoderTray.hidden = !active.length;
        const side = layout === 'console' && decoderSide && active.length > 0 && innerWidth >= 900 && innerHeight > 500;
        const sideWidth = side ? Math.round(Math.min(460, Math.max(340, innerWidth * 0.3))) : 0;
        const sideChanged = refs.decoderTray.classList.contains('rd-side') !== side ||
            document.documentElement.style.getPropertyValue('--k2aam-decoder-width') !== sideWidth + 'px';
        refs.decoderTray.classList.toggle('rd-side', side);
        // The page body narrows, so the native waterfall and scale keep their own mapping.
        document.body.classList.toggle('k2aam-side', side);
        document.documentElement.style.setProperty('--k2aam-decoder-width', sideWidth + 'px');
        if (refs.decoderSide) {
            refs.decoderSide.hidden = !(layout === 'console' && innerWidth >= 900 && innerHeight > 500);
            refs.decoderSide.setAttribute('aria-pressed', String(decoderSide));
        }
        if (!active.length) return 0;
        const mode = modes().find(item => item.modulation === UI.getModulation());
        refs.decoderTitle.textContent = (mode ? mode.name : 'Decoder') + ' · Decoders';
        refs.decoderBody.hidden = decoderCollapsed;
        refs.decoderCollapse.textContent = decoderCollapsed ? 'Expand' : 'Collapse';
        refs.decoderCollapse.setAttribute('aria-expanded', String(!decoderCollapsed));
        refs.decoderHeight.disabled = decoderCollapsed;
        refs.decoderClear.disabled = !active.some(node => $('.rd-native-clear', node) ||
            (node.id === 'openwebrx-panel-digimodes' && $('#openwebrx-cursor-blink', node)));
        const digimodes = $('#openwebrx-panel-digimodes');
        const hasIF = active.includes(digimodes) && !!$('#openwebrx-digimode-canvas-container');
        const content = $('#openwebrx-digimode-content-container');
        const hasText = !!(active.includes(digimodes) && content && getComputedStyle(content).display !== 'none');
        const hasResults = active.some(node => node !== digimodes);
        refs.decoderTray.dataset.text = String(hasText);
        refs.decoderTray.dataset.results = String(hasResults);
        const showIF = decoderIFPreference === null ? !((innerWidth <= 620 || innerHeight <= 500) && (hasResults || hasText)) : decoderIFPreference;
        const changedIF = refs.decoderTray.classList.contains('rd-if-hidden') === showIF;
        refs.decoderTray.classList.toggle('rd-if-hidden', !showIF);
        refs.decoderIF.setAttribute('aria-pressed', String(showIF));
        refs.decoderIF.hidden = !hasIF;
        if (side) {
            refs.decoderBody.hidden = false;
            refs.decoderFit.hidden = true;
            if (refs.decoderTray.style.height) refs.decoderTray.style.height = '';
            if (changedIF || sideChanged) refreshDecoderCanvas();
            return 0;
        }
        const dockHeight = panel.getBoundingClientRect().height;
        const top = $('#webrx-canvas-background').getBoundingClientRect().top;
        const available = Math.max(0, window.innerHeight - dockHeight - top);
        // Everything above the output area: the header, plus the console's tabs and mode buttons.
        const headerHeight = [refs.decoderHeader, refs.decoderTabs, refs.decoderModes].reduce((total, node) =>
            total + (node && !node.hidden ? node.getBoundingClientRect().height : 0), 0);
        const maximum = Math.max(headerHeight, available - Math.min(80, available * .35));
        const minimumBody = innerWidth <= 620 ? 72 : 48;
        let requestedHeight = available * decoderPercent / 100;
        const ale = active.find(node => node.id === 'openwebrx-panel-ale2g-message');
        refs.decoderFit.hidden = !ale;
        refs.decoderFit.setAttribute('aria-pressed',String(decoderFit));
        if (ale && decoderFit) {
            const controls = $('.ale-scan-controls',ale), head = $('thead',ale), rows = all('tbody tr',ale);
            const rowHeight = rows.slice(-6).reduce((total,row) => total+row.getBoundingClientRect().height,0);
            requestedHeight = headerHeight+(controls ? Math.max(controls.getBoundingClientRect().height,controls.scrollHeight) : 0)+
                (head ? head.getBoundingClientRect().height : 0)+Math.max(48,rowHeight)+12+
                all('.ale-log',ale).reduce((total,node)=>total+node.getBoundingClientRect().height,0);
        }
        const height = decoderCollapsed ? headerHeight : Math.min(maximum, Math.max(headerHeight + minimumBody, requestedHeight));
        const previous = refs.decoderTray.style.height;
        refs.decoderTray.style.height = Math.ceil(height) + 'px';
        if (changedIF || previous !== refs.decoderTray.style.height) refreshDecoderCanvas();
        return Math.ceil(height);
    }
    function syncDecoders() {
        if (!mounted || !refs.decoderBody) return;
        adoptScreenshot();
        const adopted = adoptDecoders();
        settleDecoderPanels();
        renderDecoderTabs(); markCalls();
        const active = decoderNodes.filter(decoderActive);
        const ale = active.find(node => node.id === 'openwebrx-panel-ale2g-message');
        const fitSignature = ale && decoderFit ? all('tbody tr',ale).slice(-6).map(row => row.getBoundingClientRect().height).join(',')+':'+all('.ale-log',ale).map(node=>node.getBoundingClientRect().height).join(',') : '';
        const signature = active.map(node => node.id).join('|') + ':' + UI.getModulation()+':'+fitSignature;
        if (adopted || signature !== decoderSignature) {
            decoderSignature = signature;
            reserveSpace();
            refreshDecoderCanvas();
        }
    }
    // Decoder families shown as tabs in the console layout. A tab switches to
    // the family's last-used mode; only modes this receiver offers are listed.
    const families = [
        ['FT8', ['ft8', 'ft4', 'wspr', 'js8', 'jt65', 'jt9', 'fst4', 'fst4w', 'q65', 'msk144']],
        ['Aircraft', ['hfdl', 'vdl2', 'acars', 'adsb', 'uat']],
        ['Packet', ['packet', 'ais', 'lora-aprs', 'pocsag', 'page']],
        ['ALE', ['ale2g']]
    ];
    function renderDecoderTabs() {
        if (!refs.decoderTabs) return;
        const available = modes(), current = UI.getModulation();
        const shown = families.map(([title, ids]) => ({title, items: ids.map(id => available.find(mode => mode.modulation === id)).filter(Boolean)}))
            .filter(family => family.items.length);
        const signature = JSON.stringify([current, familyExpanded, shown.map(family => [family.title, family.items.map(mode => mode.modulation)])]);
        if (signature === tabSignature) return;
        tabSignature = signature;
        refs.decoderTabs.replaceChildren(); refs.decoderModes.replaceChildren();
        shown.forEach(family => {
            const selected = family.items.some(mode => mode.modulation === current);
            if (selected) lastFamilyMode[family.title] = current;
            const tab = el('button', 'rd-tab', family.title); tab.type = 'button';
            tab.setAttribute('role', 'tab'); tab.setAttribute('aria-selected', String(selected));
            tab.addEventListener('click', () => safely(() => manualControl(() => {
                const wanted = family.items.find(mode => mode.modulation === lastFamilyMode[family.title]) || family.items[0];
                UI.setModulation(wanted.modulation); tick();
            })));
            refs.decoderTabs.append(tab);
            if (!selected || family.items.length < 2) return;
            // A long family shows its first four modes (and the current one); the rest are behind More.
            const expanded = !!familyExpanded[family.title] || family.items.length <= 5;
            const visible = expanded ? family.items :
                family.items.filter((mode, index) => index < 4 || mode.modulation === current);
            visible.forEach(mode => {
                const item = el('button', 'rd-button rd-family-mode', mode.name); item.type = 'button';
                item.setAttribute('aria-pressed', String(mode.modulation === current));
                item.addEventListener('click', () => safely(() => manualControl(() => { UI.setModulation(mode.modulation); tick(); })));
                refs.decoderModes.append(item);
            });
            if (family.items.length > 5) {
                const more = el('button', 'rd-button rd-family-more', expanded ? 'Fewer' : 'More'); more.type = 'button';
                more.setAttribute('aria-expanded', String(expanded));
                more.addEventListener('click', () => { familyExpanded[family.title] = !expanded; renderDecoderTabs(); reserveSpace(); });
                refs.decoderModes.append(more);
            }
        });
        refs.decoderModes.hidden = !refs.decoderModes.children.length;
    }
    function markCalls() {
        // Lets the stylesheet pick out CQ calls in the WSJT list.
        if (layout !== 'console') return;
        all('#openwebrx-panel-wsjt-message tbody tr:not(.rd-seen)').forEach(row => {
            row.classList.add('rd-seen');
            const cell = $('.message', row);
            if (cell && /^CQ(\s|$)/.test(cell.textContent.trim())) row.classList.add('rd-cq');
        });
    }
    function buildDecoders() {
        try {
            decoderCollapsed = localStorage.getItem('k2aam_dock_decoder_collapsed') === 'true';
            const savedHeight = localStorage.getItem('k2aam_dock_decoder_height');
            decoderFit = localStorage.getItem('k2aam_dock_decoder_fit') === 'true' || (localStorage.getItem('k2aam_dock_decoder_fit') === null && savedHeight === null);
            const percent = Number(savedHeight);
            decoderPercent = percent >= 16 && percent <= 65 ? percent : 28;
            decoderSide = localStorage.getItem('k2aam_dock_decoder_side') !== 'false';
            const showIF = localStorage.getItem('k2aam_dock_decoder_if');
            decoderIFPreference = showIF === null ? null : showIF === 'true';
        } catch (error) { /* Defaults also work without storage. */ }
        const tray = refs.decoderTray = el('section', 'k2aam-dock-ui rd-decoder-tray');
        tray.id = 'k2aam-decoder-tray'; tray.hidden = true;
        tray.setAttribute('aria-label', 'Decoder output');
        const header = refs.decoderHeader = el('div', 'rd-decoder-header');
        refs.decoderTitle = el('strong', 'rd-decoder-title', 'Decoders');
        const heightLabel = el('label', 'rd-decoder-height', 'Height');
        const height = refs.decoderHeight = el('input');
        height.type = 'range'; height.min = '16'; height.max = '65'; height.value = String(decoderPercent);
        height.setAttribute('aria-label', 'Decoder pane height');
        heightLabel.append(height);
        const changeHeight = () => {
            decoderFit = false; saveDecoderSetting('fit', false);
            decoderPercent = Number(height.value);
            saveDecoderSetting('height', decoderPercent); reserveSpace(); refreshDecoderCanvas();
        };
        on(height, 'input', changeHeight); on(height, 'change', changeHeight);
        refs.decoderFit = button('Fit', () => { decoderFit = !decoderFit; saveDecoderSetting('fit',decoderFit); reserveSpace(); });
        refs.decoderFit.title = 'Fit ALE output to the latest rows; use Height for a fixed size';
        refs.decoderIF = button('IF waterfall', () => {
            decoderIFPreference = tray.classList.contains('rd-if-hidden');
            saveDecoderSetting('if', decoderIFPreference); reserveSpace(); refreshDecoderCanvas();
        });
        refs.decoderIF.setAttribute('aria-pressed', 'true');
        refs.decoderIF.title = 'Show or hide the decoder waterfall; decoding continues';
        refs.decoderClear = button('Clear', clearDecoders);
        refs.decoderCollapse = button('Collapse', () => {
            decoderCollapsed = !decoderCollapsed;
            saveDecoderSetting('collapsed', decoderCollapsed); reserveSpace(); refreshDecoderCanvas();
        });
        refs.decoderCollapse.setAttribute('aria-controls', 'k2aam-decoder-body');
        refs.decoderCollapse.title = 'Collapse the output area while decoding continues';
        refs.decoderBody = el('div', 'rd-decoder-body'); refs.decoderBody.id = 'k2aam-decoder-body';
        header.append(refs.decoderTitle, heightLabel, refs.decoderFit, refs.decoderIF, refs.decoderClear, refs.decoderCollapse);
        if (layout === 'console') {
            refs.decoderSide = button('Side panel', () => {
                decoderSide = !decoderSide; saveDecoderSetting('side', decoderSide); reserveSpace(); refreshDecoderCanvas();
            });
            refs.decoderSide.title = 'Show decoders beside the waterfall or below it';
            header.insertBefore(refs.decoderSide, refs.decoderIF);
            refs.decoderTabs = el('div', 'rd-decoder-tabs'); refs.decoderTabs.setAttribute('role', 'tablist');
            refs.decoderTabs.setAttribute('aria-label', 'Decoder families');
            refs.decoderModes = el('div', 'rd-decoder-modes'); refs.decoderModes.hidden = true;
            tray.append(refs.decoderTabs, refs.decoderModes);
        }
        tray.append(header, refs.decoderBody);
        on(tray,'toggle',reserveSpace,true);
        // A fixed child of the native animated receiver panel can inherit its
        // transformed containing block. Keep the tray beside the panel stacks.
        $('#openwebrx-panels-container').append(tray);
        adoptDecoders();
        decoderObserver = new MutationObserver(() => {
            if (decoderFrame !== null) return;
            decoderFrame = requestAnimationFrame(() => { decoderFrame = null; syncDecoders(); });
        });
        decoderObserver.observe($('#openwebrx-panels-container'), {
            subtree: true, childList: true, attributes: true, attributeFilter: ['style', 'class', 'data-mode']
        });
    }
    function adoptScreenshot() {
        if (!refs.actions || !refs.record) return;
        const screenshots = all('#screenshot-btn',panel);
        if (!screenshots.length) return;
        // The upstream plugin wraps every .openwebrx-record-button, including
        // our permission marker. Its first native PIC node owns the handler;
        // a second id created beside our Record button has no handler.
        const pic = screenshots.includes(refs.screenshot) ? refs.screenshot :
            screenshots.find(node => !dock.contains(node)) || screenshots[0];
        screenshots.filter(node => node !== pic && dock.contains(node)).forEach(node => node.remove());
        const wrapper = refs.record.parentElement;
        const home = wrapper.parentElement;
        if (wrapper !== refs.actions && wrapper !== refs.toolbar && (home === refs.actions || home === refs.toolbar) &&
            wrapper.matches('.openwebrx-button.openwebrx-square-button')) {
            home.prepend(refs.record);
            if (!wrapper.children.length) wrapper.remove();
        }
        if (pic !== refs.screenshot) {
            const attributes = ['class','role','tabindex','title','aria-label'].map(name => [name,pic.getAttribute(name)]);
            const text = pic.textContent;
            listeners.push(() => {
                attributes.forEach(([name,value]) => value === null ? pic.removeAttribute(name) : pic.setAttribute(name,value));
                pic.textContent = text;
            });
            pic.classList.add('rd-button','rd-screenshot'); pic.textContent = 'Screenshot';
            pic.setAttribute('role','button'); pic.tabIndex = 0;
            pic.title = 'Save a waterfall screenshot'; pic.setAttribute('aria-label','Save waterfall screenshot');
            on(pic,'keydown',event => {
                if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); pic.click(); }
            });
            move(pic,refs.actions); refs.screenshot = pic;
        }
        if (refs.moreTrigger.parentElement === refs.actions && pic.parentElement === refs.actions && pic.nextElementSibling !== refs.moreTrigger)
            refs.actions.insertBefore(pic,refs.moreTrigger);
    }
    function adoptPlugins() {
        adoptScreenshot();
        buildProp();
        buildSpots();
        buildAudio();
        buildNoise();
        buildScope();
        buildGain();
        const antenna = $('.rsp-antenna', panel);
        if (antenna && !refs.antennas.contains(antenna)) move(antenna, refs.antennas);
        const sectionIds = new Set(['openwebrx-section-modes', 'openwebrx-section-controls',
            'openwebrx-section-settings', 'openwebrx-section-display', 'plugin-section-rsp_antenna']);
        all(':scope > .openwebrx-section-divider', panel).forEach(heading => {
            if (sectionIds.has(heading.id)) return;
            const content = heading.nextElementSibling;
            if (content && content.classList.contains('openwebrx-section')) {
                move(heading, refs.more); move(content, refs.more);
            }
        });
    }
    function receive(event) {
        if (typeof event.data !== 'string' || event.data[0] !== '{') return;
        try {
            const data = JSON.parse(event.data);
            if (data.type === 'cpuusage' && Number.isFinite(data.value)) cpu = data.value;
            if (data.type === 'clients' && Number.isFinite(data.value)) clients = data.value;
            if (data.type === 'config' && data.value) {
                if (data.value.profile_id || data.value.sdr_id) startRestore(false);
                if (typeof data.value.allow_center_freq_changes === 'boolean') {
                    centerChangesAllowed = data.value.allow_center_freq_changes;
                    if (pendingTune && !centerChangesAllowed)
                        finishTune('Enable Allow center frequency changes in the receiver settings to tune outside the current view.');
                }
                if (pendingTune && data.value.center_freq === pendingTune.value)
                    pendingTune.acknowledged = true;
            }
            if (data.type === 'sdr_error' && pendingTune)
                finishTune('The SDR reported an error while tuning. Check the receiver and its tuning range.');
        } catch (error) { /* Binary and unrelated messages belong to OWRX. */ }
    }
    // "SDRplay RSPdx-R2 Ham 20m" loses its end in a narrow picker. Where the station has one SDR
    // its name says nothing, so the list shows "Ham 20m". The full name stays as the tooltip.
    let onlySdr = '';
    async function learnSdrName() {
        try {
            const sdrs = (await (await fetch('status.json')).json()).sdrs;
            if (Array.isArray(sdrs) && sdrs.length === 1 && typeof sdrs[0].name === 'string') onlySdr = sdrs[0].name + ' ';
        } catch (error) { /* the full names stay */ }
    }
    function shortenProfiles() {
        const box = $('#openwebrx-sdr-profiles-listbox');
        if (!onlySdr.trim() || !box) return;
        all('option', box).forEach(option => {
            const name = option.textContent;
            if (!name.startsWith(onlySdr) || name.length <= onlySdr.length) return;
            option.title = name; option.textContent = name.slice(onlySdr.length);
            listeners.push(() => { if (option.title === name) option.textContent = name; });
        });
        const now = box.selectedOptions[0];
        if (now) box.title = now.title || now.textContent;
    }
    function reserveSpace() {
        if (!mounted) return;
        document.documentElement.style.setProperty('--k2aam-dock-height', Math.ceil(panel.getBoundingClientRect().height) + 'px');
        // On phones the waterfall is laid out for the slid-down dock and the raised
        // dock simply covers its lower part. Sliding the dock down then uncovers
        // waterfall that is already drawn, instead of an empty area that takes
        // many seconds to fill.
        let reserve = panel.getBoundingClientRect().height;
        if (refs.handle && getComputedStyle(refs.handle).display !== 'none' && !dock.classList.contains('rd-min')) {
            dock.classList.add('rd-min'); reserve = panel.getBoundingClientRect().height; dock.classList.remove('rd-min');
        }
        document.documentElement.style.setProperty('--k2aam-dock-reserve', Math.ceil(reserve) + 'px');
        document.documentElement.style.setProperty('--k2aam-decoder-height', layoutDecoders() + 'px');
        positionPopup();
        if (typeof waterfall_setup_done !== 'undefined' && waterfall_setup_done && typeof scale_canvas !== 'undefined' && scale_canvas && typeof scale_ctx !== 'undefined' && scale_ctx && typeof openwebrx_resize === 'function') openwebrx_resize();
    }
    function tick() {
        if (!mounted) return;
        adoptPlugins(); shortenProfiles();
        trackHistory();
        trackMemory(); markFavorite(); markStripBands(); fitStripBands();
        if (night) applyNight();
        syncDecoders();
        const nextSocket = typeof ws !== 'undefined' ? ws : null;
        if (socket !== nextSocket) {
            if (pendingTune) finishTune('The receiver connection changed before tuning completed.');
            if (socket) socket.removeEventListener('message', receive);
            socket = nextSocket; cpu = clients = null; centerChangesAllowed = null;
            // A client count may have arrived before this plugin finished loading.
            if (window.jQuery) {
                const bar = window.jQuery('#openwebrx-bar-clients').data('progressbar');
                if (bar && Number.isFinite(bar.clients)) clients = bar.clients;
            }
            if (socket) socket.addEventListener('message', receive);
        }
        const connected = socket && socket.readyState === 1;
        const aleScan = window.owrxAleScanner;
        refs.aleStatus.hidden = !(aleScan && aleScan.isRunning());
        if (!refs.aleStatus.hidden) refs.aleStatus.textContent = 'ALE · '+aleScan.status()+' · Stop';
        refs.connection.textContent = connected ? 'Connected' : 'Disconnected';
        refs.connection.classList.toggle('rd-connected', !!connected);
        const err = $('#openwebrx-error-overlay');
        if (connected && err && getComputedStyle(err).display !== 'none') refs.connection.textContent = 'Receiver unavailable';
        refs.cpu.textContent = cpu === null ? '' : 'CPU ' + Math.round(cpu * 100) + '%';
        refs.clients.textContent = clients === null ? '' : clients + (clients === 1 ? ' listener' : ' listeners');
        refs.clock.textContent = new Date().toISOString().slice(11, 19) + ' UTC';
        const selectedMode = UI.getModulation();
        const currentMode = modes().find(m => m.modulation === selectedMode);
        refs.modeTrigger.textContent = (currentMode ? currentMode.name : selectedMode.toUpperCase() || 'Mode') + ' ▴';
        refs.modeTrigger.disabled = !connected;
        const ant = $('.rsp-antenna', refs.antennas);
        refs.antennas.hidden = !ant || ant.hidden;
        const status = ant && $('.rsp-antenna-status', ant);
        refs.antennaStatus.textContent = ant && !ant.hidden && status ? status.textContent : '';
        refs.antennaStatus.title = 'Current receiver antenna. ' + refs.antennaStatus.textContent;
        refs.antennaStatus.classList.toggle('rd-error', !!(status && status.classList.contains('rsp-antenna-error')));
        const recording = typeof audioEngine !== 'undefined' && audioEngine && audioEngine.recording;
        refs.record.classList.toggle('rd-recording', !!recording);
        refs.record.textContent = recording ? '■ Stop REC' : '● Record';
        refs.record.setAttribute('aria-pressed', String(!!recording));
        if (layout === 'console') {
            const hidden = !!recording && refs.record.parentNode !== refs.toolbar;
            refs.moreTrigger.textContent = hidden ? '● REC ▴' : 'More ▴';
            refs.moreTrigger.classList.toggle('rd-recording', hidden);
        }
        if (popup === refs.modePopup) {
            renderModes();
            all('[data-mode]', refs.modeList).forEach(item => item.setAttribute('aria-pressed', String(item.dataset.mode === selectedMode)));
            const underlying = currentMode && currentMode.type === 'digimode' ? currentMode.underlying || [] : [];
            refs.underlyingRow.hidden = !underlying.length;
            if (refs.underlying.dataset.signature !== underlying.join(',')) {
                refs.underlying.replaceChildren(...underlying.map(name => {
                    const option = el('option', '', name.toUpperCase()); option.value = name; return option;
                }));
                refs.underlying.dataset.signature = underlying.join(',');
            }
            if (underlying.length) refs.underlying.value = UI.getUnderlying();
        }
        settleBand();
        if (layout === 'console' && refs.bandpassTrigger) {
            const demod = UI.getDemodulator();
            const width = demod && Number.isFinite(demod.high_cut - demod.low_cut) ? Math.abs(demod.high_cut - demod.low_cut) : 0;
            const text = width ? 'Filter ' + (width >= 1000 ? (width / 1000).toFixed(1).replace(/\.0$/, '') + ' kHz' : width + ' Hz') + ' ▴' : 'Filter ▴';
            if (refs.bandpassTrigger.textContent !== text) refs.bandpassTrigger.textContent = text;
        }
        if (popup === refs.bookmarksPopup) renderBookmarks();
        if (popup === refs.bandsPopup) all('.rd-band', refs.bandsPopup).forEach(item =>
            item.setAttribute('aria-pressed', String(Math.abs(UI.getFrequency() - Number(item.dataset.frequency)) < 1)));
        if (popup === refs.waterfallPopup && typeof Waterfall !== 'undefined') {
            refs.wfAuto.checked = !!Waterfall.measure_minmax_continuous;
            refs.spectrum.checked = !!UI.spectrum;
            const range = Waterfall.getRange();
            refs.wfReadout.textContent = Math.round(range.min) + ' to ' + Math.round(range.max) + ' dB';
        }
    }
    function mount() {
        if (mounted) return;
        panel = $('#openwebrx-panel-receiver');
        if (!panel || typeof UI === 'undefined') throw new Error('K2AAM Dock: receiver controls were not found.');
        if (Plugins.rig_skin && Plugins.rig_skin._script_loaded)
            throw new Error('K2AAM Dock: the RIG skin is loaded. Choose one interface and reload.');
        mounted = true;
        dock = el('div', 'k2aam-dock-ui'); dock.id = 'k2aam-dock';
        panel.append(dock);
        const main = el('div', 'rd-main'), toolbar = el('div', 'rd-toolbar'), footer = el('div', 'rd-footer');
        dock.append(main, toolbar, footer);
        buildTune(main);
        const meter = el('span', 'rd-meter'); move($('#openwebrx-smeter'), meter); move($('#openwebrx-smeter-db'), meter);
        refs.meter = meter; meter.title = 'Signal strength'; main.append(meter);
        if (layout === 'console') {
            // Frequency with the meter directly beneath it.
            const tuning = el('div', 'rd-tuning'), frequency = $('.rd-frequency', main);
            frequency.before(tuning); tuning.append(frequency, meter);
        }
        const profiles = group(main); profiles.classList.add('rd-profiles');
        native('#openwebrx-sdr-profiles-listbox', profiles, 'Receiver / profile');
        buildMode(main);
        buildExpand(main);
        buildHandle();
        refs.antennas = group(main, layout === 'console' ? 'Antenna' : undefined); refs.antennas.classList.add('rd-antennas');
        const volume = group(toolbar, 'Volume'); volume.classList.add('rd-volume');
        move($('.openwebrx-mute-button', panel), volume); move($('#openwebrx-panel-volume'), volume);
        const squelch = group(toolbar, 'Squelch'); squelch.classList.add('rd-squelch');
        move($('.openwebrx-squelch-auto', panel), squelch); move($('.openwebrx-squelch-slider', panel), squelch);
        const nr = group(toolbar, layout === 'console' ? 'Noise reduction' : undefined); nr.classList.add('rd-nr');
        move($('.openwebrx-nr-toggle', panel), nr); move($('#openwebrx-panel-nr'), nr);
        const step = group(toolbar, 'Step'); step.classList.add('rd-step'); move($('#openwebrx-tuning-step-listbox'), step);
        step.append(button('−', () => safely(() => manualControl(() => tuneBySteps(-1))), 'rd-step-button'), button('+', () => safely(() => manualControl(() => tuneBySteps(1))), 'rd-step-button'));
        refs.toolbar = toolbar;
        buildBands(toolbar); buildBookmarks(toolbar); buildBandpass(toolbar); buildWaterfall(toolbar);
        const nativeRecord = $('.openwebrx-record-button', panel);
        refs.record = button('● Record', () => safely(() => { UI.toggleRecording(); tick(); }));
        // Native UI.toggleRecording gates recording on a visible control with
        // this class. The same class also receives server permission changes.
        refs.record.classList.add('openwebrx-record-button');
        refs.record.style.display = nativeRecord ? nativeRecord.style.display : 'none';
        refs.record.title = 'Record receiver audio; stop to download the MP3';
        const actions = refs.actions = group(main); refs.screenshot = null; actions.classList.add('rd-actions'); actions.append(refs.record);
        buildMore(actions);
        const scan = button('Scan', () => safely(() => manualControl(() => UI.toggleScanner())));
        toolbar.append(scan);
        if (layout === 'console') {
            toMenu(refs.findMenu, $('[aria-controls="rd-popover-bookmarks"]', toolbar), 'Bookmarks');
            toMenu(refs.findMenu, scan, 'Scan');
            refs.moreMenu = el('div', 'rd-menu'); $('.rd-popover-heading', refs.more).after(refs.moreMenu);
            toolbar.append(refs.moreTrigger); refs.moreTrigger.textContent = 'More ▴';
            refs.moreMenu.append(actions);
            toMenu(refs.moreMenu, $('[aria-controls="rd-popover-waterfall"]', toolbar), 'Waterfall');
            placeAntennas(); on(window, 'resize', placeAntennas);
            placeRecord(); on(window, 'resize', placeRecord);
        }
        refs.favorites = el('div', 'rd-favorites'); refs.favorites.setAttribute('role', 'group'); refs.favorites.setAttribute('aria-label', 'Favorites');
        refs.night = button('Night', () => { night = !night; writeStore('k2aam_dock_night', night); applyNight(); }, 'rd-night');
        refs.night.title = 'Dim red and amber colors for listening in the dark';
        refs.connection = el('span', 'rd-connection', 'Connecting');
        refs.cpu = el('span'); refs.clients = el('span'); refs.clock = el('span', 'rd-clock');
        refs.antennaStatus = el('span', 'rd-antenna-status');
        refs.aleStatus = button('ALE', () => safely(() => window.owrxAleScanner.takeControl()), 'rd-ale-status');
        refs.aleStatus.title = 'Stop the ALE scanner and take manual control'; refs.aleStatus.hidden = true;
        footer.append(refs.connection, refs.cpu, refs.clients, refs.antennaStatus, refs.aleStatus, refs.night, refs.clock);
        refs.message = el('div', 'rd-message'); refs.message.hidden = true; refs.message.setAttribute('role', 'status'); dock.append(refs.message);
        buildDecoders();
        const chat = $('#openwebrx-panel-log');
        chatWasVisible = !!(chat && getComputedStyle(chat).display !== 'none');
        if (chatWasVisible) toggle_panel('openwebrx-panel-log', false);
        document.body.classList.add('k2aam-dock-active');
        document.body.classList.toggle('k2aam-console', layout === 'console');
        placeFavorites(); renderFavorites(); setLocked(false); installLock(); applyNight();
        on($('#openwebrx-tuning-step-listbox'), 'change', () => { memory.steps[UI.getModulation()] = Number($('#openwebrx-tuning-step-listbox').value); writeStore('k2aam_dock_memory', memory); });
        on(window, 'resize', placeFavorites);
        on(window, 'resize', reserveSpace);
        if (window.visualViewport) on(window.visualViewport, 'resize', reserveSpace);
        on(document, 'pointerdown', event => {
            if (popup && !popup.contains(event.target) && !opener.contains(event.target) && !(anchor && anchor.contains(event.target))) closePopup(false);
        });
        on(document, 'keydown', event => {
            if (event.key === 'Escape' && popup) { event.preventDefault(); event.stopPropagation(); closePopup(true); }
        }, true);
        if (typeof ResizeObserver !== 'undefined') { observer = new ResizeObserver(reserveSpace); observer.observe(panel); }
        timer = window.setInterval(tick, 500);
        if (layout === 'console') learnSdrName();
        tick(); reserveSpace();
        startRestore(openedWithFrequency || !!startLink);
        // A shared link outside the starting view: OpenWebRX ignores it, so tune it here.
        if (startLink && !startLink.used) {
            startLink.used = true;
            if (Math.abs(UI.getFrequency() - startLink.value) > 1 || (startLink.mode && startLink.mode !== UI.getModulation()))
                safely(() => tuneTo(startLink.value, startLink.mode, startLink.underlying));
        }
    }
    plugin.init = async function () {
        if (mounted) return true;
        const returning = $('#k2aam-dock-return'); if (returning) returning.remove();
        let styleTimeout;
        try {
            showStartup();
            const deadline = Date.now() + 20000;
            await Promise.race([
                Plugins._load_style(base + 'k2aam_dock.css?v=' + plugin._version).then(() =>
                    layout === 'console' ? Plugins._load_style(base + 'k2aam_console.css?v=' + plugin._version) : null),
                new Promise((resolve, reject) => {
                    styleTimeout = window.setTimeout(() => reject(new Error('K2AAM Dock: stylesheet load timed out; stock controls retained.')), 20000);
                })
            ]);
            clearTimeout(styleTimeout);
            // Config, modes/features, profiles, and the native 50 ms demodulator
            // restart can finish independently. The canvas alone is not readiness.
            while (!receiverReady()) {
                if (Date.now() > deadline) throw new Error('K2AAM Dock: receiver startup timed out; stock controls retained. Reload after the receiver connects.');
                await new Promise(resolve => window.setTimeout(resolve, 100));
            }
            mount();
            // Part of the dock, loaded here so stations with their own init.js get it too.
            if (!Plugins.k2aam_scope) Plugins.load('k2aam_scope');
            if (!Plugins.k2aam_gain) Plugins.load('k2aam_gain');
            return true;
        } catch (error) {
            console.error(error); if (mounted) plugin.destroy(false); return false;
        } finally {
            clearTimeout(styleTimeout); hideStartup();
        }
    };
    plugin.destroy = function (showReturn) {
        const decoderSet = new Set(decoderNodes);
        finishTune(''); pendingBand = null;
        if (decoderObserver) decoderObserver.disconnect();
        if (decoderFrame !== null) cancelAnimationFrame(decoderFrame);
        decoderFrame = null; clearTimeout(decoderCanvasTimer);
        decoderNodes.forEach(node => {
            node.classList.remove('rd-decoder-native');
            all('.rd-native-clear', node).forEach(control => control.classList.remove('rd-native-clear'));
        });
        decoderNodes = []; decoderSignature = ''; tabSignature = '';
        all('.rd-seen').forEach(row => row.classList.remove('rd-seen', 'rd-cq'));
        refs.decoderTabs = refs.decoderModes = refs.decoderSide = null;
        closePopup(false);
        if (restoring) { clearInterval(restoring.timer); restoring = null; }
        clearTimeout(lockTimer); locked = false;
        if (nightColors || $('#k2aam-night')) { const wanted = night; night = false; applyNight(); night = wanted; }
        refs.favorites = refs.pins = refs.lock = refs.night = refs.bookmarkList = null;
        if (refs.prop) { refs.prop.destroy(); refs.prop = null; }
        if (refs.audio) { refs.audio.destroy(); refs.audio = null; }
        if (refs.spots) { refs.spots.destroy(); refs.spots = null; }
        if (refs.gain) { refs.gainStop(); refs.gain.destroy(); if (refs.gainInline) refs.gainInline.destroy(); refs.gain = refs.gainInline = null; }
        if (refs.scope) { refs.scope.forEach(part => part.destroy()); refs.scope = null; }
        refs.noise = refs.wfZoom = refs.meter = null;
        refs.stripBands = refs.toolbar = refs.findMenu = refs.moreMenu = null;
        clearInterval(timer); if (observer) observer.disconnect();
        if (socket) socket.removeEventListener('message', receive);
        socket = null; cpu = clients = null;
        listeners.reverse().forEach(remove => remove()); listeners = [];
        moved.reverse().forEach(({node, marker}) => {
            node.classList.remove('rd-settings-native');
            if (marker.parentNode) {
                if (decoderSet.has(node) && !node.isConnected) marker.remove();
                else marker.replaceWith(node);
            }
        }); moved = [];
        if (refs.decoderTray) refs.decoderTray.remove();
        all('.k2aam-dock-ui', panel).forEach(node => node.remove());
        document.body.classList.remove('k2aam-dock-active', 'k2aam-console', 'k2aam-side');
        document.documentElement.style.removeProperty('--k2aam-decoder-width');
        document.documentElement.style.removeProperty('--k2aam-dock-height');
        document.documentElement.style.removeProperty('--k2aam-dock-reserve');
        document.documentElement.style.removeProperty('--k2aam-decoder-height');
        refs.screenshot = null; refs.actions = null; refs.historyList = null;
        mounted = false; modeSignature = '';
        if (chatWasVisible) toggle_panel('openwebrx-panel-log', true);
        if (typeof waterfall_setup_done !== 'undefined' && waterfall_setup_done && typeof scale_canvas !== 'undefined' && scale_canvas && typeof scale_ctx !== 'undefined' && scale_ctx && typeof openwebrx_resize === 'function') openwebrx_resize();
        if (showReturn) {
            const back = el('button', 'rd-return', 'K2AAM Dock'); back.id = 'k2aam-dock-return'; back.type = 'button';
            back.addEventListener('click', () => plugin.init()); document.body.append(back);
        }
    };
}());

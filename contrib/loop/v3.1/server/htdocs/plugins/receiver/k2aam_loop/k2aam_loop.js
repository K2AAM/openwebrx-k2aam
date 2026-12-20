/*
 * K2AAM Loop - LZ1AQ AAA-1C mode buttons for OpenWebRX+ (receiver plugin).
 *
 * Shows Vert / Loop A / Loop B / A+B buttons that drive the loopctl Wi-Fi
 * controller through the fork's server side (owrx/loop_control.py), so the
 * controller itself is never exposed to visitors. Stays hidden unless the
 * server has /etc/openwebrx/loop-controller.json.
 *
 * Same structure as rsp_antenna: a section in the stock settings panel,
 * adopted into the Antenna group by the K2AAM Dock / Console.
 *
 * Enable with:  Plugins.load('k2aam_loop');  in plugins/receiver/init.js
 */
(function () {
    'use strict';
    const plugin = Plugins.k2aam_loop;
    plugin._version = 0.2;
    let socket = null;
    let section = null;
    let heading = null;
    let buttons = null;
    let status = null;
    let state = null;
    let lastReply = 0;
    let pending = 0, pendingId = null, nextRequest = 0, lockButton = null;
    let lastRequest = 0;
    let lastError = '';
    let buttonSignature = '';

    function send(type, params) {
        if (!socket || socket.readyState !== 1) return false;
        try {
            socket.send(JSON.stringify({type: type, params: params || {}}));
            return true;
        } catch (error) {
            return false;
        }
    }

    function key() {
        if (typeof UI !== 'undefined' && UI.getDemodulatorPanel) {
            const panel = UI.getDemodulatorPanel();
            if (panel && panel.getMagicKey) return panel.getMagicKey();
        }
        return '';
    }

    function select(mode) {
        if (!state || !state.ready || !state.writable || state.locked || pending) return;
        lastError = '';
        pending = Date.now(); pendingId = 'loop-' + (++nextRequest);
        if (!send('setloopmode', {mode: mode, key: key(), request_id: pendingId})) {
            pending = 0; pendingId = null;
            lastError = 'Connection unavailable.';
        }
        render();
    }

    function toggleLock() {
        if (!state || !key() || pending) return;
        lastError = '';
        pending = Date.now(); pendingId = 'loop-' + (++nextRequest);
        if (!send('setlooplock', {locked: !state.locked, key: key(), request_id: pendingId})) {
            pending = 0; pendingId = null; lastError = 'Connection unavailable.';
        }
        render();
    }

    function render() {
        if (!section) return;
        const connected = socket && socket.readyState === 1;
        const supported = !state || state.supported;
        heading.hidden = !supported;
        section.hidden = !supported;
        if (!supported) return;
        const signature = JSON.stringify([state && state.modes, state && state.selected,
            !!connected, state && state.ready, state && state.writable, state && state.locked, state && state.access, !!key(), !!pending]);
        if (signature !== buttonSignature) {
            buttonSignature = signature;
            buttons.replaceChildren();
            if (state && state.modes) {
                state.modes.forEach(function (mode) {
                    const button = document.createElement('button');
                    button.type = 'button';
                    button.textContent = mode.label;
                    button.title = 'LZ1AQ mode: ' + mode.value;
                    button.setAttribute('aria-pressed', String(state.selected === mode.value));
                    button.disabled = !connected || !state.ready || !state.writable || state.locked || !!pending || (state.access === 'key' && !key());
                    button.addEventListener('click', function () { select(mode.value); });
                    buttons.appendChild(button);
                });
            }
        }
        lockButton.hidden = !state || !key();
        lockButton.disabled = !connected || !!pending;
        lockButton.textContent = state && state.locked ? 'Unlock antenna selection' : 'Lock antenna selection';
        if (!connected) {
            status.textContent = 'Receiver disconnected.';
        } else if (lastError) {
            status.textContent = lastError;
        } else if (pending) {
            status.textContent = 'Switching…';
        } else if (!state) {
            status.textContent = 'Waiting for loop controls…';
        } else if (!state.ready) {
            status.textContent = 'Loop controller not reachable.' + (state.last_commanded ? ' Last command: ' + state.last_commanded : '');
        } else if (state.remote === false) {
            status.textContent = 'LOCAL override — use physical switches.';
        } else if (state.locked) {
            status.textContent = 'Antenna selection locked by administrator.';
        } else if (!state.writable) {
            status.textContent = 'Controller writes disabled or override state unknown.';
        } else if (state.access === 'key' && !key()) {
            status.textContent = 'Enter receiver Magic Key to switch antenna.';
        } else {
            const mode = state.modes.find(function (item) { return item.value === state.selected; });
            status.textContent = (mode ? mode.label : (state.selected || 'unknown'))
                + ' (commanded)' + (typeof state.rssi === 'number' ? ' · controller ' + state.rssi + ' dBm' : '');
        }
        status.classList.toggle('k2aam-loop-error', !!lastError);
    }

    function receive(event) {
        if (typeof event.data !== 'string') return;
        let message;
        try { message = JSON.parse(event.data); } catch (error) { return; }
        if (message.type !== 'loop_mode_state') return;
        event.stopImmediatePropagation();
        const value = message.value;
        if (!value || typeof value.supported !== 'boolean') return;
        if (value.supported && !Array.isArray(value.modes)) return;
        state = value;
        lastReply = Date.now();
        if (message.request_id === pendingId && pendingId !== null) {
            pending = 0; pendingId = null;
            lastError = value.error || '';
        } else if (!pending) {
            lastError = value.error || '';
        }
        if (!value.supported) { pending = 0; pendingId = null; }
        render();
    }

    function mount() {
        const settings = document.querySelector('#openwebrx-section-settings');
        if (!settings) return;
        if (typeof Plugins.addSection === 'function') {
            section = Plugins.addSection('k2aam_loop', 'Loop antenna');
            heading = section.previousElementSibling;
            if (typeof Plugins.toggleSection === 'function') {
                const saved = typeof LS !== 'undefined' && LS.has('plugin-section-k2aam_loop');
                if (!saved) Plugins.toggleSection('k2aam_loop', true);
            }
        } else {
            heading = document.createElement('div');
            heading.className = 'openwebrx-section-divider';
            heading.textContent = 'Loop antenna';
            section = document.createElement('div');
            section.className = 'openwebrx-section';
            settings.before(heading, section);
        }
        section.classList.add('k2aam-loop');
        buttons = document.createElement('div');
        buttons.className = 'k2aam-loop-buttons';
        status = document.createElement('div');
        status.className = 'k2aam-loop-status';
        status.setAttribute('role', 'status');
        const note = document.createElement('div');
        note.className = 'k2aam-loop-note';
        note.textContent = 'LZ1AQ crossed loops: A and B have patterns 90° apart; A+B sums both; Vert is the e-field dipole.';
        lockButton = document.createElement('button');
        lockButton.type = 'button'; lockButton.hidden = true;
        lockButton.className = 'k2aam-loop-lock';
        lockButton.addEventListener('click', toggleLock);
        section.append(buttons, status, lockButton, note);
    }

    function tick() {
        if (!section) mount();
        const next = typeof ws !== 'undefined' ? ws : null;
        if (next !== socket) {
            if (socket) socket.removeEventListener('message', receive, true);
            socket = next;
            state = null;
            pending = 0; pendingId = null;
            lastError = '';
            lastReply = 0;
            lastRequest = 0;
            if (socket) socket.addEventListener('message', receive, true);
        }
        const now = Date.now();
        const interval = state && state.supported === false ? 60000 : 3000;
        if (now - lastRequest >= interval && send('getloopmode')) lastRequest = now;
        if (pending && now - pending > 7000) {
            pending = 0; pendingId = null;
            lastError = 'No response to the change. Try again.';
        }
        if (state && state.supported && lastReply && now - lastReply > 12000) {
            state.ready = false; state.selected = null; state.writable = false;
            lastError = 'Loop status is stale. Waiting for the server…';
        }
        render();
    }

    plugin.init = function () {
        if (plugin.timer) return true;
        plugin.timer = window.setInterval(tick, 750);
        tick();
        return true;
    };
}());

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
    plugin._version = 0.1;
    let socket = null;
    let section = null;
    let heading = null;
    let buttons = null;
    let status = null;
    let state = null;
    let lastReply = 0;
    let pending = 0;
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
        if (!state || !state.ready || pending) return;
        lastError = '';
        pending = Date.now();
        if (!send('setloopmode', {mode: mode, key: key()})) {
            pending = 0;
            lastError = 'Connection unavailable.';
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
            !!connected, state && state.ready, !!pending]);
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
                    button.disabled = !connected || !state.ready || !!pending;
                    button.addEventListener('click', function () { select(mode.value); });
                    buttons.appendChild(button);
                });
            }
        }
        if (!connected) {
            status.textContent = 'Receiver disconnected.';
        } else if (lastError) {
            status.textContent = lastError;
        } else if (pending) {
            status.textContent = 'Switching…';
        } else if (!state) {
            status.textContent = 'Waiting for loop controls…';
        } else if (!state.ready) {
            status.textContent = 'Loop controller not reachable.';
        } else {
            const mode = state.modes.find(function (item) { return item.value === state.selected; });
            status.textContent = (mode ? mode.label : (state.selected || 'unknown'))
                + (typeof state.rssi === 'number' ? ' · controller ' + state.rssi + ' dBm' : '');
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
        pending = 0;
        if (value.error) lastError = value.error;
        else if (lastError.startsWith('Loop status is stale.')) lastError = '';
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
        section.append(buttons, status, note);
    }

    function tick() {
        if (!section) mount();
        const next = typeof ws !== 'undefined' ? ws : null;
        if (next !== socket) {
            if (socket) socket.removeEventListener('message', receive, true);
            socket = next;
            state = null;
            pending = 0;
            lastError = '';
            lastReply = 0;
            lastRequest = 0;
            if (socket) socket.addEventListener('message', receive, true);
        }
        const now = Date.now();
        const interval = state && state.supported === false ? 60000 : 3000;
        if (now - lastRequest >= interval && send('getloopmode')) lastRequest = now;
        if (pending && now - pending > 7000) {
            pending = 0;
            lastError = 'No response to the change. Try again.';
        }
        if (state && state.supported && lastReply && now - lastReply > 12000) {
            state.ready = false;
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

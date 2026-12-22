/*
 * K2AAM NR - better noise reduction for OpenWebRX+ (receiver plugin).
 *
 * Replaces what the stock NR button and slider do. Instead of asking the
 * server to run its spectral gate, the audio is cleaned up in the browser by
 * k2aam_nr_worklet.js, spliced in between the OpenWebRX+ audio worklet and
 * the volume control:
 *
 *     audioNode -> [k2aam-nr-processor] -> EQ -> CW peak -> gainNode -> speakers
 *
 * EQ (bass / mid / treble shelves) and the CW peak filter are plain Web
 * Audio biquads. Everything is per listener: it only changes your audio.
 * NR settings (on/off, strength, Notch, Beacon) are remembered separately
 * for SSB, CW, AM and FM. In AM the NR also goes easier on the treble.
 *
 * Any UI that calls UI.toggleNR() / UI.setNR() keeps working unchanged.
 * Two extra buttons are added beside the NR control (under the stock slider,
 * or in the noise reduction group of the K2AAM Dock / Console):
 *
 *     Notch   removes steady tones (heterodynes) in voice modes
 *     Beacon  longer analysis, digs out weak steady carriers
 *     Peak    CW only: narrow filter on the CW tone (follows the passband)
 *     Voice   AI speech noise reduction (RNNoise 0.2) in SSB and AM; the
 *             slider blends in the original audio. Downloaded on first use.
 *     A/B     hold to hear the audio without NR, Notch or Peak
 *     NB      noise blanker for impulse noise. Runs on the server (the K2AAM
 *             fork), per listener, on the radio signal before the filter.
 *             Click to step Off -> NB -> NB W (wide). Shown only when the
 *             server has it. While it is on, a small slider next to it sets
 *             how far above the background a pulse must be (lower = more
 *             aggressive).
 *     Zero    snaps onto a signal and zero-beats it. If a carrier is
 *             already audible it is tuned exactly; otherwise the strongest
 *             signal near the dial is found on the waterfall, tuned to, and
 *             then (CW, USB, LSB) refined by ear to the hertz. In CW the
 *             tone lands on the CW pitch and the display shows the carrier
 *             frequency; in USB / LSB the dial lands on the carrier; in AM
 *             and FM the station is centred. Double-clicking the waterfall
 *             tunes there and then does the same.
 *
 * The EQ panel is built by createAudioPanel(); the K2AAM Dock shows it as
 * "Audio".
 * A custom UI can drive the same things with
 *     Plugins.k2aam_nr.setNotch(true|false)
 *     Plugins.k2aam_nr.setProfile('normal'|'beacon')
 *     Plugins.k2aam_nr.getState()
 *     Plugins.k2aam_nr.zeroBeat()          returns a Promise of the result
 *     Plugins.k2aam_nr.setNB(mode, thresholdDb)
 *
 * If the browser has no AudioWorklet (plain http:// pages, very old
 * browsers) the plugin does nothing and the stock server NR stays in charge.
 *
 * Enable with:  Plugins.load('k2aam_nr');  in plugins/receiver/init.js
 */

Plugins.k2aam_nr._version = 0.92;

// Modes where the audio is already clean, is music, or is not audio at all.
// Everything is bypassed in these.
Plugins.k2aam_nr.BYPASS_MODES = [
    'wfm', 'bcfm', 'iq', 'drm', 'dab', 'hdr',
    'dmr', 'dstar', 'nxdn', 'ysf', 'p25', 'm17', 'freedv', 'tetra', 'radel', 'radeu'
];

// Modes where removing steady tones is wanted. Not CW, where the tone is
// the signal, and not while a digital decoder is selected.
Plugins.k2aam_nr.NOTCH_MODES = ['usb', 'lsb', 'am', 'sam', 'nfm'];

// NR settings are remembered per family of modes.
Plugins.k2aam_nr.FAMILIES = { usb: 'ssb', lsb: 'ssb', cw: 'cw', am: 'am', sam: 'am', nfm: 'fm' };
// Modes where the Voice (RNNoise) engine is offered: speech only.
Plugins.k2aam_nr.VOICE_MODES = ['usb', 'lsb', 'am', 'sam'];

Plugins.k2aam_nr.PROFILES = ['normal', 'beacon', 'voice'];

// Modes where the NR goes easier on the treble (see the worklet's tilt).
Plugins.k2aam_nr.TILT_MODES = ['am', 'sam'];

// Zero-beat works where a carrier is heard as a tone. The number is which
// way the tone moves when the dial moves up: +1 tone goes down (upper side).
Plugins.k2aam_nr.ZERO_MODES = { usb: 1, cw: 1, lsb: -1 };
Plugins.k2aam_nr.ZERO_MIN_SNR = 16;      // dB over the median; plain noise peaks near 10
Plugins.k2aam_nr.ZERO_SETTLE_MS = 1800;  // audio delay plus one measuring window
Plugins.k2aam_nr.SNAP_MIN_DB = 10;       // a signal on the waterfall must stand this far above the floor
Plugins.k2aam_nr.SNAP_CARRIER_DB = 12;   // ...and this far above its surroundings to count as a bare carrier
Plugins.k2aam_nr.VOICE_EDGE_HZ = 200;    // a sideband voice's edge (12 dB down) sits about this far from its carrier

// Range of the NB threshold slider, in dB above the background.
Plugins.k2aam_nr.NB_MIN = 6;
Plugins.k2aam_nr.NB_MAX = 24;

// EQ presets in dB: [bass, mid, treble]
Plugins.k2aam_nr.EQ_PRESETS = {
    'Flat': [0, 0, 0],
    'AM clarity': [-3, 2, 6],
    'SSB voice': [-6, 3, 3],
    'Warm': [4, 0, -4]
};

// small localStorage helpers that never throw
Plugins.k2aam_nr.load = function (key, fallback) {
    try { var v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); }
    catch (e) { return fallback; }
};
Plugins.k2aam_nr.store = function (key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* storage blocked */ }
};

Plugins.k2aam_nr.init = function () {
    var self = this;
    self.node = null;
    self.sent = '';
    self.lastEnabled = null;
    self.notch = LS.has('k2aam_nr_notch') ? LS.loadBool('k2aam_nr_notch') : false;
    var savedProfile = LS.has('k2aam_nr_profile') ? LS.loadStr('k2aam_nr_profile') : 'normal';
    self.profile = self.PROFILES.indexOf(savedProfile) >= 0 ? savedProfile : 'normal';
    self.voiceState = '';   // '', 'loading', 'ready' or 'failed: reason'
    var eq = self.load('k2aam_nr_eq', [0, 0, 0]);
    self.eq = Array.isArray(eq) && eq.length === 3 ? eq.map(Number) : [0, 0, 0];
    self.peak = self.load('k2aam_nr_peak', false) === true;
    self.ab = false;
    self.family = null;
    self.memory = self.load('k2aam_nr_modes', {}) || {};
    // Noise blanker (server side): 0 off, 1 channel, 2 wide
    var nb = Number(self.load('k2aam_nr_nb', 0));
    self.nb = nb === 1 || nb === 2 ? nb : 0;
    var thr = Number(self.load('k2aam_nr_nb_thr', 12));
    self.nbThreshold = thr >= self.NB_MIN && thr <= self.NB_MAX ? thr : 12;
    self.measures = {};
    self.measureId = 0;
    self.zeroBusy = false;
    self.zeroNote = '';
    self.spectrum = null;
    self.hookWaterfall();
    // Double-click on the waterfall: the two clicks have tuned there already.
    document.addEventListener('dblclick', function (e) {
        if (!e.target || !e.target.closest || !e.target.closest('#webrx-canvas-container')) return;
        if (!self.currentMode().secondary) self.zeroBeat({ settle: true });
    });
    self.nbSupported = false;
    self.nbSocket = null;
    setInterval(function () { self.nbTick(); }, 1000);
    self.base = (self._script_loaded || 'static/plugins/receiver/k2aam_nr/k2aam_nr.js')
        .replace(/[^\/]*$/, '');

    // audioEngine is created by openwebrx_init(), which may run after us.
    var tries = 0;
    (function waitForEngine() {
        if (typeof audioEngine !== 'undefined' && audioEngine) {
            audioEngine.onStart(function () { self.attach(); });
        } else if (++tries < 150) {
            setTimeout(waitForEngine, 200);
        } else {
            console.warn('k2aam_nr: audio engine not found, stock NR left in place.');
        }
    })();

    return true;
};

// Insert the NR worklet into the audio chain.
Plugins.k2aam_nr.attach = function () {
    var self = this;
    var ctx = audioEngine.audioContext;
    var source = audioEngine.audioNode;
    var sink = audioEngine.gainNode;

    if (self.node) return;
    if (!ctx || !ctx.audioWorklet || !source || !source.port || !sink) {
        console.info('k2aam_nr: AudioWorklet not available here, stock NR left in place.');
        return;
    }

    ctx.audioWorklet.addModule(self.base + 'k2aam_nr_worklet.js?v=' + self._version).then(function () {
        var node = new AudioWorkletNode(ctx, 'k2aam-nr-processor', {
            numberOfInputs: 1,
            numberOfOutputs: 1,
            outputChannelCount: [2],
            channelCount: 2,
            channelCountMode: 'explicit'
        });
        // EQ: low shelf 250 Hz, peaking 1.2 kHz, high shelf 2.5 kHz
        var bass = ctx.createBiquadFilter(); bass.type = 'lowshelf'; bass.frequency.value = 250;
        var mid = ctx.createBiquadFilter(); mid.type = 'peaking'; mid.frequency.value = 1200; mid.Q.value = 0.8;
        var treble = ctx.createBiquadFilter(); treble.type = 'highshelf'; treble.frequency.value = 2500;
        // CW peak: the dry path drops 12 dB and a band-pass (0 dB at its
        // centre) is mixed in, so the CW tone keeps its loudness while
        // everything around it goes down.
        var dry = ctx.createGain(), bp = ctx.createBiquadFilter(), wet = ctx.createGain();
        bp.type = 'bandpass'; bp.frequency.value = 800; bp.Q.value = 6;
        wet.gain.value = 0;
        source.disconnect(sink);
        source.connect(node);
        node.connect(bass); bass.connect(mid); mid.connect(treble);
        treble.connect(dry); dry.connect(sink);
        treble.connect(bp); bp.connect(wet); wet.connect(sink);
        self.node = node;
        node.port.onmessage = function (m) { self.voiceMessage(m.data || {}); };
        self.filters = { bass: bass, mid: mid, treble: treble, dry: dry, bp: bp, wet: wet, ctx: ctx };
        self.applyEq();
        self.takeOver();
        console.info('k2aam_nr: active, ' + ctx.sampleRate + ' Hz.');
    }).catch(function (e) {
        console.error('k2aam_nr: could not start, stock NR left in place: ' + (e && e.message ? e.message : e));
    });
};

// Which demodulator is selected right now.
Plugins.k2aam_nr.currentMode = function () {
    try {
        var demod = UI.getDemodulator();
        return {
            primary: (demod && demod.get_modulation()) || '',
            secondary: (demod && demod.get_secondary_demod()) || ''
        };
    } catch (e) {
        return { primary: '', secondary: '' };
    }
};

// What the user asked for, and what is actually applied in the current mode.
// The stock slider runs -20..+20; we read it as strength 0..1.
Plugins.k2aam_nr.getState = function () {
    var level = parseFloat(UI.nrThreshold);
    if (isNaN(level)) level = 0;
    var mode = this.currentMode();
    var bypass = this.BYPASS_MODES.indexOf(mode.primary) >= 0;
    var notchOk = !bypass && !mode.secondary && this.profile !== 'beacon'
        && this.NOTCH_MODES.indexOf(mode.primary) >= 0;
    var voiceOk = !bypass && !mode.secondary && this.VOICE_MODES.indexOf(mode.primary) >= 0;
    return {
        mode: mode.secondary || mode.primary,
        decoder: mode.secondary,
        bypass: bypass,
        notchAvailable: notchOk,
        wanted: { enabled: !!UI.nrEnabled, notch: this.notch, profile: this.profile },
        enabled: !!UI.nrEnabled && !bypass,
        notch: this.notch && notchOk,
        profile: this.profile === 'voice' && !voiceOk ? 'normal' : this.profile,
        voiceAvailable: voiceOk,
        strength: Math.min(1, Math.max(0, (level + 20) / 40)),
        level: level,
        family: this.FAMILIES[mode.secondary ? '' : mode.primary] || null,
        tilt: !bypass && this.TILT_MODES.indexOf(mode.primary) >= 0 ? 1 : 0,
        peakAvailable: mode.primary === 'cw' && !mode.secondary,
        peak: this.peak && mode.primary === 'cw' && !mode.secondary,
        ab: this.ab
    };
};

// Point the stock NR controls at the worklet instead of the server.
Plugins.k2aam_nr.takeOver = function () {
    var self = this;
    self.stockUpdateNR = UI.updateNR;
    UI.updateNR = function () { self.apply(); };
    self.apply();
    // follow mode changes
    setInterval(function () { self.apply(); }, 500);
};

Plugins.k2aam_nr.setPeak = function (on) {
    this.peak = !!on;
    this.store('k2aam_nr_peak', this.peak);
    this.apply();
};

// A/B: true while the button is held
Plugins.k2aam_nr.setAB = function (on) {
    this.ab = !!on;
    this.apply();
};

// gains in dB for [bass, mid, treble], each -12..+12
Plugins.k2aam_nr.setEq = function (gains) {
    this.eq = gains.map(function (g) { return Math.max(-12, Math.min(12, Math.round(Number(g) || 0))); });
    this.store('k2aam_nr_eq', this.eq);
    this.applyEq();
    if (this._eqListeners) this._eqListeners.forEach(function (fn) { fn(); });
};

Plugins.k2aam_nr.applyEq = function () {
    var f = this.filters;
    if (!f) return;
    var t = f.ctx.currentTime;
    f.bass.gain.setTargetAtTime(this.eq[0], t, 0.03);
    f.mid.gain.setTargetAtTime(this.eq[1], t, 0.03);
    f.treble.gain.setTargetAtTime(this.eq[2], t, 0.03);
};

// CW peak follows the centre of the current passband.
Plugins.k2aam_nr.applyPeak = function (s) {
    var f = this.filters;
    if (!f) return;
    var on = s.peak && !s.ab, t = f.ctx.currentTime;
    if (on) {
        try {
            var b = UI.getDemodulator().getBandpass();
            var centre = Math.abs((b.low_cut + b.high_cut) / 2);
            if (centre >= 200 && centre <= 3000) f.bp.frequency.setTargetAtTime(centre, t, 0.02);
        } catch (e) { /* keep the last centre */ }
    }
    f.dry.gain.setTargetAtTime(on ? 0.25 : 1, t, 0.02);
    f.wet.gain.setTargetAtTime(on ? 1 : 0, t, 0.02);
};

// Per-mode-family memory of the NR controls. When the family changes, the
// previous family's settings are kept and the new family's are restored.
Plugins.k2aam_nr.followFamily = function (s) {
    if (s.family === this.family) {
        if (s.family) {
            var now = { enabled: s.wanted.enabled, level: s.level, notch: this.notch, profile: this.profile };
            var old = this.memory[s.family];
            if (!old || JSON.stringify(old) !== JSON.stringify(now)) {
                this.memory[s.family] = now;
                this.store('k2aam_nr_modes', this.memory);
            }
        }
        return false;
    }
    this.family = s.family;
    var saved = s.family && this.memory[s.family];
    if (!saved) return false;
    this.notch = !!saved.notch;
    this.profile = this.PROFILES.indexOf(saved.profile) >= 0 ? saved.profile : 'normal';
    if (typeof saved.level === 'number') UI.setNR(saved.level);
    if (!!UI.nrEnabled !== !!saved.enabled) UI.toggleNR(!!saved.enabled);
    return true;
};

Plugins.k2aam_nr.setNotch = function (on) {
    this.notch = !!on;
    LS.save('k2aam_nr_notch', this.notch);
    this.apply();
};

Plugins.k2aam_nr.setProfile = function (profile) {
    this.profile = this.PROFILES.indexOf(profile) >= 0 ? profile : 'normal';
    LS.save('k2aam_nr_profile', this.profile);
    this.apply();
};

// Push the current state to the worklet and the buttons, if it changed.
Plugins.k2aam_nr.apply = function () {
    if (this._applying) return;
    this._applying = true;
    try { this._apply(); } finally { this._applying = false; }
};

Plugins.k2aam_nr._apply = function () {
    var s = this.getState();
    if (this.followFamily(s)) s = this.getState();
    this.applyPeak(s);
    if (s.enabled && s.profile === 'voice' && !this.voiceState) this.loadVoice();
    var msg = { enabled: s.enabled, strength: s.strength, notch: s.notch, profile: s.profile,
                tilt: s.tilt, bypass: s.ab };
    var key = JSON.stringify(msg) + s.bypass + s.notchAvailable + this.notch + s.peak + s.peakAvailable
        + s.voiceAvailable + this.profile + this.voiceState + s.decoder + this.nb + this.nbSupported;
    // what only the buttons show; a change here redraws them without bothering the worklet
    var look = key + '|' + s.mode + this.nbThreshold + this.zeroBusy + this.zeroNote;
    var rebuilt = this.placeButtons();
    if (look === this.shown && !rebuilt) return;

    if (this.node && key !== this.sent) this.node.port.postMessage(msg);
    this.sent = key;
    this.shown = look;

    $('#openwebrx-panel-nr').attr('title', s.bypass
        ? 'Noise reduction is bypassed in ' + s.mode.toUpperCase() + ' mode'
        : 'Noise reduction strength (' + Math.round(s.strength * 100) + '%)');

    $('.k2aam-nr-notch')
        .toggleClass('highlighted rd-active', s.notch)
        .attr('aria-pressed', String(s.notch))
        .toggleClass('disabled', !s.notchAvailable)
        .attr('title', s.notchAvailable
            ? 'Auto-notch: remove steady tones (heterodynes)'
            : (this.profile === 'beacon'
                ? 'Auto-notch is off in beacon mode, where steady tones are the signal'
                : decoderNote || 'Auto-notch works in SSB, AM and FM voice modes only'));
    // why a button is unavailable: a decoder on top of the mode says so plainly
    var decoderNote = s.decoder ? 'Off while the ' + s.decoder.toUpperCase() + ' decoder is running' : '';
    $('.k2aam-nr-peak')
        .toggleClass('highlighted rd-active', s.peak)
        .attr('aria-pressed', String(s.peak))
        .toggleClass('disabled', !s.peakAvailable)
        .attr('title', s.peakAvailable
            ? 'CW peak: narrow filter on the CW tone, follows the passband centre'
            : decoderNote || 'CW peak works in CW mode only');
    var voiceOn = this.profile === 'voice';
    $('.k2aam-nr-voice')
        .toggleClass('highlighted rd-active', voiceOn && s.voiceAvailable)
        .attr('aria-pressed', String(voiceOn))
        .toggleClass('disabled', !s.voiceAvailable)
        .text(voiceOn && this.voiceState === 'loading' ? 'Voice…' : 'Voice')
        .attr('title', !s.voiceAvailable
            ? decoderNote || 'Voice (AI) noise reduction works in SSB and AM only'
            : /^failed/.test(this.voiceState)
                ? 'Voice (AI) could not start (' + this.voiceState.slice(8) + '); the normal NR is used instead'
                : 'Voice: AI speech noise reduction (RNNoise). Removes everything that is not speech. The NR slider blends in the original audio.');
    $('.k2aam-nr-ab').toggleClass('highlighted rd-active', s.ab).attr('aria-pressed', String(s.ab));
    $('.k2aam-nr-nb')
        .toggleClass('highlighted rd-active', this.nb > 0)
        .attr('aria-pressed', String(this.nb > 0))
        .text(this.nb === 2 ? 'NB W' : 'NB')
        .attr('title', this.nb === 0
            ? 'Noise blanker: off. Click for NB (pulses near the tuned signal), again for NB W (wide)'
            : this.nb === 1
                ? 'Noise blanker: NB. Removes slow clicks such as power-line or electric-fence noise. Click for NB W'
                : 'Noise blanker: NB W. Works on the whole received band, so it can also cut fast switching noise. Click to turn off');
    // what is on, for the button that opens the dock's pop-up
    var active = this.summary(s);
    $('.k2aam-nr-menu').text((active ? 'NR: ' + active : 'NR options') + ' \u25b4').toggleClass('rd-active', !!active);
    var thr = $('.k2aam-nr-nbthr');
    if (thr.length) {
        thr.toggle(this.nb > 0);
        $('.k2aam-nr-nbrow').toggle(this.nb > 0);
        thr
            .attr('title', 'Noise blanker threshold: ' + this.nbThreshold + ' dB above the background. '
                + 'Lower catches weaker pulses but may start to touch the signal.');
        thr.not(document.activeElement).val(Math.min(this.NB_MAX, Math.max(this.NB_MIN, this.nbThreshold)));
    }
    var zeroOk = !s.decoder;
    $('.k2aam-nr-zero')
        .toggleClass('disabled', !zeroOk)
        .toggleClass('highlighted rd-active', this.zeroBusy)
        .attr('aria-busy', String(this.zeroBusy))
        .text(this.zeroBusy ? '...' : this.zeroNote || 'Zero')
        .attr('title', !zeroOk
            ? 'Zero is off while a decoder is running'
            : s.mode === 'cw'
                ? 'Zero: snap to the strongest signal near the dial and tune exactly onto its carrier, so the display shows its frequency. Double-clicking the waterfall does this too.'
                : this.ZERO_MODES[s.mode]
                    ? 'Zero: snap to the strongest signal near the dial. A carrier is tuned exactly (its tone drops to zero); a voice signal is placed in the filter. Double-clicking the waterfall does this too.'
                    : 'Zero: snap to the strongest signal near the dial and centre it. Double-clicking the waterfall does this too.');
    $('.k2aam-nr-beacon')
        .toggleClass('highlighted rd-active', s.profile === 'beacon')
        .attr('aria-pressed', String(s.profile === 'beacon'))
        .toggleClass('disabled', s.bypass)
        .attr('title', 'Beacon mode: longer analysis for weak steady carriers. Smears speech and fast CW.');

    // Make sure the server is not also running its own NR on our audio.
    if (s.wanted.enabled !== this.lastEnabled) {
        this.lastEnabled = s.wanted.enabled;
        this.serverNrOff();
    }
};

// The options doing something right now: "Voice", "Voice +1" when there is another, or ''.
Plugins.k2aam_nr.summary = function (s) {
    var on = [];
    if (s.enabled && s.profile !== 'normal') on.push(s.profile === 'voice' ? 'Voice' : 'Beacon');
    if (s.notch) on.push('Notch');
    if (s.peak) on.push('Peak');
    return on.length > 1 ? on[0] + ' +' + (on.length - 1) : on.join('');
};

// The Notch and Beacon buttons. They go wherever the NR control currently
// lives: in the K2AAM Dock / Console noise reduction group when that UI is
// mounted, otherwise on a line of their own under the stock NR slider. The
// dock can be mounted or removed at any time, so this is re-checked on every
// poll and the buttons follow. Returns true when they were (re)built.
Plugins.k2aam_nr.placeButtons = function () {
    var self = this;
    var dockGroup = document.querySelector('#k2aam-dock .rd-nr');
    var $stockLine = $('.openwebrx-nr-toggle').closest('.openwebrx-panel-line');
    // The dock can offer a pop-up for the choices that are set once and left.
    var menu = dockGroup && document.querySelector('.k2aam-nr-options');
    var where = dockGroup ? (menu ? 'dock-menu' : 'dock') : ($stockLine.length ? 'stock' : '');
    var $box = $('.k2aam-nr-buttons');

    if ($box.length && $box.attr('data-where') === where && $box[0].isConnected
        && (!menu || menu.firstChild) && $box.attr('data-nb') === String(this.nbSupported)) return false;
    $('.k2aam-nr-line').remove();
    $box.remove();
    if (menu) $(menu).empty();
    if (!where) return false;

    var kind = where === 'stock' ? 'openwebrx-button' : 'rd-button';
    var button = function (name, text, title) {
        return '<button type="button" class="' + kind + ' k2aam-nr-btn k2aam-nr-' + name + '"'
            + (title ? ' title="' + title + '"' : '') + '>' + text + '</button>';
    };
    var options = [
        ['voice', 'Voice', 'Speech on AM and sideband'],
        ['beacon', 'Beacon', 'Weak, steady carriers'],
        ['notch', 'Notch', 'Removes steady whistles'],
        ['peak', 'Peak', 'Lifts the CW tone'],
        ['ab', 'A/B', 'Hold to hear it without any of this']
    ];
    var threshold = '<input type="range" class="k2aam-nr-nbthr" min="' + this.NB_MIN + '" max="' + this.NB_MAX + '" step="1"'
        + ' aria-label="Noise blanker threshold (dB)">';
    var abTitle = 'Hold to hear the audio without NR, Notch or Peak';
    $box = $(
        '<div class="k2aam-nr-buttons" data-where="' + where + '" data-nb="' + this.nbSupported + '">'
      + (menu ? '' : button('notch', 'Notch') + button('beacon', 'Beacon') + button('voice', 'Voice')
          + button('peak', 'Peak') + button('ab', 'A/B', abTitle))
      + button('zero', 'Zero')
      + (this.nbSupported ? button('nb', 'NB') + threshold : '')
      + '</div>'
    );
    if (menu) {
        options.forEach(function (o) {
            $(menu).append('<div class="k2aam-nr-option">' + button(o[0], o[1], o[0] === 'ab' ? abTitle : '')
                + '<span class="k2aam-nr-hint">' + o[2] + '</span></div>');
        });
        if (this.nbSupported) $(menu).append('<div class="k2aam-nr-option k2aam-nr-nbrow"><span>NB level</span>' + threshold + '</div>');
        // before the pop-up's own button, so that stays last
        $(dockGroup).children('.k2aam-nr-menu').before($box);
    } else if (where === 'dock') {
        $(dockGroup).append($box);
    } else {
        $stockLine.after($('<div class="openwebrx-panel-line k2aam-nr-line"></div>').append($box));
    }
    if (menu) $box = $box.add(menu);
    $box.find('.k2aam-nr-notch').on('click', function () { self.setNotch(!self.notch); });
    $box.find('.k2aam-nr-beacon').on('click', function () {
        self.setProfile(self.profile === 'beacon' ? 'normal' : 'beacon');
    });
    $box.find('.k2aam-nr-peak').on('click', function () { self.setPeak(!self.peak); });
    $box.find('.k2aam-nr-nb').on('click', function () { self.setNB((self.nb + 1) % 3); });
    $box.find('.k2aam-nr-zero').on('click', function () { self.zeroBeat(); });
    // "input" moves the label while dragging; the server is told on release.
    $box.find('.k2aam-nr-nbthr')
        .on('input', function () { self.nbThreshold = Number(this.value); self.apply(); })
        .on('change', function () { self.setNB(self.nb, Number(this.value)); });
    $box.find('.k2aam-nr-voice').on('click', function () {
        self.setProfile(self.profile === 'voice' ? 'normal' : 'voice');
        // turning Voice on implies wanting NR on
        if (self.profile === 'voice' && !UI.nrEnabled) UI.toggleNR(true);
    });
    // A/B is held: pointer or touch down to compare, up (or leaving) to return.
    // Space or Enter held on the focused button does the same.
    var ab = $box.find('.k2aam-nr-ab');
    ab.on('pointerdown', function (e) { e.preventDefault(); try { this.setPointerCapture(e.pointerId); } catch (x) {} self.setAB(true); });
    ab.on('pointerup pointercancel lostpointercapture', function () { self.setAB(false); });
    ab.on('keydown', function (e) { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); self.setAB(true); } });
    ab.on('keyup blur', function () { self.setAB(false); });
    ab.on('contextmenu', function (e) { e.preventDefault(); });
    return true;
};

// --- Zero-beat ---------------------------------------------------------------
// Keep a smoothed copy of the waterfall's spectrum, so Zero can see signals
// that are near the dial but outside the audio filter.
Plugins.k2aam_nr.hookWaterfall = function () {
    var self = this, tries = 0;
    (function wait() {
        if (self.waterfallHooked) return;
        if (typeof waterfall_add !== 'function') { if (++tries < 150) setTimeout(wait, 200); return; }
        var original = waterfall_add;
        self.waterfallHooked = true;
        waterfall_add = function (data) {
            try { self.spectrumLine(data); } catch (e) {}
            return original.apply(this, arguments);
        };
    })();
};

Plugins.k2aam_nr.SPECTRUM_HOLD_MS = 3000;

Plugins.k2aam_nr.spectrumLine = function (data) {
    if (!data || !data.length) return;
    var sp = this.spectrum, now = Date.now();
    var c = typeof center_freq !== 'undefined' ? center_freq : 0, bw = typeof bandwidth !== 'undefined' ? bandwidth : 0;
    if (!sp || sp.db.length !== data.length || sp.center !== c || sp.span !== bw) {
        // new profile, another FFT size or first line: start over
        sp = this.spectrum = { db: Float32Array.from(data), center: c, span: bw, lines: 0, recent: [] };
    }
    // db: a short average, to steady the noise
    var db = sp.db;
    for (var i = 0; i < db.length; i++) db[i] += 0.3 * (data[i] - db[i]);
    sp.lines++;
    // recent: the averages of the last three seconds, so that a voice or a
    // keyed signal is still in the picture between words. Old lines are
    // reused, not thrown away, to keep this from producing garbage.
    var recent = sp.recent, slot = recent.length && now - recent[0].at > this.SPECTRUM_HOLD_MS ? recent.shift() : null;
    if (!slot && recent.length >= 64) slot = recent.shift();
    if (!slot) slot = { at: 0, db: new Float32Array(db.length) };
    slot.at = now; slot.db.set(db);
    recent.push(slot);
};

// The strongest each part of the band has been over the last three seconds.
Plugins.k2aam_nr.heldSpectrum = function () {
    var sp = this.spectrum, now = Date.now();
    var out = Float32Array.from(sp.db);
    sp.recent.forEach(function (line) {
        if (now - line.at > Plugins.k2aam_nr.SPECTRUM_HOLD_MS) return;
        var d = line.db;
        for (var i = 0; i < out.length; i++) if (d[i] > out[i]) out[i] = d[i];
    });
    return out;
};

// Strongest signal on the waterfall within `reach` Hz of `around` (Hz on the
// air). Returns { hz, db, carrier } where db is its height above the local
// floor and carrier says whether it is a bare carrier rather than something
// with width (voice, data); or null when nothing stands out.
Plugins.k2aam_nr.findSignal = function (around, reach) {
    var sp = this.spectrum;
    if (!sp || sp.lines < 3 || !sp.span) return null;
    var db = this.heldSpectrum(), n = db.length, hzPerBin = sp.span / n;
    var bin = function (hz) { return (hz - sp.center) / hzPerBin + n / 2; };
    var b0 = Math.max(2, Math.floor(bin(around - reach))), b1 = Math.min(n - 3, Math.ceil(bin(around + reach)));
    if (b1 - b0 < 4) return null;
    var best = b0, i;
    for (i = b0; i <= b1; i++) if (db[i] > db[best]) best = i;
    // floor: the median over a wider stretch, so one strong signal cannot raise it
    var f0 = Math.max(0, best - Math.max(40, 2 * (b1 - b0))), f1 = Math.min(n - 1, best + Math.max(40, 2 * (b1 - b0)));
    var sorted = Array.prototype.slice.call(db, f0, f1 + 1).sort(function (x, y) { return x - y; });
    var floor = sorted[sorted.length >> 1];
    if (db[best] - floor < this.SNAP_MIN_DB) return null;
    // bare carrier: falls away quickly on both sides (window leakage only)
    var side = function (from, to) { var m = -Infinity; for (var k = from; k <= to; k++) if (k >= 0 && k < n && db[k] > m) m = db[k]; return m; };
    var skirt = Math.max(3, Math.ceil(400 / hzPerBin));
    var carrier = db[best] - Math.max(side(best - skirt - 3, best - skirt), side(best + skirt, best + skirt + 3)) >= this.SNAP_CARRIER_DB;
    var toHz = function (at) { return sp.center + (at - n / 2) * hzPerBin; };
    var num = 0, den = 0, w;
    // as a carrier: centre of the peak and its neighbours, for accuracy between bins
    for (i = best - 2; i <= best + 2; i++) { w = Math.pow(10, db[i] / 10); num += i * w; den += w; }
    var peakHz = toHz(den > 0 ? num / den : best);
    // as something with width: the middle of the unbroken stretch around the
    // peak that stays clear of the floor and within 22 dB of the peak. It may
    // run past the search range (a wide FM signal is still one signal).
    // Weighted by amplitude, not power, so one tall peak inside a voice does
    // not pull the middle onto itself.
    var edge = Math.max(floor + 6, db[best] - 22);
    var lo = best, hi = best, far = Math.ceil(15000 / hzPerBin);
    while (lo > best - far && lo > 1 && db[lo - 1] > edge) lo--;
    while (hi < best + far && hi < n - 2 && db[hi + 1] > edge) hi++;
    num = 0; den = 0;
    for (i = lo; i <= hi; i++) { w = Math.pow(10, db[i] / 20); num += i * w; den += w; }
    var wideHz = toHz(den > 0 ? num / den : best);
    // Its two sides: where it has fallen 12 dB below the peak, read between
    // bins. A sideband voice is strongest and ends most abruptly on the side
    // of its (absent) carrier, so that side says where the carrier is far
    // better than the middle does.
    var cut = Math.max(floor + 5, db[best] - 12), l = best, h = best;
    while (l > best - far && l > 1 && db[l - 1] > cut) l--;
    while (h < best + far && h < n - 2 && db[h + 1] > cut) h++;
    var beyond = function (inside, outside) { var d = db[inside] - db[outside]; return d > 0 ? Math.min(1, (db[inside] - cut) / d) : 0.5; };
    return { hz: carrier ? peakHz : wideHz, peakHz: peakHz, wideHz: wideHz,
             lowHz: toHz(l - beyond(l, l - 1)), highHz: toHz(h + beyond(h, h + 1)), binHz: hzPerBin,
             db: db[best] - floor, carrier: carrier };
};

// Ask the worklet for the strongest steady tone between lo and hi Hz in the
// last ~0.7 s of audio. Resolves to { hz, snrDb } or null.
Plugins.k2aam_nr.measureTone = function (lo, hi) {
    var self = this;
    return new Promise(function (resolve) {
        if (!self.node) return resolve(null);
        var id = ++self.measureId;
        var timer = setTimeout(function () { delete self.measures[id]; resolve(null); }, 1500);
        self.measures[id] = function (found) { clearTimeout(timer); resolve(found); };
        self.node.port.postMessage({ measure: { id: id, lo: lo, hi: hi } });
    });
};

Plugins.k2aam_nr.wait = function (ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
};

// Snap onto a signal and zero-beat it. Resolves to
//     { ok: true, moved: <Hz the dial moved>, how: 'ear' | 'waterfall' | 'both' }
//  or { ok: false, reason: '...' }
//
//  1. By ear: if a steady carrier is already audible in the filter (CW, USB,
//     LSB), tune exactly onto it and stop. Nothing jumps to another signal.
//  2. Otherwise look at the waterfall for the strongest signal near the dial
//     and tune to it. That is as exact as the waterfall's resolution.
//  3. Then refine by ear where a carrier can be heard as a tone: always in
//     CW; in USB / LSB when the signal is a bare carrier, by parking it at
//     1 kHz for one measurement.
//
// options.settle: the frequency was changed a moment ago (a click), so wait
// for that audio to arrive before listening.
Plugins.k2aam_nr.zeroBeat = function (options) {
    var self = this, o = options || {};
    var fail = function (reason) { return { ok: false, reason: reason }; };
    if (self.zeroBusy) return Promise.resolve(fail('already measuring'));
    var mode = self.currentMode(), side = self.ZERO_MODES[mode.primary] || 0;
    if (mode.secondary) return Promise.resolve(fail('Zero is off while a decoder is running'));
    var demod = UI.getDemodulator();
    if (!demod) return Promise.resolve(fail('the receiver is not ready yet'));
    var cw = mode.primary === 'cw';
    var byEar = !!side && !!self.node;          // a carrier can be heard as a tone, and audio is running
    var target = cw ? UI.getCwOffset() : 0;     // where the tone should end up
    var settle = self.ZERO_SETTLE_MS;
    var startDial = UI.getFrequency(), original = demod.getBandpass(), widened = false;
    var centre = function () { return typeof center_freq !== 'undefined' ? center_freq : 0; };

    // audio range the current filter lets through
    var range = function () {
        var b = demod.getBandpass();
        var lo = Math.min(Math.abs(b.low_cut), Math.abs(b.high_cut)), hi = Math.max(Math.abs(b.low_cut), Math.abs(b.high_cut));
        if (b.low_cut < 0 && b.high_cut > 0) lo = 0;   // filter spans zero
        return { lo: Math.max(40, lo), hi: hi };
    };
    var stillHere = function () {
        var m = self.currentMode();
        return m.primary === mode.primary && !m.secondary && UI.getDemodulator() === demod;
    };
    // A carrier heard in the filter, or null. In sideband the filter also
    // holds voices and music, whose notes can stand out as far as a carrier
    // does, so there it must also be one sharp line that stays put.
    var look = function () {
        if (!byEar) return Promise.resolve(null);
        var r = range();
        return self.measureTone(r.lo, r.hi).then(function (found) {
            if (!found || found.snrDb < self.ZERO_MIN_SNR) return null;
            return cw || found.steady ? found : null;
        });
    };
    // put the tone that was heard at `found.hz` onto `to` Hz
    var move = function (found, to) {
        var shift = Math.round(side * (found.hz - to));
        if (shift) demod.set_offset_frequency(demod.get_offset_frequency() + shift);
        return shift;
    };
    var restore = function () {
        if (widened && stillHere()) demod.setBandpass(original);
        widened = false;
    };
    // CW filters are narrow; open the filter for one measurement
    var lookWide = function () {
        if (!cw || !byEar || !stillHere()) return Promise.resolve(null);
        widened = true;
        demod.setBandpass({ low_cut: Math.max(100, target - 700), high_cut: target + 700 });
        return self.wait(settle).then(function () { return look(); }).then(function (found) { restore(); return found; });
    };
    // CW: the tone is still audible after a move, so check the result and
    // take out what is left. How long retuned audio takes to arrive depends
    // on the connection, so watch for the tone to leave its old place before
    // trusting a new reading; acting on stale audio would correct twice.
    var polish = function (found, shift) {
        if (!cw || Math.abs(shift) < 3) return Promise.resolve();
        var tries = 0;
        var watch = function () {
            return self.wait(300).then(function () { return look(); }).then(function (now) {
                if (!stillHere()) return;
                var arrived = now && Math.abs(now.hz - target) < Math.abs(now.hz - found.hz);
                if (!arrived) return ++tries < 16 ? watch() : undefined;   // ~5 s, then keep the first move
                return self.wait(900).then(function () { return look(); }).then(function (again) {
                    if (again && stillHere() && Math.abs(again.hz - target) < Math.abs(shift) / 2 + 3) move(again, target);
                });
            });
        };
        return watch();
    };
    var done = function (how) {
        return function () { return { ok: true, moved: UI.getFrequency() - startDial, how: how }; };
    };
    // a carrier is heard: tune exactly onto it
    var finishByEar = function (found, how) {
        return polish(found, move(found, target)).then(done(how));
    };

    // Step 2 and 3: nothing audible, so go by the waterfall.
    var snap = function () {
        var sig = self.findSignal(startDial, cw ? 2500 : 5000);
        // Something with width, such as a voice: put its middle in the middle of the filter.
        // A sideband voice has no carrier to measure. Its speech starts about
        // 300 Hz from where the carrier would be, and that side of the signal
        // is its strongest and sharpest, so the dial goes just outside that
        // edge: below it in USB, above it in LSB. (The middle of the signal is
        // no guide: speech is much stronger at its low end, which pulls the
        // middle several hundred hertz towards the carrier.)
        // This is good to a couple of hundred hertz, so a voice that is
        // already about there stays where the ear put it.
        var placeVoice = function () {
            var edge = side > 0 ? sig.lowHz : sig.highHz;
            // coarse waterfall bins smear the edge outwards by about a bin; allow for it
            var inset = self.VOICE_EDGE_HZ - 1.1 * Math.max(0, sig.binHz - 150);
            var want = Math.round((edge - side * inset) / 10) * 10 - centre();
            if (Math.abs(want - (startDial - centre())) < Math.max(400, sig.binHz)) want = startDial - centre();
            demod.set_offset_frequency(want);
        };
        if (!sig) {
            // no waterfall picture, or nothing stands out on it; CW can still try a wider listen
            return lookWide().then(function (found) {
                if (!stillHere()) return fail('the mode changed');
                return found ? finishByEar(found, 'ear') : fail('no signal stands out near the dial');
            });
        }
        var rounded = Math.round(sig.hz / 10) * 10;
        if (cw) {
            UI.setFrequency(sig.hz, false);       // applies the CW pitch offset itself
            if (!byEar) return done('waterfall')();
            return self.wait(settle).then(function () { return look(); }).then(function (found) {
                return found || lookWide();
            }).then(function (found) {
                if (!stillHere()) return fail('the mode changed');
                return found ? finishByEar(found, 'both') : done('waterfall')();
            });
        }
        if (side && sig.carrier && byEar) {
            // Park the carrier at about 1 kHz of audio, read it exactly, then put the dial on it.
            var r = range(), park = Math.min(Math.max(1000, r.lo + 250), Math.max(r.lo + 250, r.hi - 250));
            demod.set_offset_frequency(sig.hz - centre() - side * park);
            return self.wait(settle).then(function () { return look(); }).then(function (found) {
                if (!stillHere()) return fail('the mode changed');
                if (found) { move(found, 0); return done('both')(); }
                // No carrier there after all: a peak in a voice looked like one. Treat it as a voice.
                placeVoice();
                return done('waterfall')();
            });
        }
        if (side) {
            placeVoice();
            return done('waterfall')();
        }
        // AM, FM and the rest: the carrier belongs on the dial
        demod.set_offset_frequency(rounded - centre());
        return done('waterfall')();
    };

    self.zeroBusy = true; self.zeroNote = ''; self.apply();
    var run = (o.settle && byEar ? self.wait(settle) : Promise.resolve()).then(function () {
        return look();
    }).then(function (found) {
        if (!stillHere()) return fail('the mode changed');
        return found ? finishByEar(found, 'ear') : snap();
    }).catch(function (e) {
        restore();
        return fail(String(e && e.message || e));
    });
    return run.then(function (result) {
        restore();
        self.zeroBusy = false;
        self.zeroNote = result.ok ? (result.moved > 0 ? '+' : '') + self.shortHz(result.moved) : 'none';
        self.apply();
        setTimeout(function () { self.zeroNote = ''; self.apply(); }, 2500);
        if (!result.ok) console.info('k2aam_nr: zero: ' + result.reason);
        return result;
    });
};

// "+37 Hz", "-1.25 kHz"
Plugins.k2aam_nr.shortHz = function (hz) {
    return Math.abs(hz) < 1000 ? hz + ' Hz' : (hz / 1000).toFixed(2) + ' kHz';
};

// --- Noise blanker (server side, K2AAM fork) ---------------------------------
// The browser only asks for it. A server without the feature ignores the
// request and never answers, and the button then stays hidden.
Plugins.k2aam_nr.setNB = function (mode, thresholdDb) {
    this.nb = mode === 1 || mode === 2 ? mode : 0;
    if (typeof thresholdDb === 'number' && thresholdDb >= 3 && thresholdDb <= 40) {
        this.nbThreshold = thresholdDb;
        this.store('k2aam_nr_nb_thr', thresholdDb);
    }
    this.store('k2aam_nr_nb', this.nb);
    this.sendNB();
    if (this.node) this.apply();
};

Plugins.k2aam_nr.sendNB = function () {
    try {
        if (typeof ws !== 'undefined' && ws && ws.readyState === 1) {
            ws.send(JSON.stringify({
                'type': 'k2aam_nb',
                'params': { 'mode': this.nb, 'threshold': this.nbThreshold }
            }));
        }
    } catch (e) { /* not connected; nbTick sends it again on the next connection */ }
};

// Runs once a second: on every new connection, listen for the server's answer
// and tell it what this listener wants.
Plugins.k2aam_nr.nbTick = function () {
    var self = this;
    if (typeof ws === 'undefined' || !ws || ws.readyState !== 1 || ws === self.nbSocket) return;
    self.nbSocket = ws;
    ws.addEventListener('message', function (event) {
        if (typeof event.data !== 'string' || event.data.indexOf('k2aam_nb') < 0) return;
        try {
            var data = JSON.parse(event.data);
            var answer = data.type === 'config' && data.value && data.value.k2aam_nb;
            if (!answer) return;
            var supported = answer.supported === true;
            if (supported !== self.nbSupported) {
                self.nbSupported = supported;
                if (self.node) self.apply();
            }
        } catch (e) { /* not ours */ }
    });
    self.sendNB();
};

Plugins.k2aam_nr.serverNrOff = function () {
    try {
        if (typeof ws !== 'undefined' && ws && ws.readyState === 1) {
            ws.send(JSON.stringify({
                'type': 'connectionproperties',
                'params': { 'nr_enabled': false }
            }));
        }
    } catch (e) { /* not connected yet; the server default is off */ }
};

// Live tuning from the browser console, for adjusting by ear. Example:
//     Plugins.k2aam_nr.tune({ ddAlphaBase: 0.98 })
// Settings last until the page is reloaded. See the README for the names.
Plugins.k2aam_nr.tune = function (values) {
    if (!this.node) return 'k2aam_nr is not active';
    this.node.port.postMessage({ tune: values });
    return 'ok';
};

// EQ panel for the K2AAM Dock ("Audio"). Returns { node, destroy() }.
Plugins.k2aam_nr.createAudioPanel = function () {
    var self = this;
    var node = document.createElement('div');
    node.className = 'k2aam-nr-audio';
    var names = ['Bass', 'Mid', 'Treble'], sliders = [], values = [];
    var presets = document.createElement('div');
    presets.className = 'k2aam-nr-presets';
    Object.keys(self.EQ_PRESETS).forEach(function (name) {
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'rd-button'; b.textContent = name;
        b.addEventListener('click', function () { self.setEq(self.EQ_PRESETS[name]); });
        presets.append(b);
    });
    node.append(presets);
    names.forEach(function (name, i) {
        var row = document.createElement('label');
        row.className = 'k2aam-nr-eq-row';
        var label = document.createElement('span'); label.textContent = name;
        var input = document.createElement('input');
        input.type = 'range'; input.min = '-12'; input.max = '12'; input.step = '1';
        input.setAttribute('aria-label', name + ' (dB)');
        var value = document.createElement('span'); value.className = 'k2aam-nr-eq-value';
        input.addEventListener('input', function () {
            var g = self.eq.slice(); g[i] = Number(input.value); self.setEq(g);
        });
        row.append(label, input, value);
        node.append(row);
        sliders.push(input); values.push(value);
    });
    var note = document.createElement('p');
    note.className = 'rd-note';
    note.textContent = 'Only your audio changes. Bass shelf at 250 Hz, mid at 1.2 kHz, treble shelf at 2.5 kHz. '
        + 'AM clarity helps when NR makes AM sound muffled.';
    node.append(note);
    function render() {
        self.eq.forEach(function (g, i) {
            sliders[i].value = String(g);
            values[i].textContent = (g > 0 ? '+' : '') + g + ' dB';
        });
    }
    self._eqListeners = self._eqListeners || [];
    self._eqListeners.push(render);
    render();
    return {
        node: node,
        destroy: function () {
            self._eqListeners = self._eqListeners.filter(function (fn) { return fn !== render; });
            node.remove();
        }
    };
};

// Fetch and compile rnnoise.wasm (about 1 MB) the first time Voice is used,
// then hand the compiled module to the audio worklet.
Plugins.k2aam_nr.loadVoice = function () {
    var self = this;
    if (!self.node || self.voiceState) return;
    self.voiceState = 'loading';
    var url = self.base + 'rnnoise.wasm?v=' + self._version;
    fetch(url).then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.arrayBuffer();
    }).then(function (bytes) {
        return WebAssembly.compile(bytes);
    }).then(function (module) {
        self.node.port.postMessage({ rnnoise: module });
    }).catch(function (e) {
        self.voiceMessage({ voiceError: e && e.message ? e.message : String(e) });
    });
};

Plugins.k2aam_nr.voiceMessage = function (d) {
    if (d.measured) {
        var waiting = this.measures[d.measured.id];
        delete this.measures[d.measured.id];
        if (waiting) waiting(d.measured.found || null);
        return;
    }
    if (d.voiceReady) {
        this.voiceState = 'ready';
        console.info('k2aam_nr: Voice (RNNoise 0.2) ready.');
    } else if (d.voiceError) {
        this.voiceState = 'failed: ' + d.voiceError;
        console.error('k2aam_nr: Voice could not start: ' + d.voiceError);
    } else {
        return;
    }
    this.sent = '';
    this.shown = '';
    this.apply();
};

'use strict';
// The receiver reports raw, averaged linear power converted to dB. Never mix in browser offsets.
function labExport(rows) {
    const keys = ['utc','profile','key','center','rate','port','rfgr','ifgr','at','quiet','signal','noise','delta','offset','reference','correction','scheduled'];
    function cell(v) {
        if (typeof v === 'string' && /^[\s]*[=+@-]/.test(v)) v = "'" + v;
        return '"' + String(v ?? '').replaceAll('"', '""') + '"';
    }
    const lines = rows.map(r => keys.map(k => cell(k === 'utc' ? new Date(r.t * 1000).toISOString() : r[k])).join(','));
    const a = el('a');
    a.href = URL.createObjectURL(new Blob([[keys.join(','), ...lines].join('\r\n')], {type:'text/csv'}));
    a.download = 'RadioOps-receiver-lab.csv';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

function labResults(out, rows) {
    const last = rows[0], when = r => new Date(r.t * 1000).toLocaleString();
    out.replaceChildren();
    if (!last) {
        out.append(el('p', 'small', 'No samples yet. Choose a steady signal and a nearby clear channel in the active profile.'));
        return;
    }
    const card = el('section', 'lab-card'), facts = el('dl', 'facts');
    card.append(el('p', 'small', 'Latest  ·  ' + when(last) + '  ·  ' + last.profile + '  ·  ' + last.at/1000 + ' kHz'));
    for (const [key, value] of [['Channel difference', signed(last.delta) + ' dB'], ['Signal + noise', last.signal.toFixed(1) + ' dB'],
        ['Quiet channel', last.noise.toFixed(1) + ' dB'], ['RF state', last.rfgr ?? 'Unknown'], ['IF reduction', last.ifgr ?? 'Unknown'],
        ['Port', last.port ?? 'Unknown']]) {
        const c = el('div'); c.append(el('dt', '', key), el('dd', '', value)); facts.append(c);
    }
    card.append(facts, el('p', 'small', 'Raw meter readings • AM 6 kHz • ' + last.quiet/1000 + ' kHz reference • Configured gain, no hardware readback'));
    if (last.reference != null) {
        const check = last.offset == null ? 'No profile offset reported.' :
            'With the current offset the meter error is ' + signed(last.signal + last.offset - last.reference) + ' dB.';
        card.append(el('p', 'verdict', 'Suggested absolute offset ' + signed(last.correction) + ' dB. ' + check + ' Nothing applied.'));
    }
    out.append(card);
    const air = rows.filter(r => r.reference == null);
    if (air.length) {
        const first = air[0], groups = new Map();
        for (const r of air) {
            if (['at','quiet','key','center','rate','port'].some(k => r[k] !== first[k])) continue;
            const key = (r.rfgr ?? '?') + ' / ' + (r.ifgr ?? '?');
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(r.delta);
        }
        const stats = Array.from(groups, ([key, ds]) => {
            ds.sort((a,b) => a-b);
            const n = ds.length;
            return [key, n, (ds[Math.floor(n/2)] + ds[Math.floor((n-1)/2)])/2];
        }).sort((a,b) => b[2]-a[2]);
        out.append(el('h2','gap','Gain comparison'), el('p','small gap', first.profile + ' • ' + first.at/1000 + ' vs ' + first.quiet/1000 +
            ' kHz • Same port and passband. Repeat each setting across fading. Unknown or automatic settings may vary.'),
            tableOf(['RF / IF','Samples','Median difference'], stats.map(([k,n,d]) => [k,n,signed(d)+' dB'])));
    }
    if (air.length) {
        const base = air[0], hours = Array.from({length:24}, () => []);
        for (const r of air) {
            if (['at','quiet','key','center','rate','port','rfgr','ifgr'].every(k => r[k] === base[k]))
                hours[new Date(r.t * 1000).getHours()].push(r.noise);
        }
        const medians = hours.map(ds => {
            ds.sort((a,b) => a-b);
            const n = ds.length;
            return n ? (ds[Math.floor(n/2)] + ds[Math.floor((n-1)/2)])/2 : null;
        });
        const valid = medians.filter(n => n !== null);
        if (valid.length > 1) {
            const chart = el('div','lab-hours'), low = Math.floor(Math.min(...valid))-2;
            const high = Math.ceil(Math.max(...valid))+1, label = el('p','small');
            medians.forEach((n,i) => {
                const col = el('button'), bar = el('span');
                bar.style.height = n === null ? '0' : (100*(n-low)/(high-low))+'%';
                col.append(bar); col.disabled = n === null;
                if (n !== null) {
                    col.title = String(i).padStart(2,'0')+':00 · '+n.toFixed(1)+' dB · '+hours[i].length+' samples';
                    col.setAttribute('aria-label',col.title);
                    col.onclick = () => { label.textContent = col.title; };
                } else col.setAttribute('aria-label',i+' h, no data');
                chart.append(col);
            });
            label.textContent = 'Select a bar for the median and sample count.';
            out.append(el('h2','gap','Quiet channel by hour'), el('p','small',base.quiet/1000 +
                ' kHz • Latest on-air gain settings • Browser time • '+ low + ' to ' + high + ' dB'),
                chart, el('p','small lab-axis','00:00 to 23:00, one bar per hour'), label);
        }
    }
    const download = el('button','','Export CSV');
    download.onclick = () => labExport(rows);
    out.append(el('h2','gap','Recent measurements'), download,
        tableOf(['Local time','Signal kHz','Quiet kHz','RF / IF','Δ dB','Source','Offset dB'], rows.slice(0,50).map(r =>
            [when(r), r.at/1000, r.quiet/1000, (r.rfgr ?? '?') + ' / ' + (r.ifgr ?? '?'), signed(r.delta),
             r.reference != null ? 'SMG ' + r.reference : r.scheduled ? 'Timer' : 'Manual', r.correction])));
}

pages.lab = {
    build(box) {
        if (!state.terminal) return box.append(el('p','','Receiver Lab requires RadioOps terminal access.'));
        const site = el('select'), mode = el('select'), at = el('input'), quiet = el('input'), level = el('input');
        for (const r of state.receivers) site.add(new Option(r.name, r.name));
        if (!site.length) return box.append(el('p','','Add a receiver in Settings first.'));
        mode.add(new Option('On air','air')); mode.add(new Option('SMG calibration','smg'));
        const fields = el('div','lab-fields'), tools = el('div','filters'), out = el('div'), notice = el('p','small gap');
        const plan = el('p','small gap'), hint = el('p','small gap');
        notice.setAttribute('role','status');
        for (const [label, input, value] of [['Receiver',site],['Source',mode],['Signal · kHz',at,'14200'],['Quiet · kHz',quiet,'14210'],['Input · dBm',level,'-73']]) {
            const field = el('label','small',label);
            input.setAttribute('aria-label', label);
            if (value) { input.type = 'text'; input.inputMode = 'decimal'; input.value = value; }
            field.append(input); fields.append(field);
        }
        const run = el('button','main','Measure pair'), timer = el('button','','Log every 15 min'), stop = el('button','','Stop logging'), refresh = el('button','','Refresh');
        tools.append(run,timer,stop,refresh);
        box.append(el('h2','gap','Receiver Lab'), el('p','small gap','Uses one temporary listener on the active profile. No changes to the receiver, gain or antenna.'),
                   fields,hint,tools,plan,notice,out);
        let busy = false, active = null, alive = true;
        function explain() {
            const smg = mode.value === 'smg';
            level.parentElement.hidden = !smg; timer.hidden = smg; stop.hidden = !active;
            hint.textContent = smg ? 'Stop logging and disable bias-T. Connect a known unmodulated tone directly, with fixed gain. Enter the level at the SDR input. A shared receiver will lose antenna reception during this test.' :
                'Choose a clear comparison channel. Samples are sequential, 2 seconds each. The difference includes fading and interference. Change gain manually between runs.';
            run.disabled = busy || (smg && !!active);
        }
        const request = async (action, silent=false) => {
            if (busy || !alive) return;
            const hz = input => Math.round(Number(input.value.trim().replace(',', '.')) * 1000);
            const data = {action, names:[site.value], at:hz(at), quiet:hz(quiet)};
            if (action === 'sample' && mode.value === 'smg') {
                data.reference = Number(level.value);
                if (!(data.reference >= -120 && data.reference <= -40)) {
                    notice.textContent = 'Enter a reference between −120 and −40 dBm.'; return;
                }
            }
            busy = true;
            const controls = [...fields.querySelectorAll('select,input'),...tools.children];
            if (!silent) {
                controls.forEach(c => c.disabled = true);
                notice.textContent = action === 'sample' ? 'Measuring both channels…' : 'Loading…';
            }
            const name = site.value;
            try {
                const reply = await call('/api/lab', data);
                if (!alive || name !== site.value) return;
                active = reply.plan;
                plan.textContent = active ? 'Logging ' + active.map(n => n/1000).join(' / ') + ' kHz every 15 min. Skips unavailable profiles.' : 'Automatic logging off';
                if (active && reply.skipped) plan.textContent += ' Last sample skipped. ' + reply.skipped;
                if (!silent) notice.textContent = '';
                labResults(out,reply.rows);
            } catch (e) { notice.textContent = e.message; }
            finally {
                busy = false; controls.forEach(c => c.disabled = false); explain();
                if (alive && name !== site.value) request('history');
            }
        };
        site.onchange = () => { active = null; plan.textContent = ''; out.replaceChildren(); request('history'); };
        mode.onchange = explain; run.onclick = () => request('sample'); timer.onclick = () => request('schedule');
        stop.onclick = () => request('stop'); refresh.onclick = () => request('history');
        this.tick = () => { if (active) request('history',true); };
        this.leave = () => { alive = false; this.tick = null; };
        explain(); request('history');
    }
};

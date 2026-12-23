'use strict';
// Colors belong to the receiver, by its place in the list, and stay when others are hidden.
const SERIES = ['#3987e5', '#199e70', '#c98500'];
const NS = 'http://www.w3.org/2000/svg';
const METRICS = [
    ['cpu', 'CPU', '%', 100], ['listeners', 'Listeners', '', 4], ['temp', 'Temperature', '°C', 80],
    ['memory', 'Memory', '%', 100], ['up', 'Network out', 'Mbit/s', 1, 1000], ['down', 'Network in', 'Mbit/s', 1, 1000]
];

function svg(tag, attributes) {
    const node = document.createElementNS(NS, tag);
    for (const key in attributes) node.setAttribute(key, attributes[key]);
    return node;
}
function niceTop(value) {
    const size = 10 ** Math.floor(Math.log10(value));
    return [1, 2, 4, 5, 10].map(n => n * size).find(n => n >= value - 1e-9);
}
function figure(value, unit, whole) {
    if (value === null || value === undefined) return '–';
    const text = whole || value >= 100 || Number.isInteger(value) ? Math.round(value) : value.toFixed(1);
    return text + (unit === '%' ? '%' : unit ? ' ' + unit : '');
}
function clock(t, hours) {
    return new Date(t * 1000).toLocaleString([], hours > 24 ? {weekday: 'short', hour: 'numeric'} : {hour: 'numeric', minute: '2-digit'});
}

function chart(box, title, unit, least, series, data, hours, range) {
    const W = Math.max(240, box.clientWidth - 32), H = 170, left = 40, right = 8, top = 10, bottom = 24;
    const all = series.flatMap(s => s.values.filter(v => v !== null));
    const min = range ? range[0] : 0, max = range ? range[1] : niceTop(Math.max(least, ...all));
    const x = t => left + (t - data.from) / (data.to - data.from) * (W - left - right), y = v => top + (1 - (Math.min(max, Math.max(min, v)) - min) / (max - min)) * (H - top - bottom);
    const head = el('div', 'charthead'); head.append(el('h3', '', title + (unit && unit !== '%' ? ', ' + unit : '')));
    if (series.length === 1) {
        const last = series[0].values.filter(v => v !== null).pop();
        head.append(el('span', '', figure(last, unit === '%' ? unit : '', title === 'Listeners')));
    }
    const art = svg('svg', {width: W, height: H, role: 'img', 'aria-label': title + ' over time. The numbers are in the table below.'});
    for (let i = 0; i <= 2; i++) {
        const v = min + (max - min) * i / 2;
        art.append(svg('line', {x1: left, x2: W - right, y1: y(v), y2: y(v), class: i ? 'grid' : 'base'}));
        const label = svg('text', {x: left - 7, y: y(v) + 4, 'text-anchor': 'end'}); label.textContent = +v.toFixed(2) + (unit === '%' ? '%' : ''); art.append(label);
    }
    const ticks = W < 420 ? 3 : 5;
    for (let i = 0; i < ticks; i++) {
        const t = data.from + (data.to - data.from) * i / (ticks - 1);
        const label = svg('text', {x: x(t), y: H - 6, 'text-anchor': i === 0 ? 'start' : i === ticks - 1 ? 'end' : 'middle'});
        label.textContent = i === ticks - 1 ? 'now' : clock(t, hours); art.append(label);
    }
    for (const s of series) {
        let path = '', before = null;
        s.t.forEach((t, i) => {
            const v = s.values[i];
            if (v === null) { before = null; return; }
            const joined = before !== null && t - before <= data.step * 3.5;
            path += (joined ? 'L' : 'M') + x(t).toFixed(1) + ' ' + y(v).toFixed(1);
            if (!joined && (i + 1 >= s.t.length || s.t[i + 1] - t > data.step * 3.5)) path += 'h.1';    // a lonely point stays visible
            before = t;
        });
        art.append(svg('path', {d: path || 'M0 0', stroke: s.color, class: 'line'}));
    }
    if (!all.length) { const none = svg('text', {x: W / 2, y: H / 2, 'text-anchor': 'middle'}); none.textContent = 'Nothing measured yet'; art.append(none); }
    const cross = svg('line', {y1: top, y2: H - bottom, class: 'cross', visibility: 'hidden'}); art.append(cross);
    const dots = series.map(s => { const dot = svg('circle', {r: 4, fill: s.color, class: 'dot', visibility: 'hidden'}); art.append(dot); return dot; });
    const tip = el('div', 'tip'); tip.hidden = true;
    const hide = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); dots.forEach(d => d.setAttribute('visibility', 'hidden')); };
    const show = event => {
        const at = data.from + (event.clientX - art.getBoundingClientRect().left - left) / (W - left - right) * (data.to - data.from);
        let best = null;
        series.forEach(s => s.t.forEach((t, i) => { if (s.values[i] !== null && (best === null || Math.abs(t - at) < Math.abs(best - at))) best = t; }));
        if (best === null) return hide();
        cross.setAttribute('x1', x(best)); cross.setAttribute('x2', x(best)); cross.setAttribute('visibility', 'visible');
        const rows = [el('b', '', clock(best, hours > 24 ? hours : 1))];
        series.forEach((s, i) => {
            const n = s.t.indexOf(best), v = n < 0 ? null : s.values[n];
            dots[i].setAttribute('visibility', v === null ? 'hidden' : 'visible');
            if (v === null) return;
            dots[i].setAttribute('cx', x(best)); dots[i].setAttribute('cy', y(v));
            const row = el('div'), key = el('i'); key.style.background = s.color;
            row.append(key, series.length > 1 ? s.name + ' ' : '', figure(v, unit, title === 'Listeners')); rows.push(row);
        });
        tip.replaceChildren(...rows); tip.hidden = false;
        tip.style.left = Math.max(0, Math.min(W - tip.offsetWidth, x(best) + (x(best) > W / 2 ? -tip.offsetWidth - 10 : 10))) + 16 + 'px';
    };
    art.addEventListener('pointermove', show); art.addEventListener('pointerdown', show); art.addEventListener('pointerleave', hide);
    box.replaceChildren(head, art, tip);
}

function graphPanel(place, names) {
    const bar = el('div', 'filters'), legend = el('div', 'legend'), grid = el('div', 'charts'), table = el('details'), hidden = new Set();
    const panel = {hours: +(panelHours.value || 24), loaded: false, data: null};
    const ranges = [[1, 'Last hour'], [24, 'Last day'], [168, 'Last week']].map(([hours, text]) => {
        const b = el('button', '', text); b.onclick = () => { panel.hours = panelHours.value = hours; press(); panel.load(); }; b.hours = hours; return b;
    });
    const press = () => ranges.forEach(b => b.setAttribute('aria-pressed', b.hours === panel.hours));
    press(); bar.append(...ranges); place.append(bar, legend, grid, table);
    const boxes = METRICS.map(() => { const b = el('div', 'chart'); grid.append(b); return b; });
    panel.draw = () => {
        const data = panel.data, list = names();
        if (!data) return;
        const color = name => SERIES[Math.max(0, state.receivers.findIndex(r => r.name === name)) % SERIES.length];
        legend.replaceChildren(...(list.length < 2 ? [] : list.map(name => {
            const b = el('button'), key = el('i'); key.style.background = color(name); b.append(key, name);
            b.setAttribute('aria-pressed', !hidden.has(name));
            b.onclick = () => { hidden.has(name) ? hidden.delete(name) : hidden.add(name); panel.draw(); };
            return b;
        })));
        const series = (field, by) => list.filter(n => !hidden.has(n) && data.names[n]).map(n => ({
            name: n, color: color(n), t: data.names[n].t, values: data.names[n][field].map(v => v === null ? null : v / (by || 1))}));
        METRICS.forEach(([field, title, unit, least, by], i) => chart(boxes[i], title, unit, least, series(field, by), data, panel.hours));
        const rows = el('table'), first = el('tr');
        ['', ...(list.length > 1 ? ['Receiver'] : []), 'Lowest', 'Average', 'Highest'].forEach(t => first.append(el('th', '', t))); rows.append(first);
        METRICS.forEach(([field, title, unit, , by]) => series(field, by).forEach(s => {
            const v = s.values.filter(n => n !== null), tr = el('tr');
            tr.append(el('td', '', title), ...(list.length > 1 ? [el('td', '', s.name)] : []),
                ...(v.length ? [Math.min(...v), v.reduce((a, b) => a + b, 0) / v.length, Math.max(...v)] : [null, null, null]).map(n => el('td', 'n', figure(n, unit))));
            rows.append(tr);
        }));
        table.replaceChildren(table.querySelector('summary') || el('summary', '', 'As a table'), rows);
    };
    panel.load = async () => {
        const list = names(), hours = panel.hours;
        if (!list.length) return;
        panel.loaded = true;
        try {
            const data = await call('/api/history?hours=' + hours + list.map(n => '&name=' + encodeURIComponent(n)).join(''));
            if (panel.hours !== hours || !place.isConnected) return;
            panel.data = data;
            if (!grid.querySelector('.tip:not([hidden])')) panel.draw();
        } catch (e) { problem(e.message); }
    };
    let width = 0;
    new ResizeObserver(() => { if (grid.clientWidth !== width) { width = grid.clientWidth; panel.draw(); } }).observe(grid);
    if (state) panel.load();
    return panel;
}
const panelHours = {value: 24};

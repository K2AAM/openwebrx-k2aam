// Opens a real, running OpenWebRX+ server's page and adds a simulated radio to its websocket.
//   python3 openwebrx.py --config <file with [web] port = 18090>   (no SDR needed)
//   CHROMIUM_EXECUTABLE_PATH=/usr/bin/google-chrome node test/k2aam_scope/scope.cjs
//   CHROMIUM_EXECUTABLE_PATH=/usr/bin/google-chrome node test/k2aam_scope/phone.cjs
// OWRX_URL points it at another address.
const { chromium } = require('playwright');
// Real server page; websocket passed through, with a simulated radio added.
exports.start = async function (opts = {}) {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE_PATH || undefined, args: ['--no-sandbox', '--autoplay-policy=no-user-gesture-required', '--no-proxy-server'] });
  const ctx = await browser.newContext(opts.context || { viewport: { width: 1600, height: 900 } });
  const page = await ctx.newPage();
  // The Console keeps some buttons in its Find and More menus: open the menu first, as a person would.
  const IN_MENU = { bookmarks: 'bands', spots: 'bands', prop: 'bands', waterfall: 'more' };
  for (const how of ['click', 'tap']) {
    const direct = page[how].bind(page);
    page[how] = async (selector, ...rest) => {
      const id = /^\[aria-controls="rd-popover-(\w+)"\]$/.exec(selector), menu = id && IN_MENU[id[1]];
      if (menu && await page.isVisible('#rd-popover-' + id[1])) { await page.keyboard.press('Escape'); return; }
      if (menu && !(await page.isVisible(selector))) await direct('[aria-controls="rd-popover-' + menu + '"]');
      return direct(selector, ...rest);
    };
  }
 if (opts.init) await page.addInitScript(opts.init); const errors = [], sent = [];
  page.on('pageerror', e => errors.push(e.message));
  const sim = { center: 14200000, span: 200000, n: 4096, smeter: -60, on: true, burst: 0, t: 0, voice: true, client: null };
  Object.assign(sim, opts.sim || {});
  sim.reply = m => sim.client.send(JSON.stringify(m));
  sim.config = extra => sim.reply({ type: 'config', value: Object.assign({ waterfall_levels: { min: -110, max: -30 }, samp_rate: sim.span, start_mod: opts.mod || 'usb', start_freq: sim.center, center_freq: sim.center, start_offset_freq: 0, tuning_step: 100, initial_squelch_level: -150, sdr_id: 'dx', profile_id: 'p20', fft_size: sim.n, fft_compression: 'none', audio_compression: 'none' }, extra || {}) });
  await page.routeWebSocket(/\/ws\/?$/, ws => {
    const server = ws.connectToServer(); sim.client = ws;
    ws.onMessage(m => { sent.push(m);
      let p; try { p = JSON.parse(m); } catch (e) { p = {}; }
      // changing profile: the simulated radio moves, as the real one would
      if (p.type === 'selectprofile') { const id = p.params.profile.split('|'), to = (opts.profiles || {})[id[1]]; if (to) { sim.center = to; setTimeout(() => sim.config({ sdr_id: id[0], profile_id: id[1] }), 150); return; } }
      server.send(m); });
    server.onMessage(m => { if (typeof m === 'string' && /"type": ?"(sdr_error|demodulator_error|backoff)"/.test(m)) return; if (typeof m === 'string' && /"type": ?"profiles"/.test(m)) return; ws.send(m); });
    setTimeout(() => { sim.reply({ type: 'profiles', value: [{ id: 'dx|p20', name: 'SDRplay RSPdx-R2 Ham 20m' }, { id: 'dx|p40', name: 'SDRplay RSPdx-R2 Ham 40m' }, {id:'b|x', name:'Other radio'}] }); sim.config(opts.config); }, 1200);
  });
  const g = () => Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(6.283 * Math.random());
  const line = () => {
    const f = new Float32Array(sim.n), hz = sim.span / sim.n; sim.t += 0.11;
    const lin = new Float64Array(sim.n);
    for (let i = 0; i < sim.n; i++) lin[i] = 1e-10 * -Math.log(1 - Math.random());
    const put = (at, db, w) => { const c = (at - sim.center) / hz + sim.n / 2, p = Math.pow(10, db / 10); if (!w) { for (let k = -3; k <= 3; k++) { const i = Math.round(c) + k; if (i >= 0 && i < sim.n) lin[i] += p * Math.exp(-Math.pow(i - c, 2) / 0.7); } } else for (let i = Math.round(c); i <= c + w / hz; i++) if (i >= 0 && i < sim.n) lin[i] += p * Math.pow(10, -(i - c) * hz / 1000) * -Math.log(1 - Math.random()); };
    put(14150000, -60); put(14180000, -101);                       // a carrier, and one just under the noise peaks
    if (sim.voice && Math.sin(sim.t * 2) > -0.6) put(14220300, -65, 2400);  // USB voice on 14.220
    if (sim.burst > 0) { put(14250000, -50); sim.burst--; }
    for (let i = 0; i < sim.n; i++) f[i] = 10 * Math.log10(lin[i]);
    const b = Buffer.alloc(1 + sim.n * 4); b[0] = 1; Buffer.from(f.buffer).copy(b, 1); return b;
  };
  const timer = setInterval(() => { if (sim.on && sim.client) { try { sim.client.send(line()); sim.reply({ type: 'smeter', value: Math.pow(10, sim.smeter / 10) }); } catch (e) {} } }, 110);
  await page.goto(process.env.OWRX_URL || 'http://127.0.0.1:18090/', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('body.k2aam-dock-active:not(.k2aam-dock-loading)', { timeout: 30000 });
  await page.waitForTimeout(3500);
  return { browser, ctx, page, sim, errors, sent, stop: async () => { clearInterval(timer); await browser.close(); } };
};

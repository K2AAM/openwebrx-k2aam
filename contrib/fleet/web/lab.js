'use strict';
// The receiver reports raw, averaged linear power converted to dB. Never mix in browser offsets.
function labExport(rows) {
    const keys = ['utc','profile','key','center','rate','port','rfgr','ifgr','at','quiet','signal','noise','delta','offset','reference','correction','scheduled','trial'];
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
    card.append(el('p', 'small', 'Measured  ·  ' + when(last) + '  ·  ' + last.profile + '  ·  ' + last.at/1000 + ' kHz'));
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
    const air = rows.filter(r => r.reference == null && !r.trial);
    if (air.length && last.reference == null) {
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
            ' kHz • Matched profile, port and bandwidth.'),
            tableOf(['RF / IF','Samples','Median difference'], stats.map(([k,n,d]) => [k,n,signed(d)+' dB'])));
    }
    if (air.length && last.reference == null) {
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
}

function labGrid(text, min, max) {
    const values = text.split(',').map(s => s.trim());
    if (values.some(s => !/^\d+$/.test(s) || +s < min || +s > max))
        throw Error('Enter comma-separated whole numbers from '+min+' to '+max+'.');
    return [...new Set(values.map(Number))];
}

function labSummary(points, base) {
    const groups = new Map();
    const station = Number(base.rfgr ?? 0)+' / '+Number(base.ifgr);
    for (const row of points) {
        const key = row.rfgr+' / '+row.ifgr;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(row.delta);
    }
    const list = [...groups].map(([key,ds]) => {
        ds.sort((a,b)=>a-b);
        return {key,n:ds.length,median:(ds[Math.floor(ds.length/2)]+ds[Math.floor((ds.length-1)/2)])/2,spread:ds.at(-1)-ds[0]};
    }).sort((a,b)=>b.median-a.median);
    const best = list[0], current = list.find(r => r.key === station);
    const full = !!current && list.length>1 && list.every(r=>r.n===3);
    const usable = full && best.median>=6 && [best,current,list[1]].every(r=>r.spread<=3);
    return {list,best,current,full,usable};
}

function labRank(out, rows, base, complete) {
    const {list,best,current,full,usable}=labSummary(rows.filter(r=>r.trial===base.t),base);
    let verdict = 'Incomplete sweep. No recommendation.';
    if (complete && full) {
        const lead = best.median - list[1].median;
        verdict = !usable ?
            'Weak or variable signal. Repeat with a steadier carrier.' :
            best === current || lead < 2 ? 'Keep station gain. No clear improvement.' :
            'Try RF '+best.key.split(' / ')[0]+' / IF '+best.key.split(' / ')[1]+' dB. '+signed(best.median-current.median)+' dB vs station. Confirm on another signal.';
    }
    out.replaceChildren(el('p','small',base.profile+'  ·  '+base.at/1000+' kHz / '+base.quiet/1000+' kHz  ·  '+new Date(base.t*1000).toLocaleString()),el('p','lab-verdict',verdict),tableOf(['RF / IF','Runs','Median Δ dB','Range dB'],
        list.map(r=>[r.key+(r===current?' · station':''),r.n,signed(r.median),r.spread.toFixed(1)])));
}

// History belongs to one receiver. Only compare trials against their own
// interleaved station measurements, never raw levels from different carriers.
function labAdvice(rows, now = Date.now()/1000) {
    const byTime = new Map(), trials = new Map();
    for (const r of rows) {
        if (!r.trial) byTime.set(r.t,r);
        else {
            if (!trials.has(r.trial)) trials.set(r.trial,[]);
            trials.get(r.trial).push(r);
        }
    }
    const anchor = byTime.get(rows[0]?.trial || rows[0]?.t);
    const evidence = [];
    const result = message => ({anchor, evidence, message});
    if (!anchor || anchor.reference != null || anchor.held || !anchor.key || !anchor.port ||
        anchor.rfgr == null || !(anchor.ifgr >= 20 && anchor.ifgr <= 59) ||
        !anchor.rate || !anchor.center || now-anchor.t > 1200 || anchor.t > now+60)
        return result('Measure an on-air pair at fixed station gain within the last 20 minutes. Check the antenna port and RF state.');
    const minutes = t => { const d=new Date(t*1000); return d.getHours()*60+d.getMinutes(); };
    const matches = r => ['key','center','rate','port'].every(k=>r[k]===anchor[k]);
    for (const t of [...trials.keys()].sort((a,b)=>b-a)) {
        const base = byTime.get(t), points = trials.get(t);
        const diff = Math.abs(minutes(t)-minutes(now));
        if (!base || !matches(base) || t > anchor.t || now-t > 7*86400 || Math.min(diff,1440-diff)>120 ||
            base.held || base.reference!=null || base.rfgr!==anchor.rfgr || base.ifgr!==anchor.ifgr ||
            ![6,9,12,15,18].includes(points.length) || points.some(r=>r.total!==points.length ||
                !matches(r) || r.at!==base.at || r.quiet!==base.quiet || !Number.isFinite(r.delta) ||
                r.reference!=null || r.t<t || r.t-t>1200)) continue;
        const {best,current,list,usable} = labSummary(points,base);
        if (!usable) continue;
        evidence.push({t,at:base.at,grid:list.map(x=>x.key).sort().join(','),
            winner:best.key,lead:best.median-list[1].median, improvement:best.median-current.median});
        if (evidence.length===3) break;
    }
    if (!evidence.length) return result('Run a complete gain sweep on a steady carrier. Weak, variable or incomplete sweeps are excluded.');
    const top=evidence[0];
    if (evidence.some(e=>e.grid!==top.grid)) return result('Repeat the same RF and IF combinations across sweeps.');
    if (evidence.some(e=>e.winner!==top.winner || e.lead<2 || e.improvement<2))
        return result('Keep station gain. The sweeps do not consistently favor a change by at least 2 dB.');
    if (evidence.length<3 || new Set(evidence.map(e=>e.at)).size<2)
        return result('Collect three matching sweeps on at least two different carriers. Keep the antenna and loop mode fixed.');
    const [rf,ig]=top.winner.split(' / ');
    const delta=evidence.map(e=>e.improvement).sort((a,b)=>a-b)[1];
    return result('Test RF '+rf+' / IF '+ig+' dB. Median improvement '+signed(delta)+' dB in channel difference. Check for overload and recalibrate after changing gain.');
}

function labAdvisor(out, rows) {
    const {anchor,evidence,message}=labAdvice(rows);
    out.append(el('p','lab-verdict',message));
    if (!evidence.length) return;
    out.append(el('p','small',anchor.profile+' · '+anchor.port+' · Station RF / IF '+anchor.rfgr+' / '+anchor.ifgr+' dB'),
        tableOf(['Local time','kHz','Best RF / IF','Δ vs station'],evidence.map(e=>[
            new Date(e.t*1000).toLocaleString(),e.at/1000,e.winner,signed(e.improvement)+' dB'])));
}

pages.lab = {
    build(box) {
        if (!state.terminal) return box.append(el('p','','Receiver Lab requires RadioOps terminal access.'));
        const panel=el('section','lab-panel'), strip=el('div','lab-strip'), site=el('select'), status=el('span','small');
        site.setAttribute('aria-label','Receiver');
        for (const r of state.receivers) site.add(new Option(r.name,r.name));
        if (!site.length) return box.append(el('p','','Add a receiver in Settings first.'));
        const refresh=el('button','link','Refresh'), tabs=el('div','lab-tabs'), fields=el('div','lab-fields');
        strip.append(site,status,refresh);
        function input(label,value) {
            const wrap=el('label','small',label), node=el('input');
            node.setAttribute('aria-label',label);
            node.type='text'; node.value=value;
            if (!label.startsWith('RF') && !label.startsWith('IF')) node.inputMode='decimal';
            wrap.append(node); fields.append(wrap);
            return node;
        }
        const at=input('Signal · kHz','14200'), quiet=input('Quiet · kHz','14210'), level=input('Input · dBm','-73');
        const rf=input('RF steps','0'), ig=input('IF reduction · dB','40,45,50');
        const run=el('button','main'), timer=el('button','','Log every 15 min'), stop=el('button','','Stop logging');
        const cancel=el('button','sure','Stop sweep'), tools=el('div','filters'), plan=el('span','small');
        const hint=el('p','small'), notice=el('p','lab-note'), out=el('div'), ranking=el('div');
        notice.setAttribute('role','status');
        tools.append(run,cancel,timer,stop,plan);
        panel.append(strip,tabs,fields,tools,hint,notice,ranking,out); box.append(panel);
        let mode='air', busy=false, alive=true, stopped=false, rows=[], active=null;
        for (const [key,label] of [['air','Measure'],['sweep','Gain sweep'],['advice','Gain Advisor'],['smg','SMG calibration'],['log','History']]) {
            const btn=el('button','',label);
            btn.dataset.mode=key;
            btn.onclick=()=>{mode=key; notice.textContent=''; render();};
            tabs.append(btn);
        }
        function render() {
            const sweep=mode==='sweep', smg=mode==='smg', log=mode==='log', advice=mode==='advice';
            for (const b of tabs.children) b.setAttribute('aria-pressed',String(b.dataset.mode===mode));
            fields.hidden=log||advice; level.parentElement.hidden=!smg;
            rf.parentElement.hidden=ig.parentElement.hidden=!sweep;
            timer.hidden=mode!=='air'||!!active; stop.hidden=!active; cancel.hidden=!sweep||!busy;
            run.hidden=log||advice; run.textContent=sweep?'Start sweep':smg?'Measure offset':'Measure pair';
            for (const item of panel.querySelectorAll('input,select,button')) item.disabled=busy;
            cancel.disabled=false; run.disabled=busy || (!!active && (sweep||smg));
            hint.textContent=smg?'Bias-T off. Use fixed station gain and an unmodulated tone. Enter the level at the SDR input.':
                sweep?'Close listeners and release the Gain button. Three passes, up to six combinations including station gain. Each point restores station gain. Keep this tab open.':
                advice?'Read only · Three latest usable sweeps within two hours of this local time over seven days. Match profile, bandwidth, port and station gain. No gain changes.':
                log?'Local time · Last 30 days · CSV includes all retained readings.':
                'AM 6 kHz · Two seconds per channel. Pick a steady carrier and a nearby clear frequency.';
            plan.textContent=active?'Logging '+active.map(n=>n/1000).join(' / ')+' kHz':'Automatic logging off';
            const last=rows[0], live=state.receivers.find(r=>r.name===site.value)?.data?.sdrs?.[0];
            status.textContent=(live?.active_profile || 'Profile unavailable')+'  ·  '+(live?.listeners ?? '—')+' listening'+
                (last?'  ·  Last sample '+last.profile+' / port '+(last.port??'—'):'');
            ranking.hidden=!sweep; out.replaceChildren();
            if (advice) labAdvisor(out,rows);
            else if (log) {
                const csv=el('button','','Export CSV');
                csv.onclick=()=>labExport(rows); csv.disabled=!rows.length;
                out.append(csv,tableOf(['Time','Profile / port','kHz','RF / IF','Δ dB','Source','Offset'],
                    rows.slice(0,100).map(r=>[new Date(r.t*1000).toLocaleString(),r.profile+' / '+(r.port??'—'),
                        r.at/1000,(r.rfgr??'—')+' / '+(r.ifgr??'—'),signed(r.delta),r.trial?'Sweep':r.reference!=null?'SMG':r.scheduled?'Timer':'Manual',r.correction])));
            } else if (!sweep) {
                const samples=rows.filter(r=>!r.trial && (r.reference!=null)===smg);
                if (!samples.length && smg) out.append(el('p','small','No samples yet. Measure a known tone at fixed gain.'));
                else labResults(out,samples);
            } else if (!ranking.childElementCount) {
                const point=rows.find(r=>r.trial);
                const base=point && rows.find(r=>!r.trial && r.t===point.trial);
                if (base) labRank(ranking,rows,base,point.total===rows.filter(r=>r.trial===base.t).length);
            }
        }
        async function request(action) {
            if (busy || !alive) return;
            const hz=node=>Math.round(Number(node.value.trim().replace(',','.'))*1000);
            const data={names:[site.value],at:hz(at),quiet:hz(quiet)};
            async function send(action,extra={}) {
                const reply=await call('/api/lab',{...data,action,...extra});
                active=reply.plan; rows=reply.rows;
                if (active && reply.skipped) notice.textContent=reply.skipped;
                return rows[0];
            }
            stopped=false; busy=true; render();
            notice.textContent=action==='sample'?'Measuring both channels…':'';
            try {
                if (action!=='sweep') {
                    await send(action,action==='sample' && mode==='smg'?{reference:Number(level.value)}:{});
                    if (!active) notice.textContent='';
                    return;
                }
                const points=labGrid(rf.value,0,27).flatMap(r=>labGrid(ig.value,20,59).map(i=>[r,i]));
                if (points.length>6) throw Error('Choose up to six combinations.');
                if (!confirm('Temporarily change gain on '+site.value+'? This affects background decoders. Allow up to three minutes.')) return;
                ranking.replaceChildren();
                notice.textContent='Checking station gain…';
                const base=await send('sample');
                if (base.held || !(Number(base.ifgr)>=20 && Number(base.ifgr)<=59)) throw Error('Use fixed station gain and release the Gain button.');
                const station=[Number(base.rfgr??0),Number(base.ifgr)];
                if (!points.some(([r,i])=>r===station[0] && i===station[1])) points.unshift(station);
                if (points.length<2 || points.length>6) throw Error('Choose 2–6 combinations including station RF / IF '+station.join(' / ')+'.');
                const queue=[...points,...points.slice().reverse(),...points];
                for (const [j,[r,i]] of queue.entries()) {
                    if (!alive || stopped) break;
                    notice.textContent='Point '+(j+1)+' of '+queue.length+'   ·   RF '+r+' / IF '+i+' dB';
                    await send('trial',{trial:{rf:r,ig:i,base:base.t,total:queue.length}});
                    labRank(ranking,rows,base,j===queue.length-1);
                }
                notice.textContent=(stopped?'Stopped':'Complete')+'. Station settings retained.';
            } catch(e) {notice.textContent=e.message;}
            finally {busy=false; if(alive) render();}
        }
        site.onchange=()=>{rows=[]; active=null; ranking.replaceChildren(); request('history');};
        run.onclick=()=>request(mode==='sweep'?'sweep':'sample');
        timer.onclick=()=>request('schedule'); stop.onclick=()=>request('stop'); refresh.onclick=()=>request('history');
        cancel.onclick=()=>{stopped=true; notice.textContent='Stopping after this point…';};
        this.tick=()=>{
            if (active && !busy && !panel.contains(document.activeElement)) request('history');
        };
        this.leave=()=>{alive=false; this.tick=null;};
        request('history');
    }
};

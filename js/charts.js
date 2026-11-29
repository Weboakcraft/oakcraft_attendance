/* OakCraft Attendance — dashboard charts and metric cards (js/charts.js)
 *
 * Everything drawn here comes from real attendance rows (getReports) or the
 * live getDashboard answer. Nothing is estimated or filled in: a day with no
 * expected staff is left out, today is marked "in progress", and a comparison
 * is only shown when the previous period actually has data.
 *
 * Uses globals from index.html at call time: esc, dbPct, dbStats, dbDates,
 * repFetchRange, repMonthBounds, ocToday, fmtDW, fmtD, MONTH_NAME, S, DB_FULLDAY.
 */
'use strict';

/* ------------------------------------------------------------ small helpers */
function ocIso(d){ return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0'); }
function ocAddDays(iso, n){ const d=new Date(iso+'T00:00:00'); d.setDate(d.getDate()+n); return ocIso(d); }
function ocRM(){ return !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches); }
let ocUid = 0; const ocId = p => (p||'g')+(++ocUid).toString(36);

/* Smooth line through points (Catmull-Rom → cubic Bézier, y clamped so the
   curve never overshoots below 0 % or above 100 %). */
function ocSmooth(pts, yMin, yMax){
  if(pts.length < 2) return pts.length ? `M${pts[0][0]} ${pts[0][1]}` : '';
  const c = v => Math.max(yMin, Math.min(yMax, v));
  let d = `M${pts[0][0].toFixed(1)} ${pts[0][1].toFixed(1)}`;
  for(let i=0;i<pts.length-1;i++){
    const p0=pts[i-1]||pts[i], p1=pts[i], p2=pts[i+1], p3=pts[i+2]||p2, t=.18;
    const c1=[p1[0]+(p2[0]-p0[0])*t, c(p1[1]+(p2[1]-p0[1])*t)], c2=[p2[0]-(p3[0]-p1[0])*t, c(p2[1]-(p3[1]-p1[1])*t)];
    d += ` C${c1[0].toFixed(1)} ${c1[1].toFixed(1)} ${c2[0].toFixed(1)} ${c2[1].toFixed(1)} ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
  }
  return d;
}

/* ------------------------------------------------------------ trend chips */
/* Absolute change and, where there is a base, the percentage change. Green or
   red follows whether "up" is good for this metric. */
function dbDelta(cur, prev, goodUp, unit, title){
  if(prev == null || !isFinite(prev) || cur == null || !isFinite(cur)) return '';
  const diff = Math.round((cur - prev) * 10) / 10;
  const t = title ? ` title="${esc(title)}"` : '';
  if(!diff) return `<span class="delta flat"${t}>● 0</span>`;
  const good = goodUp ? diff > 0 : diff < 0;
  const pct = (prev > 0 && !unit) ? `${Math.abs(Math.round((cur - prev) / prev * 1000) / 10)}%` : `${Math.abs(diff)}${unit||''}`;
  const abs = (prev > 0 && !unit) ? `<em>${diff>0?'+':'−'}${Math.abs(diff)}</em>` : '';
  return `<span class="delta ${good?'up':'down'}"${t}><svg viewBox="0 0 12 12" aria-hidden="true"><path d="${diff>0?'M6 2.5l3.5 4.5h-7z':'M6 9.5L2.5 5h7z'}"/></svg>${pct}${abs}</span>`;
}

/* --------------------------------------------------------- sparkline (area) */
/* Interactive mini chart. `labels` (optional) name each point for the
   tooltip; `fmt` formats the value. */
function dbSpark(vals, color, labels, fmt){
  vals = (vals||[]).map(v => Number(v)||0);
  if(vals.length < 2) return '';
  const W=120, H=40, mx=Math.max(1,...vals), mn=Math.min(0,...vals), rng=Math.max(1,mx-mn);
  const pts = vals.map((v,i)=>[i*(W-4)/(vals.length-1)+2, H-4-((v-mn)/rng)*(H-12)]);
  const line = ocSmooth(pts, 2, H-2), id = ocId('sp'), last = pts[pts.length-1];
  const f = fmt || (v => v);
  const hits = labels ? pts.map((p,i)=>{
    const x0 = i ? (pts[i-1][0]+p[0])/2 : 0, x1 = i<pts.length-1 ? (p[0]+pts[i+1][0])/2 : W;
    return `<rect x="${x0.toFixed(1)}" y="0" width="${(x1-x0).toFixed(1)}" height="${H}" fill="transparent" onmousemove="dbSparkHover(event,this,${p[0].toFixed(1)},${p[1].toFixed(1)},${jsArg(String(labels[i]||'')+': '+f(vals[i]))})" onmouseleave="dbSparkOut(this)"/>`;
  }).join('') : '';
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true" style="--sc:${color}">
    <defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity=".32"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>
    <path class="sp-area" d="${line} L${last[0].toFixed(1)} ${H} L${pts[0][0].toFixed(1)} ${H} Z" fill="url(#${id})"/>
    <path class="sp-line" d="${line}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" pathLength="1"/>
    <circle class="sp-end" cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="3" fill="${color}"/>
    <circle class="sp-hov" r="3.4" fill="var(--surface)" stroke="${color}" stroke-width="2" style="display:none"/>${hits}</svg>`;
}
function dbSparkHover(e, el, x, y, text){ const c = el.ownerSVGElement.querySelector('.sp-hov'); if(c){ c.setAttribute('cx',x); c.setAttribute('cy',y); c.style.display='block'; } tipShow(e, text); }
function dbSparkOut(el){ const c = el.ownerSVGElement.querySelector('.sp-hov'); if(c) c.style.display='none'; tipHide(); }

/* Radial progress for rate metrics. */
function dbMiniRing(pct, color){
  const R=17, C=2*Math.PI*R, v=Math.max(0,Math.min(100,pct||0));
  return `<svg class="kring" viewBox="0 0 44 44" aria-hidden="true"><circle cx="22" cy="22" r="${R}" fill="none" stroke="color-mix(in srgb,${color} 14%,transparent)" stroke-width="5"/>
    <circle class="kring-v" cx="22" cy="22" r="${R}" fill="none" stroke="${color}" stroke-width="5" stroke-linecap="round" stroke-dasharray="${(v/100*C).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 22 22)"/>
    <text x="22" y="25.5" text-anchor="middle">${Math.round(v)}</text></svg>`;
}

/* ------------------------------------------------------------ metric card */
/* dbKpi(label, value, unit, sub, color, icon, spark, delta, onclick, opts)
   opts: pct (0–100 → ring or bar), ring (true = ring instead of bar), live,
         hint (tooltip), prev ("Prev. 82 %"), featured (hero styling). */
function dbKpi(label, value, unit, sub, color, icon, spark, delta, onclick, opts){
  opts = opts || {};
  const pct = (opts.pct != null && isFinite(opts.pct)) ? Math.max(0, Math.min(100, opts.pct)) : null;
  const num = typeof value === 'number' || /^[\d,.]+$/.test(String(value));
  const cls = 'kpi' + (opts.featured ? ' kpi-feat' : '') + (spark ? ' has-spark' : '');
  return `<div class="${cls}"${onclick?` onclick="${onclick}" role="button" tabindex="0"`:''} style="--kc:${color}"${opts.hint?` title="${esc(opts.hint)}"`:''}>
    <div class="kglow" aria-hidden="true"></div>
    <div class="kh"><span class="ki"><span class="ki-in">${icon}</span></span>
      <span class="kl">${esc(label)}${opts.live?'<i class="klive" title="Live — refreshes by itself"></i>':''}</span>
      ${pct!=null && opts.ring ? dbMiniRing(pct, opts.featured ? '#fff' : color) : ''}</div>
    <div class="kv-row"><div class="kv"><span${num?` data-count="${esc(String(value).replace(/,/g,''))}"`:''}>${esc(value)}</span>${unit?`<small>${esc(unit)}</small>`:''}</div>${delta?`<div class="kd">${delta}</div>`:''}</div>
    <div class="kmeta">${sub?`<span>${esc(sub)}</span>`:''}${opts.prev?`<span class="kprev">${esc(opts.prev)}</span>`:''}</div>
    ${pct!=null && !opts.ring ? `<div class="kbar" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>` : ''}
    ${spark ? `<div class="kspark">${spark}</div>` : ''}</div>`;
}
/* Freshly drawn numbers count up (skipped for reduced motion). */
function dbCountUp(root){
  if(!root || ocRM()) return;
  root.querySelectorAll('.kv [data-count]').forEach(el=>{
    const end = Number(el.dataset.count); if(!isFinite(end) || end <= 0) return;
    const dec = (String(el.dataset.count).split('.')[1]||'').length, t0 = performance.now(), dur = 700;
    const fmt = v => dec ? v.toFixed(dec) : Math.round(v).toLocaleString('en-IN');
    const step = now => { const k = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.textContent = fmt(end * e); if(k < 1) requestAnimationFrame(step); else el.textContent = fmt(end); };
    requestAnimationFrame(step);
  });
}

/* ================================================================ TREND CHART
 * State lives in dbTr; the card is re-drawn by dbTrendLoad().
 *   span:   '7' | '30' | '90' | 'month' | 'custom'
 *   series: which series are visible
 *   mode:   'flow' (layered headcount bands + rate line) | 'rate' (attendance-rate focus)
 *   compare: overlay the previous period's attendance rate
 */
let dbTr = { span:'30', from:'', to:'', mode:'flow', compare:true,
  series:{ present:true, half:true, leave:true, absent:true, late:false, rate:true } };
const DB_SERIES = [
  { k:'present', t:'Present',  c:'var(--good)',    g:['#34d399','#059669'] },
  { k:'half',    t:'Half day', c:'var(--warn)',    g:['#fcd34d','#f59e0b'] },
  { k:'leave',   t:'Leave',    c:'var(--violet)',  g:['#c4b5fd','#7c3aed'] },
  { k:'absent',  t:'Absent',   c:'var(--crit)',    g:['#fca5a5','#dc2626'] },
  { k:'late',    t:'Late',     c:'var(--serious)', g:['#fdba74','#ea580c'] }
];

function dbTrRange(){
  const today = ocToday();
  if(dbTr.span === 'month'){ const b = repMonthBounds(S.month); return { from:b.from, to:b.to < today ? b.to : today, label:MONTH_NAME(S.month) }; }
  if(dbTr.span === 'custom' && dbTr.from && dbTr.to){
    let f = dbTr.from, t = dbTr.to; if(f > t){ const x=f; f=t; t=x; }
    if(t > today) t = today;
    const max = ocAddDays(t, -89); if(f < max) f = max;          // keep it to 90 days
    return { from:f, to:t, label: fmtD(f)+' – '+fmtD(t) };
  }
  const n = Number(dbTr.span) || 30;
  return { from: ocAddDays(today, -(n-1)), to: today, label: 'Last '+n+' days' };
}

/* Toolbar: range chips, custom dates, series toggles, mode and compare. */
function dbTrTools(){
  const sp = [['7','7D'],['30','30D'],['90','90D'],['month','Month'],['custom','Custom']];
  const R = dbTrRange();
  return `<div class="tr-tools">
    <div class="seg" role="group" aria-label="Date range">${sp.map(([k,t])=>`<button class="${dbTr.span===k?'on':''}" onclick="dbTrSet('span','${k}')">${t}</button>`).join('')}</div>
    ${dbTr.span==='custom'?`<div class="tr-dates"><input type="date" value="${esc(dbTr.from||R.from)}" max="${ocToday()}" onchange="dbTrSet('from',this.value)" aria-label="From"><span>→</span><input type="date" value="${esc(dbTr.to||R.to)}" max="${ocToday()}" onchange="dbTrSet('to',this.value)" aria-label="To"></div>`:''}
    <div class="seg" role="group" aria-label="Chart view"><button class="${dbTr.mode==='flow'?'on':''}" onclick="dbTrSet('mode','flow')" title="People at work by status, with the attendance rate">Flow</button><button class="${dbTr.mode==='rate'?'on':''}" onclick="dbTrSet('mode','rate')" title="Attendance rate only">Rate</button></div>
    <label class="tr-cmp"><input type="checkbox" ${dbTr.compare?'checked':''} onchange="dbTrSet('compare',this.checked)"><span>Compare previous period</span></label>
  </div>
  <div class="tr-series">${DB_SERIES.map(s=>`<button class="${dbTr.series[s.k]?'on':''}" style="--sc:${s.c}" onclick="dbTrToggle('${s.k}')"><i></i>${s.t}</button>`).join('')}
    <button class="${dbTr.series.rate?'on':''}" style="--sc:var(--accent)" onclick="dbTrToggle('rate')"><i class="ln"></i>Attendance rate</button>
    ${dbTr.compare?'<span class="tr-prevkey"><i></i>Previous period</span>':''}</div>`;
}
function dbTrSet(k, v){
  dbTr[k] = v;
  if(k === 'span' && v === 'custom' && !dbTr.from){ const R = dbTrRange(); dbTr.from = ocAddDays(ocToday(), -29); dbTr.to = R.to; }
  dbTrendLoad();
}
function dbTrToggle(k){ dbTr.series[k] = !dbTr.series[k]; dbTrendLoad(true); }

let DB_TR = null, DB_TR_POINTS = [];   /* last loaded {range, daily, prev, summary} — reused when only the look changes */
async function dbTrendLoad(redrawOnly){
  const box = document.getElementById('dbTrend'); if(!box) return;
  const tools = document.getElementById('dbTrTools'); if(tools) tools.innerHTML = dbTrTools();
  const R = dbTrRange();
  const key = R.from+'|'+R.to;
  if(!(redrawOnly && DB_TR && DB_TR.key === key)){
    box.innerHTML = '<div class="skel skel-row" style="height:230px"></div>';
    let rows, prows = [];
    const n = dbDates(R.from, R.to).length;
    const pTo = ocAddDays(R.from, -1), pFrom = ocAddDays(pTo, -(n-1));
    try{
      [rows, prows] = await Promise.all([repFetchRange(R.from, R.to), repFetchRange(pFrom, pTo).catch(()=>[])]);
    }catch(e){ box.innerHTML = `<div class="empty">${esc(e.message||'Could not load the trend')}</div>`; return; }
    if(!document.getElementById('dbTrend')) return;
    const dates = dbDates(R.from, R.to), pdates = dbDates(pFrom, pTo);
    DB_TR = { key, range:R, daily: dbStats(rows, dates).daily, prev: prows.length ? dbStats(prows, pdates).daily : null, pFrom, pTo };
  }
  const sub = document.getElementById('dbTrendSub');
  if(sub) sub.textContent = R.label + ' · ' + (dbTr.mode==='flow' ? 'bands = people by status · glowing line = attendance rate' : 'attendance rate per working day');
  box.innerHTML = dbTrSummary(DB_TR) + '<div id="dbTrChart"></div>';
  dbTrDraw();
}

/* Draw (or redraw after a resize) at the card's current width. */
function dbTrDraw(){
  const host = document.getElementById('dbTrChart'); if(!host || !DB_TR) return;
  host.innerHTML = dbTrendChart(DB_TR.daily, DB_TR.prev, host.clientWidth - 20);
  dbTrWire(host);
}
let dbTrResizeT = 0, dbTrLastW = 0;
window.addEventListener('resize', function(){
  clearTimeout(dbTrResizeT);
  dbTrResizeT = setTimeout(function(){ const h = document.getElementById('dbTrChart'); if(h && h.clientWidth !== dbTrLastW){ dbTrLastW = h.clientWidth; dbTrDraw(); } }, 180);
});

/* Summary strip: average rate, change vs previous period, best and lowest day.
   Days with nobody expected (Sundays, holidays) are not counted. */
function dbTrSummary(T){
  const d = T.daily.filter(x=>x.exp>0 && x.date!==ocToday());
  if(!d.length) return '';
  const sum = a => a.reduce((s,x)=>s+x,0);
  const avg = Math.round(sum(d.map(x=>x.present+x.half)) / sum(d.map(x=>x.exp)) * 1000) / 10;
  const p = (T.prev||[]).filter(x=>x.exp>0);
  const pavg = p.length ? Math.round(sum(p.map(x=>x.present+x.half)) / sum(p.map(x=>x.exp)) * 1000) / 10 : null;
  const best = d.reduce((a,b)=> b.rate>a.rate ? b : a), low = d.reduce((a,b)=> b.rate<a.rate ? b : a);
  const late = sum(d.map(x=>x.late)), pl = p.length ? sum(p.map(x=>x.late)) : null;
  return `<div class="tr-sum">
    <div><span>Average attendance</span><b>${avg}%</b>${pavg!=null?dbDelta(avg, pavg, true, ' pts', 'Previous period: '+pavg+'%'):''}</div>
    <div><span>Previous period</span><b>${pavg!=null?pavg+'%':'—'}</b><small>${pavg!=null?esc(fmtD(T.pFrom)+' – '+fmtD(T.pTo)):'no data'}</small></div>
    <div><span>Best day</span><b>${best.rate}%</b><small>${esc(fmtDW(best.date))}</small></div>
    <div><span>Lowest day</span><b>${low.rate}%</b><small>${esc(fmtDW(low.date))}</small></div>
    <div><span>Late arrivals</span><b>${late}</b>${pl!=null?dbDelta(late, pl, false, '', 'Previous period: '+pl):''}</div>
  </div>`;
}

/* The chart itself — a dark "glass" panel with:
 *   - layered, smoothly curved bands of people by status (Flow view)
 *   - a glowing attendance-rate line with a pulsing marker on the latest day
 *   - a dashed ghost line for the previous period, aligned day by day
 *   - the period average as a labelled reference line
 *   - a heat strip of the daily rate along the bottom
 * Days with nobody expected (Sundays, holidays) are left out, as before. */
function dbTrendChart(daily, prev, boxW){
  const today = ocToday();
  const data = daily.filter(x=>x.exp>0);
  if(!data.length) return '<div class="tr-panel"><div class="empty" style="padding:40px 0;color:#94a3b8">No attendance recorded in this period yet</div></div>';
  const pdata = (prev||[]).filter(x=>x.exp>0);
  const on = dbTr.series, flow = dbTr.mode === 'flow';
  const n = data.length;
  /* drawn at the real width of the card (no stretching), fixed height; a phone
     scrolls sideways instead of squashing 30 days into 360 px */
  const W = Math.round(Math.max(n*18 + 90, Math.min(560, (boxW||640)), (boxW||640))), H = 300, L = 38, Rp = 46, T = 22, HEAT = 10, B = 44;
  const iw = W-L-Rp, ih = H-T-B;
  const step = n > 1 ? iw/(n-1) : iw, cx = i => n > 1 ? L + i*step : L + iw/2;
  const stackKeys = ['present','half','leave','absent'].filter(k=>on[k]);
  const maxV = Math.max(1, ...data.map(x=>Math.max(stackKeys.reduce((a,k)=>a+x[k],0), on.late ? x.late : 0)));
  const nice = Math.max(4, Math.ceil(maxV/4)*4);
  const y = v => T+ih-(v/nice)*ih, yr = p => T+ih-(p/100)*ih;
  const gid = ocId('tr');
  const SC = {present:['#34d399','#10b981'], half:['#fcd34d','#f59e0b'], leave:['#c4b5fd','#8b5cf6'], absent:['#fda4af','#f43f5e'], late:['#fdba74','#f97316']};

  let defs = `<linearGradient id="${gid}bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#38bdf8" stop-opacity=".10"/><stop offset="1" stop-color="#38bdf8" stop-opacity="0"/></linearGradient>
    <linearGradient id="${gid}rl" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#22d3ee"/><stop offset=".55" stop-color="#60a5fa"/><stop offset="1" stop-color="#a78bfa"/></linearGradient>
    <linearGradient id="${gid}ra" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#38bdf8" stop-opacity=".38"/><stop offset=".7" stop-color="#6366f1" stop-opacity=".06"/><stop offset="1" stop-color="#6366f1" stop-opacity="0"/></linearGradient>
    <linearGradient id="${gid}band" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#60a5fa" stop-opacity="0"/><stop offset=".5" stop-color="#60a5fa" stop-opacity=".16"/><stop offset="1" stop-color="#60a5fa" stop-opacity="0"/></linearGradient>
    <filter id="${gid}glow" x="-20%" y="-50%" width="140%" height="200%"><feGaussianBlur stdDeviation="3.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>`
    + Object.keys(SC).map(k=>`<linearGradient id="${gid}${k}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${SC[k][0]}" stop-opacity=".78"/><stop offset="1" stop-color="${SC[k][1]}" stop-opacity=".22"/></linearGradient>`).join('');

  // grid + axes
  let grid = `<rect x="${L}" y="${T}" width="${iw}" height="${ih}" fill="url(#${gid}bg)" rx="6"/>`;
  [0,.25,.5,.75,1].forEach(f=>{ const yy = T+ih-f*ih;
    grid += `<line x1="${L}" y1="${yy}" x2="${L+iw}" y2="${yy}" class="g${f?'':'0'}"/>`
      + (flow ? `<text x="${L-8}" y="${yy+3.5}" text-anchor="end">${Math.round(nice*f)}</text>` : '')
      + (on.rate || !flow ? `<text x="${L+iw+8}" y="${yy+3.5}" class="pct">${Math.round(f*100)}%</text>` : ''); });
  const every = Math.max(1, Math.ceil(n/12));
  data.forEach((x,i)=>{ if(i%every===0 || i===n-1)
    grid += `<line x1="${cx(i)}" y1="${T}" x2="${cx(i)}" y2="${T+ih}" class="gv"/>`; });

  // layered flow bands
  let body = '';
  if(flow && stackKeys.length){
    let base = data.map(()=>0);
    stackKeys.forEach((k,j)=>{
      const top = data.map((x,i)=>base[i] + x[k]);
      const tp = top.map((v,i)=>[cx(i), y(v)]), bp = base.map((v,i)=>[cx(i), y(v)]).reverse();
      const up = ocSmooth(tp, T, T+ih), down = ocSmooth(bp, T, T+ih).replace(/^M/, 'L');
      body += `<path class="tr-layer" style="--d:${j*90}ms" d="${up} ${down} Z" fill="url(#${gid}${k})"/>`
        + `<path class="tr-edge" d="${up}" fill="none" stroke="${SC[k][0]}" stroke-width="1.3" stroke-opacity=".9"/>`;
      base = top;
    });
  }
  if(flow && on.late){
    const lp = data.map((x,i)=>[cx(i), y(x.late)]);
    body += `<path class="tr-line tr-late" d="${ocSmooth(lp, T, T+ih)}" fill="none" stroke="${SC.late[1]}" stroke-width="1.8" stroke-dasharray="2 3" pathLength="1"/>`;
  }

  // previous period (ghost) + average + rate
  let rateSvg = '';
  const rp = data.map((x,i)=>x.rate==null ? null : [cx(i), yr(x.rate)]).filter(Boolean);
  if(dbTr.compare && pdata.length > 1 && (on.rate || !flow)){
    const pp = pdata.slice(0, n).map((x,i)=>[cx(i), yr(x.rate)]);
    rateSvg += `<path class="tr-prev" d="${ocSmooth(pp, T, T+ih)}" fill="none" stroke="#94a3b8" stroke-width="1.6" stroke-dasharray="5 5" stroke-opacity=".75"/>`;
  }
  const closed = data.filter(x=>x.date!==today);
  if((on.rate || !flow) && closed.length){
    const avg = Math.round(closed.reduce((a,x)=>a+x.present+x.half,0) / closed.reduce((a,x)=>a+x.exp,0) * 1000) / 10;
    const ay = yr(avg);
    rateSvg += `<line x1="${L}" y1="${ay}" x2="${L+iw}" y2="${ay}" class="tr-avg"/>`
      + `<g class="tr-avg-tag" transform="translate(${L+iw-(avg>=100?84:76)},${ay > T+ih-24 ? ay-20 : ay+5})"><rect width="${avg>=100?78:70}" height="16" rx="8"/><text x="8" y="11.5">Avg ${avg}%</text></g>`;
  }
  const openDay = data[n-1].date === today && data[n-1].rate != null && rp.length > 2;
  const rpc = openDay ? rp.slice(0, -1) : rp;
  if(openDay && (on.rate || !flow)){
    const a = rp[rp.length-2], b = rp[rp.length-1];
    rateSvg += `<path class="tr-open" d="M${a[0].toFixed(1)} ${a[1].toFixed(1)} L${b[0].toFixed(1)} ${b[1].toFixed(1)}" fill="none" stroke="#7dd3fc" stroke-width="2" stroke-dasharray="3 4"/>`
      + `<text x="${(b[0]-6).toFixed(1)}" y="${Math.max(T+10, b[1]-10).toFixed(1)}" text-anchor="end" class="tr-opentxt">today · in progress</text>`;
  }
  if((on.rate || !flow) && rpc.length > 1){
    const path = ocSmooth(rpc, T, T+ih);
    if(!flow) rateSvg += `<path class="tr-area" d="${path} L${rpc[rpc.length-1][0].toFixed(1)} ${T+ih} L${rpc[0][0].toFixed(1)} ${T+ih} Z" fill="url(#${gid}ra)"/>`;
    rateSvg += `<path class="tr-line tr-rate-glow" d="${path}" fill="none" stroke="url(#${gid}rl)" stroke-width="6" stroke-opacity=".35" filter="url(#${gid}glow)" pathLength="1"/>`
      + `<path class="tr-line tr-rate" d="${path}" fill="none" stroke="url(#${gid}rl)" stroke-width="2.8" stroke-linecap="round" pathLength="1"/>`;
    const last = rpc[rpc.length-1];
    rateSvg += `<circle class="tr-pulse" cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="5"/><circle class="tr-end" cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="4.2"/>`;
  }

  // heat strip of the daily rate
  const hy = T + ih + 8, hw = Math.max(4, Math.min(22, (n > 1 ? step : iw) - 3));
  const heat = data.map((x,i)=>{
    const r = x.rate==null ? null : x.rate;
    const c = r==null ? '#334155' : r >= 90 ? '#10b981' : r >= 75 ? '#22d3ee' : r >= 60 ? '#f59e0b' : '#f43f5e';
    return `<rect class="tr-heat" x="${(cx(i)-hw/2).toFixed(1)}" y="${hy}" width="${hw.toFixed(1)}" height="${HEAT}" rx="3" fill="${c}" fill-opacity="${x.date===today?'.45':'.9'}"/>`;
  }).join('');
  let labels = '';
  data.forEach((x,i)=>{ if(i%every===0 || i===n-1)
    labels += `<text x="${cx(i).toFixed(1)}" y="${H-8}" text-anchor="middle"${x.date===today?' class="today"':''}>${x.date===today?'Today':x.date.slice(8)+'/'+x.date.slice(5,7)}</text>`; });

  DB_TR_POINTS = data.map((x,i)=>({d:x.date, p:x.present, h:x.half, l:x.leave, a:x.absent, lt:x.late, e:x.exp, r:x.rate,
    pr: pdata[i] ? pdata[i].rate : null, pd: pdata[i] ? pdata[i].date : null, x:cx(i), ry: x.rate==null ? null : yr(x.rate)}));
  return `<div class="tr-panel"><div class="tr-wrap"><div class="tr-scroll"><svg class="tr-svg axis${ocRM()?'':' anim'}" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" style="width:${W}px;height:${H}px" role="img" aria-label="Attendance trend chart" data-w="${W}">
    <defs>${defs}</defs>${grid}
    <rect class="tr-band" x="0" y="${T}" width="${Math.max(12, Math.min(40, step))}" height="${ih}" fill="url(#${gid}band)" style="display:none"/>
    <g>${body}</g>${rateSvg}${heat}${labels}
    <line class="tr-cross" x1="0" y1="${T}" x2="0" y2="${T+ih}" style="display:none"/>
    <circle class="tr-hov" r="6" style="display:none"/>
    <rect class="tr-hit" x="${L-10}" y="${T}" width="${iw+20}" height="${ih+HEAT+10}" fill="transparent"/>
    </svg></div><div class="tr-tip" role="status" aria-live="polite"></div></div>
    <div class="tr-heatkey"><span><i style="background:#10b981"></i>90%+</span><span><i style="background:#22d3ee"></i>75–90%</span><span><i style="background:#f59e0b"></i>60–75%</span><span><i style="background:#f43f5e"></i>&lt;60%</span><span class="hint">daily attendance rate</span></div></div>`;
}

/* Crosshair + rich tooltip, for mouse and touch (pointer events). */
function dbTrWire(box){
  const wrap = box.querySelector('.tr-wrap'); if(!wrap) return;
  const svg = wrap.querySelector('svg'), tip = wrap.querySelector('.tr-tip'), cross = svg.querySelector('.tr-cross');
  const data = DB_TR_POINTS;
  if(!data.length) return;
  const W = +svg.dataset.w;
  const show = ev => {
    const r = svg.getBoundingClientRect(), sx = (ev.clientX - r.left) * (W / r.width);
    let best = 0; data.forEach((d,i)=>{ if(Math.abs(d.x - sx) < Math.abs(data[best].x - sx)) best = i; });
    const d = data[best];
    cross.setAttribute('x1', d.x); cross.setAttribute('x2', d.x); cross.style.display = 'block';
    const band = svg.querySelector('.tr-band'), hov = svg.querySelector('.tr-hov');
    if(band){ band.setAttribute('x', d.x - band.getAttribute('width')/2); band.style.display = 'block'; }
    if(hov){ if(d.ry != null){ hov.setAttribute('cx', d.x); hov.setAttribute('cy', d.ry); hov.style.display = 'block'; } else hov.style.display = 'none'; }
    const at = d.p + d.h, cmp = (d.pr!=null && d.r!=null) ? Math.round((d.r - d.pr)*10)/10 : null;
    tip.innerHTML = `<div class="tt-h">${esc(fmtDW(d.d))}${d.d===ocToday()?' <em>in progress</em>':''}</div>
      <div class="tt-big"><b>${d.r==null?'—':d.r+'%'}</b><span>attendance · ${at} of ${d.e}</span></div>
      ${[['Present',d.p,'var(--good)'],['Half day',d.h,'var(--warn)'],['Leave',d.l,'var(--violet)'],['Absent',d.a,'var(--crit)'],['Late',d.lt,'var(--serious)']]
        .map(([t,v,c])=>`<div class="tt-r"><i style="background:${c}"></i><span>${t}</span><b>${v}</b></div>`).join('')}
      ${cmp!=null?`<div class="tt-cmp">vs ${esc(fmtD(d.pd))}: ${d.pr}% <span class="${cmp>=0?'up':'down'}">${cmp>0?'▲':cmp<0?'▼':'●'} ${Math.abs(cmp)} pts</span></div>`:''}`;
    tip.style.display = 'block';
    const wr = wrap.getBoundingClientRect(), px = r.left - wr.left + d.x * (r.width / W);
    const tw = tip.offsetWidth, left = px + 14 + tw > wr.width ? px - tw - 14 : px + 14;
    tip.style.left = Math.max(4, left) + 'px';
  };
  const hide = () => { tip.style.display = 'none'; cross.style.display = 'none';
    svg.querySelectorAll('.tr-band,.tr-hov').forEach(e=>e.style.display = 'none'); };
  svg.addEventListener('pointermove', show);
  svg.addEventListener('pointerdown', show);
  svg.addEventListener('pointerleave', ev => { if(ev.pointerType === 'mouse') hide(); });
  wrap.addEventListener('click', ev => { if(!svg.contains(ev.target)) hide(); });
}

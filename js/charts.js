/* OakCraft Attendance — dashboard charts and metric cards (js/charts.js)
 *
 * Everything drawn here comes from real attendance rows (getReports) or the
 * live getDashboard answer. Nothing is estimated or filled in: a day with no
 * expected staff is left out, today is marked "in progress", and a comparison
 * is only shown when the previous period actually has data.
 *
 * Uses globals from index.html at call time: esc, jsArg, tipShow, tipHide.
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

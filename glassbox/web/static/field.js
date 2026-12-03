// The ledger field: every decision on record is a cell, placed by risk (x) and decision confidence (y).
// Cells drop in in ledger order; a verification scan sweeps across like verify_chain() re-hashing;
// decisions whose outcomes proved the engine wrong glow red. Hover to read one, click to open it.
// It is alive without being decorative: points breathe slightly, a lens under the cursor spreads
// dense clusters apart so single decisions can be picked, and every few seconds one decision is
// re-sealed with its id, the way the ledger keeps re-verifying itself.

const WRONG = new Set(["FALSE_APPROVE", "FALSE_REJECT", "HUMAN_MISS"]);
const COL = {
  pending: [119, 128, 143], right: [95, 212, 122], wrong: [235, 98, 99], glass: [156, 195, 255],
  rule: "#1a212c", rule2: "#252e3b", dim: "#77808f", soft: "#a2abb9",
};
const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
const hash01 = s => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return ((h >>> 0) % 10000) / 10000; };

export function createField(container, data, { thresholds, onPick, onHover, reduced = false } = {}) {
  const canvas = document.createElement("canvas");
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", `Ledger field: ${data.rows.length} decisions placed by risk and confidence`);
  container.appendChild(canvas);
  const ctx = canvas.getContext("2d");
  const m = { l: 44, r: 8, t: 30, b: 26 };
  const riskMax = 0.8;
  const confs = data.rows.map(r => r[3]);
  const cMin = Math.max(0, Math.floor(Math.min(...confs) * 10) / 10);

  const pts = data.rows.map((r, i) => {
    const outcome = r[4] >= 0 ? data.outcomes[r[4]] : null;
    const state = !outcome || outcome === "UNOBSERVED" ? "pending" : WRONG.has(outcome) ? "wrong" : "right";
    return { id: r[0], verdict: data.verdicts[r[1]], risk: r[2], conf: r[3], outcome, cause: r[5] >= 0 ? data.causes[r[5]] : null,
             state, j1: hash01(r[0]) - .5, j2: hash01(r[0] + "y") - .5, order: i / data.rows.length, x: 0, y: 0 };
  });
  // draw order: pending under right under wrong
  const rank = { pending: 0, right: 1, wrong: 2 };
  const drawOrder = [...pts].sort((a, b) => rank[a.state] - rank[b.state]);

  let W = 0, H = 0, dpr = 1;
  const X = r => m.l + Math.sqrt(Math.min(r, riskMax) / riskMax) * (W - m.l - m.r);
  const Y = c => m.t + (1 - (c - cMin) / (1 - cMin)) * (H - m.t - m.b);
  function layout() {
    const r = container.getBoundingClientRect();
    dpr = Math.min(2, devicePixelRatio || 1);
    W = r.width; H = r.height;
    m.t = W < 600 ? 44 : 30;
    canvas.width = W * dpr; canvas.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    for (const p of pts) { p.x = X(p.risk) + p.j1 * 5; p.y = Y(p.conf) + p.j2 * 5; }
  }

  function frame(now) {
    const t0 = start ?? now;
    const el = (now - t0) / 1000;
    ctx.clearRect(0, 0, W, H);
    // guides: policy thresholds as geometry
    ctx.font = '11.5px "IBM Plex Sans", system-ui, sans-serif';
    ctx.lineWidth = 1;
    ctx.strokeStyle = COL.rule; ctx.fillStyle = COL.dim;
    for (const c of [cMin, (cMin + 1) / 2, 1]) {
      const y = Y(c); ctx.beginPath(); ctx.moveTo(m.l, y); ctx.lineTo(W - m.r, y); ctx.stroke();
      ctx.textAlign = "right"; ctx.fillText(`${Math.round(c * 100)}%`, m.l - 8, y + 4);
    }
    ctx.setLineDash([3, 4]); ctx.strokeStyle = COL.rule2;
    const guides = [
      [thresholds?.approve_max_risk, `approve ≤ ${Math.round((thresholds?.approve_max_risk ?? 0) * 100)}%`],
      [thresholds?.reject_min_risk, `reject ≥ ${Math.round((thresholds?.reject_min_risk ?? 0) * 100)}%`],
    ];
    ctx.textAlign = "left";
    let prevEnd = -Infinity, row = 0;
    for (const [v, label] of guides) if (v != null) {
      const x = X(v), w = ctx.measureText(label).width;
      row = x + 5 < prevEnd + 8 ? row + 1 : 0;   // stagger labels that would collide on narrow screens
      ctx.beginPath(); ctx.moveTo(x, m.t - 6); ctx.lineTo(x, H - m.b); ctx.stroke(); ctx.fillText(label, x + 5, m.t + 6 + row * 15);
      prevEnd = x + 5 + w;
    }
    if (thresholds?.min_auto_confidence != null) {
      const y = Y(thresholds.min_auto_confidence);
      ctx.beginPath(); ctx.moveTo(m.l, y); ctx.lineTo(W - m.r, y); ctx.stroke();
      ctx.textAlign = "right"; ctx.fillText("automation floor", W - m.r, y - 6);
    }
    ctx.setLineDash([]);
    ctx.textAlign = "center";
    for (const r of [0, .05, .12, .3, .6]) ctx.fillText(`${Math.round(r * 100)}%`, X(r), H - 6);

    // scan
    const intro = reduced ? 0 : 1.8;
    const period = 6.5, sweep = 4.6;
    const sp = reduced ? -1 : ((el - intro - .3) % period) / sweep;
    const scanX = sp >= 0 && sp <= 1 ? m.l + sp * (W - m.l - m.r) : -999;
    if (scanX > 0) {
      const grad = ctx.createLinearGradient(scanX - 90, 0, scanX, 0);
      grad.addColorStop(0, rgba(COL.glass, 0)); grad.addColorStop(1, rgba(COL.glass, .07));
      ctx.fillStyle = grad; ctx.fillRect(scanX - 90, m.t - 6, 90, H - m.t - m.b + 6);
      ctx.fillStyle = rgba(COL.glass, .7); ctx.fillRect(scanX, m.t - 6, 1, H - m.t - m.b + 6);
    }
    // lens and breathing
    lensA += ((mouse ? 1 : 0) - lensA) * .12;
    const R = W < 600 ? 80 : 120;
    const disp = p => {
      let x = p.x, y = p.y;
      if (!reduced) { x += Math.sin(el * .7 + p.j1 * 40) * 1.1; y += Math.cos(el * .6 + p.j2 * 40) * 1.1; }
      if (lensA > .01 && mouse) {
        const dx = x - mouse.x, dy = y - mouse.y, d = Math.hypot(dx, dy);
        if (d < R && d > .01) { const f = Math.pow(1 - d / R, 2) * 16 * lensA; x += dx / d * f; y += dy / d * f; p.lens = 1 - d / R; return [x, y]; }
      }
      p.lens = 0; return [x, y];
    };
    if (mouse && lensA > .01) {
      ctx.strokeStyle = rgba(COL.glass, .18 * lensA); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(mouse.x, mouse.y, R, 0, Math.PI * 2); ctx.stroke();
    }
    // cells
    for (const p of drawOrder) {
      const appear = reduced ? 1 : Math.min(1, Math.max(0, (el - p.order * intro) / .5));
      if (appear <= 0) continue;
      const e = 1 - Math.pow(1 - appear, 3);
      const [px, py] = disp(p); p.dx = px; p.dy = py;
      const y = py - (1 - e) * 14;
      const d = scanX - px;
      const lit = d >= 0 && d < 70 ? 1 - d / 70 : 0;
      let c = COL[p.state], a = p.state === "pending" ? .38 : p.state === "right" ? .5 : .95, s = p.state === "wrong" ? 4 : 3;
      if (lit > 0 && p.state !== "wrong") { c = COL.glass; a = Math.max(a, .35 + .6 * lit); }
      if (p.lens > 0) { a = Math.min(1, a + p.lens * .5); s += p.lens * 1.5; }
      ctx.fillStyle = rgba(c, a * e);
      ctx.fillRect(px - s / 2, y - s / 2, s, s);
      if (p.state === "wrong" && !reduced) {
        const pulse = (Math.sin(el * 2.2 + p.j1 * 9) + 1) / 2;
        ctx.strokeStyle = rgba(COL.wrong, .12 + .25 * pulse * e);
        ctx.beginPath(); ctx.arc(px, y, 5 + pulse * 3, 0, Math.PI * 2); ctx.stroke();
      }
    }
    // a decision is re-sealed every 3.2 s: ring out from it and print its id
    if (!reduced && el > intro + .6) {
      const k = Math.floor((el - intro) / 3.2), ph = ((el - intro) % 3.2) / 3.2;
      if (k !== sealK) { sealK = k; sealP = pts[(Math.random() * pts.length) | 0]; }
      if (sealP && ph < .55) {
        const q = ph / .55, ease = 1 - Math.pow(1 - q, 3), x = sealP.dx ?? sealP.x, y = sealP.dy ?? sealP.y;
        ctx.strokeStyle = rgba(COL.glass, .7 * (1 - q)); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.arc(x, y, 4 + ease * 26, 0, Math.PI * 2); ctx.stroke();
        ctx.fillStyle = rgba(COL.glass, 1 - q); ctx.fillRect(x - 2.5, y - 2.5, 5, 5);
        ctx.font = '500 11px "IBM Plex Mono", ui-monospace, monospace';
        ctx.textAlign = x > W - 200 ? "right" : "left";
        ctx.fillStyle = rgba([238, 235, 229], .85 * Math.min(1, (1 - q) * 2));
        ctx.fillText(`sealed ${sealP.id.slice(0, 15)}`, x + (x > W - 200 ? -12 : 12), y - 10);
      }
    }
    if (hover) {
      ctx.strokeStyle = "#eeebe5"; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(hover.dx ?? hover.x, hover.dy ?? hover.y, 7, 0, Math.PI * 2); ctx.stroke();
    }
    if (!reduced && running) raf = requestAnimationFrame(frame);
  }

  let start = null, raf = 0, running = false, hover = null, mouse = null, lensA = 0, sealK = -1, sealP = null;
  const play = () => { if (running) return; running = true; raf = requestAnimationFrame(t => { start ??= t; frame(t); }); };
  const pause = () => { running = false; cancelAnimationFrame(raf); };
  const ro = new ResizeObserver(() => { layout(); if (!running) frame(performance.now()); });
  ro.observe(container);
  layout();
  const io = new IntersectionObserver(([en]) => (en.isIntersecting ? play() : pause()));
  if (reduced) frame(performance.now()); else io.observe(container);

  const pick = e => {
    const r = canvas.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    let best = null, bd = 100;
    for (const p of pts) { const d = ((p.dx ?? p.x) - x) ** 2 + ((p.dy ?? p.y) - y) ** 2; if (d < bd) { bd = d; best = p; } }
    return best;
  };
  canvas.addEventListener("pointermove", e => {
    const r = canvas.getBoundingClientRect();
    mouse = { x: e.clientX - r.left, y: e.clientY - r.top };
    hover = pick(e);
    canvas.style.cursor = hover ? "pointer" : "crosshair";
    onHover?.(hover, e);
    if (reduced) frame(performance.now());
  });
  canvas.addEventListener("pointerleave", () => { hover = null; mouse = null; onHover?.(null); if (reduced) frame(performance.now()); });
  canvas.addEventListener("click", e => { const p = pick(e); if (p) onPick?.(p); });

  const counts = { total: pts.length, wrong: pts.filter(p => p.state === "wrong").length,
                   right: pts.filter(p => p.state === "right").length, pending: pts.filter(p => p.state === "pending").length };
  return { counts, destroy() { pause(); ro.disconnect(); io.disconnect(); canvas.remove(); } };
}

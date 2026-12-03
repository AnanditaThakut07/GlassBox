// Dependency-free SVG charts with a crosshair tooltip, a legend, direct end labels and a table view.
// Lines draw in left to right (a clip reveal) when they scroll into view; bars grow from the baseline.

const NS = "http://www.w3.org/2000/svg";
const tip = () => document.getElementById("tooltip");
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
let uid = 0;

function el(name, attrs = {}, parent) {
  const n = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}
function niceTicks(min, max, count = 4) {
  if (min === max) max = min + 1;
  const span = max - min, step0 = Math.pow(10, Math.floor(Math.log10(span / count))), err = (span / count) / step0;
  const step = step0 * (err >= 7.5 ? 10 : err >= 3.5 ? 5 : err >= 1.5 ? 2 : 1);
  const lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step, ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(+v.toFixed(10));
  return ticks;
}
export function showTip(html, evt) {
  const t = tip(); t.innerHTML = html; t.hidden = false;
  const pad = 14, w = t.offsetWidth, h = t.offsetHeight;
  let x = evt.clientX + pad, y = evt.clientY + pad;
  if (x + w > innerWidth - 8) x = evt.clientX - w - pad;
  if (y + h > innerHeight - 8) y = evt.clientY - h - pad;
  t.style.left = `${x}px`; t.style.top = `${y}px`;
}
export const hideTip = () => { tip().hidden = true; };

function onView(node, fn) {
  if (reduced()) return fn(true);
  const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { io.disconnect(); fn(false); } }, { rootMargin: "0px 0px -12% 0px" });
  io.observe(node);
}

/** lineChart(container, {series:[{name,label?,color,values:[{x,y}],dashed?}], format, markers, yMin?, yMax?, height?, xFormat?, xLabel}) */
export function lineChart(container, opts) {
  const { series, format = v => v.toFixed(2), markers = [], height = 240, xFormat = x => `M${x}` } = opts;
  container.innerHTML = "";
  container.classList.add("chart");
  if (series.length > 1) {
    const lg = document.createElement("div");
    lg.className = "chart-legend";
    lg.innerHTML = series.map(s => `<span><i class="${s.dashed ? "dash" : ""}" style="background:${s.color};color:${s.color}"></i>${s.name}</span>`).join("");
    container.appendChild(lg);
  }
  const W = Math.max(container.clientWidth || 560, 320), H = height;
  const m = { t: 12, r: 78, b: 26, l: 46 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.ariaLabel || "line chart" }, container);
  const xs = [...new Set(series.flatMap(s => s.values.map(p => p.x)))].sort((a, b) => a - b);
  const ys = series.flatMap(s => s.values.map(p => p.y)).filter(v => v != null && !Number.isNaN(v));
  let yMin = opts.yMin ?? Math.min(...ys), yMax = opts.yMax ?? Math.max(...ys);
  const ticks = niceTicks(yMin, yMax);
  yMin = ticks[0]; yMax = ticks[ticks.length - 1];
  const X = x => m.l + (x - xs[0]) / ((xs[xs.length - 1] - xs[0]) || 1) * (W - m.l - m.r);
  const Y = y => m.t + (1 - (y - yMin) / ((yMax - yMin) || 1)) * (H - m.t - m.b);

  for (const t of ticks) {
    el("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t), class: "gridline" }, svg);
    el("text", { x: m.l - 8, y: Y(t) + 4, "text-anchor": "end", class: "axis-label" }, svg).textContent = format(t);
  }
  const fit = Math.max(2, Math.floor((W - m.l - m.r) / 42)), every = Math.ceil(xs.length / fit), last = xs.length - 1;
  xs.forEach((x, i) => {
    if ((i % every === 0 && last - i >= every) || i === last)
      el("text", { x: X(x), y: H - 6, "text-anchor": "middle", class: "axis-label" }, svg).textContent = xFormat(x);
  });
  for (const mk of markers) {
    if (mk.x < xs[0] || mk.x > xs[xs.length - 1]) continue;
    el("line", { x1: X(mk.x), x2: X(mk.x), y1: m.t, y2: H - m.b, class: "shift" }, svg);
    if (mk.label) el("text", { x: X(mk.x) + 4, y: m.t + 10, class: "shift-label" }, svg).textContent = mk.label;
  }
  const clipId = `clip${++uid}`;
  const clipRect = el("rect", { x: 0, y: 0, width: reduced() ? W : m.l, height: H }, el("clipPath", { id: clipId }, el("defs", {}, svg)));
  const plot = el("g", { "clip-path": `url(#${clipId})` }, svg);
  const labels = [];
  for (const s of series) {
    const pts = s.values.filter(p => p.y != null && !Number.isNaN(p.y));
    if (!pts.length) continue;
    const d = pts.map((p, i) => `${i ? "L" : "M"}${X(p.x).toFixed(1)},${Y(p.y).toFixed(1)}`).join("");
    el("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round",
      "stroke-dasharray": s.dashed ? "5 4" : "none", opacity: s.dashed ? .8 : 1 }, plot);
    const lp = pts[pts.length - 1];
    el("circle", { cx: X(lp.x), cy: Y(lp.y), r: 4, fill: s.color, stroke: "var(--surface)", "stroke-width": 2 }, plot);
    labels.push({ y: Y(lp.y), x: X(lp.x) + 9, text: s.label ?? s.name });
  }
  labels.sort((a, b) => a.y - b.y);
  for (let i = 1; i < labels.length; i++) if (labels[i].y - labels[i - 1].y < 14) labels[i].y = labels[i - 1].y + 14;
  const labelEls = labels.map(l => { const t = el("text", { x: l.x, y: l.y + 4, class: "series-label" }, svg); t.textContent = l.text; return t; });

  onView(svg, instant => {
    if (instant || !window.gsap) { clipRect.setAttribute("width", W); return; }
    window.gsap.set(labelEls, { opacity: 0 });
    window.gsap.to(clipRect, { attr: { width: W }, duration: 1.8, ease: "power2.inOut" });
    window.gsap.to(labelEls, { opacity: 1, duration: .5, delay: 1.5, stagger: .1 });
  });

  const cross = el("line", { y1: m.t, y2: H - m.b, class: "crosshair", visibility: "hidden" }, svg);
  const dots = series.map(s => el("circle", { r: 4.5, fill: s.color, stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" }, svg));
  const hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent" }, svg);
  hit.addEventListener("pointermove", evt => {
    const r = svg.getBoundingClientRect(), px = (evt.clientX - r.left) * (W / r.width);
    const x = xs.reduce((a, b) => Math.abs(X(b) - px) < Math.abs(X(a) - px) ? b : a, xs[0]);
    cross.setAttribute("x1", X(x)); cross.setAttribute("x2", X(x)); cross.setAttribute("visibility", "visible");
    let rows = "";
    series.forEach((s, i) => {
      const p = s.values.find(v => v.x === x);
      if (!p || p.y == null || Number.isNaN(p.y)) { dots[i].setAttribute("visibility", "hidden"); return; }
      dots[i].setAttribute("cx", X(x)); dots[i].setAttribute("cy", Y(p.y)); dots[i].setAttribute("visibility", "visible");
      rows += `<div class="t-row"><span><i style="background:${s.color}"></i>${s.name}</span><b>${format(p.y)}</b></div>`;
    });
    const mk = markers.filter(k => k.x === x).map(k => `<div class="dim" style="margin-top:4px">${k.title || k.label}</div>`).join("");
    showTip(`<div style="margin-bottom:4px"><b>${xFormat(x)}</b></div>${rows}${mk}`, evt);
  });
  hit.addEventListener("pointerleave", () => { hideTip(); cross.setAttribute("visibility", "hidden"); dots.forEach(d => d.setAttribute("visibility", "hidden")); });

  const det = document.createElement("details");
  det.className = "table-view";
  det.innerHTML = `<summary>Show data table</summary><div class="table-wrap"><table><thead><tr><th>${opts.xLabel || "x"}</th>${series.map(s => `<th class="num">${s.name}</th>`).join("")}</tr></thead><tbody>${
    xs.map(x => `<tr><td>${xFormat(x)}</td>${series.map(s => { const p = s.values.find(v => v.x === x); return `<td class="num">${p && p.y != null ? format(p.y) : "–"}</td>`; }).join("")}</tr>`).join("")
  }</tbody></table></div>`;
  container.appendChild(det);
}

/** barChart(container, {items:[{label, value, note?}], format, color}): horizontal bars, sorted by caller. */
export function barChart(container, opts) {
  const { items, format = v => v.toFixed(1), color = "var(--series-1)" } = opts;
  container.innerHTML = "";
  container.classList.add("chart");
  const W = Math.max(container.clientWidth || 560, 320), row = 32, m = { t: 4, r: 56, b: 4, l: 170 };
  const H = m.t + m.b + row * items.length;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.ariaLabel || "bar chart" }, container);
  const max = Math.max(...items.map(i => i.value), 1e-9);
  const bars = [];
  items.forEach((it, i) => {
    const y = m.t + i * row, bw = Math.max(2, (it.value / max) * (W - m.l - m.r));
    el("text", { x: m.l - 12, y: y + row / 2 + 4, "text-anchor": "end", class: "axis-label", style: "font-size:12.5px;fill:var(--soft)" }, svg).textContent = it.label;
    const bar = el("rect", { x: m.l, y: y + 8, width: reduced() ? bw : 0, height: row - 16, rx: 3, fill: color }, svg);
    const val = el("text", { x: m.l + bw + 8, y: y + row / 2 + 4, class: "series-label" }, svg);
    val.textContent = format(it.value);
    bars.push([bar, bw]);
    const hit = el("rect", { x: 0, y, width: W, height: row, fill: "transparent" }, svg);
    hit.addEventListener("pointermove", e => { bar.setAttribute("opacity", ".8"); showTip(`<b>${it.label}</b><div>${format(it.value)}</div>${it.note ? `<div class="dim">${it.note}</div>` : ""}`, e); });
    hit.addEventListener("pointerleave", () => { bar.removeAttribute("opacity"); hideTip(); });
  });
  onView(svg, instant => {
    if (instant || !window.gsap) { bars.forEach(([b, w]) => b.setAttribute("width", w)); return; }
    bars.forEach(([b, w], i) => window.gsap.to(b, { attr: { width: w }, duration: 1.1, ease: "expo.out", delay: i * .06 }));
  });
}

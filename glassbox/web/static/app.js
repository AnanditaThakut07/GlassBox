import { lineChart, barChart, showTip, hideTip } from "./charts.js";
import { createField } from "./field.js";
import {
  smoothScroll, scrollTop, scrollToY, pageScope, inScope, refresh, reveal, splitRise, odometer, decrypt,
  bindPointerFx, topbarBehaviour, reduced, hasGsap,
} from "./fx.js";
import * as L from "./labels.js";
import { verifyLedger, witnesses } from "./verify.js";

const $app = document.getElementById("app");
const API = (window.GLASSBOX_API || "").replace(/\/$/, "");
let CONFIG = null;
let CASES = [];
let pageCleanup = [];

// ------------------------------------------------------------------ helpers
async function api(path, opts = {}) {
  const res = await fetch(API + path, {
    headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw new Error((data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : res.statusText);
  return data;
}
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (v, d = 1) => v == null || Number.isNaN(v) ? "–" : `${(v * 100).toFixed(d)}%`;
const inr = v => v == null ? "–" : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
const num = (v, d = 2) => v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(d);
const int = v => Number(v ?? 0).toLocaleString("en-IN");
const human = s => esc(String(s ?? "").replace(/_/g, " ").toLowerCase());
const val = v => esc(typeof v === "number" ? v.toLocaleString("en-IN") : v);
const VERDICT_LABEL = {
  APPROVE: "Approve", CONDITIONAL_APPROVE: "Conditional approve", REJECT: "Reject",
  ESCALATE_TO_HUMAN: "Escalate to human", INSUFFICIENT_EVIDENCE: "Insufficient evidence",
};
const verdict = (v, lg = false) => `<span class="verdict v-${esc(v)}${lg ? " lg" : ""}"><i aria-hidden="true"></i>${esc(VERDICT_LABEL[v] || v)}</span>`;
const TAG = { PASS: "good", FAIL: "crit", NOT_EVALUABLE: "warn", WAIVED: "glass", NOT_APPLICABLE: "" };
const SEV = { LOW: "", MEDIUM: "warn", HIGH: "crit", CRITICAL: "crit" };
const tag = (text, kind = "") => `<span class="tag ${kind}">${text}</span>`;
const OUTCOME_TEXT = {
  CORRECT_APPROVE: "approved and repaid", CORRECT_REJECT: "declined, and would have gone bad",
  FALSE_APPROVE: "approved, then went bad", FALSE_REJECT: "declined, but would have repaid",
  ESCALATION_CONFIRMED: "escalated, and the human agreed", ESCALATION_SAVED: "escalated, and the human caught a mistake",
  ESCALATION_RECOVERED: "escalated, and the human recovered a good loan", HUMAN_MISS: "escalated, but the human got it wrong",
  UNOBSERVED: "outcome not observable",
};
const loadingView = (msg = "") => { $app.innerHTML = `<div class="boot"><div style="text-align:center"><span class="mark big" aria-hidden="true"><i></i></span>${msg ? `<p class="dim" style="margin-top:18px">${esc(msg)}</p>` : ""}</div></div>`; };
const fail = e => { $app.innerHTML = `<div class="page"><div class="panel"><h2 class="display" style="font-size:2rem">Something went wrong</h2><p class="err" style="margin-top:10px">${esc(e.message || e)}</p><a class="btn ghost" style="margin-top:18px" href="#/">Back to the start</a></div></div>`; };
function busy(btn, label) { btn.disabled = true; btn.dataset.label = btn.innerHTML; btn.innerHTML = label; }
function idle(btn) { btn.disabled = false; btn.innerHTML = btn.dataset.label; }
const go = hash => { location.hash = hash; };
const onCleanup = fn => pageCleanup.push(fn);

// ------------------------------------------------------------------ chrome
async function refreshChainPill() {
  const pill = document.getElementById("chain-pill");
  try {
    const v = await api("/audit/verify");
    pill.className = `chain ${v.valid ? "ok" : "bad"}`;
    pill.querySelector(".txt").textContent = v.valid ? `chain verified · ${int(v.entries)}` : `chain broken at #${v.broken_at_seq}`;
  } catch { pill.querySelector(".txt").textContent = "chain unavailable"; }
}

const TOUR = () => {
  const byKey = k => CASES.find(c => c.key === k)?.trace_id;
  return [
    ["Sources disagree, so it escalates", byKey("conflict_escalation") && `#/trace/${byKey("conflict_escalation")}`],
    ["A lying source, traced after the fact", byKey("source_error") && `#/trace/${byKey("source_error")}/outcome`],
    ["It learns: 18 months replayed", "#/learning"],
    ["Try to tamper with the ledger", "#/audit"],
    ["Build your own applicant", "#/decide"],
  ].filter(([, h]) => h);
};
function renderTour() {
  const box = document.getElementById("tour");
  const closed = localStorage.getItem("gb-tour") !== "open";
  box.className = `tour${closed ? " closed" : ""}`;
  box.innerHTML = `<header role="button" tabindex="0" aria-expanded="${!closed}"><span class="mark" aria-hidden="true"><i></i></span><b>60-second tour</b><span class="tg" aria-hidden="true">▾</span></header>
    <ol>${TOUR().map(([t, h], i) => `<li><a href="${h}" data-tour="${h}"><span class="n">${i + 1}</span>${esc(t)}</a></li>`).join("")}</ol>`;
  const toggle = () => { const c = box.classList.toggle("closed"); localStorage.setItem("gb-tour", c ? "closed" : "open"); box.querySelector("header").setAttribute("aria-expanded", !c); };
  box.querySelector("header").addEventListener("click", toggle);
  box.querySelector("header").addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
  markTour();
}
const markTour = () => document.querySelectorAll("#tour a").forEach(a => a.classList.toggle("here", a.getAttribute("href") === location.hash));

// ------------------------------------------------------------------ router
const routes = [
  [/^$/, landing], [/^decide$/, decidePage], [/^decisions$/, decisionsPage],
  [/^trace\/([^/]+)(?:\/(\w+))?$/, tracePage], [/^learning$/, learningPage], [/^audit$/, auditPage], [/^api$/, apiPage],
];
async function route() {
  const path = location.hash.replace(/^#\/?/, "");
  pageCleanup.forEach(fn => fn()); pageCleanup = [];
  pageScope();
  hideTip();
  document.querySelectorAll("#nav a").forEach(a => {
    const target = a.getAttribute("href").replace(/^#\/?/, "");
    a.classList.toggle("active", target === path || (target === "decisions" && path.startsWith("trace/")));
  });
  markTour();
  for (const [re, fn] of routes) {
    const m = path.match(re);
    if (m) {
      try { await fn(...m.slice(1).map(x => x && decodeURIComponent(x))); } catch (e) { fail(e); }
      $app.focus({ preventScroll: true });
      reveal($app);
      requestAnimationFrame(refresh);
      return;
    }
  }
  $app.innerHTML = `<div class="page"><p class="muted">Page not found. <a href="#/">Go to the start</a></p></div>`;
}
addEventListener("hashchange", () => { scrollTop(); route(); });

// ------------------------------------------------------------------ landing
const STAGES = [
  ["Evidence", "Every fact, its source, how fresh it is and how far that source is trusted."],
  ["Reasoning", "Ordered steps from ingestion to verdict, each citing its inputs."],
  ["Uncertainty", "Risk with a conformal band, model disagreement and novelty."],
  ["Conflicts", "Where sources disagree, how it was resolved, what is missing."],
  ["Policy", "Named credit rules: pass, fail, not evaluable, or a narrow pass."],
  ["Decision", "The verdict, calibrated confidence, conditions or a human referral."],
  ["Outcome", "What really happened, which part was wrong, what it learned."],
];

async function landing() {
  loadingView();
  const [stats, field, replay] = await Promise.all([api("/stats"), api("/decisions/field").catch(() => null), api("/learning/replay")]);
  const story = CASES.find(c => c.key === "source_error") || CASES.find(c => c.key === "conflict_escalation") || CASES[0];
  const t = story ? await api(`/decisions/${encodeURIComponent(story.trace_id)}`).catch(() => null) : null;
  const h = replay.summary?.headline;
  const afterKey = h && Object.keys(h).find(k => k.startsWith("after_month_"));
  const after = afterKey && h[afterKey];

  $app.innerHTML = `
  <section class="hero">
    <div class="copy">
      <div class="wordmark" id="wm">Glass<em>Box</em></div>
      <h1 id="hero-h">Every loan decision explains itself, and every mistake teaches it something.</h1>
      <p class="lead" data-reveal>It decides Indian retail loans from conflicting, incomplete evidence. Each decision carries its own audit trail, sealed into a hash chain. When the outcome arrives, it works out which part was wrong and learns from it.</p>
      <div class="cta" data-reveal>
        <a class="btn" data-magnet href="#/decide">Make a decision <span class="arrow">→</span></a>
        <button class="btn ghost" id="open-story">Open one up</button>
      </div>
      <div class="live" data-reveal>
        <div class="stat"><span class="label">Decisions sealed</span><div class="fig" id="s-dec"></div></div>
        <div class="stat"><span class="label">Outcomes fed back</span><div class="fig" id="s-out"></div></div>
        <div class="stat"><span class="label">Mistakes traced to a cause</span><div class="fig glass" id="s-err"></div></div>
      </div>
    </div>
    <div class="field-wrap" id="field">
      <div class="field-caption" id="field-cap">Every decision on record, placed by risk and confidence</div>
      <div class="field-legend"><span><i style="background:#77808f"></i>awaiting outcome</span><span><i style="background:#5fd47a"></i>proved right</span><span><i style="background:#eb6263"></i>proved wrong</span></div>
      <div class="field-axis y">how sure the engine was →</div>
    </div>
    <div class="scroll-cue"><i></i>Point at a cell to read a decision. Click it to open the full record.</div>
  </section>

  ${t ? `<section class="story" id="story"><div class="story-pin" id="story-pin">
    <div>
      <h2 id="story-h">Open any decision. <em>Nothing</em> is hidden.</h2>
      <p class="lead">A real record from the ledger: <b>${esc(story.title.toLowerCase())}</b>. ${esc(story.description)}</p>
      <ol class="stages" id="stages">${STAGES.map(([n], i) => `<li data-i="${i}"><span class="bar"></span>${n}</li>`).join("")}</ol>
      <a class="btn ghost small" style="margin-top:22px" href="#/trace/${encodeURIComponent(t.trace_id)}">Open the full record <span class="arrow">→</span></a>
    </div>
    <div class="stage-view" id="stage-view">${STAGES.map(([n, d], i) => `<article class="stage-card" data-i="${i}">
      <div class="kicker">${tag(`${i + 1} / 7`)}<span>${esc(d)}</span></div><h3>${n}</h3><div class="body">${STORY[i](t)}</div></article>`).join("")}</div>
  </div></section>` : ""}

  ${after ? `<section class="wrap section" id="learns">
    <div class="section-head"><h2 id="learn-h">It learns from being wrong.</h2>
      <p>Eighteen months of applications replayed twice, against the same hidden truth: once with the day-one engine frozen, once with GlassBox learning. Neither is told that a valuer starts inflating, a forged-payslip ring appears, or gig incomes collapse.</p></div>
    <div class="grid g4">
      ${[["Lost on bad auto-approvals", `₹${after.LEARNING.loss_on_bad_auto_approvals_lakh.toFixed(1)}L`, `static ₹${after.STATIC.loss_on_bad_auto_approvals_lakh.toFixed(1)}L`],
         ["Confidence calibration error", after.LEARNING.confidence_ece.toFixed(3), `static ${after.STATIC.confidence_ece.toFixed(3)} · lower is better`],
         ["Source-trust error vs truth", h.source_trust_mae_final.LEARNING.toFixed(3), `static ${h.source_trust_mae_final.STATIC.toFixed(3)} · lower is better`],
         ["Escalations that caught a mistake", pct(after.LEARNING.escalation_precision), `static ${pct(after.STATIC.escalation_precision)}`]]
        .map(([l, v, s], i) => `<div class="panel spot stat" data-reveal><span class="label">${l}</span><div class="fig${i === 0 ? " glass" : ""}" data-odo="${esc(v)}"></div><div class="sub">${esc(s)}</div></div>`).join("")}
    </div>
    <div class="grid g2" style="margin-top:16px">
      <div class="panel" data-reveal><div class="chart-title">Net value per 1,000 applications</div><div class="chart-sub">₹ lakh, after the regime shifts (dashed lines) begin</div><div id="lc-value"></div></div>
      <div class="panel" data-reveal><div class="chart-title">Did it find the forged payslips?</div><div class="chart-sub">Learned trust in salary-slip uploads against their hidden true reliability</div><div id="lc-trust"></div></div>
    </div>
    <p style="margin-top:16px" data-reveal><a href="#/learning">Everything it learned, month by month <span class="arrow">→</span></a></p>
  </section>` : ""}

  <section class="wrap section">
    <div class="section-head"><h2 id="tamper-h">Try to rewrite history.</h2>
      <p>Each ledger entry stores <code>SHA-256(previous hash + entry)</code>. Change one past decision by a single character and every link after it breaks. Try it on a copy: the real ledger is never touched.</p></div>
    <div class="panel" data-reveal>
      <div class="row"><button class="btn danger" id="tamper">Flip a past decision</button><span class="spacer"></span><span class="dim" id="tamper-status">The latest entries in the live ledger</span></div>
      <div class="chain-vis" id="chain"></div>
      <div id="tamper-out"></div>
    </div>
  </section>

  <section class="wrap section">
    <div class="section-head"><h2>Cases from the ledger.</h2><p>Real records picked by what happened to them, from a clean approval to a rule that may be too strict.</p></div>
    <div class="grid g4">${CASES.map(c => `<a class="panel spot case" data-reveal href="#/trace/${encodeURIComponent(c.trace_id)}">
      <span class="k">${verdictDot(c.verdict)}</span><h3>${esc(c.title)}</h3><p>${esc(c.description)}</p>
      <span class="go"><span class="mono">${esc(c.application_id)}</span><span>Open →</span></span></a>`).join("")}</div>
  </section>

  <section class="big-cta">
    <h2 id="cta-h">Open the box.</h2>
    <p class="lead" style="margin:16px auto 0">Build an applicant, inject a forged payslip or a missing document, and watch it decide, explain and seal the result.</p>
    <div class="row"><a class="btn" data-magnet href="#/decide">Make a decision <span class="arrow">→</span></a><a class="btn ghost" href="#/audit">Verify the ledger</a></div>
  </section>`;

  // hero motion
  splitRise($app.querySelector("#wm"), { stagger: .02 });
  splitRise($app.querySelector("#hero-h"), { delay: .25 });
  const wrong = !field ? null : field.rows.filter(r => r[4] >= 0 && r[5] >= 0 && ["FALSE_APPROVE", "FALSE_REJECT", "HUMAN_MISS"].includes(field.outcomes[r[4]])).length;
  odometer($app.querySelector("#s-dec"), int(stats.traces), { delay: .5 });
  odometer($app.querySelector("#s-out"), int(stats.outcomes), { delay: .62 });
  if (wrong == null) $app.querySelector("#s-err").closest(".stat").remove();
  else odometer($app.querySelector("#s-err"), int(wrong), { delay: .74 });
  $app.querySelectorAll("[data-odo]").forEach(el => odometer(el, el.dataset.odo, { scroll: true }));
  ["#story-h", "#learn-h", "#tamper-h", "#cta-h"].forEach(s => splitRise($app.querySelector(s), { scroll: true }));

  // the ledger field (optional: the landing still works if this one call fails)
  if (!field) $app.querySelector("#field").remove(), $app.querySelector(".scroll-cue")?.remove();
  else {
  const f = createField($app.querySelector("#field"), field, {
    thresholds: CONFIG?.thresholds, reduced: reduced(),
    onHover: (p, e) => p ? showTip(`<div style="margin-bottom:6px">${verdict(p.verdict)}</div>
      <div class="t-row"><span>risk</span><b>${pct(p.risk)}</b></div><div class="t-row"><span>confidence</span><b>${pct(p.conf, 0)}</b></div>
      <div class="dim" style="margin-top:6px">${esc(p.outcome ? OUTCOME_TEXT[p.outcome] || human(p.outcome) : "awaiting outcome")}${p.cause ? ` · blamed on ${human(p.cause)}` : ""}</div>
      <div class="dim mono" style="margin-top:4px;font-size:11px">${esc(p.id)} · click to open</div>`, e) : hideTip(),
    onPick: p => go(`#/trace/${encodeURIComponent(p.id)}`),
  });
  onCleanup(() => f.destroy());
  $app.querySelector("#field-cap").textContent = `${int(f.counts.total)} decisions · ${int(f.counts.right)} proved right · ${int(f.counts.wrong)} proved wrong`;
  }

  $app.querySelector("#open-story")?.addEventListener("click", () => {
    const s = $app.querySelector("#story");
    if (s) scrollToY(s.getBoundingClientRect().top + scrollY);
  });

  // story: pinned on wide screens, stacked otherwise
  if (t) storyScroll();

  // learning charts
  if (after) {
    const cm = replay.cohort_metrics, shifts = shiftMarkers(replay.summary);
    lineChart($app.querySelector("#lc-value"), { markers: shifts, xLabel: "live month", height: 220,
      series: armSeries(cm, "value_per_1000_apps_lakh"), format: v => `₹${v.toFixed(0)}L`, ariaLabel: "net value per 1000 applications by month" });
    const p = "salary_slip_upload", tv = replay.true_reliability.map(r => ({ x: r.month, y: r[p] }));
    lineChart($app.querySelector("#lc-trust"), { markers: shifts, xLabel: "live month", height: 220, yMax: 1, format: v => pct(v, 0),
      series: [{ name: "Learned trust", label: "learned", color: "var(--series-1)", values: replay.trust_path_learning.map(r => ({ x: r.month, y: r[p] })) },
               { name: "Hidden truth", label: "truth", color: "var(--series-2)", dashed: true, values: tv.map((r, i) => ({ x: r.x, y: i ? (r.y + tv[i - 1].y) / 2 : r.y })) }],
      ariaLabel: "learned trust in salary slip uploads against hidden truth" });
  }

  // chain
  const entries = await api("/audit/entries?limit=8");
  chainWidget($app.querySelector("#chain"), entries, $app.querySelector("#tamper"), $app.querySelector("#tamper-out"), $app.querySelector("#tamper-status"));
}

const verdictDot = v => v ? verdict(v) : "";
const shiftMarkers = s => Object.entries(s?.regime_shifts || {}).map(([k, v]) => ({ x: v.from_live_month, label: "", title: `${String(k).replace(/_/g, " ")} begins` }));
const armSeries = (cm, col) => [
  { name: "GlassBox (learning)", label: "learning", color: "var(--series-1)", values: cm.filter(r => r.arm === "LEARNING").map(r => ({ x: r.month, y: r[col] })) },
  { name: "Static engine", label: "static", color: "var(--series-2)", values: cm.filter(r => r.arm === "STATIC").map(r => ({ x: r.month, y: r[col] })) },
];

// the seven parts of one real record, compact
const STORY = [
  t => t.evidence_used.filter(e => e.resolution_role !== "IGNORED").slice(0, 7).map(e => `<div class="ev-row">
      <span class="mono dim">${esc(e.field)}</span>
      <span>${val(e.value)} <span class="dim">· ${esc(e.provider || human(e.source))}</span>${e.is_stale ? ` ${tag("stale", "warn")}` : ""}${e.resolution_role === "REJECTED" ? ` ${tag("rejected", "crit")}` : ""}</span>
      <span class="trust" title="trust ${pct(e.source_reliability, 0)}"><i style="width:${Math.round((e.source_reliability || 0) * 100)}%"></i></span></div>`).join("")
    + `<p class="dim" style="margin-top:12px;font-size:13px">${t.evidence_used.length} facts in total. Bars show how far each source is trusted, learned from past outcomes.</p>`,
  t => `<ol class="steps">${t.reasoning_path.slice(0, 7).map(s => `<li><div><b>${human(s.name)}</b><div class="muted" style="font-size:13.5px">${esc(s.summary)}</div></div></li>`).join("")}</ol>`,
  t => { const u = t.uncertainty, cfg = CONFIG?.thresholds || {}; return `<div class="grid g3">
      <div class="stat"><span class="label">Risk, calibrated</span><div class="fig">${pct(u.risk)}</div><div class="sub">range ${pct(u.risk_low)} to ${pct(u.risk_high)}</div></div>
      <div class="stat"><span class="label">Model disagreement</span><div class="fig">${num(u.ensemble_std, 3)}</div><div class="sub">across 5 bootstrap models</div></div>
      <div class="stat"><span class="label">Novelty</span><div class="fig">${pct(u.novelty_percentile, 0)}</div><div class="sub">vs training applicants</div></div></div>
      <div style="margin-top:22px">${band(u, cfg)}</div>`; },
  t => (t.conflicts[0] ? (c => `<div class="row">${tag(esc(c.code), "glass")}${tag(esc(c.severity), SEV[c.severity])}${c.decision_critical ? tag("could change the verdict", "crit") : ""}</div>
      <div class="claims">${c.claims.map(cl => `<div class="claim ${cl.provider === c.chosen_provider ? "chosen" : ""}"><span><b>${esc(cl.provider || "applicant")}</b> claims ${val(cl.value)}</span><span class="dim">trust ${pct(cl.effective_reliability, 0)}</span></div>`).join("")}</div>
      <p class="muted" style="margin-top:12px;font-size:13.5px">${esc(c.rationale)}</p>`)(t.conflicts[0]) : `<p class="muted">No sources disagreed on this application.</p>`)
    + (t.missing_information.length ? `<p class="dim" style="margin-top:14px;font-size:13px">${t.missing_information.length} piece${t.missing_information.length > 1 ? "s" : ""} of evidence missing: ${t.missing_information.map(m => human(m.source)).join(", ")}.</p>` : ""),
  t => { const rules = [...t.policy_evaluations].sort((a, b) => (b.effect !== "NONE") - (a.effect !== "NONE") || (b.result === "FAIL") - (a.result === "FAIL")).slice(0, 6);
    return `<div class="table-wrap"><table><tbody>${rules.map(p => `<tr><td><b class="mono">${esc(p.rule_id)}</b><div class="dim" style="font-size:12.5px">${esc(p.description)}</div></td><td>${tag(esc(p.result), TAG[p.result])}${p.fragile ? ` ${tag("narrow pass", "warn")}` : ""}</td></tr>`).join("")}</tbody></table></div>`; },
  t => { const d = t.decision; return `${verdict(d.verdict, true)}
      <div class="row" style="margin-top:14px">${tag(`${pct(d.decision_confidence, 0)} confident`, "glass")}${d.verdict !== d.automated_verdict ? tag(`engine alone: ${esc(VERDICT_LABEL[d.automated_verdict])}`) : ""}</div>
      <ul style="margin:16px 0 0;padding-left:18px;color:var(--soft);font-size:14px">${d.rationale.slice(0, 4).map(r => `<li style="margin:4px 0">${esc(r)}</li>`).join("")}</ul>`; },
  t => { const o = t.post_decision_outcome; if (!o) return `<p class="muted">No outcome observed yet.</p>`;
    const c = o.comparison || {}, a = o.attribution;
    return `<div class="row">${tag(esc(OUTCOME_TEXT[c.outcome_class] || human(c.outcome_class)), c.automated_correct === false ? "crit" : "good")}${c.overconfident ? tag("overconfident", "crit") : ""}</div>
      <p class="muted" style="margin-top:12px;font-size:14px">Predicted risk ${pct(c.predicted_risk)}; the borrower ${o.bad_6m == null ? "could not be observed" : o.bad_6m ? "went 60+ days past due" : "repaid"}.</p>
      ${a?.blame?.length ? `<div class="claims">${a.blame.slice(0, 3).map(b => `<div class="claim lied"><span><b>${human(b.cause)}</b> <span class="dim mono">${esc(b.node)}</span></span><span>${pct(b.share, 0)} of the blame</span></div>`).join("")}</div>
      <p class="dim" style="margin-top:12px;font-size:13px">Found by counterfactual replay: re-deciding with one ingredient fixed at a time. The blamed source's trust drops at the next learning update.</p>` : ""}`; },
];

function storyScroll() {
  const pin = $app.querySelector("#story-pin"), view = $app.querySelector("#stage-view");
  const cards = [...view.querySelectorAll(".stage-card")], items = [...$app.querySelectorAll("#stages li")];
  let cur = -1;
  const set = i => {
    if (i === cur) return;
    items.forEach((li, k) => { li.classList.toggle("on", k === i); li.classList.toggle("done", k < i); });
    if (hasGsap() && !reduced()) {
      if (cur >= 0) window.gsap.to(cards[cur], { autoAlpha: 0, y: i > cur ? -14 : 14, duration: .35, ease: "power2.in" });
      window.gsap.fromTo(cards[i], { autoAlpha: 0, y: i > cur ? 18 : -18 }, { autoAlpha: 1, y: 0, duration: .55, ease: "expo.out", delay: cur >= 0 ? .12 : 0 });
    } else { cards.forEach((c, k) => { c.style.opacity = k === i ? 1 : 0; c.style.visibility = k === i ? "visible" : "hidden"; }); }
    cur = i;
  };
  const wide = matchMedia("(min-width: 961px)").matches;
  if (!wide || !hasGsap() || reduced()) {
    view.classList.add("static");
    items.forEach(li => li.classList.add("on"));
    return;
  }
  set(0);
  let trig;
  inScope(() => {
    trig = window.ScrollTrigger.create({
      trigger: pin, pin: true, start: "top top", end: () => `+=${innerHeight * 3.2}`, anticipatePin: 1,
      onUpdate: self => set(Math.min(STAGES.length - 1, Math.floor(self.progress * STAGES.length * .999))),
    });
  });
  items.forEach((li, i) => li.addEventListener("click", () => {
    if (!trig) return set(i);
    scrollToY(trig.start + (trig.end - trig.start) * ((i + .5) / STAGES.length));
  }));
}

function band(u, cfg) {
  const max = Math.max(.4, u.risk_high * 1.15), X = v => `${Math.min(100, (v / max) * 100)}%`;
  return `<div class="band" role="img" aria-label="risk ${pct(u.risk)}, range ${pct(u.risk_low)} to ${pct(u.risk_high)}">
    <div class="track"><span class="zone ok" style="left:0;width:${X(cfg.approve_max_risk ?? .12)}"></span><span class="zone no" style="left:${X(cfg.reject_min_risk ?? .3)};right:0"></span></div>
    <span class="range" style="left:${X(u.risk_low)};width:calc(${X(u.risk_high)} - ${X(u.risk_low)})"></span><span class="pt" style="left:${X(u.risk)}"></span></div>
    <div class="band-scale"><span>0%</span><span>approve ≤ ${pct(cfg.approve_max_risk ?? .12, 0)}</span><span>reject ≥ ${pct(cfg.reject_min_risk ?? .3, 0)}</span><span>${pct(max, 0)}</span></div>`;
}

// ------------------------------------------------------------------ the hash chain, live
function chainWidget(box, entries, btn, out, status) {
  const draw = () => {
    box.innerHTML = entries.map((e, i) => `${i ? `<span class="link ok" data-l="${i}"></span>` : ""}<div class="block" data-i="${i}" data-seq="${e.seq}">
      <div class="seq">#${int(e.seq)}</div><div class="type">${esc(e.entry_type === "TRACE" ? "Decision" : e.entry_type === "OUTCOME" ? "Outcome" : "Learning")}</div>
      <div class="h">${esc(e.hash.slice(0, 24))}</div></div>`).join("");
  };
  draw();
  box.scrollLeft = box.scrollWidth;
  btn.addEventListener("click", async () => {
    draw();
    out.innerHTML = "";
    const idx = Math.max(0, entries.findIndex((e, i) => e.entry_type === "TRACE" && i >= 2 && i <= entries.length - 3));
    const target = entries[idx];
    busy(btn, "Tampering with a copy…");
    status.textContent = `Editing entry #${int(target.seq)} in an in-memory copy`;
    try {
      const r = await api(`/audit/tamper-demo?seq=${target.seq}`, { method: "POST" });
      const blocks = [...box.querySelectorAll(".block")], links = [...box.querySelectorAll(".link")];
      const b = blocks[idx];
      b.classList.add("tampered");
      b.querySelector(".type").innerHTML = `${verdict(r.changed.verdict[0])} → ${verdict(r.changed.verdict[1])}`;
      await decrypt(b.querySelector(".h"), Array.from({ length: 24 }, () => "0123456789abcdef"[(Math.random() * 16) | 0]).join(""), .7);
      for (let k = idx; k < blocks.length; k++) {
        if (k > idx) blocks[k].classList.add("broken");
        if (links[k]) links[k].className = "link cut";
        await new Promise(res => setTimeout(res, reduced() ? 0 : 140));
      }
      const c = r.verification_of_tampered_copy;
      status.textContent = "";
      out.innerHTML = `<div class="grid g2" style="margin-top:6px">
        <div class="notice bad"><b>Tampered copy:</b> ${c.valid ? "still valid (unexpected)" : `verification fails at entry #${int(c.broken_at_seq)}`}<div class="dim" style="margin-top:4px">${esc(c.reason || "")}</div></div>
        <div class="notice ok"><b>Real ledger:</b> ${r.real_ledger.valid ? `untouched and valid, all ${int(r.real_ledger.entries)} entries re-hashed` : "broken"}</div></div>`;
      refreshChainPill();
    } catch (err) { out.innerHTML = `<p class="err">${esc(err.message)}</p>`; }
    idle(btn);
  });
}

// ------------------------------------------------------------------ decide
const PRESETS = [
  ["inflated", "Inflated payslip", "The uploaded salary slip claims far more than the bank statement shows."],
  ["nobank", "No bank-statement consent", "The applicant declines account-aggregator consent."],
  ["noincome", "No income proof", "No payslip, payroll record or ITR was submitted."],
  ["employer", "Employer did not confirm", "HR verification came back negative."],
  ["bureau", "Weak credit history", "Bureau score 615 with two recent late payments."],
  ["home", "Home loan, generous valuer", "The declared property value sits well above the independent valuation."],
];
const PIPE = ["Collecting evidence from seven sources", "Resolving conflicts by learned source trust", "Scoring risk: calibrated, with a conformal band",
  "Checking the credit policy", "Deciding, and sizing its own confidence", "Sealing the record into the hash chain"];

async function runPipeline(request) {
  const ov = document.createElement("div");
  ov.className = "pipeline-run";
  ov.innerHTML = `<div class="box"><h2>Deciding…</h2><ol>${PIPE.map(p => `<li><span class="s"></span>${p}</li>`).join("")}</ol><div class="hashline"></div></div>`;
  document.body.appendChild(ov);
  const lis = [...ov.querySelectorAll("li")];
  let i = 0, done = false, result, error;
  const p = request().then(r => { result = r; }, e => { error = e; }).finally(() => { done = true; });
  const step = ms => new Promise(r => setTimeout(r, reduced() ? 0 : ms));
  while (i < lis.length) {
    lis[i].className = "on";
    await step(i < lis.length - 1 ? 330 : 200);
    if (i === lis.length - 1) { await p; if (error) break; }
    lis[i].className = "done";
    i++;
  }
  await p;
  if (error) { ov.remove(); throw error; }
  ov.querySelector("h2").textContent = VERDICT_LABEL[result.verdict] || "Decided";
  await decrypt(ov.querySelector(".hashline"), `sealed · ${result.trace_id}`, .6);
  await step(450);
  ov.remove();
  return result;
}

async function decidePage() {
  $app.innerHTML = `<div class="page">
  <div class="page-head"><div><h1 class="display" id="ph">Make a decision.</h1>
    <p class="lead">Build an applicant and inject the problems real underwriting faces, or decide an application from the synthetic live stream. Every decision is sealed into the ledger.</p></div></div>
  <div class="segmented" role="tablist" data-reveal><button class="active" data-tab="build">Build an applicant</button><button data-tab="stream">From the live stream</button></div>
  <div id="tab-build" style="margin-top:18px">
    <form id="applicant" class="panel" data-reveal>
      <h3>Applicant</h3>
      <div class="form-grid">
        <label class="field">Product<select name="product"><option>PERSONAL</option><option>HOME</option></select></label>
        <label class="field">Loan amount (₹)<input name="requested_amount" type="number" value="500000" min="10000" step="10000"></label>
        <label class="field">Tenure (months)<input name="tenure_months" type="number" value="36" min="6" max="360"></label>
        <label class="field">Interest rate (%)<input name="interest_rate" type="number" value="13" step="0.25" min="1" max="40"></label>
        <label class="field">Employment<select name="employment_type"><option>SALARIED</option><option>SELF_EMPLOYED</option><option>GIG</option></select></label>
        <label class="field">Declared monthly income (₹)<input name="declared_monthly_income" type="number" value="90000" min="5000" step="1000"></label>
        <label class="field">Existing EMIs (₹/month)<input name="existing_emi" type="number" value="8000" min="0" step="500"></label>
        <label class="field">Bureau score<input name="bureau_score" type="number" value="760" min="300" max="900"></label>
        <label class="field">Age<input name="age" type="number" value="34" min="18" max="80"></label>
      </div>
      <h3 style="margin-top:28px">Inject real-world problems</h3>
      <p class="dim" style="font-size:13.5px;margin-top:4px">Pick any. Each one plants evidence that a careless engine would believe.</p>
      <div class="chips" style="margin-top:12px">${PRESETS.map(([k, t, d]) => `<label class="chip"><input type="checkbox" name="p_${k}"><span class="box"></span><span><b>${t}</b><span class="muted">${d}</span></span></label>`).join("")}</div>
      <div class="row" style="margin-top:24px"><button class="btn" data-magnet type="submit">Decide this application <span class="arrow">→</span></button><span id="build-msg"></span></div>
    </form>
  </div>
  <div id="tab-stream" hidden style="margin-top:18px">
    <div class="panel"><div class="row"><h3>Applications in the synthetic live stream</h3><span class="spacer"></span>
      <select id="stream-product" style="height:34px"><option value="">All products</option><option>PERSONAL</option><option>HOME</option></select>
      <button class="btn ghost small" id="stream-more">Next page →</button></div>
      <div id="stream-table" class="table-wrap" style="margin-top:12px"></div></div>
  </div></div>`;
  splitRise($app.querySelector("#ph"));
  const tabs = $app.querySelectorAll(".segmented button");
  tabs.forEach(b => b.addEventListener("click", () => {
    tabs.forEach(x => x.classList.toggle("active", x === b));
    $app.querySelector("#tab-build").hidden = b.dataset.tab !== "build";
    $app.querySelector("#tab-stream").hidden = b.dataset.tab !== "stream";
  }));

  const form = $app.querySelector("#applicant");
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(form).entries());
    const spec = {
      product: f.product, requested_amount: +f.requested_amount, tenure_months: +f.tenure_months,
      interest_rate: +f.interest_rate, employment_type: f.employment_type, age: +f.age,
      declared_monthly_income: +f.declared_monthly_income, existing_emi: +f.existing_emi, bureau_score: +f.bureau_score,
    };
    const inc = spec.declared_monthly_income;
    if (f.p_inflated) Object.assign(spec, { income_proof_provider: "salary_slip_upload", verified_monthly_income: Math.round(inc * 1.6), bank_inflow: Math.round(inc * 0.72) });
    if (f.p_nobank) spec.bank_statement = false;
    if (f.p_noincome) spec.income_proof_provider = null;
    if (f.p_employer) spec.employer_confirmed = false;
    if (f.p_bureau) Object.assign(spec, { bureau_score: 615, dpd_events_12m: 2 });
    if (f.p_home || spec.product === "HOME") {
      spec.product = "HOME";
      if (spec.requested_amount < 1500000) Object.assign(spec, { requested_amount: 4500000, tenure_months: 240, interest_rate: 9 });
      const declared = Math.round(spec.requested_amount / 0.72);
      Object.assign(spec, { declared_property_value: declared, valuer: f.p_home ? "valuer_east" : "valuer_north",
        valuation_amount: f.p_home ? Math.round(declared * 0.74) : declared });
    }
    const btn = form.querySelector("button[type=submit]");
    busy(btn, "Deciding…");
    try {
      const r = await runPipeline(() => api("/applicants", { method: "POST", body: spec }));
      go(`#/trace/${encodeURIComponent(r.trace_id)}`);
    } catch (err) { idle(btn); form.querySelector("#build-msg").innerHTML = `<span class="err">${esc(err.message)}</span>`; }
  });

  let offset = 0;
  const load = async () => {
    const product = $app.querySelector("#stream-product").value;
    const rows = await api(`/applications?limit=15&offset=${offset}${product ? `&product=${product}` : ""}`);
    $app.querySelector("#stream-table").innerHTML = `<table><thead><tr><th>Application</th><th>Date</th><th>Product</th><th class="num">Amount</th><th class="num">Tenure</th><th></th></tr></thead><tbody>${
      rows.map(r => `<tr><td class="mono">${esc(r.application_id)}</td><td>${esc(r.application_date)}</td><td>${esc(r.product)}</td><td class="num">${inr(r.requested_amount)}</td><td class="num">${r.tenure_months} m</td>
        <td style="text-align:right"><button class="btn small" data-app="${esc(r.application_id)}">Decide</button></td></tr>`).join("")}</tbody></table>`;
    $app.querySelectorAll("[data-app]").forEach(b => b.addEventListener("click", async () => {
      busy(b, "…");
      try { const r = await runPipeline(() => api("/decisions", { method: "POST", body: { application_id: b.dataset.app, narrate: false } })); go(`#/trace/${encodeURIComponent(r.trace_id)}`); }
      catch (err) { idle(b); alert(err.message); }
    }));
  };
  $app.querySelector("#stream-more").addEventListener("click", () => { offset += 15; load(); });
  $app.querySelector("#stream-product").addEventListener("change", () => { offset = 0; load(); });
  load();
}

// ------------------------------------------------------------------ decisions list
async function decisionsPage(offset = 0) {
  loadingView();
  const [rows, stats] = await Promise.all([api(`/decisions?limit=50&offset=${offset}`), api("/stats")]);
  const order = ["APPROVE", "CONDITIONAL_APPROVE", "ESCALATE_TO_HUMAN", "INSUFFICIENT_EVIDENCE", "REJECT"];
  $app.innerHTML = `<div class="page">
    <div class="page-head"><div><h1 class="display" id="ph">Decisions.</h1><p class="lead">Newest first, read straight from the audit ledger. Open any one to see its full record.</p></div></div>
    <div class="grid g4" style="grid-template-columns:repeat(5,minmax(0,1fr))">${order.map(v => `<div class="panel spot stat" data-reveal><span class="label">${verdict(v)}</span><div class="fig" data-odo="${int(stats.verdicts[v] || 0)}"></div></div>`).join("")}</div>
    <div class="panel flush section" data-reveal style="margin-top:16px"><div class="table-wrap"><table><thead><tr><th class="num">#</th><th>Application</th><th>Decided</th><th>Verdict</th><th class="num">Risk</th><th class="num">Confidence</th></tr></thead><tbody>${
      rows.map(r => `<tr class="clickable" data-id="${esc(r.trace_id)}"><td class="num dim">${r.seq}</td><td class="mono">${esc(r.application_id)}</td><td>${esc(r.decided_at)}</td><td>${verdict(r.verdict)}</td><td class="num">${pct(r.risk)}</td><td class="num">${pct(r.decision_confidence, 0)}</td></tr>`).join("")
    }</tbody></table></div></div>
    <div class="row" style="margin-top:16px">${offset ? `<button class="btn ghost small" id="prev">← Newer</button>` : ""}<span class="spacer"></span><button class="btn ghost small" id="next">Older →</button></div></div>`;
  splitRise($app.querySelector("#ph"));
  $app.querySelectorAll("[data-odo]").forEach(el => odometer(el, el.dataset.odo));
  $app.querySelectorAll("tr[data-id]").forEach(tr => tr.addEventListener("click", () => go(`#/trace/${encodeURIComponent(tr.dataset.id)}`)));
  $app.querySelector("#next")?.addEventListener("click", () => { scrollTop(); decisionsPage(offset + 50).then(() => reveal($app)); });
  $app.querySelector("#prev")?.addEventListener("click", () => { scrollTop(); decisionsPage(Math.max(0, offset - 50)).then(() => reveal($app)); });
}


// ------------------------------------------------------------------ verdict brief
// The top of every record: the call in one sentence, what moved the risk, and what the engine
// checked about itself. The fact-checked written explanation sits underneath, folded.
function headline(t) {
  const d = t.decision, u = t.uncertainty, cfg = CONFIG?.thresholds || { approve_max_risk: .12, reject_min_risk: .3 };
  const rejectRule = t.policy_evaluations.find(p => p.result === "FAIL" && p.effect === "REJECT");
  const why = d.escalation_reason ? L.prose(d.escalation_reason, t) : "";
  switch (d.verdict) {
    case "APPROVE": return `Approved. Risk of ${pct(u.risk)} is inside the ${pct(cfg.approve_max_risk, 0)} appetite and the engine is ${pct(d.decision_confidence, 0)} sure of the call.`;
    case "CONDITIONAL_APPROVE": return d.counter_offer_amount
      ? `Approved for a smaller loan of ${inr(d.counter_offer_amount)}: at the requested amount the risk sat in the grey zone.`
      : `Approved, on ${d.conditions.length === 1 ? "one condition" : `${d.conditions.length} conditions`}: ${L.prose(d.conditions[0], t).replace(/\.$/, "")}.`;
    case "REJECT": return rejectRule ? `Declined by credit policy: ${rejectRule.description.replace(/\.$/, "").toLowerCase()} (${L.prose(rejectRule.reason, t)}).`
      : `Declined. Risk of ${pct(u.risk)} is above the ${pct(cfg.reject_min_risk, 0)} limit.`;
    case "ESCALATE_TO_HUMAN": return `Referred to a person. ${why ? why.charAt(0).toUpperCase() + why.slice(1).replace(/\.$/, "") + "." : ""}`;
    case "INSUFFICIENT_EVIDENCE": return `On hold until documents arrive. ${why ? why.charAt(0).toUpperCase() + why.slice(1).replace(/\.$/, "") + "." : ""}`;
  }
  return VERDICT_LABEL[d.verdict] || d.verdict;
}

function drivers(t) {
  const rows = (t.model_explanation || []).filter(c => Math.abs(c.contribution) >= .02).slice(0, 5);
  if (!rows.length) return `<p class="dim">No single factor moved the score much.</p>`;
  const max = Math.max(...rows.map(r => Math.abs(r.contribution)));
  return `<ul class="drivers">${rows.map(r => {
    const w = Math.abs(r.contribution) / max * 50, up = r.contribution > 0;
    const v = typeof r.value === "number" ? (Math.abs(r.value) < 1 && r.value % 1 ? pct(r.value, 0) : int(Math.round(r.value * 100) / 100)) : esc(r.value);
    return `<li><span class="dl">${esc(L.field(r.feature))}<b>${v}</b></span>
      <span class="db" title="${up ? "raises" : "lowers"} risk by ${Math.abs(r.contribution).toFixed(2)} log-odds"><i class="${up ? "up" : "down"}" style="--w:${w.toFixed(1)}%"></i></span>
      <span class="dd ${up ? "up" : "down"}">${up ? "raises risk" : "lowers risk"}</span></li>`; }).join("")}</ul>`;
}

function selfChecks(t) {
  const sources = new Set(t.evidence_used.map(e => e.provider));
  const verified = t.evidence_used.filter(e => !e.self_declared);
  const weakest = verified.reduce((a, e) => !a || e.effective_reliability < a.effective_reliability ? e : a, null);
  const open = t.conflicts.filter(c => c.status === "UNRESOLVED"), critical = t.conflicts.filter(c => c.decision_critical);
  const flips = t.missing_information.filter(m => m.could_flip_decision);
  const fails = t.policy_evaluations.filter(p => p.result === "FAIL"), unk = t.policy_evaluations.filter(p => p.result === "NOT_EVALUABLE");
  const gate = t.reasoning_path.find(s => s.name === "SELF_AUDIT_GATE");
  const block = t.uncertainty.learned_adjustment?.automation_block;
  const row = (state, title, text) => `<li class="ck ${state}"><i aria-hidden="true"></i><div><b>${title}</b><span>${text}</span></div></li>`;
  return `<ul class="checks">
    ${row("ok", "Evidence", `${t.evidence_used.length} facts from ${sources.size} sources${weakest ? `; least trusted: ${esc(L.provider(weakest.provider))} at ${pct(weakest.effective_reliability, 0)}` : ""}`)}
    ${row(t.conflicts.length ? (open.length ? "bad" : "warn") : "ok", "Conflicts", t.conflicts.length
      ? `${t.conflicts.length} found, ${open.length} left unresolved${critical.length ? `, ${critical.length} could change the verdict` : ""}: ${esc(L.conflictName(t.conflicts[0].code, t.conflicts[0].field))}`
      : "no source contradicts another")}
    ${row(t.missing_information.length ? (flips.length ? "bad" : "warn") : "ok", "Missing evidence", t.missing_information.length
      ? `${t.missing_information.length} gap${t.missing_information.length > 1 ? "s" : ""}, ${flips.length ? `${flips.length} of which could change the verdict` : "none of which could change the verdict"}`
      : "everything required arrived")}
    ${row(fails.length ? "bad" : unk.length ? "warn" : "ok", "Credit policy", `${t.policy_evaluations.length} rules: ${fails.length} failed${unk.length ? `, ${unk.length} could not be checked` : ""}`)}
    ${row(gate?.outputs?.overridden ? "bad" : "ok", "Self-audit gate", esc(L.prose(gate?.summary || "not recorded (older engine)", t)))}
    ${block ? row("warn", "Learning guard", esc(L.prose(block, t))) : ""}
  </ul>`;
}

function briefPanel(t, nar) {
  const d = t.decision;
  return `<div class="panel brief" data-reveal>
    <p class="brief-lead">${esc(headline(t))}${d.verdict !== d.automated_verdict ? ` <span class="dim">On its own the engine would have chosen to ${esc(L.prose(d.automated_verdict, t))}.</span>` : ""}</p>
    <div class="brief-grid">
      <div><h3>What moved the risk</h3>${drivers(t)}</div>
      <div><h3>What it checked about itself</h3>${selfChecks(t)}</div>
    </div>
    <details class="written"><summary><span>The full written explanation</span>
      ${nar.grounding.grounded ? tag(`fact-checked: ${nar.grounding.numbers_checked} numbers match the record`, "good") : tag("failed the fact-check", "crit")}</summary>
      <div class="narrative">${esc(nar.text)}</div>
      <div class="row" style="margin-top:16px"><button class="btn ghost small" id="guard-test" type="button">Try to make it lie</button>
        <span class="dim" style="font-size:13px">Plants invented facts in the explanation and runs the same fact-checker on it.</span></div>
      <div id="guard-out"></div>
    </details>
  </div>`;
}

function bindBrief(t) {
  const btn = $app.querySelector("#guard-test");
  btn?.addEventListener("click", async () => {
    busy(btn, "Planting lies…");
    try {
      const g = await api(`/decisions/${encodeURIComponent(t.trace_id)}/narrative/guard-test`);
      const out = $app.querySelector("#guard-out");
      out.innerHTML = `<div class="notice ${g.caught_all ? "" : "warn"}" style="margin-top:14px">
        <b>${g.caught_all ? `All ${g.planted.length} planted lies were caught.` : "Some planted lies got through."}</b>
        The checker rejects any text whose numbers, rules, sources or verdict are not in the sealed record, so the template is shown instead.
        <div class="guard-cols"><div><h4>Planted</h4><ol>${g.planted.map(p => `<li><span class="dim">${esc(p.kind)}:</span> ${esc(p.sentence)}</li>`).join("")}</ol></div>
        <div><h4>Caught</h4><ol>${g.report.issues.map(i => `<li>${esc(i)}</li>`).join("")}</ol></div></div></div>`;
      if (hasGsap() && !reduced()) window.gsap.from(out.firstElementChild, { y: 10, autoAlpha: 0, duration: .5, ease: "expo.out" });
    } catch (e) { $app.querySelector("#guard-out").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
    idle(btn);
  });
}

// ------------------------------------------------------------------ trace
async function tracePage(traceId, tab) {
  loadingView("Opening the decision record");
  const [t, nar] = await Promise.all([api(`/decisions/${encodeURIComponent(traceId)}`), api(`/decisions/${encodeURIComponent(traceId)}/narrative`)]);
  const d = t.decision, u = t.uncertainty, out = t.post_decision_outcome;
  const cfg = CONFIG?.thresholds || { approve_max_risk: 0.12, reject_min_risk: 0.3, min_auto_confidence: 0.85 };
  const tabs = [
    ["evidence", "Evidence", t.evidence_used.length], ["reasoning", "Reasoning", t.reasoning_path.length],
    ["uncertainty", "Uncertainty"], ["conflicts", "Conflicts & gaps", t.conflicts.length + t.missing_information.length || null],
    ["policy", "Policy", t.policy_evaluations.filter(p => p.result !== "PASS" && p.result !== "NOT_APPLICABLE").length || null],
    ["decision", "Decision"], ["outcome", "Outcome", out ? "✓" : null], ["record", "Machine record"],
  ];
  const first = tabs.some(([k]) => k === tab) ? tab : "evidence";
  $app.innerHTML = `<div class="page">
  <div class="trace-head">
    <div>
      <div class="trace-id"><span id="tid">${esc(t.trace_id)}</span>${tag(`${esc(t.product)} · ${inr(t.requested_amount)}`)}${tag(`decided ${esc(t.decided_at)}`)}</div>
      <div style="margin-top:18px" id="vd">${verdict(d.verdict, true)}</div>
      <div class="row" style="margin-top:16px">${tag(`${pct(d.decision_confidence, 0)} confident`, "glass")}
        ${d.verdict !== d.automated_verdict ? tag(`engine alone: ${esc(VERDICT_LABEL[d.automated_verdict])}`) : ""}
        ${out ? tag(esc(OUTCOME_TEXT[out.comparison?.outcome_class] || human(out.comparison?.outcome_class)), out.comparison?.automated_correct === false ? "crit" : "good") : tag("outcome pending")}</div>
    </div>
    <div class="panel spot" data-reveal>
      <span class="label">P(60+ days past due within 6 months)</span>
      <div class="stat"><div class="fig glass" id="risk-fig" style="margin-top:8px"></div></div>
      ${band(u, cfg)}
    </div>
  </div>

  ${briefPanel(t, nar)}

  <div class="tabs" role="tablist">${tabs.map(([k, l, n]) => `<button role="tab" class="${k === first ? "active" : ""}" data-tab="${k}">${l}${n ? `<span class="n">${n}</span>` : ""}</button>`).join("")}</div>
  <div id="stage" class="stage-panel"></div>

  <section class="section"><div class="section-head"><h2>Evidence graph</h2>
    <p>How each source's facts flow into fields, features, policy rules and the verdict. Red edges show what was blamed once the outcome was known. Click a node to trace it; scroll to zoom.</p></div>
    <div class="legend">${Object.entries(GRAPH_COLORS).map(([k, c]) => `<span><i style="background:${c}"></i>${k}</span>`).join("")}</div>
    <div id="graph-note" class="dim" style="font-size:13px;margin:10px 0"></div>
    <div class="graph-wrap"><div id="graph"></div><aside id="inspector" class="inspector" aria-live="polite">
      <p class="dim">Click any node to see where it came from, what it fed, and its route to the verdict.</p></aside></div>
    <div id="paths" style="margin-top:18px"></div></section>

  <section class="section"><div class="section-head"><h2>What if…?</h2>
    <p>Re-run this decision with evidence changed, a rule waived or thresholds moved. Hypothetical: nothing here is written to the ledger.</p></div>
    <form id="whatif" class="panel" data-reveal>
      <div class="form-grid">
        <label class="field">Bureau score<input name="bureau_score" type="number" min="300" max="900" placeholder="as recorded"></label>
        <label class="field">Monthly income (₹)<input name="monthly_income" type="number" min="0" step="1000" placeholder="as recorded"></label>
        <label class="field">Employment confirmed<select name="employment_confirmed"><option value="">as recorded</option><option value="true">yes</option><option value="false">no</option></select></label>
        <label class="field">Approve if risk ≤<input name="approve_max_risk" type="number" step="0.01" min="0" max="1" value="${cfg.approve_max_risk}"></label>
        <label class="field">Reject if risk ≥<input name="reject_min_risk" type="number" step="0.01" min="0" max="1" value="${cfg.reject_min_risk}"></label>
        <label class="field">Automation confidence floor<input name="min_auto_confidence" type="number" step="0.01" min="0" max="1" value="${cfg.min_auto_confidence}"></label>
      </div>
      ${(() => { const rules = t.policy_evaluations.filter(p => p.effect !== "NONE"); return rules.length ? `<h3 style="margin-top:22px">Waive binding rules</h3><div class="chips" style="margin-top:10px">${rules.map(p => `<label class="chip"><input type="checkbox" name="waive" value="${esc(p.rule_id)}"><span class="box"></span><span><b class="mono">${esc(p.rule_id)}</b><span class="muted">${esc(p.reason)}</span></span></label>`).join("")}</div>` : ""; })()}
      <div class="row" style="margin-top:20px"><button class="btn" type="submit">Run what-if</button></div>
      <div id="whatif-out" style="margin-top:16px"></div>
    </form></section></div>`;

  decrypt($app.querySelector("#tid"), t.trace_id, .9);
  odometer($app.querySelector("#risk-fig"), pct(u.risk), { delay: .15 });
  if (hasGsap() && !reduced()) inScope(() => window.gsap.from("#vd .verdict", { y: 26, autoAlpha: 0, duration: 1, ease: "expo.out", delay: .1 }));
  const stage = $app.querySelector("#stage");
  const show = k => {
    stage.innerHTML = STAGE_RENDER[k](t, cfg);
    bindOutcome(stage, t);
    bindRecord(stage, t);
    if (hasGsap() && !reduced()) window.gsap.from(stage.children, { y: 12, autoAlpha: 0, duration: .5, ease: "expo.out", stagger: .04 });
  };
  $app.querySelectorAll(".tabs button").forEach(b => b.addEventListener("click", () => {
    $app.querySelectorAll(".tabs button").forEach(x => x.classList.toggle("active", x === b)); show(b.dataset.tab);
  }));
  show(first);
  bindBrief(t);
  drawGraph(t.trace_id);
  bindWhatIf(t, cfg);
}

// raw-record helpers: download, syntax-highlighted JSON, and re-hashing a ledger row in the browser
function download(name, obj) {
  const url = URL.createObjectURL(new Blob([typeof obj === "string" ? obj : JSON.stringify(obj, null, 2)], { type: "application/json" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
const jsonHtml = obj => esc(JSON.stringify(obj, null, 2)).replace(
  /(&quot;(?:\\.|[^&]|&(?!quot;))*?&quot;)(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)/gi,
  (m, str, colon, lit, n) => str ? `<span class="${colon ? "jk" : "js"}">${str}</span>${colon || ""}` : lit ? `<span class="jl">${lit}</span>` : `<span class="jn">${n}</span>`);
async function sha256hex(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");
}

function bindRecord(stage, t) {
  const box = stage.querySelector("#record-seal");
  if (!box) return;
  stage.querySelector("#dl-trace").addEventListener("click", () => download(`${t.trace_id}.json`, t));
  stage.querySelector("#dl-proof").addEventListener("click", async e => {
    busy(e.currentTarget, "Preparing…");
    try { download(`${t.trace_id}.proof.json`, await api(`/audit/proof/${encodeURIComponent(t.trace_id)}`)); } finally { idle(e.currentTarget); }
  });
  stage.querySelector("#copy-trace").addEventListener("click", async e => {
    await navigator.clipboard.writeText(JSON.stringify(t, null, 2)); e.currentTarget.textContent = "Copied";
  });
  api(`/audit/proof/${encodeURIComponent(t.trace_id)}`).then(async p => {
    const rows = await Promise.all(p.entries.map(async e => ({ ...e, mine: await sha256hex(e.prev_hash + e.payload) })));
    box.innerHTML = `<div class="table-wrap"><table><thead><tr><th>Ledger entry</th><th>Kind</th><th>Previous hash</th><th>Hash recomputed in your browser</th><th>Matches the seal?</th></tr></thead><tbody>${
      rows.map(e => `<tr><td class="num">#${int(e.seq)}</td><td>${human(e.entry_type)}</td><td class="mono dim">${esc(e.prev_hash.slice(0, 16))}…</td><td class="mono">${esc(e.mine.slice(0, 16))}…</td><td>${e.mine === e.hash ? tag("yes", "good") : tag("no", "crit")}</td></tr>`).join("")
    }</tbody></table></div>
    <p class="dim" style="font-size:13px;margin-top:10px">Signed checkpoint: ${int(p.checkpoint.entries)} entries, head <span class="mono">${esc(p.checkpoint.head.slice(0, 16))}…</span>, Ed25519 key <span class="mono">${esc(p.checkpoint.key_id)}</span>${p.checkpoint.ephemeral_key ? " (ephemeral)" : ""}. <a href="#/audit">Verify the whole chain →</a></p>`;
  }).catch(e => { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; });
}

const STAGE_RENDER = {
  record: t => `<h3>Machine-readable record</h3><p>The exact <span class="mono">glassbox.trace/v1</span> document sealed into the ledger. Every field the website shows comes from here.</p>
    <div class="row" style="margin-top:14px"><button class="btn small" id="dl-trace" type="button">Download the decision trace (.json)</button>
      <button class="btn ghost small" id="dl-proof" type="button">Download its proof bundle</button><button class="btn ghost small" id="copy-trace" type="button">Copy JSON</button></div>
    <h3 style="margin-top:24px">Its seal</h3><p>Your browser re-hashes this record's ledger rows right now, with no help from the server.</p>
    <div id="record-seal" style="margin-top:12px"><p class="dim">Re-hashing…</p></div>
    ${t.inputs_digest ? `<p class="dim" style="font-size:13px;margin-top:10px">Inputs digest (application + every provider record decided on): <span class="mono">${esc(t.inputs_digest)}</span></p>` : ""}
    <pre class="json">${jsonHtml(t)}</pre>`,
  evidence: t => `<h3>Evidence used</h3><p>Every fact, where it came from, how fresh it was, how far that source is trusted, and how hard it pushed the risk model (log-odds).</p>
    <div class="table-wrap"><table><thead><tr><th>Field</th><th>Value</th><th>Source</th><th>Observed</th><th class="num">Trust</th><th>Role</th><th class="num">Model push</th></tr></thead><tbody>${
      t.evidence_used.map(e => `<tr><td class="mono">${esc(e.field)}</td><td>${val(e.value)}</td>
        <td>${human(e.source)}<br><span class="mono dim">${esc(e.provider || "")}</span>${e.self_declared ? ` ${tag("self-declared")}` : ""}</td>
        <td>${esc(e.observed_at || "–")}${e.is_stale ? ` ${tag(`stale ${e.freshness_days}d`, "warn")}` : e.freshness_days != null ? `<br><span class="dim">${e.freshness_days} days old</span>` : ""}</td>
        <td class="num">${pct(e.source_reliability, 0)}</td>
        <td>${tag(human(e.resolution_role), e.resolution_role === "REJECTED" ? "crit" : e.resolution_role === "SUPPORTING" ? "good" : "")}</td>
        <td class="num">${e.model_weight ? (e.model_weight > 0 ? "+" : "") + e.model_weight.toFixed(2) : "–"}</td></tr>`).join("")
    }</tbody></table></div>
    <h3>Resolved fields</h3><p>When sources disagree, the value used and the conservative alternative are both kept.</p><div class="table-wrap"><table><thead><tr><th>Field</th><th>Value used</th><th>Conservative value</th><th>Status</th><th>Why</th></tr></thead><tbody>${
      t.resolved_fields.map(r => `<tr><td class="mono">${esc(r.field)}</td><td>${val(r.value)}</td><td>${val(r.conservative_value ?? "–")}</td><td>${tag(human(r.status))}</td><td class="muted">${esc(r.rationale)}</td></tr>`).join("")
    }</tbody></table></div>`,

  reasoning: t => `<h3>Reasoning path</h3><p>The ordered steps from ingestion to verdict.</p><ol class="steps" style="margin-top:16px">${t.reasoning_path.map(s => `<li><div><b>${human(s.name)}</b><div class="muted">${esc(s.summary)}</div>
      ${s.inputs.length ? `<div class="dim mono" style="font-size:11.5px;margin-top:3px">inputs: ${s.inputs.slice(0, 8).map(esc).join(", ")}${s.inputs.length > 8 ? ` +${s.inputs.length - 8} more` : ""}</div>` : ""}</div></li>`).join("")}</ol>
    <h3>Top model drivers</h3><p>TreeSHAP contributions mapped back to the facts behind them.</p><div class="table-wrap"><table><thead><tr><th>Feature</th><th class="num">Value</th><th class="num">Contribution (log-odds)</th><th>Effect</th></tr></thead><tbody>${
      [...t.model_explanation].sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution)).slice(0, 10).map(c => `<tr><td class="mono">${esc(c.feature)}</td><td class="num">${esc(c.value == null ? "missing" : num(c.value, 3))}</td><td class="num">${c.contribution > 0 ? "+" : ""}${c.contribution.toFixed(3)}</td><td>${c.contribution > 0 ? tag("raises risk", "crit") : tag("lowers risk", "good")}</td></tr>`).join("")
    }</tbody></table></div>`,

  uncertainty: (t, cfg) => { const u = t.uncertainty; return `<h3>Uncertainty</h3><p>Four separate signals, then one honest number for how likely this call is to be right.</p>
    <div class="grid g4">
      <div class="panel stat"><span class="label">Risk, calibrated</span><div class="fig">${pct(u.risk)}</div><div class="sub">band ${pct(u.risk_low)} to ${pct(u.risk_high)}</div></div>
      <div class="panel stat"><span class="label">Model disagreement</span><div class="fig">${num(u.ensemble_std, 4)}</div><div class="sub">std across 5 bootstrap models</div></div>
      <div class="panel stat"><span class="label">Conformal prediction set</span><div class="fig" style="font-size:28px">${esc(u.conformal_set)}</div><div class="sub">${u.conformal_set.includes("|") || u.conformal_set === "AMBIGUOUS" ? "ambiguous: both outcomes plausible" : "one outcome at 80% coverage"}</div></div>
      <div class="panel stat"><span class="label">Novelty</span><div class="fig">${pct(u.novelty_percentile, 0)}</div><div class="sub">percentile vs training applicants</div></div>
    </div>
    <div style="margin-top:20px">${band(u, cfg)}</div>
    <h3>How confidence was built</h3><p>Structural confidence = P(outcome matches the engine's call) × evidence-quality penalties${u.learned_adjustment ? ", then corrected by the confidence model learned from past outcomes" : ""}.</p>
    <div class="table-wrap"><table><thead><tr><th>Factor</th><th class="num">Multiplier</th></tr></thead><tbody>
      <tr><td>Probability the outcome matches the automated call</td><td class="num">${num(u.confidence_inputs?.p_outcome_aligned, 3)}</td></tr>
      ${Object.entries(u.penalties).map(([k, v]) => `<tr><td>${human(k.replace(":", ": "))}</td><td class="num">× ${num(v, 3)}</td></tr>`).join("")}
      <tr><td><b>Structural confidence</b></td><td class="num"><b>${pct(u.structural_confidence, 1)}</b></td></tr>
      <tr><td><b>Final decision confidence</b> <span class="dim">(${esc(t.decision.confidence_source)})</span></td><td class="num"><b>${pct(t.decision.decision_confidence, 1)}</b></td></tr>
    </tbody></table></div>
    ${u.learned_adjustment ? `<details class="table-view"><summary>Learned adjustments</summary><pre class="mono" style="white-space:pre-wrap;color:var(--soft)">${esc(JSON.stringify(u.learned_adjustment, null, 2))}</pre></details>` : ""}`; },

  conflicts: t => `<h3>Conflicting evidence</h3><p>Where sources disagree, which one was believed, and whether it matters.</p>${t.conflicts.length ? t.conflicts.map(c => `<div class="panel" style="margin-top:14px">
      <div class="row"><b class="mono">${esc(c.code)}</b>${tag(esc(c.severity), SEV[c.severity])}${tag(human(c.status))}
      ${c.decision_critical ? tag("could change the verdict", "crit") : c.decision_critical === false ? tag("does not change the verdict") : ""}</div>
      <div class="claims">${c.claims.map(cl => `<div class="claim ${cl.provider === c.chosen_provider ? "chosen" : ""}"><span><b>${esc(cl.provider || "applicant")}</b>: ${val(cl.value)}</span><span class="dim">trust ${pct(cl.effective_reliability, 0)}${cl.provider === c.chosen_provider ? " · believed" : ""}</span></div>`).join("")}</div>
      <p class="muted" style="margin-top:12px">${esc(c.rationale)}</p></div>`).join("") : `<p class="muted" style="margin-top:12px">No sources disagreed on this application.</p>`}
    <h3>Missing information</h3><p>Absent evidence stays absent, never silently zero. Value-of-information analysis says whether it could flip the verdict.</p>${t.missing_information.length ? `<div class="table-wrap"><table><thead><tr><th>Source</th><th>Why missing</th><th>Severity</th><th>Could it flip the verdict?</th><th>Next step</th></tr></thead><tbody>${
      t.missing_information.map(m => `<tr><td>${human(m.source)}</td><td>${human(m.reason)}</td><td>${tag(esc(m.severity), SEV[m.severity])}</td>
      <td>${m.could_flip_decision ? tag("yes", "crit") : m.could_flip_decision === false ? tag("no", "good") : "–"}<div class="dim" style="font-size:12.5px;margin-top:4px">${esc(m.flip_detail || "")}</div></td><td>${esc(m.request_action)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted" style="margin-top:12px">Nothing required was missing.</p>`}`,

  policy: t => `<h3>Policy constraints</h3><p>Credit policy ${esc(t.versions.policy)}. Rules are data (YAML), evaluated in order of precedence: reject, then insufficient evidence, then escalate, then condition.</p>
    <div class="table-wrap"><table><thead><tr><th>Rule</th><th>Result</th><th>Effect</th><th class="num">Observed</th><th class="num">Threshold</th><th>Reason</th></tr></thead><tbody>${
      t.policy_evaluations.map(p => `<tr><td><b class="mono">${esc(p.rule_id)}</b><div class="dim" style="font-size:12.5px">${esc(p.description)}</div></td>
        <td>${tag(esc(p.result), TAG[p.result])}${p.fragile ? ` ${tag("narrow pass", "warn")}` : ""}</td>
        <td>${p.effect === "NONE" ? `<span class="dim">none</span>` : tag(human(p.effect), p.effect === "REJECT" ? "crit" : "warn")}</td>
        <td class="num">${esc(p.observed ?? "–")}</td><td class="num">${esc(p.threshold ?? "–")}</td><td>${esc(p.reason)}</td></tr>`).join("")
    }</tbody></table></div>`,

  decision: t => { const d = t.decision; return `<h3>Decision</h3><p>The verdict, and how sure the engine is that it will turn out right.</p>
    <div class="row" style="margin-top:16px">${verdict(d.verdict)}${tag(`confidence ${pct(d.decision_confidence, 1)}`, "glass")}${d.counter_offer_amount ? tag(`counter-offer ${inr(d.counter_offer_amount)}`, "good") : ""}</div>
    <dl class="kv" style="margin-top:18px">
      <dt>Engine's own call</dt><dd>${esc(VERDICT_LABEL[d.automated_verdict])}</dd>
      <dt>Rationale</dt><dd>${d.rationale.map(r => `<div>${esc(r)}</div>`).join("")}</dd>
      ${d.escalation_reason ? `<dt>Why referred</dt><dd>${esc(d.escalation_reason)}</dd>` : ""}
      ${d.conditions.length ? `<dt>Conditions</dt><dd>${d.conditions.map(c => `<div>${esc(c)}</div>`).join("")}</dd>` : ""}
      ${d.required_actions.length ? `<dt>Required actions</dt><dd>${d.required_actions.map(c => `<div>${esc(c)}</div>`).join("")}</dd>` : ""}
      <dt>Confidence model</dt><dd class="mono">${esc(d.confidence_source)}</dd>
    </dl>
    <p class="dim" style="margin-top:14px;font-size:13px">For a decline, confidence is the chance the applicant really would have gone bad, so a low value on a policy decline flags a rule that may be too strict.</p>
    <h3>Versions</h3><p>Everything needed to reproduce this decision exactly.</p><dl class="kv" style="margin-top:12px">${Object.entries(t.versions).map(([k, v]) => `<dt>${human(k)}</dt><dd class="mono">${esc(v)}</dd>`).join("")}</dl>`; },

  outcome: t => {
    const o = t.post_decision_outcome;
    if (!o) {
      const isWeb = t.application_id.startsWith("WEB-");
      return `<h3>Post-decision outcome</h3><p>No outcome has been observed for this decision yet.</p>
      ${isWeb ? `<p style="margin-top:14px">You built this applicant, so you decide what happened next. A default triggers an investigation, as it would at a lender: every document is re-verified, and any source caught misreporting is blamed and loses trust at the next learning update.</p>
        <div id="inv-preview" style="margin-top:14px"><p class="dim">Checking what an investigation would find…</p></div>
        <label class="chip" style="margin-top:14px;max-width:520px"><input type="checkbox" id="investigate" checked><span class="box"></span><span><b>Investigate the file</b><span class="muted">re-verify every document (an early-default review)</span></span></label>
        <div class="row" style="margin-top:14px"><button class="btn ghost" data-outcome="false">Borrower repaid</button><button class="btn" data-outcome="true">Borrower went 60+ days past due</button></div>`
      : `<p style="margin-top:14px" class="muted">In the synthetic world the true outcome exists but is hidden from the engine. Observe it as the lender would: repayment, bureau shadow-tracking, or a human reviewer's result.</p>
        <button class="btn" style="margin-top:14px" data-outcome="sim">Observe the outcome</button>`}<div id="outcome-msg"></div>`;
    }
    const c = o.comparison || {}, a = o.attribution;
    return `<h3>Post-decision outcome</h3><p>${esc(OUTCOME_TEXT[c.outcome_class] || human(c.outcome_class))}.</p>
      <div class="row" style="margin-top:14px">${tag(human(c.outcome_class), c.automated_correct === false ? "crit" : c.automated_correct ? "good" : "")}
      ${tag(human(o.label))}${tag(`final call by ${human(o.final_decision_by)}`)}${c.overconfident ? tag("overconfident error", "crit") : ""}</div>
      <dl class="kv" style="margin-top:16px"><dt>Observed</dt><dd>${esc(o.observed_at)} via ${human(o.observation)}</dd>
        <dt>Engine's call was</dt><dd>${c.automated_correct == null ? "not judgeable (outcome unobservable)" : c.automated_correct ? "right" : "<b>wrong</b>"}</dd>
        <dt>Predicted risk</dt><dd>${pct(c.predicted_risk)} · actual: ${o.bad_6m == null ? "unknown" : o.bad_6m ? "went bad" : "repaid"}</dd>
        ${o.investigated ? `<dt>Investigation</dt><dd>${o.findings ? ({ EARLY_DEFAULT_REVIEW: "early-default review: the whole file re-verified", QC_AUDIT: "quality-control audit: the whole file re-verified", VALUATION_RECHECK: "desk re-valuation by a second valuer" })[o.review] || "file re-verified (early-default review / QC audit)" : "–"}</dd>` : ""}</dl>
      ${a ? `<h3>Why was it wrong?</h3><p>Counterfactual replay: the engine re-ran the decision with one ingredient fixed at a time. Ingredients whose fix makes the decision right share the blame.</p>
        <div class="table-wrap"><table><thead><tr><th>Cause</th><th>Blamed node</th><th>Detail</th><th>Counterfactual verdict</th><th class="num">Share</th></tr></thead><tbody>${
          a.blame.map(b => `<tr><td>${tag(human(b.cause), "crit")}</td><td class="mono">${esc(b.node)}</td><td>${esc(b.detail)}</td><td>${verdict(b.counterfactual_verdict)}</td><td class="num">${pct(b.share, 0)}</td></tr>`).join("")
        }</tbody></table></div>
        ${a.provider_audit?.length ? `<h3>Source audit</h3><p>What each provider claimed against what was verified. This feeds learned trust.</p><div class="table-wrap"><table><thead><tr><th>Provider</th><th>Field</th><th class="num">Claimed</th><th class="num">Verified</th><th>Correct?</th></tr></thead><tbody>${
          a.provider_audit.map(p => `<tr><td class="mono">${esc(p.provider)}</td><td class="mono">${esc(p.field)}</td><td class="num">${val(p.claimed)}</td><td class="num">${val(p.true)}</td><td>${p.correct ? tag("yes", "good") : tag("no", "crit")}</td></tr>`).join("")}</tbody></table></div>` : ""}`
      : c.automated_correct === false ? `<p class="muted" style="margin-top:12px">Attribution not available for this case.</p>` : ""}`;
  },
};

function bindOutcome(stage, t) {
  const prev = stage.querySelector("#inv-preview");
  if (prev) api(`/decisions/${encodeURIComponent(t.trace_id)}/investigation`).then(inv => {
    if (!inv.available) { prev.innerHTML = `<p class="dim">No investigation data is available for this applicant (it was built before the server last restarted).</p>`; return; }
    const wrong = inv.audit.filter(a => !a.correct);
    prev.innerHTML = `<div class="notice ${wrong.length ? "warn" : ""}">${wrong.length
      ? `<b>An investigation would catch ${new Set(wrong.map(a => a.provider)).size} source${new Set(wrong.map(a => a.provider)).size > 1 ? "s" : ""} misreporting:</b>
         <ul style="margin:8px 0 0;padding-left:18px">${wrong.map(a => `<li>${esc(L.provider(a.provider))} said ${esc(L.field(a.field).toLowerCase())} was ${val(a.claimed)}; the truth is ${val(a.true)}</li>`).join("")}</ul>`
      : "<b>An investigation would find every document accurate.</b> If this loan goes bad, the blame will fall on the risk itself, not on a source."}</div>`;
  }).catch(() => { prev.innerHTML = ""; });
  stage.querySelectorAll("[data-outcome]").forEach(b => b.addEventListener("click", async () => {
    busy(b, "Observing…");
    const v = b.dataset.outcome;
    try {
      const investigate = !!stage.querySelector("#investigate")?.checked;
      await api("/outcomes", { method: "POST", body: v === "sim" ? { trace_id: t.trace_id } : { trace_id: t.trace_id, bad_6m: v === "true", investigate } });
      await tracePage(t.trace_id, "outcome");
      reveal($app);
      refreshChainPill();
    } catch (e) { idle(b); stage.querySelector("#outcome-msg").innerHTML = `<p class="err" style="margin-top:12px">${esc(e.message)}</p>`; }
  }));
}

function bindWhatIf(t, cfg) {
  const form = $app.querySelector("#whatif");
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const fd = new FormData(form), overrides = {}, config = {};
    if (fd.get("bureau_score")) overrides.bureau_score = +fd.get("bureau_score");
    if (fd.get("monthly_income")) overrides.monthly_income = +fd.get("monthly_income");
    if (fd.get("employment_confirmed")) overrides.employment_confirmed = fd.get("employment_confirmed") === "true";
    for (const k of ["approve_max_risk", "reject_min_risk", "min_auto_confidence"]) if (+fd.get(k) !== cfg[k]) config[k] = +fd.get(k);
    const btn = form.querySelector("button[type=submit]");
    busy(btn, "Running…");
    try {
      const r = await api(`/decisions/${encodeURIComponent(t.trace_id)}/what-if`, { method: "POST", body: { overrides, waivers: fd.getAll("waive"), config } });
      const w = r.what_if;
      const box = form.querySelector("#whatif-out");
      box.innerHTML = `<div class="notice ${r.verdict_changed ? "warn" : ""}">
        <div class="row">${verdict(r.original.verdict)}<span class="dim">→</span>${verdict(w.verdict)}<span class="spacer"></span>${r.verdict_changed ? tag("verdict changes", "warn") : tag("verdict unchanged")}</div>
        <div style="margin-top:10px">risk ${pct(r.original.risk)} → <b>${pct(w.risk)}</b> · confidence ${pct(r.original.decision_confidence, 0)} → <b>${pct(w.decision_confidence, 0)}</b></div>
        <div class="dim" style="margin-top:6px;font-size:13px">${w.rationale.map(esc).join(" · ")}</div></div>`;
      if (hasGsap() && !reduced()) window.gsap.from(box.firstElementChild, { y: 10, autoAlpha: 0, duration: .5, ease: "expo.out" });
    } catch (err) { form.querySelector("#whatif-out").innerHTML = `<p class="err">${esc(err.message)}</p>`; }
    idle(btn);
  });
}

const GRAPH_COLORS = { Source: "#77808f", Fact: "#9cc3ff", Field: "#338ced", Feature: "#9887ef", Model: "#d28e05",
  Conflict: "#fbb315", MissingGap: "#a2abb9", PolicyRule: "#0aac23", Decision: "#eceff3", Outcome: "#eb6263" };
const LEVEL = { Source: 0, Fact: 1, Conflict: 2, MissingGap: 2, Field: 3, Feature: 4, PolicyRule: 4, Model: 5, Decision: 6, Outcome: 7 };
const EDGE_COLORS = { CONTRADICTS: "#fbb315", BLAMED_FOR: "#eb6263", PENALISES: "#e76624", CONSTRAINS: "#0aac23", SCORES: "#9887ef" };

async function drawGraph(traceId, full = false) {
  const box = $app.querySelector("#graph");
  if (!box) return;
  try {
    const { graph: g0, influence_paths } = await api(`/decisions/${encodeURIComponent(traceId)}/graph`);
    const quiet = n => (n.type === "PolicyRule" && (n.effect === "NONE" || !n.effect) && n.result !== "FAIL" && !n.fragile)
      || (n.type === "Feature" && Math.abs(n.contribution ?? 0) < 0.03);
    const keep = new Set(g0.nodes.filter(n => full || !quiet(n)).map(n => n.id));
    const graph = { nodes: g0.nodes.filter(n => keep.has(n.id)), edges: g0.edges.filter(e => keep.has(e.source) && keep.has(e.target)) };
    const hidden = g0.nodes.length - graph.nodes.length;
    const note = $app.querySelector("#graph-note");
    note.innerHTML = full ? `Showing all ${g0.nodes.length} nodes. <a href="#" id="graph-toggle">Hide minor nodes</a>`
      : `${hidden} minor nodes hidden (rules that passed without effect, features that barely moved the score). <a href="#" id="graph-toggle">Show everything</a>`;
    note.querySelector("#graph-toggle").onclick = ev => { ev.preventDefault(); box.innerHTML = ""; drawGraph(traceId, !full); };
    const blamed = new Set(graph.edges.filter(e => e.type === "BLAMED_FOR").map(e => e.source));
    const nodes = graph.nodes.map(n => {
      let color = GRAPH_COLORS[n.type] || "#a2abb9";
      if (n.type === "PolicyRule" && n.effect && n.effect !== "NONE") color = n.result === "FAIL" ? "#eb6263" : "#fbb315";
      if (n.type === "Fact" && n.role === "REJECTED") color = "#eb6263";
      const big = n.type === "Decision" || n.type === "Outcome";
      return { id: n.id, label: String(n.label || n.id), level: LEVEL[n.type] ?? 3, shape: big ? "box" : "dot",
        size: n.type === "Source" ? 13 : 9, color: { background: color, border: blamed.has(n.id) ? "#eb6263" : color, highlight: { background: "#9cc3ff", border: "#9cc3ff" }, hover: { background: color, border: "#eceff3" } },
        borderWidth: blamed.has(n.id) ? 4 : 1, margin: big ? 10 : undefined,
        font: { color: big ? "#07090d" : "#a2abb9", size: 12, face: "Geist, system-ui, sans-serif", multi: true },
        title: `${n.type}: ${String(n.label || n.id).replace(/\n/g, " ")}` };
    });
    const edges = graph.edges.map(e => ({ from: e.source, to: e.target, arrows: { to: { enabled: true, scaleFactor: .5 } }, title: e.type,
      color: { color: EDGE_COLORS[e.type] || "#2a3342", highlight: "#9cc3ff", hover: "#9cc3ff" }, width: e.type === "BLAMED_FOR" ? 3 : 1,
      dashes: e.type === "CONTRADICTS" || e.type === "MISSING_FOR" }));
    const start = () => {
      const net = new window.vis.Network(box, { nodes, edges }, {
        layout: { hierarchical: { direction: "LR", sortMethod: "directed", levelSeparation: 190, nodeSpacing: 34 } },
        physics: false, interaction: { hover: true, tooltipDelay: 120, zoomView: true, multiselect: true },
        edges: { smooth: { type: "cubicBezier", forceDirection: "horizontal" } },
      });
      net.on("click", p => inspect(net, graph, p.nodes[0]));
      onCleanup(() => net.destroy());
    };
    if (window.vis) start(); else addEventListener("load", start, { once: true });
    $app.querySelector("#paths").innerHTML = influence_paths.length ? `<h3>Strongest influence paths</h3><div class="panel flush" style="margin-top:12px"><div class="table-wrap"><table><thead><tr><th>Provider</th><th>Fact</th><th>Feature</th><th class="num">Push on risk (log-odds)</th></tr></thead><tbody>${
      influence_paths.map(p => `<tr><td class="mono">${esc(p.provider)}</td><td class="mono">${esc(p.fact)}</td><td class="mono">${esc(p.feature)}</td><td class="num">${p.contribution > 0 ? "+" : ""}${p.contribution.toFixed(3)}</td></tr>`).join("")}</tbody></table></div></div>` : "";
  } catch (e) { box.innerHTML = `<p class="err" style="padding:20px">${esc(e.message)}</p>`; }
}

// Graph inspector: a node's attributes, its neighbours, and its whole route through to the verdict.
function inspect(net, graph, id) {
  const panel = $app.querySelector("#inspector");
  if (!panel) return;
  if (!id) { net.unselectAll(); panel.innerHTML = `<p class="dim">Click any node to see where it came from, what it fed, and its route to the verdict.</p>`; return; }
  const byId = Object.fromEntries(graph.nodes.map(n => [n.id, n]));
  // information flows source -> fact, although the stored edge reads fact EXTRACTED_FROM source;
  // blame edges point back at the outcome, so they are not part of the forward route
  const flow = graph.edges.filter(e => e.type !== "BLAMED_FOR").map(e => e.type === "EXTRACTED_FROM" ? { ...e, source: e.target, target: e.source } : e);
  const walk = (start, dir) => {
    const seen = new Set([start]), queue = [start];
    while (queue.length) {
      const cur = queue.shift();
      for (const e of flow) {
        const nxt = dir === "down" ? (e.source === cur ? e.target : null) : (e.target === cur ? e.source : null);
        if (nxt && !seen.has(nxt)) { seen.add(nxt); queue.push(nxt); }
      }
    }
    return seen;
  };
  const route = new Set([...walk(id, "down"), ...walk(id, "up")]);
  net.selectNodes([...route], true);
  const n = byId[id];
  const skip = new Set(["id", "label", "type"]);
  const fmt = v => v == null ? "–" : typeof v === "number" ? (Math.abs(v) < 1 && v % 1 ? v.toFixed(3) : int(v)) : typeof v === "object" ? esc(JSON.stringify(v)) : esc(String(v));
  const rows = Object.entries(n).filter(([k, v]) => !skip.has(k) && v !== "" && v != null).slice(0, 14);
  const all = [...flow, ...graph.edges.filter(e => e.type === "BLAMED_FOR")];
  const out = all.filter(e => e.source === id), inn = all.filter(e => e.target === id);
  const EDGE_WORDS = { EXTRACTED_FROM: "supplies", SUPPORTS: "supports", CONTRADICTS: "contradicts", SCORES: "scores", DERIVES: "derives",
    INVOLVED_IN: "involved in", PENALISES: "penalises", MISSING_FOR: "missing for", EVALUATES: "evaluated by", CONSTRAINS: "constrains",
    INFORMS: "informs", OBSERVED_AS: "observed as", BLAMED_FOR: "blamed for" };
  const link = e => { const o = byId[e.source === id ? e.target : e.source]; return `<li><span class="tag ${e.type === "BLAMED_FOR" ? "crit" : ""}">${EDGE_WORDS[e.type] || human(e.type)}</span> ${esc(String(o?.label || o?.id || "").replace(/\n/g, " "))}</li>`; };
  panel.innerHTML = `<span class="label">${esc(n.type)}</span>
    <h3 style="margin-top:4px">${esc(String(n.label || n.id).replace(/\n/g, " "))}</h3>
    <dl class="kv" style="margin-top:12px">${rows.map(([k, v]) => `<dt>${esc(L.field(k))}</dt><dd>${fmt(v)}</dd>`).join("")}</dl>
    ${inn.length ? `<h4>Fed by</h4><ul class="links">${inn.slice(0, 8).map(link).join("")}</ul>` : ""}
    ${out.length ? `<h4>Feeds</h4><ul class="links">${out.slice(0, 8).map(link).join("")}</ul>` : ""}
    <p class="dim" style="font-size:12.5px;margin-top:12px">${route.size - 1} other nodes on its route are highlighted.</p>`;
}

// ------------------------------------------------------------------ learning
function recCards(recs, linkable) {
  if (!recs?.length) return `<p class="muted" style="margin-top:12px">None yet${linkable ? ": observe outcomes on decision pages, then run a learning update." : "."}</p>`;
  return recs.map(r => `<div style="padding:14px 0;border-bottom:1px solid var(--rule)"><div class="row"><b>${esc(human(r.rule.replace(/^(rule|config):/, "").replace(/^P\d{3}_/, "")).replace(/\bfoir\b/i, "FOIR").replace(/\bltv\b/i, "LTV"))}</b>${tag(L.cause(r.cause), "warn")}${tag(`${r.cases} cases`)}${tag(human(r.status || "PENDING_HUMAN_APPROVAL"), "glass")}</div>
    <div class="muted" style="font-size:13.5px;margin-top:6px">${esc(L.prose(r.recommendation))}</div>
    ${r.example_traces?.length ? `<div class="dim" style="font-size:12.5px;margin-top:8px">Evidence: ${r.example_traces.map(id => linkable ? `<a class="mono" href="#/trace/${encodeURIComponent(id)}">${esc(id)}</a>` : `<span class="mono">${esc(id)}</span>`).join(" · ")}${linkable ? "" : " <span>(replay ledger)</span>"}</div>` : ""}</div>`).join("");
}

function guardTable(g) {
  const rows = Object.entries(g || {});
  if (!rows.length) return `<p class="muted" style="padding:0 20px 20px">No learned confidence model yet, so nothing can be lifted: every call below the floor goes to a human.</p>`;
  return `<div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Segment</th><th class="num">Lifted calls</th><th class="num">Their error</th><th class="num">Error above floor</th><th>Lift allowed</th></tr></thead><tbody>${
    rows.map(([k, v]) => `<tr><td>${esc(k.split("/").map(x => human(x)).join(" · "))}</td><td class="num">${int(v.n_lifted)}</td><td class="num">${pct(v.lifted_error, 1)}</td><td class="num">${pct(v.automated_error, 1)}</td><td>${v.allowed ? tag("yes", "good") : tag(v.n_lifted < 30 ? "not enough evidence" : "not proven", "warn")}</td></tr>`).join("")
  }</tbody></table></div>`;
}

async function learningPage() {
  loadingView();
  const [replay, metrics] = await Promise.all([api("/learning/replay"), api("/learning/metrics")]);
  const s = replay.summary;
  if (!s) { $app.innerHTML = `<div class="page"><p class="muted">No replay results yet. Run <code>make replay</code>.</p></div>`; return; }
  const shifts = shiftMarkers(s);
  const shiftList = Object.entries(s.regime_shifts).sort((a, b) => a[1].from_live_month - b[1].from_live_month);
  const cm = replay.cohort_metrics;
  const h = s.headline, afterKey = Object.keys(h).find(k => k.startsWith("after_month_")), after = h[afterKey];
  const rows = [["value_per_1000_apps_lakh", "Net value per 1,000 applications (₹ lakh)", v => v.toFixed(1)],
    ["loss_on_bad_auto_approvals_lakh", "Loss on bad auto-approvals (₹ lakh)", v => v.toFixed(1)],
    ["bad_rate_auto_approved", "Bad rate of auto-approved loans", v => pct(v)], ["auto_approval_rate", "Auto-approval rate", v => pct(v)],
    ["confidence_ece", "Confidence calibration error (ECE)", v => v.toFixed(3)], ["confidence_brier", "Confidence Brier score", v => v.toFixed(3)],
    ["escalation_rate", "Escalation rate", v => pct(v)], ["escalation_precision", "Escalations that caught a mistake", v => pct(v)]];
  const live = metrics.live;
  $app.innerHTML = `<div class="page">
  <div class="page-head"><div><h1 class="display" id="ph">Learning from outcomes.</h1>
    <p class="lead">An 18-month replay of the live application stream. Outcomes arrive months after each decision (repayment, bureau shadow-tracking of declined applicants, human-review results, early-default reviews, a 10% QC audit, desk re-valuations of home loans) and are fed back. The <b>static</b> engine is the day-one engine, frozen. <b>GlassBox</b> runs its learning loop. Both see the same applications and outcomes.</p></div></div>

  <div class="grid g4">
    ${[["Lost on bad auto-approvals", `₹${after.LEARNING.loss_on_bad_auto_approvals_lakh.toFixed(1)}L`, `static ₹${after.STATIC.loss_on_bad_auto_approvals_lakh.toFixed(1)}L`],
       ["Confidence calibration error", after.LEARNING.confidence_ece.toFixed(3), `static ${after.STATIC.confidence_ece.toFixed(3)}`],
       ["Source-trust error vs truth", h.source_trust_mae_final.LEARNING.toFixed(3), `static ${h.source_trust_mae_final.STATIC.toFixed(3)}`],
       ["Escalations that caught a mistake", pct(after.LEARNING.escalation_precision), `static ${pct(after.STATIC.escalation_precision)}`]]
      .map(([l, v, sub]) => `<div class="panel spot stat" data-reveal><span class="label">${l}</span><div class="fig" data-odo="${esc(v)}"></div><div class="sub">${esc(sub)} · ${human(afterKey)}</div></div>`).join("")}
  </div>

  <div class="notice" style="margin-top:16px" data-reveal><b>Hidden regime shifts</b> (dashed lines on every chart; the engine is never told):
    ${shiftList.map(([k, v]) => `<span style="margin-left:10px">month ${v.from_live_month}: ${human(k)}${v.provider ? ` <span class="mono dim">${esc(v.provider)}</span>` : ""}</span>`).join(" ·")}</div>

  <div class="grid g2 section" style="margin-top:16px">
    <div class="panel" data-reveal><div class="chart-title">Net value per 1,000 applications</div><div class="chart-sub">₹ lakh: margin on good loans, minus losses on bad ones and human review cost</div><div id="c-value"></div></div>
    <div class="panel" data-reveal><div class="chart-title">Decision-confidence calibration error</div><div class="chart-sub">ECE: lower means stated confidence matches how often it is right</div><div id="c-ece"></div></div>
    <div class="panel" data-reveal><div class="chart-title">Escalations that caught a mistake</div><div class="chart-sub">share of escalated files the engine alone would have got wrong</div><div id="c-esc"></div></div>
    <div class="panel" data-reveal><div class="chart-title">Auto-approval rate</div><div class="chart-sub">share of applications approved without a human</div><div id="c-auto"></div></div>
  </div>

  <section class="section"><div class="section-head"><h2>Did it discover how reliable each source really is?</h2>
    <p>Learned trust (solid) against the hidden true reliability (dashed, 2-month rolling) for the providers hit by the regime shifts. Final trust error: static ${h.source_trust_mae_final.STATIC.toFixed(3)}, learning <b>${h.source_trust_mae_final.LEARNING.toFixed(3)}</b>.</p></div>
    <div class="grid g3" id="trust-grid"></div></section>

  <section class="section grid g2">
    <div class="panel" data-reveal><h3>Why were wrong decisions wrong?</h3><p class="dim" style="font-size:13px;margin-top:4px">Error attribution over the whole replay, in decision-equivalents of blame.</p><div id="c-causes" style="margin-top:14px"></div></div>
    <div class="panel" data-reveal><h3>Policy changes the self-audit recommends</h3><p class="dim" style="font-size:13px;margin-top:4px">Raised for a human credit committee, never applied automatically. Each one cites the decisions that justify it.</p>
      ${recCards(s.policy_recommendations, false)}</div>
  </section>

  <section class="section grid g2">
    <div class="panel" data-reveal><div class="chart-title">Does stated confidence mean what it says?</div><div class="chart-sub">Reliability diagram over the whole replay: of the decisions stated at each confidence level, the share that turned out right. On the dashed diagonal, confidence is exactly honest.</div><div id="c-rel"></div></div>
    <div class="panel flush" data-reveal><div style="padding:20px 20px 0"><h3>Where learning may take the human out of the loop</h3><p class="dim" style="font-size:13px;margin-top:4px">Learning can lift a credit call's confidence over the ${pct(live.automation_floor ?? 0.85, 0)} automation floor. The guard only lets that lift stand where lifted calls have proven as accurate as calls that cleared the floor on their own (within 2 points, at least 30 cases), and never on a file with red flags. Everywhere else the call goes to a human, with its confidence left honest.</p></div>
      ${guardTable(Object.keys(live.automation_guard || {}).length ? live.automation_guard : s.automation_guard_final)}<p class="dim" style="font-size:12.5px;padding:10px 20px 18px">${Object.keys(live.automation_guard || {}).length ? "This site's live confidence model." : "From the replay's final confidence model; this site's own appears after its next learning update."}</p></div>
  </section>

  <section class="section"><div class="section-head"><h2>Headline numbers</h2></div><div class="panel flush" data-reveal><div class="table-wrap"><table><thead><tr><th>Metric</th><th class="num">Static, all months</th><th class="num">Learning, all months</th><th class="num">Static, ${human(afterKey)}</th><th class="num">Learning, ${human(afterKey)}</th></tr></thead><tbody>${
    rows.map(([k, l, f]) => `<tr><td>${l}</td><td class="num">${f(h.all_months.STATIC[k])}</td><td class="num"><b>${f(h.all_months.LEARNING[k])}</b></td><td class="num">${f(h[afterKey].STATIC[k])}</td><td class="num"><b>${f(h[afterKey].LEARNING[k])}</b></td></tr>`).join("")
  }</tbody></table></div></div>
  <p class="dim" style="font-size:13px;margin-top:10px">Stated plainly: both engines approve about the same share of applicants on their own, and month-to-month net value moves with a few large loans. What learning buys is cheaper mistakes on what it automates, confidence that means what it says, and trust that follows the sources that went bad.</p></section>

  <section class="section"><div class="section-head"><h2>This website's own learning state</h2>
    <p>The engine behind this site has learned from ${int(live.outcomes_received)} outcomes over ${live.learning_updates} updates. Every update is written to the audit ledger.</p>
    <button class="btn" id="learn-now">Run a learning update now</button></div>
    <div id="learn-msg" style="margin-bottom:14px"></div>
    <div class="grid g2">
      <div class="panel flush" data-reveal><div style="padding:20px 20px 0"><h3>Source trust</h3><p class="dim" style="font-size:13px;margin-top:4px">Beta posteriors: how often each provider has been right, with forgetting.</p></div><div class="table-wrap" style="margin-top:8px"><table><thead><tr><th>Provider</th><th class="num">Reliability</th><th class="num">±</th><th class="num">Evidence</th></tr></thead><tbody>${
        Object.entries(live.source_trust).sort((a, b) => a[1].reliability - b[1].reliability).map(([p, v]) => `<tr><td class="mono">${esc(p)}</td><td class="num">${pct(v.reliability, 1)}</td><td class="num dim">${pct(v.uncertainty, 1)}</td><td class="num">${Math.round(v.n_observations)}</td></tr>`).join("")}</tbody></table></div></div>
      <div class="panel flush" data-reveal><div style="padding:20px 20px 0"><h3>Learned confidence and segment overlays</h3><dl class="kv" style="margin-top:12px"><dt>Confidence model</dt><dd class="mono">${esc(live.confidence_model)}</dd>
        <dt>Engine accuracy (judged outcomes)</dt><dd>${live.automated_accuracy == null ? "–" : pct(live.automated_accuracy)}</dd><dt>Errors attributed</dt><dd>${live.attributions}</dd></dl></div>
        <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Segment</th><th class="num">Outcomes</th><th class="num">Predicted</th><th class="num">Observed</th><th class="num">Logit shift</th></tr></thead><tbody>${
          Object.entries(live.segment_overlay).map(([k, v]) => `<tr><td class="mono">${esc(k)}</td><td class="num">${v.n}</td><td class="num">${pct(v.mean_predicted_risk)}</td><td class="num">${pct(v.observed_bad_rate)}</td><td class="num">${v.shift ? (v.shift > 0 ? "+" : "") + v.shift.toFixed(2) : "–"}</td></tr>`).join("")}</tbody></table></div></div>
    </div>
    <div class="panel" style="margin-top:16px" data-reveal><h3>Recommendations from this site's own outcomes</h3><p class="dim" style="font-size:13px;margin-top:4px">Same self-audit, run on the outcomes fed back here. Open a cited decision to see why.</p>
      ${recCards(live.policy_recommendations, true)}</div></section></div>`;

  splitRise($app.querySelector("#ph"));
  $app.querySelectorAll("[data-odo]").forEach(el => odometer(el, el.dataset.odo, { scroll: true }));
  const opts = { markers: shifts, xLabel: "live month" };
  lineChart($app.querySelector("#c-value"), { ...opts, series: armSeries(cm, "value_per_1000_apps_lakh"), format: v => `₹${v.toFixed(0)}L`, ariaLabel: "net value per 1000 applications by month" });
  lineChart($app.querySelector("#c-ece"), { ...opts, series: armSeries(cm, "confidence_ece"), format: v => v.toFixed(2), yMin: 0, ariaLabel: "confidence calibration error by month" });
  lineChart($app.querySelector("#c-esc"), { ...opts, series: armSeries(cm, "escalation_precision"), format: v => pct(v, 0), yMin: 0, ariaLabel: "escalation precision by month" });
  lineChart($app.querySelector("#c-auto"), { ...opts, series: armSeries(cm, "auto_approval_rate"), format: v => pct(v, 0), yMin: 0, ariaLabel: "auto-approval rate by month" });

  const tp = replay.trust_path_learning, truth = replay.true_reliability, grid = $app.querySelector("#trust-grid");
  for (const p of ["salary_slip_upload", "valuer_east", "bureau_beta"]) {
    const cell = document.createElement("div");
    cell.className = "panel";
    cell.setAttribute("data-reveal", "");
    cell.innerHTML = `<div class="chart-title mono">${p}</div><div style="margin-top:10px"></div>`;
    grid.appendChild(cell);
    const tv = truth.map(r => ({ x: r.month, y: r[p] }));
    lineChart(cell.lastElementChild, { markers: shifts, xLabel: "live month", height: 190, yMax: 1, format: v => pct(v, 0),
      series: [{ name: "Learned trust", label: "learned", color: "var(--series-1)", values: tp.map(r => ({ x: r.month, y: r[p] })) },
               { name: "Hidden truth", label: "truth", color: "var(--series-2)", dashed: true, values: tv.map((r, i) => ({ x: r.x, y: i ? (r.y + tv[i - 1].y) / 2 : r.y })) }],
      ariaLabel: `${p} learned trust vs hidden truth` });
  }
  const rel = replay.reliability || [], relArm = (arm, name, label, color) => ({ name, label, color,
    values: rel.filter(r => r.arm === arm).map(r => ({ x: (r.bin + 0.5) / 10, y: r.accuracy })) });
  if (rel.length) lineChart($app.querySelector("#c-rel"), { xLabel: "stated confidence", height: 260, yMin: 0, yMax: 1, format: v => pct(v, 0),
    xFormat: x => `${Math.round((x - 0.05) * 100)}–${Math.round((x + 0.05) * 100)}%`,
    series: [relArm("LEARNING", "GlassBox (learning)", "learning", "var(--series-1)"), relArm("STATIC", "Static pipeline", "static", "var(--series-2)"),
      { name: "Perfectly honest", label: "honest", color: "var(--soft)", dashed: true, values: Array.from({ length: 10 }, (_, b) => ({ x: (b + 0.5) / 10, y: (b + 0.5) / 10 })) }],
    ariaLabel: "reliability diagram: accuracy against stated confidence" });
  else $app.querySelector("#c-rel").innerHTML = `<p class="muted">Run <code>make replay</code> to produce the reliability table.</p>`;
  const causes = Object.entries(s.attribution_causes_learning_arm).sort((a, b) => b[1] - a[1]);
  const total = causes.reduce((a, [, v]) => a + v, 0);
  barChart($app.querySelector("#c-causes"), { items: causes.map(([k, v]) => ({ label: human(k), value: v, note: `${pct(v / total, 0)} of all blame` })), format: v => v.toFixed(0), ariaLabel: "error attribution by cause" });

  $app.querySelector("#learn-now").addEventListener("click", async e => {
    const btn = e.currentTarget;
    busy(btn, "Learning…");
    try {
      const r = await api("/learning/update", { method: "POST", body: {} });
      if (!r.update_id) { idle(btn); $app.querySelector("#learn-msg").innerHTML = `<div class="notice warn">Skipped: ${esc(r.skipped)}. Observe some outcomes on decision pages first.</div>`; return; }
      await learningPage();
      reveal($app);
      $app.querySelector("#learn-msg").innerHTML = `<div class="notice ok">Learning update <b class="mono">${esc(r.update_id)}</b> sealed in the ledger · ${Object.keys(r.trust_changes || {}).length} providers re-scored · confidence model <span class="mono">${esc(r.confidence_model?.version || "unchanged")}</span></div>`;
      refreshChainPill();
    } catch (err) { idle(btn); $app.querySelector("#learn-msg").innerHTML = `<p class="err">${esc(err.message)}</p>`; }
  });
}

// ------------------------------------------------------------------ audit
async function auditPage() {
  loadingView();
  const [v, entries, stats] = await Promise.all([api("/audit/verify"), api("/audit/entries?limit=25"), api("/stats")]);
  $app.innerHTML = `<div class="page">
  <div class="page-head"><div><h1 class="display" id="ph">The ledger cannot lie.</h1>
    <p class="lead">Every decision, outcome and learning update is appended to a SQLite ledger. Each entry stores <code>hash = SHA-256(previous hash + canonical JSON of the entry)</code>, so changing any past decision, even by one character, breaks every hash after it. Outcomes are linked records, never overwrites.</p></div></div>
  <div class="grid g3">
    <div class="panel spot stat" data-reveal><span class="label">Chain status</span><div class="fig" style="color:${v.valid ? "var(--good-ink)" : "var(--crit)"}">${v.valid ? "Valid" : "Broken"}</div><div class="sub">${int(v.entries)} entries re-hashed just now</div></div>
    <div class="panel spot stat" data-reveal><span class="label">Entries</span><div class="fig" data-odo="${int(stats.traces + stats.outcomes + stats.learning_updates)}"></div><div class="sub">${int(stats.traces)} decisions · ${int(stats.outcomes)} outcomes · ${stats.learning_updates} learning updates</div></div>
    <div class="panel spot stat" data-reveal><span class="label">Chain head</span><div class="hash" id="head" style="margin-top:10px;word-break:break-all;font-size:13px;color:var(--glass)">${esc(v.head || "–")}</div><div class="sub">publish this one value to anchor the whole history</div></div>
  </div>
  <div class="panel section verify" data-reveal style="margin-top:16px">
    <div class="verify-head"><div><h3>Verify it yourself, without trusting us</h3>
      <p class="muted" style="margin-top:6px">Your browser downloads every entry, re-hashes all of them, checks the Ed25519 signature on the server's latest checkpoint, and compares it with every checkpoint this browser has verified before. If the history were ever rewritten, a head you once verified would be missing.</p></div>
      <button class="btn" id="verify-me" data-magnet>Verify the whole ledger here</button></div>
    <div class="vprog" hidden><i></i></div><div id="verify-out"></div>
    <p class="dim" style="font-size:13px;margin-top:12px">Or offline, with no GlassBox code: <code>python scripts/verify_ledger.py ${esc(API || location.origin)}</code></p>
  </div>
  <div class="panel section" data-reveal style="margin-top:16px">
    <div class="row"><h3>Try to tamper with it</h3><span class="spacer"></span><button class="btn danger" id="tamper">Flip a past decision</button><button class="btn ghost" id="reverify">Re-verify the real ledger</button></div>
    <p class="muted" style="margin-top:8px">Copies the ledger into memory, silently flips one past decision's verdict, then runs verification on the copy. The real ledger is never touched.</p>
    <div class="chain-vis" id="chain"></div><span class="dim" id="tamper-status"></span><div id="tamper-out"></div></div>
  <div class="panel flush section" data-reveal><div style="padding:20px 20px 0"><h3>Most recent entries</h3></div><div class="table-wrap" style="margin-top:8px"><table><thead><tr><th class="num">#</th><th>Type</th><th>Reference</th><th>Recorded</th><th>Previous hash</th><th>Hash</th></tr></thead><tbody>${
    entries.slice().reverse().map(e => `<tr${e.entry_type === "TRACE" ? ` class="clickable" data-id="${esc(e.ref_id)}"` : ""}><td class="num dim">${e.seq}</td><td>${tag(esc(e.entry_type === "TRACE" ? "decision" : e.entry_type.toLowerCase()), e.entry_type === "TRACE" ? "glass" : e.entry_type === "OUTCOME" ? "good" : "warn")}</td><td class="mono">${esc(e.ref_id)}</td><td>${esc(e.recorded_at)}</td><td class="hash">${esc(e.prev_hash.slice(0, 16))}…</td><td class="hash">${esc(e.hash.slice(0, 16))}…</td></tr>`).join("")
  }</tbody></table></div></div></div>`;
  splitRise($app.querySelector("#ph"));
  decrypt($app.querySelector("#head"), v.head || "–", 1.1);
  $app.querySelectorAll("[data-odo]").forEach(el => odometer(el, el.dataset.odo));
  $app.querySelectorAll("tr[data-id]").forEach(tr => tr.addEventListener("click", () => go(`#/trace/${encodeURIComponent(tr.dataset.id)}`)));
  chainWidget($app.querySelector("#chain"), entries.slice(-8), $app.querySelector("#tamper"), $app.querySelector("#tamper-out"), $app.querySelector("#tamper-status"));
  bindVerify();
  $app.querySelector("#reverify").addEventListener("click", async e => {
    const btn = e.currentTarget;
    busy(btn, "Verifying…");
    const r = await api("/audit/verify");
    $app.querySelector("#tamper-out").innerHTML = `<div class="notice ${r.valid ? "ok" : "bad"}" style="margin-top:6px">${r.valid ? `Real ledger valid: all ${int(r.entries)} entries re-hashed and linked. Head <span class="hash">${esc(r.head)}</span>` : `Broken at #${r.broken_at_seq}: ${esc(r.reason)}`}</div>`;
    $app.querySelectorAll("#chain .block").forEach(b => { b.classList.remove("tampered", "broken"); b.classList.add("verified"); });
    $app.querySelectorAll("#chain .link").forEach(l => { l.className = "link ok"; });
    idle(btn);
    refreshChainPill();
  });
}

function bindVerify() {
  const btn = $app.querySelector("#verify-me"), out = $app.querySelector("#verify-out"), bar = $app.querySelector(".vprog");
  const prior = witnesses();
  if (prior.length) out.innerHTML = `<p class="dim" style="margin-top:12px;font-size:13px">This browser has witnessed ${prior.length} checkpoint${prior.length > 1 ? "s" : ""} before, the latest on ${esc(new Date(prior.at(-1).seen).toLocaleString())}.</p>`;
  btn.addEventListener("click", async () => {
    busy(btn, "Verifying…");
    bar.hidden = false;
    const fill = bar.querySelector("i");
    try {
      const r = await verifyLedger(API, (n, total) => { fill.style.width = `${Math.min(100, n / total * 100).toFixed(1)}%`; btn.innerHTML = `Re-hashing ${int(n)} / ${int(total)}`; });
      const ok = !r.broken && r.throughHead && r.signature !== "invalid";
      const rewritten = r.history.filter(h => h.status === "rewritten"), consistent = r.history.filter(h => h.status === "consistent");
      const item = (state, text) => `<li class="ck ${state}"><i aria-hidden="true"></i><div><span>${text}</span></div></li>`;
      out.innerHTML = `<ul class="checks" style="margin-top:16px">
        ${item(r.signature === "valid" ? "ok" : r.signature === "unsupported" ? "warn" : "bad", r.signature === "valid"
          ? `Signature on the checkpoint is valid: Ed25519 key <span class="mono">${esc(r.checkpoint.key_id)}</span>${r.checkpoint.ephemeral_key ? " (an ephemeral key: this server was started without a fixed signing secret)" : ""}`
          : r.signature === "unsupported" ? "This browser cannot check Ed25519 signatures (the chain itself is still verified below)" : "The checkpoint signature is INVALID")}
        ${item(r.broken ? "bad" : "ok", r.broken ? `Broken at entry #${int(r.broken.seq)}: ${esc(r.broken.reason)}` : `${int(r.entries)} entries re-hashed in your browser in ${(r.ms / 1000).toFixed(1)} s: every link intact`)}
        ${item(r.throughHead ? "ok" : "bad", r.throughHead ? `The chain passes exactly through the signed head <span class="mono">${esc(r.checkpoint.head.slice(0, 16))}…</span>` : "The chain does NOT pass through the signed head")}
        ${item(rewritten.length ? "bad" : "ok", rewritten.length
          ? `History rewritten: ${rewritten.length} head${rewritten.length > 1 ? "s" : ""} this browser verified before ${rewritten.length > 1 ? "are" : "is"} no longer in the ledger. (On this free demo server the database is not persistent, so a redeploy starts a fresh ledger; in production this is exactly the alarm you want.)`
          : consistent.length ? `Consistent with all ${consistent.length} checkpoint${consistent.length > 1 ? "s" : ""} this browser verified before` : "First visit: this checkpoint is now saved in your browser as a witness")}
      </ul>${ok ? `<div class="notice ok" style="margin-top:12px">Verified independently: nothing in this ledger was edited after it was sealed.</div>` : ""}`;
      if (hasGsap() && !reduced()) window.gsap.from(out.querySelectorAll("li"), { y: 10, autoAlpha: 0, duration: .5, stagger: .12, ease: "expo.out" });
    } catch (e) { out.innerHTML = `<p class="err" style="margin-top:12px">${esc(e.message)}</p>`; }
    idle(btn);
    setTimeout(() => { bar.hidden = true; }, 600);
  });
}

// ------------------------------------------------------------------ api
function apiPage() {
  const eps = [
    ["POST", "/decisions", "Decide an application (by id, or a full application with its source records). Returns the trace and a fact-checked explanation."],
    ["POST", "/applicants", "Build an applicant from friendly inputs, injecting conflicts or missing documents, and decide it."],
    ["GET", "/decisions/{trace_id}", "The full DecisionTrace (schema glassbox.trace/v1), with its outcome once observed."],
    ["GET", "/decisions/{trace_id}/graph", "Evidence graph as node-link JSON (or ?format=html) plus the strongest influence paths."],
    ["GET", "/decisions/{trace_id}/narrative", "Plain-English explanation, grounded against the trace (?llm=true for an optional Claude rewrite, still guarded)."],
    ["POST", "/decisions/{trace_id}/what-if", "Re-run with evidence overrides, waivers or moved thresholds. Never written to the ledger."],
    ["GET", "/decisions/{trace_id}/investigation", "What re-verifying the file would establish, and which providers' claims it contradicts."],
    ["GET", "/decisions/{trace_id}/narrative/guard-test", "Plants lies in the explanation and shows the grounding guard catching each one."],
    ["GET", "/audit/checkpoint", "Ed25519-signed statement of the chain head. Keep it: a later ledger that lacks this head was rewritten."],
    ["GET", "/audit/export", "Every ledger entry as JSON lines, exactly as hashed, for independent verification."],
    ["GET", "/audit/proof/{trace_id}", "Self-contained proof bundle for one decision: raw hashed rows and a signed checkpoint."],
    ["GET", "/decisions/field", "Every decision on record with risk, confidence, outcome and blamed cause (the landing page's ledger field)."],
    ["POST", "/outcomes", "Feed back what happened: compares predicted vs actual, attributes errors, queues learning."],
    ["POST", "/learning/update", "Run a learning cycle: source trust, segment overlay, confidence model, policy recommendations."],
    ["GET", "/learning/metrics", "Live learning state plus the replay headline."],
    ["GET", "/audit/verify", "Re-hash the entire ledger and check every link."],
    ["GET", "/audit/entries", "Recent ledger entries (?entry_type=TRACE|OUTCOME|LEARNING)."],
  ];
  const base = API || location.origin;
  $app.innerHTML = `<div class="page">
    <div class="page-head"><div><h1 class="display" id="ph">An open API.</h1><p class="lead">Everything on this site is a thin client over a public JSON API. Interactive docs at <a href="${esc(base)}/docs">${esc(base)}/docs</a>.</p></div></div>
    <div class="panel flush" data-reveal><div class="table-wrap"><table><thead><tr><th>Method</th><th>Path</th><th>What it does</th></tr></thead><tbody>${
      eps.map(([m, p, d]) => `<tr><td>${tag(m, m === "GET" ? "glass" : "good")}</td><td class="mono">${esc(p)}</td><td class="muted">${esc(d)}</td></tr>`).join("")}</tbody></table></div></div>
    <div class="panel section" data-reveal><h3>Try it</h3><pre class="mono narrative" style="margin-top:12px;color:var(--soft)">curl -s -X POST ${esc(base)}/applicants \\
  -H 'Content-Type: application/json' \\
  -d '{"declared_monthly_income": 90000, "income_proof_provider": "salary_slip_upload",
       "verified_monthly_income": 150000, "bank_inflow": 65000}' | jq '.verdict, .narrative.text'</pre></div></div>`;
  splitRise($app.querySelector("#ph"));
}

// ------------------------------------------------------------------ boot
// Free hosting puts the engine to sleep when idle; wake it with a calm screen instead of errors.
async function waitForEngine() {
  const started = Date.now();
  for (;;) {
    try {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 8000);
      const res = await fetch(`${API}/health`, { signal: ctl.signal });
      clearTimeout(timer);
      if (res.ok) return await res.json();
    } catch { /* still asleep */ }
    const secs = Math.round((Date.now() - started) / 1000);
    if (secs > 150) throw new Error("The decision engine did not wake up. Please refresh in a minute.");
    $app.innerHTML = `<div class="boot"><div style="text-align:center;max-width:440px"><span class="mark big" aria-hidden="true"><i></i></span>
      <h2 class="display" style="font-size:2.2rem;margin-top:22px">Waking up the decision engine</h2>
      <p class="muted" style="margin-top:10px">The demo runs on free hosting, which sleeps when nobody is using it. This takes up to a minute.</p>
      <p class="dim num" style="margin-top:14px">${secs}s</p></div></div>`;
    await new Promise(r => setTimeout(r, 3000));
  }
}

(async () => {
  document.getElementById("docs-link").href = `${API}/docs`;
  smoothScroll();
  topbarBehaviour();
  bindPointerFx();
  try { CONFIG = await waitForEngine(); } catch (e) { fail(e); return; }
  CASES = await api("/demo/cases").catch(() => []);
  renderTour();
  refreshChainPill();
  route();
})();

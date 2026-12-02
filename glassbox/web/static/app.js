import { lineChart, barChart } from "./charts.js";

const $app = document.getElementById("app");
const API = (window.GLASSBOX_API || "").replace(/\/$/, "");
let CONFIG = null;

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
const human = s => esc(String(s ?? "").replace(/_/g, " ").toLowerCase());
const VERDICT_LABEL = {
  APPROVE: "Approve", CONDITIONAL_APPROVE: "Conditional approve", REJECT: "Reject",
  ESCALATE_TO_HUMAN: "Escalate to human", INSUFFICIENT_EVIDENCE: "Insufficient evidence",
};
const VERDICT_ICON = { APPROVE: "✓", CONDITIONAL_APPROVE: "✓", REJECT: "✕", ESCALATE_TO_HUMAN: "↗", INSUFFICIENT_EVIDENCE: "?" };
const verdict = (v, lg = false) => `<span class="verdict v-${esc(v)} ${lg ? "lg" : ""}"><span aria-hidden="true">${VERDICT_ICON[v] || ""}</span>${esc(VERDICT_LABEL[v] || v)}</span>`;
const RESULT_PILL = { PASS: "good", FAIL: "critical", NOT_EVALUABLE: "warning", NOT_APPLICABLE: "", WAIVED: "info" };
const resultPill = r => `<span class="pill ${RESULT_PILL[r] ?? ""}">${esc(r)}</span>`;
const SEV_PILL = { LOW: "", MEDIUM: "warning", HIGH: "serious", CRITICAL: "critical" };
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const loading = (msg = "Loading…") => { $app.innerHTML = `<div class="loading">${esc(msg)}</div>`; };
const fail = e => { $app.innerHTML = `<div class="card"><h2>Something went wrong</h2><p class="err">${esc(e.message || e)}</p><a class="btn secondary" href="#/">Back to overview</a></div>`; };
function busy(btn, label) { btn.disabled = true; btn.dataset.label = btn.innerHTML; btn.innerHTML = label; }
function idle(btn) { btn.disabled = false; btn.innerHTML = btn.dataset.label; }

// ------------------------------------------------------------------ chrome
document.getElementById("theme-toggle").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("gb-theme", next);
  route();                                    // charts read colours at draw time
});
async function refreshChainPill() {
  const pill = document.getElementById("chain-pill");
  try {
    const v = await api("/audit/verify");
    pill.className = `pill ${v.valid ? "good" : "critical"}`;
    pill.innerHTML = v.valid ? `✓ audit chain verified · ${v.entries.toLocaleString("en-IN")} entries` : `✕ audit chain broken at #${v.broken_at_seq}`;
  } catch { pill.textContent = "audit chain unavailable"; }
}

// ------------------------------------------------------------------ router
const routes = [
  [/^$/, overview], [/^decide$/, decidePage], [/^decisions$/, decisionsPage],
  [/^trace\/(.+)$/, tracePage], [/^learning$/, learningPage], [/^audit$/, auditPage], [/^api$/, apiPage],
];
async function route() {
  const path = location.hash.replace(/^#\/?/, "");
  document.querySelectorAll("#nav a").forEach(a => {
    const target = a.getAttribute("href").replace(/^#\/?/, "");
    a.classList.toggle("active", target === path || (target === "decisions" && path.startsWith("trace/")));
  });
  for (const [re, fn] of routes) {
    const m = path.match(re);
    if (m) {
      try { await fn(...m.slice(1).map(decodeURIComponent)); } catch (e) { fail(e); }
      $app.focus({ preventScroll: true });
      return;
    }
  }
  $app.innerHTML = `<div class="empty">Page not found. <a href="#/">Go to overview</a></div>`;
}
addEventListener("hashchange", () => { scrollTo(0, 0); route(); });

// ------------------------------------------------------------------ overview
const STAGES = [
  ["Evidence", "Every fact with its source, timestamp, freshness and learned trust."],
  ["Reasoning", "Ordered steps from ingestion to verdict, each citing its inputs."],
  ["Uncertainty", "Risk with a conformal band, model disagreement and novelty."],
  ["Conflicts", "Sources that disagree, how it was resolved, and whether it matters."],
  ["Policy", "Named credit rules: pass, fail, not evaluable, or passing only narrowly."],
  ["Decision", "Verdict, calibrated confidence, conditions, or a referral to a human."],
  ["Outcome", "What actually happened, which part was wrong, and what was learned."],
];

async function overview() {
  loading();
  const [stats, cases, replay] = await Promise.all([api("/stats"), api("/demo/cases"), api("/learning/replay")]);
  const h = replay.summary?.headline;
  const after = h && h[Object.keys(h).find(k => k.startsWith("after_month_"))];
  const tile = (label, s, l, fmt, better, sub) => {
    const up = better === "higher" ? l > s : l < s;
    return `<div class="tile"><div class="label">${label}</div><div class="value">${fmt(l)}</div>
      <div class="sub">static engine: ${fmt(s)} · <span class="delta ${up ? "up" : "down"}">${up ? "better" : "worse"}</span>${sub ? ` · ${sub}` : ""}</div></div>`;
  };
  $app.innerHTML = `
  <section class="hero">
    <div>
      <div class="eyebrow">Self-auditing AI decision engine · Indian retail lending</div>
      <h1>Every decision explains itself.<br>Every mistake teaches it something.</h1>
      <p class="lead">GlassBox decides loan applications from conflicting, incomplete, multi-source evidence. Each decision
      ships with a machine-readable audit trail — evidence, reasoning, uncertainty, conflicts, policy and outcome — sealed in a
      hash-chained ledger. When outcomes arrive, it finds out <em>why</em> it was wrong and adjusts how much it trusts each
      source and how confident it should be.</p>
      <div class="row">
        <a class="btn" href="#/decide">Make a decision →</a>
        <a class="btn secondary" href="#/learning">See it learn</a>
        <a class="btn secondary" href="#/audit">Verify the audit trail</a>
      </div>
    </div>
    <div class="card">
      <h3>Live system</h3>
      <dl class="kv">
        <dt>Decisions on record</dt><dd><b>${stats.traces.toLocaleString("en-IN")}</b></dd>
        <dt>Outcomes fed back</dt><dd><b>${stats.outcomes.toLocaleString("en-IN")}</b></dd>
        <dt>Learning updates</dt><dd><b>${stats.learning_updates}</b></dd>
      </dl>
      <div class="legend" style="margin-top:.8rem">${Object.entries(stats.verdicts).sort((a, b) => b[1] - a[1]).map(([v, n]) => `${verdict(v)} <span>${n}</span>`).join(" ")}</div>
    </div>
  </section>

  ${after ? `<section class="section">
    <h2>Does it actually learn? 18 months, after hidden regime shifts</h2>
    <p class="muted">Same applications, same outcomes, scored against hidden truth: a frozen copy of the day-one engine versus GlassBox with its learning loop on.
    The engine is never told about the shifts (a forged-payslip ring, an over-valuing property valuer, a gig-economy shock).</p>
    <div class="grid g4">
      ${tile("Net value per 1,000 applications", after.STATIC.value_per_1000_apps_lakh, after.LEARNING.value_per_1000_apps_lakh, v => `₹${v.toFixed(1)}L`, "higher")}
      ${tile("Confidence calibration error", after.STATIC.confidence_ece, after.LEARNING.confidence_ece, v => v.toFixed(3), "lower", "ECE")}
      ${tile("Source-trust error vs hidden truth", h.source_trust_mae_final.STATIC, h.source_trust_mae_final.LEARNING, v => v.toFixed(3), "lower", "MAE")}
      ${tile("Escalations that caught a mistake", after.STATIC.escalation_precision, after.LEARNING.escalation_precision, v => pct(v), "higher")}
    </div></section>` : ""}

  <section class="section">
    <h2>The audit trail every decision carries</h2>
    <div class="pipeline">${STAGES.map(([t, d]) => `<div class="stage"><b>${t}</b>${d}</div>`).join("")}</div>
  </section>

  <section class="section">
    <h2>Explore real cases from the live ledger</h2>
    <div class="grid g4">${cases.map(c => `
      <a class="card case-card" href="#/trace/${encodeURIComponent(c.trace_id)}" style="color:inherit;text-decoration:none">
        <b>${esc(c.title)}</b><span class="muted" style="font-size:.86rem">${esc(c.description)}</span>
        <span class="mono muted" style="margin-top:auto">${esc(c.application_id)}</span></a>`).join("") || `<div class="empty">Run <code>make seed</code> to create demo cases.</div>`}
    </div>
  </section>`;
}

// ------------------------------------------------------------------ decide
const PRESETS = [
  ["inflated", "Inflated payslip", "An uploaded salary slip claims far more than the bank statement shows."],
  ["nobank", "No bank-statement consent", "The applicant declines account-aggregator consent."],
  ["noincome", "No income proof", "No payslip, payroll record or ITR was submitted."],
  ["employer", "Employer did not confirm", "HR verification came back negative."],
  ["bureau", "Weak credit history", "Bureau score 615 with two recent late payments."],
  ["home", "Home loan, generous valuer", "The declared property value is well above the independent valuation."],
];

async function decidePage() {
  $app.innerHTML = `
  <h1>Make a decision</h1>
  <p class="muted">Build an applicant and inject the problems real underwriting faces, or decide an application from the synthetic live stream.
  Every decision is written to the audit ledger.</p>
  <div class="tabs" role="tablist">
    <button class="active" data-tab="build">Build an applicant</button>
    <button data-tab="stream">From the live stream</button>
  </div>
  <div id="tab-build">
    <form id="applicant" class="card">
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
      <h3 style="margin-top:1.2rem">Inject real-world problems</h3>
      <div class="toggles">${PRESETS.map(([k, t, d]) => `<label class="toggle"><input type="checkbox" name="p_${k}"><span><b>${t}</b><span class="muted">${d}</span></span></label>`).join("")}</div>
      <div class="row" style="margin-top:1rem"><button class="btn" type="submit">Decide this application →</button><span id="build-msg" class="muted"></span></div>
    </form>
  </div>
  <div id="tab-stream" hidden>
    <div class="card"><div class="row"><h3 style="margin:0">Applications in the synthetic live stream</h3><span class="spacer"></span>
      <select id="stream-product"><option value="">All products</option><option>PERSONAL</option><option>HOME</option></select>
      <button class="btn secondary small" id="stream-more">Next page →</button></div>
      <div id="stream-table" class="table-wrap" style="margin-top:.75rem"></div></div>
  </div>`;
  const tabs = $app.querySelectorAll(".tabs button");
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
      const r = await api("/applicants", { method: "POST", body: spec });
      location.hash = `#/trace/${encodeURIComponent(r.trace_id)}`;
    } catch (err) { idle(btn); form.querySelector("#build-msg").innerHTML = `<span class="err">${esc(err.message)}</span>`; }
  });

  let offset = 0;
  const load = async () => {
    const product = $app.querySelector("#stream-product").value;
    const rows = await api(`/applications?limit=15&offset=${offset}${product ? `&product=${product}` : ""}`);
    $app.querySelector("#stream-table").innerHTML = `<table><thead><tr><th>Application</th><th>Date</th><th>Product</th><th class="num">Amount</th><th class="num">Tenure</th><th></th></tr></thead><tbody>${
      rows.map(r => `<tr><td class="mono">${esc(r.application_id)}</td><td>${esc(r.application_date)}</td><td>${esc(r.product)}</td><td class="num">${inr(r.requested_amount)}</td><td class="num">${r.tenure_months} m</td>
        <td><button class="btn small" data-app="${esc(r.application_id)}">Decide</button></td></tr>`).join("")}</tbody></table>`;
    $app.querySelectorAll("[data-app]").forEach(b => b.addEventListener("click", async () => {
      busy(b, "…");
      try { const r = await api("/decisions", { method: "POST", body: { application_id: b.dataset.app, narrate: false } }); location.hash = `#/trace/${encodeURIComponent(r.trace_id)}`; }
      catch (err) { idle(b); alert(err.message); }
    }));
  };
  $app.querySelector("#stream-more").addEventListener("click", () => { offset += 15; load(); });
  $app.querySelector("#stream-product").addEventListener("change", () => { offset = 0; load(); });
  load();
}

// ------------------------------------------------------------------ decisions list
async function decisionsPage(offset = 0) {
  loading();
  const rows = await api(`/decisions?limit=50&offset=${offset}`);
  $app.innerHTML = `<div class="row"><h1 style="margin:0">Decisions</h1><span class="spacer"></span>
    ${offset ? `<button class="btn secondary small" id="prev">← Newer</button>` : ""}<button class="btn secondary small" id="next">Older →</button></div>
    <p class="muted">Newest first, straight from the audit ledger.</p>
    <div class="card table-wrap"><table><thead><tr><th class="num">#</th><th>Application</th><th>Decided</th><th>Verdict</th><th class="num">Risk</th><th class="num">Confidence</th></tr></thead><tbody>${
      rows.map(r => `<tr class="clickable" data-id="${esc(r.trace_id)}"><td class="num">${r.seq}</td><td class="mono">${esc(r.application_id)}</td><td>${esc(r.decided_at)}</td><td>${verdict(r.verdict)}</td><td class="num">${pct(r.risk)}</td><td class="num">${pct(r.decision_confidence, 0)}</td></tr>`).join("")
    }</tbody></table></div>`;
  $app.querySelectorAll("tr[data-id]").forEach(tr => tr.addEventListener("click", () => { location.hash = `#/trace/${encodeURIComponent(tr.dataset.id)}`; }));
  $app.querySelector("#next")?.addEventListener("click", () => decisionsPage(offset + 50));
  $app.querySelector("#prev")?.addEventListener("click", () => decisionsPage(Math.max(0, offset - 50)));
}

// ------------------------------------------------------------------ trace
async function tracePage(traceId) {
  loading("Loading the decision record…");
  const [t, nar] = await Promise.all([api(`/decisions/${encodeURIComponent(traceId)}`), api(`/decisions/${encodeURIComponent(traceId)}/narrative`)]);
  const d = t.decision, u = t.uncertainty;
  const cfg = CONFIG?.thresholds || { approve_max_risk: 0.12, reject_min_risk: 0.3, min_auto_confidence: 0.85 };
  const out = t.post_decision_outcome;
  const tabs = [
    ["evidence", "1 · Evidence", t.evidence_used.length], ["reasoning", "2 · Reasoning", t.reasoning_path.length],
    ["uncertainty", "3 · Uncertainty"], ["conflicts", "4 · Conflicts & gaps", t.conflicts.length + t.missing_information.length],
    ["policy", "5 · Policy", t.policy_evaluations.filter(p => p.result !== "PASS" && p.result !== "NOT_APPLICABLE").length || null],
    ["decision", "6 · Decision"], ["outcome", "7 · Outcome", out ? "✓" : null],
  ];
  const scaleMax = Math.max(0.4, u.risk_high * 1.15);
  const X = v => `${Math.min(100, (v / scaleMax) * 100)}%`;
  $app.innerHTML = `
  <div class="trace-head card">
    <div>
      <div class="eyebrow">Decision record · <span class="mono">${esc(t.trace_id)}</span></div>
      <div class="row" style="margin:.2rem 0 .6rem">${verdict(d.verdict, true)}
        ${d.verdict !== d.automated_verdict ? `<span class="pill">engine alone: ${esc(VERDICT_LABEL[d.automated_verdict])}</span>` : ""}
        <span class="pill info">${pct(d.decision_confidence, 0)} confident</span></div>
      <dl class="kv">
        <dt>Application</dt><dd class="mono">${esc(t.application_id)} · ${esc(t.product)} · ${inr(t.requested_amount)}</dd>
        <dt>Decided</dt><dd>${esc(t.decided_at)}</dd>
        <dt>Engine</dt><dd class="mono">${esc(t.versions.engine)} · ${esc(t.versions.model)} · policy ${esc(t.versions.policy)}</dd>
      </dl>
    </div>
    <div style="min-width:260px">
      <div class="label muted" style="font-size:.8rem;font-weight:600">P(60+ days past due in 6 months)</div>
      <div style="font-size:1.7rem;font-weight:700">${pct(u.risk)}</div>
      <div class="meter" title="risk band ${pct(u.risk_low)} – ${pct(u.risk_high)}">
        <span style="left:0;width:${X(cfg.approve_max_risk)};background:var(--good-soft)"></span>
        <span style="left:${X(cfg.reject_min_risk)};right:0;background:var(--critical-soft)"></span>
        <span style="left:${X(u.risk_low)};width:calc(${X(u.risk_high)} - ${X(u.risk_low)});background:var(--accent);opacity:.85"></span>
      </div>
      <div class="band-scale"><span>0%</span><span>approve ≤ ${pct(cfg.approve_max_risk, 0)}</span><span>reject ≥ ${pct(cfg.reject_min_risk, 0)}</span></div>
      <div class="muted" style="font-size:.8rem">range ${pct(u.risk_low)} – ${pct(u.risk_high)}</div>
    </div>
  </div>

  <div class="card"><div class="row"><h3 style="margin:0">Plain-English explanation</h3>
    ${nar.grounding.grounded ? `<span class="pill good" title="Every number, rule and source in this text was checked against the decision record">✓ fact-checked · ${nar.grounding.numbers_checked} numbers verified</span>` : `<span class="pill critical">✕ grounding failed</span>`}
    <span class="pill">${esc(nar.method)}</span></div>
    <div class="narrative" style="margin-top:.6rem">${esc(nar.text)}</div></div>

  <div class="tabs" role="tablist">${tabs.map(([k, l, n], i) => `<button class="${i ? "" : "active"}" data-tab="${k}">${l}${n ? `<span class="n">${n}</span>` : ""}</button>`).join("")}</div>
  <div id="stage" class="card"></div>

  <section class="section"><h2>Evidence graph</h2>
    <p class="muted">How each source's facts flow into fields, features, policy rules and the verdict. Red edges show which parts were blamed once the outcome was known. Drag to explore; scroll to zoom.</p>
    <div class="legend">${Object.entries(GRAPH_COLORS).map(([k, c]) => `<span><i style="background:${c}"></i>${k}</span>`).join("")}</div>
    <div id="graph-note" class="muted" style="font-size:.82rem;margin-bottom:.4rem"></div>
    <div id="graph"></div>
    <div id="paths" style="margin-top:1rem"></div>
  </section>

  <section class="section"><h2>What if…?</h2>
    <p class="muted">Re-run this decision with evidence closed, a rule waived or thresholds moved. Hypothetical: nothing here is written to the ledger.</p>
    <form id="whatif" class="card">
      <div class="form-grid">
        <label class="field">Bureau score<input name="bureau_score" type="number" min="300" max="900" placeholder="as recorded"></label>
        <label class="field">Monthly income (₹)<input name="monthly_income" type="number" min="0" step="1000" placeholder="as recorded"></label>
        <label class="field">Employment confirmed<select name="employment_confirmed"><option value="">as recorded</option><option value="true">yes</option><option value="false">no</option></select></label>
        <label class="field">Approve if risk ≤<input name="approve_max_risk" type="number" step="0.01" min="0" max="1" value="${cfg.approve_max_risk}"></label>
        <label class="field">Reject if risk ≥<input name="reject_min_risk" type="number" step="0.01" min="0" max="1" value="${cfg.reject_min_risk}"></label>
        <label class="field">Automation confidence floor<input name="min_auto_confidence" type="number" step="0.01" min="0" max="1" value="${cfg.min_auto_confidence}"></label>
      </div>
      ${(() => { const rules = t.policy_evaluations.filter(p => p.effect !== "NONE"); return rules.length ? `<div style="margin-top:.8rem"><b style="font-size:.85rem">Waive binding rules</b><div class="toggles" style="margin-top:.4rem">${rules.map(p => `<label class="toggle"><input type="checkbox" name="waive" value="${esc(p.rule_id)}"><span><b class="mono">${esc(p.rule_id)}</b><span class="muted">${esc(p.reason)}</span></span></label>`).join("")}</div></div>` : ""; })()}
      <div class="row" style="margin-top:1rem"><button class="btn" type="submit">Run what-if</button></div>
      <div id="whatif-out" style="margin-top:1rem"></div>
    </form>
  </section>`;

  const stage = $app.querySelector("#stage");
  const show = k => { stage.innerHTML = STAGE_RENDER[k](t, cfg); bindOutcome(stage, t); };
  $app.querySelectorAll(".tabs button").forEach(b => b.addEventListener("click", () => {
    $app.querySelectorAll(".tabs button").forEach(x => x.classList.toggle("active", x === b)); show(b.dataset.tab);
  }));
  show("evidence");
  drawGraph(t.trace_id);
  bindWhatIf(t, cfg);
}

const STAGE_RENDER = {
  evidence: t => `<h3>Evidence used</h3><p class="muted">Every fact, where it came from, how fresh it was, how much that source is trusted, and how hard it pushed the risk model (log-odds).</p>
    <div class="table-wrap"><table><thead><tr><th>Field</th><th>Value</th><th>Source / provider</th><th>Observed</th><th class="num">Trust</th><th>Role</th><th class="num">Model push</th></tr></thead><tbody>${
      t.evidence_used.map(e => `<tr><td class="mono">${esc(e.field)}</td><td>${esc(typeof e.value === "number" ? e.value.toLocaleString("en-IN") : e.value)}</td>
        <td>${human(e.source)}<br><span class="mono muted">${esc(e.provider || "")}</span>${e.self_declared ? ` <span class="pill">self-declared</span>` : ""}</td>
        <td>${esc(e.observed_at || "–")}${e.is_stale ? ` <span class="pill warning">stale ${e.freshness_days}d</span>` : e.freshness_days != null ? `<br><span class="muted">${e.freshness_days} days old</span>` : ""}</td>
        <td class="num">${pct(e.source_reliability, 0)}</td>
        <td><span class="pill ${e.resolution_role === "REJECTED" ? "critical" : e.resolution_role === "SUPPORTING" ? "good" : ""}">${human(e.resolution_role)}</span></td>
        <td class="num">${e.model_weight ? (e.model_weight > 0 ? "+" : "") + e.model_weight.toFixed(2) : "–"}</td></tr>`).join("")
    }</tbody></table></div>
    <h3 style="margin-top:1.2rem">Resolved fields</h3><div class="table-wrap"><table><thead><tr><th>Field</th><th>Value used</th><th>Conservative value</th><th>Status</th><th>Why</th></tr></thead><tbody>${
      t.resolved_fields.map(r => `<tr><td class="mono">${esc(r.field)}</td><td>${esc(r.value)}</td><td>${esc(r.conservative_value ?? "–")}</td><td><span class="pill">${human(r.status)}</span></td><td class="muted">${esc(r.rationale)}</td></tr>`).join("")
    }</tbody></table></div>`,

  reasoning: t => `<h3>Reasoning path</h3><ol class="steps">${t.reasoning_path.map(s => `<li><span class="num">${s.step}</span><div><b>${human(s.name)}</b><div>${esc(s.summary)}</div>
      ${s.inputs.length ? `<div class="muted mono" style="font-size:.75rem;margin-top:.2rem">inputs: ${s.inputs.slice(0, 8).map(esc).join(", ")}${s.inputs.length > 8 ? ` +${s.inputs.length - 8} more` : ""}</div>` : ""}</div></li>`).join("")}</ol>
    <h3 style="margin-top:1.2rem">Top model drivers</h3><div class="table-wrap"><table><thead><tr><th>Feature</th><th class="num">Value</th><th class="num">Contribution (log-odds)</th><th>Effect</th></tr></thead><tbody>${
      [...t.model_explanation].sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution)).slice(0, 10).map(c => `<tr><td class="mono">${esc(c.feature)}</td><td class="num">${esc(c.value == null ? "missing" : num(c.value, 3))}</td><td class="num">${c.contribution > 0 ? "+" : ""}${c.contribution.toFixed(3)}</td><td>${c.contribution > 0 ? `<span class="pill serious">raises risk</span>` : `<span class="pill good">lowers risk</span>`}</td></tr>`).join("")
    }</tbody></table></div>`,

  uncertainty: t => { const u = t.uncertainty; return `<h3>Uncertainty</h3>
    <div class="grid g4">
      <div class="tile"><div class="label">Risk (calibrated)</div><div class="value">${pct(u.risk)}</div><div class="sub">band ${pct(u.risk_low)} – ${pct(u.risk_high)}</div></div>
      <div class="tile"><div class="label">Model disagreement</div><div class="value">${num(u.ensemble_std, 4)}</div><div class="sub">std across 5 bootstrap models</div></div>
      <div class="tile"><div class="label">Conformal prediction set</div><div class="value" style="font-size:1.2rem">${esc(u.conformal_set)}</div><div class="sub">${u.conformal_set.includes("|") || u.conformal_set === "AMBIGUOUS" ? "ambiguous: both outcomes plausible" : "single outcome at 80% coverage"}</div></div>
      <div class="tile"><div class="label">Novelty</div><div class="value">${pct(u.novelty_percentile, 0)}</div><div class="sub">percentile vs training applicants</div></div>
    </div>
    <h3 style="margin-top:1.2rem">How confidence was built</h3>
    <p class="muted">Structural confidence = P(outcome matches the engine's call) × evidence-quality penalties${u.learned_adjustment ? ", then corrected by the confidence model learned from past outcomes" : ""}.</p>
    <div class="table-wrap"><table><thead><tr><th>Factor</th><th class="num">Multiplier</th></tr></thead><tbody>
      <tr><td>Probability the outcome matches the automated call</td><td class="num">${num(u.confidence_inputs?.p_outcome_aligned, 3)}</td></tr>
      ${Object.entries(u.penalties).map(([k, v]) => `<tr><td>${human(k.replace(":", ": "))}</td><td class="num">× ${num(v, 3)}</td></tr>`).join("")}
      <tr><td><b>Structural confidence</b></td><td class="num"><b>${pct(u.structural_confidence, 1)}</b></td></tr>
      <tr><td><b>Final decision confidence</b> <span class="muted">(${esc(t.decision.confidence_source)})</span></td><td class="num"><b>${pct(t.decision.decision_confidence, 1)}</b></td></tr>
    </tbody></table></div>
    ${u.learned_adjustment ? `<details class="table-view" open><summary>Learned adjustments</summary><pre class="mono" style="white-space:pre-wrap">${esc(JSON.stringify(u.learned_adjustment, null, 2))}</pre></details>` : ""}`; },

  conflicts: t => `<h3>Conflicting evidence</h3>${t.conflicts.length ? t.conflicts.map(c => `<div class="card" style="box-shadow:none">
      <div class="row"><b class="mono">${esc(c.code)}</b><span class="pill ${SEV_PILL[c.severity] ?? ""}">${esc(c.severity)}</span><span class="pill">${human(c.status)}</span>
      ${c.decision_critical ? `<span class="pill critical">could change the verdict</span>` : c.decision_critical === false ? `<span class="pill">does not change the verdict</span>` : ""}</div>
      <div class="claims">${c.claims.map(cl => `<span class="claim ${cl.provider === c.chosen_provider ? "chosen" : ""}"><b>${esc(cl.provider || "applicant")}</b>: ${esc(typeof cl.value === "number" ? cl.value.toLocaleString("en-IN") : cl.value)} <span class="muted">· trust ${pct(cl.effective_reliability, 0)}</span></span>`).join("")}</div>
      <div class="muted">${esc(c.rationale)}</div></div>`).join("") : `<p class="muted">No sources disagreed on this application.</p>`}
    <h3 style="margin-top:1.2rem">Missing information</h3>${t.missing_information.length ? `<div class="table-wrap"><table><thead><tr><th>Source</th><th>Why missing</th><th>Severity</th><th>Could it flip the verdict?</th><th>Next step</th></tr></thead><tbody>${
      t.missing_information.map(m => `<tr><td>${human(m.source)}</td><td>${human(m.reason)}</td><td><span class="pill ${SEV_PILL[m.severity] ?? ""}">${esc(m.severity)}</span></td>
      <td>${m.could_flip_decision ? `<span class="pill critical">yes</span>` : m.could_flip_decision === false ? `<span class="pill good">no</span>` : "–"}<div class="muted" style="font-size:.8rem">${esc(m.flip_detail || "")}</div></td><td>${esc(m.request_action)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">Nothing required was missing.</p>`}`,

  policy: t => `<h3>Policy constraints</h3><p class="muted">Credit policy ${esc(t.versions.policy)}. Rules are data (YAML), evaluated in order of precedence: reject › insufficient evidence › escalate › condition.</p>
    <div class="table-wrap"><table><thead><tr><th>Rule</th><th>Result</th><th>Effect</th><th class="num">Observed</th><th class="num">Threshold</th><th>Reason</th></tr></thead><tbody>${
      t.policy_evaluations.map(p => `<tr><td><b class="mono">${esc(p.rule_id)}</b><div class="muted" style="font-size:.8rem">${esc(p.description)}</div></td>
        <td>${resultPill(p.result)}${p.fragile ? ` <span class="pill warning" title="passes on the value used but fails on the conservative value">narrow pass</span>` : ""}</td>
        <td>${p.effect === "NONE" ? `<span class="muted">none</span>` : `<span class="pill ${p.effect === "REJECT" ? "critical" : "warning"}">${human(p.effect)}</span>`}</td>
        <td class="num">${esc(p.observed ?? "–")}</td><td class="num">${esc(p.threshold ?? "–")}</td><td>${esc(p.reason)}</td></tr>`).join("")
    }</tbody></table></div>`,

  decision: t => { const d = t.decision; return `<h3>Decision</h3>
    <div class="row">${verdict(d.verdict, true)}<span class="pill info">confidence ${pct(d.decision_confidence, 1)}</span>${d.counter_offer_amount ? `<span class="pill good">counter-offer ${inr(d.counter_offer_amount)}</span>` : ""}</div>
    <dl class="kv" style="margin-top:1rem">
      <dt>Engine's own call</dt><dd>${esc(VERDICT_LABEL[d.automated_verdict])}</dd>
      <dt>Rationale</dt><dd>${d.rationale.map(r => `<div>• ${esc(r)}</div>`).join("")}</dd>
      ${d.escalation_reason ? `<dt>Why referred</dt><dd>${esc(d.escalation_reason)}</dd>` : ""}
      ${d.conditions.length ? `<dt>Conditions</dt><dd>${d.conditions.map(c => `<div>• ${esc(c)}</div>`).join("")}</dd>` : ""}
      ${d.required_actions.length ? `<dt>Required actions</dt><dd>${d.required_actions.map(c => `<div>• ${esc(c)}</div>`).join("")}</dd>` : ""}
      <dt>Confidence model</dt><dd class="mono">${esc(d.confidence_source)}</dd>
    </dl>
    <p class="muted" style="margin-top:.8rem;font-size:.84rem">Decision confidence is the probability this call turns out right. For a decline it is the chance the applicant would really have gone bad, so a low value on a policy decline flags a rule that may be too strict.</p>
    <h3 style="margin-top:1rem">Versions (reproducibility)</h3><dl class="kv">${Object.entries(t.versions).map(([k, v]) => `<dt>${human(k)}</dt><dd class="mono">${esc(v)}</dd>`).join("")}</dl>`; },

  outcome: t => {
    const o = t.post_decision_outcome;
    if (!o) {
      const isWeb = t.application_id.startsWith("WEB-");
      return `<h3>Post-decision outcome</h3><p class="muted">No outcome has been observed for this decision yet.</p>
      ${isWeb ? `<p>This applicant was built on the website, so there is no hidden truth to observe. Report what happened:</p>
        <div class="row"><button class="btn secondary" data-outcome="false">Borrower repaid</button><button class="btn secondary" data-outcome="true">Borrower went 60+ days past due</button></div>`
      : `<p>In the synthetic world the true outcome exists but is hidden from the engine. Observe it as the lender would (repayment, bureau shadow-tracking, or a human reviewer's result):</p>
        <button class="btn" data-outcome="sim">Observe the outcome</button>`}<div id="outcome-msg"></div>`;
    }
    const c = o.comparison || {}, a = o.attribution;
    return `<h3>Post-decision outcome</h3>
      <div class="row"><span class="pill ${c.automated_correct === false ? "critical" : c.automated_correct ? "good" : ""}">${human(c.outcome_class)}</span>
      <span class="pill">${human(o.label)}</span><span class="pill">final call by ${human(o.final_decision_by)}</span>${c.overconfident ? `<span class="pill critical">overconfident error</span>` : ""}</div>
      <dl class="kv" style="margin-top:.8rem"><dt>Observed</dt><dd>${esc(o.observed_at)} via ${human(o.observation)}</dd>
        <dt>Engine's call was</dt><dd>${c.automated_correct == null ? "not judgeable (outcome unobservable)" : c.automated_correct ? "right" : "<b>wrong</b>"}</dd>
        <dt>Predicted risk</dt><dd>${pct(c.predicted_risk)} · actual ${o.bad_6m == null ? "unknown" : o.bad_6m ? "went bad" : "repaid"}</dd>
        ${o.investigated ? `<dt>Investigation</dt><dd>${o.findings ? "file re-verified (early-default review / QC audit)" : "–"}</dd>` : ""}</dl>
      ${a ? `<h3 style="margin-top:1.2rem">Error attribution: why was it wrong?</h3>
        <p class="muted">Counterfactual replay: the engine re-ran the decision with one ingredient fixed at a time. Ingredients whose fix makes the decision right share the blame.</p>
        <div class="table-wrap"><table><thead><tr><th>Cause</th><th>Blamed node</th><th>Detail</th><th>Counterfactual verdict</th><th class="num">Share</th></tr></thead><tbody>${
          a.blame.map(b => `<tr><td><span class="pill critical">${human(b.cause)}</span></td><td class="mono">${esc(b.node)}</td><td>${esc(b.detail)}</td><td>${verdict(b.counterfactual_verdict)}</td><td class="num">${pct(b.share, 0)}</td></tr>`).join("")
        }</tbody></table></div>
        ${a.provider_audit?.length ? `<h3 style="margin-top:1.2rem">Source audit (feeds learned trust)</h3><div class="table-wrap"><table><thead><tr><th>Provider</th><th>Field</th><th class="num">Claimed</th><th class="num">Verified</th><th>Correct?</th></tr></thead><tbody>${
          a.provider_audit.map(p => `<tr><td class="mono">${esc(p.provider)}</td><td class="mono">${esc(p.field)}</td><td class="num">${esc(typeof p.claimed === "number" ? p.claimed.toLocaleString("en-IN") : p.claimed)}</td><td class="num">${esc(typeof p.true === "number" ? p.true.toLocaleString("en-IN") : p.true)}</td><td>${p.correct ? `<span class="pill good">yes</span>` : `<span class="pill critical">no</span>`}</td></tr>`).join("")}</tbody></table></div>` : ""}`
      : c.automated_correct === false ? `<p class="muted">Attribution not available for this case.</p>` : ""}`;
  },
};

function bindOutcome(stage, t) {
  stage.querySelectorAll("[data-outcome]").forEach(b => b.addEventListener("click", async () => {
    busy(b, "Observing…");
    const v = b.dataset.outcome;
    try {
      await api("/outcomes", { method: "POST", body: v === "sim" ? { trace_id: t.trace_id } : { trace_id: t.trace_id, bad_6m: v === "true" } });
      await tracePage(t.trace_id);
      $app.querySelector('.tabs button[data-tab="outcome"]').click();
      refreshChainPill();
    } catch (e) { idle(b); stage.querySelector("#outcome-msg").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  }));
}

function bindWhatIf(t, cfg) {
  const form = $app.querySelector("#whatif");
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const fd = new FormData(form);
    const overrides = {};
    if (fd.get("bureau_score")) overrides.bureau_score = +fd.get("bureau_score");
    if (fd.get("monthly_income")) overrides.monthly_income = +fd.get("monthly_income");
    if (fd.get("employment_confirmed")) overrides.employment_confirmed = fd.get("employment_confirmed") === "true";
    const config = {};
    for (const k of ["approve_max_risk", "reject_min_risk", "min_auto_confidence"]) if (+fd.get(k) !== cfg[k]) config[k] = +fd.get(k);
    const btn = form.querySelector("button");
    busy(btn, "Running…");
    try {
      const r = await api(`/decisions/${encodeURIComponent(t.trace_id)}/what-if`, { method: "POST", body: { overrides, waivers: fd.getAll("waive"), config } });
      const w = r.what_if;
      form.querySelector("#whatif-out").innerHTML = `<div class="notice ${r.verdict_changed ? "warn" : ""}">
        <div class="row">${verdict(r.original.verdict)} <span>→</span> ${verdict(w.verdict)} ${r.verdict_changed ? `<b>verdict changes</b>` : `<span class="muted">verdict unchanged</span>`}</div>
        <div style="margin-top:.4rem">risk ${pct(r.original.risk)} → <b>${pct(w.risk)}</b> · confidence ${pct(r.original.decision_confidence, 0)} → <b>${pct(w.decision_confidence, 0)}</b></div>
        <div class="muted" style="margin-top:.3rem">${w.rationale.map(esc).join(" · ")}</div></div>`;
    } catch (err) { form.querySelector("#whatif-out").innerHTML = `<p class="err">${esc(err.message)}</p>`; }
    idle(btn);
  });
}

const GRAPH_COLORS = { Source: "#64748B", Fact: "#38BDF8", Field: "#2563EB", Feature: "#A855F7", Model: "#C8A870",
  Conflict: "#F59E0B", MissingGap: "#94A3B8", PolicyRule: "#22C55E", Decision: "#0F172A", Outcome: "#EF4444" };
const LEVEL = { Source: 0, Fact: 1, Conflict: 2, MissingGap: 2, Field: 3, Feature: 4, PolicyRule: 4, Model: 5, Decision: 6, Outcome: 7 };
const EDGE_COLORS = { CONTRADICTS: "#F59E0B", BLAMED_FOR: "#EF4444", PENALISES: "#F97316", CONSTRAINS: "#22C55E", SCORES: "#A855F7" };

async function drawGraph(traceId, full = false) {
  const box = $app.querySelector("#graph");
  try {
    const { graph: g0, influence_paths } = await api(`/decisions/${encodeURIComponent(traceId)}/graph`);
    // declutter by default: hide rules that passed without effect and features that barely moved the score
    const quiet = n => (n.type === "PolicyRule" && (n.effect === "NONE" || !n.effect) && n.result !== "FAIL" && !n.fragile)
      || (n.type === "Feature" && Math.abs(n.contribution ?? 0) < 0.03);
    const keep = new Set(g0.nodes.filter(n => full || !quiet(n)).map(n => n.id));
    const graph = { nodes: g0.nodes.filter(n => keep.has(n.id)), edges: g0.edges.filter(e => keep.has(e.source) && keep.has(e.target)) };
    const hidden = g0.nodes.length - graph.nodes.length;
    const note = $app.querySelector("#graph-note");
    note.innerHTML = full ? `Showing all ${g0.nodes.length} nodes. <a href="#" id="graph-toggle">Hide minor nodes</a>`
      : `${hidden} minor nodes hidden (rules that passed without effect, features that barely moved the score). <a href="#" id="graph-toggle">Show everything</a>`;
    note.querySelector("#graph-toggle").onclick = ev => { ev.preventDefault(); box.innerHTML = ""; drawGraph(traceId, !full); };
    const dark = document.documentElement.dataset.theme === "dark";
    const blamed = new Set(graph.edges.filter(e => e.type === "BLAMED_FOR").map(e => e.source));
    const nodes = graph.nodes.map(n => {
      let color = GRAPH_COLORS[n.type] || "#94A3B8";
      if (n.type === "Decision" && dark) color = "#F8FAFC";
      if (n.type === "PolicyRule" && n.effect && n.effect !== "NONE") color = n.result === "FAIL" ? "#EF4444" : "#F59E0B";
      if (n.type === "Fact" && n.role === "REJECTED") color = "#F87171";
      return { id: n.id, label: String(n.label || n.id), level: LEVEL[n.type] ?? 3, shape: n.type === "Decision" || n.type === "Outcome" ? "box" : "dot",
        size: n.type === "Decision" ? 24 : n.type === "Source" ? 14 : 10, color: { background: color, border: blamed.has(n.id) ? "#EF4444" : color },
        borderWidth: blamed.has(n.id) ? 4 : 1, font: { color: n.type === "Decision" ? (dark ? "#0F172A" : "#F8FAFC") : (dark ? "#E2E8F0" : "#1F2937"), size: 12, multi: true },
        title: `${n.type}: ${String(n.label || n.id).replace(/\n/g, " ")}` };
    });
    const edges = graph.edges.map(e => ({ from: e.source, to: e.target, arrows: "to", title: e.type,
      color: { color: EDGE_COLORS[e.type] || (dark ? "#4B5563" : "#CBD5E1") }, width: e.type === "BLAMED_FOR" ? 3 : 1,
      dashes: e.type === "CONTRADICTS" || e.type === "MISSING_FOR" }));
    const start = () => new vis.Network(box, { nodes, edges }, {
      layout: { hierarchical: { direction: "LR", sortMethod: "directed", levelSeparation: 190, nodeSpacing: 34 } },
      physics: false, interaction: { hover: true, tooltipDelay: 120 }, edges: { smooth: { type: "cubicBezier", forceDirection: "horizontal" } },
    });
    if (window.vis) start(); else addEventListener("load", start, { once: true });
    $app.querySelector("#paths").innerHTML = influence_paths.length ? `<h3>Strongest influence paths</h3><div class="table-wrap"><table><thead><tr><th>Provider</th><th>Fact</th><th>Feature</th><th class="num">Push on risk (log-odds)</th></tr></thead><tbody>${
      influence_paths.map(p => `<tr><td class="mono">${esc(p.provider)}</td><td class="mono">${esc(p.fact)}</td><td class="mono">${esc(p.feature)}</td><td class="num">${p.contribution > 0 ? "+" : ""}${p.contribution.toFixed(3)}</td></tr>`).join("")}</tbody></table></div>` : "";
  } catch (e) { box.innerHTML = `<div class="empty err">${esc(e.message)}</div>`; }
}

// ------------------------------------------------------------------ learning
async function learningPage() {
  loading();
  const [replay, metrics] = await Promise.all([api("/learning/replay"), api("/learning/metrics")]);
  const s = replay.summary;
  if (!s) { $app.innerHTML = `<div class="empty">No replay results yet. Run <code>make replay</code>.</div>`; return; }
  const shifts = Object.entries(s.regime_shifts).map(([k, v]) => ({ x: v.from_live_month, label: "", title: `${human(k)} begins` }));
  const shiftList = Object.entries(s.regime_shifts).sort((a, b) => a[1].from_live_month - b[1].from_live_month)
    .map(([k, v]) => `<li><b>Month ${v.from_live_month}</b>: ${human(k)}${v.provider ? ` (<span class="mono">${esc(v.provider)}</span>)` : ""}</li>`).join("");
  const cm = replay.cohort_metrics;
  const arms = arm => cm.filter(r => r.arm === arm);
  const series = col => [
    { name: "GlassBox (learning)", label: "Learning", color: css("--series-1"), values: arms("LEARNING").map(r => ({ x: r.month, y: r[col] })) },
    { name: "Static engine", label: "Static", color: css("--series-2"), values: arms("STATIC").map(r => ({ x: r.month, y: r[col] })) },
  ];
  const h = s.headline, afterKey = Object.keys(h).find(k => k.startsWith("after_month_"));
  const rows = [["value_per_1000_apps_lakh", "Net value per 1,000 applications (₹ lakh)", v => v.toFixed(1)],
    ["loss_on_bad_auto_approvals_lakh", "Loss on bad auto-approvals (₹ lakh)", v => v.toFixed(1)],
    ["bad_rate_auto_approved", "Bad rate of auto-approved loans", v => pct(v)], ["auto_approval_rate", "Auto-approval rate", v => pct(v)],
    ["confidence_ece", "Confidence calibration error (ECE)", v => v.toFixed(3)], ["confidence_brier", "Confidence Brier score", v => v.toFixed(3)],
    ["escalation_rate", "Escalation rate", v => pct(v)], ["escalation_precision", "Escalations that caught a mistake", v => pct(v)]];
  const live = metrics.live;
  $app.innerHTML = `
  <h1>Learning from outcomes</h1>
  <p class="muted" style="max-width:60rem">An 18-month replay of the live application stream. Each month every application is decided; outcomes arrive months later
  (repayment, bureau shadow-tracking of declined applicants, human-review results, early-default reviews, a 10% QC audit) and are fed back.
  The <b>static</b> engine is the day-one engine, frozen. <b>GlassBox</b> runs its learning loop. Both see identical applications and outcomes.</p>
  <div class="notice"><b>Hidden regime shifts</b> (dashed lines; the engine is never told): <ul style="margin:.3rem 0 0">${shiftList}</ul></div>

  <div class="grid g2 section">
    <div class="card"><div class="chart-title">Net value per 1,000 applications</div><div class="chart-sub">₹ lakh: margin on good loans − losses on bad ones − human review cost</div><div id="c-value"></div></div>
    <div class="card"><div class="chart-title">Decision-confidence calibration error</div><div class="chart-sub">ECE: lower means stated confidence matches how often it is right</div><div id="c-ece"></div></div>
    <div class="card"><div class="chart-title">Escalations that caught a mistake</div><div class="chart-sub">share of escalated files the engine alone would have got wrong</div><div id="c-esc"></div></div>
    <div class="card"><div class="chart-title">Auto-approval rate</div><div class="chart-sub">share of applications approved without a human</div><div id="c-auto"></div></div>
  </div>

  <section class="section"><h2>Did it discover how reliable each source really is?</h2>
    <p class="muted">Learned trust (solid) against the hidden true reliability (dashed, 2-month rolling) for providers hit by the regime shifts. Final trust error: static ${h.source_trust_mae_final.STATIC.toFixed(3)} vs learning <b>${h.source_trust_mae_final.LEARNING.toFixed(3)}</b>.</p>
    <div class="grid g3" id="trust-grid"></div></section>

  <section class="section grid g2">
    <div class="card"><h3>Why were wrong decisions wrong?</h3><p class="muted" style="font-size:.85rem">Error attribution over the whole replay (blame in decision-equivalents).</p><div id="c-causes"></div></div>
    <div class="card"><h3>Policy changes the self-audit recommends</h3><p class="muted" style="font-size:.85rem">Raised for a human credit committee and never applied automatically.</p>
      ${(s.policy_recommendations || []).map(r => `<div style="padding:.5rem 0;border-bottom:1px solid var(--border)"><div class="row"><b class="mono">${esc(r.rule.replace(/^(rule|config):/, ""))}</b><span class="pill warning">${human(r.cause)}</span><span class="pill">${r.cases} cases</span><span class="pill info">${human(r.status || "PENDING_HUMAN_APPROVAL")}</span></div><div class="muted" style="font-size:.86rem">${esc(r.recommendation)}</div></div>`).join("") || `<p class="muted">None.</p>`}</div>
  </section>

  <section class="section"><h2>Headline numbers</h2><div class="card table-wrap"><table><thead><tr><th>Metric</th><th class="num">Static, all months</th><th class="num">Learning, all months</th><th class="num">Static, ${human(afterKey)}</th><th class="num">Learning, ${human(afterKey)}</th></tr></thead><tbody>${
    rows.map(([k, l, f]) => `<tr><td>${l}</td><td class="num">${f(h.all_months.STATIC[k])}</td><td class="num"><b>${f(h.all_months.LEARNING[k])}</b></td><td class="num">${f(h[afterKey].STATIC[k])}</td><td class="num"><b>${f(h[afterKey].LEARNING[k])}</b></td></tr>`).join("")
  }</tbody></table></div>
  <p class="muted" style="font-size:.85rem;margin-top:.5rem">Trade-off, stated plainly: the learning engine approves more applicants on its own, so it also books more bad loans in absolute terms; the extra good loans more than pay for them.</p></section>

  <section class="section"><div class="row"><h2 style="margin:0">This website's own learning state</h2><span class="spacer"></span><button class="btn" id="learn-now">Run a learning update now</button></div>
    <p class="muted">The engine behind this site has learned from ${live.outcomes_received.toLocaleString("en-IN")} outcomes over ${live.learning_updates} updates. Every update is written to the audit ledger.</p>
    <div id="learn-msg"></div>
    <div class="grid g2">
      <div class="card"><h3>Source trust (Beta posteriors)</h3><div class="table-wrap"><table><thead><tr><th>Provider</th><th class="num">Reliability</th><th class="num">±</th><th class="num">Evidence</th></tr></thead><tbody>${
        Object.entries(live.source_trust).sort((a, b) => a[1].reliability - b[1].reliability).map(([p, v]) => `<tr><td class="mono">${esc(p)}</td><td class="num">${pct(v.reliability, 1)}</td><td class="num">${pct(v.uncertainty, 1)}</td><td class="num">${Math.round(v.n_observations)}</td></tr>`).join("")}</tbody></table></div></div>
      <div class="card"><h3>Learned confidence & segment overlays</h3><dl class="kv"><dt>Confidence model</dt><dd class="mono">${esc(live.confidence_model)}</dd>
        <dt>Engine accuracy (judged outcomes)</dt><dd>${live.automated_accuracy == null ? "–" : pct(live.automated_accuracy)}</dd><dt>Errors attributed</dt><dd>${live.attributions}</dd></dl>
        <div class="table-wrap" style="margin-top:.8rem"><table><thead><tr><th>Segment</th><th class="num">Outcomes</th><th class="num">Predicted</th><th class="num">Observed</th><th class="num">Logit shift</th></tr></thead><tbody>${
          Object.entries(live.segment_overlay).map(([k, v]) => `<tr><td class="mono">${esc(k)}</td><td class="num">${v.n}</td><td class="num">${pct(v.mean_predicted_risk)}</td><td class="num">${pct(v.observed_bad_rate)}</td><td class="num">${v.shift ? (v.shift > 0 ? "+" : "") + v.shift.toFixed(2) : "–"}</td></tr>`).join("")}</tbody></table></div></div>
    </div></section>`;

  const opts = { markers: shifts, xLabel: "live month" };
  lineChart($app.querySelector("#c-value"), { ...opts, series: series("value_per_1000_apps_lakh"), format: v => `₹${v.toFixed(0)}L`, ariaLabel: "net value per 1000 applications by month" });
  lineChart($app.querySelector("#c-ece"), { ...opts, series: series("confidence_ece"), format: v => v.toFixed(2), yMin: 0, ariaLabel: "confidence calibration error by month" });
  lineChart($app.querySelector("#c-esc"), { ...opts, series: series("escalation_precision"), format: v => pct(v, 0), yMin: 0, ariaLabel: "escalation precision by month" });
  lineChart($app.querySelector("#c-auto"), { ...opts, series: series("auto_approval_rate"), format: v => pct(v, 0), yMin: 0, ariaLabel: "auto-approval rate by month" });

  const tp = replay.trust_path_learning, truth = replay.true_reliability;
  const grid = $app.querySelector("#trust-grid");
  for (const p of ["salary_slip_upload", "valuer_east", "bureau_beta"]) {
    const cell = document.createElement("div");
    cell.className = "card";
    cell.innerHTML = `<div class="chart-title mono">${p}</div><div></div>`;
    grid.appendChild(cell);
    const tv = truth.map(r => ({ x: r.month, y: r[p] }));
    const rolled = tv.map((r, i) => ({ x: r.x, y: i ? (r.y + tv[i - 1].y) / 2 : r.y }));
    lineChart(cell.lastElementChild, { markers: shifts, xLabel: "live month", height: 190, yMax: 1, format: v => pct(v, 0),
      series: [{ name: "Learned trust", label: "learned", color: css("--series-1"), values: tp.map(r => ({ x: r.month, y: r[p] })) },
               { name: "Hidden truth", label: "truth", color: css("--series-1"), dashed: true, values: rolled }],
      ariaLabel: `${p} learned trust vs hidden truth` });
  }
  const causes = Object.entries(s.attribution_causes_learning_arm).sort((a, b) => b[1] - a[1]);
  const total = causes.reduce((a, [, v]) => a + v, 0);
  barChart($app.querySelector("#c-causes"), { items: causes.map(([k, v]) => ({ label: human(k), value: v, note: `${pct(v / total, 0)} of all blame` })), format: v => v.toFixed(0), ariaLabel: "error attribution by cause" });

  $app.querySelector("#learn-now").addEventListener("click", async e => {
    busy(e.target, "Learning…");
    try {
      const r = await api("/learning/update", { method: "POST", body: {} });
      if (!r.update_id) { idle(e.target); $app.querySelector("#learn-msg").innerHTML = `<div class="notice warn">Skipped: ${esc(r.skipped)}. Observe some outcomes on decision pages first.</div>`; return; }
      await learningPage();
      $app.querySelector("#learn-msg").innerHTML = `<div class="notice ok">Learning update <b>${esc(r.update_id)}</b> recorded in the ledger · ${Object.keys(r.trust_changes || {}).length} providers re-scored · confidence model <span class="mono">${esc(r.confidence_model?.version || "unchanged")}</span></div>`;
      refreshChainPill();
    } catch (err) { idle(e.target); alert(err.message); }
  });
}

// ------------------------------------------------------------------ audit
async function auditPage() {
  loading();
  const [v, entries, stats] = await Promise.all([api("/audit/verify"), api("/audit/entries?limit=25"), api("/stats")]);
  $app.innerHTML = `
  <h1>Tamper-evident audit trail</h1>
  <p class="muted" style="max-width:60rem">Every decision, outcome and learning update is appended to a SQLite ledger. Each entry stores
  <code>hash = SHA-256(previous hash + canonical JSON of the entry)</code>, so changing any past decision, even by one character, breaks every hash after it.
  Outcomes are linked records, never overwrites.</p>
  <div class="grid g3">
    <div class="tile"><div class="label">Chain status</div><div class="value" style="color:${v.valid ? "var(--good-ink)" : "var(--critical-ink)"}">${v.valid ? "✓ Valid" : "✕ Broken"}</div><div class="sub">${v.entries.toLocaleString("en-IN")} entries checked</div></div>
    <div class="tile"><div class="label">Entries</div><div class="value">${(stats.traces + stats.outcomes + stats.learning_updates).toLocaleString("en-IN")}</div><div class="sub">${stats.traces} decisions · ${stats.outcomes} outcomes · ${stats.learning_updates} learning updates</div></div>
    <div class="tile"><div class="label">Chain head</div><div class="value hash" style="font-size:.85rem;word-break:break-all">${esc(v.head || "–")}</div><div class="sub">publish this to anchor the whole history</div></div>
  </div>
  <div class="card section"><div class="row"><h3 style="margin:0">Try to tamper with it</h3><span class="spacer"></span><button class="btn" id="tamper">Tamper with a copy</button><button class="btn secondary" id="reverify">Re-verify the real ledger</button></div>
    <p class="muted">Copies the ledger into memory, silently flips one past decision's verdict, then runs verification on the copy. The real ledger is never touched.</p><div id="tamper-out"></div></div>
  <div class="card section"><h3>Most recent entries</h3><div class="table-wrap"><table><thead><tr><th class="num">#</th><th>Type</th><th>Reference</th><th>Recorded</th><th>Previous hash</th><th>Hash</th></tr></thead><tbody>${
    entries.slice().reverse().map(e => `<tr${e.entry_type === "TRACE" ? ` class="clickable" data-id="${esc(e.ref_id)}"` : ""}><td class="num">${e.seq}</td><td><span class="pill ${e.entry_type === "TRACE" ? "info" : e.entry_type === "OUTCOME" ? "good" : "warning"}">${esc(e.entry_type)}</span></td><td class="mono">${esc(e.ref_id)}</td><td>${esc(e.recorded_at)}</td><td class="hash">${esc(e.prev_hash.slice(0, 16))}…</td><td class="hash">${esc(e.hash.slice(0, 16))}…</td></tr>`).join("")
  }</tbody></table></div></div>`;
  $app.querySelectorAll("tr[data-id]").forEach(tr => tr.addEventListener("click", () => { location.hash = `#/trace/${encodeURIComponent(tr.dataset.id)}`; }));
  $app.querySelector("#tamper").addEventListener("click", async e => {
    busy(e.target, "Tampering…");
    try {
      const r = await api("/audit/tamper-demo", { method: "POST" });
      const c = r.verification_of_tampered_copy;
      $app.querySelector("#tamper-out").innerHTML = `<div class="notice bad"><b>Tampered copy:</b> entry #${r.tampered_seq} (<span class="mono">${esc(r.trace_id)}</span>) changed from ${verdict(r.changed.verdict[0])} to ${verdict(r.changed.verdict[1])}.<br>
        Verification: <b>${c.valid ? "valid (unexpected!)" : `BROKEN at entry #${c.broken_at_seq}: ${esc(c.reason)}`}</b></div>
        <div class="notice ok" style="margin-top:.5rem"><b>Real ledger:</b> ${r.real_ledger.valid ? `✓ still valid, ${r.real_ledger.entries.toLocaleString("en-IN")} entries` : "✕ broken"}</div>`;
    } catch (err) { $app.querySelector("#tamper-out").innerHTML = `<p class="err">${esc(err.message)}</p>`; }
    idle(e.target);
  });
  $app.querySelector("#reverify").addEventListener("click", async e => {
    busy(e.target, "Verifying…");
    const r = await api("/audit/verify");
    $app.querySelector("#tamper-out").innerHTML = `<div class="notice ${r.valid ? "ok" : "bad"}">${r.valid ? `✓ Real ledger valid: all ${r.entries.toLocaleString("en-IN")} entries re-hashed and linked. Head <span class="hash">${esc(r.head)}</span>` : `✕ Broken at #${r.broken_at_seq}: ${esc(r.reason)}`}</div>`;
    idle(e.target);
    refreshChainPill();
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
    ["POST", "/outcomes", "Feed back what happened: compares predicted vs actual, attributes errors, queues learning."],
    ["POST", "/learning/update", "Run a learning cycle: source trust, segment overlay, confidence model, policy recommendations."],
    ["GET", "/learning/metrics", "Live learning state plus the replay headline."],
    ["GET", "/audit/verify", "Re-hash the entire ledger and check every link."],
    ["GET", "/audit/entries", "Recent ledger entries (?entry_type=TRACE|OUTCOME|LEARNING)."],
  ];
  $app.innerHTML = `<h1>API</h1><p class="muted">Everything on this site is a thin client over a public JSON API. Interactive docs: <a href="${API}/docs">${esc(API || "")}/docs</a>.</p>
    <div class="card table-wrap"><table><thead><tr><th>Method</th><th>Path</th><th>What it does</th></tr></thead><tbody>${
      eps.map(([m, p, d]) => `<tr><td><span class="pill ${m === "GET" ? "info" : "good"}">${m}</span></td><td class="mono">${esc(p)}</td><td>${esc(d)}</td></tr>`).join("")}</tbody></table></div>
    <div class="card"><h3>Try it</h3><pre class="mono narrative">curl -s -X POST ${esc(API || location.origin)}/applicants \\
  -H 'Content-Type: application/json' \\
  -d '{"declared_monthly_income": 90000, "income_proof_provider": "salary_slip_upload",
       "verified_monthly_income": 150000, "bank_inflow": 65000}' | jq '.verdict, .narrative.text'</pre></div>`;
}

// ------------------------------------------------------------------ boot
// Free hosting puts the engine to sleep when idle; wake it with a friendly screen instead of errors.
async function waitForEngine() {
  const started = Date.now();
  for (let attempt = 0; ; attempt++) {
    try {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 8000);
      const res = await fetch(`${API}/health`, { signal: ctl.signal });
      clearTimeout(timer);
      if (res.ok) return await res.json();
    } catch { /* still asleep */ }
    const secs = Math.round((Date.now() - started) / 1000);
    if (secs > 150) throw new Error("The decision engine did not wake up. Please refresh in a minute.");
    $app.innerHTML = `<div class="loading"><h2>Waking up the decision engine…</h2>
      <p>The demo runs on free hosting, which sleeps when nobody is using it. This takes up to a minute.</p>
      <p class="muted">${secs}s</p></div>`;
    await new Promise(r => setTimeout(r, 3000));
  }
}

(async () => {
  document.getElementById("docs-link").href = `${API}/docs`;
  try { CONFIG = await waitForEngine(); } catch (e) { fail(e); return; }
  refreshChainPill();
  route();
})();

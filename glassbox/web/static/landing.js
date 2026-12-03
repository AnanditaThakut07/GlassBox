// The landing page's live parts. Everything here reads the real API; when a call fails the
// written fallback stays on the page, so the landing never shows an empty box.
import { lineChart, showTip, hideTip } from "./charts.js";
import { createField } from "./field.js";
import * as L from "./labels.js";

const API = (window.GLASSBOX_API || "").replace(/\/$/, "");
const $ = s => document.querySelector(s);
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

async function api(path, opts = {}) {
  const res = await fetch(API + path, {
    headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw new Error(data?.detail ? String(data.detail) : res.statusText);
  return data;
}
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (v, d = 1) => v == null || Number.isNaN(v) ? "–" : `${(v * 100).toFixed(d)}%`;
const inr = v => v == null ? "–" : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
const int = v => Number(v ?? 0).toLocaleString("en-IN");
const short = k => L.provider(k).replace(/\s*\(.*?\)/g, "");
const VERDICT = {
  APPROVE: ["Approved", "#5fd47a"], CONDITIONAL_APPROVE: ["Approved with conditions", "#a7d98a"], REJECT: ["Declined", "#eb6263"],
  ESCALATE_TO_HUMAN: ["Referred to a human", "#e9b44c"], INSUFFICIENT_EVIDENCE: ["Waiting for documents", "#8f8f8f"],
};
const OUTCOME_TEXT = {
  CORRECT_APPROVE: "approved and repaid", CORRECT_REJECT: "declined, and would have gone bad",
  FALSE_APPROVE: "approved, then went bad", FALSE_REJECT: "declined, but would have repaid",
  ESCALATION_CONFIRMED: "referred, and the human agreed", ESCALATION_SAVED: "referred, and the human caught a mistake",
  ESCALATION_RECOVERED: "referred, and the human recovered a good loan", HUMAN_MISS: "referred, but the human got it wrong",
  UNOBSERVED: "outcome not observable",
};
const docs = $("#docs-link"); if (docs) docs.href = `${API}/docs`;

// ------------------------------------------------------------------ hero: a real record in the window
async function hero(cases) {
  const story = cases.find(c => c.key === "source_error") || cases.find(c => c.key === "conflict_escalation") || cases[0];
  if (!story) return;
  const t = await api(`/decisions/${encodeURIComponent(story.trace_id)}`);
  const set = (id, text) => { const el = document.getElementById(id); if (el && text) el.textContent = text; };
  const ev = t.evidence_used || [], u = t.uncertainty || {}, d = t.decision || {};
  set("w-app", t.application_id);
  const amt = ev.find(e => e.field === "requested_amount")?.value;
  const prod = ev.find(e => e.field === "product")?.value;
  set("w-prod", `${prod === "HOME" ? "Home loan" : "Personal loan"}${amt ? ` · ${inr(amt)}` : ""}`);
  const sources = new Set(ev.map(e => e.provider || e.source));
  set("w-l1", `${ev.length} facts from ${sources.size} sources${ev.some(e => e.is_stale) ? `, ${ev.filter(e => e.is_stale).length} stale` : ""}`);
  const c = (t.conflicts || [])[0];
  if (c) {
    const claims = c.claims.slice(0, 2).map(cl => `${short(cl.provider || "application_form").toLowerCase()} ${typeof cl.value === "number" ? inr(cl.value) : cl.value}`);
    set("w-l2", `${L.field(c.field)}: ${claims.join(", ")}`);
    const chosen = c.claims.find(cl => cl.provider === c.chosen_provider), other = c.claims.find(cl => cl.provider !== c.chosen_provider);
    if (chosen && other) set("w-l3", `${short(chosen.provider)} trusted ${chosen.effective_reliability.toFixed(2)} over ${short(other.provider || "application_form").toLowerCase()} at ${other.effective_reliability.toFixed(2)}`);
  }
  set("w-l4", `${pct(u.risk)} chance of default, range ${pct(u.risk_low)} to ${pct(u.risk_high)}`);
  const failRule = (t.policy_evaluations || []).find(p => p.result === "FAIL");
  if (failRule) set("w-l5", `${failRule.description.replace(/\.$/, "")}: fails`);
  else set("w-l5", `${(t.policy_evaluations || []).length} credit rules checked, none broken`);
  const [label, col] = VERDICT[d.verdict] || [d.verdict, "#8f8f8f"];
  set("w-verdict", label); $("#w-dot")?.style.setProperty("background", col);
  set("w-conf", `${pct(d.decision_confidence, 0)} confident`);
  if (t.hash) set("w-hash", `${t.hash.slice(0, 12)}…`);
  // the side list: real trust per source
  const trust = new Map();
  ev.forEach(e => { const k = e.provider || e.source; if (k && !trust.has(k)) trust.set(k, e.source_reliability); });
  const rows = [...trust.entries()].slice(0, 7);
  if (rows.length >= 4) {
    const bad = c && c.claims.find(cl => cl.provider !== c.chosen_provider)?.provider;
    $("#w-sources").innerHTML = rows.map(([k, r]) => `<li class="${k === c?.chosen_provider ? "is-hit" : k === bad ? "is-bad" : ""}"><span>${esc(short(k))}</span><i style="--w:${Math.round((r || 0) * 100)}%"></i></li>`).join("");
  }
}

// ------------------------------------------------------------------ the ledger field
async function ledger(stats) {
  const box = $("#field");
  try {
    const field = await api("/decisions/field");
    $("#field-wait")?.remove();
    const f = createField(box, field, {
      thresholds: window.__gbConfig?.thresholds, reduced: reduced(),
      onHover: (p, e) => p ? showTip(`<div class="t-v"><i style="background:${(VERDICT[p.verdict] || [])[1] || "#8f8f8f"}"></i>${esc((VERDICT[p.verdict] || [p.verdict])[0])}</div>
        <div class="t-row"><span>risk</span><b>${pct(p.risk)}</b></div><div class="t-row"><span>confidence</span><b>${pct(p.conf, 0)}</b></div>
        <div class="t-dim">${esc(p.outcome ? OUTCOME_TEXT[p.outcome] || p.outcome : "awaiting outcome")}${p.cause ? ` · blamed on ${esc(L.cause(p.cause))}` : ""}</div>
        <div class="t-dim t-mono">${esc(p.id)} · click to open</div>`, e) : hideTip(),
      onPick: p => { location.href = `console.html#/trace/${encodeURIComponent(p.id)}`; },
    });
    $("#ledger-counts").textContent = `${int(f.counts.total)} decisions: ${int(f.counts.right)} proved right, ${int(f.counts.wrong)} proved wrong, the rest still wait for an outcome.`;
  } catch {
    box.classList.add("is-off");
    $("#field-wait").textContent = "The ledger could not be loaded. Open the console to retry.";
  }
  if (stats?.traces) $("#pill-fact").textContent = `${int(stats.traces)} decisions sealed`;
}

// ------------------------------------------------------------------ stress test (dry run)
const PERSONAS = [
  { k: "priya", name: "Priya", role: "Salaried", s: { product: "PERSONAL", emp: "SALARIED", income: 110000, amount: 600000, emi: 9000, score: 772 } },
  { k: "arjun", name: "Arjun", role: "Gig income", s: { product: "PERSONAL", emp: "GIG", income: 38000, amount: 150000, emi: 4000, score: 688 } },
  { k: "meera", name: "Meera", role: "Home loan", s: { product: "HOME", emp: "SELF_EMPLOYED", income: 160000, amount: 4500000, emi: 12000, score: 745 } },
];
const TRICKS = [
  { k: "payslip", t: "Inflated payslip", d: "Bank credits show 40% less than the slip", x: ["noincome"] },
  { k: "hidden", t: "Undisclosed EMI", d: "A loan left off the form" },
  { k: "fakejob", t: "Unverifiable employer", d: "Employer check returns negative" },
  { k: "nobank", t: "Bank consent withheld", d: "No cash-flow data" },
  { k: "noincome", t: "No income proof", d: "No payslip or tax return", x: ["payslip"] },
  { k: "identity", t: "KYC mismatch", d: "Identity fails verification" },
];
function spec(st) {
  const home = st.product === "HOME";
  const s = { product: st.product, employment_type: st.emp, declared_monthly_income: st.income, existing_emi: st.emi,
    bureau_score: st.score, dpd_events_12m: st.score < 650 ? 2 : 0, requested_amount: st.amount,
    tenure_months: home ? 240 : 36, interest_rate: home ? 9 : 13, age: 34 };
  const on = k => st.tricks.has(k);
  if (on("payslip")) Object.assign(s, { income_proof_provider: "salary_slip_upload", verified_monthly_income: st.income, bank_inflow: Math.round(st.income * 0.6), true_monthly_income: Math.round(st.income * 0.6) });
  if (on("noincome")) s.income_proof_provider = null;
  if (on("hidden")) s.hidden_emi = Math.round(st.income * 0.25 / 500) * 500;
  if (on("nobank")) s.bank_statement = false;
  if (on("fakejob")) s.employer_confirmed = false;
  if (on("identity")) s.kyc_verified = false;
  if (home) { const declared = Math.round(st.amount / 0.72 / 1000) * 1000; Object.assign(s, { declared_property_value: declared, valuer: "valuer_north", valuation_amount: declared }); }
  return s;
}
function stress() {
  const st = { ...PERSONAS[0].s, persona: "priya", tricks: new Set(["payslip"]) };
  const pBox = $("#st-persona"), tBox = $("#st-tricks");
  pBox.innerHTML = PERSONAS.map(p => `<button type="button" data-p="${p.k}"><b>${p.name}</b><span>${p.role}</span></button>`).join("");
  tBox.innerHTML = TRICKS.map(x => `<button type="button" class="gb-trick" data-k="${x.k}" aria-pressed="false"><span class="gb-sw" aria-hidden="true"><i></i></span><span><b>${x.t}</b><span>${x.d}</span></span></button>`).join("");
  const sync = () => {
    pBox.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.p === st.persona)));
    tBox.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(st.tricks.has(b.dataset.k))));
  };
  let seq = 0, timer = 0;
  const out = $("#st-out");
  async function run() {
    const my = ++seq;
    out.classList.add("is-busy"); $("#st-state").textContent = "deciding…";
    try {
      const r = await api("/applicants/preview", { method: "POST", body: spec(st) });
      if (my !== seq) return;
      paint(r.trace);
      $("#st-state").textContent = "dry run";
    } catch {
      if (my !== seq) return;
      $("#st-state").textContent = "offline";
      $("#st-v").textContent = "The engine is waking up";
      $("#st-noticed").innerHTML = `<li class="warn"><i></i>Free hosting sleeps when idle. Try again in a minute, or open the full stress test in the console.</li>`;
    } finally { if (my === seq) out.classList.remove("is-busy"); }
  }
  function paint(t) {
    const d = t.decision, u = t.uncertainty;
    const [label, col] = VERDICT[d.verdict] || [d.verdict, "#8f8f8f"];
    const v = $("#st-v");
    if (v.textContent !== label) {
      v.textContent = label; v.style.setProperty("--v", col);
      if (!reduced()) v.animate([{ opacity: 0, transform: "translateY(10px)" }, { opacity: 1, transform: "none" }], { duration: 420, easing: "cubic-bezier(.16,1,.3,1)" });
    }
    $("#st-risk").textContent = pct(u.risk);
    $("#st-conf").textContent = pct(d.decision_confidence, 0);
    $("#st-cf").textContent = String(t.conflicts.length);
    const notes = [];
    t.conflicts.forEach(c => { const n = L.conflictName(c.code, c.field); notes.push(["warn", n.charAt(0).toUpperCase() + n.slice(1)]); });
    t.missing_information.forEach(m => notes.push([m.could_flip_decision ? "bad" : "warn", `Missing ${L.source(m.source)}${m.could_flip_decision ? ", and it could change the verdict" : ""}`]));
    t.policy_evaluations.filter(p => p.result === "FAIL").forEach(p => notes.push(["bad", `Rule broken: ${p.description.replace(/\.$/, "")}`]));
    if (!notes.length) notes.push(["ok", "All sources agree and every rule passes"]);
    $("#st-noticed").innerHTML = notes.slice(0, 4).map(([k, s]) => `<li class="${k}"><i></i>${esc(s)}</li>`).join("");
  }
  const decide = () => { sync(); clearTimeout(timer); timer = setTimeout(run, 160); };
  pBox.addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    const p = PERSONAS.find(x => x.k === b.dataset.p); Object.assign(st, p.s, { persona: p.k }); decide();
  });
  tBox.addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    const x = TRICKS.find(z => z.k === b.dataset.k);
    if (st.tricks.has(x.k)) st.tricks.delete(x.k); else { st.tricks.add(x.k); (x.x || []).forEach(o => st.tricks.delete(o)); }
    decide();
  });
  sync();
  // decide once the section comes near, not on load
  new IntersectionObserver((es, io) => { if (es.some(e => e.isIntersecting)) { io.disconnect(); run(); } }, { rootMargin: "300px" }).observe($("#stress"));
}

// ------------------------------------------------------------------ learning vs frozen
async function learning() {
  const replay = await api("/learning/replay");
  const h = replay.summary?.headline;
  const key = h && Object.keys(h).find(k => k.startsWith("after_month_"));
  if (!key) return;
  const after = h[key];
  const figs = arm => ({
    loss: `₹${after[arm].loss_on_bad_auto_approvals_lakh.toFixed(1)}L`,
    ece: after[arm].confidence_ece.toFixed(3),
    mae: h.source_trust_mae_final[arm].toFixed(3),
    prec: pct(after[arm].escalation_precision),
  });
  const show = arm => {
    const f = figs(arm);
    document.querySelectorAll("#lr-figs b").forEach(b => { b.textContent = f[b.dataset.f]; });
    document.querySelectorAll(".gb-toggle button").forEach(b => b.setAttribute("aria-selected", String(b.dataset.arm === arm)));
    $("#lr-figs").dataset.arm = arm;
  };
  document.querySelectorAll(".gb-toggle button").forEach(b => b.addEventListener("click", () => show(b.dataset.arm)));
  show("LEARNING");
  const cm = replay.cohort_metrics;
  const markers = Object.entries(replay.summary?.regime_shifts || {}).map(([k, v]) => ({ x: v.from_live_month, label: "", title: `${String(k).replace(/_/g, " ")} begins` }));
  lineChart($("#lr-chart"), {
    markers, xLabel: "live month", height: 240, format: v => `₹${v.toFixed(0)}L`, ariaLabel: "net value per 1,000 applications by month, learning against frozen engine",
    series: [
      { name: "Learning engine", label: "learning", color: "#c7a98f", values: cm.filter(r => r.arm === "LEARNING").map(r => ({ x: r.month, y: r.value_per_1000_apps_lakh })) },
      { name: "Frozen engine", label: "frozen", color: "#6f6f6f", dashed: true, values: cm.filter(r => r.arm === "STATIC").map(r => ({ x: r.month, y: r.value_per_1000_apps_lakh })) },
    ],
  });
}

// ------------------------------------------------------------------ the hash chain
async function chain() {
  const box = $("#chain"), btn = $("#tamper"), out = $("#tamper-out");
  const [all, v] = await Promise.all([api("/audit/entries?limit=40"), api("/audit/verify").catch(() => null)]);
  // show seven entries with a decision near the top, so flipping it breaks the links under it
  let at = all.length - 7;
  for (let i = all.length - 7; i >= 0; i--) if (all[i]?.entry_type === "TRACE") { at = Math.max(0, i - 1); break; }
  const entries = all.slice(Math.max(0, at), Math.max(0, at) + 7);
  const kind = e => e.entry_type === "TRACE" ? "Decision" : e.entry_type === "OUTCOME" ? "Outcome" : "Learning";
  const draw = () => {
    box.innerHTML = entries.map((e, i) => `${i ? `<span class="gb-link" aria-hidden="true"></span>` : ""}<div class="gb-block" data-i="${i}">
      <span class="gb-k">#${int(e.seq)} · ${kind(e)}</span><code>${esc(e.hash.slice(0, 32))}</code></div>`).join("");
  };
  draw();
  const head = v ? `${(v.head || "").slice(0, 24)}… · ${int(v.entries)} entries, ${v.valid ? "all verified" : "broken"}` : "unavailable";
  out.innerHTML = `<span class="gb-k">Ledger head</span><code id="head">${esc(head)}</code>`;
  btn.addEventListener("click", async () => {
    draw();
    const idx = Math.max(0, entries.findIndex(e => e.entry_type === "TRACE"));
    btn.disabled = true;
    try {
      const r = await api(`/audit/tamper-demo?seq=${entries[idx].seq}`, { method: "POST" });
      const blocks = [...box.querySelectorAll(".gb-block")], links = [...box.querySelectorAll(".gb-link")];
      blocks[idx].classList.add("is-tampered");
      const [a, b] = r.changed?.verdict || [];
      blocks[idx].querySelector(".gb-k").textContent = a ? `${(VERDICT[a] || [a])[0]} → ${(VERDICT[b] || [b])[0]}` : "edited";
      for (let k = idx; k < blocks.length; k++) {
        if (k > idx) blocks[k].classList.add("is-broken");
        if (links[k]) links[k].classList.add("is-cut");
        await new Promise(res => setTimeout(res, reduced() ? 0 : 160));
      }
      const c = r.verification_of_tampered_copy;
      out.innerHTML = `<p class="bad"><b>Tampered copy:</b> ${c.valid ? "still valid" : `verification fails at entry #${int(c.broken_at_seq)}`}</p>
        <p class="ok"><b>Real ledger:</b> ${r.real_ledger.valid ? `untouched, all ${int(r.real_ledger.entries)} entries re-hashed and valid` : "broken"}</p>`;
    } catch (e) { out.innerHTML = `<p class="bad">${esc(e.message)}</p>`; }
    btn.disabled = false;
  });
}

// ------------------------------------------------------------------ boot
(async () => {
  stress();
  const [cfg, stats, cases] = await Promise.all([api("/health").catch(() => null), api("/stats").catch(() => null), api("/demo/cases").catch(() => [])]);
  window.__gbConfig = cfg;
  await Promise.allSettled([hero(cases), ledger(stats), learning(), chain()]);
})();

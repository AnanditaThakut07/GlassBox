// Plain-English names for the engine's internal identifiers. The record keeps the exact ids
// (they are what the hash chain seals); the website shows people words.

const FIELDS = {
  monthly_income: "Monthly income", existing_emi: "Existing EMIs", property_value: "Property value",
  bureau_score: "Bureau score", dpd_events_12m: "Late payments, last 12 months", bounce_count_6m: "Bounced debits, last 6 months",
  enquiries_6m: "Credit enquiries, last 6 months", employment_confirmed: "Employment confirmed", identity_verified: "Identity verified",
  employment_type: "Employment type", age: "Age", city_tier: "City tier", active_loans: "Active loans", employer_name: "Employer",
  foir: "Share of income already on EMIs", ltv: "Loan-to-value", loan_to_income: "Loan size vs income",
  interest_rate: "Interest rate", tenure_months: "Tenure", income_gap_vs_declared: "Verified vs declared income",
  n_missing_high: "Key documents missing", n_conflicts_high: "Serious evidence conflicts", income_unresolved: "Income left unresolved",
  employment_salaried: "Salaried", employment_gig: "Gig worker", is_home_loan: "Home loan",
  bureau_missing: "No bureau file", bank_statement_missing: "No bank statement", income_proof_missing: "No income proof",
  requested_amount: "Loan amount", new_emi: "New EMI",
};
const PROVIDERS = {
  application_form: "Application form (self-declared)", bureau_alpha: "Credit bureau A", bureau_beta: "Credit bureau B",
  aa_gateway_1: "Bank statement (AA gateway 1)", aa_gateway_2: "Bank statement (AA gateway 2)", payroll_api: "Payroll records",
  salary_slip_upload: "Uploaded salary slip", itr_parser: "Tax return (ITR)", hr_verify_api: "Employer HR check",
  manual_call: "Manual verification call", gig_platform_api: "Gig platform records", ekyc_service: "e-KYC", video_kyc: "Video KYC",
  valuer_north: "Valuer North", valuer_south: "Valuer South", valuer_east: "Valuer East",
};
const SOURCES = {
  application_form: "application form", credit_bureau: "credit bureau report", bank_statement: "bank statement",
  income_proof: "income proof", employer_verification: "employer verification", kyc: "KYC check", property_valuation: "property valuation",
};
const CODES = {
  INV01_EMPLOYMENT_NOT_CONFIRMED: "employer did not confirm the declared job",
  INV02_UNDISCLOSED_OBLIGATIONS: "loans in the bank statement that were not declared",
  INV03_STALE_BUREAU_NEW_BORROWING: "an old bureau report while the bank shows new borrowing",
  INV04_DOCUMENT_MIRRORS_DECLARATION: "an income document that copies the declaration exactly",
  INV05_VALUATION_ABOVE_OWNER_CLAIM: "a valuation above the owner's own claim",
  INV06_KYC_NAME_MISMATCH: "the KYC name does not match",
};
const CAUSES = {
  SOURCE_ERROR: "a source reported something false", MISSING_EVIDENCE: "evidence was missing at decision time",
  CONFLICT_MISRESOLVED: "a disagreement was settled the wrong way", POLICY_TOO_STRICT: "a credit rule was too strict",
  THRESHOLD_GAP: "the risk threshold was set wrong for this profile", MODEL_MISCALIBRATION: "the risk model ran optimistic for this segment",
  IRREDUCIBLE_RISK: "bad luck: nothing the engine knew would have changed the call",
};

const sentence = s => String(s ?? "").replace(/_/g, " ").toLowerCase().replace(/^./, c => c.toUpperCase());
export const field = k => FIELDS[k] || sentence(k);
export const provider = k => PROVIDERS[k] || sentence(k);
export const source = k => SOURCES[k] || String(k ?? "").replace(/_/g, " ");
export const cause = k => CAUSES[k] || sentence(k).toLowerCase();
export function conflictName(code, fieldName) {
  if (CODES[code]) return CODES[code];
  if (code?.startsWith("CNF_")) return `sources disagree on ${field(fieldName || code.slice(4).toLowerCase()).toLowerCase().replace(/\bemis\b/g, "EMIs")}`;
  return sentence(code).toLowerCase();
}

/** Rewrite the engine's terse reasons ("1 unresolved severe conflict(s): CNF_MONTHLY_INCOME") into prose. */
export function prose(text, trace) {
  if (!text) return "";
  const rules = Object.fromEntries((trace?.policy_evaluations || []).map(p => [p.rule_id, p.description]));
  return String(text)
    .replace(/\bP\d{3}_[A-Z_]+\b/g, id => rules[id] ? `“${rules[id].replace(/\.$/, "").toLowerCase()}”` : id)
    .replace(/\bCNF_([A-Z_]+)\b/g, (_, f) => conflictName(`CNF_${f}`, f.toLowerCase()))
    .replace(/\bINV0\d_[A-Z_]+\b/g, c => conflictName(c))
    .replace(/\b(APPROVE|CONDITIONAL_APPROVE|REJECT|ESCALATE_TO_HUMAN|INSUFFICIENT_EVIDENCE)\b/g, v =>
      ({ APPROVE: "approve", CONDITIONAL_APPROVE: "approve on conditions", REJECT: "decline", ESCALATE_TO_HUMAN: "refer to a human",
         INSUFFICIENT_EVIDENCE: "wait for documents" })[v])
    .replace(/\bmissing kyc\b/g, "missing KYC check")
    .replace(/\b[a-z]+_[a-z_0-9]+\b/g, w => PROVIDERS[w] || FIELDS[w] || SOURCES[w] || w.replace(/_/g, " "))
    .replace(/\bFOIR\b/g, "share of income on EMIs").replace(/\bLTV\b/g, "loan-to-value")
    .replace(/\(s\)/g, "s");
}

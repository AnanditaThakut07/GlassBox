# GlassBox

**A self-auditing AI decision engine.** GlassBox doesn't just say `APPROVE`. Every decision ships with a
machine-readable audit trail, sealed in a tamper-evident ledger:

```
Evidence used → Reasoning path → Uncertainty → Conflicting evidence → Policy constraints → Decision → Post-decision outcome
```

When real outcomes arrive, GlassBox compares them with what it predicted, works out *which part of the decision*
was wrong (a lying source, a missing document, a misresolved conflict, a rule that is too strict, a threshold gap),
and updates how much it trusts each source and how confident it should be next time.

Built for **SNH'26 · SNH-AI-05 · TrustChain AI: Self-Auditing AI Decision Engine**, on Indian retail loan underwriting.

> **Live website: <https://glass-box-cyan-two.vercel.app>** (website on Vercel) ·
> **API: <https://glassbox-api-48ca.onrender.com/docs>** (engine on Render; it also serves the site itself).
> The engine runs on a free instance that sleeps when idle: the first visit can take up to a minute to wake it.
> Run it locally with `make setup data train seed api` and open <http://localhost:8000>; deploy your own with
> [docs/deploy.md](docs/deploy.md).
> All data is synthetic: no real people, lenders, bureaus or valuers.

---

## What the problem statement asks for, and where it lives

| Required output | In GlassBox | Code |
|---|---|---|
| **Decision engine** | `APPROVE · CONDITIONAL_APPROVE · REJECT · ESCALATE_TO_HUMAN · INSUFFICIENT_EVIDENCE`, with counter-offers and conditions; a self-audit gate holds any call that a missing source or a decision-critical conflict could reverse | `glassbox/decision/` |
| **Evidence graph** | Typed DAG per decision: Source → Fact → Field → Feature → Model → Decision, plus Conflict, MissingGap, PolicyRule and Outcome nodes; blamed nodes are linked to the outcome | `glassbox/graph/` |
| **Confidence mechanism** | Calibrated risk + conformal band + ensemble disagreement + novelty, turned into *P(this decision is right)*; after outcomes, a learned confidence model and segment overlays take over | `glassbox/model/`, `glassbox/confidence/` |
| **Audit trail** | `DecisionTrace` (schema `glassbox.trace/v1`) for every decision, SHA-256 hash-chained in SQLite, with Ed25519-signed checkpoints; anyone can re-verify the whole ledger in their browser or with `scripts/verify_ledger.py`, without trusting the server | `glassbox/trace/` |
| **Outcome feedback** | Booked-loan repayment, bureau shadow-tracking of declined applicants, human-review results, early-default reviews, a 10 % QC audit and desk re-valuations of home loans | `glassbox/outcomes/` |
| **Error attribution** | Counterfactual replay: re-decide with one ingredient fixed at a time; ingredients whose fix makes the decision right share the blame | `glassbox/attribution/` |
| **Learns from outcomes** | Bayesian source trust with forgetting, credibility-weighted segment recalibration, learned confidence, policy recommendations for humans | `glassbox/learning/` |

## Does it actually learn?

`make replay` walks an 18-month live stream twice: once with the day-one engine frozen, once with the learning loop on.
Same applications, same outcomes, scored against the hidden truth. The engine is never told about three regime shifts:
a valuer that starts inflating (month 5), a forged-payslip ring (month 6) and a gig-economy shock (month 9).

| | Static, all 18 months | **Learning**, all 18 months | Static, after the shifts | **Learning**, after the shifts |
|---|---:|---:|---:|---:|
| Net value per 1,000 applications (₹ lakh) | 256.1 | **257.8** | 248.0 | 246.3 |
| Loss on bad auto-approvals (₹ lakh) | 146.6 | **133.9** | 71.2 | **65.0** |
| Decision-confidence calibration error (ECE) | 0.080 | **0.034** | 0.083 | **0.022** |
| Escalations that caught a mistake | 11.3 % | **12.1 %** | 13.2 % | **14.1 %** |

Source-trust error against the hidden truth at the end of the replay: static 0.092, learning **0.048**.

Stated plainly: after the shifts the two engines approve almost the same share of applicants (34 %), and net value
is within month-to-month noise (single large loans move a month by ±₹40 lakh). What learning buys is fewer and
cheaper mistakes on what it does automate, confidence that means what it says, and trust that follows the
sources that went bad. Full results and charts are in
[docs/results.md](docs/results.md).

## How it works

```mermaid
flowchart LR
  subgraph Sources["7 evidence sources, 16 providers"]
    A[Application form] & B[Credit bureau] & C[Bank statement] & D[Income proof] & E[Employer check] & F[KYC] & G[Property valuer]
  end
  Sources --> I[Ingest: facts with provenance]
  I --> R[Resolve fields<br/>trust-weighted, conservative value kept]
  R --> X[Conflicts & invariants]
  R --> M[Missing / stale evidence]
  R --> RM[Risk model<br/>monotone LightGBM, calibrated,<br/>conformal, ensemble, novelty]
  X & M & RM --> P[Policy pack<br/>YAML rules + precedence]
  P --> D{Decision<br/>+ confidence}
  D --> T[(DecisionTrace<br/>hash-chained ledger)]
  T --> G2[Evidence graph]
  T --> N[Plain-English explanation<br/>fact-checked against the trace]
  O[Outcomes arrive months later] --> CMP[Compare & attribute errors]
  T --> CMP
  CMP --> L[Learning loop]
  L -->|source trust| R
  L -->|segment overlay| RM
  L -->|learned confidence| D
  L -->|policy recommendations| H[Human credit committee]
```

Key design choices:

- **Deterministic core, LLM only narrates.** The decision path is reproducible: an identical re-run returns the same trace id.
  The plain-English explanation is generated from the trace, and an optional Claude rewrite is shown only if a
  grounding guard confirms every number, rule, source and the verdict against the trace.
- **Missing is never zero.** Absent evidence stays absent (explicit missing indicators), and value-of-information
  analysis tells the officer whether the missing document could change the verdict.
- **Two probabilities, kept separate.** *Risk* = P(60+ days past due within 6 months). *Decision confidence* = P(this
  decision turns out right), which is what the learning loop recalibrates.
- **Humans stay in charge of policy.** The loop recommends rule changes ("P004 declined 173 applicants who repaid")
  but never applies them.

More in [docs/architecture.md](docs/architecture.md) and the trace format in
[docs/decision_trace_schema.md](docs/decision_trace_schema.md).

## The world GlassBox decides in

Real underwriting never sees one clean row: it sees a bundle of evidence from independent providers, each of which can be
wrong in its own way. The synthetic world (`glassbox/world/`) reproduces that:

| Source | Providers | How it can mislead |
|---|---|---|
| Application form | self-declared | inflated income, understated existing EMIs |
| Credit bureau | `bureau_alpha`, `bureau_beta` | stale reports that predate recent delinquencies, thin files |
| Bank statement (account aggregator) | `aa_gateway_1`, `aa_gateway_2` | consent withheld, more often by applicants who lie |
| Income proof | `payroll_api`, `salary_slip_upload`, `itr_parser` | forged slips, year-old ITRs |
| Employer verification | `hr_verify_api`, `manual_call`, `gig_platform_api` | false confirmations of employment |
| KYC | `ekyc_service`, `video_kyc` | missed synthetic identities |
| Property valuation | `valuer_north`, `valuer_south`, `valuer_east` | inflated valuations |

Provider reliability is **hidden** (`world_config.yaml`). Because the generator knows the truth, we can measure whether
the engine discovers it.

## Quickstart

Python 3.11.

```bash
make setup     # venv + pinned dependencies
make data      # ~14.5k applications, ~100k provider records, hidden 6-month outcomes
make train     # risk model + model card (artifacts/models/)
make test      # 95 tests
make replay    # 18-month static-vs-learning replay -> docs/results.md (~5 min)
make seed      # decision history, learned state and demo cases for the website (~40 s)
make api       # website + API on http://localhost:8000 (OpenAPI docs at /docs)
```

Or with Docker (builds the world, trains and seeds inside the image):

```bash
docker build -t glassbox . && docker run -p 7860:7860 glassbox
```

## The website

| Page | What a reviewer can do |
|---|---|
| **Landing** | The live ledger field, the decision pipeline, replay headline, eight real cases from the ledger (clean approval, policy decline, conflicting evidence, missing evidence that matters, a mistake traced to a lying source, an escalation that paid off, a rule that may be too strict) |
| **Overview** (console home) | Ledger KPIs, verdict mix, the interactive decision map, latest decisions and reference cases |
| **Stress test** | Configure an applicant, apply fraud and documentation scenarios (inflated payslip, undisclosed EMI, unverifiable employer, withheld bank consent, no income proof, KYC mismatch, inflated valuation) and watch the engine re-decide as a dry run, with a per-scenario detected / not detected result. Commit the case to the ledger, or decide one from the application queue |
| **Decision record** | Reads top-down: verdict and risk gauge, a plain-language brief, the seven-step journey, what happened next (fast-forward the outcome and see the blame), and live what-if sliders; the full auditor view holds a verdict brief (what drove it, every self-check), the seven-stage trace, the machine-readable record with download, proof bundle and an in-browser seal check, a fact-checked explanation with a "try to make it lie" test, the interactive evidence graph (click any node to light its route to the decision), a what-if panel (override evidence, waive rules, move thresholds, never logged), and "observe the outcome" to watch attribution happen |
| **Learning** | Replay curves with regime-shift markers, learned trust vs hidden truth, a reliability diagram, the automation guard per segment, error causes, policy recommendations citing their evidence, and the site's own live learning state |
| **Audit trail** | Verify the whole ledger in your own browser against a signed checkpoint, inspect entries, and tamper with an in-memory copy to watch verification fail |

## API

| Method | Path | |
|---|---|---|
| `POST` | `/decisions` | decide by `application_id`, or a full application with its source records |
| `POST` | `/applicants` | build an applicant from friendly inputs and decide it |
| `POST` | `/applicants/preview` | same, as a dry run: decides without writing to the ledger |
| `GET` | `/decisions/{trace_id}` | the full `DecisionTrace`, with its outcome once observed |
| `GET` | `/decisions/{trace_id}/graph` | evidence graph (JSON, or `?format=html`) + strongest influence paths |
| `GET` | `/decisions/{trace_id}/narrative` | grounded plain-English explanation (`?llm=true` for the guarded Claude rewrite) |
| `POST` | `/decisions/{trace_id}/what-if` | hypothetical re-run; never written to the ledger |
| `POST` | `/outcomes` | feed back an outcome: comparison, attribution, learning queue |
| `POST` | `/learning/update` | run a learning cycle (skipped if no new outcomes) |
| `GET` | `/learning/metrics`, `/learning/replay` | live learning state; replay results |
| `GET` | `/decisions/{trace_id}/narrative/guard-test` | plant lies in the explanation and watch the grounding guard catch each one |
| `GET` | `/decisions/{trace_id}/investigation` | what re-verifying the file would establish, and which providers it contradicts |
| `GET` | `/audit/verify`, `/audit/entries` | re-hash the chain; recent entries |
| `GET` | `/audit/checkpoint` | Ed25519-signed statement of the chain head, chained to the previous checkpoint |
| `GET` | `/audit/export` | the whole ledger as NDJSON, exactly as hashed, for independent verification |
| `GET` | `/audit/proof/{trace_id}` | self-contained proof bundle for one decision |

## Project layout

```
glassbox/
  world/        synthetic multi-source lending world with hidden truth and regime shifts
  evidence/     facts with provenance, trust registry, resolver, conflicts, missing evidence
  model/        features with lineage, monotone LightGBM, calibration, conformal, SHAP -> facts
  policy/       YAML policy pack + evaluator with precedence and fragile passes
  decision/     decision engine, value of information, what-if overrides
  trace/        DecisionTrace schema, hash-chained SQLite ledger, signed checkpoints
  graph/        evidence graph builder + renderer
  outcomes/     outcome simulator, investigations, predicted-vs-actual comparison
  attribution/  counterfactual error attribution
  confidence/   learned decision confidence, segment overlays
  learning/     learning loop, 18-month replay, report
  narrator/     plain-English explanation + grounding guard
  api/          service, FastAPI app, applicant composer, website seeder
  web/          the website (vanilla JS, no build step)
scripts/        verify_ledger.py: standalone ledger verifier (standard library)
tests/          pytest, per module
docs/           results, architecture, trace schema, demo script, deploy guide
```

## Honest limitations

- The world is synthetic. It is built to be realistic (Indian lending conventions, multi-provider evidence, hidden
  reliability, regime shifts), but the absolute numbers describe this world, not any real lender.
- Declined applicants are only observed through bureau shadow-tracking for part of the population, and the learning loop
  inverse-probability-weights QC audits; both are simplifications of real reject inference.
- Policy recommendations are generated, not validated: a credit committee should review them against fairness and
  regulatory constraints before any change.

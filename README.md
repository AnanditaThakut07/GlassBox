<div align="center">

# GlassBox

### Self-auditing AI for loan decisions

Every credit decision ships with its evidence, reasoning, uncertainty, conflicts, policy checks and outcome,<br/>
sealed in a tamper-evident hash chain, and the engine learns from the loans it gets wrong.

[![Live website](https://img.shields.io/badge/live-glass--box--cyan--two.vercel.app-a08672?style=for-the-badge)](https://glass-box-cyan-two.vercel.app)
[![API docs](https://img.shields.io/badge/API-OpenAPI%20docs-1c1c1c?style=for-the-badge)](https://glassbox-api-48ca.onrender.com/docs)
[![Demo video](https://img.shields.io/badge/demo%20video-6%20min-a08672?style=for-the-badge&logo=loom&logoColor=white)](https://www.loom.com/share/8ab38108eea04c638fd1ba00535dbf4f)
[![Slides](https://img.shields.io/badge/slides-17%20slides-1c1c1c?style=for-the-badge)](https://glass-box-cyan-two.vercel.app/deck/)

[![CI](https://github.com/AnanditaThakut07/GlassBox/actions/workflows/ci.yml/badge.svg)](https://github.com/AnanditaThakut07/GlassBox/actions/workflows/ci.yml)
![Python 3.11](https://img.shields.io/badge/python-3.11-3776ab)
![FastAPI](https://img.shields.io/badge/FastAPI-009688)
![LightGBM](https://img.shields.io/badge/LightGBM-calibrated%20%2B%20conformal-555)
![Tests](https://img.shields.io/badge/tests-96%20passing-5fd47a)
![Data](https://img.shields.io/badge/data-100%25%20synthetic-8f8f8f)

**SNH'26 · AI track · SNH-AI-05 TrustChain AI: Self-Auditing AI Decision Engine**<br/>
Built by Anandita Thakur

[Live demo](https://glass-box-cyan-two.vercel.app) ·
[Demo video](https://www.loom.com/share/8ab38108eea04c638fd1ba00535dbf4f) ·
[Slides](https://glass-box-cyan-two.vercel.app/deck/) ·
[Console](https://glass-box-cyan-two.vercel.app/console.html) ·
[API](https://glassbox-api-48ca.onrender.com/docs) ·
[Results](docs/results.md) ·
[Architecture](docs/architecture.md) ·
[Trace schema](docs/decision_trace_schema.md) ·
[Demo script](docs/demo_script.md)

<img src="docs/img/screens/landing-hero.jpg" alt="GlassBox landing page: a live decision record shows two sources disagreeing on income, the engine trusting the bank statement and referring the case to a human" width="100%"/>

</div>

> [!NOTE]
> The engine runs on a free Render instance that sleeps when idle. The first visit can take up to a minute to wake it;
> after that every page responds in well under a second. All data is synthetic: no real people, lenders, bureaus or valuers.

---

## Demo video and slides

<a href="https://www.loom.com/share/8ab38108eea04c638fd1ba00535dbf4f"><img src="docs/img/demo-video.jpg" alt="Watch the GlassBox demo video on Loom" width="100%"/></a>

| | |
|---|---|
| **Demo video** | [GlassBox: an AI that audits itself](https://www.loom.com/share/8ab38108eea04c638fd1ba00535dbf4f) on Loom, a 6-minute walkthrough of the live system |
| **Slides** | [glass-box-cyan-two.vercel.app/deck/](https://glass-box-cyan-two.vercel.app/deck/): 17 HTML slides in the SNH format. Use the arrow keys, **F** for fullscreen, **N** for speaker notes |
| **PowerPoint** | [docs/GlassBox_SNH26_SNH-AI-05.pptx](docs/GlassBox_SNH26_SNH-AI-05.pptx): the same deck as an editable file |
| **Walkthrough** | [docs/demo_script.md](docs/demo_script.md): the demo, step by step, with what to notice on each screen |

---

## Contents

- [Demo video and slides](#demo-video-and-slides)
- [The problem](#the-problem)
- [What GlassBox does](#what-glassbox-does)
- [Every requirement, and where it lives](#every-requirement-and-where-it-lives)
- [Architecture](#architecture)
- [One decision, end to end](#one-decision-end-to-end)
- [Does it actually learn?](#does-it-actually-learn)
- [The website](#the-website)
- [Try it in two minutes](#try-it-in-two-minutes)
- [Run it locally](#run-it-locally)
- [API](#api)
- [Repository layout](#repository-layout)
- [Tech stack](#tech-stack)
- [Honest limitations](#honest-limitations)

## The problem

A lender's model says *approve*. Six months later the loan defaults. Nobody can say **why** the model approved it,
**which document** misled it, whether it was **sure**, or whether the record was **edited afterwards**. And the model
makes the same mistake the next month, because nothing told it it was wrong.

SNH-AI-05 asks for an engine that, for every decision, produces a technical audit trail
(*evidence → reasoning → uncertainty → conflicting evidence → policy constraints → decision → post-decision outcome*)
and then **learns from outcomes**: compare predicted against actual, attribute the error, and update future confidence.

## What GlassBox does

GlassBox underwrites Indian retail loans (personal and home loans, in ₹) from seven independent evidence sources that
often disagree. For every application it:

1. **Collects facts with provenance** from the application form, credit bureau, bank statement, income proof,
   employer check, KYC and property valuer, each with its age and its provider's *learned* trust.
2. **Resolves conflicts** by trust, keeps the conservative reading, and flags evidence that is missing or stale, and
   whether that gap **could change the verdict**.
3. **Scores risk** with a monotone LightGBM model: calibrated probability, a conformal range, ensemble disagreement and
   novelty, with every contribution traced back to the fact that caused it.
4. **Checks credit policy** written as data (YAML), returning pass, fail, not evaluable or a *narrow* pass.
5. **Audits itself** before acting: if a gap or a conflict could flip the call, it refers the case to a human instead
   of automating it.
6. **Seals the full record** (`glassbox.trace/v1`) into a SHA-256 hash chain with Ed25519-signed checkpoints.
7. **Learns from the outcome**: when the loan repays or defaults, counterfactual replay finds which source, gap,
   conflict, model or rule was to blame; source trust, confidence and policy recommendations update.

Five verdicts: `APPROVE` · `CONDITIONAL_APPROVE` · `REJECT` · `ESCALATE_TO_HUMAN` · `INSUFFICIENT_EVIDENCE`.

## Every requirement, and where it lives

| SNH-AI-05 asks for | GlassBox delivers | Code |
|---|---|---|
| **Decision engine** | Five verdicts with conditions and counter-offers; a self-audit gate holds any call a missing source or a decision-critical conflict could reverse | [`glassbox/decision/`](glassbox/decision) |
| **Evidence graph** | A typed DAG per decision (Source → Fact → Field → Feature → Model → Decision, plus Conflict, MissingGap, PolicyRule, Outcome), interactive in the console; blamed nodes link to the outcome | [`glassbox/graph/`](glassbox/graph) |
| **Confidence mechanism** | Two probabilities kept apart: *risk* (P default) and *decision confidence* (P this call is right). Calibration, conformal band, ensemble disagreement, novelty; after outcomes a learned confidence model takes over | [`glassbox/model/`](glassbox/model), [`glassbox/confidence/`](glassbox/confidence) |
| **Audit trail** | A machine-readable `DecisionTrace` for every decision, hash-chained in SQLite with signed checkpoints; verifiable in the browser or with a standard-library script, without trusting the server | [`glassbox/trace/`](glassbox/trace), [`scripts/verify_ledger.py`](scripts/verify_ledger.py) |
| **Outcome feedback** | Repayment of booked loans, bureau shadow-tracking of declined applicants, human-review results, early-default reviews, a 10 % QC audit and desk re-valuations | [`glassbox/outcomes/`](glassbox/outcomes) |
| **Error attribution** | Counterfactual replay: re-decide with one ingredient fixed at a time; every ingredient whose fix makes the decision right shares the blame | [`glassbox/attribution/`](glassbox/attribution) |
| **Learns from outcomes** | Bayesian source trust with forgetting, segment recalibration, learned confidence, policy recommendations for a human committee (never auto-applied) | [`glassbox/learning/`](glassbox/learning) |
| **Explains itself** | Plain-English narrative generated from the trace; an optional Claude rewrite is shown only if a grounding guard confirms every number, rule and source | [`glassbox/narrator/`](glassbox/narrator) |

## Architecture

### System

```mermaid
flowchart LR
  user([Reviewer or loan officer]) --> web
  subgraph Vercel["Vercel · static site"]
    web["Landing page<br/>index.html"]
    console["Console<br/>console.html · left-nav SPA"]
    web --> console
  end
  subgraph Render["Render · Docker · FastAPI"]
    api["REST API<br/>27 endpoints · OpenAPI"]
    engine["Decision engine<br/>evidence · model · policy · self-audit"]
    learn["Learning loop<br/>trust · confidence · recommendations"]
    narr["Narrator + grounding guard"]
    ledger[("Hash-chained ledger<br/>SQLite · SHA-256 · Ed25519")]
    api --> engine --> ledger
    api --> learn --> ledger
    api --> narr
  end
  web -- fetch --> api
  console -- fetch --> api
  console -. "re-hash every entry<br/>in the browser" .-> ledger
```

### Decision pipeline and learning loop

```mermaid
flowchart LR
  subgraph Sources["7 evidence sources · 16 providers"]
    A[Application form] & B[Credit bureau] & C[Bank statement] & D[Income proof] & E[Employer check] & F[KYC] & G[Property valuer]
  end
  Sources --> I[Facts with provenance]
  I --> R[Trust-weighted resolver<br/>conservative value kept]
  R --> X[Conflicts and invariants]
  R --> M[Missing or stale evidence<br/>value of information]
  R --> RM[Risk model<br/>monotone LightGBM · calibrated<br/>conformal · ensemble · novelty]
  X & M & RM --> P[Policy pack<br/>YAML rules + precedence]
  P --> SA{Self-audit gate}
  SA --> D2[Verdict + decision confidence]
  D2 --> T[(DecisionTrace<br/>hash-chained)]
  T --> GR[Evidence graph]
  T --> N[Grounded explanation]
  O[Outcome arrives months later] --> CMP[Predicted vs actual]
  T --> CMP --> ATT[Counterfactual attribution]
  ATT --> L[Learning loop]
  L -->|source trust| R
  L -->|segment overlay| RM
  L -->|learned confidence| D2
  L -->|recommendations| H[Human credit committee]
```

### The ledger

```mermaid
flowchart LR
  e1["#1 · Decision<br/>h1 = SHA-256(genesis ‖ record1)"] --> e2["#2 · Outcome<br/>h2 = SHA-256(h1 ‖ record2)"] --> e3["#3 · Learning update<br/>h3 = SHA-256(h2 ‖ record3)"] --> e4["… · head"]
  e4 --> cp["Ed25519-signed checkpoint<br/>chained to the previous checkpoint"]
```

Change one character in any past record and every hash after it stops matching. The console's **Audit ledger** page
downloads the full ledger and re-hashes it in your browser; the landing page lets you flip a past decision in a copy
and watch verification fail at that exact entry.

Design choices that matter:

- **Deterministic core, LLM only narrates.** The same application, evidence date and component versions always give
  the same trace and trace id.
- **Missing is never zero.** Absent evidence stays absent, with explicit indicators, and the engine says whether the
  missing document could change the verdict.
- **Two probabilities, kept separate.** Risk is what the model predicts; decision confidence is what the learning loop
  recalibrates from outcomes.
- **Humans own policy.** The loop recommends rule changes with their evidence ("P004 declined 173 applicants who
  repaid") and never applies them.

More detail: [docs/architecture.md](docs/architecture.md) · [docs/decision_trace_schema.md](docs/decision_trace_schema.md) · [docs/design.md](docs/design.md)

## One decision, end to end

```mermaid
sequenceDiagram
  autonumber
  participant O as Loan officer
  participant A as GlassBox API
  participant E as Engine
  participant L as Ledger
  O->>A: POST /decisions with an application id
  A->>E: Ingest 7 sources, resolve, score, check policy
  E->>E: Self-audit, could a gap or conflict flip this
  E-->>A: Verdict, confidence and the full DecisionTrace
  A->>L: Append SHA-256 of previous hash and trace
  A-->>O: Trace id and record
  Note over O,L: Six months later
  O->>A: POST /outcomes with the trace id and what happened
  A->>E: Compare, then counterfactual replay
  E-->>A: Blame shares per source, gap, conflict, model, rule
  A->>L: Append outcome and attribution
  O->>A: POST /learning/update
  A->>E: Update source trust, confidence, recommendations
  A->>L: Append learning entry
```

## Does it actually learn?

`make replay` walks an 18-month live stream twice against the same hidden truth: once with the day-one engine frozen,
once with the learning loop on. Neither engine is told about three regime shifts: a valuer starts inflating
(month 5), a forged-payslip ring appears (month 6) and gig incomes collapse (month 9).

| | Frozen, 18 months | **Learning**, 18 months | Frozen, after shifts | **Learning**, after shifts |
|---|---:|---:|---:|---:|
| Loss on bad auto-approvals (₹ lakh) | 146.6 | **133.9** | 71.2 | **65.0** |
| Decision-confidence calibration error (ECE) | 0.080 | **0.034** | 0.083 | **0.022** |
| Escalations that caught a mistake | 11.3 % | **12.1 %** | 13.2 % | **14.1 %** |
| Net value per 1,000 applications (₹ lakh) | 256.1 | **257.8** | 248.0 | 246.3 |

Source-trust error against the hidden truth at the end: frozen 0.092, learning **0.048**.

<p align="center">
  <img src="docs/img/confidence_ece.png" alt="Decision-confidence calibration error by month, learning against frozen" width="49%"/>
  <img src="docs/img/source_trust.png" alt="Learned trust in each provider tracking its hidden true reliability" width="49%"/>
</p>

Stated plainly: after the shifts both engines approve about the same share (34 %), and net value is within monthly
noise. What learning buys is fewer and cheaper mistakes on what it does automate, confidence that means what it says,
and trust that follows the sources that went bad. Full results: [docs/results.md](docs/results.md).

## The website

A landing page, then a console with its pages in a left sidebar. The pitch deck lives on the same site at [/deck](https://glass-box-cyan-two.vercel.app/deck/).

| | |
|---|---|
| <img src="docs/img/screens/landing-ledger.jpg" alt="Every decision on the ledger, placed by risk and confidence"/> | <img src="docs/img/screens/landing-chapters.jpg" alt="How a loan decision is reached, step by step"/> |
| **Every decision on the ledger.** 1,500+ sealed decisions by risk and confidence; green proved right, red proved wrong. Click any point to open its record. | **How a decision is reached.** A pinned walkthrough of evidence, conflict resolution, risk and policy, sealing and attribution. |
| <img src="docs/img/screens/console-overview.jpg" alt="Console overview with ledger KPIs, verdict mix and decision map"/> | <img src="docs/img/screens/console-stress.jpg" alt="Stress test with fraud scenarios"/> |
| **Overview.** Ledger KPIs, verdict mix, the decision map and the latest decisions. | **Stress test.** Build an applicant, switch on fraud scenarios and watch the engine re-decide live as a dry run. |
| <img src="docs/img/screens/console-record.jpg" alt="A decision record with error attribution and what-if analysis"/> | <img src="docs/img/screens/console-learning.jpg" alt="Learning page with replay curves"/> |
| **Decision record.** Verdict, the seven-part trace, evidence graph, fact-checked explanation, attribution and live what-if sliders. | **Learning.** Replay curves with regime-shift markers, learned trust against hidden truth, reliability, error causes and policy recommendations. |

<p align="center"><img src="docs/img/screens/console-audit.jpg" alt="Audit ledger page verifying the chain in the browser" width="70%"/><br/>
<b>Audit ledger.</b> Verify the whole chain in your browser against a signed checkpoint, inspect entries, and tamper with a copy.</p>

## Try it in two minutes

1. Open the **[live site](https://glass-box-cyan-two.vercel.app)** and watch the decision record in the hero play out.
2. Scroll to **Stress-test the engine**, choose *Arjun*, switch on *Inflated payslip* and *Undisclosed EMI*, and see the verdict change.
3. Hover a red point on the **ledger** and click it: you land on a decision that went wrong, with the blame split by cause.
4. At the bottom, press **Flip a past decision** and watch every later hash break while the real ledger stays valid.
5. In the **[console](https://glass-box-cyan-two.vercel.app/console.html#/audit)**, verify all ledger entries yourself.

## Run it locally

Python 3.11.

```bash
git clone https://github.com/AnanditaThakut07/GlassBox.git && cd GlassBox
cp .env.example .env   # optional: every variable has a default
make setup             # venv + pinned dependencies
make data              # ~14.5k applications, ~100k provider records, hidden 6-month outcomes
make train             # risk model + model card (artifacts/models/)
make seed              # decision history, learned state and demo cases (~40 s)
make api               # website + API on http://localhost:8000 (OpenAPI at /docs)
```

```bash
make test              # 96 tests
make replay            # 18-month frozen-vs-learning replay -> docs/results.md (~5 min)
```

Or with Docker, which builds the world, trains and seeds inside the image:

```bash
docker build -t glassbox . && docker run -p 7860:7860 glassbox
```

Verify an exported ledger with nothing but the Python standard library:

```bash
curl -s https://glassbox-api-48ca.onrender.com/audit/export > ledger.ndjson
python scripts/verify_ledger.py ledger.ndjson
# or straight against the API, checking its signed checkpoint too
python scripts/verify_ledger.py https://glassbox-api-48ca.onrender.com
```

Configuration lives in environment variables, documented in [.env.example](.env.example); deployment in [docs/deploy.md](docs/deploy.md).

## API

Interactive docs: **<https://glassbox-api-48ca.onrender.com/docs>**

| Method | Path | What it does |
|---|---|---|
| `POST` | `/decisions` | Decide by `application_id`, or a full application with its source records |
| `POST` | `/applicants` | Build an applicant from friendly inputs and decide it |
| `POST` | `/applicants/preview` | The same as a dry run: decided, never written to the ledger |
| `GET` | `/decisions/{trace_id}` | The full `DecisionTrace`, with its outcome once observed |
| `GET` | `/decisions/{trace_id}/graph` | Evidence graph (JSON or `?format=html`) and strongest influence paths |
| `GET` | `/decisions/{trace_id}/narrative` | Grounded explanation (`?llm=true` for the guarded Claude rewrite) |
| `GET` | `/decisions/{trace_id}/narrative/guard-test` | Plant lies in the explanation and watch the guard catch each one |
| `POST` | `/decisions/{trace_id}/what-if` | Hypothetical re-run, never written to the ledger |
| `POST` | `/outcomes` | Feed back an outcome: comparison, attribution, learning queue |
| `POST` | `/learning/update` | Run a learning cycle |
| `GET` | `/learning/metrics`, `/learning/replay` | Live learning state; replay results |
| `GET` | `/audit/verify`, `/audit/entries` | Re-hash the chain; recent entries |
| `GET` | `/audit/checkpoint` | Ed25519-signed statement of the chain head |
| `GET` | `/audit/export` | The whole ledger as NDJSON, exactly as hashed |
| `GET` | `/audit/proof/{trace_id}` | A self-contained proof bundle for one decision |
| `POST` | `/audit/tamper-demo` | Tamper with an in-memory copy and report where verification fails |

<details>
<summary>Example: decide an application</summary>

```bash
curl -s -X POST https://glassbox-api-48ca.onrender.com/applicants/preview \
  -H "Content-Type: application/json" \
  -d '{"product":"PERSONAL","employment_type":"SALARIED","declared_monthly_income":110000,
       "existing_emi":9000,"bureau_score":772,"requested_amount":600000,"tenure_months":36,
       "interest_rate":13,"age":34,"income_proof_provider":"salary_slip_upload",
       "verified_monthly_income":110000,"bank_inflow":66000}'
```

The response holds the full trace: `evidence_used`, `reasoning_path`, `uncertainty`, `conflicts`,
`missing_information`, `policy_evaluations` and `decision`.
</details>

## Repository layout

```
GlassBox/
├── glassbox/                 the Python package
│   ├── world/                synthetic multi-source lending world: hidden truth, regime shifts
│   ├── evidence/             facts with provenance, trust registry, resolver, conflicts, missing evidence
│   ├── model/                features with lineage, monotone LightGBM, calibration, conformal, SHAP → facts
│   ├── policy/               YAML policy pack and evaluator with precedence and fragile passes
│   ├── decision/             decision engine, self-audit gate, value of information, what-if
│   ├── trace/                DecisionTrace schema, hash-chained SQLite ledger, signed checkpoints
│   ├── graph/                evidence graph builder and renderer
│   ├── outcomes/             outcome simulator, investigations, predicted-vs-actual comparison
│   ├── attribution/          counterfactual error attribution
│   ├── confidence/           learned decision confidence, segment overlays
│   ├── learning/             learning loop, 18-month replay, report
│   ├── narrator/             plain-English explanation and grounding guard
│   ├── api/                  FastAPI app, service layer, applicant composer, website seeder
│   └── web/                  the website (static, no build step)
│       ├── index.html        landing page
│       ├── console.html      console with left-sidebar navigation
│       ├── deck/             the SNH'26 pitch deck as HTML slides (served at /deck)
│       ├── static/           app and landing scripts, charts, ledger field, in-browser verifier
│       └── assets/           design system: layout, motion, moments, diagrams
├── tests/                    96 pytest tests, one file per module
├── scripts/                  verify_ledger.py (standalone verifier), deploy helper
├── docs/                     results, architecture, trace schema, design notes, demo walkthrough, slides (.pptx), deploy guide
├── .github/workflows/ci.yml  tests on every push
├── Dockerfile · render.yaml  API deployment (Render)
├── vercel.json               website deployment (Vercel)
├── Makefile                  setup, data, train, seed, api, test, replay
├── .env.example              every configuration variable, documented
└── pyproject.toml · requirements.txt
```

Generated data, trained models and the local ledger are rebuilt by `make` and never committed.

## Tech stack

| Layer | Tools |
|---|---|
| Engine | Python 3.11, LightGBM, scikit-learn, SHAP, NetworkX, Pydantic v2 |
| Ledger | SQLite, SHA-256 hash chain, Ed25519 signed checkpoints |
| API | FastAPI, Uvicorn, OpenAPI |
| Website | Vanilla ES modules, GSAP, Lenis, vis-network, Web Crypto for in-browser verification |
| Explanation | Template narrative, optional Claude rewrite behind a grounding guard |
| Delivery | Docker on Render (API), Vercel (website), GitHub Actions (tests) |

## Honest limitations

- **The world is synthetic.** It is built to behave like Indian retail lending (multi-provider evidence, hidden
  reliability, regime shifts), but absolute numbers describe this world, not a real lender.
- **Reject inference is simplified.** Declined applicants are observed only through bureau shadow-tracking for part of
  the population, and QC audits are inverse-probability weighted.
- **Recommendations are not validated policy.** A credit committee should review them for fairness and regulation
  before any change.
- **The free deployment resets.** Render's free plan has no disk, so the live ledger is re-seeded on each deploy.

---

<div align="center">
Built for SNH'26 · SpectoV National Hackathon · AI track · problem SNH-AI-05 TrustChain AI
</div>

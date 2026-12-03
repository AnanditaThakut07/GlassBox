# GlassBox architecture

GlassBox is one Python package with a thin web front end. The decision path is deterministic: the same application,
evidence date and component versions always produce the same `DecisionTrace` and trace id.

## 1. Evidence layer (`glassbox/evidence`)

Each provider record becomes **facts with provenance**: source, provider, record id, observation date, freshness, whether
it is self-declared, and the provider's current learned reliability. `SourceTrustRegistry` holds one Beta posterior per
provider (prior from `source_registry.yaml`), so reliability comes with an uncertainty.

`resolve_fields` groups the claims for each field into clusters of mutually consistent values (tolerance depends on the
field and, for income, on employment type) and picks the cluster with most trust weight. It also keeps the
**conservative value** (the reading that would make the decision safer), which the decision engine uses to spot
decisions that only pass on an optimistic reading.

`conflicts.py` records source disagreements and invariant breaks (for example INV01: employment declared but not confirmed;
INV06: a document that just mirrors the declaration). `missing.py` lists required evidence that is absent or stale and
the action that would close each gap. Nothing is silently imputed.

## 2. Risk model (`glassbox/model`)

26 features, each with **lineage** back to evidence fields (`FEATURE_LINEAGE`), with explicit missing indicators.
Depth-2 monotone LightGBM (monotone constraints on FOIR, bureau score, delinquencies…), Platt calibration, a 5-model
bootstrap ensemble for model disagreement, Mondrian conformal prediction (80 % coverage) for ambiguity, and an
IsolationForest novelty percentile. TreeSHAP contributions are mapped back from features to the facts that fed them, so
the trace can say *which provider's claim* pushed the risk up. Target: 60+ days past due within 6 months.

## 3. Policy (`glassbox/policy`)

Credit policy is data (`policy_pack.yaml`, versioned). Each rule names a check, its threshold and its effect. Results are
`PASS · FAIL · NOT_EVALUABLE · NOT_APPLICABLE · WAIVED`; a pass that fails on the conservative value is flagged
**fragile**. Effects combine by precedence: `REJECT > INSUFFICIENT_EVIDENCE > ESCALATE > CONDITION`.
P022 escalates when a key field rests only on providers whose learned trust has fallen below 0.80, which closes the loop
from learned trust into policy.

## 4. Decision engine (`glassbox/decision`)

1. Build evidence, features and risk (optionally adjusted by the learned segment overlay).
2. Evaluate policy; derive the **automated verdict** from risk thresholds (`decision_config.yaml`) and policy effects;
   try counter-offers in the grey zone.
3. **Decision confidence** = P(the outcome matches the automated verdict) × evidence-quality penalties (unresolved
   conflicts, missing or stale evidence, fragile passes, conformal ambiguity, novelty, model disagreement). Once outcomes
   exist, the learned confidence model replaces the hand-set penalties, blended in by n/(n+300).
4. Credit-extending calls below the confidence floor (0.85) go to a human: `ESCALATE_TO_HUMAN`.
5. **Value of information**: for each missing *source*, re-decide across plausible joint values (a missing bureau
   file varies score, late payments and enquiries together; a missing bank statement varies verified income and
   bounces). The trace records the verdicts and the risk range each gap could produce.
6. **Decision-critical conflicts**: re-decide with each conflict resolved the risk-averse way.
7. **Self-audit gate (step 9 of the reasoning path)**: the engine acts on its own audit. A credit-extending call
   that a missing source could turn into a decline becomes `INSUFFICIENT_EVIDENCE` with a precise request; a non-policy
   decline that a missing source could turn into credit is held the same way; a credit call whose decision-critical
   conflict, read risk-averse, would not extend credit goes to a human. Calls already with a human or awaiting documents
   are recorded as "no override needed".
8. Emit the `DecisionTrace`, including the evidence-graph digest, every component version and `inputs_digest`
   (SHA-256 of the application and every provider record). The trace id hashes the inputs too, so two applications
   with different evidence can never share an id.

## 5. Audit ledger (`glassbox/trace/store.py`, `glassbox/trace/signing.py`)

Append-only SQLite table of `TRACE`, `OUTCOME` and `LEARNING` entries. Each row stores
`hash = SHA-256(prev_hash ‖ canonical JSON payload)`; `verify_chain()` re-hashes everything and reports the first broken
link. Outcomes are linked records that never overwrite the trace they refer to.

A hash chain alone proves nothing to an outsider if the operator can rebuild the whole chain. So the service also
publishes **Ed25519-signed checkpoints** (`GET /audit/checkpoint`): `glassbox-checkpoint/v1|entries|head|at|prev_checkpoint`,
each one chained to the last. Anyone can then check the ledger without trusting the server:

- `GET /audit/export` streams every entry exactly as hashed (NDJSON);
- the website's **Verify it yourself** button checks the signature with WebCrypto, re-hashes every entry in the browser,
  checks the chain passes through the signed head, and keeps each verified checkpoint in the browser as a *witness*:
  a later ledger that no longer contains a head you once verified has had its history rewritten;
- `scripts/verify_ledger.py` does the same offline with the Python standard library;
- `GET /audit/proof/{trace_id}` is a self-contained proof bundle for one decision (the raw hashed text of the trace and
  its outcomes, their hashes, and the signed checkpoint).

The signing key comes from `GLASSBOX_SIGNING_SECRET` (Render generates one); without it a per-process key is used.

## 5. Audit ledger (`glassbox/trace/store.py`)

Append-only SQLite table of `TRACE`, `OUTCOME` and `LEARNING` entries. Each row stores
`hash = SHA-256(prev_hash ‖ canonical JSON payload)`; `verify_chain()` re-hashes everything and reports the first broken
link. Outcomes are linked records that never overwrite the trace they refer to.

## 6. Evidence graph (`glassbox/graph`)

A networkx DAG per decision: `Source → Fact → Field → Feature → Model → Decision`, plus `Conflict`, `MissingGap` and
`PolicyRule` nodes, and after an outcome an `Outcome` node with `BLAMED_FOR` edges from whatever attribution blamed.
`influence_paths` ranks complete Source-to-Decision chains by SHAP magnitude.

## 7. Outcomes and attribution (`glassbox/outcomes`, `glassbox/attribution`)

The simulator reproduces how a lender actually learns what happened: repayment for booked loans, bureau
shadow-tracking for some declined applicants, a human underwriter (85 % accurate) for escalated files, applicants who
never return missing documents, early-default reviews for every bad loan, a 10 % QC audit of performing loans, and a
desk re-valuation by a second valuer for a quarter of the remaining performing home loans (the only sources of verified
"truth" about individual provider claims; the re-valuation checks only the valuer).

For each wrong call, **counterfactual replay** re-decides with one ingredient corrected at a time: a provider's claim
replaced by the verified value, a missing document filled, a conflict resolved the other way, the risk recalibrated to the
segment's observed rate, a policy rule waived, a threshold moved. Ingredients whose fix makes the decision right share the
blame in proportion to how far each moved the risk. Fixes that change the call only by moving a gate (a waived rule, a
moved threshold) carry a fixed share, so a rule that was simply too strict is not starved of blame. If a corrected source
would have pushed the risk past the approval appetite, that source is blamed even when the call itself would not have
flipped. If nothing would have helped, the error is `IRREDUCIBLE_RISK`, and the detail names any providers that misreported
but were not relied on.

Applicants built on the website get the same treatment: when their outcome is recorded with *investigate*, the file
is re-verified against what the builder said was true, so an inflated payslip is caught and blamed.

## 8. Learning loop (`glassbox/learning`)

At each update:

- **Source trust**: Bayesian update from audited provider claims. Performing loans are only audited 10 % of the
  time, so audits are inverse-probability weighted, self-normalised (Hájek) per provider: the weights set the *share*
  of correct claims, while the evidence added equals the number of audits actually made. One unlucky heavy-weight audit
  can no longer swing a provider's trust. Decay 0.97 lets trust follow regime shifts.
- **Segment overlay**: per product × employment segment, a logit shift towards the observed bad rate over the last 200
  outcomes, shrunk by credibility n/(n+60) and capped at ±1.5.
- **Learned confidence**: logistic model of P(correct) on the trace's `confidence_inputs`, recency-weighted
  (half-life 6 months), blended with the structural confidence. The number stays honest (calibrated); what is guarded
  is automation.
- **Automation guard**: when learning lifts a credit call over the 0.85 automation floor that the structural confidence
  alone would not clear, the lift only stands if, in that product × employment segment, lifted calls have been as
  accurate as calls that cleared the floor on their own (within 2 points, smoothed, at least 30 cases), and the file
  has no red flags (an unresolved severe conflict, a source trusted below 0.80, a missing key document). Otherwise the
  file goes to a human and the trace says why.
- **Policy recommendations**: rules and thresholds repeatedly blamed, raised as `PENDING_HUMAN_APPROVAL`.
- A `LEARNING` entry records what changed and why.

## 9. Narrator (`glassbox/narrator`)

The template explanation is built only from trace fields. The guard checks any text (template or LLM) against the trace:
the verdict is stated and no other verdict is invented, every number matches a trace value within the rounding used,
every rule id and provider exists in this decision, and no promises ("guaranteed", "risk-free"). An LLM rewrite that fails
is discarded and the reasons are returned. The LLM is off by default (no key, no cost).

`GET /decisions/{id}/narrative/guard-test` proves the guard works on any decision: it plants an invented amount, an
invented probability, a promise, a made-up rule, a provider outside the file and a wrong verdict into the explanation,
and shows the guard catching each one.

## 10. Serving (`glassbox/api`, `glassbox/web`)

`GlassBoxService` owns one engine, one learning loop and one ledger, behind a lock; FastAPI exposes it, and the website
is a dependency-free single-page app over the same JSON API. `make seed` (also run in the Docker build) walks 14 live
months to give the site a realistic history, learned state and curated demo cases.

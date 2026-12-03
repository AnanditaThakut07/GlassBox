# DecisionTrace schema (`glassbox.trace/v1`)

One JSON document per decision, defined in `glassbox/trace/schema.py` (Pydantic). Fetch one with
`GET /decisions/{trace_id}`.

| Field | Type | Meaning |
|---|---|---|
| `trace_id` | string | `DT-{application_id}-{hash}`; the hash covers the application, evidence date, every component version and `inputs_digest`, so identical inputs give the same id and different evidence never does |
| `inputs_digest` | string | SHA-256 of the canonical JSON of the application and every provider record the engine saw |
| `schema_version` | string | `glassbox.trace/v1` |
| `application_id`, `decided_at`, `product`, `requested_amount` | | what was decided and when |
| `versions` | object | `engine`, `model` (+ segment-overlay version), `policy`, `decision_config`, `source_trust`, `confidence_model` |

## 1. Evidence used: `evidence_used[]`

| Field | Meaning |
|---|---|
| `fact_id`, `field`, `value` | the claim |
| `source`, `provider`, `record_id` | where it came from |
| `observed_at`, `freshness_days`, `is_stale` | when |
| `self_declared` | true for the application form |
| `source_reliability`, `effective_reliability` | learned trust in the provider, and after staleness discounting |
| `resolution_role` | `SUPPORTING` (in the winning cluster), `REJECTED` (outvoted), `CONTEXT` |
| `model_weight`, `via_features` | signed log-odds this fact pushed onto the risk score (TreeSHAP mapped through feature lineage) |

`resolved_fields[]` gives, per field: the value used, the `conservative_value`, `status`
(`AGREED`, `SINGLE_SOURCE`, `RESOLVED`, `UNRESOLVED`, …), supporting and rejected fact ids, belief confidence and rationale.

## 2. Reasoning path: `reasoning_path[]`

Ordered steps (`ingest`, `resolve`, `detect`, `score`, `explain`, `policy`, `synthesize`, …, ending with step 9
`SELF_AUDIT_GATE`, which records whether the engine's own value-of-information and conflict audit overrode the verdict) with a summary, the ids
of the facts, conflicts and rules each step consumed (`inputs`) and its outputs. `model_explanation[]` lists every
feature contribution.

## 3. Uncertainty: `uncertainty`

| Field | Meaning |
|---|---|
| `risk`, `risk_low`, `risk_high` | calibrated P(60+ DPD in 6 months) and its band |
| `ensemble_std` | disagreement across the bootstrap ensemble |
| `conformal_set` | Mondrian conformal prediction set at 80 % coverage (`GOOD`, `BAD`, or ambiguous) |
| `novelty_percentile` | how unusual the applicant is versus training data |
| `structural_confidence`, `penalties` | rule-of-thumb confidence and each multiplicative evidence-quality penalty |
| `learned_adjustment` | segment overlay applied and learned-confidence details, once learning has happened |
| `confidence_inputs` | the features the learned confidence model uses (recorded so it can be retrained from the ledger) |

## 4. Conflicting evidence: `conflicts[]`

`conflict_id`, `kind` (`SOURCE_DISAGREEMENT` or `INVARIANT_BREAK`), `code`, `field`, `claims[]` (provider, value,
effective reliability), `discrepancy`, `severity`, `status`, `chosen_provider`, `rationale`, and `decision_critical`
(would resolving it the other way change the verdict?).

`missing_information[]`: `source`, `field`, `reason` (`CONSENT_NOT_GRANTED`, `STALE`, …), `required_by`,
`severity`, `request_action`, `could_flip_decision` and `flip_detail` from value-of-information analysis.

## 5. Policy constraints: `policy_evaluations[]`

`rule_id`, `category`, `description`, `result` (`PASS`, `FAIL`, `NOT_EVALUABLE`, `NOT_APPLICABLE`, `WAIVED`),
`effect`, `observed`, `threshold`, `fragile`, `conservative_observed`, `reason`, `condition_text`, `evidence_fields`.

## 6. Decision: `decision`

| Field | Meaning |
|---|---|
| `verdict` | final verdict |
| `automated_verdict` | what the engine would do with no human in the loop (what outcomes are scored against) |
| `decision_confidence`, `confidence_source` | P(this call turns out right) and which model produced it |
| `rationale[]`, `conditions[]`, `required_actions[]` | why, and what must happen before disbursal |
| `counter_offer_amount`, `escalation_reason` | when applicable |

When the learned confidence clears the floor but the automation guard blocks the lift, `escalation_reason` says so
("confidence 88% clears the floor, but …").

`evidence_graph` holds the graph digest (node and edge counts by type, SHA-256 of the graph).

## 7. Post-decision outcome: `post_decision_outcome`

Not part of the sealed trace: outcomes are separate `OUTCOME` ledger entries linked by `trace_id`, attached when the
trace is read. Contains the observation (`observation`, `final_decision_by`, `final_action`, `bad_6m`, `label`,
`investigated`, `findings`), the `comparison` (`outcome_class` such as `FALSE_APPROVE`, `ESCALATION_SAVED`,
`FALSE_REJECT`; `automated_correct`; `overconfident`; `risk_error`; `log_loss`) and, for wrong calls, the
`attribution` (`blame[]` with cause, blamed node, detail, counterfactual verdict and share; `interventions_tried[]`;
`provider_audit[]`).

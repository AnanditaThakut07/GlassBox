"""DecisionTrace — the machine-readable audit record of one decision.

Its sections follow the chain required by the problem statement:
evidence used -> reasoning path -> uncertainty -> conflicting evidence ->
policy constraints -> decision -> post-decision outcome.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from glassbox.evidence.facts import Conflict, MissingItem, ResolvedField
from glassbox.policy.engine import PolicyEvaluation

SCHEMA_VERSION = "glassbox.trace/v1"


class Verdict(str, Enum):
    APPROVE = "APPROVE"
    CONDITIONAL_APPROVE = "CONDITIONAL_APPROVE"
    REJECT = "REJECT"
    ESCALATE_TO_HUMAN = "ESCALATE_TO_HUMAN"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"

    @property
    def extends_credit(self) -> bool:
        return self in (Verdict.APPROVE, Verdict.CONDITIONAL_APPROVE)


class EvidenceItem(BaseModel):
    fact_id: str
    field: str
    value: Any
    source: str
    provider: Optional[str]
    record_id: str
    observed_at: Optional[str]
    freshness_days: Optional[int]
    is_stale: bool
    self_declared: bool
    source_reliability: float
    effective_reliability: float
    resolution_role: str            # SUPPORTING | REJECTED | CONTEXT
    model_weight: float = 0.0       # signed log-odds pushed onto this fact via SHAP
    via_features: list[str] = Field(default_factory=list)


class ReasoningStep(BaseModel):
    step: int
    name: str
    summary: str
    inputs: list[str] = Field(default_factory=list)   # ids of facts/conflicts/rules consumed
    outputs: dict[str, Any] = Field(default_factory=dict)


class Uncertainty(BaseModel):
    risk: float
    risk_low: float
    risk_high: float
    ensemble_std: float
    conformal_set: str
    novelty_percentile: float
    structural_confidence: float
    penalties: dict[str, float]       # multiplicative evidence-quality factors applied
    learned_adjustment: Optional[dict[str, Any]] = None   # set once the confidence model / overlays have learned
    confidence_inputs: dict[str, float] = Field(default_factory=dict)  # features the learned confidence model uses


class DecisionBlock(BaseModel):
    verdict: Verdict
    automated_verdict: Verdict        # what the engine would do with no human in the loop
    decision_confidence: float        # P(this decision turns out correct)
    confidence_source: str            # "structural-v1" or the learned model version
    rationale: list[str]
    conditions: list[str] = Field(default_factory=list)
    counter_offer_amount: Optional[float] = None
    escalation_reason: Optional[str] = None
    required_actions: list[str] = Field(default_factory=list)


class Versions(BaseModel):
    engine: str
    model: str
    policy: str
    decision_config: str
    source_trust: str
    confidence_model: str


class DecisionTrace(BaseModel):
    trace_id: str
    schema_version: str = SCHEMA_VERSION
    application_id: str
    decided_at: str
    product: str
    requested_amount: float
    versions: Versions
    evidence_used: list[EvidenceItem]
    resolved_fields: list[ResolvedField]
    reasoning_path: list[ReasoningStep]
    uncertainty: Uncertainty
    conflicts: list[Conflict]
    missing_information: list[MissingItem]
    policy_evaluations: list[PolicyEvaluation]
    decision: DecisionBlock
    model_explanation: list[dict[str, Any]]
    inputs_digest: Optional[str] = None      # SHA-256 of the application + every provider record decided on
    evidence_graph: Optional[dict[str, Any]] = None
    post_decision_outcome: Optional[dict[str, Any]] = None   # attached from the ledger when known

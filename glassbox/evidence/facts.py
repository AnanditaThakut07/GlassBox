"""Core evidence types: facts with provenance, conflicts, missing information."""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

    @property
    def rank(self) -> int:
        return ["LOW", "MEDIUM", "HIGH", "CRITICAL"].index(self.value)


class Provenance(BaseModel):
    """Where a fact came from, and how fresh and trustworthy that origin is."""

    record_id: str
    source: str                      # e.g. credit_bureau
    provider: Optional[str]          # e.g. bureau_beta
    observed_at: Optional[str]       # date the provider produced the data
    freshness_days: Optional[int]    # age of the data at decision time
    max_fresh_days: Optional[int]    # after this the data is considered stale
    is_stale: bool = False
    self_declared: bool = False


class Fact(BaseModel):
    """A single claim about the applicant, made by one provider."""

    fact_id: str
    field: str                       # canonical field, e.g. monthly_income
    value: Any
    raw_field: str                   # field name in the provider payload
    provenance: Provenance
    source_reliability: float        # provider trust (posterior mean) at decision time
    effective_reliability: float     # trust after freshness discount


class Claim(BaseModel):
    fact_id: str
    provider: Optional[str]
    value: Any
    effective_reliability: float


class ResolutionStatus(str, Enum):
    AGREED = "AGREED"            # all sources agree within tolerance
    SINGLE_SOURCE = "SINGLE_SOURCE"
    RESOLVED = "RESOLVED"        # sources disagree, one side clearly more trustworthy
    UNRESOLVED = "UNRESOLVED"    # sources disagree and trust does not separate them


class ResolvedField(BaseModel):
    """The engine's working belief about one field, and how it got there."""

    field: str
    value: Any
    status: ResolutionStatus
    supporting_fact_ids: list[str]
    rejected_fact_ids: list[str] = Field(default_factory=list)
    conservative_value: Any = None   # risk-averse alternative when sources disagree
    belief_confidence: float = 1.0   # how sure we are this value is right (0..1)
    rationale: str = ""


class Conflict(BaseModel):
    conflict_id: str
    kind: str                        # SOURCE_DISAGREEMENT | INVARIANT_BREAK
    code: str                        # e.g. CNF_MONTHLY_INCOME, INV06_DOC_MIRRORS_DECLARATION
    field: Optional[str]
    claims: list[Claim]
    discrepancy: Optional[float]     # relative gap between the extreme claims
    severity: Severity
    status: ResolutionStatus
    chosen_provider: Optional[str] = None
    rationale: str
    decision_critical: Optional[bool] = None   # would resolving it the other way change the verdict?


class MissingItem(BaseModel):
    missing_id: str
    source: str
    field: Optional[str]
    reason: str                      # e.g. CONSENT_NOT_GRANTED, STALE
    required_by: str                 # requirement id from the evidence policy
    severity: Severity
    request_action: str              # what a human/ops should ask for
    could_flip_decision: Optional[bool] = None   # filled by the decision engine (value of information)
    flip_detail: Optional[str] = None


class EvidenceBundle(BaseModel):
    application_id: str
    as_of: str
    facts: list[Fact]
    resolved: dict[str, ResolvedField]
    conflicts: list[Conflict]
    missing: list[MissingItem]
    unavailable_sources: list[str]

    def value(self, field: str, default: Any = None) -> Any:
        rf = self.resolved.get(field)
        return default if rf is None else rf.value

    def fact(self, fact_id: str) -> Fact:
        return next(f for f in self.facts if f.fact_id == fact_id)

# GlassBox

**A self-auditing AI decision engine.** GlassBox doesn't just say `APPROVE`.
Every decision ships with a machine-readable audit trail:

```
Evidence used → Reasoning path → Uncertainty → Conflicting evidence → Policy constraints → Decision → Post-decision outcome
```

When real outcomes arrive, GlassBox compares them with what it predicted, works out *which part of the decision* was wrong,
and updates how much it trusts its sources and its own confidence for future decisions.

Built for **SNH'26 — SNH-AI-05: TrustChain AI (Self-Auditing AI Decision Engine)**, applied to retail loan underwriting.

> 🚧 Work in progress — built phase by phase.

## Quickstart

```bash
make setup
make test
```

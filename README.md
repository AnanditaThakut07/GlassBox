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

## The world GlassBox decides in

GlassBox is demonstrated on **retail loan underwriting** (personal and home loans, INR). Real underwriting
never sees one clean row: it sees a bundle of evidence from independent providers, each of which can be
wrong in its own way. The synthetic world (`glassbox/world/`) reproduces that:

| Source | Providers | How it can mislead |
|---|---|---|
| Application form | self-declared | inflated income, understated existing EMIs |
| Credit bureau | `bureau_alpha`, `bureau_beta` | stale reports that predate recent delinquencies, thin files |
| Bank statement (account aggregator) | `aa_gateway_1`, `aa_gateway_2` | consent withheld — more often by applicants who lie |
| Income proof | `payroll_api`, `salary_slip_upload`, `itr_parser` | forged slips, year-old ITRs |
| Employer verification | `hr_verify_api`, `manual_call`, `gig_platform_api` | false confirmations of employment |
| KYC | `ekyc_service`, `video_kyc` | missed synthetic identities |
| Property valuation | `valuer_north`, `valuer_south`, `valuer_east` | inflated valuations |

Provider reliability is **hidden** (`world_config.yaml`) and the live stream contains **regime shifts** — a forged
salary-slip ring, a valuer that starts inflating, a gig-economy shock. The engine is never told about them; it has to
discover them from post-decision outcomes. Because the generator knows the truth, we can measure whether it does.

```bash
make data   # ~14.5k applications, ~100k provider records, 6-month outcomes
```

## Quickstart

```bash
make setup
make test
```

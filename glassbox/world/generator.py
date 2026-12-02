"""Synthetic multi-source lending world.

Generates loan applications the way a real underwriting desk sees them: not as
one clean row, but as a bundle of records from independent providers (the
application form, a credit bureau, bank statements via an account aggregator,
income proof, employer verification, KYC and property valuation). Providers
have *hidden* behaviour — some lie, some go stale, some fail to respond — and
the hidden truth decides whether the borrower later goes bad.

Outputs (in ``data/generated/``):

* ``applications.csv``   – what the lender knows about the loan request itself
* ``source_records.jsonl`` – one record per (application, provider) with
  provenance metadata; this is the ONLY evidence the engine sees
* ``ground_truth.csv``   – hidden truth + outcome; used only to simulate the
  arrival of post-decision outcomes and to evaluate the engine
* ``world_meta.json``    – summary of the generated world

Run: ``python -m glassbox.world.generator``
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = Path(__file__).with_name("world_config.yaml")
OUT_DIR = ROOT / "data" / "generated"

OUTCOME_HORIZON_MONTHS = 6  # target: 60+ DPD within 6 months of disbursal


def load_world_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    with open(path) as fh:
        return yaml.safe_load(fh)


def emi(principal: float, annual_rate_pct: float, tenure_months: int) -> float:
    """Standard equated monthly instalment."""
    r = annual_rate_pct / 1200.0
    if r == 0:
        return principal / tenure_months
    f = (1 + r) ** tenure_months
    return principal * r * f / (f - 1)


@dataclass
class Application:
    """One generated application with its hidden truth and provider records."""

    app: dict[str, Any]
    truth: dict[str, Any]
    records: list[dict[str, Any]]


class LendingWorld:
    def __init__(self, config: dict[str, Any] | None = None):
        self.cfg = config or load_world_config()
        self.rng = np.random.default_rng(self.cfg["seed"])
        self.providers = self.cfg["providers"]
        self._record_seq = 0

    # ------------------------------------------------------------------ helpers
    def _choice(self, options: dict[Any, float]) -> Any:
        keys = list(options)
        probs = np.array([options[k] for k in keys], dtype=float)
        return keys[self.rng.choice(len(keys), p=probs / probs.sum())]

    def _pick_provider(self, source: str, employment: str) -> str | None:
        cands = {
            name: p.get("share", 1.0)
            for name, p in self.providers.items()
            if p["source"] == source and employment in p.get("applies_to", [employment])
        }
        return self._choice(cands) if cands else None

    def _lag(self, provider: str) -> int:
        lo, hi = self.providers[provider]["lag_days"]
        return int(self.rng.integers(lo, hi + 1))

    def _record(self, app: dict, source: str, provider: str | None, status: str,
                payload: dict | None = None, lag_days: int = 0) -> dict[str, Any]:
        self._record_seq += 1
        observed = pd.Timestamp(app["application_date"]) - pd.Timedelta(days=lag_days)
        return {
            "record_id": f"REC{self._record_seq:08d}",
            "application_id": app["application_id"],
            "source": source,
            "provider": provider,
            "status": status,  # RECEIVED | NOT_AVAILABLE | NOT_APPLICABLE
            "observed_at": observed.strftime("%Y-%m-%d") if status == "RECEIVED" else None,
            "payload": payload or {},
        }

    @staticmethod
    def _shift_active(shift: dict, split: str, live_idx: int) -> bool:
        return split == "live" and live_idx >= shift["from_live_month"]

    # ----------------------------------------------------------- one applicant
    def make_application(self, app_id: str, app_date: pd.Timestamp, split: str,
                         cohort: str, live_idx: int) -> Application:
        rng, pop = self.rng, self.cfg["population"]
        shifts = self.cfg["regime_shifts"]

        employment = self._choice(pop["employment_mix"])
        city_tier = int(self._choice(pop["city_tier_mix"]))
        product = "HOME" if rng.random() < pop["home_loan_share"] else "PERSONAL"
        age = int(np.clip(rng.normal(36 if employment != "GIG" else 29, 8), 21, 62))

        tier_mult = {1: 1.15, 2: 0.95, 3: 0.8}[city_tier]
        true_income = float(pop["median_monthly_income"][employment] * tier_mult
                            * rng.lognormal(0, pop["income_sigma"][employment]))
        true_income = round(max(true_income, 12000), -2)

        true_existing_emi = 0.0 if rng.random() < 0.35 else round(true_income * rng.uniform(0.04, 0.38), -2)

        # Credit history
        base_score = rng.normal(722 if employment == "SALARIED" else 700, 55)
        true_dpd = int(rng.poisson(0.25 if base_score > 700 else 0.9))
        true_bureau_score = int(np.clip(base_score - 18 * true_dpd, 300, 900))
        true_enquiries = int(rng.poisson(1.2 + (0.8 if true_existing_emi > 0 else 0)))
        true_bounces = int(rng.poisson(0.15 + 0.5 * true_dpd + (0.4 if employment == "GIG" else 0)))

        identity_fraud = bool(rng.random() < pop["identity_fraud_rate"])
        hidden_unemployed = bool(employment == "SALARIED" and rng.random() < pop["hidden_unemployment_rate"])
        if identity_fraud:  # synthetic identities look clean on paper
            true_bureau_score = int(np.clip(rng.normal(745, 30), 300, 900))
            true_dpd, true_bounces = 0, 0

        # Loan request
        if product == "HOME":
            true_property_value = round(true_income * rng.uniform(30, 85), -3)
            ltv_req = rng.uniform(0.55, 0.9)
            requested_amount = round(true_property_value * ltv_req, -3)
            tenure = int(rng.choice([180, 240, 300]))
            rate = round(float(np.clip(8.4 + (780 - true_bureau_score) / 120 + rng.normal(0, 0.25), 8.25, 12.5)), 2)
        else:
            true_property_value = None
            requested_amount = round(true_income * rng.uniform(3, 15), -3)
            tenure = int(rng.choice([24, 36, 48, 60]))
            rate = round(float(np.clip(11 + (780 - true_bureau_score) / 45 + rng.normal(0, 0.6), 10.5, 24)), 2)
        new_emi = round(emi(requested_amount, rate, tenure), 0)
        true_foir = (true_existing_emi + new_emi) / true_income
        true_ltv = requested_amount / true_property_value if true_property_value else None

        # Applicant honesty
        inflates_income = bool(rng.random() < pop["income_inflation_rate"][employment])
        lo, hi = pop["income_inflation_factor"]
        declared_income = round(true_income * (rng.uniform(lo, hi) if inflates_income else 1.0), -2)
        understates_emi = bool(true_existing_emi > 0 and rng.random() < pop["emi_understatement_rate"])
        declared_emi = round(true_existing_emi * (rng.uniform(0.0, 0.5) if understates_emi else 1.0), -2)

        # True outcome
        dm = self.cfg["default_model"]
        logit = (dm["intercept"]
                 + dm["bureau_score_per_60_below_650"] * (650 - true_bureau_score) / 60
                 + dm["foir_coef"] * (true_foir - 0.45)
                 + dm["dpd_coef"] * true_dpd
                 + dm["bounce_coef"] * true_bounces
                 + dm["enquiry_coef"] * true_enquiries
                 + dm["employment"][employment]
                 + (dm["ltv_coef"] * (true_ltv - 0.75) if true_ltv else 0.0)
                 + (dm["identity_fraud"] if identity_fraud else 0.0)
                 + (dm["hidden_unemployment"] if hidden_unemployed else 0.0))
        gig_shock = shifts["gig_economy_shock"]
        if employment == "GIG" and self._shift_active(gig_shock, split, live_idx):
            logit += gig_shock["logit_shift"]
        pd_true = 1 / (1 + math.exp(-logit))
        defaulted = bool(rng.random() < pd_true)
        bad_month = int(rng.integers(2, OUTCOME_HORIZON_MONTHS + 1)) if defaulted else None
        outcome_date = app_date + pd.DateOffset(months=bad_month or OUTCOME_HORIZON_MONTHS)

        app = {
            "application_id": app_id,
            "split": split,
            "cohort": cohort,
            "live_month_index": live_idx,
            "application_date": app_date.strftime("%Y-%m-%d"),
            "product": product,
            "requested_amount": requested_amount,
            "tenure_months": tenure,
            "interest_rate": rate,
            "new_emi": new_emi,
        }

        flags: dict[str, bool] = {
            "income_inflated": inflates_income,
            "emi_understated": understates_emi,
            "slip_forged": False,
            "valuation_inflated": False,
            "bureau_stale": False,
            "employer_false_confirm": False,
            "kyc_missed_fraud": False,
        }
        records = self._provider_records(
            app, employment, city_tier, age, product, true_income, declared_income,
            true_existing_emi, declared_emi, true_bureau_score, true_dpd, true_enquiries,
            true_bounces, identity_fraud, hidden_unemployed, true_property_value,
            inflates_income, split, live_idx, flags,
        )

        truth = {
            "application_id": app_id,
            "employment_type": employment,
            "true_monthly_income": true_income,
            "true_existing_emi": true_existing_emi,
            "true_bureau_score": true_bureau_score,
            "true_dpd_12m": true_dpd,
            "true_enquiries_6m": true_enquiries,
            "true_bounces_6m": true_bounces,
            "true_employed": not hidden_unemployed,
            "identity_fraud": identity_fraud,
            "true_property_value": true_property_value,
            "true_ltv": round(true_ltv, 4) if true_ltv else None,
            "true_foir": round(true_foir, 4),
            "pd_true": round(pd_true, 5),
            "bad_6m": defaulted,
            "bad_month": bad_month,
            "outcome_date": outcome_date.strftime("%Y-%m-%d"),
            "shadow_trackable": bool(rng.random() < 0.35),  # bureau-based reject inference
            **flags,
        }
        return Application(app, truth, records)

    # ---------------------------------------------------------- provider layer
    def _provider_records(self, app, employment, city_tier, age, product, true_income,
                          declared_income, true_emi, declared_emi, score, dpd, enquiries,
                          bounces, identity_fraud, unemployed, property_value,
                          inflates, split, live_idx, flags) -> list[dict[str, Any]]:
        rng, P = self.rng, self.providers
        shifts = self.cfg["regime_shifts"]
        recs: list[dict[str, Any]] = []

        # 1. Application form — always present, self-declared
        form = {
            "declared_monthly_income": declared_income,
            "declared_existing_emi": declared_emi,
            "employment_type": employment,
            "employer_name": None if employment != "SALARIED" else f"EMP-{rng.integers(1000, 9999)}",
            "age": age,
            "city_tier": city_tier,
        }
        if product == "HOME":
            form["declared_property_value"] = round(property_value * rng.uniform(1.0, 1.22), -3)
        recs.append(self._record(app, "application_form", "application_form", "RECEIVED", form, 0))

        # 2. Credit bureau
        prov = self._pick_provider("credit_bureau", employment)
        cfg = P[prov]
        thin = rng.random() < cfg["thin_file_rate"] * (2.5 if employment == "GIG" or age < 25 else 1)
        if thin:
            recs.append(self._record(app, "credit_bureau", prov, "NOT_AVAILABLE",
                                     {"reason": "NO_HIT_THIN_FILE"}))
        else:
            stale = rng.random() < cfg["stale_rate"]
            lag = int(rng.integers(95, 200)) if stale else self._lag(prov)
            obs_score, obs_dpd, obs_emi = score, dpd, true_emi
            if stale and (dpd > 0 or true_emi > 0):
                # old report predates recent delinquencies and newer loans
                obs_dpd = max(0, dpd - int(rng.integers(1, 3)))
                obs_score = min(900, score + 18 * (dpd - obs_dpd) + int(rng.integers(5, 25)))
                obs_emi = round(true_emi * rng.uniform(0.3, 0.8), -2)
                flags["bureau_stale"] = True
            recs.append(self._record(app, "credit_bureau", prov, "RECEIVED", {
                "bureau_score": int(np.clip(obs_score + rng.normal(0, cfg["score_noise"]), 300, 900)),
                "dpd_events_12m": int(obs_dpd),
                "reported_existing_emi": float(obs_emi),
                "enquiries_6m": int(enquiries),
                "active_loans": int(0 if true_emi == 0 else rng.integers(1, 4)),
            }, lag))

        # 3. Bank statement (account aggregator)
        prov = self._pick_provider("bank_statement", employment)
        cfg = P[prov]
        miss = cfg["missing_rate_if_inflating"] if inflates else cfg["missing_rate"]
        if rng.random() < miss:
            recs.append(self._record(app, "bank_statement", prov, "NOT_AVAILABLE",
                                     {"reason": "CONSENT_NOT_GRANTED"}))
        else:
            noise = cfg["income_noise"][employment]
            recs.append(self._record(app, "bank_statement", prov, "RECEIVED", {
                "avg_monthly_inflow": round(true_income * max(0.3, rng.normal(1.0, noise)), -2),
                "emi_debits_monthly": round(true_emi * max(0.0, rng.normal(1.0, 0.04)), -2),
                "bounce_count_6m": int(bounces),
                "months_covered": int(rng.choice([3, 6, 6, 12])),
            }, self._lag(prov)))

        # 4. Income proof
        prov = self._pick_provider("income_proof", employment)
        cfg = P[prov]
        miss_rate = cfg["missing_rate"] * (3.5 if employment == "GIG" else 1)
        if rng.random() < miss_rate:
            recs.append(self._record(app, "income_proof", prov, "NOT_AVAILABLE",
                                     {"reason": "DOCUMENT_NOT_SUBMITTED"}))
        else:
            forge_rate = cfg["forge_rate_among_inflators"]
            ring = shifts["forged_slip_ring"]
            if prov == ring["provider"] and self._shift_active(ring, split, live_idx):
                forge_rate = ring["forge_rate_among_inflators"]
            forged = inflates and rng.random() < forge_rate
            flags["slip_forged"] = bool(forged)
            value = declared_income * rng.normal(1.0, 0.01) if forged else true_income * rng.normal(1.0, cfg["noise"])
            recs.append(self._record(app, "income_proof", prov, "RECEIVED", {
                "verified_monthly_income": round(value, -2),
                "document_type": {"payroll_api": "PAYROLL", "salary_slip_upload": "SALARY_SLIP",
                                  "itr_parser": "ITR"}[prov],
            }, self._lag(prov)))

        # 5. Employer / platform verification
        prov = self._pick_provider("employer_verification", employment)
        if prov is None:
            recs.append(self._record(app, "employer_verification", None, "NOT_APPLICABLE",
                                     {"reason": "SELF_EMPLOYED"}))
        else:
            cfg = P[prov]
            if rng.random() < cfg["missing_rate"]:
                recs.append(self._record(app, "employer_verification", prov, "NOT_AVAILABLE",
                                         {"reason": "NO_RESPONSE"}))
            else:
                employed = True
                if unemployed:
                    employed = bool(rng.random() < cfg["false_confirm_rate"])
                    flags["employer_false_confirm"] = employed
                recs.append(self._record(app, "employer_verification", prov, "RECEIVED", {
                    "employment_confirmed": employed,
                }, self._lag(prov)))

        # 6. KYC
        prov = self._pick_provider("kyc", employment)
        cfg = P[prov]
        if rng.random() < cfg["missing_rate"]:
            recs.append(self._record(app, "kyc", prov, "NOT_AVAILABLE", {"reason": "SERVICE_TIMEOUT"}))
        else:
            verified = True
            if identity_fraud:
                verified = not (rng.random() < cfg["fraud_detection_rate"])
                flags["kyc_missed_fraud"] = verified
            recs.append(self._record(app, "kyc", prov, "RECEIVED", {
                "identity_verified": verified,
                "name_match_score": round(float(rng.uniform(0.9, 1.0) if verified else rng.uniform(0.3, 0.75)), 3),
            }, self._lag(prov)))

        # 7. Property valuation (home loans)
        if product == "HOME":
            prov = self._pick_provider("property_valuation", employment)
            cfg = P[prov]
            if rng.random() < cfg["missing_rate"]:
                recs.append(self._record(app, "property_valuation", prov, "NOT_AVAILABLE",
                                         {"reason": "SITE_VISIT_PENDING"}))
            else:
                inflate_rate = cfg["inflate_rate"]
                shift = shifts["valuer_east_inflation"]
                if prov == shift["provider"] and self._shift_active(shift, split, live_idx):
                    inflate_rate = shift["inflate_rate"]
                inflated = rng.random() < inflate_rate
                flags["valuation_inflated"] = bool(inflated)
                lo, hi = self.cfg["valuation_inflation_factor"]
                factor = rng.uniform(lo, hi) if inflated else rng.normal(1.0, cfg["noise"])
                recs.append(self._record(app, "property_valuation", prov, "RECEIVED", {
                    "valuation_amount": round(property_value * factor, -3),
                }, self._lag(prov)))
        else:
            recs.append(self._record(app, "property_valuation", None, "NOT_APPLICABLE",
                                     {"reason": "UNSECURED_PRODUCT"}))
        return recs

    # ---------------------------------------------------------------- the world
    def generate(self) -> tuple[pd.DataFrame, list[dict[str, Any]], pd.DataFrame]:
        cal = self.cfg["calendar"]
        apps, records, truths = [], [], []
        seq = 0
        plan = [("history", cal["history_start"], cal["history_months"], cal["history_apps_per_month"]),
                ("live", cal["live_start"], cal["live_months"], cal["live_apps_per_month"])]
        for split, start, months, per_month in plan:
            for m in range(months):
                month_start = pd.Timestamp(start) + pd.DateOffset(months=m)
                cohort = month_start.strftime("%Y-%m")
                live_idx = m if split == "live" else -1
                for _ in range(per_month):
                    seq += 1
                    day = int(self.rng.integers(0, 28))
                    a = self.make_application(f"APP{seq:06d}", month_start + pd.Timedelta(days=day),
                                              split, cohort, live_idx)
                    apps.append(a.app)
                    truths.append(a.truth)
                    records.extend(a.records)
        return pd.DataFrame(apps), records, pd.DataFrame(truths)


def write_world(out_dir: Path = OUT_DIR, config: dict[str, Any] | None = None) -> dict[str, Any]:
    world = LendingWorld(config)
    apps, records, truth = world.generate()
    out_dir.mkdir(parents=True, exist_ok=True)
    apps.to_csv(out_dir / "applications.csv", index=False)
    truth.to_csv(out_dir / "ground_truth.csv", index=False)
    with open(out_dir / "source_records.jsonl", "w") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")

    merged = apps.merge(truth, on="application_id")
    meta = {
        "n_applications": int(len(apps)),
        "n_source_records": len(records),
        "bad_rate_overall": round(float(truth["bad_6m"].mean()), 4),
        "bad_rate_by_split": merged.groupby("split")["bad_6m"].mean().round(4).to_dict(),
        "bad_rate_by_employment": merged.groupby("employment_type")["bad_6m"].mean().round(4).to_dict(),
        "tamper_rates": {k: round(float(truth[k].mean()), 4) for k in
                         ["income_inflated", "emi_understated", "slip_forged", "valuation_inflated",
                          "bureau_stale", "employer_false_confirm", "kyc_missed_fraud", "identity_fraud"]},
        "outcome_horizon_months": OUTCOME_HORIZON_MONTHS,
    }
    with open(out_dir / "world_meta.json", "w") as fh:
        json.dump(meta, fh, indent=2)
    return meta


if __name__ == "__main__":
    print(json.dumps(write_world(), indent=2))

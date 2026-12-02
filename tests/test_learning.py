"""Learning-loop components: learned confidence, segment overlay, trust updates, policy recommendations."""

from __future__ import annotations

import random
from types import SimpleNamespace

from glassbox.confidence.meta_model import BLEND_K, LearnedConfidence
from glassbox.confidence.segments import MIN_N, SegmentCalibrator
from glassbox.evidence.registry import SourceTrustRegistry
from glassbox.learning.loop import LearningLoop


def _meta(structural: float, n_conflicts: int) -> dict[str, float]:
    return {"structural_confidence": structural, "n_conflicts": n_conflicts, "risk": 0.08, "extends_credit": 1}


def test_untrained_confidence_falls_back_to_structural():
    conf, info = LearnedConfidence().predict(_meta(0.91, 0))
    assert conf == 0.91 and info["method"] == "structural"


def test_learned_confidence_picks_up_a_signal_the_structural_score_misses():
    rng = random.Random(0)
    metas, correct = [], []
    for _ in range(600):
        c = rng.randint(0, 3)
        metas.append(_meta(0.9, c))                       # structural score blind to conflicts
        correct.append(rng.random() < (0.95 if c == 0 else 0.55))
    lc = LearnedConfidence().fit(metas, correct, update_id="T1")
    assert lc.is_trained and lc.n_train == 600 and lc.version.startswith("learned-conf-T1-n600")
    clean, info = lc.predict(_meta(0.9, 0))
    messy, _ = lc.predict(_meta(0.9, 3))
    assert clean > messy
    assert info["learned_weight"] == round(600 / (600 + BLEND_K), 3)


def test_learned_confidence_needs_enough_varied_outcomes():
    lc = LearnedConfidence().fit([_meta(0.9, 0)] * 30, [True] * 30)
    assert not lc.is_trained


def test_segment_overlay_raises_risk_where_defaults_outrun_predictions():
    cal = SegmentCalibrator()
    for i in range(150):
        cal.observe("PERSONAL/GIG", 0.06, i % 5 == 0)     # 20 % observed vs 6 % predicted
        cal.observe("HOME/SALARIED", 0.04, i % 25 == 0)   # 4 % observed vs 4 % predicted
    for i in range(MIN_N - 1):
        cal.observe("HOME/GIG", 0.05, True)               # too few to act on
    shifts = cal.refit("U001")
    assert shifts["PERSONAL/GIG"] > 0.5
    assert "HOME/SALARIED" not in shifts and "HOME/GIG" not in shifts
    adjusted, note = cal.adjust("PERSONAL/GIG", {"risk": 0.06, "risk_low": 0.04, "risk_high": 0.09})
    assert adjusted["risk"] > 0.06 and note["raw_risk"] == 0.06 and note["overlay_version"] == "overlay-U001"
    same, none = cal.adjust("HOME/SALARIED", {"risk": 0.04, "risk_low": 0.03, "risk_high": 0.05})
    assert same["risk"] == 0.04 and none is None


def _loop() -> LearningLoop:
    engine = SimpleNamespace(registry=SourceTrustRegistry(), risk_overlay=None, confidence_model=None)
    return LearningLoop(engine, ledger=None, learn_confidence=False, learn_segments=False)


def test_audits_lower_trust_in_a_provider_caught_lying():
    loop = _loop()
    reg = loop.engine.registry
    before_slip, before_payroll = reg.reliability("salary_slip_upload"), reg.reliability("payroll_api")
    for _ in range(40):
        loop.pending_audits.append({"audit": [{"provider": "salary_slip_upload", "correct": False},
                                              {"provider": "payroll_api", "correct": True}],
                                    "weight": 1.0, "at": "2024-07-01", "trace_id": "T"})
    summary = loop.update("2024-07-31")
    assert reg.reliability("salary_slip_upload") < before_slip - 0.1
    assert reg.reliability("payroll_api") >= before_payroll - 0.01
    assert summary["trust_changes"]["salary_slip_upload"]["evidence_against"] == 40.0
    assert loop.pending_audits == []


def test_policy_recommendations_are_raised_but_never_applied():
    loop = _loop()
    for i in range(25):
        loop.attributions.append({"trace_id": f"T{i}", "blame": [
            {"node": "rule:P002_MIN_BUREAU_SCORE", "cause": "POLICY_TOO_STRICT", "share": 1.0}]})
    for i in range(5):
        loop.attributions.append({"trace_id": f"S{i}", "blame": [
            {"node": "rule:P005_MAX_LTV", "cause": "POLICY_TOO_STRICT", "share": 1.0}]})
    recs = loop.policy_recommendations(min_cases=20)
    assert [r["rule"] for r in recs] == ["rule:P002_MIN_BUREAU_SCORE"]
    assert recs[0]["cases"] == 25 and recs[0]["status"] == "PENDING_HUMAN_APPROVAL"
    assert len(recs[0]["example_traces"]) == 3

"""GlassBox HTTP API.

Run:  make api   (uvicorn glassbox.api.main:app --reload)
Docs: http://localhost:8000/docs
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import os

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from glassbox.api.composer import ApplicantSpec, compose
from glassbox.api.service import GlassBoxService, NotFound

WEB_DIR = Path(__file__).resolve().parents[1] / "web"

ENTRY_TYPES = {"TRACE", "OUTCOME", "LEARNING"}


class DecisionRequest(BaseModel):
    application_id: Optional[str] = Field(None, description="an application from the synthetic world")
    application: Optional[dict[str, Any]] = Field(None, description="or a full application record")
    records: Optional[list[dict[str, Any]]] = Field(None, description="provider records for `application`")
    as_of: Optional[str] = None
    narrate: bool = True


class WhatIfRequest(BaseModel):
    overrides: dict[str, Any] = Field(default_factory=dict, description="evidence field -> hypothetical value")
    waivers: list[str] = Field(default_factory=list, description="policy rule ids to waive")
    config: dict[str, float] = Field(default_factory=dict, description="decision thresholds to move")


class OutcomeRequest(BaseModel):
    trace_id: str
    bad_6m: Optional[bool] = Field(None, description="omit to observe the simulated real-world outcome")
    final_action: Optional[str] = Field(None, description="BOOKED | DECLINED | WITHDRAWN")
    observed_at: Optional[str] = None
    findings: Optional[dict[str, Any]] = None


class LearningRequest(BaseModel):
    as_of: Optional[str] = None


def create_app(service: GlassBoxService | None = None) -> FastAPI:
    app = FastAPI(title="GlassBox", version="1.0",
                  description="Self-auditing decision engine: every decision ships with its evidence, reasoning, "
                              "uncertainty, conflicts, policy checks and a tamper-evident audit trail, and the "
                              "engine learns from the outcomes it is later shown.")
    state: dict[str, GlassBoxService] = {}

    def svc() -> GlassBoxService:
        if "s" not in state:
            state["s"] = service or GlassBoxService.from_artifacts()
        return state["s"]

    def guard(fn, *args, **kwargs):
        try:
            with svc().lock:                    # one engine, one ledger: serialise access
                return fn(*args, **kwargs)
        except NotFound as e:
            raise HTTPException(404, str(e.args[0]))
        except ValueError as e:
            raise HTTPException(422, str(e))

    # the website may be hosted separately (e.g. Vercel) and call this API cross-origin
    origins = [o.strip() for o in os.environ.get("GLASSBOX_CORS_ORIGINS", "*").split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"],
                       allow_headers=["Content-Type"], allow_credentials=False)

    @app.middleware("http")
    async def revalidate_site(request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"      # always pick up a new deploy
        return response

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB_DIR / "index.html")

    if (WEB_DIR / "static").exists():
        app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")

    @app.get("/health")
    def health() -> dict[str, Any]:
        s = svc()
        return {"status": "ok", "engine": s.engine.config_version, "model": s.engine.model.version, "ledger_entries": s.ledger.count(),
                "thresholds": {k: s.engine.config[k] for k in ("approve_max_risk", "reject_min_risk",
                                                                 "min_auto_confidence")}}

    @app.get("/applications")
    def applications(limit: int = Query(20, le=500), offset: int = 0, product: Optional[str] = None):
        return svc().list_applications(limit, offset, product)

    @app.post("/decisions")
    def decide(req: DecisionRequest) -> dict[str, Any]:
        s = svc()
        before = s.ledger.count("TRACE")
        tr = guard(s.decide, req.application_id, req.application, req.records, req.as_of)
        out = {"trace_id": tr.trace_id, "newly_recorded": s.ledger.count("TRACE") > before, "application_id": tr.application_id,
               "verdict": tr.decision.verdict.value, "automated_verdict": tr.decision.automated_verdict.value,
               "decision_confidence": tr.decision.decision_confidence, "risk": tr.uncertainty.risk,
               "trace": tr.model_dump(mode="json")}
        if req.narrate:
            out["narrative"] = guard(s.narrative, tr.trace_id, False)
        return out

    @app.post("/applicants")
    def applicant(spec: ApplicantSpec) -> dict[str, Any]:
        """Build an applicant from friendly inputs (inject conflicts, drop documents) and decide it."""
        a, recs = compose(spec)
        return decide(DecisionRequest(application=a, records=recs))

    @app.get("/demo/cases")
    def demo_cases():
        return svc().demo_cases()

    @app.get("/stats")
    def stats():
        return guard(svc().stats)

    @app.get("/decisions")
    def list_decisions(limit: int = Query(50, le=500), offset: int = 0):
        return guard(svc().ledger.list_traces, limit, offset)

    @app.get("/decisions/field")
    def decision_field() -> dict[str, Any]:
        """Every decision on record (risk, confidence, outcome, blamed cause) for the ledger visualisation."""
        return guard(svc().decision_field)

    @app.get("/decisions/{trace_id}")
    def get_decision(trace_id: str) -> dict[str, Any]:
        return guard(svc().get_trace, trace_id).model_dump(mode="json")

    @app.get("/decisions/{trace_id}/narrative")
    def narrative(trace_id: str, llm: bool = False) -> dict[str, Any]:
        return guard(svc().narrative, trace_id, llm)

    @app.get("/decisions/{trace_id}/graph")
    def graph(trace_id: str, format: str = Query("json", pattern="^(json|html)$")):
        if format == "html":
            from glassbox.graph.render import render_html
            _, g = guard(svc().graph, trace_id)
            return HTMLResponse(render_html(g))
        return guard(svc().graph_json, trace_id)

    @app.post("/decisions/{trace_id}/what-if")
    def what_if(trace_id: str, req: WhatIfRequest) -> dict[str, Any]:
        return guard(svc().what_if, trace_id, req.overrides, req.waivers, req.config)

    @app.post("/outcomes")
    def outcome(req: OutcomeRequest) -> dict[str, Any]:
        return guard(svc().record_outcome, req.trace_id, req.bad_6m, req.final_action, req.observed_at,
                     req.findings)

    @app.post("/learning/update")
    def learning_update(req: LearningRequest) -> dict[str, Any]:
        return guard(svc().learning_update, req.as_of)

    @app.get("/learning/metrics")
    def learning_metrics() -> dict[str, Any]:
        return guard(svc().learning_metrics)

    @app.get("/learning/replay")
    def learning_replay() -> dict[str, Any]:
        return svc().replay_bundle()

    @app.get("/audit/verify")
    def audit_verify() -> dict[str, Any]:
        return guard(svc().verify)

    @app.post("/audit/tamper-demo")
    def tamper_demo(seq: Optional[int] = None) -> dict[str, Any]:
        return guard(svc().tamper_demo, seq)

    @app.get("/audit/entries")
    def audit_entries(entry_type: Optional[str] = None, limit: int = Query(50, le=500)):
        if entry_type and entry_type.upper() not in ENTRY_TYPES:
            raise HTTPException(422, f"entry_type must be one of {sorted(ENTRY_TYPES)}")
        return guard(svc().ledger.headers, entry_type.upper() if entry_type else None, limit)

    return app


app = create_app()

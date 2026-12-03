"""GlassBox HTTP API.

Run:  make api   (uvicorn glassbox.api.main:app --reload)
Docs: http://localhost:8000/docs
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import json
import os

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import StreamingResponse
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from glassbox.api.composer import ApplicantSpec, compose, investigation_findings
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
    investigate: bool = Field(False, description="re-verify the file (early-default review / QC audit) "
                                                 "so wrong sources can be blamed")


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

    app.add_middleware(GZipMiddleware, minimum_size=2048)

    @app.middleware("http")
    async def revalidate_site(request, call_next):
        response = await call_next(request)
        if request.url.path in ("/", "/console.html") or request.url.path.startswith(("/static/", "/assets/")):
            response.headers["Cache-Control"] = "no-cache"      # always pick up a new deploy
        return response

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/console.html", include_in_schema=False)
    def console():
        return FileResponse(WEB_DIR / "console.html")

    for folder in ("static", "assets"):
        if (WEB_DIR / folder).exists():
            app.mount(f"/{folder}", StaticFiles(directory=WEB_DIR / folder), name=folder)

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
        svc().register_truth(a["application_id"], investigation_findings(spec, recs))
        return decide(DecisionRequest(application=a, records=recs))

    @app.post("/applicants/preview")
    def applicant_preview(spec: ApplicantSpec) -> dict[str, Any]:
        """Decide a built applicant without sealing it: what the engine would do. Never written to the ledger."""
        a, recs = compose(spec)
        tr = guard(svc().preview, a, recs)
        return {"hypothetical": True, "verdict": tr.decision.verdict.value, "trace": tr.model_dump(mode="json")}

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
                     req.findings, req.investigate)

    @app.get("/decisions/{trace_id}/narrative/guard-test")
    def guard_test(trace_id: str) -> dict[str, Any]:
        """Plant lies in this decision's explanation and show the grounding guard catching each one."""
        return guard(svc().guard_demo, trace_id)

    @app.get("/decisions/{trace_id}/investigation")
    def investigation(trace_id: str) -> dict[str, Any]:
        """What re-verifying this file would establish, and which providers' claims it contradicts."""
        return guard(svc().investigation, trace_id)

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

    @app.get("/audit/checkpoint")
    def audit_checkpoint() -> dict[str, Any]:
        """Ed25519-signed statement of the chain head. Keep it: a later ledger that no longer
        contains this head proves history was rewritten."""
        return guard(svc().checkpoint)

    @app.get("/audit/proof/{trace_id}")
    def audit_proof(trace_id: str) -> dict[str, Any]:
        """Self-contained proof bundle for one decision (raw hashed text, hashes, signed checkpoint)."""
        return guard(svc().proof, trace_id)

    @app.get("/audit/export")
    def audit_export():
        """The whole ledger as JSON lines, exactly as hashed, for independent verification.
        Ends at the head of the signed checkpoint sent in the X-GlassBox-Checkpoint header."""
        s = svc()
        with s.lock:
            cp = s.checkpoint()
            upto = s.ledger.max_seq()

        def stream():
            after = 0
            while True:
                with s.lock:
                    batch = s.ledger.export_batch(after, upto)
                if not batch:
                    break
                after = json.loads(batch[-1])["seq"]
                yield "".join(batch)
        return StreamingResponse(stream(), media_type="application/x-ndjson",
                                 headers={"X-GlassBox-Entries": str(cp["entries"]), "X-GlassBox-Head": cp["head"],
                                          "Access-Control-Expose-Headers": "X-GlassBox-Entries, X-GlassBox-Head"})

    @app.get("/audit/entries")
    def audit_entries(entry_type: Optional[str] = None, limit: int = Query(50, le=500)):
        if entry_type and entry_type.upper() not in ENTRY_TYPES:
            raise HTTPException(422, f"entry_type must be one of {sorted(ENTRY_TYPES)}")
        return guard(svc().ledger.headers, entry_type.upper() if entry_type else None, limit)

    return app


app = create_app()

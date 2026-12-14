import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import AIUsage, CVProfile, Notification, Opportunity, PipelineRun
from app.database.session import get_session, initialize_database
from app.config import get_settings
from app.services.cv_service import import_cv

@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_database()
    yield


app = FastAPI(title="Opportunity Radar", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/opportunities")
def list_opportunities(source: str | None = None, category: str | None = None, min_score: int | None = None, session: Session = Depends(get_session)):
    query = select(Opportunity).order_by(Opportunity.collected_at.desc()).limit(200)
    if source:
        query = query.where(Opportunity.source == source)
    if min_score is not None:
        query = query.where(Opportunity.match_score >= min_score)
    rows = session.scalars(query).all()
    result = []
    for row in rows:
        classification = json.loads(row.classification_json) if row.classification_json else {}
        if category and classification.get("category") != category:
            continue
        best_cv = session.get(CVProfile, row.best_cv_id) if row.best_cv_id else None
        result.append({
            "id": row.id,
            "source": row.source,
            "title": row.title,
            "url": row.url,
            "status": row.status,
            "category": classification.get("category"),
            "match_score": row.match_score,
            "best_cv": best_cv.name if best_cv else None,
            "match": json.loads(row.match_json) if row.match_json else None,
            "classification": classification,
        })
    return result


@app.get("/cv-profiles")
def list_cv_profiles(session: Session = Depends(get_session)):
    rows = session.scalars(select(CVProfile).where(CVProfile.active.is_(True))).all()
    return [{"id": row.id, "name": row.name, "created_at": row.created_at} for row in rows]


@app.post("/cv-profiles", status_code=201)
async def upload_cv(name: str = Form(...), file: UploadFile = File(...), session: Session = Depends(get_session)):
    if file.content_type != "application/pdf" and Path(file.filename or "").suffix.lower() != ".pdf":
        raise HTTPException(status_code=415, detail="Upload a PDF CV.")
    try:
        row = import_cv(session, name, file.filename or "cv.pdf", await file.read(10 * 1024 * 1024 + 1))
    except (ValueError, RuntimeError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"id": row.id, "name": row.name, "created_at": row.created_at}


@app.delete("/cv-profiles/{profile_id}", status_code=204)
def delete_cv(profile_id: int, session: Session = Depends(get_session)):
    row = session.get(CVProfile, profile_id)
    if row is None:
        raise HTTPException(status_code=404, detail="CV profile not found.")
    try:
        get_settings().path_from_root(row.encrypted_file_path).unlink(missing_ok=True)
    except OSError:
        pass
    session.delete(row)
    session.commit()


@app.get("/history/notifications")
def notification_history(session: Session = Depends(get_session)):
    rows = session.scalars(select(Notification).order_by(Notification.id.desc()).limit(100)).all()
    return [{"opportunity_id": row.opportunity_id, "status": row.status, "attempts": row.attempts, "sent_at": row.sent_at, "last_error": row.last_error} for row in rows]


@app.get("/history/runs")
def pipeline_history(session: Session = Depends(get_session)):
    rows = session.scalars(select(PipelineRun).order_by(PipelineRun.id.desc()).limit(50)).all()
    return [{"id": row.id, "status": row.status, "collected": row.collected, "classified": row.classified, "notified": row.notified, "started_at": row.started_at, "completed_at": row.completed_at} for row in rows]


@app.get("/usage/gemini")
def gemini_usage(session: Session = Depends(get_session)):
    rows = session.scalars(select(AIUsage).order_by(AIUsage.id.desc()).limit(500)).all()
    return [{"model": row.model, "request_type": row.request_type, "request_count": row.request_count, "estimated_tokens": row.estimated_tokens, "input_tokens": row.input_tokens, "output_tokens": row.output_tokens, "status": row.status, "created_at": row.created_at} for row in rows]


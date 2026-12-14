import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models import AIUsage


def quota_decision(rows: list[AIUsage], settings: Settings, estimated_tokens: int, now: datetime) -> tuple[str, float]:
    cutoff = now - timedelta(seconds=60)
    recent = [row for row in rows if _as_utc(row.created_at) >= cutoff]

    requests_used = sum(row.request_count for row in recent)
    tokens_used = sum(
        row.input_tokens + row.output_tokens or row.estimated_tokens
        for row in recent
    )
    if settings.gemini_max_tokens_per_minute and estimated_tokens > settings.gemini_max_tokens_per_minute:
        return "too_large", 0

    wait_for_requests = bool(
        settings.gemini_max_calls_per_minute
        and requests_used >= settings.gemini_max_calls_per_minute
    )
    wait_for_tokens = bool(
        settings.gemini_max_tokens_per_minute
        and tokens_used + estimated_tokens > settings.gemini_max_tokens_per_minute
    )
    if not wait_for_requests and not wait_for_tokens:
        return "ready", 0

    expiring_rows = recent if wait_for_requests else [
        row for row in recent if row.input_tokens + row.output_tokens > 0
    ]
    if not expiring_rows:
        return "ready", 0
    oldest = min(_as_utc(row.created_at) for row in expiring_rows)
    wait_seconds = max(0.1, 60 - (now - oldest).total_seconds() + 0.1)
    return "wait", wait_seconds


def wait_for_quota(session: Session, settings: Settings, estimated_tokens: int) -> bool:
    if not settings.gemini_max_calls_per_minute and not settings.gemini_max_tokens_per_minute:
        return True

    while True:
        now = datetime.now(timezone.utc)
        rows = session.scalars(
            select(AIUsage).where(
                AIUsage.model == settings.gemini_model,
                AIUsage.created_at >= now - timedelta(seconds=60),
            )
        ).all()
        decision, delay = quota_decision(rows, settings, estimated_tokens, now)
        if decision == "ready":
            return True
        if decision == "too_large":
            return False
        time.sleep(min(delay, 60))


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


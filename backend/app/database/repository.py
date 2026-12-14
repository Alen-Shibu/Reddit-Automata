import hashlib
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Checkpoint, Notification, Opportunity


def stable_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def save_opportunity(session: Session, item: dict) -> tuple[Opportunity, bool]:
    existing = session.scalar(
        select(Opportunity).where(
            Opportunity.source == item["source"], Opportunity.source_id == item["source_id"]
        )
    )
    digest = stable_hash(item.get("title", "") + "\n" + item.get("text", ""))
    if existing:
        if existing.content_hash != digest:
            existing.title = item.get("title", existing.title)
            existing.text = item.get("text", existing.text)
            existing.url = item.get("url", existing.url)
            existing.author = item.get("author", existing.author)
            existing.created_at = item.get("created_at", existing.created_at)
            existing.content_hash = digest
            existing.status = "queued"
        session.flush()
        return existing, False

    opportunity = Opportunity(
        **item,
        content_hash=digest,
        status="queued",
    )
    session.add(opportunity)
    session.flush()
    return opportunity, True


def get_checkpoint(session: Session, key: str) -> str | None:
    row = session.get(Checkpoint, key)
    return row.value if row else None


def set_checkpoint(session: Session, key: str, value: str) -> None:
    row = session.get(Checkpoint, key)
    if row is None:
        row = Checkpoint(key=key, value=value)
        session.add(row)
    else:
        row.value = value
        row.updated_at = datetime.now(timezone.utc)


def queue_notification(session: Session, opportunity_id: int) -> Notification:
    row = session.scalar(select(Notification).where(Notification.opportunity_id == opportunity_id))
    if row is None:
        row = Notification(opportunity_id=opportunity_id, status="pending")
        session.add(row)
        session.flush()
    elif row.status == "cancelled":
        row.status = "pending"
        row.attempts = 0
        row.next_attempt_at = datetime.now(timezone.utc)
        row.last_error = None
    return row


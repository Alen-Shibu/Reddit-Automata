import json
import logging
import yaml
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.collectors.github import GitHubCollector
from app.collectors.reddit import RedditCollector
from app.config import get_settings
from app.database.models import AIUsage, CVProfile, Notification, Opportunity, PipelineRun
from app.database.repository import get_checkpoint, queue_notification, save_opportunity, set_checkpoint
from app.database.session import SessionLocal, initialize_database
from app.intelligence.classifier import QuotaExhausted, classify, estimate_request_tokens, prefilter
from app.intelligence.matcher import choose_best_cv, evaluate_eligibility
from app.notifications.ntfy import send_notification
from app.security.encryption import decrypt_text
from app.services.quota_manager import wait_for_quota

logger = logging.getLogger("opportunity_radar")


def _read_yaml(filename: str) -> dict:
    path = get_settings().path_from_root(filename)
    with path.open("r", encoding="utf-8") as file:
        return yaml.safe_load(file) or {}


def _profiles(session) -> list[dict]:
    rows = session.scalars(select(CVProfile).where(CVProfile.active.is_(True))).all()
    profiles = []
    for row in rows:
        try:
            profile = json.loads(decrypt_text(row.encrypted_profile))
        except RuntimeError:
            logger.exception("Could not unlock CV profile id=%s; skipping it", row.id)
            continue
        profiles.append({"id": row.id, "name": row.name, "profile": profile})
    return profiles


def _collect(session) -> int:
    settings = get_settings()
    new_count = 0
    subreddits = _read_yaml("config/subreddits.yaml").get("subreddits", [])
    scan_settings = _read_yaml("config/settings.yaml").get("collection", {})
    reddit_limit = max(1, int(scan_settings.get("reddit_posts_per_subreddit", 50)))
    github_limit = max(1, int(scan_settings.get("github_results_per_query", 30)))
    reddit = RedditCollector()
    if reddit.enabled:
        try:
            reddit_items = reddit.collect(subreddits, min(reddit_limit, settings.max_items_per_source))
            if not reddit.last_failed:
                set_checkpoint(session, "reddit_last_checked", datetime.now(timezone.utc).isoformat())
        except Exception:
            logger.exception("Reddit collection failed")
            reddit_items = []
    else:
        logger.info("Reddit collector skipped because OAuth credentials are not configured")
        reddit_items = []

    queries = _read_yaml("config/github_queries.yaml")
    lookback_days = max(1, int(scan_settings.get("lookback_days", 14)))
    last_github = get_checkpoint(session, "github_last_checked")
    if last_github:
        since_time = datetime.fromisoformat(last_github) - timedelta(days=1)
    else:
        since_time = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    since = since_time.date().isoformat()
    github = GitHubCollector()
    try:
        github_items = github.collect(
            [f"{query} pushed:>={since}" for query in queries.get("repository_queries", [])],
            [f"{query} updated:>={since}" for query in queries.get("issue_queries", [])],
            queries.get("discussion_search", True),
            min(github_limit, settings.max_items_per_source, 100),
        )
        if not github.last_failed:
            set_checkpoint(session, "github_last_checked", datetime.now(timezone.utc).isoformat())
    except Exception:
        logger.exception("GitHub collection failed")
        github_items = []

    for item in [*reddit_items, *github_items]:
        if not prefilter(item):
            continue
        try:
            _, created = save_opportunity(session, item)
            new_count += int(created)
        except Exception:
            logger.exception("Could not save an item from %s", item.get("source", "unknown"))
    session.commit()
    return new_count


def _classify_queue(session, profiles: list[dict]) -> int:
    settings = get_settings()
    if not settings.gemini_api_key:
        logger.info("Gemini is not configured; collected opportunities remain queued")
        return 0
    if not profiles:
        logger.info("No CV profile is available; collected opportunities remain queued")
        return 0

    call_limit = _daily_call_limit(session, settings)
    if call_limit == 0:
        logger.info("Configured Gemini daily request limit reached; items remain queued")
        return 0

    queue = session.scalars(
        select(Opportunity).where(Opportunity.status == "queued").order_by(Opportunity.id).limit(call_limit)
    ).all()
    processed = 0
    for item in queue:
        result = _classify_one(session, item, profiles, settings)
        if result == "pause":
            break
        if result == "processed":
            processed += 1
    return processed


def _daily_call_limit(session, settings) -> int:
    limit = settings.gemini_max_calls_per_run
    if not settings.gemini_max_calls_per_day:
        return limit

    pacific_now = datetime.now(ZoneInfo("America/Los_Angeles"))
    day_start = pacific_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    calls_today = session.scalar(
        select(func.coalesce(func.sum(AIUsage.request_count), 0)).where(
            AIUsage.model == settings.gemini_model,
            AIUsage.created_at >= day_start,
        )
    ) or 0
    return min(limit, max(0, settings.gemini_max_calls_per_day - calls_today))


def _classify_one(session, item, profiles: list[dict], settings) -> str:
    started = datetime.now(timezone.utc)
    item_data = {"title": item.title, "text": item.text, "source": item.source, "url": item.url}
    estimated_tokens = estimate_request_tokens(item_data, profiles)
    if not wait_for_quota(session, settings, estimated_tokens):
        logger.warning("This item is larger than the configured Gemini token allowance; it remains queued")
        return "pause"

    try:
        classification = classify(item_data, profiles)
    except QuotaExhausted as error:
        session.add(AIUsage(
            model=settings.gemini_model,
            request_type="classification",
            request_count=error.attempts,
            estimated_tokens=estimated_tokens,
            status="quota",
            created_at=started,
        ))
        session.commit()
        logger.warning("Gemini quota or free-tier access is unavailable; remaining items stay queued")
        return "pause"
    except Exception as error:
        item.last_error = str(error)[:500]
        session.add(AIUsage(
            model=settings.gemini_model,
            request_type="classification",
            estimated_tokens=estimated_tokens,
            status="failed",
            created_at=started,
        ))
        session.commit()
        logger.exception("Could not classify opportunity id=%s", item.id)
        return "failed"

    _save_classification(session, item, classification, profiles, settings, estimated_tokens)
    return "processed"


def _save_classification(session, item, classification: dict, profiles: list[dict], settings, estimated_tokens: int) -> None:
    eligibility = evaluate_eligibility(classification)
    classification["eligibility"] = eligibility
    input_tokens = classification.pop("_input_tokens", 0)
    output_tokens = classification.pop("_output_tokens", 0)
    request_count = classification.pop("_request_count", 1)
    profile, match = choose_best_cv(classification, profiles)

    item.classification_json = json.dumps(classification, ensure_ascii=False)
    item.match_json = json.dumps(match, ensure_ascii=False) if match else None
    item.match_score = match["score"] if match else None
    item.best_cv_id = profile["id"] if profile else None
    item.last_error = None
    item.status = "classified"
    session.add(AIUsage(
        model=settings.gemini_model,
        request_type="classification",
        request_count=request_count,
        estimated_tokens=estimated_tokens,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        status="success",
    ))

    if should_notify(classification, match, settings.match_threshold):
        queue_notification(session, item.id)
        item.status = "notification_pending"
    else:
        _cancel_pending_notification(session, item.id)
        if classification.get("legitimacy") in {"uncertain", "suspicious"} or eligibility != "eligible":
            item.status = "review"
    session.commit()


def _cancel_pending_notification(session, opportunity_id: int) -> None:
    notification = session.scalar(
        select(Notification).where(Notification.opportunity_id == opportunity_id)
    )
    if notification and notification.status == "pending":
        notification.status = "cancelled"


def should_notify(classification: dict, match: dict | None, threshold: int) -> bool:
    if not match or match.get("score", 0) < threshold:
        return False
    if classification.get("actionable") is not True:
        return False
    if classification.get("legitimacy") != "credible" or classification.get("eligibility") != "eligible":
        return False
    if classification.get("compensation") == "unpaid" and classification.get("exceptional_unpaid_value") is not True:
        return False
    return True


def _deliver_notifications(session) -> int:
    now = datetime.now(timezone.utc)
    pending = session.scalars(
        select(Notification).where(Notification.status == "pending", Notification.next_attempt_at <= now)
        .order_by(Notification.id).limit(50)
    ).all()
    sent = 0
    for notification in pending:
        item = session.get(Opportunity, notification.opportunity_id)
        if item is None:
            continue
        profile = session.get(CVProfile, item.best_cv_id) if item.best_cv_id else None
        match = json.loads(item.match_json or "{}")
        classification = json.loads(item.classification_json or "{}")
        payload = {
            "title": item.title,
            "url": item.url,
            "source": item.source,
            "category": classification.get("category", "Opportunity"),
            "compensation_details": classification.get("compensation_details", ""),
            "explanation": classification.get("explanation", ""),
        }
        try:
            send_notification(payload, match, profile.name if profile else "CV")
        except Exception as error:
            notification.attempts += 1
            notification.last_error = str(error)[:500]
            notification.next_attempt_at = now + timedelta(seconds=min(3600, 30 * (2 ** min(notification.attempts, 7))))
            logger.warning("ntfy delivery failed for opportunity id=%s; will retry", item.id)
        else:
            notification.status = "sent"
            notification.sent_at = datetime.now(timezone.utc)
            notification.last_error = None
            item.status = "notified"
            sent += 1
        session.commit()
    return sent


def run_pipeline() -> dict:
    logging.basicConfig(level=getattr(logging, get_settings().log_level.upper(), logging.INFO))
    initialize_database()
    with SessionLocal() as session:
        run = PipelineRun(status="running")
        session.add(run)
        session.commit()
        try:
            collected = _collect(session)
            profiles = _profiles(session)
            classified = _classify_queue(session, profiles)
            notified = _deliver_notifications(session)
        except Exception:
            run.status = "failed"
            run.completed_at = datetime.now(timezone.utc)
            session.commit()
            raise
        run.status = "complete"
        run.collected = collected
        run.classified = classified
        run.notified = notified
        run.completed_at = datetime.now(timezone.utc)
        session.commit()
    result = {"collected": collected, "classified": classified, "notified": notified}
    logger.info("Pipeline finished: %s", result)
    return result


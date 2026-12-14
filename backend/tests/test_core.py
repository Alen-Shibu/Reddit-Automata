import json
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pymupdf
import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.collectors.github import GitHubCollector
from app.collectors.reddit import RedditCollector
from app.database.models import AIUsage, Base, CVProfile, Notification, Opportunity
from app.database.repository import queue_notification, save_opportunity
from app.intelligence import classifier
from app.intelligence.cv_parser import make_profile
from app.intelligence.matcher import choose_best_cv, evaluate_eligibility, score_cv
from app.notifications import ntfy
from app.services.quota_manager import quota_decision
from app.services.pipeline import _classify_queue, _deliver_notifications, should_notify


@pytest.fixture(autouse=True)
def clear_settings_cache():
    from app.config import get_settings
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as value:
        yield value


def test_reddit_collection_uses_oauth_and_preserves_permalink(monkeypatch):
    monkeypatch.setenv("REDDIT_CLIENT_ID", "client")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "secret")
    from app.config import get_settings
    get_settings.cache_clear()
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("access_token"):
            return httpx.Response(200, json={"access_token": "oauth-token"})
        return httpx.Response(200, json={"data": {"after": None, "children": [{"data": {
            "name": "t3_1", "title": "Paid React developer needed", "selftext": "Part-time project details are here.",
            "permalink": "/r/forhire/comments/1/job/", "created_utc": 1000, "author": "client"
        }}]}})

    collector = RedditCollector(httpx.Client(transport=httpx.MockTransport(handler)))
    results = collector.collect(["forhire"], limit=10)
    assert results[0]["url"] == "https://www.reddit.com/r/forhire/comments/1/job/"
    assert calls[1].headers["Authorization"] == "Bearer oauth-token"
    assert results[0]["source_id"] == "t3_1"


def test_github_collects_repositories_issues_and_discussions(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    from app.config import get_settings
    get_settings.cache_clear()

    def handler(request):
        if request.url.path == "/graphql":
            return httpx.Response(200, json={"data": {"search": {"nodes": [{
                "id": "D_1", "title": "Paid intern", "body": "Remote role", "url": "https://github.com/x/y/discussions/1",
                "createdAt": "2026-01-01T00:00:00Z", "author": {"login": "owner"}, "repository": {"nameWithOwner": "x/y"}
            }]}}})
        if request.url.path.endswith("repositories"):
            return httpx.Response(200, json={"items": [{"id": 1, "full_name": "x/y", "description": "hiring junior", "html_url": "https://github.com/x/y", "owner": {"login": "x"}, "created_at": "2026-01-01T00:00:00Z"}]})
        return httpx.Response(200, json={"items": [{"id": 2, "title": "Paid work", "body": "Need a developer", "html_url": "https://github.com/x/y/issues/2", "user": {"login": "x"}, "created_at": "2026-01-01T00:00:00Z"}]})

    collector = GitHubCollector(httpx.Client(transport=httpx.MockTransport(handler)))
    results = collector.collect(["hiring"], ["paid"], include_discussions=True, limit=10)
    assert {item["source_id"] for item in results} == {"repository:1", "issue:2", "discussion:D_1"}


def test_repository_deduplicates_and_requeues_changed_text(session):
    item = {"source": "reddit", "source_id": "abc", "title": "One", "text": "A useful opportunity description", "url": "https://example.com", "author": "x", "created_at": None}
    first, created = save_opportunity(session, item)
    assert created is True
    same, created = save_opportunity(session, item)
    assert same.id == first.id and created is False
    changed, created = save_opportunity(session, {**item, "text": "The opportunity details have changed substantially"})
    assert changed.id == first.id and created is False and changed.status == "queued"
    assert session.query(Opportunity).count() == 1


def test_notification_queue_is_unique(session):
    first = queue_notification(session, 44)
    second = queue_notification(session, 44)
    assert first.id == second.id
    assert session.query(Notification).count() == 1


@pytest.mark.parametrize("data,expected", [
    ({"category": "internship", "located_in_kerala": True}, "eligible"),
    ({"category": "internship", "is_remote": True, "compensation": "paid", "open_to_kerala": True}, "eligible"),
    ({"category": "internship", "is_remote": True, "compensation": "unpaid", "open_to_kerala": True}, "ineligible"),
    ({"category": "internship", "is_remote": False, "location": "Bengaluru"}, "ineligible"),
    ({"category": "internship", "is_remote": True, "compensation": "paid", "open_to_kerala": False}, "ineligible"),
    ({"category": "internship", "is_remote": True, "compensation": "paid"}, "unclear"),
    ({"category": "freelance", "location": "Bengaluru"}, "eligible"),
])
def test_kerala_eligibility_rules(data, expected):
    assert evaluate_eligibility(data) == expected


def test_profile_extraction_and_best_cv_selection():
    python_profile = make_profile("PROJECTS\nBuilt a FastAPI project\nEDUCATION\nBSc Computer Science\nPython FastAPI SQL")
    java_profile = make_profile("PROJECTS\nBuilt Spring Boot apps\nEDUCATION\nBSc CS\nJava Spring SQL")
    classified = {"category": "freelance", "actionable": True, "eligibility": "eligible", "required_skills": ["python", "fastapi"]}
    winner, match = choose_best_cv(classified, [
        {"id": 1, "name": "Python CV", "profile": python_profile},
        {"id": 2, "name": "Java CV", "profile": java_profile},
    ])
    assert winner["name"] == "Python CV"
    assert match["matching_skills"] == ["fastapi", "python"]
    assert "sql" in score_cv({**classified, "required_skills": ["sql"]}, python_profile)["matching_skills"]


def test_sixty_percent_threshold_and_legitimacy_gate():
    classification = {"actionable": True, "legitimacy": "credible", "eligibility": "eligible", "compensation": "paid"}
    assert should_notify(classification, {"score": 60}, 60) is True
    assert should_notify(classification, {"score": 59}, 60) is False
    assert should_notify({**classification, "legitimacy": "uncertain"}, {"score": 95}, 60) is False
    assert should_notify({**classification, "compensation": "unpaid"}, {"score": 95}, 60) is False
    assert should_notify({**classification, "compensation": "unpaid", "exceptional_unpaid_value": True}, {"score": 60}, 60) is True


def test_classifier_handles_full_stack_regression_case(monkeypatch):
    sample = {"title": "Part-time Full Stack Developer for personal projects", "text": "Four hours per day, ₹5,000–₹10,000 monthly. Students preferred. Apply using this Google Form.", "source": "reddit", "url": "https://reddit.com/example"}
    expected = {
        "category": "part-time", "actionable": True, "legitimacy": "credible", "compensation": "paid",
        "compensation_details": "₹5,000–₹10,000 per month", "location": "remote", "is_remote": True,
        "located_in_kerala": False, "open_to_kerala": True, "eligibility": "eligible", "required_skills": ["react", "node.js"],
        "summary": "Part-time personal project work", "explanation": "Paid role with modest monthly pay.", "confidence": .9,
        "review_reason": "", "exceptional_unpaid_value": False, "cv_assessments": [],
    }

    class FakeInteractions:
        def create(self, **kwargs):
            assert "Google Form" in kwargs["input"]
            assert kwargs["store"] is False
            class Response:
                output_text = json.dumps(expected)
                usage = type("Usage", (), {"total_input_tokens": 25, "total_output_tokens": 10})()
            return Response()

    class FakeClient:
        interactions = FakeInteractions()

        def __init__(self, **kwargs):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "test")
    from app.config import get_settings
    get_settings.cache_clear()
    monkeypatch.setattr(classifier.genai, "Client", FakeClient)
    result = classifier.classify(sample, [])
    assert result["category"] == "part-time"
    assert result["compensation"] == "paid"
    assert result["_input_tokens"] == 25


def test_gemini_quota_error_leaves_work_retryable(monkeypatch):
    monkeypatch.setattr(classifier.time, "sleep", lambda _: None)
    calls = []

    class FakeInteractions:
        def create(self, **kwargs):
            calls.append(kwargs)
            raise RuntimeError("429 RESOURCE_EXHAUSTED quota")

    class FakeClient:
        interactions = FakeInteractions()

        def __init__(self, **kwargs):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "test")
    from app.config import get_settings
    get_settings.cache_clear()
    monkeypatch.setattr(classifier.genai, "Client", FakeClient)
    with pytest.raises(classifier.QuotaExhausted):
        classifier.classify({"title": "Looking for paid web developer", "text": "This is a sufficiently long post body.", "url": "https://example.com"}, [])
    assert len(calls) == 3


def test_gemini_free_tier_access_error_pauses_without_model_fallback(monkeypatch):
    calls = []

    class FakeInteractions:
        def create(self, **kwargs):
            calls.append(kwargs["model"])
            raise RuntimeError("403 PERMISSION_DENIED: free tier unavailable")

    class FakeClient:
        interactions = FakeInteractions()

        def __init__(self, **kwargs):
            pass

    monkeypatch.setenv("GEMINI_API_KEY", "test")
    from app.config import get_settings
    get_settings.cache_clear()
    monkeypatch.setattr(classifier.genai, "Client", FakeClient)
    with pytest.raises(classifier.QuotaExhausted):
        classifier.classify({"title": "Paid developer role", "text": "This is a sufficiently long job description.", "url": "https://example.com"}, [])
    assert calls == ["gemini-3.5-flash-lite"]


def test_ntfy_success_and_failure(monkeypatch):
    monkeypatch.setattr(ntfy, "get_settings", lambda: type("Settings", (), {"ntfy_topic": "private-topic", "ntfy_base_url": "https://ntfy.sh", "ntfy_token": ""})())
    success = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200)))
    ntfy.send_notification({"title": "Role", "url": "https://example.com", "source": "github"}, {"score": 70}, "Python CV", success)
    assert success  # A 2xx response returns normally.
    failure = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    with pytest.raises(httpx.HTTPStatusError):
        ntfy.send_notification({"title": "Role"}, {"score": 70}, "Python CV", failure)


def test_failed_ntfy_attempt_stays_pending(session, monkeypatch):
    opportunity = Opportunity(source="reddit", source_id="x", title="Role", text="A long enough description", url="https://example.com", author="x", created_at=None,
        classification_json=json.dumps({"category": "contract", "explanation": "Pay stated"}),
        match_json=json.dumps({"score": 70}), best_cv_id=None, match_score=70, status="notification_pending")
    session.add(opportunity)
    session.flush()
    record = Notification(opportunity_id=opportunity.id, status="pending", next_attempt_at=datetime.now(timezone.utc))
    session.add(record)
    session.commit()

    def fail(*args, **kwargs):
        raise httpx.HTTPError("ntfy offline")

    monkeypatch.setattr("app.services.pipeline.send_notification", fail)
    assert _deliver_notifications(session) == 0
    session.refresh(record)
    assert record.status == "pending"
    assert record.attempts == 1
    retry_time = record.next_attempt_at.replace(tzinfo=timezone.utc)
    assert retry_time > datetime.now(timezone.utc)


def test_pipeline_selects_cv_and_sends_only_one_notification(session, monkeypatch):
    from app.services import pipeline

    cv = CVProfile(name="Python CV", encrypted_file_path="cv_uploads/test.pdf.enc", encrypted_profile="encrypted")
    session.add(cv)
    session.flush()
    opportunity = Opportunity(
        source="reddit", source_id="t3_paid", title="Part-time Python developer", text="Paid, flexible developer work.",
        url="https://reddit.com/example", author="client", created_at=None, status="queued",
    )
    session.add(opportunity)
    session.commit()
    settings = type("Settings", (), {
        "gemini_api_key": "test", "gemini_model": "test-model", "gemini_max_calls_per_day": None,
        "gemini_max_calls_per_run": 10, "match_threshold": 60,
    })()
    classification = {
        "category": "part-time", "actionable": True, "legitimacy": "credible", "compensation": "paid",
        "compensation_details": "Monthly pay", "location": "remote", "is_remote": True,
        "located_in_kerala": False, "open_to_kerala": True, "required_skills": ["python"],
        "summary": "Part-time development work", "explanation": "Paid part-time work.", "confidence": .9,
        "exceptional_unpaid_value": False, "cv_assessments": [], "_input_tokens": 40, "_output_tokens": 20,
    }
    send_count = []
    monkeypatch.setattr(pipeline, "get_settings", lambda: settings)
    monkeypatch.setattr(pipeline, "wait_for_quota", lambda *args: True)
    monkeypatch.setattr(pipeline, "classify", lambda *args: classification.copy())
    monkeypatch.setattr(pipeline, "send_notification", lambda *args: send_count.append(args))

    profiles = [{"id": cv.id, "name": cv.name, "profile": {"skills": ["python"], "projects": ["a small web tool"]}}]
    assert pipeline._classify_queue(session, profiles) == 1
    session.refresh(opportunity)
    assert opportunity.best_cv_id == cv.id
    assert opportunity.match_score >= 60
    assert pipeline._deliver_notifications(session) == 1
    assert pipeline._deliver_notifications(session) == 0
    assert len(send_count) == 1


def test_configured_daily_gemini_limit_pauses_queue(session, monkeypatch):
    opportunity = Opportunity(source="github", source_id="issue:1", title="Paid developer task", text="A sufficiently long opportunity body.", url="https://example.com", author="owner", created_at=None, status="queued")
    session.add(opportunity)
    session.add(AIUsage(model="test-model", request_type="classification", status="success", created_at=datetime.now(timezone.utc)))
    session.commit()
    settings = type("Settings", (), {"gemini_api_key": "key", "gemini_model": "test-model", "gemini_max_calls_per_day": 1, "gemini_max_calls_per_run": 10})()
    monkeypatch.setattr("app.services.pipeline.get_settings", lambda: settings)
    monkeypatch.setattr("app.services.pipeline.classify", lambda *args: pytest.fail("Quota cap should prevent the API call"))
    assert _classify_queue(session, [{"id": 1, "name": "CV", "profile": {"skills": []}}]) == 0
    session.refresh(opportunity)
    assert opportunity.status == "queued"


def test_model_quota_manager_obeys_project_rpm_and_tpm_limits():
    from types import SimpleNamespace
    now = datetime.now(timezone.utc)
    prior = SimpleNamespace(created_at=now - timedelta(seconds=10), request_count=2, input_tokens=600, output_tokens=200)
    settings = SimpleNamespace(gemini_max_calls_per_minute=2, gemini_max_tokens_per_minute=1000)
    decision, delay = quota_decision([prior], settings, estimated_tokens=100, now=now)
    assert decision == "wait"
    assert 49 < delay < 51
    decision, _ = quota_decision([], settings, estimated_tokens=1200, now=now)
    assert decision == "too_large"
    settings.gemini_max_calls_per_minute = None
    settings.gemini_max_tokens_per_minute = None
    decision, delay = quota_decision([prior], settings, estimated_tokens=5000, now=now)
    assert (decision, delay) == ("ready", 0)


def test_local_api_health_and_dashboard_data_routes():
    from app.main import app

    async def check_routes():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                assert (await client.get("/health")).json() == {"status": "ok"}
                assert (await client.get("/opportunities")).status_code == 200
                assert (await client.get("/cv-profiles")).status_code == 200
                assert (await client.get("/history/notifications")).status_code == 200
                assert (await client.get("/usage/gemini")).status_code == 200
                assert (await client.get("/history/runs")).status_code == 200

    asyncio.run(check_routes())


def test_pdf_text_is_extracted_and_cv_file_is_encrypted(tmp_path, monkeypatch):
    from app.database.models import CVProfile
    from app.services.cv_service import import_cv
    from app.security.encryption import decrypt_bytes

    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "PROJECTS\nCreated a Python FastAPI tool\nEDUCATION\nBSc Computer Science")
    pdf_bytes = document.tobytes()
    document.close()
    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setattr("app.services.cv_service.get_settings", lambda: type("Settings", (), {
        "cv_storage_dir": str(tmp_path), "path_from_root": lambda self, value: tmp_path
    })())
    monkeypatch.setattr("app.security.encryption.get_settings", lambda: type("Settings", (), {"cv_encryption_key": key})())
    from sqlalchemy import create_engine
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        profile = import_cv(session, "Python CV", "cv.pdf", pdf_bytes)
        encrypted = tmp_path / profile.encrypted_file_path
        assert encrypted.exists()
        assert encrypted.read_bytes() != pdf_bytes
        assert decrypt_bytes(encrypted.read_bytes()) == pdf_bytes
        assert "Python" not in profile.encrypted_profile


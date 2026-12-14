from datetime import datetime, timezone

import httpx

from app.config import get_settings


def send_notification(opportunity: dict, match: dict, cv_name: str, client: httpx.Client | None = None) -> None:
    settings = get_settings()
    if not settings.ntfy_topic:
        raise RuntimeError("NTFY_TOPIC is not configured; notification remains pending.")
    title = opportunity.get("title", "Opportunity")[:120]
    skills = ", ".join(match.get("matching_skills", [])) or "See opportunity details"
    compensation = opportunity.get("compensation_details") or "Compensation not specified"
    message = (
        f"{opportunity.get('category', 'Opportunity')} · {match.get('score', 0)}% match\n"
        f"Best CV: {cv_name}\nCompensation: {compensation}\n"
        f"Skills: {skills}\nSource: {opportunity.get('source', '').title()}\n"
        f"{opportunity.get('explanation', '')}\n{opportunity.get('url', '')}"
    )[:4000]
    headers = {
        "Title": title,
        "Priority": "4" if match.get("score", 0) >= 80 else "3",
        "Tags": "briefcase",
    }
    if settings.ntfy_token:
        headers["Authorization"] = f"Bearer {settings.ntfy_token}"
    url = f"{settings.ntfy_base_url.rstrip('/')}/{settings.ntfy_topic}"
    if client is not None:
        response = client.post(url, content=message.encode("utf-8"), headers=headers)
    else:
        with httpx.Client(timeout=20) as request_client:
            response = request_client.post(url, content=message.encode("utf-8"), headers=headers)
    response.raise_for_status()
    if response.status_code < 200 or response.status_code >= 300:
        raise RuntimeError(f"ntfy returned unexpected status {response.status_code}")


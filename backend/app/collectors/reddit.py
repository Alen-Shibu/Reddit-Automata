from datetime import datetime, timezone

import httpx
import logging

from app.config import get_settings
from app.utils.http import request_with_retry

logger = logging.getLogger(__name__)


class RedditCollector:
    def __init__(self, client: httpx.Client | None = None):
        self.settings = get_settings()
        self.client = client or httpx.Client(timeout=30)
        self.last_failed = False

    @property
    def enabled(self) -> bool:
        return bool(self.settings.reddit_client_id and self.settings.reddit_client_secret)

    def _token(self) -> str:
        response = request_with_retry(
            self.client,
            "POST",
            "https://www.reddit.com/api/v1/access_token",
            auth=(self.settings.reddit_client_id, self.settings.reddit_client_secret),
            data={"grant_type": "client_credentials"},
            headers={"User-Agent": self.settings.reddit_user_agent},
        )
        return response.json()["access_token"]

    def collect(self, subreddits: list[str], limit: int = 50) -> list[dict]:
        if not self.enabled:
            return []
        token = self._token()
        headers = {"Authorization": f"Bearer {token}", "User-Agent": self.settings.reddit_user_agent}
        items: list[dict] = []
        for subreddit in subreddits:
            try:
                after = None
                remaining = limit
                while remaining > 0:
                    params = {"limit": min(100, remaining), "raw_json": 1}
                    if after:
                        params["after"] = after
                    response = request_with_retry(
                        self.client,
                        "GET",
                        f"https://oauth.reddit.com/r/{subreddit}/new",
                        headers=headers,
                        params=params,
                    )
                    payload = response.json().get("data", {})
                    children = payload.get("children", [])
                    if not children:
                        break
                    for child in children:
                        post = child.get("data", {})
                        items.append(self._normalize(subreddit, post))
                    remaining -= len(children)
                    after = payload.get("after")
                    if not after:
                        break
            except Exception:
                self.last_failed = True
                logger.exception("Reddit collection failed for a configured subreddit")
        return items

    @staticmethod
    def _normalize(subreddit: str, post: dict) -> dict:
        stamp = post.get("created_utc")
        return {
            "source": "reddit",
            "source_id": post.get("name") or post.get("id", ""),
            "title": post.get("title") or "[deleted post]",
            "text": post.get("selftext") or "",
            "url": f"https://www.reddit.com{post.get('permalink', '')}",
            "author": post.get("author") or "[deleted]",
            "created_at": datetime.fromtimestamp(stamp, timezone.utc) if stamp else None,
        }


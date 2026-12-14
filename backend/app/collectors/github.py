from datetime import datetime, timezone

import httpx
import logging

from app.config import get_settings
from app.utils.http import request_with_retry

logger = logging.getLogger(__name__)


class GitHubCollector:
    def __init__(self, client: httpx.Client | None = None):
        self.settings = get_settings()
        self.client = client or httpx.Client(timeout=30)
        self.last_failed = False
        self.headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.settings.github_token:
            self.headers["Authorization"] = f"Bearer {self.settings.github_token}"

    def collect(self, repository_queries: list[str], issue_queries: list[str], include_discussions=True, limit=30) -> list[dict]:
        items = []
        for query in repository_queries:
            try:
                data = self._paginate_rest("https://api.github.com/search/repositories", query, limit)
                items.extend(self._repo_item(repo) for repo in data)
            except Exception:
                self.last_failed = True
                logger.exception("GitHub repository search failed")
        for query in issue_queries:
            try:
                data = self._paginate_rest("https://api.github.com/search/issues", query, limit)
                items.extend(self._issue_item(issue) for issue in data)
            except Exception:
                self.last_failed = True
                logger.exception("GitHub issue search failed")
        if include_discussions:
            for query in issue_queries:
                try:
                    items.extend(self._search_discussions(query, limit))
                except Exception:
                    self.last_failed = True
                    logger.exception("GitHub Discussions search failed")
        return items

    def _paginate_rest(self, endpoint: str, query: str, limit: int) -> list[dict]:
        results = []
        for page in range(1, max(1, (limit + 99) // 100) + 1):
            response = request_with_retry(
                self.client,
                "GET",
                endpoint,
                headers=self.headers,
                params={"q": query, "per_page": min(100, limit), "page": page, "sort": "updated", "order": "desc"},
            )
            rows = response.json().get("items", [])
            results.extend(rows)
            if not rows or len(results) >= limit:
                break
        return results[:limit]

    def _search_discussions(self, query: str, limit: int) -> list[dict]:
        if not self.settings.github_token:
            return []
        graphql_query = """
        query($query: String!, $count: Int!, $after: String) {
          search(query: $query, type: DISCUSSION, first: $count, after: $after) {
            pageInfo { hasNextPage endCursor }
            nodes { ... on Discussion { id title body url createdAt author { login }
              repository { nameWithOwner url } } }
          }
        }
        """
        result = []
        after = None
        while len(result) < limit:
            variables = {"query": query, "count": min(limit - len(result), 100), "after": after}
            response = request_with_retry(
                self.client,
                "POST",
                "https://api.github.com/graphql",
                headers=self.headers,
                json={"query": graphql_query, "variables": variables},
            )
            payload = response.json()
            if payload.get("errors"):
                raise RuntimeError("GitHub Discussions query failed: " + str(payload["errors"][0].get("message", "unknown error")))
            search = payload.get("data", {}).get("search", {})
            nodes = search.get("nodes", [])
            for node in nodes:
                if not node:
                    continue
                result.append({
                    "source": "github",
                    "source_id": f"discussion:{node.get('id', '')}",
                    "title": node.get("title", ""),
                    "text": node.get("body", "") or "",
                    "url": node.get("url", ""),
                    "author": (node.get("author") or {}).get("login", ""),
                    "created_at": self._date(node.get("createdAt")),
                })
            page_info = search.get("pageInfo", {})
            if not nodes or not page_info.get("hasNextPage"):
                break
            after = page_info.get("endCursor")
        return result

    @staticmethod
    def _date(value):
        if not value:
            return None
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    @classmethod
    def _repo_item(cls, repo: dict) -> dict:
        return {
            "source": "github",
            "source_id": f"repository:{repo.get('id')}",
            "title": repo.get("full_name", ""),
            "text": repo.get("description") or "",
            "url": repo.get("html_url", ""),
            "author": (repo.get("owner") or {}).get("login", ""),
            "created_at": cls._date(repo.get("created_at")),
        }

    @classmethod
    def _issue_item(cls, issue: dict) -> dict:
        pull = "pull" in issue
        return {
            "source": "github",
            "source_id": f"{'pull' if pull else 'issue'}:{issue.get('id')}",
            "title": issue.get("title", ""),
            "text": issue.get("body") or "",
            "url": issue.get("html_url", ""),
            "author": (issue.get("user") or {}).get("login", ""),
            "created_at": cls._date(issue.get("created_at")),
        }


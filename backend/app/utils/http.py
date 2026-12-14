import random
import time

import httpx


def request_with_retry(client: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    last_error = None
    for attempt in range(4):
        try:
            response = client.request(method, url, **kwargs)
            body = response.text.lower() if response.status_code == 403 else ""
            rate_limited = response.status_code == 403 and (
                response.headers.get("X-RateLimit-Remaining") == "0" or "rate limit" in body
            )
            if response.status_code == 429 or response.status_code >= 500 or rate_limited:
                if attempt == 3:
                    response.raise_for_status()
                retry_after = response.headers.get("Retry-After")
                reset_at = response.headers.get("X-RateLimit-Reset")
                if retry_after and retry_after.isdigit():
                    delay = float(retry_after)
                elif reset_at and reset_at.isdigit():
                    import time
                    delay = max(1, int(reset_at) - int(time.time()))
                else:
                    delay = 2**attempt
                time.sleep(min(delay + random.random(), 20))
                continue
            response.raise_for_status()
            return response
        except httpx.HTTPError as error:
            last_error = error
            if attempt == 3:
                raise
            time.sleep(min(2**attempt + random.random(), 20))
    raise RuntimeError("HTTP request failed") from last_error


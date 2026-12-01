"""HTTP client for tennisabstract.com.

Keeps the scraper polite: it checks robots.txt before every request, waits
between requests, retries transient failures and caches raw pages on disk so
an interrupted run can pick up where it left off without re-downloading.
"""

from __future__ import annotations

import gzip
import hashlib
import logging
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)

BASE_URL = "https://www.tennisabstract.com"
DEFAULT_USER_AGENT = "tennis-data-scraper/1.0 (personal research; low request rate)"


class DisallowedByRobots(Exception):
    """Raised when robots.txt does not allow fetching a URL."""


class TennisAbstractClient:
    def __init__(
        self,
        cache_dir: str | Path | None = "data/raw",
        delay: float = 5.0,
        max_retries: int = 6,
        max_delay: float = 30.0,
        timeout: float = 30.0,
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.delay = delay
        self.max_retries = max_retries
        self.max_delay = max_delay
        self.timeout = timeout
        self.user_agent = user_agent
        self.session = requests.Session()
        self.session.headers["User-Agent"] = user_agent
        self._last_request = 0.0
        self._robots: urllib.robotparser.RobotFileParser | None = None

    # robots.txt -----------------------------------------------------------

    def _robot_parser(self) -> urllib.robotparser.RobotFileParser:
        if self._robots is None:
            rp = urllib.robotparser.RobotFileParser()
            resp = self.session.get(f"{BASE_URL}/robots.txt", timeout=self.timeout)
            rp.parse(resp.text.splitlines() if resp.ok else [])
            self._robots = rp
        return self._robots

    def allowed(self, url: str) -> bool:
        return self._robot_parser().can_fetch(self.user_agent, url)

    # cache ----------------------------------------------------------------

    def _cache_path(self, url: str) -> Path | None:
        if self.cache_dir is None:
            return None
        parsed = urlparse(url)
        stem = (parsed.path.strip("/").replace("/", "_") + "_" + parsed.query).strip("_")
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in stem)[:120]
        digest = hashlib.sha1(url.encode()).hexdigest()[:8]
        return self.cache_dir / f"{safe}_{digest}.html.gz"

    def is_cached(self, url: str) -> bool:
        path = self._cache_path(url)
        return bool(path and path.exists())

    # fetching -------------------------------------------------------------

    def _wait(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)

    def get(self, url: str, refresh: bool = False) -> str:
        """Return the page body for ``url``, from cache when available."""
        path = self._cache_path(url)
        if path and path.exists() and not refresh:
            return gzip.decompress(path.read_bytes()).decode("utf-8")

        if not self.allowed(url):
            raise DisallowedByRobots(url)

        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            self._wait()
            self._last_request = time.monotonic()
            try:
                resp = self.session.get(url, timeout=self.timeout)
                if resp.status_code == 404:
                    resp.raise_for_status()
                if resp.status_code == 429:
                    # Rate limited: slow down for the rest of the run and wait
                    # as long as the server asks before trying again.
                    self.delay = min(self.delay * 1.5, self.max_delay)
                    wait = max(self._retry_after(resp), self.delay * 2 ** attempt)
                    log.warning("Rate limited (HTTP 429), waiting %.0fs; delay between "
                                "requests is now %.1fs", wait, self.delay)
                    last_error = requests.HTTPError("HTTP 429", response=resp)
                    time.sleep(wait)
                    continue
                if resp.status_code in (500, 502, 503, 504):
                    raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
                resp.raise_for_status()
                resp.encoding = resp.encoding or "utf-8"
                text = resp.text
                if path:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(gzip.compress(text.encode("utf-8")))
                return text
            except requests.HTTPError as exc:
                if exc.response is not None and exc.response.status_code == 404:
                    raise
                last_error = exc
            except requests.RequestException as exc:
                last_error = exc
            backoff = self.delay * 2**attempt
            log.warning("Fetch failed (%s), attempt %d/%d, retrying in %.0fs",
                        last_error, attempt, self.max_retries, backoff)
            time.sleep(backoff)
        raise RuntimeError(f"Giving up on {url}: {last_error}")

    @staticmethod
    def _retry_after(resp: requests.Response) -> float:
        try:
            return float(resp.headers.get("Retry-After", 0))
        except ValueError:
            return 0.0

    # URLs -----------------------------------------------------------------

    @staticmethod
    def rankings_url() -> str:
        return f"{BASE_URL}/reports/atpRankings.html"

    @staticmethod
    def player_url(slug: str) -> str:
        return f"{BASE_URL}/cgi-bin/player-classic.cgi?p={slug}"

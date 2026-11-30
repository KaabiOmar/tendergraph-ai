"""Client HTTP poli : timeouts explicites, limite de débit, retry avec backoff exponentiel."""

from __future__ import annotations

import logging
import os
import random
import time
from collections.abc import Callable
from typing import Any

import httpx

log = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
DEFAULT_TIMEOUT = httpx.Timeout(60.0, connect=10.0)


def default_user_agent() -> str:
    return os.getenv("HTTP_USER_AGENT", "TenderGraphAI-ESGI-M2/0.1")


class RateLimiter:
    """Intervalle minimal entre deux requêtes (une source = un limiteur)."""

    def __init__(
        self,
        requests_per_second: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if requests_per_second <= 0:
            raise ValueError("requests_per_second doit être > 0")
        self._interval = 1.0 / requests_per_second
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None

    def wait(self) -> None:
        now = self._clock()
        if self._last is not None:
            delay = self._interval - (now - self._last)
            if delay > 0:
                self._sleep(delay)
                now = self._clock()
        self._last = now


class PoliteClient:
    """Enveloppe `httpx.Client` : chaque requête passe par le limiteur et le retry."""

    def __init__(
        self,
        *,
        requests_per_second: float,
        max_retries: int = 5,
        backoff_base: float = 1.0,
        backoff_max: float = 60.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = httpx.Client(
            timeout=DEFAULT_TIMEOUT,
            headers={"User-Agent": default_user_agent()},
            transport=transport,
            follow_redirects=True,
        )
        self._limiter = RateLimiter(requests_per_second, sleep=sleep)
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._backoff_max = backoff_max
        self._sleep = sleep

    def get(self, url: str, params: dict[str, str | int] | None = None) -> httpx.Response:
        return self.request("GET", url, params=params)

    def post(self, url: str, json: Any) -> httpx.Response:
        return self.request("POST", url, json=json)

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str | int] | None = None,
        json: Any = None,
    ) -> httpx.Response:
        attempt = 0
        while True:
            self._limiter.wait()
            try:
                response = self._client.request(method, url, params=params, json=json)
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise
                log.warning("Erreur réseau %s (tentative %d) : %s", url, attempt + 1, exc)
            else:
                if response.status_code not in RETRYABLE_STATUS:
                    response.raise_for_status()
                    return response
                if attempt >= self._max_retries:
                    response.raise_for_status()
                log.warning("HTTP %d sur %s (tentative %d)", response.status_code, url, attempt + 1)
                retry_after = response.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    self._sleep(min(float(retry_after), self._backoff_max))
                    attempt += 1
                    continue
            self._sleep(self._backoff_delay(attempt))
            attempt += 1

    def _backoff_delay(self, attempt: int) -> float:
        delay = min(self._backoff_base * (2**attempt), self._backoff_max)
        return delay * (0.5 + random.random() / 2)  # noqa: S311 — gigue, pas de cryptographie

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

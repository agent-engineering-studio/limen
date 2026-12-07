"""Shared HTTP utilities for external integrations.

All outbound HTTP must go through:

* :class:`SharedHttpClient` — a singleton-style ``httpx.AsyncClient`` with
  sensible defaults for read/connect timeouts and connection pooling.
* :data:`RETRY_POLICY` — a ``tenacity`` async retry policy: 4 attempts,
  exponential backoff with multiplier=2 and cap=60 s, retrying on
  network errors and 5xx / 429 responses.
* :func:`call_with_retry` — the same policy around a call that does not fit
  in one ``Response``: streamed downloads of files of hundreds of MB, which
  :func:`fetch_with_retry` would hold in memory.
* :func:`degrade_gracefully` — a decorator that, on terminal failure,
  logs the incident and returns the caller-supplied *neutral result*
  (e.g. an empty list, ``None``, an "unknown" enum value) instead of
  re-raising. Use it on *operations* that the scoring workflow can
  tolerate the loss of — not on writes.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from tenacity import (
    AsyncRetrying,
    RetryError,
    retry_if_exception,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)
from tenacity.retry import retry_base

from limen.core.logging import get_logger
from limen.integrations import salute

log = get_logger(__name__)

# Retryable HTTP failures: transport errors, timeouts, and server-side 5xx / 429.
_RETRYABLE_EXC: tuple[type[BaseException], ...] = (
    httpx.TransportError,
    httpx.TimeoutException,
    httpx.HTTPStatusError,
)


def _is_retryable_status(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return status >= 500 or status == 429
    return True


def make_retry_policy(
    *,
    max_attempts: int = 4,
    multiplier: float = 2.0,
    max_wait: float = 60.0,
    only_retryable_status: bool = False,
    anche: Callable[[BaseException], bool] | None = None,
) -> AsyncRetrying:
    """Build an :class:`AsyncRetrying` policy with Limen's defaults.

    Per Phase-2 spec: 4 attempts total, exponential backoff capped at 60 s,
    retries on transport / timeout errors and 5xx / 429 responses.
    ``only_retryable_status`` is for callers that *raise* every status
    (:func:`call_with_retry`): without it a 404 would be retried like a 503.
    ``anche`` adds what a library raises in its own type for a busy source
    (``egms-client`` with ``retries=0``).
    """
    retry: retry_base = retry_if_exception_type(_RETRYABLE_EXC)
    if only_retryable_status:
        retry = retry & retry_if_exception(_is_retryable_status)
    if anche is not None:
        retry = retry | retry_if_exception(anche)
    return AsyncRetrying(
        stop=stop_after_attempt(max_attempts),
        wait=wait_exponential(multiplier=multiplier, max=max_wait),
        retry=retry,
        reraise=True,
    )


RETRY_POLICY = make_retry_policy()


class SharedHttpClient:
    """Lazily-initialised shared ``httpx.AsyncClient``.

    Held at module level so all integrations share connection pooling.
    Call :meth:`aclose` once at process shutdown.
    """

    _instance: httpx.AsyncClient | None = None
    _lock = asyncio.Lock()

    @classmethod
    async def get(cls) -> httpx.AsyncClient:
        if cls._instance is not None:
            return cls._instance
        async with cls._lock:
            if cls._instance is None:
                cls._instance = httpx.AsyncClient(
                    timeout=httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0),
                    limits=httpx.Limits(
                        max_connections=64,
                        max_keepalive_connections=16,
                        keepalive_expiry=30.0,
                    ),
                    follow_redirects=True,
                    headers={
                        "User-Agent": "Limen/0.1 (+https://github.com/agent-engineering-studio/limen)"
                    },
                )
            return cls._instance

    @classmethod
    async def aclose(cls) -> None:
        if cls._instance is not None:
            await cls._instance.aclose()
            cls._instance = None


async def fetch_with_retry(
    method: str,
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    max_attempts: int = 4,
    **kwargs: Any,
) -> httpx.Response:
    """HTTP request wrapped in :data:`RETRY_POLICY`.

    Raises ``httpx.HTTPStatusError`` on 4xx (non-retryable) only after the
    retry policy has given up — callers can therefore distinguish "client
    bug" from "transient server hiccup".

    ``max_attempts=1`` is for a call that is not idempotent and whose source
    says itself how long to wait (Telegram's ``retry_after``, #838): a 429 or
    a 5xx then raises at once and the caller decides.
    """
    cli = client or await SharedHttpClient.get()

    try:
        response = await _fetch(cli, method, url, max_attempts=max_attempts, **kwargs)
    except httpx.HTTPStatusError as exc:
        stato = exc.response.status_code
        salute.annota(url, errore=salute.messaggio(stato_http=stato), stato_http=stato)
        raise
    except (httpx.TransportError, httpx.TimeoutException) as exc:
        salute.annota(url, errore=salute.messaggio(eccezione=exc))
        raise
    if response.status_code < 400:
        salute.annota(url)
    return response


async def _fetch(
    cli: httpx.AsyncClient, method: str, url: str, *, max_attempts: int = 4, **kwargs: Any
) -> httpx.Response:
    async for attempt in make_retry_policy(max_attempts=max_attempts):
        with attempt:
            response = await cli.request(method, url, **kwargs)
            if response.status_code >= 400:
                # raise_for_status produces an HTTPStatusError; we then let
                # the retry policy decide whether to retry (5xx/429) or give up.
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as e:
                    if _is_retryable_status(e):
                        raise
                    return response
            return response

    raise RuntimeError("fetch_with_retry: retry loop exited without returning")


async def call_with_retry[T](
    call: Callable[[], Awaitable[T]], *, anche: Callable[[BaseException], bool] | None = None
) -> T:
    """``call()`` under :data:`RETRY_POLICY`, for what :func:`fetch_with_retry` cannot carry.

    The exception to "every call goes through ``fetch_with_retry``" is the
    streamed download of a large file (the ISPRA mosaics weigh 1.2 GB): the
    caller streams on the shared client and raises ``httpx`` errors, and this
    retries transport errors and 5xx/429 with the same policy. A 4xx
    propagates at once.
    """
    async for attempt in make_retry_policy(only_retryable_status=True, anche=anche):
        with attempt:
            return await call()
    raise RuntimeError("call_with_retry: retry loop exited without returning")


def degrade_gracefully[T, **P](
    *,
    neutral: T,
    label: str,
) -> Callable[[Callable[P, Awaitable[T]]], Callable[P, Awaitable[T]]]:
    """Decorate an async function so that terminal failures return ``neutral``.

    Use on *reads* that the workflow can tolerate losing — never on writes.
    A structured ``integration.degraded`` log line records the failure for
    observability so silent degradation is still visible.

    Args:
        neutral: Value to return on terminal failure (e.g. ``[]``, ``None``).
        label:   Short identifier of the operation (e.g. ``"openmeteo.snapshot"``).
    """

    def decorator(fn: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            try:
                return await fn(*args, **kwargs)
            except (httpx.HTTPError, RetryError, TimeoutError, OSError) as exc:
                log.warning(
                    "integration.degraded",
                    label=label,
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
                return neutral

        wrapper.__wrapped__ = fn  # type: ignore[attr-defined]
        wrapper.__name__ = getattr(fn, "__name__", "wrapper")
        wrapper.__doc__ = fn.__doc__
        return wrapper

    return decorator

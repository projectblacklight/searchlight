"""Settings and HTTP helpers for an OpenAI-compatible LLM API."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import requests

from .core import StageError

ERROR_BODY_LIMIT = 2_000


@dataclass(frozen=True)
class LlmSettings:
    """Where embeddings and image descriptions are requested.

    Read from the environment variables shared with the Searchlight Rails
    engine, so documents and queries are embedded the same way.
    """

    api_base: str | None = None
    api_key: str | None = field(default=None, repr=False)
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 768
    vision_model: str = "gemini-3.8-flash"

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> LlmSettings:
        defaults = cls()
        return cls(
            api_base=environ.get("SEARCHLIGHT_LLM_API_BASE"),
            api_key=environ.get("SEARCHLIGHT_LLM_API_KEY"),
            embedding_model=environ.get(
                "SEARCHLIGHT_EMBEDDING_MODEL", defaults.embedding_model
            ),
            embedding_dimensions=int(
                environ.get(
                    "SEARCHLIGHT_EMBEDDING_DIMENSIONS", defaults.embedding_dimensions
                )
            ),
            vision_model=environ.get("SEARCHLIGHT_VISION_MODEL", defaults.vision_model),
        )

    def url(self, path: str) -> str:
        """Return an API endpoint URL; the base may be given with or without /v1."""
        if not self.api_base:
            raise StageError("SEARCHLIGHT_LLM_API_BASE is not set")
        base = self.api_base.rstrip("/")
        if not base.endswith("/v1"):
            base += "/v1"
        return f"{base}/{path}"

    def headers(self) -> dict[str, str]:
        if not self.api_key:
            raise StageError("SEARCHLIGHT_LLM_API_KEY is not set")
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }


def http_error_message(response: requests.Response) -> str:
    """Describe an API error without allowing an unbounded log entry."""
    details = [f"LLM API HTTP {response.status_code}"]
    for header in ("Retry-After", "X-Request-ID", "X-Correlation-ID"):
        if value := response.headers.get(header):
            details.append(f"{header}={value}")

    body = response.text.strip()
    if len(body) > ERROR_BODY_LIMIT:
        body = f"{body[:ERROR_BODY_LIMIT]}... [truncated]"
    if body:
        details.append(f"body={body}")
    return "; ".join(details)


def retry_after_seconds(
    response: requests.Response, *, now: datetime | None = None
) -> float | None:
    """Parse Retry-After, or a quota-reset timestamp in the error body."""
    current = now or datetime.now(UTC)
    value = response.headers.get("Retry-After")
    if value:
        try:
            return max(0.0, float(value))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(value)
            except TypeError, ValueError:
                pass
            else:
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                return max(0.0, (retry_at - current).total_seconds())

    match = re.search(
        r"Limit resets at:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) UTC",
        response.text,
    )
    if not match:
        return None
    retry_at = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=UTC
    )
    return max(0.0, (retry_at - current).total_seconds())

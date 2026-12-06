"""User-facing errors. Each carries a short problem statement and a concrete fix."""

from __future__ import annotations


class ReelForgeError(Exception):
    """An expected failure the user can act on. `code` is stable so the UI can special-case it."""

    code: str = "error"

    def __init__(self, message: str, fix: str = "", *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.fix = fix
        if code:
            self.code = code

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "fix": self.fix}

    def __str__(self) -> str:
        return f"{self.message}\n  Fix: {self.fix}" if self.fix else self.message


class IngestError(ReelForgeError):
    code = "ingest_failed"


class InstagramLoginRequired(IngestError):
    code = "instagram_login_required"


class InstagramRateLimited(IngestError):
    code = "instagram_rate_limited"


class CookieExtractionFailed(IngestError):
    code = "cookie_extraction_failed"


class ToolMissing(ReelForgeError):
    code = "tool_missing"


class StageFailed(ReelForgeError):
    code = "stage_failed"


class Cancelled(ReelForgeError):
    code = "cancelled"

    def __init__(self) -> None:
        super().__init__("Job was cancelled.")

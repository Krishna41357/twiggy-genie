"""One exception type for every business refusal, shared by REST and MCP."""

import json
from typing import Any

from app.enums import ErrorCode

HTTP_STATUS = {
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.BAD_CREDENTIALS: 401,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.ALLERGEN_CONFLICT: 422,
    ErrorCode.DIET_CONFLICT: 422,
}


class TwiggyError(Exception):
    def __init__(self, code: ErrorCode, message: str, **details: Any):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    @property
    def http_status(self) -> int:
        return HTTP_STATUS.get(self.code, 409)

    def as_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}

    def as_json(self) -> str:
        return json.dumps(self.as_dict(), ensure_ascii=False, default=str)

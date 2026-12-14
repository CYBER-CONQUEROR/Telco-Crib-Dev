from typing import Literal

from pydantic import BaseModel


class ServiceStatus(BaseModel):
    status: Literal["ok", "ready", "not_ready"]


class ErrorResponse(BaseModel):
    detail: str

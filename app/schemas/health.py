from typing import Literal

from pydantic import BaseModel, Field


class LivenessRead(BaseModel):
    """Liveness probe body: the process is up, no dependencies checked."""

    status: Literal["ok"]


class HealthRead(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]
    version: str = Field(max_length=32)
